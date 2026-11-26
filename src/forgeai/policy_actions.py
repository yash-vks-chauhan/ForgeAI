"""Derive clarification questions from prose that contrasts the same action."""

import re
from collections.abc import Iterator

_MODAL = re.compile(r"(?:can|may) (.+)", re.I)
_CONDITIONAL = re.compile(r"(.+?) only (?:while|if|with) .+", re.I)
_CONDITIONAL_FIRST = re.compile(r"only (.+?) (?:while|if|with) .+", re.I)
_INDEPENDENT = re.compile(r"(.+?) (?:alone|independently)", re.I)
_FILING = re.compile(r"(?:files?|sends?|submits?) the (.+?) (within|with) (.+)", re.I)
_REQUIRED = re.compile(r"must (?!not\b)(.+)", re.I)
_EXEMPT = re.compile(r"(?:need not|do(?:es)? not (?:have|need) to) (.+)", re.I)
_TIMED_SUFFIX = re.compile(r" \d+ (?:seconds?|minutes?|hours?|days?|weeks?) before .+$", re.I)
_EXEMPT_AT = re.compile(r"do(?:es)? not require (.+?) ([\w]+)-([\w]+)", re.I)
_ACTION_AT = re.compile(r"([\w]+) ([\w]+) at (?:(?:an?|the) )?(.+)", re.I)


def _body(label: str, quote: str) -> str | None:
    label = " ".join(label.split())
    if not label:
        return None
    clause = " ".join(quote.split()).removesuffix(".")
    actor = re.match(rf"^(?:(?:an?|the) )?{re.escape(label)} (.+)$", clause, re.I)
    if actor is None or re.search(r"[.!?](?:\s|$)", actor[1]):
        return None
    return actor[1]


def _permission(body: str) -> tuple[str, str] | None:
    modal = _MODAL.fullmatch(body)
    if modal is None:
        return None
    for pattern, kind in (
        (_CONDITIONAL, "conditional"),
        (_CONDITIONAL_FIRST, "conditional"),
        (_INDEPENDENT, "independent"),
    ):
        matched = pattern.fullmatch(modal[1])
        if matched is not None and not re.match(r"(?:not|never|only)\b", matched[1], re.I):
            return matched[1], kind
    return None


def _filing(body: str) -> tuple[str, str] | None:
    matched = _FILING.fullmatch(body)
    if matched is None:
        return None
    object_name, trigger, timing = matched.groups()
    if trigger.casefold() == "within" and re.match(
        r"\d+ (?:minutes?|hours?|days?|weeks?)\b", timing, re.I
    ):
        return object_name, "interval"
    if trigger.casefold() == "with" and re.search(
        r"\b(?:in the same|at the same time)\b", timing, re.I
    ):
        return object_name, "together"
    return None


def _same_obligation(required: str, exempt: str) -> str | None:
    requirement = _REQUIRED.fullmatch(required)
    if requirement is None:
        return None
    action = _TIMED_SUFFIX.sub("", requirement[1])
    negation = _EXEMPT.fullmatch(exempt)
    if negation is not None and action.casefold() == negation[1].casefold():
        return action

    # An exact site + hyphenated action is the noun form of a phrasal action at that site.
    explicit = _ACTION_AT.fullmatch(action)
    nominal = _EXEMPT_AT.fullmatch(exempt)
    if explicit is not None and nominal is not None:
        verb, particle, site = explicit.groups()
        if tuple(part.casefold() for part in (site, verb, particle)) == tuple(
            part.casefold() for part in nominal.groups()
        ):
            return action
    return None


def action_contrast_questions(
    left_label: str, left_quote: str, right_label: str, right_quote: str
) -> Iterator[tuple[str, str]]:
    """Yield a personalized question only when both exact labels qualify the same action."""
    first = " ".join(left_label.split())
    second = " ".join(right_label.split())
    if not first or not second or first.casefold() == second.casefold():
        return
    left, right = _body(first, left_quote), _body(second, right_quote)
    if left is None or right is None:
        return
    clarify = f"Which applies to you, {first} or {second}?"

    left_permission, right_permission = _permission(left), _permission(right)
    if left_permission and right_permission:
        action, kind = left_permission
        other_action, other_kind = right_permission
        if action.casefold() == other_action.casefold() and kind != other_kind:
            yield f"What conditions apply when I {action}?", clarify
            return

    left_filing, right_filing = _filing(left), _filing(right)
    if left_filing and right_filing:
        object_name, timing = left_filing
        other_object, other_timing = right_filing
        if object_name.casefold() == other_object.casefold() and timing != other_timing:
            yield f"When should I file the {object_name}?", clarify
            return

    action = _same_obligation(left, right) or _same_obligation(right, left)
    if action:
        yield f"Do I need to {action}?", clarify
