"""Messy but ordinary files: the values must be right, and every change reported."""
from io import BytesIO

import openpyxl
import pytest

from conftest import upload


def load(client, content, filename='data.csv'):
    response = upload(client, content.encode() if isinstance(content, str) else content, filename)
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def change(client, **settings):
    response = client.post('/import-settings', json=settings)
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def values(client, column):
    return [row[column] for row in client.get('/data-preview?per_page=500').get_json()['data']]


def types(body):
    return {name: info['type'] for name, info in body['column_info'].items()}


def kinds(body, level=None):
    return {item['kind'] for item in body['import_report']['decisions'] if level in (None, item['level'])}


def workbook(rows, merge=(), formats=None):
    book = openpyxl.Workbook()
    sheet = book.active
    for row in rows:
        sheet.append(row)
    for area in merge:
        sheet.merge_cells(area)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


# -- delimiters and encodings ---------------------------------------------------

@pytest.mark.parametrize('header,cells', [
    ('email', [f'user{i}@example.com' for i in range(12)]),
    ('name', ['Alice', 'Bob', 'Carol', 'Dave']),
    ('name', ['Smith, J', 'Doe, A', 'Smith, J']),
    ('comment', ['good', 'fine, thanks', 'bad', 'ok', 'late']),
])
def test_single_column_stays_one_column(client, header, cells):
    body = load(client, '\n'.join([header] + cells))
    assert body['columns'] == [header] and values(client, header) == cells


def test_single_column_of_decimal_commas(client):
    load(client, 'price\n1,5\n2,75\n3,1\n')
    assert values(client, 'price') == [1.5, 2.75, 3.1]


@pytest.mark.parametrize('delimiter', [',', ';', '\t', '|'])
def test_delimiters(client, delimiter):
    rows = [['city', 'note', 'n'], ['Rome', 'x', '1'], ['Oslo', 'y', '2']]
    body = load(client, '\n'.join(delimiter.join(row) for row in rows))
    assert body['columns'] == ['city', 'note', 'n'] and values(client, 'n') == [1, 2]


def test_quoted_cells_with_delimiters_and_line_breaks(client):
    load(client, 'name,address\n"Smith, J","1 Road\nTown"\n"Doe, A","2 Lane\nCity"\n')
    assert values(client, 'name') == ['Smith, J', 'Doe, A']
    assert values(client, 'address')[0] == '1 Road\nTown'


def test_turkish_and_western_encodings(client):
    body = load(client, 'şehir;ilçe\nIğdır;Tuzluca\nMuğla;Marmaris\n'.encode('cp1254'))
    assert body['columns'][0] == 'şehir' and values(client, 'şehir') == ['Iğdır', 'Muğla']
    assert 'encoding' in kinds(body, 'check')
    body = load(client, 'name;city\nJosé;Málaga\nZoë;Köln\n'.encode('cp1252'))
    assert values(client, 'name') == ['José', 'Zoë'] and 'encoding' not in kinds(body)
    load(client, 'a,b\nü,1\n'.encode('utf-16'))
    assert values(client, 'a') == ['ü']


# -- numbers --------------------------------------------------------------------

def test_european_numbers(client):
    body = load(client, 'item;amount;price\na;1.234;4.480,14 €\nb;2.500;1.153,00 €\nc;987;50,70 €\n')
    assert values(client, 'amount') == [1234, 2500, 987]
    assert values(client, 'price') == [4480.14, 1153.0, 50.7]
    # The price column settles how "1.234" is read, but the doubt is still shown.
    assert 'ambiguous_number_comma' in kinds(body, 'check') and 'decimal_comma' in kinds(body)


def test_ambiguous_thousands_are_flagged_and_can_be_changed(client):
    body = load(client, 'item,weight\na,1.234\nb,2.500\nc,12.000\n')
    assert values(client, 'weight') == [1.234, 2.5, 12.0]
    assert 'ambiguous_number_point' in kinds(body, 'check')
    body = change(client, decimal='comma')
    assert values(client, 'weight') == [1234, 2500, 12000]


@pytest.mark.parametrize('cells,expected', [
    (['$1,153', '$20', '($3)'], [1153, 20, -3]),
    (['5%', '7.5%', '0%'], [0.05, 0.075, 0]),
    (['1 234,5', '12 000,0', '3,25'], [1234.5, 12000, 3.25]),
    (['100-', '−5', '+7'], [-100, -5, 7]),
    (['1,234.50', '7', '-2,000'], [1234.5, 7, -2000]),
    (['1e3', '2.5', '-1'], [1000, 2.5, -1]),
    (['12', 'NA', '-', 'n/a', '5'], [12, None, None, None, 5]),
])
def test_number_formats(client, cells, expected):
    body = load(client, 'id|v\n' + '\n'.join(f'r{i}|{cell}' for i, cell in enumerate(cells)))
    assert types(body)['v'] == 'numeric' and values(client, 'v') == expected


