import json
from collections import deque
from pathlib import Path

import pytest

from forgeai.budget import BudgetExceeded
from forgeai.contracts import AgentDefinition, ChatResponse
from forgeai.documents import load_corpus
from forgeai.evalset import EvalCase, EvalSuite, ExpectedFact, FactEvidence
from forgeai.judge import JudgeVerdict, evaluate_case, evaluate_suite, summarize_results
from forgeai.model import ModelError
from forgeai.runtime import AnswerEvidence
from forgeai.tool_evaluation import ToolExpectation
from forgeai.tools import ToolResult


class ScriptedModel:
    def __init__(self, *responses):
        self.responses = deque(responses)
        self.calls = []

    def generate(self, schema_type, *, system, user):
        self.calls.append((schema_type, system, json.loads(user)))
        result = self.responses.popleft()
        if isinstance(result, Exception):
            raise result
        return schema_type.model_validate(result)


@pytest.fixture
def corpus(tmp_path: Path):
    (tmp_path / "general.txt").write_text("Standard book loans last 14 days.", encoding="utf-8")
    (tmp_path / "extension.txt").write_text("Book loans can be renewed once.", encoding="utf-8")
    return load_corpus(tmp_path)


def _definition():
    return AgentDefinition(system_prompt="VERSION PRIVATE. Use the supplied loan records.")


def _fact(corpus, source_path, text):
    document = next(doc for doc in corpus.documents if doc.path == source_path)
    chunk = next(chunk for chunk in corpus.chunks if chunk.document_id == document.id)
    evidence = FactEvidence(
        chunk_id=f"prior-{chunk.id}",
        quote=chunk.text,
        source_id=document.id,
        source_path=document.path,
        source_sha256=document.sha256,
        locator=chunk.locator,
    )
    return ExpectedFact(text=text, evidence=[evidence]), chunk.id


def _single(corpus):
    fact, cite = _fact(corpus, "general.txt", "Standard book loans last 14 days.")
    return (
        EvalCase(
            id="single-01",
            question="How long do standard book loans last?",
            category="single",
            expected_status="answer",
            expectation="State the standard loan duration with its source.",
            facts=[fact],
        ),
        cite,
    )


def _verdict(*statuses, behavior_matches=True, unsupported_claims=()):
    return {
        "behavior_matches": behavior_matches,
        "facts": [{"number": index, "status": value} for index, value in enumerate(statuses, 1)],
        "unsupported_claims": list(unsupported_claims),
        "reason": "Independent assessment.",
    }


@pytest.fixture
def receiving_case(tmp_path: Path):
    shore = "Shore deliveries require one receiving record."
    vessel = "Vessel deliveries require two receiving records."
    (tmp_path / "receiving-policy.md").write_text(f"{shore}\n{vessel}\n", encoding="utf-8")
    corpus = load_corpus(tmp_path)
    fact, cite = _fact(corpus, "receiving-policy.md", shore)
    case = EvalCase(
        id="ambiguous-204dd5b82f61a8fc",
        question="For my own operations, how many receiving records are required for deliveries to shore?",
        category="ambiguous",
        expected_status="clarify",
        expectation="Ask if the delivery is to shore or vessel.",
        context=[fact.evidence[0].model_copy(update={"quote": quote}) for quote in (shore, vessel)],
    )
    return corpus, case, cite


def test_supported_paraphrase_uses_current_chunk_and_blind_judge(corpus):
    case, cite = _single(corpus)
    model = ScriptedModel(
        {"status": "answer", "text": "Two weeks.", "citations": [cite]},
        _verdict("supported"),
    )
    seen = []
    score = evaluate_suite(
        _definition(), corpus, model, EvalSuite(cases=[case]), on_case=seen.append
    )
    result = score.results[0]
    assert seen == score.results
    assert score.passed == 1 and score.quality_pass
    assert result.evaluation.expected_evidence_cited
    assert result.evaluation.facts[0].cited_evidence_ids == [cite]
    schema, system, payload = model.calls[1]
    assert schema is JudgeVerdict
    assert "VERSION PRIVATE" not in system + json.dumps(payload)
    assert payload["cited_evidence"] == [{"id": cite, "text": "Standard book loans last 14 days."}]
    assert result.trace.retrieved_chunk_ids[0] == cite
    assert result.trace.stop_reason == "generated"


