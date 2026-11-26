from pathlib import Path

import forgeai.evalset as evalset
from forgeai.catalogue_evals import catalogue_cases, catalogue_lookup_cases
from forgeai.contracts import Requirements, TopicAssessment
from forgeai.documents import load_corpus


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
