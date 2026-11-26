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
        ("How long is my initial loan for books?", "Which type of card do you have?"),
        ("How many books am I allowed at a time?", "Which type of card do you have?"),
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


def test_matching_count_limit_gives_an_open_personal_question() -> None:
    left = "A standard account allows up to two active reservations at a time."
    right = "A team account permits up to four active reservations at a time."
    assert list(contrast_questions("standard account", left, "team account", right)) == [
        (
            "How many active reservations am I allowed at a time?",
            "Which type of account do you have?",
        )
    ]


@pytest.mark.parametrize(
    "right",
    [
        "A team account allows up to 2 active reservations at a time.",
        "A team account allows up to four pending reservations at a time.",
        "A team account allows up to four active reservations at a time on weekends.",
        "A team account allows up to four active reservations per venue.",
        "A team account allows up to four active reservations at a time, with a grace period of 5 days.",
    ],
)
def test_count_requires_same_object_and_conditions(right: str) -> None:
    left = "A standard account allows up to two active reservations at a time."
    assert list(contrast_questions("standard account", left, "team account", right)) == []


def test_matching_charges_preserve_overdue_condition_and_ignore_parallel_caps() -> None:
    left = "An overdue book incurs INR 5 per calendar day, capped at INR 50 per book."
    right = "An overdue activity kit incurs INR 20 per calendar day, capped at INR 200 per kit."
    assert list(contrast_questions("an overdue book", left, "overdue activity kit", right)) == [
        (
            "How much am I charged per calendar day for my overdue item?",
            "Which type of overdue item are you asking about?",
        )
    ]


def test_matching_charges_accept_explicit_charged_or_incurs_predicates() -> None:
    left = "A basic berth incurs $3.50 per hour."
    right = "A premium berth is charged $4.75 per hour."
    assert list(contrast_questions("basic berth", left, "premium berth", right)) == [
        (
            "How much am I charged per hour for my berth?",
            "Which type of berth are you asking about?",
        )
    ]


@pytest.mark.parametrize(
    "right",
    [
        "The premium berth is charged $3.50 per hour.",
        "The premium berth is charged EUR 4.75 per hour.",
        "The premium berth is charged $4.75 per day.",
        "The premium berth is charged $4.75 per hour on weekends.",
        "The premium berth is charged $4.75 per hour, capped at $90 per berth.",
        "The premium berth is charged 4.75 per hour.",
    ],
)
def test_charge_requires_same_currency_period_and_rule_context(right: str) -> None:
    left = "A basic berth incurs $3.50 per hour."
    assert list(contrast_questions("basic berth", left, "premium berth", right)) == []
