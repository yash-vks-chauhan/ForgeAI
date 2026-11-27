"""Screen extractive questions for assumptions absent from their source clauses."""

from __future__ import annotations

import re
import unicodedata
from typing import TYPE_CHECKING

from forgeai.documents import QUERY_STOP_WORDS
from forgeai.eval_grounding import normalize_excerpt

if TYPE_CHECKING:
    from collections.abc import Callable

    from forgeai.evalset import EvalCase, FactEvidence

_NUMBER = re.compile(r"\d+(?:[.,:/-]\d+)*%?")
_COUNT_WORDS = {
    word: str(number)
    for number, word in enumerate(
        (
            "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
            "fifteen sixteen seventeen eighteen nineteen"
        ).split()
    )
}
_CALENDAR = re.compile(
    r"\b(?:today|tomorrow|yesterday|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"(?:next|this|last)\s+(?:week|month|year)|"
    r"(?:january|february|march|april|may|june|july|august|september|october|november|december)"
    r"(?=\s+\d))\b"
)
_TEMPORAL = re.compile(r"\b(after|before|during|within|prior to)\b")
_CLAUSE_END = re.compile(r"[,;?!\n]|\.(?=\s|$)")
_INITIAL_CONDITION = re.compile(
    r"^(?:if|when|unless|assuming(?: that)?|given(?: that)?)\s+([^,]+),"
)
_RELATIVE_REMAINDER = re.compile(
    r"^(?:(?:what|which) (?:is|are|was|were|happens? to|happened to)|where (?:are|did)) "
    r"(?:the status of )?(?P<group>the (?:other|remaining) [^?]+)\?$"
)
_REMAINDER_QUALIFIER = re.compile(r"\b(?:after|at|before|during|for|from|in|on|of|under)\b")
_IDENTITY_QUESTION = re.compile(
    r"^(?:what|which) (?:item|option|slot|type) (?:is|are|did|do|does)\b"
)
_REQUESTS_IDENTITY = re.compile(
    r"^(?:please )?(?:ask|clarify|check) (?:which|what) (?:item|option|slot|type)\b"
)
_REQUIRED_FOR_PURPOSE = re.compile(
    r"^what (?:must|should|does|do) .+? (?:need to )?do to (?P<goal>[^?]+)\?$"
)
_CONDITION = re.compile(
    r"(?!^when\b)\b(?:if|when|unless|assuming(?: that)?|given that)\s+([^?;,\n]+)"
)
_EFFECT_OBJECT = re.compile(
    r"\b(?:effect|impact|consequence)\b[^?;,]*?\bon\s+([^?;,]+)|"
    r"\bhow\b[^?;,]*?\b(?:affect|impact|influence|alter|increase|decrease|change)\s+([^?;,]+)"
)
_EFFECT_END = re.compile(r"\b(?:if|when|after|before|during|within|under)\b")
_STOP = QUERY_STOP_WORDS | {"get", "my", "our", "there", "we"}
_NEGATION = {"never", "no", "not", "without"}

