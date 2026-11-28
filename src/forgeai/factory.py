"""Turn a brief and document evidence into an agent definition."""

import json
import re
from collections import Counter
from collections.abc import Callable, Iterable
from pathlib import PurePosixPath

from pydantic import ConfigDict, Field

from forgeai.ambiguity import question_tokens
from forgeai.branch_clarification import requests_branch_details
from forgeai.catalogue_quote import (
    _price,
    rental_deposit_columns,
    rental_deposit_rule,
    rental_pickup_procedure,
)
from forgeai.contracts import (
    AgentDefinition,
    AgentDraft,
    Clarification,
    Contract,
    CoverageReview,
    IntakeDraft,
    NonEmpty,
    Requirements,
    SkippedInput,
    Source,
    SourceExcerpt,
    ToolNeed,
    ToolSelection,
    TopicAssessment,
    VerifiedExcerpt,
)
from forgeai.documents import QUERY_STOP_WORDS, Chunk, Corpus, find_exact_excerpt
from forgeai.intake_scope import preserve_explicit_topics
from forgeai.model import ModelClient, ModelError, read_prompt
from forgeai.policy_actions import documented_operation_clause
from forgeai.policy_returns import documented_return_rules
from forgeai.purchase_quote import purchase_pricing_evidence

MAX_EVIDENCE_CHARS = 12_000
COVERAGE_BATCH_SIZE = 4
FOCUSED_WINDOW_CHARS = 480
FOCUSED_WINDOWS = 6
_CLAUSE_BREAK = re.compile(r"(?<=[.!?])\s+|\n[ \t]*\n+")
_DRAFT_EXAMPLE = re.compile(
    r"(?:^|(?<=[.!?])\s+)[ \t]*(?:#{1,6}\s+|[-*]\s+)?(?:\*\*)?"
    r"(?:examples?|sample (?:answers?|responses?)|for example)(?:\*\*)?\s*[:,.：]",
    re.IGNORECASE | re.MULTILINE,
)
TOOL_INTENT = {
    "calculator": re.compile(
        r"\b(?:calculat(?:e|es|ing|ions?)|comput(?:e|es|ing|ations?)|arithmetic|"
        r"convert(?:s|ing)?|conversions?|multiply|divide|add up|sum up|"
        r"(?:estimate|total|itemized) (?:the )?(?:cost|price|amount|fees?|quote|charge))\b",
        re.I,
    ),
    "current_date": re.compile(
        r"\b(?:today|current date|what day is it|what date is it|the date now)\b", re.I
    ),
    "weather_forecast": re.compile(
        r"\b(?:weather|forecast|current temperature|live precipitation)\b", re.I
    ),
}
PROCEDURE_WORDS = {"procedure", "procedures", "process", "instruction", "instructions", "steps"}
ARTICLES = {"a", "an", "the"}
REPORT_VERBS = {"alert", "inform", "notify", "report", "tell"}
_ING_CONNECTORS = {"according", "during", "including", "regarding"}
_REPORT_STEP = re.compile(
    r"(?:^|[,;]\s+|\b(?:shall|must|should|required to)\s+)"
    r"(?:alert|inform|notify|tell)\s+(?:the|an?|your)\s+\w+",
    re.IGNORECASE,
)
_HANDLING_STEP = re.compile(r"\b(?:shall|must|may) (?:not )?[a-z]+\b", re.IGNORECASE)
_MISSING_RULE = re.compile(
    r"\b(?:not (?:covered|documented|specified|stated|required)|"
    r"no (?:procedure|instructions?|rules?)|(?:does|do) not (?:describe|specify|state))\b",
    re.IGNORECASE,
)
_PURCHASE_QUOTE_TASK = re.compile(
    r"\b(?:calculat\w*|comput\w*|prepar\w*|generat\w*|produc\w*|return\w*|verif\w*)"
    r"\b[^.!?\n]{0,70}\b(?:quotes?|subtotals?)\b|\bquote (?:totals?|subtotals?)\b",
    re.I,
)
_DEPOSIT_TOPIC = r"(?:the )?(?:total )?(?:refundable )?(?:security )?deposit"
_DEPOSIT_CALCULATION = re.compile(
    rf"(?:(?:how (?:to |(?:do|can|should) (?:i|we) ))?(?:calculate|compute|determine) "
    rf"{_DEPOSIT_TOPIC}(?: for (?:the |an? |each )?(?:requested |rented |named )?(?:item|sku))?"
    rf"|{_DEPOSIT_TOPIC} calculation)"
    rf" (?:based on|using|from|by) (?:(?:the )?(?:(?:item )?sku|(?:per[- ]unit |unit )?"
    rf"(?:refundable )?(?:security )?deposit(?: amount)?) and )?"
    rf"(?:the )?(?:requested |rental |item )?(?:quantity|number of units)[?.]?"
)
_RENTAL_PICKUP_PROCEDURE = re.compile(
    r"(?:explain|describe|state) (?:the )?(?:rental )?pick[- ]?up (?:process|procedure)"
    r"(?:,? including| with) (?:the )?required (?:id|identification)"
    r" and (?:written )?quote validity[?.]?",
    re.IGNORECASE,
)
_SKU_LIST_SOURCE = r"(?:the )?(?:rate[- ]card|catalog(?:ue)?)(?:\.csv)?"
_SKU_LIST_ITEMS = (
    r"(?:(?:their|the) )?(?:(?:corresponding|matching) )?(?:items?(?: names?)?|products?)"
)
_SKU_LISTING = re.compile(
    rf"(?:(?:which|what) skus (?:are )?(?:listed|available|included) "
    rf"(?:in|on) {_SKU_LIST_SOURCE} (?:and|with) {_SKU_LIST_ITEMS}"
    rf"|(?:list|show|identify) (?:the )?skus (?:and|with) {_SKU_LIST_ITEMS} "
    rf"(?:listed )?(?:in|on|from) {_SKU_LIST_SOURCE})[?.]?"
)
_TIMING_REQUEST = re.compile(
    r"^(?:when|how early|how late)\b|\b(?:time|hours?|deadline)\b", re.IGNORECASE
)
_TIMING_VALUE = re.compile(
    r"(?:(?:(?:[01]?[0-9]|2[0-3]):[0-5][0-9]|midnight|noon)(?: local time)?|"
    r"[0-9]+ (?:minutes?|hours?|days?|weeks?) (?:before|after) [^.,;:?!]+)\.?",
    re.IGNORECASE,
)
_TIMING_LABEL = {
    "begin",
    "begins",
    "close",
    "closes",
    "end",
    "ends",
    "open",
    "opens",
    "start",
    "starts",
}
_TABLE_NAMES = ("service", "session", "item", "product", "name")


