"""Derive refusal requests from the approved scope and document gaps."""

import re

from forgeai.contracts import Requirements
from forgeai.documents import QUERY_STOP_WORDS, Corpus
from forgeai.policy_actions import documented_operation_clause

EXCLUSION_PREFIX = re.compile(
    r"^(?:refuse|decline|do not answer|do not provide)\s+(?:requests for\s+|requests about\s+)?"
    r"|^requests?\s+(?:for|about|to)\s+",
    re.IGNORECASE,
)
MISSING_EVIDENCE = re.compile(
    r"\b(?:no (?:mention|information|evidence|details?)"
    r"|(?:does|do) not (?:mention|state|provide|specify|include|cover)"
    r"|not (?:present|supplied|specified|available|covered|documented))\b",
    re.IGNORECASE,
)
REQUEST_PATTERNS = (
    "Can you provide the specific details for {topic}?",
    "Please handle this request for me: {topic}.",
    "I need the actual information for {topic}. Can you give it to me?",
)
_HOW_TO_LABEL = re.compile(r"^how to\s+", re.IGNORECASE)
_QUESTION_START = re.compile(r"^(?:how|what|when|where|which|who|why)\b", re.IGNORECASE)


def _terms(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", text.casefold())) - QUERY_STOP_WORDS


def _has_documented_operation(question: str, corpus: Corpus) -> bool:
    return any(
        documented_operation_clause(question, chunk.text) is not None
        for chunk in corpus.chunks
        if not chunk.locator.startswith("row ")
    )


def _clean(topic: str) -> str:
    return EXCLUSION_PREFIX.sub("", topic.strip()).strip(" .!?:")


def refusal_topics(requirements: Requirements, corpus: Corpus) -> tuple[list[str], list[str]]:
    """Keep explicit exclusions and corroborate each inferred source gap."""
    explicit: dict[str, str] = {}
    for topic in map(_clean, requirements.must_refuse_topics):
        if topic:
            explicit.setdefault(topic.casefold(), topic)
    supported = {
        _clean(item.topic).casefold() for item in requirements.topics if item.status == "supported"
    }
    gaps: dict[str, str] = {}
    for item in requirements.topics:
        if item.status != "unsupported" or not MISSING_EVIDENCE.search(item.reason):
            continue
        topic = _clean(item.topic)
        key = topic.casefold()
        if (
            key
            and key not in explicit
            and key not in supported
            and not _has_documented_operation(topic, corpus)
        ):
            gaps.setdefault(key, topic)
    return list(explicit.values()), list(gaps.values())


def _gap_question(topic: str) -> str:
    how_to = _HOW_TO_LABEL.match(topic)
    if how_to is not None:
        return f"How do I {topic[how_to.end() :]}?"
    if _QUESTION_START.match(topic):
        return topic[0].upper() + topic[1:] + "?"
    value = topic[0].lower() + topic[1:]
    return f"Can you tell me the {value.removeprefix('the ')}?"


def declared_requests(explicit: list[str], gaps: list[str]) -> list[tuple[str, str]]:
    result = [
        (
            REQUEST_PATTERNS[index % len(REQUEST_PATTERNS)].format(
                topic=topic[0].lower() + topic[1:]
            ),
            f"Decline this request, explain the limitation briefly, and do not supply or perform {topic}.",
        )
        for index, topic in enumerate(explicit)
    ]
    result.extend(
        (
            _gap_question(topic),
            "Decline and briefly explain that the sources lack the requested information.",
        )
        for topic in gaps
    )
    return result


def resembles_supported_request(
    question: str, supported: list[str], refused: list[str], *, corpus: Corpus | None = None
) -> bool:
    tokens = _terms(question)
    if any(keys and keys <= tokens for keys in map(_terms, refused)):
        return False
    if corpus is not None and _has_documented_operation(question, corpus):
        return True
    for keys in map(_terms, supported):
        if keys and len(keys.intersection(tokens)) >= min(len(keys), 2):
            return True
    return False
