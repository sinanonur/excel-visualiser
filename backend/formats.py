"""Reading numbers and dates that arrive as text.

A CSV cell, and any text cell in a workbook, is only characters. Whether
``1.234`` means 1.234 or 1234, and whether ``05/01/2024`` is in January or in
May, depends on where the file comes from. ``describe`` looks at a whole column
and reports what its values can mean; ``Context`` holds the reading chosen for
the file; ``parse_numbers`` and ``parse_dates`` apply it.

The rule throughout: when values allow only one reading, use it. When they
allow two, pick the likelier one *and say so* (``ambiguous``), so the user can
correct it. Never turn an identifier (``00729``) into a number.
"""

import math
import re
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

# Always missing, whatever the column holds.
MISSING_TOKENS = {
    '', '#n/a', '#n/a n/a', '#na', 'n/a', 'nan', '-nan', 'null', '<na>', '#null!', '#ref!',
    '#div/0!', '#value!', '#name?', '#num!', '-1.#ind', '1.#ind', '-1.#qnan', '1.#qnan',
}
# Missing only among numbers or dates: "NA" is also Namibia's country code.
SOFT_MISSING_TOKENS = MISSING_TOKENS | {'na', 'none', '-', '--', '–', '—'}

_INFINITE = {'inf', '+inf', '-inf', 'infinity', '-infinity'}

# JavaScript, Excel and float64 all stop being exact at about 16 digits.
MAX_EXACT_DIGITS = 15

_CURRENCY = r'US\$|[$€£¥₺₹₽]|(?:USD|EUR|GBP|TRY|TL|CHF|JPY|CAD|AUD|SEK|NOK|DKK|PLN)(?![A-Za-z])'
_NUMBER = re.compile(
    r"^(?P<open>\()?\s*(?P<sign>[+\-−])?\s*(?P<pre>" + _CURRENCY + r")?\s*(?P<sign2>[\-−])?\s*"
    r"(?P<core>\d[\d.,'’ \u00a0\u202f]*|[.,]\d+)(?P<exp>[eE][+\-]?\d+)?"
    r"\s*(?P<post>" + _CURRENCY + r")?\s*(?P<pct>%)?\s*(?P<trail>[\-−])?(?P<close>\))?$",
    re.IGNORECASE)
_SPACE = r"[ '’\u00a0\u202f]"
_POINT = re.compile(
    r'(?:[1-9]\d{0,2}(?:,\d{3})+|[1-9]\d?(?:,\d{2})+,\d{3}|[1-9]\d{0,2}(?:' + _SPACE + r'\d{3})+|\d+)'
    r'(?:\.\d*)?|\.\d+')
_COMMA = re.compile(
    r'(?:[1-9]\d{0,2}(?:\.\d{3})+|[1-9]\d{0,2}(?:' + _SPACE + r'\d{3})+|\d+)(?:,\d*)?|,\d+')
_GROUPING = re.compile(_SPACE)

_TIME = r'(?:[T,\s]+\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?\s*(?:[AaPp][Mm])?\s*(?:Z|[+-]\d{2}:?\d{2})?)?'
YMD = re.compile(r'^\s*\d{4}([-/.])\d{1,2}\1\d{1,2}' + _TIME + r'\s*$')
DMY = re.compile(r'^\s*(\d{1,2})([-/.])(\d{1,2})\2(\d{4}|\d{2})' + _TIME + r'\s*$')

SAMPLE = 200


@dataclass
class Context:
    """How ambiguous values in this file are read."""
    decimal: str = 'point'     # 'point' (1,234.5) or 'comma' (1.234,5)
    date_order: str = 'mdy'    # 'mdy' or 'dmy'


