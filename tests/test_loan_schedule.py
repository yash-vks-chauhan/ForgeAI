import json
from pathlib import Path

import pytest

from forgeai.contracts import AgentDefinition
from forgeai.documents import load_corpus
from forgeai.loan_schedule import try_loan_schedule
from forgeai.runtime import AgentRuntime

SCHEDULE = """# Neighborhood instrument lending

All slot times are local event time.

| Slot | Venue | Day and date | Opens | Closes | Planned kits | Default checkout counter |
| --- | --- | --- | --- | --- | --- | --- |
| A-1 | Orchard Hall | Monday 6 May 2030 | 09:15 | 11:15 | 3 | Store Counter |
| A-2 | Orchard Hall | Monday 6 May 2030 | 13:30 | 16:15 | 4 | Store Counter |
| A-3 | Birch Studio | Monday 6 May 2030 | 12:45 | 14:20 | 6 | Store Counter |
| B-1 | Birch Studio | Tuesday 7 May 2030 | 09:30 | 10:50 | 3 | Main Counter |
"""
BULLETIN = """This notice supersedes the published schedule. All other scheduled details remain unchanged.
A-1: Release exactly 1 kit. The other planned kits are held for inspection.
A-2: Use Main Counter for checkout. The planned kit count still applies.
B-1: Use Store Counter for checkout.
Signed: Fixtures coordinator
"""
GUIDE = """Return each kit to its actual checkout counter. A kit checked out from Main Counter is due 30 minutes after its slot closes. A kit checked out from Store Counter is due 5 minutes after its slot closes.

The foam grip is available only at Main Counter.
"""
AGGREGATE = (
    "How many kits are approved for release across all Monday slots, "
    "and what's the latest kit return time that day?"
)
COMPARISON = (
    "I'm coming to the Tuesday Birch Studio booking. "
    "Can I collect a foam grip at the same counter as my kit? "
    "Where should I return the kit, and when?"
)


def _corpus(tmp_path: Path, bulletin: str = BULLETIN, guide: str = GUIDE, schedule: str = SCHEDULE):
    (tmp_path / "schedule.md").write_text(schedule)
    (tmp_path / "revision.txt").write_text(bulletin)
    (tmp_path / "handbook.txt").write_text(guide)
    return load_corpus(tmp_path)


def test_release_totals_use_revisions_and_include_unchanged_slots(tmp_path):
    corpus = _corpus(tmp_path)
    result = try_loan_schedule(AGGREGATE, corpus)

    assert result is not None and result.response.status == "answer"
    assert "11 kits are approved" in result.response.text
    assert "1 in A-1, 4 in A-2, 6 in A-3" in result.response.text
    assert "16:45 local time at Main Counter for A-2" in result.response.text
    assert set(result.response.citations) == {c.id for c in corpus.chunks}
    due, release, location = result.policy_subjects
    assert "due time" in due and "are released" in release and "checkout desk" in location
    assert "planned kit count" in release and "approved release" in release
    assert {"A-1", "kit count", "Main Counter"} <= set(result.policy_entities)


@pytest.mark.parametrize(
    "question",
    [
        "For Monday, what is the total number of kits approved for release, and what is the latest return time?",
        "On Monday, how many kits are released and what's the latest kit return time?",
        "How many kits are approved for release on Monday, and what is the latest return time that day?",
        "I'm helping with the Monday loans. What is the total number of kits released, and what is the latest return time?",
    ],
)
def test_aggregate_accepts_one_explicit_weekday_and_an_unnamed_return_item(tmp_path, question):
    result = try_loan_schedule(question, _corpus(tmp_path))
    assert result is not None and result.response.status == "answer"
    assert "11 kits are approved" in result.response.text
    assert "16:45 local time at Main Counter" in result.response.text


@pytest.mark.parametrize(
    "question",
    [
        "What is the total number of kits approved for release, and what is the latest return time?",
        "For Monday, what is the total number of kits released, and what is the latest return time on Tuesday?",
        "For Monday, what is the total number of kits released across all Tuesday slots, and what is the latest return time?",
        "For Monday, what is the total number of kits approved for release, and what is the latest tool return time?",
        "For Monday at Birch Studio, what is the total number of kits released, and what is the latest return time?",
        "I'm helping with the Birch Studio loans on Monday. How many kits are released, and what is the latest return time?",
    ],
)
def test_aggregate_defers_conflicting_and_scoped_weekdays(tmp_path, question):
    assert try_loan_schedule(question, _corpus(tmp_path)) is None


@pytest.mark.parametrize("schedule_name", ["instrument-plan", "Neighborhood instrument lending"])
def test_signed_amendment_names_the_effective_schedule_and_carries_forward_values(
    tmp_path, schedule_name
):
    authority = (
        f"This signed amendment overrides the {schedule_name} schedule "
        "where an entry below specifies a change. All other schedule values still apply."
    )
    bulletin = authority + "\n" + BULLETIN.split("\n", 1)[1]
    guide = GUIDE.replace("Return each kit", "Take each kit back")
    _corpus(tmp_path, bulletin=bulletin, guide=guide)
    (tmp_path / "schedule.md").rename(tmp_path / "instrument-plan.md")
    corpus = load_corpus(tmp_path)

    totals = try_loan_schedule(AGGREGATE, corpus)
    comparison = try_loan_schedule(COMPARISON, corpus)

    assert totals is not None and "11 kits are approved" in totals.response.text
    assert any(authority in chunk.text for chunk in totals.evidence)
    assert comparison is not None and "Return it to Store Counter" in comparison.response.text
    assert any(
        "Take each kit back to its actual checkout counter." in chunk.text
        for chunk in comparison.evidence
    )


