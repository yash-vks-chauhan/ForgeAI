"""Browser sign-in for ForgeAI's shared hosted service."""

from __future__ import annotations

import re
import secrets
import time
from dataclasses import dataclass
from functools import partial
from hashlib import sha256
from threading import Lock
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, Response
from google.auth.exceptions import GoogleAuthError, TransportError
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import id_token
from pydantic import BaseModel, Field, ValidationError
from requests import Session
from starlette.concurrency import run_in_threadpool

CHALLENGE_SECONDS = 300
SESSION_SECONDS = 12 * 60 * 60
MAX_CHALLENGES = 256
MAX_SESSIONS = 256
MAX_SIGN_IN_BYTES = 10 * 1024
WORKSPACE_HEADER = "X-ForgeAI-Workspace"
SESSION_COOKIE = "forgeai_session"
CHALLENGE_COOKIE = "forgeai_sign_in"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
COMPACT_JWT = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")


@dataclass(frozen=True)
class Principal:
    workspace_id: str
    name: str | None = None

    @property
    def is_google(self) -> bool:
        return self.workspace_id.startswith("google-")

    def as_user(self) -> dict:
        return {"user": {"workspace_id": self.workspace_id, "name": self.name}}


REVIEWER = Principal("reviewer")


class GoogleCredential(BaseModel):
    credential: str = Field(min_length=1, max_length=8_192)


def _check_origin(origin: str) -> bool:
    """Validate a browser origin and return whether it uses HTTPS."""
    try:
        url = urlsplit(origin)
        port = url.port
    except ValueError as error:
        raise ValueError("FORGEAI_GOOGLE_ORIGIN must be an explicit web origin.") from error
    localhost = url.hostname in {"localhost", "127.0.0.1", "::1"}
    secure = url.scheme == "https"
    if (
        not (secure or (url.scheme == "http" and localhost))
        or not url.hostname
        or not url.netloc
        or url.username is not None
        or url.path
        or url.query
        or url.fragment
        or port == 0
        or origin != f"{url.scheme}://{url.netloc}"
    ):
        raise ValueError(
            "FORGEAI_GOOGLE_ORIGIN must be an HTTPS origin or a localhost HTTP origin."
        )
    return secure


def verify_google_credential(credential: str, client_id: str) -> dict:
    if not COMPACT_JWT.fullmatch(credential):
        raise ValueError("The Google credential is not an ID token.")
    with Session() as session:
        transport = partial(GoogleRequest(session=session), timeout=5)
        return id_token.verify_oauth2_token(credential, transport, client_id)


