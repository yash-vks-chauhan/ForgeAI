import json
from dataclasses import replace

import pytest

from forgeai.documents import load_corpus
from forgeai.purchase_quote import prepare_purchase_quote, purchase_pricing_evidence
from forgeai.source_policy import SOURCE_POLICY_FILENAME
from forgeai.tools import ToolError, ToolRegistry

RULE = (
    "Multiply the catalogue unit price by the requested quantity to calculate the quote subtotal."
)
QUOTE = "Quote 3 units of SP-042"


def _source(revision="r1", **overrides):
    return {
        "path": f"{revision}.csv",
        "supplier": "Fictional Marine Supply",
        "revision": revision,
        "status": "approved",
        "effective_from": "2026-11-01",
        **overrides,
    }


def _registry(tmp_path, catalogues, *, rule=RULE, tools=("csv_lookup", "calculator")):
    (tmp_path / "orders.md").write_text(f"# Purchasing policy\n\n{rule}\n", encoding="utf-8")
    policy = {
        "schema_version": 1,
        "as_of": "2026-11-27",
        "purchasing_policy": "orders.md",
        "catalogues": [entry for entry, _ in catalogues],
    }
    (tmp_path / SOURCE_POLICY_FILENAME).write_text(json.dumps(policy), encoding="utf-8")
    for entry, record in catalogues:
        (tmp_path / entry["path"]).write_text(
            f"part_number,description,unit,currency,unit_price\n{record}\n", encoding="utf-8"
        )
    return ToolRegistry(load_corpus(tmp_path), tools)


@pytest.mark.parametrize(
    "question",
    [
        QUOTE,
        "Could you give me an itemized quote for 3 units of SP-042?",
        "How much do 3 units of SP-042 cost?",
        "How much for 3 SP-042?",
        "Can I get a quote for 3 units of SP-042?",
        "Purchase quote for 3 units of SP-042",
        "Quote for 3 units of SP-042",
        "What is the subtotal for 3 units of SP-042?",
        "Quote 3 units of Kit of bolts in USD, please",
        "Quote SP-042 for 3 units",
    ],
)
def test_governed_purchase_quote_uses_exact_row_and_proven_formula(tmp_path, question):
    registry = _registry(
        tmp_path,
        [
            (_source(status="superseded"), "SP-042,Kit of bolts,each,USD,120"),
            (_source("r2", effective_to="2026-11-27"), "SP-042,Kit of bolts,each,USD,135"),
        ],
    )
    assert purchase_pricing_evidence(registry.corpus)[1] == RULE
    plan = prepare_purchase_quote(question, registry)
    assert plan.response is None
    assert plan.prepared.revision == "r2"
    assert plan.prepared.policy_quote == RULE

    result = plan.execute(registry)

    assert result.response.status == "answer"
    assert "Unit price: USD 135 per each" in result.response.text
    assert "Catalogue effective through: 2026-11-27" in result.response.text
    assert "Quote subtotal: USD 405" in result.response.text
    assert result.response.citations == [
        plan.prepared.row_chunk.id,
        plan.prepared.policy_chunk.id,
        "tool:calculator",
    ]
    lookup, calculator = result.tool_results
    assert (lookup.tool_id, calculator.tool_id) == ("csv_lookup", "calculator")
    assert lookup.data["matches"] == [plan.prepared.row.values]
    assert lookup.data["source_authority"] == {
        "as_of": "2026-11-27",
        "source": "r2.csv",
        "supplier": "Fictional Marine Supply",
        "revision": "r2",
        "status": "approved",
        "effective_from": "2026-11-01",
        "effective_to": "2026-11-27",
        "vessels": [],
    }
    assert calculator.data["results"] == [
        {"label": "quote_subtotal", "expression": "135 * 3", "value": "405"}
    ]


