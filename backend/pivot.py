"""Pivot tables: one or two row fields, an optional column field, one measure.

Totals are computed from the rows themselves, never by adding up the cells, so
the total of a mean is the overall mean.
"""

import datetime as dt

import numpy as np
import pandas as pd

from ordering import sort_labels

AGGREGATIONS = ('count', 'sum', 'mean', 'median', 'min', 'max')
PERIODS = ('day', 'month', 'quarter', 'year')
MAX_ROWS = 2000
MAX_COLUMNS = 60
MISSING = '(missing)'
TOTAL = 'Total'


class PivotError(ValueError):
    """The pivot cannot be built; the message says what to change."""


def _labels(series, col_type, period):
    """Group labels as text, plus the order in which to show them."""
    if col_type == 'datetime':
        dates = pd.to_datetime(series, errors='coerce')
        if period == 'year':
            text = dates.dt.strftime('%Y')
        elif period == 'quarter':
            text = dates.dt.year.astype('Int64').astype(str) + ' Q' + dates.dt.quarter.astype('Int64').astype(str)
        elif period == 'day':
            text = dates.dt.strftime('%Y-%m-%d')
        else:
            text = dates.dt.strftime('%Y-%m')
        labels = text.astype(object).where(dates.notna(), MISSING)
        order = sorted(set(labels) - {MISSING})
    else:
        def label(value):
            if isinstance(value, (float, np.floating)) and float(value).is_integer():
                return str(int(value))
            return value.isoformat() if isinstance(value, (dt.date, dt.time)) else str(value)
        lookup = {value: label(value) for value in series.dropna().unique()}
        labels = series.map(lookup).astype(object).where(series.notna(), MISSING)
        order = sort_labels(set(lookup.values()))
    if (labels == MISSING).any():
        order = [item for item in order if item != MISSING] + [MISSING]
    return labels, order


def build_pivot(frame, column_info, config):
    """``config``: ``rows`` (1-2 columns), ``column``, ``value``, ``agg``, ``period``."""
    rows = config.get('rows')
    across, value = config.get('column') or None, config.get('value') or None
    agg, period = config.get('agg') or 'count', config.get('period') or 'month'
    if not isinstance(rows, list) or not 1 <= len(rows) <= 2:
        raise PivotError('Choose one or two columns to group by')
    used = rows + ([across] if across else [])
    if len(set(used)) != len(used):
        raise PivotError('Use each column only once')
    for col in used + ([value] if value else []):
        if col not in frame.columns:
            raise PivotError(f'Column "{col}" does not exist')
    if agg not in AGGREGATIONS:
        raise PivotError(f'The calculation must be one of: {", ".join(AGGREGATIONS)}')
    if period not in PERIODS:
        raise PivotError(f'Dates can be grouped by: {", ".join(PERIODS)}')
    if frame.empty:
        raise PivotError('No rows to summarise. Check the active filters')

    def type_of(col):
        return column_info.get(col, {}).get('type')

    if agg == 'count':
        measure = pd.Series(1, index=frame.index)
        how, title = 'sum', 'Rows'
    else:
        if not value:
            raise PivotError(f'Choose a numeric column to calculate the {agg} of')
        if type_of(value) != 'numeric':
            raise PivotError(f'"{value}" is a {type_of(value)} column; the {agg} needs a numeric one')
        measure = pd.to_numeric(frame[value], errors='coerce').replace([np.inf, -np.inf], np.nan)
        how, title = agg, f'{agg.capitalize()} of {value}'

    data, orders = pd.DataFrame({'measure': measure}), {}
    keys = []
    for i, col in enumerate(used):
        data[f'k{i}'], orders[f'k{i}'] = _labels(frame[col], type_of(col), period)
        keys.append(f'k{i}')
    row_keys, column_key = keys[:len(rows)], keys[-1] if across else None

    if column_key and len(orders[column_key]) > MAX_COLUMNS:
        raise PivotError(f'"{across}" has {len(orders[column_key]):,} different values; at most {MAX_COLUMNS} fit as '
                         'columns. Use it as a row instead, or filter the data')

    def aggregate(by):
        grouped = data.groupby(by, sort=False)['measure']
        # An all-missing group has no sum; pandas would call it 0.
        return grouped.sum(min_count=1) if how == 'sum' else grouped.agg(how)

    def number(item):
        if item is None or pd.isna(item):
            return None
        item = float(item)
        return int(item) if item.is_integer() and abs(item) < 1e15 else round(item, 6)

    groups = aggregate(row_keys if len(row_keys) > 1 else row_keys[0])
    if len(groups) > MAX_ROWS:
        raise PivotError(f'This gives {len(groups):,} rows; at most {MAX_ROWS:,} are shown. '
                         'Group by a column with fewer different values, or filter the data')
    positions = [{label: i for i, label in enumerate(orders[key])} for key in row_keys]
    index = sorted((key if isinstance(key, tuple) else (key,) for key in groups.index),
                   key=lambda key: [place[label] for place, label in zip(positions, key)])
    row_totals = {(key if isinstance(key, tuple) else (key,)): item for key, item in groups.items()}

    column_labels = orders[column_key] if column_key else []
    cells = aggregate(row_keys + [column_key]).to_dict() if column_key else {}
    column_totals = aggregate(column_key).to_dict() if column_key else {}
    everything = data['measure'].sum(min_count=1) if how == 'sum' else data['measure'].agg(how)

    return {
        'title': title,
        'row_fields': rows,
        'column_field': across,
        'columns': column_labels,
        'rows': [{'labels': list(key),
                  'values': [number(cells.get(key + (label,))) for label in column_labels],
                  'total': number(row_totals[key])} for key in index],
        'totals': [number(column_totals.get(label)) for label in column_labels],
        'grand_total': number(everything),
    }


def pivot_frame(pivot):
    """The pivot as a flat table for export, totals included."""
    names = list(pivot['row_fields'])
    last = TOTAL if pivot['columns'] else pivot['title']
    header = names + list(pivot['columns']) + [last]
    body = [row['labels'] + row['values'] + [row['total']] for row in pivot['rows']]
    body.append([TOTAL] + [''] * (len(names) - 1) + pivot['totals'] + [pivot['grand_total']])
    return pd.DataFrame(body, columns=header, dtype=object)