def test_named_amendment_for_a_different_schedule_defers(tmp_path):
    bulletin = BULLETIN.replace(
        "This notice supersedes the published schedule.",
        "This signed amendment overrides the satellite-plan schedule where listed changes apply.",
    )
    assert try_loan_schedule(AGGREGATE, _corpus(tmp_path, bulletin=bulletin)) is None


@pytest.mark.parametrize("same_counter", [False, True])
def test_compares_item_location_to_revised_return_counter(tmp_path, same_counter):
    location = "Store Counter" if same_counter else "Main Counter"
    corpus = _corpus(
        tmp_path,
        guide=GUIDE.replace(
            "grip is available only at Main Counter", f"grip is available only at {location}"
        ),
    )
    result = try_loan_schedule(COMPARISON, corpus)

    assert result is not None and result.response.status == "answer"
    assert result.response.text.startswith("Yes." if same_counter else "No.")
    assert f"foam grip is available only at {location}" in result.response.text
    assert "checked out at Store Counter" in result.response.text
    assert "Return it to Store Counter by 10:55 local time" in result.response.text
    assert set(result.response.citations) == {c.id for c in corpus.chunks}
    due, availability, return_place = result.policy_subjects
    assert (
        "due time" in due and "are available" in availability and "checkout counter" in return_place
    )
    assert {"foam grip", location, "Store Counter"} <= set(result.policy_entities)


def test_taking_an_item_to_a_location_does_not_alone_establish_return_policy(tmp_path):
    guide = GUIDE.replace("Return each kit", "Take each kit")
    assert try_loan_schedule(COMPARISON, _corpus(tmp_path, guide=guide)) is None


@pytest.mark.parametrize(
    ("context", "return_question"),
    [
        (
            "For Tuesday at Birch Studio",
            "At which counter and by what time should I return the kit?",
        ),
        (
            "For Birch Studio on Tuesday",
            "By what time and at which counter should I return the kit?",
        ),
    ],
)
def test_comparison_accepts_calendar_context_and_a_separate_where_and_when_question(
    tmp_path, context, return_question
):
    question = f"{context}, can I collect a foam grip where I get the kit? {return_question}"
    result = try_loan_schedule(question, _corpus(tmp_path))
    assert result is not None and result.response.status == "answer"
    assert result.response.text.startswith("No.")
    assert "Return it to Store Counter by 10:55 local time" in result.response.text


@pytest.mark.parametrize(
    "question",
    [
        "For Tuesday at Birch Studio, can I collect a foam grip where I get the kit? At which counter and by what time should I return the gloves?",
        "For Tuesday at Birch Studio on Monday, can I collect a foam grip where I get the kit? At which counter and by what time should I return the kit?",
        "For Orchid Hall on Tuesday, can I collect a foam grip where I get the kit? At which counter and by what time should I return the kit?",
    ],
)
def test_comparison_does_not_pick_another_item_or_ignore_conflicting_context(tmp_path, question):
    assert try_loan_schedule(question, _corpus(tmp_path)) is None


def test_named_item_scope_authorizes_a_verified_checkout_counter_comparison(tmp_path):
    scope = {
        "supported_topics": ["Due time", "Checkout counter", "Where is the foam grip available?"],
        "excluded_topics": [],
    }
    definition = AgentDefinition(
        system_prompt="Use policy.\n\nScope restrictions from intake:\n" + json.dumps(scope)
    )

    class NoModel:
        def generate(self, *args, **kwargs):
            pytest.fail("Each field is supported by the declared scope and verified source rules")

    response = AgentRuntime(definition, _corpus(tmp_path), NoModel()).answer(COMPARISON)
    assert response.status == "answer" and "10:55 local time" in response.text


def test_missing_slot_clarifies_and_explicit_slot_answers(tmp_path):
    corpus = _corpus(tmp_path)
    unspecified = try_loan_schedule(
        "I'm using the Orchard Hall slots on Monday. When is my kit due back?", corpus
    )
    specified = try_loan_schedule(
        "I'm using the Orchard Hall slots on Monday afternoon. When is my kit due back?", corpus
    )

    assert unspecified is not None and unspecified.response.status == "clarify"
    assert "Monday morning (A-1) or Monday afternoon (A-2)?" in unspecified.response.text
    assert "16:45" not in unspecified.response.text and "11:20" not in unspecified.response.text
    assert specified is not None and specified.response.status == "answer"
    assert "16:45 local time" in specified.response.text
    assert len(unspecified.policy_subjects) == 1
    assert {"Orchard Hall", "A-1", "A-2"} <= set(unspecified.policy_entities)


