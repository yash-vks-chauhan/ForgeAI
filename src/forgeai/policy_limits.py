"""Ground narrow refusals and partial answers in supplied policy clauses."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, replace

from forgeai.ambiguity import choice_forms
from forgeai.contracts import ChatResponse
from forgeai.documents import Chunk, find_exact_excerpt
from forgeai.eval_grounding import _source_passages
from forgeai.policy_aliases import _AVAILABLE, anchored_aliases
from forgeai.policy_deadlines import _EXAMPLE_BLOCK, _policy_sections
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
    rf"\band (?:then )?(?:please )?(?:(?P<verb>{_VERBS})\b|tell me (?:it(?:['’]s| is)|it was) "
    r"(?P<confirmation>confirmed|verified))",
    re.IGNORECASE,
)
_DENIAL = re.compile(
    rf"(?P<issuer>{_NOUN}?) does not (?:authori[sz]e|allow|permit) "
    rf"(?P<actions>(?:{_RULE_VERBS})(?:\s*(?:,?\s+or|,)\s+(?:{_RULE_VERBS}))*) "
    rf"(?P<object>{_NOUN})\.",
    re.IGNORECASE,
)
_AUTHORIZATION_QUERY = re.compile(
    r"(?:can|does) [^?]+ (?:authori[sz]e|allow|permit) [^?]+\?", re.IGNORECASE
)
_ALIAS_NAME_QUERY = re.compile(
    rf"what do (?P<speaker>{_NOUN}?) (?:sometimes |also )?call both (?:items|options)\?",
    re.IGNORECASE,
)
_ITEM_FAMILY = r"(?:loan|loaner|borrowable) "
_SIZE = r"(?:extra[- ](?:small|large)|small|medium|large|xxs|xs|xl|xxl|2xl|3xl)"
_SIZE_VARIANT = rf"(?:(?:adult|child|junior|youth) )?{_SIZE}"
_FEATURE_VARIANT = r"(?:[a-z]+[- ](?:sleeved|handled|lined|coated|sized)|sleeveless|waterproof)"
_VARIANT_ADJECTIVE = rf"(?:{_SIZE_VARIANT}|{_FEATURE_VARIANT})"
_VARIANT = re.compile(
    rf"^does (?P<location>{_NOUN}?) (?:have|lend|offer|provide|stock) "
    rf"(?:an? )?(?:size )?(?P<variant>{_VARIANT_ADJECTIVE}) (?P<item>{_NOUN}?)"
    r"(?: (?:that (?:i|we) can borrow|to borrow|for (?:my|our) [\w-]+)){0,2}\?$",
    re.IGNORECASE,
)
_BORROW_VARIANT = re.compile(
    rf"^(?:can|may) (?:i|we) (?:borrow|get|collect|pick up) (?:an? )?(?:size )?"
    rf"(?P<variant>{_VARIANT_ADJECTIVE}) (?P<item>{_NOUN}?) (?:at|from|in) (?P<location>{_NOUN})\?$",
    re.IGNORECASE,
)
_STOCK = re.compile(
    rf"(?P<location>{_NOUN}?) (?:(?P<stock>has|offers|provides|stocks) (?P<family>{_ITEM_FAMILY})|"
    rf"(?P<lend>lends|loans) )(?P<item>{_NOUN}?)(?: and {_NOUN})?\.",
    re.IGNORECASE,
)
_PICKUP = re.compile(
    rf"where (?:(?:can|may|should) (?:i|we) (?:collect|get|pick up) (?:an? |the )?(?P<active>{_NOUN})|"
    rf"(?:can|may) (?:an? |the )?(?P<passive>{_NOUN}) be (?:collected|obtained|picked up)|"
    rf"is (?:an? |the )?(?P<state>{_NOUN}) available)\?",
    re.IGNORECASE,
)
_VARIANT_WORDS = re.compile(rf"\b(?:{_SIZE}|sizes?|sizing)\b", re.IGNORECASE)
_LOAN_GROUP = re.compile(r"\b(equipment|gear|supplies|tools|workwear)\b$")


@dataclass(frozen=True)
class ScopedPolicyReply:
    response: ChatResponse
    evidence: tuple[Chunk, ...]
    policy_subjects: tuple[str, ...] = ()
    policy_entities: tuple[str, ...] = ()


def _phrases(chunks: list[Chunk]):
    by_document = defaultdict(list)
    for chunk in chunks:
        if not chunk.locator.startswith("row "):
            by_document[chunk.document_id].append(chunk)
    for source in by_document.values():
        for passage in _source_passages(source):
            for section in _policy_sections(passage, include_heading=True):
                for heading, clauses in _paragraphs(replace(source[0], text=section)):
                    for clause in clauses:
                        if _EXAMPLE_BLOCK.match(clause):
                            break
                        anchor = next(
                            (chunk for chunk in source if find_exact_excerpt(chunk.text, clause)),
                            None,
                        )
                        if anchor is not None:
                            yield anchor, heading, clause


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
    """Confirm the loan item and mark a requested variant undocumented when sources are silent."""
    normalized = " ".join(question.split())
    request = _VARIANT.fullmatch(normalized) or _BORROW_VARIANT.fullmatch(normalized)
    if request is None:
        return None
    item_forms = choice_forms(request["item"].casefold())
    variant = request["variant"].casefold()
    size = re.fullmatch(_SIZE_VARIANT, variant) is not None
    match = None
    for chunk in chunks:
        if chunk.locator.startswith("row ") and _mentions_variant(chunk.text, variant, size):
            if any(_phrase_in(item, chunk.text) for item in item_forms):
                return None
    for chunk, heading, clause in _phrases(chunks):
        if not any(_phrase_in(item, clause) for item in item_forms):
            continue
        if _mentions_variant(clause, variant, size):
            return None
        stock = _STOCK.fullmatch(clause)
        if stock is not None and stock["location"].casefold() == request["location"].casefold():
            if stock["item"].casefold() in item_forms:
                match = chunk, heading, stock
    if match is None:
        return None
    chunk, heading, stock = match
    verb = stock["stock"] or stock["lend"]
    confirmed = f"{stock['location']} {verb} {stock['family'] or ''}{stock['item']}"
    if size:
        gap = f"do not list sizes for {request['item'].casefold()}, so I can’t confirm availability in {variant}."
    else:
        gap = f"do not say whether a {variant} option is available."
    text = f"{confirmed[0].upper()}{confirmed[1:]}. The supplied documents {gap}"
    subjects = [f"loan {stock['item']}", f"lend {stock['item']}", f"borrow {stock['item']}"]
    if group := _LOAN_GROUP.search(heading):
        subjects.append(f"loan {group[1]}")
    subjects.append("facility details")
    return ScopedPolicyReply(
        ChatResponse(status="answer", text=text, citations=[chunk.id]),
        (chunk,),
        policy_subjects=tuple(subjects),
        policy_entities=(
            request["item"],
            request["location"],
            variant,
            "size" if size else "style",
            "stock",
        ),
    )


def _mentions_variant(text: str, variant: str, size: bool) -> bool:
    if size:
        return _VARIANT_WORDS.search(text) is not None
    phrase = variant.replace("-", " ")
    options = {phrase}
    if phrase.endswith("ed"):
        options.update(choice_forms(phrase[:-1]))
    flattened = text.replace("-", " ")
    return any(_phrase_in(value, flattened) for value in options)


def try_named_pickup_location(question: str, chunks: list[Chunk]) -> ScopedPolicyReply | None:
    """Return a documented exclusive location for an explicitly named item."""
    request = _PICKUP.fullmatch(" ".join(question.split()))
    if request is None:
        return None
    name = next(group for group in request.groups() if group is not None).casefold()
    matches = {}
    for chunk, _, clause in _phrases(chunks):
        if (rule := _AVAILABLE.fullmatch(clause)) and rule["label"].casefold() == name:
            matches.setdefault(rule["place"].casefold(), (chunk, clause, rule))
    if len(matches) != 1:
        return None
    chunk, clause, rule = next(iter(matches.values()))
    place_kind = rule["place"].split()[-1].casefold()
    return ScopedPolicyReply(
        ChatResponse(status="answer", text=clause, citations=[chunk.id]),
        (chunk,),
        policy_subjects=(
            f"available at each {place_kind}",
            f"{name} availability",
            f"{place_kind} usage",
        ),
        policy_entities=(name, rule["place"], "pickup location", "collection location"),
    )


def try_documented_authorization(question: str, chunks: list[Chunk]) -> ScopedPolicyReply | None:
    """Answer a policy question about a named issuer's explicit restriction."""
    normalized = " ".join(question.casefold().split())
    if not _AUTHORIZATION_QUERY.fullmatch(normalized):
        return None
    for chunk, _, clause in _phrases(chunks):
        rule = _DENIAL.fullmatch(clause)
        if rule is None:
            continue
        issuer = re.escape(rule["issuer"].casefold())
        item = re.escape(rule["object"].casefold())
        match = re.fullmatch(
            rf"(?:can|does) {issuer} (?:authori[sz]e|allow|permit) (?:(?P<action>{_RULE_VERBS}) )?{item}\?",
            normalized,
        )
        if match is not None and (
            match["action"] is None or re.search(rf"\b{match['action']}\b", rule["actions"], re.I)
        ):
            return ScopedPolicyReply(
                ChatResponse(status="answer", text=f"No. {clause}", citations=[chunk.id]),
                (chunk,),
                policy_subjects=(f"authorize {rule['object']}", f"allow {rule['object']}"),
                policy_entities=(rule["issuer"], f"policy on {rule['object']}"),
            )
    return None


def try_shared_alias_name(question: str, chunks: list[Chunk]) -> ScopedPolicyReply | None:
    """Return a shared label when the named group uses one documented term."""
    request = _ALIAS_NAME_QUERY.fullmatch(" ".join(question.split()))
    if request is None:
        return None
    speaker = request["speaker"].casefold().removeprefix("the ")
    matches = [
        (contrast, evidence)
        for contrast, evidence in anchored_aliases(chunks)
        if contrast.speaker.casefold().removeprefix("the ") == speaker
    ]
    if len(matches) != 1:
        return None
    contrast, anchors = matches[0]
    evidence = tuple(dict.fromkeys(anchors))
    return ScopedPolicyReply(
        ChatResponse(
            status="answer", text=contrast.declaration, citations=[chunk.id for chunk in evidence]
        ),
        evidence,
        policy_subjects=contrast.scope_subjects,
        policy_entities=(contrast.alias, *(label for label, _ in contrast.options)),
    )
