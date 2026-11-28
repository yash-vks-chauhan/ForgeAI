"""Browser source updates keep the selected agent and the frozen audit replay intact."""

import io
import json
import shutil
import time
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from forgeai import api, comparisons
from forgeai.budget import RunBudget
from forgeai.contracts import (
    AgentDefinition,
    ChatResponse,
    Requirements,
    TopicAssessment,
    VerifiedExcerpt,
)
from forgeai.documents import SOURCE_POLICY_FILENAME, load_corpus
from forgeai.evalset import EvalCase, EvalSuite, ExpectedFact, FactEvidence
from forgeai.factory import source_manifest
from forgeai.judge import CaseResult, JudgeVerdict, summarize_results
from forgeai.model import ModelError
from forgeai.pipeline import RunResult, write_json
from forgeai.refusals import declared_requests
from forgeai.revision_checks import _source_case, review_revision
from forgeai.runtime import AnswerEvidence, AnswerTrace

AUTH = {"Authorization": "Bearer reviewer"}
BORROWING = "Members can borrow three books."
HOURS = "The Central branch opens Monday through Friday from 9:00 AM to 6:00 PM."
NEW_HOURS = "The Central branch opens Monday through Friday from 10:00 AM to 6:00 PM."
HOURS_TOPIC = "branch opening hours"
HOURS_FILE = "branch-hours.md"
BORROWING_FILE = "borrowing.md"
HOURS_QUESTION, GAP_EXPECTATION = declared_requests([], [HOURS_TOPIC])[0]


class FixtureJudge:
    def __init__(self, *, accept_facts=False):
        self.accept_facts = accept_facts

    def generate(self, schema, *, system, user):
        if schema is not JudgeVerdict:
            raise ModelError("Suggested questions are outside the fixture.")
        payload = json.loads(user)
        answer = payload["response"]["text"]
        facts = [
            {
                "number": item["number"],
                "status": "supported" if self.accept_facts or item["text"] in answer else "missing",
            }
            for item in payload["expected_facts"]
        ]
        return JudgeVerdict(
            behavior_matches=True,
            facts=facts,
            unsupported_claims=[],
            reason="Checked the recorded reply against its source.",
        )


def _evidence(corpus, name):
    document = next(item for item in corpus.documents if item.path == name)
    chunk = next(item for item in corpus.chunks if item.document_id == document.id)
    return AnswerEvidence(
        chunk_id=chunk.id,
        document_id=chunk.document_id,
        source_path=name,
        locator=chunk.locator,
        text=chunk.text,
    ), document


def _topic(corpus, topic, filename):
    if filename not in {item.path for item in corpus.documents}:
        return TopicAssessment(
            topic=topic, status="unsupported", reason="No source covers this topic.", evidence=[]
        )
    source, _ = _evidence(corpus, filename)
    return TopicAssessment(
        topic=topic,
        status="supported",
        reason="The source states this rule.",
        evidence=[
            VerifiedExcerpt(
                chunk_id=source.chunk_id,
                quote=source.text,
                source_path=filename,
                locator=source.locator,
            )
        ],
    )


def _requirements(brief, corpus):
    return Requirements(
        brief=brief,
        scope="Library policy",
        audience="Staff",
        tone="Direct",
        must_answer_topics=["borrowing limits", HOURS_TOPIC],
        must_refuse_topics=["private records"],
        topics=[
            _topic(corpus, "borrowing limits", BORROWING_FILE),
            _topic(corpus, HOURS_TOPIC, HOURS_FILE),
        ],
        clarifications=[],
        assumptions=[],
        sources=source_manifest(corpus),
        skipped_inputs=[],
    )


def _initial_suite(corpus):
    evidence, document = _evidence(corpus, BORROWING_FILE)
    return EvalSuite(
        cases=[
            EvalCase(
                id="borrowing",
                category="single",
                question="How many books can I borrow?",
                expected_status="answer",
                expectation="State the borrowing limit.",
                facts=[
                    ExpectedFact(
                        text=evidence.text,
                        evidence=[
                            FactEvidence(
                                chunk_id=evidence.chunk_id,
                                locator=evidence.locator,
                                quote=evidence.text,
                                source_id=document.id,
                                source_path=document.path,
                                source_sha256=document.sha256,
                            )
                        ],
                    )
                ],
            ),
            EvalCase(
                id="missing-hours",
                category="refusal",
                question=HOURS_QUESTION,
                expected_status="refuse",
                expectation=GAP_EXPECTATION,
            ),
        ],
        sources=source_manifest(corpus),
    )


