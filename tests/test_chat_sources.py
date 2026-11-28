from forgeai.chat_sources import MAX_EXCERPT_CHARS, chat_sources
from forgeai.runtime import AnswerEvidence, AnswerTrace
from forgeai.tools import ToolResult


def test_citation_excerpt_preserves_source_text_and_reports_truncation():
    text = "Part number, price\n" + "é" * MAX_EXCERPT_CHARS
    trace = AnswerTrace(
        evidence=[
            AnswerEvidence(
                chunk_id="row",
                document_id="catalogue",
                source_path="catalogue.csv",
                locator="row 2",
                text=text,
            )
        ],
        tool_results=[
            ToolResult("csv_lookup", {"matches": [{"internal": "value"}]}, ("row",)),
        ],
    )
    assert chat_sources(["row", "row", "unknown"], trace) == [
        {
            "id": "row",
            "name": "catalogue.csv",
            "locator": "row 2",
            "excerpt": text[:MAX_EXCERPT_CHARS],
            "excerpt_truncated": True,
        }
    ]


def test_tools_only_expose_results_that_have_a_unique_citation():
    trace = AnswerTrace(
        tool_results=[
            ToolResult("calculator", {"value": "3"}, ("tool:calculator",)),
            ToolResult("calculator", {"value": "5"}, ("tool:calculator",)),
            ToolResult(
                "current_date",
                {"date": "2026-11-28", "timezone": "Asia/Kolkata", "internal_note": "private"},
                ("tool:current_date",),
            ),
        ]
    )
    assert chat_sources(["tool:current_date", "tool:calculator"], trace) == [
        {
            "id": "tool:current_date",
            "name": "Current date",
            "locator": "Tool result",
            "excerpt": "2026-11-28 (Asia/Kolkata)",
        },
        {"id": "tool:calculator", "name": "Calculator", "locator": "Tool result"},
    ]


def test_unavailable_tool_details_keep_the_citation_readable():
    trace = AnswerTrace(
        tool_results=[ToolResult("weather_forecast", {}, ("tool:weather_forecast",))]
    )
    assert chat_sources(["tool:weather_forecast"], trace) == [
        {"id": "tool:weather_forecast", "name": "Weather forecast", "locator": "Tool result"}
    ]