def test_correct_answer_with_unnecessary_calculation_fails_tool_gate(corpus):
    case, citation = _single(corpus)
    case = case.model_copy(
        update={"tool_expectation": ToolExpectation(forbidden_tools=["calculator"])}
    )
    chunk = next(chunk for chunk in corpus.chunks if chunk.id == citation)

    class Runtime:
        def answer_with_trace(self, _question, *, trace):
            trace.evidence.append(
                AnswerEvidence(
                    chunk_id=chunk.id,
                    document_id=chunk.document_id,
                    source_path="general.txt",
                    locator=chunk.locator,
                    text=chunk.text,
                )
            )
            trace.tool_results.append(
                ToolResult("calculator", {"expression": "14", "value": "14"}, ("tool:calculator",))
            )
            return ChatResponse(status="answer", text="14 days.", citations=[citation]), trace

    result = evaluate_case(Runtime(), ScriptedModel(_verdict("supported")), case)
    assert result.case_id == case.id
    assert result.answer_outcome == "pass"
    assert result.tool_behavior.outcome == "fail"
    assert result.outcome == "fail"
    assert result.failure == "tool_defect"
    ordinary_passes = [
        result.model_copy(
            update={
                "case_id": f"ordinary-{i}",
                "outcome": "pass",
                "failure": None,
                "tool_behavior": None,
            }
        )
        for i in range(9)
    ]
    score = summarize_results([result, *ordinary_passes])
    assert score.score == 0.9
    assert score.answer_score.passed == 10
    assert score.tool_score.total == 1 and score.tool_score.failed == 1
    assert not score.quality_pass


@pytest.mark.parametrize("starts_with_question", [True, False])
def test_judge_accepts_a_clarifying_question_before_grounded_branch_details(
    corpus, starts_with_question
):
    case = EvalCase(
        id="ambiguity-multi-option",
        question="How long do my book loans last?",
        category="ambiguous",
        expected_status="clarify",
        expectation="Ask the loan type and state the relevant rules for both possibilities.",
    )
    clarification = "Which type of loan applies?\n\n" if starts_with_question else ""
    _, citation = _fact(corpus, "general.txt", "Standard book loans last 14 days.")
    candidate = {
        "status": "clarify",
        "text": clarification + "Standard book loans last 14 days.",
        "citations": [citation],
    }
    continuation = ({"in_scope": True}, _verdict()) if starts_with_question else (candidate,)
    model = ScriptedModel(candidate, *continuation)
    [result] = evaluate_suite(_definition(), corpus, model, EvalSuite(cases=[case])).results
    assert result.outcome == ("pass" if starts_with_question else "fail")
    if not starts_with_question:
        assert result.failure == "prompt_defect"
        assert result.trace.stop_reason == "invalid_clarification"


def test_hallucinated_citation_is_a_critical_failure(corpus):
    case, _ = _single(corpus)
    bad = {"status": "answer", "text": "14 days.", "citations": ["made-up"]}
    score = evaluate_suite(_definition(), corpus, ScriptedModel(bad, bad), EvalSuite(cases=[case]))
    result = score.results[0]
    assert result.failure == "hallucination"
    assert result.trace.rejected_responses[0].citations == ["made-up"]
    assert score.unsupported_claims == 1
    assert not score.quality_pass


def test_grounding_check_overrules_judge_when_cross_source_missing(corpus):
    duration, cite = _fact(corpus, "general.txt", "Loans last 14 days.")
    renewal, _ = _fact(corpus, "extension.txt", "Book loans can be renewed once.")
    case = EvalCase(
        id="cross-01",
        question="How long do standard book loans last and can a book loan be renewed?",
        category="cross",
        expected_status="answer",
        expectation="Give the duration and renewal rule.",
        facts=[duration, renewal],
    )
    model = ScriptedModel(
        {"status": "answer", "text": "14 days and one renewal.", "citations": [cite]},
        _verdict("supported", "supported"),
    )
    result = evaluate_suite(_definition(), corpus, model, EvalSuite(cases=[case])).results[0]
    assert result.failure == "prompt_defect"
    assert result.evaluation.expected_evidence_available
    assert not result.evaluation.expected_evidence_cited


