"""Recover documented return locations and late fees during intake."""

import re
from collections import defaultdict

from forgeai.documents import Chunk, Corpus, find_exact_excerpt
from forgeai.policy_deadlines import _clauses, _policy_sections

_ITEM = r"(?:books?|(?:activity )?kits?)"
_ITEMS = rf"{_ITEM}(?: (?:and|or) {_ITEM})?"
_METHODS = re.compile(
    rf"(?:returns?|return (?:methods?|locations?|options?|procedures?|process|instructions?|policy))"
    rf"(?: (?:for|of) (?P<items>{_ITEMS}))?"
    rf"|(?:where (?:can|should|must|do) (?:i|we|readers|members)|how to) "
    rf"return (?P<question_items>{_ITEMS})"
)
_METHODS_AND_CHARGES = re.compile(
    r"return (?:process|procedures?|methods?|rules?) (?:and )?"
    r"(?:associated )?(?:overdue |late )?(?:charges|fees)(?: and penalties)?"
)
_DESTINATION = re.compile(
    rf"(?P<item>{_ITEMS}) (?:may|can|must) (?:only )?(?:be returned|go back) "
    r"(?P<place>(?:to|at|through) [^.!?]{3,145})[.!]",
    re.IGNORECASE,
)
_PLACE = re.compile(
    r"\b(?:desk|counter|branch|location|slots?|drop box|drop-off|return bin)\b", re.I
)
_OVERDUE_CHARGE = re.compile(
    rf"(?:an? )?overdue (?P<item>{_ITEM}) (?:incurs?|costs?) "
    r"(?:[A-Za-z]{3} |[$₹£€])[0-9]+(?:\.[0-9]{1,2})? per (?:calendar )?day"
    r"(?:, capped at (?:[A-Za-z]{3} |[$₹£€])[0-9]+(?:\.[0-9]{1,2})? per (?:book|kit))?\.",
    re.IGNORECASE,
)


def _items(text: str) -> set[str]:
    return {"book" if item.startswith("book") else "kit" for item in re.findall(_ITEM, text)}


def documented_return_rules(topic: str, corpus: Corpus) -> tuple[tuple[Chunk, str], ...]:
    """Require a complete, unambiguous rule for each requested item."""
    text = " ".join(re.sub(r"[,?!.]", " ", topic.casefold()).split())
    text = re.sub(r"^(?:explain|describe) (?:the )?", "", text)
    fees_requested = _METHODS_AND_CHARGES.fullmatch(text) is not None
    methods = _METHODS.fullmatch(text)
    if not fees_requested and methods is None:
        return ()
    targets = _items((methods["items"] or methods["question_items"] or "") if methods else "")
    targets = targets or {"book", "kit"}
    prose = {document.id for document in corpus.documents if document.kind != "csv"}
    locations: dict[str, dict[str, tuple[Chunk, str]]] = defaultdict(dict)
    late_fees: dict[str, dict[str, tuple[Chunk, str]]] = defaultdict(dict)
    for chunk in corpus.chunks:
        if chunk.document_id not in prose:
            continue
        for section in _policy_sections(chunk.text):
            for clause in _clauses(section):
                quote = " ".join(clause.split())
                destination = _DESTINATION.fullmatch(quote)
                charge = _OVERDUE_CHARGE.fullmatch(quote) if fees_requested else None
                if destination and _PLACE.search(destination["place"]):
                    matching, found = _items(destination["item"].casefold()), locations
                elif charge:
                    matching, found = _items(charge["item"].casefold()), late_fees
                else:
                    continue
                exact = find_exact_excerpt(chunk.text, quote)
                if exact is not None:
                    for item in matching & targets:
                        found[item].setdefault(quote.casefold(), (chunk, exact))

    groups = (locations, late_fees) if fees_requested else (locations,)
    if any(len(group[item]) != 1 for group in groups for item in targets):
        return ()
    return tuple(
        dict.fromkeys(
            next(iter(group[item].values())) for group in groups for item in sorted(targets)
        )
    )
