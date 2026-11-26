from forgeai.intake_scope import preserve_explicit_topics


def test_missing_requirements_survive_an_intake_draft() -> None:
    brief = (
        "Build a desk assistant. Explain borrowing periods. Explain branch opening hours as well."
    )
    assert preserve_explicit_topics(brief, ["Borrowing periods"]) == [
        "Branch opening hours",
        "Borrowing periods",
    ]


def test_explicit_list_preserves_each_missing_requirement() -> None:
    brief = (
        "Help counter staff calculate quotes, and explain pickup, returns, extensions, "
        "late fees, and cancellations from the supplied rental terms."
    )
    assert preserve_explicit_topics(brief, ["Pickup requirements", "Cancellation terms"]) == [
        "Returns",
        "Extensions",
        "Late fees",
        "Pickup requirements",
        "Cancellation terms",
    ]


def test_explicit_requirement_takes_priority_when_the_draft_is_full() -> None:
    brief = "Describe after-hours access."
    output = preserve_explicit_topics(brief, [f"Existing topic {n}" for n in range(16)])
    assert output[0] == "After-hours access"
    assert len(output) == 16
