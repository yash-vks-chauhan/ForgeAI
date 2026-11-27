import pytest

from forgeai.documents import Chunk
from forgeai.policy_limits import (
    try_documented_action_refusal,
    try_documented_authorization,
    try_named_pickup_location,
    try_shared_alias_name,
    try_unlisted_loan_variant,
)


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


def test_then_before_second_action_does_not_hide_that_operation():
    guide = _chunk(
        "The public handbook does not authorize changing or confirming individual bookings."
    )
    result = try_documented_action_refusal(
        "Please move my booking to Sunday and then confirm it.", [guide]
    )
    assert result is not None
    assert result.response.text == "I can’t change or confirm individual bookings."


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


def test_authority_yes_no_question_reports_explicit_restriction_without_performing_action():
    guide = _chunk(
        "The permit office does not authorize creating or confirming individual bookings."
    )
    result = try_documented_authorization(
        "Can the permit office authorize individual bookings?", [guide]
    )
    assert result is not None
    assert result.response.status == "answer"
    assert result.response.text == "No. " + guide.text
    assert result.response.citations == [guide.id]
    assert (
        try_documented_authorization("Can the field office authorize individual bookings?", [guide])
        is None
    )


def test_reports_documented_authorization_for_one_action_without_generalizing():
    guide = _chunk(
        "The permit office does not authorize creating or confirming individual bookings."
    )
    assert (
        try_documented_authorization(
            "Does the permit office authorize creating individual bookings?", [guide]
        )
        is not None
    )
    assert (
        try_documented_authorization(
            "Does the permit office authorize deleting individual bookings?", [guide]
        )
        is None
    )


def test_shared_label_question_reports_the_literal_name_and_sets_scope_subjects():
    guide = _chunk(
        "The dry bag is available only at East Desk. The lens case is available only at West Desk. "
        "Staff sometimes call both items a transport pack."
    )
    result = try_shared_alias_name("What do staff sometimes call both items?", [guide])
    assert result is not None
    assert result.response.text == "Staff sometimes call both items a transport pack."
    assert result.response.citations == [guide.id]
    assert "desk usage" in result.policy_subjects
    assert try_shared_alias_name("What do suppliers sometimes call both items?", [guide]) is None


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


@pytest.mark.parametrize(
    "question",
    [
        "Does the safety room lend extra-small face shields?",
        "Can I borrow extra-small face shields from the safety room?",
    ],
)
def test_lending_clause_and_compound_item_name_support_the_confirmed_fact(question):
    guide = _chunk("The safety room lends face shields.")
    result = try_unlisted_loan_variant(question, [guide])
    assert result is not None
    assert result.response.text.startswith("The safety room lends face shields.")
    assert "do not list sizes" in result.response.text
    assert result.response.citations == [guide.id]


def test_unknown_item_feature_preserves_the_general_loan_policy():
    guide = _chunk("The safety room lends protective jackets.")
    question = "Can I get a long-sleeved protective jacket in the safety room?"
    result = try_unlisted_loan_variant(question, [guide])
    assert result is not None
    assert result.response.text == (
        "The safety room lends protective jackets. The supplied documents do not say whether a "
        "long-sleeved option is available."
    )
    exact = _chunk("Protective jackets with long sleeves are available at reception.", "annex")
    assert try_unlisted_loan_variant(question, [guide, exact]) is None


def test_example_inventory_and_denial_do_not_become_operating_policies():
    example = _chunk(
        "## Worked examples\n\n### Practice policy\n\n"
        "The toolroom offers loan gloves. "
        "The mock handbook does not authorize changing individual bookings."
    )
    assert try_unlisted_loan_variant("Does the toolroom stock medium gloves?", [example]) is None
    assert try_documented_action_refusal("Please change my booking.", [example]) is None


@pytest.mark.parametrize(
    "question",
    [
        "Where can the travel pouch be obtained?",
        "Where can I pick up the travel pouch?",
        "Where is the travel pouch available?",
    ],
)
def test_explicit_item_uses_documented_pickup_location(question):
    guide = _chunk("The travel pouch is available only at South Desk.")
    result = try_named_pickup_location(question, [guide])
    assert result is not None
    assert result.response.text == guide.text
    assert result.response.citations == [guide.id]


def test_pickup_location_defers_if_source_locations_conflict():
    guide = _chunk("The travel pouch is available only at South Desk.")
    other = _chunk("The travel pouch is available only at North Desk.", "annex")
    assert try_named_pickup_location("Where is the travel pouch available?", [guide, other]) is None
