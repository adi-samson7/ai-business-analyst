"""Shared setup for the evaluation scripts: load the two sample datasets into temp storage."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVAL_DIR = ROOT / "eval"
sys.path.insert(0, str(ROOT / "backend"))


def use_temporary_storage() -> None:
    """Call before importing anything that reads settings."""
    os.environ["STORAGE_DIR"] = tempfile.mkdtemp(prefix="aiba-eval-")
    os.environ["DATABASE_URL"] = ""


def load_questions(suite: str = "main") -> list[dict]:
    name = "questions.json" if suite == "main" else f"{suite}_questions.json"
    return json.loads((EVAL_DIR / name).read_text(encoding="utf-8"))


def load_datasets(names: set[str]) -> dict:
    from app.config import get_settings
    from app.db.appdb import open_session
    from app.ingestion.pipeline import ingest_file

    def path_for(name: str) -> Path:
        # Held-out data lives next to the questions; the app's samples live in data/samples.
        local = EVAL_DIR / f"{name}.csv"
        return local if local.exists() else get_settings().samples_dir / f"{name}.csv"

    with open_session() as db:
        return {name: ingest_file(db, path_for(name), f"{name}.csv", sample_name=name) for name in sorted(names)}


def reference_results(questions: list[dict], datasets: dict) -> dict:
    from app.agent.text_to_sql import run_sql

    expected = {}
    for q in questions:
        dataset = datasets[q["dataset"]]
        rows = run_sql(dataset.id, dataset.table_name, q["sql"])[1].rows
        # Without ORDER BY the engine may return groups in any order; sort for a stable file.
        expected[q["id"]] = rows if q.get("ordered") else sorted(rows, key=json.dumps)
    return expected
