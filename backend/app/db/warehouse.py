"""DuckDB warehouse: one database file per dataset.

Separate files mean a query can only ever see its own dataset, and ingestion never
blocks queries on other datasets.
"""

from __future__ import annotations

import re
from pathlib import Path

import duckdb
import pandas as pd

from app.config import get_settings
from app.errors import UserError
from app.ingestion.profiler import quote

SAFE_TYPES = {"VARCHAR", "BIGINT", "DOUBLE", "BOOLEAN", "DATE", "TIMESTAMP"}


def database_path(dataset_id: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{16}", dataset_id):
        raise UserError("Dataset not found.", 404)
    return get_settings().warehouse_dir / f"{dataset_id}.duckdb"


def _create_table(dataset_id: str, table: str, columns: list[dict], source: str, register=None, params=None) -> None:
    path = database_path(dataset_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    select = []
    for column in columns:
        if column["type"] not in SAFE_TYPES:
            raise ValueError(f"unexpected type {column['type']}")
        name = quote(column["name"])
        select.append(f"CAST({name} AS {column['type']}) AS {name}")
    with duckdb.connect(str(path)) as con:
        if register is not None:
            con.register("source_frame", register)
        con.execute(f"CREATE TABLE {quote(table)} AS SELECT {', '.join(select)} FROM {source}", params)


def load_frame(dataset_id: str, table: str, frame: pd.DataFrame, columns: list[dict]) -> None:
    """Load the output of the pandas cleaning job."""
    _create_table(dataset_id, table, columns, "source_frame", register=frame)


def load_parquet(dataset_id: str, table: str, directory: Path, columns: list[dict]) -> None:
    """Load the Parquet files written by the Spark cleaning job."""
    _create_table(dataset_id, table, columns, "read_parquet(?)", params=[f"{directory.as_posix()}/*.parquet"])


def connect_readonly(dataset_id: str) -> duckdb.DuckDBPyConnection:
    """Open a locked-down connection for running untrusted SQL.

    External access is off, so SQL cannot read or write files or reach the network,
    and the configuration is locked so SQL cannot switch it back on.
    """
    path = database_path(dataset_id)
    if not path.exists():
        raise UserError("The data for this dataset is gone (the host may have reset storage). Upload it again.", 410)
    settings = get_settings()
    return duckdb.connect(
        str(path),
        read_only=True,
        config={
            "enable_external_access": False,
            "autoinstall_known_extensions": False,
            "autoload_known_extensions": False,
            "memory_limit": settings.duckdb_memory_limit,
            "threads": settings.duckdb_threads,
            "lock_configuration": True,
        },
    )


def delete_database(dataset_id: str) -> None:
    path = database_path(dataset_id)
    for target in (path, path.with_name(path.name + ".wal")):
        target.unlink(missing_ok=True)
