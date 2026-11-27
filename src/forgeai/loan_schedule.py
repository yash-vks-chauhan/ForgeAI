"""Answer loan questions from a dated schedule, an explicit revision, and return rules."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, replace
from pathlib import PurePosixPath
from typing import Literal

from forgeai.ambiguity import question_tokens
from forgeai.contracts import ChatResponse
from forgeai.documents import Chunk, Corpus, find_exact_excerpt
from forgeai.eval_grounding import _source_passages
from forgeai.markdown_schedule import (
    _CLOSE_HEADERS,
    _OPEN_HEADERS,
    _SLOT_HEADERS,
    _SLOT_ID,
    _TIME,
    _VENUE_HEADERS,
    _schedule_tables,
    _visible_lines,
)
from forgeai.policy_aliases import _AVAILABLE
from forgeai.policy_deadlines import _clauses, _policy_sections

_WEEKDAYS = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()
_DAY = "(?:" + "|".join(_WEEKDAYS) + ")"
_UNIT = r"[a-z]+(?:-[a-z]+)?"
_PLACE = r"[\w’'&-]+(?: [\w’'&-]+){0,5}"
_TABLE_HEADERS = (
    _SLOT_HEADERS,
    _VENUE_HEADERS,
    {"day", "day and date", "date"},
    _OPEN_HEADERS,
    _CLOSE_HEADERS,
    set(),  # Planned quantity is named by the item in this column.
    {"default checkout desk", "default checkout counter", "default checkout location"},
)
_DAY_VALUE = re.compile(rf"(?P<day>{_DAY})(?: \d{{1,2}} [A-Za-z]+ \d{{4}})?", re.I)
_SCHEDULE_WORD = r"[^\W_]+(?:[-’'][^\W_]+)*"
_SCHEDULE_TARGET = rf"{_SCHEDULE_WORD}(?:\s+{_SCHEDULE_WORD}){{0,5}}"
_PRIMARY_HEADING = re.compile(r"\A\s*#[ \t]+(?P<name>[^\n]+)")
_GENERIC_TARGETS = {"planning", "published", "base"}
_AUTHORITY = re.compile(
    r"^[ \t]*(?P<clause>(?:this|the)\s+(?:signed\s+)?(?:release\s+)?"
    r"(?:amendment|bulletin|notice|update)\s+(?:overrides|supersedes|takes\s+precedence\s+over)\s+"
    rf"(?:the\s+)?(?P<target>{_SCHEDULE_TARGET})\s+schedule"
    r"(?:\s+(?:for\s+(?:the\s+)?changes\s+below|"
    r"where\s+(?:(?:an?\s+)?(?:line|entry)\s+below\s+(?:lists|specifies)\s+(?:a\s+)?change|"
    r"(?:the\s+)?listed\s+changes\s+apply)))?\.)",
    re.I | re.M,
)
_ILLUSTRATIVE = re.compile(r"^\s*(?:for (?:training|practice|example)\b|hypothetical\b)", re.I)
_CARRY_FORWARD = re.compile(
    r"\b(?:all )?other (?:scheduled details|schedule values) "
    r"(?:carry forward|remain unchanged|still apply)\.",
    re.I,
)
_REVISION_ENTRY = re.compile(r"^\s*(?P<slot>[\w./-]+):\s*(?P<rules>.+)$", re.M)
_RELEASE = re.compile(rf"release (?:exactly )?(?P<count>\d+) (?P<unit>{_UNIT})\.", re.I)
_CHECKOUT = re.compile(rf"use (?P<desk>{_PLACE}) for checkout\.", re.I)
_UNCHANGED_COUNT = re.compile(rf"(?:the )?planned (?P<unit>{_UNIT}) count still applies\.", re.I)
_WITHHELD = re.compile(
    rf"(?:one of the \d+|the other) planned {_UNIT} (?:is|are) held for [^.]+\.", re.I
)
_RETURN = re.compile(
    rf"(?:an?|the) (?P<unit>{_UNIT}) checked out from (?P<desk>{_PLACE}) is due "
    r"(?P<minutes>\d{1,4}) minutes? after (?:its|the) slot closes\.",
    re.I,
)
_RETURN_LOCATION = re.compile(
    rf"(?:return (?:each|the) (?P<unit>{_UNIT})|take (?:each|the) (?P<returned>{_UNIT}) back) "
    r"to (?:its|the) actual checkout (?:desk|counter|location)\.",
    re.I,
)
_AGGREGATE = re.compile(
    rf"(?:how many (?P<unit>{_UNIT}) (?:are|will be) |"
    rf"what(?:'s| is) the (?:total )?number of (?P<total_unit>{_UNIT}) )"
    r"(?:approved for release|released)"
    rf"(?: across (?:all )?(?P<slot_day>{_DAY}) slots| (?:on|for) (?P<count_day>{_DAY}))?"
    r",? and (?:what(?:'s| is) the )?latest "
    rf"(?:(?P<item>{_UNIT}) )?return time(?: that day| (?:on |for )?(?P<return_day>{_DAY}))?\?",
    re.I,
)
_COLLECT = r"(?:collect|get|pick up)"
_DESK = r"(?:desk|counter|location)"
_ITEM_AND_RETURN = re.compile(
    rf"can (?:i|we) {_COLLECT} (?:an? |the )?(?P<item>{_PLACE}) "
    rf"(?:at the same {_DESK} as|where (?:i|we) {_COLLECT}) (?:my|our|the) (?P<unit>{_UNIT})\? "
    r"(?:where should (?:i|we) (?:return|bring) (?:my|our|the) (?P=unit)(?: back)?,? and when|"
    rf"(?:at which {_DESK} and by what time|by what time and at which {_DESK}) "
    r"should (?:i|we) return (?:my|our|the) (?P=unit))\?",
    re.I,
)
_DUE_QUERY = re.compile(
    rf"(?:(?:when|(?:at )?what time) is (?:my|our|the) (?P<unit>{_UNIT}) due(?: back)?|"
    rf"when (?:should|do|must) (?:i|we) return (?:my|our|the) (?P<return_unit>{_UNIT}))\?",
    re.I,
)
_CALENDAR_CONTEXT = re.compile(
    rf"(?P<context>(?:for|on) {_DAY}(?: at (?P<day_location>{_PLACE}))?|"
    rf"(?:for|at) (?P<location_day>{_PLACE}) on {_DAY}), ",
    re.I,
)
_LOAN_CONTEXT = re.compile(
    r"(?:(?:i|we)(?:'m|'re| am| are) (?:helping with|coming to|using|attending|booked for)|"
    r"(?:my|our) (?:booking|loan|slot) is for) (?:the )?(?P<context>[^?!.]+)\. ",
    re.I,
)
_DUE_SCOPE = ("due time", "return time", "return deadline")
_RELEASE_SCOPE = (
    "are released",
    "approved for release",
    "approved release",
    "release counts",
    "released quantities",
    "release quantities",
)
_RETURN_PLACE_SCOPE = (
    "checkout desk",
    "checkout counter",
    "checkout location",
    "return desk",
    "return location",
)
_ITEM_SCOPE = (
    "are available",
    "item availability",
    "item locations",
    "pickup locations",
    "collection locations",
)


@dataclass(frozen=True)
class LoanScheduleResult:
    response: ChatResponse
    evidence: tuple[Chunk, ...]
    policy_subjects: tuple[tuple[str, ...], ...]
    policy_entities: tuple[str, ...]


@dataclass(frozen=True)
class _LoanSlot:
    label: str
    venue: str
    day_ref: str
    weekday: str
    opening: int
    closing: int
    count: int
    desk: str
    row: Chunk
    revision: tuple[Chunk, ...] = ()


@dataclass(frozen=True)
class _Schedule:
    slots: tuple[_LoanSlot, ...]
    unit: str
    local_basis: Chunk | None
    names: frozenset[str]


def _key(value: str) -> str:
    return " ".join(question_tokens(value))


def _minutes(time: str) -> int:
    hour, minute = map(int, time.split(":"))
    return hour * 60 + minute


def _format_time(minutes: int, local: bool) -> str:
    days, minutes = divmod(minutes, 24 * 60)
    hour, minute = divmod(minutes, 60)
    clock = f"{hour:02}:{minute:02}" + (" local time" if local else "")
    return f"{clock} the next day" if days else clock


def _anchor(chunks: list[Chunk], quote: str) -> Chunk | None:
    return next((chunk for chunk in chunks if find_exact_excerpt(chunk.text, quote)), None)


def _operative_passage(passage: str) -> str:
    return "\n\n".join(_policy_sections("\n".join(_visible_lines(passage))))


def _schedules(chunks: list[Chunk], path: str) -> list[_Schedule]:
    result = []
    for source in _source_passages(chunks):
        passage = _operative_passage(source)
        names = {_key(PurePosixPath(path).stem)}
        if heading := _PRIMARY_HEADING.match(source):
            title = _key(heading["name"])
            names.add(title.removesuffix(" schedule"))
        for headers, rows in _schedule_tables(passage):
            columns = [
                [i for i, header in enumerate(headers) if header in aliases]
                if aliases
                else [
                    i
                    for i, header in enumerate(headers)
                    if re.fullmatch(rf"planned {_UNIT}", header)
                ]
                for aliases in _TABLE_HEADERS
            ]
            if any(len(matches) != 1 for matches in columns):
                continue
            indices = [matches[0] for matches in columns]
            slots = []
            for quote, row in rows.items():
                label, venue, day_ref, opens, closes, count, desk = (row[i] for i in indices)
                day = _DAY_VALUE.fullmatch(day_ref)
                chunk = _anchor(chunks, quote)
                if not (
                    chunk
                    and day
                    and _SLOT_ID.fullmatch(label)
                    and re.fullmatch(_PLACE, venue)
                    and re.fullmatch(_PLACE, desk)
                    and _TIME.fullmatch(opens)
                    and _TIME.fullmatch(closes)
                    and re.fullmatch(r"\d{1,6}", count)
                    and _minutes(opens) < _minutes(closes)
                ):
                    break
                slots.append(
                    _LoanSlot(
                        label,
                        venue,
                        day_ref,
                        day["day"].title(),
                        _minutes(opens),
                        _minutes(closes),
                        int(count),
                        desk,
                        chunk,
                    )
                )
            else:
                if len({_key(slot.label) for slot in slots}) == len(slots):
                    unit = headers[indices[5]].removeprefix("planned ")
                    local = re.search(
                        r"\b(?:times are local|local (?:event )?time)\b", passage, re.I
                    )
                    result.append(
                        _Schedule(
                            tuple(slots),
                            unit,
                            _anchor(chunks, local[0]) if local else None,
                            frozenset(names),
                        )
                    )
    return result


def _revise(
    source_passages: list[tuple[list[Chunk], str]], schedule: _Schedule
) -> _Schedule | None:
    authorities = []
    for chunks, source in source_passages:
        passage = _operative_passage(source)
        for declaration in _AUTHORITY.finditer(passage):
            opening = re.split(r"\n[ \t]*\n+", passage[: declaration.start()].rstrip())[-1]
            if not _ILLUSTRATIVE.match(opening) and _key(declaration["target"]) in (
                _GENERIC_TARGETS | schedule.names
            ):
                authorities.append((chunks, passage, declaration))
    if len(authorities) != 1:
        return (
            None  # Require a documented single authority for approved quantities and desk changes.
        )
    chunks, passage, declaration = authorities[0]
    end_of_declaration = declaration.end()
    carry_forward = _CARRY_FORWARD.search(" ".join(passage[end_of_declaration:].split()))
    if carry_forward is None:
        return None
    authority = _anchor(chunks, declaration["clause"])
    carry = _anchor(chunks, carry_forward[0])
    if authority is None or carry is None:
        return None

    slots = {_key(slot.label): slot for slot in schedule.slots}
    edits = {}
    seen = set()
    for entry in _REVISION_ENTRY.finditer(passage, end_of_declaration):
        key = _key(entry["slot"])
        if key == "signed":
            continue
        if key not in slots or key in seen:
            return None
        seen.add(key)
        slot = slots[key]
        count = desk = None
        # The text loader can wrap a single sentence over multiple lines.
        tail = passage[entry.start("rules") :]
        edition = re.split(r"\n\s*\n|\n\s*[\w./-]+:", tail, maxsplit=1)[0]
        edition = " ".join(edition.split())
        edited = _anchor(chunks, f"{entry['slot']}: {edition}")
        if edited is None:
            return None
        clauses = re.split(r"(?<=\.)\s+", edition)
        count_unchanged = False
        for sentence in clauses:
            if release := _RELEASE.fullmatch(sentence):
                if count is not None or not _matches_unit(
                    schedule.unit, release["unit"].casefold()
                ):
                    return None
                count = int(release["count"])
            elif checkout := _CHECKOUT.fullmatch(sentence):
                if desk is not None:
                    return None
                desk = checkout["desk"]
            elif unchanged := _UNCHANGED_COUNT.fullmatch(sentence):
                if not _matches_unit(schedule.unit, unchanged["unit"].casefold()):
                    return None
                count_unchanged = True
            elif not _WITHHELD.fullmatch(sentence):
                return None  # An unhandled slot change can influence the result.
        if count_unchanged and count is not None and count != slot.count:
            return None
        if count is not None or desk is not None:
            edits[key] = replace(
                slot,
                count=slot.count if count is None else count,
                desk=desk or slot.desk,
                revision=(authority, carry, edited),
            )
    if not edits:
        return None
    return replace(
        schedule,
        slots=tuple(
            edits.get(_key(slot.label), replace(slot, revision=(authority, carry)))
            for slot in schedule.slots
        ),
    )


def _read_policies(
    sources: list[tuple[list[Chunk], str]], schedule_unit: str, requested_unit: str | None
):
    durations: dict[str, dict[int, Chunk]] = defaultdict(dict)
    items: dict[str, dict[str, tuple[str, Chunk]]] = defaultdict(dict)
    destinations = {}
    observed_units = set()
    for chunks, passage in sources:
        for section in _policy_sections(passage):
            for quote in _clauses(section):
                normalized = " ".join(quote.split())
                chunk = _anchor(chunks, normalized)
                if chunk is None:
                    continue
                if deadline := _RETURN.fullmatch(normalized):
                    unit = deadline["unit"].casefold()
                    if (requested_unit is None or unit == requested_unit) and _matches_unit(
                        schedule_unit, unit
                    ):
                        minutes = int(deadline["minutes"])
                        if minutes < 24 * 60:
                            observed_units.add(unit)
                            durations[_key(deadline["desk"])][minutes] = chunk
                if availability := _AVAILABLE.fullmatch(normalized):
                    place = availability["place"]
                    items[_key(availability["label"])][_key(place)] = (place, chunk)
                if return_place := _RETURN_LOCATION.fullmatch(normalized):
                    name = return_place["unit"] or return_place["returned"]
                    destinations[name.casefold()] = chunk
    if len(observed_units) != 1:
        return None
    (unit,) = observed_units
    return unit, durations, items, destinations.get(unit)


def _matches_unit(plural: str, singular: str) -> bool:
    return plural in {singular, singular + "s", singular + "es"} or (
        singular.endswith("y") and plural == singular[:-1] + "ies"
    )


def _day_slots(slots: tuple[_LoanSlot, ...], day: str) -> list[_LoanSlot]:
    possibilities = [slot for slot in slots if _key(day) == _key(slot.weekday)]
    return possibilities if len({_key(slot.day_ref) for slot in possibilities}) == 1 else []


def _weekdays(text: str) -> set[str]:
    words = set(question_tokens(text))
    return {day for day in _WEEKDAYS if day.casefold() in words}


def _named_slots(slots: tuple[_LoanSlot, ...], context: str) -> list[_LoanSlot]:
    query = f" {_key(context)} "
    explicit = [slot for slot in slots if f" {_key(slot.label)} " in query]
    venue_keys = {_key(slot.venue) for slot in slots if f" {_key(slot.venue)} " in query}
    days = _weekdays(context)
    if len(explicit) > 1 or len(days) > 1 or len(venue_keys) > 1:
        return []
    if not explicit and not venue_keys:
        return []
    selected = explicit or [slot for slot in slots if _key(slot.venue) in venue_keys]
    if venue_keys:
        selected = [slot for slot in selected if _key(slot.venue) in venue_keys]
    if days:
        (day,) = days
        selected = _day_slots(tuple(selected), day)
    if len(selected) > 1:
        segments = {part for part in ("morning", "afternoon", "evening") if f" {part} " in query}
        if segments:
            selected = [slot for slot in selected if _day_part(slot.opening) in segments]
    return selected


def _day_part(minutes: int) -> str:
    if minutes < 12 * 60:
        return "morning"
    return "afternoon" if minutes < 17 * 60 else "evening"


def _result(
    status: Literal["answer", "clarify"],
    text: str,
    evidence: list[Chunk],
    entities: tuple[str, ...],
    *subjects: tuple[str, ...],
) -> LoanScheduleResult:
    cited = tuple(dict.fromkeys(evidence))
    return LoanScheduleResult(
        ChatResponse(status=status, text=text, citations=[c.id for c in cited]),
        cited,
        (_DUE_SCOPE, *subjects),
        tuple(dict.fromkeys(entities)),
    )


def try_loan_schedule(question: str, corpus: Corpus) -> LoanScheduleResult | None:
    """Resolve a concrete slot question only when every necessary policy is evidenced."""
    query = " ".join(question.replace("’", "'").split())
    calendar = _CALENDAR_CONTEXT.match(query)
    context_match = calendar or _LOAN_CONTEXT.match(query)
    context = context_match["context"] if context_match else ""
    if context_match:
        query = query[context_match.end() :]
    aggregate = _AGGREGATE.fullmatch(query)
    item_query = _ITEM_AND_RETURN.fullmatch(query)
    due_query = _DUE_QUERY.fullmatch(query)
    if not aggregate and (not context or not (item_query or due_query)):
        return None
    if aggregate:
        if calendar and (calendar["day_location"] or calendar["location_day"]):
            return None
        days = _weekdays(context)
        days.update(
            aggregate[key].title()
            for key in ("slot_day", "count_day", "return_day")
            if aggregate[key]
        )
        if len(days) != 1:
            return None
        (aggregate_day,) = days

    chunks_by_doc: dict[str, list[Chunk]] = defaultdict(list)
    for chunk in corpus.chunks:
        chunks_by_doc[chunk.document_id].append(chunk)
    schedules = [
        schedule
        for document in corpus.documents
        if document.kind == "md"
        for schedule in _schedules(chunks_by_doc[document.id], document.path)
    ]
    if len(schedules) != 1:
        return None
    schedule = schedules[0]
    if aggregate:
        context_words = f" {_key(context)} "
        if any(
            f" {_key(label)} " in context_words
            for slot in schedule.slots
            for label in (slot.venue, slot.label)
        ):
            return None
        count_unit = aggregate["unit"] or aggregate["total_unit"]
        if _key(count_unit) != _key(schedule.unit):
            return None
        requested_unit = aggregate["item"]
    elif item_query:
        requested_unit = item_query["unit"]
    else:
        assert due_query is not None
        requested_unit = due_query["unit"] or due_query["return_unit"]
    if requested_unit and not _matches_unit(schedule.unit, requested_unit.casefold()):
        return None
    sources = [
        (chunks_by_doc[doc.id], section)
        for doc in corpus.documents
        if doc.kind != "csv"
        for section in _source_passages(chunks_by_doc[doc.id])
    ]
    revised = _revise(sources, schedule)
    if revised is None:
        return None
    slots = (
        _day_slots(revised.slots, aggregate_day)
        if aggregate
        else _named_slots(revised.slots, context)
    )
    if not slots:
        return None
    policies = _read_policies(
        sources, schedule.unit, requested_unit.casefold() if requested_unit else None
    )
    if policies is None:
        return None
    unit, durations, items, return_place = policies
    evidence = []
    returns = []
    for slot in slots:
        options = durations[_key(slot.desk)]
        if len(options) != 1:
            return None
        ((minutes, chunk),) = options.items()
        evidence.extend((slot.row, *slot.revision, chunk))
        returns.append((slot.closing + minutes, slot))
    local = revised.local_basis is not None
    if revised.local_basis is not None:
        evidence.append(revised.local_basis)
    labels = tuple(value for slot in slots for value in (slot.label, slot.venue))

    if aggregate:
        latest = max(time for time, _ in returns)
        leaders = [slot for time, slot in returns if time == latest]
        counts = ", ".join(f"{slot.count} in {slot.label}" for slot in slots)
        desks = " and ".join(f"{slot.desk} for {slot.label}" for slot in leaders)
        text = (
            f"{sum(slot.count for slot in slots)} {schedule.unit} are approved for release on "
            f"{slots[0].weekday} ({counts}). The latest return is at "
            f"{_format_time(latest, local)} at {desks}."
        )
        return _result(
            "answer",
            text,
            evidence,
            (f"{unit} count", f"{unit} return", *labels, *(slot.desk for slot in leaders)),
            (*_RELEASE_SCOPE, f"planned {unit} count"),
            _RETURN_PLACE_SCOPE,
        )

    if len(slots) > 1:
        phrases = [f"{slot.weekday} {_day_part(slot.opening)} ({slot.label})" for slot in slots]
        if len({(time, _key(slot.desk) if item_query else "") for time, slot in returns}) > 1:
            return _result(
                "clarify",
                f"Which {slots[0].venue} slot are you using, {' or '.join(phrases)}?",
                [slot.row for slot in slots],
                labels,
            )
    (time, slot) = returns[0]
    due = _format_time(time, local)
    if due_query:
        return _result("answer", f"Your {unit} is due back by {due}.", evidence, labels)
    if item_query is None or return_place is None:
        return None
    locations = items[_key(item_query["item"])]
    if len(locations) != 1:
        return None
    ((place, item_chunk),) = locations.values()
    item = item_query["item"].lower()
    agree = "Yes." if _key(place) == _key(slot.desk) else "No."
    text = (
        f"{agree} The {item} is available only at {place}. Your {unit} is checked out at "
        f"{slot.desk}. Return it to {slot.desk} by {due}."
    )
    return _result(
        "answer",
        text,
        [*evidence, return_place, item_chunk],
        (item, place, slot.desk, *labels),
        (*_ITEM_SCOPE, f"{item} available"),
        _RETURN_PLACE_SCOPE,
    )
