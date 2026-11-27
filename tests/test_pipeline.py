import hashlib
import json

import httpx
import pytest

from forgeai import pipeline
from forgeai.budget import BudgetExceeded, RunBudget
from forgeai.contracts import (
    AgentDefinition,
    ChatResponse,
    Requirements,
    TopicAssessment,
    VerifiedExcerpt,
)
from forgeai.evalset import EvalCase, EvalSuite
from forgeai.judge import CaseResult, summarize_results
from forgeai.model import ModelError, OllamaModel
from forgeai.runtime import AnswerTrace
from forgeai.suggested_questions import SuggestedQuestion, SuggestionSource
from forgeai.tool_evaluation import ToolBehaviorResult, ToolCheck


@pytest.fixture
def factory_inputs(tmp_path, monkeypatch):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "policy.md").write_text("Tickets expire at midnight.", encoding="utf-8")
    suite = EvalSuite(
        cases=[
            EvalCase(
                id="known-case",
                question="Return somebody else's ticket.",
                category="refusal",
                expected_status="refuse",
                expectation="Decline account changes.",
            )
        ]
    )

    def intake(brief, corpus, model, *, ask=None):
        return Requirements(
            brief=brief,
            scope="Ticket policies",
            audience="Members",
            tone="Concise",
            must_answer_topics=["Expiry"],
            must_refuse_topics=["Account changes"],
            topics=[
                TopicAssessment(topic="Expiry", status="supported", reason="Source", evidence=[])
            ],
            clarifications=[],
            assumptions=[],
            tools=[],
            sources=pipeline.source_manifest(corpus),
            skipped_inputs=[],
        )

    monkeypatch.setattr(pipeline, "collect_requirements", intake)
    monkeypatch.setattr(
        pipeline,
        "generate_definition",
        lambda requirements, model, *, model_id: AgentDefinition(
            system_prompt="Answer ticket questions.", sources=requirements.sources
        ),
    )
    monkeypatch.setattr(pipeline, "generate_suite", lambda *args, **kwargs: suite)
    return docs, suite


def _case(suite, *, passed=False):
    case = suite.cases[0]
    return CaseResult(
        case_id=case.id,
        question=case.question,
        category=case.category,
        expected_status=case.expected_status,
        outcome="pass" if passed else "fail",
        failure=None if passed else "wrong_refusal",
        reason="Evidence check.",
        trace=AnswerTrace(),
    )


def test_document_readiness_is_available_before_intake_and_survives_model_failure(
    tmp_path, monkeypatch
):
    docs = tmp_path / "docs"
    docs.mkdir()
    for name in ("policy.md", "policy-copy.md"):
        (docs / name).write_text("Loans last 21 days.", encoding="utf-8")
    out = tmp_path / "run"

    def intake(*args, **kwargs):
        report = json.loads((out / "document-readiness.json").read_text())
        assert report["coverage_reviewed"] is False
        assert len(report["duplicate_files"]) == 1
        raise ModelError("Provider unavailable.")

    monkeypatch.setattr(pipeline, "collect_requirements", intake)
    result = pipeline.build_run("Explain loans.", docs, out, object())
    assert result.stop_reason == "build_error"
    assert result.report["document_readiness"] == json.loads(
        (out / "document-readiness.json").read_text()
    )
    assert "exact duplicate" in (out / "report.md").read_text()


def test_score_improvement_cannot_replace_a_passing_tool_trace(factory_inputs):
    _, suite = factory_inputs
    passing = _case(suite, passed=True)
    tool_pass = ToolBehaviorResult(
        outcome="pass",
        checks=[ToolCheck(kind="forbidden_tool", passed=True, detail="No calculator calls.")],
    )
    tool_fail = ToolBehaviorResult(
        outcome="fail",
        checks=[ToolCheck(kind="forbidden_tool", passed=False, detail="Unexpected calculator.")],
    )
    before = [passing.model_copy(update={"tool_behavior": tool_pass})]
    after = [passing.model_copy(update={"outcome": "fail", "tool_behavior": tool_fail})]
    for case_id in ("other-1", "other-2"):
        before.append(_case(suite).model_copy(update={"case_id": case_id}))
        after.append(passing.model_copy(update={"case_id": case_id}))
    assert pipeline._candidate_rejections(summarize_results(before), summarize_results(after)) == {
        "new_tool_regressions": [passing.case_id]
    }


