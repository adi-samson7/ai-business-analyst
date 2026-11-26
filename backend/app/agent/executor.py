"""Run validated SQL with a row limit and a timeout on a locked-down connection."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

import duckdb

from app.config import get_settings
from app.db import warehouse
from app.serialize import json_value


class QueryError(Exception):
    pass


class QueryTimeout(QueryError):
    pass


@dataclass
class QueryResult:
    columns: list[str]
    types: list[str]
    rows: list[list]
    truncated: bool
    elapsed_ms: float

    def as_dict(self) -> dict:
        return {"columns": self.columns, "types": self.types, "rows": self.rows, "truncated": self.truncated}


def execute(dataset_id: str, sql: str) -> QueryResult:
    """`sql` must already have passed validate_sql."""
    settings = get_settings()
    limit = settings.result_row_limit
    # The newline keeps a trailing "-- comment" from swallowing the wrapper.
    limited = f"SELECT * FROM (\n{sql}\n) AS limited_result LIMIT {limit + 1}"

    con = warehouse.connect_readonly(dataset_id)
    lock = threading.Lock()
    finished = threading.Event()

    def interrupt() -> None:
        with lock:
            if not finished.is_set():
                con.interrupt()

    timer = threading.Timer(settings.query_timeout_seconds, interrupt)
    started = time.perf_counter()
    try:
        timer.start()
        cursor = con.execute(limited)
        description = cursor.description
        rows = cursor.fetchall()
    except duckdb.InterruptException as exc:
        raise QueryTimeout(
            f"The query took longer than {settings.query_timeout_seconds:g} seconds and was stopped."
        ) from exc
    except duckdb.Error as exc:
        raise QueryError(str(exc)) from exc
    finally:
        with lock:
            finished.set()
        timer.cancel()
        con.close()

    return QueryResult(
        columns=[d[0] for d in description],
        types=[str(d[1]) for d in description],
        rows=[[json_value(v) for v in row] for row in rows[:limit]],
        truncated=len(rows) > limit,
        elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
    )
