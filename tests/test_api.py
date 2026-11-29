import io
import time
import zipfile
from pathlib import Path
from shutil import copytree
from threading import Event
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from forgeai import api
from forgeai.catalogue_clarification import CatalogueFollowUp
from forgeai.contracts import AgentDefinition, ChatResponse, Requirements
from forgeai.pipeline import write_json
from forgeai.runtime import AnswerEvidence, AnswerTrace
from forgeai.suggested_questions import SuggestedQuestion, SuggestionSource
from forgeai.tools import ToolResult


def submit(
    client, *, name="policy.md", contents=b"Eligible members borrow three books.", headers=None
):
    return client.post(
        "/api/jobs",
        data={"brief": "Build a library assistant.", "tournament": "true"},
        files={"files": (name, contents, "text/markdown")},
        headers=headers,
    )


def wait_for_job(client, job_id, headers=None):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        response = client.get(f"/api/jobs/{job_id}", headers=headers)
        assert response.status_code == 200
        if response.json()["status"] != "running":
            return response.json()
        time.sleep(0.01)
    raise AssertionError("The test job did not finish.")


def test_browser_build_progress_archive_and_chat(monkeypatch):
    started = Event()
    continue_build = Event()

    def fake_build(brief, docs, out, model, *, options, progress):
        assert brief == "Build a library assistant."
        assert options.tournament is True
        assert options.budget_seconds == 2400
        assert type(model) is api.OllamaModel
        assert docs.parent == out.parent
        out.mkdir()
        api_schema = {"schema_version": 1, "coverage_reviewed": False}
        write_json(out / "document-readiness.json", api_schema)
        progress("Generating tests.")
        started.set()
        assert continue_build.wait(3)
        sources = out / "sources"
        sources.mkdir(parents=True)
        (sources / "policy.md").write_bytes((docs / "policy.md").read_bytes())
        for name, value in {
            "agent.json": {},
            "document-readiness.json": {"schema_version": 1, "coverage_reviewed": True},
            "evals.json": {"cases": ["case-1"]},
            "iteration-log.json": [],
            "requirements.json": {"scope": "books"},
            "report.json": {"status": "passed"},
            "scorecards.json": [{"passed": 1}],
            "suggested-questions.json": {
                "schema_version": 1,
                "questions": [{"question": "How many books can a member borrow?", "sources": []}],
            },
        }.items():
            write_json(out / name, value)
        return SimpleNamespace(status="passed", stop_reason="quality_target_met", path=out)

    def fake_runtime(definition, *, model):
        assert definition.name == "agent.json"
        assert type(model) is api.OllamaModel
        return SimpleNamespace(
            answer_with_trace=lambda _question: (
                ChatResponse(
                    status="answer",
                    text="Three books.",
                    citations=["chunk-1", "tool:calculator", "tool:weather_forecast"],
                ),
                AnswerTrace(
                    evidence=[
                        AnswerEvidence(
                            chunk_id="chunk-1",
                            document_id="doc-1",
                            source_path="policy.md",
                            locator="words 1-5",
                            text="Eligible members borrow three books.",
                        ),
                        AnswerEvidence(
                            chunk_id="uncited-chunk",
                            document_id="doc-2",
                            source_path="uncited.md",
                            locator="words 1-5",
                            text="Retrieved material outside the answer.",
                        ),
                    ],
                    tool_results=[
                        ToolResult("csv_lookup", {}, ("chunk-1",)),
                        ToolResult(
                            "calculator",
                            {"expression": "2 + 1", "value": "3"},
                            ("tool:calculator",),
                        ),
                    ],
                ),
            ),
        )

    monkeypatch.setenv("FORGEAI_PROVIDER", "ollama")
    monkeypatch.setenv("FORGEAI_BUILD_BUDGET_SECONDS", "2400")
    monkeypatch.setenv("FORGEAI_REVIEWER_TOKEN", "review-token")
    monkeypatch.setenv("FORGEAI_WEB_ORIGIN", "https://review.example")
    monkeypatch.setattr(api, "build_run", fake_build)
    monkeypatch.setattr(api, "load_runtime", fake_runtime)
    headers = {"Authorization": "Bearer review-token", "Origin": "https://review.example"}

    with TestClient(api.create_app()) as client:
        assert client.get("/api/health").json()["reviewer_token_required"] is True
        assert submit(client).status_code == 401
        initial = submit(client, headers=headers)
        assert initial.status_code == 202
        assert initial.headers["access-control-allow-origin"] == "https://review.example"
        job_id = initial.json()["id"]
        try:
            assert started.wait(2)
            assert submit(client, headers=headers).status_code == 409
            assert client.get(f"/api/jobs/{job_id}").status_code == 401
            current = client.get(f"/api/jobs/{job_id}", headers=headers).json()
            assert current["status"] == "running"
            assert current["document_readiness"]["coverage_reviewed"] is False
            assert "Generating tests." in current["events"]
        finally:
            continue_build.set()

        result = wait_for_job(client, job_id, headers)
        assert result["status"] == "completed"
        assert result["has_agent"] is True
        assert result["elapsed_seconds"] >= current["elapsed_seconds"] >= 0
        assert result["requirements"] == {"scope": "books"}
        assert result["document_readiness"]["coverage_reviewed"] is True
        assert result["scorecards"] == [{"passed": 1}]
        assert result["suggested_questions"][0]["question"] == "How many books can a member borrow?"
        assert result["stop_reason"] == "quality_target_met"

        download = client.get(f"/api/jobs/{job_id}/download", headers=headers)
        assert download.status_code == 200
        with zipfile.ZipFile(io.BytesIO(download.content)) as archive:
            assert set(archive.namelist()) == {
                "agent.json",
                "document-readiness.json",
                "evals.json",
                "iteration-log.json",
                "report.json",
                "requirements.json",
                "scorecards.json",
                "sources/policy.md",
                "suggested-questions.json",
            }

        chat = client.post(
            f"/api/jobs/{job_id}/chat", headers=headers, json={"question": "How many?"}
        )
        assert chat.json() == {
            "status": "answer",
            "text": "Three books.",
            "citations": [
                {
                    "id": "chunk-1",
                    "name": "policy.md",
                    "locator": "words 1-5",
                    "excerpt": "Eligible members borrow three books.",
                },
                {
                    "id": "tool:calculator",
                    "name": "Calculator",
                    "locator": "Tool result",
                    "excerpt": "2 + 1 = 3",
                },
            ],
        }

        monkeypatch.setattr(api, "JOB_TTL_SECONDS", 0)
        assert client.get(f"/api/jobs/{job_id}", headers=headers).status_code == 404
        assert list(client.app.state.workspace.iterdir()) == []


