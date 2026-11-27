"""Recognize an explicitly shared name for items available in different places."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass

from forgeai.documents import Chunk, find_exact_excerpt
from forgeai.eval_grounding import _source_passages
from forgeai.policy_deadlines import _policy_sections

_WORD = r"[a-z]+(?:[-'][a-z]+)*"
_PHRASE = rf"{_WORD}(?: {_WORD}){{0,3}}"
_AVAILABLE = re.compile(
    rf"(?:an? |the )?(?P<label>{_PHRASE}) is available only (?:at|from|in) (?P<place>{_PHRASE})\.",
    re.IGNORECASE,
)
_ALIAS = re.compile(
    rf"(?P<speaker>{_PHRASE}?) (?:sometimes |also )?"
    rf"(?:call |refer to )(?:either (?:item|option)|both (?:items|options)) (?:as )?"
    rf"(?:an? |the )?(?P<alias>{_PHRASE})\.",
    re.IGNORECASE,
)
_NEGATION = re.compile(r"\b(?:never|not|no)\b|n['’]t\b", re.IGNORECASE)


@dataclass(frozen=True)
class AliasAvailability:
    alias: str
    options: tuple[tuple[str, str], tuple[str, str]]
    place_kind: str | None
    speaker: str
    declaration: str

    @property
    def scope_subjects(self) -> tuple[str, ...]:
        if self.place_kind is None:
            return ()
        return f"available at each {self.place_kind}", f"{self.place_kind} usage"

    @property
    def question(self) -> str:
        return f"Where can I get the {self.alias}?"

    @property
    def clarification(self) -> str:
        return f"Do you mean the {self.options[0][0]} or the {self.options[1][0]}?"

    def matches(self, question: str) -> bool:
        alias = re.escape(self.alias)
        openings = r"(?:where (?:can|do|should) (?:i|we) (?:get|collect|pick up)|which (?:desk|location) has)"
        return (
            re.fullmatch(rf"{openings} (?:an? |the |my |our )?{alias}\?", question, re.IGNORECASE)
            is not None
        )


def alias_availability(text: str) -> Iterator[AliasAvailability]:
    paragraphs = (
        block for section in _policy_sections(text) for block in re.split(r"\n[ \t]*\n+", section)
    )
    for paragraph in paragraphs:
        sentences = re.split(r"(?<=[.!?])\s+", " ".join(paragraph.split()))
        rules: list[tuple[int, re.Match[str]]] = []
        for index, sentence in enumerate(sentences):
            if rule := _AVAILABLE.fullmatch(sentence):
                rules.append((index, rule))
                continue
            alias = _ALIAS.fullmatch(sentence)
            if alias is None or len(rules) != 2 or _NEGATION.search(sentence):
                continue
            (first, left), (second, right) = rules
            if (
                second - first > 2
                or index - second > 2
                or left["label"].casefold() == right["label"].casefold()
                or left["place"].casefold() == right["place"].casefold()
                or alias["alias"].casefold()
                in {left["label"].casefold(), right["label"].casefold()}
            ):
                continue
            yield AliasAvailability(
                alias["alias"],
                (
                    (left["label"], sentences[first]),
                    (right["label"], " ".join(sentences[second : index + 1])),
                ),
                _common_place_kind(left["place"], right["place"]),
                alias["speaker"],
                sentence,
            )


def _common_place_kind(first: str, second: str) -> str | None:
    left, right = first.casefold().split()[-1], second.casefold().split()[-1]
    return left if left == right else None


def anchored_aliases(
    chunks: list[Chunk],
) -> Iterator[tuple[AliasAvailability, tuple[Chunk, Chunk]]]:
    """Check examples and context across chunk boundaries before anchoring each option."""
    by_document = defaultdict(list)
    for chunk in chunks:
        if not chunk.locator.startswith("row "):
            by_document[chunk.document_id].append(chunk)
    for available in by_document.values():
        for passage in _source_passages(available):
            for contrast in alias_availability(passage):
                first, second = (
                    next(
                        (chunk for chunk in available if find_exact_excerpt(chunk.text, quote)),
                        None,
                    )
                    for _, quote in contrast.options
                )
                if first is not None and second is not None:
                    yield contrast, (first, second)
