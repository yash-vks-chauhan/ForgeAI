import pytest

from forgeai.policy_contrasts import contrast_questions


def test_shared_loan_duration_allows_distinct_card_limits() -> None:
    left = (
        "An Adult card allows up to six books at a time, with an initial loan of 21 calendar days."
    )
    right = (
        "A Youth card allows up to three books at a time, with an initial loan of 14 calendar days."
    )
    assert list(contrast_questions("Adult card", left, "Youth card", right)) == [
        ("How long is my initial loan for books?", "Which type of card do you have?")
    ]


def test_spelled_duration_and_singular_unit_are_normalized() -> None:
    left = "A day pass has a validity period of one calendar day."
    right = "A weekly pass has a validity period of 7 calendar days."
    [(question, clarification)] = list(contrast_questions("day pass", left, "weekly pass", right))
    assert question == "How long is my validity period?"
    assert clarification == "Which type of pass do you have?"


@pytest.mark.parametrize(
    "other",
    [
        "A weekly pass has a validity period of twenty-one calendar days.",
        "A weekly pass has a validity period of 10 business days.",
        "A weekly pass has a grace period of 10 calendar days.",
        "A weekly pass has a validity period of 10 calendar days after an inspection.",
        "A visitor pass has a validity period of 10 calendar days.",
        "A weekly pass has a validity period of 1.2.3 calendar days.",
    ],
)
def test_incompatible_duration_rules_are_not_paired(other: str) -> None:
    left = "A day pass has a validity period of 21 calendar days."
    assert list(contrast_questions("day pass", left, "weekly pass", other)) == []


def test_numeric_conditions_stay_in_the_rule_signature() -> None:
    left = "If a team allows up to five visitors, a day pass has a validity period of one day."
    right = (
        "If a team allows up to six visitors, a weekly pass has a validity period of seven days."
    )
    assert list(contrast_questions("day pass", left, "weekly pass", right)) == []