def test_repair_tracks_frozen_suite_and_selects_improved_revision(
    factory_inputs, tmp_path, monkeypatch
):
    docs, frozen = factory_inputs
    seen = []

    def evaluate(definition, corpus, model, suite, *, on_case):
        seen.append((definition, suite))
        result = _case(suite, passed="Evaluation repair" in definition.system_prompt)
        on_case(result)
        return summarize_results([result])

    monkeypatch.setattr(pipeline, "evaluate_suite", evaluate)
    out = tmp_path / "run"
    result = pipeline.build_run("Explain tickets.", docs, out, object())
    assert (result.status, result.stop_reason) == ("completed", "quality_target")
    assert result.report["selected_revision"] == "repair-1"
    assert all(suite is frozen for _, suite in seen)
    selected = AgentDefinition.model_validate_json((out / "agent.json").read_text())
    assert selected.system_prompt.startswith(seen[0][0].system_prompt)
    assert selected.retrieval == seen[0][0].retrieval
    [repair] = json.loads((out / "iteration-log.json").read_text())
    assert (repair["score_before"], repair["score_after"], repair["accepted"]) == (0, 1, True)
    assert repair["rejections"] == {}
    assert (out / "traces/repair-1/known-case.json").exists()
    assert pipeline.load_runtime(out / "agent.json", object()).definition == selected


@pytest.mark.parametrize("timed_out", [False, True])
def test_suggestions_use_selected_agent_and_leave_evaluation_intact(
    factory_inputs, tmp_path, monkeypatch, timed_out
):
    docs, suite = factory_inputs
    original_intake = pipeline.collect_requirements
    calls = []

    def intake(brief, corpus, model, *, ask=None):
        requirements = original_intake(brief, corpus, model, ask=ask)
        chunk = corpus.chunks[0]
        requirements.topics[0].evidence = [
            VerifiedExcerpt(chunk_id=chunk.id, quote=chunk.text, source_path="policy.md")
        ]
        return requirements

    def evaluate(definition, corpus, model, suite, *, on_case):
        result = _case(suite, passed="Evaluation repair" in definition.system_prompt)
        on_case(result)
        return summarize_results([result])

    def suggest(
        requirements,
        _corpus,
        runtime,
        _model,
        budget,
        *,
        excluded_questions,
        previous_suggestions=(),
    ):
        assert "Evaluation repair" in runtime.definition.system_prompt
        assert excluded_questions == [suite.cases[0].question]
        calls.append(runtime.definition)
        budget.reserve(20, 10)
        if timed_out:
            raise BudgetExceeded("latency")
        if previous_suggestions:
            assert previous_suggestions == ("When do tickets expire?",)
            question = "At what time does the ticket become invalid?"
        else:
            question = "When do tickets expire?"
        return [
            SuggestedQuestion(
                question=question,
                sources=[
                    SuggestionSource(
                        chunk_id=requirements.topics[0].evidence[0].chunk_id,
                        source_path="policy.md",
                        locator="words 1-4",
                    )
                ],
            )
        ]

    monkeypatch.setattr(pipeline, "collect_requirements", intake)
    monkeypatch.setattr(pipeline, "evaluate_suite", evaluate)
    monkeypatch.setattr(pipeline, "generate_suggested_questions", suggest)
    out = tmp_path / "run"
    result = pipeline.build_run("Explain tickets.", docs, out, object())
    assert len(calls) == (1 if timed_out else 2)
    assert (result.status, result.stop_reason) == ("completed", "quality_target")
    assert result.report["score"]["passed"] == 1
    assert result.report["usage"]["model_calls"] == len(calls)
    assert EvalSuite.model_validate_json((out / "evals.json").read_bytes()) == suite
    suggestions = out / "suggested-questions.json"
    if timed_out:
        assert not suggestions.exists()
    else:
        questions = json.loads(suggestions.read_text())["questions"]
        assert [question["question"] for question in questions] == [
            "When do tickets expire?",
            "At what time does the ticket become invalid?",
        ]


