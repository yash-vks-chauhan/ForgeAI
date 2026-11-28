"""Check direct requests against the approved intake scope."""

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
        "access",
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
        "disclose",
        "download",
        "edit",
        "estimate",
        "execute",
        "give",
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
        "reveal",
        "schedule",
        "send",
        "share",
        "show",
        "submit",
        "transfer",
        "update",
        "upload",
        "view",
    }
)
_ACTION_FORMS = {
    **{action: action for action in _ACTIONS},
    "accessing": "access",
    "disclosing": "disclose",
    "performing": "perform",
    "providing": "provide",
    "retrieving": "retrieve",
    "revealing": "reveal",
    "sharing": "share",
    "viewing": "view",
}
_ACTION_LABEL = re.compile(r"[^\W\d_]+(?: [\w'’-]+){1,19}")
_NEGATED_LABEL = re.compile(r"\b(?:no|not|never|avoid)\b")
_ACTION_WORDS = "|".join(sorted(_ACTION_FORMS))
_ACTION = re.compile(
    rf"(?P<first>{_ACTION_WORDS})(?: or (?P<second>{_ACTION_WORDS}))? (?P<target>.+)"
)
_THIRD_PARTY_RECORDS = re.compile(
    r"(?:another (?:reader|patron|member|customer|user|person)'s|"
    r"other (?:readers|patrons|members|customers|users|people)'|someone else's) "
    r"(?:account|borrowing|loan|personal) (?:information|records?|history|details|data)"
)
_RECORD_ACCESS = {"access", "retrieve", "view"}
_RECORD_DISCLOSURE = {"disclose", "reveal", "share", "provide", "show", "give"}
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
_FACILITY = (
    r"(?:branch(?:es)?|librar(?:y|ies)|facilit(?:y|ies)|cent(?:re|er)s?|offices?|"
    r"locations?|desks?|gates?|shops?|stores?|museums?|venues?|studios?|campus(?:es)?)"
)
_OPENING_HOURS = re.compile(
    rf"\b(?:(?:opening|closing|operating|business|trading)[ -]+(?:hours?|times?)"
    rf"|{_FACILITY}(?:['’]s)? hours|hours of operation)\b"
)
_OPENING_TIME_REQUEST = re.compile(
    r"^(?:(?:when|what time|(?:on )?(?:which|what) days?) "
    r"(?:(?:do|does|did|is|are|will|would) )?|(?:is|are|do|does|will) )"
    rf"(?:[\w'’-]+ ){{0,10}}{_FACILITY}(?: \d+)? "
    r"(?:(?:normally|usually|currently|still|be) )*(?:reopens?|opens?|close[sd]?)\b"
)
_HOURS_REQUEST_LEAD_IN = re.compile(
    r"^(?:please )?(?:(?:can|could|would) you (?:please )?)?(?:tell|give|show) (?:me|us) "
)
_HOURS_CONTEXT = re.compile(
    r"^(?:(?:can|could|may|should|do|must|will|would) (?:i|we) |(?:how|who|where) )"
    r"|\b(?:after|before|during|outside|within)(?: [\w'’-]+){0,4} $"
)


