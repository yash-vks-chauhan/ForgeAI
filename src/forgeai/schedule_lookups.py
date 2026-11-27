"""Derive atomic questions and answers from literal Markdown schedule fields."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import zip_longest

from forgeai.ambiguity import question_tokens
from forgeai.catalogue_evals import _singular
from forgeai.documents import Chunk, Corpus, Document
from forgeai.eval_grounding import _source_passages
from forgeai.markdown_schedule import (
    _CLOSE_HEADERS,
    _OPEN_HEADERS,
    _SLOT_HEADERS,
    _SLOT_ID,
    _TIME,
    _VENUE_HEADERS,
    _schedule_tables_with_header,
    _visible_lines,
)
from forgeai.policy_deadlines import _EXAMPLE, _policy_sections

_DAY_HEADERS = {"day", "date", "day and date", "day/date"}
_DEFAULT_DESK_HEADERS = {
    "default checkout desk",
    "default checkout counter",
    "default checkout location",
}
_PLANNED_COUNT = re.compile(r"planned (?P<unit>[a-z]+(?:-[a-z]+)?)")
_NON_COUNT = {"date", "day", "desk", "location", "status", "time", "venue"}
_WEEKDAY = r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
_DATE = r"(?:\d{4}-\d\d-\d\d|\d{1,2} [a-z]+ \d{4}|[a-z]+ \d{1,2},? \d{4})"
_DAY_VALUE = re.compile(rf"(?:{_WEEKDAY}(?:,? {_DATE})?|{_DATE})", re.I)
_COUNT = re.compile(r"(?:\d{1,3}(?:,\d{3}){1,2}|\d{1,9})")
_TEXT_CELL = re.compile(r"[\w .,&'’()/\-]{1,90}")
_UNLISTED = {
    "tbd",
    "tbc",
    "n/a",
    "not listed",
    "not available",
    "to be confirmed",
    "to be determined",
    "none",
}
_HEADING = re.compile(r"^(#{1,6})[ \t]+([^\n]+)", re.M)
_ORIGINAL_PLAN = re.compile(
    r"\b(?:original (?:plan|schedule)|planning schedule|baseline schedule)\b", re.I
)
_REVISED_PLAN = re.compile(
    r"\b(?:updated|amended|revised|effective|current) (?:plan|schedule)\b", re.I
)
_NEGATED_HEADING = re.compile(r"\b(?:not|ignore|discarded|obsolete)\b", re.I)


def is_schedule_lookup_question(question: str) -> bool:
    """Quickly distinguish explicit source lookups from questions about effective policy."""
    return " ".join(question_tokens(question)).startswith(
        ("in the original planning schedule what is the ", "in the supplied schedule what is the ")
    )


@dataclass(frozen=True)
class ScheduleLookupAnchor:
    chunk: Chunk
    quote: str


@dataclass(frozen=True)
class ScheduleLookupCase:
    document: Document
    header: ScheduleLookupAnchor
    row: ScheduleLookupAnchor
    slot_label: str
    value: str
    policy_subject: str
    policy_subjects: tuple[str, ...]
    policy_entities: tuple[str, ...]
    question: str
    answer: str

    def matches(self, question: str) -> bool:
        return question_tokens(question) == question_tokens(self.question)


@dataclass(frozen=True)
class _Field:
    name: str
    label: str
    index: int
    policy_subjects: tuple[str, ...]


@dataclass(frozen=True)
class _SlotRow:
    document: Document
    label: str
    header: ScheduleLookupAnchor | None
    row: ScheduleLookupAnchor | None
    values: list[str]
    fields: list[_Field]
    planning: bool


def _defined_fields(headers: list[str]) -> list[_Field]:
    fields = []
    fixed = (
        (
            _VENUE_HEADERS,
            "venue",
            "venue",
            ("slot venue", "which venue", "venue for", "slot location"),
        ),
        (_OPEN_HEADERS, "opens", "opening time", ("opening time", "start time", "slot opens")),
        (_CLOSE_HEADERS, "closes", "closing time", ("closing time", "end time", "slot closes")),
        (
            _DEFAULT_DESK_HEADERS,
            "desk",
            "",
            tuple(sorted(_DEFAULT_DESK_HEADERS))
            + ("checkout desk", "checkout counter", "checkout location"),
        ),
        (
            _DAY_HEADERS,
            "day",
            "",
            (
                "slot day",
                "which day",
                "day of",
                "slot date",
                "which date",
                "date for",
                "day and date",
            ),
        ),
    )
    for aliases, name, label, scope in fixed:
        indices = [index for index, header in enumerate(headers) if header in aliases]
        if len(indices) == 1:
            (index,) = indices
            fields.append(_Field(name, label or headers[index], index, scope))

    counts = [
        (index, match["unit"])
        for index, header in enumerate(headers)
        if (match := _PLANNED_COUNT.fullmatch(header)) is not None
        and match["unit"] not in _NON_COUNT
    ]
    if len(counts) == 1:
        ((index, unit),) = counts
        label = f"planned {_singular(unit)} count"
        scope = (label, f"planned {unit}", "planned count", "planned quantity", "are planned")
        fields.insert(3, _Field("count", label, index, scope))
    return fields


def _active_headings(text: str) -> Iterator[str]:
    example_level = None
    for heading in _HEADING.finditer(text):
        level = len(heading[1])
        if example_level is None or level <= example_level:
            example_level = level if _EXAMPLE.search(heading[2]) else None
            if example_level is None:
                yield heading[0]


def _slot_rows(document: Document, chunks: list[Chunk]) -> Iterator[_SlotRow]:
    anchors = {}
    for chunk in chunks:
        for line in chunk.text.splitlines():
            if "|" in line:
                anchors.setdefault(line.strip(), chunk)
    for source in _source_passages(chunks):
        visible = "\n".join(_visible_lines(source))
        headings = tuple(_active_headings(visible))
        revised_heading = any(map(_REVISED_PLAN.search, headings))
        original_headings = {
            heading
            for heading in headings
            if _ORIGINAL_PLAN.search(heading) and not _NEGATED_HEADING.search(heading)
        }
        for section in _policy_sections(visible):
            for header, headings, rows in _schedule_tables_with_header(section):
                slot_indices = [
                    index for index, value in enumerate(headings) if value in _SLOT_HEADERS
                ]
                if len(slot_indices) != 1:
                    continue
                fields = _defined_fields(headings)
                # A table needs a slot and independent evidence that it really is a schedule.
                kinds = {field.name for field in fields}
                if not kinds.intersection({"opens", "closes", "day"}) or len(kinds) < 2:
                    continue
                header_anchor = (
                    ScheduleLookupAnchor(anchors[header], header) if header in anchors else None
                )
                titled_plan = header_anchor is not None and any(
                    line.strip() in original_headings
                    for line in header_anchor.chunk.text.splitlines()
                )
                planning = not revised_heading and (
                    titled_plan or bool(kinds.intersection({"count", "desk"}))
                )
                for quote, values in rows.items():
                    label = values[slot_indices[0]]
                    if _SLOT_ID.fullmatch(label) and 1 <= len(question_tokens(label)) <= 4:
                        row_anchor = (
                            ScheduleLookupAnchor(anchors[quote], quote)
                            if quote in anchors
                            else None
                        )
                        yield _SlotRow(
                            document, label, header_anchor, row_anchor, values, fields, planning
                        )


def _valid_value(field: _Field, value: str) -> bool:
    if field.name in {"opens", "closes"}:
        return bool(_TIME.fullmatch(value))
    if field.name == "day":
        return bool(_DAY_VALUE.fullmatch(value))
    if field.name == "count":
        return bool(_COUNT.fullmatch(value))
    return bool(_TEXT_CELL.fullmatch(value)) and value.casefold() not in _UNLISTED


def _row_cases(row: _SlotRow) -> list[ScheduleLookupCase]:
    if row.header is None or row.row is None:
        return []
    source = "original planning schedule" if row.planning else "supplied schedule"
    results = []
    for field in row.fields:
        value = row.values[field.index]
        if _valid_value(field, value):
            results.append(
                ScheduleLookupCase(
                    document=row.document,
                    header=row.header,
                    row=row.row,
                    slot_label=row.label,
                    value=value,
                    policy_subject=field.policy_subjects[0],
                    policy_subjects=field.policy_subjects,
                    policy_entities=tuple(dict.fromkeys((row.label, field.label, value))),
                    question=f"In the {source}, what is the {field.label} for slot {row.label}?",
                    answer=f"The {source} lists {value} as the {field.label} for slot {row.label}.",
                )
            )
    return results


def schedule_lookup_cases(corpus: Corpus) -> Iterator[ScheduleLookupCase]:
    """Yield source-specific cells from unambiguous schedules in varied row/field order."""
    chunks_by_doc = defaultdict(list)
    for chunk in corpus.chunks:
        chunks_by_doc[chunk.document_id].append(chunk)
    rows = [
        row
        for document in corpus.documents
        if document.kind == "md"
        for row in _slot_rows(document, chunks_by_doc[document.id])
    ]
    ids = Counter(tuple(question_tokens(row.label)) for row in rows)
    cases_by_slot = []
    for row in rows:
        if ids[tuple(question_tokens(row.label))] == 1 and (cases := _row_cases(row)):
            shift = len(cases_by_slot) % len(cases)
            cases_by_slot.append(cases[shift:] + cases[:shift])
    for round_cases in zip_longest(*cases_by_slot):
        yield from (case for case in round_cases if case is not None)
