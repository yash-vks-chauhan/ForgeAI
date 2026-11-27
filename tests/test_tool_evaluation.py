from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from forgeai.catalogue_quote import try_catalogue_quote
from forgeai.documents import load_corpus
from forgeai.tool_evaluation import (
    CalculationExpectation,
    CsvLookupExpectation,
    ToolExpectation,
    evaluate_tool_behavior,
)
from forgeai.tools import ToolRegistry

RENTAL_DOCS = Path(__file__).resolve().parents[1] / "examples" / "rental" / "docs"


@pytest.fixture
def rental_registry():
    return ToolRegistry(load_corpus(RENTAL_DOCS), ["csv_lookup", "calculator"])


@pytest.fixture
def quote_expectation(rental_registry):
    document = next(doc for doc in rental_registry.corpus.documents if doc.path == "rate-card.csv")
    return ToolExpectation(
        csv_lookup=CsvLookupExpectation(
            document_id=document.id,
            chunk_id=f"{document.id}:r2",
            values={
                "sku": "TL-04",
                "item": "LED Work Light",
                "daily_rate_inr": "450",
                "refundable_deposit_inr": "1000",
            },
            keys=["sku", "item"],
        ),
        calculations=[
            CalculationExpectation(label="rental_charge", expression="450 * 3 * 2", value=2700),
            CalculationExpectation(label="refundable_deposit", expression="1000 * 2", value=2000),
            CalculationExpectation(
                label="pickup_total", expression="450 * 3 * 2 + 1000 * 2", value=4700
            ),
        ],
    )


@pytest.fixture
def quote_trace(rental_registry):
    quote = try_catalogue_quote("Quote two TL-04 units for three rental days.", rental_registry)
    assert quote is not None
    assert quote.response.text.splitlines()[-1] == "Pickup total: INR 4,700"
    return quote.tool_results


def _failed_kinds(result):
    return {check.kind for check in result.checks if not check.passed}


def test_rental_quote_scores_lookup_operands_results_and_order(quote_expectation, quote_trace):
    replay = ToolExpectation.model_validate_json(quote_expectation.model_dump_json())
    result = evaluate_tool_behavior(replay, quote_trace)
    assert result.outcome == "pass"
    assert {check.kind for check in result.checks} == {
        "csv_lookup_call",
        "csv_lookup_arguments",
        "csv_lookup_row",
        "calculator_call",
        "calculator_entries",
        "calculator_arguments",
        "calculator_result",
        "tool_order",
    }


@pytest.mark.parametrize(
    ("change", "kind"),
    [
        ("wrong_row", "csv_lookup_row"),
        ("wrong_identifier", "csv_lookup_arguments"),
        ("wrong_operands_same_result", "calculator_arguments"),
        ("wrong_result_same_operands", "calculator_result"),
        ("wrong_order", "tool_order"),
        ("missing_calculator", "calculator_call"),
        ("extra_calculation", "calculator_entries"),
    ],
)
def test_matching_answer_value_cannot_mask_tool_behavior_failure(
    change, kind, quote_expectation, quote_trace
):
    lookup, calculator = quote_trace
    entries = calculator.data["results"]
    if change == "wrong_row":
        lookup = replace(lookup, citations=(f"{lookup.data['document_id']}:r3",))
    elif change == "wrong_identifier":
        lookup = replace(lookup, data={**lookup.data, "column": "daily_rate_inr", "value": "450"})
    elif change == "wrong_operands_same_result":
        entries = [*entries[:-1], {**entries[-1], "expression": "900 * 3 + 1000 * 2"}]
    elif change == "wrong_result_same_operands":
        entries = [*entries[:-1], {**entries[-1], "value": "5000"}]
    elif change == "extra_calculation":
        entries = [*entries, {"label": "unnecessary", "expression": "1000", "value": "1000"}]

    calculator = replace(calculator, data={"results": entries})
    trace = (lookup, calculator)
    if change == "wrong_order":
        trace = (calculator, lookup)
    elif change == "missing_calculator":
        trace = (lookup,)
    result = evaluate_tool_behavior(quote_expectation, trace)
    assert result.outcome == "fail"
    assert _failed_kinds(result) == {kind}


