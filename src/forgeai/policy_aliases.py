"""Recognize an explicitly shared name for items available in different places."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

_WORD = r"[a-z]+(?:[-'][a-z]+)*"
_PHRASE = rf"{_WORD}(?: {_WORD}){{0,3}}"
_AVAILABLE = re.compile(
    rf"(?:an? |the )?(?P<label>{_PHRASE}) is available only (?:at|from|in) (?P<place>{_PHRASE})\.",
    re.IGNORECASE,
)
_ALIAS = re.compile(
    rf"(?:{_WORD} ){{1,4}}?(?:sometimes |also )?"
    rf"(?:call either (?:item|option) |refer to either (?:item|option) as )"
    rf"(?:an? |the )?(?P<alias>{_PHRASE})\.",
    re.IGNORECASE,
)
_EXAMPLE = re.compile(r"^#{1,6}\s+(?:examples?|samples?|hypotheticals?)\b", re.IGNORECASE)
_NEGATION = re.compile(r"\b(?:never|not|no)\b|n['’]t\b", re.IGNORECASE)


@dataclass(frozen=True)
class AliasAvailability:
    alias: str
    options: tuple[tuple[str, str], tuple[str, str]]
    place_kind: str | None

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
    example = False
    for paragraph in re.split(r"\n[ \t]*\n+", text):
        paragraph = paragraph.strip()
        if paragraph.startswith("#"):
            example = _EXAMPLE.match(paragraph) is not None
            _, _, paragraph = paragraph.partition("\n")
        if example or not paragraph:
            continue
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
            )


def _common_place_kind(first: str, second: str) -> str | None:
    left, right = first.casefold().split()[-1], second.casefold().split()[-1]
    return left if left == right else None