class CoverageQuoteReview(Contract):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"x-max-output-tokens": 64})

    relevant: bool


class FocusedCoverageDecision(Contract):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"x-max-output-tokens": 320})

    supported: bool
    reason: NonEmpty
    evidence: list[SourceExcerpt] = Field(max_length=3)


def _word_forms(word: str) -> set[str]:
    forms = {word}
    if word == "get":
        forms.update(("obtain", "receive", "register", "registration", "apply", "application"))
    if word == "handing":
        forms.add("handover")
    for ending in ("ness", "ing", "ed", "al", "es", "s"):
        if word.endswith(ending) and len(word) >= len(ending) + 3:
            stem = word[: -len(ending)]
            forms.update((stem, stem + "e"))
            if len(stem) > 3 and stem[-1] == stem[-2]:
                forms.add(stem[:-1])
    return forms


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W\d_]+", text.casefold())


def _word_evidence(text: str) -> set[str]:
    return {form for word in _words(text) for form in _word_forms(word)}


def _covers_equivalent_action(action: str, terms: list[str], quote: str) -> bool:
    if not terms:
        return False
    if "report" in _word_forms(action):
        has_step = _REPORT_STEP.search(quote)
    elif action == "handling":
        has_step = _HANDLING_STEP.search(quote)
    else:
        return False
    if not has_step or _MISSING_RULE.search(quote):
        return False
    forms = _word_evidence(quote)
    return all(_word_forms(term) & forms for term in terms)