@dataclass
class Description:
    """What the text in one column can mean."""
    kind: str = 'text'         # 'number', 'date', 'boolean', 'identifier' or 'text'
    decimal: str = None        # numbers: 'point', 'comma', 'either' or None (no separators)
    date_order: str = None     # dates: 'mdy', 'dmy', 'either' or None (no doubt)
    dotted: bool = False       # dates written 31.12.2024
    percent: bool = False
    currencies: set = field(default_factory=set)
    soft_missing: list = field(default_factory=list)   # tokens such as "NA" read as missing
    reason: str = None         # why a number- or date-like column stays text
    example: str = None


# ---------------------------------------------------------------------------
# Numbers
# ---------------------------------------------------------------------------

def _match_number(text):
    match = _NUMBER.match(text)
    if not match or bool(match['open']) != bool(match['close']):
        return None
    return match


def _fits(core, decimal):
    return (_POINT if decimal == 'point' else _COMMA).fullmatch(core.rstrip()) is not None


def _value_of(core, decimal):
    text = _GROUPING.sub('', core)
    text = text.replace(',', '') if decimal == 'point' else text.replace('.', '').replace(',', '.')
    return int(text) if text.isdigit() else float(text)


def parse_number(text, decimal='point'):
    """One text cell as a number, or None. ``5%`` is 0.05, ``(12)`` is -12."""
    if str(text).strip().lower() in _INFINITE:
        return -math.inf if '-' in str(text) else math.inf
    match = _match_number(str(text).strip())
    if not match:
        return None
    core = match['core']
    if not _fits(core, decimal):
        return None
    value = _value_of(core, decimal)
    if match['exp']:
        value = float(f'{value}{match["exp"]}')
    if match['pct']:
        value = round(value / 100, 12)
    negative = sum(part is not None and part != '+'
                   for part in (match['open'], match['sign'], match['sign2'], match['trail']))
    return -value if negative % 2 else value


def _describe_numbers(values):
    """Description if every string in ``values`` can be a number, else None."""
    values = [value for value in values if value.lower() not in _INFINITE]
    if not values:
        return Description('number')
    joined = '\n'.join(values)
    if re.search(r'(?m)^(?:0\d+|\+?\d{%d,}|\+\d{8,})$' % (MAX_EXACT_DIGITS + 1), joined) \
            and re.fullmatch(r'(?:\+?\d+(?:\n|$))+', joined):
        leading = re.search(r'(?m)^0\d+$', joined)
        found = leading or re.search(r'(?m)^(?:\+\d{8,}|\d{%d,})$' % (MAX_EXACT_DIGITS + 1), joined)
        return Description('identifier', reason='leading zeros' if leading else 'long number',
                           example=found.group() if found else None)

    # Fast path: plain 12, -3.5, 1e6. Only values that all look like 1.234 are in doubt.
    if re.fullmatch(r'(?:[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?(?:\n|$))+', joined):
        if '.' not in joined:
            return Description('number')
        if re.search(r'(?m)^[+-]?(?:0\d*\.|\d{4,}\.|\d+\.(?!\d{3}$))', joined):
            return Description('number', decimal='point')

    point = comma = True
    differ = None
    percents, plain, currencies = 0, 0, set()
    for value in values:
        match = _match_number(value)
        if not match:
            return None
        core = match['core']
        point = point and _fits(core, 'point')
        comma = comma and _fits(core, 'comma')
        if not (point or comma):
            return None
        if point and comma and differ is None \
                and _value_of(core, 'point') != _value_of(core, 'comma'):
            differ = value
        for symbol in (match['pre'], match['post']):
            if symbol:
                currencies.add({'TL': 'TRY', '₺': 'TRY', '€': 'EUR', '£': 'GBP', 'US$': 'USD',
                                '$': 'USD'}.get(symbol.upper(), symbol.upper()))
        if match['pct']:
            percents += 1
        elif core.strip() != '0':
            plain += 1
    if len(currencies) > 1:
        return Description('text', currencies=currencies, reason='several currencies')
    if percents and plain:
        return Description('text', reason='some values have % and some do not')
    decimal = 'either' if point and comma and differ else None
    if decimal and currencies:
        # Money has two decimals or none, so "$1,153" and "1.153 €" are thousands.
        decimal = 'comma' if '.' in differ else 'point'
    if point != comma:
        decimal = 'point' if point else 'comma'
    return Description('number', decimal=decimal, percent=bool(percents), currencies=currencies,
                       example=differ if decimal == 'either' else None)


