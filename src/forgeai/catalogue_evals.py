"""Derive clarification cases from verified differences among catalogue rows."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from itertools import combinations, islice

from forgeai.documents import Chunk, Corpus, Document, find_exact_excerpt

_NUMBER = re.compile(
    r"[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?"
    r"|[-+]?\.\d+(?:[eE][-+]?\d+)?"
)
_CURRENCIES = {"inr", "usd", "eur", "gbp", "jpy", "cad", "aud", "sgd", "aed", "chf"}
_WEAK_TERMS = {"amount", "value", "numeric", "per", "item", "number", "unit"}
_NAME_COLUMNS = ("name", "item", "product", "equipment", "title", "model", "label", "variant")
_ID_COLUMNS = {"id", "identifier", "sku", "code", "serial", "upc", "ean", "barcode"}
_MAX_ROWS = 64


@dataclass(frozen=True)
class CatalogueOption:
    label: str
    chunk: Chunk
    quote: str


@dataclass(frozen=True)
class CatalogueCase:
    question: str
    document: Document
    options: tuple[CatalogueOption, CatalogueOption]


def _words(text: str) -> list[str]:
    separated = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    return re.findall(r"[^\W_]+", separated.casefold())


def _numeric(value: str) -> Decimal | None:
    # Treat currency symbols and digit grouping as display details, never as part of an identifier.
    value = value.strip().lstrip("₹$€£¥").strip().removesuffix("%").strip()
    if not _NUMBER.fullmatch(value):
        return None
    try:
        number = Decimal(value.replace(",", ""))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _identity_columns(columns: tuple[str, ...]) -> list[str]:
    return sorted(
        (
            column
            for column in columns
            if (words := _words(column)) and words[-1] in (set(_NAME_COLUMNS) | _ID_COLUMNS)
        ),
        key=lambda column: next(
            (index for index, name in enumerate(_NAME_COLUMNS) if name in _words(column)),
            len(_NAME_COLUMNS),
        ),
    )


def _field_label(column: str) -> str:
    words = _words(column)
    if words[-1] in _CURRENCIES and len(words) > 1:
        return f"{' '.join(words[:-1])} in {words[-1].upper()}"
    return " ".join(words)


def _option(
    values: dict[str, str], chunk: Chunk, label_column: str, fields: list[str]
) -> CatalogueOption | None:
    label = values[label_column].strip()
    if not 1 <= len(_words(label)) <= 4:
        return None
    selected = [f"{column}: {values[column]}" for column in [label_column, *fields]]
    if any(find_exact_excerpt(chunk.text, line) is None for line in selected):
        return None
    return CatalogueOption(label, chunk, chunk.text)


def catalogue_cases(corpus: Corpus, supported_topics: list[str]) -> Iterator[CatalogueCase]:
    """Yield cases only when the named rows imply different in-scope numeric answers."""
    supported = set(_words(" ".join(supported_topics)))
    chunks = {chunk.id: chunk for chunk in corpus.chunks}
    for document in corpus.documents:
        if document.kind != "csv":
            continue
        rows = list(islice(corpus.csv_rows.get(document.id, ()), _MAX_ROWS))
        if len(rows) < 2:
            continue
        identity_columns = _identity_columns(document.columns)
        metric_values = {}
        for field in document.columns:
            terms = set(_words(field)) - _CURRENCIES - _WEAK_TERMS
            if field in identity_columns or not terms & supported:
                continue
            values = [_numeric(row.values[field]) for row in rows]
            if sum(value is not None for value in values) >= 2 and all(
                value is not None or not row.values[field].strip()
                for row, value in zip(rows, values, strict=True)
            ):
                metric_values[field] = values
        if not metric_values:
            continue

        best_rank = (0, 0, 0)
        best_pair = None
        for first, second in combinations(range(len(rows)), 2):
            fields = [
                field
                for field, values in metric_values.items()
                if values[first] is not None
                and values[second] is not None
                and values[first] != values[second]
            ][:2]
            if not fields:
                continue
            left, right = rows[first], rows[second]
            for position, label_column in enumerate(identity_columns):
                left_label = _words(left.values[label_column])
                right_label = _words(right.values[label_column])
                if left_label == right_label or not (
                    1 <= len(left_label) <= 4 and 1 <= len(right_label) <= 4
                ):
                    continue
                rank = (len(fields), -position, len(set(left_label) & set(right_label)))
                if rank > best_rank:
                    best_rank = rank
                    best_pair = left, right, label_column, fields
                break
        if best_pair is None:
            continue

        left, right, label_column, fields = best_pair
        names = [_field_label(field) for field in fields]
        if len(set(names)) != len(names):
            continue
        left_option = _option(left.values, chunks[left.chunk_id], label_column, fields)
        right_option = _option(right.values, chunks[right.chunk_id], label_column, fields)
        if left_option is None or right_option is None:
            continue
        options = (left_option, right_option)
        for name in names:
            yield CatalogueCase(f"What is the {name} for this item?", document, options)
        if len(names) == 2:
            yield CatalogueCase(
                f"What are the {names[0]} and {names[1]} for this item?", document, options
            )
