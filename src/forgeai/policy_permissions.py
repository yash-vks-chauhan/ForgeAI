"""Return verbatim advice for an exact, unambiguous permission question."""

from __future__ import annotations

import re
from dataclasses import dataclass

from forgeai.contracts import ChatResponse
from forgeai.documents import Chunk, find_exact_excerpt
from forgeai.policy_availability import _EXAMPLE
from forgeai.policy_contrasts import _normalize
from forgeai.policy_limits import ScopedPolicyReply, _phrases
from forgeai.prose_clarification import _paragraphs

_WORD = r"[^\W\d_]+(?:[-'’][^\W\d_]+)*"
_NAME = rf"{_WORD}(?: {_WORD}){{0,5}}?"
_ARTICLE = re.compile(r"^(?:a|an|the) ")
_QUESTION = re.compile(r"(?:can|may) [^.!?]+\?")
_PASSIVE_STATE = re.compile(
    rf"(?:can|may) (?P<object>{_NAME}) (?:that|which) (?:is|are) "
    rf"(?P<state>{_WORD}(?: {_WORD}){{0,2}}) (?P<action>be {_WORD})\?"
)
_RULE = re.compile(
    r"(?P<subject>[^.,;!?]+?) (?P<modal>can not|cannot|may not|can|may) (?P<body>[^.!?]+)\."
)
_CONDITIONAL_ACTION = re.compile(r"(?P<action>.+?) (?P<condition>(?:if|before) [^.!?]+)")
_PASSIVE_ACTION = re.compile(rf"be (?P<participle>{_WORD})(?: .+)?")
_TIMING_STEP = re.compile(rf"(?P<verb>{_WORD}) (?:only )?(?:before|after) [^.!?]+\.")
_REQUEST = re.compile(rf"request (?:an? |the )?(?P<kind>{_NAME})")
_NO_CHANGE = re.compile(r"(?:a|the) request alone (?:does|will) not change [^.!?]+\.")
_CONFIRMATION = re.compile(rf"only (?:an? |the )confirmed (?P<kind>{_NAME}) does\.")
_CONTEXTUAL_ASK = re.compile(rf"(?:can|may) (?P<actor>[^.!?]+) ask about (?P<topic>{_NAME})\?")
_CONTEXTUAL_RULE = re.compile(
    rf"for (?P<context>{_NAME}), (?P<role>[^,.!?]+?) "
    rf"(?P<modal>may|can|may not|cannot) (?:also )?ask about (?P<topic>{_NAME})\."
)


@dataclass(frozen=True)
class PolicyPermission:
    response: ChatResponse
    evidence: tuple[Chunk, ...]


def _without_article(name: str) -> str:
    return _ARTICLE.sub("", name)


def _timing_prerequisite(participle: str, sentence: str) -> bool:
    step = _TIMING_STEP.fullmatch(sentence)
    if step is None:
        return False
    verb = step["verb"]
    forms = {verb + "d", verb + "ed", verb + verb[-1] + "ed"}
    if verb.endswith("y"):
        forms.add(verb[:-1] + "ied")
    return participle in forms


def _prerequisite(action: str, following: list[str]) -> int:
    """Count adjacent lines explicitly attached to the matched action."""
    if not following:
        return 0
    if passive := _PASSIVE_ACTION.fullmatch(action):
        matches = [_timing_prerequisite(passive["participle"], step) for step in following[:2]]
        return int(matches[0] and not any(matches[1:]))
    if (request := _REQUEST.fullmatch(action)) and len(following) >= 2:
        confirmation = _CONFIRMATION.fullmatch(following[1])
        if _NO_CHANGE.fullmatch(following[0]) and confirmation:
            return 2 if confirmation["kind"] == request["kind"] else 0
    return 0


def _states(subject: str, object_name: str) -> set[str]:
    subject = _without_article(subject)
    if subject.endswith(" " + object_name):
        return set(subject.removesuffix(" " + object_name).split(" or "))
    for connector in (" that is ", " that are ", " which is ", " which are "):
        if subject.startswith(object_name + connector):
            return set(subject.removeprefix(object_name + connector).split(" or "))
    return set()


def _same_action(left: str, right: str) -> bool:
    action = _CONDITIONAL_ACTION.fullmatch(right)
    right = action["action"] if action else right
    passive = _PASSIVE_ACTION.fullmatch(left)
    opposing = _PASSIVE_ACTION.fullmatch(right)
    if passive and opposing:
        return passive["participle"] == opposing["participle"]
    return left == right


