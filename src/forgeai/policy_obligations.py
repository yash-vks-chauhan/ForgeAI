"""Answer a named participant's procedure question from a complete duty clause."""

from __future__ import annotations

import re

from forgeai.contracts import ChatResponse
from forgeai.documents import Chunk
from forgeai.policy_limits import ScopedPolicyReply, _phrases

_WORD = r"[^\W\d_]+(?:[-'’][^\W\d_]+)*"
_PHRASE = rf"{_WORD}(?: {_WORD}){{0,6}}?"
_REQUEST = re.compile(
    rf"(?:what must (?P<must>{_PHRASE}) do|what does (?P<need>{_PHRASE}) (?:need|have) to do) "
    rf"(?:to (?:complete|finish)|for|during|when (?:completing|finishing)) "
    rf"(?:the )?(?P<process>{_PHRASE})\?",
    re.I,
)
_DUTY = re.compile(
    rf"(?P<role>{_PHRASE}) "
    r"(?P<modal>must not|may not|cannot|can’t|can't|must|is required to|are required to) "
    r"(?P<actions>[^.!?]+)\.",
    re.I,
)
_ARTICLE = re.compile(r"^(?:a|an|the) ")
_UNNAMED_ROLES = {"he", "i", "she", "they", "we", "you"}
_CONDITIONAL = re.compile(r"\b(?:assuming|given|if|unless|when|whether)\b", re.I)
_PROHIBITIONS = {"must not", "may not", "cannot", "can’t", "can't"}
_SECTION_SCOPE_ALIASES = {
    "card types and eligibility": ("membership types and eligibility", "membership eligibility"),
}


def _actors(phrase: str) -> frozenset[str]:
    return frozenset(_ARTICLE.sub("", item) for item in phrase.casefold().split(" or "))


def try_policy_obligations(question: str, chunks: list[Chunk]) -> ScopedPolicyReply | None:
    """Return an exact obligation when the actor and procedure select one source rule."""
    request = _REQUEST.fullmatch(" ".join(question.strip().split()))
    if request is None:
        return None
    actors = _actors(request["must"] or request["need"])
    process = request["process"].casefold().removesuffix(" process")
    if actors & _UNNAMED_ROLES or _CONDITIONAL.search(process):
        return None
    names_process = re.compile(
        rf"(?:attend|complete|finish|be present for) (?:the )?{re.escape(process)}"
        r"(?=[,;]|$| (?:except|if|only|unless)\b)",
        re.I,
    )

    matches = {}
    for chunk, heading, clause in _phrases(chunks):
        normalized = " ".join(clause.split())
        rule = _DUTY.fullmatch(normalized)
        if (
            rule is not None
            and not _CONDITIONAL.search(rule["role"])
            and actors <= _actors(rule["role"])
            and names_process.match(rule["actions"])
        ):
            if rule["modal"].casefold() in _PROHIBITIONS:
                return None
            matches.setdefault(normalized.casefold(), (chunk, heading, clause))
    if len(matches) != 1:
        return None
    chunk, heading, clause = next(iter(matches.values()))
    subjects = (f"{process} process", f"{process} requirements", heading)
    return ScopedPolicyReply(
        ChatResponse(status="answer", text=clause, citations=[chunk.id]),
        (chunk,),
        policy_subjects=(*subjects, *_SECTION_SCOPE_ALIASES.get(heading, ())),
        policy_entities=(process,),
    )
