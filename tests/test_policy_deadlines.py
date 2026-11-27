import pytest

from forgeai.policy_deadlines import DeadlineOption, deadline_contrasts

EAST = "A case checked out from East Desk is due 20 minutes after its slot closes."
RIVER = "A case checked out from River Desk is due 10 minutes after its slot closes."


def test_derives_a_focused_personal_deadline_question_from_exact_quotes():
    wrapped_east = EAST.replace("20 minutes", "20\nminutes")
    text = (
        "# Checkout rules\n\nReturn each case to its actual checkout desk. "
        f"{wrapped_east}\n{RIVER}\n\n"
        "Apply the same intervals when the checkout desk changes."
    )

    (contrast,) = deadline_contrasts(text)

    assert contrast.subject == "case"
    assert contrast.question == "How long after the slot closes is my case due?"
    assert contrast.clarification == "Was your case checked out from East Desk or River Desk?"
    assert contrast.options == (
        DeadlineOption("East Desk", wrapped_east),
        DeadlineOption("River Desk", RIVER),
    )


def test_supports_other_parallel_before_event_deadlines_and_written_numbers():
    first = "A travel form submitted through the Main Office is due one business day before a visit begins."
    second = (
        "A travel form submitted through the Annex Office is due two business days "
        "before a visit begins."
    )

    (contrast,) = deadline_contrasts(f"{first}\n\n{second}")

    assert contrast.question == "How long before a visit begins is my travel form due?"
    assert (
        contrast.clarification
        == "Was your travel form submitted through Main Office or Annex Office?"
    )
    assert [option.quote for option in contrast.options] == [first, second]


@pytest.mark.parametrize(
    "other",
    [
        RIVER.replace("10 minutes", "twenty minutes"),
        RIVER.replace("River Desk", "East Desk"),
        RIVER.replace("River Desk", "East Desk Annex"),
        RIVER.replace("case", "suitcase"),
        RIVER.replace("checked out from", "ordered from"),
        RIVER.replace("minutes", "days"),
        RIVER.replace("after", "before"),
        RIVER.replace("closes", "opens"),
        RIVER.replace("its slot closes", "its slot closes if it is Monday"),
        RIVER.rstrip("."),
    ],
)
def test_needs_distinct_labels_and_different_delays_for_the_same_complete_rule(other):
    assert list(deadline_contrasts(f"{EAST} {other}")) == []


def test_declines_a_third_choice_or_conflicting_scope():
    third = RIVER.replace("River Desk", "West Desk").replace("10 minutes", "15 minutes")
    immediate = third.replace("15 minutes after its slot closes", "immediately")
    assert list(deadline_contrasts(f"{EAST} {RIVER} {third}")) == []
    assert list(deadline_contrasts(f"{EAST} {RIVER} {immediate}")) == []
    assert list(deadline_contrasts(f"## Branch A\n{EAST}\n## Branch B\n{RIVER}")) == []


def test_ignores_hypothetical_headings_and_examples_in_policy_text():
    examples = f"## Worked examples\n### East and River\n{EAST} {RIVER}"
    assert list(deadline_contrasts(examples)) == []
    assert (
        list(
            deadline_contrasts(
                f"This section illustrates the guidance. For example: {EAST} {RIVER}"
            )
        )
        == []
    )

    real_rules = f"# Published policy\n{EAST} {RIVER}\n\n{examples}"
    (contrast,) = deadline_contrasts(real_rules)
    assert contrast.question == "How long after the slot closes is my case due?"
