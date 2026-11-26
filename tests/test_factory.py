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
from forgeai.factory import collect_requirements, generate_definition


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
                            "topic_number": 1,
                            "supported": True,
                            "reason": "Expiry is printed in the source.",
                            "evidence": [
                                {
                                    "chunk_id": chunk_id,
                                    "quote": "31 April" if self.bad_quote else "31 March",
                                }
                            ],
                        },
                        {
                            "topic_number": 2,
                            "supported": False,
                            "reason": "No opening hours appear in the source.",
                            "evidence": [],
                        },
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
    assert model.calls.count(CoverageReview) == 2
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
