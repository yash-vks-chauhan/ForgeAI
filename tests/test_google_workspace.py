import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from forgeai import api, web_auth
from forgeai.contracts import AgentDefinition, ChatResponse
from forgeai.pipeline import write_json
from forgeai.runtime import AnswerTrace

ORIGIN = "https://forge.example"
REVIEWER = {"Authorization": "Bearer review-token"}


@pytest.fixture
def google_workspace(monkeypatch):
    monkeypatch.setenv("FORGEAI_PROVIDER", "ollama")
    monkeypatch.setenv("FORGEAI_REVIEWER_TOKEN", "review-token")
    monkeypatch.setenv("FORGEAI_GOOGLE_CLIENT_ID", "example.apps.googleusercontent.com")
    monkeypatch.setenv("FORGEAI_GOOGLE_ORIGIN", ORIGIN)
    monkeypatch.setenv("FORGEAI_SNAPSHOT_SECRET", "test-workspace-signature")
    identities = {}
    monkeypatch.setattr(
        web_auth, "verify_google_credential", lambda credential, _client: identities[credential]
    )

    def build(brief, docs, out, _model, **_kwargs):
        sources = out / "sources"
        sources.mkdir(parents=True)
        (sources / "policy.md").write_bytes((docs / "policy.md").read_bytes())
        (out / "brief.md").write_text(brief, encoding="utf-8")
        write_json(out / "agent.json", AgentDefinition(system_prompt=brief))
        write_json(out / "requirements.json", {"sources": [{"id": "policy", "path": "policy.md"}]})
        for name in ("evals.json", "scorecards.json"):
            write_json(out / name, {})
        return SimpleNamespace(status="completed", stop_reason="quality_target")

    monkeypatch.setattr(api, "build_run", build)
    monkeypatch.setattr(
        api,
        "load_runtime",
        lambda *_args, **_kwargs: SimpleNamespace(
            answer_with_trace=lambda _question: (
                ChatResponse(status="answer", text="Verified response.", citations=[]),
                AnswerTrace(),
            )
        ),
    )
    app = api.create_app()
    with TestClient(app, base_url=ORIGIN) as first:
        clients = []

        def sign_in(account, client=None):
            if client is None:
                client = TestClient(app, base_url=ORIGIN)
                clients.append(client)
            challenge = client.post("/api/auth/challenge", headers={"Origin": ORIGIN})
            challenge.raise_for_status()
            nonce = challenge.json()["nonce"]
            credential = "signed-" + nonce
            identities[credential] = {"sub": account, "name": account, "nonce": nonce}
            login = client.post(
                "/api/auth/google", json={"credential": credential}, headers={"Origin": ORIGIN}
            )
            login.raise_for_status()
            workspace = login.json()["user"]["workspace_id"]
            return client, {"Origin": ORIGIN, "X-ForgeAI-Workspace": workspace}

        try:
            yield first, sign_in
        finally:
            for client in clients:
                client.close()


def start_build(client, headers):
    return client.post(
        "/api/jobs",
        data={"brief": "Explain membership rules."},
        files={"files": ("policy.md", b"Members may borrow three books.", "text/markdown")},
        headers=headers,
    )


def finish_build(client, headers):
    submitted = start_build(client, headers)
    assert submitted.status_code == 202
    path = f"/api/jobs/{submitted.json()['id']}"
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        response = client.get(path, headers=headers)
        response.raise_for_status()
        if response.json()["status"] == "completed":
            return path
        time.sleep(0.01)
    raise AssertionError("The test build did not complete.")


