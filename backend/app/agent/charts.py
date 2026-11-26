"""Pick a chart from the shape of the result (no LLM involved)."""

from __future__ import annotations

import re

from app.agent.executor import QueryResult

NUMERIC = re.compile(r"^(U?(TINY|SMALL|BIG|HUGE)INT|U?INTEGER|DOUBLE|FLOAT|DECIMAL)")
TEMPORAL = re.compile(r"^(DATE|TIMESTAMP)")
TIME_NAME = re.compile(r"(^|_)(year|month|quarter|week|day|date)$")
ID_NAME = re.compile(r"(^|_)id$")
NOT_ADDITIVE = re.compile(r"avg|average|mean|median|rate|ratio|min|max")
PART_OF_WHOLE = re.compile(r"\b(share|breakdown|distribution|proportion|split|composition|pie)\b", re.IGNORECASE)
MAX_BARS = 40
MAX_SERIES = 6
MAX_PIE_SLICES = 6


def column_kind(name: str, sql_type: str) -> str:
    if TEMPORAL.match(sql_type):
        return "time"
    if NUMERIC.match(sql_type):
        if ID_NAME.search(name.lower()):
            return "category"
        return "time" if TIME_NAME.search(name.lower()) else "number"
    return "category"


def _comparable(result: QueryResult, measures: list[str]) -> list[str]:
    """Measures that can share one axis. Very different scales keep only the first."""
    peaks = []
    for name in measures:
        index = result.columns.index(name)
        peaks.append(max((abs(row[index]) for row in result.rows if isinstance(row[index], (int, float))), default=0))
    keep = [m for m, p in zip(measures, peaks) if peaks[0] and p and 0.2 <= p / peaks[0] <= 5]
    return keep[:4] or measures[:1]


def _distinct(result: QueryResult, name: str) -> int:
    index = result.columns.index(name)
    return len({row[index] for row in result.rows})


def pick_chart(question: str, result: QueryResult) -> dict:
    def spec(kind: str, x: str | None = None, y: list[str] | None = None, series: str | None = None, note: str = "") -> dict:
        return {"type": kind, "x": x, "y": y or [], "series": series, "title": question.strip()[:150], "note": note}

    if not result.rows:
        return spec("table", note="No rows to chart.")

    kinds = {name: column_kind(name, kind) for name, kind in zip(result.columns, result.types)}
    numbers = [c for c, k in kinds.items() if k == "number"]
    times = [c for c, k in kinds.items() if k == "time"]
    categories = [c for c, k in kinds.items() if k == "category"]
    rows = len(result.rows)

    if rows == 1:
        return spec("kpi", x=(categories + times or [None])[0], y=numbers)
    if not numbers:
        return spec("table", note="No numeric column to chart.")

    if times:
        x = times[0]
        if not categories and _distinct(result, x) == rows:
            return spec("line", x, _comparable(result, numbers))
        if categories and 1 < _distinct(result, categories[0]) <= MAX_SERIES and len(numbers) >= 1:
            return spec("line", x, numbers[:1], series=categories[0])

    if len(numbers) >= 2 and (not categories or rows > MAX_BARS) and not times:
        return spec("scatter", numbers[0], [numbers[1]])

    labels = categories + times
    if not labels:
        return spec("table", note="No category column to chart against.")
    x = labels[0]

    if len(labels) >= 2:
        series = labels[1]
        if 1 < _distinct(result, series) <= MAX_SERIES and _distinct(result, x) <= MAX_BARS:
            return spec("bar", x, numbers[:1], series=series)
        if _distinct(result, x) != rows:
            return spec("table", note="Too many groups for a clear chart.")

    if rows > MAX_BARS:
        return spec("table", note=f"{rows} categories are too many for a clear chart.")

    measure = numbers[0]
    values = [row[result.columns.index(measure)] for row in result.rows]
    if (
        len(numbers) == 1
        and rows <= MAX_PIE_SLICES
        and PART_OF_WHOLE.search(question)
        and not NOT_ADDITIVE.search(measure.lower())
        and all(isinstance(v, (int, float)) and v >= 0 for v in values)
        and (not re.search(r"pct|percent|share", measure.lower()) or 99 <= sum(values) <= 101)
    ):
        return spec("pie", x, [measure])
    return spec("bar", x, _comparable(result, numbers))
