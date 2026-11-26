"""pandas cleaning job: tidy names, infer types, parse dates, handle nulls, report changes.

Missing values stay NULL. Nothing is imputed, so totals and averages are never invented.
"""

from __future__ import annotations

import re
from functools import lru_cache

import duckdb
import pandas as pd

NULL_TOKENS = {"", "na", "n/a", "null", "none", "nan", "nil", "-", "--", "?", "#n/a", "#value!", "#div/0!"}
BOOLEAN_PAIRS = ({"true", "false"}, {"yes", "no"}, {"y", "n"}, {"t", "f"})
TRUE_WORDS = {"true", "yes", "y", "t"}
# A column is converted when at least this share of its values parse; the rest become NULL.
TYPE_THRESHOLD = 0.95
SAMPLE_SIZE = 5000
SAMPLE_THRESHOLD = 0.85
RESERVED_TABLE_PREFIXES = ("duckdb_", "pragma_", "sqlite_", "pg_", "information_schema")

_NUMBER = re.compile(
    r"^(?P<sign>[+-])?\s*(?:[$€£₹]\s*)?(?P<sign2>[+-])?"
    r"(?P<int>\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3}|\d+)?(?P<frac>\.\d+)?"
    r"(?P<exp>[eE][+-]?\d+)?\s*%?$"
)
_NUMERIC_DATE = re.compile(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{2}|\d{4})(?:[ T].*)?$")
_DATE_LIKE = re.compile(
    r"^(\d{4}[-/]\d{1,2}[-/]\d{1,2}.*|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}.*"
    r"|\d{1,2}[ -][A-Za-z]{3,9}[ -]\d{2,4}|[A-Za-z]{3,9} \d{1,2},? \d{4})$"
)


@lru_cache
def reserved_words() -> frozenset[str]:
    with duckdb.connect() as con:
        rows = con.execute("SELECT keyword_name FROM duckdb_keywords() WHERE keyword_category = 'reserved'").fetchall()
    return frozenset(row[0].lower() for row in rows)


def snake_case(name: str) -> str:
    text = str(name).strip().replace("%", " pct ").replace("#", " num ").replace("&", " and ")
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", text)
    text = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", text)
    text = re.sub(r"[^\w]+", "_", text.lower())
    return re.sub(r"_+", "_", text).strip("_")[:60]


