import json
from pathlib import Path

import pytest

from forgeai.contracts import (
    AgentDraft,
    CoverageReview,
    IntakeDraft,
    RetrievalSettings,
    ToolSelection,
)
from forgeai.documents import load_corpus
from forgeai.factory import (
    FOCUSED_WINDOW_CHARS,
    FOCUSED_WINDOWS,
    CoverageQuoteReview,
    FocusedCoverageDecision,
    _assess_topics,
    collect_requirements,
    generate_definition,
)
from forgeai.judge import CaseResult, summarize_results
from forgeai.pipeline import _alternative, propose_repair
from forgeai.runtime import AnswerTrace
from forgeai.scope_guards import supports_policy_subject


def coverage_reply(schema_type, data, decision_for):
    if schema_type is FocusedCoverageDecision:
        return FocusedCoverageDecision.model_validate(decision_for(data["topic"]))
    assert schema_type is CoverageReview
    return CoverageReview.model_validate(
        {
            "topics": [
                {"topic_number": topic["topic_number"], **decision_for(topic["topic"])}
                for topic in data["topics"]
            ]
        }
    )


class FixtureModel:
    def __init__(self, *, bad_quote: bool = False) -> None:
        self.bad_quote = bad_quote
        self.calls = []

    def generate(self, schema_type, *, system, user):
        self.calls.append(schema_type)
        data = json.loads(user)
        if schema_type is IntakeDraft:
            return IntakeDraft(
                scope="Gardens office permits",
                audience="Plot holders",
                tone="Brief",
                must_answer_topics=["Permit expiry", "Gate opening hours"],
                must_refuse_topics=["Account edits"],
                clarifying_questions=["Should answers identify the printed form?"],
            )
        if schema_type in (CoverageReview, FocusedCoverageDecision):
            chunk_id = data["excerpts"][0]["chunk_id"]

            def decision_for(topic):
                return {
                    "supported": topic == "Permit expiry",
                    "reason": "Checked the supplied policy.",
                    "evidence": [
                        {
                            "chunk_id": chunk_id,
                            "quote": "31 April" if self.bad_quote else "31 March",
                        }
                    ]
                    if topic == "Permit expiry"
                    else [],
                }

            return coverage_reply(schema_type, data, decision_for)
        if schema_type is ToolSelection:
            assert data["supported_topics"] == [{"topic_number": 1, "topic": "Permit expiry"}]
            return ToolSelection(
                tool_needs=[
                    {"tool_id": "calculator", "reason": "Compute gate hours.", "topic_number": 2},
                ]
            )
        assert schema_type is AgentDraft
        assert data["supported_topics"] == ["Permit expiry"]
        assert data["excluded_topics"] == ["Account edits"]
        assert data["unsupported_topics"] == ["Gate opening hours"]
        return AgentDraft(system_prompt="Explain the permit.", retrieval=RetrievalSettings())


def test_grounding_excludes_unsupported_topics(tmp_path: Path) -> None:
    (tmp_path / "policy.md").write_text("Permits expire on 31 March.", encoding="utf-8")
    corpus = load_corpus(tmp_path)
    model = FixtureModel()
    requirements = collect_requirements("Explain permits and hours.", corpus, model)
    assert [topic.status for topic in requirements.topics] == ["supported", "unsupported"]
    assert requirements.topics[0].evidence[0].source_path == "policy.md"
    assert requirements.topics[0].evidence[0].locator == "words 1-5"
    assert requirements.clarifications[0].answer is None
    assert requirements.assumptions == [
        "No answer was supplied for: Should answers identify the printed form? "
        "Proceed using only available evidence."
    ]
    definition = generate_definition(requirements, model, model_id="fixture")
    assert "Gate opening hours" in definition.system_prompt
    assert definition.tool_ids == []
    assert definition.sources[0].path == "policy.md"
    _, raw_scope = definition.system_prompt.split("\n\nScope restrictions from intake:\n")
    assert json.loads(raw_scope) == {
        "supported_topics": ["Permit expiry"],
        "excluded_topics": ["Account edits"],
        "unsupported_topics": ["Gate opening hours"],
        "scope_summary": "Gardens office permits",
    }


