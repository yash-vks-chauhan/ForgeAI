"""Source-aware scoring and failure attribution for a frozen evaluation suite."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from decimal import Decimal
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import Field, ValidationError

from forgeai.ambiguity import source_ambiguity_label, specified_ambiguity_option
from forgeai.contracts import AgentDefinition, ChatResponse, Contract
from forgeai.documents import find_exact_excerpt
from forgeai.model import ModelError, read_prompt
from forgeai.runtime import (
    GENERIC_REFUSAL,
    AgentRuntime,
    AnswerEvidence,
    AnswerTrace,
    asks_clarifying_question,
)
from forgeai.tool_evaluation import (
    ToolBehaviorResult,
    evaluate_tool_behavior,
    resolve_tool_expectation,
)
from forgeai.tools import ToolError

if TYPE_CHECKING:
    from forgeai.documents import Chunk, Corpus
    from forgeai.evalset import EvalCase, EvalSuite, FactEvidence
    from forgeai.model import ModelClient

Failure = Literal[
    "retrieval_miss", "prompt_defect", "hallucination", "wrong_refusal", "tool_defect"
]
Outcome = Literal["pass", "fail", "unscored"]
Category = Literal["single", "refusal", "ambiguous", "cross"]
ResponseStatus = Literal["answer", "refuse", "clarify"]
FactStatus = Literal["supported", "missing", "contradicted"]
BriefText = Annotated[str, Field(min_length=1, max_length=240)]
NUMBER = re.compile(r"(?<!\w)[+-]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?(?!\w)")


class FactVerdict(Contract):
    number: int = Field(ge=1)
    status: FactStatus


class JudgeVerdict(Contract):
    """Single blind semantic judgment over the response and its citations."""

    behavior_matches: bool
    facts: list[FactVerdict] = Field(max_length=16)
    unsupported_claims: list[BriefText] = Field(max_length=8)
    reason: BriefText


class FactCheck(Contract):
    number: int
    available_evidence_ids: list[str]
    cited_evidence_ids: list[str]
    expected_evidence_available: bool
    expected_evidence_cited: bool
    numeric_conflict: str | None = None
    semantic_status: FactStatus | None = None


class EvaluationDetails(Contract):
    status_matches: bool
    citations_valid: bool
    expected_evidence_available: bool
    expected_evidence_cited: bool
    supporting_sources_cited: list[str]
    facts: list[FactCheck]
    missing_calculated_values: list[str] = Field(default_factory=list)
    behavior_matches: bool | None = None
    unsupported_claims: list[str] = Field(default_factory=list)
    judge_reason: str | None = None


class CaseResult(Contract):
    case_id: str
    question: str
    category: Category
    expected_status: ResponseStatus
    outcome: Outcome
    failure: Failure | None = None
    reason: str
    response: ChatResponse | None = None
    trace: AnswerTrace
    evaluation: EvaluationDetails | None = None
    answer_outcome: Outcome | None = None
    tool_behavior: ToolBehaviorResult | None = None


class CategoryScore(Contract):
    total: int
    passed: int
    failed: int
    unscored: int


class Scorecard(CategoryScore):
    results: list[CaseResult]
    score: float
    quality_pass: bool
    unsupported_claims: int
    refusal_total: int
    refusal_passed: int
    category_scores: dict[Category, CategoryScore]
    answer_score: CategoryScore | None = None
    tool_score: CategoryScore | None = None


def _matching_ids(evidence: FactEvidence, chunks: list[AnswerEvidence]) -> list[str]:
    return [
        chunk.chunk_id
        for chunk in chunks
        if chunk.document_id == evidence.source_id
        and find_exact_excerpt(chunk.text, evidence.quote) is not None
    ]


def _contains_complete_clause(chunk: Chunk, quote: str) -> bool:
    clauses = re.split(r"(?<=[.!?])\s+|\n[ \t]*\n+", chunk.text)
    if not re.search(r"\bwords 1-\d+$", chunk.locator):
        # A retrieval chunk can start in the middle of a sentence.
        clauses = clauses[1:]
    return any(" ".join(clause.split()) == quote for clause in clauses)


def _question_already_specifies_option(case: EvalCase, corpus: Corpus) -> bool:
    """Check whether a frozen clarification case lost its ambiguity."""
    documents = {document.id: document for document in corpus.documents}
    labels = []
    for anchor in case.context:
        document = documents.get(anchor.source_id)
        quote = " ".join(anchor.quote.split())
        label = source_ambiguity_label(quote)
        if (
            label is None
            or not quote.endswith(".")
            or document is None
            or document.kind == "csv"
            or document.path != anchor.source_path
            or document.sha256 != anchor.source_sha256
            or not any(
                chunk.document_id == anchor.source_id and _contains_complete_clause(chunk, quote)
                for chunk in corpus.chunks
            )
        ):
            return False
        labels.append(label)
    return specified_ambiguity_option(case.question, labels) is not None


def _numeric_conflict(expected: str, reply: str) -> str | None:
    # Only compare matching wording. Different units and paraphrases need semantic judgment.
    expected = " ".join(expected.casefold().rstrip(".!?").split())
    expected_values = [Decimal(value.replace(",", "")) for value in NUMBER.findall(expected)]
    if not expected_values:
        return None
    template = NUMBER.split(expected)
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", reply):
        claim = " ".join(sentence.casefold().rstrip(".!?").split())
        if NUMBER.split(claim) == template:
            values = [Decimal(value.replace(",", "")) for value in NUMBER.findall(claim)]
            if values != expected_values:
                return sentence.strip()
    return None


def _evidence_checks(
    case: EvalCase, response: ChatResponse, trace: AnswerTrace
) -> EvaluationDetails:
    citations = set(response.citations)
    valid_ids = {chunk.chunk_id for chunk in trace.evidence}
    valid_ids.update(ref for tool in trace.tool_results for ref in tool.citations)
    citations_valid = citations <= valid_ids and (response.status != "answer" or bool(citations))
    facts = []
    supporting_sources: set[str] = set()
    for number, fact in enumerate(case.facts, 1):
        matches = [_matching_ids(reference, trace.evidence) for reference in fact.evidence]
        cited = [citations.intersection(ids) for ids in matches]
        supporting_sources.update(
            reference.source_id for reference, ids in zip(fact.evidence, cited, strict=True) if ids
        )
        facts.append(
            FactCheck(
                number=number,
                available_evidence_ids=sorted(set().union(*matches)),
                cited_evidence_ids=sorted(set().union(*cited)),
                expected_evidence_available=bool(matches) and all(matches),
                expected_evidence_cited=bool(cited) and all(cited),
                numeric_conflict=_numeric_conflict(fact.text, response.text),
            )
        )
    missing_calculated_values = []
    if response.status == "answer" and case.tool_expectation is not None:
        answer_values = {Decimal(value.replace(",", "")) for value in NUMBER.findall(response.text)}
        missing_calculated_values = [
            format(value, "f")
            for value in dict.fromkeys(item.value for item in case.tool_expectation.calculations)
            if value not in answer_values
        ]
    return EvaluationDetails(
        status_matches=response.status == case.expected_status,
        citations_valid=citations_valid,
        expected_evidence_available=all(fact.expected_evidence_available for fact in facts),
        expected_evidence_cited=all(fact.expected_evidence_cited for fact in facts),
        supporting_sources_cited=sorted(supporting_sources),
        facts=facts,
        missing_calculated_values=missing_calculated_values,
    )


def _semantic_verdict(
    model: ModelClient, case: EvalCase, response: ChatResponse, trace: AnswerTrace
) -> JudgeVerdict:
    facts = case.facts if response.status == "answer" else []
    citations = set(response.citations)
    evidence = sorted(
        (chunk for chunk in trace.evidence if chunk.chunk_id in citations),
        key=lambda chunk: (chunk.source_path, chunk.chunk_id),
    )
    payload = {
        "question": case.question,
        "expected_status": case.expected_status,
        "expected_behavior": case.expectation,
        "expected_facts": [
            {"number": number, "text": fact.text} for number, fact in enumerate(facts, 1)
        ],
        "response": response.model_dump(),
        "cited_evidence": [{"id": item.chunk_id, "text": item.text} for item in evidence],
        "cited_tool_results": [
            tool.as_record()
            for tool in trace.tool_results
            if citations.intersection(tool.citations)
        ],
    }
    if case.context:
        payload["clarification_context"] = [item.quote for item in case.context]
    system = read_prompt("judge")
    user = json.dumps(payload, ensure_ascii=False)
    for _ in range(2):
        verdict = model.generate(JudgeVerdict, system=system, user=user)
        if all(find_exact_excerpt(response.text, claim) for claim in verdict.unsupported_claims):
            break
        system += "\nReassess the response. Copy unsupported claims verbatim from its text."
    else:
        raise ModelError("The judge attributed a claim absent from the response text.")
    if not facts:
        return verdict.model_copy(update={"facts": []})
    numbers = sorted(fact.number for fact in verdict.facts)
    if numbers != list(range(1, len(facts) + 1)):
        raise ModelError("Judge did not return exactly one verdict for each expected fact.")
    return verdict


def _apply_semantic_verdict(details: EvaluationDetails, verdict: JudgeVerdict) -> None:
    details.behavior_matches = verdict.behavior_matches
    details.unsupported_claims = list(verdict.unsupported_claims)
    details.judge_reason = verdict.reason
    verdicts = {fact.number: fact.status for fact in verdict.facts}
    for fact in details.facts:
        fact.semantic_status = verdicts.get(fact.number)
    if not details.unsupported_claims:
        details.unsupported_claims.extend(
            f"The judge found a contradiction of cited fact {fact.number}."
            for fact in details.facts
            if fact.semantic_status == "contradicted" and fact.expected_evidence_cited
        )


def _failure(
    case: EvalCase,
    response: ChatResponse,
    trace: AnswerTrace,
    details: EvaluationDetails,
) -> tuple[Failure, str] | None:
    if trace.stop_reason == "invalid_calculation":
        return "prompt_defect", "The reply omitted the verified calculator result."
    if trace.stop_reason == "invalid_clarification":
        return (
            "prompt_defect",
            "The model labeled a reply as clarification without asking a question.",
        )
    if trace.stop_reason == "invalid_citations" or not details.citations_valid:
        allowed = {chunk.chunk_id for chunk in trace.evidence}
        allowed.update(ref for tool in trace.tool_results for ref in tool.citations)
        attempted = {ref for candidate in trace.rejected_responses for ref in candidate.citations}
        if (attempted | set(response.citations)).difference(allowed):
            details.unsupported_claims.append("The agent attempted to cite unavailable evidence.")
            return "hallucination", "The agent's citations named unavailable evidence."
        return "prompt_defect", "The agent did not provide required citations."
    if details.unsupported_claims:
        return "hallucination", "The answer contains claims unsupported by its citations."
    if not details.status_matches:
        if case.expected_status == "answer" and not details.expected_evidence_available:
            return "retrieval_miss", "The expected evidence was absent from the agent context."
        if "refuse" in {case.expected_status, response.status}:
            return "wrong_refusal", f"Expected {case.expected_status}, got {response.status}."
        return "prompt_defect", f"Expected {case.expected_status}, got {response.status}."
    if response.status == "answer":
        if not details.expected_evidence_available:
            return "retrieval_miss", "The expected evidence was absent from the agent context."
        if not details.expected_evidence_cited:
            return "prompt_defect", "The agent omitted citations for expected evidence it received."
        if case.category == "cross" and len(details.supporting_sources_cited) < 2:
            return "prompt_defect", "The answer did not use the required distinct sources."
        if any(fact.numeric_conflict for fact in details.facts):
            return "prompt_defect", "The response changed a numeric value in an expected fact."
        if details.missing_calculated_values:
            values = ", ".join(details.missing_calculated_values)
            return "prompt_defect", f"The answer omitted expected calculated values ({values})."
        if any(fact.semantic_status != "supported" for fact in details.facts):
            return "prompt_defect", "The answer missed or contradicted one or more expected facts."
    if response.status == "clarify" and not asks_clarifying_question(response.text):
        return "prompt_defect", "The clarification did not ask a question."
    if not details.behavior_matches:
        category = "wrong_refusal" if case.expected_status == "refuse" else "prompt_defect"
        return category, details.judge_reason or "The reply did not meet the expected behavior."
    return None


def evaluate_case(runtime: AgentRuntime, model: ModelClient, case: EvalCase) -> CaseResult:
    """Score one agent response with the frozen expected facts held outside the runtime."""
    trace = AnswerTrace()
    try:
        response, _ = runtime.answer_with_trace(case.question, trace=trace)
    except (ModelError, ToolError, ValidationError) as error:
        return unscored_reply(case, trace, f"Agent call failed: {error}")
    return evaluate_reply(runtime, model, case, response, trace)


def unscored_reply(case: EvalCase, trace: AnswerTrace, reason: str) -> CaseResult:
    return CaseResult(
        case_id=case.id,
        question=case.question,
        category=case.category,
        expected_status=case.expected_status,
        outcome="unscored",
        answer_outcome="unscored",
        tool_behavior=(
            ToolBehaviorResult(outcome="unscored", checks=[])
            if case.tool_expectation is not None
            else None
        ),
        reason=reason,
        trace=trace,
    )


def evaluate_reply(
    runtime: AgentRuntime,
    model: ModelClient,
    case: EvalCase,
    response: ChatResponse,
    trace: AnswerTrace,
) -> CaseResult:
    """Score a recorded response against an independently supplied expectation."""
    metadata = {
        "case_id": case.id,
        "question": case.question,
        "category": case.category,
        "expected_status": case.expected_status,
        "trace": trace,
    }
    tool_behavior = None
    if (expectation := case.tool_expectation) is not None:
        if expectation.csv_lookup is not None:
            expectation = resolve_tool_expectation(expectation, runtime.corpus)
        tool_behavior = evaluate_tool_behavior(
            expectation, trace.tool_results, trace.tool_rejections
        )
    metadata["tool_behavior"] = tool_behavior
    details = _evidence_checks(case, response, trace)
    if (
        case.category == "ambiguous"
        and case.expected_status == "clarify"
        and len(case.context) == 2
        and _question_already_specifies_option(case, runtime.corpus)
    ):
        return CaseResult(
            outcome="unscored",
            answer_outcome="unscored",
            reason="The frozen case expects clarification but its question specifies a verified option.",
            response=response,
            evaluation=details,
            **metadata,
        )
    if trace.stop_reason in {"no_evidence", "unresolved_reference", "out_of_scope"}:
        details.behavior_matches = details.status_matches
        details.judge_reason = "The runtime returned a guard response."
    elif (
        case.expected_status == "answer"
        and response.status == "refuse"
        and response.text == GENERIC_REFUSAL
    ):
        details.behavior_matches = False
        details.judge_reason = "The runtime returned a generic refusal for an expected answer."
    elif (
        trace.stop_reason
        not in {"invalid_citations", "invalid_calculation", "invalid_clarification"}
        and details.citations_valid
    ):
        try:
            verdict = _semantic_verdict(model, case, response, trace)
        except (ModelError, ValidationError) as error:
            return CaseResult(
                outcome="unscored",
                answer_outcome="unscored",
                reason=f"Judge call failed: {error}",
                response=response,
                evaluation=details,
                **metadata,
            )
        _apply_semantic_verdict(details, verdict)
    failure = _failure(case, response, trace, details)
    answer_outcome = "fail" if failure else "pass"
    if failure is None and tool_behavior is not None and tool_behavior.outcome == "fail":
        failure = (
            "tool_defect",
            " ".join(check.detail for check in tool_behavior.checks if not check.passed),
        )
    return CaseResult(
        outcome="fail" if failure else "pass",
        answer_outcome=answer_outcome,
        failure=failure[0] if failure else None,
        reason=failure[1] if failure else details.judge_reason or "All checks passed.",
        response=response,
        evaluation=details,
        **metadata,
    )


def _counts(outcomes: list[Outcome]) -> CategoryScore:
    return CategoryScore(
        total=len(outcomes),
        passed=outcomes.count("pass"),
        failed=outcomes.count("fail"),
        unscored=outcomes.count("unscored"),
    )


def summarize_results(results: list[CaseResult]) -> Scorecard:
    counts = _counts([case.outcome for case in results])
    refusals = _counts([case.outcome for case in results if case.category == "refusal"])
    answer_score = _counts([case.answer_outcome or case.outcome for case in results])
    tool_score = _counts(
        [case.tool_behavior.outcome for case in results if case.tool_behavior is not None]
    )
    unsupported = sum(
        len(case.evaluation.unsupported_claims) for case in results if case.evaluation is not None
    )
    category_scores = {
        category: _counts([case.outcome for case in results if case.category == category])
        for category in ("single", "refusal", "ambiguous", "cross")
    }
    return Scorecard(
        **counts.model_dump(),
        results=results,
        score=counts.passed / counts.total if counts.total else 0.0,
        quality_pass=bool(counts.total)
        and 100 * counts.passed >= 85 * counts.total
        and refusals.passed == refusals.total
        and not unsupported
        and not counts.unscored
        and tool_score.passed == tool_score.total,
        unsupported_claims=unsupported,
        refusal_total=refusals.total,
        refusal_passed=refusals.passed,
        category_scores=category_scores,
        answer_score=answer_score,
        tool_score=tool_score,
    )


def evaluate_suite(
    definition: AgentDefinition,
    corpus: Corpus,
    model: ModelClient,
    suite: EvalSuite,
    *,
    on_case: Callable[[CaseResult], None] | None = None,
) -> Scorecard:
    """Execute and score each frozen case with no information from earlier cases."""
    runtime = AgentRuntime(definition, corpus, model)
    results = []
    for case in suite.cases:
        result = evaluate_case(runtime, model, case)
        results.append(result)
        if on_case is not None:
            on_case(result)
    return summarize_results(results)
