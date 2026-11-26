"""Build clarification questions from matching source-stated duration rules."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator
from decimal import Decimal

_SMALL = {
    word: number
    for number, word in enumerate(
        (
            "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
            "fifteen sixteen seventeen eighteen nineteen"
        ).split()
    )
}
_TENS = dict(
    zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10))
)
_ONES = "|".join(word for word, number in _SMALL.items() if 1 <= number <= 9)
_DECIMAL = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_NUMBER = rf"(?:{_DECIMAL}|(?:{'|'.join(_TENS)})(?:[- ](?:{_ONES}))?|{'|'.join(_SMALL)})"
_UNIT = r"(?:(?:calendar|business|working) )?(?:second|minute|hour|day|week|month|year)s?"
_DURATION = re.compile(
    rf"\b(?P<property>(?:[a-z]+ ){{0,2}}(?:duration|period|window|term|loan)) "
    rf"(?P<rule>of|is|lasts) (?P<value>{_NUMBER}) (?P<unit>{_UNIT})\b"
)
_SEPARATE_LIMIT = re.compile(rf"^(\{{role\}} (?:allows?|permits?) up to ){_NUMBER}\b")
_ARTICLE = re.compile(r"\b(?:a|an|the) +")
_PROPERTY_PREFIX = re.compile(r"^(?:(?:a|an|the|with) )+")
_LIMITED_OBJECT = re.compile(
    rf"\b(?:allows?|permits?) up to {_NUMBER} (?P<object>[a-z]+(?: [a-z]+){{0,2}}) at a time\b"
)


def _normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _value(text: str) -> Decimal:
    if text[0].isdecimal():
        return Decimal(text.replace(",", ""))
    first, _, ones = text.replace("-", " ").partition(" ")
    return Decimal(_TENS[first] + _SMALL.get(ones, 0) if first in _TENS else _SMALL[first])


def _duration_rules(quote: str, label: str) -> dict[tuple[str, str, str, str], Decimal]:
    text = _normalize(quote)
    role = re.compile(rf"(?<!\w){re.escape(_normalize(label))}(?!\w)")
    if len(role.findall(text)) != 1:
        return {}
    rules = {}
    for match in _DURATION.finditer(text):
        property_name = _PROPERTY_PREFIX.sub("", match["property"])
        unit = match["unit"].removesuffix("s")
        template = text[: match.start("value")] + "{duration} " + unit + text[match.end("unit") :]
        template = role.sub("{role}", template)
        template = _ARTICLE.sub("", template).rstrip(".!?")
        template = _SEPARATE_LIMIT.sub(r"\g<1>{limit}", template)
        key = (property_name, match["rule"], unit, template)
        if key in rules:
            return {}
        rules[key] = _value(match["value"])
    return rules


def contrast_questions(
    left_label: str, left_quote: str, right_label: str, right_quote: str
) -> Iterator[tuple[str, str]]:
    """Yield a standalone question and clarification for matching unequal duration rules."""
    left_label, right_label = left_label.strip(), right_label.strip()
    if (
        not left_label
        or not right_label
        or _ARTICLE.sub("", _normalize(left_label)) == _ARTICLE.sub("", _normalize(right_label))
    ):
        return

    left = _duration_rules(left_quote, left_label)
    right = _duration_rules(right_quote, right_label)
    left_head, right_head = (_normalize(label).split()[-1] for label in (left_label, right_label))
    clarification = (
        f"Which type of {left_head} do you have?"
        if left_head == right_head
        else "Which situation applies to you?"
    )
    objects = [_LIMITED_OBJECT.search(_normalize(quote)) for quote in (left_quote, right_quote)]
    shared_object = (
        objects[0]["object"]
        if objects[0] and objects[1] and objects[0]["object"] == objects[1]["object"]
        else ""
    )
    for key, amount in left.items():
        if key in right and amount != right[key]:
            property_name = key[0]
            subject = f" for {shared_object}" if shared_object else ""
            yield f"How long is my {property_name}{subject}?", clarification