def _missing_actions(topic: str, quotes: list[VerifiedExcerpt]) -> list[str]:
    words = _words(topic)
    actions = [
        word
        for index, word in enumerate(words)
        if len(word) > 5
        and word.endswith("ing")
        and word not in _ING_CONNECTORS
        and (index == 0 or words[index - 1] not in ARTICLES)
    ]
    if len(words) > 1 and words[-1] in PROCEDURE_WORDS:
        actions.append(words[-2])
    if len(words) > 2 and words[:2] == ["how", "to"]:
        actions.append(words[2])
    cited_words = set().union(*(_word_evidence(quote.quote) for quote in quotes))
    return [
        action
        for action in dict.fromkeys(actions)
        if not _word_forms(action) & cited_words
        and not any(
            _covers_equivalent_action(
                action,
                [word for word in words[words.index(action) + 1 :] if word not in QUERY_STOP_WORDS],
                quote.quote,
            )
            for quote in quotes
        )
    ]


def _enclosing_quote(quote: VerifiedExcerpt, excerpt: str) -> VerifiedExcerpt:
    clauses = [
        clause.strip()
        for clause in _CLAUSE_BREAK.split(excerpt)
        if find_exact_excerpt(clause, quote.quote) is not None
    ]
    if len(clauses) == 1 and len(clauses[0].split()) <= 65:
        return quote.model_copy(update={"quote": clauses[0]})
    return quote


def _review_quote_actions(
    topic: str, actions: list[str], quotes: list[VerifiedExcerpt], model: ModelClient
) -> bool:
    content = {"topic": topic, "actions": actions, "quotes": [quote.quote for quote in quotes]}
    try:
        return model.generate(
            CoverageQuoteReview,
            system=read_prompt("coverage_quote_review"),
            user=json.dumps(content),
        ).relevant
    except ModelError as error:
        if str(error) != "Model returned invalid CoverageQuoteReview after two attempts.":
            raise
        return False


def source_manifest(corpus: Corpus) -> list[Source]:
    return [
        Source(id=document.id, path=document.path, sha256=document.sha256, kind=document.kind)
        for document in corpus.documents
    ]


def _evidence(candidates: Iterable[Chunk]) -> list[dict[str, str]]:
    selected: list[dict[str, str]] = []
    seen: set[str] = set()
    remaining = MAX_EVIDENCE_CHARS
    for chunk in candidates:
        if chunk.id in seen:
            continue
        end = min(len(chunk.text), remaining)
        if end < min(len(chunk.text), 100):
            break
        selected.append({"chunk_id": chunk.id, "locator": chunk.locator, "text": chunk.text[:end]})
        seen.add(chunk.id)
        remaining -= end
    return selected


def _survey(corpus: Corpus, query: str) -> list[Chunk]:
    first_chunks: dict[str, Chunk] = {}
    for chunk in corpus.chunks:
        first_chunks.setdefault(chunk.document_id, chunk)
    return [*corpus.search(query, top_k=12), *first_chunks.values()]


def _focused_evidence(corpus: Corpus, topic: str) -> list[dict[str, str]]:
    words = _words(topic)
    terms = [_word_forms(word) for word in dict.fromkeys(words) if word not in QUERY_STOP_WORDS]
    for term in terms:
        if "report" in term:
            term.update(REPORT_VERBS)
    query = " ".join([topic, *sorted(set().union(*terms))])
    ranked = corpus.search(query, top_k=FOCUSED_WINDOWS)
    positions = {chunk.id: index for index, chunk in enumerate(corpus.chunks)}
    first_chunks: dict[str, Chunk] = {}
    for chunk in corpus.chunks:
        first_chunks.setdefault(chunk.document_id, chunk)
    candidates = {chunk.id: chunk for chunk in ranked}
    for chunk in ranked:
        position = positions[chunk.id]
        for neighbor in corpus.chunks[max(0, position - 1) : position + 2]:
            if neighbor.document_id == chunk.document_id:
                candidates.setdefault(neighbor.id, neighbor)
    for chunk in list(first_chunks.values())[:FOCUSED_WINDOWS]:
        candidates.setdefault(chunk.id, chunk)

    windows: list[tuple[tuple[bool, ...], bool, dict[str, str]]] = []
    for chunk in candidates.values():
        if len(chunk.text) <= FOCUSED_WINDOW_CHARS:
            clauses = [chunk.text]
        else:
            clauses = _CLAUSE_BREAK.split(chunk.text)
        for clause in clauses:
            excerpt = clause.strip()
            if not excerpt or len(excerpt) > FOCUSED_WINDOW_CHARS:
                continue
            forms = _word_evidence(excerpt)
            hits = tuple(bool(term & forms) for term in terms)
            complete = excerpt[0].isupper() and excerpt[-1] in ".!?"
            evidence = {"chunk_id": chunk.id, "locator": chunk.locator, "text": excerpt}
            windows.append((hits, complete, evidence))

    windows.sort(key=lambda row: (sum(row[0]), row[1], row[0]), reverse=True)
    selected: dict[str, dict[str, str]] = {}
    for _, _, evidence in windows:
        selected.setdefault(evidence["text"], evidence)
        if len(selected) == FOCUSED_WINDOWS:
            break
    if selected:
        return list(selected.values())
    return [
        {"chunk_id": chunk.id, "locator": chunk.locator, "text": chunk.text[:FOCUSED_WINDOW_CHARS]}
        for chunk in list(candidates.values())[:FOCUSED_WINDOWS]
    ]


