"""HTTP entry points for the same build and chat pipeline as the CLI."""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import re
import secrets
import shutil
import time
import zipfile
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field, replace
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from forgeai.budget import BudgetExceeded, RunBudget
from forgeai.catalogue_clarification import CatalogueFollowUp
from forgeai.catalogue_quote import unverified_rental_price_request
from forgeai.chat_sources import chat_sources
from forgeai.comparisons import regression
from forgeai.contracts import AgentDefinition, Requirements
from forgeai.documents import (
    SOURCE_POLICY_FILENAME,
    SUPPORTED_KINDS,
    load_corpus,
    read_source_preview,
)
from forgeai.evalset import EvalSuite
from forgeai.model import CloudflareModel, ModelError, OllamaModel
from forgeai.pipeline import BuildOptions, build_run, load_runtime
from forgeai.saved_agent import (
    MAX_ARCHIVE_BYTES,
    MAX_ARCHIVE_FILES,
    MAX_SNAPSHOT_BYTES,
    SnapshotMetadata,
    make_snapshot,
    read_snapshot,
    signing_key,
    unpack_snapshot,
)
from forgeai.suggested_questions import SUGGESTION_RESERVE_TARGET, generate_suggested_questions
from forgeai.tools import ToolRegistry
from forgeai.web_auth import Principal, WebAuth

MAX_FILES = 12
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_UPLOAD_BYTES = 12 * 1024 * 1024
MAX_BRIEF_CHARS = 4_000
MAX_QUESTION_CHARS = 2_000
JOB_TTL_SECONDS = 60 * 60
MAX_JOBS = 8
MAX_PENDING_CLARIFICATIONS = 16
MAX_SUGGESTION_RESERVE = 24
MAX_SUGGESTION_REFILLS = 4
SUGGESTION_REFILL_SECONDS = 55
SUGGESTION_REFILL_TOKENS = 24_000
GOOGLE_INFERENCE_LIMITS = {
    "build": (24 * 60 * 60, 3, 12, "24 hours"),
    "chat": (60 * 60, 24, 120, "an hour"),
}
LOGGER = logging.getLogger(__name__)


class UploadLimitExceeded(MultiPartException):
    pass


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)
    clarification_id: str | None = Field(default=None, max_length=64)


class SuggestionRefill(BaseModel):
    used: list[Annotated[str, Field(max_length=200)]] = Field(
        default_factory=list, max_length=MAX_SUGGESTION_RESERVE
    )


@dataclass
class Job:
    home: Path
    status: str = "running"
    events: deque[str] = field(default_factory=lambda: deque(maxlen=60))
    error: str | None = None
    finished_at: float | None = None
    run_status: str | None = None
    stop_reason: str | None = None
    clarifications: dict[str, CatalogueFollowUp] = field(default_factory=dict)
    initial_suggestions: list[dict] | None = None
    additional_suggestions: list[dict] = field(default_factory=list)
    suggestion_refills: int = 0
    being_revised: bool = False
    owner: str = "reviewer"
    started_at: float | None = None
    restored_elapsed_seconds: int | None = None
    submission_id: str | None = None
    parent_id: str | None = None

    @property
    def elapsed_seconds(self) -> int | None:
        if self.started_at is None:
            return self.restored_elapsed_seconds
        end = self.finished_at if self.finished_at is not None else time.monotonic()
        return int(end - self.started_at)

    @property
    def output(self) -> Path:
        return self.home / "run"

    @property
    def archive(self) -> Path:
        return self.home / "artifacts.zip"

    @property
    def can_revise(self) -> bool:
        if self.status != "completed" or self.run_status != "completed":
            return False
        files = ("agent.json", "brief.md", "evals.json", "requirements.json", "scorecards.json")
        if not (self.output / "sources").is_dir() or not all(
            (self.output / name).is_file() for name in files
        ):
            return False
        review = _read_json(self.output / "regression.json")
        return review is None or review.get("approval_eligible") is True