@pytest.mark.parametrize('cells', [
    ['$5', '€6', '$7'],                      # adding these up would be wrong
    ['5%', '7', '9%'],
    ['+905321234567', '+905329876543'],      # phone numbers
    ['192.168.1.10', '10.0.0.1'],
    ['3 kg', '4 kg'],
])
def test_text_that_only_resembles_numbers(client, cells):
    body = load(client, 'id|v\n' + '\n'.join(f'r{i}|{cell}' for i, cell in enumerate(cells)))
    assert types(body)['v'] != 'numeric' and values(client, 'v') == cells


@pytest.mark.parametrize('excel', [False, True])
def test_identifiers_are_not_damaged(client, excel):
    rows = [['zip', 'account', 'country'], ['00729', '9876543210987653', 'NA'], ['01234', None, 'DE'],
            ['00012', '1234567890123457', 'TR']]
    content = workbook(rows) if excel else '\n'.join(','.join(cell or '' for cell in row) for row in rows)
    body = load(client, content, 'ids.xlsx' if excel else 'ids.csv')
    assert values(client, 'zip') == ['00729', '01234', '00012']
    assert values(client, 'account') == ['9876543210987653', None, '1234567890123457']
    assert values(client, 'country') == ['NA', 'DE', 'TR']
    assert {'leading_zeros', 'long_numbers'} <= kinds(body)
    assert b'00729' in client.get('/export?format=csv').data
    # Reversible: to a number and back.
    for new_type, first in (('numeric', 729), ('text', '00729')):
        assert client.post('/update-column-type', json={'column': 'zip', 'type': new_type}).status_code == 200
        assert values(client, 'zip')[0] == first


# -- dates ----------------------------------------------------------------------

def monthly(sep='/'):
    return 'date,v\n' + ''.join(f'05{sep}{month:02d}{sep}2024,{month}\n' for month in range(1, 13))


def test_ambiguous_dates_are_flagged_and_can_be_changed(client):
    body = load(client, monthly())
    assert values(client, 'date')[1] == '2024-05-02' and 'ambiguous_date_mdy' in kinds(body, 'check')
    message = next(item['message'] for item in body['import_report']['decisions']
                   if item['kind'] == 'ambiguous_date_mdy')
    assert '"05/01/2024"' in message and '1 May 2024' in message
    change(client, date_order='dmy')
    assert values(client, 'date')[1] == '2024-02-05'


def test_other_columns_settle_the_date_order(client):
    body = load(client, 'start,end\n05/01/2024,31/01/2024\n06/02/2024,28/02/2024\n')
    assert values(client, 'start') == ['2024-01-05', '2024-02-06']
    assert 'ambiguous_date_dmy' in kinds(body, 'check')


def test_dotted_and_iso_dates_are_not_in_doubt(client):
    body = load(client, 'a;b\n05.01.2024;2024-05-01\n06.02.2024;2024-06-02 13:30\n')
    assert values(client, 'a') == ['2024-01-05', '2024-02-06']
    assert values(client, 'b') == ['2024-05-01 00:00:00', '2024-06-02 13:30:00']
    assert not kinds(body, 'check')


def test_mixed_date_orders_stay_text(client):
    body = load(client, 'd,v\n31/01/2024,1\n01/31/2024,2\n05/06/2024,3\n')
    assert types(body)['d'] != 'datetime' and 'mixed_dates' in kinds(body, 'check')


# -- the table inside the sheet --------------------------------------------------

REPORT = [
    ['ACME - Regional sales'], ['Generated 01.04.2025'], [],
    ['Region', 'Month', 'Units', 'Revenue'],
    ['North', 'Jan', 10, 100.5], [None, 'Feb', 20, 200.25], [None, 'Mar', 5, 50],
    ['South', 'Jan', 7, 70], [None, 'Feb', 8, 80],
    ['Total', None, 50, 500.75], [], ['Source: finance team'],
]


def test_report_becomes_a_table(client):
    body = load(client, workbook(REPORT, ['A1:D1', 'A5:A7', 'A8:A9']), 'report.xlsx')
    assert body['columns'] == ['Region', 'Month', 'Units', 'Revenue'] and body['shape'] == [5, 4]
    assert values(client, 'Region') == ['North'] * 3 + ['South'] * 2
    assert types(body)['Units'] == types(body)['Revenue'] == 'numeric'
    assert kinds(body) == {'title_rows', 'merged_filled', 'totals', 'notes'}

    body = change(client, totals='keep')
    assert body['shape'][0] == 6 and 'totals_kept' in kinds(body, 'check')
    body = change(client, fill_merged=False, totals='drop')
    assert values(client, 'Region') == ['North', None, None, 'South', None]


