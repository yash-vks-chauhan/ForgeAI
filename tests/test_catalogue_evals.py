import json
from pathlib import Path

import pytest

import forgeai.evalset as evalset
from forgeai.catalogue_evals import catalogue_cases, catalogue_lookup_cases
from forgeai.contracts import AgentDefinition, Requirements, ToolNeed, TopicAssessment
from forgeai.documents import load_corpus
from forgeai.eval_grounding import SourceGrounding
from forgeai.judge import JudgeVerdict, evaluate_case, evaluate_suite
from forgeai.runtime import AgentRuntime, ScopeDecision


class ScopeAndJudge:
    def generate(self, schema, *, system, user):
        if schema is ScopeDecision:
            return schema(in_scope=True)
        assert schema is JudgeVerdict, "The runtime must use the real catalogue routes."
        payload = json.loads(user)
        return schema(
            behavior_matches=True,
            facts=[
                {"number": fact["number"], "status": "supported"}
                for fact in payload["expected_facts"]
            ],
            unsupported_claims=[],
            reason="Scripted verdict for deterministic tool integration.",
        )


@pytest.fixture
def rental_cases(monkeypatch):
    example = Path(__file__).resolve().parents[1] / "examples" / "rental"
    corpus = load_corpus(example / "docs")
    brief = (example / "brief.md").read_text(encoding="utf-8")
    topics = ["Daily rates by SKU", "Refundable deposits", "Calculate itemized rental quotes"]
    tools = ["csv_lookup", "calculator"]
    requirements = Requirements(
        brief=brief,
        scope="Equipment rentals",
        audience="Renters",
        tone="Direct",
        must_answer_topics=topics,
        must_refuse_topics=[],
        topics=[
            TopicAssessment(
                topic=topic, status="supported", reason="Supplied rental sources.", evidence=[]
            )
            for topic in topics
        ],
        clarifications=[],
        assumptions=[],
        tools=[ToolNeed(tool_id=tool, reason="Use the supplied rates.") for tool in tools],
        sources=[],
        skipped_inputs=[],
    )

    class NoModel:
        def generate(self, *_args, **_kwargs):
            pytest.fail("These catalogue cases should be derived from the source documents.")

    monkeypatch.setattr(evalset, "CASE_COUNTS", {"ambiguous": 1, "cross": 1})
    suite = evalset.generate_suite(requirements, corpus, NoModel())
    lookup = next(
        item
        for item in catalogue_lookup_cases(corpus, topics, brief=brief)
        if "refundable deposit" in item.question and item.row.values["sku"] == "TL-09"
    )
    suite.cases.append(
        evalset._catalogue_single(lookup, SourceGrounding(corpus), assess_lookup=True)
    )
    suite = evalset.EvalSuite.model_validate_json(suite.model_dump_json())
    return corpus, AgentDefinition(system_prompt=brief, tool_ids=tools), suite


def test_rental_tool_expectations_are_generated_frozen_and_scored(rental_cases):
    corpus, definition, suite = rental_cases
    assert suite.generation_batches == 0
    assert suite.rental_quote_crosses == 1
    assert suite.catalogue_derived_ambiguities == 1

    score = evaluate_suite(definition, corpus, ScopeAndJudge(), suite)
    assert score.quality_pass
    assert score.answer_score.passed == score.tool_score.passed == 3
    ambiguity, quote, deposit = score.results

    assert ambiguity.response.status == "clarify"
    assert ambiguity.response.text == "Do you mean LED Work Light or Tripod Area Light?"
    assert ambiguity.trace.tool_results == []

    assert quote.response.text.splitlines() == [
        "Rental charge: INR 2,700",
        "Refundable deposit: INR 2,000",
        "Pickup total: INR 4,700",
    ]
    [lookup, calculator] = quote.trace.tool_results
    assert lookup.tool_id == "csv_lookup" and lookup.data["matches"][0]["sku"] == "TL-04"
    assert calculator.tool_id == "calculator"
    assert calculator.data["results"][-1]["expression"] == "450 * 3 * 2 + 1000 * 2"
    assert calculator.data["results"][-1]["value"] == "4700"

    assert "1800" in deposit.response.text
    assert suite.cases[-1].facts[0].text == "Refundable deposit in INR for Tripod Area Light: 1800"
    [lookup] = deposit.trace.tool_results
    assert lookup.tool_id == "csv_lookup" and lookup.data["matches"][0]["sku"] == "TL-09"
    assert deposit.response.citations == list(lookup.citations)


