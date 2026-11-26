from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

# Repository root locally, /app inside the container.
ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_file_encoding="utf-8", extra="ignore")

    storage_dir: Path = ROOT / "storage"
    samples_dir: Path = ROOT / "data" / "samples"
    database_url: str = ""

    max_upload_mb: int = 50
    # A 100 MB sales export is a little over a million rows.
    max_table_rows: int = 2_000_000
    max_table_columns: int = 200
    result_row_limit: int = 1000
    query_timeout_seconds: float = 8.0
    duckdb_memory_limit: str = "512MB"
    duckdb_threads: int = 2

    llm_providers: str = "gemini,groq,ollama"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:3b"
    llm_timeout_seconds: float = 60.0
    send_sample_data: bool = True
    # auto = only with a hosted model; a local one would delay the first questions.
    llm_column_descriptions: Literal["auto", "on", "off"] = "auto"
    llm_insights: bool = True
    insight_row_limit: int = 30
    max_sql_retries: int = 2

    rate_limit_per_minute: int = 20
    # Across all clients together: protects free LLM quotas even if client addresses are spoofed.
    global_rate_limit_per_minute: int = 90
    cors_origins: str = "http://localhost:5173,http://localhost:8080"

    @property
    def app_db_url(self) -> str:
        return self.database_url or f"sqlite:///{(self.storage_dir / 'app.db').as_posix()}"

    @property
    def raw_dir(self) -> Path:
        return self.storage_dir / "raw"

    @property
    def warehouse_dir(self) -> Path:
        return self.storage_dir / "warehouse"


@lru_cache
def get_settings() -> Settings:
    return Settings()
