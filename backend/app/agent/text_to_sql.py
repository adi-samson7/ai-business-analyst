"""Question -> SQL -> validate -> execute, sending errors back to the model for up to N retries."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.agent.executor import QueryError, QueryResult, execute
from app.agent.llm import LLMClient
from app.agent.prompt import SYSTEM, TableContext, build_prompt, parse_reply, retry_prompt
from app.agent.validator import SQLValidationError, validate_sql
from app.config import get_settings


@dataclass
class SQLOutcome:
    status: str  # ok | cannot_answer | blocked | error
    sql: str = ""
    result: QueryResult | None = None
    message: str = ""
    attempts: int = 0
    errors: list[str] = field(default_factory=list)
    provider: str = ""
    model: str = ""


def run_sql(dataset_id: str, table_name: str, sql: str) -> tuple[str, QueryResult]:
    clean = validate_sql(sql, [table_name])
    return clean, execute(dataset_id, clean)


def generate_and_run(
    dataset_id: str,
    context: TableContext,
    question: str,
    llm: LLMClient,
    history: list[tuple[str, str]] | None = None,
    few_shot: bool = True,
) -> SQLOutcome:
    settings = get_settings()
    prompt = build_prompt(context, question, history, settings.send_sample_data, few_shot)
    outcome = SQLOutcome(status="error")
    current = prompt

    for attempt in range(1, settings.max_sql_retries + 2):
        # A retry at temperature 0 tends to repeat the same mistake, so loosen it each time.
        temperature = min(0.4 * (attempt - 1), 0.8)
        completion = llm.complete(SYSTEM, current, max_tokens=1024, temperature=temperature)
        outcome.attempts, outcome.provider, outcome.model = attempt, completion.provider, completion.model
        reply = parse_reply(completion.text)
        if reply.cannot_answer:
            outcome.status, outcome.message = "cannot_answer", reply.cannot_answer
            return outcome
        if reply.sql:
            outcome.sql = reply.sql
            try:
                outcome.sql, outcome.result = run_sql(dataset_id, context.table_name, reply.sql)
                outcome.status = "ok"
                return outcome
            except SQLValidationError as exc:
                outcome.errors.append(str(exc))
                if not exc.retryable:
                    outcome.status, outcome.message = "blocked", f"The query was blocked: {exc}"
                    return outcome
            except QueryError as exc:
                outcome.errors.append(str(exc))
        else:
            outcome.errors.append("The reply did not contain a SQL query.")
        current = retry_prompt(prompt, reply.sql, outcome.errors[-1])

    outcome.message = "I could not write a working query for that question. Try rephrasing it."
    return outcome