def _records(suite, corpus, *, regress=False):
    results = []
    for case in suite.cases:
        filename = BORROWING_FILE if case.id == "borrowing" else HOURS_FILE
        if _topic(corpus, case.question, filename).status == "unsupported":
            response = ChatResponse(
                status="refuse",
                text="The supplied sources do not specify branch hours.",
                citations=[],
            )
            trace = AnswerTrace(stop_reason="out_of_scope")
        else:
            evidence, _ = _evidence(corpus, filename)
            response = ChatResponse(
                status="answer", text=evidence.text, citations=[evidence.chunk_id]
            )
            trace = AnswerTrace(evidence=[evidence])
        same_answer = all(fact.text in response.text for fact in case.facts)
        passed = (
            response.status == case.expected_status
            and same_answer
            and (case.id != "borrowing" or not regress)
        )
        results.append(
            CaseResult(
                case_id=case.id,
                question=case.question,
                category=case.category,
                expected_status=case.expected_status,
                outcome="pass" if passed else "fail",
                failure=None if passed else "prompt_defect",
                reason="Synthetic frozen trial verdict.",
                response=response,
                trace=trace,
            )
        )
    return summarize_results(results)


def _write_run(brief, docs, out, frozen_suite=None, *, regress=False):
    out.mkdir()
    shutil.copytree(docs, out / "sources")
    corpus = load_corpus(docs)
    requirements = _requirements(brief, corpus)
    suite = frozen_suite or _initial_suite(corpus)
    card = _records(suite, corpus, regress=regress)
    definition = AgentDefinition(
        system_prompt="Answer from the library policy.", sources=requirements.sources
    )
    report = {"selected_revision": "baseline"}
    (out / "brief.md").write_text(brief, encoding="utf-8")
    write_json(out / "agent.json", definition)
    write_json(out / "requirements.json", requirements)
    write_json(out / "evals.json", suite)
    write_json(out / "manifest.json", {})
    write_json(out / "report.json", report)
    write_json(
        out / "scorecards.json",
        [{"revision": "baseline", "scorecard": card.model_dump(mode="json")}],
    )
    return RunResult(out, "completed", "quality_target", report)


def _wait(client, path):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        job = client.get(path, headers=AUTH).json()
        if job["status"] != "running":
            return job
        time.sleep(0.01)
    pytest.fail("The revision job did not finish.")


def _create(client):
    response = client.post(
        "/api/jobs",
        data={"brief": "Answer about book borrowing and branch opening hours."},
        files={"files": (BORROWING_FILE, BORROWING)},
        headers=AUTH,
    )
    assert response.status_code == 202
    path = "/api/jobs/" + response.json()["id"]
    assert _wait(client, path)["can_revise"] is True
    return path


def _revise(client, path, name, source):
    response = client.post(path + "/revisions", files={"files": (name, source)}, headers=AUTH)
    assert response.status_code == 202, response.text
    path = "/api/jobs/" + response.json()["id"]
    return path, _wait(client, path)


@pytest.fixture
def revision_app(monkeypatch):
    monkeypatch.setenv("FORGEAI_PROVIDER", "ollama")
    monkeypatch.setenv("FORGEAI_REVIEWER_TOKEN", "reviewer")
    monkeypatch.setattr(api, "OllamaModel", FixtureJudge)
    monkeypatch.setattr(
        api, "build_run", lambda brief, docs, out, _model, **_: _write_run(brief, docs, out)
    )
    return api.create_app()


@pytest.mark.parametrize("regresses", [False, True])
def test_revision_reuses_sources_and_replays_existing_policy_cases(
    monkeypatch, revision_app, regresses
):
    def updated(brief, docs, out, _model, *, frozen_suite, revision_requirements, **_):
        assert revision_requirements.must_refuse_topics == ["private records"]
        assert (docs / BORROWING_FILE).read_text(encoding="utf-8") == BORROWING
        return _write_run(brief, docs, out, frozen_suite, regress=regresses)

    monkeypatch.setattr(comparisons, "build_run", updated)
    with TestClient(revision_app) as client:
        original = _create(client)
        original_zip = client.get(original + "/download", headers=AUTH).content
        next_path, candidate = _revise(client, original, HOURS_FILE, HOURS)
        revision = candidate["revision"]
        assert candidate["status"] == "completed"
        assert revision["approval_eligible"] is not regresses
        assert candidate["can_revise"] is not regresses
        assert revision["newly_supported_topics"] == [HOURS_TOPIC]
        assert revision["regressions"] == (["borrowing"] if regresses else [])
        assert revision["expected_scope_changes"]["missing-hours"]["verified"] is True
        assert revision["new_evidence_checks"][0]["response"]["text"] == HOURS
        assert revision["new_evidence_checks"][0]["sources"] == [HOURS_FILE]
        assert revision["paired"][1]["after"] == "fail"
        assert revision["paired"][1]["question"] == HOURS_QUESTION
        assert client.get(original + "/download", headers=AUTH).content == original_zip
        with (
            ZipFile(io.BytesIO(original_zip)) as before,
            ZipFile(io.BytesIO(client.get(next_path + "/download", headers=AUTH).content)) as after,
        ):
            assert HOURS_FILE not in before.namelist()
            assert before.read("evals.json") == after.read("evals.json")
            assert after.read("sources/" + HOURS_FILE).decode() == HOURS
            assert json.loads(after.read("regression.json")) == revision
            assert ("revision-evals.json" in after.namelist()) is not regresses
        if not regresses:
            _, following = _revise(client, next_path, HOURS_FILE.upper(), NEW_HOURS)
            assert following["revision"]["approval_eligible"] is True
            assert following["revision"]["newly_supported_topics"] == []
            assert list(following["revision"]["source_changes"]) == [HOURS_FILE]
            assert following["revision"]["new_evidence_checks"][0]["response"]["text"] == NEW_HOURS


