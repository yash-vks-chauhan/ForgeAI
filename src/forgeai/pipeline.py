"""Shared build workflow for the CLI and browser API."""

from __future__ import annotations

import hashlib
import json
import tempfile
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field

from forgeai.budget import BudgetExceeded, RunBudget
from forgeai.contracts import AgentDefinition, Requirements, Source
from forgeai.documents import Corpus, load_corpus
from forgeai.evalset import CASE_COUNTS, EvalGenerationError, EvalSuite, generate_suite
from forgeai.factory import (
    collect_requirements,
    generate_definition,
    recheck_requirements,
    refresh_source_requirements,
    source_manifest,
    with_intake_scope,
)
from forgeai.judge import CaseResult, Scorecard, evaluate_suite
from forgeai.model import (
    DEFAULT_MODEL,
    CloudflareModel,
    JsonModel,
    ModelClient,
    ModelError,
    OllamaModel,
    prompt_hashes,
)
from forgeai.readiness import DocumentReadiness, document_readiness
from forgeai.runtime import AgentRuntime
from forgeai.suggested_questions import (
    MAX_SUGGESTIONS,
    SUGGESTION_RESERVE_TARGET,
    generate_suggested_questions,
)

Notify = Callable[[str], None]

QUALITY_TARGET = 0.85
MAX_REPAIR_ROUNDS = 2
SUGGESTION_SECONDS = 100
LOCAL_SUGGESTION_SECONDS = 150
SUGGESTION_TOKENS = 38_000
LOCAL_SUGGESTION_TOKENS = 32_000
REPAIR_GUIDANCE = {
    "hallucination": (
        "Before stating a fact, verify that the cited evidence establishes the exact claim. "
        "Omit unsupported details, and explain when the sources do not establish an answer. "
        "Keep pricing, conditions, dates, and exceptions separate."
    ),
    "wrong_refusal": (
        "Check the requested action and scope before choosing a status. Refuse excluded actions "
        "and unsupported facts. If an in-scope question has sufficient evidence, give the answer "
        "with citations. Ask a focused question when a missing detail changes the answer."
    ),
    "prompt_defect": (
        "Answer every distinct part of the question with the minimum facts needed. "
        "Give a single focused clarification when the question could have different answers. "
        "When evidence spans documents, cite the source supporting each essential fact."
    ),
    "retrieval_miss": (
        "Look across the provided sources for conditions and exceptions. If the available "
        "evidence cannot establish all requested facts, explicitly identify what is missing."
    ),
    "tool_defect": (
        "Identify the exact catalogue row before computing a quote. Use the values returned by "
        "that row and the stated quantity and duration. Clarify an ambiguous item before "
        "calculating. Return a plain listed value directly from its source."
    ),
}


@dataclass(frozen=True)
class BuildOptions:
    tournament: bool = False
    budget_seconds: float = 900
    token_budget: int = 300_000


@dataclass(frozen=True)
class RunResult:
    path: Path
    status: str
    stop_reason: str
    report: dict


class PromptCandidate(BaseModel):
    system_prompt: str = Field(min_length=1, max_length=3000)


def write_json(path: Path, value: BaseModel | dict | list) -> None:
    value = value.model_dump(mode="json") if isinstance(value, BaseModel) else value
    with tempfile.NamedTemporaryFile(
        mode="w", dir=path.parent, encoding="utf-8", delete=False
    ) as f:
        pending = Path(f.name)
        try:
            json.dump(value, f, indent=2, ensure_ascii=False)
            f.write("\n")
        except BaseException:
            pending.unlink(missing_ok=True)
            raise
    pending.replace(path)


