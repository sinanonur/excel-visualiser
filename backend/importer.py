"""From an uploaded file to a clean table, with a record of every decision.

Real spreadsheets are reports, not tables: titles above the header, merged
cells, totals underneath, notes at the end. ``import_table`` finds the table,
removes what is not data and returns the frame together with ``decisions``:
what was changed and what the user should check. Nothing is dropped silently.
"""

import csv
import datetime as dt
import io
import math
import re
from dataclasses import asdict, dataclass

import pandas as pd
import python_calamine

from formats import DMY, YMD, describe, parse_number, resolve_context

DELIMITERS = (',', ';', '\t', '|')
ENCODINGS = ('utf-8', 'cp1252', 'cp1254', 'utf-16', 'latin-1')
SNIFF_ROWS = 300
HEADER_SEARCH_ROWS = 50
PREVIEW_ROWS = 40
PREVIEW_COLUMNS = 40

_TOTAL_LABEL = re.compile(
    r'^\W*(?:(?:grand|sub|overall|genel|ara|alt)?[\s-]*(?:totals?|toplam[ıi]?)|sum|summe|gesamt(?:summe)?)\b'
    r'|\b(?:totals?|toplam[ıi]?|summe)\W*$', re.IGNORECASE)
_TOTAL_ONLY = re.compile(r'^\W*(?:(?:grand|sub|overall|genel|ara|alt)?[\s-]*(?:totals?|toplam)|sum|summe|gesamt)\W*$',
                         re.IGNORECASE)
_NOTE = re.compile(r'^\W*(?:source|notes?|generated|printed|exported|kaynak|not|quelle)\b\s*[:.\-]|^\s*[*†]',
                   re.IGNORECASE)


class ImportProblem(ValueError):
    """The file cannot be read; the message is shown to the user."""


@dataclass
class ImportOptions:
    """User choices; the defaults mean "work it out"."""
    delimiter: str = 'auto'       # 'none' for a single column
    encoding: str = 'auto'
    header_row: object = 'auto'   # 'auto', 0 for "no header row", or a 1-based row number
    totals: str = 'drop'          # 'drop' or 'keep'
    fill_merged: bool = True
    decimal: str = 'auto'         # 'auto', 'point' or 'comma'
    date_order: str = 'auto'      # 'auto', 'mdy' or 'dmy'

    def updated(self, changes):
        """A validated copy with ``changes`` applied."""
        allowed = {
            'delimiter': ('auto', 'none') + DELIMITERS, 'encoding': ('auto',) + ENCODINGS,
            'totals': ('drop', 'keep'), 'fill_merged': (True, False),
            'decimal': ('auto', 'point', 'comma'), 'date_order': ('auto', 'mdy', 'dmy'),
        }
        merged = asdict(self)
        for key, value in (changes or {}).items():
            if key == 'header_row':
                if value != 'auto' and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
                    raise ImportProblem('The header row must be a row number, 0 for none, or "auto"')
            elif key not in allowed:
                raise ImportProblem(f'Unknown import setting "{key}"')
            elif value not in allowed[key]:
                raise ImportProblem(f'"{value}" is not a valid choice for {key}')
            merged[key] = value
        return ImportOptions(**merged)


@dataclass
class ImportResult:
    frame: pd.DataFrame
    decisions: list
    settings: dict
    preview: dict
    descriptions: dict
    context: object


# ---------------------------------------------------------------------------
# Files to grids (lists of rows; an empty cell is None)
# ---------------------------------------------------------------------------

def _decode(content, encoding):
    """Text and the encoding used."""
    if encoding != 'auto':
        try:
            return content.decode('utf-8-sig' if encoding == 'utf-8' else encoding), encoding
        except UnicodeDecodeError:
            raise ImportProblem(f'The file cannot be read as {encoding}')
    if content[:2] in (b'\xff\xfe', b'\xfe\xff'):
        return content.decode('utf-16', errors='replace'), 'utf-16'
    try:
        return content.decode('utf-8-sig'), 'utf-8'
    except UnicodeDecodeError:
        pass
    # Turkish and Western files use the same bytes for ı ş ğ and ý þ ð. The
    # latter are Icelandic letters, which come with accented vowels.
    turkish = sum(content.count(bytes([code])) for code in (0xFD, 0xFE, 0xF0, 0xDD, 0xDE, 0xD0))
    icelandic = sum(content.count(bytes([code])) for code in (0xE1, 0xED, 0xF3, 0xFA, 0xE6))
    for candidate in (('cp1254', 'cp1252') if turkish > icelandic else ('cp1252',)):
        try:
            return content.decode(candidate), candidate
        except UnicodeDecodeError:
            continue
    return content.decode('latin-1'), 'latin-1'


