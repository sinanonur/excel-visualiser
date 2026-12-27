"""Pivot tables and the rows behind profile alerts."""
from io import BytesIO

import pandas as pd
import pytest

from conftest import upload

SALES = ('month,region,product,sales\n'
         'Mar,North,pen,10\nJan,North,pen,20\nJan,South,ink,30\nFeb,South,pen,\nFeb,,ink,50\nJan,North,ink,7\n')


@pytest.fixture
def sales(client):
    assert upload(client, SALES.encode(), 'sales.csv').status_code == 200
    return client


def pivot(client, **config):
    return client.post('/pivot', json=config)


def test_pivot_with_columns_and_totals(sales):
    body = pivot(sales, rows=['month'], column='region', value='sales', agg='sum').get_json()
    assert body['columns'] == ['North', 'South', '(missing)']
    assert [row['labels'] for row in body['rows']] == [['Jan'], ['Feb'], ['Mar']]   # calendar order
    assert body['rows'][0]['values'] == [27, 30, None] and body['rows'][0]['total'] == 57
    assert body['rows'][1]['values'] == [None, None, 50]    # all values missing is not 0
    assert body['totals'] == [37, 30, 50] and body['grand_total'] == 117


def test_pivot_counts_a_company_called_total(client):
    content = 'company;quantity;amount\nShell;2;10,50\nTotal;2;25,75\nBP;3;40,00\n'
    assert upload(client, content.encode(), 'companies.csv').status_code == 200
    body = pivot(client, rows=['company'], value='amount', agg='sum').get_json()
    assert {row['labels'][0]: row['total'] for row in body['rows']} == {'Shell': 10.5, 'Total': 25.75, 'BP': 40}
    assert body['grand_total'] == 76.25


def test_total_of_a_mean_is_the_overall_mean(sales):
    body = pivot(sales, rows=['region'], value='sales', agg='mean').get_json()
    assert body['grand_total'] == pytest.approx(117 / 5)
    assert body['title'] == 'Mean of sales' and body['columns'] == []


def test_counts_and_two_row_fields(sales):
    body = pivot(sales, rows=['region', 'product'], agg='count').get_json()
    assert [(row['labels'], row['total']) for row in body['rows']] == [
        (['North', 'ink'], 1), (['North', 'pen'], 2), (['South', 'ink'], 1), (['South', 'pen'], 1),
        (['(missing)', 'ink'], 1)]
    assert body['grand_total'] == 6


def test_pivot_matches_pandas_and_follows_filters(loaded, frame):
    loaded.post('/apply-filters', json={'filters': {'Department': {'type': 'categorical', 'values': ['IT', 'HR']}}})
    body = pivot(loaded, rows=['Department'], column='Level', value='Salary', agg='median').get_json()
    kept = frame[frame['Department'].isin(['IT', 'HR'])]
    expected = kept.pivot_table(index='Department', columns='Level', values='Salary', aggfunc='median')
    assert body['columns'] == ['1', '2', '3']
    assert [row['values'] for row in body['rows']] == expected.to_numpy().tolist()


@pytest.mark.parametrize('period,first,count', [
    ('month', '2020-01', 20), ('quarter', '2020 Q1', 7), ('year', '2020', 2), ('day', '2020-01-01', 40)])
def test_dates_are_grouped(loaded, period, first, count):
    body = pivot(loaded, rows=['Hired'], period=period).get_json()
    assert body['rows'][0]['labels'] == [first] and len(body['rows']) == count
    assert body['grand_total'] == 40


@pytest.mark.parametrize('config,fragment', [
    ({}, 'one or two columns'), ({'rows': ['a', 'b', 'c']}, 'one or two columns'),
    ({'rows': ['Ghost']}, 'does not exist'), ({'rows': ['Level'], 'column': 'Level'}, 'only once'),
    ({'rows': ['Level'], 'agg': 'sum'}, 'Choose a numeric column'),
    ({'rows': ['Level'], 'agg': 'sum', 'value': 'Name'}, 'needs a numeric'),
    ({'rows': ['Level'], 'agg': 'mode', 'value': 'Age'}, 'must be one of'),
    ({'rows': ['Hired'], 'period': 'decade'}, 'grouped by'),
])
def test_pivot_errors_explain_the_problem(loaded, config, fragment):
    response = pivot(loaded, **config)
    assert response.status_code == 400 and fragment in response.get_json()['error']