async def _save_inputs(
    request: Request, docs: Path, *, revision: bool = False
) -> tuple[str, BuildOptions]:
    if request.headers.get("content-type", "").split(";", 1)[0] != "multipart/form-data":
        message = (
            "Upload revised source files as form data."
            if revision
            else ("Upload the brief and documents as form data.")
        )
        raise HTTPException(415, message)

    async def capped_stream():
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > MAX_UPLOAD_BYTES:
                raise UploadLimitExceeded("The upload exceeds 12 MB.")
            yield chunk

    parser = MultiPartParser(
        request.headers,
        capped_stream(),
        max_files=MAX_FILES,
        max_fields=0 if revision else 2,
        max_part_size=16_000,
    )
    try:
        form = await parser.parse()
    except UploadLimitExceeded as error:
        raise HTTPException(413, error.message) from error
    except MultiPartException as error:
        raise HTTPException(400, error.message) from error

    try:
        brief = "" if revision else form.get("brief")
        if not revision and (
            not isinstance(brief, str) or not brief.strip() or len(brief) > MAX_BRIEF_CHARS
        ):
            raise HTTPException(422, "Enter a brief of 1 to 4,000 characters.")
        tournament = form.get("tournament", "false")
        if tournament not in ("true", "false"):
            raise HTTPException(422, "Tournament must be true or false.")
        files = form.getlist("files")
        if not files or any(not isinstance(upload, UploadFile) for upload in files):
            raise HTTPException(422, "Upload at least one source document.")

        names: set[str] = set()
        for upload in files:
            name = upload.filename or ""
            if (
                not name.isprintable()
                or name in (".", "..")
                or "/" in name
                or "\\" in name
                or len(name.encode("utf-8")) > 200
                or (
                    Path(name).suffix.lower() not in SUPPORTED_KINDS
                    and name != SOURCE_POLICY_FILENAME
                )
            ):
                raise HTTPException(
                    422, f"Use a plain PDF, TXT, MD, CSV, or {SOURCE_POLICY_FILENAME} file name."
                )
            if name.casefold() in names:
                raise HTTPException(422, "Each uploaded file needs a distinct name.")
            names.add(name.casefold())
            if upload.size is not None and upload.size > MAX_FILE_BYTES:
                raise HTTPException(413, "Each document must be 5 MB or smaller.")
            data = await upload.read(MAX_FILE_BYTES + 1)
            if not data:
                raise HTTPException(422, f"{name} is empty.")
            if len(data) > MAX_FILE_BYTES:
                raise HTTPException(413, "Each document must be 5 MB or smaller.")
            with (docs / name).open("xb") as destination:
                destination.write(data)
        return brief.strip(), BuildOptions(tournament=tournament == "true")
    finally:
        await form.close()


def _keep_prior_sources(previous: Path, docs: Path) -> None:
    retained = list(previous.iterdir())
    uploaded = {file.name.casefold(): file for file in docs.iterdir()}
    changed = set(uploaded)
    for file in retained:
        if file.is_symlink() or not file.is_file():
            raise HTTPException(409, "This agent's source layout cannot be revised in the browser.")
        incoming = uploaded.get(file.name.casefold())
        if incoming is None:
            shutil.copyfile(file, docs / file.name)
        else:
            if incoming.read_bytes() == file.read_bytes():
                changed.remove(file.name.casefold())
            if incoming.name != file.name:
                # Case-only upload names should preserve existing evidence anchors.
                incoming.rename(docs / file.name)
    if not changed:
        raise HTTPException(409, "The uploaded files already match this agent's sources.")
    combined = list(docs.iterdir())
    if len(combined) > MAX_FILES:
        raise HTTPException(413, "The revised agent may contain up to 12 source files.")
    if sum(file.stat().st_size for file in combined) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "The revised source set exceeds 12 MB.")


def _write_archive(job: Job) -> None:
    files = [
        path for path in sorted(job.output.rglob("*")) if path.is_file() and not path.is_symlink()
    ]
    if (
        len(files) > MAX_ARCHIVE_FILES
        or sum(path.stat().st_size for path in files) > MAX_ARCHIVE_BYTES
    ):
        return
    with zipfile.ZipFile(job.archive, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, path.relative_to(job.output).as_posix())


def _read_json(path: Path):
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return None


def _case_expectations(output: Path) -> dict[str, str]:
    suite = _read_json(output / "evals.json") or _read_json(output / "partial-evals.json")
    if not isinstance(suite, dict) or not isinstance(suite.get("cases"), list):
        return {}
    return {
        case["id"]: case["expectation"]
        for case in suite["cases"]
        if isinstance(case, dict)
        and isinstance(case.get("id"), str)
        and isinstance(case.get("expectation"), str)
    }


