"""Freeze the expected answers by running every reference query.

    python eval/build_expected.py          # rewrite eval/expected.json
    python eval/build_expected.py --check  # fail if the answers have drifted (used in CI)
"""

from __future__ import annotations

import json
import sys

from common import EVAL_DIR, load_datasets, load_questions, reference_results, use_temporary_storage

use_temporary_storage()


def main() -> int:
    questions = load_questions()
    expected = reference_results(questions, load_datasets({q["dataset"] for q in questions}))
    path = EVAL_DIR / "expected.json"
    if "--check" in sys.argv:
        if json.loads(path.read_text(encoding="utf-8")) != expected:
            print("expected.json no longer matches the reference queries and sample data.")
            return 1
        print(f"All {len(expected)} expected answers match.")
        return 0
    lines = ",\n".join(f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in expected.items())
    path.write_text("{\n" + lines + "\n}\n", encoding="utf-8")
    for key, rows in expected.items():
        print(key, str(rows)[:150])
    return 0


if __name__ == "__main__":
    sys.exit(main())