@pytest.mark.parametrize(
    ("topic", "status"),
    [
        ("What is the check-in time for Silver Etching sessions?", "supported"),
        ("When does Silver Etching end?", "unsupported"),
        ("Who should Silver Etching visitors check in with when they arrive?", "unsupported"),
        ("What is the check-in time for Glass Stamping sessions?", "unsupported"),
    ],
)
def test_intake_recovers_unique_named_timing_rows_with_exact_quotes(tmp_path, topic, status):
    path = tmp_path / "timetable.csv"
    path.write_text(
        "service,rule,detail\nSilver Etching,Check-in starts,8 minutes before class\n"
        "Glass Stamping,Check-in starts,not 8 minutes before class\n",
        encoding="utf-8",
    )

    class UnresolvedModel:
        def generate(self, schema_type, **kwargs):
            return schema_type.model_validate(
                {"supported": False, "reason": "No rule located.", "evidence": []}
            )

    [result] = _assess_topics([topic], load_corpus(tmp_path), UnresolvedModel())

    assert result.status == status
    if status == "supported":
        assert result.evidence[0].quote == (
            "service: Silver Etching\nrule: Check-in starts\ndetail: 8 minutes before class"
        )
        assert result.evidence[0].locator == "row 2"


def test_generation_retains_explicit_both_options_policy_if_model_drops_it(tmp_path):
    (tmp_path / "policy.md").write_text("Permits expire on 31 March.", encoding="utf-8")
    model = FixtureModel()
    requirements = collect_requirements("Explain permits and hours.", load_corpus(tmp_path), model)
    requirements.brief = (
        "If two named passes apply, ask which pass they have and provide the details for both."
    )

    definition = generate_definition(requirements, model, model_id="fixture")

    assert (
        "ask which option applies and give the relevant source-backed details for both"
        in definition.system_prompt
    )


def test_validated_scope_survives_a_prompt_tournament_and_repair(tmp_path):
    (tmp_path / "policy.md").write_text("Permits expire on 31 March.", encoding="utf-8")
    model = FixtureModel()
    requirements = collect_requirements("Explain permits and hours.", load_corpus(tmp_path), model)
    requirements.scope = "Garden permits, desk usage, and facility details"
    baseline = generate_definition(requirements, model, model_id="fixture")

    class AlternateModel:
        def generate(self, schema, *, system, user):
            return schema(system_prompt="Explain the permit and cite the relevant policy.")

    alternate = _alternative(baseline, requirements, AlternateModel())
    scorecard = summarize_results(
        [
            CaseResult(
                case_id="scope-probe",
                category="single",
                question="When does my permit expire?",
                expected_status="answer",
                outcome="fail",
                failure="wrong_refusal",
                reason="The agent refused a documented request.",
                trace=AnswerTrace(),
            )
        ]
    )
    repaired = propose_repair(alternate, scorecard)
    assert repaired is not None
    revision, _ = repaired

    for definition in (baseline, alternate, revision):
        assert supports_policy_subject(
            definition.system_prompt, "facility details", include_summary=True
        )
        assert supports_policy_subject(definition.system_prompt, "desk usage", include_summary=True)
        assert not supports_policy_subject(definition.system_prompt, "facility details")


def test_scope_linkers_do_not_require_a_separate_action_quote(tmp_path):
    p = tmp_path / "notice.txt"
    clause = "Slot A: Use the North Desk for checkout."
    p.write_text(clause, encoding="utf-8")

    class ExactQuoteModel:
        def generate(self, schema_type, *, system, user):
            assert schema_type is FocusedCoverageDecision
            assert clause in json.loads(user)["excerpts"][0]["text"]
            return FocusedCoverageDecision(
                supported=True,
                reason="The notice gives the desk.",
                evidence=[{"chunk_id": "E1", "quote": clause}],
            )

    [topic] = _assess_topics(
        ["Which desk is used for checkout during Slot A according to the notice?"],
        load_corpus(tmp_path),
        ExactQuoteModel(),
    )
    assert topic.status == "supported"
    assert topic.evidence[0].quote == clause


def test_invented_quote_cannot_support_a_topic(tmp_path: Path) -> None:
    (tmp_path / "policy.md").write_text("Permits expire on 31 March.", encoding="utf-8")
    requirements = collect_requirements(
        "Explain permits and hours.", load_corpus(tmp_path), FixtureModel(bad_quote=True)
    )
    assert [topic.status for topic in requirements.topics] == ["unsupported", "unsupported"]
    assert requirements.topics[0].evidence == []


