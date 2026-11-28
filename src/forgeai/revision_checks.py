"""Verify new evidence before promoting a document revision's active test baseline."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from forgeai.ambiguity import question_tokens, source_ambiguity_label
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
from forgeai.scope_guards import requests_opening_hours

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


_CLOCK_TIME = re.compile(
    r"""(?<![\w:])
        (?:
            (?P<hour12>0?[1-9]|1[0-2])
            (?:[^\S\r\n]*:[^\S\r\n]*(?P<minute12>[0-5][0-9]))?[^\S\r\n]*
            (?P<meridiem>[ap])\.?m\.?
          | (?P<hour24>[01]?[0-9]|2[0-3])[^\S\r\n]*:[^\S\r\n]*(?P<minute24>[0-5][0-9])
          | (?P<boundary>noon|midnight)
        )
        (?![\w:])""",
    re.IGNORECASE | re.VERBOSE,
)


def _case_key(question: str) -> tuple[str, ...]:
    return tuple(question_tokens(question))


def _clock_times(text: str) -> set[int]:
    times = set()
    for value in _CLOCK_TIME.finditer(text):
        if value["hour12"]:
            hour = int(value["hour12"]) % 12 + (12 if value["meridiem"].lower() == "p" else 0)
            times.add(60 * hour + int(value["minute12"] or "0"))
        elif value["hour24"]:
            times.add(60 * int(value["hour24"]) + int(value["minute24"]))
        else:
            times.add(720 if value["boundary"].lower() == "noon" else 0)
    return times


def _check_schedule_times(case: EvalCase, result: CaseResult) -> CaseResult:
    """Record a missing clock value independently of the semantic verdict."""
    if (
        result.outcome == "fail"
        or result.response is None
        or result.response.status != "answer"
        or not requests_opening_hours(case.question)
    ):
        return result
    expected = set().union(*(_clock_times(fact.text) for fact in case.facts))
    missing = expected - _clock_times(result.response.text)
    if not missing:
        return result
    times = ", ".join(f"{value // 60:02d}:{value % 60:02d}" for value in sorted(missing))
    return result.model_copy(
        update={
            "outcome": "fail",
            "answer_outcome": "fail",
            "failure": "prompt_defect",
            "reason": f"The recorded reply omitted these documented opening or closing times: {times}.",
        }
    )


def _schedule_facts(question: str, facts: list[ExpectedFact]) -> list[ExpectedFact]:
    """Include the named facility's quotes when the evidence identifies it explicitly."""
    if not requests_opening_hours(question):
        return facts
    normalized_question = f" {' '.join(_case_key(question))} "
    labeled = [
        (" ".join(_case_key(source_ambiguity_label(fact.text) or "")), fact) for fact in facts
    ]
    mentioned = {label for label, _ in labeled if label and f" {label} " in normalized_question}
    if not mentioned:
        return facts
    return [fact for label, fact in labeled if not label or label in mentioned]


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
    facts = _schedule_facts(question, facts)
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
        result = _check_schedule_times(case, result)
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
    retained = [case for case in frozen.cases if case.id not in replaced]
    retained_results = [_check_schedule_times(case, current_answers[case.id]) for case in retained]
    schedule_failures = [
        result
        for result in retained_results
        if result.outcome == "fail" and current_answers[result.case_id].outcome != "fail"
    ]
    for result in schedule_failures:
        on_case(result)
    regressions = [case_id for case_id in report["regressions"] if case_id not in replaced]
    regressions.extend(
        result.case_id
        for result in schedule_failures
        if old_answers[result.case_id].outcome == "pass"
    )
    effective_cases = [*retained, *(case for _, case in pending.values())]
    effective = summarize_results([*retained_results, *results.values()])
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
            "schedule_verification_failures": [
                {
                    "case_id": result.case_id,
                    "question": result.question,
                    "reason": result.reason,
                    "raw_outcome": current_answers[result.case_id].outcome,
                    "response": result.response.model_dump(mode="json"),
                }
                for result in schedule_failures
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