def _suggestion_state(job: Job) -> dict:
    if job.initial_suggestions is None:
        initial = (_read_json(job.output / "suggested-questions.json") or {}).get("questions", [])
        if initial or job.additional_suggestions:
            # Saved runs can predate the catalogue guard. Screen those questions once
            # against the uploaded copy while leaving the original run archive intact.
            saved = _read_json(job.output / "agent.json") or {}
            try:
                if "csv_lookup" in saved.get("tool_ids", []):
                    definition = AgentDefinition.model_validate(saved)
                    docs = (job.output / definition.docs_path).resolve()
                    if not docs.is_relative_to(job.output.resolve()):
                        raise ValueError("The saved sources are outside the run folder.")
                    registry = ToolRegistry(
                        load_corpus(
                            docs,
                            definition.retrieval.chunk_words,
                            definition.retrieval.overlap_words,
                        ),
                        definition.tool_ids,
                    )
                    initial = [
                        item
                        for item in initial
                        if not unverified_rental_price_request(item["question"], registry)
                    ]
                    job.additional_suggestions = [
                        item
                        for item in job.additional_suggestions
                        if not unverified_rental_price_request(item["question"], registry)
                    ]
            except (OSError, ValueError):
                initial = []
                job.additional_suggestions = []
        job.initial_suggestions = initial
    questions = [*job.initial_suggestions, *job.additional_suggestions]
    return {
        "suggested_questions": questions,
        "can_refill_suggestions": (
            len(questions) < MAX_SUGGESTION_RESERVE
            and job.suggestion_refills < MAX_SUGGESTION_REFILLS
        ),
    }


