import json
from collections import Counter
from pathlib import Path

import pytest

import forgeai.evalset as evalset
from forgeai.ambiguity import source_ambiguity_label
from forgeai.contracts import Requirements, TopicAssessment
from forgeai.documents import load_corpus
from forgeai.evalset import (
    CASE_COUNTS,
    DRAFT_REQUESTS,
    MAX_RECOVERY_BATCHES,
    AmbiguousDraft,
    EvalGenerationError,
    EvalSuite,
    GoldReview,
    SourceAmbiguityBatch,
    SourceSingleBatch,
    _omit_one_named_option,
    _verify_ambiguity_options,
    generate_suite,
)
from forgeai.model import ModelError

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
def corpus(tmp_path: Path, monkeypatch):
    # Keep the other category tests focused by using the fallback ambiguity schema.
    monkeypatch.setattr(evalset, "_source_pairs", lambda _: [])
    monkeypatch.setattr(evalset, "_enough_atomic_sources", lambda groups, needed: False)
    hours = "\n".join(_booth_fact(number) for number in range(1, 14))
    (tmp_path / "hours.md").write_text(hours, encoding="utf-8")
    (tmp_path / "passes.md").write_text("\n".join(PASS_FACTS), encoding="utf-8")
    return load_corpus(tmp_path)


class GeneratorFixture:
    def __init__(self, issue: str = "") -> None:
        self.issue = issue
        self.proposed: Counter[str] = Counter()
        self.generation_requests: list[dict] = []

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
        self.generation_requests.append(data)
        if self.issue == "invalid schema" and len(self.generation_requests) == 1:
            raise ModelError(f"Model returned invalid {schema_type.__name__} after two attempts.")
        if schema_type is SourceSingleBatch:
            assert self.issue == "needs recovery"
            ref = next(item["ref"] for item in data["excerpts"] if _booth_fact(10) in item["text"])
            return schema_type.model_validate(
                {"cases": [{"ref": ref, "question": "When does booth 10 open?"}]}
            )
        expected_schema, _ = DRAFT_REQUESTS[category]
        assert schema_type is expected_schema
        if category != "refusal":
            assert "word for word" in system
        refs = {excerpt["source"]: excerpt["ref"] for excerpt in data["excerpts"]}
        if category != "single" or "recovery" not in data:
            assert set(refs) == {"hours.md", "passes.md"}
        cases = []
        for _ in range(data["count"]):
            self.proposed[category] += 1
            number = self.proposed[category]
            clock = _booth_fact(number)
            if category == "single":
                question = f"When does booth {number} open?"
                if self.issue == "needs recovery" and number > 9:
                    if "recovery" in data:
                        question, clock = "When does booth 10 open?", _booth_fact(10)
                    else:
                        question, clock = "When does booth 1 open?", _booth_fact(1)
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
                                "evidence": [
                                    {
                                        "ref": refs.get("hours.md", next(iter(refs.values()))),
                                        "quote": clock,
                                    }
                                ],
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
    assert suite.recovery_batches == 0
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
    assert caught.value.partial_suite.recovery_batches == MAX_RECOVERY_BATCHES
    assert set(caught.value.partial_suite.rejected_candidates) == {
        "quote was not present in its supplied excerpt"
    }


def test_drafted_answer_cannot_override_the_exact_source_clause(corpus) -> None:
    suite = generate_suite(_requirements(), corpus, GeneratorFixture("unsupported expectation"))
    assert len(suite.cases) == 20
    first = suite.cases[0]
    assert first.facts[0].text == _booth_fact(1)
    assert "sunrise" not in first.expectation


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
    with pytest.raises(ValueError, match="supposed to omit"):
        _verify_ambiguity_options(
            draft.model_copy(update={"question": "Where must an activity kit be returned?"})
        )
    assert (
        _omit_one_named_option(
            "Where must an activity kit be returned?", ["Books", "Activity kits"]
        )
        == "Where must it be returned?"
    )


def test_ambiguity_case_cannot_provide_the_unique_value_of_one_option() -> None:
    draft = AmbiguousDraft(
        question="Which pass do I get if I’m 14?",
        expectation="Ask the requester to identify the pass.",
        context=[
            {"ref": 1, "label": "Youth", "quote": "The Youth pass is issued from age 7 to 14."},
            {"ref": 2, "label": "Adult", "quote": "The Adult pass is issued from age 15."},
        ],
    )
    with pytest.raises(ValueError, match="specified a value that distinguishes"):
        _verify_ambiguity_options(draft)


