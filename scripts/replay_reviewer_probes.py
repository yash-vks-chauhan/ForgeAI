"""Replay sealed questions and verify the resulting evidence without scoring answer semantics."""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
from collections import Counter
from datetime import UTC, datetime
from hashlib import sha256
from importlib.resources import files
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic
from typing import Literal

from pydantic import BaseModel, ValidationError

from forgeai.contracts import AgentDefinition, ChatResponse, NonEmpty
from forgeai.factory import source_manifest
from forgeai.model import ModelError, OllamaModel, prompt_hashes
from forgeai.pipeline import load_runtime
from forgeai.runtime import AgentRuntime, AnswerTrace
from forgeai.tools import ToolError


class Probe(BaseModel):
    id: NonEmpty
    question: str


class Verdict(BaseModel):
    id: NonEmpty
    outcome: Literal["pass", "fail", "unscored"]
    reason: NonEmpty


class Review(BaseModel):
    reviewer: NonEmpty
    results_sha256: str
    probes_sha256: str
    verdicts: list[Verdict]


def _digest(raw: bytes) -> str:
    return sha256(raw).hexdigest()


def _probes(raw: bytes) -> list[Probe]:
    records = json.loads(raw)
    if not isinstance(records, list) or not records:
        raise ValueError("The probe file must contain a nonempty list.")
    probes = [Probe.model_validate(record) for record in records]
    if any(not probe.question.strip() for probe in probes):
        raise ValueError("Probe questions must contain text.")
    if len({probe.id for probe in probes}) != len(probes):
        raise ValueError("Probe IDs must be unique.")
    return probes


def _sources(runtime: AgentRuntime) -> list[dict]:
    return [source.model_dump(mode="json") for source in source_manifest(runtime.corpus)]


def _code_fingerprint() -> dict[str, str]:
    package = Path(str(files("forgeai")))
    return {
        path.relative_to(package).as_posix(): _digest(path.read_bytes())
        for path in sorted([*package.rglob("*.py"), *(package / "prompts").glob("*.md")])
    }


def _checkpoint(path: Path, report: dict) -> None:
    # Polling readers see either the previous or the next complete JSON record.
    stream = NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False)
    pending = Path(stream.name)
    try:
        with stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def replay(args: argparse.Namespace) -> int:
    raw_probes = args.probes.read_bytes()
    probes = _probes(raw_probes)
    agent_raw = args.agent.read_bytes()
    agent = AgentDefinition.model_validate_json(agent_raw)
    if agent.model_id.startswith("@cf/"):
        raise ValueError("This replay command requires a saved agent configured for local Ollama.")
    runtime = load_runtime(args.agent, model=OllamaModel(agent.model_id))
    fingerprint = _code_fingerprint()
    prompts = prompt_hashes()
    report = {
        "schema_version": 1,
        "started_at": datetime.now(UTC).isoformat(),
        "completed": 0,
        "results": [],
        "provenance": {
            "agent_sha256": _digest(agent_raw),
            "probes_sha256": _digest(raw_probes),
            "sources": _sources(runtime),
            "runtime_files_sha256": fingerprint,
            "prompts_sha256": prompts,
            "python_version": platform.python_version(),
            "model_id": agent.model_id,
            "provider": runtime.model.provider,
        },
    }
    with args.out.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")

    start = monotonic()
    for probe in probes:
        began = monotonic()
        trace = AnswerTrace()
        result = {"id": probe.id, "question": probe.question}
        try:
            # The runtime receives a question per call. The answer key never enters its inputs.
            response, trace = runtime.answer_with_trace(probe.question, trace=trace)
            result["response"] = response.model_dump(mode="json")
            label = response.status
        except (ModelError, ToolError, ValidationError) as error:
            result["error"] = {"type": type(error).__name__, "message": str(error)}
            label = "error"
        result["trace"] = trace.model_dump(mode="json")
        result["elapsed_seconds"] = round(monotonic() - began, 3)
        report["results"].append(result)
        report["completed"] = len(report["results"])
        report["elapsed_seconds"] = round(monotonic() - start, 3)
        _checkpoint(args.out, report)
        print(f"{probe.id} {label} ({result['elapsed_seconds']:.3f}s)", flush=True)

    try:
        changed = (
            _code_fingerprint() != fingerprint
            or _digest(args.agent.read_bytes()) != report["provenance"]["agent_sha256"]
            or _sources(load_runtime(args.agent, model=runtime.model))
            != report["provenance"]["sources"]
            or _digest(args.probes.read_bytes()) != report["provenance"]["probes_sha256"]
        )
    except (OSError, ValueError):
        changed = True
    report["finished_at"] = datetime.now(UTC).isoformat()
    report["inputs_changed_during_replay"] = changed
    _checkpoint(args.out, report)
    return 2 if changed or any("error" in row for row in report["results"]) else 0