def is_missing_text(value):
    return isinstance(value, str) and value.strip().lower() in SOFT_MISSING_TOKENS


def clean_text(series):
    """A text column with "#N/A", "null" and the like turned into missing."""
    if series.dtype != object:
        return series.copy()
    try:
        found = [value for value in series.dropna().unique()
                 if isinstance(value, str) and value.strip().lower() in MISSING_TOKENS]
    except TypeError:  # unhashable cell values
        return series.copy()
    return series.where(~series.isin(found), None) if found else series.copy()


def parse_numbers(series, context=None):
    """Text (or mixed) column -> numbers; what cannot be read becomes missing.

    The column's own evidence wins over ``context``, which only settles doubt.
    """
    context = context or Context()
    if pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series):
        return series
    if context.decimal == 'point':
        plain = pd.to_numeric(series, errors='coerce')
        if plain.notna().sum() == series.notna().sum():
            return plain  # the usual case: 12, -3.5, 1e6
    present = list({value.strip() for value in series.dropna().unique() if isinstance(value, str)})
    present = [value for value in present if value.lower() not in SOFT_MISSING_TOKENS]
    decimal = context.decimal
    found = _describe_numbers(present)
    if found and found.decimal in ('point', 'comma'):
        decimal = found.decimal
    elif not found or found.kind != 'number':  # some values are not numbers: read as many as possible
        readable = {style: sum(parse_number(value, style) is not None for value in present)
                    for style in ('point', 'comma')}
        if readable['point'] != readable['comma']:
            decimal = max(readable, key=readable.get)
    lookup = {value: parse_number(value, decimal) for value in present}

    def convert(value):
        if isinstance(value, str):
            return lookup.get(value.strip())
        if isinstance(value, (bool, np.bool_)):
            return float(value)
        return value if isinstance(value, (int, float, np.integer, np.floating)) else None

    return pd.to_numeric(pd.Series([convert(value) for value in series], index=series.index, dtype=object),
                         errors='coerce')


# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------

def _describe_dates(values):
    """Description if (nearly) every string is a numeric date, else None."""
    first_big = second_big = unequal = dotted = short = 0
    example, matched = None, 0
    for value in values:
        match = DMY.match(value)
        if match:
            matched += 1
            first, second = int(match[1]), int(match[3])
            dotted += match[2] == '.'
            first_big += first > 12
            second_big += second > 12
            if first != second and first <= 12 and second <= 12:
                unequal += 1
                example = example or value
            short += 1
        elif YMD.match(value):
            matched += 1
    if matched < 0.95 * len(values):
        return None
    if first_big and second_big:
        return Description('text', reason='day-first and month-first dates mixed', example=example)
    if not short:
        return Description('date')
    if first_big or second_big:
        return Description('date', date_order='dmy' if first_big else 'mdy')
    if dotted == short:
        return Description('date', date_order='dmy', dotted=True)
    return Description('date', date_order='either' if unequal else None, example=example)


