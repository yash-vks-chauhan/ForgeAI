"""Build answer keys from source clauses and pair independent source questions."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter, defaultdict
from itertools import combinations
from typing import TYPE_CHECKING

from forgeai.documents import QUERY_STOP_WORDS, find_exact_excerpt

if TYPE_CHECKING:
    from collections.abc import Iterable

    from forgeai.documents import Chunk, Corpus
    from forgeai.evalset import EvalCase, FactEvidence

_WORD_LOCATOR = re.compile(r"(.*)words ([0-9]+)-([0-9]+)$")
_TOKEN = re.compile(r"[+-]?[0-9]+(?:[.,][0-9]+)*%?|[^\W\d_]+(?:['’][^\W\d_]+)*")
_CLAUSE_BREAK = re.compile(r"\n[ \t]*\n+|(?<=[.!?])\s+(?=[A-Z#*])")
_TOPIC_STOP = QUERY_STOP_WORDS | {"many", "much", "long", "please", "according", "rules", "mean"}


def normalize_excerpt(text: str) -> str:
    return " ".join(_TOKEN.findall(unicodedata.normalize("NFKC", text).casefold()))


def _nested(first: str, second: str) -> bool:
    return bool(first and second) and (
        f" {first} " in f" {second} " or f" {second} " in f" {first} "
    )


def _quote_pattern(quote: str) -> re.Pattern[str]:
    words = quote.split()
    pattern = r"\s+".join(map(re.escape, words))
    if re.match(r"\w", words[0]):
        pattern = r"(?<!\w)" + pattern
    if re.search(r"\w$", words[-1]):
        pattern += r"(?!\w)"
    return re.compile(pattern)


def _merge_section(parts: list[tuple[int, int, Chunk]]) -> list[str]:
    passages: list[str] = []
    joined = ""
    end = 0
    for start, stop, chunk in sorted(parts, key=lambda item: (item[0], item[1], item[2].id)):
        if not joined or start > end + 1:
            if joined:
                passages.append(joined)
            joined = chunk.text
        elif stop > end:
            overlap = end - start + 1
            if overlap:
                words = list(re.finditer(r"\S+", chunk.text))
                if len(words) <= overlap:
                    passages.append(joined)
                    joined = chunk.text
                else:
                    joined += chunk.text[words[overlap - 1].end() :]
            else:
                joined += " " + chunk.text
        end = max(end, stop)
    if joined:
        passages.append(joined)
    return passages


def _source_passages(chunks: list[Chunk]) -> list[str]:
    sections: dict[str, list[tuple[int, int, Chunk]]] = defaultdict(list)
    other = []
    for chunk in chunks:
        locator = _WORD_LOCATOR.fullmatch(chunk.locator)
        if locator is None:
            other.append(chunk.text)
            continue
        name, start, end = locator.groups()
        sections[name].append((int(start), int(end), chunk))
    return [passage for parts in sections.values() for passage in _merge_section(parts)] + other


def _enclosing_clauses(passage: str, quote: str) -> Iterable[str]:
    breaks = list(_CLAUSE_BREAK.finditer(passage))
    for match in _quote_pattern(quote).finditer(passage):
        start = max((sep.end() for sep in breaks if sep.end() <= match.start()), default=0)
        end = min(
            (sep.start() for sep in breaks if sep.start() >= match.end()), default=len(passage)
        )
        yield passage[start:end].strip()


def _fact_anchors(case: EvalCase) -> list[str]:
    return [normalize_excerpt(ref.quote) for fact in case.facts for ref in fact.evidence]


def _terms(text: str) -> set[str]:
    return {word for word in normalize_excerpt(text).split() if word not in _TOPIC_STOP}


class SourceGrounding:
    """Corpus-specific source verification without consulting an inference model."""

    def __init__(self, corpus: Corpus) -> None:
        self._documents = {document.id: document for document in corpus.documents}
        self._chunks = {chunk.id: chunk for chunk in corpus.chunks}
        self._by_source: dict[str, list[Chunk]] = defaultdict(list)
        for chunk in corpus.chunks:
            self._by_source[chunk.document_id].append(chunk)
        self._passages = {
            source_id: _source_passages(chunks) for source_id, chunks in self._by_source.items()
        }
        self._normalized = {
            source_id: [f" {normalize_excerpt(passage)} " for passage in passages]
            for source_id, passages in self._passages.items()
        }
        self._source_terms = {
            source_id: set(" ".join(passages).split())
            for source_id, passages in self._normalized.items()
        }
        self._clauses: dict[tuple[str, str], FactEvidence] = {}

    def is_present(self, source_id: str, quote: str) -> bool:
        normalized = normalize_excerpt(quote)
        return bool(normalized) and any(
            f" {normalized} " in passage for passage in self._normalized.get(source_id, ())
        )

    def _canonical_anchor(self, evidence: FactEvidence) -> FactEvidence:
        cache_key = (evidence.chunk_id, evidence.quote)
        source = self._documents.get(evidence.source_id)
        anchor = self._chunks.get(evidence.chunk_id)
        if (
            source is None
            or anchor is None
            or anchor.document_id != source.id
            or evidence.source_path != source.path
            or evidence.source_sha256 != source.sha256
            or evidence.locator != anchor.locator
            or find_exact_excerpt(anchor.text, evidence.quote) is None
        ):
            raise ValueError("source excerpt did not match its declared anchor")
        if cache_key in self._clauses:
            return self._clauses[cache_key]

        if source.kind == "csv":
            canonical = evidence.model_copy(update={"quote": anchor.text})
        else:
            candidates: dict[str, FactEvidence] = {}
            for passage in self._passages[source.id]:
                for clause in _enclosing_clauses(passage, evidence.quote):
                    for chunk in self._by_source[source.id]:
                        exact = find_exact_excerpt(chunk.text, clause)
                        if exact is not None:
                            normalized = normalize_excerpt(exact)
                            if normalized not in candidates or chunk.id == anchor.id:
                                candidates[normalized] = evidence.model_copy(
                                    update={
                                        "quote": exact,
                                        "chunk_id": chunk.id,
                                        "locator": chunk.locator,
                                    }
                                )
            preferred = [item for item in candidates.values() if item.chunk_id == anchor.id]
            if len(preferred) == 1:
                canonical = preferred[0]
            elif len(candidates) == 1:
                canonical = next(iter(candidates.values()))
            else:
                raise ValueError("quote did not resolve to one complete, citable source clause")
        self._clauses[cache_key] = canonical
        return canonical

    def canonicalize(self, case: EvalCase) -> EvalCase:
        """Replace drafted answer text and behavior with verified source-clause gold."""
        if case.expected_status != "answer":
            return case
        if not case.facts:
            raise ValueError("answer case has no source evidence")
        facts = []
        seen: set[tuple[str, ...]] = set()
        for fact in case.facts:
            canonical = [self._canonical_anchor(item) for item in fact.evidence]
            anchors = {(item.source_id, normalize_excerpt(item.quote)): item for item in canonical}
            key = tuple(sorted({normalized for _, normalized in anchors}))
            if key not in seen:
                facts.append(
                    fact.model_copy(
                        update={
                            "text": "\n".join(
                                dict.fromkeys(item.quote for item in anchors.values())
                            ),
                            "evidence": list(anchors.values()),
                        }
                    )
                )
                seen.add(key)
        return case.model_copy(
            update={
                "expectation": "Answer exactly what the question asks using the relevant parts of the "
                "supplied source clauses. Cite the evidence for each requested part.",
                "facts": facts,
            }
        )

    @staticmethod
    def same_facts(first: EvalCase, second: EvalCase) -> bool:
        """Identify cases whose source assertions cover the same evidence, including nested clips."""
        left, right = _fact_anchors(first), _fact_anchors(second)
        return bool(left and right) and all(
            any(_nested(item, other) for other in peers)
            for group, peers in ((left, right), (right, left))
            for item in group
        )

    def is_genuinely_cross(self, case: EvalCase) -> bool:
        """Require distinct source clauses and exclude pairs contained in one document."""
        references = [item for fact in case.facts for item in fact.evidence]
        if (
            len(case.facts) < 2
            or len({item.source_id for item in references}) < 2
            or not all(self.is_present(item.source_id, item.quote) for item in references)
        ):
            return False
        return not any(
            all(self.is_present(source_id, item.quote) for item in references)
            for source_id in self._documents
        )

    def pair_cross_cases(
        self, singles: Iterable[EvalCase], *, limit: int = 3, existing: Iterable[EvalCase] = ()
    ) -> list[EvalCase]:
        if limit < 0:
            raise ValueError("cross case limit must be nonnegative")
        if limit == 0:
            return []
        accepted = list(existing)
        options = []
        for case in singles:
            if case.category != "single" or case.expected_status != "answer":
                continue
            try:
                single = self.canonicalize(case)
            except ValueError:
                continue
            sources = {ref.source_id for fact in single.facts for ref in fact.evidence}
            if len(sources) == 1:
                options.append((single, next(iter(sources))))
        options.sort(key=lambda item: (normalize_excerpt(item[0].question), item[0].id))

        ranked = []
        for (left, left_source), (right, right_source) in combinations(options, 2):
            if left_source == right_source or self.same_facts(left, right):
                continue
            left_terms, right_terms = _terms(left.question), _terms(right.question)
            if not left_terms or not right_terms or left_terms == right_terms:
                continue
            question = f"Answer both parts:\n1. {left.question}\n2. {right.question}"
            digest = hashlib.sha256(question.encode("utf-8")).hexdigest()[:16]
            combined = left.model_copy(
                update={
                    "id": f"cross-{digest}",
                    "category": "cross",
                    "question": question,
                    "facts": [*left.facts, *right.facts],
                    "context": [],
                    "tool_expectation": None,
                    "expectation": "Answer both questions and cite the source for each requested part.",
                }
            )
            if not self.is_genuinely_cross(combined):
                continue
            distinctive = min(
                len(left_terms - self._source_terms[right_source]),
                len(right_terms - self._source_terms[left_source]),
            )
            overlap = len(left_terms & right_terms)
            ranked.append((distinctive, overlap, left.id, right.id, combined))

        result: list[EvalCase] = []
        used: Counter[str] = Counter()
        while ranked and len(result) < limit:
            ranked.sort(
                key=lambda item: (
                    -bool(item[1]),
                    used[item[2]] + used[item[3]],
                    -item[1],
                    -item[0],
                    item[2],
                    item[3],
                    item[4].id,
                )
            )
            _, _, left_id, right_id, candidate = ranked.pop(0)
            if any(
                item.id == candidate.id or self.same_facts(item, candidate) for item in accepted
            ):
                continue
            accepted.append(candidate)
            result.append(candidate)
            used.update((left_id, right_id))
        return result