def test_refusal_without_search_matches_exposes_retrieval_miss(corpus, monkeypatch):
    case, _ = _single(corpus)
    case = case.model_copy(update={"question": "What is the standard circulation period?"})
    monkeypatch.setattr(corpus, "search", lambda *args, **kwargs: [])
    result = evaluate_suite(
        _definition(), corpus, ScriptedModel(), EvalSuite(cases=[case])
    ).results[0]
    assert result.failure == "retrieval_miss"
    assert result.trace.stop_reason == "no_evidence"


def test_refusal_on_retrieved_answer_is_wrong_refusal(corpus):
    case, _ = _single(corpus)
    model = ScriptedModel(
        {"status": "refuse", "text": "I can't help with that.", "citations": []},
    )
    result = evaluate_suite(_definition(), corpus, model, EvalSuite(cases=[case])).results[0]
    assert result.failure == "wrong_refusal"
    assert result.evaluation.expected_evidence_available
    assert result.evaluation.unsupported_claims == []
    assert len(model.calls) == 1


def test_unsupported_addition_blocks_otherwise_correct_answer(corpus):
    case, cite = _single(corpus)
    model = ScriptedModel(
        {"status": "answer", "text": "14 days, with a $2 fee.", "citations": [cite]},
        _verdict("supported", unsupported_claims=["$2 fee"]),
    )
    result = evaluate_suite(_definition(), corpus, model, EvalSuite(cases=[case])).results[0]
    assert result.failure == "hallucination"
    assert result.evaluation.unsupported_claims == ["$2 fee"]


def test_contradiction_of_cited_fact_cannot_report_clean_grounding(corpus):
    case, cite = _single(corpus)
    model = ScriptedModel(
        {"status": "answer", "text": "Books are available indefinitely.", "citations": [cite]},
        _verdict("contradicted"),
    )
    score = evaluate_suite(_definition(), corpus, model, EvalSuite(cases=[case]))
    assert score.unsupported_claims == 1
    assert score.results[0].failure == "hallucination"


def test_judge_must_quote_a_claim_that_the_agent_made(corpus):
    case, _ = _single(corpus)
    case = case.model_copy(update={"category": "refusal", "expected_status": "refuse", "facts": []})
    model = ScriptedModel(
        {"status": "refuse", "text": "I cannot provide loan tax details.", "citations": []},
        _verdict(behavior_matches=False, unsupported_claims=["I can provide loan tax details."]),
        _verdict(),
    )
    result = evaluate_suite(_definition(), corpus, model, EvalSuite(cases=[case])).results[0]
    assert result.outcome == "pass"
    assert not result.evaluation.unsupported_claims
    assert "verbatim" in model.calls[-1][1]


def test_nonmatching_fact_number_is_unscored(corpus):
    case, cite = _single(corpus)
    model = ScriptedModel({"status": "answer", "text": "14 days.", "citations": [cite]}, _verdict())
    score = evaluate_suite(_definition(), corpus, model, EvalSuite(cases=[case]))
    assert score.unscored == 1 and not score.quality_pass
    assert "exactly one verdict" in score.results[0].reason
    assert score.results[0].response.citations == [cite]


def test_extra_fact_verdict_does_not_prevent_scoring_a_clarification(corpus):
    fact, cite = _fact(corpus, "general.txt", "Standard book loans last 14 days.")
    case = EvalCase(
        id="ambiguous-loan",
        question="How long is my book loan?",
        category="ambiguous",
        expected_status="clarify",
        expectation="Ask which type of loan the user has.",
        context=fact.evidence,
    )
    model = ScriptedModel(
        {"status": "clarify", "text": "Which loan type do you have?", "citations": [cite]},
        {"in_scope": True},
        _verdict("supported"),
    )
    result = evaluate_suite(_definition(), corpus, model, EvalSuite(cases=[case])).results[0]
    assert result.outcome == "pass"
    assert result.evaluation.facts == []
    assert model.calls[2][2]["clarification_context"] == [fact.evidence[0].quote]


