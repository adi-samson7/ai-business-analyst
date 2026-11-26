"""Integration: upload -> ask -> chart and insight -> history -> pin -> export -> delete."""

import pytest
from fastapi.testclient import TestClient
from helpers import FakeLLM, sql_reply

from app import ratelimit
from app.agent.describe import add_descriptions
from app.agent.llm import LLMClient
from app.api.query import get_llm
from app.config import get_settings
from app.main import app

BY_REGION = sql_reply("SELECT region, count(*) AS orders FROM sales GROUP BY region ORDER BY orders DESC")
CSV = b"order_id,region,amount\n1,North,10\n2,North,20\n3,South,5\n4,=cmd,1\n"


@pytest.fixture
def client():
    ratelimit.reset()
    yield TestClient(app)
    app.dependency_overrides.clear()


def use(llm):
    app.dependency_overrides[get_llm] = lambda: llm
    return llm


def upload(client) -> str:
    response = client.post("/api/datasets", files={"file": ("sales.csv", CSV, "text/csv")})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def ask(client, dataset_id, question, chat_id=None):
    return client.post("/api/ask", json={"dataset_id": dataset_id, "question": question, "chat_id": chat_id})


def test_upload_to_answer_to_dashboard(client):
    dataset_id = upload(client)
    llm = use(FakeLLM(BY_REGION, "North has the most orders with 2."))

    answer = ask(client, dataset_id, "Orders by region").json()
    assert answer["status"] == "ok"
    assert answer["result"]["rows"][0] == ["North", 2]
    assert answer["chart"]["type"] == "bar"
    assert answer["insight"] == "North has the most orders with 2."
    assert "FROM sales" in answer["sql"]

    # The same question again is served from the cache: no model calls are left to make.
    again = ask(client, dataset_id, "  orders BY region ").json()
    assert again["cached"] and again["result"] == answer["result"] and again["insight"] == answer["insight"]
    assert len(llm.prompts) == 2

    # A follow-up sees the earlier question and SQL.
    llm = use(FakeLLM(sql_reply("SELECT count(*) AS orders FROM sales WHERE region = 'North'")))
    follow = ask(client, dataset_id, "Only the north", answer["chat_id"]).json()
    assert follow["chat_id"] == answer["chat_id"]
    assert "Orders by region" in llm.prompts[0]

    chats = client.get("/api/chats", params={"dataset_id": dataset_id}).json()
    assert len(chats) == 2
    history = client.get(f"/api/chats/{answer['chat_id']}").json()["messages"]
    assert [m["question"] for m in history] == ["Orders by region", "Only the north"]

    pin = client.post("/api/dashboard", json={"message_id": answer["message_id"]})
    assert pin.status_code == 201
    assert client.post("/api/dashboard", json={"message_id": answer["message_id"]}).json()["id"] == pin.json()["id"]
    cards = client.get(f"/api/dashboard/{dataset_id}").json()
    assert len(cards) == 1 and cards[0]["result"]["rows"][0] == ["North", 2]
    assert client.delete(f"/api/dashboard/{pin.json()['id']}").status_code == 204

    assert client.delete(f"/api/chats/{answer['chat_id']}").status_code == 204
    assert client.delete(f"/api/datasets/{dataset_id}").status_code == 204
    assert client.get("/api/chats", params={"dataset_id": dataset_id}).json() == []


def test_edited_sql_and_export(client):
    dataset_id = upload(client)
    body = {"dataset_id": dataset_id, "sql": "SELECT region, amount FROM sales ORDER BY order_id"}
    answer = client.post("/api/run", json=body).json()
    assert answer["status"] == "ok" and len(answer["result"]["rows"]) == 4

    export = client.post("/api/export/csv", json=body)
    assert export.status_code == 200
    lines = export.content.decode("utf-8-sig").splitlines()
    assert lines[0] == "region,amount" and lines[4] == "'=cmd,1"