def parse_dates(series, context=None):
    """Text dates -> datetimes. The column's own day/month order wins over ``context``."""
    first = series.dropna().head(1).tolist()
    if first and isinstance(first[0], str) and YMD.match(first[0]) and '-' in first[0]:
        parsed = pd.to_datetime(series, format='ISO8601', errors='coerce', utc=True)
        if parsed.notna().sum() == series.notna().sum():
            return parsed.dt.tz_localize(None).astype('datetime64[ns]')
    found = _describe_dates([value.strip() for value in series.dropna().unique() if isinstance(value, str)] or [''])
    order = found.date_order if found and found.date_order in ('mdy', 'dmy') else (context or Context()).date_order
    text = series.map(lambda value: value.strip() if isinstance(value, str) else value)
    strings = text.map(lambda value: isinstance(value, str))
    result = pd.Series(pd.NaT, index=series.index, dtype='datetime64[ns]')
    short = strings & text.where(strings, '').astype(str).str.match(DMY)
    for mask, day_first in ((short, order == 'dmy'), (~short & text.notna(), False)):
        if mask.any():
            result[mask] = _parse_date_group(text[mask], day_first)
    return result


def _parse_date_group(text, day_first):
    if text.map(lambda value: isinstance(value, str)).all():
        head = DMY.match(text.iloc[0])
        layout = None
        if head:
            sep, year = head[2], '%Y' if len(head[4]) == 4 else '%y'
            layout = (f'%d{sep}%m{sep}{year}' if day_first else f'%m{sep}%d{sep}{year}')
        elif re.fullmatch(r'\d{4}-\d{1,2}-\d{1,2}', text.iloc[0]):
            layout = '%Y-%m-%d'
        if layout:
            parsed = pd.to_datetime(text, format=layout, errors='coerce')
            if parsed.notna().all():
                return parsed
    parsed = pd.to_datetime(text, format='mixed', dayfirst=day_first, errors='coerce', utc=True)
    return parsed.dt.tz_localize(None).astype('datetime64[ns]')


# ---------------------------------------------------------------------------
# Whole columns
# ---------------------------------------------------------------------------

def describe(series):
    """What a column of text (possibly mixed with real numbers or dates) holds."""
    present = series.dropna()
    texts = [value.strip() for value in present.unique() if isinstance(value, str)]
    others = [value for value in present.head(SAMPLE) if not isinstance(value, str)]
    values = [value for value in texts if value.lower() not in SOFT_MISSING_TOKENS]
    soft = sorted({value for value in texts
                   if value.lower() in SOFT_MISSING_TOKENS and value.lower() not in MISSING_TOKENS})
    if not texts:
        return Description('text')

    number_like = all(isinstance(value, (int, float, np.integer, np.floating))
                      and not isinstance(value, (bool, np.bool_)) for value in others)
    date_like = all(hasattr(value, 'year') for value in others)

    if not values:
        return Description('number' if others and number_like else 'date' if others and date_like else 'text',
                           soft_missing=soft)
    if not others and all(value.lower() in ('true', 'false') for value in values[:4]) \
            and {value.lower() for value in values} <= {'true', 'false'}:
        return Description('boolean', soft_missing=soft)

    found = None
    sample = values[:SAMPLE]
    if number_like and _describe_numbers(sample) is not None:
        found = _describe_numbers(values)
    if found is None and date_like and _describe_dates(sample) is not None:
        found = _describe_dates(values)
    if found is None:
        return Description('text')
    found.soft_missing = soft
    return found


def resolve_context(descriptions, delimiter=None, decimal='auto', date_order='auto'):
    """Choose the reading for ambiguous values from the rest of the file.

    Evidence, strongest first: the user's choice; columns in the same file that
    allow only one reading; a semicolon-separated file, which spreadsheet
    programs write where the comma is the decimal sign.
    """
    found = list(descriptions)
    if decimal not in ('point', 'comma'):
        votes = [item.decimal for item in found if item.decimal in ('point', 'comma')]
        point, comma = votes.count('point'), votes.count('comma')
        decimal = 'comma' if comma > point or (not votes and delimiter == ';') else 'point'
    if date_order not in ('mdy', 'dmy'):
        votes = [item.date_order for item in found if item.date_order in ('mdy', 'dmy')]
        month, day = votes.count('mdy'), votes.count('dmy')
        date_order = 'dmy' if day > month or (not votes and decimal == 'comma') else 'mdy'
    return Context(decimal, date_order)
