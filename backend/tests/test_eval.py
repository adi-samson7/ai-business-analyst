"""The accuracy test is only meaningful if the comparison and expected answers are right."""

import json
import sys

import pytest
from generate_sample_data import ecommerce_truth, telecom_truth
from conftest import ROOT

sys.path.insert(0, str(ROOT / "eval"))

from compare import results_match  # noqa: E402

EXPECTED = json.loads((ROOT / "eval" / "expected.json").read_text(encoding="utf-8"))
QUESTIONS = json.loads((ROOT / "eval" / "questions.json").read_text(encoding="utf-8"))


def test_thirty_questions_split_over_two_datasets():
    assert len(QUESTIONS) == 30 and len({q["id"] for q in QUESTIONS}) == 30
    assert {q["dataset"] for q in QUESTIONS} == {"ecommerce_orders", "telecom_churn"}
    assert set(EXPECTED) == {q["id"] for q in QUESTIONS}


def test_expected_answers_agree_with_an_independent_calculation():
    """Recompute some answers from the generator's true records, without any SQL."""
    orders, customers = ecommerce_truth(), telecom_truth()
    assert EXPECTED["E01"] == [[len(orders)]]
    assert EXPECTED["E02"][0][0] == pytest.approx(sum(o["revenue"] for o in orders), abs=0.01)
    assert EXPECTED["E10"] == [[len({o["customer_id"] for o in orders})]]
    assert EXPECTED["E13"] == [[sum(o["region"] == "West" and o["discount_pct"] > 10 for o in orders)]]
    assert EXPECTED["T04"] == [[sum(c["churn"] for c in customers)]]
    assert EXPECTED["T09"] == [[sum(c["senior_citizen"] for c in customers)]]
    top = sorted((c for c in customers if c["total_charges"]), key=lambda c: -c["total_charges"])[:5]
    assert EXPECTED["T15"] == [[c["customer_id"], c["total_charges"]] for c in top]


@pytest.mark.parametrize(
    ("expected", "actual", "ordered"),
    [
        ([[4000]], [[4000]], False),
        ([["North", 10.55], ["East", 3.0]], [[3.0, "East"], [10.6, "North"]], False),
        ([["Electronics"]], [["Electronics", 524877.62]], False),
        ([[True, 72.92], [False, 67.62]], [["No", 67.62], ["Yes", 72.92]], False),
        ([["2025-12-01"]], [[12]], False),
        ([["2025-01-01", 5.0]], [["2025-01", 5.0]], True),
    ],
)
def test_equivalent_answers_match(expected, actual, ordered):
    assert results_match(expected, actual, ordered)


@pytest.mark.parametrize(
    ("expected", "actual", "ordered"),
    [
        ([[4000]], [[4025]], False),
        ([[4000]], [[4000], [1]], False),
        ([["a", 1], ["b", 2]], [["a", 2], ["b", 1]], False),
        ([["a"], ["b"]], [["b"], ["a"]], True),
        ([[32.43]], [[0.3243]], False),
        ([["North", 5]], [["North"]], False),
    ],
)
def test_wrong_answers_do_not_match(expected, actual, ordered):
    assert not results_match(expected, actual, ordered)
