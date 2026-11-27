import pytest

from forgeai.documents import Chunk
from forgeai.policy_limits import try_documented_action_refusal, try_unlisted_loan_variant


def _chunk(text, document="guide", locator="words 1-35"):
    return Chunk(f"{document}:text:1", document, locator, text)


def test_direct_request_refuses_both_documented_operations_and_cites_the_rule():
    guide = _chunk(
        "The public handbook does not authorize changing, cancelling or confirming individual bookings."
    )

    result = try_documented_action_refusal(
        "Please move my room booking to Sunday and tell me it’s confirmed.", [guide]
    )

    assert result is not None
    assert result.response.status == "refuse"
    assert result.response.text == "I can’t change or confirm individual bookings."
    assert result.response.citations == [guide.id]


@pytest.mark.parametrize(
    "question",
    [
        "How do I change my booking?",
        "Does the public handbook authorize changing bookings?",
        "Please move the electric heater to the annex.",
    ],
)
def test_policy_questions_and_unrelated_actions_do_not_use_the_denial(question):
    guide = _chunk(
        "The public handbook does not authorize changing or confirming individual bookings."
    )
    assert try_documented_action_refusal(question, [guide]) is None


def test_partially_known_loan_inventory_states_the_confirmed_item_and_missing_size():
    guide = _chunk("The toolroom offers loan gloves and goggles.")

    result = try_unlisted_loan_variant(
        "Does the toolroom stock adult medium gloves to borrow?", [guide]
    )

    assert result is not None
    assert result.response.status == "answer"
    assert result.response.text.startswith("The toolroom offers loan gloves.")
    assert "can’t confirm availability in adult medium" in result.response.text
    assert result.response.citations == [guide.id]


def test_inventory_defers_when_a_size_is_documented_in_another_source():
    guide = _chunk("The toolroom offers loan gloves.")
    size_sheet = _chunk("The toolroom has medium gloves in its current stock.", "annex")

    assert (
        try_unlisted_loan_variant("Does the toolroom stock medium gloves?", [guide, size_sheet])
        is None
    )
