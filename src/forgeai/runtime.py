"""Generic runtime for any saved ForgeAI agent definition."""

from __future__ import annotations

import json
import re
from decimal import Decimal
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, create_model

from forgeai.branch_clarification import try_branch_clarification
from forgeai.catalogue_clarification import (
    CatalogueClarification,
    CatalogueFollowUp,
    try_catalogue_clarification,
)
from forgeai.catalogue_lookup import prepare_catalogue_lookup
from forgeai.catalogue_quote import (
    has_rental_price_sources,
    is_rental_price_request,
    prepare_catalogue_quote,
    prepare_rental_deposit,
    rental_lookup_topics,
    requests_rental_stock,
    try_rental_policy,
)
from forgeai.contracts import ChatResponse, Contract
from forgeai.loan_schedule import try_loan_schedule
from forgeai.model import read_prompt
from forgeai.policy_availability import try_policy_availability
from forgeai.policy_limits import (
    try_documented_action_refusal,
    try_documented_authorization,
    try_named_pickup_location,
    try_shared_alias_name,
    try_unlisted_loan_variant,
)
from forgeai.policy_obligations import try_policy_obligations
from forgeai.policy_permissions import try_contextual_ask_permission, try_policy_permission
from forgeai.prose_clarification import ProseClarification, try_prose_clarification
from forgeai.purchase_quote import prepare_purchase_quote
from forgeai.schedule_lookups import is_schedule_lookup_question, schedule_lookup_cases
from forgeai.scope_guards import (
    excludes_outside_service_pricing,
    excludes_policy_subjects,
    explicit_exclusions,
    missing_opening_hours,
    requests_excluded_action,
    requests_opening_hours,
    supports_policy_subject,
)
from forgeai.tools import (
    TOOL_DESCRIPTIONS,
    ToolArgumentsError,
    ToolError,
    ToolRegistry,
    ToolResult,
    calculation_label_key,
)

if TYPE_CHECKING:
    from forgeai.contracts import AgentDefinition
    from forgeai.documents import Chunk, Corpus
    from forgeai.model import ModelClient

MAX_TOOL_CALLS = 2
GENERIC_REFUSAL = (
    "This request falls outside what I can answer from the supplied sources and scope."
)
QUESTION_LIST_HEADER = re.compile(
    r"(?:questions|answer (?:all|both|each)(?: of)? (?:the )?(?:parts|questions))\s*:",
    re.IGNORECASE,
)
NUMBERED_QUESTION = re.compile(r"(\d+)[.)]\s+(.+[?？])")
QUESTION_WORD = r"(?:what|which|how|when|where|why)"
SHARED_CONTEXT = re.compile(
    r"(?P<context>(?:i am|i'm|i have|we are|we're|we have) [^.!?]+\.) +", re.I
)
QUESTION_CLAUSE = re.compile(
    r"(?:(?:what|which|how)(?: [\w'-]+){0,7}|when|where|why) "
    r"(?:am|are|can|could|did|do|does|has|have|is|may|might|must|should|was|were|will|would) "
    r"[^,;]+",
    re.I,
)
QUESTION_SEPARATOR = re.compile(rf", +(?:and +)?(?={QUESTION_WORD}\b)", re.I)
DEPENDENT_CLAUSE = re.compile(
    r"\b(?:it|its|they|them|their|that|these|those|there|former|latter|same|then|otherwise)\b", re.I
)
QUESTION_CONDITION = re.compile(r"\b(?:if|unless|assuming)\b", re.I)
ANSWER_NUMBER = re.compile(
    r"(?<![\w.-])[+\-−]?(?:(?:\d{1,2}(?:,\d{2})*,\d{3}|\d{1,3}(?:,\d{3})+|\d+)"
    r"(?:\.\d+)?|\.\d+)(?!\w|[.,]\d)"
)
ANSWER_HEADING = re.compile(r"^#{1,6}\s|^(?:\*\*|__)[^:=]+(?:\*\*|__)$")
# A standalone question with only a pronoun for its object has no prior turn
# from which to resolve that reference.
UNRESOLVED_REFERENCE = re.compile(
    r"^(?:can|could|may|should|must|do|does|would|will)\s+"
    r"(?:i|we|you|they|he|she)\s+(?:[a-z'-]+\s+){1,3}"
    r"(?:it|them|this one|that one|these|those)\s*[?!.]*$",
    re.IGNORECASE,
)