@pytest.mark.parametrize(
    ("category", "question", "tools"),
    [
        ("single", "What is the deposit for TL-09?", ["csv_lookup"]),
        ("ambiguous", "What is the pickup quote for 2 units of a light for 3 rental days?", []),
        ("ambiguous", "Quote 2 lights for 3 days.", []),
    ],
)
def test_rental_tool_behavior_for_everyday_question_variants(
    rental_cases, category, question, tools
):
    corpus, definition, suite = rental_cases
    frozen = next(case for case in suite.cases if case.category == category)
    case = frozen.model_copy(update={"question": question})
    model = ScopeAndJudge()
    result = evaluate_case(AgentRuntime(definition, corpus, model), model, case)

    assert result.outcome == "pass"
    assert result.response.status == frozen.expected_status
    assert [record.tool_id for record in result.trace.tool_results] == tools


def test_unmodified_rental_row_can_move_in_a_frozen_run(rental_cases, tmp_path):
    _, definition, suite = rental_cases
    docs = Path(__file__).resolve().parents[1] / "examples" / "rental" / "docs"
    rate_card = (docs / "rate-card.csv").read_text()
    header, first, second, *rest = rate_card.splitlines()
    (tmp_path / "rate-card.csv").write_text("\n".join([header, second, first, *rest]) + "\n")
    (tmp_path / "rental-terms.md").write_bytes((docs / "rental-terms.md").read_bytes())
    changed = load_corpus(tmp_path)
    deposit = next(case for case in suite.cases if case.category == "single")
    frozen_row = deposit.tool_expectation.csv_lookup.chunk_id
    model = ScopeAndJudge()
    result = evaluate_case(AgentRuntime(definition, changed, model), model, deposit)

    assert result.outcome == result.tool_behavior.outcome == "pass"
    [lookup] = result.trace.tool_results
    assert lookup.citations != (frozen_row,)
    assert deposit.tool_expectation.csv_lookup.chunk_id == frozen_row


def test_correct_tool_trace_does_not_hide_wrong_returned_total(rental_cases):
    corpus, definition, suite = rental_cases
    quote = next(case for case in suite.cases if case.category == "cross")

    class WrongAnswerRuntime(AgentRuntime):
        def answer_with_trace(self, question, *, trace=None):
            response, trace = super().answer_with_trace(question, trace=trace)
            text = response.text.replace("Pickup total: INR 4,700", "Total due is INR 4,600")
            return response.model_copy(update={"text": text}), trace

    model = ScopeAndJudge()
    result = evaluate_case(WrongAnswerRuntime(definition, corpus, model), model, quote)

    assert result.tool_behavior.outcome == "pass"
    assert result.answer_outcome == result.outcome == "fail"
    assert result.evaluation.missing_calculated_values == ["4700"]