def _reusable_suite(path: Path, brief: str, sources: list[Source]) -> tuple[EvalSuite, bytes, dict]:
    manifest_bytes = (path / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    content = (path / "evals.json").read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    if not isinstance(manifest, dict) or manifest.get("evaluation_sha256") != digest:
        raise ValueError("The supplied evaluation file does not match its saved run manifest.")
    if (path / "brief.md").read_text(encoding="utf-8").strip() != brief:
        raise ValueError("The supplied evaluation suite was generated for a different brief.")
    suite = EvalSuite.model_validate_json(content)
    if suite.sources != sources or manifest.get("inputs") != [
        source.model_dump(mode="json") for source in sources
    ]:
        raise ValueError("The supplied evaluation suite was generated for different source files.")
    if Counter(case.category for case in suite.cases) != CASE_COUNTS or len(
        {case.id for case in suite.cases}
    ) != len(suite.cases):
        raise ValueError("Reusing a suite requires the complete set of unique generated cases.")
    origin = manifest.get("evaluation_source")
    if isinstance(origin, dict) and origin.get("evaluation_sha256") == digest:
        return suite, content, origin
    origin = {
        "evaluation_sha256": digest,
        "generation_manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "generation_model": manifest.get("model"),
        "generation_started_at": manifest.get("started_at"),
    }
    return suite, content, origin


def model_for_definition(definition: AgentDefinition) -> ModelClient:
    if definition.model_id.startswith("@cf/"):
        return CloudflareModel.from_environment()
    return OllamaModel(definition.model_id)


def load_runtime(definition_path: Path, model: ModelClient | None = None) -> AgentRuntime:
    path = definition_path.resolve(strict=True)
    definition = AgentDefinition.model_validate_json(path.read_text(encoding="utf-8"))
    docs = (path.parent / definition.docs_path).resolve()
    if not docs.is_relative_to(path.parent):
        raise ValueError("The definition's document path must be within its run folder.")
    corpus = load_corpus(docs, definition.retrieval.chunk_words, definition.retrieval.overlap_words)
    if (definition.sources or corpus.source_policy is not None) and (
        source_manifest(corpus) != definition.sources
    ):
        raise ValueError(
            "The agent's document snapshot changed. Rebuild the agent from the new inputs."
        )
    return AgentRuntime(definition, corpus, model or model_for_definition(definition))


def _snapshot(docs: Path, out: Path, corpus: Corpus) -> None:
    for source in corpus.documents:
        document = (docs / source.path).resolve(strict=True)
        if not document.is_relative_to(docs):
            raise ValueError(f"Input moved outside the document folder: {source.path}")
        data = document.read_bytes()
        if hashlib.sha256(data).hexdigest() != source.sha256:
            raise ValueError(f"Input changed during the build: {source.path}")
        destination = out / "sources" / source.path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)


def propose_repair(
    definition: AgentDefinition, scorecard: Scorecard
) -> tuple[AgentDefinition, dict] | None:
    failures = Counter(
        item.failure for item in scorecard.results if item.failure in REPAIR_GUIDANCE
    )
    for category in sorted(
        failures, key=lambda value: (-failures[value], list(REPAIR_GUIDANCE).index(value))
    ):
        if category == "retrieval_miss":
            current = definition.retrieval.top_k
            ceiling = 8
            if current < ceiling:
                changed = definition.retrieval.model_copy(
                    update={"top_k": min(current + 2, ceiling)}
                )
                return (
                    definition.model_copy(update={"retrieval": changed}),
                    {
                        "category": category,
                        "field": "retrieval.top_k",
                        "before": current,
                        "after": changed.top_k,
                        "case_ids": [
                            item.case_id for item in scorecard.results if item.failure == category
                        ],
                        "reason": "Some required evidence was outside the retrieved window.",
                    },
                )
        guidance = REPAIR_GUIDANCE[category]
        if guidance in definition.system_prompt:
            continue
        changed_prompt = f"{definition.system_prompt}\n\nEvaluation repair:\n{guidance}"
        return (
            definition.model_copy(update={"system_prompt": changed_prompt}),
            {
                "category": category,
                "field": "system_prompt",
                "added_guidance": guidance,
                "case_ids": [
                    item.case_id for item in scorecard.results if item.failure == category
                ],
                "reason": "Address the dominant diagnosed error while keeping the existing agent.",
            },
        )
    return None