def create_app() -> FastAPI:
    provider = os.environ.get("FORGEAI_PROVIDER", "ollama").strip().lower()
    if provider not in {"ollama", "cloudflare"}:
        raise ValueError("FORGEAI_PROVIDER must be ollama or cloudflare.")
    try:
        budget_seconds = float(
            os.environ.get("FORGEAI_BUILD_BUDGET_SECONDS", BuildOptions().budget_seconds)
        )
    except ValueError as error:
        raise ValueError("FORGEAI_BUILD_BUDGET_SECONDS must be a positive number.") from error
    if not isfinite(budget_seconds) or budget_seconds <= 0:
        raise ValueError("FORGEAI_BUILD_BUDGET_SECONDS must be a positive number.")
    reviewer_token = os.environ.get("FORGEAI_REVIEWER_TOKEN", "").strip()
    google_client_id = os.environ.get("FORGEAI_GOOGLE_CLIENT_ID", "").strip()
    auth = WebAuth(
        reviewer_token,
        google_client_id,
        os.environ.get("FORGEAI_GOOGLE_ORIGIN", "").strip(),
    )
    origins = [
        origin.strip().rstrip("/")
        for origin in os.environ.get("FORGEAI_WEB_ORIGIN", "").split(",")
        if origin.strip()
    ]
    jobs: dict[str, Job] = {}
    jobs_lock = Lock()
    inference_lock = Lock()
    suggestion_lock = Lock() if provider == "cloudflare" else inference_lock
    google_usage: dict[str, deque[tuple[float, str]]] = {
        action: deque() for action in GOOGLE_INFERENCE_LIMITS
    }

    def configured_model():
        if provider == "cloudflare":
            return CloudflareModel.from_environment()
        return OllamaModel()

    def prune_jobs() -> None:
        now = time.monotonic()
        with jobs_lock:
            expired = [
                key
                for key, job in jobs.items()
                if job.finished_at is not None
                and not job.being_revised
                and now - job.finished_at >= JOB_TTL_SECONDS
            ]
            for key in expired:
                shutil.rmtree(jobs.pop(key).home, ignore_errors=True)

    async def cleanup_expired() -> None:
        while True:
            await asyncio.sleep(60)
            await asyncio.to_thread(prune_jobs)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        with TemporaryDirectory(prefix="forgeai-web-") as workspace:
            application.state.workspace = Path(workspace)
            executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="forgeai-build")
            application.state.executor = executor
            cleanup = asyncio.create_task(cleanup_expired())
            try:
                yield
            finally:
                cleanup.cancel()
                with suppress(asyncio.CancelledError):
                    await cleanup
                await asyncio.to_thread(executor.shutdown, wait=True)
                jobs.clear()

    def authenticate(request: Request, authorization: str = Header(default="")) -> Principal:
        return auth.authenticate(authorization, request)

    def job_for(job_id: str, principal: Principal) -> Job:
        job = jobs.get(job_id)
        if job is None or job.owner != principal.workspace_id:
            raise HTTPException(404, "The run was not found or has expired.")
        return job

    def admit_google_use(principal: Principal, action: str) -> None:
        """Count Google-hosted inference under the same lock as job updates."""
        if not principal.is_google:
            return
        window, account_cap, service_cap, interval = GOOGLE_INFERENCE_LIMITS[action]
        now = time.monotonic()
        recent = google_usage[action]
        while recent and now - recent[0][0] >= window:
            recent.popleft()
        account_uses = [when for when, owner in recent if owner == principal.workspace_id]
        blocked = None
        if len(account_uses) >= account_cap:
            blocked = account_uses[0], "This account"
        elif len(recent) >= service_cap:
            blocked = recent[0][0], "The hosted app"
        if blocked is not None:
            first_use, subject = blocked
            raise HTTPException(
                429,
                f"{subject} reached its hosted {action} limit. Try again within {interval}.",
                headers={"Retry-After": str(max(1, int(first_use + window - now) + 1))},
            )
        recent.append((now, principal.workspace_id))

    def run_job(
        job: Job, brief: str, docs: Path, model, options: BuildOptions, parent: Job | None
    ) -> None:
        def progress(message: str) -> None:
            with jobs_lock:
                job.events.append(message[:500])

        result = None
        error_message = None
        try:
            if parent is None:
                built = build_run(
                    brief, docs, job.output, model, options=options, progress=progress
                )
                result = {"status": built.status, "stop_reason": built.stop_reason}
            else:
                result = regression(
                    parent.output,
                    docs,
                    job.output,
                    options=options,
                    model=model,
                    progress=progress,
                    review_update=True,
                )
            _write_archive(job)
        except ModelError as error:
            error_message = str(error)
        except Exception:
            LOGGER.exception("ForgeAI browser build failed")
            error_message = "The build stopped unexpectedly. Check the server log and retry."
        finally:
            shutil.rmtree(docs, ignore_errors=True)
            with jobs_lock:
                job.status = "failed" if error_message else "completed"
                job.error = error_message
                if result is not None:
                    job.run_status = result["status"]
                    job.stop_reason = result["stop_reason"]
                job.finished_at = time.monotonic()
                if parent is not None:
                    parent.being_revised = False
            inference_lock.release()

    application = FastAPI(title="ForgeAI", lifespan=lifespan)
    auth.include_routes(application)
    if origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST"],
            allow_headers=[
                "Authorization",
                "Content-Type",
                "X-ForgeAI-Workspace",
                "X-ForgeAI-Submission",
            ],
            expose_headers=["Retry-After"],
        )

    @application.get("/api/health")
    def health() -> dict:
        return {
            "status": "ok",
            "provider": provider,
            "reviewer_token_required": bool(reviewer_token),
            **({"google_client_id": google_client_id} if google_client_id else {}),
        }

    async def start_browser_job(
        request: Request, principal: Principal, parent_id: str | None = None
    ) -> dict:
        prune_jobs()
        submission = request.headers.get("X-ForgeAI-Submission")
        if submission is not None:
            if not re.fullmatch(r"[a-zA-Z0-9-]{16,64}", submission):
                raise HTTPException(422, "The upload identifier is invalid.")
            with jobs_lock:
                for job_id, job in jobs.items():
                    if (
                        job.owner == principal.workspace_id
                        and job.submission_id == submission
                        and job.parent_id == parent_id
                    ):
                        return {"id": job_id, "status": job.status}

        if not inference_lock.acquire(blocking=False):
            raise HTTPException(409, "The server is busy with another build or chat request.")
        job_id = secrets.token_urlsafe(24)
        home = application.state.workspace / job_id
        docs = home / "inputs"
        started = False
        parent = None
        try:
            with jobs_lock:
                if parent_id is not None:
                    prior = job_for(parent_id, principal)
                    if not prior.can_revise:
                        raise HTTPException(
                            409,
                            "An agent with a completed evaluation is needed to test revised sources.",
                        )
                    parent = prior
                    parent.being_revised = True
                if len(jobs) >= MAX_JOBS:
                    raise HTTPException(
                        429, "The server has too many recent runs. Try again later."
                    )
            docs.mkdir(parents=True)
            brief, options = await _save_inputs(request, docs, revision=parent is not None)
            if parent is not None:
                await run_in_threadpool(_keep_prior_sources, parent.output / "sources", docs)
            options = replace(options, budget_seconds=budget_seconds)
            try:
                model = configured_model()
            except ModelError as error:
                raise HTTPException(503, str(error)) from error
            job = Job(
                home,
                owner=principal.workspace_id,
                started_at=time.monotonic(),
                submission_id=submission,
                parent_id=parent_id,
            )
            job.events.append(
                "Revised sources accepted." if parent is not None else "Inputs accepted."
            )
            with jobs_lock:
                admit_google_use(principal, "build")
                jobs[job_id] = job
                try:
                    application.state.executor.submit(
                        run_job, job, brief, docs, model, options, parent
                    )
                except RuntimeError:
                    if principal.is_google:
                        google_usage["build"].pop()
                    raise
            started = True
            return {"id": job_id, "status": "running"}
        finally:
            if not started:
                with jobs_lock:
                    jobs.pop(job_id, None)
                    if parent is not None:
                        parent.being_revised = False
                shutil.rmtree(home, ignore_errors=True)
                inference_lock.release()

    @application.post("/api/jobs", status_code=202)
    async def start_job(request: Request, principal: Principal = Depends(authenticate)) -> dict:
        return await start_browser_job(request, principal)

    @application.post("/api/jobs/{job_id}/revisions", status_code=202)
    async def start_revision(
        job_id: str, request: Request, principal: Principal = Depends(authenticate)
    ) -> dict:
        return await start_browser_job(request, principal, job_id)

    @application.get("/api/jobs/{job_id}")
    def job_status(
        job_id: str, response: Response, principal: Principal = Depends(authenticate)
    ) -> dict:
        response.headers["Cache-Control"] = "no-store"
        prune_jobs()
        with jobs_lock:
            job = job_for(job_id, principal)
            result = {
                "id": job_id,
                "status": job.status,
                "events": list(job.events),
                "error": job.error,
                "document_readiness": _read_json(job.output / "document-readiness.json"),
            }
            if (elapsed := job.elapsed_seconds) is not None:
                result["elapsed_seconds"] = elapsed
            if job.status == "completed":
                result.update(
                    run_status=job.run_status,
                    stop_reason=job.stop_reason,
                    has_agent=(job.output / "agent.json").is_file(),
                    can_download=job.archive.is_file(),
                    requirements=_read_json(job.output / "requirements.json"),
                    report=_read_json(job.output / "report.json"),
                    scorecards=_read_json(job.output / "scorecards.json"),
                    case_expectations=_case_expectations(job.output),
                    can_revise=job.can_revise,
                    revision=_read_json(job.output / "regression.json"),
                    **_suggestion_state(job),
                )
            return result

    @application.get("/api/jobs/{job_id}/source-preview")
    def source_preview(
        job_id: str,
        source_id: str,
        response: Response,
        principal: Principal = Depends(authenticate),
    ) -> dict:
        response.headers["Cache-Control"] = "no-store"
        prune_jobs()
        with jobs_lock:
            job = job_for(job_id, principal)
            if job.status != "completed":
                raise HTTPException(409, "Source previews are available after the build.")
            requirements = _read_json(job.output / "requirements.json") or {}
            source = next(
                (item for item in requirements.get("sources", []) if item.get("id") == source_id),
                None,
            )
            if source is None:
                raise HTTPException(404, "That source is not indexed for this agent.")
            root = (job.output / "sources").resolve()
            path = (root / source["path"]).resolve()
            if (
                not root.is_relative_to(job.output.resolve())
                or not path.is_relative_to(root)
                or not path.is_file()
            ):
                raise HTTPException(422, "The source file is unavailable for preview.")
        try:
            return read_source_preview(path)
        except (OSError, ValueError) as error:
            raise HTTPException(422, "An excerpt could not be opened for this file.") from error

    snapshot_secret = os.environ.get("FORGEAI_SNAPSHOT_SECRET", "").strip()
    if not snapshot_secret and provider == "cloudflare":
        snapshot_secret = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    snapshot_restore_lock = Lock()

    def snapshot_key(principal: Principal) -> bytes:
        try:
            key = signing_key(snapshot_secret)
            if principal.is_google:
                return hmac.digest(
                    key, b"forgeai-snapshot-owner-v1:" + principal.workspace_id.encode(), "sha256"
                )
            return key
        except OSError as error:
            LOGGER.exception("ForgeAI's snapshot signing key is unavailable")
            raise HTTPException(503, "The server cannot save or open agents right now.") from error

    @application.get("/api/jobs/{job_id}/snapshot")
    def save_agent(job_id: str, principal: Principal = Depends(authenticate)) -> Response:
        prune_jobs()
        with jobs_lock:
            job = job_for(job_id, principal)
            if job.status != "completed" or not (job.output / "agent.json").is_file():
                raise HTTPException(409, "This run has no generated agent to save.")
            if not job.archive.is_file():
                raise HTTPException(413, "This run is too large to save in this browser.")
            metadata = SnapshotMetadata(
                id=job_id,
                run_status=job.run_status,
                stop_reason=job.stop_reason,
                events=list(job.events),
                elapsed_seconds=job.elapsed_seconds,
                additional_suggestions=job.additional_suggestions,
                suggestion_refills=job.suggestion_refills,
            )
            archive = job.archive.read_bytes()
        try:
            snapshot = make_snapshot(metadata, archive, snapshot_key(principal))
        except ValueError as error:
            raise HTTPException(413, str(error)) from error
        return Response(
            snapshot, media_type="application/octet-stream", headers={"Cache-Control": "no-store"}
        )

    def restore_snapshot(body: bytearray, principal: Principal) -> dict:
        try:
            metadata, archive = read_snapshot(body, snapshot_key(principal))
        except ValueError as error:
            raise HTTPException(
                422, "The saved agent is invalid or belongs to a different workspace or deployment."
            ) from error
        prune_jobs()
        with jobs_lock:
            if metadata.id in jobs:
                running = job_for(metadata.id, principal)
                return {"id": metadata.id, "status": running.status, "restored": False}
            if len(jobs) >= MAX_JOBS:
                raise HTTPException(429, "The server has too many recent runs. Try again later.")

        workspace = application.state.workspace
        home = workspace / metadata.id
        with TemporaryDirectory(prefix="restore-", dir=workspace) as staged:
            incoming = Job(Path(staged))
            incoming.archive.write_bytes(archive)
            try:
                unpack_snapshot(incoming.archive, incoming.output)
            except ValueError as error:
                raise HTTPException(
                    422, "The saved agent's artifacts could not be opened."
                ) from error
            with jobs_lock:
                if metadata.id in jobs:
                    running = job_for(metadata.id, principal)
                    return {"id": metadata.id, "status": running.status, "restored": False}
                if len(jobs) >= MAX_JOBS:
                    raise HTTPException(
                        429, "The server has too many recent runs. Try again later."
                    )
                incoming.home.replace(home)
                jobs[metadata.id] = Job(
                    home,
                    status="completed",
                    events=deque(metadata.events, maxlen=60),
                    finished_at=time.monotonic(),
                    restored_elapsed_seconds=metadata.elapsed_seconds,
                    run_status=metadata.run_status,
                    stop_reason=metadata.stop_reason,
                    additional_suggestions=[
                        item.model_dump(mode="json") for item in metadata.additional_suggestions
                    ],
                    suggestion_refills=metadata.suggestion_refills,
                    owner=principal.workspace_id,
                )
        return {"id": metadata.id, "status": "completed", "restored": True}

    @application.post("/api/jobs/restore")
    async def open_saved_agent(
        request: Request, principal: Principal = Depends(authenticate)
    ) -> dict:
        if request.headers.get("content-type", "").split(";", 1)[0] != "application/octet-stream":
            raise HTTPException(415, "Open a saved ForgeAI agent snapshot.")
        if not snapshot_restore_lock.acquire(blocking=False):
            raise HTTPException(409, "Another saved agent is opening. Try again shortly.")
        try:
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > MAX_SNAPSHOT_BYTES:
                    raise HTTPException(413, "The saved agent exceeds the browser snapshot limit.")
                body.extend(chunk)
            return await run_in_threadpool(restore_snapshot, body, principal)
        finally:
            snapshot_restore_lock.release()

    @application.post("/api/jobs/{job_id}/suggestions")
    def refill_suggestions(
        job_id: str, payload: SuggestionRefill, principal: Principal = Depends(authenticate)
    ) -> dict:
        prune_jobs()
        if not suggestion_lock.acquire(blocking=False):
            raise HTTPException(409, "Suggested questions are busy. Try again shortly.")
        try:
            with jobs_lock:
                job = job_for(job_id, principal)
                definition = job.output / "agent.json"
                if job.status != "completed" or not definition.is_file():
                    raise HTTPException(409, "This run has no generated agent to chat with.")
                state = _suggestion_state(job)
                previous = tuple(item["question"] for item in state["suggested_questions"])
                if (
                    not state["can_refill_suggestions"]
                    or len(set(previous) - set(payload.used)) >= SUGGESTION_RESERVE_TARGET
                ):
                    return state
                admit_google_use(principal, "chat")
                job.suggestion_refills += 1

            try:
                budget = RunBudget(SUGGESTION_REFILL_SECONDS, SUGGESTION_REFILL_TOKENS)
                model = configured_model().with_budget(budget)
                runtime = load_runtime(definition, model=model)
                corpus = load_corpus(job.output / runtime.definition.docs_path)
                requirements = Requirements.model_validate_json(
                    (job.output / "requirements.json").read_bytes()
                )
                saved_suite = _read_json(job.output / "evals.json") or _read_json(
                    job.output / "partial-evals.json"
                )
                suite = EvalSuite.model_validate(saved_suite) if saved_suite is not None else None
                more = generate_suggested_questions(
                    requirements,
                    corpus,
                    runtime,
                    model,
                    budget,
                    excluded_questions=[case.question for case in suite.cases] if suite else [],
                    previous_suggestions=previous,
                )
            except (BudgetExceeded, ModelError, OSError, ValueError):
                more = []
            with jobs_lock:
                job_for(job_id, principal)
                room = MAX_SUGGESTION_RESERVE - len(previous)
                job.additional_suggestions.extend(
                    item.model_dump(mode="json") for item in more[:room]
                )
                return _suggestion_state(job)
        finally:
            suggestion_lock.release()

    @application.get("/api/jobs/{job_id}/download")
    def download(job_id: str, principal: Principal = Depends(authenticate)) -> Response:
        prune_jobs()
        with jobs_lock:
            job = job_for(job_id, principal)
            if job.status != "completed" or not job.archive.is_file():
                raise HTTPException(404, "No downloadable artifacts are available for this run.")
            archive = job.archive.read_bytes()
        return Response(
            archive,
            media_type="application/zip",
            headers={
                "Cache-Control": "no-store",
                "Content-Disposition": f'attachment; filename="forgeai-{job_id[:8]}.zip"',
            },
        )

    @application.post("/api/jobs/{job_id}/chat")
    def chat(job_id: str, payload: Question, principal: Principal = Depends(authenticate)) -> dict:
        question = payload.question.strip()
        if not question:
            raise HTTPException(422, "Enter a question.")
        prune_jobs()
        if not inference_lock.acquire(blocking=False):
            raise HTTPException(409, "The server is busy with another build or chat request.",
                                headers={"Retry-After": "1"})
        try:
            with jobs_lock:
                job = job_for(job_id, principal)
                definition = job.output / "agent.json"
                if job.status != "completed" or not definition.is_file():
                    raise HTTPException(409, "This run has no generated agent to chat with.")
                follow_up = job.clarifications.get(payload.clarification_id or "")
                admit_google_use(principal, "chat")
                runtime = load_runtime(definition, model=configured_model())
            if follow_up is not None:
                question = follow_up.resolve(question) or question
            answer, trace = runtime.answer_with_trace(question)
            reply = {
                "status": answer.status,
                "text": answer.text,
                "citations": chat_sources(answer.citations, trace),
            }
            if trace.follow_up is not None:
                clarification_id = secrets.token_urlsafe(16)
                with jobs_lock:
                    if len(job.clarifications) >= MAX_PENDING_CLARIFICATIONS:
                        del job.clarifications[next(iter(job.clarifications))]
                    job.clarifications[clarification_id] = trace.follow_up
                reply["clarification_id"] = clarification_id
                reply["clarification_options"] = list(trace.follow_up.options)
            return reply
        except ModelError as error:
            raise HTTPException(503, str(error)) from error
        finally:
            inference_lock.release()

    if os.environ.get("FORGEAI_SERVE_WEB", "").strip().lower() == "true":
        web_dist = Path("web/dist").resolve()
        index = web_dist / "index.html"
        assets = web_dist / "assets"
        if not index.is_file() or not assets.is_dir():
            raise RuntimeError("Build web/dist before enabling FORGEAI_SERVE_WEB.")

        @application.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
        def web_index() -> FileResponse:
            return FileResponse(index)

        application.mount("/assets", StaticFiles(directory=assets), name="web-assets")

    return application


app = create_app()
