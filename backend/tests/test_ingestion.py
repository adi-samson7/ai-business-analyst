import datetime as dt

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from generate_sample_data import ecommerce_truth, telecom_truth

from app.config import get_settings
from app.ingestion.cleaner import clean_column_names, clean_frame, table_name_from
from app.ingestion.reader import read_table
from app.main import app


def clean_sample(name: str):
    raw, _ = read_table(get_settings().samples_dir / f"{name}.csv", 1_000_000, 200)
    return clean_frame(raw)


@pytest.mark.parametrize(
    ("name", "truth"), [("ecommerce_orders", ecommerce_truth), ("telecom_churn", telecom_truth)]
)
def test_cleaning_recovers_the_true_records(name, truth):
    frame, _, report = clean_sample(name)
    expected = truth()

    assert len(frame) == len(expected)
    assert report["duplicates_removed"] > 0
    assert list(frame.columns) == list(expected[0])
    for column in frame.columns:
        actual = [None if pd.isna(v) else v for v in frame[column].tolist()]
        if expected[0][column].__class__ is dt.date:
            actual = [v.date() for v in actual]
        # Duplicates are inserted at random positions, so compare in key order.
        keys = frame[frame.columns[0]].tolist()
        by_key = dict(zip(keys, actual))
        mismatched = [r for r in expected if by_key[r[frame.columns[0]]] != r[column]]
        assert not mismatched, f"{column}: {len(mismatched)} wrong, e.g. {mismatched[0]}"


def test_column_types_for_ecommerce():
    _, columns, _ = clean_sample("ecommerce_orders")
    types = {c["name"]: c["type"] for c in columns}
    assert types["order_date"] == "DATE"
    assert types["unit_price"] == "DOUBLE"
    assert types["quantity"] == "BIGINT"
    assert types["rating"] == "BIGINT"
    assert types["region"] == "VARCHAR"


def test_column_names_are_made_safe_and_unique():
    assert clean_column_names(["customerID", "Discount %", "order", "A", "a", "", "2024 Sales"]) == [
        "customer_id",
        "discount_pct",
        "order_col",
        "a",
        "a_2",
        "column_6",
        "col_2024_sales",
    ]


@pytest.mark.parametrize(
    ("filename", "table"),
    [("Sales Report (Q1).csv", "sales_report_q1"), ("2024.csv", "data_2024"), ("duckdb_x.csv", "data_duckdb_x")],
)
def test_table_names(filename, table):
    assert table_name_from(filename) == table


def test_codes_with_leading_zeros_stay_text():
    frame, columns, _ = clean_frame(pd.DataFrame({"zip": ["00501", "10001"], "amount": ["1,200", "(35.50)"]}))
    assert columns[0]["type"] == "VARCHAR"
    assert frame["amount"].tolist() == [1200.0, -35.5]


def test_month_first_dates_are_detected():
    frame, columns, _ = clean_frame(pd.DataFrame({"d": ["12/25/2024", "01/05/2024"]}))
    assert columns[0]["type"] == "DATE"
    assert frame["d"].dt.date.tolist() == [dt.date(2024, 12, 25), dt.date(2024, 1, 5)]


def test_mostly_text_column_is_not_converted():
    _, columns, _ = clean_frame(pd.DataFrame({"mixed": ["1", "2", "three", "four"]}))
    assert columns[0]["type"] == "VARCHAR"


def test_duplicates_are_kept_when_there_is_no_id_column():
    frame, _, report = clean_frame(pd.DataFrame({"item": ["a", "a"], "price": ["1", "1"]}))
    assert len(frame) == 2
    assert report["duplicate_rows"] == 1 and report["duplicates_removed"] == 0


def test_upload_profile_preview_and_delete():
    client = TestClient(app)
    body = "Name;Joined;Score\nAsha;05/01/2024;91.5\nBen;17/02/2024;N/A\n"
    response = client.post("/api/datasets", files={"file": ("team list.csv", body.encode(), "text/csv")})
    assert response.status_code == 201, response.text
    dataset = response.json()
    assert dataset["table_name"] == "team_list"
    assert [c["type"] for c in dataset["columns"]] == ["VARCHAR", "DATE", "DOUBLE"]
    assert dataset["columns"][2]["null_count"] == 1

    preview = client.get(f"/api/datasets/{dataset['id']}/preview").json()
    assert preview["rows"][1] == ["Ben", "2024-02-17", None]

    assert client.delete(f"/api/datasets/{dataset['id']}").status_code == 204
    assert client.get(f"/api/datasets/{dataset['id']}").status_code == 404


def test_xlsx_upload(tmp_path):
    path = tmp_path / "book.xlsx"
    pd.DataFrame({"City": ["Pune", "Delhi"], "Day": [dt.datetime(2024, 3, 1), dt.datetime(2024, 3, 2)], "N": [1, 2]}).to_excel(
        path, index=False
    )
    client = TestClient(app)
    response = client.post("/api/datasets", files={"file": ("book.xlsx", path.read_bytes(), "application/octet-stream")})
    assert response.status_code == 201, response.text
    assert [c["type"] for c in response.json()["columns"]] == ["VARCHAR", "DATE", "BIGINT"]


def test_headers_that_become_identical_text_keep_both_columns(tmp_path):
    path = tmp_path / "dup.xlsx"
    pd.DataFrame([[10, 20]], columns=[1, "1"]).to_excel(path, index=False)
    frame, _ = read_table(path, 100, 10)
    assert frame.iloc[0].tolist() == ["10", "20"]


def test_releasing_the_input_gives_the_same_result():
    raw = pd.DataFrame({"id": ["1", "2", ""], "Price": ["$1,000.50", "3", ""], "": ["", "", ""]})
    kept = clean_frame(raw.copy())
    released = clean_frame(raw.copy(), release_input=True)
    pd.testing.assert_frame_equal(kept[0], released[0])
    assert kept[1:] == released[1:]
    assert kept[0]["price"].tolist() == [1000.5, 3.0]


def test_large_text_and_number_columns_are_typed_correctly():
    n = 20_000
    raw = pd.DataFrame(
        {"code": [f"AB-{i}" for i in range(n)], "mostly": [str(i) if i % 50 else "oops" for i in range(n)]}
    )
    frame, columns, _ = clean_frame(raw)
    assert [c["type"] for c in columns] == ["VARCHAR", "BIGINT"]
    assert columns[1]["invalid_values"] == 400


@pytest.mark.parametrize(
    ("filename", "content"), [("x.exe", b"hi"), ("x.csv", b""), ("x.csv", b"a,b\n"), ("x.xlsx", b"not a zip")]
)
def test_bad_uploads_get_a_clear_error(filename, content):
    response = TestClient(app).post("/api/datasets", files={"file": (filename, content, "text/csv")})
    assert response.status_code == 400
    assert response.json()["detail"]


def test_upload_size_limit(monkeypatch):
    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    get_settings.cache_clear()
    content = b"a\n" + b"1\n" * 700_000
    response = TestClient(app).post("/api/datasets", files={"file": ("big.csv", content, "text/csv")})
    assert response.status_code == 413


def test_loading_a_sample_twice_reuses_it():
    client = TestClient(app)
    first = client.post("/api/samples/telecom_churn").json()
    second = client.post("/api/samples/telecom_churn").json()
    assert first["id"] == second["id"]
    assert client.post("/api/samples/..secret").status_code == 404