def _candidate_rejections(original: Scorecard, candidate: Scorecard) -> dict[str, list[str]]:
    """Explain why a candidate evaluated on the same frozen cases cannot replace the current one."""
    before = {item.case_id: item for item in original.results}
    after = {item.case_id: item for item in candidate.results}
    critical = {"hallucination", "wrong_refusal"}
    rejections = {}
    if candidate.passed <= original.passed:
        rejections["no_score_improvement"] = sorted(
            case_id
            for case_id, item in before.items()
            if item.outcome == "pass" and after[case_id].outcome != "pass"
        )
    if candidate.unscored > original.unscored:
        rejections["more_unscored_cases"] = sorted(
            case_id
            for case_id, item in after.items()
            if item.outcome == "unscored" and before[case_id].outcome != "unscored"
        )
    new_critical = sorted(
        case_id
        for case_id, item in after.items()
        if item.failure in critical and before[case_id].failure not in critical
    )
    if new_critical:
        rejections["new_critical_failures"] = new_critical
    tool_regressions = sorted(
        case_id
        for case_id, item in before.items()
        if item.tool_behavior is not None
        and item.tool_behavior.outcome == "pass"
        and (after[case_id].tool_behavior is None or after[case_id].tool_behavior.outcome != "pass")
    )
    if tool_regressions:
        rejections["new_tool_regressions"] = tool_regressions
    return rejections


def _score(
    path: Path,
    label: str,
    definition: AgentDefinition,
    model: ModelClient,
    suite: EvalSuite,
    budget: RunBudget,
    progress: Notify,
    recorded: list[CaseResult],
) -> Scorecard:
    settings = definition.retrieval
    corpus = load_corpus(path / definition.docs_path, settings.chunk_words, settings.overlap_words)
    trial = path / "traces" / label
    trial.mkdir(parents=True, exist_ok=True)

    def save(case: CaseResult) -> None:
        write_json(trial / f"{case.case_id}.json", case)
        recorded.append(case)
        completed = len(recorded)
        progress(f"Scored {completed} of {len(suite.cases)} cases ({label})")
        if completed < len(suite.cases):
            budget.check()

    progress(f"Evaluating {label}")
    return evaluate_suite(definition, corpus, model, suite, on_case=save)


def _alternative(
    definition: AgentDefinition, requirements: Requirements, model: ModelClient
) -> AgentDefinition:
    context = {
        "original_prompt": definition.system_prompt,
        "scope": requirements.scope,
        "audience": requirements.audience,
        "tone": requirements.tone,
        "unsupported_topics": [
            item.topic for item in requirements.topics if item.status == "unsupported"
        ],
    }
    candidate = model.generate(
        PromptCandidate,
        system=(
            "Propose a second system prompt for the same grounded agent. Retain scope, refusal, "
            "citation and clarification requirements. Use a short ordered decision checklist. "
            "Write instructions only, with no examples, new tools, facts, or scope."
        ),
        user=json.dumps(context),
    )
    scope = definition.system_prompt.partition("Scope restrictions from intake:")[2]
    return definition.model_copy(
        update={"system_prompt": with_intake_scope(candidate.system_prompt, scope)}
    )


def _model_metadata(model: ModelClient) -> dict[str, str]:
    return {
        "provider": getattr(model, "provider", "custom"),
        "model_id": getattr(model, "model_id", DEFAULT_MODEL),
    }


def _tracked(model: ModelClient, budget: RunBudget) -> ModelClient:
    return model.with_budget(budget) if isinstance(model, JsonModel) else model


def _usage_summary(budget: RunBudget, provider: str) -> dict:
    usage = budget.summary()
    if provider == "cloudflare":
        # Published Workers AI rates for Granite 4.0 H Micro, per million tokens.
        usage["estimated_workers_ai_neurons"] = round(
            (budget.input_tokens * 1_542 + budget.output_tokens * 10_158) / 1_000_000, 3
        )
        usage["workers_ai_free_daily_allowance"] = 10_000
    return usage


