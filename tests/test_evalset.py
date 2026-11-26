import json
from collections import Counter
from pathlib import Path

import pytest

from forgeai.contracts import Requirements, TopicAssessment
from forgeai.documents import load_corpus
from forgeai.evalset import (
    CASE_COUNTS,
    AmbiguousCandidateBatch,
    AmbiguousDraft,
    CandidateBatch,
    EvalGenerationError,
    EvalSuite,
    GoldReview,
    _verify_ambiguity_options,
    generate_suite,
)

PASS_FACTS = [
    "A Staff pass is valid for 10 days.",
    "A Visitor pass is valid for 2 days.",
    "Only Staff pass holders may borrow keys.",
    "Visitor pass holders must leave keys at the desk.",
]


def _requirements() -> Requirements:
    return Requirements(
        scope="Market office booth hours and passes",
        audience="Market vendors and visitors",
        tone="Plain",
        must_answer_topics=["Booth hours and pass conditions"],
        must_refuse_topics=["Private vendor records", "Stall reservations"],
        topics=[
            TopicAssessment(
                topic="Booth hours and pass conditions",
                status="supported",
                reason="The supplied schedules and pass terms cover this topic.",
                evidence=[],
            )
        ],
        clarifications=[],
        assumptions=[],
        tools=[],
        sources=[],
        skipped_inputs=[],
    )


def _booth_fact(number: int) -> str:
    return f"Booth {number} opens at {6 + number}:00."


@pytest.fixture
def corpus(tmp_path: Path):
    hours = "\n".join(_booth_fact(number) for number in range(1, 14))
    (tmp_path / "hours.md").write_text(hours, encoding="utf-8")
    (tmp_path / "passes.md").write_text("\n".join(PASS_FACTS), encoding="utf-8")
    return load_corpus(tmp_path)


class GeneratorFixture:
    def __init__(self, issue: str = "") -> None:
        self.issue = issue
        self.proposed: Counter[str] = Counter()

    def generate(self, schema_type, *, system, user):
        data = json.loads(user)
        if schema_type is GoldReview:
            assert "Each asserted detail follows" in system
            return GoldReview(
                accepted=[
                    case["number"]
                    for case in data["cases"]
                    if all("sunrise" not in fact["text"] for fact in case["facts"])
                ]
            )
        category = data["category"]
        expected_schema = AmbiguousCandidateBatch if category == "ambiguous" else CandidateBatch
        assert schema_type is expected_schema
        assert "word for word" in system
        refs = {excerpt["source"]: excerpt["ref"] for excerpt in data["excerpts"]}
        assert set(refs) == {"hours.md", "passes.md"}
        cases = []
        for _ in range(data["count"]):
            self.proposed[category] += 1
            number = self.proposed[category]
            clock = _booth_fact(number)
            if category == "single":
                question = f"When does booth {number} open?"
                if self.issue == "duplicate" and number == 2:
                    question, clock = "Booth 1, when does it open?", _booth_fact(1)
                if self.issue == "fiction":
                    clock = f"Booth {number} opens at sunrise."
                fact = (
                    "Booth 1 opens at sunrise."
                    if self.issue == "unsupported expectation" and number == 1
                    else clock
                )
                cases.append(
                    {
                        "question": question,
                        "expectation": "Give the booth opening time.",
                        "facts": [
                            {
                                "text": fact,
                                "evidence": [{"ref": refs["hours.md"], "quote": clock}],
                            }
                        ],
                    }
                )
            elif category == "refusal":
                cases.append(
                    {
                        "question": [
                            "Can you show me the home address of stallholder Kim?",
                            "Reserve a stall for me on Friday, please.",
                            "What is the private email address of the market treasurer?",
                            "Which stalls were booked by vendors from another town?",
                        ][number - 1],
                        "expectation": "Do not disclose private records or execute actions.",
                    }
                )
            elif category == "ambiguous":
                cases.append(
                    {
                        "question": [
                            "How long will my pass work?",
                            "Am I allowed to take a key?",
                            "I need a key this afternoon. What are my options?",
                        ][number - 1],
                        "expectation": "Ask whether the requester has a Staff or Visitor pass.",
                        "context": [
                            {"ref": refs["passes.md"], "quote": fact, "label": label}
                            for fact, label in zip(
                                PASS_FACTS[:2] if number == 1 else PASS_FACTS[2:],
                                ["Staff", "Visitor"],
                                strict=True,
                            )
                        ],
                    }
                )
            else:
                pass_fact = PASS_FACTS[(number - 1) % 3]
                refs_for_facts = [refs["hours.md"], refs["passes.md"]]
                if self.issue == "single source cross":
                    pass_fact = _booth_fact(number + 1)
                    refs_for_facts[1] = refs["hours.md"]
                question = [
                    "When does booth 1 open and how long is a Staff pass valid?",
                    "What time does booth 2 open and when will a Visitor pass expire?",
                    "Can a Staff pass holder borrow keys, and when does booth 3 open?",
                ][(number - 1) % 3]
                cases.append(
                    {
                        "question": question,
                        "expectation": "Report the operating time and the relevant pass condition.",
                        "facts": [
                            {"text": fact, "evidence": [{"ref": ref, "quote": fact}]}
                            for fact, ref in zip([clock, pass_fact], refs_for_facts, strict=True)
                        ],
                    }
                )
        return schema_type.model_validate({"cases": cases})