@pytest.mark.parametrize("value", ["invalid", "0", "-1", "NaN", "inf"])
def test_browser_rejects_an_invalid_build_budget(monkeypatch, value):
    monkeypatch.setenv("FORGEAI_BUILD_BUDGET_SECONDS", value)
    with pytest.raises(ValueError, match="FORGEAI_BUILD_BUDGET_SECONDS"):
        api.create_app()


def test_browser_resolves_clarifications_only_within_the_original_run(monkeypatch):
    def fake_build(_brief, _docs, out, _model, **_kwargs):
        out.mkdir()
        write_json(out / "agent.json", {})
        return SimpleNamespace(status="completed", stop_reason="quality_target")

    def answer(question):
        trace = AnswerTrace()
        if question == "Quote 2 lights for 3 days.":
            trace.follow_up = CatalogueFollowUp(
                "Quote 2 ", " for 3 days.", ("LED Work Light", "Tripod Area Light")
            )
            return ChatResponse(status="clarify", text="Which light?", citations=[]), trace
        return ChatResponse(status="answer", text=question, citations=[]), trace

    monkeypatch.setenv("FORGEAI_PROVIDER", "ollama")
    monkeypatch.delenv("FORGEAI_REVIEWER_TOKEN", raising=False)
    monkeypatch.setattr(api, "build_run", fake_build)
    monkeypatch.setattr(
        api, "load_runtime", lambda *_args, **_kwargs: SimpleNamespace(answer_with_trace=answer)
    )
    with TestClient(api.create_app()) as client:
        first = submit(client).json()["id"]
        wait_for_job(client, first)
        second = submit(client).json()["id"]
        wait_for_job(client, second)
        initial = client.post(
            f"/api/jobs/{first}/chat", json={"question": "Quote 2 lights for 3 days."}
        ).json()
        payload = {
            "question": "The tripod one, please.",
            "clarification_id": initial["clarification_id"],
        }
        assert client.post(f"/api/jobs/{first}/chat", json=payload).json()["text"] == (
            "Quote 2 Tripod Area Light for 3 days."
        )
        assert (
            client.post(f"/api/jobs/{second}/chat", json=payload).json()["text"]
            == payload["question"]
        )


