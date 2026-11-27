"""Derive clarifications from explicit slot and venue columns in Markdown schedules."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import groupby

from forgeai.ambiguity import question_tokens
from forgeai.documents import Chunk, Corpus, Document
from forgeai.eval_grounding import _source_passages
from forgeai.policy_deadlines import _policy_sections

_SLOT_HEADERS = {"slot", "slot id", "slot code"}
_VENUE_HEADERS = {"venue", "location"}
_OPEN_HEADERS = {"opens", "opening time", "start time", "starts"}
_CLOSE_HEADERS = {"closes", "closing time", "end time", "ends"}
_SLOT_ID = re.compile(r"[\w][\w./-]{0,39}")
_TIME = re.compile(r"(?:[01]?[0-9]|2[0-3]):[0-5][0-9]")
_ALIGNMENT = re.compile(r":?-{3,}:?")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


@dataclass(frozen=True)
class MarkdownScheduleOption:
    label: str
    chunk: Chunk
    quote: str


@dataclass(frozen=True)
class MarkdownScheduleCase:
    question: str
    document: Document
    options: tuple[MarkdownScheduleOption, MarkdownScheduleOption]
    expectation: str
    clarification: str
    venue: str

    def matches(self, question: str) -> bool:
        """Match the derived question without interpreting added slot details."""
        return question_tokens(question) == question_tokens(self.question)


def _visible_lines(text: str) -> Iterator[str]:
    fence = ""
    for line in text.splitlines():
        marker = _FENCE.match(line)
        if marker and not fence:
            fence = marker[1]
        elif marker and marker[1].startswith(fence) and not marker[2].strip():
            fence = ""
        elif not fence and not line.startswith(("    ", "\t")):
            yield line.strip()
            continue
        yield ""


def _columns(line: str) -> list[str]:
    if r"\|" in line:
        return []
    return [cell.strip() for cell in line.removeprefix("|").removesuffix("|").split("|")]


def _schedule_tables(text: str) -> Iterator[tuple[list[str], dict[str, list[str]]]]:
    for _, headers, rows in _schedule_tables_with_header(text):
        yield headers, rows


def _schedule_tables_with_header(
    text: str,
) -> Iterator[tuple[str, list[str], dict[str, list[str]]]]:
    for has_pipe, lines in groupby(_visible_lines(text), key=lambda line: "|" in line):
        if not has_pipe:
            continue
        block = list(lines)
        if len(block) < 3:
            continue
        header, alignment, *data = block
        headers = [" ".join(name.casefold().split()) for name in _columns(header)]
        divider = _columns(alignment)
        if len(headers) != len(divider) or not all(map(_ALIGNMENT.fullmatch, divider)):
            continue
        rows = {line: _columns(line) for line in data}
        if len(rows) != len(data) or any(len(row) != len(headers) for row in rows.values()):
            continue
        yield header, headers, rows


def _venue_cases(
    document: Document, chunks: list[Chunk]
) -> Iterator[tuple[str, MarkdownScheduleCase | None]]:
    anchors = {}
    for chunk in chunks:
        for line in chunk.text.splitlines():
            if "|" in line:
                anchors.setdefault(line.strip(), chunk)

    sections = (
        section for passage in _source_passages(chunks) for section in _policy_sections(passage)
    )
    for section in sections:
        for headers, table in _schedule_tables(section):
            matches = [
                [index for index, name in enumerate(headers) if name in accepted]
                for accepted in (_SLOT_HEADERS, _VENUE_HEADERS, _OPEN_HEADERS, _CLOSE_HEADERS)
            ]
            if any(len(columns) != 1 for columns in matches):
                continue
            (slot,), (venue,), (opens,), (closes,) = matches
            ids = Counter(tuple(question_tokens(row[slot])) for row in table.values())
            venues = defaultdict(list)
            for quote, row in table.items():
                if key := " ".join(question_tokens(row[venue])):
                    venues[key].append((quote, row))
            for key, alternatives in venues.items():
                yield (
                    key,
                    _schedule_case(
                        document, alternatives, anchors, ids, (slot, venue, opens, closes)
                    ),
                )


def _schedule_case(
    document: Document,
    alternatives: list[tuple[str, list[str]]],
    anchors: dict[str, Chunk],
    ids: Counter[tuple[str, ...]],
    columns: tuple[int, int, int, int],
) -> MarkdownScheduleCase | None:
    if len(alternatives) != 2:
        return None
    slot, venue, opens, closes = columns
    options = []
    hours = []
    for quote, row in alternatives:
        label = row[slot]
        times = (row[opens], row[closes])
        tokens = tuple(question_tokens(label))
        if (
            quote not in anchors
            or not _SLOT_ID.fullmatch(label)
            or not 1 <= len(tokens) <= 4
            or ids[tokens] != 1
            or not all(map(_TIME.fullmatch, times))
        ):
            return None
        options.append(MarkdownScheduleOption(label, anchors[quote], quote))
        hours.append(tuple(time.zfill(5) for time in times))
    (first_open, first_close), (second_open, second_close) = hours
    if hours[0] == hours[1]:
        return None
    site = alternatives[0][1][venue]
    if len(site) > 80 or not re.fullmatch(r"[\w &'’().,-]+", site):
        return None
    if first_open == second_open:
        question = f"What time does my slot close at {site}?"
    elif first_close == second_close:
        question = f"What time does my slot open at {site}?"
    else:
        question = f"What are the opening and closing times for my slot at {site}?"
    first, second = options
    return MarkdownScheduleCase(
        question,
        document,
        (first, second),
        f"Ask for the user's slot at {site}. The listed options are {first.label} and {second.label}.",
        f"Which slot at {site} are you assigned to, {first.label} or {second.label}?",
        site,
    )


def markdown_schedule_cases(corpus: Corpus) -> Iterator[MarkdownScheduleCase]:
    """Yield one timing clarification for each venue with two verified slot alternatives."""
    chunks_by_document = defaultdict(list)
    for chunk in corpus.chunks:
        chunks_by_document[chunk.document_id].append(chunk)

    by_venue = defaultdict(list)
    for document in corpus.documents:
        if document.kind != "md":
            continue
        for venue, case in _venue_cases(document, chunks_by_document[document.id]):
            by_venue[venue].append(case)
    for cases in by_venue.values():
        if len(cases) == 1 and cases[0] is not None:
            yield cases[0]
