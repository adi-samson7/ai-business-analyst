from app.agent.executor import QueryResult
from app.agent.llm import Completion
from app.config import get_settings
from app.db.appdb import open_session
from app.ingestion.pipeline import ingest_file


class FakeLLM:
    """Replies with the queued texts in order and records the prompts it received."""

    def __init__(self, *replies: str):
        self.replies = list(replies)
        self.prompts: list[str] = []
        self.temperatures: list[float] = []

    def providers(self):
        return [("fake", "fake-model")]

    def complete(self, system, prompt, max_tokens=0, temperature=0.0):
        self.prompts.append(prompt)
        self.temperatures.append(temperature)
        if not self.replies:
            raise AssertionError("the model was called more often than expected")
        return Completion(self.replies.pop(0), "fake", "fake-model")


def sql_reply(sql: str) -> str:
    return f"```sql\n{sql}\n```"


def load_sample(name: str = "ecommerce_orders"):
    with open_session() as db:
        return ingest_file(db, get_settings().samples_dir / f"{name}.csv", f"{name}.csv")


def result(columns: list[str], types: list[str], rows: list[list]) -> QueryResult:
    return QueryResult(columns, types, rows, False, 0.0)