def _is_number(value):
    return parse_number(value) is not None or parse_number(value, 'comma') is not None


def sniff_delimiter(text):
    """The delimiter, or None when the file is a single column.

    After CleverCSV: a delimiter is good when it gives rows of one consistent
    width *and* leaves cells that look like values rather than like more rows.
    """
    best, best_score = None, 0.0
    for delimiter in DELIMITERS:
        if delimiter not in text[:200_000]:
            continue
        try:
            rows = [row for _, row in zip(range(SNIFF_ROWS), csv.reader(io.StringIO(text[:2_000_000], newline=''),
                                                                      delimiter=delimiter)) if any(row)]
        except csv.Error:
            continue
        widths = [len(row) for row in rows]
        multi = [width for width in widths if width > 1]
        if not multi:
            continue
        common = max(set(multi), key=lambda width: (multi.count(width) * width, width))
        fitting = [row for row in rows if len(row) == common]
        if delimiter == ',' and len(rows) > 1 and len(rows[0]) == 1 \
                and all(_is_number(','.join(row)) for row in rows[1:]):
            continue  # one column of numbers: "price", "1,5" or "1,234.50"
        if delimiter == ',' and len(rows[0]) == 1 \
                and all(cell[:1] == ' ' for row in rows for cell in row[1:]):
            continue  # one column of names: "name", "Smith, J"
        consistency = len(fitting) / len(rows)
        others = [item for item in DELIMITERS if item not in (delimiter, ',')]
        cells = [cell for row in fitting[:100] for cell in row]
        clean = sum(not any(item in cell for item in others)
                    and (',' not in cell or delimiter == ',' or ' ' in cell or _is_number(cell))
                    for cell in cells) / len(cells)
        score = consistency * clean * (common - 1) / common
        # Prose with commas in some rows is not a table.
        if consistency > 0.5 and score > best_score:
            best, best_score = delimiter, score
    return best


def read_delimited(content, options, extension='.csv'):
    text, encoding = _decode(content, options.encoding)
    if not text.strip():
        raise ImportProblem('The file is empty')
    delimiter = options.delimiter
    if delimiter == 'auto':
        delimiter = '\t' if extension == '.tsv' else sniff_delimiter(text)
    elif delimiter == 'none':
        delimiter = None
    csv.field_size_limit(10_000_000)
    try:
        # With one column, split on a character that cannot occur.
        reader = csv.reader(io.StringIO(text, newline=''), delimiter=delimiter or '\x1f')
        grid = [[cell if cell.strip() else None for cell in row] for row in reader]
    except csv.Error as exc:
        raise ImportProblem(f'Could not read the file: {exc}')
    return grid, delimiter, encoding


def _excel_cell(value):
    if isinstance(value, str):
        return value if value and not value.isspace() else None
    if isinstance(value, float):
        return None if math.isnan(value) else int(value) if value.is_integer() and abs(value) < 1e15 else value
    if isinstance(value, dt.date) and not isinstance(value, dt.datetime):
        return dt.datetime(value.year, value.month, value.day)
    return value


def open_workbook(content):
    try:
        return python_calamine.load_workbook(io.BytesIO(content))
    except python_calamine.PasswordError:
        raise ImportProblem('The workbook is protected with a password')
    except Exception as exc:
        raise ImportProblem(f'Could not read the Excel file: {exc}')


def read_sheet(book, sheet):
    """Rows of a sheet and its merged ranges as (top, left, bottom, right)."""
    try:
        source = book.get_sheet_by_name(sheet)
        grid = [[_excel_cell(value) for value in row] for row in source.to_python(skip_empty_area=False)]
        merged = [(top, left, bottom, right)
                  for (top, left), (bottom, right) in (source.merged_cell_ranges or [])]
    except Exception as exc:
        raise ImportProblem(f'Could not read sheet "{sheet}": {exc}')
    return grid, merged