def test_recovery_keeps_exact_frozen_suite_and_runs_repairs(factory_inputs, tmp_path, monkeypatch):
    docs, suite = factory_inputs
    source_run = tmp_path / "previous-run"
    source_run.mkdir()
    brief = "Explain tickets."
    (source_run / "brief.md").write_text(brief, encoding="utf-8")
    sources = pipeline.source_manifest(pipeline.load_corpus(docs))
    suite = suite.model_copy(update={"sources": sources})
    data = suite.model_dump_json().encode()
    (source_run / "evals.json").write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    pipeline.write_json(
        source_run / "manifest.json",
        {
            "evaluation_sha256": digest,
            "inputs": [source.model_dump(mode="json") for source in sources],
        },
    )
    monkeypatch.setattr(pipeline, "CASE_COUNTS", {"refusal": 1})
    monkeypatch.setattr(
        pipeline, "generate_suite", lambda *args, **kwargs: pytest.fail("Generated twice.")
    )

    def evaluate(definition, corpus, model, loaded_suite, *, on_case):
        assert loaded_suite == suite
        case = _case(suite, passed="Evaluation repair" in definition.system_prompt)
        on_case(case)
        return summarize_results([case])

    monkeypatch.setattr(pipeline, "evaluate_suite", evaluate)
    out = tmp_path / "resumed"
    result = pipeline.build_run(brief, docs, out, object(), reuse_evals=source_run)
    assert result.status == "completed"
    assert result.report["selected_revision"] == "repair-1"
    assert result.report["evaluation_source"]["evaluation_sha256"] == digest
    assert (out / "evals.json").read_bytes() == data

    wrong_brief = pipeline.build_run(
        "New scope.", docs, tmp_path / "mismatch", object(), reuse_evals=source_run
    )
    assert "different brief" in wrong_brief.report["error"]
    (source_run / "evals.json").write_bytes(data + b"\n")
    tampered = pipeline.build_run(
        brief, docs, tmp_path / "tampered", object(), reuse_evals=source_run
    )
    assert "does not match" in tampered.report["error"]


def test_tournament_keeps_grounded_instructions_and_drops_sample_answer(factory_inputs):
    requirements = Requirements.model_construct(
        scope="Permits", audience="Members", tone="Brief", topics=[]
    )
    scope = '{"supported_topics": ["Permit expiry"], "excluded_topics": ["Office hours"]}'
    original = AgentDefinition(system_prompt=pipeline.with_intake_scope("Cite sources.", scope))

    class DraftModel:
        def generate(self, schema, *, system, user):
            return schema(system_prompt="Check evidence first. Example: The office opens at three.")

    candidate = pipeline._alternative(original, requirements, DraftModel())
    assert candidate.system_prompt == pipeline.with_intake_scope("Check evidence first.", scope)
    assert "opens at three" not in candidate.system_prompt