def test_empty_corpus_requires_no_model_call(tmp_path: Path) -> None:
    (tmp_path / "empty.md").touch()
    model = FixtureModel()
    requirements = collect_requirements("Explain permits.", load_corpus(tmp_path), model)
    assert requirements.topics == []
    assert requirements.skipped_inputs[0].path == "empty.md"
    assert model.calls == []


def test_intake_revisits_scope_with_the_requesters_reply(tmp_path: Path) -> None:
    (tmp_path / "policy.md").write_text("Permits expire on 31 March.", encoding="utf-8")
    captured = []

    class InteractiveFixture(FixtureModel):
        def generate(self, schema_type, *, system, user):
            if schema_type is IntakeDraft:
                captured.append(json.loads(user))
            return super().generate(schema_type, system=system, user=user)

    questions = []

    def ask(question: str) -> str:
        questions.append(question)
        return "Yes"

    r = collect_requirements(
        "Explain permits.", load_corpus(tmp_path), InteractiveFixture(), ask=ask
    )
    assert len(questions) == 1
    assert r.clarifications[0].answer == "Yes"
    assert r.assumptions == []
    assert captured[1]["clarifications"][0]["answer"] == "Yes"


def test_unverifiable_coverage_can_be_recovered_with_a_focused_recheck(tmp_path: Path) -> None:
    (tmp_path / "policy.md").write_text("Permits expire on 31 March.", encoding="utf-8")

    class RecheckFixture(FixtureModel):
        def generate(self, schema_type, *, system, user):
            if schema_type in (CoverageReview, FocusedCoverageDecision):
                self.bad_quote = schema_type is CoverageReview
            return super().generate(schema_type, system=system, user=user)

    model = RecheckFixture()
    requirements = collect_requirements("Explain permits.", load_corpus(tmp_path), model)
    assert model.calls.count(CoverageReview) == 1
    assert model.calls.count(FocusedCoverageDecision) == 2
    assert requirements.topics[0].status == "supported"
    assert requirements.topics[0].evidence[0].quote == "31 March"
    assert requirements.topics[1].status == "unsupported"


def test_unsolicited_calculation_and_live_tools_are_omitted(tmp_path: Path) -> None:
    (tmp_path / "policy.md").write_text("Permits expire on 31 March.", encoding="utf-8")

    class OverselectingFixture(FixtureModel):
        def generate(self, schema_type, *, system, user):
            if schema_type is ToolSelection:
                return ToolSelection(
                    tool_needs=[
                        {
                            "tool_id": "current_date",
                            "reason": "Could check dates.",
                            "topic_number": 1,
                        },
                        {
                            "tool_id": "weather_forecast",
                            "reason": "Could check weather.",
                            "topic_number": 1,
                        },
                        {
                            "tool_id": "calculator",
                            "reason": "Could calculate how much time remains.",
                            "topic_number": 1,
                        },
                    ]
                )
            return super().generate(schema_type, system=system, user=user)

    requirements = collect_requirements(
        "Explain permits.", load_corpus(tmp_path), OverselectingFixture()
    )
    assert requirements.tools == []
    calculated = collect_requirements(
        "Explain permits and calculate remaining time when given a reference date.",
        load_corpus(tmp_path),
        OverselectingFixture(),
    )
    assert [item.tool_id for item in calculated.tools] == ["calculator"]


def test_invalid_coverage_batch_retries_separately_without_discarding_supported_topics(
    tmp_path: Path,
) -> None:
    from forgeai.model import ModelError

    (tmp_path / "workshop.md").write_text("Admission starts at noon.", encoding="utf-8")

    class FragileCoverage:
        def generate(self, schema_type, *, system, user):
            content = json.loads(user)
            if schema_type is CoverageReview:
                raise ModelError("Model returned invalid CoverageReview after two attempts.")
            assert schema_type is FocusedCoverageDecision
            supported = content["topic"] == "Admission time"
            return FocusedCoverageDecision(
                supported=supported,
                reason="Checked the source.",
                evidence=[
                    {
                        "chunk_id": content["excerpts"][0]["chunk_id"],
                        "quote": "Admission starts at noon.",
                    }
                ]
                if supported
                else [],
            )

    results = _assess_topics(
        ["Admission time", "Ticket price"],
        load_corpus(tmp_path),
        FragileCoverage(),
    )
    assert [item.status for item in results] == ["supported", "unsupported"]