class ToolPlan(BaseModel):
    """One proposed tool call, validated again against the runtime allowlist."""

    model_config = ConfigDict(extra="forbid")

    tool_id: Literal["none", "csv_lookup", "calculator", "current_date", "weather_forecast"]
    arguments: dict[str, str | int | float] = Field(max_length=4)


class ScopeDecision(Contract):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"x-max-output-tokens": 64})

    in_scope: bool


class AnswerEvidence(Contract):
    chunk_id: str
    document_id: str
    source_path: str
    locator: str
    text: str


class AnswerTrace(Contract):
    follow_up: CatalogueFollowUp | None = Field(default=None, exclude=True)
    retrieved_chunk_ids: list[str] = Field(default_factory=list)
    evidence: list[AnswerEvidence] = Field(default_factory=list)
    tool_results: list[ToolResult] = Field(default_factory=list)
    tool_rejections: list[str] = Field(default_factory=list)
    rejected_responses: list[ChatResponse] = Field(default_factory=list)
    stop_reason: (
        Literal[
            "generated",
            "unresolved_reference",
            "no_evidence",
            "out_of_scope",
            "invalid_citations",
            "invalid_calculation",
            "invalid_clarification",
        ]
        | None
    ) = None


def _scope_refusal(
    trace: AnswerTrace, reason: str = "This request is outside the agent's scope."
) -> ChatResponse:
    trace.stop_reason = "out_of_scope"
    return ChatResponse(status="refuse", text=reason, citations=[])


def asks_clarifying_question(text: str) -> bool:
    return any(line.rstrip().endswith(("?", "？")) for line in text.splitlines())


def _numbered_questions(question: str) -> list[str]:
    lines = [line.strip() for line in question.splitlines() if line.strip()]
    if lines and QUESTION_LIST_HEADER.fullmatch(lines[0]):
        lines = lines[1:]
    if not 2 <= len(lines) <= 4:
        return []
    parts = []
    for index, line in enumerate(lines, start=1):
        match = NUMBERED_QUESTION.fullmatch(line)
        if not match or match[1] != str(index):
            return []
        parts.append(match[2])
    return parts


def _conversational_questions(question: str) -> list[str]:
    """Separate explicit questions while preserving a shared statement of user context."""
    if not question.endswith(("?", "？")) or "\n" in question:
        return []
    preface = SHARED_CONTEXT.match(question)
    body = question[preface.end() : -1] if preface else question[:-1]
    if any(character in body for character in '.?!！？"“”()') or QUESTION_CONDITION.search(body):
        return []
    parts = QUESTION_SEPARATOR.split(body, maxsplit=4)
    if not 2 <= len(parts) <= 4 or not all(QUESTION_CLAUSE.fullmatch(part) for part in parts):
        return []
    if any(DEPENDENT_CLAUSE.search(part) for part in parts[1:]):
        return []
    context = f"{preface['context']} " if preface else ""
    return [f"{context}{part[0].upper()}{part[1:]}?" for part in parts]


def _answer_numbers(text: str) -> set[Decimal]:
    return {
        Decimal(value.replace(",", "").replace("−", "-")) for value in ANSWER_NUMBER.findall(text)
    }


