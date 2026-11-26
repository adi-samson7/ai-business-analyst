from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent.executor import QueryError
from app.agent.text_to_sql import run_sql
from app.agent.validator import SQLValidationError
from app.api.datasets import require_dataset
from app.db.appdb import Chat, Message, Pin, get_db
from app.errors import UserError
from app.ratelimit import limit_requests

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])

MAX_PINS = 24


class PinRequest(BaseModel):
    message_id: int
    title: str = Field(default="", max_length=300)


def _pin(pin: Pin) -> dict:
    return {
        "id": pin.id,
        "dataset_id": pin.dataset_id,
        "title": pin.title,
        "sql": pin.sql,
        "chart": pin.chart,
        "insight": pin.insight,
        "created_at": pin.created_at.isoformat(),
    }


@router.get("/{dataset_id}", dependencies=[Depends(limit_requests)])
def get_dashboard(dataset_id: str, db: Session = Depends(get_db)) -> list[dict]:
    """Pinned charts with fresh results: each pin stores its SQL and is re-run here."""
    dataset = require_dataset(db, dataset_id)
    pins = db.scalars(select(Pin).where(Pin.dataset_id == dataset.id).order_by(Pin.created_at)).all()
    cards = []
    for pin in pins:
        try:
            _, result = run_sql(dataset.id, dataset.table_name, pin.sql)
            cards.append({**_pin(pin), "result": result.as_dict(), "error": ""})
        except (SQLValidationError, QueryError) as exc:
            cards.append({**_pin(pin), "result": None, "error": str(exc)})
    return cards


@router.post("", status_code=201)
def pin_chart(body: PinRequest, db: Session = Depends(get_db)) -> dict:
    """Pin a saved answer. SQL and chart come from the server's copy, not from the request."""
    message = db.get(Message, body.message_id)
    if message is None or message.answer.get("status") != "ok":
        raise UserError("That answer cannot be pinned.", 404)
    dataset_id = db.get(Chat, message.chat_id).dataset_id
    sql = message.answer["sql"]
    existing = db.scalars(select(Pin).where(Pin.dataset_id == dataset_id, Pin.sql == sql)).first()
    if existing:
        return _pin(existing)
    if db.scalar(select(func.count()).select_from(Pin).where(Pin.dataset_id == dataset_id)) >= MAX_PINS:
        raise UserError(f"The dashboard is full ({MAX_PINS} charts). Remove one first.")
    pin = Pin(
        dataset_id=dataset_id,
        title=(body.title.strip() or message.question)[:300],
        sql=sql,
        chart=message.answer["chart"],
        insight=message.answer.get("insight", ""),
    )
    db.add(pin)
    db.commit()
    return _pin(pin)


@router.delete("/{pin_id}", status_code=204)
def unpin(pin_id: str, db: Session = Depends(get_db)) -> None:
    pin = db.get(Pin, pin_id)
    if pin is None:
        raise UserError("Pinned chart not found.", 404)
    db.delete(pin)
    db.commit()