# ---------------------------------------------------------------------------
# Finding the table
# ---------------------------------------------------------------------------

def _filled(row):
    return len(row) - row.count(None)


def _is_value(cell):
    """Whether a cell looks like data rather than like a column name."""
    if isinstance(cell, str):
        text = cell.strip()
        return _is_number(text) or bool(YMD.match(text) or DMY.match(text)) \
            or text.lower() in ('true', 'false')
    return cell is not None


def _is_period(cell):
    """Years and dates are data, but also common names for columns."""
    if isinstance(cell, dt.datetime):
        return True
    text = str(cell).strip()
    return bool(re.fullmatch(r'(?:19|20)\d{2}', text) or YMD.match(text) or DMY.match(text))


def _looks_like_header(row):
    cells = [cell for cell in row if cell is not None]
    if not cells or not any(isinstance(cell, str) and not _is_value(cell) for cell in cells):
        return False
    return all(not _is_value(cell) or _is_period(cell) for cell in cells)


def find_header(grid):
    """Index of the header row, or None when the table has no header."""
    counts = [_filled(row) for row in grid[:HEADER_SEARCH_ROWS + SNIFF_ROWS]]
    present = [count for count in counts if count]
    if not present:
        return None
    typical = max(set(present), key=lambda count: (count * present.count(count), count))
    enough = max(1, math.ceil(0.6 * typical))
    first = next((i for i, count in enumerate(counts[:HEADER_SEARCH_ROWS]) if count >= enough), None)
    if first is None:
        return next(i for i, count in enumerate(counts) if count)
    if _looks_like_header(grid[first]):
        return first
    if first and counts[first - 1] >= 2 and _looks_like_header(grid[first - 1]):
        return first - 1  # a header with some names missing
    below = next((row for row in grid[first + 1:first + 10] if _filled(row) >= enough), None)
    if below is None:
        return first
    repeats = any(_is_value(cell) and not _is_period(cell) and _is_value(under)
                  for cell, under in zip(grid[first], below))
    periods = all(_is_value(cell) for cell in grid[first] if cell is not None)
    return None if repeats or periods else first


def _name(cell):
    if cell is None:
        return ''
    if isinstance(cell, dt.datetime):
        return cell.strftime('%Y-%m-%d')
    return re.sub(r'\s+', ' ', str(cell)).strip()


def _column_names(grid, header, merged):
    """Column names and the index of the first data row.

    A header over two rows ("Q1" merged above "Jan", "Feb") gives "Q1 Jan".
    """
    names = [_name(cell) for cell in grid[header]]
    across = {}
    for top, left, bottom, right in merged:
        if right > left:
            across.setdefault(top, []).append((left, min(right, len(names) - 1), bottom))

    def spread(row):
        labels = [''] * len(names)
        for left, right, bottom in across.get(row, []):
            if bottom == row:
                labels[left:right + 1] = [_name(grid[row][left])] * (right + 1 - left)
        return labels

    below = grid[header + 1] if header + 1 < len(grid) else None
    groups = spread(header)
    if any(groups) and below and _looks_like_header(below) \
            and all(below[i] is not None for i, group in enumerate(groups) if group):
        joined = [f'{group} {_name(cell)}'.strip() if group else (name or _name(cell))
                  for group, name, cell in zip(groups, names, below)]
        return joined, header + 2, True
    if header:
        groups = spread(header - 1)
        if any(groups) and sum(bool(group) for group in groups) < sum(bool(name) for name in names) + 1 \
                and len({group for group in groups if group}) > 1:
            above = [_name(cell) for cell in grid[header - 1]]
            return [f'{group} {name}'.strip() if group else (name or upper)
                    for group, name, upper in zip(groups, names, above)], header + 1, True
    return names, header + 1, False


def _rows_text(numbers, limit=5):
    shown = ', '.join(str(number) for number in numbers[:limit])
    return f'row{"s" if len(numbers) > 1 else ""} {shown}' + (' …' if len(numbers) > limit else '')


def _count(number, noun):
    return f'{number:,} {noun}{"" if number == 1 else "s"}'