def test_rental_deposit_can_use_an_alternate_exact_key_without_arithmetic(
    rental_registry, quote_expectation
):
    csv = quote_expectation.csv_lookup
    expectation = ToolExpectation(csv_lookup=csv, forbidden_tools=["calculator"])
    lookup = rental_registry.run(
        "csv_lookup",
        {"document_id": csv.document_id, "column": "ITEM", "value": " led WORK light "},
    )
    assert evaluate_tool_behavior(expectation, [lookup]).outcome == "pass"
    assert _failed_kinds(evaluate_tool_behavior(expectation, [])) == {"csv_lookup_call"}

    unnecessary = rental_registry.run("calculator", {"expression": "1000"})
    observed = evaluate_tool_behavior(expectation, [lookup, unnecessary])
    assert _failed_kinds(observed) == {"forbidden_tool"}


def test_csv_selector_preserves_an_exact_header_with_outer_whitespace(tmp_path):
    (tmp_path / "catalogue.csv").write_text("sku ,price\nT-1,11.50\n", encoding="utf-8")
    corpus = load_corpus(tmp_path)
    document = corpus.documents[0]
    row = corpus.csv_rows[document.id][0]
    expectation = ToolExpectation(
        csv_lookup=CsvLookupExpectation(
            document_id=document.id, chunk_id=row.chunk_id, values=row.values, keys=["sku "]
        )
    )
    lookup = ToolRegistry(corpus, ["csv_lookup"]).run(
        "csv_lookup", {"document_id": document.id, "column": "sku ", "value": "T-1"}
    )
    assert evaluate_tool_behavior(expectation, [lookup]).outcome == "pass"


def test_ambiguous_quote_checks_that_no_calculation_was_attempted(quote_trace):
    expectation = ToolExpectation(forbidden_tools=["calculator"])
    lookup, calculator = quote_trace
    assert evaluate_tool_behavior(expectation, []).outcome == "pass"
    assert evaluate_tool_behavior(expectation, [lookup]).outcome == "pass"
    assert _failed_kinds(evaluate_tool_behavior(expectation, [lookup, calculator])) == {
        "forbidden_tool"
    }
    assert _failed_kinds(
        evaluate_tool_behavior(expectation, [], ["Invalid calculator arguments"])
    ) == {"rejected_call"}


def test_calculator_handles_scalar_and_bundled_evidence_with_the_same_operands(rental_registry):
    expectation = ToolExpectation(
        calculations=[CalculationExpectation(expression="12.50 * (2 * 3)", value=Decimal("75"))]
    )
    for expression in ("(+3 * 12.500) * 2", "due = 2 * 3 * 12.5"):
        result = rental_registry.run("calculator", {"expression": expression})
        assert evaluate_tool_behavior(expectation, [result]).outcome == "pass"


def test_calculator_does_not_reorder_subtraction(rental_registry):
    expectation = ToolExpectation(
        calculations=[CalculationExpectation(expression="8 - (7 - 4)", value=Decimal("5"))]
    )
    result = rental_registry.run("calculator", {"expression": "(8 - 7) + 4"})
    assert _failed_kinds(evaluate_tool_behavior(expectation, [result])) == {"calculator_arguments"}


def test_invalid_expectations_are_rejected_at_load_time():
    with pytest.raises(ValidationError, match="valid calculator expression"):
        CalculationExpectation(expression="rate * 3", value=20)
    with pytest.raises(ValidationError, match="required and forbidden"):
        ToolExpectation(
            calculations=[CalculationExpectation(expression="10 * 2", value=20)],
            forbidden_tools=["calculator"],
        )