def _verify_trace(runtime: AgentRuntime, response: ChatResponse, trace: AnswerTrace) -> dict:
    chunks = {
        chunk.id: chunk for chunk in (*runtime.corpus.chunks, *runtime.corpus.governed_chunks)
    }
    source_paths = {document.id: document.path for document in runtime.corpus.documents}
    if not set(trace.retrieved_chunk_ids) <= chunks.keys():
        raise ValueError("Trace refers to a retrieved chunk outside the saved corpus.")

    refs = {}
    for evidence in trace.evidence:
        chunk = chunks.get(evidence.chunk_id)
        if chunk is None or (
            evidence.document_id,
            evidence.source_path,
            evidence.locator,
            evidence.text,
        ) != (chunk.document_id, source_paths[chunk.document_id], str(chunk.locator), chunk.text):
            raise ValueError(f"Trace evidence differs from the saved chunk {evidence.chunk_id}.")
        if chunk.id in refs:
            raise ValueError(f"Trace repeats evidence chunk {chunk.id}.")
        refs[chunk.id] = evidence.source_path

    tool_refs = set()
    for result in trace.tool_results:
        if result.tool_id not in runtime.definition.tool_ids:
            raise ValueError(f"Trace used an undeclared tool {result.tool_id}.")
        for reference in result.citations:
            if reference == f"tool:{result.tool_id}":
                tool_refs.add(reference)
            elif reference not in refs:
                raise ValueError(f"Tool citation {reference} has no matching source evidence.")

    if not set(response.citations) <= refs.keys() | tool_refs:
        raise ValueError("A delivered citation has no matching source or tool evidence.")
    if response.status == "answer" and not response.citations:
        raise ValueError("A delivered answer has no citations.")
    return {
        "status": response.status,
        "cited_sources": sorted(
            {refs[reference] for reference in response.citations if reference in refs}
        ),
        "trace_sources": sorted(set(refs.values())),
    }


def verify(args: argparse.Namespace) -> int:
    raw_probes = args.probes.read_bytes()
    probes = _probes(raw_probes)
    raw_results = args.results.read_bytes()
    report = json.loads(raw_results)
    if not isinstance(report, dict):
        raise ValueError("The results file must contain a JSON object.")
    rows = report.get("results")
    identities = [(probe.id, probe.question) for probe in probes]
    if (
        not isinstance(rows, list)
        or any(not isinstance(row, dict) for row in rows)
        or report.get("completed") != len(probes)
        or [(row.get("id"), row.get("question")) for row in rows] != identities
    ):
        raise ValueError("The results do not cover the exact original questions in order.")

    # Instantiating the client leaves verification offline, even for a hosted agent definition.
    runtime = load_runtime(args.agent, model=OllamaModel())
    provenance = report.get("provenance")
    if "schema_version" in report and (
        report["schema_version"] != 1 or not isinstance(provenance, dict)
    ):
        raise ValueError("The results have an unsupported schema or missing provenance.")
    if provenance is not None and (
        not isinstance(provenance, dict)
        or report.get("inputs_changed_during_replay") is not False
        or provenance.get("agent_sha256") != _digest(args.agent.read_bytes())
        or provenance.get("probes_sha256") != _digest(raw_probes)
        or provenance.get("sources") != _sources(runtime)
    ):
        raise ValueError("The results do not match the frozen agent, rubric and source snapshots.")

    checks = []
    for row in rows:
        if "error" in row:
            checks.append({"id": row["id"], "status": "error", "error": row["error"]})
            continue
        try:
            evidence_check = _verify_trace(
                runtime,
                ChatResponse.model_validate(row["response"]),
                AnswerTrace.model_validate(row["trace"]),
            )
        except ValueError as error:
            raise ValueError(f"Probe {row['id']}: {error}") from error
        checks.append({"id": row["id"], **evidence_check})

    summary = {
        "results_sha256": _digest(raw_results),
        "probes_sha256": _digest(raw_probes),
        "provenance_bound_to_inputs": provenance is not None,
        "checks": checks,
        "review": None,
    }
    any_errors = any(check["status"] == "error" for check in checks)
    if args.review is not None:
        review = Review.model_validate_json(args.review.read_bytes())
        verdicts = {verdict.id: verdict for verdict in review.verdicts}
        if (
            review.results_sha256 != summary["results_sha256"]
            or review.probes_sha256 != summary["probes_sha256"]
            or len(verdicts) != len(review.verdicts)
            or verdicts.keys() != {probe.id for probe in probes}
        ):
            raise ValueError("The independent review must bind every probe to these exact results.")
        if any(
            check["status"] == "error" and verdicts[check["id"]].outcome == "pass"
            for check in checks
        ):
            raise ValueError("An errored probe cannot receive a passing verdict.")
        outcomes = Counter(verdict.outcome for verdict in review.verdicts)
        summary["review"] = {
            "reviewer": review.reviewer,
            "passed": outcomes["pass"],
            "failed": outcomes["fail"],
            "unscored": outcomes["unscored"],
        }
        any_errors = any_errors or outcomes["pass"] != len(probes)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 2 if any_errors else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    replay_parser = commands.add_parser("replay", help="Run each question using the saved agent")
    verify_parser = commands.add_parser("verify", help="Check coverage and source evidence offline")
    for command in (replay_parser, verify_parser):
        command.add_argument("--agent", type=Path, required=True)
        command.add_argument("--probes", type=Path, required=True)
    replay_parser.add_argument("--out", type=Path, required=True)
    verify_parser.add_argument("--results", type=Path, required=True)
    verify_parser.add_argument(
        "--review", type=Path, help="Independent review of this exact replay"
    )
    replay_parser.set_defaults(handler=replay)
    verify_parser.set_defaults(handler=verify)
    args = parser.parse_args()
    try:
        return args.handler(args)
    except (OSError, TypeError, KeyError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
