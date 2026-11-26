"""Ask which catalogue item a demonstrative request refers to."""

from __future__ import annotations

import re
from dataclasses import dataclass

from forgeai.catalogue_evals import (
    _CURRENCIES,
    _MEASUREMENT_UNITS,
    _NAME_COLUMNS,
    _WEAK_TERMS,
    _identity_columns,
    _numeric,
    _option,
    _words,
)
from forgeai.contracts import ChatResponse
from forgeai.documents import Chunk
from forgeai.tools import ToolRegistry

_REQUEST = re.compile(
    r"(?:what|how much) (?:is|are) (?:the )?(?P<fields>[^?!:\n]+?) "
    r"(?:for|of) (?:this|that) (?P<qualifier>[^\W\d_]+(?:[ -][^\W\d_]+){0,2})"
    r"(?: in (?P<catalogue>[^?!\n]+))?\??",
    re.IGNORECASE,
)
_MAX_OPTIONS = 16


@dataclass(frozen=True)
class CatalogueClarification:
    response: ChatResponse
    evidence: tuple[Chunk, ...]


def _field_names(column: str) -> set[tuple[str, ...]]:
    words = tuple(_words(column))
    names = {words}
    if len(words) > 1 and words[-1] in _CURRENCIES | _MEASUREMENT_UNITS:
        base = words[:-2] if words[-2] == "in" else words[:-1]
        names.update((base, (*base, "in", words[-1])))
    return names


def try_catalogue_clarification(
    question: str, registry: ToolRegistry
) -> CatalogueClarification | None:
    """Find distinct, source-backed options for a missing catalogue identity."""
    if "csv_lookup" not in registry.allowed or not registry.corpus.csv_rows:
        return None
    request = _REQUEST.fullmatch(question.strip())
    if request is None:
        return None
    qualifier = tuple(_words(request["qualifier"]))
    if qualifier[-1] in _WEAK_TERMS:
        return None
    requested_fields = [
        tuple(_words(field))
        for field in re.split(r"\s+and\s+", request["fields"], flags=re.IGNORECASE)
    ]
    named_catalogue = request["catalogue"]

    matches = []
    corpus = registry.corpus
    for document in corpus.documents:
        rows = corpus.csv_rows.get(document.id)
        if not rows or (
            named_catalogue and named_catalogue.strip().casefold() != document.path.casefold()
        ):
            continue
        identities = _identity_columns(document.columns)
        if any(
            tuple(_words(row.values[column])) == qualifier for row in rows for column in identities
        ):
            # An exact name or ID takes precedence over a shared label fragment.
            return None
        label = next((column for column in identities if _words(column)[-1] in _NAME_COLUMNS), None)
        if label is None:
            continue
        fields_by_name = {
            column: _field_names(column) for column in document.columns if column not in identities
        }
        candidates = [
            [column for column, names in fields_by_name.items() if field and field in names]
            for field in requested_fields
        ]
        if any(len(columns) != 1 for columns in candidates):
            continue
        fields = [columns[0] for columns in candidates]
        options = [
            row for row in rows if tuple(_words(row.values[label])[-len(qualifier) :]) == qualifier
        ]
        if options:
            matches.append((label, fields, options))
    if len(matches) != 1:
        return None

    label, fields, options = matches[0]
    if not 2 <= len(options) <= _MAX_OPTIONS:
        return None
    values = {tuple(_numeric(row.values[field]) for field in fields) for row in options}
    if len(values) < 2 or any(None in value for value in values):
        return None
    labels = {tuple(_words(row.values[label])) for row in options}
    if len(labels) != len(options):
        return None

    chunks = {chunk.id: chunk for chunk in corpus.chunks}
    supported = []
    for row in options:
        option = _option(row.values, chunks[row.chunk_id], label, fields)
        if option is None:
            return None
        supported.append(option)
    names = [option.label for option in supported]
    choices = " or ".join(names) if len(names) == 2 else ", ".join(names[:-1]) + ", or " + names[-1]
    evidence = tuple(option.chunk for option in supported)
    return CatalogueClarification(
        response=ChatResponse(
            status="clarify",
            text=f"Do you mean {choices}?",
            citations=[chunk.id for chunk in evidence],
        ),
        evidence=evidence,
    )