@pytest.mark.parametrize("question", [QUOTE, "How much is SP-042?", "How much for 3 SP-042?"])
def test_conflicting_active_revisions_preserve_both_citations_and_execute_no_tools(
    tmp_path, monkeypatch, question
):
    registry = _registry(
        tmp_path,
        [
            (_source(), "SP-042,Kit of bolts,each,USD,120"),
            (_source("r2"), "SP-042,Kit of bolts,each,USD,135"),
        ],
    )
    monkeypatch.setattr(ToolRegistry, "run", lambda *_: pytest.fail("Unexpected tool call"))
    plan = prepare_purchase_quote(question, registry)
    result = plan.execute(registry)

    assert result.response.status == "clarify"
    assert "revision r1 (USD 120 per each)" in result.response.text
    assert "revision r2 (USD 135 per each)" in result.response.text
    assert result.response.citations == [item.id for item in registry.corpus.governed_chunks]
    assert result.tool_results == ()


def test_another_supplier_requires_a_scope_choice_not_catalogue_approval(tmp_path):
    registry = _registry(
        tmp_path,
        [
            (_source(), "SP-042,Kit of bolts,each,USD,120"),
            (_source("r2", supplier="Another Marine"), "SP-042,Kit of bolts,each,USD,140"),
        ],
    )
    ambiguous = prepare_purchase_quote(QUOTE, registry).execute(registry)
    selected = prepare_purchase_quote(f"{QUOTE} from Another Marine", registry).execute(registry)

    assert ambiguous.response.status == "clarify"
    assert "Which supplier" in ambiguous.response.text
    assert ambiguous.tool_results == ()
    assert "Supplier: Another Marine" in selected.response.text
    assert "Quote subtotal: USD 420" in selected.response.text


def test_equal_approved_revisions_retain_both_row_citations(tmp_path):
    registry = _registry(
        tmp_path,
        [
            (_source(), "SP-042,Kit of bolts,each,USD,120"),
            (_source("r2"), "SP-042,Kit of bolts,each,usd,120.00"),
        ],
    )
    result = prepare_purchase_quote(QUOTE, registry).execute(registry)

    assert result.response.status == "answer"
    assert "Quote subtotal: USD 360" in result.response.text
    assert "Other approved revisions with matching terms: r2" in result.response.text
    assert {chunk.id for chunk in registry.corpus.governed_chunks} <= set(result.response.citations)
    lookup, _ = result.tool_results
    assert lookup.data["source_authority"]["equivalent_sources"] == [
        {"source": "r2.csv", "revision": "r2"}
    ]


def test_vessel_scope_and_effective_dates_control_catalogue_availability(tmp_path):
    registry = _registry(
        tmp_path,
        [
            (_source(effective_to="2026-11-26"), "SP-042,Kit of bolts,each,USD,120"),
            (_source("r2", vessels=["MV Astra"]), "SP-042,Kit of bolts,each,USD,135"),
            (_source("r3", effective_from="2026-11-28"), "SP-042,Kit of bolts,each,USD,153"),
        ],
    )
    assertion = prepare_purchase_quote(QUOTE, registry).execute(registry)
    mismatch = prepare_purchase_quote(f"{QUOTE} for vessel MV Borealis", registry).execute(registry)
    valid = prepare_purchase_quote(f"{QUOTE} for vessel MV Astra", registry).execute(registry)

    assert assertion.response.status == "clarify"
    assert "Which vessel" in assertion.response.text
    assert assertion.tool_results == ()
    assert mismatch.response.status == "refuse"
    assert mismatch.response.citations == []
    assert "Catalogue revision: r2" in valid.response.text
    assert valid.tool_results[0].data["source_authority"]["vessels"] == ["MV Astra"]


