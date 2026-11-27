import pytest

from forgeai.documents import load_corpus
from forgeai.schedule_lookups import is_schedule_lookup_question, schedule_lookup_cases

HEADER = (
    "| Slot | Venue | Day and date | Opens | Closes | Planned kits | Default checkout counter |"
)
DIVIDER = "| --- | --- | --- | --- | --- | --- | --- |"
ROWS = (
    "| A-1 | Cedar Hall | Tuesday 7 May 2030 | 09:10 | 10:20 | 3 | West Counter |",
    "| B-1 | Quarry Studio | Wednesday | 11:10 | 13:30 | 9 | South Counter |",
    "| C-1 | River Lounge | Thursday | 15:00 | 18:30 | 1 | West Counter |",
)


def _table(*rows):
    return "\n".join((HEADER, DIVIDER, *rows))


def test_yields_atomic_fields_with_round_robin_row_and_field_variety(tmp_path):
    (tmp_path / "lending.md").write_text(_table(*ROWS))
    cases = list(schedule_lookup_cases(load_corpus(tmp_path)))
    assert len(cases) == 18
    assert [case.slot_label for case in cases[:3]] == ["A-1", "B-1", "C-1"]
    assert [case.policy_subject for case in cases[:3]] == [
        "slot venue",
        "opening time",
        "closing time",
    ]
    for case in cases:
        assert case.header.quote == HEADER and case.header.quote in case.header.chunk.text
        assert case.row.quote in ROWS and case.row.quote in case.row.chunk.text
        assert case.document.path == "lending.md"
        assert is_schedule_lookup_question(case.question) and case.matches(case.question.lower())
        assert not case.matches(case.question + " or the amended one?")
        assert case.value in case.answer and "original planning schedule" in case.question
    assert any("planned kit count" in case.policy_subjects for case in cases)
    assert any("venue for" in case.policy_subjects for case in cases)
    assert any("which day" in case.policy_subjects for case in cases)


def test_requires_literal_header_row_anchors_and_supports_split_chunks(tmp_path):
    (tmp_path / "lending.md").write_text(_table(*ROWS))
    cases = list(schedule_lookup_cases(load_corpus(tmp_path, chunk_words=40, overlap_words=28)))
    assert cases
    assert any(case.header.chunk.id != case.row.chunk.id for case in cases)
    assert all(case.header.quote in case.header.chunk.text for case in cases)
    assert all(case.row.quote in case.row.chunk.text for case in cases)


def test_competing_ids_and_ambiguous_columns_are_not_answered(tmp_path):
    (tmp_path / "lending.md").write_text(_table(*ROWS[:2]))
    (tmp_path / "another.md").write_text(_table(ROWS[0].replace("A-1", "A/1")))
    (tmp_path / "parallel.md").write_text(
        "Slot | Venue | Location | Opens | Closes\n"
        "--- | --- | --- | --- | ---\n"
        "D-1 | Hall | Garden | 12:15 | 18:30"
    )
    cases = list(schedule_lookup_cases(load_corpus(tmp_path)))
    assert {case.slot_label for case in cases} == {"B-1", "D-1"}
    assert {case.policy_subject for case in cases if case.slot_label == "D-1"} == {
        "opening time",
        "closing time",
    }


@pytest.mark.parametrize(
    ("title", "qualifier"),
    [
        ("# Original plan", "original planning schedule"),
        ("# Current plan", "supplied schedule"),
        (
            "# Office hours\n\n## Worked examples from the original plan\n\n## Open hours",
            "supplied schedule",
        ),
    ],
)
def test_source_qualifier_only_uses_an_operative_planning_heading(tmp_path, title, qualifier):
    (tmp_path / "hours.md").write_text(
        title
        + "\n\nSlot | Venue | Opens | Closes\n--- | --- | --- | ---\nT-1 | Main Hall | 09:00 | 17:00"
    )
    cases = list(schedule_lookup_cases(load_corpus(tmp_path)))
    assert len(cases) == 3
    assert all(qualifier in case.question and qualifier in case.answer for case in cases)


def test_illustrative_tables_and_invalid_values_are_not_used(tmp_path):
    (tmp_path / "lending.md").write_text(
        "# Worked examples\n\n"
        + _table(ROWS[0])
        + "\n\n# Official\n\n"
        + "```md\n"
        + _table(ROWS[1])
        + "\n```\n\n"
        + _table(ROWS[2].replace("15:00", "25:00").replace("River Lounge", "TBD"))
    )
    cases = list(schedule_lookup_cases(load_corpus(tmp_path)))
    assert {case.slot_label for case in cases} == {"C-1"}
    assert not {"opening time", "slot venue"}.intersection(case.policy_subject for case in cases)