def test_browser_refills_the_verified_queue_when_a_spare_is_needed(monkeypatch):
    initial = [
        "How many books can I borrow?",
        "Where can I return books?",
        "How long can I keep a book?",
        "What is the charge for an overdue book?",
    ]
    replacement = "Who can renew a book?"
    source = SuggestionSource(chunk_id="policy", source_path="policy.md", locator="words 1-6")
    calls = []

    def fake_build(brief, docs, out, _model, **_kwargs):
        (out / "sources").mkdir(parents=True)
        (out / "sources" / "policy.md").write_bytes((docs / "policy.md").read_bytes())
        write_json(out / "agent.json", AgentDefinition(system_prompt=brief))
        write_json(
            out / "requirements.json",
            Requirements(
                brief=brief,
                scope="Loan policy",
                audience="Readers",
                tone="Direct",
                must_answer_topics=[],
                must_refuse_topics=[],
                topics=[],
                clarifications=[],
                assumptions=[],
                sources=[],
                skipped_inputs=[],
            ),
        )
        write_json(
            out / "suggested-questions.json",
            {
                "schema_version": 1,
                "questions": [
                    SuggestedQuestion(question=question, sources=[source]).model_dump()
                    for question in initial
                ],
            },
        )
        return SimpleNamespace(status="completed", stop_reason="quality_target")

    def suggest(
        _requirements, _corpus, _runtime, _model, _budget, *, previous_suggestions, **_kwargs
    ):
        assert previous_suggestions == tuple(initial)
        calls.append(previous_suggestions)
        return [SuggestedQuestion(question=replacement, sources=[source])]

    monkeypatch.setenv("FORGEAI_PROVIDER", "ollama")
    monkeypatch.setenv("FORGEAI_REVIEWER_TOKEN", "review-token")
    monkeypatch.setattr(api, "build_run", fake_build)
    monkeypatch.setattr(api, "generate_suggested_questions", suggest)
    headers = {"Authorization": "Bearer review-token"}
    with TestClient(api.create_app()) as client:
        job_id = submit(client, headers=headers).json()["id"]
        wait_for_job(client, job_id, headers)
        path = f"/api/jobs/{job_id}/suggestions"
        assert client.post(path, json={"used": []}).status_code == 401
        client.post(path, json={"used": []}, headers=headers).raise_for_status()
        assert not calls
        refill = client.post(path, json={"used": initial[:1]}, headers=headers).json()
        assert [item["question"] for item in refill["suggested_questions"]] == [
            *initial,
            replacement,
        ]
        client.post(path, json={"used": initial[:1]}, headers=headers).raise_for_status()
        assert len(calls) == 1
        assert (
            wait_for_job(client, job_id, headers)["suggested_questions"]
            == refill["suggested_questions"]
        )


def test_saved_rental_suggestions_drop_unknown_items_without_editing_the_archive(tmp_path):
    job = api.Job(home=tmp_path, status="completed")
    docs = Path(__file__).resolve().parents[1] / "examples/rental/docs"
    copytree(docs, job.output / "sources")
    write_json(
        job.output / "agent.json",
        AgentDefinition(system_prompt="Explain rentals.", tool_ids=["csv_lookup", "calculator"]),
    )
    path = job.output / "suggested-questions.json"
    valid = {"question": "What is the daily rate for TL-04?", "sources": []}
    invalid = {
        "question": "What is the total amount due at pickup for 1 drone and 2 tablets rented for 5 days?",
        "sources": [],
    }
    write_json(path, {"schema_version": 1, "questions": [invalid, valid]})
    archived = path.read_bytes()
    assert api._suggestion_state(job)["suggested_questions"] == [valid]
    assert path.read_bytes() == archived


