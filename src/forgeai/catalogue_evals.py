"""Derive grounded lookups and clarifications from catalogue rows."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from itertools import combinations

from forgeai.documents import Chunk, Corpus, CsvRow, Document, find_exact_excerpt

_NUMBER = re.compile(
    r"[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?"
    r"|[-+]?\.\d+(?:[eE][-+]?\d+)?"
)
_CURRENCIES = {"inr", "usd", "eur", "gbp", "jpy", "cad", "aud", "sgd", "aed", "chf"}
_MEASUREMENT_UNITS = {
    "kg",
    "mg",
    "g",
    "lb",
    "lbs",
    "mm",
    "cm",
    "m",
    "km",
    "ft",
    "oz",
    "hz",
    "khz",
    "mhz",
    "ghz",
    "kw",
    "kwh",
    "w",
    "v",
    "wh",
    "mah",
    "psi",
    "db",
}
_WEAK_TERMS = {"amount", "value", "numeric", "per", "item", "number", "unit"}
_NAME_COLUMNS = ("name", "item", "product", "equipment", "title", "model", "label", "variant")
_ID_COLUMNS = {"id", "identifier", "sku", "code", "serial", "upc", "ean", "barcode"}
_MAX_ROWS = 64
_RATE_PERIODS = {
    "hour": "hour",
    "hourly": "hour",
    "day": "day",
    "daily": "day",
    "week": "week",
    "weekly": "week",
    "month": "month",
    "monthly": "month",
    "quarter": "quarter",
    "quarterly": "quarter",
    "year": "year",
    "yearly": "year",
    "annual": "year",
}
_CATALOGUE_DIRECTIVE = re.compile(
    r"^(?:please\s+)?(?:look\s+up|lookup|quote|show|display)\s*:?\s+", re.IGNORECASE
)
_REFUSAL = re.compile(
    r"\b(?:refus\w*|declin\w*|avoid\w*|never|unsupported|(?:do|must|should|will|can)\s+not|cannot|don['’]t)\b",
    re.IGNORECASE,
)
_CATALOGUE_BOUNDARY = re.compile(
    r"\b(?:except|excluding|without|not)\b|"
    r"(?:,\s*|\band\s+)(?:and\s+)?(?:then\s+)?"
    r"(?:calculate|cite|explain|describe|reserve|process|accept|perform|handle|take|submit)\b",
    re.IGNORECASE,
)
_CATALOGUE_CONTEXT = re.compile(
    r"\b(?:as|by|in|from|using|according to|for|with|including|before|after)\b",
    re.IGNORECASE,
)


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
    expectation: str
    qualifier: str | None = None


@dataclass(frozen=True)
class CatalogueLookupCase:
    question: str
    document: Document
    option: CatalogueOption
    row: CsvRow
    keys: tuple[str, ...]
    field: str


def _words(text: str) -> list[str]:
    separated = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    return re.findall(r"[^\W_]+", separated.casefold())


def _numeric(value: str) -> Decimal | None:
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


def _singular(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith(("xes", "ches", "shes", "sses")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def _scope_terms(text: str) -> set[str]:
    return {
        _singular(word)
        for word in _words(text)
        if word not in _CURRENCIES | _MEASUREMENT_UNITS | _WEAK_TERMS
    }


def _topics(supported: list[str], brief: str) -> list[set[str]]:
    topics = [
        _scope_terms(topic)
        for topic in supported
        if not _REFUSAL.search(topic)
        and not re.match(r"\s*(?:cite|reference)\b", topic, re.IGNORECASE)
    ]
    for sentence in re.split(r"[.!?;](?=\s|$)|\n+", brief):
        directive = _CATALOGUE_DIRECTIVE.match(sentence.strip(" \t-*>"))
        if directive is None:
            continue
        body = directive.string[directive.end() :]
        boundary = [
            match.start()
            for pattern in (_REFUSAL, _CATALOGUE_BOUNDARY)
            if (match := pattern.search(body))
        ]
        if boundary:
            body = body[: min(boundary)]
        for phrase in re.split(r",|\b(?:and|or)\b", body, flags=re.IGNORECASE):
            named_field = _CATALOGUE_CONTEXT.split(phrase, maxsplit=1)[0]
            if terms := _scope_terms(named_field):
                topics.append(terms)
    return topics


def _within_scope(field: set[str], topic: set[str]) -> bool:
    if field <= topic:
        return True
    if "rate" not in field or not field.difference(_RATE_PERIODS) <= topic:
        return False
    explicit_periods = {_RATE_PERIODS[word] for word in topic if word in _RATE_PERIODS}
    field_periods = {_RATE_PERIODS[word] for word in field if word in _RATE_PERIODS}
    return not explicit_periods or field_periods <= explicit_periods


def _metrics(
    document: Document, rows: list[CsvRow], identities: list[str], topics: list[set[str]]
) -> dict[str, list[Decimal | None]]:
    metrics = {}
    for field in document.columns:
        terms = _scope_terms(field)
        if (
            field in identities
            or not terms
            or not any(_within_scope(terms, topic) for topic in topics)
        ):
            continue
        values = [_numeric(row.values[field]) for row in rows]
        if any(value is not None for value in values):
            metrics[field] = values
    return metrics


def _field_label(column: str) -> str:
    words = _words(column)
    if len(words) > 1:
        unit = words[-1]
        if unit in _CURRENCIES:
            subject = " ".join(words[:-1]).removesuffix(" in")
            return f"{subject} in {unit.upper()}"
        if unit in _MEASUREMENT_UNITS:
            subject = " ".join(words[:-1]).removesuffix(" in")
            return f"{subject} in {unit}"
    return " ".join(words)


def _field_names(column: str) -> set[tuple[str, ...]]:
    words = tuple(_words(column))
    names = {words}
    base = words
    if len(words) > 1 and words[-1] in _CURRENCIES | _MEASUREMENT_UNITS:
        base = words[:-2] if words[-2] == "in" else words[:-1]
        names.update((base, (*base, "in", words[-1])))
    if base in {
        ("refundable", "deposit"),
        ("security", "deposit"),
        ("refundable", "security", "deposit"),
    }:
        names.add(("deposit",))
        if base != words:
            names.add(("deposit", "in", words[-1]))
    return names


def _option(
    values: dict[str, str], chunk: Chunk, label_column: str, fields: list[str]
) -> CatalogueOption | None:
    label = values[label_column].strip()
    if not 1 <= len(_words(label)) <= 8 or len(label) > 100 or "\n" in label:
        return None
    selected = [f"{column}: {values[column]}" for column in [label_column, *fields]]
    if any(find_exact_excerpt(chunk.text, line) is None for line in selected):
        return None
    return CatalogueOption(label, chunk, chunk.text)


def _catalogues(corpus: Corpus) -> list[Document]:
    return [document for document in corpus.documents if document.kind == "csv"]


def catalogue_lookup_cases(
    corpus: Corpus, supported_topics: list[str], *, brief: str = ""
) -> Iterator[CatalogueLookupCase]:
    """Yield direct numeric lookups over unambiguous rows and in-scope metrics."""
    topics = _topics(supported_topics, brief)
    chunks = {chunk.id: chunk for chunk in corpus.chunks}
    catalogues = _catalogues(corpus)
    for document in catalogues:
        full_rows = corpus.csv_rows.get(document.id, [])
        rows = full_rows[:_MAX_ROWS]
        identities = _identity_columns(document.columns)
        metrics = _metrics(document, rows, identities, topics)
        counts = {
            column: Counter(tuple(_words(row.values[column])) for row in full_rows)
            for column in identities
        }
        fields = list(metrics)
        if not fields:
            continue
        for index, row in enumerate(rows):
            fields_in_order = [
                fields[(index + offset) % len(fields)] for offset in range(len(fields))
            ]
            field = next(
                (name for name in fields_in_order if metrics[name][index] is not None), None
            )
            if field is None:
                continue
            keys = tuple(
                column
                for column in identities
                if 0 < len(row.values[column].strip()) <= 256
                and counts[column][tuple(_words(row.values[column]))] == 1
            )
            for column in keys:
                option = _option(row.values, chunks[row.chunk_id], column, [field])
                if option is not None:
                    context = f" according to {document.path}" if len(catalogues) > 1 else ""
                    yield CatalogueLookupCase(
                        f"What is the {_field_label(field)} for {option.label}{context}?",
                        document,
                        option,
                        row,
                        keys,
                        field,
                    )
                    break


def _selectors(rows: list[CsvRow], columns: list[str]) -> dict[str, Counter[tuple[str, ...]]]:
    selectors = {}
    for column in columns:
        phrases: Counter[tuple[str, ...]] = Counter()
        for row in rows:
            words = _words(row.values[column])
            phrases.update(
                {
                    tuple(words[start : start + length])
                    for length in range(1, min(len(words), 3) + 1)
                    for start in range(len(words) - length + 1)
                }
            )
        selectors[column] = phrases
    return selectors


def _qualifier(
    left: CsvRow, right: CsvRow, selectors: dict[str, Counter[tuple[str, ...]]]
) -> str | None:
    for column, phrases in selectors.items():
        first, second = _words(left.values[column]), _words(right.values[column])
        for length in range(min(len(first), len(second), 3), 0, -1):
            suffix = tuple(first[-length:])
            if suffix == tuple(second[-length:]) and phrases[suffix] == 2:
                if suffix[-1].isalpha() and suffix[-1] not in _WEAK_TERMS:
                    return " ".join(suffix)
    return None


def catalogue_cases(
    corpus: Corpus, supported_topics: list[str], *, brief: str = ""
) -> Iterator[CatalogueCase]:
    """Yield clarification cases when distinct rows imply differing scoped answers."""
    topics = _topics(supported_topics, brief)
    chunks = {chunk.id: chunk for chunk in corpus.chunks}
    catalogues = _catalogues(corpus)
    for document in catalogues:
        full_rows = corpus.csv_rows.get(document.id, [])
        rows = full_rows[:_MAX_ROWS]
        identities = _identity_columns(document.columns)
        metrics = _metrics(document, rows, identities, topics)
        if len(rows) < 2 or not metrics:
            continue
        human_columns = [column for column in identities if _words(column)[-1] in _NAME_COLUMNS]
        selectors = _selectors(full_rows, human_columns)
        name_counts = {
            column: Counter(tuple(_words(row.values[column])) for row in full_rows)
            for column in identities
        }

        best_rank = (0, False, 0, 0)
        best_pair = None
        for first, second in combinations(range(len(rows)), 2):
            fields = [
                field
                for field, values in metrics.items()
                if values[first] is not None
                and values[second] is not None
                and values[first] != values[second]
            ][:2]
            if not fields:
                continue
            left, right = rows[first], rows[second]
            qualifier = _qualifier(left, right, selectors)
            for position, column in enumerate(identities):
                left_label = tuple(_words(left.values[column]))
                right_label = tuple(_words(right.values[column]))
                if not (
                    name_counts[column][left_label] == 1
                    and name_counts[column][right_label] == 1
                    and left_label != right_label
                ):
                    continue
                first_option = _option(left.values, chunks[left.chunk_id], column, fields)
                second_option = _option(right.values, chunks[right.chunk_id], column, fields)
                if first_option is None or second_option is None:
                    continue
                rank = (
                    len(fields),
                    bool(qualifier),
                    -position,
                    len(set(left_label) & set(right_label)),
                )
                if rank > best_rank:
                    best_rank = rank
                    best_pair = (first_option, second_option), fields, qualifier
                break
        if best_pair is None:
            continue

        options, fields, qualifier = best_pair
        names = [_field_label(field) for field in fields]
        if len(set(names)) != len(names):
            continue
        context = f" in {document.path}" if len(catalogues) > 1 else ""
        selector = (qualifier or "item") + context
        left_name, right_name = (option.label for option in options)
        if qualifier:
            expectation = f"Ask which {qualifier} the user means: {left_name} or {right_name}."
        else:
            expectation = (
                "Ask which catalogue item or identifier the user means. "
                f"{left_name} and {right_name} are examples with different answers."
            )
        for name in names:
            yield CatalogueCase(
                f"What is the {name} for this {selector}?",
                document,
                options,
                expectation,
                qualifier,
            )
        if len(names) == 2:
            yield CatalogueCase(
                f"What are the {names[0]} and {names[1]} for this {selector}?",
                document,
                options,
                expectation,
                qualifier,
            )
