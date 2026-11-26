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


def test_calculation_rejects_title_then_accepts_labeled_amounts(records):
    citation = ["tool:calculator"]
    plan = {
        "tool_id": "calculator",
        "arguments": {"expression": "charge=2 * 450 * 3\ndeposit=2000\ntotal=2700 + 2000"},
    }
    heading = {
        "status": "answer",
        "text": "**Pickup Quote for 2 units for 3 rental days**",
        "citations": citation,
    }
    valid = {
        "status": "answer",
        "text": "| Charge | INR 2,700 |\n| Deposit | INR 2,000 |\n| Total | INR 4,700.00 |",
        "citations": citation,
    }
    model = ScriptedModel(plan, heading, valid)
    answer, trace = AgentRuntime(_definition("calculator"), records, model).answer_with_trace(
        "What are the charge, deposit, and total?"
    )
    assert answer == ChatResponse.model_validate(valid)
    assert trace.rejected_responses == [ChatResponse.model_validate(heading)]
    assert trace.stop_reason == "generated"
    assert "label and value" in model.calls[-1][1]


def test_calculation_refuses_values_reported_under_wrong_labels(records):
    plan = {
        "tool_id": "calculator",
        "arguments": {"expression": "charge=2700\nrefundable deposit=2000\ntotal=4700"},
    }
    wrong = {
        "status": "answer",
        "text": "Charge: 2,000. Refundable deposit: 2,700. Total: 4,700.",
        "citations": ["tool:calculator"],
    }
    model = ScriptedModel(plan, wrong, wrong)
    answer, trace = AgentRuntime(_definition("calculator"), records, model).answer_with_trace(
        "What are the individual amounts?"
    )
    assert answer.status == "refuse"
    assert answer.citations == []
    assert "calculated results" in answer.text
    assert trace.stop_reason == "invalid_calculation"
    assert len(trace.rejected_responses) == 2


@pytest.mark.parametrize("cites_calculator", [True, False])
def test_calculator_value_in_title_does_not_count_as_an_answer(records, cites_calculator):
    plan = {"tool_id": "calculator", "arguments": {"expression": "2 + 1"}}
    heading = {
        "status": "answer",
        "text": "**Quote for 3 units**",
        "citations": ["tool:calculator"] if cites_calculator else [records.chunks[0].id],
    }
    result = {"status": "answer", "text": "Total: 3 units.", "citations": ["tool:calculator"]}
    model = ScriptedModel(plan, heading, result)
    answer, trace = AgentRuntime(_definition("calculator"), records, model).answer_with_trace(
        "What is the total quantity of the book loans?"
    )
    assert answer == ChatResponse.model_validate(result)
    assert trace.rejected_responses == [ChatResponse.model_validate(heading)]


def test_calculator_output_can_use_grouped_or_rounded_presentation(records):
    plan = {
        "tool_id": "calculator",
        "arguments": {"expression": "total=123456\ncredit=-500.5"},
    }
    result = {
        "status": "answer",
        "text": "Total: INR 1,23,456. Credit: −500.50 INR.",
        "citations": ["tool:calculator"],
    }
    assert AgentRuntime(_definition("calculator"), records, ScriptedModel(plan, result)).answer(
        "What is the total and credit?"
    ) == ChatResponse.model_validate(result)


def test_calculator_output_accepts_decimal_without_leading_zero(records):
    plan = {"tool_id": "calculator", "arguments": {"expression": "1 / 2"}}
    result = {"status": "answer", "text": "Result: .5.", "citations": ["tool:calculator"]}
    assert AgentRuntime(_definition("calculator"), records, ScriptedModel(plan, result)).answer(
        "What fraction results?"
    ) == ChatResponse.model_validate(result)
