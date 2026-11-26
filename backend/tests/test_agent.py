import json

import httpx
import pytest
from helpers import FakeLLM, load_sample, sql_reply

from app.agent.executor import QueryError, QueryTimeout, execute
from app.agent.llm import LLMClient, LLMUnavailable
from app.agent.prompt import build_prompt, is_follow_up, parse_reply
from app.agent.text_to_sql import generate_and_run
from app.config import get_settings
from app.services.answer import table_context


def ask(llm, question="How many orders are there?"):
    dataset = load_sample()
    return generate_and_run(dataset.id, table_context(dataset), question, llm)


def test_good_sql_on_the_first_try():
    outcome = ask(FakeLLM(sql_reply("SELECT count(*) AS orders FROM ecommerce_orders;")))
    assert (outcome.status, outcome.attempts) == ("ok", 1)
    assert outcome.result.rows == [[4000]]


def test_error_is_sent_back_and_the_retry_succeeds():
    llm = FakeLLM(
        sql_reply("SELECT sum(sales) FROM ecommerce_orders"),
        sql_reply("SELECT count(*) FROM ecommerce_orders"),
    )
    outcome = ask(llm)
    assert (outcome.status, outcome.attempts) == ("ok", 2)
    assert "sales" in llm.prompts[1] and "corrected query" in llm.prompts[1]


def test_gives_up_after_two_retries():
    bad = sql_reply("SELECT nope FROM ecommerce_orders")
    llm = FakeLLM(bad, bad, bad)
    outcome = ask(llm)
    assert (outcome.status, outcome.attempts, len(outcome.errors)) == ("error", 3, 3)
    assert llm.temperatures == [0.0, 0.4, 0.8]


def test_follow_up_prompt_builds_on_the_latest_query():
    context = table_context(load_sample())
    history = [("first", "SELECT 1"), ("second", "SELECT 2")]
    prompt = build_prompt(context, "only delivered", history)
    assert prompt.index("Question: first") < prompt.index("Previous question: second")
    assert "Previous SQL:\n```sql\nSELECT 2" in prompt


def test_a_complete_new_question_is_asked_without_history():
    context = table_context(load_sample())
    question = "Show the distribution of orders by payment method"
    assert build_prompt(context, question, [("first", "SELECT 1")]) == build_prompt(context, question)


@pytest.mark.parametrize(
    "question",
    [
        "Now only for delivered orders",
        "Only senior citizens",
        "And by gender instead?",
        "Make it the top 3",
        "Just for the West region",
        "What about total charges?",
        "Show that for the West region only",
        "Can you show those as a monthly trend?",
    ],
)
def test_follow_ups_are_recognised(question):
    assert is_follow_up(question)


@pytest.mark.parametrize(
    "question",
    [
        "How many orders are there in total?",
        "Show total revenue for each month in date order",
        "Which payment method has the highest churn rate?",
        "How many orders in the West region had a discount greater than 10 percent?",
    ],
)
def test_complete_questions_are_not_follow_ups(question):
    assert not is_follow_up(question)


def test_destructive_sql_is_blocked_without_retry():
    llm = FakeLLM(sql_reply("DELETE FROM ecommerce_orders"))
    outcome = ask(llm, "delete all orders")
    assert outcome.status == "blocked"
    assert len(llm.prompts) == 1 and outcome.result is None


def test_cannot_answer():
    outcome = ask(FakeLLM("CANNOT_ANSWER: there is no weather data"), "Was it raining?")
    assert (outcome.status, outcome.message) == ("cannot_answer", "there is no weather data")


def test_row_limit_is_applied(monkeypatch):
    monkeypatch.setenv("RESULT_ROW_LIMIT", "10")
    get_settings.cache_clear()
    outcome = ask(FakeLLM(sql_reply("SELECT * FROM ecommerce_orders ORDER BY revenue DESC LIMIT 500")))
    assert len(outcome.result.rows) == 10 and outcome.result.truncated
    revenue = [row[outcome.result.columns.index("revenue")] for row in outcome.result.rows]
    assert revenue == sorted(revenue, reverse=True)


