"""Derive a clarification from parallel deadline rules in one source section."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal

from forgeai.policy_contrasts import _NUMBER, _UNIT, _normalize, _value

_WORD = r"[^\W_]+(?:[-'’][^\W_]+)*"
_PHRASE = rf"{_WORD}(?: {_WORD}){{0,3}}"
_ACTION = (
    r"(?:checked out|delivered|filed|issued|lodged|ordered|received|registered|requested|"
    r"reserved|sent|submitted|transferred) (?:at|by|from|in|through|to|via|with)"
)
_RULE = re.compile(
    rf"(?:an?|the) (?P<subject>{_PHRASE}) (?P<action>{_ACTION}) "
    rf"(?:the )?(?P<label>{_PHRASE}) is due (?P<timing>.+)\.",
    re.IGNORECASE,
)
_TIMING = re.compile(
    rf"(?P<amount>{_NUMBER}) (?P<unit>{_UNIT}) (?P<relation>after|before) "
    rf"(?P<event>{_WORD}(?: {_WORD}){{1,8}})",
)
_HEADING = re.compile(r"^(#{1,6})[ \t]+([^\n]+)$", re.MULTILINE)
_EXAMPLE = re.compile(r"\b(?:examples?|hypotheticals?|illustrations?|samples?|scenarios?)\b", re.I)
_EXAMPLE_BLOCK = re.compile(
    r"^(?:for example\b|(?:(?:worked|practice) )?"
    r"(?:examples?|hypotheticals?|illustrations?|samples?|scenarios?)\b)",
    re.IGNORECASE,
)
_CONDITION = re.compile(r"\b(?:and|except|if|only|or|unless|whether)\b", re.IGNORECASE)


@dataclass(frozen=True)
class DeadlineOption:
    label: str
    quote: str


@dataclass(frozen=True)
class DeadlineContrast:
    subject: str
    question: str
    clarification: str
    options: tuple[DeadlineOption, DeadlineOption]


@dataclass(frozen=True)
class _Rule:
    section: int
    action: str
    unit: str
    relation: str
    event: str
    amount: Decimal
    option: DeadlineOption


def _policy_sections(text: str, *, include_heading: bool = False) -> Iterator[str]:
    start = 0
    prefix = ""
    example_level = None
    for heading in _HEADING.finditer(text):
        level = len(heading[1])
        if example_level is None:
            yield prefix + text[start : heading.start()]
        if example_level is None or level <= example_level:
            example_level = level if _EXAMPLE.search(heading[2]) else None
        start = heading.end()
        prefix = heading[0] if include_heading else ""
    if example_level is None:
        yield prefix + text[start:]


def _clauses(section: str) -> Iterator[str]:
    for block in re.split(r"\n[ \t]*\n+", section.strip()):
        for clause in re.split(r"(?<=[.!?])\s+", block):
            clause = clause.strip()
            if _EXAMPLE_BLOCK.match(clause):
                return
            yield clause


def deadline_contrasts(section: str) -> Iterator[DeadlineContrast]:
    """Yield focused questions for two fully stated, unequal versions of a deadline."""
    by_subject: dict[str, dict[str, _Rule | None]] = defaultdict(dict)
    for index, source_section in enumerate(_policy_sections(section)):
        for quote in _clauses(source_section):
            clause = " ".join(quote.split())
            match = _RULE.fullmatch(clause)
            if match is None:
                continue
            subject = _normalize(match["subject"])
            timing = _TIMING.fullmatch(_normalize(match["timing"]))
            rule = None
            if timing is not None and not _CONDITION.search(clause):
                rule = _Rule(
                    section=index,
                    action=_normalize(match["action"]),
                    unit=timing["unit"].removesuffix("s"),
                    relation=timing["relation"],
                    event=timing["event"],
                    amount=_value(timing["amount"]),
                    option=DeadlineOption(match["label"], quote),
                )
            by_subject[subject].setdefault(_normalize(clause), rule)

    for subject, rules in by_subject.items():
        if len(rules) != 2:
            continue
        first, second = rules.values()
        if (
            first is None
            or second is None
            or first.amount == second.amount
            or (first.section, first.action, first.unit, first.relation, first.event)
            != (second.section, second.action, second.unit, second.relation, second.event)
        ):
            continue
        labels = [f" {_normalize(rule.option.label)} " for rule in (first, second)]
        if labels[0] in labels[1] or labels[1] in labels[0]:
            continue
        event = re.sub(r"^its ", "the ", first.event)
        yield DeadlineContrast(
            subject=subject,
            question=f"How long {first.relation} {event} is my {subject} due?",
            clarification=(
                f"Was your {subject} {first.action} {first.option.label} or {second.option.label}?"
            ),
            options=(first.option, second.option),
        )
