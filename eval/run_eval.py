"""Run the 30-question accuracy test against a real model.

    python eval/run_eval.py                              # providers from .env
    python eval/run_eval.py --providers ollama
    python eval/run_eval.py --providers gemini --delay 5  # stay under free rate limits
    python eval/run_eval.py --min-accuracy 85            # non-zero exit below the target
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import statistics
import sys
import time

from common import EVAL_DIR, load_datasets, load_questions, reference_results, use_temporary_storage
from compare import results_match

use_temporary_storage()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite", choices=["main", "holdout", "followup"], default="main")
    parser.add_argument("--providers", help="override LLM_PROVIDERS, e.g. ollama")
    parser.add_argument("--ids", help="comma-separated question ids")
    parser.add_argument("--delay", type=float, default=0.0, help="seconds to wait between questions")
    parser.add_argument("--no-few-shot", action="store_true")
    parser.add_argument("--full", action="store_true", help="also build the chart and insight, as the app does")
    parser.add_argument("--min-accuracy", type=float, default=0.0)
    args = parser.parse_args()
    if args.providers:
        os.environ["LLM_PROVIDERS"] = args.providers

    from app.agent.describe import add_descriptions, should_describe
    from app.agent.llm import LLMClient, LLMUnavailable
    from app.agent.text_to_sql import generate_and_run
    from app.db.appdb import Dataset, open_session
    from app.services.answer import compose_answer, table_context

    questions = load_questions(args.suite)
    if args.ids:
        wanted = set(args.ids.split(","))
        questions = [q for q in questions if q["id"] in wanted]
    datasets = load_datasets({q["dataset"] for q in questions})
    if args.suite == "main":
        expected = json.loads((EVAL_DIR / "expected.json").read_text(encoding="utf-8"))
    else:
        expected = reference_results(questions, datasets)
    llm = LLMClient()
    print("Providers:", ", ".join(f"{p} ({m})" for p, m in llm.providers()) or "none")
    # Mirror the app: column descriptions are added whenever the app would add them.
    described = should_describe(llm)
    if described:
        for name, dataset in datasets.items():
            add_descriptions(dataset.id, llm)
            with open_session() as db:
                datasets[name] = db.get(Dataset, dataset.id)
    print("Column descriptions:", "on" if described else "off")

    records = []
    for index, q in enumerate(questions):
        if index and args.delay:
            time.sleep(args.delay)
        dataset = datasets[q["dataset"]]
        started = time.perf_counter()
        try:
            history = [(earlier, sql) for earlier, sql in q.get("history", [])]
            outcome = generate_and_run(
                dataset.id, table_context(dataset), q["question"], llm, history, few_shot=not args.no_few_shot
            )
        except LLMUnavailable as exc:
            print(f"{q['id']}  stopped: {exc}")
            return 2
        extras = compose_answer(q["question"], outcome, llm) if args.full else None
        seconds = time.perf_counter() - started
        passed = outcome.status == "ok" and results_match(expected[q["id"]], outcome.result.rows, q.get("ordered", False))
        record = {
            "id": q["id"],
            "question": q["question"],
            "passed": passed,
            "status": outcome.status,
            "attempts": outcome.attempts,
            "seconds": round(seconds, 2),
            "model": outcome.model,
            "sql": outcome.sql,
            "errors": outcome.errors,
            "rows": outcome.result.rows[:10] if outcome.result else None,
        }
        if extras:
            record |= {
                "chart": extras["chart"]["type"] if extras.get("chart") else None,
                "insight": extras.get("insight", ""),
                "insight_source": extras.get("insight_source"),
            }
        records.append(record)
        print(f"{q['id']}  {'PASS' if passed else 'FAIL'}  {seconds:6.1f}s  tries={outcome.attempts}  {q['question']}")

    total = len(records)
    passed = sum(r["passed"] for r in records)
    failed_first = [r for r in records if r["errors"]]
    recovered = [r for r in failed_first if r["status"] == "ok"]
    times = sorted(r["seconds"] for r in records)
    summary = {
        "date": dt.datetime.now().isoformat(timespec="seconds"),
        "suite": args.suite,
        "models": sorted({r["model"] for r in records}),
        "few_shot": not args.no_few_shot,
        "column_descriptions": described,
        "full_answer": args.full,
        "questions": total,
        "passed": passed,
        "accuracy_pct": round(100 * passed / total, 1),
        "first_try_sql_ran": sum(r["status"] == "ok" and r["attempts"] == 1 for r in records),
        "first_try_failed": len(failed_first),
        "recovered_by_retry": len(recovered),
        "recovered_and_correct": sum(r["passed"] for r in recovered),
        "median_seconds": round(statistics.median(times), 2),
        "p90_seconds": times[max(0, int(round(0.9 * total)) - 1)],
        "max_seconds": times[-1],
    }
    results_dir = EVAL_DIR / "results"
    results_dir.mkdir(exist_ok=True)
    output = results_dir / f"{dt.datetime.now():%Y%m%d-%H%M%S}.json"
    output.write_text(json.dumps({"summary": summary, "records": records}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    print("Details:", output)
    return 0 if summary["accuracy_pct"] >= args.min_accuracy else 1


if __name__ == "__main__":
    sys.exit(main())
