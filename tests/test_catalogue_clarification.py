from pathlib import Path

import pytest

from forgeai.catalogue_clarification import try_catalogue_clarification
from forgeai.contracts import AgentDefinition
from forgeai.documents import load_corpus
from forgeai.runtime import AgentRuntime, ScopeDecision
from forgeai.tools import ToolRegistry

ROWS = (
    "sku,item,daily_rate_inr,refundable_deposit_inr\n"
    "ST-10,Cedar Display Stand,450,1000\n"
    "ST-20,Aluminum Display Stand,750,1800\n"
    "CL-99,Workshop Clamp,250,800\n"
)


def _registry(path: Path, *, rows: str = ROWS, allowed=("csv_lookup",)) -> ToolRegistry:
    (path / "inventory.csv").write_text(rows, encoding="utf-8")
    return ToolRegistry(load_corpus(path), allowed)


@pytest.mark.parametrize(
    "query",
    [
        "What is the daily rate in INR for this stand?",
        "What is the refundable deposit of that display stand?",
        "How much is the deposit for a display stand?",
        "What are the daily rate in INR and refundable deposit in INR for this stand?",
    ],
)
def test_asks_which_source_backed_item_is_meant(tmp_path, query):
    result = try_catalogue_clarification(query, _registry(tmp_path))

    assert result is not None
    assert result.response.status == "clarify"
    assert result.response.text == "Do you mean Cedar Display Stand or Aluminum Display Stand?"
    assert result.response.citations == [chunk.id for chunk in result.evidence]
    assert [chunk.locator for chunk in result.evidence] == ["row 2", "row 3"]


@pytest.mark.parametrize(
    "query",
    [
        "What is the daily rate in INR for this Cedar Display Stand?",
        "What is the daily rate in INR for this ST-10?",
        "What is the daily rate in INR for this clamp?",
        "What is the daily rate in USD for this stand?",
        "What is the shipping fee for this stand?",
        "What is the daily rate and shipping fee for this stand?",
        "Can I reserve this stand?",
        "What is the daily rate for this stand? Is it available tomorrow?",
    ],
)
def test_defers_explicit_items_and_unrelated_requests(tmp_path, query):
    assert try_catalogue_clarification(query, _registry(tmp_path)) is None


@pytest.mark.parametrize(
    "rows",
    [
        ROWS.replace("750", "450.00"),
        ROWS.replace("750", ""),
        ROWS.replace("Aluminum Display Stand", "Cedar Display Stand"),
    ],
)
def test_requires_distinct_options_with_different_comparable_values(tmp_path, rows):
    assert (
        try_catalogue_clarification(
            "What is the daily rate for this stand?", _registry(tmp_path, rows=rows)
        )
        is None
    )


def test_exact_alpha_identifier_takes_precedence_over_a_shared_label(tmp_path):
    rows = ROWS.replace("CL-99", "STAND")

    assert (
        try_catalogue_clarification(
            "What is the daily rate for this stand?", _registry(tmp_path, rows=rows)
        )
        is None
    )


def test_asks_about_all_three_matching_options(tmp_path):
    rows = ROWS + "ST-30,Walnut Display Stand,650,1400\n"
    result = try_catalogue_clarification(
        "What is the daily rate for this display stand?", _registry(tmp_path, rows=rows)
    )

    assert result is not None
    assert all(
        label in result.response.text
        for label in ("Cedar Display Stand", "Aluminum Display Stand", "Walnut Display Stand")
    )
    assert len(result.response.citations) == 3


def test_respects_named_catalogue_and_defers_between_unidentified_catalogues(tmp_path):
    (tmp_path / "external.csv").write_text(
        ROWS.replace("Display Stand", "Outdoor Stand"), encoding="utf-8"
    )
    registry = _registry(tmp_path)

    assert try_catalogue_clarification("What is the daily rate for this stand?", registry) is None
    result = try_catalogue_clarification(
        "What is the daily rate for this stand in inventory.csv?", registry
    )
    assert result is not None
    assert "Cedar Display Stand" in result.response.text


def test_requires_csv_tool_and_csv_source(tmp_path):
    query = "What is the daily rate for this stand?"
    (tmp_path / "policy.md").write_text(
        "Cedar Display Stand costs 450 and Aluminum Display Stand costs 750 per day.",
        encoding="utf-8",
    )

    assert (
        try_catalogue_clarification(query, ToolRegistry(load_corpus(tmp_path), ["csv_lookup"]))
        is None
    )
    assert try_catalogue_clarification(query, _registry(tmp_path, allowed=())) is None


def test_rental_sku_selection_answers_the_original_daily_rate_without_pricing_a_quote():
    class ScopeApprover:
        def generate(self, schema, **_kwargs):
            assert schema is ScopeDecision
            return ScopeDecision(in_scope=True)

    docs = Path(__file__).resolve().parents[1] / "examples/rental/docs"
    runtime = AgentRuntime(
        AgentDefinition(
            system_prompt="Explain the rental rates and terms.",
            tool_ids=["csv_lookup", "calculator"],
        ),
        load_corpus(docs),
        ScopeApprover(),
    )
    reply, turn = runtime.answer_with_trace("What is the daily rate for a light?")

    assert reply.status == "clarify"
    assert turn.follow_up is not None
    assert turn.follow_up.resolve("TL-02") is None
    assert turn.follow_up.resolve("TL-09 for 3 days") is None
    assert turn.follow_up.resolve("What is the stock for TL-09?") is None
    assert (
        turn.follow_up.resolve("SKU #tl-09, please.")
        == "What is the daily rate for Tripod Area Light?"
    )
    question = turn.follow_up.resolve("TL-09")
    assert question == "What is the daily rate for Tripod Area Light?"

    result, trace = runtime.answer_with_trace(question)
    assert result.status == "answer"
    assert result.text == "Daily rate in INR for Tripod Area Light: 750"
    assert [
        (source.source_path, source.locator)
        for source in trace.evidence
        if source.chunk_id in result.citations
    ] == [("rate-card.csv", "row 3")]
    assert [tool.tool_id for tool in trace.tool_results] == ["csv_lookup"]


def test_clarification_preserves_a_named_catalogue_and_refuses_duplicate_ids(tmp_path):
    question = "What is the daily rate for an outdoor stand in inventory.csv?"
    registry = _registry(tmp_path, rows=ROWS.replace("Display Stand", "Outdoor Stand"))
    clarification = try_catalogue_clarification(question, registry)
    assert clarification is not None
    assert clarification.follow_up.resolve("ST-20") == (
        "What is the daily rate for Aluminum Outdoor Stand according to inventory.csv?"
    )

    rows = ROWS.replace("ST-20", "ST-10")
    clarification = try_catalogue_clarification(
        "What is the daily rate for a stand?", _registry(tmp_path, rows=rows)
    )
    assert clarification is not None
    assert clarification.follow_up.resolve("ST-10") is None


def test_rental_sku_selection_preserves_the_original_quote_quantity_and_duration():
    path = Path(__file__).resolve().parents[1] / "examples/rental/docs"
    registry = ToolRegistry(load_corpus(path), ("csv_lookup", "calculator"))
    result = try_catalogue_clarification("Quote 2 lights for 3 days.", registry)
    assert result is not None
    assert result.follow_up.resolve("TL-09") == "quote 2 Tripod Area Light for 3 days."