def test_slow_queries_time_out(monkeypatch):
    monkeypatch.setenv("QUERY_TIMEOUT_SECONDS", "0.5")
    get_settings.cache_clear()
    dataset = load_sample()
    with pytest.raises(QueryTimeout):
        execute(dataset.id, "SELECT count(*) FROM range(100000000) a, range(100000) b WHERE a.range + b.range = -1")


def test_engine_blocks_writes_and_files_even_without_the_validator(tmp_path):
    dataset = load_sample()
    secret = tmp_path / "secret.csv"
    secret.write_text("a\n1\n")
    for sql in [f"SELECT * FROM read_csv('{secret.as_posix()}')", "SELECT * FROM '/etc/hostname.csv'"]:
        with pytest.raises(QueryError):
            execute(dataset.id, sql)
    from app.db import warehouse

    with warehouse.connect_readonly(dataset.id) as con:
        for sql in ["DROP TABLE ecommerce_orders", "SET enable_external_access = true"]:
            with pytest.raises(Exception):
                con.execute(sql)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("```sql\nSELECT 1\n```", "SELECT 1"),
        ("Here you go:\n```\nSELECT 2\n```\nDone.", "SELECT 2"),
        ("SELECT 3", "SELECT 3"),
        ("Sure.\nWITH a AS (SELECT 4) SELECT * FROM a", "WITH a AS (SELECT 4) SELECT * FROM a"),
        ("I am not sure what you mean.", ""),
    ],
)
def test_parse_reply(text, expected):
    assert parse_reply(text).sql == expected


def test_privacy_mode_sends_no_values():
    dataset = load_sample()
    context = table_context(dataset)
    open_prompt = build_prompt(context, "q", send_samples=True)
    private_prompt = build_prompt(context, "q", send_samples=False)
    assert "ORD-1" in open_prompt and "Cash on Delivery" in open_prompt
    assert "ORD-1" not in private_prompt and "Cash on Delivery" not in private_prompt
    assert "order_date (DATE)" in private_prompt


def llm_with(handler, monkeypatch, **env):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    return LLMClient(transport=httpx.MockTransport(handler))


def test_falls_back_to_the_next_provider(monkeypatch):
    seen = []

    def handler(request):
        seen.append(request.url.host)
        if "googleapis" in request.url.host:
            assert request.headers["x-goog-api-key"] == "k1" and "k1" not in str(request.url)
            return httpx.Response(429, headers={"retry-after": "999"})
        assert request.headers["authorization"] == "Bearer k2"
        return httpx.Response(200, json={"choices": [{"message": {"content": "SELECT 1"}}]})

    llm = llm_with(handler, monkeypatch, LLM_PROVIDERS="gemini,groq", GEMINI_API_KEY="k1", GROQ_API_KEY="k2")
    reply = llm.complete("s", "p")
    assert (reply.provider, reply.text) == ("groq", "SELECT 1")
    assert seen == ["generativelanguage.googleapis.com", "api.groq.com"]


def test_gemini_thoughts_are_ignored(monkeypatch):
    def handler(request):
        assert json.loads(request.content)["system_instruction"]["parts"][0]["text"] == "s"
        parts = [{"text": "thinking...", "thought": True}, {"text": "SELECT 1"}]
        return httpx.Response(200, json={"candidates": [{"content": {"parts": parts}}]})

    llm = llm_with(handler, monkeypatch, LLM_PROVIDERS="gemini", GEMINI_API_KEY="k")
    assert llm.complete("s", "p").text == "SELECT 1"


def test_providers_without_keys_are_skipped_and_errors_are_clear(monkeypatch):
    def handler(request):
        raise httpx.ConnectError("refused")

    llm = llm_with(handler, monkeypatch, LLM_PROVIDERS="gemini,groq,ollama")
    assert [p for p, _ in llm.providers()] == ["ollama"]
    with pytest.raises(LLMUnavailable, match="ollama: could not connect"):
        llm.complete("s", "p")
