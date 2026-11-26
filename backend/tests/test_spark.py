"""The Spark job must produce the same clean table as the pandas job.

Skipped where PySpark is not installed. Run it with:
    docker compose --profile spark run --rm --entrypoint python spark-etl -m pytest backend/tests/test_spark.py -p no:cacheprovider
"""

import pytest

pytest.importorskip("pyspark")

from app.config import get_settings  # noqa: E402
from app.db import warehouse  # noqa: E402
from app.ingestion.cleaner import clean_frame  # noqa: E402
from app.ingestion.reader import read_table  # noqa: E402
from app.ingestion.spark_job import build_session, clean, read_raw  # noqa: E402


@pytest.fixture(scope="module")
def spark():
    session = build_session()
    yield session
    session.stop()


def table_rows(dataset_id: str):
    with warehouse.connect_readonly(dataset_id) as con:
        cursor = con.execute("SELECT * FROM t ORDER BY ALL")
        return [d[0] for d in cursor.description], [str(d[1]) for d in cursor.description], cursor.fetchall()


def compare(spark, path, tmp_path):
    raw, _ = read_table(path, 1_000_000, 200)
    frame, columns, report = clean_frame(raw)
    warehouse.load_frame("a" * 16, "t", frame, columns)

    spark_frame, spark_columns, spark_report = clean(read_raw(spark, path))
    spark_frame.write.mode("overwrite").parquet(str(tmp_path / "out"))
    warehouse.load_parquet("b" * 16, "t", tmp_path / "out", spark_columns)

    assert [(c["name"], c["type"]) for c in spark_columns] == [(c["name"], c["type"]) for c in columns]
    for key in ("rows_in_file", "rows_loaded", "duplicates_removed"):
        assert spark_report[key] == report[key], key
    assert table_rows("b" * 16) == table_rows("a" * 16)


@pytest.mark.parametrize("name", ["ecommerce_orders", "telecom_churn"])
def test_spark_matches_pandas_on_the_samples(spark, tmp_path, name):
    compare(spark, get_settings().samples_dir / f"{name}.csv", tmp_path)


def test_spark_matches_pandas_on_awkward_values(spark, tmp_path):
    path = tmp_path / "awkward.csv"
    path.write_text(
        "ID;Zip;Amount;Joined;Seen At;Active;Note\n"
        '1;00501;"1,200";12/25/2024;2024-01-02 10:30:00;yes;"a ; b"\n'
        "2;10001;(35.50);01/05/2024;2024-03-04 00:00:00;no;N/A\n"
        "3;94105;$7;02/28/2024;2024-05-06 23:59:59;YES;Ünïcode\n",
        encoding="utf-8",
    )
    compare(spark, path, tmp_path)
