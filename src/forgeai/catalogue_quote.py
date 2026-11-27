"""Execute a narrowly recognized quote against source records and pricing rules."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal

from forgeai.catalogue_evals import _CURRENCIES, _identity_columns, _words
from forgeai.contracts import ChatResponse
from forgeai.documents import Chunk, Corpus, Document
from forgeai.tools import ToolError, ToolRegistry, ToolResult

_MAX_REQUEST = 600
_MAX_ROWS = 10_000
_MAX_COUNT = 10_000
_RATE_FIELDS = {
    "daily rate",
    "daily rental rate",
    "daily price",
    "day rate",
    "rate day",
    "rate per day",
    "rental rate per day",
    "price per day",
}
_DEPOSIT_FIELDS = {
    "deposit",
    "refundable deposit",
    "security deposit",
    "refundable security deposit",
    "deposit per unit",
    "refundable deposit per unit",
    "per unit deposit",
    "per unit refundable deposit",
}
_CURRENCY_SYMBOLS = {
    "₹": {"inr"},
    "$": {"usd", "cad", "aud", "sgd"},
    "€": {"eur"},
    "£": {"gbp"},
    "¥": {"jpy"},
}
_MONEY = re.compile(
    r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,2}(?:,[0-9]{2})*,[0-9]{3})(?:\.[0-9]{1,8})?"
)
_QUOTE_INTENT = re.compile(
    r"\b(?:quote|estimate|pickup total|rental cost|cost of (?:the )?renting)\b"
)
_PAYMENT_ACTION = re.compile(r"\bcharge (?:me|us|my|our)\b")
_REQUEST_WORDS = set(
    "a about am an and are as at be both by calculate can charge charges complete cost could "
    "day days deposit estimate for get give how i in include individual individually is item "
    "itemise itemised itemize itemized know let like make me much need number of per pickup "
    "piece pieces please price pricing provide quantity qty quote rate refundable rent rental "
    "renting separately separate breakdown show sku code id identifier product model tell "
    "that the this to total unit units use want what will with would you __item__".split()
)
_ONES = (
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen"
).split()
_COUNTS = {word: index for index, word in enumerate(_ONES, start=1)}
for _tens, _word in enumerate(
    "twenty thirty forty fifty sixty seventy eighty ninety".split(), start=2
):
    _COUNTS[_word] = _tens * 10
    _COUNTS.update(
        {f"{_word} {one}": _tens * 10 + unit for unit, one in enumerate(_ONES[:9], start=1)}
    )
_NUMBER = (
    r"(?<![\w.,+\-])("
    + "|".join(
        ["[0-9]{1,5}"]
        + [word.replace(" ", r"[ -]") for word in sorted(_COUNTS, key=len, reverse=True)]
    )
    + r")(?!\w|[.,-][0-9])"
)
_DAYS = (
    re.compile(_NUMBER + r"(?:\s+|-)(?:(?:rental|calendar)\s+)?days?\b"),
    re.compile(r"\b(?:rental\s+)?days\s*[:=]\s*" + _NUMBER),
)
_QUANTITY = (
    re.compile(_NUMBER + r"\s+(?:units?|pieces?|items?|__item__)\b"),
    re.compile(r"\b(?:qty|quantity)\s*(?:of\s+|[:=]\s*)?" + _NUMBER),
    re.compile(r"\b__item__\s*[x×]\s*" + _NUMBER),
)

_RATE = r"(?:the )?(?:daily (?:rental )?rate|(?:rental )?rate per (?:calendar )?day|day rate|daily price)"
_DAY = r"(?:the )?(?:(?:number of )?(?:rental |calendar )?days|duration in days)"
_UNITS = r"(?:the )?(?:quantity|(?:number|count) of units|unit (?:quantity|count)|units)"
_CHARGE = r"(?:the )?rental (?:charge|cost|fee)"
_DEPOSIT = r"(?:the )?(?:(?:per-unit|per unit) )?(?:refundable )?(?:security )?deposit"
_REFUNDABLE = r"(?:the )?refundable (?:security )?deposit"
_TIMES = r"(?:\s*(?:\*|×)\s*| (?:times|multiplied by) )"
_END = r"[.!]?"
_FORMULAS = (
    re.compile(
        rf"(?:multiply {_RATE} by (?:{_DAY} (?:and(?: by)?|times|by) {_UNITS}"
        rf"|{_UNITS} (?:and(?: by)?|times|by) {_DAY})"
        rf" (?:to (?:obtain|get|calculate|compute|determine)|for) {_CHARGE}"
        rf"|{_CHARGE}(?: (?:is|equals) |\s*=\s*){_RATE}{_TIMES}"
        rf"(?:{_DAY}{_TIMES}{_UNITS}|{_UNITS}{_TIMES}{_DAY})){_END}"
    ),
    re.compile(
        rf"(?:multiply {_DEPOSIT} by {_UNITS}(?:, without multiplying it by {_DAY})?"
        rf"|{_REFUNDABLE}(?: (?:is|equals) |\s*=\s*){_DEPOSIT}{_TIMES}{_UNITS}){_END}"
    ),
    re.compile(
        rf"(?:the )?(?:amount due at pickup|pickup total|total (?:amount )?due at pickup|"
        rf"total amount payable at pickup)(?: (?:is|equals) |\s*=\s*)"
        rf"(?:{_CHARGE}(?: plus |\s*\+\s*){_REFUNDABLE}|"
        rf"{_REFUNDABLE}(?: plus |\s*\+\s*){_CHARGE}){_END}"
    ),
)


@dataclass(frozen=True)
class CatalogueQuote:
    response: ChatResponse
    evidence: tuple[Chunk, ...]
    tool_results: tuple[ToolResult, ...]


@dataclass(frozen=True)
class _Identity:
    document: Document
    column: str
    value: str
    chunk_id: str


@dataclass(frozen=True)
class PreparedCatalogueQuote:
    identity: _Identity
    days: int
    quantity: int
    pricing_columns: tuple[str, str, str]
    policies: tuple[Chunk, ...]

    def execute(self, registry: ToolRegistry) -> CatalogueQuote | None:
        identity = self.identity
        rate_column, deposit_column, currency = self.pricing_columns
        try:
            lookup = registry.run(
                "csv_lookup",
                {
                    "document_id": identity.document.id,
                    "column": identity.column,
                    "value": identity.value,
                },
            )
            if lookup.data["match_count"] != 1 or lookup.citations != (identity.chunk_id,):
                return None
            match = lookup.data["matches"][0]
            rate = _price(match[rate_column], currency)
            deposit = _price(match[deposit_column], currency)
            if rate is None or deposit is None:
                return None
            rental = f"{rate} * {self.days} * {self.quantity}"
            guarantee = f"{deposit} * {self.quantity}"
            calculation = registry.run(
                "calculator",
                {
                    "expression": f"rental_charge={rental}\nrefundable_deposit={guarantee}\npickup_total={rental} + {guarantee}",
                },
            )
        except ToolError:
            return None
        labels = ("Rental charge", "Refundable deposit", "Pickup total")
        answer = "\n".join(
            f"{label}: {currency.upper()} {Decimal(item['value']):,f}"
            for label, item in zip(labels, calculation.data["results"], strict=True)
        )
        row = next(chunk for chunk in registry.corpus.chunks if chunk.id == identity.chunk_id)
        evidence = (row, *self.policies)
        return CatalogueQuote(
            response=ChatResponse(
                status="answer",
                text=answer,
                citations=[*(chunk.id for chunk in evidence), *calculation.citations],
            ),
            evidence=evidence,
            tool_results=(lookup, calculation),
        )


def _identity(text: str, registry: ToolRegistry) -> tuple[_Identity, str] | None:
    if sum(map(len, registry.corpus.csv_rows.values())) > _MAX_ROWS:
        return None
    matches: dict[tuple[int, int], list[_Identity]] = {}
    for document in registry.corpus.documents:
        if document.kind != "csv":
            continue
        columns = _identity_columns(document.columns)
        for row in registry.corpus.csv_rows.get(document.id, ()):
            for column in columns:
                value = row.values[column].strip()
                if not value or len(value) > 100:
                    continue
                normalized = " ".join(unicodedata.normalize("NFKC", value).casefold().split())
                phrase = r"\s+".join(map(re.escape, normalized.split()))
                if len(normalized) <= 2 or normalized.isdecimal():
                    phrase = rf"(?:sku|item|code|model|product|id|identifier)\s+#?({phrase})"
                for match in re.finditer(rf"(?<![\w-]){phrase}(?![\w-])", text):
                    span = match.span(1) if match.lastindex else match.span()
                    ident = _Identity(document, column, value, row.chunk_id)
                    matches.setdefault(span, []).append(ident)
    spans = [
        (start, end)
        for start, end in matches
        if not any(
            outer != (start, end) and outer[0] <= start and end <= outer[1] for outer in matches
        )
    ]
    identities = {identity.chunk_id for span in spans for identity in matches[span]}
    if len(identities) != 1:
        return None
    last = len(text)
    identity = matches[spans[0]][0]
    for start, end in sorted(spans, reverse=True):
        if end > last:
            return None
        text = text[:start] + " __item__ " + text[end:]
        last = start
    return identity, text


def _count(
    text: str, patterns: tuple[re.Pattern[str], ...]
) -> tuple[int, set[tuple[int, int]]] | None:
    values = set()
    spans = set()
    for pattern in patterns:
        for match in pattern.finditer(text):
            raw = match[1]
            value = int(raw) if raw.isdecimal() else _COUNTS[raw.replace("-", " ")]
            if not 1 <= value <= _MAX_COUNT:
                return None
            values.add(value)
            spans.add(match.span())
    if len(values) != 1:
        return None
    return next(iter(values)), spans


def _counts(text: str) -> tuple[int, int, str | None] | None:
    days, quantity = _count(text, _DAYS), _count(text, _QUANTITY)
    if days is None or quantity is None:
        return None
    characters = list(text)
    for start, end in days[1] | quantity[1]:
        characters[start:end] = " " * (end - start)
    words = set(re.findall(r"\w+", "".join(characters)))
    currency = words & _CURRENCIES
    for symbol, options in _CURRENCY_SYMBOLS.items():
        if symbol in text:
            if currency and not currency <= options:
                return None
            if not currency:
                if len(options) != 1:
                    return None
                currency.update(options)
    if len(currency) > 1 or words.difference(_REQUEST_WORDS | _CURRENCIES):
        return None
    return days[0], quantity[0], next(iter(currency), None)


def _pricing_columns(document: Document, currency: str | None) -> tuple[str, str, str] | None:
    rates, deposits = [], []
    for column in document.columns:
        words = _words(column)
        codes = set(words) & _CURRENCIES
        if len(codes) != 1 or (currency is not None and currency not in codes):
            continue
        code = next(iter(codes))
        label = " ".join(word for word in words if word not in {code, "in"})
        if label in _RATE_FIELDS:
            rates.append((column, code))
        if label in _DEPOSIT_FIELDS:
            deposits.append((column, code))
    compatible = [
        (rate, deposit, code) for rate, code in rates for deposit, unit in deposits if code == unit
    ]
    return compatible[0] if len(compatible) == 1 else None


def rental_pricing_rules(corpus: Corpus) -> tuple[tuple[Chunk, str], ...]:
    """Return the source clauses for the charge, deposit and pickup total, in order."""
    policy_ids = {document.id for document in corpus.documents if document.kind != "csv"}
    by_policy: dict[str, dict[int, tuple[Chunk, str]]] = {}
    for chunk in corpus.chunks:
        if chunk.document_id not in policy_ids:
            continue
        found = by_policy.setdefault(chunk.document_id, {})
        for clause in re.split(r"(?<=[.!?])\s+|\n\s*\n|\n(?=\s*[-*+] )", chunk.text):
            exact = " ".join(unicodedata.normalize("NFKC", clause).casefold().split())
            exact = re.sub(r"^(?:[-*+] |[0-9]+\. )", "", exact)
            for index, pattern in enumerate(_FORMULAS):
                if index not in found and pattern.fullmatch(exact):
                    found[index] = chunk, clause.strip()
        if len(found) == len(_FORMULAS):
            return tuple(found[index] for index in range(len(_FORMULAS)))
    return ()


def _term_evidence(registry: ToolRegistry) -> tuple[Chunk, ...]:
    return tuple(dict.fromkeys(chunk for chunk, _ in rental_pricing_rules(registry.corpus)))


def _price(raw: str, currency: str) -> str | None:
    normalized = raw.strip().casefold()
    for symbol, codes in _CURRENCY_SYMBOLS.items():
        if normalized.startswith(symbol):
            if currency not in codes:
                return None
            normalized = normalized[len(symbol) :].strip()
            break
    code = currency + " "
    if normalized.startswith(code):
        normalized = normalized[len(code) :].strip()
    if normalized.endswith(" " + currency):
        normalized = normalized[: -len(currency)].strip()
    if len(normalized) > 32 or not _MONEY.fullmatch(normalized):
        return None
    amount = Decimal(normalized.replace(",", ""))
    return format(amount, "f") if amount <= 10**9 else None


def prepare_catalogue_quote(question: str, registry: ToolRegistry) -> PreparedCatalogueQuote | None:
    """Resolve a source-backed quote without running lookup or arithmetic."""
    if (
        not {"csv_lookup", "calculator"} <= registry.allowed
        or registry.corpus.source_policy is not None
        or len(question) > _MAX_REQUEST
    ):
        return None
    text = unicodedata.normalize("NFKC", question).casefold()
    if not _QUOTE_INTENT.search(text):
        return None
    subject = _identity(text, registry)
    if subject is None:
        return None
    identity, remaining = subject
    if not _QUOTE_INTENT.search(remaining) or _PAYMENT_ACTION.search(remaining):
        return None
    counts = _counts(remaining)
    if counts is None:
        return None
    days, quantity, requested_currency = counts
    columns = _pricing_columns(identity.document, requested_currency)
    policies = _term_evidence(registry)
    if columns is None or not policies:
        return None
    return PreparedCatalogueQuote(identity, days, quantity, columns, policies)


def try_catalogue_quote(question: str, registry: ToolRegistry) -> CatalogueQuote | None:
    """Quote one item with explicit duration and quantity when the policy supports it."""
    prepared = prepare_catalogue_quote(question, registry)
    return prepared.execute(registry) if prepared is not None else None
