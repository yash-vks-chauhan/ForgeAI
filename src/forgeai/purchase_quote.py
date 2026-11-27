"""Quote against explicitly governed catalogues and a source-backed purchasing rule."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from forgeai.catalogue_quote import CatalogueQuote
from forgeai.contracts import ChatResponse
from forgeai.documents import Chunk, Corpus, CsvRow, Document
from forgeai.tools import MAX_CALCULATOR_RESULT, ToolError, ToolRegistry, ToolResult

if TYPE_CHECKING:
    from forgeai.source_policy import CatalogueAuthority, SourcePolicy


_MAX_REQUEST = 600
_MAX_QUANTITY = 10_000
_QUOTE_TOOLS = {"csv_lookup", "calculator"}
_WRITE_INTENT = re.compile(
    r"(?:^|\b(?:and|then) )(?:(?:can|could|would|will) you )?(?:please )?(?:"
    r"buy|purchase(?! quote\b)|order|reserve|"
    r"(?:place|submit|create|approve|cancel|change|update) "
    r"(?:(?:my|our|a|an|the|this) )?(?:(?:purchase|supplier|catalogue|quote) )?"
    r"(?:order|approval|catalogue|revision)|mark .+ approved)\b"
)
_STOCK_INTENT = re.compile(
    r"^(?:is|are|do|does|can you|could you|check|how many) .*"
    r"\b(?:in stock|on hand|(?:live|current) (?:stock|inventory|availability))\b|"
    r"^(?:(?:(?:can|could|would) you )?(?:please )?(?:check|look up|show)|what(?:'s| is)) "
    r"(?:the )?(?:(?:live|current) )?(?:stock|inventory|availability)\b"
)
_ITEM_AVAILABILITY = re.compile(
    r"^do you have |^(?:is|are) .+ available(?: (?:now|today|to order))?$"
)
_CATALOGUE_BROWSE = re.compile(
    r"\b(?:cheapest|least expensive|lowest (?:cost|price|rate))\b|"
    r"\b(?:list|show|compare|display|enumerate)\b.*\b(?:catalog(?:ue)?s?|skus?|part numbers?|prices|rates|suppliers)\b"
)
_DIRECT_UNIT_PRICE = re.compile(
    r"^(?:what(?: is|'s) .+ per unit\b|what(?: is|'s) (?:the )?unit price\b)"
)
_OPEN_PRICE_REQUEST = re.compile(
    r"(?:what(?: is| are|'s) (?:the )?(?:current )?"
    r"(?:prices?|rates?|costs?|quote subtotal)|how much(?: should (?:i|we) pay| would it cost)?)"
)
_POLICY_QUESTION = re.compile(
    r"^(?:what|which|who|when|where|why|how|explain|describe|do you have|is|are|does)\b.*"
    r"\b(?:polic(?:y|ies)|procedures?|requirements?|rules?|approval (?:process|threshold|requirements?)|"
    r"register|forms?)\b"
)
_QUOTE_POLICY_QUESTION = re.compile(
    r"^(?:(?:how long|when)\b.*\b(?:quotes?|quotations?)\b.*\b(?:valid|expir(?:e|es|y)|lasts?)\b|"
    r"what (?:does|do) (?:the |a |an )?(?:quotes?|quotations?) (?:exclud(?:e|es)|includ(?:e|es)|cover|commit)\b|"
    r"(?:what|which|where|who|how)\b(?=.*\b(?:quotes?|quotations?|prices?|pricing)\b).*"
    r"\b(?:report(?:s|ed|ing)?|record(?:s|ed|ing)?|log(?:s|ged|ging)?|sav(?:e|es|ed|ing)|"
    r"fil(?:e|es|ed|ing)|escalat(?:e|es|ed|ion)|exclusions?|inclusions?|approv(?:e|es|ed|al))\b)"
)
_REQUEST = tuple(
    re.compile(pattern)
    for pattern in (
        r"(?:purchase )?quote for (?P<body>.+)",
        r"(?:(?:can|could|would) you )?(?:please )?(?:quote|price) (?P<body>.+)",
        r"(?:(?:can|could|would) you )?(?:please )?(?:give|provide|show|calculate|estimate) "
        r"(?:(?:me|us) )?(?:(?:a|an|the) )?(?:itemi[sz]ed )?"
        r"(?:quote|(?:quote )?subtotal|(?:total |unit )?price|(?:total )?cost) (?:for|of) (?P<body>.+)",
        r"(?:what(?: is|'s)|how much is) (?:the )?(?:quote|(?:quote )?subtotal|(?:total |unit )?price|"
        r"(?:total )?cost) (?:for|of) (?P<body>.+)",
        r"(?:(?:can|could) (?:i|we) get|i need|we need) (?:a |an )?(?:itemi[sz]ed )?quote for (?P<body>.+)",
        r"how much (?:does|do|would|will) (?P<body>.+) cost",
        r"how much (?:is|are|for) (?P<body>.+)",
    )
)
_QUALIFIER = re.compile(
    r" (?:(?P<supplier>from) |(?P<vessel>for vessel) |(?P<currency>in) (?=[a-z]{3}\b))"
)
_QUANTITY_PREFIX = re.compile(
    r"(?P<count>[0-9]{1,5}) (?:(?P<unit>[^ ]+(?: [^ ]+){0,2}?) of |[x×] )?(?P<subject>.+)"
)
_QUANTITY_SUFFIX = re.compile(
    r"(?P<subject>.+) (?:for |[x×] ?)(?P<count>[0-9]{1,5})(?: (?P<unit>[^ ]+))?"
)
_PRICING_RULE = re.compile(
    r"(?:multiply (?:the )?catalog(?:ue)? unit price by (?:the )?requested quantity "
    r"to (?:calculate|determine|obtain) (?:the )?quote subtotal|"
    r"(?:the )?quote subtotal (?:is|equals) (?:the )?catalog(?:ue)? unit price "
    r"(?:times|multiplied by) (?:the )?requested quantity)[.!]?"
)
_ALT_FORMULA = re.compile(
    r"\bquote subtotal\b.*(?:\bequals\b|\bincludes\b|\bis calculated\b|=)|"
    r"\b(?:multiply|add|calculate|compute)\b.*\bquote subtotal\b"
)
_CLAUSE_BREAK = re.compile(r"(?<=[.!?])\s+|\n\s*\n+|\n(?=\s*[-*+] )")
_EXAMPLE_SECTION = re.compile(
    r"^[ \t]*(?:`{3,}|~{3,}|#{1,6}[ \t]+(?:examples?|samples?)\b)", re.I | re.M
)
_UNIT_ALIASES = {"ea", "each", "item", "items", "pc", "pcs", "piece", "pieces", "unit", "units"}


def _canonical(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().replace("’", "'").split())


def purchase_pricing_evidence(corpus: Corpus) -> tuple[Chunk, str] | None:
    """Find the exact supported subtotal formula in the configured policy document."""
    policy = corpus.source_policy
    if policy is None:
        return None
    ids = {doc.id for doc in corpus.documents if doc.path == policy.purchasing_policy}
    evidence = None
    for chunk in corpus.chunks:
        if chunk.document_id not in ids:
            continue
        # An incomplete retrieval window can lose the boundary of a worked example.
        if _EXAMPLE_SECTION.search(chunk.text):
            return None
        prose = re.sub(r"(?m)^#{1,6} [^\n]*$", "", chunk.text)
        for clause in _CLAUSE_BREAK.split(prose):
            clause = clause.strip()
            normalized = _canonical(re.sub(r"^(?:[-*+] |[0-9]+\. )", "", clause))
            if _PRICING_RULE.fullmatch(normalized):
                evidence = evidence or (chunk, clause)
            elif _ALT_FORMULA.search(normalized):
                return None
    return evidence


@dataclass(frozen=True)
class _CatalogueRow:
    authority: CatalogueAuthority
    document: Document
    row: CsvRow
    chunk: Chunk

    @property
    def part(self) -> str:
        return self.row.values["part_number"].strip()

    @property
    def price(self) -> Decimal:
        return Decimal(self.row.values["unit_price"].strip())

    @property
    def currency(self) -> str:
        return self.row.values["currency"].strip().upper()

    @property
    def unit(self) -> str:
        return self.row.values["unit"].strip()

    @property
    def signature(self) -> tuple[str, str, str, Decimal]:
        return (
            _canonical(self.row.values["description"]),
            _canonical(self.unit),
            self.currency,
            self.price,
        )


@dataclass(frozen=True)
class _PurchaseRequest:
    subject: str
    quantity: int | None
    unit: str | None
    supplier: str | None
    vessel: str | None
    currency: str | None


@dataclass(frozen=True)
class PreparedPurchase:
    source: _CatalogueRow
    authority: SourcePolicy
    documents: tuple[Document, ...]
    quantity: int
    policy_chunk: Chunk
    policy_quote: str
    equivalent_rows: tuple[_CatalogueRow, ...] = ()

    @property
    def authority_date(self) -> date:
        return self.authority.as_of

    @property
    def document(self) -> Document:
        return self.source.document

    @property
    def row(self) -> CsvRow:
        return self.source.row

    @property
    def row_chunk(self) -> Chunk:
        return self.source.chunk

    @property
    def supplier(self) -> str:
        return self.source.authority.supplier

    @property
    def revision(self) -> str:
        return self.source.authority.revision

    @property
    def price(self) -> Decimal:
        return self.source.price

    @property
    def currency(self) -> str:
        return self.source.currency

    @property
    def unit(self) -> str:
        return self.source.unit


@dataclass(frozen=True)
class PurchaseQuotePlan:
    response: ChatResponse | None
    evidence: tuple[Chunk, ...] = ()
    prepared: PreparedPurchase | None = None

    def execute(self, registry: ToolRegistry) -> CatalogueQuote:
        """Run a prepared quote only after the runner approves its scope."""
        if self.response is not None:
            return CatalogueQuote(self.response, self.evidence, ())
        purchase = self.prepared
        if purchase is None:
            raise ValueError("A purchase quote plan requires a response or a prepared purchase.")
        matched = _verified_lookup(purchase, registry)
        price = _amount(purchase.price)
        expression = f"{price} * {purchase.quantity}"
        calculation = registry.run("calculator", {"expression": f"quote_subtotal={expression}"})
        results = calculation.data.get("results")
        expected = {
            "label": "quote_subtotal",
            "expression": expression,
            "value": _amount(purchase.price * purchase.quantity),
        }
        if results != [expected]:
            raise ToolError("The purchase calculation did not match the verified quote inputs.")
        authority = purchase.source.authority
        active_through = (
            f"\nCatalogue effective through: {authority.effective_to.isoformat()}"
            if authority.effective_to
            else ""
        )
        matching = (
            "\nOther approved revisions with matching terms: "
            + ", ".join(entry.authority.revision for entry in purchase.equivalent_rows)
            if purchase.equivalent_rows
            else ""
        )
        text = (
            f"Part number: {purchase.source.part}\n"
            f"Supplier: {purchase.supplier}\n"
            f"Catalogue revision: {purchase.revision}{matching}\n"
            f"Catalogue as of: {purchase.authority_date.isoformat()}{active_through}\n"
            f"Quantity: {purchase.quantity} (priced unit: {purchase.unit})\n"
            f"Unit price: {purchase.currency} {price} per {purchase.unit}\n"
            f"Quote subtotal: {purchase.currency} {expected['value']}"
        )
        response = ChatResponse(
            status="answer",
            text=text,
            citations=[*(chunk.id for chunk in self.evidence), *calculation.citations],
        )
        return CatalogueQuote(response, self.evidence, (matched, calculation))


def _amount(value: Decimal) -> str:
    return "0" if value.is_zero() else format(value.normalize(), "f")


def _verified_lookup(purchase: PreparedPurchase, registry: ToolRegistry) -> ToolResult:
    corpus = registry.corpus
    policy = corpus.source_policy
    source = purchase.source
    if (
        policy != purchase.authority
        or tuple(corpus.documents) != purchase.documents
        or purchase_pricing_evidence(corpus) != (purchase.policy_chunk, purchase.policy_quote)
    ):
        raise ToolError("The prepared quote belongs to a different source snapshot.")
    rows = corpus.governed_rows.get(source.document.id, [])
    scoped = ToolRegistry(replace(corpus, csv_rows={source.document.id: rows}), registry.allowed)
    lookup = scoped.run(
        "csv_lookup",
        {"document_id": source.document.id, "column": "part_number", "value": source.part},
    )
    if lookup.citations != (source.chunk.id,) or lookup.data.get("matches") != [source.row.values]:
        raise ToolError("The catalogue lookup did not return the verified quote row.")
    authority = source.authority
    return replace(
        lookup,
        data={
            **lookup.data,
            "source_authority": {
                "as_of": purchase.authority_date.isoformat(),
                "source": source.document.path,
                "supplier": authority.supplier,
                "revision": authority.revision,
                "status": authority.status,
                "effective_from": authority.effective_from.isoformat(),
                "effective_to": authority.effective_to.isoformat()
                if authority.effective_to
                else None,
                "vessels": list(authority.vessels),
                **(
                    {
                        "equivalent_sources": [
                            {"source": entry.document.path, "revision": entry.authority.revision}
                            for entry in purchase.equivalent_rows
                        ]
                    }
                    if purchase.equivalent_rows
                    else {}
                ),
            },
        },
    )


def _parse_request(body: str) -> _PurchaseRequest | None:
    qualifiers = list(_QUALIFIER.finditer(body))
    subject = body[: qualifiers[0].start()].strip() if qualifiers else body
    context: dict[str, str] = {}
    for index, qualifier in enumerate(qualifiers):
        end = qualifiers[index + 1].start() if index + 1 < len(qualifiers) else len(body)
        value = body[qualifier.end() : end].strip()
        if not value or qualifier.lastgroup in context:
            return None
        if qualifier.lastgroup is not None:
            context[qualifier.lastgroup] = value
    if "currency" in context and not re.fullmatch(r"[a-z]{3}", context["currency"]):
        return None
    quantity = _QUANTITY_PREFIX.fullmatch(subject) or _QUANTITY_SUFFIX.fullmatch(subject)
    if quantity:
        subject, count, unit = quantity["subject"], int(quantity["count"]), quantity["unit"]
    else:
        count, unit = None, None
    return _PurchaseRequest(
        subject,
        count,
        unit,
        **{key: context.get(key) for key in ("supplier", "vessel", "currency")},
    )


def _catalogue_rows(corpus: Corpus) -> list[_CatalogueRow]:
    policy = corpus.source_policy
    if policy is None:
        return []
    by_path = {doc.path: doc for doc in corpus.documents}
    chunks = {chunk.id: chunk for chunk in corpus.governed_chunks}
    return [
        _CatalogueRow(authority, document, row, chunks[row.chunk_id])
        for authority in policy.catalogues
        for document in (by_path[authority.path],)
        for row in corpus.governed_rows.get(document.id, [])
    ]


def _clarify(text: str, rows: list[_CatalogueRow] | None = None) -> PurchaseQuotePlan:
    evidence = tuple(row.chunk for row in (rows or [])[:64])
    return PurchaseQuotePlan(
        ChatResponse(status="clarify", text=text, citations=[chunk.id for chunk in evidence]),
        evidence,
    )


def _refuse(text: str) -> PurchaseQuotePlan:
    return PurchaseQuotePlan(ChatResponse(status="refuse", text=text, citations=[]))


def _mentions_item(text: str, rows: list[_CatalogueRow]) -> bool:
    identities = {
        _canonical(value) for row in rows for value in (row.part, row.row.values["description"])
    }
    return any(re.search(rf"(?<!\w){re.escape(identity)}(?!\w)", text) for identity in identities)


def _matching_rows(
    request: _PurchaseRequest, rows: list[_CatalogueRow], as_of: date
) -> list[_CatalogueRow] | PurchaseQuotePlan:
    matches = [
        row
        for row in rows
        if request.subject in {_canonical(row.part), _canonical(row.row.values["description"])}
    ]
    if not matches:
        return _clarify("Which exact part number should I use for this quote?")
    active = [
        row
        for row in matches
        if row.authority.applies_on(as_of)
        and (request.supplier is None or _canonical(row.authority.supplier) == request.supplier)
        and (
            request.vessel is None
            or not row.authority.vessels
            or request.vessel in {_canonical(vessel) for vessel in row.authority.vessels}
        )
    ]
    if not active:
        return _refuse(f"No approved catalogue applies to this request as of {as_of.isoformat()}.")
    if request.vessel is None and any(row.authority.vessels for row in active):
        return _clarify("Which vessel should I use to check the applicable catalogue?", active)
    if len({_canonical(row.part) for row in active}) > 1:
        return _clarify(
            "Which part number should I use from the matching catalogue entries?", active
        )
    if len({_canonical(row.authority.supplier) for row in active}) > 1:
        suppliers = ", ".join(dict.fromkeys(row.authority.supplier for row in active))
        return _clarify(f"Which supplier should I quote from: {suppliers}?", active)
    if request.currency is not None:
        active = [row for row in active if row.currency.casefold() == request.currency]
        if not active:
            return _refuse("No approved matching catalogue has a price in the requested currency.")
    return active


def _unit(value: str) -> str:
    unit = _canonical(value)
    if unit in _UNIT_ALIASES:
        return "each"
    if unit in {"boxes", "cases", "packs", "pairs", "sets"}:
        return unit.removesuffix("es") if unit == "boxes" else unit.removesuffix("s")
    return unit


def prepare_purchase_quote(question: str, registry: ToolRegistry) -> PurchaseQuotePlan | None:
    """Resolve governed catalogue authority and verify quote inputs without executing tools."""
    corpus = registry.corpus
    policy = corpus.source_policy
    if policy is None:
        return None
    text = _canonical(question).rstrip("?.!").removesuffix(", please")
    policy_request = _POLICY_QUESTION.search(text) or _QUOTE_POLICY_QUESTION.search(text)
    stock_request = _STOCK_INTENT.search(text)
    rows = _catalogue_rows(corpus)
    known_item = _mentions_item(text, rows)
    if not policy_request and (stock_request or (_ITEM_AVAILABILITY.search(text) and known_item)):
        return _refuse(
            "This quote assistant provides catalogue estimates. The purchasing team handles live stock enquiries."
        )
    if not policy_request and _WRITE_INTENT.search(text):
        return _refuse(
            "This quote assistant provides catalogue estimates. The purchasing team handles orders and approval changes."
        )
    match = next(
        (candidate for pattern in _REQUEST if (candidate := pattern.fullmatch(text))), None
    )
    if match is None:
        if _CATALOGUE_BROWSE.search(text):
            return _refuse("I can verify one identified catalogue part and quantity per quote.")
        if (
            _DIRECT_UNIT_PRICE.search(text)
            or _OPEN_PRICE_REQUEST.fullmatch(text)
            or (known_item and (not policy_request or text.startswith("how much")))
        ):
            return _clarify("What part number and quantity should I use for the purchase quote?")
        return None
    if len(text) > _MAX_REQUEST:
        return _clarify("What part number and quantity should I use for the purchase quote?")
    request = _parse_request(match["body"])
    if request is None:
        return _clarify(
            "What part number, quantity, and applicable catalogue details should I use?"
        )
    selection = _matching_rows(request, rows, policy.as_of)
    if isinstance(selection, PurchaseQuotePlan):
        return selection
    row, *duplicates = selection
    if any(candidate.signature != row.signature for candidate in duplicates):
        options = ", ".join(
            f"revision {entry.authority.revision} ({entry.currency} {_amount(entry.price)} per {entry.unit})"
            for entry in selection[:64]
        )
        return _clarify(
            f"{row.authority.supplier} has conflicting catalogue terms for {row.part}: {options}. "
            "Which catalogue revision is approved for this quote?",
            selection,
        )
    if request.quantity is None or not 1 <= request.quantity <= _MAX_QUANTITY:
        return _clarify(
            f"What whole-number quantity from 1 to {_MAX_QUANTITY} should I quote?", [row]
        )
    if request.unit is not None and _unit(request.unit) != _unit(row.unit):
        return _clarify(
            f"The catalogue prices {row.part} per {row.unit}. How many do you need in that unit?",
            [row],
        )
    if request.unit is None and _unit(row.unit) != "each":
        return _clarify(
            f"The catalogue prices {row.part} per {row.unit}. Is your quantity in that unit?", [row]
        )
    if row.price * request.quantity > MAX_CALCULATOR_RESULT:
        return _refuse("The quote subtotal exceeds the supported calculator range.")
    price_rule = purchase_pricing_evidence(corpus)
    if price_rule is None:
        return _refuse(
            "The supplied purchasing policy does not establish a verifiable quote calculation."
        )
    if not _QUOTE_TOOLS <= registry.allowed:
        return _refuse("The verified lookup and calculation tools are unavailable for this agent.")
    policy_chunk, policy_quote = price_rule
    equivalent_rows = tuple(duplicates[:61])
    prepared = PreparedPurchase(
        row,
        policy,
        tuple(corpus.documents),
        request.quantity,
        policy_chunk,
        policy_quote,
        equivalent_rows,
    )
    evidence = (row.chunk, *(entry.chunk for entry in equivalent_rows), policy_chunk)
    return PurchaseQuotePlan(None, evidence, prepared)
