import pytest

from forgeai.documents import Chunk
from forgeai.policy_availability import try_policy_availability

RESTRICTED = "Hot presses are unavailable on Apprentice and Guest badges."
QUESTION = "Are hot presses available for Apprentice and Guest badgeholders?"


def _chunk(text, name="workshop"):
    return Chunk(f"{name}:text:1", name, "words 1-100", text)


@pytest.mark.parametrize(
    "question",
    [
        QUESTION,
        "Are hot presses available to Guest and Apprentice badge holders?",
        "Are the hot presses available on Apprentice and Guest badges?",
        "Are hot presses not available on Apprentice and Guest badges?",
    ],
)
def test_availability_retains_exact_negative_rule_and_source(question):
    chunk = _chunk(f"## Equipment policies\n\nInspect tools on return. {RESTRICTED}")

    result = try_policy_availability(question, [chunk])

    assert result is not None
    assert result.response.status == "answer"
    assert result.response.text == RESTRICTED
    assert result.response.citations == [chunk.id]
    assert result.evidence == (chunk,)


@pytest.mark.parametrize("polarity", ["available", "not available"])
def test_availability_matches_a_complete_statement_about_the_same_audience(polarity):
    clause = f"The soldering station is {polarity} to supervisors."
    chunk = _chunk(clause)

    result = try_policy_availability("Is the soldering station available for supervisors?", [chunk])

    assert result is not None
    assert result.response.text == clause
    assert result.response.citations == [chunk.id]


@pytest.mark.parametrize(
    "question",
    [
        "Are tools available for Apprentice and Guest badgeholders?",
        "Are hot presses available for Guest badgeholders?",
        "Are hot presses available for Apprentice or Guest badgeholders?",
        "Are hot presses available for Apprentice and Guest badgeholders on Fridays?",
        "Are hot presses available to me?",
        "Are they available for Apprentice and Guest badgeholders?",
        "Can Apprentice and Guest badgeholders use hot presses?",
    ],
)
def test_availability_defers_for_different_unresolved_or_conditional_questions(question):
    assert try_policy_availability(question, [_chunk(RESTRICTED)]) is None


@pytest.mark.parametrize(
    "source",
    [
        "Hot presses are unavailable on Apprentice and Guest badges",
        "Hot presses are unavailable on Apprentice and Guest badges until orientation.",
        "Hot presses are unavailable on Apprentice and Guest badges only at night.",
        "Cold presses are unavailable on Apprentice and Guest badges.",
        "Hot presses are unavailable on Artisan and Guest badges.",
        f'An example says "{RESTRICTED}"',
        f"## Illustrations\n\n{RESTRICTED}",
    ],
)
def test_availability_does_not_infer_a_rule_from_partial_or_unrelated_sources(source):
    assert try_policy_availability(QUESTION, [_chunk(source)]) is None


@pytest.mark.parametrize(
    "contradiction",
    [
        "Hot presses are available on Apprentice and Guest badges.",
        "Hot presses are available to Guest badge holders.",
        "Hot presses are available to Guest badge holders after orientation.",
    ],
)
def test_availability_defers_when_exact_or_overlapping_rules_disagree(contradiction):
    assert (
        try_policy_availability(QUESTION, [_chunk(RESTRICTED), _chunk(contradiction, "new")])
        is None
    )
