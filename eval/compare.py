"""Decide whether a query's result rows match the expected answer.

A result is correct when every expected column appears among the actual columns (names
may differ, extra columns are allowed) with the same number of rows and matching values.
Row order matters only for questions marked "ordered".
"""

from __future__ import annotations

import calendar
import re
from itertools import product

TRUE_LABELS = {"true", "yes", "y", "1", "churned"}
FALSE_LABELS = {"false", "no", "n", "0", "retained", "not churned", "active", "stayed"}


def values_match(expected: object, actual: object) -> bool:
    if expected is None or actual is None:
        return expected is None and actual is None
    if isinstance(expected, bool):
        label = str(actual).strip().lower()
        return label in (TRUE_LABELS if expected else FALSE_LABELS)
    if isinstance(expected, (int, float)):
        if isinstance(actual, bool):
            return False
        try:
            number = float(actual)
        except (TypeError, ValueError):
            return False
        if isinstance(expected, int):
            return abs(number - expected) < 1e-6
        # Allow rounding to one decimal for large values, two for fractions.
        tolerance = 0.051 if abs(expected) >= 1 else 0.0051
        return abs(number - expected) <= tolerance
    month = re.fullmatch(r"(\d{4})-(\d{2})-01", str(expected))
    if month:
        year, number = month.group(1), int(month.group(2))
        accepted = {
            str(expected), f"{year}-{number:02d}", str(number),
            calendar.month_name[number].lower(), calendar.month_abbr[number].lower(),
            f"{calendar.month_name[number].lower()} {year}", f"{calendar.month_abbr[number].lower()} {year}",
        }  # fmt: skip
        return str(actual).strip().lower() in accepted
    return str(expected).strip().casefold() == str(actual).strip().casefold()


def _rows_match(expected: list[list], actual: list[list], ordered: bool) -> bool:
    def same(a: list, b: list) -> bool:
        return all(values_match(x, y) for x, y in zip(a, b))

    if ordered:
        return all(same(e, a) for e, a in zip(expected, actual))
    unused = list(actual)
    for row in expected:
        found = next((i for i, candidate in enumerate(unused) if same(row, candidate)), None)
        if found is None:
            return False
        unused.pop(found)
    return True


def results_match(expected: list[list], actual: list[list], ordered: bool = False) -> bool:
    if len(expected) != len(actual):
        return False
    if not expected:
        return True
    width, actual_width = len(expected[0]), len(actual[0])
    candidates = []
    for column in range(width):
        wanted = [[row[column]] for row in expected]
        options = [k for k in range(actual_width) if _rows_match(wanted, [[row[k]] for row in actual], ordered)]
        if not options:
            return False
        candidates.append(options)
    for mapping in product(*candidates):
        if len(set(mapping)) == width and _rows_match(expected, [[row[k] for k in mapping] for row in actual], ordered):
            return True
    return False