def test_ambiguity_case_rejects_a_reordered_qualifier() -> None:
    draft = AmbiguousDraft(
        question="For my own operations, how many receiving records are required for deliveries to shore?",
        expectation="Ask where the deliveries are going.",
        context=[
            {
                "ref": 1,
                "label": "shore deliveries",
                "quote": "Shore deliveries require one receiving record.",
            },
            {
                "ref": 2,
                "label": "vessel deliveries",
                "quote": "Vessel deliveries require two receiving records.",
            },
        ],
    )

    with pytest.raises(ValueError, match="supposed to omit"):
        _verify_ambiguity_options(draft)

    _verify_ambiguity_options(
        draft.model_copy(
            update={"question": "How many receiving records do I need for deliveries?"}
        )
    )


@pytest.mark.parametrize(
    ("quote", "label"),
    [
        ("People booked into Open Press collect passes at the Courtyard Desk.", None),
        ("Ask Open Press visitors to reach the counter before the session.", None),
        ("People booked into open workshops should use the annex.", None),
        ("The Open Press pass expires after three days.", "Open Press pass"),
        ("The May permit costs twenty crowns.", "May permit"),
    ],
)
def test_prose_alternatives_require_a_complete_subject_before_a_rule(quote, label):
    assert source_ambiguity_label(quote) == label


def test_ambiguity_quantity_must_apply_to_both_alternatives() -> None:
    draft = AmbiguousDraft(
        question="How many keys can a pass holder take at a time?",
        expectation="Ask the requester which pass they have.",
        context=[
            {"ref": 1, "label": "Visitor", "quote": "A Visitor may borrow two keys at a time."},
            {"ref": 2, "label": "Staff", "quote": "Staff can borrow one radio at a time."},
        ],
    )
    with pytest.raises(ValueError, match="only one ambiguity alternative"):
        _verify_ambiguity_options(draft)
    case = evalset.EvalCase(
        id="ambiguity",
        category="ambiguous",
        expected_status="clarify",
        question=draft.question,
        expectation=draft.expectation,
    )
    assert evalset._duplicate_ambiguity("How many keys can a pass holder take at one time?", [case])


def test_source_choices_must_address_the_same_property_as_the_question() -> None:
    options = [
        {"label": "Youth card", "quote": "A Youth card is available to ages 7 to 15."},
        {"label": "Visitor card", "quote": "A Visitor card is available to nonresidents."},
    ]
    with pytest.raises(ValueError, match="do not share the requested property"):
        evalset._verify_shared_ambiguity_focus(
            "Do I need a specific card to borrow activity kits?", options
        )
    evalset._verify_shared_ambiguity_focus("Which card am I eligible for?", options)


def test_related_prose_must_address_the_same_requested_action() -> None:
    alternatives = [
        {"label": "Operator", "quote": "An operator may use the lift without supervision."},
        {
            "label": "Observer",
            "quote": "An observer can report a problem with the lift without supervision.",
        },
    ]
    with pytest.raises(ValueError, match="both address the requested action"):
        evalset._verify_shared_ambiguity_focus("Can I use the lift alone?", alternatives)


def test_ambiguity_cannot_ask_for_a_direct_policy_classification() -> None:
    draft = AmbiguousDraft(
        question="Which pass type lets me borrow a ladder?",
        expectation="Ask the requester which pass they hold.",
        context=[
            {"ref": 1, "label": "Visitor", "quote": "A Visitor may borrow a key."},
            {"ref": 2, "label": "Staff", "quote": "Staff can borrow a ladder."},
        ],
    )
    with pytest.raises(ValueError, match="which named category"):
        _verify_ambiguity_options(draft)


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
        "cross case must require different facts from two sources": 6 + MAX_RECOVERY_BATCHES
    }


def test_missing_final_case_uses_bounded_recovery_and_recent_feedback(corpus) -> None:
    model = GeneratorFixture("needs recovery")
    suite = generate_suite(_requirements(), corpus, model)
    assert Counter(case.category for case in suite.cases) == CASE_COUNTS
    assert suite.recovery_batches == 1
    retry = next(request for request in model.generation_requests if "recovery" in request)
    assert retry["count"] == 1
    assert retry["rejection_feedback"][-1]["reason"] == "duplicate question"
    assert {item["source"] for item in retry["excerpts"]} == {"hours.md"}


def test_invalid_model_shape_can_be_retried_with_feedback(corpus) -> None:
    model = GeneratorFixture("invalid schema")
    suite = generate_suite(_requirements(), corpus, model)
    assert len(suite.cases) == 20
    assert suite.rejected_candidates == {"draft response did not match the category schema": 1}
    assert (
        model.generation_requests[1]["rejection_feedback"][0]["reason"] in suite.rejected_candidates
    )


