from pathlib import Path

import forgeai.evalset as evalset
from forgeai.catalogue_evals import catalogue_cases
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
        "What is the unit price in USD for this item?",
        "What is the refundable hold in USD for this item?",
        "What are the unit price in USD and refundable hold in USD for this item?",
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