_NAME_TOKEN = re.compile(r"[^\W\d_][^\W_]*(?:[-'’][^\W_]+)*")
_NAME_CONNECTOR = {"of", "the", "and", "at", "de", "van"}
_CURRENCIES = {"inr", "usd", "eur", "gbp", "jpy", "cad", "aud", "sgd", "aed", "chf", "rs"}
_NAME_IGNORE = _STOP | _CURRENCIES | {"id", "sku", "isbn", "gst", "vat", "faq", "am", "pm"}
_QUESTION_GENERIC = {"happen", "mean", "relat", "detail", "information", "tell", "explain", "say"}
_MEASURE_HEAD = re.compile(
    r"^(?:what\s+(?:is|are|was|were|do|does|amount|price|rate|fee)|how much)\b"
)
_MEASURE_QUESTION = re.compile(r"\bhow (long|soon|many|much)\b")
_FRONTED_TEMPORAL = re.compile(
    r"^(?:how (?:soon|long)|when|what time)\s+(?:after|before|during|within|prior to)\b"
)
_RESUME_QUESTION = re.compile(r"\b(?:do|does|did|can|could|may|must|will|would|should)\b(?!\s+not)")
_MEASURE_SUBJECT = re.compile(r"\b(?:for|of)\s+(.+)")
_AMOUNT_SCOPE = re.compile(r"\b(?:if|when|unless|after|before|upon|within|during|under)\b")
_AMOUNT_BREAK = re.compile(r"[,;?!\n]|\.(?=\s|$)|\b(?:and|or|but|unless|if|when|while|whereas)\b")
_COUNT_SCOPE = re.compile(r"\b(?:can|may|must|should|do|does|are|is|will|would|if|when)\b")
_NUMBER_OF_QUESTION = re.compile(
    r"^what (?:(?:is|are|was|were) (?:the )?)?"
    r"(?:(?:maximum|minimum|total|allowed|permitted) )?(?:number|count) of\b"
)
_NAMED_COUNT_QUESTION = re.compile(
    r"^what (?:is|was) (?:the )?(?P<object>[a-z-]+(?: [a-z-]+){0,3}?) count\b(?! of\b)"
)
_OBJECT_LIMIT_QUESTION = re.compile(
    r"^what (?:is|are|was|were) (?:the )?"
    r"(?:borrowing|booking|purchase|reservation) limits? (?:for|on|of)\b"
)
_LIMIT_IN_TIME_UNITS = re.compile(
    r"\bin (?:calendar |business |working )?(?:minutes?|hours?|days?|weeks?|months?|years?)\b"
)
_MARKED_CURRENCY = re.compile(r"[$£€₹¥]\s*(?=\d)")
_COUNT_OBJECT_END = re.compile(
    r"\b(?:can|may|must|should|do|does|are|is|will|would|if|when|that|which|"
    r"allowed|permitted|available|for|per|before|after|at)\b|\s+(?:a|an|the|each|every)\b"
)
_COUNT_LINK = re.compile(
    r"(?:count )?(?:(?:allowed|permitted|available) )?(?:(?:is|are)(?: (?:limited|capped) to)?|"
    r"cannot exceed|(?:must|may) not exceed)(?: (?:up to|at most|at least|no more than))?"
)
_TIME_UNITS = {
    "second",
    "minute",
    "hour",
    "day",
    "week",
    "month",
    "year",
    "hr",
    "hrs",
    "min",
    "mins",
}
_DURATION_FOCUS = {
    "deadline": r"\b(?:deadline|within|by|before|due)\b",
    "validity": r"\b(?:valid(?:ity)?|expir\w*|last\w*|remain\w*)\b",
}
_AMOUNT_GAP = {
    "at",
    "of",
    "a",
    "an",
    "the",
    "is",
    "are",
    "be",
    "set",
    "equal",
    "equals",
    "amount",
    "to",
    "start",
    "starts",
    "from",
    "up",
    "least",
    "minimum",
    "maximum",
    "between",
    "fixed",
    "exactly",
    "only",
    "require",
    "requires",
    "required",
    "typically",
    "normally",
    "per",
    "refundable",
    "security",
    "unit",
    "per-unit",
    "quoted",
    "rental",
    "calendar",
} | _CURRENCIES
_QUANTITIES = set(_COUNT_WORDS) | {
    "twenty",
    "thirty",
    "forty",
    "fifty",
    "sixty",
    "seventy",
    "eighty",
    "ninety",
    "hundred",
    "thousand",
    "million",
    "once",
    "twice",
}
_PRICE_TERMS = {
    "deposit": {"deposit", "hold"},
    "refund": {"refund", "reimbursement"},
    "rate": {"rate"},
    "discount": {"discount", "rebate"},
    "tax": {"tax", "taxe", "vat", "gst", "levy"},
    "general": {"price", "cost", "fee", "charge", "pay", "payment", "amount", "incur"},
}
_DURATION_WORDS = {"duration", "period", "deadline", "validity", "time limit"}
_OPERATION_QUESTIONS = (
    re.compile(
        r"^how (?:is|are|was|were)\s+(?P<property>.+?)\s+"
        r"(?P<action>calculated|computed|applied)\b"
    ),
    re.compile(
        r"^how (?:do|does|did|can|could|should|would|will|to)\s+"
        r"(?:.*?\s+)?(?P<action>calculate|compute|apply)\s+(?P<property>[^?.,;]+)"
    ),
    re.compile(r"^how (?:do|does|did)\s+(?P<property>.+?)\s+(?P<action>apply)\b"),
)
_OPERATION_TAIL = re.compile(
    r"\b(?:based on|according to|for|from|under|to|when|if|before|after|during|with)\b"
)
_FORMULA = re.compile(
    r"\b(?:multiply|multiplie[ds]|times|add(?:ed|s)?|plus|minus|sum(?:med)?|"
    r"subtract(?:ed|s)?|divide[ds]?|product of|difference between)\b|"
    r"\s[+×−*/÷=]\s"
)
_PROPERTY_EQUIVALENTS = (
    {"late", "lateness", "overdue"},
    {"fee", "charge", "penalty", "cost", "price", "incur"},
    {"total", "sum", "plus"},
)


