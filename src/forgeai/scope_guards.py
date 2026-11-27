"""Recognize direct requests that exactly match a declared action exclusion."""

from __future__ import annotations

import json
import re
import unicodedata

_SCOPE_HEADER = "\n\nScope restrictions from intake:\n"
_REPAIR_HEADER = "\n\nEvaluation repair:\n"
_ACTIONS = frozenset(
    {
        "accept",
        "approve",
        "book",
        "calculate",
        "cancel",
        "change",
        "check",
        "collect",
        "confirm",
        "create",
        "delete",
        "download",
        "edit",
        "estimate",
        "execute",
        "guess",
        "include",
        "issue",
        "offer",
        "pay",
        "perform",
        "process",
        "provide",
        "publish",
        "renew",
        "reserve",
        "retrieve",
        "schedule",
        "send",
        "share",
        "submit",
        "transfer",
        "update",
        "upload",
    }
)
_ACTION_LABEL = re.compile(r"[^\W\d_]+(?: [\w'’-]+){1,19}")
_NEGATED_LABEL = re.compile(r"\b(?:no|not|never|avoid)\b")
_INFORMATION_REQUEST = re.compile(
    r"i need (?:the )?(?:(?:actual|specific) )?information for (?P<action>.+?)"
    r"(?:\. can you give it to me\?)?"
)
_REQUEST_PREFIX = re.compile(
    r"^(?:please )?(?:"
    r"(?:can|could|will|would) you (?:please )?(?:provide the specific details for )?"
    r"|i (?:need|want|would like) you to "
    r"|handle this request for me: )?"
)


def _normalize(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate scope metadata key.")
    return result


def _declared_topics(system_prompt: str) -> tuple[set[str], set[str]]:
    _, marker, raw = system_prompt.rpartition(_SCOPE_HEADER)
    if not marker:
        return set(), set()
    raw = raw.lstrip()
    try:
        metadata, end = json.JSONDecoder(object_pairs_hook=_unique_object).raw_decode(raw)
    except (ValueError, RecursionError):
        return set(), set()
    remainder = raw[end:]
    if remainder.strip() and not remainder.startswith(_REPAIR_HEADER):
        return set(), set()
    if not isinstance(metadata, dict) or metadata.keys() != {"supported_topics", "excluded_topics"}:
        return set(), set()
    if any(
        not isinstance(topics, list)
        or any(not isinstance(topic, str) or not topic.strip() for topic in topics)
        for topics in metadata.values()
    ):
        return set(), set()

    supported = {_normalize(topic).rstrip(".") for topic in metadata["supported_topics"]}
    candidates = {_normalize(topic).rstrip(".") for topic in metadata["excluded_topics"]}
    return supported, candidates


def supports_policy_subject(system_prompt: str, subject: str) -> bool:
    """Check a verified multiword policy subject against the declared scope."""
    key = _normalize(subject)
    if len(key.split()) < 2:
        return False
    supported, excluded = _declared_topics(system_prompt)
    phrase = re.compile(rf"(?<!\w){re.escape(key)}(?!\w)")
    return any(map(phrase.search, supported)) and not any(map(phrase.search, excluded))


def explicit_exclusions(system_prompt: str) -> frozenset[str]:
    """Read action-led exclusions from the factory's validated scope metadata block."""
    supported, candidates = _declared_topics(system_prompt)
    return frozenset(
        topic
        for topic in candidates - supported
        if _ACTION_LABEL.fullmatch(topic)
        and not _NEGATED_LABEL.search(topic)
        and topic.split(" ", 1)[0] in _ACTIONS
    )


def requests_excluded_action(question: str, exclusions: frozenset[str]) -> bool:
    """Match one affirmative action request after removing a plain request wrapper."""
    text = _normalize(question)
    information = _INFORMATION_REQUEST.fullmatch(text)
    action = information["action"] if information else _REQUEST_PREFIX.sub("", text, count=1)
    action = action.rstrip(".!?").removesuffix(", please").removesuffix(" please")
    return action in exclusions
