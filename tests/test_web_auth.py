from hashlib import sha256
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Header, Request
from fastapi.testclient import TestClient
from google.auth.exceptions import TransportError

from forgeai import web_auth

ORIGIN = "https://forge.example"
CLIENT_ID = "browser.apps.googleusercontent.com"
SIGNED_ORIGIN = {"Origin": ORIGIN}


def make_client(reviewer_token="reviewer-code", client_id=CLIENT_ID, origin=ORIGIN):
    auth = web_auth.WebAuth(reviewer_token, client_id, origin)
    app = FastAPI()
    auth.include_routes(app)

    @app.api_route("/protected", methods=["GET", "POST"])
    def protected(request: Request, authorization: str = Header(default="")):
        return auth.authenticate(authorization, request).as_user()

    return TestClient(app, base_url=origin), auth


def sign_in(client, monkeypatch, subject="user-1", origin=ORIGIN):
    headers = {"Origin": origin}
    challenge = client.post("/api/auth/challenge", headers=headers)
    assert challenge.status_code == 200

    def verify(credential, audience):
        assert credential == "google-credential"
        assert audience == CLIENT_ID
        return {"sub": subject, "name": "  Sample  User  ", "nonce": challenge.json()["nonce"]}

    monkeypatch.setattr(web_auth, "verify_google_credential", verify)
    return challenge, client.post(
        "/api/auth/google", json={"credential": "google-credential"}, headers=headers
    )


def test_preserves_token_and_open_local_access():
    client, _ = make_client(client_id="")
    assert client.get("/protected").status_code == 401
    assert client.get("/protected", headers={"Authorization": "Bearer reviewer-code"}).json() == {
        "user": {"workspace_id": "reviewer", "name": None}
    }
    assert client.get("/api/auth/session").status_code == 404

    local, _ = make_client(reviewer_token="", client_id="")
    assert local.post("/protected").json()["user"]["workspace_id"] == "reviewer"


def test_google_session_requires_matching_workspace_and_post_origin(monkeypatch):
    client, auth = make_client()
    assert client.get("/api/auth/session").json() == {"user": None}
    assert client.post("/api/auth/challenge").status_code == 403
    assert (
        client.post("/api/auth/challenge", headers={"Origin": "https://elsewhere"}).status_code
        == 403
    )

    challenge, login = sign_in(client, monkeypatch)
    assert login.status_code == 200
    workspace = f"google-{sha256(b'user-1').hexdigest()}"
    user = {"user": {"workspace_id": workspace, "name": "Sample User"}}
    assert login.json() == user
    for response in (challenge, login):
        assert response.headers["cache-control"] == "no-store"
        assert "HttpOnly" in response.headers["set-cookie"]
        assert "Secure" in response.headers["set-cookie"]
        assert "SameSite=lax" in response.headers["set-cookie"]
    assert client.cookies.get(auth.challenge_cookie) is None
    assert client.get("/api/auth/session").json() == user
    assert client.get("/api/auth/session").headers["cache-control"] == "no-store"
    assert client.get("/protected").status_code == 401
    assert (
        client.get(
            "/protected", headers={web_auth.WORKSPACE_HEADER: "google-someone-else"}
        ).status_code
        == 401
    )

    workspace_header = {web_auth.WORKSPACE_HEADER: workspace}
    assert client.get("/protected", headers=workspace_header).json() == user
    assert client.post("/protected", headers=workspace_header).status_code == 403
    assert client.post("/protected", headers={**workspace_header, **SIGNED_ORIGIN}).json() == user
    assert (
        client.post("/protected", headers={"Authorization": "Bearer reviewer-code"}).json()["user"][
            "workspace_id"
        ]
        == "reviewer"
    )
    assert (
        client.get(
            "/protected", headers={**workspace_header, "Authorization": "garbage"}
        ).status_code
        == 401
    )

    raw_session = client.cookies.get(auth.session_cookie)
    assert (
        client.post(
            "/api/auth/logout", headers={**SIGNED_ORIGIN, web_auth.WORKSPACE_HEADER: "google-old"}
        ).status_code
        == 401
    )
    assert client.get("/api/auth/session").json() == user
    assert client.post(
        "/api/auth/logout", headers={**workspace_header, **SIGNED_ORIGIN}
    ).json() == {"user": None}
    assert client.cookies.get(auth.session_cookie) is None
    client.cookies.set(auth.session_cookie, raw_session, domain="forge.example", path="/")
    assert client.get("/api/auth/session").json() == {"user": None}
    assert client.get("/protected", headers=workspace_header).status_code == 401


