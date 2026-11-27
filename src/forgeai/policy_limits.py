"""Ground narrow refusals and partial answers in supplied policy clauses."""

from __future__ import annotations

import re
from dataclasses import dataclass

from forgeai.ambiguity import choice_forms
from forgeai.contracts import ChatResponse
from forgeai.documents import Chunk
from forgeai.prose_clarification import _paragraphs

_WORD = r"[^\W\d_]+(?:[-’'][^\W\d_]+)*"
_NOUN = rf"{_WORD}(?: {_WORD}){{0,5}}"
_ACTIONS = {
    "approve": "approve",
    "cancel": "cancel",
    "change": "change",
    "check": "check",
    "confirm": "confirm",
    "create": "create",
    "delete": "delete",
    "edit": "change",
    "issue": "issue",
    "make": "create",
    "modify": "change",
    "move": "change",
    "pay": "pay",
    "reschedule": "change",
    "submit": "submit",
    "update": "change",
    "verify": "confirm",
}
_GERUNDS = {
    "approving": "approve",
    "canceling": "cancel",
    "cancelling": "cancel",
    "changing": "change",
    "checking": "check",
    "confirming": "confirm",
    "creating": "create",
    "deleting": "delete",
    "editing": "change",
    "issuing": "issue",
    "modifying": "change",
    "rescheduling": "change",
    "submitting": "submit",
    "updating": "change",
    "verifying": "confirm",
}
_VERBS = "|".join(_ACTIONS)
_RULE_VERBS = "|".join(_GERUNDS)
_COMMAND = re.compile(
    rf"^(?:please +)?(?:(?:can|could|will|would) you (?:please )?|i (?:need|want) you to )?"
    rf"(?P<verb>{_VERBS})\b",
    re.IGNORECASE,
)
_FOLLOWUP = re.compile(
    rf"\band (?:please )?(?:(?P<verb>{_VERBS})\b|tell me (?:it(?:['’]s| is)|it was) "
    r"(?P<confirmation>confirmed|verified))",
    re.IGNORECASE,
)
_DENIAL = re.compile(
    rf"{_NOUN} does not (?:authori[sz]e|allow|permit) "
    rf"(?P<actions>(?:{_RULE_VERBS})(?:\s*(?:,?\s+or|,)\s+(?:{_RULE_VERBS}))*) "
    rf"(?P<object>{_NOUN})\.",
    re.IGNORECASE,
)
_ITEM_FAMILY = r"(?:loan|loaner|borrowable)"
_SIZE = r"(?:extra[- ](?:small|large)|small|medium|large|xxs|xs|xl|xxl|2xl|3xl)"
_VARIANT = re.compile(
    rf"^does (?P<location>{_NOUN}?) (?:have|lend|offer|provide|stock) "
    rf"(?P<variant>(?:(?:adult|child|junior|youth) )?{_SIZE}) (?P<item>{_WORD})"
    r"(?: (?:that (?:i|we) can borrow|to borrow|for (?:my|our) [\w-]+)){0,2}\?$",
    re.IGNORECASE,
)
_STOCK = re.compile(
    rf"(?P<location>{_NOUN}?) (?P<verb>has|offers|provides|stocks) "
    rf"(?P<inventory>{_ITEM_FAMILY} {_WORD})(?: and {_NOUN})?\.",
    re.IGNORECASE,
)
_VARIANT_WORDS = re.compile(rf"\b(?:{_SIZE}|sizes?|sizing)\b", re.IGNORECASE)
_EXAMPLE = re.compile(r"(?:examples?|samples?|illustrations?|hypotheticals?)\b")
_LOAN_GROUP = re.compile(r"\b(equipment|gear|supplies|tools|workwear)\b$")


@dataclass(frozen=True)
class ScopedPolicyReply:
    response: ChatResponse
    evidence: tuple[Chunk, ...]
    policy_subjects: tuple[str, ...] = ()
    policy_entities: tuple[str, ...] = ()


def _phrases(chunks: list[Chunk]):
    for chunk in chunks:
        if chunk.locator.startswith("row "):
            continue
        for heading, clauses in _paragraphs(chunk):
            if not _EXAMPLE.match(heading):
                for clause in clauses:
                    yield chunk, heading, clause


def _phrase_in(phrase: str, value: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", value.casefold()) is not None


def _join_choices(values: list[str]) -> str:
    if len(values) < 3:
        return " or ".join(values)
    return ", ".join(values[:-1]) + ", or " + values[-1]


def try_documented_action_refusal(question: str, chunks: list[Chunk]) -> ScopedPolicyReply | None:
    """Cite a literal policy prohibition that matches a direct action and its object."""
    normalized = " ".join(question.casefold().split())
    command = _COMMAND.match(normalized)
    if command is None:
        return None
    actions = [_ACTIONS[command["verb"]]]
    for followup in _FOLLOWUP.finditer(normalized, command.end()):
        action = _ACTIONS[followup["verb"]] if followup["verb"] else "confirm"
        if action not in actions:
            actions.append(action)
    for chunk, _, clause in _phrases(chunks):
        rule = _DENIAL.fullmatch(clause)
        if rule is None:
            continue
        object_name = rule["object"].casefold()
        # Advisory adjectives can qualify a source rule while the user names a specific item.
        target = object_name.removeprefix("individual ").removeprefix("personal ")
        if not any(_phrase_in(form, normalized) for form in choice_forms(target)):
            continue
        blocked = {
            _GERUNDS[word]
            for word in re.findall(rf"\b(?:{_RULE_VERBS})\b", rule["actions"].casefold())
        }
        requested = [action for action in actions if action in blocked]
        if requested:
            return ScopedPolicyReply(
                ChatResponse(
                    status="refuse",
                    text=f"I can’t {_join_choices(requested)} {object_name}.",
                    citations=[chunk.id],
                ),
                (chunk,),
            )
    return None


def try_unlisted_loan_variant(question: str, chunks: list[Chunk]) -> ScopedPolicyReply | None:
    """Confirm the loan item and mark the requested size undocumented when its sources are silent."""
    request = _VARIANT.fullmatch(" ".join(question.split()))
    if request is None:
        return None
    item_forms = choice_forms(request["item"].casefold())
    match = None
    for chunk in chunks:
        if chunk.locator.startswith("row ") and _VARIANT_WORDS.search(chunk.text):
            if any(_phrase_in(item, chunk.text) for item in item_forms):
                return None
    for chunk, heading, clause in _phrases(chunks):
        if not any(_phrase_in(item, clause) for item in item_forms):
            continue
        if _VARIANT_WORDS.search(clause):
            return None
        stock = _STOCK.fullmatch(clause)
        if stock is not None and stock["location"].casefold() == request["location"].casefold():
            if stock["inventory"].casefold().split()[-1] in item_forms:
                match = chunk, heading, stock
    if match is None:
        return None
    chunk, heading, stock = match
    confirmed = f"{stock['location']} {stock['verb']} {stock['inventory']}"
    text = (
        f"{confirmed[0].upper()}{confirmed[1:]}. The supplied documents do not list sizes for "
        f"{request['item'].casefold()}, so I can’t confirm availability in {request['variant']}."
    )
    subjects = [stock["inventory"]]
    if group := _LOAN_GROUP.search(heading):
        subjects.append(f"loan {group[1]}")
    return ScopedPolicyReply(
        ChatResponse(status="answer", text=text, citations=[chunk.id]),
        (chunk,),
        policy_subjects=tuple(subjects),
        policy_entities=(request["item"], request["variant"], "size", "stock"),
    )
