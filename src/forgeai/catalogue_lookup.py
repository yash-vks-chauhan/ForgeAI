"""Resolve a direct numeric catalogue question without invoking arithmetic."""

from __future__ import annotations

import re
from dataclasses import dataclass

from forgeai.catalogue_evals import _field_label, _field_names, _identity_columns, _numeric, _words
from forgeai.contracts import ChatResponse
from forgeai.documents import Chunk, CsvRow, Document, find_exact_excerpt
from forgeai.tools import ToolError, ToolRegistry, ToolResult

_QUESTION = re.compile(
    r"(?:what is|what['’]s|how much is|(?:please )?(?:give|show|tell) me) "
    r"(?:the )?(?P<field>[^?!:\n]+?) "
    r"(?:for|of) (?P<subject>[^?!\n]+?)(?: according to (?P<source>[^?!\n]+))?\??",
    re.IGNORECASE,
)
_IDENTITY_PREFIX = re.compile(r"^(?:(?:the|this|that) |(?:sku|item|id) #?)")


@dataclass(frozen=True)
class CatalogueLookup:
    document: Document
    field: str
    identity: str
    row: CsvRow
    chunk: Chunk

    @property
    def subjects(self) -> tuple[str, ...]:
        return tuple(" ".join(words) for words in sorted(_field_names(self.field)))

    def execute(self, registry: ToolRegistry) -> tuple[ChatResponse, ToolResult]:
        selector = self.row.values[self.identity]
        lookup = registry.run(
            "csv_lookup",
            {"document_id": self.document.id, "column": self.identity, "value": selector},
        )
        if lookup.data["matches"] != [self.row.values] or lookup.citations != (self.chunk.id,):
            raise ToolError("The catalogue lookup did not return the verified row.")
        label = _field_label(self.field)
        return (
            ChatResponse(
                status="answer",
                text=f"{label[:1].upper()}{label[1:]} for {selector.strip()}: "
                f"{self.row.values[self.field].strip()}",
                citations=[self.chunk.id],
            ),
            lookup,
        )


def _selector(value: str) -> str:
    return " ".join(value.casefold().split())


def prepare_catalogue_lookup(question: str, registry: ToolRegistry) -> CatalogueLookup | None:
    """Identify an exact field and unique named row before running the lookup."""
    if (
        "csv_lookup" not in registry.allowed
        or registry.corpus.source_policy is not None
        or len(question) > 600
    ):
        return None
    request = _QUESTION.fullmatch(question.strip())
    if request is None:
        return None
    corpus = registry.corpus
    source = request["source"]
    requested_field = tuple(_words(request["field"]))
    subject = _selector(request["subject"])
    selectors = (subject, _IDENTITY_PREFIX.sub("", subject, count=1))
    matches = []
    for document in corpus.documents:
        rows = corpus.csv_rows.get(document.id)
        if not rows or (source and source.strip().casefold() != document.path.casefold()):
            continue
        identities = _identity_columns(document.columns)
        fields = [
            column
            for column in document.columns
            if column not in identities and requested_field in _field_names(column)
        ]
        if len(fields) != 1:
            continue
        for row in rows:
            for column in identities:
                value = row.values[column]
                if 0 < len(value.strip()) <= 256 and _selector(value) in selectors:
                    matches.append((document, fields[0], column, row))
                    break
    if len(matches) != 1:
        return None
    document, field, identity, row = matches[0]
    amount = row.values[field]
    if _numeric(amount) is None:
        return None
    chunk = next(item for item in corpus.chunks if item.id == row.chunk_id)
    if find_exact_excerpt(chunk.text, f"{field}: {amount}") is None:
        return None
    return CatalogueLookup(document, field, identity, row, chunk)