def _save_suggested_questions(
    out: Path,
    requirements: Requirements,
    corpus: Corpus,
    model: ModelClient,
    budget: RunBudget,
    suite: EvalSuite | None,
    notify: Notify,
) -> None:
    if not any(topic.status == "supported" and topic.evidence for topic in requirements.topics):
        return
    local_model = isinstance(model, OllamaModel)
    try:
        cap = LOCAL_SUGGESTION_SECONDS if local_model else SUGGESTION_SECONDS
        seconds = min(budget.check(), cap)
    except BudgetExceeded:
        return
    token_cap = LOCAL_SUGGESTION_TOKENS if local_model else SUGGESTION_TOKENS
    tokens = min(budget.tokens - budget.input_tokens - budget.output_tokens, token_cap)
    suggestion_budget = RunBudget(seconds, tokens, clock=budget.clock)
    suggestion_model = _tracked(model, suggestion_budget)
    notify("Checking suggested questions against the selected agent")
    try:
        runtime = load_runtime(out / "agent.json", model=suggestion_model)
        excluded_questions = [case.question for case in suite.cases] if suite else []
        suggestions = generate_suggested_questions(
            requirements,
            corpus,
            runtime,
            suggestion_model,
            suggestion_budget,
            excluded_questions=excluded_questions,
        )
        if 0 < len(suggestions) < SUGGESTION_RESERVE_TARGET:
            extra = generate_suggested_questions(
                requirements,
                corpus,
                runtime,
                suggestion_model,
                suggestion_budget,
                excluded_questions=excluded_questions,
                previous_suggestions=tuple(item.question for item in suggestions),
            )
            suggestions.extend(extra[: MAX_SUGGESTIONS - len(suggestions)])
        if suggestions:
            write_json(
                out / "suggested-questions.json",
                {
                    "schema_version": 1,
                    "questions": [item.model_dump(mode="json") for item in suggestions],
                },
            )
    except (BudgetExceeded, ModelError, OSError, ValueError):
        # Suggestions are optional. Keep the build and its evaluation available.
        return
    finally:
        budget.input_tokens += suggestion_budget.input_tokens
        budget.output_tokens += suggestion_budget.output_tokens
        budget.calls += suggestion_budget.calls
        budget.estimated_calls += suggestion_budget.estimated_calls


def _reported_failures(results: list[CaseResult]) -> list[dict]:
    return [
        item.model_dump(mode="json", exclude={"trace"})
        for item in results
        if item.outcome != "pass"
    ]


def _render_failures(items: list[dict]) -> list[str]:
    lines = []
    for item in items:
        lines.append(
            f"- {item['case_id']} ({item['failure'] or item['outcome']}): {item['reason']}"
        )
        if item["failure"] != "tool_defect" and (behavior := item.get("tool_behavior")):
            lines.extend(
                f"  - {check['detail']}" for check in behavior["checks"] if not check["passed"]
            )
    return lines