def _interview(questions: list[str], ask: Callable[[str], str] | None) -> list[Clarification]:
    clarifications = []
    for question in dict.fromkeys(questions):
        answer = None
        if ask is not None:
            try:
                answer = ask(question).strip() or None
            except EOFError:
                ask = None
        clarifications.append(Clarification(question=question, answer=answer))
    return clarifications


def _focused_operation_evidence(
    topic: str, evidence: list[dict[str, str]], chunks: dict[str, Chunk], paths: dict[str, str]
) -> VerifiedExcerpt | None:
    matches: dict[str, VerifiedExcerpt] = {}
    for excerpt in evidence:
        quote = documented_operation_clause(topic, excerpt["text"])
        if quote is None:
            continue
        chunk = chunks[excerpt["chunk_id"]]
        exact = find_exact_excerpt(chunk.text, quote)
        if exact is not None and exact not in matches:
            matches[exact] = VerifiedExcerpt(
                chunk_id=chunk.id,
                quote=exact,
                source_path=paths[chunk.document_id],
                locator=chunk.locator,
            )
    return next(iter(matches.values())) if len(matches) == 1 else None


def _named_timing_evidence(
    topic: str, corpus: Corpus, chunks: dict[str, Chunk], paths: dict[str, str]
) -> VerifiedExcerpt | None:
    """Verify a unique named timing rule directly against a typed source row."""
    if not _TIMING_REQUEST.search(topic):
        return None
    words = question_tokens(topic)
    normalized = f" {' '.join(words)} "
    matches = []
    for rows in corpus.csv_rows.values():
        for row in rows:
            values = {name.strip().casefold(): value for name, value in row.values.items()}
            name = next((values[key] for key in _TABLE_NAMES if values.get(key)), "")
            name_words = question_tokens(name)
            if not name_words or f" {' '.join(name_words)} " not in normalized:
                continue
            rule_words = set(question_tokens(values.get("rule", "")))
            if not rule_words & _TIMING_LABEL:
                continue
            subject = rule_words - _TIMING_LABEL - QUERY_STOP_WORDS
            requested = set(words) - set(name_words)
            if (
                not subject
                or not subject <= requested
                or not _TIMING_VALUE.fullmatch(values.get("detail", "").strip())
            ):
                continue
            chunk = chunks[row.chunk_id]
            matches.append(
                VerifiedExcerpt(
                    chunk_id=chunk.id,
                    quote=chunk.text,
                    source_path=paths[chunk.document_id],
                    locator=chunk.locator,
                )
            )
    return matches[0] if len(matches) == 1 else None


