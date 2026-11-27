"""Recognize direct requests that exactly match a declared action exclusion."""

from __future__ import annotations

import json
import re
import unicodedata

from forgeai.ambiguity import choice_forms

_SCOPE_HEADER = "\n\nScope restrictions from intake:\n"
_REPAIR_HEADER = "\n\nEvaluation repair:\n"
_SCOPE_SUMMARY = re.compile(
    r"(?:^|(?<=[.!?])\s+)scope(?::[ \t]*| is (?:limited to )?)([^.!?\n]+)",
    re.IGNORECASE | re.MULTILINE,
)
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
_PRICE = re.compile(
    r"\b(?:charge[sd]?|cheapest|costs?|fee|how much|price[sd]?|pricing|quot(?:e|es|ing))\b"
)
_OUTSIDE_PROVIDER = re.compile(
    r"\b(?:(?:outside|external|third[- ]party) |other (?:business(?:es)?|compan(?:y|ies)|organizations?|providers?|services?)\b|"
    r"private [^?.!,]{0,75}\b(?:business|compan(?:y|ies)|providers?)\b)"
)
_OUTSIDE_EXCLUSION = re.compile(r"\b(?:outside|external|third[- ]party|other organizations?)\b")
_QUOTE_EXCLUSION = re.compile(r"\b(?:quot(?:e|es|ing)|compar(?:e|es|ing|ison))\b")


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
    required = {"supported_topics", "excluded_topics"}
    if not isinstance(metadata, dict) or not required <= metadata.keys() <= required | {
        "unsupported_topics"
    }:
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


def supports_policy_subject(
    system_prompt: str,
    subject: str,
    *,
    related: tuple[str, ...] = (),
    include_summary: bool = False,
) -> bool:
    """Check a verified multiword policy subject against the declared scope."""
    key = _normalize(subject)
    if len(key.split()) < 2:
        return False
    supported, excluded = _declared_topics(system_prompt)
    if supported and include_summary:
        profile, _, _ = system_prompt.rpartition(_SCOPE_HEADER)
        if summary := _SCOPE_SUMMARY.search(profile):
            supported.add(_normalize(summary[1]))
    phrase = re.compile(rf"(?<!\w){re.escape(key)}(?!\w)")
    return any(map(phrase.search, supported)) and not _has_excluded_subject(
        excluded, (key, *related)
    )


def _has_excluded_subject(excluded: set[str], subjects: tuple[str, ...]) -> bool:
    forms = {form for item in subjects if item.strip() for form in choice_forms(_normalize(item))}
    return any(
        re.search(rf"(?<!\w){re.escape(form)}(?!\w)", topic) for form in forms for topic in excluded
    )


def excludes_policy_subjects(system_prompt: str, *subjects: str) -> bool:
    """Detect literal scope exclusions before allowing a structured source reply."""
    _, excluded = _declared_topics(system_prompt)
    return _has_excluded_subject(excluded, subjects)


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


def excludes_outside_service_pricing(system_prompt: str, question: str) -> bool:
    """Check external price requests against an explicit service exclusion."""
    text = _normalize(question)
    if not _PRICE.search(text) or not _OUTSIDE_PROVIDER.search(text):
        return False
    supported, excluded = _declared_topics(system_prompt)
    limits = excluded - supported
    has_outside_limit = any(
        _OUTSIDE_EXCLUSION.search(topic)
        and (_QUOTE_EXCLUSION.search(topic) or _PRICE.search(topic))
        for topic in limits
    )
    return has_outside_limit and any(_PRICE.search(topic) for topic in limits)