def test_choosing_the_header_row(client):
    load(client, workbook(REPORT), 'report.xlsx')
    preview = client.get('/import-preview').get_json()
    assert preview['settings']['found']['header_row'] == 4 and preview['rows'][3][0] == 'Region'
    body = change(client, header_row=5)
    assert body['columns'] == ['North', 'Jan', '10', '100.5']
    body = change(client, header_row=0)
    assert body['columns'][0] == 'Column 1'
    body = change(client, header_row='auto')
    assert body['columns'][0] == 'Region'
    for bad in ({'header_row': 999}, {'header_row': -1}, {'header_row': 'x'}, {'totals': 'maybe'}, {'nope': 1}):
        assert client.post('/import-settings', json=bad).status_code == 400
    assert client.get('/session').get_json()['columns'][0] == 'Region'  # a bad setting changes nothing


def test_two_level_header(client):
    rows = [['Region', 'Q1', None, 'Q2', None], [None, 'Units', 'Sales', 'Units', 'Sales'],
            ['North', 1, 2, 3, 4], ['South', 5, 6, 7, 8]]
    body = load(client, workbook(rows, ['A1:A2', 'B1:C1', 'D1:E1']), 'q.xlsx')
    assert body['columns'] == ['Region', 'Q1 Units', 'Q1 Sales', 'Q2 Units', 'Q2 Sales']
    assert body['shape'][0] == 2 and 'two_level_header' in kinds(body)


def test_years_as_column_names(client):
    body = load(client, 'country,2021,2022\nTR,1,2\nDE,3,4\n')
    assert body['columns'] == ['country', '2021', '2022'] and body['shape'][0] == 2


def test_file_without_header(client):
    body = load(client, '1,2.5,x\n2,3.5,y\n3,4.5,z\n')
    assert body['columns'] == ['Column 1', 'Column 2', 'Column 3'] and body['shape'][0] == 3
    assert 'no_header' in kinds(body, 'check')


def test_subtotals_and_companies_called_total(client):
    body = load(client, 'name,amount\nA,10\nB,20\nSubtotal,30\nC,5\nD,6\nSubtotal,11\nGrand total,41\n')
    assert values(client, 'name') == ['A', 'B', 'C', 'D'] and 'totals' in kinds(body)
    body = load(client, 'company,amount\nShell,10\nTotal,7\nBP,20\n')
    assert values(client, 'company') == ['Shell', 'Total', 'BP'] and 'totals_unclear' in kinds(body, 'check')


# (file, names kept, sum of the last column, kind of the "please check" note)
@pytest.mark.parametrize('content,kept,total,check', [
    # A company called Total whose quantity happens to be the sum of the rows above
    ('company;quantity;amount\nShell;2;10,50\nTotal;2;25,75\nBP;3;40,00\n',
     ['Shell', 'Total', 'BP'], 76.25, 'totals_unclear'),
    ('company;quantity;amount\nShell;1;10,50\nBP;1;12,00\nTotal;2;25,75\nEni;3;40,00\n',
     ['Shell', 'BP', 'Total', 'Eni'], 88.25, 'totals_unclear'),
    # Real totals next to an average price or a percentage
    ('item;quantity;price;amount\nA;2;10,00;20,00\nB;3;20,00;60,00\nTotal;5;16,00;80,00\n', ['A', 'B'], 80, None),
    ('item;margin;amount\nA;10%;20\nB;30%;60\nTotal;25%;80\n', ['A', 'B'], 80, 'totals_doubtful'),
    ('item;quantity;amount\nA;2;20,50\nB;3;60,00\nTotal;5;80,50\n', ['A', 'B'], 80.5, None),
    # Section totals with averages: each is compared with its own section
    ('item;price;amount;units\nA;10;20;2\nB;20;60;3\nSubtotal;16;80;5\nC;90;90;1\nD;70;140;2\n'
     'Subtotal;76,67;230;3\nGrand total;38,75;310;8\n', ['A', 'B', 'C', 'D'], 8, None),
    # A sum rounded separately (10.4 + 20.4 + 70.4 = 101.2), and a row count in the total row
    ('item;units;amount\nA;1;10\nB;2;20\nC;3;70\nTotal;6;101\n', ['A', 'B', 'C'], 100, 'totals_doubtful'),
    ('item;order;units;amount\nA;901;1;10,5\nB;902;2;20,5\nTotal;2;3;31\n', ['A', 'B'], 31, None),
    # A blank cell in the total row contradicts nothing
    ('item;note;amount\nA;1;20\nB;2;60\nTotal;;80\n', ['A', 'B'], 80, None),
    # A company called Total does not hide the real total underneath
    ('company;quantity;amount\nShell;2;10,50\nTotal;2;25,75\nBP;3;40,00\nTotal;7;76,25\n',
     ['Shell', 'Total', 'BP'], 76.25, 'totals_unclear'),
])
def test_total_rows_with_contradicting_numbers(client, content, kept, total, check):
    body = load(client, content)
    assert values(client, body['columns'][0]) == kept
    assert sum(values(client, body['columns'][-1])) == pytest.approx(total)
    assert {kind for kind in kinds(body, 'check') if kind.startswith('totals')} == ({check} if check else set())