def test_ambiguity_prefers_literal_source_choices(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "cards.md").write_text(
        "A Reader card allows six books. A Partner card allows three books.\n\n"
        "A Blue badge expires after two days. A Green badge expires after four days.",
        encoding="utf-8",
    )
    (tmp_path / "fees.md").write_text(
        "An Indoor permit costs INR 20. An Outdoor permit costs INR 30.", encoding="utf-8"
    )
    monkeypatch.setattr(evalset, "CASE_COUNTS", {"ambiguous": 3})

    class SourceFixture:
        def generate(self, schema_type, *, system, user):
            data = json.loads(user)
            if schema_type is GoldReview:
                return GoldReview(accepted=[case["number"] for case in data["cases"]])
            assert schema_type is SourceAmbiguityBatch
            return schema_type.model_validate(
                {
                    "cases": [
                        {"pair": pair["pair"], "question": question}
                        for pair in data["pairs"]
                        for verb, question in (
                            ("allows", "How many books can I borrow?"),
                            ("expires", "When does my badge expire?"),
                            ("costs", "How much will my permit cost?"),
                        )
                        if all(verb in option["quote"] for option in pair["alternatives"])
                    ]
                }
            )

    suite = generate_suite(_requirements(), load_corpus(tmp_path), SourceFixture())
    assert len(suite.cases) == 3
    assert suite.rejected_candidates == {}
    assert all(case.expected_status == "clarify" and len(case.context) == 2 for case in suite.cases)
    assert all(case.expectation.startswith("Ask whether the user means") for case in suite.cases)


def test_ambiguity_retains_both_rules_and_the_declared_alias(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "supplies.md").write_text(
        "The soft sleeve is available only at North Station. "
        "The rigid box is available only at South Station. Staff call either item a transport pack.",
        encoding="utf-8",
    )
    (tmp_path / "rooms.md").write_text("The exhibition closes at 5 p.m.", encoding="utf-8")
    monkeypatch.setattr(evalset, "CASE_COUNTS", {"ambiguous": 1})

    class NoModel:
        def generate(self, *args, **kwargs):
            pytest.fail("A documented alias availability fork should require no generation call")

    [case] = generate_suite(_requirements(), load_corpus(tmp_path), NoModel()).cases

    assert case.question == "Where can I get the transport pack?"
    assert case.expected_status == "clarify"
    assert "soft sleeve or the rigid box" in case.expectation
    assert case.context[0].quote == "The soft sleeve is available only at North Station."
    assert (
        case.context[1].quote == "The rigid box is available only at South Station. "
        "Staff call either item a transport pack."
    )


def test_rich_prose_supplies_one_exact_clause_per_single_question(tmp_path: Path, monkeypatch):
    (tmp_path / "hours.md").write_text("Booth 1 opens at 7:00.", encoding="utf-8")
    (tmp_path / "terms.md").write_text("A staff pass costs ten crowns.", encoding="utf-8")
    monkeypatch.setattr(evalset, "CASE_COUNTS", {"single": 2})

    class SourceFixture:
        def generate(self, schema_type, *, system, user):
            data = json.loads(user)
            if schema_type is GoldReview:
                return GoldReview(accepted=[1])
            assert schema_type is SourceSingleBatch
            assert "supported_topics" not in data and "prior_questions" not in data
            [excerpt] = data["excerpts"]
            question = (
                "When does booth 1 open?"
                if excerpt["source"] == "hours.md"
                else "What does a staff pass cost?"
            )
            return schema_type.model_validate(
                {"cases": [{"ref": excerpt["ref"], "question": question}]}
            )

    suite = generate_suite(_requirements(), load_corpus(tmp_path), SourceFixture())
    assert len(suite.cases) == 2
    assert {case.facts[0].evidence[0].source_path for case in suite.cases} == {
        "hours.md",
        "terms.md",
    }


def test_atomic_recovery_drafts_from_an_untried_clause(tmp_path, monkeypatch):
    for source, numbers in (("east.md", range(1, 5)), ("west.md", range(5, 9))):
        (tmp_path / source).write_text("\n".join(_booth_fact(n) for n in numbers))
    monkeypatch.setattr(evalset, "CASE_COUNTS", {"single": 2})
    primary_clauses = []
    recovery_clauses = []

    class SourceFixture:
        def generate(self, schema_type, *, system, user):
            data = json.loads(user)
            if schema_type is GoldReview:
                return GoldReview(accepted=[1])
            assert schema_type is SourceSingleBatch
            [excerpt] = data["excerpts"]
            quote = excerpt["text"]
            if "recovery" in data:
                assert quote not in primary_clauses
                recovery_clauses.append(quote)
            else:
                primary_clauses.append(quote)
                if len(primary_clauses) > 1:
                    return SourceSingleBatch(cases=[])
            number = quote.split()[1]
            return SourceSingleBatch(
                cases=[{"ref": excerpt["ref"], "question": f"When does booth {number} open?"}]
            )

    suite = generate_suite(_requirements(), load_corpus(tmp_path), SourceFixture())
    assert suite.recovery_batches == 1
    [recovered_quote] = recovery_clauses
    assert suite.cases[-1].facts[0].evidence[0].quote == recovered_quote