def test_catalogue_fills_three_ambiguity_slots_without_model(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "inventory.csv").write_text(
        "Part Code,Asset Name,unitPriceUSD,refundableHoldUSD,inspection_fee_usd\n"
        'A12,Oak Display Rack,"$1,200.00",80,10\n'
        'B14,Pine Display Rack,"$1,300.00",120,20\n',
        encoding="utf-8",
    )
    (tmp_path / "policy.md").write_text(
        "Ask for the item when its identity is unclear.", encoding="utf-8"
    )
    requirements = Requirements(
        scope="Display equipment prices and refundable holds",
        audience="Counter staff",
        tone="Brief",
        must_answer_topics=["Unit price", "Refundable hold"],
        must_refuse_topics=["Inspection fees"],
        topics=[
            TopicAssessment(
                topic=topic, status="supported", reason="Listed in the catalogue.", evidence=[]
            )
            for topic in ("Unit price", "Refundable hold")
        ],
        clarifications=[],
        assumptions=[],
        tools=[],
        sources=[],
        skipped_inputs=[],
    )
    monkeypatch.setattr(evalset, "CASE_COUNTS", {"ambiguous": 3})

    class NoModel:
        def generate(self, *_args, **_kwargs):
            raise AssertionError("Catalogue comparisons require no model calls.")

    suite = evalset.generate_suite(requirements, load_corpus(tmp_path), NoModel())
    assert suite.catalogue_derived_ambiguities == 3
    assert suite.generation_batches == suite.verification_batches == 0
    assert [case.question for case in suite.cases] == [
        "What is the unit price in USD for this display rack?",
        "What is the refundable hold in USD for this display rack?",
        "What are the unit price in USD and refundable hold in USD for this display rack?",
    ]
    for case in suite.cases:
        assert case.expected_status == "clarify"
        assert not case.facts
        assert "Oak Display Rack or Pine Display Rack" in case.expectation
        assert [item.locator for item in case.context] == ["row 2", "row 3"]
        assert all(item.source_path == "inventory.csv" for item in case.context)
        assert "unitPriceUSD: $1,200.00" in case.context[0].quote
        assert "refundableHoldUSD: 120" in case.context[1].quote


def test_only_distinct_scoped_numeric_fields_are_used(tmp_path: Path) -> None:
    (tmp_path / "rates.csv").write_text(
        "unit_id,capacity,shipping_cost,discount,launch_date\n"
        '001,10,"1,200",NaN,2025-01-01\n'
        "002,20,1200.00,15%,2025-01-02\n",
        encoding="utf-8",
    )
    cases = list(
        catalogue_cases(
            load_corpus(tmp_path),
            ["Unit ID", "Capacity", "Shipping cost", "Discount", "Launch date"],
        )
    )
    assert [case.question for case in cases] == ["What is the capacity for this item?"]
    assert [option.label for option in cases[0].options] == ["001", "002"]


def test_duplicate_human_names_fall_back_to_distinct_identifiers(tmp_path: Path) -> None:
    (tmp_path / "items.csv").write_text(
        "SKU,Item,weight_kg,max_load_kg\nA-01,Stand,2,10\nB-01,Stand,3,20\n",
        encoding="utf-8",
    )
    corpus = load_corpus(tmp_path)
    cases = list(catalogue_cases(corpus, ["Weight and max load"]))
    assert len(cases) == 3
    assert [option.label for option in cases[0].options] == ["A-01", "B-01"]
    assert list(catalogue_cases(corpus, ["Safety instructions"])) == []


def test_lookup_cases_rotate_scoped_fields_and_require_unique_row_identity(tmp_path):
    (tmp_path / "rates.csv").write_text(
        "SKU,Item,daily_rate_inr,refundable_deposit_inr,shipping_rate_inr\n"
        "A-01,Utility Rack,450,1000,20\n"
        "B-02,Safety Cone,300,900,25\n"
        "C-03,Utility Rack,250,750,22\n"
        "D-04,Clamp,unavailable,800,18\n",
        encoding="utf-8",
    )
    cases = list(
        catalogue_lookup_cases(load_corpus(tmp_path), ["Daily rates by SKU", "Refundable deposits"])
    )
    assert [case.question for case in cases] == [
        "What is the daily rate in INR for A-01?",
        "What is the refundable deposit in INR for Safety Cone?",
        "What is the daily rate in INR for C-03?",
        "What is the refundable deposit in INR for Clamp?",
    ]
    assert [case.option.chunk.locator for case in cases] == ["row 2", "row 3", "row 4", "row 5"]
    assert all(case.document.path == "rates.csv" for case in cases)
    assert cases[0].option.quote == cases[0].option.chunk.text
    assert "SKU: A-01" in cases[0].option.quote
    assert list(catalogue_lookup_cases(load_corpus(tmp_path), ["Outlet locations"])) == []


