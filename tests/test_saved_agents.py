import io
import time
from shutil import copytree
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from forgeai import api
from forgeai.contracts import AgentDefinition, ChatResponse
from forgeai.documents import load_corpus
from forgeai.factory import source_manifest
from forgeai.pipeline import load_runtime, write_json
from forgeai.runtime import AnswerEvidence, AnswerTrace
from forgeai.saved_agent import SnapshotMetadata, make_snapshot, signing_key

AUTH = {"Authorization": "Bearer review-token"}
OCTET = {"Content-Type": "application/octet-stream"}


def _wait_for_run(client, job_id):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        response = client.get(f"/api/jobs/{job_id}", headers=AUTH)
        assert response.status_code == 200
        job = response.json()
        if job["status"] != "running":
            return job
        time.sleep(0.01)
    pytest.fail("The test run did not finish.")


@pytest.mark.parametrize("key_source", ["hosted-key", "cloudflare-fallback", "local-key"])
def test_saved_agent_restores_after_restart_and_reuses_its_run(key_source, monkeypatch, tmp_path):
    def build(brief, docs, out, _model, *, options, progress):
        out.mkdir()
        copytree(docs, out / "sources")
        (out / "brief.md").write_text(brief, encoding="utf-8")
        write_json(
            out / "agent.json",
            AgentDefinition(
                system_prompt="Answer from the library policy.",
                sources=source_manifest(load_corpus(docs)),
            ),
        )
        for name, value in {
            "report.json": {"status": "incomplete"},
            "requirements.json": {"scope": "Library policy"},
            "document-readiness.json": {"usable_files": 1},
            "evals.json": {"cases": ["frozen-case"]},
            "scorecards.json": [{"passed": 19}],
        }.items():
            write_json(out / name, value)
        progress("Evaluation finished.")
        return SimpleNamespace(status="incomplete", stop_reason="quality_target_unmet")

    def restored_runtime(definition, *, model):
        runtime = load_runtime(definition, model)
        [source] = runtime.corpus.chunks
        [document] = runtime.corpus.documents

        def answer(question):
            assert question == "How many books?"
            return ChatResponse(
                status="answer", text=source.text, citations=[source.id]
            ), AnswerTrace(
                evidence=[
                    AnswerEvidence(
                        chunk_id=source.id,
                        document_id=source.document_id,
                        source_path=document.path,
                        locator=source.locator,
                        text=source.text,
                    )
                ]
            )

        return SimpleNamespace(answer_with_trace=answer)

    monkeypatch.setenv("FORGEAI_REVIEWER_TOKEN", "review-token")
    monkeypatch.delenv("FORGEAI_SNAPSHOT_SECRET", raising=False)
    monkeypatch.setenv("FORGEAI_SNAPSHOT_KEY_FILE", str(tmp_path / "local.key"))
    if key_source == "local-key":
        monkeypatch.setenv("FORGEAI_PROVIDER", "ollama")
    else:
        monkeypatch.setenv("FORGEAI_PROVIDER", "cloudflare")
        monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "provider-key")
        monkeypatch.setattr(api.CloudflareModel, "from_environment", lambda: object())
    if key_source == "hosted-key":
        monkeypatch.setenv("FORGEAI_SNAPSHOT_SECRET", "server-only-test-key")
    monkeypatch.setattr(api, "build_run", build)
    monkeypatch.setattr(api, "load_runtime", restored_runtime)

    with TestClient(api.create_app()) as client:
        created = client.post(
            "/api/jobs",
            data={"brief": "Create an internal library assistant."},
            files={"files": ("policy.md", b"Readers can borrow three books.", "text/markdown")},
            headers=AUTH,
        )
        assert created.status_code == 202
        job_id = created.json()["id"]
        path = f"/api/jobs/{job_id}"
        original = _wait_for_run(client, job_id)
        assert original["status"] == "completed"
        assert original["run_status"] == "incomplete"
        original_archive = client.get(path + "/download", headers=AUTH).content
        assert client.get(path + "/snapshot").status_code == 401
        snapshot = client.get(path + "/snapshot", headers=AUTH)
        assert snapshot.status_code == 200
        assert snapshot.headers["content-type"] == "application/octet-stream"
        assert snapshot.headers["cache-control"] == "no-store"
        assert b"review-token" not in snapshot.content

    local_key = tmp_path / "local.key"
    assert local_key.is_file() == (key_source == "local-key")
    if key_source == "hosted-key":
        monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "rotated-provider-key")

    with TestClient(api.create_app()) as restarted:
        assert restarted.get(path, headers=AUTH).status_code == 404
        restore_path = "/api/jobs/restore"
        payload = snapshot.content
        assert restarted.post(restore_path, content=payload, headers=OCTET).status_code == 401
        assert restarted.post(restore_path, content=payload, headers=AUTH).status_code == 415
        tampered = payload[:-1] + bytes([payload[-1] ^ 1])
        assert (
            restarted.post(restore_path, content=tampered, headers=OCTET | AUTH).status_code == 422
        )
        assert list(restarted.app.state.workspace.iterdir()) == []

        reopened = restarted.post(restore_path, content=payload, headers=OCTET | AUTH)
        assert reopened.json() == {"id": job_id, "status": "completed", "restored": True}
        reopened_again = restarted.post(restore_path, content=payload, headers=OCTET | AUTH)
        assert reopened_again.json() == {"id": job_id, "status": "completed", "restored": False}
        assert restarted.get(path, headers=AUTH).json() == original
        assert restarted.get(path + "/download", headers=AUTH).content == original_archive
        with ZipFile(io.BytesIO(original_archive)) as archive:
            assert archive.read("evals.json").count(b"frozen-case") == 1
            assert archive.read("sources/policy.md") == b"Readers can borrow three books."

        answer = restarted.post(path + "/chat", headers=AUTH, json={"question": "How many books?"})
        assert answer.status_code == 200
        assert answer.json()["text"] == "Readers can borrow three books."
        assert answer.json()["citations"][0]["name"] == "policy.md"

        with monkeypatch.context() as limits:
            limits.setattr(api, "JOB_TTL_SECONDS", 0)
            assert restarted.get(path, headers=AUTH).status_code == 404
        reopened_after_expiry = restarted.post(restore_path, content=payload, headers=OCTET | AUTH)
        assert reopened_after_expiry.json() == {
            "id": job_id,
            "status": "completed",
            "restored": True,
        }
        assert restarted.get(path, headers=AUTH).json() == original


def test_invalid_archive_paths_and_oversized_saved_agents_do_not_create_runs(monkeypatch):
    secret = "server-only-test-key"
    monkeypatch.setenv("FORGEAI_SNAPSHOT_SECRET", secret)
    monkeypatch.setenv("FORGEAI_REVIEWER_TOKEN", "review-token")
    archive_bytes = io.BytesIO()
    with ZipFile(archive_bytes, "w") as archive:
        archive.writestr("sources/../policy.md", "Not a canonical source path.")
    snapshot = make_snapshot(
        SnapshotMetadata(id="f" * 32), archive_bytes.getvalue(), signing_key(secret)
    )
    with TestClient(api.create_app()) as client:
        path = "/api/jobs/restore"
        rejected = client.post(path, content=snapshot, headers=OCTET | AUTH)
        assert rejected.status_code == 422
        monkeypatch.setattr(api, "MAX_SNAPSHOT_BYTES", 16)
        assert client.post(path, content=snapshot, headers=OCTET | AUTH).status_code == 413
        assert list(client.app.state.workspace.iterdir()) == []