def _find_totals(rows, decimal):
    """Find the rows labelled as totals that add up: ``(confirmed, doubtful, unclear)``.

    A label alone is not enough ("Total" is also a company), so a row counts
    as a total only if one of its numbers is the sum of the rows above it and
    none contradicts that. A total row can also hold an average or a percentage
    (between the smallest and largest value above it), a sum that was rounded
    separately (within 1%) or the number of rows; those are no contradiction.
    ``doubtful`` is the part of ``confirmed`` that rests on a single sum next
    to such a number; ``unclear`` rows do not add up.
    """
    known = {}

    def label(row):
        text = row[0] if row[0] is not None else next(cell for cell in row if cell is not None)
        if text not in known:
            known[text] = isinstance(text, str) and _TOTAL_LABEL.search(text) is not None
        return known[text]

    candidates = {i for i, (_, row) in enumerate(rows) if label(row)}
    if not candidates:
        return [], [], []

    def number(cell):
        if isinstance(cell, bool) or cell is None:
            return None
        if isinstance(cell, (int, float)):
            return float(cell)
        return parse_number(cell, decimal) if isinstance(cell, str) else None

    width = len(rows[0][1])

    class Above:
        """Sum, smallest and largest value of every column so far."""
        def __init__(self):
            self.rows = 0
            self.sums, self.low, self.high = [0.0] * width, [math.inf] * width, [-math.inf] * width

        def add(self, values):
            self.rows += 1
            for c, value in enumerate(values):
                if value is not None:
                    self.sums[c] += value
                    self.low[c] = min(self.low[c], value)
                    self.high[c] = max(self.high[c], value)

        def evidence(self, values):
            """How many numbers are sums and how many can be explained otherwise; None if one is neither."""
            matching = explained = 0
            for value, total, low, high in zip(values, self.sums, self.low, self.high):
                if value is None:
                    continue
                margin = max(0.011, 1e-6 * abs(value))
                if abs(value - total) <= margin:
                    matching += value != 0
                elif low - margin <= value <= high + margin or value == self.rows \
                        or abs(value - total) <= 0.01 * abs(total):
                    explained += 1
                else:
                    return None
            return (matching, explained) if matching else None

    overall, section = Above(), Above()
    has_numbers = any(number(cell) is not None for _, row in rows[:100] for cell in row)
    confirmed, doubtful, unclear, seen = [], [], [], 0
    for i, (_, row) in enumerate(rows):
        values = [number(cell) for cell in row]
        if i in candidates and seen and has_numbers and _filled(row) == 1 \
                and _TOTAL_ONLY.match(str(next(cell for cell in row if cell is not None))):
            confirmed.append(i)  # a label without numbers, such as a formula that was never calculated
            continue
        if i in candidates and seen:
            found = [e for e in (overall.evidence(values), section.evidence(values)) if e]
            if found:
                confirmed.append(i)
                if all(matching == 1 and explained for matching, explained in found):
                    doubtful.append(i)
                section = Above()
                continue
        if i in candidates:
            unclear.append(i)
        seen += 1
        overall.add(values)
        section.add(values)
    return confirmed, doubtful, unclear