def test_doubtful_total_can_be_kept(client):
    load(client, 'item;margin;amount\nA;10%;20\nB;30%;60\nTotal;25%;80\n')
    body = change(client, totals='keep')
    assert body['shape'][0] == 3 and 'totals_doubtful' not in kinds(body)


def test_merged_amounts_are_not_repeated(client):
    rows = [['Order', 'Item', 'Shipping'], ['A1', 'pen', 12], [None, 'ink', None], ['B2', 'cup', 9]]
    body = load(client, workbook(rows, ['A2:A3', 'C2:C3']), 'orders.xlsx')
    assert values(client, 'Order') == ['A1', 'A1', 'B2'] and values(client, 'Shipping') == [12, None, 9]
    assert 'merged_numbers' in kinds(body, 'check')


def test_repeated_headers_blank_rows_and_long_rows(client):
    body = load(client, 'a,b\nx,1\n\na,b\ny,2,surprise\n')
    assert values(client, 'a') == ['x', 'y'] and values(client, 'b') == [1, 2]
    assert body['columns'] == ['a', 'b', 'Column 3']
    assert {'repeated_header', 'extra_values'} <= kinds(body)


def test_clean_file_reports_nothing(client, frame):
    from conftest import to_xlsx
    body = load(client, to_xlsx({'Main': frame[['Name', 'Age', 'Hired', 'Active']]}), 'clean.xlsx')
    assert body['import_report']['decisions'] == []


def test_blank_booleans_stay_booleans(client):
    body = load(client, workbook([['id', 'ok'], ['a', True], ['b', None], ['c', False]]), 'b.xlsx')
    assert types(body)['ok'] == 'boolean' and values(client, 'ok') == [True, None, False]


def test_switching_sheets_reports_dropped_filters_and_keeps_settings(client, frame):
    from conftest import to_xlsx
    load(client, to_xlsx({'One': frame, 'Two': frame}), 'two.xlsx')
    change(client, totals='keep')
    client.post('/apply-filters', json={'filters': {'Age': {'type': 'numeric', 'min': 30}}})
    body = client.post('/select-sheet', json={'sheet': 'Two'}).get_json()
    assert body['filters_dropped'] == 1 and body['import_report']['settings']['totals'] == 'drop'
    body = client.post('/select-sheet', json={'sheet': 'One'}).get_json()
    assert body['import_report']['settings']['totals'] == 'keep'


def test_unreadable_files(client):
    for content, name in ((b'junk', 'x.xlsx'), (b'  \n ', 'x.csv'), (workbook([]), 'empty.xlsx')):
        assert upload(client, content, name).status_code == 400


def test_total_row_with_a_formula_that_was_never_calculated(client):
    rows = [['item', 'n'], ['a', 1], ['b', 2], ['Total', '=SUM(B2:B3)']]
    body = load(client, workbook(rows), 'f.xlsx')
    assert values(client, 'item') == ['a', 'b'] and 'totals' in kinds(body)


def test_money_with_three_digits_after_the_separator_means_thousands(client):
    body = load(client, 'a|b|c\nx|$1,153|1.200 €\ny|$1,528|2.450 €\n')
    assert values(client, 'b') == [1153, 1528] and values(client, 'c') == [1200, 2450]
    assert not kinds(body, 'check')


def test_names_that_contain_total_are_kept(client):
    names = ['Shell', 'Total Energies', 'Sum of parts', 'BP', 'Total']
    load(client, 'company\n' + '\n'.join(names))
    assert values(client, 'company') == names


@pytest.mark.parametrize('cells,expected', [
    (['-9,772.98', '46,167.89'], [-9772.98, 46167.89]), (['40.397,80', '49.437,72'], [40397.8, 49437.72])])
def test_single_column_of_grouped_numbers(client, cells, expected):
    load(client, 'amount\n' + '\n'.join(cells))
    assert values(client, 'amount') == expected


def test_separator_can_be_set_to_none(client):
    load(client, 'a,b\n1,2\n')
    assert change(client, delimiter='none')['columns'] == ['a,b']