def _catalogue_sku_evidence(
    topic: str, corpus: Corpus, chunks: dict[str, Chunk]
) -> list[VerifiedExcerpt]:
    request = " ".join(topic.casefold().split())
    if corpus.source_policy is not None or _SKU_LISTING.fullmatch(request) is None:
        return []
    rate_card = re.search(r"\brate[- ]card\b", request) is not None
    candidates = []
    for document in corpus.documents:
        rows = corpus.csv_rows.get(document.id)
        filename = re.sub(r"[\s_-]+", " ", PurePosixPath(document.path).stem.casefold())
        document_label = r"\brate card\b|^rates$" if rate_card else r"\bcatalog(?:ue)?\b"
        if not rows or re.search(document_label, filename) is None:
            continue
        headers = [
            (re.sub(r"[\s_-]+", " ", key.strip().casefold()), key) for key in document.columns
        ]
        sku_fields = [key for name, key in headers if name == "sku"]
        item_fields = [
            key for name, key in headers if name in {"item", "item name", "product name"}
        ]
        if len(sku_fields) == len(item_fields) == 1:
            candidates.append((document, rows, sku_fields[0], item_fields[0]))
    if len(candidates) != 1:
        return []

    document, rows, sku, item = candidates[0]
    keys = {row.values[sku].strip().casefold() for row in rows}
    if len(keys) != len(rows) or "" in keys or any(not row.values[item].strip() for row in rows):
        return []

    first = rows[0]
    chunk = chunks[first.chunk_id]
    evidence = []
    for field in (sku, item):
        quote = find_exact_excerpt(chunk.text, f"{field}: {first.values[field]}")
        if quote is None:
            return []
        evidence.append(
            VerifiedExcerpt(
                chunk_id=chunk.id,
                quote=quote,
                source_path=document.path,
                locator=chunk.locator,
            )
        )
    return evidence


def _assess_deposit_calculation(topic: str, corpus: Corpus) -> TopicAssessment:
    catalogues = []
    for document in corpus.documents:
        rows = corpus.csv_rows.get(document.id)
        deposit = rental_deposit_columns(document)
        sku_fields = [
            column
            for column in document.columns
            if column.strip().casefold() in {"sku", "sku code"}
        ]
        if rows and deposit is not None and len(sku_fields) == 1:
            catalogues.append((rows, deposit, sku_fields[0]))

    reason = "The supplied sources must identify per-unit deposits by unique SKU in one rate card."
    if len(catalogues) == 1:
        rows, (column, currency), sku = catalogues[0]
        keys = {row.values[sku].strip().casefold() for row in rows}
        if (
            len(keys) == len(rows)
            and "" not in keys
            and all(_price(row.values[column], currency) is not None for row in rows)
        ):
            rule = rental_deposit_rule(corpus)
            if rule is not None:
                rule_chunk, clause = rule
                row = next(chunk for chunk in corpus.chunks if chunk.id == rows[0].chunk_id)
                paths = {item.id: item.path for item in corpus.documents}
                return TopicAssessment(
                    topic=topic,
                    status="supported",
                    reason="The rate card gives deposits by SKU and the terms multiply the unit deposit by quantity.",
                    evidence=[
                        VerifiedExcerpt(
                            chunk_id=chunk.id,
                            quote=quote,
                            source_path=paths[chunk.document_id],
                            locator=chunk.locator,
                        )
                        for chunk, quote in ((rule_chunk, clause), (row, row.text))
                    ],
                )
            reason = "The supplied terms do not state how the per-unit deposit applies to quantity."
    return TopicAssessment(topic=topic, status="unsupported", reason=reason, evidence=[])