def import_table(grid, merged=(), options=None, delimiter=None, encoding=None):
    options = options or ImportOptions()
    decisions = []

    def note(level, kind, message, **extra):
        decisions.append({'level': level, 'kind': kind, 'message': message, **extra})

    width = max((len(row) for row in grid), default=0)
    if not width or not any(_filled(row) for row in grid):
        raise ImportProblem('has no columns')
    for row in grid:
        if len(row) < width:
            row.extend([None] * (width - len(row)))
    preview_rows = [[_name(cell)[:80] for cell in row[:PREVIEW_COLUMNS]] for row in grid[:PREVIEW_ROWS]]

    # -- header
    if options.header_row == 'auto':
        header = find_header(grid)
        if header is None:
            note('check', 'no_header', 'No header row was found, so the columns are called "Column 1", "Column 2", …')
    elif options.header_row == 0:
        header = None
    else:
        header = options.header_row - 1
        if header >= len(grid):
            raise ImportProblem(f'The sheet has only {len(grid)} rows')

    header_rows = []
    if header is None:
        names = [''] * width
        start = next(i for i, row in enumerate(grid) if _filled(row))
    else:
        names, start, two_level = _column_names(grid, header, merged)
        header_rows = [grid[header]] + ([grid[start - 1]] if start - 1 != header else [])
        if two_level:
            note('info', 'two_level_header', 'The header covers two rows; both are in the column names')
        above = [i + 1 for i, row in enumerate(grid[:header]) if _filled(row)
                 and not (two_level and start == header + 1 and i == header - 1)]
        if above:
            note('info', 'title_rows', f'Skipped {_count(len(above), "row")} above the header '
                 f'({_rows_text(above)}); the header is row {header + 1}', rows=above[:50])

    # -- rows
    rows, blank = [], 0
    repeated = []
    for i in range(start, len(grid)):
        row = grid[i]
        if row.count(None) == width:
            blank += 1
            continue
        if header_rows and row[0] == header_rows[0][0] and row == header_rows[0]:
            repeated.append(i + 1)
            continue
        rows.append((i, row))
    if repeated:
        note('info', 'repeated_header', f'Skipped {_count(len(repeated), "repeated header row")} '
             f'({_rows_text(repeated)})', rows=repeated[:50])

    # -- merged cells: only the first cell holds the value
    filled, numeric_merges = 0, 0
    if options.fill_merged:
        for top, left, bottom, right in merged:
            if bottom <= top or top < start or left >= width:
                continue
            value = grid[top][left]
            if value is None:
                continue
            if _is_value(value) and not _is_period(value):
                numeric_merges += 1  # repeating an amount would count it several times
                continue
            for r in range(top + 1, min(bottom + 1, len(grid))):
                if grid[r].count(None) < width:
                    grid[r][left] = value
            filled += 1
    if filled:
        note('info', 'merged_filled', f'Repeated the value of {_count(filled, "merged cell")} on every row it covers')
    if numeric_merges:
        note('check', 'merged_numbers', f'{_count(numeric_merges, "merged cell")} with a number '
             'kept only on the first row, so amounts are not counted twice')

    # -- notes under the table
    notes = []
    typical = sum(bool(name) for name in names) or width
    while typical >= 3 and len(rows) > 1:
        i, row = rows[-1]
        text = next(cell for cell in row if cell is not None)
        if _filled(row) != 1 or not isinstance(text, str) or _TOTAL_LABEL.search(text) \
                or not (_NOTE.match(text) or grid[i - 1].count(None) == width
                        or (notes and notes[-1] == i + 2)):
            break
        notes.append(i + 1)
        rows.pop()
    if notes:
        note('info', 'notes', f'Skipped {_count(len(notes), "note")} under the table ({_rows_text(notes[::-1])})',
             rows=notes[::-1][:50])

    # -- columns
    columns = list(zip(*(row for _, row in rows))) if rows else [()] * width
    keep = [c for c in range(width) if names[c] or any(value is not None for value in columns[c])]
    unnamed = [c for c in keep if not names[c]]
    if header is not None and unnamed:
        extra = [c for c in unnamed if c > max((i for i, name in enumerate(names) if name), default=0)]
        if extra and delimiter:
            first = next(i for i, row in rows if any(row[c] is not None for c in extra))
            note('check', 'extra_values', f'Some rows have more values than the header (first: row {first + 1}); '
                 'the extra values are in unnamed columns')

    text_columns = {c: describe(pd.Series(columns[c], dtype=object)) for c in keep
                    if any(isinstance(value, str) for value in columns[c])}
    context = resolve_context(text_columns.values(), delimiter, options.decimal, options.date_order)

    # -- totals
    totals, doubtful, unclear = _find_totals(rows, context.decimal) if rows else ([], [], [])
    numbers, doubtful, unclear = ([rows[i][0] + 1 for i in found] for found in (totals, doubtful, unclear))
    if totals and options.totals == 'drop':
        skip = set(totals)
        rows = [item for i, item in enumerate(rows) if i not in skip]
        columns = list(zip(*(row for _, row in rows)))
        note('info', 'totals', f'Left out {_count(len(totals), "total row")} ({_rows_text(numbers)}), '
             'so totals are not counted as data', rows=numbers[:50])
        if doubtful:
            note('check', 'totals_doubtful', f'{_rows_text(doubtful).capitalize()} left out as a total because one '
                 'number is the sum of the rows above, but another is not. If this is data, untick '
                 '"Leave out total rows"', rows=doubtful[:50])
        text_columns = {c: describe(pd.Series(columns[c], dtype=object)) for c in keep
                        if any(isinstance(value, str) for value in columns[c])}
    elif totals:
        note('check', 'totals_kept', f'{_count(len(totals), "total row")} ({_rows_text(numbers)}) '
             'counted as data', rows=numbers[:50])
    if unclear and options.totals == 'drop':
        note('check', 'totals_unclear', f'{_rows_text(unclear).capitalize()} may be a total, but the numbers do not '
             'add up to the rows above, so it is kept as data', rows=unclear[:50])

    frame = pd.DataFrame({c: _typed(columns[c]) for c in keep}, index=range(len(rows)))
    frame.columns = [names[c] for c in keep]

    if encoding == 'cp1254' and options.encoding == 'auto':
        note('check', 'encoding', 'Read as Turkish text (Windows-1254); change the encoding if letters look wrong')

    return ImportResult(
        frame=frame, decisions=decisions,
        settings={**asdict(options), 'found': {
            'delimiter': delimiter, 'encoding': encoding,
            'header_row': 0 if header is None else header + 1,
            'decimal': context.decimal, 'date_order': context.date_order}},
        preview={'rows': preview_rows, 'total_rows': len(grid), 'total_columns': width},
        descriptions={position: text_columns[c] for position, c in enumerate(keep) if c in text_columns},
        context=context)


