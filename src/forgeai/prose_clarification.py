"""Recognize a personal rule whose answer depends on a missing choice."""

from __future__ import annotations

import re
from dataclasses import dataclass

from forgeai.contracts import ChatResponse
from forgeai.documents import Chunk
from forgeai.policy_actions import obligation_contrasts
from forgeai.policy_contrasts import _UNIT, _charge_rule, _limit_rule, _normalize

_WORD = r"[a-z]+(?:[-'][a-z]+)*"
_PHRASE = rf"{_WORD}(?: {_WORD}){{0,3}}"
_COUNT = re.compile(
    rf"how many (?P<object>{_PHRASE}) (?:can|may) (?:i|we) (?P<action>[a-z]+) "
    rf"(?:at once|at a time) (?:with|on|under) (?:my|our) (?P<tier>{_WORD})"
    rf"(?:,? if (?:i'm|i am|we're|we are) an? "
    rf"(?P<hint>regular|ordinary|typical|average) (?P<context>{_PHRASE}))?\?"
)
_RATE = re.compile(
    rf"how much does (?:an?|the) (?P<condition>{_WORD}) (?:item|product|service) "
    rf"(?:cost|incur) per (?P<unit>{_UNIT}) for (?:me|us),? if (?:i|we) have "
    rf"an? (?P<first>{_PHRASE}) or an? (?P<second>{_PHRASE}) "
    r"(?:that|which) (?:is|are) (?P=condition)\?"
)
_OBLIGATION = re.compile(
    r"^(?:do (?:i|we) (?:need|have) to|must (?:i|we)|am i required to|are we required to) "
    r"(?P<action>[a-z][^?!:;,]+)\?$"
)
_LIMIT_CLAUSE = re.compile(
    rf"(?:an? |the )?(?P<label>{_PHRASE}) (?P<policy>(?:allows?|permits?) up to .+)\.",
    re.IGNORECASE,
)
_RATE_CLAUSE = re.compile(
    rf"(?:an? |the )?(?P<label>{_PHRASE}) (?P<policy>(?:incurs?|is charged) .+)\.",
    re.IGNORECASE,
)
_HEADING = re.compile(r"#{1,6}\s+(.+?)\s*#*")


@dataclass(frozen=True)
class ProseClarification:
    response: ChatResponse
    evidence: tuple[Chunk, ...]


def _paragraphs(chunk: Chunk):
    heading = ""
    for block in re.split(r"\n[ \t]*\n+", chunk.text):
        lines = block.strip().splitlines()
        if lines and (title := _HEADING.fullmatch(lines[0])):
            heading = _normalize(title[1])
            lines = lines[1:]
        if lines:
            yield heading, re.split(r"(?<=[.!?])\s+", " ".join(" ".join(lines).split()))


def _count_choices(query: re.Match[str], heading: str, clauses: list[str]):
    action = query["action"]
    stem = action.removesuffix("e")
    if not {action, action + "s", stem + "ed", stem + "ing"}.intersection(
        re.findall(r"[a-z]+", heading)
    ):
        return ()
    context = set(query["context"].split()) if query["context"] else set()
    matches = []
    for clause in clauses:
        option = _LIMIT_CLAUSE.fullmatch(clause)
        if option is None:
            continue
        words = _normalize(option["label"]).split()
        if words[-1] != query["tier"]:
            continue
        if context.intersection(words[:-1]):
            return ()
        rule = _limit_rule(_normalize(option["policy"]))
        if rule is not None and rule[0][0] == query["object"]:
            matches.append((option["label"], rule))
    return tuple(matches)


def _rate_choices(query: re.Match[str], clauses: list[str]):
    expected = {f"{query['condition']} {query[part]}" for part in ("first", "second")}
    if len(expected) != 2:
        return ()
    unit = query["unit"].removesuffix("s")
    matches = []
    for clause in clauses:
        option = _RATE_CLAUSE.fullmatch(clause)
        if option is None:
            continue
        label = _normalize(option["label"])
        if label not in expected:
            continue
        rule = _charge_rule(_normalize(option["policy"]), label.split()[-1])
        if rule is not None and rule[0][0] in {unit, f"calendar {unit}"}:
            matches.append((option["label"], rule))
    return tuple(matches) if len(matches) == 2 else ()


def _obligation_key(action: str) -> tuple[str, ...]:
    return tuple(
        word
        for word in _normalize(action).replace("-", " ").split()
        if word not in {"a", "an", "the"}
    )


def _personal_obligation(action: str, chunks: list[Chunk]) -> ProseClarification | None:
    requested = _obligation_key(action)
    candidates = {}
    for chunk in chunks:
        for heading, clauses in _paragraphs(chunk):
            for documented_action, required, exempt in obligation_contrasts(clauses):
                if _obligation_key(documented_action) != requested:
                    continue
                key = (chunk.document_id, heading, _normalize(required), _normalize(exempt))
                candidates.setdefault(key, (required, exempt, chunk))
    if len(candidates) != 1:
        return None
    required, exempt, chunk = next(iter(candidates.values()))
    return ProseClarification(
        ChatResponse(
            status="clarify",
            text=f"Which applies to your situation, {required} or {exempt}?",
            citations=[chunk.id],
        ),
        (chunk,),
    )


def try_prose_clarification(question: str, chunks: list[Chunk]) -> ProseClarification | None:
    """Use one parallel set of complete source clauses or defer to normal answering."""
    normalized = _normalize(question).replace("’", "'")
    count = _COUNT.fullmatch(normalized)
    rate = _RATE.fullmatch(normalized)
    obligation = _OBLIGATION.fullmatch(normalized)
    if count is None and rate is None and obligation is None:
        return None
    prose = [chunk for chunk in chunks if not chunk.locator.startswith("row ")]
    if obligation is not None:
        return _personal_obligation(obligation["action"], prose)
    if count and (hint := count["hint"]):
        if any(re.search(rf"\b{hint}\b", chunk.text, re.IGNORECASE) for chunk in prose):
            return None

    candidates = {}
    for chunk in prose:
        for heading, clauses in _paragraphs(chunk):
            choices = (
                _count_choices(count, heading, clauses) if count else _rate_choices(rate, clauses)
            )
            labels = {_normalize(label) for label, _ in choices}
            signatures = {rule[0] for _, rule in choices}
            amounts = {rule[1] for _, rule in choices}
            if (
                not 2 <= len(choices) <= 8
                or len(labels) != len(choices)
                or len(signatures) != 1
                or len(amounts) < 2
            ):
                continue
            key = (
                chunk.document_id,
                heading if count else "",
                frozenset((_normalize(label), rule) for label, rule in choices),
            )
            candidates.setdefault(key, (tuple(label for label, _ in choices), chunk))
    if len(candidates) != 1:
        return None
    names, chunk = next(iter(candidates.values()))
    choices = " or ".join(names) if len(names) == 2 else ", ".join(names[:-1]) + ", or " + names[-1]
    return ProseClarification(
        ChatResponse(status="clarify", text=f"Do you mean {choices}?", citations=[chunk.id]),
        (chunk,),
    )
