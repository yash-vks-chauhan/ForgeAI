"""Derive clarification questions from prose that contrasts the same action."""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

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
_OBLIGATION_CLAUSE = re.compile(
    r"^(?:(?:an?|the) )?(?P<label>[a-z][a-z'-]*(?: [a-z][a-z'-]*){0,3}) "
    r"(?P<body>(?:must (?!not\b)|need not |(?:does?|do) not (?:require|need to|have to) )"
    r"[^.,;!?]+)\.$",
    re.IGNORECASE,
)
_ROLE_ACTION = re.compile(
    r"^(?:(?:an?|the) )?(?P<label>[a-z][a-z'-]*(?: [a-z][a-z'-]*){0,3}) "
    r"(?P<body>(?:cannot|can|may|must not|(?:must )?(?:files?|sends?|submits?)) [^.!?]+)\.$",
    re.IGNORECASE,
)
_FILING_FOCUS = re.compile(
    r"(?:files?|sends?|submits?) the (.+?) (?:within|with|before|after|at|when|by)\b",
    re.IGNORECASE,
)
_PERMISSION_FOCUS = re.compile(r" (?:if|while|after|before|with|without|except)\b", re.IGNORECASE)
_UNCLASSIFIED_PERMISSION = re.compile(r"(?:cannot|can|may|must not) (?:not )?(.+)", re.I)
ActionContrastKind = Literal["permission", "filing"]

_GROUP_QUANTIFIERS = {"all", "any", "each", "every"}


@dataclass(frozen=True)
class RoleActionRule:
    label: str
    target: str
    condition: str | None
    predicate: str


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


def obligation_contrasts(clauses: list[str]) -> Iterator[tuple[str, str, str]]:
    """Yield the action and distinct labels for co-located duties and explicit exemptions."""
    requirements = []
    exemptions = []
    for clause in clauses:
        normalized = " ".join(clause.split())
        rule = _OBLIGATION_CLAUSE.fullmatch(normalized)
        if rule is None or _NON_RULE.search(normalized):
            continue
        label, body = rule["label"], rule["body"]
        if _REQUIRED.fullmatch(body):
            requirements.append((label, body))
        else:
            exemptions.append((label, body))
    for subject, required in requirements:
        subject_terms = {
            _noun_base(word) for word in _procedure_words(subject)
        } - _GROUP_QUANTIFIERS
        for alternative, exempt in exemptions:
            other_terms = {
                _noun_base(word) for word in _procedure_words(alternative)
            } - _GROUP_QUANTIFIERS
            if subject_terms <= other_terms or other_terms <= subject_terms:
                continue
            if action := _same_obligation(required, exempt):
                yield action, subject, alternative


def role_action_rules(clauses: list[str], kind: ActionContrastKind) -> Iterator[RoleActionRule]:
    """Find exact role-labeled rules and retain competing unclassified conditions."""
    for clause in clauses:
        normalized = " ".join(clause.split())
        rule = _ROLE_ACTION.fullmatch(normalized)
        if rule is None or _NON_RULE.search(normalized):
            continue
        body = rule["body"]
        if kind == "permission":
            parsed = _permission(body)
            if parsed is None and (modal := _UNCLASSIFIED_PERMISSION.fullmatch(body)) is not None:
                parsed = (_PERMISSION_FOCUS.split(modal[1], maxsplit=1)[0], None)
        else:
            filing = body.casefold().removeprefix("must ")
            parsed = _filing(filing)
            if parsed is None and (focus := _FILING_FOCUS.match(filing)) is not None:
                parsed = (focus[1], None)
        if parsed is not None:
            yield RoleActionRule(rule["label"], parsed[0], parsed[1], body)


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


_HOW_TO = re.compile(
    r"^(?:(?:please |(?:can|could) you )?(?:explain|tell me|describe) )?"
    r"how (?:to |(?:do|can|may|should) (?:i|we|you) )([a-z]+) ([^.!?,:]+)[.?]?$",
    re.IGNORECASE,
)
_PROCEDURE_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n[ \t]*\n+")
_PROCEDURE_ACTION = re.compile(
    r"^(?:[\w’'-]+(?: +[\w’'-]+){0,7} (?:may|can|must|shall|should) )?"
    r"(?P<action>[a-z]+) (?P<object>[^,;]+?) (?:only )?"
    r"(?:after|before|when|if|by|using|at|in|upon|through|with|within) "
    r"(?P<step>[^.;]+)\.$",
    re.IGNORECASE,
)
_NON_RULE = re.compile(
    r"^(?:for example|examples?|illustrations?|hypothetically)\b|^[\"'“‘>]", re.I
)
_PROCEDURE_OBJECT_STOP = {"a", "an", "the", "my", "our", "your", "their", "his", "her"}
_OBJECT_LINK = {"and", "except", "for", "of", "or", "to", "while", "without"}
_STEP_REFERENCE = re.compile(
    r"^(?:following|consulting|checking|reading|using|referring to) "
    r"(?:(?:a|an|the|applicable|standard|relevant) )*"
    r"(?:appendix|document|guidance|guide|instructions?|manual|policy|procedures?|rules?)\b",
    re.IGNORECASE,
)
_GENERIC_STEP = {
    "a",
    "an",
    "the",
    "applicable",
    "are",
    "conditions",
    "eligible",
    "is",
    "it",
    "met",
    "they",
    "was",
    "were",
    "appropriate",
    "guidance",
    "instructions",
    "policy",
    "procedure",
    "procedures",
    "required",
    "rule",
    "rules",
    "standard",
    "usual",
}


def _procedure_words(phrase: str) -> tuple[str, ...]:
    return tuple(
        word
        for word in re.findall(r"[^\W\d_]+", phrase.casefold())
        if word not in _PROCEDURE_OBJECT_STOP
    )


def _noun_base(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def documented_operation_clause(question: str, excerpt: str) -> str | None:
    """Return a whole rule for the requested how-to action and its direct object."""
    request = _HOW_TO.fullmatch(" ".join(question.split()))
    if request is None:
        return None
    action, target = request.groups()
    target_words = tuple(map(_noun_base, _procedure_words(target)))
    if not target_words:
        return None
    for part in _PROCEDURE_SENTENCE.split(excerpt):
        clause = part.strip()
        if _NON_RULE.search(clause):
            continue
        rule = _PROCEDURE_ACTION.fullmatch(" ".join(clause.split()))
        if (
            rule is None
            or rule["action"].casefold() != action.casefold()
            or _STEP_REFERENCE.search(rule["step"])
        ):
            continue
        actual_words = _procedure_words(rule["object"])
        if _OBJECT_LINK.intersection(actual_words):
            continue
        object_words = tuple(map(_noun_base, actual_words))
        detail = set(_procedure_words(rule["step"]))
        if object_words[-len(target_words) :] == target_words and detail - _GENERIC_STEP:
            return clause
    return None