def test_pivot_limits(client):
    content = 'id,v\n' + ''.join(f'n{i},{i}\n' for i in range(2500))
    upload(client, content.encode(), 'many.csv')
    assert 'different values' in pivot(client, rows=['v'], column='id').get_json()['error']
    assert '2,500 rows' in pivot(client, rows=['id']).get_json()['error']


def test_pivot_export(sales):
    config = {'rows': ['month'], 'column': 'region', 'value': 'sales', 'agg': 'sum'}
    response = sales.post('/pivot/export', json={**config, 'format': 'csv'})
    table = pd.read_csv(BytesIO(response.data))
    assert list(table.columns) == ['month', 'North', 'South', '(missing)', 'Total']
    assert table.iloc[-1].tolist() == ['Total', 37, 30, 50, 117]
    assert 'sales_pivot.csv' in response.headers['Content-Disposition']
    response = sales.post('/pivot/export', json={**config, 'format': 'xlsx'})
    assert pd.read_excel(BytesIO(response.data)).iloc[0].tolist()[-1] == 57


# -- drill-down ------------------------------------------------------------------

def test_every_row_alert_leads_to_its_rows(client):
    rows = ['id,amount,code,note'] + [f'{i},{10 + i % 5},{i},{"" if i % 4 == 0 else "ok"}' for i in range(1, 41)]
    rows += ['41,9999,x41,ok', '1,11,1,ok']
    upload(client, '\n'.join(rows).encode(), 'q.csv')
    alerts = {(a['kind'], a['column']): a for a in client.get('/profile').get_json()['alerts']}
    found = {}
    for (kind, column), alert in alerts.items():
        response = client.get('/data-preview', query_string={'issue': kind, 'issue_column': column or ''})
        assert (response.status_code == 200) == alert['has_rows'], (kind, response.get_json())
        if alert['has_rows']:
            found[(kind, column)] = response.get_json()['data']
    assert [row['amount'] for row in found[('outliers', 'amount')]] == [9999]
    assert [row['code'] for row in found[('mixed_types', 'code')]] == ['x41']
    assert len(found[('missing', 'note')]) == 10
    assert [row['id'] for row in found[('duplicates', None)]] == [1, 1]     # both copies, side by side


def test_drilldown_respects_filters_and_exports(loaded):
    loaded.post('/apply-filters', json={'filters': {'Age': {'type': 'numeric', 'max': 30}}})
    page = loaded.get('/data-preview?issue=missing&issue_column=Score').get_json()
    assert page['total_rows'] and all(row['Score'] is None and row['Age'] <= 30 for row in page['data'])
    response = loaded.get('/export?issue=missing&issue_column=Score')
    assert len(pd.read_csv(BytesIO(response.data))) == page['total_rows']
    assert loaded.get('/data-preview?issue=missing&issue_column=Ghost').status_code == 400


# -- charts of small tables ------------------------------------------------------

def test_small_tables_years_and_months_can_be_charted(client):
    import json
    upload(client, b'region,year,month,sales\nNorth,2021,Dec,5\nSouth,2022,Jan,9\nEast,2023,Feb,7\n', 's.csv')

    def draw(**config):
        response = client.post('/plot', json=config)
        assert response.status_code == 200, response.get_json()
        return json.loads(response.get_json()['plot'])['data'][0]['x']
    assert draw(type='bar', columns=['region', 'sales'], agg='sum') == ['South', 'East', 'North']
    assert draw(type='bar', columns=['year', 'sales']) == ['2021', '2022', '2023']
    assert draw(type='bar', columns=['month', 'sales']) == ['Jan', 'Feb', 'Dec']
    assert draw(type='line', columns=['month', 'sales']) == ['Jan', 'Feb', 'Dec']
