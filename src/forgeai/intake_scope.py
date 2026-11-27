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
_PARALLEL_ACTIONS = re.compile(r"^how to ([a-z]+) (?:and|or) ([a-z]+) (.+)$", re.IGNORECASE)
_ASK_FOR_CLARIFICATION = re.compile(
    r"\b(?:ask (?:the (?:user|requester|reader|caller) )?(?:a |which |what |when |whether |for )"
    r"|clarify|clarification)\b",
    re.IGNORECASE,
)
_CLARIFICATION_TOPIC = re.compile(
    r"^(?:how to )?(?:clarif(?:y|ying|ication)|ask (?:which|what|whether|for)"
    r"|handling (?:multiple matching|ambiguous|underspecified|unclear))\b",
    re.IGNORECASE,
)
_BOUNDARY_BEHAVIOR = re.compile(r"^(?:refuse to|decline to|do not|never)\b", re.IGNORECASE)
_OUTPUT_BEHAVIOR = re.compile(
    r"^(?:how to )?(?:"
    r"(?:format|present|structure) (?:the |an? )?(?:quote|response|answer|output) (?:with|as|in)\b"
    r"|cite .+\bin (?:the |its )?(?:quote output|response|reply|answer)\b)",
    re.IGNORECASE,
)


def _terms(text: str) -> set[str]:
    return {
        word.removesuffix("s") if len(word) > 3 and not word.endswith("ss") else word
        for word in re.findall(r"[^\W_]+", text.casefold())
        if word not in QUERY_STOP_WORDS
    }


def _separate_actions(topic: str) -> list[str]:
    combined = _PARALLEL_ACTIONS.match(topic)
    if combined:
        first, second, subject = combined.groups()
        return [f"How to {action} {subject}" for action in (first, second)]
    return [topic]


def preserve_explicit_topics(brief: str, draft: list[str], *, limit: int = 16) -> list[str]:
    """Keep clearly requested topics even when the model cannot find their evidence."""
    clarifies = bool(_ASK_FOR_CLARIFICATION.search(brief))
    existing = list(
        dict.fromkeys(
            action
            for topic in draft
            if not _BOUNDARY_BEHAVIOR.match(topic)
            and not _OUTPUT_BEHAVIOR.match(topic)
            and not (clarifies and _CLARIFICATION_TOPIC.match(topic))
            for action in _separate_actions(topic)
        )
    )
    missing = []
    terms = [_terms(topic) for topic in existing]
    for match in _REQUEST.finditer(brief):
        fragments = [
            action
            for fragment in re.split(r",\s*(?:and\s+)?", _TAIL.sub("", match[1]))
            for action in _separate_actions(fragment.strip())
        ]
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