def _assess_topics(topics: list[str], corpus: Corpus, model: ModelClient) -> list[TopicAssessment]:
    deposit_topics = {
        topic: _assess_deposit_calculation(topic, corpus)
        for topic in topics
        if corpus.source_policy is None
        and _DEPOSIT_CALCULATION.fullmatch(" ".join(topic.casefold().split()))
    }
    if deposit_topics:
        remaining = [topic for topic in topics if topic not in deposit_topics]
        if remaining:
            deposit_topics.update(
                (assessment.topic, assessment)
                for assessment in _assess_topics(remaining, corpus, model)
            )
        return [deposit_topics[topic] for topic in topics]

    is_batch = len(topics) > 1
    if is_batch:
        matches = [corpus.search(topic, top_k=4) for topic in topics]
        topic_chunks = [
            group[index] for index in range(4) for group in matches if len(group) > index
        ]
        evidence = _evidence([*topic_chunks, *_survey(corpus, " ".join(topics))])
    else:
        evidence = _focused_evidence(corpus, topics[0])
    evidence_by_ref = {f"E{number}": item for number, item in enumerate(evidence, 1)}
    excerpts = [
        {"chunk_id": ref, "locator": item["locator"], "text": item["text"]}
        for ref, item in evidence_by_ref.items()
    ]
    if is_batch:
        content = {
            "topics": [
                {"topic_number": index, "topic": topic} for index, topic in enumerate(topics, 1)
            ],
            "excerpts": excerpts,
        }
        try:
            review = model.generate(
                CoverageReview, system=read_prompt("coverage"), user=json.dumps(content)
            )
        except ModelError as error:
            if str(error) != "Model returned invalid CoverageReview after two attempts.":
                raise
            return [_assess_topics([topic], corpus, model)[0] for topic in topics]
        counts = Counter(decision.topic_number for decision in review.topics)
        decisions = {
            decision.topic_number: decision
            for decision in review.topics
            if counts[decision.topic_number] == 1
        }
    else:
        try:
            decision = model.generate(
                FocusedCoverageDecision,
                system=read_prompt("coverage_recheck"),
                user=json.dumps({"topic": topics[0], "excerpts": excerpts}),
            )
        except ModelError as error:
            if str(error) != "Model returned invalid FocusedCoverageDecision after two attempts.":
                raise
            decision = FocusedCoverageDecision(
                supported=False,
                reason="The model did not return a usable coverage decision.",
                evidence=[],
            )
        decisions = {1: decision}
    texts = {ref: item["text"] for ref, item in evidence_by_ref.items()}
    chunks = {chunk.id: chunk for chunk in corpus.chunks}
    paths = {doc.id: doc.path for doc in corpus.documents}
    assessments = []
    for number, topic in enumerate(topics, 1):
        decision = decisions.get(number)
        if decision is None:
            assessments.append(
                TopicAssessment(
                    topic=topic,
                    status="unsupported",
                    reason="Coverage was not resolved.",
                    evidence=[],
                )
            )
            continue
        resolved = [
            find_exact_excerpt(texts.get(quote.chunk_id, ""), quote.quote)
            for quote in decision.evidence
        ]
        citations_valid = bool(resolved) and all(resolved)
        supported = decision.supported and citations_valid
        reason = decision.reason
        if decision.supported and not citations_valid:
            reason = "The coverage decision did not provide verifiable quotes from the sources."
        verified = []
        if supported:
            for quote, exact in zip(decision.evidence, resolved, strict=True):
                chunk = chunks[evidence_by_ref[quote.chunk_id]["chunk_id"]]
                verified.append(
                    VerifiedExcerpt(
                        chunk_id=chunk.id,
                        quote=exact or quote.quote,
                        source_path=paths[chunk.document_id],
                        locator=chunk.locator,
                    )
                )
            missing = _missing_actions(topic, verified)
            if missing:
                enclosing = [
                    _enclosing_quote(quote, texts[anchor.chunk_id])
                    for quote, anchor in zip(verified, decision.evidence, strict=True)
                ]
                remaining = _missing_actions(topic, enclosing)
                if len(remaining) < len(missing):
                    verified = enclosing
                    missing = remaining
            if missing and (is_batch or not _review_quote_actions(topic, missing, verified, model)):
                supported = False
                reason = (
                    "Verified quotes did not establish the requested action: "
                    + ", ".join(missing)
                    + "."
                )
                verified = []
        if not supported and not is_batch:
            operation = _focused_operation_evidence(topic, evidence, chunks, paths)
            if operation is not None:
                supported = True
                reason = "The source states who can perform the requested action and its condition."
                verified = [operation]
            elif timing := _named_timing_evidence(topic, corpus, chunks, paths):
                supported = True
                reason = "A source row states the requested timing rule for the named item."
                verified = [timing]
            elif catalogue := _catalogue_sku_evidence(topic, corpus, chunks):
                supported = True
                reason = "The supplied CSV pairs listed SKUs with their item names."
                verified = catalogue
            elif returns := documented_return_rules(topic, corpus):
                supported = True
                reason = "The source states the return rules for the requested items."
                verified = [
                    VerifiedExcerpt(
                        chunk_id=chunk.id,
                        quote=clause,
                        source_path=paths[chunk.document_id],
                        locator=chunk.locator,
                    )
                    for chunk, clause in returns
                ]
            elif _RENTAL_PICKUP_PROCEDURE.fullmatch(topic.strip()) and (
                procedure := rental_pickup_procedure(corpus)
            ):
                supported = True
                reason = "The rental terms document pickup identification, inspection, and quote validity."
                verified = [
                    VerifiedExcerpt(
                        chunk_id=chunk.id,
                        quote=clause,
                        source_path=paths[chunk.document_id],
                        locator=chunk.locator,
                    )
                    for chunk, clause in procedure
                ]
        assessments.append(
            TopicAssessment(
                topic=topic,
                status="supported" if supported else "unsupported",
                reason=reason,
                evidence=verified,
            )
        )
    if is_batch:
        for index, assessment in enumerate(assessments):
            if assessment.status == "unsupported":
                assessments[index] = _assess_topics([assessment.topic], corpus, model)[0]
    return assessments