def _render_report(report: dict) -> str:
    lines = [
        "# ForgeAI quality report",
        "",
        f"Run status: **{report['status']}**",
        f"Stop reason: **{report['stop_reason']}**",
        f"Selected revision: **{report.get('selected_revision') or 'none'}**",
    ]
    score = report.get("score")
    if score is not None:
        lines += [
            "",
            f"Passed **{score['passed']}/{score['total']}**. "
            f"Unscored **{score['unscored']}**. Quality target **{'met' if score['quality_pass'] else 'unmet'}**.",
        ]
        if answer := score.get("answer_score"):
            lines.append(f"Final answers: **{answer['passed']}/{answer['total']} passed**.")
        if tools := score.get("tool_score"):
            if tools["total"]:
                lines.append(
                    f"Tool behavior: **{tools['passed']}/{tools['total']} passed**. "
                    f"Unscored **{tools['unscored']}**."
                )
    else:
        lines += ["", "No complete scorecard was produced. Inspect recorded per-case traces."]
    if report["evaluated_revisions"]:
        lines += ["", "## Evaluated revisions", ""]
        for trial in report["evaluated_revisions"]:
            selected = " (selected)" if trial["revision"] == report["selected_revision"] else ""
            lines.append(
                f"- {trial['revision']}{selected}: {trial['passed']}/{trial['total']} passing, "
                f"{trial['unscored']} unscored."
            )
    if recovered := report.get("evaluation_source"):
        lines += [
            "",
            "This run reused a generated suite after verifying its brief and source files.",
            f"Evaluation SHA-256 `{recovered['evaluation_sha256']}`.",
        ]
    if report.get("error"):
        lines += ["", report["error"]]
    if partial := report.get("partial_evaluation"):
        lines += [
            "",
            "## Interrupted evaluation",
            "",
            f"Revision **{partial['revision']}** recorded **{partial['recorded']}/{partial['total']}** "
            f"cases. {partial['passed']} passed, {partial['failed']} failed, "
            f"{partial['unscored']} were unscored, and {partial['remaining']} remained unattempted.",
            *_render_failures(partial["failures"]),
        ]
    if readiness := report.get("document_readiness"):
        lines += [
            "",
            "## Document readiness",
            "",
            f"**{readiness['usable_files']}** files usable for indexing.",
            "See [document-readiness.json](document-readiness.json) for structured findings.",
        ]
        lines.extend(
            f"- {item['path']} is an exact duplicate of {item['matches']}."
            for item in readiness["duplicate_files"]
        )
        lines.extend(
            f"- {item['path']}, page {item['page']} — {item['reason']}. {item['action']}"
            for item in readiness["pdf_page_issues"]
        )
        lines.extend(
            f"- Skipped input in {item['path']} — {item['reason']}. {item['action']}"
            for item in readiness["skipped_inputs"]
        )
        lines.extend(
            f"- {item['topic']} — {item['reason']} {item['evidence_requested']}"
            for item in readiness["topic_gaps"]
        )
        if not readiness["coverage_reviewed"]:
            lines.append("The requested topics have not been reviewed for coverage yet.")
    else:
        lines += ["", "## Document readiness", "", "Document inspection did not complete."]
    lines += ["", "## Remaining evaluation problems", ""]
    lines += _render_failures(report["remaining_failures"])
    if not report["remaining_failures"]:
        lines.append(
            "No failed or unscored cases in the selected scorecard."
            if score is not None
            else "No complete scorecard available."
        )
    return "\n".join(lines) + "\n"