def _shows_calculation(response: ChatResponse, tool_results: list[ToolResult]) -> bool:
    if response.status != "answer":
        return True
    calculations = [result for result in tool_results if result.tool_id == "calculator"]
    if not calculations:
        return True
    lines = [
        line
        for value in response.text.splitlines()
        if (line := value.strip()) and not ANSWER_HEADING.search(line)
    ]
    if not lines:
        return False
    for result in calculations:
        if not set(response.citations).intersection(result.citations):
            continue
        bundle = result.data.get("results")
        if bundle is None:
            if Decimal(str(result.data["value"])) not in _answer_numbers("\n".join(lines)):
                return False
            continue

        expected = {calculation_label_key(item["label"]): Decimal(item["value"]) for item in bundle}
        labels = sorted(expected, key=len, reverse=True)
        patterns = [r"[\s_-]+".join(map(re.escape, label.split())) for label in labels]
        matcher = re.compile(r"(?<!\w)(?:" + "|".join(patterns) + r")(?!\w)", re.IGNORECASE)
        shown = set()
        for line in lines:
            matches = list(matcher.finditer(line))
            for index, label in enumerate(matches):
                key = calculation_label_key(label[0])
                end = matches[index + 1].start() if index + 1 < len(matches) else len(line)
                if expected[key] in _answer_numbers(line[label.end() : end]):
                    shown.add(key)
        if shown != expected.keys():
            return False
    return True