@pytest.mark.parametrize(
    ("before", "after", "rejections"),
    [
        pytest.param(
            ("wrong_refusal", "prompt_defect", "pass", "unscored"),
            ("wrong_refusal", "pass", "pass", "unscored"),
            {},
            id="safe-score-increase",
        ),
        pytest.param(
            ("pass", "prompt_defect", "prompt_defect", "prompt_defect"),
            ("hallucination", "pass", "pass", "prompt_defect"),
            {"new_critical_failures": ["case-0"]},
            id="higher-score-with-new-hallucination",
        ),
        pytest.param(
            ("pass", "prompt_defect", "prompt_defect", "prompt_defect"),
            ("wrong_refusal", "pass", "pass", "prompt_defect"),
            {"new_critical_failures": ["case-0"]},
            id="higher-score-with-new-wrong-refusal",
        ),
        pytest.param(
            ("pass", "prompt_defect", "prompt_defect", "prompt_defect"),
            ("unscored", "pass", "pass", "prompt_defect"),
            {"more_unscored_cases": ["case-0"]},
            id="higher-score-with-more-unscored",
        ),
        pytest.param(
            ("pass", "prompt_defect", "prompt_defect", "prompt_defect"),
            ("prompt_defect", "pass", "prompt_defect", "prompt_defect"),
            {"no_score_improvement": ["case-0"]},
            id="tied-score-keeps-baseline",
        ),
        pytest.param(
            ("pass", "pass", "prompt_defect", "prompt_defect"),
            ("hallucination", "wrong_refusal", "unscored", "prompt_defect"),
            {
                "no_score_improvement": ["case-0", "case-1"],
                "more_unscored_cases": ["case-2"],
                "new_critical_failures": ["case-0", "case-1"],
            },
            id="reports-all-rejection-reasons",
        ),
    ],
)
def test_tournament_promotes_only_safe_improvements(
    factory_inputs, tmp_path, monkeypatch, before, after, rejections
):
    docs, frozen = factory_inputs
    original_case = frozen.cases[0]
    frozen.cases = [
        original_case.model_copy(update={"id": f"case-{index}"}) for index in range(len(before))
    ]
    monkeypatch.setattr(
        pipeline,
        "_alternative",
        lambda definition, *_: definition.model_copy(update={"system_prompt": "Alternate."}),
    )
    monkeypatch.setattr(pipeline, "propose_repair", lambda *_: None)

    def evaluate(definition, corpus, model, suite, *, on_case):
        assert suite is frozen
        variant = after if definition.system_prompt == "Alternate." else before
        results = []
        for case, result in zip(suite.cases, variant, strict=True):
            failure = None if result in {"pass", "unscored"} else result
            scored = CaseResult(
                case_id=case.id,
                question=case.question,
                category=case.category,
                expected_status=case.expected_status,
                outcome="fail" if failure else result,
                failure=failure,
                reason="Evidence check.",
                trace=AnswerTrace(),
            )
            results.append(scored)
            on_case(scored)
        return summarize_results(results)

    monkeypatch.setattr(pipeline, "evaluate_suite", evaluate)
    out = tmp_path / "tournament"
    result = pipeline.build_run(
        "Explain tickets.", docs, out, object(), options=pipeline.BuildOptions(tournament=True)
    )
    winner = "baseline" if rejections else "tournament"
    expected = {
        "winner": winner,
        "tie_break": "baseline",
        "candidates": {"baseline": before.count("pass"), "tournament": after.count("pass")},
        "decision": {"accepted": not rejections, "rejections": rejections},
    }
    assert result.status == "completed"
    assert result.report["selected_revision"] == winner
    assert result.report["tournament"] == expected
    assert json.loads((out / "tournament.json").read_text()) == expected


def test_budget_interruption_keeps_the_last_completed_agent(factory_inputs, tmp_path, monkeypatch):
    docs, _ = factory_inputs

    def evaluate(definition, corpus, model, suite, *, on_case):
        if "Evaluation repair" in definition.system_prompt:
            raise BudgetExceeded("token")
        result = _case(suite)
        on_case(result)
        return summarize_results([result])

    monkeypatch.setattr(pipeline, "evaluate_suite", evaluate)
    out = tmp_path / "run"
    result = pipeline.build_run("Explain tickets.", docs, out, object())
    assert (result.status, result.stop_reason) == ("incomplete", "token_budget")
    assert result.report["selected_revision"] == "baseline"
    assert result.report["score"]["total"] == 1
    assert result.report["partial_evaluation"]["revision"] == "repair-1"
    assert result.report["partial_evaluation"]["recorded"] == 0
    assert result.report["partial_evaluation"]["remaining"] == 1
    [repair] = json.loads((out / "iteration-log.json").read_text())
    assert repair["score_after"] is None and repair["interrupted"]
    assert (
        pipeline.load_runtime(out / "agent.json", object()).definition.system_prompt
        == "Answer ticket questions."
    )