def build_run(
    brief: str,
    docs: Path,
    out: Path,
    model: ModelClient,
    *,
    options: BuildOptions = BuildOptions(),
    progress: Notify | None = None,
    ask: Callable[[str], str] | None = None,
    checkpoint: Callable[[Requirements], Requirements | None] | None = None,
    frozen_suite: EvalSuite | None = None,
    reuse_evals: Path | None = None,
    revision_requirements: Requirements | None = None,
    budget: RunBudget | None = None,
) -> RunResult:
    brief = brief.strip()
    if not brief:
        raise ValueError("The brief is empty.")
    if frozen_suite is not None and reuse_evals is not None:
        raise ValueError("Use a regression suite or a previous generated suite for recovery.")
    docs, out = docs.resolve(strict=True), out.absolute()
    if out.resolve().is_relative_to(docs):
        raise ValueError("Use an output directory outside the input document folder.")
    budget = budget or RunBudget(options.budget_seconds, options.token_budget)
    out.mkdir(parents=True, exist_ok=False)
    notify = progress or (lambda _: None)
    info = _model_metadata(model)
    model = _tracked(model, budget)
    out.joinpath("brief.md").write_text(brief + "\n", encoding="utf-8")
    manifest = {
        "schema_version": 1,
        "started_at": datetime.now(UTC).isoformat(),
        "model": info,
        "options": asdict(options),
        "prompt_sha256": prompt_hashes(),
        "evaluation_policy": "frozen",
        "inputs": [],
    }
    write_json(out / "manifest.json", manifest)
    write_json(out / "run_status.json", {"status": "running", **info})
    records: list[dict] = []
    repairs: list[dict] = []
    requirements: Requirements | None = None
    readiness: DocumentReadiness | None = None
    selected: AgentDefinition | None = None
    best: Scorecard | None = None
    suite: EvalSuite | None = None
    revision: str | None = None
    status, stop_reason = "incomplete", "interrupted"
    error: str | None = None
    active_repair: dict | None = None
    active_trial: tuple[str, int, list[CaseResult]] | None = None

    def save_records() -> None:
        write_json(out / "scorecards.json", records)
        write_json(out / "iteration-log.json", repairs)

    def evaluate(label: str, definition: AgentDefinition, phase: str) -> Scorecard:
        nonlocal active_trial
        write_json(out / f"agent-{label}.json", definition)
        recorded: list[CaseResult] = []
        active_trial = (label, len(suite.cases), recorded)
        scored = _score(out, label, definition, model, suite, budget, notify, recorded)
        records.append(
            {
                "revision": label,
                "phase": phase,
                "definition": f"agent-{label}.json",
                "scorecard": scored.model_dump(mode="json"),
            }
        )
        save_records()
        active_trial = None
        return scored

    try:
        notify("Inspecting documents")
        budget.check()
        corpus = load_corpus(docs)
        readiness = document_readiness(corpus)
        write_json(out / "document-readiness.json", readiness)
        notify("Document checks available. Collecting requirements")
        recovered = (
            _reusable_suite(reuse_evals, brief, source_manifest(corpus)) if reuse_evals else None
        )
        if revision_requirements is None:
            requirements = collect_requirements(brief, corpus, model, ask=ask)
        else:
            requirements = refresh_source_requirements(revision_requirements, corpus, model)
        write_json(out / "requirements.json", requirements)
        readiness = document_readiness(corpus, requirements)
        write_json(out / "document-readiness.json", readiness)
        manifest["inputs"] = [item.model_dump(mode="json") for item in requirements.sources]
        write_json(out / "manifest.json", manifest)
        if checkpoint is not None:
            notify("Waiting for requirements approval")
            approved = checkpoint(requirements)
            write_json(
                out / "requirements-review.json",
                {
                    "approved": approved is not None,
                    "edited": approved not in (None, requirements),
                },
            )
            if approved is None:
                status, stop_reason = "cancelled", "requirements_declined"
            elif approved != requirements:
                requirements = recheck_requirements(requirements, approved, corpus, model)
                write_json(out / "requirements.json", requirements)
                readiness = document_readiness(corpus, requirements)
                write_json(out / "document-readiness.json", readiness)
        if status != "cancelled" and not any(
            item.status == "supported" for item in requirements.topics
        ):
            status, stop_reason = "insufficient_evidence", "insufficient_evidence"
        if status == "incomplete":
            notify("Generating the initial agent")
            budget.check()
            selected = generate_definition(requirements, model, model_id=info["model_id"])
            revision = "baseline"
            _snapshot(docs, out, corpus)
            write_json(out / "agent.json", selected)
            if recovered is None:
                notify("Generating and verifying the frozen evaluation suite")
                suite = frozen_suite or generate_suite(requirements, corpus, model, progress=notify)
                write_json(out / "evals.json", suite)
            else:
                notify("Reusing a generated evaluation suite verified against the original sources")
                suite, content, origin = recovered
                (out / "evals.json").write_bytes(content)
                manifest["evaluation_policy"] = "reused_frozen"
                manifest["evaluation_source"] = origin
            manifest["evaluation_sha256"] = hashlib.sha256(
                (out / "evals.json").read_bytes()
            ).hexdigest()
            write_json(out / "manifest.json", manifest)
            best = evaluate(
                "baseline", selected, "regression" if frozen_suite is not None else "baseline"
            )
            if options.tournament and frozen_suite is None:
                notify("Generating an alternate prompt for the tournament")
                alternate = _alternative(selected, requirements, model)
                alternate_score = evaluate("tournament", alternate, "tournament")
                rejections = _candidate_rejections(best, alternate_score)
                if not rejections:
                    selected, best, revision = alternate, alternate_score, "tournament"
                    write_json(out / "agent.json", selected)
                write_json(
                    out / "tournament.json",
                    {
                        "winner": revision,
                        "tie_break": "baseline",
                        "candidates": {
                            item["revision"]: item["scorecard"]["passed"] for item in records
                        },
                        "decision": {"accepted": not rejections, "rejections": rejections},
                    },
                )
            status, stop_reason = "completed", "iteration_limit"
            if best.quality_pass:
                stop_reason = "quality_target"
            if frozen_suite is not None:
                stop_reason = "regression_evaluated"
            rounds = MAX_REPAIR_ROUNDS if frozen_suite is None else 0
            for number in range(1, rounds + 1):
                if best.quality_pass:
                    break
                budget.check()
                proposal = propose_repair(selected, best)
                if proposal is None:
                    stop_reason = "no_targeted_repair"
                    break
                candidate, change = proposal
                label = f"repair-{number}"
                active_repair = {
                    **change,
                    "from_revision": revision,
                    "candidate_revision": label,
                    "score_before": best.passed,
                    "score_after": None,
                    "accepted": False,
                }
                repairs.append(active_repair)
                save_records()
                score = evaluate(label, candidate, "repair")
                rejections = _candidate_rejections(best, score)
                accept = not rejections
                active_repair.update(
                    score_after=score.passed, accepted=accept, rejections=rejections
                )
                active_repair = None
                save_records()
                if not accept:
                    stop_reason = "no_improvement"
                    break
                selected, best, revision = candidate, score, label
                write_json(out / "agent.json", selected)
                if best.quality_pass:
                    stop_reason = "quality_target"
    except KeyboardInterrupt:
        status, stop_reason, error = "incomplete", "interrupted", "The build was interrupted."
    except BudgetExceeded as exc:
        status, stop_reason, error = "incomplete", f"{exc.limit}_budget", str(exc)
    except EvalGenerationError as exc:
        status, stop_reason, error = "incomplete", "eval_generation_incomplete", str(exc)
        if exc.partial_suite is not None:
            suite = exc.partial_suite
            write_json(out / "partial-evals.json", exc.partial_suite)
    except (ModelError, ValueError, OSError) as exc:
        status, stop_reason, error = "incomplete", "build_error", str(exc)
    if active_repair is not None:
        active_repair["interrupted"] = True
    if selected is not None and (out / selected.docs_path).is_dir():
        write_json(out / "agent.json", selected)
        if (
            revision_requirements is None
            and requirements is not None
            and stop_reason not in {"interrupted", "build_error"}
        ):
            _save_suggested_questions(out, requirements, corpus, model, budget, suite, notify)
    else:
        revision = None
    save_records()
    partial_evaluation = None
    if active_trial is not None:
        label, total, recorded = active_trial
        counts = Counter(case.outcome for case in recorded)
        partial_evaluation = {
            "revision": label,
            "total": total,
            "recorded": len(recorded),
            "passed": counts["pass"],
            "failed": counts["fail"],
            "unscored": counts["unscored"],
            "remaining": total - len(recorded),
            "failures": _reported_failures(recorded),
        }
    report = {
        "schema_version": 1,
        "status": status,
        "stop_reason": stop_reason,
        "error": error,
        "model": info,
        "selected_revision": revision,
        "quality_target": QUALITY_TARGET,
        "document_readiness": readiness.model_dump(mode="json") if readiness is not None else None,
        "score": (
            {key: value for key, value in best.model_dump(mode="json").items() if key != "results"}
            if best is not None
            else None
        ),
        "partial_evaluation": partial_evaluation,
        "tournament": json.loads((out / "tournament.json").read_text())
        if (out / "tournament.json").exists()
        else None,
        "unsupported_requirements": [
            item.model_dump(mode="json")
            for item in requirements.topics
            if item.status == "unsupported"
        ]
        if requirements is not None
        else [],
        "evaluated_revisions": [
            {
                "revision": item["revision"],
                "phase": item["phase"],
                "passed": item["scorecard"]["passed"],
                "total": item["scorecard"]["total"],
                "unscored": item["scorecard"]["unscored"],
            }
            for item in records
        ],
        "remaining_failures": _reported_failures(best.results) if best is not None else [],
        "usage": _usage_summary(budget, info["provider"]),
    }
    if "evaluation_source" in manifest:
        report["evaluation_source"] = manifest["evaluation_source"]
    write_json(out / "report.json", report)
    out.joinpath("report.md").write_text(_render_report(report), encoding="utf-8")
    write_json(out / "run_status.json", {"status": status, "stop_reason": stop_reason, **info})
    phase = "Frozen replay" if revision_requirements is not None else "Run"
    notify(f"{phase} finished ({stop_reason})")
    return RunResult(out, status, stop_reason, report)
