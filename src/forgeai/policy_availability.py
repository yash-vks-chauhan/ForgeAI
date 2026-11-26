"""Use an explicit availability rule when the same item and audience are named."""

from __future__ import annotations

import re
from dataclasses import dataclass

from forgeai.contracts import ChatResponse
from forgeai.documents import Chunk
from forgeai.prose_clarification import _paragraphs

_WORD = r"[^\W\d_]+(?:[-'’][^\W\d_]+)*"
_NAME = rf"{_WORD}(?: {_WORD}){{0,9}}?"
_RULE = (
    rf"(?P<status>available|unavailable|not available) (?P<link>for|to|on|with) (?P<scope>{_NAME})"
)
_QUESTION = re.compile(rf"(?:is|are) (?P<object>{_NAME}) {_RULE}\?", re.IGNORECASE)
_CONDITION = (
    r"(?P<condition>,? (?:after|at|before|during|except|if|in|only|provided|unless|until|when|while|"
    r"with|without) [^.!?]+)"
)
_STATEMENT = re.compile(rf"(?P<object>{_NAME}) (?:is|are) {_RULE}{_CONDITION}?\.", re.IGNORECASE)
_HOLDERS = re.compile(r"(.+?) ?holders?")
_EXAMPLE = re.compile(r"(?:examples?|samples?|illustrations?|hypotheticals?)\b")
_ARTICLES = {"a", "an", "the"}
_NON_NAMES = frozenset(
    "after all another any as at because before between by currently during each every except "
    "for from he her his if in it its me my next no none not now of on only or other our per "
    "provided same she since so such that their them these they this those through to today "
    "tomorrow under unless until upon us we when whenever where which while who whose with "
    "without you your".split()
)


@dataclass(frozen=True)
class PolicyAvailability:
    response: ChatResponse
    evidence: tuple[Chunk, ...]


def _name(phrase: str) -> list[str]:
    words = phrase.casefold().split()
    if words[0] in _ARTICLES:
        words = words[1:]
    return [] if _NON_NAMES.intersection(words) else words


def _singular(word: str) -> str:
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith(("sses", "ches", "shes", "xes", "zzes")):
        return word[:-2]
    if word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def _scope(link: str, phrase: str) -> tuple[str, frozenset[str]] | None:
    words = _name(phrase)
    if not words:
        return None
    label = " ".join(words)
    category = "entitlement" if link.casefold() in {"on", "with"} else "audience"
    if category == "audience" and (holders := _HOLDERS.fullmatch(label)):
        label, category = holders[1], "entitlement"
    groups = [name.split() for name in label.split(" and ")]
    if any(not group or "and" in group for group in groups):
        return None
    if category == "audience":
        return category, frozenset(" ".join(group) for group in groups)

    # A trailing entitlement noun can qualify both names in a conjunction.
    # For example, "silver and gold pass holders" and "silver and gold passes".
    if len(groups[-1]) < 2:
        return None
    entitlement = _singular(groups[-1][-1])
    labels = []
    for group in groups:
        if _singular(group[-1]) == entitlement:
            group = group[:-1]
        if not group:
            return None
        labels.append(" ".join([*group, entitlement]))
    return category, frozenset(labels)


def try_policy_availability(question: str, chunks: list[Chunk]) -> PolicyAvailability | None:
    """Answer a literal yes/no question from a complete, unambiguous policy sentence."""
    request = _QUESTION.fullmatch(" ".join(question.split()))
    if request is None:
        return None
    subject = _name(request["object"])
    scope = _scope(request["link"], request["scope"])
    if not subject or "and" in subject or scope is None:
        return None
    category, names = scope
    match = None
    observed = set()
    for chunk in chunks:
        for heading, sentences in _paragraphs(chunk):
            if _EXAMPLE.match(heading):
                continue
            for sentence in sentences:
                rule = _STATEMENT.fullmatch(sentence)
                if rule is None or _name(rule["object"]) != subject:
                    continue
                possible = _scope(rule["link"], rule["scope"])
                if possible is None or possible[0] != category or not possible[1] & names:
                    continue
                observed.add(rule["status"].casefold() == "available")
                if len(observed) > 1:
                    return None
                if possible[1] == names and not rule["condition"] and match is None:
                    match = sentence, chunk
    if match is None:
        return None
    sentence, chunk = match
    return PolicyAvailability(
        response=ChatResponse(status="answer", text=sentence, citations=[chunk.id]),
        evidence=(chunk,),
    )
