import json
from pathlib import Path

from forgeai.contracts import (
    AgentDraft,
    CoverageReview,
    IntakeDraft,
    RetrievalSettings,
    ToolSelection,
)
from forgeai.documents import load_corpus
from forgeai.factory import _assess_topics, collect_requirements, generate_definition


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
        if schema_type is CoverageReview:
            chunk_id = data["excerpts"][0]["chunk_id"]
            return CoverageReview.model_validate(
                {
                    "topics": [
                        {
                            "topic_number": topic["topic_number"],
                            "supported": topic["topic"] == "Permit expiry",
                            "reason": "Checked the supplied policy.",
                            "evidence": [
                                {
                                    "chunk_id": chunk_id,
                                    "quote": "31 April" if self.bad_quote else "31 March",
                                }
                            ]
                            if topic["topic"] == "Permit expiry"
                            else [],
                        }
                        for topic in data["topics"]
                    ]
                }
            )
        if schema_type is ToolSelection:
            assert data["supported_topics"] == [{"topic_number": 1, "topic": "Permit expiry"}]
            return ToolSelection(
                tool_needs=[
                    {"tool_id": "calculator", "reason": "Compute gate hours.", "topic_number": 2},
                ]
            )
        assert schema_type is AgentDraft
        assert data["supported_topics"] == ["Permit expiry"]
        assert data["excluded_topics"] == ["Gate opening hours", "Account edits"]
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
            if schema_type is CoverageReview:
                self.bad_quote = bool(len(json.loads(user)["topics"]) > 1)
            return super().generate(schema_type, system=system, user=user)

    model = RecheckFixture()
    requirements = collect_requirements("Explain permits.", load_corpus(tmp_path), model)
    assert model.calls.count(CoverageReview) == 3
    assert requirements.topics[0].status == "supported"
    assert requirements.topics[0].evidence[0].quote == "31 March"
    assert requirements.topics[1].status == "unsupported"


def test_unsolicited_live_tools_are_omitted(tmp_path: Path) -> None:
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
                    ]
                )
            return super().generate(schema_type, system=system, user=user)

    requirements = collect_requirements(
        "Explain permits.", load_corpus(tmp_path), OverselectingFixture()
    )
    assert requirements.tools == []


def test_invalid_coverage_batch_retries_separately_without_discarding_supported_topics(
    tmp_path: Path,
) -> None:
    from forgeai.model import ModelError

    (tmp_path / "workshop.md").write_text("Admission starts at noon.", encoding="utf-8")

    class FragileCoverage:
        def generate(self, schema_type, *, system, user):
            content = json.loads(user)
            topics = content["topics"]
            if len(topics) > 1:
                raise ModelError("Model returned invalid CoverageReview after two attempts.")
            supported = topics[0]["topic"] == "Admission time"
            return CoverageReview.model_validate(
                {
                    "topics": [
                        {
                            "topic_number": 1,
                            "supported": supported,
                            "reason": "Checked the source.",
                            "evidence": [
                                {
                                    "chunk_id": content["excerpts"][0]["chunk_id"],
                                    "quote": "Admission starts at noon.",
                                }
                            ]
                            if supported
                            else [],
                        }
                    ]
                }
            )

    results = _assess_topics(
        ["Admission time", "Ticket price"],
        load_corpus(tmp_path),
        FragileCoverage(),
    )
    assert [item.status for item in results] == ["supported", "unsupported"]


def test_focused_recheck_recovers_missed_procedures_without_filling_gaps(tmp_path: Path) -> None:
    arrival = "Live presenters must check in at the studio 15 minutes before transmission"
    handover = "The outgoing presenter leaves console settings and cue notes at the desk"
    (tmp_path / "arrival.md").write_text(arrival + ".", encoding="utf-8")
    (tmp_path / "transition.md").write_text(f"# Handover\n\n{handover}.", encoding="utf-8")
    supported = {"studio arrival procedures": arrival, "Handing over a live show": handover}
    calls = []

    class MissedProcedures:
        def generate(self, schema_type, *, system, user):
            assert schema_type is CoverageReview
            content = json.loads(user)
            topics = content["topics"]
            calls.append(len(topics))
            if len(topics) == 1:
                assert "equivalent wording" in system
            results = []
            for topic in topics:
                quote = supported.get(topic["topic"]) if len(topics) == 1 else None
                evidence = [
                    {"chunk_id": excerpt["chunk_id"], "quote": quote}
                    for excerpt in content["excerpts"]
                    if quote and quote in excerpt["text"]
                ]
                results.append(
                    {
                        "topic_number": topic["topic_number"],
                        "supported": bool(evidence),
                        "reason": "Checked for a substantive answer.",
                        "evidence": evidence,
                    }
                )
            return CoverageReview.model_validate({"topics": results})

    results = _assess_topics(
        [*supported, "Studio hire fees"], load_corpus(tmp_path), MissedProcedures()
    )
    assert calls == [3, 1, 1, 1]
    assert [item.status for item in results] == ["supported", "supported", "unsupported"]
    assert [(item.evidence[0].source_path, item.evidence[0].quote) for item in results[:2]] == [
        ("arrival.md", arrival),
        ("transition.md", handover),
    ]
    assert results[2].evidence == []