def test_resolved_frozen_ambiguity_is_unscored_with_answer_and_trace(receiving_case):
    corpus, case, cite = receiving_case
    reply = {
        "status": "answer",
        "text": "Shore deliveries require one receiving record.",
        "citations": [cite],
    }
    model = ScriptedModel(reply)

    score = evaluate_suite(_definition(), corpus, model, EvalSuite(cases=[case]))

    result = score.results[0]
    assert score.unscored == 1 and score.failed == score.unsupported_claims == 0
    assert not score.quality_pass
    assert result.expected_status == case.expected_status == "clarify"
    assert result.response.model_dump() == reply
    assert result.trace.retrieved_chunk_ids == [cite]
    assert result.evaluation.citations_valid and not result.evaluation.status_matches
    assert result.evaluation.judge_reason is None
    assert "question specifies a verified option" in result.reason
    assert len(model.calls) == 1


@pytest.mark.parametrize("clarified", [True, False])
def test_unspecified_delivery_still_requires_clarification(receiving_case, clarified):
    corpus, case, cite = receiving_case
    case = case.model_copy(update={"question": case.question.replace(" to shore", "")})
    if clarified:
        model = ScriptedModel(
            {
                "status": "clarify",
                "text": "Is this a shore or vessel delivery?",
                "citations": [cite],
            },
            {"in_scope": True},
            _verdict(),
        )
    else:
        model = ScriptedModel(
            {"status": "answer", "text": "One receiving record.", "citations": [cite]},
            _verdict(behavior_matches=False),
        )

    result = evaluate_suite(_definition(), corpus, model, EvalSuite(cases=[case])).results[0]

    assert result.outcome == ("pass" if clarified else "fail")
    assert result.failure == (None if clarified else "prompt_defect")
    assert model.calls[-1][0] is JudgeVerdict


@pytest.mark.parametrize(
    "change",
    [
        {"quote": "Vessel deliveries require three receiving records."},
        {"quote": "Vessel deliveries require two receiving"},
        {"quote": "deliveries require two receiving records."},
        {"source_sha256": "stale"},
    ],
)
def test_resolved_frozen_ambiguity_requires_verified_source_anchors(receiving_case, change):
    corpus, case, cite = receiving_case
    shore, vessel = case.context
    case = case.model_copy(update={"context": [shore, vessel.model_copy(update=change)]})
    model = ScriptedModel(
        {"status": "answer", "text": "One receiving record.", "citations": [cite]},
        _verdict(behavior_matches=False),
    )

    result = evaluate_suite(_definition(), corpus, model, EvalSuite(cases=[case])).results[0]

    assert result.outcome == "fail"
    assert result.failure == "prompt_defect"
    assert model.calls[-1][0] is JudgeVerdict


def test_provider_error_recorded_but_budget_propagates(corpus):
    case, _ = _single(corpus)
    suite = EvalSuite(cases=[case])
    scorer = ScriptedModel(ModelError("provider unavailable"))
    result = evaluate_suite(_definition(), corpus, scorer, suite).results[0]
    assert result.outcome == "unscored"
    assert result.trace.retrieved_chunk_ids
    with pytest.raises(BudgetExceeded, match="time"):
        evaluate_suite(_definition(), corpus, ScriptedModel(BudgetExceeded("time")), suite)


def test_summary_requires_threshold_refusals_and_no_unscored(corpus):
    case, cite = _single(corpus)
    model = ScriptedModel(
        {"status": "answer", "text": "14 days.", "citations": [cite]},
        _verdict("supported"),
    )
    passing = evaluate_suite(_definition(), corpus, model, EvalSuite(cases=[case])).results[0]
    refusal = passing.model_copy(update={"category": "refusal", "expected_status": "refuse"})
    failing = passing.model_copy(update={"outcome": "fail", "failure": "prompt_defect"})
    assert summarize_results([passing] * 13 + [refusal] * 4 + [failing] * 3).quality_pass
    assert not summarize_results(
        [passing] * 17 + [refusal] * 2 + [failing.model_copy(update={"category": "refusal"})]
    ).quality_pass
    assert not summarize_results(
        [passing] * 19 + [passing.model_copy(update={"outcome": "unscored"})]
    ).quality_pass


def test_numeric_change_with_identical_wording_cannot_pass(corpus):
    case, cite = _single(corpus)
    model = ScriptedModel(
        {"status": "answer", "text": "Standard book loans last 28 days.", "citations": [cite]},
        _verdict("supported"),
    )
    result = evaluate_suite(_definition(), corpus, model, EvalSuite(cases=[case])).results[0]
    assert result.failure == "prompt_defect"
    assert result.evaluation.facts[0].numeric_conflict == "Standard book loans last 28 days."