def test_unusable_batch_indices_get_numberless_focused_decisions(tmp_path: Path) -> None:
    quotes = {
        "Pickup quote components": "The amount due at pickup is the rental charge plus the refundable deposit.",
        "Late fees": "A return after the confirmed time incurs one extra day of the booked daily rate.",
        "Refund dates": "Deposit refunds are issued within two business days.",
        "Quote validity": "Written quotes remain valid for 48 hours.",
    }
    (tmp_path / "terms.md").write_text("\n\n".join(quotes.values()), encoding="utf-8")
    corpus = load_corpus(tmp_path)
    focused_topics = []

    class UnusableBatch:
        def generate(self, schema_type, *, system, user):
            data = json.loads(user)

            def decision_for(topic):
                quote = quotes[topic]
                ref = next(item["chunk_id"] for item in data["excerpts"] if quote in item["text"])
                return {
                    "supported": True,
                    "reason": "The supplied terms state the policy.",
                    "evidence": [{"chunk_id": ref, "quote": quote}],
                }

            if schema_type is CoverageReview:
                return CoverageReview.model_validate(
                    {
                        "topics": [
                            {"topic_number": 2, **decision_for("Late fees")},
                            {"topic_number": 2, **decision_for("Late fees")},
                            {"topic_number": 7, **decision_for("Refund dates")},
                            {"topic_number": 4, **decision_for("Quote validity")},
                        ]
                    }
                )
            assert schema_type is FocusedCoverageDecision
            assert "topics" not in data
            assert "topic_number" not in schema_type.model_json_schema()["properties"]
            focused_topics.append(data["topic"])
            return schema_type.model_validate(decision_for(data["topic"]))

    model = UnusableBatch()
    results = _assess_topics(list(quotes), corpus, model)
    assert focused_topics == list(quotes)[:3]
    assert all(result.status == "supported" for result in results)
    assert {result.topic: result.evidence[0].quote for result in results} == quotes

    focused_topics.clear()
    [result] = _assess_topics(["Late fees"], corpus, model)
    assert focused_topics == ["Late fees"]
    assert result.evidence[0].quote == quotes["Late fees"]


def test_focused_evidence_keeps_complete_policy_in_neighboring_chunk() -> None:
    docs = Path(__file__).resolve().parents[1] / "examples" / "rental" / "docs"
    corpus = load_corpus(docs)
    clause = (
        "A return after the confirmed time incurs one extra day of the booked daily rate "
        "per unit for each started 24-hour period of lateness."
    )
    [exact_hit] = corpus.search("Late fees", top_k=1)
    assert clause not in exact_hit.text
    [full_source] = [chunk for chunk in corpus.chunks if clause in chunk.text]
    quote = "A return after the confirmed time incurs one extra day of the booked daily rate"
    calls = []

    class ArchiveCoverage:
        def generate(self, schema_type, *, system, user):
            assert schema_type is FocusedCoverageDecision
            content = json.loads(user)
            excerpts = content["excerpts"]
            calls.append(content["topic"])
            assert len(excerpts) <= FOCUSED_WINDOWS
            assert all(len(item["text"]) <= FOCUSED_WINDOW_CHARS for item in excerpts)
            source = next(item for item in excerpts[:2] if item["text"] == clause)
            assert source["locator"] == full_source.locator
            return FocusedCoverageDecision(
                supported=True,
                reason="The source specifies the charge for a late return.",
                evidence=[{"chunk_id": source["chunk_id"], "quote": quote}],
            )

    [result] = _assess_topics(["Late fees"], corpus, ArchiveCoverage())
    assert calls == ["Late fees"]
    assert result.status == "supported"
    [evidence] = result.evidence
    assert (evidence.chunk_id, evidence.locator, evidence.quote) == (
        full_source.id,
        full_source.locator,
        quote,
    )


