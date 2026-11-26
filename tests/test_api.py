import io
import json
import time
import zipfile
from threading import Event
from types import SimpleNamespace

from fastapi.testclient import TestClient

from forgeai import api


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
        assert type(model) is api.OllamaModel
        assert docs.parent == out.parent
        progress("Generating tests.")
        started.set()
        assert continue_build.wait(3)
        sources = out / "sources"
        sources.mkdir(parents=True)
        (sources / "policy.md").write_bytes((docs / "policy.md").read_bytes())
        for name, value in {
            "agent.json": {},
            "evals.json": {"cases": ["case-1"]},
            "iteration-log.json": [],
            "requirements.json": {"scope": "books"},
            "report.json": {"status": "passed"},
            "scorecards.json": [{"passed": 1}],
        }.items():
            (out / name).write_text(json.dumps(value), encoding="utf-8")
        return SimpleNamespace(status="passed", stop_reason="quality_target_met", path=out)

    def fake_runtime(definition, *, model):
        assert definition.name == "agent.json"
        assert type(model) is api.OllamaModel
        return SimpleNamespace(
            answer=lambda _question: SimpleNamespace(
                status="answer", text="Three books.", citations=["chunk-1"]
            ),
            corpus=SimpleNamespace(
                documents=[SimpleNamespace(id="doc-1", path="policy.md")],
                chunks=[SimpleNamespace(id="chunk-1", document_id="doc-1", locator="words 1-5")],
            ),
        )

    monkeypatch.setenv("FORGEAI_PROVIDER", "ollama")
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
            assert "Generating tests." in current["events"]
        finally:
            continue_build.set()

        result = wait_for_job(client, job_id, headers)
        assert result["status"] == "completed"
        assert result["has_agent"] is True
        assert result["requirements"] == {"scope": "books"}
        assert result["scorecards"] == [{"passed": 1}]
        assert result["stop_reason"] == "quality_target_met"

        download = client.get(f"/api/jobs/{job_id}/download", headers=headers)
        assert download.status_code == 200
        with zipfile.ZipFile(io.BytesIO(download.content)) as archive:
            assert set(archive.namelist()) == {
                "agent.json",
                "evals.json",
                "iteration-log.json",
                "report.json",
                "requirements.json",
                "scorecards.json",
                "sources/policy.md",
            }

        chat = client.post(
            f"/api/jobs/{job_id}/chat", headers=headers, json={"question": "How many?"}
        )
        assert chat.json() == {
            "status": "answer",
            "text": "Three books.",
            "citations": [{"id": "chunk-1", "name": "policy.md", "locator": "words 1-5"}],
        }

        monkeypatch.setattr(api, "JOB_TTL_SECONDS", 0)
        assert client.get(f"/api/jobs/{job_id}", headers=headers).status_code == 404
        assert list(client.app.state.workspace.iterdir()) == []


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
