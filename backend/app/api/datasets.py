import re
import shutil
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, Query, UploadFile
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.agent.describe import add_descriptions
from app.config import get_settings
from app.db import warehouse
from app.db.appdb import CachedQuery, Chat, Dataset, Message, Pin, QueryLog, get_db, new_id
from app.errors import UserError
from app.ingestion.pipeline import ingest_file
from app.ingestion.profiler import quote
from app.ingestion.reader import SUPPORTED
from app.ratelimit import limit_requests
from app.serialize import json_value

router = APIRouter(prefix="/api", tags=["datasets"])


def summary(dataset: Dataset) -> dict:
    return {
        "id": dataset.id,
        "name": dataset.name,
        "table_name": dataset.table_name,
        "source_filename": dataset.source_filename,
        "sample_name": dataset.sample_name,
        "row_count": dataset.row_count,
        "column_count": len(dataset.columns),
        "created_at": dataset.created_at.isoformat(),
    }


def detail(dataset: Dataset) -> dict:
    return {**summary(dataset), "columns": dataset.columns, "sample_rows": dataset.sample_rows, "cleaning": dataset.cleaning}


def require_dataset(db: Session, dataset_id: str) -> Dataset:
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise UserError("Dataset not found.", 404)
    return dataset


def _save_upload(file: UploadFile, target: Path, limit_mb: int) -> None:
    limit = limit_mb * 1024 * 1024
    written = 0
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open("wb") as handle:
            while chunk := file.file.read(1024 * 1024):
                written += len(chunk)
                if written > limit:
                    raise UserError(f"The file is larger than the {limit_mb} MB limit.", 413)
                handle.write(chunk)
    except Exception:
        target.unlink(missing_ok=True)
        raise


def _ingest_stored(db: Session, stored: Path, filename: str, sample_name: str | None = None) -> Dataset:
    try:
        dataset = ingest_file(db, stored, filename, sample_name)
    except Exception:
        stored.unlink(missing_ok=True)
        raise
    stored.replace(stored.with_name(f"{dataset.id}{stored.suffix}"))
    return dataset


@router.get("/datasets")
def list_datasets(db: Session = Depends(get_db)) -> list[dict]:
    rows = db.scalars(select(Dataset).order_by(Dataset.created_at.desc())).all()
    return [summary(d) for d in rows]


@router.post("/datasets", status_code=201, dependencies=[Depends(limit_requests)])
def upload_dataset(file: UploadFile, background: BackgroundTasks, db: Session = Depends(get_db)) -> dict:
    settings = get_settings()
    filename = Path(file.filename or "data.csv").name
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED:
        raise UserError("Unsupported file type. Upload a .csv, .tsv or .xlsx file.")
    stored = settings.raw_dir / f"upload-{new_id()}{suffix}"
    _save_upload(file, stored, settings.max_upload_mb)
    dataset = _ingest_stored(db, stored, filename)
    background.add_task(add_descriptions, dataset.id)
    return detail(dataset)


@router.get("/samples")
def list_samples() -> list[str]:
    return sorted(p.stem for p in get_settings().samples_dir.glob("*.csv"))


@router.post("/samples/{name}", status_code=201, dependencies=[Depends(limit_requests)])
def load_sample(name: str, background: BackgroundTasks, db: Session = Depends(get_db)) -> dict:
    settings = get_settings()
    source = settings.samples_dir / f"{name}.csv"
    if not re.fullmatch(r"[a-z0-9_]+", name) or not source.is_file():
        raise UserError("Sample dataset not found.", 404)
    existing = db.scalars(select(Dataset).where(Dataset.sample_name == name)).first()
    if existing is not None:
        if warehouse.database_path(existing.id).exists():
            return detail(existing)
        _remove_dataset(db, existing)
    stored = settings.raw_dir / f"upload-{new_id()}.csv"
    stored.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, stored)
    dataset = _ingest_stored(db, stored, source.name, sample_name=name)
    background.add_task(add_descriptions, dataset.id)
    return detail(dataset)


@router.get("/datasets/{dataset_id}")
def get_dataset(dataset_id: str, db: Session = Depends(get_db)) -> dict:
    return detail(require_dataset(db, dataset_id))


@router.get("/datasets/{dataset_id}/preview")
def preview(dataset_id: str, limit: int = Query(20, ge=1, le=200), db: Session = Depends(get_db)) -> dict:
    dataset = require_dataset(db, dataset_id)
    with warehouse.connect_readonly(dataset.id) as con:
        cursor = con.execute(f"SELECT * FROM {quote(dataset.table_name)} LIMIT {int(limit)}")
        columns = [d[0] for d in cursor.description]
        rows = [[json_value(v) for v in row] for row in cursor.fetchall()]
    return {"columns": columns, "rows": rows, "row_count": dataset.row_count}


def _remove_dataset(db: Session, dataset: Dataset) -> None:
    chat_ids = select(Chat.id).where(Chat.dataset_id == dataset.id)
    db.execute(delete(Message).where(Message.chat_id.in_(chat_ids)))
    for model in (Chat, Pin, CachedQuery, QueryLog):
        db.execute(delete(model).where(model.dataset_id == dataset.id))
    dataset_id = dataset.id
    db.delete(dataset)
    db.commit()
    warehouse.delete_database(dataset_id)
    for raw in get_settings().raw_dir.glob(f"{dataset_id}.*"):
        raw.unlink(missing_ok=True)


@router.delete("/datasets/{dataset_id}", status_code=204)
def delete_dataset(dataset_id: str, db: Session = Depends(get_db)) -> None:
    _remove_dataset(db, require_dataset(db, dataset_id))
