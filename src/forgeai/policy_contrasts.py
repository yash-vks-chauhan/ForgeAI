"""Build clarification questions from matching source-stated numeric rules."""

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
    rf"\b(?:allows?|permits?) up to (?P<value>{_NUMBER}) "
    rf"(?P<object>[a-z]+(?: [a-z]+){{0,2}}) at a time\b"
)
_CURRENCY = r"(?:usd|eur|gbp|inr|cad|aud|nzd|jpy|cny|chf|sgd|zar|hkd|aed|[$€£₹¥])"
_CHARGE = re.compile(
    rf"(?:incurs?|is charged) (?P<currency>{_CURRENCY}) ?(?P<value>{_NUMBER}) per (?P<unit>{_UNIT})\b"
)
_SEPARATE_CAP = re.compile(
    rf", capped at (?P<currency>{_CURRENCY}) ?{_NUMBER} per (?P<object>[a-z]+)"
)

_AmountRule = tuple[tuple[str, ...], Decimal]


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


def _policy_predicate(quote: str, label: str) -> str:
    subject = _PROPERTY_PREFIX.sub("", _normalize(label))
    prefix = f"{subject} "
    text = _PROPERTY_PREFIX.sub("", _normalize(quote)).rstrip(".!?")
    return text.removeprefix(prefix) if subject and text.startswith(prefix) else ""


def _limit_rule(predicate: str) -> _AmountRule | None:
    match = _LIMITED_OBJECT.match(predicate)
    if not match:
        return None
    tail = predicate[match.end() :]
    join = ", with "
    duration = _DURATION.match(tail, len(join)) if tail.startswith(join) else None
    if duration is not None:
        tail = (
            tail[: duration.start("value")]
            + "{duration} "
            + duration["unit"].removesuffix("s")
            + tail[duration.end("unit") :]
        )
    return (match["object"], tail), _value(match["value"])


def _charge_rule(predicate: str, head: str) -> _AmountRule | None:
    match = _CHARGE.match(predicate)
    if not match:
        return None
    tail = predicate[match.end() :]
    cap = _SEPARATE_CAP.fullmatch(tail)
    if tail and not (cap and cap["currency"] == match["currency"] and cap["object"] == head):
        return None
    return (
        (match["unit"].removesuffix("s"), match["currency"], "capped" if cap else "uncapped"),
        _value(match["value"]),
    )


def _differences(left: _AmountRule | None, right: _AmountRule | None) -> tuple[str, ...] | None:
    if left is not None and right is not None and left[0] == right[0] and left[1] != right[1]:
        return left[0]
    return None


def contrast_questions(
    left_label: str, left_quote: str, right_label: str, right_quote: str
) -> Iterator[tuple[str, str]]:
    """Yield standalone questions and open clarifications for matching unequal rules."""
    left_label, right_label = left_label.strip(), right_label.strip()
    if (
        not left_label
        or not right_label
        or _ARTICLE.sub("", _normalize(left_label)) == _ARTICLE.sub("", _normalize(right_label))
    ):
        return

    left = _duration_rules(left_quote, left_label)
    right = _duration_rules(right_quote, right_label)
    left_words, right_words = (
        _PROPERTY_PREFIX.sub("", _normalize(label)).split() for label in (left_label, right_label)
    )
    left_head, right_head = left_words[-1], right_words[-1]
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

    left_predicate = _policy_predicate(left_quote, left_label)
    right_predicate = _policy_predicate(right_quote, right_label)
    limit = _differences(_limit_rule(left_predicate), _limit_rule(right_predicate))
    if limit is not None:
        yield f"How many {limit[0]} am I allowed at a time?", clarification

    charge = _differences(
        _charge_rule(left_predicate, left_head), _charge_rule(right_predicate, right_head)
    )
    if charge is not None:
        common = []
        for first, second in zip(left_words, right_words):
            if first != second:
                break
            common.append(first)
        kind = left_head if left_head == right_head else "item"
        subject = " ".join([*common, kind])
        yield (
            f"How much am I charged per {charge[0]} for my {subject}?",
            f"Which type of {subject} are you asking about?",
        )