def _stem(word: str) -> str:
    word = word.removesuffix("'s").removesuffix("’s")
    if len(word) > 9 and word.endswith("ification"):
        return word.removesuffix("ification") + "ify"
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("ing", "ed")):
        word = re.sub(r"(?:ing|ed)$", "", word)
    elif len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        word = word[:-1]
    return word.removesuffix("e") if len(word) > 3 else word


def _words(text: str) -> list[str]:
    return [
        _COUNT_WORDS.get(word, _stem(word))
        for word in normalize_excerpt(text).split()
        if word not in _STOP
    ]


def _numerals(text: str) -> set[str]:
    return set(_NUMBER.findall(re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)))


def _temporal_phrases(text: str) -> list[tuple[str, list[str]]]:
    phrases = []
    fronted = _FRONTED_TEMPORAL.match(text)
    for match in _TEMPORAL.finditer(text):
        clause = _CLAUSE_END.split(text[match.end() :], maxsplit=1)[0]
        clause = re.split(r"\b(?:and|or|then|but)\b", clause, maxsplit=1)[0]
        if fronted is not None and match.end() == fronted.end():
            clause = _RESUME_QUESTION.split(clause, maxsplit=1)[0]
        terms = _words(clause)
        if len(terms) > 1 and normalize_excerpt(clause).endswith("ification"):
            terms = [terms[-1], *terms[:-1]]
        if terms:
            relation = "before" if match[1] == "prior to" else match[1]
            phrases.append((relation, terms))
    return phrases


def _contains_temporal_phrase(
    relation: str, terms: list[str], evidence: list[tuple[str, list[str]]]
) -> bool:
    # The condition must occur close to the same relation in a source clause.
    for other_relation, candidate in evidence:
        if relation == other_relation:
            prefix = iter(candidate[: len(terms) + 2])
            if all(term in prefix for term in terms):
                return True
    return False


def _supports_condition(terms: set[str], source: list[str]) -> bool:
    if not terms <= set(source):
        return False
    return bool(terms & _NEGATION) or not any(
        terms.intersection(source[index + 1 : index + 3])
        for index, word in enumerate(source)
        if word in _NEGATION
    )


def _names(text: str) -> list[str]:
    tokens = list(_NAME_TOKEN.finditer(text))

    def named(index: int) -> bool:
        value = tokens[index][0]
        return value[0].isupper() and value.casefold() not in _NAME_IGNORE

    spans = []
    index = 0
    while index < len(tokens):
        if not named(index):
            index += 1
            continue
        first = index
        index += 1
        while index < len(tokens):
            start = tokens[index - 1].end()
            if text[start : tokens[index].start()].strip():
                break
            if named(index):
                index += 1
            elif (
                tokens[index][0].casefold() in _NAME_CONNECTOR
                and index + 1 < len(tokens)
                and named(index + 1)
                and not text[tokens[index].end() : tokens[index + 1].start()].strip()
            ):
                index += 2
            else:
                break
        value = tokens[first][0]
        if index - first > 1 or first > 0 or not value.isalpha() or value.isupper():
            spans.append(text[tokens[first].start() : tokens[index - 1].end()])
    return spans