def test_more_than_two_matches_uses_an_illustrative_pair(tmp_path):
    (tmp_path / "rates.csv").write_text(
        "SKU,Item,daily_rate_inr,refundable_deposit_inr\n"
        "A-01,LED Work Light,450,1000\n"
        "B-02,Tripod Area Light,750,1800\n"
        "C-03,Light Guard,250,750\n"
        "D-04,Extension Reel,200,800\n",
        encoding="utf-8",
    )
    corpus = load_corpus(tmp_path)
    cases = list(catalogue_cases(corpus, ["Daily rates", "Refundable deposits"]))
    assert len(cases) == 3
    assert all(case.qualifier is None and "for this item?" in case.question for case in cases)
    assert all("are examples with different answers." in case.expectation for case in cases)
    assert all("Ask which catalogue item or identifier" in case.expectation for case in cases)


def test_affirmative_brief_restores_missed_metrics_without_opening_exclusions(tmp_path):
    (tmp_path / "rates.csv").write_text(
        "SKU,Item,daily_rate_inr,refundable_deposit_inr,shipping_rate_inr,tax_rate_inr,late_fee_inr\n"
        "A-01,Desk Light,450,1000,20,11,45\n"
        "B-02,Area Light,750,1800,30,12,75\n",
        encoding="utf-8",
    )
    corpus = load_corpus(tmp_path)
    model_topics = [
        "Calculate rental charge based on SKU, rental days, and quantity",
        "Cite rate card and rental terms in responses",
        "Refuse to provide live availability, shipping rates, or taxes",
    ]
    brief = (
        "Use a direct tone. Look up rates and refundable deposits by SKU, calculate "
        "itemized quotes, and explain late fees. Show the rental charge, refundable "
        "deposit, and pickup total as separate amounts in INR, and cite the rate card. "
        "Refuse to guess shipping rates or taxes."
    )

    assert list(catalogue_lookup_cases(corpus, model_topics)) == []
    assert list(catalogue_cases(corpus, model_topics)) == []
    assert [
        case.question for case in catalogue_lookup_cases(corpus, model_topics, brief=brief)
    ] == [
        "What is the daily rate in INR for Desk Light?",
        "What is the refundable deposit in INR for Area Light?",
    ]
    questions = [case.question for case in catalogue_cases(corpus, model_topics, brief=brief)]
    assert len(questions) == 3
    assert all("daily rate" in q or "refundable deposit" in q for q in questions)
    assert all("tax" not in q and "late fee" not in q and "shipping" not in q for q in questions)


def test_brief_does_not_enlarge_scope_to_other_periods_or_negative_directives(tmp_path):
    (tmp_path / "rates.csv").write_text(
        "SKU,Item,daily_rate_usd,hourly_rate_usd,tax_rate_usd,discretionary_discount_usd\n"
        "A-01,Station Stand,45,6,2,5\n"
        "B-02,Monitor Stand,65,8,3,7\n",
        encoding="utf-8",
    )
    corpus = load_corpus(tmp_path)
    brief = (
        "Never show taxes. Refuse to quote discretionary discounts. "
        "Display rates per day before tax. Do not look up hourly rates."
    )
    assert [case.question for case in catalogue_lookup_cases(corpus, [], brief=brief)] == [
        "What is the daily rate in USD for Station Stand?",
        "What is the daily rate in USD for Monitor Stand?",
    ]
    assert len(list(catalogue_cases(corpus, [], brief=brief))) == 1