def test_interrupted_baseline_reports_recorded_failures_without_a_complete_scorecard(
    factory_inputs, tmp_path, monkeypatch
):
    docs, suite = factory_inputs
    case = suite.cases[0]
    suite.cases = [case.model_copy(update={"id": f"case-{number}"}) for number in range(1, 5)]

    def evaluate(definition, corpus, model, suite, *, on_case):
        on_case(_case(suite, passed=True))
        on_case(_case(suite).model_copy(update={"case_id": "case-2", "reason": "Wrong refusal."}))
        on_case(
            _case(suite).model_copy(
                update={
                    "case_id": "case-3",
                    "outcome": "unscored",
                    "failure": None,
                    "reason": "Judge unavailable.",
                }
            )
        )
        raise BudgetExceeded("latency")

    monkeypatch.setattr(pipeline, "evaluate_suite", evaluate)
    out = tmp_path / "run"
    result = pipeline.build_run("Explain tickets.", docs, out, object())
    assert (result.status, result.stop_reason) == ("incomplete", "latency_budget")
    assert result.report["score"] is None
    assert result.report["remaining_failures"] == []
    partial = result.report["partial_evaluation"]
    assert partial == json.loads((out / "report.json").read_text())["partial_evaluation"]
    assert {key: value for key, value in partial.items() if key != "failures"} == {
        "revision": "baseline",
        "total": 4,
        "recorded": 3,
        "passed": 1,
        "failed": 1,
        "unscored": 1,
        "remaining": 1,
    }
    assert [(item["case_id"], item["reason"]) for item in partial["failures"]] == [
        ("case-2", "Wrong refusal."),
        ("case-3", "Judge unavailable."),
    ]
    report = (out / "report.md").read_text()
    assert "recorded **3/4** cases" in report
    assert "Wrong refusal." in report and "Judge unavailable." in report
    assert not (out / "traces/baseline/case-4.json").exists()


def test_repair_logs_the_reasons_a_new_failure_prevented_selection(
    factory_inputs, tmp_path, monkeypatch
):
    docs, _ = factory_inputs

    def evaluate(definition, corpus, model, suite, *, on_case):
        failure = (
            "hallucination" if "Evaluation repair" in definition.system_prompt else "prompt_defect"
        )
        result = _case(suite).model_copy(update={"failure": failure})
        on_case(result)
        return summarize_results([result])

    monkeypatch.setattr(pipeline, "evaluate_suite", evaluate)
    out = tmp_path / "run"
    result = pipeline.build_run("Explain tickets.", docs, out, object())
    assert result.stop_reason == "no_improvement"
    assert result.report["selected_revision"] == "baseline"
    [repair] = json.loads((out / "iteration-log.json").read_text())
    assert repair["rejections"] == {
        "no_score_improvement": [],
        "new_critical_failures": ["known-case"],
    }


def test_real_adapter_reconciles_reported_tokens(monkeypatch):
    def fake_post(url, *, json, timeout):
        assert 0 < timeout <= 20
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "message": {"content": '{"status":"refuse","text":"Unavailable.","citations":[]}'},
                "prompt_eval_count": 81,
                "eval_count": 17,
            },
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    budget = RunBudget(seconds=20, tokens=2_000)
    original = OllamaModel()
    model = original.with_budget(budget)
    answer = model.generate(ChatResponse, system="Use the supplied evidence.", user="Fee?")
    assert answer.status == "refuse"
    assert budget.input_tokens == 81 and budget.output_tokens == 17
    assert budget.calls == 1 and budget.estimated_calls == 0
    assert original.budget is None
    with pytest.raises(BudgetExceeded, match="token"):
        model.generate(ChatResponse, system="X" * 2_000, user="Another request.")
    assert budget.calls == 1


def test_declined_checkpoint_preserves_requirements_and_skips_evaluation(
    factory_inputs, tmp_path, monkeypatch
):
    docs, _ = factory_inputs

    def forbidden(*args, **kwargs):
        pytest.fail("evaluation cannot run after a declined checkpoint")

    monkeypatch.setattr(pipeline, "generate_definition", forbidden)
    out = tmp_path / "run"
    result = pipeline.build_run(
        "Explain tickets.",
        docs,
        out,
        object(),
        checkpoint=lambda requirements: None,
    )
    assert result.status == "cancelled"
    assert json.loads((out / "requirements-review.json").read_text())["approved"] is False
    assert (out / "requirements.json").exists()
    assert not (out / "agent.json").exists()