def test_revision_rejects_unauthorized_or_over_limit_updates_and_releases_busy_state(
    monkeypatch, revision_app
):
    with TestClient(revision_app) as client:
        original = _create(client)
        path = original + "/revisions"
        upload = {"files": (HOURS_FILE, HOURS)}
        assert client.post(path, files=upload).status_code == 401
        assert client.post(path, headers=AUTH, content=b"text").status_code == 415
        assert (
            client.post(path, headers=AUTH, files={"files": ("../hours.md", HOURS)}).status_code
            == 422
        )
        assert (
            client.post(
                path, headers=AUTH, files={"files": (BORROWING_FILE, BORROWING)}
            ).status_code
            == 409
        )
        monkeypatch.setattr(api, "MAX_FILES", 1)
        assert client.post(path, headers=AUTH, files=upload).status_code == 413
        monkeypatch.setattr(api, "MAX_FILES", 12)
        assert client.get(original, headers=AUTH).json()["can_revise"] is True
        assert client.get(original + "/download", headers=AUTH).status_code == 200


@pytest.mark.parametrize(
    ("reply", "judge_accepts", "missing_times"),
    [
        (NEW_HOURS, False, None),
        ("Here are the opening hours from the branch schedule:", True, "09:00, 18:00"),
        ("Central branch opens at 09:00 on weekdays.", True, "18:00"),
        ("Central branch is open from 09:00 to 6 PM on weekdays.", True, ""),
        ("Central branch is open from 9 AM to 18:00 on weekdays.", True, ""),
        ("Central branch opens at 09 : 00 and closes at 6: 00 PM on weekdays.", True, ""),
    ],
)
def test_promoting_a_gap_scores_the_actual_recorded_reply(
    tmp_path, reply, judge_accepts, missing_times
):
    (tmp_path / BORROWING_FILE).write_text(BORROWING)
    corpus = load_corpus(tmp_path)
    previous = _requirements("Library brief", corpus)
    suite = _initial_suite(corpus)
    old_score = _records(suite, corpus)
    (tmp_path / HOURS_FILE).write_text(HOURS)
    new_corpus = load_corpus(tmp_path)
    new_requirements = _requirements("Library brief", new_corpus)
    replay = _records(suite, new_corpus)
    replay.results[-1].response = replay.results[-1].response.model_copy(update={"text": reply})
    checks = []
    result = review_revision(
        previous,
        new_requirements,
        suite,
        old_score,
        replay,
        SimpleNamespace(corpus=new_corpus),
        FixtureJudge(accept_facts=judge_accepts),
        RunBudget(),
        {
            "source_changes": {HOURS_FILE: {}},
            "stale_expected_evidence": {},
            "regressions": ["missing-hours"],
        },
        on_case=checks.append,
    )
    passed = missing_times == ""
    assert result.fields["approval_eligible"] is passed
    assert result.fields["new_evidence_checks"][0]["outcome"] == ("pass" if passed else "fail")
    assert result.fields["new_evidence_checks"][0]["response"]["text"] == reply
    assert result.fields["regressions"] == ([] if passed else ["missing-hours"])
    if missing_times:
        assert missing_times in result.fields["new_evidence_checks"][0]["reason"]
        assert checks[0].evaluation.facts[0].semantic_status == "supported"