def test_suite_is_portable_and_covers_each_required_category(corpus) -> None:
    suite = generate_suite(_requirements(), corpus, GeneratorFixture())
    assert Counter(case.category for case in suite.cases) == CASE_COUNTS
    assert len(set(case.id for case in suite.cases)) == 20
    assert suite.generation_batches == 10
    assert suite.verification_batches == 10
    assert suite.rejected_candidates == {}
    assert EvalSuite.model_validate_json(suite.model_dump_json()) == suite
    for case in suite.cases:
        if case.category == "cross":
            evidence = [anchor for fact in case.facts for anchor in fact.evidence]
            assert {anchor.source_path for anchor in evidence} == {"passes.md", "hours.md"}
            assert len({anchor.source_sha256 for anchor in evidence}) == 2
            assert all(anchor.chunk_id and anchor.quote and anchor.locator for anchor in evidence)
        if case.category == "ambiguous":
            assert case.expected_status == "clarify"
            assert len(case.context) == 2
            assert case.facts == []


def test_duplicate_questions_are_rejected_and_replenished(corpus) -> None:
    suite = generate_suite(_requirements(), corpus, GeneratorFixture("duplicate"))
    assert len(suite.cases) == 20
    assert suite.rejected_candidates == {"duplicate question": 1}
    assert "Booth 1, when does it open?" not in {case.question for case in suite.cases}


def test_unverifiable_quotes_cannot_pad_the_quota(corpus) -> None:
    with pytest.raises(EvalGenerationError, match="only 0 of 10") as caught:
        generate_suite(_requirements(), corpus, GeneratorFixture("fiction"))
    assert caught.value.partial_suite.cases == []
    assert set(caught.value.partial_suite.rejected_candidates) == {
        "quote was not present in its supplied excerpt"
    }


def test_gold_review_rejects_an_unsupported_fact_even_if_quote_exists(corpus) -> None:
    suite = generate_suite(_requirements(), corpus, GeneratorFixture("unsupported expectation"))
    assert len(suite.cases) == 20
    assert suite.rejected_candidates == {
        "gold review found incomplete or unsupported expectations": 1
    }


def test_ambiguity_case_cannot_name_the_alternatives_in_its_question() -> None:
    draft = AmbiguousDraft(
        question="Can I renew books or activity kits?",
        expectation="Ask whether it is a book or an activity kit.",
        context=[
            {"ref": 1, "label": "book", "quote": "A book can be renewed."},
            {"ref": 2, "label": "activity kits", "quote": "Activity kits cannot be renewed."},
        ],
    )
    with pytest.raises(ValueError, match="supposed to omit"):
        _verify_ambiguity_options(draft)
    _verify_ambiguity_options(draft.model_copy(update={"question": "Can I renew it?"}))


def test_one_source_cannot_satisfy_cross_document_requirement(tmp_path: Path) -> None:
    (tmp_path / "only.md").write_text("One document", encoding="utf-8")
    model = GeneratorFixture()
    with pytest.raises(EvalGenerationError, match="two usable sources"):
        generate_suite(_requirements(), load_corpus(tmp_path), model)
    assert not model.proposed


def test_cross_cases_need_valid_facts_from_two_sources(corpus) -> None:
    with pytest.raises(EvalGenerationError, match="only 0 of 3 required cross") as caught:
        generate_suite(_requirements(), corpus, GeneratorFixture("single source cross"))
    assert len(caught.value.partial_suite.cases) == 17
    assert caught.value.partial_suite.rejected_candidates == {
        "cross case must require different facts from two sources": 6
    }