def test_focused_recheck_recovers_card_replacement_and_leaves_hours_unsupported() -> None:
    corpus = load_corpus(Path(__file__).resolve().parents[1] / "examples" / "library" / "docs")
    procedure = "Library desk staff can replace a lost card after verifying identity."
    calls = []

    class MissedCondition:
        def generate(self, schema_type, *, system, user):
            content = json.loads(user)
            if schema_type is FocusedCoverageDecision:
                calls.append(content["topic"])
                if content["topic"] == "How to replace a card":
                    assert procedure in content["excerpts"][0]["text"]
                    assert "A single complete rule" in system
            return coverage_reply(
                schema_type,
                content,
                lambda topic: {
                    "supported": False,
                    "reason": "No detailed steps or direct schedule were documented.",
                    "evidence": [],
                },
            )

    result, hours = _assess_topics(
        ["How to replace a card", "Branch opening hours"], corpus, MissedCondition()
    )

    assert calls == ["How to replace a card", "Branch opening hours"]
    assert result.status == "supported"
    [evidence] = result.evidence
    assert (evidence.source_path, evidence.quote) == ("membership.md", procedure)
    assert evidence.quote in next(
        chunk.text for chunk in corpus.chunks if chunk.id == evidence.chunk_id
    )
    assert hours.status == "unsupported"
    assert hours.evidence == []


@pytest.mark.parametrize(
    ("source_text", "expected"),
    [
        (
            "Site supervisors may release an equipment hold after confirming availability.",
            "supported",
        ),
        ("Equipment hold eligibility requires verification from the supervisor.", "unsupported"),
        (
            "Site supervisors may release equipment after confirming an equipment hold.",
            "unsupported",
        ),
        (
            "Site supervisors may release equipment for an equipment hold after confirming availability.",
            "unsupported",
        ),
        ("Site supervisors may release an equipment hold if it is applicable.", "unsupported"),
        ("Site supervisors may release an equipment hold if eligible.", "unsupported"),
        (
            "Site supervisors may release an equipment hold by following the procedure in Appendix A.",
            "unsupported",
        ),
        (
            'An illustrative example states "Site supervisors may release an equipment hold '
            'after confirming availability."',
            "unsupported",
        ),
    ],
)
def test_focused_recovery_requires_the_exact_operation_and_condition(
    tmp_path: Path, source_text: str, expected: str
) -> None:
    from forgeai.model import ModelError

    (tmp_path / "equipment.md").write_text(source_text, encoding="utf-8")

    class MalformedDecision:
        def generate(self, schema_type, *, system, user):
            assert schema_type is FocusedCoverageDecision
            raise ModelError("Model returned invalid FocusedCoverageDecision after two attempts.")

    [result] = _assess_topics(
        ["How to release an equipment hold"], load_corpus(tmp_path), MalformedDecision()
    )

    assert result.status == expected
    assert [item.quote for item in result.evidence] == (
        [source_text] if expected == "supported" else []
    )


def test_focused_recheck_recovers_missed_procedures_without_filling_gaps(tmp_path: Path) -> None:
    arrival = "Live presenters must check in at the studio 15 minutes before transmission"
    handover = "The outgoing presenter leaves console settings and cue notes at the desk"
    (tmp_path / "arrival.md").write_text(arrival + ".", encoding="utf-8")
    (tmp_path / "transition.md").write_text(f"# Handover\n\n{handover}.", encoding="utf-8")
    supported = {"studio arrival procedures": arrival, "Handing over a live show": handover}
    calls = []
    quote_reviews = []

    class MissedProcedures:
        def generate(self, schema_type, *, system, user):
            content = json.loads(user)
            if schema_type is CoverageQuoteReview:
                quote_reviews.append(content)
                assert content["quotes"] == [supported[content["topic"]]]
                return CoverageQuoteReview(relevant=True)
            single = schema_type is FocusedCoverageDecision
            calls.append(1 if single else len(content["topics"]))
            if single:
                assert "equivalent wording" in system

            def decision_for(topic):
                quote = supported.get(topic) if single else None
                evidence = [
                    {"chunk_id": excerpt["chunk_id"], "quote": quote}
                    for excerpt in content["excerpts"]
                    if quote and quote in excerpt["text"]
                ]
                return {
                    "supported": bool(evidence),
                    "reason": "Checked for a substantive answer.",
                    "evidence": evidence,
                }

            return coverage_reply(schema_type, content, decision_for)

    results = _assess_topics(
        [*supported, "Studio hire fees"], load_corpus(tmp_path), MissedProcedures()
    )
    assert calls == [3, 1, 1, 1]
    assert [item["topic"] for item in quote_reviews] == list(supported)
    assert [item.status for item in results] == ["supported", "supported", "unsupported"]
    assert [(item.evidence[0].source_path, item.evidence[0].quote) for item in results[:2]] == [
        ("arrival.md", arrival),
        ("transition.md", handover),
    ]
    assert results[2].evidence == []