def test_build_retry_reuses_the_same_job_and_previews_are_account_scoped(google_workspace):
    _, sign_in = google_workspace
    alice, alice_headers = sign_in("Alice")
    bob, bob_headers = sign_in("Bob")
    retry_headers = {**alice_headers, "X-ForgeAI-Submission": "library-upload-12345678"}
    path = finish_build(alice, retry_headers)
    retried = start_build(alice, retry_headers)
    assert retried.status_code == 202
    assert retried.json() == {"id": path.rsplit("/", 1)[-1], "status": "completed"}

    endpoint = path + "/source-preview"
    params = {"source_id": "policy"}
    preview = alice.get(endpoint, params=params, headers=alice_headers)
    assert preview.status_code == 200
    assert preview.headers["cache-control"] == "no-store"
    assert preview.json() == {
        "text": "Members may borrow three books.",
        "location": "Start of file",
        "truncated": False,
    }
    assert bob.get(endpoint, params=params, headers=bob_headers).status_code == 404
    assert (
        alice.get(endpoint, params={"source_id": "../policy.md"}, headers=alice_headers).status_code
        == 404
    )


def test_google_workspace_owns_jobs_and_snapshots(google_workspace, monkeypatch):
    first, sign_in = google_workspace
    assert (
        first.get("/api/health").json()["google_client_id"] == "example.apps.googleusercontent.com"
    )
    alice, alice_headers = sign_in("Alice")
    bob, bob_headers = sign_in("Bob")
    path = finish_build(alice, alice_headers)

    for headers in (bob_headers, REVIEWER):
        assert bob.get(path, headers=headers).status_code == 404
        assert bob.get(path + "/download", headers=headers).status_code == 404
        assert bob.get(path + "/snapshot", headers=headers).status_code == 404
        assert (
            bob.post(path + "/chat", json={"question": "Loan limit?"}, headers=headers).status_code
            == 404
        )
        assert bob.post(path + "/suggestions", json={}, headers=headers).status_code == 404
        assert bob.post(path + "/revisions", headers=headers).status_code == 404

    status = alice.get(path, headers=alice_headers)
    assert status.headers["cache-control"] == "no-store"
    assert alice.get(path + "/download", headers=alice_headers).status_code == 200
    assert (
        alice.post(
            path + "/chat", json={"question": "Loan limit?"}, headers=alice_headers
        ).status_code
        == 200
    )
    saved = alice.get(path + "/snapshot", headers=alice_headers)
    assert saved.status_code == 200
    restore = "/api/jobs/restore"
    content_type = {"Content-Type": "application/octet-stream"}
    assert (
        bob.post(
            restore, content=saved.content, headers={**bob_headers, **content_type}
        ).status_code
        == 422
    )
    with monkeypatch.context() as expired_jobs:
        expired_jobs.setattr(api, "JOB_TTL_SECONDS", 0)
        assert alice.get(path, headers=alice_headers).status_code == 404
    restored = alice.post(restore, content=saved.content, headers={**alice_headers, **content_type})
    assert restored.status_code == 200 and restored.json()["restored"] is True
    assert alice.get(path, headers=alice_headers).json()["has_agent"] is True
    assert bob.get(path, headers=bob_headers).status_code == 404

    # Changing the shared browser cookie must not apply an old tab's actions to a new account.
    _, switched = sign_in("Bob", client=alice)
    assert switched == bob_headers
    assert start_build(alice, alice_headers).status_code == 401


def test_google_build_limits_apply_per_account_and_across_accounts(google_workspace, monkeypatch):
    monkeypatch.setitem(api.GOOGLE_INFERENCE_LIMITS, "build", (3600, 1, 2, "an hour"))
    _first, sign_in = google_workspace
    alice, alice_headers = sign_in("Alice")
    finish_build(alice, alice_headers)
    response = start_build(alice, alice_headers)
    assert response.status_code == 429
    assert response.json()["detail"].startswith("This account")
    assert int(response.headers["retry-after"]) > 0

    bob, bob_headers = sign_in("Bob")
    finish_build(bob, bob_headers)
    eve, eve_headers = sign_in("Eve")
    response = start_build(eve, eve_headers)
    assert response.status_code == 429
    assert response.json()["detail"].startswith("The hosted app")
    finish_build(eve, REVIEWER)