def test_schedule_revision_facts_match_the_named_facility(tmp_path):
    riverside = "Riverside branch opens Monday through Friday from noon to 19:00."
    (tmp_path / HOURS_FILE).write_text(f"{HOURS}\n\n{riverside}")
    corpus = load_corpus(tmp_path)
    topic = _topic(corpus, HOURS_TOPIC, HOURS_FILE)
    evidence = topic.evidence[0]
    topic.evidence = [evidence.model_copy(update={"quote": line}) for line in [HOURS, riverside]]
    runtime = SimpleNamespace(corpus=corpus)

    broad_case = _source_case(topic, HOURS_QUESTION, runtime, {HOURS_FILE})
    named_case = _source_case(
        topic, "What are the Central branch opening hours?", runtime, {HOURS_FILE}
    )

    assert [fact.text for fact in broad_case.facts] == [HOURS, riverside]
    assert [fact.text for fact in named_case.facts] == [HOURS]


def test_retained_schedule_check_records_the_correction_separately(tmp_path):
    (tmp_path / BORROWING_FILE).write_text(BORROWING)
    (tmp_path / HOURS_FILE).write_text(HOURS)
    corpus = load_corpus(tmp_path)
    requirements = _requirements("Library brief", corpus)
    runtime = SimpleNamespace(corpus=corpus)
    suite = _initial_suite(corpus)
    suite.cases[-1] = _source_case(requirements.topics[-1], HOURS_QUESTION, runtime, {HOURS_FILE})
    old_score = _records(suite, corpus)
    replay = old_score.model_copy(deep=True)
    preamble = "Here are the opening hours from the branch schedule:"
    replay.results[-1].response = replay.results[-1].response.model_copy(update={"text": preamble})
    traces = []

    result = review_revision(
        requirements,
        requirements,
        suite,
        old_score,
        replay,
        runtime,
        FixtureJudge(),
        RunBudget(),
        {
            "source_changes": {"another-file.md": {}},
            "stale_expected_evidence": {},
            "regressions": [],
        },
        on_case=traces.append,
    )

    assert result.fields["approval_eligible"] is False
    assert result.fields["regressions"] == [suite.cases[-1].id]
    assert replay.results[-1].outcome == "pass"
    [failure] = result.fields["schedule_verification_failures"]
    assert failure["case_id"] == suite.cases[-1].id
    assert failure["raw_outcome"] == "pass"
    assert failure["response"]["text"] == preamble
    assert "09:00, 18:00" in failure["reason"]
    assert [trace.outcome for trace in traces] == ["fail"]


def test_ship_spares_manifest_revision_rechecks_actual_quotes(monkeypatch):
    fixtures = Path(__file__).resolve().parents[1] / "artifacts" / "ship-spares"
    original = fixtures / "original"
    replacement = fixtures / "approved-revision"
    source_file = replacement / "sources" / SOURCE_POLICY_FILENAME

    def initial(_brief, _docs, out, _model, **_):
        shutil.copytree(original, out)
        saved = json.loads((out / "report.json").read_bytes())
        return RunResult(out, saved["status"], saved["stop_reason"], saved)

    def replay(_brief, docs, out, _model, *, frozen_suite, **_):
        assert (docs / SOURCE_POLICY_FILENAME).read_bytes() == source_file.read_bytes()
        assert EvalSuite.model_validate_json((original / "evals.json").read_bytes()) == frozen_suite
        shutil.copytree(replacement, out)
        saved = json.loads((out / "report.json").read_bytes())
        return RunResult(out, saved["status"], saved["stop_reason"], saved)

    monkeypatch.setenv("FORGEAI_PROVIDER", "ollama")
    monkeypatch.setenv("FORGEAI_REVIEWER_TOKEN", "reviewer")
    monkeypatch.setattr(api, "OllamaModel", FixtureJudge)
    monkeypatch.setattr(api, "build_run", initial)
    monkeypatch.setattr(comparisons, "build_run", replay)
    with TestClient(api.create_app()) as client:
        path = _create(client)
        _, candidate = _revise(client, path, SOURCE_POLICY_FILENAME, source_file.read_bytes())
        revision = candidate["revision"]
        assert list(revision["source_changes"]) == [SOURCE_POLICY_FILENAME]
        assert all(revision["source_changes"][SOURCE_POLICY_FILENAME].values())
        quote = next(
            item for item in revision["source_case_impacts"].values() if item["unit_price_changed"]
        )
        assert "Quote subtotal: USD 360" in quote["before_response"]["text"]
        assert "Quote subtotal: USD 405" in quote["after_response"]["text"]
        assert any(
            item["outcome"] == "pass" and "USD 405" in item["response"]["text"]
            for item in revision["new_evidence_checks"]
        )
        assert revision["unverified_source_cases"] == []
        assert revision["regressions"] == []
        assert revision["approval_eligible"] is False
        assert (
            "The current checks did not meet the quality target." in revision["approval_blockers"]
        )
