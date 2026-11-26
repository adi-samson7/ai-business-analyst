"""Ingestion (runs once per upload): read -> clean -> load -> profile -> save metadata."""

from __future__ import annotations

import threading
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import warehouse
from app.db.appdb import Dataset, new_id
from app.ingestion.cleaner import clean_frame, table_name_from
from app.ingestion.profiler import profile_table, quote
from app.ingestion.reader import read_table
from app.errors import UserError
from app.serialize import json_value

BUSY_WAIT_SECONDS = 90.0
_busy = threading.Lock()


def ingest_file(db: Session, path: Path, filename: str, sample_name: str | None = None) -> Dataset:
    # One ingestion at a time: each needs several times the file size in memory.
    if not _busy.acquire(timeout=BUSY_WAIT_SECONDS):
        raise UserError("The server is processing another upload. Try again in a minute.", 503)
    try:
        return _ingest(db, path, filename, sample_name)
    finally:
        _busy.release()


def _ingest(db: Session, path: Path, filename: str, sample_name: str | None) -> Dataset:
    settings = get_settings()
    raw, file_info = read_table(path, settings.max_table_rows, settings.max_table_columns)
    frame, columns, report = clean_frame(raw, release_input=True)
    del raw
    if frame.empty:
        raise UserError("No usable data rows were left after cleaning.")
    report["file"] = file_info

    dataset_id = new_id()
    table = table_name_from(filename)
    try:
        warehouse.load_frame(dataset_id, table, frame, columns)
    except Exception:
        warehouse.delete_database(dataset_id)
        raise
    return register_dataset(db, dataset_id, table, filename, columns, report, sample_name)


def register_dataset(
    db: Session,
    dataset_id: str,
    table: str,
    filename: str,
    columns: list[dict],
    report: dict,
    sample_name: str | None = None,
) -> Dataset:
    """Profile a table that is already in the warehouse and save its metadata."""
    try:
        with warehouse.connect_readonly(dataset_id) as con:
            profiled = profile_table(con, table, columns)
            cursor = con.execute(f"SELECT * FROM {quote(table)} LIMIT 3")
            names = [d[0] for d in cursor.description]
            sample_rows = [dict(zip(names, map(json_value, row))) for row in cursor.fetchall()]
            row_count = con.execute(f"SELECT count(*) FROM {quote(table)}").fetchone()[0]
        dataset = Dataset(
            id=dataset_id,
            name=filename.rsplit(".", 1)[0][:200],
            table_name=table,
            source_filename=filename[:300],
            sample_name=sample_name,
            row_count=row_count,
            columns=profiled,
            sample_rows=sample_rows,
            cleaning=report,
        )
        db.add(dataset)
        db.commit()
    except Exception:
        warehouse.delete_database(dataset_id)
        raise
    return dataset
