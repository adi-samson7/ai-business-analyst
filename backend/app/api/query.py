import csv
import io
from statistics import median

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent.executor import QueryError
from app.agent.llm import LLMClient, LLMUnavailable
from app.agent.text_to_sql import run_sql
from app.agent.validator import MAX_SQL_LENGTH, SQLValidationError
from app.api.datasets import require_dataset
from app.db.appdb import Chat, Message, QueryLog, get_db
from app.errors import UserError
from app.ratelimit import limit_requests
from app.services.answer import answer_edited_sql, answer_question

router = APIRouter(prefix="/api", tags=["questions"])


class AskRequest(BaseModel):
    dataset_id: str
    question: str = Field(min_length=2, max_length=500)
    chat_id: str | None = None


class RunRequest(BaseModel):
    dataset_id: str
    sql: str = Field(min_length=1, max_length=MAX_SQL_LENGTH)
    question: str = Field(default="Edited query", max_length=500)
    chat_id: str | None = None


class ExportRequest(BaseModel):
    dataset_id: str
    sql: str = Field(min_length=1, max_length=MAX_SQL_LENGTH)


def get_llm() -> LLMClient:
    return LLMClient()


@router.post("/ask", dependencies=[Depends(limit_requests)])
def ask(body: AskRequest, db: Session = Depends(get_db), llm: LLMClient = Depends(get_llm)) -> dict:
    dataset = require_dataset(db, body.dataset_id)
    question = body.question.strip()
    if not question:
        raise UserError("Type a question first.")
    try:
        return answer_question(db, dataset, question, body.chat_id, llm)
    except LLMUnavailable as exc:
        raise UserError(str(exc), 503) from exc


@router.post("/run", dependencies=[Depends(limit_requests)])
def run(body: RunRequest, db: Session = Depends(get_db)) -> dict:
    dataset = require_dataset(db, body.dataset_id)
    return answer_edited_sql(db, dataset, body.question.strip() or "Edited query", body.sql, body.chat_id)


def _csv_cell(value: object) -> object:
    # Spreadsheet apps execute cells starting with these characters as formulas.
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    if isinstance(value, float):
        return f"{value:.15g}"  # 314005.43 rather than 314005.4300000001
    return "" if value is None else value


@router.post("/export/csv", dependencies=[Depends(limit_requests)])
def export_csv(body: ExportRequest, db: Session = Depends(get_db)) -> Response:
    dataset = require_dataset(db, body.dataset_id)
    try:
        _, result = run_sql(dataset.id, dataset.table_name, body.sql)
    except (SQLValidationError, QueryError) as exc:
        raise UserError(str(exc)) from exc
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([_csv_cell(c) for c in result.columns])
    writer.writerows([_csv_cell(v) for v in row] for row in result.rows)
    return Response(
        # The byte-order mark lets Excel recognise UTF-8.
        content="﻿" + buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{dataset.table_name}_result.csv"'},
    )


@router.get("/metrics")
def metrics(db: Session = Depends(get_db)) -> dict:
    """First-try versus retry success, from the query log. Counts only, no question text."""

    def count(*conditions) -> int:
        return db.scalar(select(func.count()).select_from(QueryLog).where(*conditions))

    live = QueryLog.cached.is_(False)
    retried = QueryLog.attempts > 1
    durations = db.scalars(select(QueryLog.duration_ms).order_by(QueryLog.id.desc()).limit(1000)).all()
    return {
        "questions": count(),
        "served_from_cache": count(QueryLog.cached.is_(True)),
        "first_try_success": count(live, QueryLog.success.is_(True), QueryLog.attempts == 1),
        "recovered_by_retry": count(live, QueryLog.success.is_(True), retried),
        "failed_after_retry": count(live, QueryLog.success.is_(False), retried),
        "median_duration_ms": median(durations) if durations else None,
    }


@router.get("/chats")
def list_chats(dataset_id: str, db: Session = Depends(get_db)) -> list[dict]:
    chats = db.scalars(select(Chat).where(Chat.dataset_id == dataset_id).order_by(Chat.created_at.desc())).all()
    return [{"id": c.id, "title": c.title, "created_at": c.created_at.isoformat()} for c in chats]


def _require_chat(db: Session, chat_id: str) -> Chat:
    chat = db.get(Chat, chat_id)
    if chat is None:
        raise UserError("Chat not found.", 404)
    return chat


@router.get("/chats/{chat_id}")
def get_chat(chat_id: str, db: Session = Depends(get_db)) -> dict:
    chat = _require_chat(db, chat_id)
    messages = db.scalars(select(Message).where(Message.chat_id == chat.id).order_by(Message.id)).all()
    return {
        "id": chat.id,
        "dataset_id": chat.dataset_id,
        "title": chat.title,
        "messages": [{"chat_id": chat.id, "message_id": m.id, "question": m.question, **m.answer} for m in messages],
    }


@router.delete("/chats/{chat_id}", status_code=204)
def delete_chat(chat_id: str, db: Session = Depends(get_db)) -> None:
    chat = _require_chat(db, chat_id)
    for message in db.scalars(select(Message).where(Message.chat_id == chat.id)):
        db.delete(message)
    db.flush()
    db.delete(chat)
    db.commit()