def clean_column_names(names: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for index, original in enumerate(names, start=1):
        name = snake_case(original)
        if not name or name.startswith("unnamed_"):
            name = f"column_{index}"
        if name[0].isdigit():
            name = f"col_{name}"
        if name in reserved_words():
            name = f"{name}_col"
        candidate, suffix = name, 2
        while candidate in seen:
            candidate, suffix = f"{name}_{suffix}", suffix + 1
        seen.add(candidate)
        result.append(candidate)
    return result


def table_name_from(filename: str) -> str:
    stem = filename.rsplit(".", 1)[0]
    name = snake_case(stem) or "data"
    if name[0].isdigit() or name.startswith(RESERVED_TABLE_PREFIXES) or name in reserved_words():
        name = f"data_{name}"
    return name[:60]


def _parse_number(value: str) -> float | None:
    negative = value.startswith("(") and value.endswith(")")
    if negative:
        value = value[1:-1].strip()
    match = _NUMBER.match(value)
    if not match or not (match["int"] or match["frac"]):
        return None
    number = float((match["int"] or "0").replace(",", "") + (match["frac"] or "") + (match["exp"] or ""))
    if "-" in (match["sign"], match["sign2"]) or negative:
        number = -number
    return number


def _try_boolean(values: pd.Series) -> pd.Series | None:
    lowered = values.str.lower()
    distinct = set(lowered.dropna().unique())
    if len(distinct) == 0 or not any(distinct <= pair for pair in BOOLEAN_PAIRS):
        return None
    return lowered.map(lambda v: v in TRUE_WORDS, na_action="ignore").astype("boolean")


def _parse_numbers(present: pd.Series) -> pd.Series:
    """Plain numbers are parsed in bulk; only the rest ("$1,299.00") go through the pattern."""
    numbers = pd.to_numeric(present, errors="coerce").astype("float64")
    numbers = numbers.where(numbers.abs() != float("inf"))
    rest = present[numbers.isna()]
    if not rest.empty:
        numbers.loc[rest.index] = pd.Series([_parse_number(v) for v in rest], index=rest.index, dtype="float64")
    return numbers


def _try_number(values: pd.Series) -> tuple[pd.Series, str] | None:
    present = values.dropna()
    # Leading zeros mean a code (zip code, account number), not a quantity.
    if present.str.match(r"^0\d").any() or present.str.len().max() > 24:
        return None
    # Rule out obvious text columns from a spread-out sample before parsing everything.
    sample = present.iloc[:: max(1, len(present) // SAMPLE_SIZE)]
    if len(sample) < len(present) and _parse_numbers(sample).notna().mean() < SAMPLE_THRESHOLD:
        return None
    parsed = _parse_numbers(present)
    if parsed.notna().mean() < TYPE_THRESHOLD:
        return None
    numbers = parsed.reindex(values.index)
    good = parsed.dropna()
    integral = not present[parsed.notna()].str.contains(r"[.eE]", regex=True).any()
    if integral and good.abs().max() < 2**53:
        return numbers.astype("Int64"), "BIGINT"
    return numbers, "DOUBLE"


def _date_formats(present: pd.Series) -> tuple[list[str], str | None]:
    """Candidate formats, with day/month order decided from the evidence in the column."""
    parts = present.str.extract(_NUMERIC_DATE)
    note = None
    day_first = True
    if parts[0].notna().any():
        first_over = (pd.to_numeric(parts[0]) > 12).sum()
        second_over = (pd.to_numeric(parts[1]) > 12).sum()
        day_first = first_over >= second_over
        if first_over == 0 and second_over == 0:
            note = "ambiguous day/month order; assumed day first (DD/MM/YYYY)"
    order = ("%d", "%m") if day_first else ("%m", "%d")

    formats = ["ISO8601", "%Y/%m/%d", "%Y/%m/%d %H:%M:%S"]
    for sep in ("/", "-", "."):
        for year in ("%Y", "%y"):
            base = sep.join((*order, year))
            formats += [base, f"{base} %H:%M", f"{base} %H:%M:%S"]
    formats += ["%d %b %Y", "%d %B %Y", "%d-%b-%Y", "%d-%b-%y", "%b %d, %Y", "%B %d, %Y", "%b %d %Y", "%B %d %Y"]
    return formats, note


def _try_date(values: pd.Series) -> tuple[pd.Series, str, str | None] | None:
    present = values.dropna()
    if present.str.match(_DATE_LIKE).mean() < TYPE_THRESHOLD:
        return None
    formats, note = _date_formats(present)
    result = pd.Series(pd.NaT, index=present.index, dtype="datetime64[us]")
    remaining = present
    for fmt in formats:
        if remaining.empty:
            break
        try:
            parsed = pd.to_datetime(remaining, format=fmt, errors="coerce")
        except (ValueError, TypeError):  # e.g. mixed time zones
            parsed = pd.to_datetime(remaining, format=fmt, errors="coerce", utc=True)
        if isinstance(parsed.dtype, pd.DatetimeTZDtype):
            parsed = parsed.dt.tz_convert("UTC").dt.tz_localize(None)
        matched = parsed.dropna()
        if not matched.empty:
            result.loc[matched.index] = matched.astype("datetime64[us]")
            remaining = remaining.drop(matched.index)
    if result.notna().mean() < TYPE_THRESHOLD:
        return None
    good = result.dropna()
    sql_type = "DATE" if (good == good.dt.normalize()).all() else "TIMESTAMP"
    return result.reindex(values.index), sql_type, note


def _unify_casing(values: pd.Series) -> tuple[pd.Series, int]:
    """Merge 'north' / 'NORTH' into 'North' in category-like columns."""
    counts = values.value_counts()
    folded = counts.index.str.casefold()
    if folded.nunique() > 50 or folded.nunique() == len(counts):
        return values, 0
    mapping: dict[str, str] = {}
    for _, group in counts.groupby(folded):
        top = group.idxmax()
        # Only merge when one spelling clearly dominates; otherwise case may be meaningful.
        if len(group) > 1 and group[top] / group.sum() >= 0.7:
            mapping.update({variant: top for variant in group.index if variant != top})
    if not mapping:
        return values, 0
    changed = int(values.isin(list(mapping)).sum())
    return values.map(lambda v: mapping.get(v, v), na_action="ignore").astype(values.dtype), changed


def clean_frame(raw: pd.DataFrame, release_input: bool = False) -> tuple[pd.DataFrame, list[dict], dict]:
    """Return (clean frame, column metadata, cleaning report).

    With release_input, columns are removed from `raw` as they are processed, which
    roughly halves peak memory on large files.
    """
    originals = [str(c) for c in raw.columns]
    rows_in_file = len(raw)
    # Work column by column: whole-table string copies are what exhaust memory.
    stripped: dict[str, pd.Series] = {}
    for index, name in enumerate(clean_column_names(originals)):
        source = raw.pop(raw.columns[0]) if release_input else raw.iloc[:, index]
        values = source.astype("str").str.strip()
        stripped[name] = values.mask(values.str.lower().isin(NULL_TOKENS))
        del source, values
    text = pd.DataFrame(stripped, copy=False)

    # A column is only dropped when it is empty and has no real header.
    drop = [c for c in text.columns if re.fullmatch(r"column_\d+", c) and text[c].isna().all()]
    kept = [(c, o) for c, o in zip(text.columns, originals) if c not in drop]
    if drop:
        text = text.drop(columns=drop)
    empty = text.isna().all(axis=1)
    empty_rows = int(empty.sum())
    if empty_rows:
        text = text[~empty]

    actions: list[str] = []
    data: dict[str, pd.Series] = {}
    columns: list[dict] = []
    for name, original in kept:
        values = stripped.pop(name) if not (drop or empty_rows) else text[name]
        sql_type, note, invalid = "VARCHAR", None, 0
        series = values
        if values.notna().any():
            if (boolean := _try_boolean(values)) is not None:
                series, sql_type = boolean, "BOOLEAN"
            elif (number := _try_number(values)) is not None:
                series, sql_type = number
            elif (date := _try_date(values)) is not None:
                series, sql_type, note = date
            else:
                series, changed = _unify_casing(values)
                if changed:
                    actions.append(f"{name}: unified letter case on {changed} value(s)")
        if sql_type != "VARCHAR":
            invalid = int(values.notna().sum() - series.notna().sum())
            actions.append(f"{name}: converted to {sql_type}")
        if invalid:
            actions.append(f"{name}: {invalid} unreadable value(s) set to empty")
        if note:
            actions.append(f"{name}: {note}")
        data[name] = series
        columns.append({"name": name, "original_name": original, "type": sql_type, "invalid_values": invalid})

    del text, stripped
    frame = pd.DataFrame(data, copy=False)
    frame.index = pd.RangeIndex(len(frame))
    data.clear()

    duplicated = frame.duplicated()
    duplicates = int(duplicated.sum())
    removed_duplicates = 0
    if duplicates:
        deduped = frame[~duplicated]
        # Identical rows are only certainly accidental when an ID column should be unique per row.
        key = next(
            (c for c in frame.columns if (c == "id" or c.endswith("_id")) and deduped[c].is_unique),
            None,
        )
        if key:
            frame, removed_duplicates = deduped.reset_index(drop=True), duplicates
            actions.append(f"removed {duplicates} duplicate row(s) ({key} identifies each row)")
        else:
            actions.append(f"found {duplicates} identical row(s); kept them because no unique ID column exists")

    renamed = sum(1 for c in columns if c["name"] != c["original_name"])
    if renamed:
        actions.insert(0, f"tidied {renamed} column name(s)")
    if empty_rows:
        actions.append(f"removed {empty_rows} empty row(s)")
    if drop:
        actions.append(f"removed {len(drop)} empty column(s)")

    report = {
        "rows_in_file": int(rows_in_file),
        "rows_loaded": int(len(frame)),
        "duplicate_rows": duplicates,
        "duplicates_removed": removed_duplicates,
        "empty_rows_removed": empty_rows,
        "actions": actions,
    }
    return frame, columns, report