class WebAuth:
    def __init__(self, reviewer_token: str, client_id: str, origin: str) -> None:
        self.client_id = client_id.strip()
        self.origin = origin.strip().rstrip("/")
        self.secure = _check_origin(self.origin) if self.client_id else False
        self.reviewer_token = reviewer_token
        self._reviewer_bearer = f"Bearer {reviewer_token}".encode()
        prefix = "__Host-" if self.secure else ""
        self.session_cookie = prefix + SESSION_COOKIE
        self.challenge_cookie = prefix + CHALLENGE_COOKIE
        self._lock = Lock()
        self._challenges: dict[str, float] = {}
        self._sessions: dict[str, tuple[float, Principal]] = {}

    def _require_origin(self, request: Request) -> None:
        if request.headers.get("Origin") != self.origin:
            raise HTTPException(403, "Open ForgeAI from its configured address to continue.")

    def _current_user(self, request: Request) -> Principal | None:
        session_id = request.cookies.get(self.session_cookie, "")
        if not session_id:
            return None
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                return None
            deadline, principal = session
            if deadline <= time.monotonic():
                self._sessions.pop(session_id)
                return None
            return principal

    def authenticate(self, authorization: str, request: Request) -> Principal:
        if self.reviewer_token and secrets.compare_digest(
            authorization.encode(), self._reviewer_bearer
        ):
            return REVIEWER
        if self.client_id and not authorization:
            principal = self._current_user(request)
            if principal is not None:
                if request.headers.get(WORKSPACE_HEADER) != principal.workspace_id:
                    raise HTTPException(401, "Your workspace changed. Sign in again to continue.")
                if request.method not in SAFE_METHODS:
                    self._require_origin(request)
                return principal
        if self.client_id:
            message = "Sign in to ForgeAI to continue."
        elif self.reviewer_token:
            message = "Enter a valid reviewer access token."
        else:
            return REVIEWER
        raise HTTPException(401, message)

    def _set_cookie(self, response: Response, key: str, value: str, seconds: int) -> None:
        response.set_cookie(
            key, value, max_age=seconds, httponly=True, secure=self.secure, samesite="lax"
        )

    def _clear_cookie(self, response: Response, key: str) -> None:
        response.delete_cookie(key, httponly=True, secure=self.secure, samesite="lax")

    def include_routes(self, application: FastAPI) -> None:
        if not self.client_id:
            return

        @application.get("/api/auth/session")
        def session(request: Request, response: Response) -> dict:
            response.headers["Cache-Control"] = "no-store"
            principal = self._current_user(request)
            return principal.as_user() if principal else {"user": None}

        @application.post("/api/auth/challenge")
        def challenge(request: Request, response: Response) -> dict:
            self._require_origin(request)
            now = time.monotonic()
            nonce = secrets.token_urlsafe(32)
            with self._lock:
                self._challenges = {key: end for key, end in self._challenges.items() if end > now}
                self._challenges.pop(request.cookies.get(self.challenge_cookie, ""), None)
                if len(self._challenges) >= MAX_CHALLENGES:
                    raise HTTPException(429, "Sign-in is busy. Try again in a few minutes.")
                self._challenges[nonce] = now + CHALLENGE_SECONDS
            self._set_cookie(response, self.challenge_cookie, nonce, CHALLENGE_SECONDS)
            response.headers["Cache-Control"] = "no-store"
            return {"nonce": nonce}

        @application.post("/api/auth/google")
        async def login(request: Request, response: Response) -> dict:
            self._require_origin(request)
            nonce = request.cookies.get(self.challenge_cookie, "")
            with self._lock:
                deadline = self._challenges.pop(nonce, 0)
            if deadline <= time.monotonic():
                raise HTTPException(401, "Your Google sign-in request expired. Try again.")

            if request.headers.get("Content-Type", "").split(";", 1)[0] != "application/json":
                raise HTTPException(415, "Send a Google sign-in credential as JSON.")
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > MAX_SIGN_IN_BYTES:
                    raise HTTPException(413, "The Google sign-in credential is too large.")
                body.extend(chunk)
            try:
                payload = GoogleCredential.model_validate_json(body)
            except ValidationError as error:
                raise HTTPException(422, "Enter a valid Google sign-in credential.") from error

            try:
                claims = await run_in_threadpool(
                    verify_google_credential, payload.credential, self.client_id
                )
            except TransportError as error:
                raise HTTPException(503, "Google sign-in is temporarily unavailable.") from error
            except (GoogleAuthError, ValueError) as error:
                raise HTTPException(
                    401, "Google sign-in could not be verified. Try again."
                ) from error

            subject = claims.get("sub")
            returned_nonce = claims.get("nonce")
            if (
                not isinstance(subject, str)
                or not subject
                or len(subject) > 255
                or not subject.isascii()
                or not isinstance(returned_nonce, str)
                or not returned_nonce.isascii()
                or not secrets.compare_digest(returned_nonce.encode(), nonce.encode())
            ):
                raise HTTPException(401, "Google sign-in could not be verified. Try again.")
            name = claims.get("name")
            display_name = " ".join(name.split())[:100] if isinstance(name, str) else ""
            principal = Principal(
                f"google-{sha256(subject.encode()).hexdigest()}", display_name or None
            )
            session_id = secrets.token_urlsafe(32)
            now = time.monotonic()
            with self._lock:
                self._sessions = {
                    key: session for key, session in self._sessions.items() if session[0] > now
                }
                previous_id = request.cookies.get(self.session_cookie, "")
                if len(self._sessions) >= MAX_SESSIONS and previous_id not in self._sessions:
                    raise HTTPException(429, "Sign-in is busy. Try again later.")
                self._sessions.pop(previous_id, None)
                self._sessions[session_id] = (now + SESSION_SECONDS, principal)
            self._clear_cookie(response, self.challenge_cookie)
            self._set_cookie(response, self.session_cookie, session_id, SESSION_SECONDS)
            response.headers["Cache-Control"] = "no-store"
            return principal.as_user()

        @application.post("/api/auth/logout")
        def logout(request: Request, response: Response) -> dict:
            self._require_origin(request)
            session_id = request.cookies.get(self.session_cookie, "")
            with self._lock:
                active = self._sessions.get(session_id)
                workspace_id = request.headers.get(WORKSPACE_HEADER)
                if active and workspace_id and workspace_id != active[1].workspace_id:
                    raise HTTPException(401, "Your workspace changed. Refresh ForgeAI to continue.")
                self._sessions.pop(session_id, None)
                self._challenges.pop(request.cookies.get(self.challenge_cookie, ""), None)
            self._clear_cookie(response, self.session_cookie)
            self._clear_cookie(response, self.challenge_cookie)
            response.headers["Cache-Control"] = "no-store"
            return {"user": None}