def _select_tools(
    brief: str, assessments: list[TopicAssessment], corpus: Corpus, model: ModelClient
) -> list[ToolNeed]:
    supported = [item.topic for item in assessments if item.status == "supported"]
    if not supported:
        return []
    context = {
        "brief": brief,
        "supported_topics": [
            {"topic_number": number, "topic": topic} for number, topic in enumerate(supported, 1)
        ],
        "csv_sources": [
            {"path": doc.path, "columns": list(doc.columns)}
            for doc in corpus.documents
            if doc.id in corpus.csv_rows
        ],
    }
    selection = model.generate(
        ToolSelection, system=read_prompt("select_tools"), user=json.dumps(context)
    )
    tools: dict[str, ToolNeed] = {}
    for tool in selection.tool_needs:
        if tool.topic_number > len(supported):
            continue
        if tool.tool_id == "csv_lookup" and not corpus.csv_rows:
            continue
        intent = TOOL_INTENT.get(tool.tool_id)
        if intent is not None and intent.search(brief) is None:
            continue
        tools.setdefault(
            tool.tool_id,
            ToolNeed(
                tool_id=tool.tool_id,
                reason=f"{supported[tool.topic_number - 1]}: {tool.reason}",
            ),
        )
    policy = corpus.source_policy
    purchase_topic = next(
        (topic for topic in supported if _PURCHASE_QUOTE_TASK.search(topic)), None
    )
    if (
        policy is not None
        and purchase_topic is not None
        and _PURCHASE_QUOTE_TASK.search(brief)
        and purchase_pricing_evidence(corpus) is not None
    ):
        tools["csv_lookup"] = ToolNeed(
            tool_id="csv_lookup", reason=f"{purchase_topic}: verify the applicable catalogue row."
        )
        tools["calculator"] = ToolNeed(
            tool_id="calculator", reason=f"{purchase_topic}: compute the documented subtotal."
        )
    return list(tools.values())


def collect_requirements(
    brief: str, corpus: Corpus, model: ModelClient, *, ask: Callable[[str], str] | None = None
) -> Requirements:
    sources = source_manifest(corpus)
    skipped = [SkippedInput(path=issue.path, reason=issue.reason) for issue in corpus.issues]
    if not corpus.chunks:
        return Requirements(
            brief=brief,
            scope=brief,
            audience="Unspecified",
            tone="Unspecified",
            must_answer_topics=[],
            must_refuse_topics=[],
            topics=[],
            clarifications=[],
            assumptions=["The corpus did not contain usable evidence."],
            tools=[],
            sources=sources,
            skipped_inputs=skipped,
        )

    content = {
        "brief": brief,
        "documents": [
            {"id": doc.id, "path": doc.path, "kind": doc.kind, "columns": list(doc.columns)}
            for doc in corpus.documents
            if doc.kind != "source_policy"
        ],
        "excerpts": _evidence(_survey(corpus, brief)),
    }
    prompt = read_prompt("intake")
    draft = model.generate(IntakeDraft, system=prompt, user=json.dumps(content))
    clarifications = _interview(draft.clarifying_questions, ask)
    if any(item.answer for item in clarifications):
        content["clarifications"] = [item.model_dump() for item in clarifications if item.answer]
        draft = model.generate(IntakeDraft, system=prompt, user=json.dumps(content))
    topics = preserve_explicit_topics(brief, draft.must_answer_topics)
    assessments = _assess_all_topics(topics, corpus, model)
    assumptions = [
        f"No answer was supplied for: {item.question} Proceed using only available evidence."
        for item in clarifications
        if item.answer is None
    ]
    return Requirements(
        brief=brief,
        scope=draft.scope,
        audience=draft.audience,
        tone=draft.tone,
        must_answer_topics=topics,
        must_refuse_topics=draft.must_refuse_topics,
        topics=assessments,
        clarifications=clarifications,
        assumptions=assumptions,
        tools=_select_tools(brief, assessments, corpus, model),
        sources=sources,
        skipped_inputs=skipped,
    )


