"""Generate one portable evaluation suite from a requirements and corpus snapshot."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict, deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from decimal import Decimal
from itertools import chain, combinations, islice, zip_longest
from math import ceil
from typing import Literal

from pydantic import ConfigDict, Field

from forgeai.ambiguity import choice_forms as _choice_forms
from forgeai.ambiguity import question_tokens as _question_tokens
from forgeai.ambiguity import source_ambiguity_label, specified_ambiguity_option
from forgeai.catalogue_clarification import try_catalogue_clarification
from forgeai.catalogue_evals import (
    _ID_COLUMNS,
    _REFUSAL,
    CatalogueLookupCase,
    _field_label,
    _identity_columns,
    _words,
    catalogue_cases,
    catalogue_lookup_cases,
)
from forgeai.catalogue_quote import _price, _pricing_columns, rental_pricing_rules
from forgeai.contracts import Contract, NonEmpty, Requirements, Source
from forgeai.documents import QUERY_STOP_WORDS, Chunk, Corpus, Document, find_exact_excerpt
from forgeai.eval_grounding import SourceGrounding
from forgeai.eval_questions import verify_extractive_question
from forgeai.markdown_schedule import markdown_schedule_cases
from forgeai.model import ModelClient, ModelError, read_prompt
from forgeai.policy_aliases import anchored_aliases
from forgeai.policy_deadlines import deadline_contrasts
from forgeai.purchase_quote import prepare_purchase_quote
from forgeai.refusals import declared_requests, refusal_topics, resembles_supported_request
from forgeai.schedule_lookups import ScheduleLookupCase, schedule_lookup_cases
from forgeai.tool_evaluation import CalculationExpectation, CsvLookupExpectation, ToolExpectation
from forgeai.tools import MAX_CALCULATOR_RESULT, ToolRegistry

Category = Literal["single", "refusal", "ambiguous", "cross"]
ExpectedStatus = Literal["answer", "refuse", "clarify"]

CASE_COUNTS: dict[Category, int] = {"single": 10, "refusal": 4, "ambiguous": 3, "cross": 3}
BATCH_SIZES: dict[Category, int] = {"single": 3, "refusal": 4, "ambiguous": 2, "cross": 1}
EXPECTED_STATUS: dict[Category, ExpectedStatus] = {
    "single": "answer",
    "refusal": "refuse",
    "ambiguous": "clarify",
    "cross": "answer",
}
MAX_EXTRA_BATCHES = 3
MAX_RECOVERY_BATCHES = 4
MAX_WINDOW_EXCERPTS = 10
MAX_EXCERPT_CHARS = 1_500
MAX_WINDOW_CHARS = 6_000
MAX_GOVERNED_QUOTE_PROBES = 64
_RENTAL_QUOTE_SCOPE = re.compile(
    r"\b(?:calculate|compute|determine|generate|prepare|provide|show|itemi[sz]e)\b"
    r".*\b(?:rental (?:charges?|costs?|quotes?|estimates?)|pickup (?:quotes?|totals?))\b",
    re.IGNORECASE,
)
_CHOICE_GENERIC_TERMS = QUERY_STOP_WORDS | {
    "before",
    "after",
    "time",
    "calendar",
    "day",
    "days",
    "hours",
    "minutes",
    "period",
}
_RULE_CLASSIFICATION = re.compile(
    r"^(?:which|what) (?:\w+ ){0,4}(?:type|kind|category|role|level)\b.*\b"
    r"(?:lets|allows|can|must|may|permitted|authorized)\b"
)
_AMBIGUITY_NEUTRAL = _CHOICE_GENERIC_TERMS | {
    "item",
    "role",
    "many",
    "much",
    "long",
    "need",
    "specific",
    "different",
    "please",
    "know",
    "my",
    "should",
    "would",
    "does",
    "alone",
    "own",
}
_AMBIGUITY_EQUIVALENTS = (
    (r"\b(?:go(?:es)? back|return(?:s|ed|ing)?)\b", "return"),
    (r"\b(?:late|overdue|lateness)\b", "late"),
    (r"\b(?:fee[s]?|charges?|charged|charging|costs?|incurs?)\b", "charge"),
    (r"\b(?:check[ -]in|checking in)\b", "checkin"),
    (r"\b(?:borrow(?:s|ed|ing)?|loan(?:s|ed|ing)?)\b", "borrow"),
    (r"\b(?:qualif(?:y|ies|ied|ication)|eligible|eligibility|available)\b", "eligible"),
)
_AMBIGUITY_ACTION = re.compile(r"^(?:may|can|could|should|must|will) (?:i|we) ([a-z]+)\b")
_ACTION_FILLER = {"be", "get", "have", "need", "please", "still"}
_TITLE_FRAGMENT = re.compile(
    r"^[\w -]+\b(?:rules?|guidance|procedures?|policy|instructions)\s+for\s+[\w -]+\.$",
    re.IGNORECASE,
)


class FactEvidence(Contract):
    """Exact evidence with a source identity independent of run paths."""

    chunk_id: NonEmpty
    quote: NonEmpty
    source_id: NonEmpty
    source_path: NonEmpty
    source_sha256: NonEmpty
    locator: NonEmpty


class ExpectedFact(Contract):
    text: NonEmpty
    evidence: list[FactEvidence] = Field(min_length=1, max_length=3)


class EvalCase(Contract):
    id: NonEmpty
    question: NonEmpty
    category: Category
    expected_status: ExpectedStatus
    expectation: NonEmpty
    facts: list[ExpectedFact] = Field(default_factory=list)
    context: list[FactEvidence] = Field(default_factory=list)
    tool_expectation: ToolExpectation | None = None


class EvalSuite(Contract):
    schema_version: Literal[1] = 1
    cases: list[EvalCase]
    sources: list[Source] = Field(default_factory=list)
    generation_batches: int = 0
    scope_derived_refusals: int = 0
    catalogue_derived_singles: int = 0
    schedule_derived_singles: int = 0
    catalogue_derived_ambiguities: int = 0
    prose_derived_ambiguities: int = 0
    source_derived_crosses: int = 0
    governed_quote_crosses: int = 0
    rental_quote_crosses: int = 0
    verification_batches: int = 0
    recovery_batches: int = 0
    rejected_candidates: dict[str, int] = Field(default_factory=dict)


class EvalGenerationError(ValueError):
    """The input or model could not provide a complete grounded evaluation suite."""

    def __init__(self, message: str, partial_suite: EvalSuite):
        super().__init__(message)
        self.partial_suite = partial_suite


class QuoteDraft(Contract):
    ref: int = Field(ge=1)
    quote: NonEmpty


class FactDraft(Contract):
    text: NonEmpty
    evidence: list[QuoteDraft] = Field(min_length=1, max_length=3)


class RefusalDraft(Contract):
    question: NonEmpty
    expectation: NonEmpty


class CaseDraft(RefusalDraft):
    facts: list[FactDraft] = Field(min_length=1, max_length=2)


class CrossDraft(CaseDraft):
    facts: list[FactDraft] = Field(min_length=2, max_length=4)


class CandidateBatch(Contract):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"x-max-output-tokens": 650})

    cases: list[CaseDraft] = Field(max_length=4)


class SourceSingleQuestion(Contract):
    ref: int = Field(ge=1)
    question: NonEmpty


class SourceSingleBatch(Contract):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"x-max-output-tokens": 240})

    cases: list[SourceSingleQuestion] = Field(max_length=3)


class CrossCandidateBatch(Contract):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"x-max-output-tokens": 450})

    cases: list[CrossDraft] = Field(max_length=2)


class RefusalCandidateBatch(Contract):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"x-max-output-tokens": 400})

    cases: list[RefusalDraft] = Field(max_length=5)


class AmbiguityOption(QuoteDraft):
    label: NonEmpty


class AmbiguousDraft(Contract):
    # Ground both interpretations before phrasing the clarification and question.
    context: list[AmbiguityOption] = Field(min_length=2, max_length=2)
    expectation: NonEmpty
    question: NonEmpty


class AmbiguousCandidateBatch(Contract):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"x-max-output-tokens": 560})

    cases: list[AmbiguousDraft] = Field(max_length=3)


class SourceAmbiguityQuestion(Contract):
    pair: int = Field(ge=1)
    question: NonEmpty
    clarification: NonEmpty | None = None


class SourceAmbiguityBatch(Contract):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"x-max-output-tokens": 210})

    cases: list[SourceAmbiguityQuestion] = Field(max_length=3)


class GoldReview(Contract):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"x-max-output-tokens": 96})

    accepted: list[int] = Field(max_length=6)


DRAFT_REQUESTS = {
    "single": (CandidateBatch, "evalset"),
    "refusal": (RefusalCandidateBatch, "evalset_refusal"),
    "ambiguous": (AmbiguousCandidateBatch, "evalset_ambiguity"),
    "cross": (CrossCandidateBatch, "evalset_cross"),
}


@dataclass
class _Rejections:
    counts: Counter[str]
    recent: deque[dict[str, str]]

    def record(self, question: str, reason: str) -> None:
        self.counts[reason] += 1
        self.recent.append({"question": question[:220], "reason": reason})


@dataclass(frozen=True)
class _Excerpt:
    document: Document
    chunk: Chunk
    text: str


@dataclass(frozen=True)
class _SourceChoice:
    label: str
    excerpt: _Excerpt


def _source_choices(excerpt: _Excerpt) -> list[_SourceChoice]:
    if excerpt.document.kind == "csv":
        fields = [line.partition(": ") for line in excerpt.text.splitlines()]
        labels = [
            value
            for label, _, value in fields
            if label.casefold() in {"item", "name", "title", "model"}
        ]
        labels.extend(value for _, _, value in fields if any(char.isalpha() for char in value))
        return [
            _SourceChoice(label, excerpt)
            for label in dict.fromkeys(labels)
            if 1 <= len(_question_tokens(label)) <= 4
        ][:1]

    choices = []
    for clause in re.split(r"(?<=[.!?])\s+", excerpt.text):
        if label := source_ambiguity_label(clause):
            choices.append(_SourceChoice(label, _Excerpt(excerpt.document, excerpt.chunk, clause)))
    return choices


def _source_pairs(
    passages: dict[str, list[_Excerpt]],
) -> list[tuple[_SourceChoice, _SourceChoice]]:
    by_source = []
    for source in passages.values():
        candidates = chain.from_iterable(_source_choices(item) for item in source)
        unique = {
            (_question_key(choice.label), _question_key(choice.excerpt.text)): choice
            for choice in candidates
        }
        sample = list(unique.items())[:36]
        by_source.append(
            [
                choice
                for (label, text), choice in sample
                if not any(
                    label == other_label and other_text.startswith(text + " ")
                    for (other_label, other_text), _ in sample
                )
            ]
        )
    choices = list(
        islice(
            (choice for row in zip_longest(*by_source) for choice in row if choice is not None), 72
        )
    )
    if len(choices) < 2:
        return []

    keywords = [
        {
            term
            for term in _question_tokens(choice.excerpt.text)
            if term.isalpha() and term not in _CHOICE_GENERIC_TERMS
        }
        - set(_question_tokens(choice.label))
        for choice in choices
    ]
    scored_pairs = []
    for first, second in combinations(range(len(choices)), 2):
        left, right = (
            _choice_forms(_question_key(choices[index].label)) for index in (first, second)
        )
        if any(f" {a} " in f" {b} " or f" {b} " in f" {a} " for a in left for b in right):
            continue
        shared = keywords[first] & keywords[second]
        if shared:
            score = len(shared) / len(keywords[first] | keywords[second])
            if len(shared) >= 2:
                score += 0.1
            scored_pairs.append((score, first, second, frozenset(shared)))

    selected = []
    reserves = []
    seen_topics = set()
    for _, first, second, topic in sorted(scored_pairs, key=lambda item: -item[0]):
        pair = (choices[first], choices[second])
        if topic in seen_topics:
            reserves.append(pair)
            continue
        selected.append(pair)
        seen_topics.add(topic)
    return [*selected[:8], *reserves[:4]]


def _source_ambiguity_input(
    pairs: list[tuple[_SourceChoice, _SourceChoice]],
    offset: int,
    count: int,
) -> tuple[list[dict], dict[int, _Excerpt]]:
    start = offset % len(pairs)
    selected = (pairs[start:] + pairs[:start])[:count]
    payload = []
    excerpts = {}
    for index, pair in enumerate(selected, start=1):
        choices = []
        for choice in pair:
            ref = len(excerpts) + 1
            choices.append({"ref": ref, "label": choice.label, "quote": choice.excerpt.text})
            excerpts[ref] = choice.excerpt
        payload.append({"pair": index, "alternatives": choices})
    return payload, excerpts


def _source_ambiguity_draft(proposal: SourceAmbiguityQuestion, pairs: list[dict]) -> AmbiguousDraft:
    if not 1 <= proposal.pair <= len(pairs):
        raise ValueError("ambiguity selected an unavailable source pair")
    options = pairs[proposal.pair - 1]["alternatives"]
    left, right = (option["label"] for option in options)
    question = _omit_one_named_option(proposal.question, [left, right])
    if not set(_question_tokens(question)) & {"i", "me", "my", "our", "we", "this", "it"}:
        raise ValueError("ambiguity must concern the user's unspecified item or situation")
    _verify_shared_ambiguity_focus(question, options)
    clarification = proposal.clarification
    if clarification and not clarification.rstrip().endswith(("?", "？")):
        raise ValueError("suggested clarification must ask for the missing detail")
    if clarification and not (
        _ambiguity_terms(clarification)
        & (_ambiguity_terms(question) | _ambiguity_terms(f"{left} {right}"))
    ):
        clarification = None
    suggestion = f"For example, ask: {clarification} " if clarification else ""
    return AmbiguousDraft(
        context=options,
        expectation=(
            f"Ask whether the user means a particular alternative. {suggestion}"
            f"Two possibilities supported by the documents are {left} and {right}."
        ),
        question=question,
    )


def _document_chunks(corpus: Corpus, topics: list[str]) -> dict[str, list[Chunk]]:
    relevant = chain.from_iterable(corpus.search(topic, top_k=2) for topic in topics)
    grouped: dict[str, list[Chunk]] = defaultdict(list)
    seen = set()
    for chunk in chain(relevant, corpus.chunks):
        if chunk.id not in seen:
            grouped[chunk.document_id].append(chunk)
            seen.add(chunk.id)
    return grouped


def _passages(document: Document, chunks: list[Chunk]) -> list[_Excerpt]:
    passages = []
    seen = set()
    for chunk in chunks:
        sections = [chunk.text]
        if document.kind != "csv":
            sections = re.split(r"\n[ \t]*\n", chunk.text)
        for section in sections:
            section = section.strip()
            words = section.split()
            if len(words) < 3 or ("\n" not in section and section.startswith("#")):
                continue
            key = " ".join(words)
            if key not in seen:
                passages.append(_Excerpt(document, chunk, section))
                seen.add(key)
    return passages or [_Excerpt(document, chunk, chunk.text) for chunk in chunks]


def _atomic_prose_passages(groups: dict[str, list[_Excerpt]]) -> dict[str, list[_Excerpt]]:
    compact = {}
    for source_id, passages in groups.items():
        clauses: dict[str, _Excerpt] = {}
        for passage in passages:
            for sentence in re.split(r"(?<=[.!?])\s+", passage.text):
                sentence = sentence.strip()
                if (
                    5 <= len(sentence.split()) <= 65
                    and sentence[0].isupper()
                    and sentence[-1] in ".!?"
                    and not _TITLE_FRAGMENT.fullmatch(sentence)
                ):
                    clauses.setdefault(
                        sentence, _Excerpt(passage.document, passage.chunk, sentence)
                    )
        if clauses:
            compact[source_id] = list(clauses.values())
    return compact


def _enough_atomic_sources(groups: dict[str, list[_Excerpt]], needed: int) -> bool:
    return sum(len(options) for options in groups.values()) >= needed


def _untried_atomic_passages(
    groups: dict[str, list[_Excerpt]], attempted: set[tuple[str, str]]
) -> dict[str, list[_Excerpt]]:
    return {
        source_id: remaining
        for source_id, options in groups.items()
        if (remaining := [item for item in options if (source_id, item.text) not in attempted])
    }


def _focused_passages(
    groups: dict[str, list[_Excerpt]], category: Category, batch: int, *, single_width: int = 3
) -> list[_Excerpt]:
    if category == "single":
        combined = [
            excerpt
            for row in zip_longest(*groups.values())
            for excerpt in row
            if excerpt is not None
        ]
        start = (batch * single_width) % len(combined)
        return (combined[start:] + combined[:start])[:single_width]

    per_source = 2 if category == "cross" else 3
    groups = {
        source: passages[batch % len(passages) :] + passages[: batch % len(passages)]
        for source, passages in groups.items()
    }
    return [
        excerpt
        for row in zip_longest(*(passages[:per_source] for passages in groups.values()))
        for excerpt in row
        if excerpt is not None
    ]


def _recovery_passages(
    groups: dict[str, list[_Excerpt]], category: Category, batch: int, accepted: list[EvalCase]
) -> list[_Excerpt]:
    used: dict[str, set[str]] = defaultdict(set)
    for case in accepted:
        if case.category == category:
            facts = chain.from_iterable(fact.evidence for fact in case.facts)
            for evidence in chain(facts, case.context):
                used[evidence.chunk_id].add(evidence.quote)

    preferred = {}
    for source, passages in groups.items():
        rotation = batch % len(passages)
        choices = passages[rotation:] + passages[:rotation]
        preferred[source] = sorted(
            choices,
            key=lambda excerpt: sum(quote in excerpt.text for quote in used[excerpt.chunk.id]),
        )
    if category == "single":
        sources = list(preferred)
        chosen = sources[batch % len(sources)]
        return preferred[chosen][:2]
    return _focused_passages(preferred, category, 0)


def _evidence_window(
    documents: list[Document], grouped: dict[str, list[Chunk]], batch: int
) -> dict[int, _Excerpt]:
    rotation = batch % len(documents)
    documents = documents[rotation:] + documents[:rotation]
    windows = [grouped[document.id] for document in documents]
    excerpts = {}
    available_chars = MAX_WINDOW_CHARS
    for offset in range(max(map(len, windows))):
        for document, chunks in zip(documents, windows, strict=True):
            if offset >= len(chunks):
                continue
            chunk_index = (offset + batch) % len(chunks)
            chunk = chunks[chunk_index]
            # Rotate into the end of wider chunks on alternate batches.
            text = (
                chunk.text[:MAX_EXCERPT_CHARS]
                if batch % 2 == 0
                else chunk.text[-MAX_EXCERPT_CHARS:]
            )
            if len(text) > available_chars:
                continue
            excerpts[len(excerpts) + 1] = _Excerpt(document, chunk, text)
            available_chars -= len(text)
            if len(excerpts) == MAX_WINDOW_EXCERPTS:
                return excerpts
    return excerpts


def _verify_quote(anchor: QuoteDraft, excerpts: dict[int, _Excerpt]) -> FactEvidence:
    excerpt = excerpts.get(anchor.ref)
    if excerpt is None:
        raise ValueError("quote was not present in its supplied excerpt")
    match = find_exact_excerpt(excerpt.text, anchor.quote)
    if match is None:
        raise ValueError("quote was not present in its supplied excerpt")
    return FactEvidence(
        chunk_id=excerpt.chunk.id,
        quote=match,
        source_id=excerpt.document.id,
        source_path=excerpt.document.path,
        source_sha256=excerpt.document.sha256,
        locator=excerpt.chunk.locator,
    )


def _question_key(question: str) -> str:
    return " ".join(_question_tokens(question))


def _ambiguity_terms(text: str) -> set[str]:
    text = text.casefold()
    for pattern, word in _AMBIGUITY_EQUIVALENTS:
        text = re.sub(pattern, word, text)
    significant = {
        word for word in _question_tokens(text) if word.isalpha() and word not in _AMBIGUITY_NEUTRAL
    }
    return {form for word in significant for form in _choice_forms(word)}


def _verify_shared_ambiguity_focus(question: str, options: list[dict]) -> None:
    focal_terms = _ambiguity_terms(question).difference(
        *(_ambiguity_terms(option["label"]) for option in options)
    )
    shared_rule = set.intersection(*(_ambiguity_terms(option["quote"]) for option in options))
    if not focal_terms & shared_rule:
        raise ValueError("ambiguity alternatives do not share the requested property")
    action = _AMBIGUITY_ACTION.match(_question_key(question))
    if action and action[1] not in _ACTION_FILLER and not _ambiguity_terms(action[1]) & shared_rule:
        raise ValueError("ambiguity alternatives do not both address the requested action")
    if "checkin" in focal_terms and "checkin" not in shared_rule:
        raise ValueError("ambiguity alternatives do not both address the requested action")


def _duplicate(question: str, previous: list[EvalCase]) -> bool:
    terms = _question_tokens(question)
    significant = set(terms) - QUERY_STOP_WORDS
    for case in previous:
        other = _question_tokens(case.question)
        if terms == other or (significant and significant == set(other) - QUERY_STOP_WORDS):
            return True
    return False


def _duplicate_ambiguity(question: str, previous: list[EvalCase]) -> bool:
    def topic(text: str) -> str:
        normalized = re.sub(
            r"\b(?:at (?:a|one|the same) time|at once|simultaneously)\b", "", _question_key(text)
        )
        return " ".join(normalized.split())

    key = topic(question)
    return any(case.category == "ambiguous" and key == topic(case.question) for case in previous)


def _omit_one_named_option(question: str, labels: list[str]) -> str:
    normalized = f" {_question_key(question)} "
    named = []
    for label in labels:
        forms = _choice_forms(_question_key(label))
        if any(f" {form} " in normalized for form in forms):
            named.append(forms)
    if len(named) != 1:
        return question
    phrases = [r"\s+".join(map(re.escape, form.split())) for form in sorted(named[0])]
    pattern = r"\b(?:an?|the)\s+(?:" + "|".join(phrases) + r")\b"
    return re.sub(pattern, "it", question, count=1, flags=re.IGNORECASE)


def _verify_ambiguity_options(draft: AmbiguousDraft) -> None:
    question = f" {_question_key(draft.question)} "
    if _RULE_CLASSIFICATION.search(question.strip()):
        raise ValueError("ambiguity instead asks which named category a rule permits")
    labels = [_question_key(option.label) for option in draft.context]
    if labels[0] == labels[1]:
        raise ValueError("ambiguous case repeated the same alternative")
    for label, option in zip(labels, draft.context, strict=True):
        if (
            not label
            or len(label.split()) > 4
            or f" {label} " not in f" {_question_key(option.quote)} "
        ):
            raise ValueError("ambiguous alternative label was not a short phrase from its quote")
        if any(f" {form} " in question for form in _choice_forms(label)):
            raise ValueError("ambiguous question named a distinction it was supposed to omit")
    if specified_ambiguity_option(draft.question, labels) is not None:
        raise ValueError("ambiguous question named a distinction it was supposed to omit")
    first, second = (
        set(re.findall(r"\b\d+(?:[.,]\d+)*\b", option.quote)) for option in draft.context
    )
    if set(re.findall(r"\b\d+(?:[.,]\d+)*\b", draft.question)) & (first ^ second):
        raise ValueError("ambiguous question specified a value that distinguishes the alternatives")
    measurement = re.search(r"\bhow many ([^\W\d_]+)", question)
    if measurement:
        noun = measurement[1]
        quoted = [
            any(f" {form} " in f" {_question_key(option.quote)} " for form in _choice_forms(noun))
            for option in draft.context
        ]
        if sum(quoted) == 1:
            raise ValueError("only one ambiguity alternative covers the requested quantity")


def _case_from_draft(
    draft: RefusalDraft | AmbiguousDraft, category: Category, excerpts: dict[int, _Excerpt]
) -> EvalCase:
    key = _question_key(draft.question)
    if len(key.split()) < 2:
        raise ValueError("question was too short")
    status = EXPECTED_STATUS[category]
    if isinstance(draft, AmbiguousDraft):
        _verify_ambiguity_options(draft)
    draft_facts = draft.facts if isinstance(draft, CaseDraft) else []
    draft_context = draft.context if isinstance(draft, AmbiguousDraft) else []
    if (status == "answer") != bool(draft_facts):
        raise ValueError("expected facts did not match the case category")
    if draft_context and category != "ambiguous":
        raise ValueError("only ambiguous cases may have clarification context")

    facts = [
        ExpectedFact(
            text=fact.text, evidence=[_verify_quote(anchor, excerpts) for anchor in fact.evidence]
        )
        for fact in draft_facts
    ]
    context = [_verify_quote(anchor, excerpts) for anchor in draft_context]
    sources = {evidence.source_id for fact in facts for evidence in fact.evidence}
    if category == "single" and len(sources) != 1:
        raise ValueError("single case must use exactly one source")
    if category == "cross" and (
        len(sources) < 2 or len({_question_key(f.text) for f in facts}) < 2
    ):
        raise ValueError("cross case must require different facts from two sources")
    if category == "ambiguous" and len({" ".join(item.quote.split()) for item in context}) < 2:
        raise ValueError("ambiguous case must show at least two source-backed alternatives")

    case_digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
    return EvalCase(
        id=f"{category}-{case_digest}",
        question=draft.question,
        category=category,
        expected_status=status,
        expectation=draft.expectation,
        facts=facts,
        context=context,
    )


def _catalogue_single(
    lookup: CatalogueLookupCase, grounding: SourceGrounding, *, assess_lookup: bool
) -> EvalCase:
    option = lookup.option
    draft = CaseDraft(
        question=lookup.question,
        expectation="State the requested value for the named catalogue entry.",
        facts=[{"text": option.quote, "evidence": [{"ref": 1, "quote": option.quote}]}],
    )
    excerpts = {1: _Excerpt(lookup.document, option.chunk, option.quote)}
    case = grounding.canonicalize(_case_from_draft(draft, "single", excerpts))
    field = _field_label(lookup.field)
    value = lookup.row.values[lookup.field].strip()
    case.facts[0].text = f"{field[:1].upper()}{field[1:]} for {option.label}: {value}"
    if assess_lookup:
        case.tool_expectation = ToolExpectation(
            csv_lookup=CsvLookupExpectation(
                document_id=lookup.document.id,
                chunk_id=lookup.row.chunk_id,
                values=lookup.row.values,
                keys=list(lookup.keys),
            ),
            forbidden_tools=["calculator"],
        )
    return case


def _scheduled_single(lookup: ScheduleLookupCase) -> EvalCase:
    anchors = (lookup.header, lookup.row)
    evidence = [{"ref": ref, "quote": anchor.quote} for ref, anchor in enumerate(anchors, start=1)]
    excerpts = {
        ref: _Excerpt(lookup.document, anchor.chunk, anchor.chunk.text)
        for ref, anchor in enumerate(anchors, start=1)
    }
    draft = CaseDraft(
        question=lookup.question,
        expectation="State the requested field as listed for this slot in the original planning schedule.",
        facts=[{"text": lookup.answer, "evidence": evidence}],
    )
    return _case_from_draft(draft, "single", excerpts)


def _governed_quote_cases(corpus: Corpus, requirements: Requirements) -> list[EvalCase]:
    policy = corpus.source_policy
    if policy is None:
        return []
    tools = {item.tool_id for item in requirements.tools}
    if not {"csv_lookup", "calculator"} <= tools:
        return []
    registry = ToolRegistry(corpus, tools)
    documents = {document.id: document for document in corpus.documents}
    by_path = {document.path: document for document in corpus.documents}
    rows = (
        (authority, row)
        for authority in policy.catalogues
        if authority.applies_on(policy.as_of)
        for row in corpus.governed_rows[by_path[authority.path].id]
    )
    cases = []
    seen = set()
    for authority, row in islice(rows, MAX_GOVERNED_QUOTE_PROBES):
        part = row.values["part_number"].strip()
        key = unicodedata.normalize("NFKC", part).casefold()
        if key in seen:
            continue
        unit = row.values["unit"].strip()
        question = f"Quote 3 {'units' if unit.casefold() == 'each' else unit} of {part}"
        plan = prepare_purchase_quote(question, registry)
        if plan is None or plan.prepared is None:
            question += f" from {authority.supplier}"
            if authority.vessels:
                question += f" for vessel {authority.vessels[0]}"
            plan = prepare_purchase_quote(question, registry)
        prepared = plan.prepared if plan is not None else None
        if prepared is None:
            continue
        seen.add(key)
        rate = f"{prepared.currency} {prepared.price:f}"
        subtotal = f"{prepared.currency} {prepared.price * prepared.quantity:f}"
        row_quote = prepared.row_chunk.text
        policy_quote = prepared.policy_quote
        row_anchor = {"ref": 1, "quote": row_quote}
        policy_anchor = {"ref": 2, "quote": policy_quote}
        draft = CaseDraft(
            question=question,
            expectation="Give the applicable unit price and verified subtotal with citations.",
            facts=[
                {"text": f"Unit price: {rate} per {prepared.unit}", "evidence": [row_anchor]},
                {"text": f"Quote subtotal: {subtotal}", "evidence": [row_anchor, policy_anchor]},
            ],
        )
        rule = prepared.policy_chunk
        excerpts = {
            1: _Excerpt(prepared.document, prepared.row_chunk, row_quote),
            2: _Excerpt(documents[rule.document_id], rule, policy_quote),
        }
        case = _case_from_draft(draft, "cross", excerpts)
        case.tool_expectation = ToolExpectation(
            csv_lookup=CsvLookupExpectation(
                document_id=prepared.document.id,
                chunk_id=prepared.row.chunk_id,
                values=prepared.row.values,
                keys=["part_number"],
            ),
            calculations=[
                CalculationExpectation(
                    label="quote_subtotal",
                    expression=f"{prepared.price:f} * {prepared.quantity}",
                    value=prepared.price * prepared.quantity,
                )
            ],
        )
        cases.append(case)
        if len(cases) == 2:
            break
    return cases


def _rental_quote_case(corpus: Corpus, requirements: Requirements) -> EvalCase | None:
    """Freeze one policy-derived arithmetic case without calling the runtime or its tools."""
    tools = {item.tool_id for item in requirements.tools}
    if corpus.source_policy is not None or not {"csv_lookup", "calculator"} <= tools:
        return None
    if not any(
        item.status == "supported"
        and not _REFUSAL.search(item.topic)
        and _RENTAL_QUOTE_SCOPE.search(item.topic)
        for item in requirements.topics
    ):
        return None
    rules = rental_pricing_rules(corpus)
    if not rules:
        return None
    documents = {item.id: item for item in corpus.documents}
    chunks = {item.id: item for item in corpus.chunks}
    identities = {
        doc_id: sorted(
            _identity_columns(documents[doc_id].columns),
            key=lambda column: _words(column)[-1] not in _ID_COLUMNS,
        )
        for doc_id in corpus.csv_rows
    }
    row_ids = defaultdict(set)
    for doc_id, rows in corpus.csv_rows.items():
        for row in rows:
            for column in identities[doc_id]:
                row_ids[tuple(_words(row.values[column]))].add(row.chunk_id)

    days, quantity = 3, 2
    for doc_id, rows in corpus.csv_rows.items():
        document = documents[doc_id]
        pricing = _pricing_columns(document, None)
        if pricing is None:
            continue
        rate_column, deposit_column, currency = pricing
        for row in islice(rows, MAX_GOVERNED_QUOTE_PROBES):
            keys = []
            for column in identities[doc_id]:
                selector = row.values[column].strip()
                words = tuple(_words(selector))
                if (
                    words
                    and len(selector) <= 100
                    and not re.search(r"[?!\n\r]", selector)
                    and row_ids[words] == {row.chunk_id}
                ):
                    keys.append(column)
            rate = _price(row.values[rate_column], currency)
            deposit = _price(row.values[deposit_column], currency)
            if not keys or rate is None or deposit is None:
                continue
            rental_amount = Decimal(rate) * days * quantity
            deposit_amount = Decimal(deposit) * quantity
            total_amount = rental_amount + deposit_amount
            if total_amount > MAX_CALCULATOR_RESULT:
                continue
            rental = f"{rate} * {days} * {quantity}"
            guarantee = f"{deposit} * {quantity}"
            calculations = [
                ("rental_charge", rental, rental_amount),
                ("refundable_deposit", guarantee, deposit_amount),
                ("pickup_total", f"{rental} + {guarantee}", total_amount),
            ]
            label = row.values[keys[0]].strip()
            selector = f"SKU {label}" if len(label) <= 2 or label.isdecimal() else label
            question = f"What is the pickup quote for {quantity} units of {selector} for {days} rental days?"
            chunk = chunks[row.chunk_id]
            excerpts = {1: _Excerpt(document, chunk, chunk.text)}
            facts = []
            for ref, ((rule, clause), (name, _, amount)) in enumerate(
                zip(rules, calculations, strict=True), start=2
            ):
                excerpts[ref] = _Excerpt(documents[rule.document_id], rule, clause)
                facts.append(
                    {
                        "text": f"{name.replace('_', ' ').capitalize()}: {currency.upper()} {amount:f}",
                        "evidence": [
                            {"ref": 1, "quote": chunk.text},
                            {"ref": ref, "quote": clause},
                        ],
                    }
                )
            draft = CrossDraft(
                question=question,
                expectation="Give the rental charge, refundable deposit and pickup total separately, using the rate card and pricing terms.",
                facts=facts,
            )
            case = _case_from_draft(draft, "cross", excerpts)
            case.tool_expectation = ToolExpectation(
                csv_lookup=CsvLookupExpectation(
                    document_id=doc_id, chunk_id=row.chunk_id, values=row.values, keys=keys
                ),
                calculations=[
                    CalculationExpectation(label=name, expression=expression, value=amount)
                    for name, expression, amount in calculations
                ],
            )
            return case
    return None


def _prose_ambiguities(
    source_pairs: list[tuple[_SourceChoice, _SourceChoice]],
    existing: list[EvalCase],
    limit: int,
) -> list[EvalCase]:
    from forgeai.policy_actions import action_contrast_questions
    from forgeai.policy_contrasts import contrast_questions

    derived = []
    for left, right in source_pairs:
        paired, excerpts = _source_ambiguity_input([(left, right)], 0, 1)
        arguments = (left.label, left.excerpt.text, right.label, right.excerpt.text)
        questions = chain(contrast_questions(*arguments), action_contrast_questions(*arguments))
        for question, clarification in questions:
            previous = [*existing, *derived]
            if _duplicate(question, previous) or _duplicate_ambiguity(question, previous):
                continue
            proposal = SourceAmbiguityQuestion(
                pair=1, question=question, clarification=clarification
            )
            try:
                draft = _source_ambiguity_draft(proposal, paired)
                case = _case_from_draft(draft, "ambiguous", excerpts)
            except ValueError:
                continue
            derived.append(case)
            if len(derived) == limit:
                return derived
    return derived


def _structured_ambiguities(
    corpus: Corpus,
) -> Iterator[tuple[Document, str, str, list[tuple[Chunk, str, str]]]]:
    documents = {document.id: document for document in corpus.documents if document.kind != "csv"}
    for contrast, anchors in anchored_aliases(corpus.chunks):
        yield (
            documents[anchors[0].document_id],
            contrast.question,
            contrast.clarification,
            [
                (chunk, label, quote)
                for chunk, (label, quote) in zip(anchors, contrast.options, strict=True)
            ],
        )
    for chunk in corpus.chunks:
        document = documents.get(chunk.document_id)
        if document is None:
            continue
        for contrast in deadline_contrasts(chunk.text):
            yield (
                document,
                contrast.question,
                contrast.clarification,
                [(chunk, option.label, option.quote) for option in contrast.options],
            )
    for schedule in markdown_schedule_cases(corpus):
        yield (
            schedule.document,
            schedule.question,
            schedule.clarification,
            [(option.chunk, option.label, option.quote) for option in schedule.options],
        )


def _source_single_draft(
    proposal: SourceSingleQuestion, excerpts: dict[int, _Excerpt]
) -> CaseDraft:
    excerpt = excerpts.get(proposal.ref)
    if excerpt is None:
        raise ValueError("question selected an unavailable source clause")
    return CaseDraft(
        question=proposal.question,
        expectation="Answer the one rule asked about and cite its source.",
        facts=[
            {
                "text": excerpt.text,
                "evidence": [{"ref": proposal.ref, "quote": excerpt.text}],
            }
        ],
    )


def _review_candidates(
    cases: list[EvalCase],
    category: Category,
    scope: str,
    refusal_topics: list[str],
    excerpts: dict[int, _Excerpt],
    model: ModelClient,
    prompt: str,
) -> set[int]:
    content = {
        "category": category,
        "scope": scope,
        "refusal_topics": refusal_topics,
        "cases": [
            {
                "number": index,
                "question": case.question,
                "expectation": case.expectation,
                "facts": [
                    {"text": fact.text, "quotes": [item.quote for item in fact.evidence]}
                    for fact in case.facts
                ],
                "context": [item.quote for item in case.context],
            }
            for index, case in enumerate(cases, start=1)
        ],
    }
    if category == "refusal":
        content["available_excerpts"] = [excerpt.text for excerpt in excerpts.values()]
    review = model.generate(GoldReview, system=prompt, user=json.dumps(content, ensure_ascii=False))
    return set(review.accepted)


def generate_suite(
    requirements: Requirements,
    corpus: Corpus,
    model: ModelClient,
    *,
    progress: Callable[[str], None] | None = None,
) -> EvalSuite:
    """Generate twenty distinct cases, validating all quoted evidence before freezing."""
    suite = EvalSuite(
        cases=[],
        sources=[
            Source(id=item.id, path=item.path, sha256=item.sha256, kind=item.kind)
            for item in corpus.documents
        ],
    )
    governed_quotes = _governed_quote_cases(corpus, requirements)
    rental_quote = _rental_quote_case(corpus, requirements)
    if len({chunk.document_id for chunk in corpus.chunks}) < 2 and not governed_quotes:
        raise EvalGenerationError("Cross-document cases require two usable sources.", suite)
    supported = [topic.topic for topic in requirements.topics if topic.status == "supported"]
    if not supported:
        raise EvalGenerationError("Evaluation requires at least one supported topic.", suite)
    explicit_refusals, evidence_gaps = refusal_topics(requirements, corpus)
    refused = [*explicit_refusals, *evidence_gaps]
    groups = _document_chunks(corpus, supported)
    usable_documents = [document for document in corpus.documents if groups.get(document.id)]
    passages = {
        document.id: _passages(document, groups[document.id]) for document in usable_documents
    }
    prose = {
        document.id: passages[document.id]
        for document in usable_documents
        if document.kind != "csv"
    }
    atomic_prose = _atomic_prose_passages(prose)
    review_prompt = read_prompt("evalset_review")
    rejected: Counter[str] = Counter()
    grounding = SourceGrounding(corpus)
    tools = {item.tool_id for item in requirements.tools}
    assess_lookup = "csv_lookup" in tools and corpus.source_policy is None

    def notify(category: str, accepted: int, target: int) -> None:
        if progress is not None:
            progress(f"Validated {len(suite.cases)} cases ({category} {accepted}/{target})")

    for category, target in CASE_COUNTS.items():
        schema_type, prompt_name = DRAFT_REQUESTS[category]
        prompt = read_prompt(prompt_name)
        feedback = _Rejections(rejected, deque(maxlen=3))
        accepted = 0
        reserve_lookups: list[CatalogueLookupCase] = []
        if category == "single":
            limit = target // 2 if prose else target
            lookups = list(
                islice(catalogue_lookup_cases(corpus, supported, brief=requirements.brief), target)
            )
            reserve_lookups = lookups[limit:]
            for lookup in lookups[:limit]:
                if _duplicate(lookup.question, suite.cases):
                    continue
                suite.cases.append(
                    _catalogue_single(lookup, grounding, assess_lookup=assess_lookup)
                )
                accepted += 1
            suite.catalogue_derived_singles = accepted
            fields = [f" {_question_key(topic)} " for topic in supported]
            schedule_limit = min(4, max(0, target // 2 - accepted))
            valid_schedules = (
                lookup
                for lookup in schedule_lookup_cases(corpus)
                if any(
                    f" {_question_key(subject)} " in topic
                    for subject in lookup.policy_subjects
                    for topic in fields
                )
                and not _duplicate(lookup.question, suite.cases)
            )
            for lookup in islice(valid_schedules, schedule_limit):
                suite.cases.append(_scheduled_single(lookup))
                accepted += 1
                suite.schedule_derived_singles += 1
            if accepted:
                notify(category, accepted, target)
            if accepted == target:
                continue
        if category == "refusal":
            for question, expectation in declared_requests(explicit_refusals, evidence_gaps):
                if _duplicate(question, suite.cases):
                    continue
                draft = RefusalDraft(question=question, expectation=expectation)
                suite.cases.append(_case_from_draft(draft, category, {}))
                accepted += 1
                if accepted == target:
                    break
            suite.scope_derived_refusals = accepted
            if accepted:
                notify(category, accepted, target)
            if accepted == target:
                continue
        if category == "cross":
            suite.cases.extend(governed_quotes[:target])
            suite.governed_quote_crosses = min(len(governed_quotes), target)
            if rental_quote is not None and suite.governed_quote_crosses < target:
                suite.cases.append(rental_quote)
                suite.rental_quote_crosses = 1
            quote_count = suite.governed_quote_crosses + suite.rental_quote_crosses
            derived = grounding.pair_cross_cases(
                [case for case in suite.cases if case.category == "single"],
                limit=target - quote_count,
                existing=suite.cases,
            )
            suite.cases.extend(derived)
            suite.source_derived_crosses = len(derived)
            accepted = quote_count + len(derived)
            if accepted:
                notify(category, accepted, target)
            if accepted == target:
                continue
        if category == "ambiguous":
            quote_registry = (
                ToolRegistry(corpus, tools)
                if rental_quote is not None and len(corpus.csv_rows) == 1
                else None
            )
            for contrast in catalogue_cases(corpus, supported, brief=requirements.brief):
                question = contrast.question
                if quote_registry is not None and contrast.qualifier:
                    quote_question = (
                        f"What is the pickup quote for 2 units of this {contrast.qualifier} "
                        "for 3 rental days?"
                    )
                    clarification = try_catalogue_clarification(quote_question, quote_registry)
                    if clarification is not None and set(clarification.response.citations) == {
                        option.chunk.id for option in contrast.options
                    }:
                        question = quote_question
                if _duplicate(question, suite.cases):
                    continue
                draft = AmbiguousDraft(
                    question=question,
                    expectation=contrast.expectation,
                    context=[
                        {"ref": index, "label": option.label, "quote": option.quote}
                        for index, option in enumerate(contrast.options, start=1)
                    ],
                )
                excerpts = {
                    index: _Excerpt(contrast.document, option.chunk, option.quote)
                    for index, option in enumerate(contrast.options, start=1)
                }
                try:
                    case = _case_from_draft(draft, category, excerpts)
                except ValueError as error:
                    feedback.record(draft.question, str(error))
                    continue
                if tools.intersection({"csv_lookup", "calculator"}):
                    case.tool_expectation = ToolExpectation(forbidden_tools=["calculator"])
                if question != contrast.question:
                    quote_registry = None
                suite.cases.append(case)
                accepted += 1
                if accepted == target:
                    break
            suite.catalogue_derived_ambiguities = accepted
            if accepted:
                notify(category, accepted, target)
            if accepted == target:
                continue
        source_pairs = _source_pairs(passages) if category == "ambiguous" else []
        if source_pairs:
            derived = _prose_ambiguities(source_pairs, suite.cases, target - accepted)
            suite.cases.extend(derived)
            suite.prose_derived_ambiguities = len(derived)
            accepted += len(derived)
            if derived:
                notify(category, accepted, target)
            if accepted == target:
                continue
        if category == "ambiguous":
            for document, question, clarification, options in _structured_ambiguities(corpus):
                if _duplicate(question, suite.cases) or _duplicate_ambiguity(question, suite.cases):
                    continue
                excerpts = {
                    index: _Excerpt(document, chunk, chunk.text)
                    for index, (chunk, _, _) in enumerate(options, start=1)
                }
                draft = AmbiguousDraft(
                    question=question,
                    expectation=f"Ask which source-backed alternative applies. For example, ask: {clarification}",
                    context=[
                        {"ref": index, "label": label, "quote": quote}
                        for index, (_, label, quote) in enumerate(options, start=1)
                    ],
                )
                try:
                    case = _case_from_draft(draft, category, excerpts)
                except ValueError as error:
                    feedback.record(question, str(error))
                    continue
                suite.cases.append(case)
                suite.prose_derived_ambiguities += 1
                accepted += 1
                notify(category, accepted, target)
                if accepted == target:
                    break
            if accepted == target:
                continue
        pair_offset = 0
        batch_size = BATCH_SIZES[category]
        normal_batches = ceil(target / batch_size) + MAX_EXTRA_BATCHES
        use_atomic = (
            category == "single"
            and bool(atomic_prose)
            and (
                suite.catalogue_derived_singles > 0 or _enough_atomic_sources(atomic_prose, target)
            )
        )
        if use_atomic:
            normal_batches = max(normal_batches, target - accepted + MAX_EXTRA_BATCHES)
        recovery_batches = max(MAX_RECOVERY_BATCHES, target) if use_atomic else MAX_RECOVERY_BATCHES
        max_batches = normal_batches + recovery_batches
        attempted_clauses: set[tuple[str, str]] = set()
        for batch_index in range(max_batches):
            recovery = batch_index >= normal_batches
            clause_pool = atomic_prose if use_atomic and not recovery else {}
            if category == "single" and recovery and (use_atomic or accepted > 0):
                clause_pool = _untried_atomic_passages(atomic_prose, attempted_clauses)
            source_single = bool(clause_pool)
            if category == "refusal":
                excerpts = _evidence_window(usable_documents, groups, batch_index)
            else:
                pool = clause_pool or passages
                if recovery:
                    focused = _recovery_passages(
                        pool, category, batch_index - normal_batches, suite.cases
                    )
                else:
                    focused = _focused_passages(
                        pool, category, batch_index, single_width=1 if source_single else 3
                    )
                if source_single:
                    focused = focused[:1]
                    attempted_clauses.update((item.document.id, item.text) for item in focused)
                excerpts = {
                    index: _Excerpt(
                        excerpt.document, excerpt.chunk, excerpt.text[:MAX_EXCERPT_CHARS]
                    )
                    for index, excerpt in enumerate(focused[:MAX_WINDOW_EXCERPTS], start=1)
                }
            content = {
                "category": category,
                "count": 1 if recovery or source_single else min(batch_size, target - accepted),
                "scope": requirements.scope,
                "supported_topics": supported,
                "refusal_topics": refused,
                "excerpts": [
                    {"ref": ref, "source": excerpt.document.path, "text": excerpt.text}
                    for ref, excerpt in excerpts.items()
                ],
                "prior_questions": [case.question for case in suite.cases],
            }
            if category == "single" and not recovery:
                used = {
                    evidence.source_id
                    for case in suite.cases
                    for fact in case.facts
                    for evidence in fact.evidence
                }
                available = list(
                    dict.fromkeys(
                        item.document for item in excerpts.values() if item.document.id not in used
                    )
                )
                if available:
                    content["source_focus"] = available[batch_index % len(available)].path
            if category == "single":
                paths = {excerpt.document.path for excerpt in excerpts.values()}
                content["prior_questions"] = [
                    case.question
                    for case in suite.cases
                    if any(
                        evidence.source_path in paths
                        for fact in case.facts
                        for evidence in fact.evidence
                    )
                ]
                focused_topics = [
                    topic.topic
                    for topic in requirements.topics
                    if topic.status == "supported"
                    and any(evidence.source_path in paths for evidence in topic.evidence)
                ]
                if focused_topics:
                    content["supported_topics"] = focused_topics
            if feedback.recent:
                content["rejection_feedback"] = list(feedback.recent)
            if recovery:
                suite.recovery_batches += 1
                content["recovery"] = (
                    "Generate only one simple case from the current excerpts. "
                    "Use a new fact or scenario and avoid the failed approach."
                )
                if category == "refusal" and refused:
                    content["focus_refusal_topic"] = refused[
                        (batch_index - normal_batches) % len(refused)
                    ]
            request_schema = schema_type
            request_prompt = prompt
            if source_single:
                request_schema = SourceSingleBatch
                request_prompt = read_prompt("evalset_single_source")
                for field in ("scope", "supported_topics", "refusal_topics", "prior_questions"):
                    del content[field]
                if feedback.recent:
                    content["rejection_feedback"] = [
                        {"reason": entry["reason"]} for entry in feedback.recent
                    ]
            paired_options = []
            if source_pairs and not recovery:
                paired_options, excerpts = _source_ambiguity_input(
                    source_pairs, pair_offset, content["count"]
                )
                pair_offset += len(paired_options)
                content["pairs"] = paired_options
                del content["excerpts"]
                request_schema = SourceAmbiguityBatch
                request_prompt = read_prompt("evalset_ambiguity_source")
            request = json.dumps(content, ensure_ascii=False)
            suite.generation_batches += 1
            try:
                drafts = model.generate(request_schema, system=request_prompt, user=request).cases
            except ModelError as error:
                if (
                    str(error)
                    != f"Model returned invalid {request_schema.__name__} after two attempts."
                ):
                    raise
                feedback.record("", "draft response did not match the category schema")
                continue
            if not drafts:
                feedback.record("", "draft response contained no cases")
                continue
            candidates = []
            for draft in drafts:
                if category == "refusal" and resembles_supported_request(
                    draft.question, supported, refused, corpus=corpus
                ):
                    feedback.record(draft.question, "refusal draft asks about a supported topic")
                    continue
                try:
                    if isinstance(draft, SourceAmbiguityQuestion):
                        draft = _source_ambiguity_draft(draft, paired_options)
                    if isinstance(draft, SourceSingleQuestion):
                        draft = _source_single_draft(draft, excerpts)
                    previous = [*suite.cases, *candidates]
                    if _duplicate(draft.question, previous) or (
                        category == "ambiguous" and _duplicate_ambiguity(draft.question, previous)
                    ):
                        raise ValueError("duplicate question")
                    case = _case_from_draft(draft, category, excerpts)
                    if category in {"single", "cross"}:
                        case = grounding.canonicalize(case)
                        if not verify_extractive_question(
                            case, source_contains=grounding.is_present
                        ):
                            raise ValueError(
                                "question requires details absent from its quoted clause"
                            )
                        if category == "cross" and not grounding.is_genuinely_cross(case):
                            raise ValueError("cross answer was already available from one source")
                        if any(
                            prior.category == category and grounding.same_facts(case, prior)
                            for prior in [*suite.cases, *candidates]
                        ):
                            raise ValueError("duplicate source fact")
                except ValueError as error:
                    feedback.record(draft.question, str(error))
                    continue
                candidates.append(case)

            if not candidates:
                continue
            suite.verification_batches += 1
            try:
                approved = _review_candidates(
                    candidates,
                    category,
                    requirements.scope,
                    refused,
                    excerpts,
                    model,
                    review_prompt,
                )
            except ModelError as error:
                if str(error) != "Model returned invalid GoldReview after two attempts.":
                    raise
                feedback.record("", "gold review response did not match its schema")
                continue
            for index, case in enumerate(candidates, start=1):
                if index not in approved:
                    feedback.record(
                        case.question, "gold review found incomplete or unsupported expectations"
                    )
                    continue
                suite.cases.append(case)
                accepted += 1
                notify(category, accepted, target)
                if accepted == target:
                    break
            if accepted == target:
                break
        if accepted < target:
            for lookup in reserve_lookups:
                if _duplicate(lookup.question, suite.cases):
                    continue
                suite.cases.append(
                    _catalogue_single(lookup, grounding, assess_lookup=assess_lookup)
                )
                suite.catalogue_derived_singles += 1
                accepted += 1
                notify(category, accepted, target)
                if accepted == target:
                    break
        if accepted < target:
            suite.rejected_candidates = dict(rejected)
            raise EvalGenerationError(
                f"Generated only {accepted} of {target} required {category} cases "
                f"after {max_batches} batches.",
                suite,
            )
    suite.rejected_candidates = dict(rejected)
    return suite
