"""Putting labels in the order people expect: months, weekdays, numbers."""

import re

_MONTHS = (
    'january february march april may june july august september october november december',
    'jan feb mar apr may jun jul aug sep oct nov dec',
    'januar februar märz april mai juni juli august september oktober november dezember',
    'ocak şubat mart nisan mayıs haziran temmuz ağustos eylül ekim kasım aralık',
    'oca şub mar nis may haz tem ağu eyl eki kas ara',
)
_DAYS = (
    'monday tuesday wednesday thursday friday saturday sunday',
    'mon tue wed thu fri sat sun',
    'montag dienstag mittwoch donnerstag freitag samstag sonntag',
    'pazartesi salı çarşamba perşembe cuma cumartesi pazar',
)
_CYCLES = [{name: i for i, name in enumerate(names.split())} for names in _MONTHS + _DAYS]
_MONTH_EXTRA = {'sept': 8}


def natural_order(labels):
    """``labels`` sorted by calendar or by number, or None if they have no such order."""
    labels = list(labels)
    if len(labels) < 2:
        return None
    keys = {label: str(label).strip().rstrip('.').replace('İ', 'i').lower() for label in labels}
    for cycle in _CYCLES:
        places = {label: cycle.get(key, _MONTH_EXTRA.get(key) if 'jan' in cycle else None)
                  for label, key in keys.items()}
        if None not in places.values():
            return sorted(labels, key=lambda label: (places[label], str(label)))
    if all(re.fullmatch(r'-?\d+(?:\.\d+)?', key) for key in keys.values()):
        return sorted(labels, key=lambda label: (float(keys[label]), str(label)))
    if all(re.fullmatch(r'(?:\d{4}[ -]?)?q[1-4]', key) for key in keys.values()):
        return sorted(labels, key=lambda label: keys[label])
    return None


def sort_labels(labels):
    """Natural order where there is one, else alphabetical."""
    return natural_order(labels) or sorted(labels, key=lambda label: (str(label).casefold(), str(label)))