def _named_context(
    question: str, anchors: list[FactEvidence], source_contains: Callable[[str, str], bool] | None
) -> tuple[set[str], set[str]]:
    sources = {anchor.source_id for anchor in anchors}
    quotes = [f" {normalize_excerpt(anchor.quote)} " for anchor in anchors]
    contextual, missing = set(), set()
    for name in _names(question):
        normalized = normalize_excerpt(name)
        if any(f" {normalized} " in quote for quote in quotes):
            continue
        if source_contains is not None and any(source_contains(source, name) for source in sources):
            contextual.update(_words(name))
        else:
            missing.add(name)
    return contextual, missing


def _token_quantity(word: str) -> bool:
    return word in _QUANTITIES or _NUMBER.fullmatch(word.lstrip("+-")) is not None


def _financial_measure(text: str) -> list[set[str]]:
    if not _MEASURE_HEAD.match(text):
        return []
    prefix = _AMOUNT_SCOPE.split(text, maxsplit=1)[0]
    # Qualifying a deposit with "refundable" does not ask for a separate refund amount.
    terms = set(_words(prefix))
    groups = [
        aliases
        for name, aliases in _PRICE_TERMS.items()
        if name != "general" and terms & {_stem(item) for item in aliases}
    ]
    if groups:
        return groups
    general = _PRICE_TERMS["general"]
    raw_words = set(normalize_excerpt(prefix).split())
    if terms & {_stem(item) for item in general} or raw_words & _CURRENCIES:
        return [general]
    return []


def _amount_in_clause(clause: str, terms: set[str]) -> bool:
    names = {_stem(term) for term in terms}
    for portion in _AMOUNT_BREAK.split(clause):
        words = normalize_excerpt(portion).split()
        mentions = [index for index, word in enumerate(words) if _stem(word) in names]
        quantities = [index for index, word in enumerate(words) if _token_quantity(word)]
        for position in mentions:
            if position > 0 and words[position - 1] == "no":
                return True
            nearby = set(words[position + 1 : position + 4])
            if nearby & {"free", "waived"}:
                return True
            for amount in quantities:
                first, last = sorted((position, amount))
                if last - first <= 7 and set(words[first + 1 : last]) <= _AMOUNT_GAP:
                    return True
    return False


def _same_object_count(clause: str, objects: tuple[str, ...]) -> bool:
    time_units = {_stem(unit) for unit in _TIME_UNITS}
    for portion in _AMOUNT_BREAK.split(clause):
        words = normalize_excerpt(_MARKED_CURRENCY.sub(" currency ", portion)).split()
        stems = tuple(_stem(word) for word in words)
        for start in range(len(words) - len(objects) + 1):
            end = start + len(objects)
            if stems[start:end] != objects:
                continue

            preceding = start - 1
            if (
                preceding >= 0
                and objects[-1] in time_units
                and words[preceding] in {"business", "calendar", "working"}
            ):
                preceding -= 1
            if (
                preceding >= 0
                and (preceding == 0 or words[preceding - 1] != "currency")
                and (words[preceding] == "no" or _integer_count(words[preceding]))
            ):
                return True

            for position in range(end + 1, min(len(words), end + 8)):
                if not _integer_count(words[position]):
                    continue
                following = stems[position + 1 : position + 2]
                if following and (following[0] in time_units or following[0] in _CURRENCIES):
                    continue
                if _COUNT_LINK.fullmatch(" ".join(words[end:position])):
                    return True
    return False


def _integer_count(word: str) -> bool:
    return re.fullmatch(r"[0-9]+(?:,[0-9]{3})*", word) is not None or word in _QUANTITIES - {
        "once",
        "twice",
    }


def _duration_supported(text: str, clauses: list[str]) -> bool:
    units = {_stem(unit) for unit in _TIME_UNITS}
    focus = []
    if re.search(r"\b(?:deadline|due date)\b", text):
        focus.append(_DURATION_FOCUS["deadline"])
    if re.search(r"\b(?:valid(?:ity)?|expir\w*|last\w*|remain\w*)\b", text):
        focus.append(_DURATION_FOCUS["validity"])
    for clause in clauses:
        for portion in _AMOUNT_BREAK.split(clause):
            if not all(re.search(pattern, portion) for pattern in focus):
                continue
            words = normalize_excerpt(portion).split()
            for index, word in enumerate(words):
                if _token_quantity(word) and any(
                    _stem(unit) in units for unit in words[index + 1 : index + 4]
                ):
                    return True
            if re.search(
                r"\b(?:immediately|instantly|without delay|indefinitely|does not expire|no expiry|no expiration)\b",
                portion,
            ):
                return True
    return False