def test_rejected_uploads_leave_no_files(monkeypatch):
    monkeypatch.setenv("FORGEAI_PROVIDER", "ollama")
    monkeypatch.delenv("FORGEAI_REVIEWER_TOKEN", raising=False)
    with TestClient(api.create_app()) as client:
        traversal = submit(client, name="../policy.md")
        assert traversal.status_code == 422
        assert submit(client, name="archive.zip").status_code == 422
        assert submit(client, contents=b"").status_code == 422
        duplicate = client.post(
            "/api/jobs",
            data={"brief": "Build a library assistant."},
            files=[("files", ("a.md", b"one")), ("files", ("A.md", b"two"))],
        )
        assert duplicate.status_code == 422
        monkeypatch.setattr(api, "MAX_FILE_BYTES", 8)
        assert submit(client).status_code == 413
        monkeypatch.setattr(api, "MAX_UPLOAD_BYTES", 100)
        assert submit(client).status_code == 413
        assert list(client.app.state.workspace.iterdir()) == []


def test_upload_passes_only_the_reserved_json_sidecar_to_the_factory(monkeypatch):
    sample = Path(__file__).resolve().parents[1] / "examples" / "ship-spares" / "docs"
    sidecar = (sample / api.SOURCE_POLICY_FILENAME).read_bytes()

    def fake_build(brief, docs, out, model, *, options, progress):
        assert (docs / api.SOURCE_POLICY_FILENAME).read_bytes() == sidecar
        return SimpleNamespace(status="completed", stop_reason="tested")

    monkeypatch.setenv("FORGEAI_PROVIDER", "ollama")
    monkeypatch.delenv("FORGEAI_REVIEWER_TOKEN", raising=False)
    monkeypatch.setattr(api, "build_run", fake_build)
    with TestClient(api.create_app()) as client:
        assert submit(client, name="settings.json", contents=sidecar).status_code == 422
        response = client.post(
            "/api/jobs",
            data={"brief": "Calculate approved catalogue quote subtotals."},
            files=[("files", (path.name, path.read_bytes())) for path in sample.iterdir()],
        )
        assert response.status_code == 202
        assert wait_for_job(client, response.json()["id"])["run_status"] == "completed"


@pytest.mark.parametrize("serve_web", [False, True])
def test_built_web_is_opt_in_and_keeps_api_routes(tmp_path, monkeypatch, serve_web):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FORGEAI_PROVIDER", "cloudflare")
    monkeypatch.setenv("FORGEAI_REVIEWER_TOKEN", "review-token")
    monkeypatch.delenv("FORGEAI_WEB_ORIGIN", raising=False)
    monkeypatch.delenv("FORGEAI_SERVE_WEB", raising=False)
    if serve_web:
        monkeypatch.setenv("FORGEAI_SERVE_WEB", "true")

    dist = tmp_path / "web" / "dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    index = b'<script type="module" src="/assets/index.js"></script>'
    script = b"document.body.textContent = 'ForgeAI';"
    (dist / "index.html").write_bytes(index)
    (assets / "index.js").write_bytes(script)

    with TestClient(api.create_app()) as client:
        page = client.get("/")
        asset = client.get("/assets/index.js")
        if serve_web:
            assert page.status_code == asset.status_code == 200
            assert page.headers["content-type"].startswith("text/html")
            assert page.content == index
            assert asset.content == script
            assert client.head("/").status_code == 200
        else:
            assert page.status_code == asset.status_code == 404
            assert page.json() == {"detail": "Not Found"}

        assert client.get("/api/health").json() == {
            "status": "ok",
            "provider": "cloudflare",
            "reviewer_token_required": True,
        }
        assert client.get("/api/jobs").status_code == 405
        assert client.get("/api/missing").json() == {"detail": "Not Found"}
        assert submit(client).status_code == 401
        authorized = client.post("/api/jobs", headers={"Authorization": "Bearer review-token"})
        assert authorized.status_code == 415
        assert "/" not in client.get("/openapi.json").json()["paths"]


def test_frontend_opt_in_requires_a_build(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FORGEAI_SERVE_WEB", "true")

    with pytest.raises(RuntimeError, match="Build web/dist before enabling FORGEAI_SERVE_WEB"):
        api.create_app()
