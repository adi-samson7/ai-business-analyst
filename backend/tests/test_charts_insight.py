import pytest
from helpers import FakeLLM, result

from app.agent.charts import pick_chart
from app.agent.insight import generate_insight, numbers_are_grounded, summarise

BY_REGION = result(["region", "total_revenue"], ["VARCHAR", "DOUBLE"], [["North", 314005.43], ["East", 186991.44]])


def chart(columns, types, rows, question="q"):
    return pick_chart(question, result(columns, types, rows))


def test_category_and_number_is_a_bar():
    spec = pick_chart("Revenue by region", BY_REGION)
    assert (spec["type"], spec["x"], spec["y"]) == ("bar", "region", ["total_revenue"])


def test_date_and_number_is_a_line():
    spec = chart(["month", "revenue"], ["DATE", "DOUBLE"], [["2025-01-01", 1.0], ["2025-02-01", 2.0]])
    assert (spec["type"], spec["x"]) == ("line", "month")


def test_year_numbers_are_treated_as_time():
    spec = chart(["signup_year", "customers"], ["BIGINT", "BIGINT"], [[2023, 5], [2024, 9]])
    assert (spec["type"], spec["x"], spec["y"]) == ("line", "signup_year", ["customers"])


def test_long_format_time_series_gets_one_line_per_category():
    rows = [[m, r, 1.0] for m in ("2025-01-01", "2025-02-01") for r in ("N", "S")]
    spec = chart(["month", "region", "revenue"], ["DATE", "VARCHAR", "DOUBLE"], rows)
    assert (spec["type"], spec["series"]) == ("line", "region")


def test_share_question_is_a_pie_but_rates_are_not():
    rows = [["DSL", 979], ["Fiber", 1375]]
    assert chart(["service", "customers"], ["VARCHAR", "BIGINT"], rows, "Distribution of customers by service")["type"] == "pie"
    rates = [["DSL", 20.0], ["Fiber", 40.0]]
    assert chart(["service", "churn_rate_pct"], ["VARCHAR", "DOUBLE"], rates, "Breakdown of churn rate")["type"] == "bar"


def test_two_numbers_make_a_scatter():
    rows = [[i, i * 2.0] for i in range(50)]
    spec = chart(["tenure_months", "total_charges"], ["BIGINT", "DOUBLE"], rows)
    assert (spec["type"], spec["x"], spec["y"]) == ("scatter", "tenure_months", ["total_charges"])


def test_id_columns_are_labels_not_measures():
    spec = chart(["customer_id", "total"], ["BIGINT", "DOUBLE"], [[1, 5.0], [2, 4.0]])
    assert (spec["type"], spec["x"], spec["y"]) == ("bar", "customer_id", ["total"])


def test_measures_on_different_scales_are_not_mixed_on_one_axis():
    rows = [["a", 100000.0, 4.2], ["b", 90000.0, 3.9]]
    assert chart(["g", "revenue", "rating"], ["VARCHAR", "DOUBLE", "DOUBLE"], rows)["y"] == ["revenue"]


def test_single_row_is_a_kpi():
    assert chart(["orders"], ["BIGINT"], [[4000]])["type"] == "kpi"


@pytest.mark.parametrize(
    ("columns", "types", "rows"),
    [
        (["a"], ["VARCHAR"], [["x"], ["y"]]),
        (["g", "n"], ["VARCHAR", "BIGINT"], [[str(i), i] for i in range(100)]),
        (["n"], ["BIGINT"], []),
    ],
)
def test_unchartable_results_fall_back_to_a_table(columns, types, rows):
    assert chart(columns, types, rows)["type"] == "table"


@pytest.mark.parametrize(
    "text",
    [
        "North leads with 314,005.43 and East trails at 186,991.44.",
        "North earned about 314,005; East about 187 thousand.",
        "Across 2 regions, North is highest.",
    ],
)
def test_numbers_from_the_result_are_accepted(text):
    assert numbers_are_grounded(text, "Revenue by region", BY_REGION)


@pytest.mark.parametrize("text", ["North grew 45% to 314,005.43.", "East made 190,500.", "North earned 5 million."])
def test_invented_numbers_are_rejected(text):
    assert not numbers_are_grounded(text, "Revenue by region", BY_REGION)


def test_model_insight_is_used_when_grounded():
    text = "North has the highest total revenue at 314,005.43."
    assert generate_insight("q", BY_REGION, FakeLLM(text)) == (text, "model")


def test_invented_insight_falls_back_to_the_summary():
    text, source = generate_insight("q", BY_REGION, FakeLLM("Revenue jumped 300% to 999,999."))
    assert source == "summary" and "North" in text and "314,005.43" in text


@pytest.mark.parametrize("text", ["797", "The rows show revenue for each region in order."])
def test_replies_that_say_nothing_fall_back_to_the_summary(text):
    assert generate_insight("q", BY_REGION, FakeLLM(text))[1] == "summary"


def test_a_single_value_needs_no_model_call():
    llm = FakeLLM()
    assert generate_insight("q", result(["orders"], ["BIGINT"], [[4000]]), llm)[1] == "summary"
    assert llm.prompts == []


def test_summary_for_one_row_and_no_rows():
    assert summarise(result(["orders"], ["BIGINT"], [[4000]])) == "The result is orders: 4,000."
    assert summarise(result(["orders"], ["BIGINT"], [])) == "No rows matched this question."