def test_challenge_is_bound_to_the_browser_and_consumed_on_attempt(monkeypatch):
    client, auth = make_client(reviewer_token="")
    assert client.get("/protected").status_code == 401
    response = client.post("/api/auth/challenge", headers=SIGNED_ORIGIN)
    nonce = response.json()["nonce"]
    called = []

    def verify(credential, _):
        called.append(credential)
        return {"sub": "123", "nonce": "unrelated" if credential == "wrong" else nonce}

    monkeypatch.setattr(web_auth, "verify_google_credential", verify)
    unrelated = TestClient(client.app, base_url=ORIGIN)
    assert (
        unrelated.post(
            "/api/auth/google", headers=SIGNED_ORIGIN, json={"credential": "good"}
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/auth/google", headers=SIGNED_ORIGIN, json={"credential": "wrong"}
        ).status_code
        == 401
    )
    assert client.cookies.get(auth.challenge_cookie) == nonce
    assert (
        client.post(
            "/api/auth/google", headers=SIGNED_ORIGIN, json={"credential": "good"}
        ).status_code
        == 401
    )
    assert called == ["wrong"]
    assert client.cookies.get(auth.session_cookie) is None


def test_google_challenge_and_session_expire_even_if_cookies_are_replayed(monkeypatch):
    current_time = [500.0]
    monkeypatch.setattr(web_auth, "time", SimpleNamespace(monotonic=lambda: current_time[0]))
    client, auth = make_client()
    client.post("/api/auth/challenge", headers=SIGNED_ORIGIN).raise_for_status()
    current_time[0] += web_auth.CHALLENGE_SECONDS
    assert (
        client.post(
            "/api/auth/google", headers=SIGNED_ORIGIN, json={"credential": "google-credential"}
        ).status_code
        == 401
    )
    _, login = sign_in(client, monkeypatch)
    login.raise_for_status()
    assert client.cookies.get(auth.session_cookie)
    current_time[0] += web_auth.SESSION_SECONDS
    assert client.get("/api/auth/session").json() == {"user": None}


def test_google_exchange_bounds_request_and_reports_google_outage(monkeypatch):
    client, _ = make_client()

    def unavailable(*_):
        raise TransportError("private provider details")

    monkeypatch.setattr(web_auth, "verify_google_credential", unavailable)
    client.post("/api/auth/challenge", headers=SIGNED_ORIGIN).raise_for_status()
    too_large = client.post(
        "/api/auth/google",
        headers=SIGNED_ORIGIN,
        json={"credential": "x" * web_auth.MAX_SIGN_IN_BYTES},
    )
    assert too_large.status_code == 413
    client.post("/api/auth/challenge", headers=SIGNED_ORIGIN).raise_for_status()
    outage = client.post("/api/auth/google", headers=SIGNED_ORIGIN, json={"credential": "test"})
    assert outage.status_code == 503
    assert "private provider details" not in outage.text


def test_only_localhost_dev_can_use_http_without_secure_cookie(monkeypatch):
    with pytest.raises(ValueError, match="HTTPS origin"):
        web_auth.WebAuth("", CLIENT_ID, "http://forge.example")
    with pytest.raises(ValueError, match="origin"):
        web_auth.WebAuth("", CLIENT_ID, "")
    origin = "http://localhost:5173"
    client, auth = make_client(origin=origin)
    challenge, login = sign_in(client, monkeypatch, origin=origin)
    assert challenge.status_code == login.status_code == 200
    assert "Secure" not in login.headers["set-cookie"]
    assert client.cookies.get(auth.session_cookie)
    assert client.get("/api/auth/session").json()["user"] == login.json()["user"]


def test_reuses_official_id_token_verifier_with_audience_and_timeout(monkeypatch):
    def verify(credential, request, audience):
        assert credential == "header.payload.signature"
        assert audience == CLIENT_ID
        assert request.keywords == {"timeout": 5}
        return {"sub": "user"}

    monkeypatch.setattr(web_auth.id_token, "verify_oauth2_token", verify)
    assert web_auth.verify_google_credential("header.payload.signature", CLIENT_ID) == {
        "sub": "user"
    }
    with pytest.raises(ValueError, match="not an ID token"):
        web_auth.verify_google_credential("invalid", CLIENT_ID)
