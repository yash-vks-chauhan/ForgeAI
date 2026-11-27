"""Recognize when a question already names a source-backed alternative."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

from forgeai.documents import QUERY_STOP_WORDS

_CHOICE_SUBJECT = re.compile(
    r"^(?:(?i:an?|the|only)\s+)?([^,.!?;:]{1,64}?)\s+"
    r"(?:can(?:not)?|may|must|is|are|do(?:es)?\s+not\s+require|"
    r"allows?|costs?|includes?|incurs?|requires?|"
    r"expires?|lasts?|opens?|takes?|qualifies?|receives?|files?|sends?|submits?|stores?|keeps?|"
    r"has|have)\b"
)
_NON_SELECTION = {"cannot", "except", "instead", "neither", "nor", "not", "or", "versus", "vs"}
_INCOMPLETE_SUBJECT_TAIL = {
    "and",
    "at",
    "by",
    "for",
    "from",
    "in",
    "into",
    "of",
    "on",
    "to",
    "with",
}


def question_tokens(question: str) -> list[str]:
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", question).casefold())


def choice_forms(label: str) -> set[str]:
    prefix, _, noun = label.rpartition(" ")
    forms = {noun}
    if noun.endswith("ies") and len(noun) > 4:
        forms.add(noun[:-3] + "y")
    elif noun.endswith(("sses", "shes", "ches", "xes", "zes")):
        forms.add(noun[:-2])
    elif len(noun) > 3 and noun.endswith("s") and not noun.endswith("ss"):
        forms.add(noun[:-1])
    elif noun.endswith("y") and len(noun) > 2:
        forms.add(noun[:-1] + "ies")
    elif noun.endswith(("ss", "sh", "ch", "x", "z")):
        forms.add(noun + "es")
    else:
        forms.add(noun + "s")
    return {f"{prefix} {form}".strip() for form in forms}


def source_ambiguity_label(quote: str) -> str | None:
    subject = _CHOICE_SUBJECT.match(quote)
    if subject is None:
        return None
    words = question_tokens(subject[1])
    if (
        not 1 <= len(words) <= 4
        or words[0] in {"if", "when", "once", "unless"}
        or words[-1] in _INCOMPLETE_SUBJECT_TAIL
    ):
        return None
    return subject[1] if set(words) - QUERY_STOP_WORDS else None


def specified_ambiguity_option(question: str, alternatives: Sequence[str]) -> int | None:
    """Recognize one explicitly named option, including a reordered noun qualifier."""
    if len(alternatives) != 2:
        return None
    words = question_tokens(question)
    if _NON_SELECTION.intersection(words):
        return None
    labels = [question_tokens(label) for label in alternatives]
    if not all(labels) or labels[0] == labels[1]:
        return None
    normalized = f" {' '.join(words)} "
    matches = {
        index
        for index, label in enumerate(labels)
        if any(f" {form} " in normalized for form in choice_forms(" ".join(label)))
    }

    shared = 0
    for left, right in zip(reversed(labels[0]), reversed(labels[1])):
        if left != right:
            break
        shared += 1
    if 0 < shared < min(map(len, labels)):
        subject = "|".join(
            re.escape(form) for form in sorted(choice_forms(" ".join(labels[0][-shared:])))
        )
        for index, label in enumerate(labels):
            modifier = re.escape(" ".join(label[:-shared]))
            pattern = rf"\b(?:{subject}) (?:to|for|at|on|from|in|with|under) (?:(?:a|an|the) )?{modifier}\b"
            if re.search(pattern, normalized):
                matches.add(index)
    return next(iter(matches)) if len(matches) == 1 else None
