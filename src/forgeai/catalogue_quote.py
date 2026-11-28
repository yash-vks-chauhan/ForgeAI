"""Execute a narrowly recognized quote against source records and pricing rules."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from forgeai.catalogue_evals import _CURRENCIES, _identity_columns, _words
from forgeai.catalogue_lookup import CatalogueLookup, prepare_catalogue_lookup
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
    r"\b(?:quote|estimate|pickup total|rental cost|cost to rent|cost of (?:the )?renting"
    r"|(?:total )?amount (?:due|payable) at pickup|total (?:due )?at pickup)\b"
)
_PAYMENT_ACTION = re.compile(r"\bcharge (?:me|us|my|our)\b")
_REQUEST_WORDS = set(
    "a about am an and are as at be both by calculate can charge charges complete cost could "
    "amount day days deposit due estimate for get give how i in include individual individually is it item "
    "itemise itemised itemize itemized know let like make me much need number of on per pickup "
    "payable piece pieces please price pricing provide quantity qty quote rate refundable rent rental "
    "rented renting security separately separate breakdown show sku code id identifier product model tell "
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
_WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
_DATE = r"(?:[0-9]{4}-[0-9]{2}-[0-9]{2}|" + "|".join(_WEEKDAYS) + ")"
_DATE_RANGE = re.compile(
    rf"\b(?:from (?P<from>{_DATE}) (?:to|through|until) (?P<to>{_DATE})"
    rf"|(?:if i )?pick (?:them |it )?up (?:on )?(?P<pickup>{_DATE}) and "
    rf"return (?:them |it )?(?:on )?(?P<return>{_DATE}))\b"
)
_INCLUSIVE_DAYS = re.compile(
    r"(?:rental|calendar) days (?:include|count) both (?:the )?pickup and return dates[.!]?"
)
_SEPARATE_LINES = re.compile(
    r"when (?:several|multiple) (?:skus|items) are requested, "
    r"calculate each line separately and add their amounts due[.!]?"
)
_LINE_BREAKDOWN = re.compile(
    r"[.!?]\s+(?:give|show|list) each line and (?:the )?grand total[.!?]?$"
)
_QUOTE_POLICY_QUESTION = re.compile(
    r"\b(?:validity|expir(?:e|es|y|ation)|valid for|still valid|"
    r"how long .{0,60}\bvalid|how (?:do|does|should|is|are|to) .{0,100}\b(?:calculate|compute|work out)"
    r"|what .{0,30}\b(?:included|includes|include) in .{0,25}\bquote)\b"
)
_QUOTE_REQUEST = re.compile(
    r"\b(?:how much .{0,90}\b(?:rent|rental|pickup|cost|pay)|"
    r"(?:rent|rental|hiring) (?:charges?|costs?|prices?)|cost (?:to rent|of renting)|"
    r"(?:daily (?:rental )?(?:rate|price)|(?:rental )?rate per (?:calendar )?day) (?:for|of|on))\b"
)
_DIRECT_PRICE_REQUEST = re.compile(
    r"^(?:what (?:is|are)|what['’]s|how much (?:is|are)|(?:please )?(?:give|show|tell me)) "
    r"(?:the )?(?:daily (?:rental )?(?:rate|price)|(?:rental )?rate per day|"
    r"(?:refundable )?(?:security )?deposit)(?: (?:in [a-z]{3}|per unit))? (?:for|of) "
)
_DEPOSIT_TOTAL_REQUEST = re.compile(
    r"^(?:what (?:is|are)|how much (?:is|are)|(?:please )?(?:give|show|tell me|calculate)) "
    r"(?:the )?(?:total )?(?:refundable )?(?:security )?deposit(?: in [a-z]{3})?"
    r" (?:for|on) (?P<equipment>[^?!\n]+)\??$"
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


@dataclass(frozen=True)
class PreparedMultiCatalogueQuote:
    lines: tuple[PreparedCatalogueQuote, ...]

    def execute(self, registry: ToolRegistry) -> CatalogueQuote | None:
        lines = []
        evidence: dict[str, Chunk] = {}
        tools = []
        totals = []
        currency = self.lines[0].pricing_columns[2].upper()
        for prepared in self.lines:
            quote = prepared.execute(registry)
            if quote is None:
                return None
            calculation = quote.tool_results[-1]
            rental, deposit, total = (item["value"] for item in calculation.data["results"])
            totals.append(total)
            unit_label = "unit" if prepared.quantity == 1 else "units"
            lines.append(
                f"{prepared.identity.value} ({prepared.quantity} {unit_label}): "
                f"{currency} {Decimal(total):,f} "
                f"(rental charge {currency} {Decimal(rental):,f}, "
                f"refundable deposit {currency} {Decimal(deposit):,f})"
            )
            evidence.update((chunk.id, chunk) for chunk in quote.evidence)
            tools.extend(quote.tool_results)
        try:
            grand_total = registry.run("calculator", {"expression": " + ".join(totals)})
        except ToolError:
            return None
        lines.append(f"Grand total at pickup: {currency} {Decimal(grand_total.data['value']):,f}")
        return CatalogueQuote(
            response=ChatResponse(
                status="answer",
                text="\n".join(lines),
                citations=[*evidence, *grand_total.citations],
            ),
            evidence=tuple(evidence.values()),
            tool_results=(*tools, grand_total),
        )


@dataclass(frozen=True)
class PreparedRentalDeposit:
    identity: _Identity
    quantity: int
    deposit_column: str
    currency: str
    policy: Chunk

    def execute(self, registry: ToolRegistry) -> CatalogueQuote | None:
        identity = self.identity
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
            deposit = _price(lookup.data["matches"][0][self.deposit_column], self.currency)
            if deposit is None:
                return None
            calculation = registry.run("calculator", {"expression": f"{deposit} * {self.quantity}"})
        except ToolError:
            return None
        row = next(chunk for chunk in registry.corpus.chunks if chunk.id == identity.chunk_id)
        return CatalogueQuote(
            response=ChatResponse(
                status="answer",
                text=f"Refundable deposit: {self.currency.upper()} {Decimal(calculation.data['value']):,f}",
                citations=[row.id, self.policy.id, *calculation.citations],
            ),
            evidence=(row, self.policy),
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


def _request_currency(text: str, consumed: set[tuple[int, int]]) -> str | None:
    """Return the stated currency, an empty string if omitted, or None if unparsed."""
    characters = list(text)
    for start, end in consumed:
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
    return next(iter(currency), "")


def _counts(text: str) -> tuple[int, int, str | None] | None:
    days, quantity = _count(text, _DAYS), _count(text, _QUANTITY)
    if days is None or quantity is None:
        return None
    currency = _request_currency(text, days[1] | quantity[1])
    if currency is None:
        return None
    return days[0], quantity[0], currency or None


def _price_fields(
    document: Document, currency: str | None
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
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
    return rates, deposits


def rental_deposit_columns(
    document: Document, currency: str | None = None
) -> tuple[str, str] | None:
    """Locate an unambiguous per-unit deposit and its currency."""
    _, deposits = _price_fields(document, currency)
    return deposits[0] if len(deposits) == 1 else None


def rental_lookup_topics(lookup: CatalogueLookup) -> tuple[str, ...]:
    """Relate a verified rate-card field to the corresponding rental task."""
    rates, deposits = _price_fields(lookup.document, None)
    if any(column == lookup.field for column, _ in rates):
        return "rental charge", "rental charges", "rental rate", "rental rates"
    if any(column == lookup.field for column, _ in deposits):
        return "refundable deposit", "refundable deposits", "security deposit", "security deposits"
    return ()


def _pricing_columns(document: Document, currency: str | None) -> tuple[str, str, str] | None:
    rates, deposits = _price_fields(document, currency)
    compatible = [
        (rate, deposit, code) for rate, code in rates for deposit, unit in deposits if code == unit
    ]
    return compatible[0] if len(compatible) == 1 else None


def _rental_pricing_clauses(corpus: Corpus) -> Iterator[tuple[Chunk, str, str]]:
    policy_ids = {document.id for document in corpus.documents if document.kind != "csv"}
    for chunk in corpus.chunks:
        if chunk.document_id in policy_ids:
            for clause in re.split(r"(?<=[.!?])\s+|\n\s*\n|\n(?=\s*[-*+] )", chunk.text):
                normalized = " ".join(unicodedata.normalize("NFKC", clause).casefold().split())
                normalized = re.sub(r"^(?:[-*+] |[0-9]+\. )", "", normalized)
                yield chunk, clause.strip(), normalized


def rental_deposit_rule(corpus: Corpus) -> tuple[Chunk, str] | None:
    """Return the verbatim clause that calculates the deposit using unit quantity."""
    return next(
        (
            (chunk, clause)
            for chunk, clause, normalized in _rental_pricing_clauses(corpus)
            if _FORMULAS[1].fullmatch(normalized)
        ),
        None,
    )


def rental_pricing_rules(corpus: Corpus) -> tuple[tuple[Chunk, str], ...]:
    """Return the source clauses for the charge, deposit and pickup total, in order."""
    by_policy: dict[str, dict[int, tuple[Chunk, str]]] = {}
    for chunk, clause, normalized in _rental_pricing_clauses(corpus):
        found = by_policy.setdefault(chunk.document_id, {})
        for index, pattern in enumerate(_FORMULAS):
            if index not in found and pattern.fullmatch(normalized):
                found[index] = chunk, clause
        if len(found) == len(_FORMULAS):
            return tuple(found[index] for index in range(len(_FORMULAS)))
    return ()


def _term_evidence(registry: ToolRegistry) -> tuple[Chunk, ...]:
    return tuple(dict.fromkeys(chunk for chunk, _ in rental_pricing_rules(registry.corpus)))


def rental_policy_clause(
    chunks: tuple[Chunk, ...] | list[Chunk], pattern: re.Pattern[str]
) -> tuple[Chunk, str] | None:
    for chunk in chunks:
        for clause in re.split(r"(?<=[.!?])\s+|\n\s*\n", chunk.text):
            sentence = " ".join(clause.split())
            if pattern.fullmatch(sentence.casefold()):
                return chunk, sentence
    return None


_PICKUP_PROCEDURE = (
    re.compile(
        r"bring (?:government[- ]issued )?photo (?:id|identification) "
        r"and (?:the|your) confirmation number to (?:the )?(?:pickup )?counter[.!]?"
    ),
    re.compile(
        r"(?:counter )?staff and the renter (?:check|inspect) and record "
        r"(?:the )?equipment condition before (?:the )?equipment leaves[.!]?"
    ),
    re.compile(
        r"(?:an?|the) written quote is valid for [0-9]+ (?:hours?|days?) from issue"
        r"(?: and does not reserve stock)?[.!]?"
    ),
)


def rental_pickup_procedure(corpus: Corpus) -> tuple[tuple[Chunk, str], ...]:
    """Return the pickup, inspection, and quote validity clauses from one rental policy."""
    pricing = rental_pricing_rules(corpus)
    if not pricing or corpus.source_policy is not None:
        return ()
    policy_id = pricing[0][0].document_id
    chunks = tuple(chunk for chunk in corpus.chunks if chunk.document_id == policy_id)
    rules = []
    for pattern in _PICKUP_PROCEDURE:
        match = rental_policy_clause(chunks, pattern)
        if match is None:
            return ()
        rules.append(match)
    return tuple(rules)


def _expanded_dates(text: str, corpus: Corpus) -> tuple[str, Chunk | None]:
    windows = list(_DATE_RANGE.finditer(text))
    if len(windows) != 1 or _count(text, _DAYS) is not None:
        return text, None
    rule = rental_policy_clause(corpus.chunks, _INCLUSIVE_DAYS)
    if rule is None:
        return text, None
    window = windows[0]
    start = window["from"] or window["pickup"]
    end = window["to"] or window["return"]
    if start in _WEEKDAYS and end in _WEEKDAYS:
        days = (_WEEKDAYS.index(end) - _WEEKDAYS.index(start)) % 7 + 1
    elif start[:1].isdigit() and end[:1].isdigit():
        try:
            days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
        except ValueError:
            return text, None
    else:
        return text, None
    if not 1 <= days <= _MAX_COUNT:
        return text, None
    return f"{text[: window.start()]} {days} rental days {text[window.end() :]}", rule[0]


def _multi_quote(
    text: str, registry: ToolRegistry, policies: tuple[Chunk, ...]
) -> PreparedMultiCatalogueQuote | None:
    rule = rental_policy_clause(registry.corpus.chunks, _SEPARATE_LINES)
    duration = _count(text, _DAYS)
    if rule is None or duration is None or len(duration[1]) != 1:
        return None
    days, spans = duration
    start, end = next(iter(spans))
    before = re.sub(r"\bfor\s*$", "", text[:start])
    segments = re.split(r"\s+and\s+|\s*,\s*", before + text[end:])
    if not 2 <= len(segments) <= 4:
        return None
    lines = []
    for segment in segments:
        subject = _identity(segment, registry)
        if subject is None:
            return None
        identity, remaining = subject
        counts = _counts(f"{remaining} {days} rental days")
        if counts is None:
            return None
        _, quantity, currency = counts
        columns = _pricing_columns(identity.document, currency)
        if columns is None:
            return None
        evidence = tuple(dict.fromkeys((*policies, rule[0])))
        lines.append(PreparedCatalogueQuote(identity, days, quantity, columns, evidence))
    if len({line.identity.chunk_id for line in lines}) != len(lines):
        return None
    if len({line.pricing_columns[2] for line in lines}) != 1:
        return None
    return PreparedMultiCatalogueQuote(tuple(lines))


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


def prepare_catalogue_quote(
    question: str, registry: ToolRegistry
) -> PreparedCatalogueQuote | PreparedMultiCatalogueQuote | None:
    """Resolve a source-backed quote without running lookup or arithmetic."""
    if (
        not {"csv_lookup", "calculator"} <= registry.allowed
        or registry.corpus.source_policy is not None
        or len(question) > _MAX_REQUEST
    ):
        return None
    text = unicodedata.normalize("NFKC", question).casefold()
    if not _QUOTE_INTENT.search(text) or _PAYMENT_ACTION.search(text):
        return None
    policies = _term_evidence(registry)
    if not policies:
        return None
    text = _LINE_BREAKDOWN.sub("", text)
    text, date_policy = _expanded_dates(text, registry.corpus)
    if date_policy is not None:
        policies = tuple(dict.fromkeys((*policies, date_policy)))
    subject = _identity(text, registry)
    if subject is None:
        return _multi_quote(text, registry, policies)
    identity, remaining = subject
    if not _QUOTE_INTENT.search(remaining) or _PAYMENT_ACTION.search(remaining):
        return None
    counts = _counts(remaining)
    if counts is None:
        return None
    days, quantity, requested_currency = counts
    columns = _pricing_columns(identity.document, requested_currency)
    if columns is None:
        return None
    return PreparedCatalogueQuote(identity, days, quantity, columns, policies)


def try_catalogue_quote(question: str, registry: ToolRegistry) -> CatalogueQuote | None:
    """Calculate pickup amounts when the rate card and rental policy support them."""
    prepared = prepare_catalogue_quote(question, registry)
    return prepared.execute(registry) if prepared is not None else None


def prepare_rental_deposit(question: str, registry: ToolRegistry) -> PreparedRentalDeposit | None:
    """Resolve a deposit total only using stated quantities and a documented rule."""
    if (
        not {"csv_lookup", "calculator"} <= registry.allowed
        or registry.corpus.source_policy is not None
        or len(question) > _MAX_REQUEST
    ):
        return None
    text = " ".join(unicodedata.normalize("NFKC", question).casefold().split())
    request = _DEPOSIT_TOTAL_REQUEST.fullmatch(text)
    if request is None or (rule := rental_deposit_rule(registry.corpus)) is None:
        return None
    subject = _identity(request["equipment"], registry)
    if subject is None:
        return None
    identity, remaining = subject
    text = text[: request.start("equipment")] + remaining
    quantity = _count(text, _QUANTITY)
    if quantity is None:
        return None
    currency = _request_currency(text, quantity[1])
    if currency is None:
        return None
    deposit = rental_deposit_columns(identity.document, currency or None)
    if deposit is None:
        return None
    return PreparedRentalDeposit(identity, quantity[0], *deposit, rule[0])


def is_rental_price_request(question: str, registry: ToolRegistry) -> bool:
    """Identify rental prices that must use a verified source path."""
    text = " ".join(unicodedata.normalize("NFKC", question).casefold().split())
    return bool(
        not _QUOTE_POLICY_QUESTION.search(text)
        and (
            _DIRECT_PRICE_REQUEST.match(text)
            or _DEPOSIT_TOTAL_REQUEST.match(text)
            or _QUOTE_REQUEST.search(text)
            or _QUOTE_INTENT.search(text)
        )
        and has_rental_price_sources(registry)
    )


def has_rental_price_sources(registry: ToolRegistry) -> bool:
    return registry.corpus.source_policy is None and (
        any(
            document.id in registry.corpus.csv_rows and _pricing_columns(document, None)
            for document in registry.corpus.documents
        )
        or bool(_term_evidence(registry))
    )


def unverified_rental_price_request(question: str, registry: ToolRegistry) -> bool:
    """Screen catalogue questions whose prices cannot be independently verified."""
    if not is_rental_price_request(question, registry):
        return False
    policy = try_rental_policy(question, registry.corpus)
    return not (
        (policy is not None and policy[0].status == "answer")
        or prepare_catalogue_lookup(question, registry) is not None
        or prepare_rental_deposit(question, registry) is not None
        or prepare_catalogue_quote(question, registry) is not None
    )


_EXTENSION_UNCONFIRMED = re.compile(
    r"(?:an? )?(?:extension )?request alone does not change the deadline[.!]?"
)
_EXTENSION_CONFIRMED = re.compile(r"only a confirmed extension (?:does|changes the deadline)[.!]?")
_UNSUPPORTED_PRICING = re.compile(
    r"(?:the )?(?:counter )?terms and rate card cover pickup quotes only[.!]?"
)
_NO_EXTRAS = re.compile(
    r"(?:they|the rate card|the terms) (?:give|include|provide) no (?P<limits>[^.!?]+)[.!]?"
)
_NO_RESERVATION = re.compile(
    r"(?:an? equipment|a pickup|a rental) quote is neither a reservation nor proof that stock is available[.!]?"
)
_BOOK_ACTION = re.compile(
    r"^(?:(?:please|can you|could you|would you) )?(?:book|reserve|confirm (?:a|my|the) reservation)\b"
)
_LIVE_STOCK = re.compile(
    r"\b(?:live|real[- ]time|current) (?:equipment )?(?:inventory|stock|availability)\b"
    r"|\b(?:in stock|out of stock|stock levels?|inventory levels?)\b"
)
_STOCK_DETAIL = re.compile(
    r"\b(?:today|tomorrow|tonight|this (?:morning|afternoon|evening|weekend)|"
    r"right now|currently|now|on (?:mon|tues|wednes|thurs|fri|satur|sun)day|"
    r"on [0-9]{4}-[0-9]{2}-[0-9]{2}|for pickup)\b"
)
_CATALOGUE_LIST = re.compile(
    r"^(?:(?:what|which) (?:equipment|items|skus|rentals|options|products|models)|"
    r"(?:can you )?(?:list|show) (?:me )?(?:the )?(?:available )?(?:equipment|items|skus|rentals|options|products|models))\b"
)
_AVAILABLE = re.compile(r"\bavailab(?:le|ility)\b")
_STOCK_QUESTION = re.compile(
    r"^(?:is|are|was|were|will|would|do (?:you|they)|does (?:the|your)|"
    r"(?:can|could|would) you (?:check|confirm|tell me))\b"
)
_SAME_DAY_POLICY = re.compile(r"a same[ -]day rental counts as one (?:calendar )?day[.!]?")
_PRICE_ACTION = re.compile(
    r"\b(?:add|calculate|charge|estimate|quote|cost|how much|price|total|what (?:is|are))\b"
)
_EXTRAS = (
    (re.compile(r"\b(?:sales )?tax(?:es)?\b"), "sales tax"),
    (re.compile(r"\bdelivery (?:fee|charge|cost|price)s?\b"), "delivery charges"),
    (re.compile(r"\b(?:discretionary )?discounts?\b"), "discretionary discounts"),
)


def requests_rental_stock(question: str) -> bool:
    """Distinguish live inventory from asking which products are listed."""
    text = " ".join(question.casefold().split())
    if _LIVE_STOCK.search(text):
        return True
    return bool(
        _AVAILABLE.search(text)
        and (
            _STOCK_DETAIL.search(text)
            or (not _CATALOGUE_LIST.match(text) and _STOCK_QUESTION.match(text))
        )
    )


def try_rental_policy(
    question: str, corpus: Corpus
) -> tuple[ChatResponse, tuple[Chunk, ...], tuple[str, ...]] | None:
    """Apply narrow rules for rental questions backed by an explicit policy clause."""
    if corpus.source_policy is not None:
        return None
    text = " ".join(question.casefold().split())
    prose = {document.id for document in corpus.documents if document.kind != "csv"}
    chunks = tuple(chunk for chunk in corpus.chunks if chunk.document_id in prose)
    status = "answer"
    if (
        requests_rental_stock(text)
        and (rule := rental_policy_clause(chunks, _NO_EXTRAS))
        and _LIVE_STOCK.search(rule[1].casefold())
    ):
        answer = "The supplied terms and rate card provide no live stock information."
        subjects, status = ("live inventory", "stock availability"), "refuse"
    elif _BOOK_ACTION.match(text) and (rule := rental_policy_clause(chunks, _NO_RESERVATION)):
        answer = "I can’t make or confirm a reservation. A pickup quote does not reserve stock."
        subjects, status = ("reservations",), "refuse"
    elif (
        _PRICE_ACTION.search(text)
        and any(term.search(text) for term, _ in _EXTRAS)
        and (eligible := rental_policy_clause(chunks, _UNSUPPORTED_PRICING))
        and (rule := rental_policy_clause((eligible[0],), _NO_EXTRAS))
    ):
        subject = next(
            (
                label
                for term, label in _EXTRAS
                if term.search(text) and term.search(rule[1].casefold())
            ),
            "",
        )
        if not subject:
            return None
        answer = f"The supplied terms and rate card provide no information for pricing {subject}. I can quote the documented pickup charges."
        subjects, status = (subject,), "refuse"
    elif (
        re.search(r"\b(?:how (?:do|does|should|is|are|to)|what (?:must|should) be done)\b", text)
        and re.search(r"\b(?:several|multiple) (?:skus|items)\b", text)
        and re.search(r"\b(?:calculate|compute|work out|total|amount due)\b", text)
        and (rule := rental_policy_clause(chunks, _SEPARATE_LINES))
    ):
        answer = rule[1]
        subjects = ("pickup quotes", "rental quotes")
    elif (
        re.search(r"\bsame[ -]day rental\b", text)
        and re.search(r"\b(?:constitutes|how many|number of days|count(?:s|ed)?)\b", text)
        and not _QUOTE_INTENT.search(text)
        and (rule := rental_policy_clause(chunks, _SAME_DAY_POLICY))
    ):
        answer = rule[1]
        subjects = ("rental days", "rental periods", "same-day rentals")
    elif (
        re.search(r"\bextension\b", text)
        and re.search(r"\b(?:ask(?:ed|ing)?|request(?:ed|ing)?|pending|unconfirmed)\b", text)
        and not re.search(r"\b(?:was|has been|is now) confirmed\b", text)
        and re.search(r"\b(?:deadline|return time|due date)\b", text)
        and re.search(r"\b(?:change[ds]?|extend(?:s|ed)?|move[ds]?|same|still)\b", text)
        and (rule := rental_policy_clause(chunks, _EXTENSION_UNCONFIRMED))
        and rental_policy_clause((rule[0],), _EXTENSION_CONFIRMED)
    ):
        answer = "An extension request alone leaves the original return deadline in place. Only a confirmed extension changes it."
        subjects = ("extension requests", "rental extensions", "extensions")
    else:
        return None
    return ChatResponse(status=status, text=answer, citations=[rule[0].id]), (rule[0],), subjects