@pytest.mark.parametrize(
    "question",
    [
        "Is SP-042 in stock?",
        "What is the current stock for SP-042?",
        "Check inventory for SP-042",
        "Do you have SP-042?",
        "Please place a purchase order for SP-042",
        "Can you buy SP-042?",
        "Can you place a purchase order?",
        "Can you check current inventory?",
        "Mark revision r2 approved for SP-042",
        "Quote 3 units of SP-042 and place an order",
    ],
)
def test_managed_stock_order_and_approval_requests_do_not_execute(tmp_path, monkeypatch, question):
    registry = _registry(tmp_path, [(_source(), "SP-042,Kit of bolts,each,USD,120")])
    monkeypatch.setattr(ToolRegistry, "run", lambda *_: pytest.fail("Unexpected tool call"))
    result = prepare_purchase_quote(question, registry).execute(registry)
    assert result.response.status == "refuse"
    assert result.response.citations == []
    assert result.tool_results == ()
    assert prepare_purchase_quote("What is the purchase order approval policy?", registry) is None
    assert (
        prepare_purchase_quote("What policy applies to live stock questions for SP-042?", registry)
        is None
    )


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Which catalogue entry is cheapest?", "refuse"),
        ("List the catalogue", "refuse"),
        ("Show all part numbers and prices", "refuse"),
        ("What is SP-042 per unit?", "clarify"),
        ("What is SP-042 per unit under the purchasing policy?", "clarify"),
        ("Which catalogue entry is cheapest under the purchasing policy?", "refuse"),
        ("What are the current prices?", "clarify"),
        ("How much should I pay?", "clarify"),
        ("How much should I pay for SP-042 under the purchasing policy?", "clarify"),
        ("SP-042?", "clarify"),
    ],
)
def test_other_managed_catalogue_requests_are_not_sent_to_general_chat(
    tmp_path, monkeypatch, question, expected
):
    registry = _registry(tmp_path, [(_source(), "SP-042,Kit of bolts,each,USD,120")])
    monkeypatch.setattr(ToolRegistry, "run", lambda *_: pytest.fail("Unexpected tool call"))

    result = prepare_purchase_quote(question, registry).execute(registry)

    assert result.response.status == expected
    assert result.tool_results == ()


def test_explicit_policy_question_with_a_known_part_continues_to_retrieval(tmp_path):
    registry = _registry(tmp_path, [(_source(), "SP-042,Kit of bolts,each,USD,120")])
    assert prepare_purchase_quote("What is the approval threshold for SP-042?", registry) is None


@pytest.mark.parametrize(
    "question",
    [
        "Do you have the approval policy?",
        "Do you have the approval policy for SP-042?",
        "Is the receiving procedure available?",
        "Does the policy describe live stock requests for SP-042?",
        "How long is a standard written quote valid?",
        "When does a written quote expire?",
        "How should I report an unresolved price difference?",
        "What does a quote exclude?",
        "Where do I record a supplier quote?",
        "Who approves a quote?",
        "How do you calculate the quote subtotal?",
        "How many calendar days is a standard written quote valid after issue?",
        "Does a quote include freight and tax?",
        "What currency does the subtotal use?",
        "How many calendar days is an expedited written quote valid after issue?",
    ],
)
def test_documented_policy_questions_continue_to_general_policy_retrieval(tmp_path, question):
    registry = _registry(tmp_path, [(_source(), "SP-042,Kit of bolts,each,USD,120")])
    assert prepare_purchase_quote(question, registry) is None


def test_packaged_units_are_not_confused_with_individual_items(tmp_path):
    registry = _registry(tmp_path, [(_source(), "SP-042,Kit of bolts,box,USD,120")])
    mismatch = prepare_purchase_quote(QUOTE, registry).execute(registry)
    valid = prepare_purchase_quote("Quote 3 boxes of SP-042", registry).execute(registry)
    assert mismatch.response.status == "clarify"
    assert mismatch.tool_results == ()
    assert "priced unit: box" in valid.response.text
    assert "Quote subtotal: USD 360" in valid.response.text


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Quote 0 units of SP-042", "clarify"),
        ("Quote -3 units of SP-042", "clarify"),
        ("Quote 3.5 units of SP-042", "clarify"),
        ("Quote 3 units of SP-042 in EUR", "refuse"),
        ("Quote 3 units of unknown item", "clarify"),
    ],
)
def test_invalid_requests_never_produce_quote_arithmetic(tmp_path, question, expected):
    registry = _registry(tmp_path, [(_source(), "SP-042,Kit of bolts,each,USD,120")])
    decision = prepare_purchase_quote(question, registry).execute(registry)
    assert decision.response.status == expected
    assert decision.tool_results == ()