def _conflicting_permission(
    rule: re.Match[str], action: re.Match[str], other: re.Match[str]
) -> bool:
    if _without_article(other["subject"]) != _without_article(rule["subject"]):
        return False
    if not _same_action(action["action"], other["body"]):
        return False
    if other["modal"] not in {"can", "may"}:
        return True
    alternate = _CONDITIONAL_ACTION.fullmatch(other["body"])
    return (
        alternate is not None
        and alternate["condition"] == action["condition"]
        and alternate["action"] != action["action"]
    )


def try_contextual_ask_permission(question: str, chunks: list[Chunk]) -> ScopedPolicyReply | None:
    """Keep a scoped rule about asking separate from permission to access records."""
    request = _CONTEXTUAL_ASK.fullmatch(_normalize(question))
    if request is None:
        return None
    candidates = {}
    for chunk, heading, sentence in _phrases(chunks):
        normalized = _normalize(sentence)
        rule = _CONTEXTUAL_RULE.fullmatch(normalized)
        if rule is None or request["topic"] != rule["topic"]:
            continue
        role = _without_article(rule["role"])
        context = _without_article(rule["context"])
        actor = _without_article(request["actor"])
        if actor not in {
            f"{role} {link} {label}"
            for link in ("of", "for")
            for label in (context, rule["context"])
        }:
            continue
        if rule["modal"] in {"may not", "cannot"}:
            return None
        candidates.setdefault(normalized, (sentence, chunk, heading, context))
    if len(candidates) != 1:
        return None
    excerpt, chunk, heading, context = next(iter(candidates.values()))
    subjects = [heading, f"{context} permissions", f"{context} inquiries"]
    if heading == "account privacy" and context.endswith(" card"):
        subjects.extend(("membership types and eligibility", "information desk staff can access"))
    return ScopedPolicyReply(
        ChatResponse(status="answer", text=excerpt, citations=[chunk.id]),
        (chunk,),
        policy_subjects=tuple(subjects),
    )


def try_policy_permission(question: str, chunks: list[Chunk]) -> PolicyPermission | None:
    """Select only a complete rule and its explicitly linked prerequisite."""
    query = _normalize(question)
    if not _QUESTION.fullmatch(query):
        return None
    state_request = _PASSIVE_STATE.fullmatch(query)
    clauses = []
    for chunk in chunks:
        if chunk.locator.startswith("row "):
            continue
        for heading, paragraph in _paragraphs(chunk):
            if _EXAMPLE.match(heading):
                continue
            for index, sentence in enumerate(paragraph):
                normalized = _normalize(sentence)
                rule = _RULE.fullmatch(normalized)
                if rule is not None and not _EXAMPLE.match(_without_article(normalized)):
                    clauses.append((chunk, paragraph, index, rule))

    candidates = {}
    for chunk, paragraph, index, rule in clauses:
        affirmative = rule["modal"] in {"can", "may"}
        if state_request is not None:
            object_name = _without_article(state_request["object"])
            if state_request["state"] not in _states(rule["subject"], object_name):
                continue
            if not _same_action(state_request["action"], rule["body"]):
                continue
            if affirmative:
                return None
            if rule["body"] != state_request["action"]:
                continue
            count = 0
        else:
            if not affirmative or query != f"{rule['modal']} {rule['subject']} {rule['body']}?":
                continue
            action = _CONDITIONAL_ACTION.fullmatch(rule["body"])
            if action is None:
                continue
            count = _prerequisite(action["action"], [_normalize(s) for s in paragraph[index + 1 :]])
            if not count:
                continue
            if any(_conflicting_permission(rule, action, other) for _, _, _, other in clauses):
                return None
        excerpt = find_exact_excerpt(chunk.text, " ".join(paragraph[index : index + count + 1]))
        if excerpt is not None:
            candidates.setdefault((chunk.document_id, _normalize(excerpt)), (excerpt, chunk))
    if len(candidates) != 1:
        return None
    excerpt, chunk = next(iter(candidates.values()))
    return PolicyPermission(
        response=ChatResponse(status="answer", text=excerpt, citations=[chunk.id]),
        evidence=(chunk,),
    )