def _operation_supported(question: str, clauses: list[str]) -> bool | None:
    matched = False
    equivalents = [{_stem(word) for word in group} for group in _PROPERTY_EQUIVALENTS]
    for pattern in _OPERATION_QUESTIONS:
        request = pattern.match(question)
        if request is None:
            continue
        matched = True
        name = _OPERATION_TAIL.split(request["property"], maxsplit=1)[0]
        terms = set(_words(name)) - _QUESTION_GENERIC
        if not terms:
            continue
        calculation = request["action"] not in {"apply", "applied"}
        for clause in clauses:
            if calculation and not _FORMULA.search(clause):
                continue
            source = set(_words(clause))
            if all(
                word in source
                or any(word in synonyms and source & synonyms for synonyms in equivalents)
                for word in terms
            ):
                return True
        return False
    return False if matched else None


def _properties_supported(
    question: str, clauses: list[str], source_terms: list[set[str]], contextual: set[str]
) -> bool:
    starts_with_condition = _INITIAL_CONDITION.match(question)
    focus = question[starts_with_condition.end() :] if starts_with_condition else question
    operation = _operation_supported(focus, clauses)
    if operation is False:
        return False
    overlap = {
        term
        for term in _words(question)
        if term.isalpha() and term not in _QUESTION_GENERIC and term not in contextual
    }
    if operation is None and not overlap.intersection(set().union(*source_terms)):
        return False

    financial = _financial_measure(focus)
    object_limit = _OBJECT_LIMIT_QUESTION.match(focus)
    duration_limit = object_limit is not None and bool(_LIMIT_IN_TIME_UNITS.search(focus))
    count_request = _NUMBER_OF_QUESTION.match(focus)
    if count_request is None and not duration_limit and not financial:
        count_request = object_limit
    if count_request is not None:
        target = _COUNT_OBJECT_END.split(focus[count_request.end() :].strip(), maxsplit=1)[0]
        objects = tuple(_words(target))
        if not objects or not any(_same_object_count(clause, objects) for clause in clauses):
            return False
    if named_count := _NAMED_COUNT_QUESTION.match(focus):
        objects = tuple(_words(named_count["object"]))
        if not objects or not any(_same_object_count(clause, objects) for clause in clauses):
            return False

    measure = _MEASURE_QUESTION.search(focus)
    asks_duration = (
        duration_limit
        or (measure is not None and measure[1] in {"long", "soon"})
        or (
            _MEASURE_HEAD.match(focus) is not None
            and any(re.search(rf"\b{term}\b", focus) for term in _DURATION_WORDS)
        )
    )
    if asks_duration and not _duration_supported(focus, clauses):
        return False

    if financial:
        if not all(
            any(_amount_in_clause(clause, names) for clause in clauses) for names in financial
        ):
            return False
        subject = _MEASURE_SUBJECT.search(focus)
        if subject:
            selected = _AMOUNT_SCOPE.split(subject[1], maxsplit=1)[0]
            subject_words = {
                term
                for term in _words(selected)
                if term.isalpha() and term not in contextual | {"rent", "singl", "item", "unit"}
            }
            if subject_words and not any(subject_words <= clause for clause in source_terms):
                return False
    elif measure is not None and measure[1] == "many":
        targets = _COUNT_SCOPE.split(focus[measure.end() :], maxsplit=1)[0]
        names = {term for term in _words(targets) if term.isalpha()}
        if not names or not any(_amount_in_clause(clause, names) for clause in clauses):
            return False
    elif measure is not None and measure[1] == "much":
        targets = _COUNT_SCOPE.split(focus[measure.end() :], maxsplit=1)[0]
        names = {term for term in _words(targets) if term.isalpha()}
        if not names or not any(_amount_in_clause(clause, names) for clause in clauses):
            return False
    return True


