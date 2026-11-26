"""Generate one portable evaluation suite from a requirements and corpus snapshot."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import chain, zip_longest
from math import ceil
from typing import Literal

from pydantic import ConfigDict, Field

from forgeai.contracts import Contract, NonEmpty, Requirements, Source
from forgeai.documents import QUERY_STOP_WORDS, Chunk, Corpus, Document
from forgeai.model import ModelClient, read_prompt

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
MAX_WINDOW_EXCERPTS = 10
MAX_EXCERPT_CHARS = 1_500
MAX_WINDOW_CHARS = 6_000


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


class EvalSuite(Contract):
    schema_version: Literal[1] = 1
    cases: list[EvalCase]
    sources: list[Source] = Field(default_factory=list)
    generation_batches: int = 0
    verification_batches: int = 0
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


class CaseDraft(Contract):
    question: NonEmpty
    expectation: NonEmpty
    facts: list[FactDraft] = Field(default_factory=list, max_length=4)
    context: list[QuoteDraft] = Field(default_factory=list, max_length=4)


class CandidateBatch(Contract):
    cases: list[CaseDraft] = Field(max_length=6)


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


class GoldReview(Contract):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"x-max-output-tokens": 96})

    accepted: list[int] = Field(max_length=6)


@dataclass(frozen=True)
class _Excerpt:
    document: Document
    chunk: Chunk
    text: str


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


def _focused_passages(
    groups: dict[str, list[_Excerpt]], category: Category, batch: int
) -> list[_Excerpt]:
    if category == "single":
        combined = [
            excerpt
            for row in zip_longest(*groups.values())
            for excerpt in row
            if excerpt is not None
        ]
        start = (batch * 3) % len(combined)
        return (combined[start:] + combined[:start])[:3]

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
    terms = anchor.quote.split()
    pattern = r"\s+".join(map(re.escape, terms))
    if re.match(r"\w", terms[0]):
        pattern = r"(?<!\w)" + pattern
    if re.search(r"\w$", terms[-1]):
        pattern += r"(?!\w)"
    match = re.search(pattern, excerpt.text)
    if match is None:
        raise ValueError("quote was not present in its supplied excerpt")
    return FactEvidence(
        chunk_id=excerpt.chunk.id,
        quote=match[0],
        source_id=excerpt.document.id,
        source_path=excerpt.document.path,
        source_sha256=excerpt.document.sha256,
        locator=excerpt.chunk.locator,
    )


def _question_tokens(question: str) -> list[str]:
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", question).casefold())


def _question_key(question: str) -> str:
    return " ".join(_question_tokens(question))


def _duplicate(question: str, previous: list[EvalCase]) -> bool:
    terms = _question_tokens(question)
    significant = set(terms) - QUERY_STOP_WORDS
    for case in previous:
        other = _question_tokens(case.question)
        if terms == other or (significant and significant == set(other) - QUERY_STOP_WORDS):
            return True
    return False


def _verify_ambiguity_options(draft: AmbiguousDraft) -> None:
    question = f" {_question_key(draft.question)} "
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
        if f" {label} " in question or f" {label}s " in question:
            raise ValueError("ambiguous question named a distinction it was supposed to omit")


def _case_from_draft(
    draft: CaseDraft | AmbiguousDraft, category: Category, excerpts: dict[int, _Excerpt]
) -> EvalCase:
    key = _question_key(draft.question)
    if len(key.split()) < 2:
        raise ValueError("question was too short")
    status = EXPECTED_STATUS[category]
    if isinstance(draft, AmbiguousDraft):
        _verify_ambiguity_options(draft)
        draft_facts = []
    else:
        draft_facts = draft.facts
    if (status == "answer") != bool(draft_facts):
        raise ValueError("expected facts did not match the case category")
    if draft.context and category != "ambiguous":
        raise ValueError("only ambiguous cases may have clarification context")

    facts = [
        ExpectedFact(
            text=fact.text, evidence=[_verify_quote(anchor, excerpts) for anchor in fact.evidence]
        )
        for fact in draft_facts
    ]
    context = [_verify_quote(anchor, excerpts) for anchor in draft.context]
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


def generate_suite(requirements: Requirements, corpus: Corpus, model: ModelClient) -> EvalSuite:
    """Generate twenty distinct cases, validating all quoted evidence before freezing."""
    suite = EvalSuite(
        cases=[],
        sources=[
            Source(id=item.id, path=item.path, sha256=item.sha256, kind=item.kind)
            for item in corpus.documents
        ],
    )
    if len(corpus.documents) < 2:
        raise EvalGenerationError("Cross-document cases require two usable sources.", suite)
    supported = [topic.topic for topic in requirements.topics if topic.status == "supported"]
    if not supported:
        raise EvalGenerationError("Evaluation requires at least one supported topic.", suite)
    refused = list(
        dict.fromkeys(
            chain(
                requirements.must_refuse_topics,
                (topic.topic for topic in requirements.topics if topic.status == "unsupported"),
            )
        )
    )
    groups = _document_chunks(corpus, supported)
    passages = {
        document.id: _passages(document, groups[document.id]) for document in corpus.documents
    }
    prompt = read_prompt("evalset")
    ambiguous_prompt = read_prompt("evalset_ambiguity")
    review_prompt = read_prompt("evalset_review")
    rejected: Counter[str] = Counter()

    for category, target in CASE_COUNTS.items():
        accepted = 0
        batch_size = BATCH_SIZES[category]
        max_batches = ceil(target / batch_size) + MAX_EXTRA_BATCHES
        for batch_index in range(max_batches):
            if category == "refusal":
                excerpts = _evidence_window(corpus.documents, groups, batch_index)
            else:
                focused = _focused_passages(passages, category, batch_index)
                excerpts = {
                    index: _Excerpt(
                        excerpt.document, excerpt.chunk, excerpt.text[:MAX_EXCERPT_CHARS]
                    )
                    for index, excerpt in enumerate(focused[:MAX_WINDOW_EXCERPTS], start=1)
                }
            content = {
                "category": category,
                "count": min(batch_size, target - accepted),
                "scope": requirements.scope,
                "supported_topics": supported,
                "refusal_topics": refused,
                "excerpts": [
                    {"ref": ref, "source": excerpt.document.path, "text": excerpt.text}
                    for ref, excerpt in excerpts.items()
                ],
                "prior_questions": [case.question for case in suite.cases],
            }
            request = json.dumps(content, ensure_ascii=False)
            if category == "ambiguous":
                drafts = model.generate(
                    AmbiguousCandidateBatch, system=ambiguous_prompt, user=request
                ).cases
            else:
                drafts = model.generate(CandidateBatch, system=prompt, user=request).cases
            suite.generation_batches += 1
            candidates = []
            for draft in drafts:
                if _duplicate(draft.question, [*suite.cases, *candidates]):
                    rejected["duplicate question"] += 1
                    continue
                try:
                    case = _case_from_draft(draft, category, excerpts)
                except ValueError as error:
                    rejected[str(error)] += 1
                    continue
                candidates.append(case)

            if not candidates:
                continue
            approved = _review_candidates(
                candidates, category, requirements.scope, refused, excerpts, model, review_prompt
            )
            suite.verification_batches += 1
            for index, case in enumerate(candidates, start=1):
                if index not in approved:
                    rejected["gold review found incomplete or unsupported expectations"] += 1
                    continue
                suite.cases.append(case)
                accepted += 1
                if accepted == target:
                    break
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