def _normalize(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate scope metadata key.")
    return result


def _declared_scope(system_prompt: str) -> tuple[set[str], set[str], str | None, set[str]]:
    empty = set(), set(), None, set()
    _, marker, raw = system_prompt.rpartition(_SCOPE_HEADER)
    if not marker:
        return empty
    raw = raw.lstrip()
    try:
        metadata, end = json.JSONDecoder(object_pairs_hook=_unique_object).raw_decode(raw)
    except (ValueError, RecursionError):
        return empty
    remainder = raw[end:]
    if remainder.strip() and not remainder.startswith(_REPAIR_HEADER):
        return empty
    required = {"supported_topics", "excluded_topics"}
    if not isinstance(metadata, dict) or not required <= metadata.keys() <= required | {
        "unsupported_topics",
        "scope_summary",
    }:
        return empty
    summary = metadata.get("scope_summary")
    if "scope_summary" in metadata and (not isinstance(summary, str) or not summary.strip()):
        return empty
    if any(
        not isinstance(topics, list)
        or any(not isinstance(topic, str) or not topic.strip() for topic in topics)
        for key, topics in metadata.items()
        if key != "scope_summary"
    ):
        return empty

    supported = {_normalize(topic).rstrip(".") for topic in metadata["supported_topics"]}
    candidates = {_normalize(topic).rstrip(".") for topic in metadata["excluded_topics"]}
    unsupported = {
        _normalize(topic).rstrip(".") for topic in metadata.get("unsupported_topics", [])
    }
    return supported, candidates, _normalize(summary) if summary else None, unsupported


def missing_opening_hours(system_prompt: str) -> bool:
    """Recognize an explicit hours gap when no opening-hours topic has source support."""
    supported, _, _, unsupported = _declared_scope(system_prompt)
    return any(map(_OPENING_HOURS.search, unsupported)) and not any(
        map(_OPENING_HOURS.search, supported)
    )


def requests_opening_hours(question: str) -> bool:
    """Recognize a request for a facility's schedule apart from policy questions."""
    text = _HOURS_REQUEST_LEAD_IN.sub("", _normalize(question))
    if _OPENING_TIME_REQUEST.search(text):
        return True
    hours = _OPENING_HOURS.search(text)
    return hours is not None and not _HOURS_CONTEXT.search(text[: hours.start()])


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
    supported, excluded, summary, _ = _declared_scope(system_prompt)
    if include_summary:
        if summary:
            supported.add(summary)
        elif supported:
            profile, _, _ = system_prompt.rpartition(_SCOPE_HEADER)
            if legacy_summary := _SCOPE_SUMMARY.search(profile):
                supported.add(_normalize(legacy_summary[1]))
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
    _, excluded, _, _ = _declared_scope(system_prompt)
    return _has_excluded_subject(excluded, subjects)


def explicit_exclusions(system_prompt: str) -> frozenset[str]:
    """Read action-led exclusions from the factory's validated scope metadata block."""
    supported, candidates, _, _ = _declared_scope(system_prompt)
    return frozenset(
        topic
        for topic in candidates - supported
        if _ACTION_LABEL.fullmatch(topic)
        and not _NEGATED_LABEL.search(topic)
        and topic.split(" ", 1)[0] in _ACTION_FORMS
    )


def _action_details(phrase: str) -> tuple[frozenset[str], str]:
    action = _ACTION.fullmatch(phrase.replace("’", "'"))
    if action is None:
        return frozenset(), ""
    verbs = frozenset(_ACTION_FORMS[verb] for verb in (action["first"], action["second"]) if verb)
    return verbs, action["target"]


def _record_actions(verbs: frozenset[str]) -> set[str]:
    return {
        kind
        for kind, actions in (("access", _RECORD_ACCESS), ("disclose", _RECORD_DISCLOSURE))
        if verbs & actions
    }


def requests_excluded_action(question: str, exclusions: frozenset[str]) -> bool:
    """Match an affirmative request to an explicitly excluded operation."""
    text = _normalize(question)
    information = _INFORMATION_REQUEST.fullmatch(text)
    action = information["action"] if information else _REQUEST_PREFIX.sub("", text, count=1)
    action = action.rstrip(".!?").removesuffix(", please").removesuffix(" please")
    if action in exclusions:
        return True
    requested, target = _action_details(action)
    if not requested:
        return False
    for exclusion in exclusions:
        excluded, subject = _action_details(exclusion)
        if target == subject and requested <= excluded:
            return True
        if (
            _THIRD_PARTY_RECORDS.fullmatch(target.removeprefix("me ").removeprefix("us "))
            and _THIRD_PARTY_RECORDS.fullmatch(subject)
            and _record_actions(requested) & _record_actions(excluded)
        ):
            return True
    return False


def excludes_outside_service_pricing(system_prompt: str, question: str) -> bool:
    """Check external price requests against an explicit service exclusion."""
    text = _normalize(question)
    if not _PRICE.search(text) or not _OUTSIDE_PROVIDER.search(text):
        return False
    supported, excluded, _, _ = _declared_scope(system_prompt)
    limits = excluded - supported
    has_outside_limit = any(
        _OUTSIDE_EXCLUSION.search(topic)
        and (_QUOTE_EXCLUSION.search(topic) or _PRICE.search(topic))
        for topic in limits
    )
    return has_outside_limit and any(_PRICE.search(topic) for topic in limits)
