"""Preserve explicit brief requests when the intake draft leaves them out."""

import re

from forgeai.documents import QUERY_STOP_WORDS

_REQUEST = re.compile(
    r"(?:^|[.!?]\s+|,\s+(?:and\s+)?)(?:please\s+)?"
    r"(?:explain|describe|cover|answer questions about|provide (?:details|information) about)"
    r"\s+([^.!?]+)",
    re.IGNORECASE,
)
_TAIL = re.compile(
    r"\s+(?:as well|too|from (?:the )?(?:supplied|provided|attached)\b.+)$", re.IGNORECASE
)


def _terms(text: str) -> set[str]:
    return {
        word.removesuffix("s") if len(word) > 3 and not word.endswith("ss") else word
        for word in re.findall(r"[^\W_]+", text.casefold())
        if word not in QUERY_STOP_WORDS
    }


def preserve_explicit_topics(brief: str, draft: list[str], *, limit: int = 16) -> list[str]:
    """Keep clearly requested topics even when the model cannot find their evidence."""
    existing = list(dict.fromkeys(draft))
    missing = []
    terms = [_terms(topic) for topic in existing]
    for match in _REQUEST.finditer(brief):
        fragments = re.split(r",\s*(?:and\s+)?", _TAIL.sub("", match[1]))
        if len(fragments) == 1 and " and " in fragments[0].casefold():
            combined = set().union(*terms)
            if _terms(fragments[0]) <= combined:
                continue
        for fragment in fragments:
            topic = fragment.strip()
            words = _terms(topic)
            if not words or (len(fragments) == 1 and len(words) < 2) or len(words) > 12:
                continue
            if not any(words <= previous for previous in terms):
                missing.append(topic[0].upper() + topic[1:])
                terms.append(words)
    return [*missing, *existing][:limit]
