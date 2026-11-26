import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "scripts")]

from app.config import get_settings  # noqa: E402
from app.db.appdb import Base, _session_factory  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    """Every test gets its own storage and never calls a real LLM."""
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))
    # Set TEST_DATABASE_URL to run the suite against a throwaway Postgres; its tables are wiped.
    postgres = os.environ.get("TEST_DATABASE_URL", "")
    monkeypatch.setenv("DATABASE_URL", postgres)
    if postgres:
        engine = create_engine(postgres)
        Base.metadata.drop_all(engine)
        Base.metadata.create_all(engine)
        engine.dispose()
    monkeypatch.setenv("LLM_PROVIDERS", "")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setenv("SEND_SAMPLE_DATA", "true")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "1000")
    monkeypatch.setenv("GLOBAL_RATE_LIMIT_PER_MINUTE", "0")
    monkeypatch.setenv("RESULT_ROW_LIMIT", "1000")
    monkeypatch.setenv("QUERY_TIMEOUT_SECONDS", "8")
    monkeypatch.setenv("MAX_UPLOAD_MB", "50")
    get_settings.cache_clear()
    # Tables were just recreated, so the cached engine must not assume they exist.
    _session_factory.cache_clear()
    yield get_settings()
    get_settings.cache_clear()
