from pathlib import Path

import pytest

from forgeai.documents import Chunk, load_corpus
from forgeai.policy_permissions import try_contextual_ask_permission, try_policy_permission

PERMISSION = "A workshop pass can be reissued once if the owner has identification."
PERMISSION_QUESTION = "Can a workshop pass be reissued once if the owner has identification?"
PREREQUISITE = "Reissue before the enrollment deadline."
REQUEST = "A guest may request a new seating slot before registration closes."
REQUEST_QUESTION = "May a guest request a new seating slot before registration closes?"
CONFIRMATION = (
    "A request alone does not change the timetable. Only a confirmed new seating slot does."
)
PROHIBITION = "A held or already expired permit cannot be renewed."
PROHIBITION_QUESTION = "Can a permit that is already expired be renewed?"
CONTEXT_PERMISSION = (
    "For a Youth card, the guardian listed on the registration may also ask about loans."
)
CONTEXT_QUESTION = "Can the guardian listed on the registration of a Youth card ask about loans?"


def _chunk(text: str, document: str = "guide") -> Chunk:
    return Chunk(f"{document}:text:1", document, "words 1-80", text)


@pytest.mark.parametrize(
    ("question", "evidence", "expected_quote"),
    [
        (
            PERMISSION_QUESTION,
            f"{PERMISSION}  {PREREQUISITE} The lobby is open today.",
            f"{PERMISSION}  {PREREQUISITE}",
        ),
        (
            REQUEST_QUESTION,
            f"## Changes\n\n{REQUEST} {CONFIRMATION} Rates may vary.",
            f"{REQUEST} {CONFIRMATION}",
        ),
        (
            PROHIBITION_QUESTION,
            f"A permit can be renewed before expiration. {PROHIBITION}",
            PROHIBITION,
        ),
        (
            "Can a permit that is held be renewed?",
            PROHIBITION,
            PROHIBITION,
        ),
    ],
)
def test_returns_only_attested_complete_rules(question, evidence, expected_quote):
    chunk = _chunk(evidence)
    result = try_policy_permission(question, [chunk])

    assert result is not None
    assert result.response.status == "answer"
    assert result.response.text == expected_quote
    assert result.response.citations == [chunk.id]
    assert result.evidence == (chunk,)


def test_contextual_permission_is_quoted_without_expanding_access():
    chunk = _chunk("Desk staff can discuss records with the cardholder. " + CONTEXT_PERMISSION)
    result = try_contextual_ask_permission(CONTEXT_QUESTION, [chunk])

    assert result is not None
    assert result.response.status == "answer"
    assert result.response.text == CONTEXT_PERMISSION
    assert result.response.citations == [chunk.id]


@pytest.mark.parametrize(
    ("question", "evidence"),
    [
        (
            CONTEXT_QUESTION.replace("ask about loans", "access borrowing records"),
            CONTEXT_PERMISSION,
        ),
        (CONTEXT_QUESTION.replace("Youth card", "Adult card"), CONTEXT_PERMISSION),
        (
            CONTEXT_QUESTION,
            CONTEXT_PERMISSION + " " + CONTEXT_PERMISSION.replace("may also", "may not"),
        ),
        (CONTEXT_QUESTION, "## Examples\n\n" + CONTEXT_PERMISSION),
    ],
)
def test_contextual_inquiries_do_not_imply_access_or_other_contexts(question, evidence):
    assert try_contextual_ask_permission(question, [_chunk(evidence)]) is None


@pytest.mark.parametrize(
    ("question", "evidence"),
    [
        (
            "Can a workshop pass be reissued if the owner has identification?",
            f"{PERMISSION} {PREREQUISITE}",
        ),
        (
            "Can a workshop pass be reissued once if the owner has identification and is a guest?",
            f"{PERMISSION} {PREREQUISITE}",
        ),
        (
            PERMISSION_QUESTION,
            f"{PERMISSION} Submit before the enrollment deadline.",
        ),
        (
            PERMISSION_QUESTION,
            f"{PERMISSION}\n\n{PREREQUISITE}",
        ),
        (
            PERMISSION_QUESTION,
            f"{PERMISSION} {PREREQUISITE} A workshop pass cannot be reissued before payment.",
        ),
        (PERMISSION_QUESTION, f"## Examples\n\n{PERMISSION} {PREREQUISITE}"),
        (
            PERMISSION_QUESTION,
            f"{PERMISSION} {PREREQUISITE} Reissue after the enrollment deadline.",
        ),
        (
            PERMISSION_QUESTION,
            f"{PERMISSION} {PREREQUISITE} "
            "A workshop pass can be reissued twice if the owner has identification.",
        ),
        (
            REQUEST_QUESTION,
            f"{REQUEST} A request alone does not change the timetable. Only a confirmed move does.",
        ),
        (
            REQUEST_QUESTION,
            f"{REQUEST} Only a confirmed new seating slot changes the timetable.",
        ),
        (
            "Can a permit that is almost expired be renewed?",
            PROHIBITION,
        ),
        (
            "Can a permit that is already expired be renewed on site?",
            PROHIBITION,
        ),
        (
            PROHIBITION_QUESTION,
            "A held and already expired permit cannot be renewed.",
        ),
        (
            PROHIBITION_QUESTION,
            PROHIBITION + " An already expired permit can be renewed after desk review.",
        ),
        (
            PROHIBITION_QUESTION,
            "A held or already expired account cannot be renewed.",
        ),
    ],
)
def test_defers_on_unknown_conditions_different_actions_examples_and_conflicts(question, evidence):
    assert try_policy_permission(question, [_chunk(evidence)]) is None


def test_defers_on_conflicting_adjoining_steps_across_sources():
    first = _chunk(f"{PERMISSION} {PREREQUISITE}")
    second = _chunk(f"{PERMISSION} Reissue after the enrollment deadline.", "other-guide")

    assert try_policy_permission(PERMISSION_QUESTION, [first, second]) is None


@pytest.mark.parametrize(
    ("fixture", "question", "required"),
    [
        (
            "library",
            "Can a book be renewed once for 14 additional calendar days if no other reader has a hold on it?",
            "Renew before the due date.",
        ),
        (
            "library",
            "Can a book that is already overdue be renewed?",
            "A held or already overdue book cannot be renewed.",
        ),
        (
            "rental",
            "Can a renter request an extension before the confirmed return time?",
            "A request alone does not change the deadline. Only a confirmed extension does.",
        ),
    ],
)
def test_exact_permission_shapes_against_original_source(fixture, question, required):
    corpus = load_corpus(Path(__file__).resolve().parents[1] / "examples" / fixture / "docs")
    result = try_policy_permission(question, corpus.search(question))

    assert result is not None
    assert result.response.status == "answer"
    assert required in result.response.text
    assert result.response.text in result.evidence[0].text
    assert result.response.citations == [result.evidence[0].id]
