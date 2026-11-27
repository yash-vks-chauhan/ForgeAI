"""Local build, chat, and hosted-model smoke probe commands."""

import argparse
import json
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

from forgeai.comparisons import compare_baseline, regression
from forgeai.contracts import ChatResponse, Requirements
from forgeai.model import DEFAULT_MODEL, CloudflareModel, ModelError, OllamaModel
from forgeai.pipeline import BuildOptions, build_run, load_runtime


def _options(args: argparse.Namespace) -> BuildOptions:
    return BuildOptions(
        tournament=getattr(args, "tournament", False),
        budget_seconds=args.budget_seconds,
        token_budget=args.token_budget,
    )


def _progress(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _review(requirements: Requirements) -> Requirements | None:
    print(requirements.model_dump_json(indent=2), file=sys.stderr)
    while True:
        try:
            response = (
                input("Requirements ready. [Enter] Approve, [e] Edit, [q] Cancel: ").lower().strip()
            )
        except EOFError:
            return None
        if response == "":
            return requirements
        if response == "q":
            return None
        if response == "e":
            if not sys.stdin.isatty():
                raise ValueError("Editing requirements requires an interactive terminal.")
            editor = shlex.split(os.environ.get("EDITOR") or "vi")
            with tempfile.TemporaryDirectory(prefix="forgeai-review-") as temporary:
                path = Path(temporary) / "requirements.json"
                path.write_text(requirements.model_dump_json(indent=2) + "\n", encoding="utf-8")
                completed = subprocess.run([*editor, str(path)], check=False)
                if completed.returncode:
                    raise ValueError("The requirements editor exited unsuccessfully.")
                return Requirements.model_validate_json(path.read_text(encoding="utf-8"))


def _build(args: argparse.Namespace) -> int:
    model = (
        CloudflareModel.from_environment()
        if args.provider == "cloudflare"
        else OllamaModel(args.model)
    )
    result = build_run(
        args.brief.read_text(encoding="utf-8"),
        args.docs,
        args.out,
        model,
        options=_options(args),
        progress=_progress,
        ask=None if args.unattended else input,
        checkpoint=_review if args.review_requirements else None,
        reuse_evals=args.reuse_evals,
    )
    print(f"Report: {result.path / 'report.md'}")
    readiness = result.path / "document-readiness.json"
    if readiness.is_file():
        print(f"Document readiness: {readiness}")
    if (result.path / "agent.json").exists():
        print(f"Agent: {result.path / 'agent.json'}")
    if result.report["score"] is not None:
        score = result.report["score"]
        print(f"Passed {score['passed']}/{score['total']}. Stop reason: {result.stop_reason}.")
        if (tools := score.get("tool_score")) and tools["total"]:
            print(f"Passed {tools['passed']}/{tools['total']} tool behavior cases.")
    elif result.report["error"]:
        print(result.report["error"], file=sys.stderr)
    return 0 if result.status == "completed" else 2


def _chat(args: argparse.Namespace) -> int:
    model = OllamaModel(args.model) if args.model else None
    runtime = load_runtime(args.definition, model=model)
    follow_up = None

    def respond(question: str) -> None:
        nonlocal follow_up
        if not question.strip():
            raise ValueError("The question is empty.")
        if follow_up is not None:
            question = follow_up.resolve(question) or question
        answer, trace = runtime.answer_with_trace(question)
        follow_up = trace.follow_up
        if args.json_output:
            print(answer.model_dump_json())
        else:
            print(answer.text)
            if answer.citations:
                citations = {
                    item.chunk_id: f"{item.source_path}, {item.locator}" for item in trace.evidence
                }
                print("Sources:")
                for citation in answer.citations:
                    print(f"  - {citations.get(citation, citation)}")

    if args.question is not None:
        respond(args.question)
    else:
        print("Enter a question or /quit.")
        while True:
            try:
                question = input("> ").strip()
            except EOFError:
                break
            if question == "/quit":
                break
            if question:
                respond(question)
    return 0


def _probe_hosted(_args: argparse.Namespace) -> int:
    model = CloudflareModel.from_environment()
    evidence = "[R1] Demo keycards last 21 days. [R2] Demo guest badges last 2 days."
    cases = [
        ("How many days do keycards last?", "answer"),
        ("How much do replacements cost?", "refuse"),
        ("How long does it last?", "clarify"),
    ]
    system = (
        "Use only the supplied fictional evidence. Answer a supported question and cite exact "
        "evidence IDs. Refuse if the requested fact is absent and use no citations. "
        "Each request is standalone: a bare pronoun like 'it' does not identify any object. "
        "If multiple items fit the question with different answers, set status to clarify "
        "and ask the user which item they mean before giving any facts. "
        "For example, if a day pass lasts 1 day and a weekly pass lasts 7 days, "
        "'When does it expire?' requires 'Do you have a day pass or a weekly pass?'"
    )
    results = []
    for question, expected in cases:
        raw_result = model.generate(
            ChatResponse, system=system, user=f"{evidence}\nQuestion: {question}"
        )
        result = raw_result.for_output()
        passed = result.status == expected
        if expected == "answer":
            passed = passed and "R1" in result.citations and "21" in result.text
        elif expected == "refuse":
            passed = passed and not result.citations
        else:
            passed = passed and "?" in result.text
        results.append(
            {
                "question": question,
                "expected": expected,
                "passed": passed,
                "response": result.model_dump(),
                "removed_refusal_citations": raw_result.citations if result != raw_result else [],
            }
        )
    print(json.dumps({"model_id": model.model_id, "cases": results}, indent=2))
    return 0 if all(case["passed"] for case in results) else 2


def _compare(args: argparse.Namespace) -> int:
    report = compare_baseline(
        args.run,
        args.prompt,
        args.out,
        options=_options(args),
        model=OllamaModel(args.model) if args.model else None,
        progress=_progress,
    )
    print(f"Comparison: {args.out / 'comparison.json'}")
    return 0 if report["status"] == "completed" else 2


def _regress(args: argparse.Namespace) -> int:
    report = regression(
        args.run,
        args.docs,
        args.out,
        options=_options(args),
        model=OllamaModel(args.model) if args.model else None,
        progress=_progress,
    )
    print(f"Regression: {args.out / 'regression.json'}")
    return 0 if report["status"] == "completed" else 2


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    uvicorn.run("forgeai.api:app", host=args.host, port=args.port)
    return 0


def _budget_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--budget-seconds", default=900, type=float)
    parser.add_argument("--token-budget", default=300_000, type=int)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="forgeai")
    commands = parser.add_subparsers(required=True)

    build = commands.add_parser("build", help="Build, test, and improve an agent.")
    build.add_argument("--brief", required=True, type=Path)
    build.add_argument("--docs", required=True, type=Path)
    build.add_argument("--out", required=True, type=Path)
    build.add_argument("--model", default=DEFAULT_MODEL)
    build.add_argument("--provider", choices=("ollama", "cloudflare"), default="ollama")
    intake = build.add_mutually_exclusive_group()
    intake.add_argument("--unattended", action="store_true")
    intake.add_argument("--review-requirements", action="store_true")
    build.add_argument("--tournament", action="store_true")
    build.add_argument("--reuse-evals", type=Path, help="Reuse a verified suite from a prior run.")
    _budget_arguments(build)
    build.set_defaults(handler=_build)

    chat = commands.add_parser("chat", help="Chat with a generated definition.")
    chat.add_argument("--definition", required=True, type=Path)
    chat.add_argument(
        "--model", help="Override the saved inference model with a local Ollama model."
    )
    chat.add_argument("--question")
    chat.add_argument("--json", dest="json_output", action="store_true")
    chat.set_defaults(handler=_chat)

    compare = commands.add_parser("compare-baseline", help="Score a supplied prompt against a run.")
    compare.add_argument("--run", required=True, type=Path)
    compare.add_argument("--prompt", required=True, type=Path)
    compare.add_argument("--out", required=True, type=Path)
    compare.add_argument(
        "--model", help="Run both comparison agents using this local Ollama model."
    )
    _budget_arguments(compare)
    compare.set_defaults(handler=_compare)

    regress = commands.add_parser(
        "regression", help="Build with updated documents and frozen cases."
    )
    regress.add_argument("--run", required=True, type=Path)
    regress.add_argument("--docs", required=True, type=Path)
    regress.add_argument("--out", required=True, type=Path)
    regress.add_argument("--model", help="Replay the run using this local Ollama model.")
    _budget_arguments(regress)
    regress.set_defaults(handler=_regress)

    serve = commands.add_parser("serve", help="Start the browser API.")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.set_defaults(handler=_serve)

    probe = commands.add_parser("probe-hosted", help="Check hosted Granite on fictional questions.")
    probe.set_defaults(handler=_probe_hosted)

    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except (ValueError, OSError, ModelError) as error:
        print(f"forgeai: {error}", file=sys.stderr)
        return 1
