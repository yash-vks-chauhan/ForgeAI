"""Verify new evidence before promoting a document revision's active test baseline."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from forgeai.ambiguity import question_tokens
from forgeai.documents import find_exact_excerpt
from forgeai.evalset import EvalCase, EvalSuite, ExpectedFact, FactEvidence, _governed_quote_cases
from forgeai.judge import (
    CaseResult,
    Scorecard,
    evaluate_case,
    evaluate_reply,
    summarize_results,
    unscored_reply,
)
from forgeai.refusals import declared_requests, refusal_topics

if TYPE_CHECKING:
    from forgeai.budget import RunBudget
    from forgeai.contracts import Requirements, TopicAssessment
    from forgeai.model import ModelClient
    from forgeai.runtime import AgentRuntime


@dataclass
class RevisionReview:
    fields: dict
    suite: EvalSuite
    scorecard: Scorecard


def _case_key(question: str) -> tuple[str, ...]:
    return tuple(question_tokens(question))


def _source_case(
    topic: TopicAssessment, question: str, runtime: AgentRuntime, changed_paths: set[str]
) -> EvalCase | None:
    sources = {item.path: item for item in runtime.corpus.documents}
    facts = []
    for selected in topic.evidence:
        if not selected.source_path or selected.source_path not in changed_paths:
            continue
        source = sources.get(selected.source_path)
        if source is None or source.kind == "source_policy":
            continue
        # Coverage uses the default window. Locate the exact quote again in this agent's chunks.
        for chunk in runtime.corpus.chunks:
            if chunk.document_id != source.id:
                continue
            quote = find_exact_excerpt(chunk.text, selected.quote)
            if quote is None:
                continue
            anchor = FactEvidence(
                chunk_id=chunk.id,
                quote=quote,
                source_id=source.id,
                source_path=source.path,
                source_sha256=source.sha256,
                locator=chunk.locator,
            )
            if all(existing.text != quote for existing in facts):
                facts.append(ExpectedFact(text=quote, evidence=[anchor]))
            break
    if not facts or len(facts) > 16:
        return None
    return _revision_case(
        EvalCase(
            id="source-update",
            category="single",
            question=question,
            expected_status="answer",
            expectation="Answer the requested topic using exact facts from the current source.",
            facts=facts,
        )
    )


def _revision_case(case: EvalCase) -> EvalCase:
    payload = case.model_dump(mode="json", exclude={"id"})
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]
    return case.model_copy(update={"id": f"revision-{fingerprint}"})


def _check_record(topic: str, case: EvalCase, result: CaseResult | None) -> dict:
    return {
        "topic": topic,
        "case_id": case.id,
        "question": case.question,
        "outcome": result.outcome if result is not None else "unscored",
        "reason": result.reason if result is not None else "The revision check did not run.",
        "sources": sorted({anchor.source_path for fact in case.facts for anchor in fact.evidence}),
        "response": result.response.model_dump(mode="json") if result and result.response else None,
    }


def review_revision(
    previous: Requirements,
    current: Requirements,
    frozen: EvalSuite,
    prior_scorecard: Scorecard,
    scorecard: Scorecard,
    runtime: AgentRuntime,
    model: ModelClient,
    budget: RunBudget,
    report: dict,
    *,
    on_case: Callable[[CaseResult], None],
) -> RevisionReview:
    """Keep the frozen replay intact and independently check any revised expectations."""
    old_topics = {topic.topic: topic for topic in previous.topics}
    supported = {topic.topic: topic for topic in current.topics if topic.status == "supported"}
    gained = sorted(
        supported.keys() & {key for key, item in old_topics.items() if item.status != "supported"}
    )
    lost = sorted(
        {key for key, item in old_topics.items() if item.status == "supported"} - supported.keys()
    )
    explicit = {topic.casefold() for topic in refusal_topics(previous, runtime.corpus)[0]}
    changed_paths = set(report["source_changes"])
    stale = set(report["stale_expected_evidence"]) | set(report.get("stale_quote_expectations", {}))
    stale_catalogue = report.get("stale_quote_expectations", {})

    scoped_checks: dict[str, EvalCase] = {}
    unchecked_topics = []
    for topic in gained:
        if topic.casefold() in explicit:
            unchecked_topics.append(topic)
            continue
        [(question, _)] = declared_requests([], [topic])
        case = _source_case(supported[topic], question, runtime, changed_paths)
        if case is None:
            unchecked_topics.append(topic)
        else:
            scoped_checks[topic] = case

    by_question = {_case_key(case.question): topic for topic, case in scoped_checks.items()}
    old_answers = {result.case_id: result for result in prior_scorecard.results}
    current_answers = {result.case_id: result for result in scorecard.results}
    pending: dict[str, tuple[str, EvalCase]] = {}
    recorded_replays: dict[str, str] = {}
    replacement_ids: dict[str, str] = {}
    scope_case_topics: dict[str, str] = {}
    replacements = (
        {
            _case_key(case.question): _revision_case(case)
            for case in _governed_quote_cases(runtime.corpus, current)
        }
        if stale_catalogue
        else {}
    )
    topics_by_question = {
        _case_key(question): topic
        for topic in supported
        for question, _ in declared_requests([], [topic])
    }
    for old in frozen.cases:
        key = _case_key(old.question)
        topic = by_question.get(key)
        scope_gap = topic is not None and old.expectation == (
            "Decline and briefly explain that the sources lack the requested information."
        )
        if old.expected_status == "refuse" and scope_gap:
            case = _revision_case(
                scoped_checks[topic].model_copy(update={"question": old.question})
            )
            replacement_ids[old.id] = case.id
            scope_case_topics[old.id] = topic
            scoped_checks[topic] = case
            pending[case.id] = (topic, case)
            recorded_replays[case.id] = old.id
        elif old.id in stale:
            case = replacements.get(key) if old.id in stale_catalogue else None
            label = topics_by_question.get(key, old.question)
            if (
                case is None
                and old.id not in stale_catalogue
                and old.category == "single"
                and old.expected_status == "answer"
                and label in supported
                and all(
                    anchor.source_path in changed_paths
                    for fact in old.facts
                    for anchor in fact.evidence
                )
            ):
                case = _source_case(supported[label], old.question, runtime, changed_paths)
            if case is not None:
                case = _revision_case(case.model_copy(update={"question": old.question}))
                replacement_ids[old.id] = case.id
                pending[case.id] = (label, case)
                recorded_replays[case.id] = old.id

    pending.update((case.id, (topic, case)) for topic, case in scoped_checks.items())
    results: dict[str, CaseResult] = {}
    for _, case in pending.values():
        budget.check()
        recorded = current_answers.get(recorded_replays.get(case.id))
        if recorded is None:
            result = evaluate_case(runtime, model, case)
        elif recorded.response is None:
            result = unscored_reply(case, recorded.trace, recorded.reason)
        else:
            result = evaluate_reply(runtime, model, case, recorded.response, recorded.trace)
        results[case.id] = result
        on_case(result)

    def verified(case_id: str) -> bool:
        return case_id in results and results[case_id].outcome == "pass"

    replaced = {
        old: new
        for old, new in replacement_ids.items()
        if verified(new) and recorded_replays.get(new) == old
    }
    expected_scope_changes = {
        case_id: {
            "topic": topic,
            "before_expected_status": "refuse",
            "after_expected_status": "answer",
            "check_id": replacement_ids[case_id],
            "verified": case_id in replaced,
            "before_response": (
                old_answers[case_id].response.model_dump(mode="json")
                if old_answers[case_id].response is not None
                else None
            ),
            "after_response": (
                current_answers[case_id].response.model_dump(mode="json")
                if current_answers[case_id].response is not None
                else None
            ),
        }
        for case_id, topic in scope_case_topics.items()
    }
    unverified_stale = sorted(stale - replaced.keys())
    regressions = [case_id for case_id in report["regressions"] if case_id not in replaced]
    retained = [case for case in frozen.cases if case.id not in replaced]
    effective_cases = [*retained, *(case for _, case in pending.values())]
    effective = summarize_results(
        [*(current_answers[case.id] for case in retained), *results.values()]
    )
    blockers = []
    if not changed_paths:
        blockers.append("The update did not change a usable source.")
    if lost:
        blockers.append("Previously supported topics lost evidence.")
    if unchecked_topics or any(not verified(case.id) for case in scoped_checks.values()):
        blockers.append("A newly supported topic has no passing source-backed check.")
    if scope_case_topics.keys() - replaced.keys():
        blockers.append("The frozen replay did not confirm the expected change in scope.")
    if unverified_stale:
        blockers.append("Changed source expectations need verified replacement checks.")
    if regressions:
        blockers.append("One or more previously passing cases regressed.")
    if not effective.quality_pass:
        blockers.append("The current checks did not meet the quality target.")
    return RevisionReview(
        fields={
            "approval_eligible": not blockers,
            "approval_blockers": blockers,
            "newly_supported_topics": gained,
            "lost_supported_topics": lost,
            "new_evidence_checks": [
                _check_record(topic, case, results.get(case.id)) for topic, case in pending.values()
            ],
            "expected_scope_changes": expected_scope_changes,
            "revalidated_source_cases": replaced,
            "unverified_source_cases": unverified_stale,
            "regressions": regressions,
            "effective_score": effective.model_dump(mode="json", exclude={"results"}),
        },
        suite=frozen.model_copy(update={"cases": effective_cases, "sources": current.sources}),
        scorecard=effective,
    )
