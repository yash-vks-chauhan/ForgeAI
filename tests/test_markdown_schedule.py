import pytest

from forgeai.documents import load_corpus
from forgeai.markdown_schedule import markdown_schedule_cases

_HEADER = "| Slot | Venue | Opens | Closes |"
_DIVIDER = "| --- | --- | --- | --- |"
_FIRST = "| A-Early | North Hall | 08:05 | 09:20 |"
_SECOND = "| A-Late | North Hall | 14:30 | 16:00 |"
_THIRD = "| R-PM | Terrace | 12:10 | 15:00 |"


def _table(*rows):
    return "\n".join((_HEADER, _DIVIDER, *rows))


def test_schedule_uses_declared_columns_and_exact_rows_across_chunks(tmp_path):
    text = _table(_FIRST, _SECOND, _THIRD)
    (tmp_path / "schedule.md").write_text(text)
    corpus = load_corpus(tmp_path, chunk_words=16, overlap_words=10)

    [case] = markdown_schedule_cases(corpus)
    assert case.question == "What are the opening and closing times for my slot at North Hall?"
    assert case.clarification == "Which slot at North Hall are you assigned to, A-Early or A-Late?"
    assert case.document.path == "schedule.md"
    assert [option.label for option in case.options] == ["A-Early", "A-Late"]
    assert [option.quote for option in case.options] == [_FIRST, _SECOND]
    assert all(option.quote in option.chunk.text for option in case.options)
    assert case.options[0].chunk != case.options[1].chunk
    assert case.matches(case.question.lower())
    assert not case.matches(case.question.removesuffix("?") + " A-Early?")


@pytest.mark.parametrize("reorder", [False, True])
def test_schedule_recognizes_headers_without_using_positions_or_row_order(tmp_path, reorder):
    rows = ["09:20 | North Hall | A-Early | 08:05", "16:00 | North Hall | A-Late | 08:05"]
    if reorder:
        rows.reverse()
    path = tmp_path / "schedule.md"
    path.write_text(
        "\n".join(("End time | Location | Slot ID | Start time", ":--- | --- | --- | ---:", *rows))
    )

    [case] = markdown_schedule_cases(load_corpus(tmp_path))
    assert case.question == "What time does my slot close at North Hall?"
    assert {option.label for option in case.options} == {"A-Early", "A-Late"}
    assert {option.quote for option in case.options} == set(rows)


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("Some prose | with a literal pipe.", id="prose-with-pipe"),
        pytest.param(_table(_FIRST, _SECOND).replace("Slot", "Name"), id="missing-slot-header"),
        pytest.param(_table(_FIRST, _SECOND).replace(_DIVIDER, _THIRD), id="invalid-divider"),
        pytest.param(f"```markdown\n{_table(_FIRST, _SECOND)}\n```", id="fenced-example"),
        pytest.param(
            _table(_FIRST, _SECOND, _THIRD.replace("Terrace", "North Hall")), id="third-slot"
        ),
        pytest.param(_table(_FIRST, _SECOND.replace("A-Late", "A-Early")), id="duplicate-slot-id"),
        pytest.param(_table(_FIRST, "| A-Bad | North Hall | 28:00 | 29:00 |"), id="invalid-times"),
        pytest.param(_table(_FIRST, "| A-Other | North Hall | 8:05 | 9:20 |"), id="same-times"),
        pytest.param(
            _table(_FIRST, _SECOND, "| A-Bad | North Hall | 11:00 |"), id="incomplete-row"
        ),
        pytest.param(
            f"{_table(_FIRST, _SECOND)}\n\n{_table(_FIRST)}", id="another-table-same-venue"
        ),
    ],
)
def test_schedule_skips_unproven_or_non_unique_forks(tmp_path, text):
    (tmp_path / "schedule.md").write_text(text)
    assert list(markdown_schedule_cases(load_corpus(tmp_path))) == []
