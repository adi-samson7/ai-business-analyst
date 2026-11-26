"""PySpark (local mode) version of the cleaning job: CSV -> clean -> Parquet -> DuckDB.

pandas handles uploads in the API because it is faster on small files. This job shows
the same ETL on Spark and registers its result as a dataset the app can query.

    docker compose --profile spark run --rm spark-etl data/samples/ecommerce_orders.csv
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from pyspark.sql import Column, DataFrame, SparkSession
from pyspark.sql import functions as F

from app.ingestion.cleaner import (
    BOOLEAN_PAIRS,
    NULL_TOKENS,
    TRUE_WORDS,
    TYPE_THRESHOLD,
    clean_column_names,
    table_name_from,
)
from app.ingestion.reader import _detect_delimiter, _detect_encoding

NUMBER = (
    r"^(?=.*\d)[+-]?\s*(?:[$€£₹]\s*)?[+-]?(?:\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3}|\d+)?"
    r"(?:\.\d+)?(?:[eE][+-]?\d+)?\s*%?$"
)
DATE_LIKE = (
    r"^(\d{4}[-/]\d{1,2}[-/]\d{1,2}.*|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}.*"
    r"|\d{1,2}[ -][A-Za-z]{3,9}[ -]\d{2,4}|[A-Za-z]{3,9} \d{1,2},? \d{4})$"
)
NUMERIC_DATE = r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{2}|\d{4})(?:[ T].*)?$"


def build_session() -> SparkSession:
    return (
        SparkSession.builder.master("local[*]")
        .appName("ai-business-analyst-etl")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.shuffle.partitions", "8")
        .getOrCreate()
    )


def read_raw(spark: SparkSession, path: Path) -> DataFrame:
    encoding = _detect_encoding(path)
    options = {
        "header": True,
        "inferSchema": False,
        "sep": _detect_delimiter(path, encoding),
        "encoding": {"utf-8-sig": "UTF-8", "utf-16": "UTF-16", "cp1252": "windows-1252"}[encoding],
        "quote": '"',
        "escape": '"',
        "multiLine": True,
    }
    return spark.read.options(**options).csv(str(path))


def number_value(name: str) -> Column:
    value = F.col(name)
    bracketed = value.rlike(r"^\(.*\)$")
    inner = F.trim(F.regexp_replace(value, r"^\(|\)$", ""))
    parsed = F.regexp_replace(inner, r"[$€£₹,%\s]", "").try_cast("double")
    signed = F.when(bracketed, -F.abs(parsed)).otherwise(parsed)
    return F.when(inner.rlike(NUMBER), signed)


def date_value(name: str, day_first: bool) -> Column:
    order = ("d", "M") if day_first else ("M", "d")
    formats = ["yyyy-M-d", "yyyy-M-d H:m:s", "yyyy-M-d'T'H:m:s", "yyyy-M-d H:m", "yyyy/M/d", "yyyy/M/d H:m:s"]
    for sep in ("/", "-", "."):
        for year in ("yyyy", "yy"):
            base = sep.join((*order, year))
            formats += [base, f"{base} H:m", f"{base} H:m:s"]
    formats += ["d MMM yyyy", "d MMMM yyyy", "d-MMM-yyyy", "d-MMM-yy", "MMM d, yyyy", "MMMM d, yyyy", "MMM d yyyy"]
    return F.coalesce(*[F.try_to_timestamp(F.col(name), F.lit(fmt)) for fmt in formats])


def _count(condition: Column) -> Column:
    return F.count(F.when(condition, 1))


def infer_column(df: DataFrame, name: str) -> tuple[str, Column]:
    """Return (SQL type, typed expression) for one column of trimmed strings."""
    value, lowered = F.col(name), F.lower(F.col(name))
    number = number_value(name)
    first = F.regexp_extract(value, NUMERIC_DATE, 1).try_cast("int")
    second = F.regexp_extract(value, NUMERIC_DATE, 2).try_cast("int")
    stats = df.agg(
        F.count(value).alias("n"),
        *[_count(lowered.isin(*sorted(pair))).alias(f"bool{i}") for i, pair in enumerate(BOOLEAN_PAIRS)],
        _count(value.rlike(r"^0\d")).alias("leading_zero"),
        F.max(F.length(value)).alias("longest"),
        _count(number.isNotNull()).alias("numbers"),
        _count(number.isNotNull() & value.rlike(r"[.eE]")).alias("fractions"),
        F.max(F.abs(number)).alias("largest"),
        _count(value.rlike(DATE_LIKE)).alias("date_like"),
        _count(first > 12).alias("first_over"),
        _count(second > 12).alias("second_over"),
    ).first()

    total = stats["n"]
    if total == 0:
        return "VARCHAR", value
    if any(stats[f"bool{i}"] == total for i in range(len(BOOLEAN_PAIRS))):
        return "BOOLEAN", F.when(value.isNotNull(), lowered.isin(*sorted(TRUE_WORDS)))
    if not stats["leading_zero"] and stats["longest"] <= 24 and stats["numbers"] / total >= TYPE_THRESHOLD:
        if not stats["fractions"] and stats["largest"] < 2**53:
            return "BIGINT", number.cast("long")
        return "DOUBLE", number
    if stats["date_like"] / total >= TYPE_THRESHOLD:
        parsed = date_value(name, stats["first_over"] >= stats["second_over"])
        result = df.agg(
            _count(parsed.isNotNull()).alias("ok"),
            _count(parsed != F.date_trunc("day", parsed)).alias("with_time"),
        ).first()
        if result["ok"] / total >= TYPE_THRESHOLD:
            if result["with_time"]:
                return "TIMESTAMP", parsed.cast("timestamp_ntz")
            return "DATE", F.to_date(parsed)
    return "VARCHAR", value


def casing_map(df: DataFrame, name: str) -> dict[str, str]:
    folded, distinct = df.agg(F.countDistinct(F.lower(name)), F.countDistinct(name)).first()
    if folded > 50 or folded == distinct:
        return {}
    groups: dict[str, list[tuple[str, int]]] = {}
    for row in df.where(F.col(name).isNotNull()).groupBy(name).count().collect():
        groups.setdefault(row[0].casefold(), []).append((row[0], row[1]))
    mapping: dict[str, str] = {}
    for variants in groups.values():
        top, top_count = max(variants, key=lambda v: v[1])
        if len(variants) > 1 and top_count / sum(c for _, c in variants) >= 0.7:
            mapping.update({v: top for v, _ in variants if v != top})
    return mapping


def clean(raw: DataFrame) -> tuple[DataFrame, list[dict], dict]:
    originals = raw.columns
    names = clean_column_names(originals)
    trimmed = []
    renamed = raw.toDF(*names)
    for name in names:
        text = F.regexp_replace(F.col(name), r"^\s+|\s+$", "")
        trimmed.append(F.when(~F.lower(text).isin(*sorted(NULL_TOKENS)), text).alias(name))
    text_df = renamed.select(trimmed).cache()
    rows_in_file = text_df.count()
    text_df = text_df.dropna(how="all")
    empty_rows = rows_in_file - text_df.count()

    actions: list[str] = []
    columns, expressions = [], []
    for name, original in zip(names, originals):
        sql_type, expression = infer_column(text_df, name)
        if sql_type == "VARCHAR":
            mapping = casing_map(text_df, name)
            if mapping:
                pairs = [F.lit(item) for entry in mapping.items() for item in entry]
                expression = F.coalesce(F.create_map(*pairs)[F.col(name)], F.col(name))
                actions.append(f"{name}: unified letter case")
        else:
            actions.append(f"{name}: converted to {sql_type}")
        expressions.append(expression.alias(name))
        columns.append({"name": name, "original_name": original, "type": sql_type, "invalid_values": 0})

    typed = text_df.select(expressions).cache()
    total = typed.count()
    deduped = typed.dropDuplicates().cache()
    unique_rows = deduped.count()
    duplicates, removed = total - unique_rows, 0
    if duplicates:
        key = next(
            (
                c
                for c in names
                if (c == "id" or c.endswith("_id")) and deduped.select(c).distinct().count() == unique_rows
            ),
            None,
        )
        if key:
            typed, removed = deduped, duplicates
            actions.append(f"removed {duplicates} duplicate row(s) ({key} identifies each row)")
        else:
            actions.append(f"found {duplicates} identical row(s); kept them because no unique ID column exists")

    report = {
        "engine": "spark",
        "rows_in_file": rows_in_file,
        "rows_loaded": total - removed,
        "duplicate_rows": duplicates,
        "duplicates_removed": removed,
        "empty_rows_removed": empty_rows,
        "actions": actions,
    }
    return typed, columns, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--no-register", action="store_true", help="only write Parquet")
    args = parser.parse_args(argv)
    if not args.csv.is_file():
        print(f"File not found: {args.csv}", file=sys.stderr)
        return 1

    from app.config import get_settings
    from app.db import warehouse
    from app.db.appdb import new_id, open_session
    from app.ingestion.pipeline import register_dataset

    table = table_name_from(args.csv.name)
    output = get_settings().storage_dir / "etl" / table
    spark = build_session()
    try:
        frame, columns, report = clean(read_raw(spark, args.csv))
        shutil.rmtree(output, ignore_errors=True)
        frame.write.mode("overwrite").parquet(str(output))
    finally:
        spark.stop()

    print(f"{report['rows_in_file']} rows read, {report['rows_loaded']} written to {output}")
    for action in report["actions"]:
        print(" -", action)
    if not args.no_register:
        dataset_id = new_id()
        warehouse.load_parquet(dataset_id, table, output, columns)
        with open_session() as db:
            dataset = register_dataset(db, dataset_id, table, f"{args.csv.stem} (Spark).csv", columns, report)
        print(f"Registered dataset '{dataset.name}' ({dataset.id}) with {dataset.row_count} rows.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
