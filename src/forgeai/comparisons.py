"""Paired human-baseline comparison and source-change regression."""

from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from forgeai.budget import BudgetExceeded, RunBudget
from forgeai.contracts import AgentDefinition, Requirements
from forgeai.documents import find_exact_excerpt, load_corpus
from forgeai.evalset import EvalSuite
from forgeai.judge import CaseResult, Scorecard, evaluate_suite
from forgeai.model import JsonModel, ModelClient
from forgeai.pipeline import (
    BuildOptions,
    _save_suggested_questions,
    build_run,
    load_runtime,
    model_for_definition,
    write_json,
)
from forgeai.purchase_quote import prepare_purchase_quote
from forgeai.revision_checks import review_revision
from forgeai.tools import ToolRegistry

if TYPE_CHECKING:
    from forgeai.documents import Chunk, Corpus
    from forgeai.evalset import FactEvidence
    from forgeai.source_policy import CatalogueAuthority, SourcePolicy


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


def _revision_baseline(
    run: Path, suite: EvalSuite, scorecard: Scorecard
) -> tuple[EvalSuite, Scorecard]:
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    checksums = manifest.get("revision_baseline")
    if not checksums:
        return suite, scorecard
    suite_data = (run / "revision-evals.json").read_bytes()
    scorecard_data = (run / "revision-scorecard.json").read_bytes()
    if checksums != {
        "suite_sha256": hashlib.sha256(suite_data).hexdigest(),
        "scorecard_sha256": hashlib.sha256(scorecard_data).hexdigest(),
    }:
        raise ValueError("The saved revision checks changed after scoring.")
    return EvalSuite.model_validate_json(suite_data), Scorecard.model_validate_json(scorecard_data)


def _save_revision_baseline(out: Path, suite: EvalSuite, scorecard: Scorecard) -> None:
    suite_path = out / "revision-evals.json"
    scorecard_path = out / "revision-scorecard.json"
    write_json(suite_path, suite)
    write_json(scorecard_path, scorecard)
    path = out / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["revision_baseline"] = {
        "suite_sha256": hashlib.sha256(suite_path.read_bytes()).hexdigest(),
        "scorecard_sha256": hashlib.sha256(scorecard_path.read_bytes()).hexdigest(),
    }
    write_json(path, manifest)


