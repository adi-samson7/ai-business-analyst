"""Question answering: cache -> text-to-SQL -> chart -> insight -> save to chat history."""

from __future__ import annotations

import hashlib
import json
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.charts import pick_chart
from app.agent.executor import QueryError
from app.agent.insight import generate_insight, summarise
from app.agent.llm import LLMClient
from app.agent.prompt import TableContext, is_follow_up
from app.agent.text_to_sql import SQLOutcome, generate_and_run, run_sql
from app.agent.validator import SQLValidationError
from app.config import get_settings
from app.db.appdb import CachedQuery, Chat, Dataset, Message, QueryLog
from app.errors import UserError

HISTORY_TURNS = 3
# Rows kept with each saved message. The full result can be re-run from its SQL.
STORED_ROWS = 200


def table_context(dataset: Dataset) -> TableContext:
    return TableContext(dataset.table_name, dataset.row_count, dataset.columns, dataset.sample_rows)


def compose_answer(question: str, outcome: SQLOutcome, llm: LLMClient, cached_insight: str = "") -> dict:
    if outcome.status != "ok":
        return {"chart": None, "insight": "", "insight_source": None}
    if cached_insight:
        insight, source = cached_insight, "model"
    else:
        insight, source = generate_insight(question, outcome.result, llm)
    return {"chart": pick_chart(question, outcome.result), "insight": insight, "insight_source": source}


def _cache_key(dataset_id: str, question: str, history: list[tuple[str, str]]) -> str:
    settings = get_settings()
    material = [dataset_id, " ".join(question.lower().split()), history, settings.send_sample_data]
    return hashlib.sha256(json.dumps(material).encode()).hexdigest()


def _history(db: Session, chat_id: str) -> list[tuple[str, str]]:
    messages = db.scalars(
        select(Message).where(Message.chat_id == chat_id).order_by(Message.id.desc()).limit(10)
    ).all()
    turns = [(m.question, m.answer["sql"]) for m in reversed(messages) if m.answer.get("status") == "ok"]
    return turns[-HISTORY_TURNS:]


def _from_cache(db: Session, key: str, dataset: Dataset) -> tuple[SQLOutcome, str] | None:
    entry = db.get(CachedQuery, key)
    if entry is None:
        return None
    try:
        sql, result = run_sql(dataset.id, dataset.table_name, entry.sql)
    except (SQLValidationError, QueryError):
        db.delete(entry)
        return None
    return SQLOutcome(status="ok", sql=sql, result=result, model=entry.model), entry.insight


def resolve_chat(db: Session, dataset: Dataset, chat_id: str | None) -> Chat | None:
    if not chat_id:
        return None
    chat = db.get(Chat, chat_id)
    if chat is None or chat.dataset_id != dataset.id:
        raise UserError("Chat not found.", 404)
    return chat


def answer_question(db: Session, dataset: Dataset, question: str, chat_id: str | None, llm: LLMClient) -> dict:
    started = time.perf_counter()
    chat = resolve_chat(db, dataset, chat_id)
    history = _history(db, chat.id) if chat and is_follow_up(question) else []
    key = _cache_key(dataset.id, question, history)

    cached = _from_cache(db, key, dataset)
    if cached:
        outcome, cached_insight = cached
    else:
        outcome, cached_insight = generate_and_run(dataset.id, table_context(dataset), question, llm, history), ""
    extras = compose_answer(question, outcome, llm, cached_insight)
    duration_ms = round((time.perf_counter() - started) * 1000, 1)

    answer = {
        "status": outcome.status,
        "sql": outcome.sql,
        "message": outcome.message,
        "result": outcome.result.as_dict() if outcome.result else None,
        **extras,
        "attempts": outcome.attempts,
        "cached": cached is not None,
        "model": outcome.model,
        "duration_ms": duration_ms,
    }

    if outcome.status == "ok" and not cached:
        # Only model-written insights are cached, so a fallback summary is retried next time.
        insight = answer["insight"] if answer["insight_source"] == "model" else ""
        db.merge(CachedQuery(key=key, dataset_id=dataset.id, sql=outcome.sql, insight=insight, model=outcome.model))
    db.add(
        QueryLog(
            dataset_id=dataset.id,
            attempts=outcome.attempts,
            success=outcome.status == "ok",
            cached=cached is not None,
            duration_ms=duration_ms,
            model=outcome.model,
        )
    )
    return _save(db, dataset, chat, question, answer)


def answer_edited_sql(db: Session, dataset: Dataset, question: str, sql: str, chat_id: str | None) -> dict:
    """Run SQL the user edited. It goes through the same validator and limits."""
    chat = resolve_chat(db, dataset, chat_id)
    started = time.perf_counter()
    try:
        clean, result = run_sql(dataset.id, dataset.table_name, sql)
    except (SQLValidationError, QueryError) as exc:
        raise UserError(str(exc)) from exc
    answer = {
        "status": "ok",
        "sql": clean,
        "message": "",
        "result": result.as_dict(),
        "chart": pick_chart(question, result),
        "insight": summarise(result),
        "insight_source": "summary",
        "attempts": 0,
        "cached": False,
        "model": "edited by you",
        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
    }
    return _save(db, dataset, chat, question, answer)


def _save(db: Session, dataset: Dataset, chat: Chat | None, question: str, answer: dict) -> dict:
    if chat is None:
        chat = Chat(dataset_id=dataset.id, title=question[:200])
        db.add(chat)
        db.flush()
    stored = dict(answer)
    if stored["result"]:
        stored["result"] = {
            **stored["result"],
            "rows": stored["result"]["rows"][:STORED_ROWS],
            "truncated": stored["result"]["truncated"] or len(stored["result"]["rows"]) > STORED_ROWS,
        }
    message = Message(chat_id=chat.id, question=question, answer=stored)
    db.add(message)
    db.commit()
    return {"chat_id": chat.id, "message_id": message.id, "question": question, **answer}