@pytest.mark.parametrize("find_return_policy", [True, False])
def test_adjacent_actions_need_relevant_quotes(tmp_path: Path, find_return_policy: bool) -> None:
    borrow = "Members can borrow up to six books and one kit."
    hold = "Members can place two active holds for books."
    returned = "Books and kits must be returned to the lending desk."
    (tmp_path / "rules.md").write_text("\n\n".join([borrow, hold, returned]), encoding="utf-8")
    topics = ["Holding books", "Returning books and kits"]
    focused = []
    quote_reviewed = []

    class AdjacentRules:
        def generate(self, schema_type, *, system, user):
            data = json.loads(user)
            if schema_type is CoverageQuoteReview:
                quote_reviewed.append(data)
                assert data["actions"] == ["returning"]
                assert data["quotes"] == [borrow]
                return CoverageQuoteReview(relevant=False)
            single = schema_type is FocusedCoverageDecision

            def decision_for(name):
                quote = borrow
                if single:
                    focused.append(name)
                    if name == topics[0]:
                        quote = hold
                    elif find_return_policy:
                        quote = returned
                source = next(item for item in data["excerpts"] if quote in item["text"])
                return {
                    "supported": True,
                    "reason": "Lists a policy.",
                    "evidence": [{"chunk_id": source["chunk_id"], "quote": quote}],
                }

            return coverage_reply(schema_type, data, decision_for)

    results = _assess_topics(topics, load_corpus(tmp_path), AdjacentRules())
    assert focused == topics
    assert results[0].status == "supported"
    assert results[0].evidence[0].quote == hold
    if find_return_policy:
        assert results[1].status == "supported"
        assert results[1].evidence[0].quote == returned
        assert not quote_reviewed
    else:
        assert results[1].status == "unsupported"
        assert not results[1].evidence
        assert len(quote_reviewed) == 1


def test_source_clauses_recover_intake_synonyms_without_assuming_opening_hours() -> None:
    corpus = load_corpus(Path(__file__).parent / "fixtures" / "rehearsal" / "docs")
    source_fragments = {
        "Submitting a recording": "A prerecorded episode must be submitted as a WAV file.",
        "Reporting faults": "tell the duty coordinator",
        "What is the procedure for handling a listener message with private contact details?": (
            "must stay in the volunteer inbox"
        ),
        "Studio opening hours": "Live presenters must check in at the studio 15 minutes",
    }
    reviewed = []

    class HeldOutCoverage:
        def generate(self, schema_type, *, system, user):
            data = json.loads(user)
            if schema_type is CoverageQuoteReview:
                reviewed.append(data["topic"])
                assert data["actions"] == ["opening"]
                return CoverageQuoteReview(relevant=False)

            def decision_for(topic):
                quote = source_fragments[topic]
                source = next(item for item in data["excerpts"] if quote in item["text"])
                return {
                    "supported": True,
                    "reason": "The excerpts contain a policy.",
                    "evidence": [{"chunk_id": source["chunk_id"], "quote": quote}],
                }

            return coverage_reply(schema_type, data, decision_for)

    results = _assess_topics(list(source_fragments), corpus, HeldOutCoverage())

    assert [result.status for result in results] == ["supported"] * 3 + ["unsupported"]
    assert reviewed == ["Studio opening hours"]
    assert [result.evidence[0].quote for result in results[:3]] == [
        "A prerecorded episode must be submitted as a WAV file.",
        "In case of a technical fault, tell the duty coordinator and write down the affected input.",
        "A message containing a listener's private contact details must stay in the volunteer inbox.",
    ]


@pytest.mark.parametrize(
    "deposit",
    [
        "How to calculate the refundable deposit for a requested item based on deposit amount and quantity",
        "Calculate refundable deposit based on SKU and quantity",
        "Refundable deposit calculation by SKU and requested number of units",
    ],
)
def test_verified_rental_formula_recovers_deposit_coverage(deposit):
    corpus = load_corpus(Path(__file__).resolve().parents[1] / "examples" / "rental" / "docs")
    other_topic = "How to calculate the refundable deposit after applying a discretionary discount"

    class MissedCoverage:
        def generate(self, schema_type, *, system, user):
            return coverage_reply(
                schema_type,
                json.loads(user),
                lambda _: {"supported": False, "reason": "Coverage was missed.", "evidence": []},
            )

    verified, excluded = _assess_topics([deposit, other_topic], corpus, MissedCoverage())
    assert (verified.status, excluded.status) == ("supported", "unsupported")
    assert verified.evidence[0].source_path == "rental-terms.md"
    assert verified.evidence[0].quote.startswith("Multiply the deposit by the quantity")
    assert verified.evidence[1].source_path == "rate-card.csv"
    assert verified.evidence[1].locator == "row 2"
    assert "sku: TL-04" in verified.evidence[1].quote
    assert "refundable_deposit_inr: 1000" in verified.evidence[1].quote


