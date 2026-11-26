from forgeai.policy_actions import action_contrast_questions


def test_same_permission_with_conditional_and_independent_roles() -> None:
    result = list(
        action_contrast_questions(
            "junior archivist",
            "A junior archivist may archive the daily record only while a reviewer is present.",
            "senior archivist",
            "A senior archivist may archive the daily record independently.",
        )
    )
    assert result == [
        (
            "What conditions apply when I archive the daily record?",
            "Which applies to you, junior archivist or senior archivist?",
        )
    ]


def test_adjacent_actions_or_inexact_role_labels_do_not_match() -> None:
    conditional = "A junior archivist may archive the daily record only if attendance is confirmed."
    independent = "A senior archivist may archive the daily record alone."
    unrelated = "A senior archivist may open the daily record alone."
    assert not list(
        action_contrast_questions("junior archivist", conditional, "senior archivist", unrelated)
    )
    assert not list(
        action_contrast_questions("archivist", conditional, "senior archivist", independent)
    )
    assert not list(
        action_contrast_questions("junior", conditional, "senior archivist", independent)
    )


def test_same_filing_object_with_different_grounded_timing() -> None:
    interval = "A local analyst files the field log within 3 hours of leaving the site."
    together = "A visiting analyst submits the field log with the samples, in the same delivery."
    assert list(
        action_contrast_questions("local analyst", interval, "visiting analyst", together)
    ) == [
        (
            "When should I file the field log?",
            "Which applies to you, local analyst or visiting analyst?",
        )
    ]
    unrelated = together.replace("field log", "lab notes")
    assert not list(
        action_contrast_questions("local analyst", interval, "visiting analyst", unrelated)
    )
    ambiguous_attachment = together.replace(", in the same delivery", "")
    assert not list(
        action_contrast_questions(
            "local analyst", interval, "visiting analyst", ambiguous_attachment
        )
    )


def test_required_action_and_explicitly_exempt_same_site() -> None:
    required = "Market reporters must sign in at the office 10 minutes before the shift."
    exempt = "Remote contributors do not require office sign-in."
    assert list(
        action_contrast_questions("Market reporters", required, "Remote contributors", exempt)
    ) == [
        (
            "Do I need to sign in at the office?",
            "Which applies to you, Market reporters or Remote contributors?",
        )
    ]
    assert not list(
        action_contrast_questions(
            "Market reporters", required, "Remote contributors", exempt.replace("office", "studio")
        )
    )