def verify_extractive_question(
    case: EvalCase,
    *,
    source_contains: Callable[[str, str], bool] | None = None,
) -> bool:
    """Check that each expected fact helps answer the requested information."""
    if case.category not in {"single", "cross"} or case.expected_status != "answer":
        return True

    anchors = [ref for fact in case.facts for ref in fact.evidence]
    if any(ref.source_path.casefold().endswith(".csv") for ref in anchors):
        return True
    if not anchors:
        return False
    if len(case.facts) > 1:
        focus = set(_words(case.question)) - _QUESTION_GENERIC
        if any(not focus.intersection(_words(fact.text)) for fact in case.facts):
            return False
    if case.category == "cross":
        return True

    original_question = unicodedata.normalize("NFKC", case.question)
    contextual, missing = _named_context(original_question, anchors, source_contains)
    if missing:
        return False
    question = original_question.casefold()
    clauses = [unicodedata.normalize("NFKC", ref.quote).casefold() for ref in anchors]
    joined = "\n".join(clauses)
    relative = _RELATIVE_REMAINDER.fullmatch(question)
    if (
        relative is not None
        and not _REMAINDER_QUALIFIER.search(relative["group"])
        and all(re.match(r"^the (?:other|remaining)\b", clause) for clause in clauses)
    ):
        return False
    if _IDENTITY_QUESTION.match(question) and all(
        _REQUESTS_IDENTITY.match(clause) for clause in clauses
    ):
        return False
    if purpose := _REQUIRED_FOR_PURPOSE.fullmatch(question):
        goal = r"\s+".join(map(re.escape, purpose["goal"].split()))
        source_purpose = re.compile(rf"\bto\s+{goal}\b")
        source_step = re.compile(
            rf"\b(?:must|should)\s+(?:also\s+)?{goal}(?=[,.;!?]|$|\s+(?:and|or)\b)"
        )
        if source_step.search(joined) and not source_purpose.search(joined):
            return False
    if re.search(
        r"\b(?:what|which) (?:documents?|evidence|proof|identification)\b.*"
        r"\b(?:to prove|as (?:evidence|proof)|to establish)\b",
        question,
    ) and not re.search(
        r"\b(?:as (?:evidence|proof)|qualif\w*|accept\w*|evidenced by|proven by)\b",
        joined,
    ):
        return False
    if (
        re.search(r"\band\s+(?:how|what|when|where|whether|why)\b", question)
        and len([fragment for fragment in _CLAUSE_END.split(joined) if fragment.strip()]) == 1
    ):
        return False
    quantities = r"(?:multiple|several|more than one)"
    for subject in re.findall(rf"\b{quantities}\s+([^\W\d_]+)", question):
        if not any(
            set(_words(subject)) <= set(_words(candidate))
            for candidate in re.findall(rf"\b(?:{quantities}|each|per)\s+([^\W\d_]+)", joined)
        ):
            return False
    digits = _numerals(joined)
    digits.update(
        _COUNT_WORDS[word] for word in normalize_excerpt(joined).split() if word in _COUNT_WORDS
    )
    if not _numerals(question) <= digits or not set(_CALENDAR.findall(question)) <= set(
        _CALENDAR.findall(joined)
    ):
        return False

    source_words = [_words(clause) for clause in clauses]
    source_terms = [set(words) for words in source_words]
    initial_condition = _INITIAL_CONDITION.match(question)
    conditions = _CONDITION.findall(question)
    if initial_condition is not None:
        conditions.append(initial_condition[1])
    for condition in dict.fromkeys(conditions):
        if normalize_excerpt(condition) in {"so", "not", "yes", "no"}:
            continue
        terms = set(_words(condition))
        if terms and not any(_supports_condition(terms, words) for words in source_words):
            return False

    phrases = [phrase for clause in clauses for phrase in _temporal_phrases(clause)]
    if any(
        not _contains_temporal_phrase(relation, terms, phrases)
        for relation, terms in _temporal_phrases(question)
    ):
        return False

    for noun, verb in _EFFECT_OBJECT.findall(question):
        target = _EFFECT_END.split(noun or verb, maxsplit=1)[0]
        if not any(set(_words(target)) <= terms for terms in source_terms):
            return False
    return _properties_supported(question, clauses, source_terms, contextual)