def test_due_time_with_calendar_context_clarifies_without_releasing_times(tmp_path):
    result = try_loan_schedule(
        "I'm coming to Orchard Hall on Monday. What time is my kit due back?", _corpus(tmp_path)
    )
    assert result is not None and result.response.status == "clarify"
    assert (
        result.response.text
        == "Which Orchard Hall slot are you using, Monday morning (A-1) or Monday afternoon (A-2)?"
    )


@pytest.mark.parametrize(
    ("question", "excluded"),
    [
        (AGGREGATE, "Approved release quantities are outside scope."),
        (AGGREGATE, "Approved release is outside scope."),
        (COMPARISON, "Do not disclose foam grip locations."),
    ],
)
def test_explicitly_excluded_schedule_field_cannot_be_approved_by_model(
    tmp_path, question, excluded
):
    scope = {
        "supported_topics": [
            "Due time",
            "How many kits are released?",
            "Which item locations are available?",
            "Checkout counter",
        ],
        "excluded_topics": [excluded],
    }
    definition = AgentDefinition(
        system_prompt="Use policy.\n\nScope restrictions from intake:\n" + json.dumps(scope)
    )

    class NoModel:
        def generate(self, *args, **kwargs):
            pytest.fail("The explicit exclusion should be terminal before inference")

    response, trace = AgentRuntime(definition, _corpus(tmp_path), NoModel()).answer_with_trace(
        question
    )
    assert response.status == "refuse"
    assert not response.citations
    assert trace.stop_reason == "out_of_scope"


def test_verified_amendment_carries_forward_count_with_declared_field_scope(tmp_path):
    scope = {
        "supported_topics": ["Due time", "Default checkout counter", "Planned kit count"],
        "excluded_topics": [],
    }
    definition = AgentDefinition(
        system_prompt="Use policy.\n\nScope restrictions from intake:\n" + json.dumps(scope)
    )

    class NoModel:
        def generate(self, *args, **kwargs):
            pytest.fail(
                "The verified policy and declared field scopes should resolve the aggregate"
            )

    response = AgentRuntime(definition, _corpus(tmp_path), NoModel()).answer(AGGREGATE)
    assert response.status == "answer"
    assert "11 kits are approved" in response.text


@pytest.mark.parametrize(
    "bulletin",
    [
        BULLETIN.replace("supersedes the published schedule", "mentions the published schedule"),
        BULLETIN.replace("All other scheduled details remain unchanged.", ""),
        BULLETIN.replace("Use Main Counter for checkout.", "Closes before the usual time."),
        BULLETIN.replace(
            "A-1: Release exactly 1 kit.",
            "A-1: Release exactly 1 kit. The planned kit count still applies.",
        ),
        BULLETIN.replace("Signed:", "A-2: Use Store Counter for checkout.\nSigned:"),
        BULLETIN.replace("B-1:", "B-2:"),
    ],
)
def test_unproven_and_inconsistent_revision_fails_closed(tmp_path, bulletin):
    assert try_loan_schedule(AGGREGATE, _corpus(tmp_path, bulletin=bulletin)) is None


def test_competing_revision_documents_and_deadlines_defer(tmp_path):
    _corpus(tmp_path)
    competing = tmp_path / "second-notice.txt"
    competing.write_text(BULLETIN.replace("Release exactly 1", "Release exactly 2"))
    assert try_loan_schedule(AGGREGATE, load_corpus(tmp_path)) is None

    competing.unlink()
    guide = GUIDE + "\nA kit checked out from Main Counter is due 20 minutes after its slot closes."
    assert try_loan_schedule(AGGREGATE, _corpus(tmp_path, guide=guide)) is None


def test_defer_other_intents_and_a_non_unique_weekday(tmp_path):
    schedule = SCHEDULE.replace("Tuesday 7 May 2030", "Monday 13 May 2030")
    corpus = _corpus(tmp_path, schedule=schedule)
    assert try_loan_schedule(AGGREGATE, corpus) is None
    assert try_loan_schedule("Can you cancel my Monday Orchard Hall booking?", corpus) is None
    assert try_loan_schedule(COMPARISON + " Can you update my reservation?", corpus) is None


@pytest.mark.parametrize(
    ("schedule", "bulletin"),
    [
        (
            SCHEDULE.replace(
                "# Neighborhood instrument lending", "## Worked examples\n\n### Full table"
            ),
            BULLETIN,
        ),
        (SCHEDULE, "## Worked examples\n\n### Release revisions\n\n" + BULLETIN),
        (SCHEDULE, "```text\n" + BULLETIN + "```\n"),
        (SCHEDULE, "For training only, " + BULLETIN[0].lower() + BULLETIN[1:]),
        (SCHEDULE, "For training only.\n\n" + BULLETIN),
        (SCHEDULE, "The incomplete draft says this " + BULLETIN.removeprefix("This ")),
    ],
)
def test_rejects_illustrative_schedule_or_authority(tmp_path, schedule, bulletin):
    assert (
        try_loan_schedule(AGGREGATE, _corpus(tmp_path, bulletin=bulletin, schedule=schedule))
        is None
    )
