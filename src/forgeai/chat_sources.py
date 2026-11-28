"""Prepare display citations from the evidence attached to a chat answer."""

from collections import defaultdict
from typing import NotRequired, TypedDict

from forgeai.runtime import AnswerTrace
from forgeai.tools import ToolResult

MAX_EXCERPT_CHARS = 2400


class ChatSource(TypedDict):
    id: str
    name: str
    locator: str
    excerpt: NotRequired[str]
    excerpt_truncated: NotRequired[bool]


def _source(reference: str, name: str, locator: str, excerpt: str) -> ChatSource:
    source: ChatSource = {"id": reference, "name": name, "locator": locator}
    if excerpt.strip():
        source["excerpt"] = excerpt[:MAX_EXCERPT_CHARS]
        if len(excerpt) > MAX_EXCERPT_CHARS:
            source["excerpt_truncated"] = True
    return source


def _calculation_lines(data: dict) -> str:
    lines = []
    for item in data.get("results", [data]):
        value = item.get("value")
        if value is None:
            continue
        expression, label = item.get("expression"), item.get("label")
        calculation = f"{expression} = {value}" if expression else str(value)
        lines.append(f"{label}: {calculation}" if label else calculation)
    return "\n".join(lines)


def _tool_excerpt(result: ToolResult) -> str:
    data = result.data
    if result.tool_id == "calculator":
        return _calculation_lines(data)
    if result.tool_id == "current_date":
        return f"{data['date']} ({data['timezone']})"
    if result.tool_id == "weather_forecast":
        forecast = data["forecast"]
        return "\n".join(
            f"{day} ({data['timezone']}): high {high if high is not None else 'unavailable'} "
            f"{data['temperature_unit']}, low {low if low is not None else 'unavailable'} "
            f"{data['temperature_unit']}, precipitation "
            f"{rain if rain is not None else 'unavailable'} {data['precipitation_unit']}"
            for day, high, low, rain in zip(
                forecast["time"],
                forecast["temperature_2m_max"],
                forecast["temperature_2m_min"],
                forecast["precipitation_sum"],
                strict=True,
            )
        )
    return ""


def chat_sources(references: list[str], trace: AnswerTrace) -> list[ChatSource]:
    """Return only cited material. A cited CSV row takes precedence over tool metadata."""
    evidence = {chunk.chunk_id: chunk for chunk in trace.evidence}
    tools: dict[str, list[ToolResult]] = defaultdict(list)
    for result in trace.tool_results:
        for reference in result.citations:
            tools[reference].append(result)

    sources = []
    for reference in dict.fromkeys(references):
        if chunk := evidence.get(reference):
            sources.append(_source(reference, chunk.source_path, chunk.locator, chunk.text))
        elif results := tools.get(reference):
            tool_id = results[0].tool_id
            name = tool_id.replace("_", " ").capitalize()
            # Several parts of one answer can reuse a tool ID. Keep the reference
            # without attributing any of their outputs to the other parts.
            excerpt = ""
            if len(results) == 1 and reference == f"tool:{tool_id}":
                try:
                    excerpt = _tool_excerpt(results[0])
                except (AttributeError, KeyError, TypeError, ValueError):
                    # Display details should never make the cited answer unusable.
                    pass
            sources.append(_source(reference, name, "Tool result", excerpt))
    return sources
