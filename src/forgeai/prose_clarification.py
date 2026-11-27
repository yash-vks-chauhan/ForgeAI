"""Recognize a personal rule whose answer depends on a missing choice."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from forgeai.ambiguity import choice_forms
from forgeai.contracts import ChatResponse
from forgeai.documents import Chunk, Corpus
from forgeai.markdown_schedule import markdown_schedule_cases
from forgeai.policy_actions import ActionContrastKind, obligation_contrasts, role_action_rules
from forgeai.policy_aliases import anchored_aliases
from forgeai.policy_contrasts import (
    _NUMBER,
    _UNIT,
    _charge_rule,
    _duration_rules,
    _limit_rule,
    _normalize,
    _value,
)
from forgeai.policy_deadlines import deadline_contrasts

_WORD = r"[a-z]+(?:[-'][a-z]+)*"
_PHRASE = rf"{_WORD}(?: {_WORD}){{0,3}}"
_AT_ONCE = r"(?:at once|at (?:a|any one) time)"
_COUNT = re.compile(
    rf"how many (?P<object>{_PHRASE}) (?:"
    rf"(?:can|may) (?:i|we) (?P<action>[a-z]+) {_AT_ONCE} "
    rf"(?:with|on|under) (?:my|our) (?P<tier>{_WORD})"
    rf"(?:,? if (?:i'm|i am|we're|we are) an? "
    rf"(?P<hint>regular|ordinary|typical|average) (?P<context>{_PHRASE}))?"
    rf"|(?:am i|are we) (?:allowed|permitted) {_AT_ONCE})\?"
)
_REQUIRED_COUNT = re.compile(
    rf"how many (?P<object>{_PHRASE}) (?:are required|do (?:i|we) need) "
    rf"for (?:my |our |the )?(?P<subject>{_WORD})\?"
)
_DURATION = re.compile(
    rf"how long is (?:my|our) (?P<property>(?:{_WORD} ){{0,2}}(?:duration|period|window|term|loan))"
    rf"(?: for (?P<object>{_PHRASE}))?\?"
)
_OPEN_RATE = re.compile(
    rf"how much (?:am i|are we) charged per (?P<unit>{_UNIT}) for (?:my|our) "
    rf"(?P<subject>{_PHRASE})\?"
)
_RATE = re.compile(
    rf"how much does (?:an?|the) (?P<condition>{_WORD}) (?:item|product|service) "
    rf"(?:cost|incur) per (?P<unit>{_UNIT}) for (?:me|us),? if (?:i|we) have "
    rf"an? (?P<first>{_PHRASE}) or an? (?P<second>{_PHRASE}) "
    r"(?:that|which) (?:is|are) (?P=condition)\?"
)
_PERSONAL_PERMISSION = re.compile(
    r"(?:what|which) conditions apply (?:when|if) (?:i|we) (?P<target>[a-z][^?!:;,]+)\?"
)
_PERSONAL_FILING = re.compile(
    rf"when (?:should|must|do) (?:i|we) (?:file|send|submit) "
    rf"(?:(?:the|an?|my|our) )?(?P<target>{_PHRASE})\?"
)
_EXAMPLE_HEADING = re.compile(r"(?:examples?|samples?|illustrations?|hypotheticals?)\b")
_OBLIGATION = re.compile(
    r"^(?:do (?:i|we) (?:need|have) to|must (?:i|we)|am i required to|are we required to) "
    r"(?P<action>[a-z][^?!:;,]+)\?$"
)
_LIMIT_CLAUSE = re.compile(
    rf"(?:an? |the )?(?P<label>{_PHRASE}) (?P<policy>(?:allows?|permits?) up to .+)\.",
    re.IGNORECASE,
)
_REQUIRED_COUNT_CLAUSE = re.compile(
    rf"(?:an? |the )?(?P<label>{_PHRASE}) requires? (?P<count>{_NUMBER}) (?P<object>{_PHRASE})\.",
    re.IGNORECASE,
)
_DURATION_CLAUSE = re.compile(
    rf"(?:an? |the )?(?P<label>{_PHRASE}) "
    r"(?P<policy>(?:has|have|includes?|provides?|offers?|allows?|permits?) .+)\.",
    re.IGNORECASE,
)
_RATE_CLAUSE = re.compile(
    rf"(?:an? |the )?(?P<label>{_PHRASE}) (?P<policy>(?:incurs?|is charged) .+)\.",
    re.IGNORECASE,
)
_HEADING = re.compile(r"#{1,6}\s+(.+?)\s*#*")


@dataclass(frozen=True)
class ProseClarification:
    response: ChatResponse
    evidence: tuple[Chunk, ...]
    policy_subject: str | None = None
    policy_entities: tuple[str, ...] = ()
    scope_alternatives: tuple[str, ...] = ()


def _paragraphs(chunk: Chunk):
    heading = ""
    for block in re.split(r"\n[ \t]*\n+", chunk.text):
        lines = block.strip().splitlines()
        if lines and (title := _HEADING.fullmatch(lines[0])):
            heading = _normalize(title[1])
            lines = lines[1:]
        if lines:
            yield heading, re.split(r"(?<=[.!?])\s+", " ".join(" ".join(lines).split()))


def _same_label_family(names: Iterable[str]) -> bool:
    labels = [_normalize(name).split() for name in names]
    return all(len(words) >= 2 for words in labels) and len({words[-1] for words in labels}) == 1


def _count_choices(query: re.Match[str], heading: str, clauses: list[str]):
    if action := query["action"]:
        stem = action.removesuffix("e")
        if not {action, action + "s", stem + "ed", stem + "ing"}.intersection(
            re.findall(r"[a-z]+", heading)
        ):
            return ()
    tier = query["tier"]
    context = set(query["context"].split()) if query["context"] else set()
    matches = []
    for clause in clauses:
        option = _LIMIT_CLAUSE.fullmatch(clause)
        if option is None:
            continue
        words = _normalize(option["label"]).split()
        if tier and words[-1] != tier:
            continue
        rule = _limit_rule(_normalize(option["policy"]))
        if rule is None or rule[0][0] != query["object"]:
            continue
        if context.intersection(words[:-1]):
            return ()
        matches.append((option["label"], rule))
    return tuple(matches)


def _required_count_choices(query: re.Match[str], clauses: list[str]):
    requested_objects = choice_forms(query["object"])
    requested_subjects = choice_forms(query["subject"])
    matches = []
    for clause in clauses:
        option = _REQUIRED_COUNT_CLAUSE.fullmatch(clause)
        if option is None or _normalize(option["object"]) not in requested_objects:
            continue
        if _normalize(option["label"]).split()[-1] in requested_subjects:
            amount = _value(_normalize(option["count"]))
            if amount == int(amount):
                matches.append((option["label"], ((query["object"],), amount)))
    return tuple(matches)


def _duration_choices(query: re.Match[str], clauses: list[str]):
    matches = []
    for clause in clauses:
        option = _DURATION_CLAUSE.fullmatch(clause)
        if option is None:
            continue
        if wanted := query["object"]:
            limit = _limit_rule(_normalize(option["policy"]))
            if limit is None or limit[0][0] != wanted:
                continue
        rules = _duration_rules(clause, option["label"])
        exact = [
            (signature, amount)
            for signature, amount in rules.items()
            if signature[0] == query["property"]
        ]
        if len(exact) == 1:
            matches.append((option["label"], exact[0]))
    return tuple(matches)


def _is_unspecified_rate_subject(subject: str, label: str) -> bool:
    condition, _, head = subject.rpartition(" ")
    if head == "item":
        return bool(condition) and label.startswith(condition + " ")
    return label.endswith(" " + subject)


def _rate_choices(query: re.Match[str], clauses: list[str]):
    expected = set()
    subject = query.groupdict().get("subject")
    if subject is None:
        expected = {f"{query['condition']} {query[part]}" for part in ("first", "second")}
        if len(expected) != 2:
            return ()
    unit = query["unit"].removesuffix("s")
    matches = []
    for clause in clauses:
        option = _RATE_CLAUSE.fullmatch(clause)
        if option is None:
            continue
        label = _normalize(option["label"])
        rule = _charge_rule(_normalize(option["policy"]), label.split()[-1])
        if rule is None or rule[0][0] not in {unit, f"calendar {unit}"}:
            continue
        if subject is not None:
            if label == subject:
                return None
            if not _is_unspecified_rate_subject(subject, label):
                continue
        elif label not in expected:
            continue
        matches.append((option["label"], rule))
    return tuple(matches) if subject is not None or len(matches) == 2 else ()


def _obligation_key(action: str) -> tuple[str, ...]:
    return tuple(
        word
        for word in _normalize(action).replace("-", " ").split()
        if word not in {"a", "an", "the"}
    )


def _personal_obligation(action: str, chunks: list[Chunk]) -> ProseClarification | None:
    requested = _obligation_key(action)
    candidates = {}
    for chunk in chunks:
        for heading, clauses in _paragraphs(chunk):
            for documented_action, required, exempt in obligation_contrasts(clauses):
                if _obligation_key(documented_action) != requested:
                    continue
                key = (chunk.document_id, heading, _normalize(required), _normalize(exempt))
                candidates.setdefault(key, (required, exempt, chunk))
    if len(candidates) != 1:
        return None
    required, exempt, chunk = next(iter(candidates.values()))
    return ProseClarification(
        ChatResponse(
            status="clarify",
            text=f"Which applies to your situation, {required} or {exempt}?",
            citations=[chunk.id],
        ),
        (chunk,),
    )


def _personal_role_action(
    target: str, kind: ActionContrastKind, chunks: list[Chunk]
) -> ProseClarification | None:
    requested = _obligation_key(target)
    alternatives = (
        {"conditional", "independent"} if kind == "permission" else {"interval", "together"}
    )
    candidates = {}
    observed = set()
    for chunk in chunks:
        for heading, clauses in _paragraphs(chunk):
            if _EXAMPLE_HEADING.match(heading):
                continue
            matched = [
                rule
                for rule in role_action_rules(clauses, kind)
                if _obligation_key(rule.target) == requested
            ]
            rules = frozenset(
                (_normalize(rule.label), _normalize(rule.predicate)) for rule in matched
            )
            observed.update((chunk.document_id, *rule) for rule in rules)
            labels = tuple(rule.label for rule in matched)
            if (
                len(matched) != 2
                or {rule.condition for rule in matched} != alternatives
                or not _same_label_family(labels)
                or len({_normalize(label) for label in labels}) != 2
            ):
                continue
            candidates.setdefault((chunk.document_id, rules), (labels, chunk))
    if len(candidates) != 1:
        return None
    (document, rules), (labels, chunk) = next(iter(candidates.items()))
    if observed.difference((document, *rule) for rule in rules):
        return None
    first, second = labels
    return ProseClarification(
        ChatResponse(
            status="clarify",
            text=f"Which applies to your situation, {first} or {second}?",
            citations=[chunk.id],
        ),
        (chunk,),
    )


def try_prose_clarification(
    question: str, chunks: list[Chunk], *, corpus: Corpus | None = None
) -> ProseClarification | None:
    """Use one parallel set of complete source clauses or defer to normal answering."""
    normalized = _normalize(question).replace("’", "'")
    if corpus is not None and normalized.startswith(
        ("what time does my slot ", "what are the opening and closing times for my slot ")
    ):
        schedule = next(
            (case for case in markdown_schedule_cases(corpus) if case.matches(question)), None
        )
        if schedule is not None:
            evidence = tuple(dict.fromkeys(option.chunk for option in schedule.options))
            return ProseClarification(
                ChatResponse(
                    status="clarify",
                    text=schedule.clarification,
                    citations=[chunk.id for chunk in evidence],
                ),
                evidence,
                policy_subject="loan windows",
                policy_entities=(schedule.venue, *(option.label for option in schedule.options)),
                scope_alternatives=("opening time", "closing time", "slot timing"),
            )
    if normalized.startswith(("how long after ", "how long before ")):
        deadlines = {}
        for chunk in chunks:
            for contrast in deadline_contrasts(chunk.text):
                if _normalize(contrast.question) == normalized:
                    deadlines[(chunk.document_id, contrast)] = chunk
        if len(deadlines) == 1:
            (_, contrast), chunk = next(iter(deadlines.items()))
            return ProseClarification(
                ChatResponse(status="clarify", text=contrast.clarification, citations=[chunk.id]),
                (chunk,),
                policy_subject="due time",
                policy_entities=tuple(option.label for option in contrast.options),
                scope_alternatives=("return deadline", "return time"),
            )
    if normalized.startswith(("where ", "which desk ", "which location ")):
        aliases = {}
        for contrast, anchors in anchored_aliases(corpus.chunks if corpus is not None else chunks):
            if contrast.matches(normalized):
                aliases[(anchors[0].document_id, contrast)] = tuple(dict.fromkeys(anchors))
        if len(aliases) == 1:
            (_, contrast), evidence = next(iter(aliases.items()))
            return ProseClarification(
                ChatResponse(
                    status="clarify",
                    text=contrast.clarification,
                    citations=[chunk.id for chunk in evidence],
                ),
                evidence,
                policy_subject=(
                    f"available at each {contrast.place_kind}" if contrast.place_kind else None
                ),
                policy_entities=(contrast.alias, *(label for label, _ in contrast.options)),
                scope_alternatives=(f"{contrast.place_kind} usage",) if contrast.place_kind else (),
            )
    count = _COUNT.fullmatch(normalized)
    required_count = _REQUIRED_COUNT.fullmatch(normalized)
    duration = _DURATION.fullmatch(normalized)
    rate = _RATE.fullmatch(normalized) or _OPEN_RATE.fullmatch(normalized)
    obligation = _OBLIGATION.fullmatch(normalized)
    permission = _PERSONAL_PERMISSION.fullmatch(normalized)
    filing = _PERSONAL_FILING.fullmatch(normalized)
    if not any((count, required_count, duration, rate, obligation, permission, filing)):
        return None
    prose = [chunk for chunk in chunks if not chunk.locator.startswith("row ")]
    if permission is not None:
        return _personal_role_action(permission["target"], "permission", prose)
    if filing is not None:
        return _personal_role_action(filing["target"], "filing", prose)
    if obligation is not None:
        return _personal_obligation(obligation["action"], prose)
    if count and (hint := count["hint"]):
        if any(re.search(rf"\b{hint}\b", chunk.text, re.IGNORECASE) for chunk in prose):
            return None

    needs_family = (
        required_count is not None
        or duration is not None
        or (count is not None and count["tier"] is None)
    )
    open_rate = rate is not None and rate.groupdict().get("subject") is not None
    observed = set()
    candidates = {}
    for chunk in prose:
        for heading, clauses in _paragraphs(chunk):
            if count is not None:
                choices = _count_choices(count, heading, clauses)
            elif required_count is not None:
                if _EXAMPLE_HEADING.match(heading):
                    continue
                choices = _required_count_choices(required_count, clauses)
            elif duration is not None:
                choices = _duration_choices(duration, clauses)
            else:
                assert rate is not None
                choices = _rate_choices(rate, clauses)
                if choices is None:
                    return None
            rules = frozenset((_normalize(label), rule) for label, rule in choices)
            if needs_family or open_rate:
                observed.update((chunk.document_id, label, rule) for label, rule in rules)
            labels = {label for label, _ in rules}
            signatures = {rule[0] for _, rule in rules}
            amounts = {rule[1] for _, rule in rules}
            if (
                not 2 <= len(choices) <= 8
                or len(labels) != len(choices)
                or len(signatures) != 1
                or len(amounts) < 2
                or (needs_family and not _same_label_family(labels))
            ):
                continue
            key = (chunk.document_id, heading if count else "", rules)
            candidates.setdefault(key, (tuple(label for label, _ in choices), chunk))
    if len(candidates) != 1:
        return None
    (document, _, rules), (names, chunk) = next(iter(candidates.items()))
    if observed.difference((document, label, rule) for label, rule in rules):
        return None
    choices = " or ".join(names) if len(names) == 2 else ", ".join(names[:-1]) + ", or " + names[-1]
    return ProseClarification(
        ChatResponse(status="clarify", text=f"Do you mean {choices}?", citations=[chunk.id]),
        (chunk,),
        policy_subject=required_count["object"] if required_count is not None else None,
    )