class AgentRuntime:
    def __init__(self, definition: AgentDefinition, corpus: Corpus, model: ModelClient) -> None:
        self.definition = definition
        self.corpus = corpus
        self.model = model
        self.registry = ToolRegistry(corpus, definition.tool_ids)
        self._sources = {document.id: document for document in corpus.documents}
        self._chunks = {chunk.id: chunk for chunk in corpus.chunks}
        self._chat_prompt = read_prompt("chat").strip()
        self._scope_prompt = read_prompt("scope").strip()
        self._explicit_exclusions = explicit_exclusions(definition.system_prompt)
        self._missing_opening_hours = missing_opening_hours(definition.system_prompt)
        self._tool_prompt = read_prompt("tools").strip() if definition.tool_ids else ""

    def _trace_evidence(self, chunks: list[Chunk]) -> list[AnswerEvidence]:
        return [
            AnswerEvidence(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                source_path=self._sources[chunk.document_id].path,
                locator=str(chunk.locator),
                text=chunk.text,
            )
            for chunk in chunks
        ]

    def _evidence(self, records: list[AnswerEvidence]) -> list[dict[str, str]]:
        return [
            {
                "id": item.chunk_id,
                "source": item.source_path,
                "locator": item.locator,
                "text": item.text,
            }
            for item in records
        ]

    def _source_reply(
        self, response: ChatResponse, evidence: tuple[Chunk, ...], trace: AnswerTrace
    ) -> ChatResponse:
        trace.retrieved_chunk_ids = list(
            dict.fromkeys([*trace.retrieved_chunk_ids, *(item.id for item in evidence)])
        )
        trace.evidence = self._trace_evidence(
            [self._chunks[ident] for ident in trace.retrieved_chunk_ids]
        )
        trace.stop_reason = "out_of_scope" if response.status == "refuse" else "generated"
        return response

    def _tool_results(
        self, question: str, evidence: list[dict[str, str]], trace: AnswerTrace
    ) -> None:
        available = {tool_id: TOOL_DESCRIPTIONS[tool_id] for tool_id in self.definition.tool_ids}
        if self.corpus.source_policy is not None:
            available.pop("csv_lookup", None)
            available.pop("calculator", None)
        if not available:
            return
        csv_catalog = (
            [
                {"document_id": doc.id, "path": doc.path, "columns": list(doc.columns)}
                for doc in self.corpus.documents
                if doc.id in self.corpus.csv_rows
            ]
            if "csv_lookup" in available
            else []
        )
        for _ in range(min(MAX_TOOL_CALLS, len(available))):
            available_id = Literal[("none", *available)]
            plan_schema = create_model(
                "AvailableToolPlan", __base__=ToolPlan, tool_id=(available_id, ...)
            )
            context = {
                "question": question,
                "evidence": evidence,
                "available_tools": available,
                "csv_catalog": csv_catalog if "csv_lookup" in available else [],
                "tool_results": [result.as_record() for result in trace.tool_results],
            }
            plan = self.model.generate(
                plan_schema,
                system=self._tool_prompt + "\n\nAgent profile:\n" + self.definition.system_prompt,
                user=json.dumps(context, ensure_ascii=False),
            )
            if plan.tool_id == "none":
                break
            if plan.tool_id not in available:
                raise ToolError(f"Tool plan selected unavailable tool {plan.tool_id!r}.")
            try:
                result = self.registry.run(plan.tool_id, plan.arguments)
            except ToolArgumentsError as error:
                trace.tool_rejections.append(str(error))
                corrected = self.model.generate(
                    self.registry.argument_model(plan.tool_id),
                    system=(
                        self._tool_prompt
                        + "\nReturn only the exact arguments for the selected tool. "
                        + "Copy document IDs and column names from the CSV catalog."
                    ),
                    user=json.dumps(
                        {
                            **context,
                            "selected_tool": plan.tool_id,
                            "previous": plan.arguments,
                            "validation_error": str(error),
                        },
                        ensure_ascii=False,
                    ),
                )
                arguments = corrected.model_dump()
                arguments.update(
                    {
                        key: value
                        for key, value in plan.arguments.items()
                        if key in arguments and key not in error.fields
                    }
                )
                try:
                    result = self.registry.run(plan.tool_id, arguments)
                except ToolArgumentsError as retry_error:
                    trace.tool_rejections.append(str(retry_error))
                    del available[plan.tool_id]
                    continue
            trace.tool_results.append(result)
            del available[plan.tool_id]

    def answer(self, question: str) -> ChatResponse:
        response, _ = self.answer_with_trace(question)
        return response

    def answer_with_trace(
        self, question: str, *, trace: AnswerTrace | None = None
    ) -> tuple[ChatResponse, AnswerTrace]:
        """Answer a question and retain the evidence used in this run."""
        trace = trace if trace is not None else AnswerTrace()
        question = question.strip()
        if not question:
            raise ValueError("A question is required.")
        numbered = _numbered_questions(question)
        if numbered:
            return self._answer_parts(numbered, trace), trace
        structured = self._structured_response(question, trace)
        if structured is not None:
            return structured, trace
        parts = _conversational_questions(question)
        if parts:
            return self._answer_parts(parts, trace), trace
        return self._answer_single(question, trace), trace

    def _structured_response(self, question: str, trace: AnswerTrace) -> ChatResponse | None:
        rental = try_rental_policy(question, self.corpus)
        if rental is not None:
            response, evidence, subjects = rental
            if response.status == "answer":
                if excludes_policy_subjects(self.definition.system_prompt, *subjects):
                    return _scope_refusal(trace)
                declared = any(
                    supports_policy_subject(
                        self.definition.system_prompt, subject, include_summary=True
                    )
                    for subject in subjects
                )
                if not declared and not self._in_scope(question, response.text):
                    return _scope_refusal(trace)
            return self._source_reply(response, evidence, trace)
        if requests_rental_stock(question) and has_rental_price_sources(self.registry):
            return _scope_refusal(
                trace, "The supplied sources do not show live stock or availability."
            )
        if requests_excluded_action(question, self._explicit_exclusions):
            return _scope_refusal(trace)
        if excludes_outside_service_pricing(self.definition.system_prompt, question):
            return _scope_refusal(trace, "I can’t quote or compare prices for outside services.")
        if is_schedule_lookup_question(question):
            lookup = next(
                (case for case in schedule_lookup_cases(self.corpus) if case.matches(question)),
                None,
            )
            if lookup is not None:
                terms = (*lookup.policy_subjects, *lookup.policy_entities)
                if excludes_policy_subjects(self.definition.system_prompt, *terms):
                    return _scope_refusal(trace)
                declared = any(
                    supports_policy_subject(
                        self.definition.system_prompt, subject, include_summary=True
                    )
                    for subject in lookup.policy_subjects
                )
                if not declared and not self._in_scope(question, lookup.answer):
                    return _scope_refusal(trace)
                evidence = tuple(dict.fromkeys((lookup.header.chunk, lookup.row.chunk)))
                response = ChatResponse(
                    status="answer", text=lookup.answer, citations=[chunk.id for chunk in evidence]
                )
                return self._source_reply(response, evidence, trace)
        schedule = try_loan_schedule(question, self.corpus)
        if schedule is not None:
            scope_terms = (
                *schedule.policy_entities,
                *(subject for group in schedule.policy_subjects for subject in group),
            )
            if excludes_policy_subjects(self.definition.system_prompt, *scope_terms):
                return _scope_refusal(trace)
            declared = all(
                any(
                    supports_policy_subject(
                        self.definition.system_prompt, subject, include_summary=True
                    )
                    for subject in group
                )
                for group in schedule.policy_subjects
            )
            if not declared and not self._in_scope(question, schedule.response.text):
                return _scope_refusal(trace)
            return self._source_reply(schedule.response, schedule.evidence, trace)
        branching = try_branch_clarification(
            question,
            system_prompt=self.definition.system_prompt,
            corpus=self.corpus,
            model=self.model,
            in_scope=self._in_scope,
        )
        if branching is not None:
            return self._source_reply(branching.response, branching.evidence, trace)
        return None

    def _answer_parts(self, parts: list[str], trace: AnswerTrace) -> ChatResponse:
        replies = []
        evidence = {}
        for index, part in enumerate(parts, start=1):
            part_trace = AnswerTrace()
            try:
                reply = self._structured_response(part, part_trace) or self._answer_single(
                    part, part_trace
                )
            finally:
                trace.retrieved_chunk_ids = list(
                    dict.fromkeys([*trace.retrieved_chunk_ids, *part_trace.retrieved_chunk_ids])
                )
                evidence.update((chunk.chunk_id, chunk) for chunk in part_trace.evidence)
                trace.evidence = list(evidence.values())
                trace.tool_results.extend(part_trace.tool_results)
                trace.tool_rejections.extend(part_trace.tool_rejections)
                trace.rejected_responses.extend(part_trace.rejected_responses)
            if part_trace.stop_reason in {
                "invalid_citations",
                "invalid_calculation",
                "invalid_clarification",
            }:
                if trace.stop_reason != "invalid_citations":
                    trace.stop_reason = part_trace.stop_reason
            if reply.status == "clarify":
                trace.stop_reason = trace.stop_reason or "generated"
                return reply.model_copy(update={"text": f"Question {index}. {reply.text}"})
            replies.append(reply)

        trace.stop_reason = trace.stop_reason or "generated"
        answered = any(reply.status == "answer" for reply in replies)
        return ChatResponse(
            status="answer" if answered else "refuse",
            text="\n\n".join(f"{index}. {reply.text}" for index, reply in enumerate(replies, 1)),
            citations=list(dict.fromkeys(ref for reply in replies for ref in reply.citations)),
        )

    def _answer_single(self, question: str, trace: AnswerTrace) -> ChatResponse:
        if self._missing_opening_hours and requests_opening_hours(question):
            return _scope_refusal(trace, "The supplied sources do not state the opening hours.")
        purchase = prepare_purchase_quote(question, self.registry)
        if purchase is not None:
            proposed = purchase.response
            if proposed is None or proposed.status == "clarify":
                if not self._in_scope(question, proposed.text if proposed is not None else None):
                    return _scope_refusal(trace)
            result = purchase.execute(self.registry)
            trace.retrieved_chunk_ids = [chunk.id for chunk in result.evidence]
            trace.evidence = self._trace_evidence(list(result.evidence))
            trace.tool_results.extend(result.tool_results)
            trace.stop_reason = "generated"
            return result.response
        if UNRESOLVED_REFERENCE.fullmatch(question):
            trace.stop_reason = "unresolved_reference"
            return ChatResponse(
                status="clarify", text="Which item are you referring to?", citations=[]
            )

        chunks = self.corpus.search(question, top_k=self.definition.retrieval.top_k)
        trace.retrieved_chunk_ids = [chunk.id for chunk in chunks]
        trace.evidence = self._trace_evidence(chunks)
        denied = try_documented_action_refusal(question, self.corpus.chunks)
        if denied is not None:
            return self._source_reply(denied.response, denied.evidence, trace)
        policy_detail = (
            try_unlisted_loan_variant(question, self.corpus.chunks)
            or try_named_pickup_location(question, self.corpus.chunks)
            or try_documented_authorization(question, self.corpus.chunks)
            or try_shared_alias_name(question, self.corpus.chunks)
            or try_policy_obligations(question, self.corpus.chunks)
            or try_contextual_ask_permission(question, self.corpus.chunks)
        )
        if policy_detail is not None:
            scope_terms = (*policy_detail.policy_entities, *policy_detail.policy_subjects)
            if excludes_policy_subjects(self.definition.system_prompt, *scope_terms):
                return _scope_refusal(trace)
            declared = any(
                supports_policy_subject(
                    self.definition.system_prompt,
                    subject,
                    include_summary=True,
                )
                for subject in policy_detail.policy_subjects
            )
            if not declared and not self._in_scope(question, policy_detail.response.text):
                return _scope_refusal(trace)
            return self._source_reply(policy_detail.response, policy_detail.evidence, trace)
        clarification = try_catalogue_clarification(
            question, self.registry
        ) or try_prose_clarification(question, chunks, corpus=self.corpus)
        policy_answer = (
            None
            if clarification
            else try_policy_availability(question, chunks)
            or try_policy_permission(question, chunks)
        )
        candidate = clarification or policy_answer
        if candidate is not None:
            proposed = clarification.response.text if clarification else None
            declared = False
            if isinstance(clarification, ProseClarification):
                subjects = (clarification.policy_subject or "", *clarification.scope_alternatives)
                if excludes_policy_subjects(
                    self.definition.system_prompt, *subjects, *clarification.policy_entities
                ):
                    return _scope_refusal(trace)
                declared = any(
                    supports_policy_subject(
                        self.definition.system_prompt, subject, include_summary=True
                    )
                    for subject in subjects
                )
            if not declared and not self._in_scope(question, proposed):
                return _scope_refusal(trace)
            if isinstance(clarification, CatalogueClarification):
                trace.follow_up = clarification.follow_up
            return self._source_reply(candidate.response, candidate.evidence, trace)
        lookup = prepare_catalogue_lookup(question, self.registry)
        if lookup is not None:
            subjects = (*lookup.subjects, *rental_lookup_topics(lookup))
            if excludes_policy_subjects(self.definition.system_prompt, *subjects):
                return _scope_refusal(trace)
            declared = any(
                supports_policy_subject(
                    self.definition.system_prompt, subject, include_summary=True
                )
                for subject in subjects
            )
            if not declared and not self._in_scope(question, None):
                return _scope_refusal(trace)
            try:
                response, result = lookup.execute(self.registry)
            except ToolError as error:
                trace.tool_rejections.append(str(error))
                return _scope_refusal(trace, "I could not verify the requested rate-card value.")
            trace.tool_results.append(result)
            return self._source_reply(response, (lookup.chunk,), trace)
        prepared_quote = prepare_rental_deposit(question, self.registry) or prepare_catalogue_quote(
            question, self.registry
        )
        if prepared_quote is not None:
            if not self._in_scope(question, None):
                return _scope_refusal(trace)
            quote = prepared_quote.execute(self.registry)
            if quote is not None:
                trace.tool_results.extend(quote.tool_results)
                return self._source_reply(quote.response, quote.evidence, trace)
            trace.tool_rejections.append(
                "The catalogue quote did not return verified lookup and calculation results."
            )
        if prepared_quote is not None or is_rental_price_request(question, self.registry):
            return _scope_refusal(
                trace,
                "I can only give rental prices for items I can match to the rate card. "
                "For a pickup total, include the quantity and rental dates or number of days.",
            )
        self._tool_results(question, self._evidence(trace.evidence), trace)
        accessible = {chunk.id: chunk for chunk in chunks}
        for result in trace.tool_results:
            for citation in result.citations:
                if citation in self._chunks:
                    accessible[citation] = self._chunks[citation]
        trace.evidence = self._trace_evidence(list(accessible.values()))
        citation_ids = set(accessible).union(
            ref for result in trace.tool_results for ref in result.citations
        )
        if not citation_ids:
            trace.stop_reason = "no_evidence"
            return ChatResponse(
                status="refuse",
                text="I could not find supporting evidence in the supplied sources.",
                citations=[],
            )

        evidence = self._evidence(trace.evidence)
        refs = {}
        for index, item in enumerate(evidence, start=1):
            refs[item["id"]] = f"E{index}"
            item["id"] = f"E{index}"
        by_alias = {alias: ref for ref, alias in refs.items()}
        tool_records = [
            {
                **result.as_record(),
                "citations": [refs.get(ref, ref) for ref in result.citations],
            }
            for result in trace.tool_results
        ]
        user = json.dumps(
            {
                "question": question,
                "evidence": evidence,
                "tool_results": tool_records,
            },
            ensure_ascii=False,
        )
        system = "\n\n".join(
            (self.definition.system_prompt, self.definition.output_contract, self._chat_prompt)
        )
        if self.corpus.source_policy is not None:
            system += (
                "\nThe quote verifier handles governed catalogue prices and calculations. "
                "For general policy replies use only policy evidence. Refuse product-specific "
                "prices, stock or purchase approvals without verified supporting evidence."
            )
        elif has_rental_price_sources(self.registry):
            system += (
                "\nThe verified catalogue paths handle item-specific rental rates, deposits, and "
                "quotes. If a request for one of those reaches this response, explain that you "
                "could not verify it. Do not give an item-specific price, pickup total, or live "
                "availability. You may still explain written rental policies with citations."
            )
        for _ in range(2):
            response = self.model.generate(ChatResponse, system=system, user=user)
            if response.status == "refuse":
                trace.rejected_responses.append(response)
                trace.stop_reason = "generated"
                return ChatResponse(
                    status="refuse",
                    text=GENERIC_REFUSAL,
                    citations=[],
                )
            response = response.model_copy(
                update={"citations": [by_alias.get(ref, ref) for ref in response.citations]}
            )
            if not set(response.citations) <= citation_ids or (
                response.status == "answer" and not response.citations
            ):
                trace.stop_reason = "invalid_citations"
                system += "\nRegenerate using only the exact citation IDs from this request."
            elif not _shows_calculation(response, trace.tool_results):
                trace.stop_reason = "invalid_calculation"
                system += (
                    "\nThe answer omitted one or more calculated results. "
                    "Return the actual calculator values in the answer text, not a heading. "
                    "For labeled results, copy each exact label and value once on its own line."
                )
            elif response.status == "clarify" and not asks_clarifying_question(response.text):
                trace.stop_reason = "invalid_clarification"
                system += (
                    "\nUse answer for a direct, supported response. Use clarify only when a missing "
                    "detail changes the answer, and ask a direct question ending with a question mark."
                )
            else:
                if response.status == "clarify" and not self._in_scope(question, response.text):
                    trace.rejected_responses.append(response)
                    return _scope_refusal(trace)
                trace.stop_reason = "generated"
                return response
            trace.rejected_responses.append(response)
        if trace.stop_reason == "invalid_calculation":
            text = "I could not verify a complete answer using the calculated results."
        elif trace.stop_reason == "invalid_clarification":
            text = "I could not determine which detail is needed to answer accurately."
        else:
            text = "I could not verify the citations for an answer."
        return ChatResponse(status="refuse", text=text, citations=[])

    def _in_scope(self, question: str, proposed_clarification: str | None) -> bool:
        decision = self.model.generate(
            ScopeDecision,
            system=f"{self.definition.system_prompt}\n\n{self._scope_prompt}",
            user=json.dumps(
                {"question": question, "proposed_clarification": proposed_clarification},
                ensure_ascii=False,
            ),
        )
        return decision.in_scope
