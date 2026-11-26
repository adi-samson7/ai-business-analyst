"""Profile a loaded table with DuckDB: nulls, distinct counts, ranges and example values."""

from __future__ import annotations

import duckdb

from app.serialize import json_value

LOW_CARDINALITY = 20


def quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def profile_table(con: duckdb.DuckDBPyConnection, table: str, columns: list[dict]) -> list[dict]:
    profiled = []
    for column in columns:
        name = quote(column["name"])
        source = quote(table)
        nulls, distinct = con.execute(
            f"SELECT count(*) - count({name}), count(DISTINCT {name}) FROM {source}"
        ).fetchone()
        entry = {**column, "null_count": int(nulls), "distinct_count": int(distinct), "min": None, "max": None}
        if column["type"] in ("BIGINT", "DOUBLE", "DATE", "TIMESTAMP"):
            low, high = con.execute(f"SELECT min({name}), max({name}) FROM {source}").fetchone()
            entry["min"], entry["max"] = json_value(low), json_value(high)
        limit = LOW_CARDINALITY if column["type"] == "VARCHAR" and distinct <= LOW_CARDINALITY else 5
        rows = con.execute(
            f"SELECT {name} FROM {source} WHERE {name} IS NOT NULL GROUP BY 1 ORDER BY count(*) DESC, 1 LIMIT {limit}"
        ).fetchall()
        entry["sample_values"] = [_shorten(json_value(row[0])) for row in rows]
        entry["all_values_listed"] = column["type"] == "VARCHAR" and distinct <= LOW_CARDINALITY
        entry.setdefault("description", "")
        profiled.append(entry)
    return profiled


def _shorten(value: object) -> object:
    return value[:80] + "…" if isinstance(value, str) and len(value) > 80 else value
