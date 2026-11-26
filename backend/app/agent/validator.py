"""SQL validator: only a single read-only SELECT over the dataset's own table gets through.

It inspects DuckDB's own parse tree (json_serialize_sql), so there is no second parser
that could read a query differently from the engine that runs it. This is one of three
layers: the connection is also read-only with external access disabled, and execution
has a row limit and a timeout.
"""

from __future__ import annotations

import json
from collections.abc import Iterable

import duckdb

MAX_SQL_LENGTH = 8000

ALLOWED_TABLE_REFS = {"BASE_TABLE", "SUBQUERY", "JOIN", "TABLE_FUNCTION", "EXPRESSION_LIST", "EMPTY", "PIVOT"}
ALLOWED_TABLE_FUNCTIONS = {"range", "generate_series", "unnest"}
# Functions that read files, run SQL from a string, or reveal server details.
BLOCKED_FUNCTIONS = {
    "checkpoint", "force_checkpoint", "current_query", "current_setting", "currval", "getenv",
    "getvariable", "glob", "load_aws_credentials", "nextval", "query", "query_table", "setvariable",
    "sleep_ms", "sniff_csv", "write_log",
}  # fmt: skip
BLOCKED_PREFIXES = (
    "read_", "duckdb_", "pragma_", "pg_", "parquet_", "sqlite_", "http_", "which_",
    "json_serialize_", "json_execute_", "enable_", "disable_",
)  # fmt: skip
SYSTEM_PREFIXES = ("duckdb_", "pragma_", "sqlite_", "pg_", "information_schema")


class SQLValidationError(Exception):
    retryable = True


class InvalidSQL(SQLValidationError):
    """A mistake worth sending back to the model to fix."""


class UnsafeSQL(SQLValidationError):
    """An attempt to do something that is never allowed."""

    retryable = False


def validate_sql(sql: str, allowed_tables: Iterable[str]) -> str:
    """Return the SQL (without trailing semicolons) or raise SQLValidationError."""
    sql = sql.strip().rstrip(";").strip()
    if not sql:
        raise InvalidSQL("The query is empty.")
    if len(sql) > MAX_SQL_LENGTH:
        raise InvalidSQL("The query is too long.")

    with duckdb.connect(config={"enable_external_access": False, "lock_configuration": True}) as parser:
        try:
            statements = parser.extract_statements(sql)
        except duckdb.Error as exc:
            raise InvalidSQL(str(exc)) from exc
        if len(statements) != 1:
            raise UnsafeSQL("Only one SQL statement is allowed.")
        if statements[0].type != duckdb.StatementType.SELECT:
            raise UnsafeSQL("Only SELECT queries are allowed. The data is read-only.")
        try:
            tree = json.loads(parser.execute("SELECT json_serialize_sql(?::VARCHAR)", [sql]).fetchone()[0])
        except (duckdb.Error, RecursionError) as exc:
            raise InvalidSQL("The query could not be checked. Simplify it.") from exc

    if tree.get("error"):
        if tree.get("error_type") == "parser":
            raise InvalidSQL(tree.get("error_message", "Syntax error."))
        raise UnsafeSQL("Only plain SELECT queries are allowed.")
    if len(tree["statements"]) != 1:
        raise UnsafeSQL("Only one SQL statement is allowed.")

    tables = {t.lower() for t in allowed_tables}
    try:
        _check(tree["statements"][0], tables, frozenset(), is_table_ref=False)
    except RecursionError as exc:
        raise InvalidSQL("The query is nested too deeply.") from exc
    return sql


def _check(node: object, tables: set[str], ctes: frozenset[str], is_table_ref: bool) -> None:
    if isinstance(node, list):
        for item in node:
            _check(item, tables, ctes, False)
        return
    if not isinstance(node, dict):
        return

    kind = node.get("type")
    if kind == "SHOW_REF":
        raise UnsafeSQL("SHOW, DESCRIBE and SUMMARIZE are not allowed.")
    if is_table_ref and kind not in ALLOWED_TABLE_REFS:
        raise UnsafeSQL("This kind of data source is not allowed.")
    if kind == "BASE_TABLE":
        _check_table(node, tables, ctes)
    if kind == "TABLE_FUNCTION":
        name = str((node.get("function") or {}).get("function_name", "")).lower()
        if name not in ALLOWED_TABLE_FUNCTIONS:
            raise UnsafeSQL(f"The table function '{name}' is not allowed.")
    if isinstance(node.get("function_name"), str):
        name = node["function_name"].lower()
        if name in BLOCKED_FUNCTIONS or name.startswith(BLOCKED_PREFIXES):
            raise UnsafeSQL(f"The function '{name}' is not allowed.")

    # A WITH clause makes names visible: each CTE sees the ones before it
    # (and itself when recursive); the query body sees all of them.
    cte_entries = (node.get("cte_map") or {}).get("map", [])
    visible = ctes
    for entry in cte_entries:
        name = str(entry["key"]).lower()
        if name.startswith(SYSTEM_PREFIXES):
            raise UnsafeSQL(f"'{name}' is a reserved name.")
        recursive = (entry["value"].get("query_node") or {}).get("type") == "RECURSIVE_CTE_NODE"
        _check(entry["value"], tables, visible | {name} if recursive else visible, False)
        visible = visible | {name}

    for key, value in node.items():
        if key == "cte_map":
            continue
        child_is_table = (
            key == "from_table" or (kind == "JOIN" and key in ("left", "right")) or (kind == "PIVOT" and key == "source")
        )
        _check(value, tables, visible, child_is_table)


def _check_table(node: dict, tables: set[str], ctes: frozenset[str]) -> None:
    name = str(node.get("table_name", "")).lower()
    schema = str(node.get("schema_name", "")).lower()
    catalog = str(node.get("catalog_name", "")).lower()
    if any(mark in name for mark in ("/", "\\", ".", ":", "*")):
        raise UnsafeSQL("Reading files or web addresses is not allowed.")
    if catalog or schema not in ("", "main") or name.startswith(SYSTEM_PREFIXES):
        raise UnsafeSQL("System tables are not allowed.")
    if name not in tables and not (name in ctes and not schema):
        known = ", ".join(sorted(tables))
        raise InvalidSQL(f"Unknown table '{name}'. The only table is: {known}.")