@pytest.mark.parametrize(
    ("rows", "rule", "expected"),
    [
        ("RD-1,200\nRD-2,0", "Multiply the deposit by the quantity.", "supported"),
        ("RD-1,200", "A refundable security deposit is required.", "unsupported"),
        ("RD-1,200", "Multiply the deposit by the rental days.", "unsupported"),
        ("RD-1,200\nrd-1,240", "Multiply the deposit by the quantity.", "unsupported"),
        ("RD-1,200\nRD-2,enquire", "Multiply the deposit by the quantity.", "unsupported"),
        ("RD-1,EUR 200", "Multiply the deposit by the quantity.", "unsupported"),
    ],
)
def test_deposit_coverage_needs_a_documented_rule_and_valid_unique_amounts(
    tmp_path, rows, rule, expected
):
    (tmp_path / "rate-card.csv").write_text(
        f"sku,refundable_deposit_inr\n{rows}\n", encoding="utf-8"
    )
    (tmp_path / "terms.md").write_text(rule + "\n", encoding="utf-8")
    [assessment] = _assess_topics(
        ["Calculate refundable deposit based on SKU and quantity"], load_corpus(tmp_path), object()
    )
    assert assessment.status == expected
    assert bool(assessment.evidence) == (expected == "supported")


def test_documented_rental_pickup_requirements_recover_missed_coverage():
    corpus = load_corpus(Path(__file__).resolve().parents[1] / "examples" / "rental" / "docs")

    class MissedCoverage:
        def generate(self, schema_type, *, system, user):
            return coverage_reply(
                schema_type,
                json.loads(user),
                lambda _: {"supported": False, "reason": "Coverage was missed.", "evidence": []},
            )

    topic = "Explain pickup process, including required identification and quote validity"
    covered, unsupported = _assess_topics([topic, topic + " and taxes"], corpus, MissedCoverage())
    assert (covered.status, unsupported.status) == ("supported", "unsupported")
    assert all(item.source_path == "rental-terms.md" for item in covered.evidence)
    assert [item.quote for item in covered.evidence] == [
        "Bring government-issued photo identification and the confirmation number to the counter.",
        "Staff and the renter check and record equipment condition before the equipment leaves.",
        "A written quote is valid for 48 hours from issue and does not reserve stock.",
    ]


def test_documented_returns_recover_missed_coverage_and_keep_hours_unsupported():
    docs = Path(__file__).resolve().parents[1] / "examples" / "library" / "docs"

    class MissedCoverage:
        def generate(self, schema_type, *, system, user):
            return coverage_reply(
                schema_type,
                json.loads(user),
                lambda _: {
                    "supported": False,
                    "reason": "Coverage was missed.",
                    "evidence": [],
                },
            )

    methods, with_fees, hours = _assess_topics(
        [
            "Return methods for books and activity kits",
            "Return process, charges, and penalties",
            "Branch opening hours",
        ],
        load_corpus(docs),
        MissedCoverage(),
    )
    assert (methods.status, with_fees.status, hours.status) == (
        "supported",
        "supported",
        "unsupported",
    )
    assert [item.quote for item in methods.evidence] == [
        "Books may be returned to the desk or through the return slot at any Paperbridge branch.",
        "Activity kits must go back to the desk at the branch that lent them so staff can check the pieces.",
    ]
    assert [item.quote for item in with_fees.evidence[2:]] == [
        "An overdue book incurs INR 5 per calendar day, capped at INR 50 per book.",
        "An overdue activity kit incurs INR 20 per calendar day, capped at INR 200 per kit.",
    ]
    assert all(item.source_path == "borrowing.md" for item in with_fees.evidence)
    assert hours.evidence == []


