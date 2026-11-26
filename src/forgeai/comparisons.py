"""Paired human-baseline comparison and source-change regression."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from forgeai.budget import BudgetExceeded, RunBudget
from forgeai.contracts import AgentDefinition
from forgeai.documents import find_exact_excerpt, load_corpus
from forgeai.evalset import EvalSuite
from forgeai.judge import CaseResult, Scorecard, evaluate_suite
from forgeai.model import JsonModel, ModelClient
from forgeai.pipeline import BuildOptions, build_run, load_runtime, model_for_definition, write_json


def _read_run(run: Path) -> tuple[AgentDefinition, EvalSuite, Scorecard]:
    definition = AgentDefinition.model_validate_json(
        (run / "agent.json").read_text(encoding="utf-8")
    )
    suite_bytes = (run / "evals.json").read_bytes()
    manifest = run / "manifest.json"
    if manifest.exists():
        expected = json.loads(manifest.read_text(encoding="utf-8")).get("evaluation_sha256")
        if expected and hashlib.sha256(suite_bytes).hexdigest() != expected:
            raise ValueError("The original frozen evaluation file changed after scoring.")
    suite = EvalSuite.model_validate_json(suite_bytes)
    report = json.loads((run / "report.json").read_text(encoding="utf-8"))
    cards = json.loads((run / "scorecards.json").read_text(encoding="utf-8"))
    for item in cards:
        if item["revision"] == report["selected_revision"]:
            return definition, suite, Scorecard.model_validate(item["scorecard"])
    raise ValueError("The original run does not have a complete selected scorecard.")


def _paired(before: Scorecard, after: Scorecard) -> list[dict]:
    old = {case.case_id: case for case in before.results}
    new = {case.case_id: case for case in after.results}
    if old.keys() != new.keys():
        raise ValueError("Paired reports require the same frozen case IDs.")
    return [
        {
            "case_id": prior.case_id,
            "before": prior.outcome,
            "after": new[prior.case_id].outcome,
            "before_reason": prior.reason,
            "after_reason": new[prior.case_id].reason,
        }
        for prior in before.results
    ]


def compare_baseline(
    run: Path,
    prompt: Path,
    out: Path,
    *,
    options: BuildOptions = BuildOptions(),
    model: ModelClient | None = None,
    progress=None,
) -> dict:
    definition, suite, archived = _read_run(run)
    text = prompt.read_text(encoding="utf-8").strip()
    if not text:
        raise ValueError("The supplied baseline prompt is empty.")
    model = model or model_for_definition(definition)
    budget = RunBudget(options.budget_seconds, options.token_budget)
    model = model.with_budget(budget) if isinstance(model, JsonModel) else model
    corpus = load_runtime(run / "agent.json", model).corpus
    candidate = definition.model_copy(update={"system_prompt": text})
    out.mkdir(parents=True, exist_ok=False)
    traces = out / "traces"
    factory_traces = traces / "factory"
    factory_traces.mkdir(parents=True)
    (out / "supplied-prompt.md").write_text(text + "\n", encoding="utf-8")

    def save(case: CaseResult, folder: Path, label: str) -> None:
        write_json(folder / f"{case.case_id}.json", case)
        if progress is not None:
            progress(f"Scored {label} case {case.case_id}")
        budget.check()

    report = {
        "kind": "supplied_prompt_vs_factory",
        "source_prompt_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "provider": getattr(model, "provider", "custom"),
        "model_id": getattr(model, "model_id", definition.model_id),
        "frozen_suite_sha256": hashlib.sha256((run / "evals.json").read_bytes()).hexdigest(),
        "archived_factory_passed": archived.passed,
        "archived_factory_model_id": definition.model_id,
        "total": len(suite.cases),
    }
    try:
        factory = evaluate_suite(
            definition,
            corpus,
            model,
            suite,
            on_case=lambda case: save(case, factory_traces, "factory replay"),
        )
        write_json(out / "factory-scorecard.json", factory)
        report["factory_passed"] = factory.passed
        baseline = evaluate_suite(
            candidate,
            corpus,
            model,
            suite,
            on_case=lambda case: save(case, traces, "supplied prompt"),
        )
    except BudgetExceeded as exc:
        report.update(status="incomplete", error=str(exc), usage=budget.summary())
        write_json(out / "comparison.json", report)
        return report

    paired = _paired(factory, baseline)
    report.update(
        status="completed",
        supplied_passed=baseline.passed,
        factory_only=[
            item["case_id"]
            for item in paired
            if item["before"] == "pass" and item["after"] == "fail"
        ],
        supplied_only=[
            item["case_id"]
            for item in paired
            if item["after"] == "pass" and item["before"] == "fail"
        ],
        unscored_comparisons=[
            item["case_id"] for item in paired if "unscored" in (item["before"], item["after"])
        ],
        paired=paired,
        usage=budget.summary(),
    )
    write_json(out / "baseline-scorecard.json", baseline)
    write_json(out / "comparison.json", report)
    return report


def regression(
    run: Path,
    docs: Path,
    out: Path,
    *,
    options: BuildOptions = BuildOptions(),
    model: ModelClient | None = None,
    progress=None,
) -> dict:
    definition, suite, original = _read_run(run)
    model = model or model_for_definition(definition)
    brief = (run / "brief.md").read_text(encoding="utf-8")
    result = build_run(
        brief,
        docs,
        out,
        model,
        options=options,
        frozen_suite=suite,
        progress=progress,
    )
    report = {"status": result.status, "stop_reason": result.stop_reason}
    if result.status != "completed":
        write_json(out / "regression.json", report)
        return report

    _, _, current = _read_run(out)
    # Source drift compares whole sections. A moved retrieval window does not retire a fact.
    snapshot = load_corpus(out / "sources", chunk_words=sys.maxsize, overlap_words=0)
    old_hashes = {doc.path: doc.sha256 for doc in definition.sources}
    new_hashes = {doc.path: doc.sha256 for doc in snapshot.documents}
    changes = {
        path: {"before": old_hashes.get(path), "after": new_hashes.get(path)}
        for path in sorted(old_hashes.keys() | new_hashes.keys())
        if old_hashes.get(path) != new_hashes.get(path)
    }
    source_text: dict[str, list[str]] = {}
    for chunk in snapshot.chunks:
        source_text.setdefault(chunk.document_id, []).append(chunk.text)
    stale = {}
    for case in suite.cases:
        evidence = case.context + [item for fact in case.facts for item in fact.evidence]
        missing = [
            {"source_path": item.source_path, "quote": item.quote}
            for item in evidence
            if item.source_path in changes
            and not any(
                find_exact_excerpt(section, item.quote) is not None
                for section in source_text.get(item.source_id, [])
            )
        ]
        if missing:
            stale[case.id] = missing
    paired = _paired(original, current)
    report.update(
        source_changes=changes,
        stale_expected_evidence=stale,
        paired=paired,
        regressions=[
            item["case_id"]
            for item in paired
            if item["case_id"] not in stale and item["before"] == "pass" and item["after"] == "fail"
        ],
        newly_unscored=[
            item["case_id"]
            for item in paired
            if item["after"] == "unscored" and item["before"] != "unscored"
        ],
    )
    write_json(out / "regression.json", report)
    return report