@pytest.mark.parametrize(
    "sql",
    ["DROP TABLE sales", "DELETE FROM sales", "UPDATE sales SET amount = 0", "SELECT 1; DROP TABLE sales"],
)
def test_unsafe_edited_sql_is_refused_everywhere(client, sql):
    dataset_id = upload(client)
    for path in ("/api/run", "/api/export/csv"):
        response = client.post(path, json={"dataset_id": dataset_id, "sql": sql})
        assert response.status_code == 400
    assert client.get(f"/api/datasets/{dataset_id}/preview").json()["row_count"] == 4


def test_a_blocked_answer_cannot_be_pinned(client):
    dataset_id = upload(client)
    use(FakeLLM(sql_reply("DELETE FROM sales")))
    answer = ask(client, dataset_id, "delete everything").json()
    assert answer["status"] == "blocked" and answer["result"] is None
    assert client.post("/api/dashboard", json={"message_id": answer["message_id"]}).status_code == 404


def test_missing_model_gives_a_clear_503(client):
    dataset_id = upload(client)
    app.dependency_overrides[get_llm] = lambda: LLMClient()
    response = ask(client, dataset_id, "How many?")
    assert response.status_code == 503 and "No language model" in response.json()["detail"]


def test_rate_limit(client, monkeypatch):
    dataset_id = upload(client)
    ratelimit.reset()
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "2")
    get_settings.cache_clear()
    body = {"dataset_id": dataset_id, "sql": "SELECT 1"}
    codes = [client.post("/api/run", json=body).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_metrics_separate_first_try_from_retry(client):
    dataset_id = upload(client)
    bad = sql_reply("SELECT nope FROM sales")
    good = sql_reply("SELECT count(*) AS n FROM sales")
    use(FakeLLM(good, bad, good, bad, bad, bad))
    for question in ("first question", "second question", "third question", "first question"):
        assert ask(client, dataset_id, question).status_code == 200
    data = client.get("/api/metrics").json()
    assert {k: data[k] for k in data if k != "median_duration_ms"} == {
        "questions": 4,
        "served_from_cache": 1,
        "first_try_success": 1,
        "recovered_by_retry": 1,
        "failed_after_retry": 1,
    }


def test_csv_numbers_have_no_floating_point_noise(client):
    dataset_id = upload(client)
    body = {"dataset_id": dataset_id, "sql": "SELECT 314005.4300000001::DOUBLE AS total"}
    export = client.post("/api/export/csv", json=body)
    assert export.content.decode("utf-8-sig").splitlines() == ["total", "314005.43"]


@pytest.mark.parametrize(
    ("mode", "provider", "expected"),
    [("auto", "gemini", True), ("auto", "ollama", False), ("on", "ollama", True), ("off", "gemini", False)],
)
def test_when_column_descriptions_are_written(client, monkeypatch, mode, provider, expected):
    monkeypatch.setenv("LLM_COLUMN_DESCRIPTIONS", mode)
    get_settings.cache_clear()
    dataset_id = upload(client)
    llm = FakeLLM('Sure: {"order_id": "Order number", "region": "Sales region"}')
    llm.providers = lambda: [(provider, "m")]
    add_descriptions(dataset_id, llm)
    columns = client.get(f"/api/datasets/{dataset_id}").json()["columns"]
    assert [c["description"] for c in columns] == (["Order number", "Sales region", ""] if expected else ["", "", ""])


def test_global_rate_limit_holds_across_client_addresses(client, monkeypatch):
    dataset_id = upload(client)
    ratelimit.reset()
    monkeypatch.setenv("GLOBAL_RATE_LIMIT_PER_MINUTE", "1")
    get_settings.cache_clear()
    body = {"dataset_id": dataset_id, "sql": "SELECT 1"}
    assert client.post("/api/run", json=body).status_code == 200
    other = TestClient(app, client=("203.0.113.9", 1234))
    assert other.post("/api/run", json=body).status_code == 429


def test_unknown_ids_are_404(client):
    assert ask(client, "0" * 16, "hello there").status_code == 404
    assert client.get("/api/chats/nope").status_code == 404
    assert client.get("/api/datasets/..%2F..").status_code == 404