def _paired(before: Scorecard, after: Scorecard) -> list[dict]:
    old = {case.case_id: case for case in before.results}
    new = {case.case_id: case for case in after.results}
    if old.keys() != new.keys():
        raise ValueError("Paired reports require the same frozen case IDs.")
    return [
        {
            "case_id": prior.case_id,
            "question": prior.question,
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


@dataclass(frozen=True)
class _CatalogueRow:
    chunk: Chunk
    authority: CatalogueAuthority
    values: dict[str, str]
    applicable: bool

    @property
    def part(self) -> str:
        return self.values["part_number"].strip().casefold()

    @property
    def price(self) -> Decimal:
        return Decimal(self.values["unit_price"])

    @property
    def price_basis(self) -> tuple[str, str, str, str]:
        return (
            self.part,
            self.authority.supplier.casefold(),
            self.values["unit"].strip().casefold(),
            self.values["currency"].strip().casefold(),
        )

    def record(self) -> dict:
        return {
            "source_path": self.authority.path,
            "locator": self.chunk.locator,
            "chunk_id": self.chunk.id,
            "supplier": self.authority.supplier,
            "revision": self.authority.revision,
            "applicable_as_of": self.applicable,
            **{key: self.values[key] for key in ("part_number", "unit", "currency", "unit_price")},
        }


def _vessel_scope(entry: CatalogueAuthority) -> frozenset[str]:
    return frozenset(vessel.casefold() for vessel in entry.vessels)


def _authority_entries(policy: SourcePolicy | None) -> dict[str, dict]:
    if policy is None:
        return {}
    return {
        entry.path: {
            **entry.model_dump(mode="json", exclude={"path"}),
            "applicable_as_of": entry.applies_on(policy.as_of),
            "vessels": sorted(_vessel_scope(entry)),
        }
        for entry in policy.catalogues
    }


def _authority_context(policy: SourcePolicy | None) -> dict | None:
    if policy is None:
        return None
    return {"as_of": policy.as_of.isoformat(), "purchasing_policy": policy.purchasing_policy}


def _catalogue_rows(corpus: Corpus) -> dict[str, _CatalogueRow]:
    policy = corpus.source_policy
    if policy is None:
        return {}
    by_path = {entry.path: entry for entry in policy.catalogues}
    chunks = {chunk.id: chunk for chunk in corpus.governed_chunks}
    return {
        row.chunk_id: _CatalogueRow(
            chunks[row.chunk_id], entry, row.values, entry.applies_on(policy.as_of)
        )
        for doc in corpus.documents
        if (entry := by_path.get(doc.path)) is not None
        for row in corpus.governed_rows.get(doc.id, ())
    }


def _cited_rows(result: CaseResult, rows: dict[str, _CatalogueRow]) -> list[_CatalogueRow]:
    if result.response is None:
        return []
    evidence = {item.chunk_id: item for item in result.trace.evidence}
    return [
        row
        for chunk_id in dict.fromkeys(result.response.citations)
        if (row := rows.get(chunk_id)) is not None
        and (item := evidence.get(chunk_id)) is not None
        and item.document_id == row.chunk.document_id
        and item.source_path == row.authority.path
        and item.locator == row.chunk.locator
        and item.text == row.chunk.text
    ]


def _stale_quote_reason(
    anchor: FactEvidence,
    old_row: _CatalogueRow,
    candidates: list[_CatalogueRow],
    requires_choice: bool,
) -> str | None:
    if not candidates or not candidates[0].applicable:
        return "prior_catalogue_no_longer_applicable"
    if _vessel_scope(old_row.authority) != _vessel_scope(candidates[0].authority):
        return "prior_catalogue_vessel_scope_changed"
    price_anchor = "unit_price:" in anchor.quote
    if price_anchor and requires_choice:
        return "quote_now_requires_catalogue_choice"
    for candidate in candidates:
        if candidate.part != old_row.part:
            continue
        if find_exact_excerpt(candidate.chunk.text, anchor.quote) is None:
            continue
        if price_anchor and (
            candidate.price_basis != old_row.price_basis or candidate.price != old_row.price
        ):
            continue
        return None
    return "prior_catalogue_excerpt_changed"


def _quote_choice_part(
    question: str,
    result: CaseResult,
    rows: list[_CatalogueRow],
    corpus: Corpus,
    changed_paths: set[str],
) -> str | None:
    # Confirm the observed clarification came from the deterministic quote rules.
    if (
        result.response is None
        or result.response.status != "clarify"
        or result.question != question
        or result.trace.tool_results
        or len(rows) < 2
        or not all(row.applicable for row in rows)
        or not any(row.authority.path in changed_paths for row in rows)
        or len({row.part for row in rows}) != 1
    ):
        return None
    signatures = {
        (*row.price_basis, row.values["description"].strip().casefold(), row.price) for row in rows
    }
    if len(signatures) < 2:
        return None
    plan = prepare_purchase_quote(question, ToolRegistry(corpus, ()))
    if plan is None or plan.response != result.response:
        return None
    if {chunk.id for chunk in plan.evidence} != {row.chunk.id for row in rows}:
        return None
    return rows[0].part


def _unit_price_changed(before: list[_CatalogueRow], after: list[_CatalogueRow]) -> bool | None:
    if len(before) == len(after) == 1 and before[0].price_basis == after[0].price_basis:
        return before[0].price != after[0].price
    return None


def _catalogue_regression(
    before_corpus: Corpus,
    after_corpus: Corpus,
    suite: EvalSuite,
    before: Scorecard,
    after: Scorecard,
    changed_files: set[str],
) -> dict:
    before_policy, after_policy = before_corpus.source_policy, after_corpus.source_policy
    old_entries, new_entries = _authority_entries(before_policy), _authority_entries(after_policy)
    authority_changes = {
        path: {"before": old_entries.get(path), "after": new_entries.get(path)}
        for path in sorted(old_entries.keys() | new_entries.keys())
        if old_entries.get(path) != new_entries.get(path)
    }
    changed_paths = changed_files | set(authority_changes)
    policy_paths = {policy.purchasing_policy for policy in (before_policy, after_policy) if policy}
    if (
        before_policy
        and after_policy
        and before_policy.purchasing_policy != after_policy.purchasing_policy
    ):
        changed_paths.update(policy_paths)
    old_rows = _catalogue_rows(before_corpus)
    new_rows = _catalogue_rows(after_corpus)
    current_paths: dict[str, list[_CatalogueRow]] = {}
    for row in new_rows.values():
        current_paths.setdefault(row.authority.path, []).append(row)
    before_results = {result.case_id: result for result in before.results}
    after_results = {result.case_id: result for result in after.results}
    before_documents = {document.id: document for document in before_corpus.documents}
    impacts, stale = {}, {}
    for case in suite.cases:
        old = before_results[case.id]
        new = after_results[case.id]
        prior_cited = _cited_rows(old, old_rows)
        current_cited = _cited_rows(new, new_rows)
        choice_part = (
            _quote_choice_part(case.question, new, current_cited, after_corpus, changed_paths)
            if case.expected_status == "answer"
            else None
        )
        dependencies = {row.authority.path for row in (*prior_cited, *current_cited)}
        expected_rows = set()
        for anchor in case.context + [item for fact in case.facts for item in fact.evidence]:
            row = old_rows.get(anchor.chunk_id)
            if row is None or row.authority.path != anchor.source_path:
                continue
            if (
                anchor.source_id != row.chunk.document_id
                or anchor.locator != row.chunk.locator
                or anchor.source_sha256 != before_documents[row.chunk.document_id].sha256
                or find_exact_excerpt(row.chunk.text, anchor.quote) is None
            ):
                continue
            key = (anchor.chunk_id, anchor.quote)
            if key in expected_rows:
                continue
            expected_rows.add(key)
            dependencies.add(anchor.source_path)
            if reason := _stale_quote_reason(
                anchor, row, current_paths.get(anchor.source_path, []), row.part == choice_part
            ):
                stale.setdefault(case.id, []).append(
                    {"reason": reason, "quote": anchor.quote, **row.record()}
                )
        if dependencies:
            for result in (old, new):
                if result.response is not None:
                    dependencies.update(
                        item.source_path
                        for item in result.trace.evidence
                        if item.source_path in policy_paths
                        and item.chunk_id in result.response.citations
                    )
        affected = dependencies & changed_paths
        if affected or case.id in stale:
            impacts[case.id] = {
                "changed_sources": sorted(affected),
                "before": [row.record() for row in prior_cited],
                "after": [row.record() for row in current_cited],
                "unit_price_changed": _unit_price_changed(prior_cited, current_cited),
                "before_response": old.response.model_dump(mode="json") if old.response else None,
                "after_response": new.response.model_dump(mode="json") if new.response else None,
            }
    return {
        "source_authority_changes": {
            "before": _authority_context(before_policy),
            "after": _authority_context(after_policy),
            "catalogues": authority_changes,
        },
        "source_case_impacts": impacts,
        "stale_quote_expectations": stale,
    }


def regression(
    run: Path,
    docs: Path,
    out: Path,
    *,
    options: BuildOptions = BuildOptions(),
    model: ModelClient | None = None,
    progress=None,
    review_update: bool = False,
) -> dict:
    definition, suite, original = _read_run(run)
    model = model or model_for_definition(definition)
    old_corpus = (
        load_runtime(run / "agent.json", model).corpus
        if any(source.kind == "source_policy" for source in definition.sources)
        else None
    )
    brief = (run / "brief.md").read_text(encoding="utf-8")
    revision_options = {}
    previous_requirements = None
    if review_update:
        suite, original = _revision_baseline(run, suite, original)
        previous_requirements = Requirements.model_validate_json(
            (run / "requirements.json").read_bytes()
        )
        revision_options = {
            "revision_requirements": previous_requirements,
            "budget": RunBudget(options.budget_seconds, options.token_budget),
        }
    result = build_run(
        brief,
        docs,
        out,
        model,
        options=options,
        frozen_suite=suite,
        progress=progress,
        **revision_options,
    )
    report = {"status": result.status, "stop_reason": result.stop_reason}
    if result.status != "completed":
        if review_update:
            report.update(
                approval_eligible=False,
                approval_blockers=["The frozen replay did not complete."],
            )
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
    managed_paths = set()
    changed_evidence = set(changes)
    paired = _paired(original, current)
    if snapshot.source_policy is not None or old_corpus is not None:
        if old_corpus is None:
            old_corpus = load_runtime(run / "agent.json", model).corpus
        if old_corpus.source_policy is not None:
            managed_paths = {entry.path for entry in old_corpus.source_policy.catalogues}
        governance = _catalogue_regression(
            old_corpus, snapshot, suite, original, current, changed_evidence
        )
        changed_evidence.update(governance["source_authority_changes"]["catalogues"])
        report.update(governance)
    source_text: dict[str, list[str]] = {}
    for chunk in snapshot.chunks:
        source_text.setdefault(chunk.document_id, []).append(chunk.text)
    if (policy := snapshot.source_policy) is not None:
        active_paths = {entry.path for entry in policy.catalogues if entry.applies_on(policy.as_of)}
        active_ids = {doc.id for doc in snapshot.documents if doc.path in active_paths}
        for chunk in snapshot.governed_chunks:
            if chunk.document_id in active_ids:
                source_text.setdefault(chunk.document_id, []).append(chunk.text)
    stale = {}
    for case in suite.cases:
        evidence = case.context + [item for fact in case.facts for item in fact.evidence]
        missing = [
            {"source_path": item.source_path, "quote": item.quote}
            for item in evidence
            if item.source_path in changed_evidence
            and item.source_path not in managed_paths
            and not any(
                find_exact_excerpt(section, item.quote) is not None
                for section in source_text.get(item.source_id, [])
            )
        ]
        if missing:
            stale[case.id] = missing
    obsolete = stale.keys() | report.get("stale_quote_expectations", {}).keys()
    report.update(
        source_changes=changes,
        stale_expected_evidence=stale,
        paired=paired,
        regressions=[
            item["case_id"]
            for item in paired
            if item["case_id"] not in obsolete
            and item["before"] == "pass"
            and item["after"] == "fail"
        ],
        newly_unscored=[
            item["case_id"]
            for item in paired
            if item["after"] == "unscored" and item["before"] != "unscored"
        ],
    )
    if previous_requirements is not None:
        budget = revision_options["budget"]
        tracked = model.with_budget(budget) if isinstance(model, JsonModel) else model
        requirements = Requirements.model_validate_json((out / "requirements.json").read_bytes())
        runtime = load_runtime(out / "agent.json", tracked)
        notify = progress or (lambda _: None)
        notify("Checking changed source evidence")

        def save_revision_check(case: CaseResult) -> None:
            folder = out / "traces" / "source-update"
            folder.mkdir(parents=True, exist_ok=True)
            write_json(folder / f"{case.case_id}.json", case)
            notify(f"Checked revised evidence for {case.question}")

        try:
            review = review_revision(
                previous_requirements,
                requirements,
                suite,
                original,
                current,
                runtime,
                tracked,
                budget,
                report,
                on_case=save_revision_check,
            )
        except BudgetExceeded as error:
            report.update(
                status="incomplete",
                stop_reason=f"{error.limit}_budget",
                approval_eligible=False,
                approval_blockers=[
                    "The changed evidence could not be verified within the run budget."
                ],
            )
        else:
            report.update(review.fields)
            if review.fields["approval_eligible"]:
                _save_revision_baseline(out, review.suite, review.scorecard)
            _save_suggested_questions(
                out, requirements, runtime.corpus, tracked, budget, review.suite, notify
            )
        report["usage"] = budget.summary()
        notify("Source revision review finished")
    write_json(out / "regression.json", report)
    return report
