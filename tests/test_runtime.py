import json
from collections import deque
from types import SimpleNamespace

import pytest

from forgeai.contracts import ChatResponse
from forgeai.documents import load_corpus
from forgeai.runtime import AgentRuntime, ToolPlan
from forgeai.tools import ToolError


class ScriptedModel:
    def __init__(self, *responses):
        self.responses = deque(responses)
        self.calls = []

    def generate(self, schema_type, *, system, user):
        self.calls.append((schema_type, system, json.loads(user)))
        return schema_type.model_validate(self.responses.popleft())


def _definition(*tool_ids):
    return SimpleNamespace(
        system_prompt="You answer questions about these records.",
        output_contract="Return the status, text, and citations.",
        retrieval=SimpleNamespace(top_k=4),
        tool_ids=list(tool_ids),
    )


@pytest.fixture
def records(tmp_path):
    (tmp_path / "policy.txt").write_text(
        "Standard book loans last fourteen days.", encoding="utf-8"
    )
    return load_corpus(tmp_path)


def test_chat_returns_supported_answer(records):
    cite = records.chunks[0].id
    model = ScriptedModel({"status": "answer", "text": "Fourteen days.", "citations": [cite]})
    result = AgentRuntime(_definition(), records, model).answer("How long do book loans last?")
    assert result == ChatResponse(status="answer", text="Fourteen days.", citations=[cite])
    schema, _, payload = model.calls[0]
    assert schema is ChatResponse
    assert payload["evidence"][0]["id"] == cite
    assert payload["evidence"][0]["source"] == "policy.txt"


def test_no_evidence_refuses_without_a_model_call(records):
    model = ScriptedModel()
    result = AgentRuntime(_definition(), records, model).answer("Where is parking?")
    assert result.status == "refuse"
    assert not model.calls


def test_ungrounded_answer_retried_and_refused(records):
    bad = {"status": "answer", "text": "A week.", "citations": ["invented-source"]}
    model = ScriptedModel(bad, bad)
    result = AgentRuntime(_definition(), records, model).answer("When do book loans expire?")
    assert len(model.calls) == 2
    assert result.status == "refuse"
    assert result.citations == []


def test_lookup_then_calculate_are_enforced_and_cited(tmp_path):
    (tmp_path / "rates.csv").write_text("sku,item,price\nA,Stand,12.75\n", encoding="utf-8")
    corpus = load_corpus(tmp_path)
    document = corpus.documents[0]
    row = corpus.csv_rows[document.id][0]
    model = ScriptedModel(
        {
            "tool_id": "csv_lookup",
            "arguments": {"document_id": document.id, "column": "sku", "value": "A"},
        },
        {"tool_id": "calculator", "arguments": {"expression": "12.75 * 2"}},
        {
            "status": "answer",
            "text": "Two days costs 25.50.",
            "citations": [row.chunk_id, "tool:calculator"],
        },
    )
    runtime = AgentRuntime(_definition("csv_lookup", "calculator"), corpus, model)
    result = runtime.answer("Can you quote two days for item A?")
    assert result.status == "answer"
    assert issubclass(model.calls[0][0], ToolPlan)
    assert issubclass(model.calls[1][0], ToolPlan)
    assert model.calls[2][0] is ChatResponse
    assert model.calls[1][0].model_json_schema()["properties"]["tool_id"]["enum"] == [
        "none",
        "calculator",
    ]
    assert "csv_lookup" not in model.calls[1][2]["available_tools"]
    assert model.calls[-1][2]["tool_results"][-1]["data"]["value"] == "25.5"
    assert set(result.citations) == {row.chunk_id, "tool:calculator"}


def test_unselected_tool_cannot_be_called(records):
    class UnconstrainedModel:
        def generate(self, schema_type, *, system, user):
            return ToolPlan(tool_id="weather_forecast", arguments={"latitude": 0, "longitude": 0})

    runtime = AgentRuntime(_definition("calculator"), records, UnconstrainedModel())
    with pytest.raises(ToolError, match="unavailable tool"):
        runtime.answer("What is the weather?")


def test_standalone_bare_reference_asks_for_clarification(records):
    model = ScriptedModel()
    result = AgentRuntime(_definition(), records, model).answer("Can I extend it?")
    assert result.status == "clarify"
    assert result.text.endswith("?")
    assert result.citations == []
    assert not model.calls


def test_refusal_drops_unneeded_citations(records):
    cite = records.chunks[0].id
    model = ScriptedModel(
        {"status": "refuse", "text": "The loan fee is unspecified.", "citations": [cite]}
    )
    response = AgentRuntime(_definition(), records, model).answer("What is the book loan fee?")
    assert response.status == "refuse"
    assert response.citations == []
    assert len(model.calls) == 1


def test_malformed_plan_retries_with_exact_tool_argument_schema(tmp_path):
    (tmp_path / "rates.csv").write_text("sku,item,price\nA,Stand,12.75\n", encoding="utf-8")
    corpus = load_corpus(tmp_path)
    document = corpus.documents[0]
    row = corpus.csv_rows[document.id][0]
    model = ScriptedModel(
        {"tool_id": "csv_lookup", "arguments": {"column": "sku", "value": "A"}},
        {"document_id": document.id, "column": "price", "value": "A"},
        {"status": "answer", "text": "12.75.", "citations": [row.chunk_id]},
    )
    response = AgentRuntime(_definition("csv_lookup"), corpus, model).answer(
        "What is the rate for A?"
    )
    assert response.status == "answer"
    assert set(model.calls[1][0].model_json_schema()["required"]) == {
        "column",
        "value",
        "document_id",
    }

    assert model.calls[-1][2]["tool_results"][0]["data"]["match_count"] == 1