def test_return_coverage_requires_both_item_rules_and_does_not_guess_fees(tmp_path):
    (tmp_path / "rules.md").write_text(
        "Books may be returned to the desk. Activity kits can be borrowed for a week.",
        encoding="utf-8",
    )

    class MissedCoverage:
        def generate(self, schema_type, *, system, user):
            return coverage_reply(
                schema_type,
                json.loads(user),
                lambda _: {"supported": False, "reason": "No directly cited rule.", "evidence": []},
            )

    topics = ["Return methods for books", "Return methods for books and activity kits"]
    book, combined = _assess_topics(topics, load_corpus(tmp_path), MissedCoverage())
    assert book.status == "supported"
    assert combined.status == "unsupported"
    (tmp_path / "rules.md").write_text(
        "Books may be returned to the desk. Activity kits must be returned to the tool counter.",
        encoding="utf-8",
    )
    [fees] = _assess_topics(["Return process and charges"], load_corpus(tmp_path), MissedCoverage())
    assert fees.status == "unsupported"


def test_verified_rate_card_recovers_only_sku_and_item_listing_coverage():
    corpus = load_corpus(Path(__file__).resolve().parents[1] / "examples" / "rental" / "docs")
    topics = [
        "Which SKUs are available in the rate card and their corresponding items",
        "Which SKUs are available in stock now and their corresponding items",
        "Which SKUs are available in the rate card and their corresponding items and taxes",
    ]

    class UnverifiableCoverage:
        def generate(self, schema_type, *, system, user):
            return coverage_reply(
                schema_type,
                json.loads(user),
                lambda _: {
                    "supported": True,
                    "reason": "Purports to cite a row.",
                    "evidence": [{"chunk_id": "E1", "quote": "made-up row evidence"}],
                },
            )

    listed, live, tax = _assess_topics(topics, corpus, UnverifiableCoverage())
    assert (listed.status, live.status, tax.status) == ("supported", "unsupported", "unsupported")
    assert {item.source_path for item in listed.evidence} == {"rate-card.csv"}
    assert {item.locator for item in listed.evidence} == {"row 2"}
    assert [item.quote for item in listed.evidence] == ["sku: TL-04", "item: LED Work Light"]


@pytest.mark.parametrize(
    ("rows", "second_table", "expected"),
    [
        ("SKU,Item Name\nABC,Desk lamp\n", False, "supported"),
        ("SKU,Item Name\nABC,\n", False, "unsupported"),
        ("SKU,Item Name\nABC,Desk lamp\nABC,Button lamp\n", False, "unsupported"),
        ("SKU,Item Name\nABC,Desk lamp\n", True, "unsupported"),
    ],
)
def test_sku_listing_requires_unambiguous_csv_records(tmp_path, rows, second_table, expected):
    (tmp_path / "catalogue.csv").write_text(rows, encoding="utf-8")
    if second_table:
        (tmp_path / "second-catalogue.csv").write_text(rows, encoding="utf-8")

    class MissedCoverage:
        def generate(self, schema_type, *, system, user):
            return coverage_reply(
                schema_type,
                json.loads(user),
                lambda _: {"supported": False, "reason": "Coverage was missed.", "evidence": []},
            )

    [assessment] = _assess_topics(
        ["List the SKUs and their corresponding item names from the catalogue."],
        load_corpus(tmp_path),
        MissedCoverage(),
    )
    assert assessment.status == expected
    assert bool(assessment.evidence) == (expected == "supported")


def test_reporting_requires_the_condition_in_the_same_source_clause(tmp_path: Path) -> None:
    (tmp_path / "guide.md").write_text(
        "Tell the supervisor when a guest arrives. A faulty console must stay unplugged.",
        encoding="utf-8",
    )

    class MismatchedReport:
        def generate(self, schema_type, *, system, user):
            data = json.loads(user)
            if schema_type is CoverageQuoteReview:
                assert data["actions"] == ["reporting"]
                return CoverageQuoteReview(relevant=False)
            return FocusedCoverageDecision(
                supported=True,
                reason="A reporting instruction is present.",
                evidence=[
                    {"chunk_id": data["excerpts"][0]["chunk_id"], "quote": "Tell the supervisor"}
                ],
            )

    [result] = _assess_topics(
        ["Reporting faulty consoles"], load_corpus(tmp_path), MismatchedReport()
    )

    assert result.status == "unsupported"
    assert not result.evidence