def _typed(values):
    """Column values as a Series: native types where all agree, else objects."""
    if any(isinstance(value, str) for value in values):
        return pd.Series(list(values), dtype=object)
    series = pd.Series(list(values), dtype=None if any(value is not None for value in values) else object)
    return series.astype('datetime64[ns]') if pd.api.types.is_datetime64_any_dtype(series) else series


# ---------------------------------------------------------------------------
# What to tell the user about column values
# ---------------------------------------------------------------------------

def column_notes(description, context):
    """``[(level, kind)]`` for one column, given how it was read."""
    notes = []
    if description.kind == 'identifier':
        notes.append(('info', 'leading_zeros' if description.reason == 'leading zeros' else 'long_numbers'))
    elif description.kind == 'text' and description.reason:
        notes.append(('check', {'several currencies': 'mixed_currency',
                                'day-first and month-first dates mixed': 'mixed_dates'}
                      .get(description.reason, 'mixed_percent')))
    elif description.kind == 'number':
        if description.decimal == 'either':
            # "1,234" is rarely anything but thousands; "1.234" is a real question.
            likely = context.decimal == 'point' and ',' in description.example
            notes.append(('info' if likely else 'check', f'ambiguous_number_{context.decimal}'))
        elif description.decimal == 'comma':
            notes.append(('info', 'decimal_comma'))
        if description.percent:
            notes.append(('info', 'percent'))
        if description.currencies:
            notes.append(('info', 'currency'))
    elif description.kind == 'date':
        if description.date_order == 'either':
            notes.append(('check', f'ambiguous_date_{context.date_order}'))
        elif description.date_order == 'dmy':
            notes.append(('info', 'day_first'))
    if description.soft_missing and description.kind in ('number', 'date'):
        notes.append(('info', 'soft_missing'))
    return notes


NOTE_TEXT = {
    'leading_zeros': 'Kept as text because of leading zeros: {columns}',
    'long_numbers': 'Kept as text because the numbers are too long to store exactly: {columns}',
    'mixed_currency': 'Kept as text because it mixes currencies: {columns}',
    'mixed_percent': 'Kept as text because only some values have a % sign: {columns}',
    'mixed_dates': 'Kept as text because it mixes day-first and month-first dates: {columns}',
    'ambiguous_number_point': '"{example}" in {columns} was read as {value}; it could also be {other}',
    'ambiguous_number_comma': '"{example}" in {columns} was read as {value}; it could also be {other}',
    'decimal_comma': 'Read with a decimal comma (1.234,5 = 1234.5): {columns}',
    'percent': 'Percentages read as fractions (5% = 0.05): {columns}',
    'currency': 'Currency signs removed so the amounts are numbers: {columns}',
    'ambiguous_date_mdy': '"{example}" in {columns} was read as month/day ({value}); it could also be day/month',
    'ambiguous_date_dmy': '"{example}" in {columns} was read as day/month ({value}); it could also be month/day',
    'day_first': 'Dates read as day-first: {columns}',
    'unreadable_dates': 'Some values are not valid dates and are now missing: {columns}',
    'soft_missing': 'Entries such as "NA" or "-" read as missing: {columns}',
}

