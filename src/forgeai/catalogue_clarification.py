"""Ask which catalogue item a demonstrative request refers to."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from forgeai.catalogue_evals import (
    _NAME_COLUMNS,
    _WEAK_TERMS,
    _field_names,
    _identity_columns,
    _numeric,
    _option,
    _singular,
    _words,
)
from forgeai.catalogue_quote import (
    _MAX_REQUEST,
    _NUMBER,
    _QUOTE_INTENT,
    _counts,
    _pricing_columns,
    _term_evidence,
)
from forgeai.contracts import ChatResponse
from forgeai.documents import Chunk
from forgeai.tools import ToolRegistry

_REQUEST = re.compile(
    r"(?:what|how much) (?:is|are) (?:the )?(?P<fields>[^?!:\n]+?) "
    r"(?:for|of) (?:(?:this|that|the|a|an) )?(?P<qualifier>[^\W\d_]+(?:[ -][^\W\d_]+){0,2})"
    r"(?: in (?P<catalogue>[^?!\n]+))?\??",
    re.IGNORECASE,
)
_ITEM_WORDS = r"(?P<qualifier>[^\W\d_]+(?:[ -][^\W\d_]+){0,2})(?= (?:for|in|with)\b|[,?!.]|$)"
_QUOTE_SELECTORS = (
    re.compile(rf"\b(?:this|that|the|a|an) {_ITEM_WORDS}"),
    re.compile(rf"\b(?:units?|pieces?|items?) of {_ITEM_WORDS}"),
    re.compile(rf"{_NUMBER} {_ITEM_WORDS}"),
)
_MAX_OPTIONS = 16
_CHOICE_FILLER = {"the", "a", "an", "one", "please", "i", "mean", "choose", "want", "meant"}
_IDENTIFIER_PREFIX = re.compile(
    r"^(?:i (?:mean|meant|choose|want)\s+)?(?:sku|item|id)\b\s*[:#]?\s*"
    r"|^i (?:mean|meant|choose|want)\s+",
    re.IGNORECASE,
)
_INDEFINITE_ARTICLE = re.compile(r"\b(?:a|an) $", re.IGNORECASE)


@dataclass(frozen=True)
class CatalogueFollowUp:
    before: str
    after: str
    options: tuple[str, ...]
    identifiers: tuple[tuple[str, ...], ...] = ()

    def resolve(self, reply: str) -> str | None:
        text = unicodedata.normalize("NFKC", reply).strip()
        reply_words = _words(text)
        identifier = _words(_IDENTIFIER_PREFIX.sub("", text, count=1))
        if identifier[-1:] == ["please"]:
            identifier.pop()
        exact = {tuple(reply_words), tuple(identifier)}
        matches = [
            option
            for option, identifiers in zip(self.options, self.identifiers)
            if any(tuple(_words(value)) in exact for value in identifiers)
        ]
        if matches:
            return self.before + matches[0] + self.after if len(matches) == 1 else None
        words = set(reply_words) - _CHOICE_FILLER
        if not words:
            return None
        matches = [option for option in self.options if words <= set(_words(option))]
        if len(matches) == 1:
            return self.before + matches[0] + self.after
        return None


@dataclass(frozen=True)
class CatalogueClarification:
    response: ChatResponse
    evidence: tuple[Chunk, ...]
    follow_up: CatalogueFollowUp


def _rental_quote_selector(
    text: str, registry: ToolRegistry
) -> tuple[str, str | None, tuple[int, int]] | None:
    if (
        len(text) > _MAX_REQUEST
        or "calculator" not in registry.allowed
        or not _QUOTE_INTENT.search(text)
        or not _term_evidence(registry)
    ):
        return None
    for pattern in _QUOTE_SELECTORS:
        selectors = set()
        for match in pattern.finditer(text):
            start, end = match.span("qualifier")
            if counts := _counts(text[:start] + "__item__" + text[end:]):
                selectors.add((match["qualifier"], counts[2], (start, end)))
        if selectors:
            return selectors.pop() if len(selectors) == 1 else None
    return None


def try_catalogue_clarification(
    question: str, registry: ToolRegistry
) -> CatalogueClarification | None:
    """Find distinct, source-backed options for a missing catalogue identity."""
    if "csv_lookup" not in registry.allowed or not registry.corpus.csv_rows:
        return None
    text = " ".join(unicodedata.normalize("NFKC", question).split())
    request = _REQUEST.fullmatch(text)
    if request is None:
        text = text.casefold()
    quote = _rental_quote_selector(text, registry) if request is None else None
    if request is None and quote is None:
        return None
    qualifier = tuple(_words(request["qualifier"] if request is not None else quote[0]))
    if quote is not None and qualifier:
        qualifier = (*qualifier[:-1], _singular(qualifier[-1]))
    if not qualifier or qualifier[-1] in _WEAK_TERMS:
        return None
    requested_fields = (
        [
            tuple(_words(field))
            for field in re.split(r"\s+and\s+", request["fields"], flags=re.IGNORECASE)
        ]
        if request is not None
        else []
    )
    named_catalogue = request["catalogue"] if request is not None else None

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
        if quote is not None:
            columns = _pricing_columns(document, quote[1])
            if columns is None:
                continue
            fields = list(columns[:2])
        else:
            fields_by_name = {
                column: _field_names(column)
                for column in document.columns
                if column not in identities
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
            matches.append((label, fields, identities, options))
    if len(matches) != 1:
        return None

    label, fields, identities, options = matches[0]
    if not 2 <= len(options) <= _MAX_OPTIONS:
        return None
    values = {tuple(_numeric(row.values[field]) for field in fields) for row in options}
    if (quote is None and len(values) < 2) or any(None in value for value in values):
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
    start, end = request.span("qualifier") if request is not None else quote[2]
    before, after = text[:start], text[end:]
    if request is not None:
        before = _INDEFINITE_ARTICLE.sub("", before)
        if named_catalogue:
            after = f" according to {named_catalogue.strip()}" + ("?" if text.endswith("?") else "")
    identifiers = tuple(
        tuple(
            row.values[column].strip()
            for column in identities
            if column != label and row.values[column].strip()
        )
        for row in options
    )
    return CatalogueClarification(
        response=ChatResponse(
            status="clarify",
            text=f"Do you mean {choices}?",
            citations=[chunk.id for chunk in evidence],
        ),
        evidence=evidence,
        follow_up=CatalogueFollowUp(before, after, tuple(names), identifiers),
    )
