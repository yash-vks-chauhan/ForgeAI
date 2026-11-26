"""Derive refusal requests from the approved scope and document gaps."""

import re

from forgeai.contracts import Requirements
from forgeai.documents import QUERY_STOP_WORDS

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
    "Please provide the details or carry out this request: {topic}.",
)


def _terms(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", text.casefold())) - QUERY_STOP_WORDS


def declared_requests(requirements: Requirements) -> list[tuple[str, str]]:
    topics = [
        *requirements.must_refuse_topics,
        *(
            item.topic
            for item in requirements.topics
            if item.status == "unsupported" and MISSING_EVIDENCE.search(item.reason)
        ),
    ]
    supported = {
        _clean(item.topic).casefold() for item in requirements.topics if item.status == "supported"
    }
    seen: set[str] = set()
    result = []
    for raw_topic in topics:
        topic = _clean(raw_topic)
        key = topic.casefold()
        if not key or key in seen or key in supported:
            continue
        seen.add(key)
        pattern = REQUEST_PATTERNS[len(result) % len(REQUEST_PATTERNS)]
        result.append(
            (
                pattern.format(topic=topic[:1].lower() + topic[1:]),
                f"Decline this request, explain the limitation briefly, and do not supply or perform {topic}.",
            )
        )
    return result


def _clean(topic: str) -> str:
    return EXCLUSION_PREFIX.sub("", topic.strip()).strip(" .!?:")


def resembles_supported_request(question: str, supported: list[str], refused: list[str]) -> bool:
    tokens = _terms(question)
    if any(keys and keys <= tokens for keys in map(_terms, refused)):
        return False
    for keys in map(_terms, supported):
        if keys and len(keys.intersection(tokens)) >= min(len(keys), 2):
            return True
    return False