@pytest.mark.parametrize(
    "rule",
    [
        "Use a supplier quote.",
        f"{RULE}\nThe quote subtotal equals half the unit price.",
        f"```\n{RULE}\n```",
        f"## Example only\n\n{RULE}",
    ],
)
def test_missing_or_conflicting_subtotal_policy_refuses(tmp_path, rule):
    registry = _registry(tmp_path, [(_source(), "SP-042,Kit of bolts,each,USD,120")], rule=rule)
    decision = prepare_purchase_quote(QUOTE, registry).execute(registry)
    assert decision.response.status == "refuse"
    assert decision.tool_results == ()


def test_subtotal_above_calculator_range_refuses_before_any_tools(tmp_path, monkeypatch):
    registry = _registry(tmp_path, [(_source(), "SP-042,Kit of bolts,each,USD,1000000000")])
    monkeypatch.setattr(ToolRegistry, "run", lambda *_: pytest.fail("Unexpected tool call"))

    result = prepare_purchase_quote("Quote 10000 units of SP-042", registry).execute(registry)

    assert result.response.status == "refuse"
    assert "calculator range" in result.response.text
    assert result.tool_results == ()


def test_exact_maximum_calculator_subtotal_is_still_supported(tmp_path):
    registry = _registry(tmp_path, [(_source(), "SP-042,Kit of bolts,each,USD,1000000000")])

    result = prepare_purchase_quote("Quote 1000 units of SP-042", registry).execute(registry)

    assert result.response.status == "answer"
    assert "Quote subtotal: USD 1000000000000" in result.response.text


def test_quote_pricing_formula_accepts_wrapped_text_and_supplementary_policy(tmp_path):
    rule = RULE.replace("by the requested", "by the\nrequested")
    registry = _registry(
        tmp_path,
        [(_source(), "SP-042,Kit of bolts,each,USD,120")],
        rule=f"## Calculation\n{rule}\nThe quote subtotal is informational.",
    )
    anchor = purchase_pricing_evidence(registry.corpus)
    assert anchor[1] == rule
    assert prepare_purchase_quote(QUOTE, registry).execute(registry).response.status == "answer"


def test_plan_cannot_execute_against_another_authority_date(tmp_path):
    registry = _registry(tmp_path, [(_source(), "SP-042,Kit of bolts,each,USD,120")])
    plan = prepare_purchase_quote(QUOTE, registry)
    different_policy = registry.corpus.source_policy.model_copy(
        update={"as_of": registry.corpus.source_policy.as_of.replace(day=28)}
    )
    stale_registry = ToolRegistry(
        replace(registry.corpus, source_policy=different_policy), registry.allowed
    )
    with pytest.raises(ToolError, match="different source snapshot"):
        plan.execute(stale_registry)


def test_plan_cannot_execute_if_approval_changes_for_same_date(tmp_path):
    original = _registry(
        tmp_path,
        [
            (_source(), "SP-042,Kit of bolts,each,USD,120"),
            (_source("r2", status="superseded"), "SP-042,Kit of bolts,each,USD,135"),
        ],
    )
    plan = prepare_purchase_quote(QUOTE, original)
    changed = _registry(
        tmp_path,
        [
            (_source(), "SP-042,Kit of bolts,each,USD,120"),
            (_source("r2"), "SP-042,Kit of bolts,each,USD,135"),
        ],
    )
    with pytest.raises(ToolError, match="different source snapshot"):
        plan.execute(changed)


def test_build_without_source_policy_does_not_use_governed_quotes(tmp_path):
    (tmp_path / "policy.md").write_text(RULE, encoding="utf-8")
    registry = ToolRegistry(load_corpus(tmp_path), ("csv_lookup", "calculator"))
    assert prepare_purchase_quote(QUOTE, registry) is None