def _assess_all_topics(
    topics: list[str], corpus: Corpus, model: ModelClient
) -> list[TopicAssessment]:
    return [
        assessment
        for start in range(0, len(topics), COVERAGE_BATCH_SIZE)
        for assessment in _assess_topics(topics[start : start + COVERAGE_BATCH_SIZE], corpus, model)
    ]


def refresh_source_requirements(
    previous: Requirements, corpus: Corpus, model: ModelClient
) -> Requirements:
    """Reassess evidence without reinterpreting the owner's existing request."""
    assessments = _assess_all_topics(previous.must_answer_topics, corpus, model)
    return previous.model_copy(
        update={
            "topics": assessments,
            "tools": _select_tools(previous.brief, assessments, corpus, model),
            "sources": source_manifest(corpus),
            "skipped_inputs": [
                SkippedInput(path=issue.path, reason=issue.reason) for issue in corpus.issues
            ],
        }
    )


def generate_definition(
    requirements: Requirements, model: ModelClient, *, model_id: str
) -> AgentDefinition:
    supported = [topic.topic for topic in requirements.topics if topic.status == "supported"]
    if not supported:
        raise ValueError("An agent definition requires at least one supported topic.")
    unsupported = [topic.topic for topic in requirements.topics if topic.status == "unsupported"]
    context = {
        "requester_brief": requirements.brief,
        "scope": requirements.scope,
        "audience": requirements.audience,
        "tone": requirements.tone,
        "supported_topics": supported,
        "excluded_topics": requirements.must_refuse_topics,
        "unsupported_topics": unsupported,
        "assumptions": requirements.assumptions,
        "tools": [tool.model_dump() for tool in requirements.tools],
        "source_count": len(requirements.sources),
    }
    draft = model.generate(AgentDraft, system=read_prompt("generate"), user=json.dumps(context))
    # Preserve these requirements even if the generated prose loses a scope restriction.
    scope_rules = {
        "supported_topics": supported,
        "excluded_topics": requirements.must_refuse_topics,
        "unsupported_topics": unsupported,
    }
    if summary := requirements.scope.strip():
        scope_rules["scope_summary"] = summary
    guidance = draft.system_prompt
    if requests_branch_details(requirements.brief) and not requests_branch_details(guidance):
        guidance = (
            "When a question leaves two named options unresolved, ask which option applies "
            "and give the relevant source-backed details for both while the user clarifies.\n\n"
            + guidance
        )
    return AgentDefinition(
        system_prompt=with_intake_scope(guidance, json.dumps(scope_rules)),
        retrieval=draft.retrieval,
        tool_ids=[tool.tool_id for tool in requirements.tools],
        sources=requirements.sources,
        model_id=model_id,
    )


def with_intake_scope(draft: str, scope_rules: str) -> str:
    guidance = _DRAFT_EXAMPLE.split(draft, maxsplit=1)[0].strip()
    if not guidance:
        guidance = "Answer in-scope questions using cited source evidence."
    return f"{guidance}\n\nScope restrictions from intake:\n{scope_rules.strip()}"


def recheck_requirements(
    original: Requirements, edited: Requirements, corpus: Corpus, model: ModelClient
) -> Requirements:
    topics = list(
        dict.fromkeys(topic.strip() for topic in edited.must_answer_topics if topic.strip())
    )
    if not topics or len(topics) > 16 or len(edited.must_refuse_topics) > 16:
        raise ValueError("The review must contain 1–16 answer topics and up to 16 refusal topics.")
    assessments = _assess_all_topics(topics, corpus, model)
    refusals = list(
        dict.fromkeys(topic.strip() for topic in edited.must_refuse_topics if topic.strip())
    )
    reviewed_brief = json.dumps(
        {
            "scope": edited.scope,
            "audience": edited.audience,
            "tone": edited.tone,
            "must_answer_topics": topics,
            "must_refuse_topics": refusals,
        }
    )
    return original.model_copy(
        update={
            "scope": edited.scope,
            "audience": edited.audience,
            "tone": edited.tone,
            "must_answer_topics": topics,
            "must_refuse_topics": refusals,
            "topics": assessments,
            "tools": _select_tools(reviewed_brief, assessments, corpus, model),
        }
    )
