from pathlib import Path

import pytest

from forgeai.documents import Chunk, load_corpus
from forgeai.prose_clarification import try_prose_clarification

LIMITS = (
    "## Reserving studio rooms\n\n"
    "A Basic pass allows up to two studio rooms at a time. "
    "A Team pass permits up to four studio rooms at a time. "
    "A Partner pass permits up to six studio rooms at a time."
)
RATES = (
    "A reserved berth incurs USD 8 per calendar hour, capped at USD 40 per berth. "
    "A reserved bay is charged USD 6 per calendar hour, capped at USD 30 per bay."
)


def _chunk(text, document="policy"):
    return Chunk(f"{document}:text:1", document, "words 1-120", text)


@pytest.mark.parametrize("qualifier", ["", ", if I'm an ordinary member"])
def test_personal_count_asks_for_missing_tier(qualifier):
    chunk = _chunk(LIMITS)
    result = try_prose_clarification(
        f"How many studio rooms can I reserve at once with my pass{qualifier}?", [chunk]
    )

    assert result is not None
    assert result.response.status == "clarify"
    assert result.response.text == "Do you mean Basic pass, Team pass, or Partner pass?"
    assert result.response.citations == [chunk.id]
    assert result.evidence == (chunk,)


@pytest.mark.parametrize(
    "question",
    [
        "How many studio rooms can I reserve at once with my Team pass?",
        "How many studio rooms can I reserve at once with my pass, if I'm a team member?",
        "How many studio rooms can I reserve at once with my pass, if I'm an ordinary Team member?",
        "How many studio rooms can I cancel at once with my pass?",
        "How many rehearsal rooms can I reserve at once with my pass?",
        "Compare how many studio rooms I can reserve with a Basic pass and a Team pass.",
    ],
)
def test_personal_count_defers_when_tier_action_or_subject_does_not_match(question):
    assert try_prose_clarification(question, [_chunk(LIMITS)]) is None


@pytest.mark.parametrize(
    "text",
    [
        LIMITS.replace("## Reserving studio rooms", "## Canceling studio rooms"),
        LIMITS.replace("at a time. A", "at a time.\n\nA"),
        LIMITS.replace("up to four", "up to two").replace("up to six", "up to two"),
        LIMITS.replace("four studio rooms at a time.", "four studio rooms at a time on Sundays."),
        LIMITS + "\n\nAn ordinary member always has a Basic pass.",
    ],
)
def test_personal_count_requires_co_located_parallel_limits_without_resolved_context(text):
    query = "How many studio rooms can I reserve at once with my pass, if I'm an ordinary member?"
    assert try_prose_clarification(query, [_chunk(text)]) is None


def test_personal_rate_asks_for_one_referent_using_matching_source_rules():
    chunk = _chunk(RATES)
    result = try_prose_clarification(
        "How much does a reserved item cost per hour for me, if I have a berth "
        "or a bay that is reserved?",
        [chunk],
    )

    assert result is not None
    assert result.response.status == "clarify"
    assert result.response.text == "Do you mean reserved berth or reserved bay?"
    assert result.response.citations == [chunk.id]


@pytest.mark.parametrize(
    "rates",
    [
        RATES.replace("reserved bay", "occupied bay"),
        RATES.replace("per calendar hour", "per day", 1),
        RATES.replace("USD 6", "USD 8"),
        RATES.replace("USD 6", "EUR 6"),
        RATES.replace(". A reserved bay", ".\n\nA reserved bay"),
    ],
)
def test_personal_rate_defers_if_source_rules_differ_in_topic_or_conditions(rates):
    question = (
        "How much does a reserved item cost per hour for me, if I have a berth "
        "or a bay that is reserved?"
    )
    assert try_prose_clarification(question, [_chunk(rates)]) is None


def test_rate_comparison_and_multiple_source_contexts_defer():
    assert (
        try_prose_clarification(
            "How much do both the reserved berth and reserved bay cost per hour?", [_chunk(RATES)]
        )
        is None
    )
    question = (
        "How much does a reserved item cost per hour for me, if I have a berth "
        "or a bay that is reserved?"
    )
    assert try_prose_clarification(question, [_chunk(RATES), _chunk(RATES, "other_policy")]) is None


def test_studio_check_in_asks_which_preparation_path_applies():
    corpus = load_corpus(Path(__file__).parent / "fixtures" / "rehearsal" / "docs")
    question = "Do I need to check in at the studio?"

    result = try_prose_clarification(question, corpus.search(question))

    assert result is not None
    assert result.response.status == "clarify"
    assert "Live presenters" in result.response.text
    assert "Prerecorded shows" in result.response.text
    assert len(result.evidence) == 1
    [evidence] = result.evidence
    assert "Live presenters must check in at the studio 15 minutes before transmission." in (
        evidence.text
    )
    assert "Prerecorded shows do not require studio check-in." in evidence.text
    assert result.response.citations == [evidence.id]


OBLIGATIONS = (
    "## Preparing to ride\n\n"
    "Onsite riders must sign in at the depot 10 minutes before departure. "
    "Remote riders need not sign in at the depot."
)


@pytest.mark.parametrize(
    "question",
    [
        "Do I need to sign in at the depot?",
        "Do we have to sign-in at the depot?",
        "Must I sign in at the depot?",
        "Am I required to sign in at the depot?",
        "Are we required to sign in at the depot?",
    ],
)
def test_personal_obligation_supports_equivalent_question_forms(question):
    chunk = _chunk(OBLIGATIONS)
    result = try_prose_clarification(question, [chunk])

    assert result is not None
    assert result.response.status == "clarify"
    assert (
        result.response.text == "Which applies to your situation, Onsite riders or Remote riders?"
    )
    assert result.response.citations == [chunk.id]


@pytest.mark.parametrize(
    "question",
    [
        "Do I need to sign in at the depot as a remote rider?",
        "As an onsite rider, must I sign in at the depot?",
        "Do both onsite and remote riders need to sign in at the depot?",
        "Do I need to sign in at the garage?",
        "Do I need to check out at the depot?",
        "Do I need to sign in at the depot if I have already signed online?",
    ],
)
def test_personal_obligation_defers_for_explicit_conditions_and_unrelated_actions(question):
    assert try_prose_clarification(question, [_chunk(OBLIGATIONS)]) is None


@pytest.mark.parametrize(
    "policy",
    [
        OBLIGATIONS.replace("Remote riders", "Onsite riders"),
        OBLIGATIONS.replace("Onsite riders", "All riders"),
        OBLIGATIONS.replace("need not", "must"),
        OBLIGATIONS.replace("need not", "must not"),
        OBLIGATIONS.replace("need not sign in", "need not check out"),
        OBLIGATIONS.replace(". Remote riders", ".\n\nRemote riders"),
        OBLIGATIONS.replace("Onsite riders", "Example riders"),
    ],
)
def test_personal_obligation_requires_distinct_qualifiers_and_parallel_rules(policy):
    assert try_prose_clarification("Must I sign in at the depot?", [_chunk(policy)]) is None


def test_personal_obligation_defers_when_several_source_contexts_match():
    assert (
        try_prose_clarification(
            "Must I sign in at the depot?",
            [_chunk(OBLIGATIONS), _chunk(OBLIGATIONS, "other-source")],
        )
        is None
    )
