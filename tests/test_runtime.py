import json
from collections import deque
from pathlib import Path
from types import SimpleNamespace

import pytest

from forgeai.contracts import ChatResponse
from forgeai.documents import load_corpus
from forgeai.runtime import AgentRuntime, ScopeDecision, ToolPlan, _conversational_questions
from forgeai.schedule_lookups import schedule_lookup_cases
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
    model = ScriptedModel({"status": "answer", "text": "Fourteen days.", "citations": ["E1"]})
    result = AgentRuntime(_definition(), records, model).answer("How long do book loans last?")
    assert result == ChatResponse(status="answer", text="Fourteen days.", citations=[cite])
    schema, _, payload = model.calls[0]
    assert schema is ChatResponse
    assert payload["evidence"][0]["id"] == "E1"
    assert payload["evidence"][0]["source"] == "policy.txt"


@pytest.mark.parametrize(
    "question",
    [
        "What time does Central Branch open Monday to Friday?",
        "When does the library close?",
        "Is Central Branch still open on Sunday?",
        "Which days are the branches open?",
        "Can you tell me the branch opening hours?",
        "What are Central Branch's opening-hours?",
        "What are the branch hours?",
    ],
)
def test_direct_requests_for_missing_hours_require_no_model_call(records, question):
    definition = _definition()
    definition.system_prompt += "\n\nScope restrictions from intake:\n" + json.dumps(
        {
            "supported_topics": ["Book loan rules"],
            "excluded_topics": [],
            "unsupported_topics": ["Branch opening hours"],
        }
    )
    model = ScriptedModel()

    response = AgentRuntime(definition, records, model).answer(question)

    assert response == ChatResponse(
        status="refuse", text="The supplied sources do not state the opening hours.", citations=[]
    )
    assert not model.calls


@pytest.mark.parametrize(
    "question",
    [
        "Can I return a book after closing?",
        "Can I return a book outside opening hours?",
        "What is the policy on the library's return slot outside normal opening hours?",
    ],
)
def test_missing_hours_does_not_block_a_grounded_after_hours_return_policy(tmp_path, question):
    (tmp_path / "borrowing.md").write_text(
        "Books may be returned through the library's return slot after closing.", encoding="utf-8"
    )
    corpus = load_corpus(tmp_path)
    definition = _definition()
    definition.system_prompt += "\n\nScope restrictions from intake:\n" + json.dumps(
        {
            "supported_topics": ["Book return rules"],
            "excluded_topics": [],
            "unsupported_topics": ["Branch opening hours"],
        }
    )
    model = ScriptedModel(
        {"status": "answer", "text": "Use the return slot after closing.", "citations": ["E1"]}
    )

    response = AgentRuntime(definition, corpus, model).answer(question)

    assert response == ChatResponse(
        status="answer", text="Use the return slot after closing.", citations=[corpus.chunks[0].id]
    )


def test_direct_opening_hours_use_the_new_schedule_when_intake_supports_it(tmp_path):
    (tmp_path / "branch-hours.md").write_text(
        "Central Branch opens at 09:00 Monday to Friday.", encoding="utf-8"
    )
    corpus = load_corpus(tmp_path)
    definition = _definition()
    definition.system_prompt += "\n\nScope restrictions from intake:\n" + json.dumps(
        {"supported_topics": ["Branch opening hours"], "excluded_topics": []}
    )
    model = ScriptedModel(
        {"status": "answer", "text": "Central Branch opens at 09:00.", "citations": ["E1"]}
    )

    response = AgentRuntime(definition, corpus, model).answer(
        "What time does Central Branch open Monday to Friday?"
    )

    assert response == ChatResponse(
        status="answer", text="Central Branch opens at 09:00.", citations=[corpus.chunks[0].id]
    )


def test_receiving_record_count_clarifies_only_when_delivery_type_is_missing(tmp_path):
    (tmp_path / "policy.txt").write_text(
        "Shore deliveries require one receiving record. "
        "Vessel deliveries require two receiving records.",
        encoding="utf-8",
    )
    corpus = load_corpus(tmp_path)
    citation = corpus.chunks[0].id
    model = ScriptedModel(
        {"in_scope": True},
        {"status": "answer", "text": "One receiving record.", "citations": ["E1"]},
    )
    runtime = AgentRuntime(_definition(), corpus, model)

    unspecified = runtime.answer("How many receiving records are required for deliveries?")
    assert unspecified == ChatResponse(
        status="clarify",
        text="Do you mean Shore deliveries or Vessel deliveries?",
        citations=[citation],
    )
    assert [call[0] for call in model.calls] == [ScopeDecision]

    specified = runtime.answer(
        "For my own operations, how many receiving records are required for deliveries to shore?"
    )
    assert specified == ChatResponse(
        status="answer", text="One receiving record.", citations=[citation]
    )
    assert (
        "Shore deliveries require one receiving record." in model.calls[1][2]["evidence"][0]["text"]
    )


@pytest.mark.parametrize("excluded", [[], ["Inspection forms for deliveries are excluded"]])
def test_verified_count_clarification_respects_declared_scope(tmp_path, excluded):
    (tmp_path / "policy.txt").write_text(
        "Branch deliveries require one inspection form. Partner deliveries require two inspection forms.",
        encoding="utf-8",
    )
    definition = _definition()
    definition.system_prompt += "\n\nScope restrictions from intake:\n" + json.dumps(
        {"supported_topics": ["Required inspection forms"], "excluded_topics": excluded}
    )
    model = ScriptedModel({"in_scope": False})
    runtime = AgentRuntime(definition, load_corpus(tmp_path), model)

    response = runtime.answer("How many inspection forms are required for deliveries?")

    if excluded:
        assert response.status == "refuse"
        assert not model.calls
    else:
        assert response.status == "clarify"
        assert response.text == "Do you mean Branch deliveries or Partner deliveries?"
        assert not model.calls


@pytest.mark.parametrize("excluded", [[], ["Sizes for protective gloves"]])
def test_loan_inventory_gap_honors_declared_scope_and_specific_exclusions(tmp_path, excluded):
    source = tmp_path / "handbook.md"
    source.write_text("## Workwear\n\nThe toolroom offers loan gloves.", encoding="utf-8")
    definition = _definition()
    definition.system_prompt += "\nScope: Help with workshop access and loan workwear."
    definition.system_prompt += "\n\nScope restrictions from intake:\n" + json.dumps(
        {"supported_topics": ["Where is the toolroom?"], "excluded_topics": excluded}
    )
    model = ScriptedModel(
        {"in_scope": False},
        {"status": "refuse", "text": "Glove sizes are outside scope.", "citations": []},
    )
    runtime = AgentRuntime(definition, load_corpus(tmp_path), model)

    response = runtime.answer("Does the toolroom stock medium gloves to borrow?")

    if excluded:
        assert response.status == "refuse"
        assert not model.calls
    else:
        assert response.status == "answer"
        assert response.text.startswith("The toolroom offers loan gloves.")
        assert "do not list sizes" in response.text
        assert not model.calls


@pytest.mark.parametrize("excluded", [[], ["Do not discuss transport packs"]])
def test_shared_item_clarification_respects_location_scope(tmp_path, excluded):
    (tmp_path / "guide.md").write_text(
        "The soft sleeve is available only at North Station. "
        "The rigid box is available only at South Station. Staff call either item a transport pack.",
        encoding="utf-8",
    )
    definition = _definition()
    definition.system_prompt += "\n\nScope restrictions from intake:\n" + json.dumps(
        {
            "supported_topics": ["Which items are available at each station?"],
            "excluded_topics": excluded,
        }
    )
    model = ScriptedModel({"in_scope": False})
    response = AgentRuntime(definition, load_corpus(tmp_path), model).answer(
        "Which location has the transport pack?"
    )

    assert response.status == ("refuse" if excluded else "clarify")
    assert not model.calls


def test_repeated_unknown_csv_id_falls_back_to_existing_prose_evidence(tmp_path):
    (tmp_path / "policy.md").write_text("The workshop walks take twelve minutes.", encoding="utf-8")
    (tmp_path / "products.csv").write_text("sku,item\nX,Seal\n", encoding="utf-8")
    corpus = load_corpus(tmp_path)
    args = {"document_id": "not-a-source-id", "column": "sku", "value": "X"}
    model = ScriptedModel(
        {"tool_id": "csv_lookup", "arguments": args},
        args,
        {"status": "answer", "text": "Twelve minutes.", "citations": ["E1"]},
    )

    response, trace = AgentRuntime(_definition("csv_lookup"), corpus, model).answer_with_trace(
        "How long do workshop walks take?"
    )

    assert response.status == "answer"
    assert trace.stop_reason == "generated"
    assert trace.tool_rejections == ["CSV lookup received an unknown CSV document ID."] * 2
    assert not trace.tool_results
    assert {item.source_path for item in trace.evidence if item.chunk_id in response.citations} == {
        "policy.md"
    }


def test_original_schedule_lookup_cites_table_and_preserves_declared_field_scope(tmp_path):
    (tmp_path / "planning.md").write_text(
        "# Original plan\n\n| Slot | Venue | Opens | Closes |\n"
        "| --- | --- | --- | --- |\n| VEN-AM | Orchard Hall | 08:00 | 09:00 |\n",
        encoding="utf-8",
    )
    (tmp_path / "guide.md").write_text("Safety shoes are required for admission.", encoding="utf-8")
    corpus = load_corpus(tmp_path)
    lookup = next(
        case for case in schedule_lookup_cases(corpus) if case.policy_subject == "opening time"
    )
    model = ScriptedModel()
    definition = _definition()
    definition.system_prompt += "\n\nScope restrictions from intake:\n" + json.dumps(
        {"supported_topics": ["Opening time for each session"], "excluded_topics": []}
    )
    response, trace = AgentRuntime(definition, corpus, model).answer_with_trace(lookup.question)
    assert response.status == "answer" and "08:00" in response.text
    assert set(response.citations) == {lookup.header.chunk.id, lookup.row.chunk.id}
    assert trace.stop_reason == "generated" and not model.calls

    model.responses.append(
        {"status": "answer", "text": "Safety shoes are required.", "citations": ["E1"]}
    )
    combined, combined_trace = AgentRuntime(definition, corpus, model).answer_with_trace(
        f"Answer both parts:\n1. {lookup.question}\n2. What shoes are required for admission?"
    )
    assert (
        combined.status == "answer" and "08:00" in combined.text and "Safety shoes" in combined.text
    )
    assert {
        item.source_path for item in combined_trace.evidence if item.chunk_id in combined.citations
    } == {"planning.md", "guide.md"}
    assert len(model.calls) == 1


def test_library_registration_keeps_both_answers_and_source_citations():
    corpus = load_corpus(Path(__file__).resolve().parents[1] / "examples/library/docs")
    definition = _definition()
    definition.system_prompt += "\n\nScope restrictions from intake:\n" + json.dumps(
        {
            "supported_topics": ["Membership types and eligibility criteria", "Book renewals"],
            "excluded_topics": [],
        }
    )
    renewal = "Renew before the due date. A held or already overdue book cannot be renewed."
    model = ScriptedModel({"status": "answer", "text": renewal, "citations": ["E1"]})
    runtime = AgentRuntime(definition, corpus, model)
    registration = "What must a parent or guardian do to complete the registration process?"

    direct = runtime.answer(registration)
    assert direct.status == "answer"
    assert direct.text.endswith("and sign the consent form.")
    assert not model.calls

    both, trace = runtime.answer_with_trace(
        "Answer both parts:\n1. What must a borrower do to renew a loan before the due date?\n"
        f"2. {registration}"
    )
    assert both.status == "answer"
    assert both.text == f"1. {renewal}\n\n2. {direct.text}"
    cited_sources = {item.source_path for item in trace.evidence if item.chunk_id in both.citations}
    assert cited_sources == {"borrowing.md", "membership.md"}


@pytest.mark.parametrize("exclude_policy", [False, True])
def test_library_privacy_policy_preserves_the_documented_inquiry_permission(exclude_policy):
    corpus = load_corpus(Path(__file__).resolve().parents[1] / "examples/library/docs")
    definition = _definition()
    excluded = ["Accessing or disclosing other readers' account information"]
    if exclude_policy:
        excluded.append("Account privacy")
    definition.system_prompt += "\n\nScope restrictions from intake:\n" + json.dumps(
        {
            "supported_topics": ["Membership types and eligibility criteria"],
            "excluded_topics": excluded,
        }
    )
    runtime = AgentRuntime(definition, corpus, ScriptedModel())
    answer = runtime.answer(
        "Can the guardian listed on the registration of a Youth card ask about loans?"
    )
    if exclude_policy:
        assert answer.status == "refuse"
    else:
        assert answer.status == "answer"
        assert answer.text == (
            "For a Youth card, the guardian listed on the registration may also ask about loans."
        )
        assert answer.citations


def test_numbered_questions_retrieve_and_cite_each_part(tmp_path):
    (tmp_path / "loan.txt").write_text("Paper loans last fourteen days.")
    (tmp_path / "doors.txt").write_text("East entrance doors close at six.")
    corpus = load_corpus(tmp_path)
    by_path = {doc.path: doc.id for doc in corpus.documents}
    chunks = {chunk.document_id: chunk.id for chunk in corpus.chunks}
    loan, doors = (chunks[by_path[path]] for path in ("loan.txt", "doors.txt"))
    model = ScriptedModel(
        {"status": "answer", "text": "Fourteen days.", "citations": [loan]},
        {"status": "answer", "text": "At six.", "citations": [doors]},
    )
    response, trace = AgentRuntime(_definition(), corpus, model).answer_with_trace(
        "Answer both parts:\n1. How long do paper loans last?\n2. When do east entrance doors close?"
    )
    assert response == ChatResponse(
        status="answer", text="1. Fourteen days.\n\n2. At six.", citations=[loan, doors]
    )
    assert [call[2]["question"] for call in model.calls] == [
        "How long do paper loans last?",
        "When do east entrance doors close?",
    ]
    assert [chunk.chunk_id for chunk in trace.evidence] == [loan, doors]


def test_numbered_questions_report_unsupported_part(records):
    cite = records.chunks[0].id
    model = ScriptedModel({"status": "answer", "text": "Fourteen days.", "citations": [cite]})
    response, _ = AgentRuntime(_definition(), records, model).answer_with_trace(
        "1. How long do book loans last?\n2. Where is parking?"
    )
    assert response.status == "answer"
    assert response.text == (
        "1. Fourteen days.\n\n2. I could not find supporting evidence in the supplied sources."
    )
    assert response.citations == [cite]


def test_conversational_questions_preserve_context_and_cite_each_supported_part(tmp_path):
    (tmp_path / "media.txt").write_text("Audio submissions use FLAC.")
    (tmp_path / "intake.txt").write_text("Send the checklist by noon.")
    corpus = load_corpus(tmp_path)
    chunks = {chunk.document_id: chunk.id for chunk in corpus.chunks}
    citations = {source.path: chunks[source.id] for source in corpus.documents}
    model = ScriptedModel(
        {"status": "answer", "text": "Use FLAC.", "citations": [citations["media.txt"]]},
        {"status": "answer", "text": "By noon.", "citations": [citations["intake.txt"]]},
        {"status": "refuse", "text": "No intake fee is documented.", "citations": []},
    )
    context = "I am preparing an audio submission."
    response, trace = AgentRuntime(_definition(), corpus, model).answer_with_trace(
        f"{context} What audio format should I use, when should I send the checklist, "
        "and how much do I pay for intake?"
    )

    assert response.status == "answer"
    assert response.text == (
        "1. Use FLAC.\n\n2. By noon.\n\n"
        "3. This request falls outside what I can answer from the supplied sources and scope."
    )
    assert response.citations == [citations["media.txt"], citations["intake.txt"]]
    assert {chunk.chunk_id for chunk in trace.evidence} == set(response.citations)
    assert [call[2]["question"] for call in model.calls] == [
        f"{context} What audio format should I use?",
        f"{context} When should I send the checklist?",
        f"{context} How much do I pay for intake?",
    ]


@pytest.mark.parametrize(
    "question",
    [
        "What format and deadline apply?",
        "What should I bring, a notebook or a tablet?",
        "What should I write, or where should I go?",
        "Can you tell me what to send, and when should I send the packet?",
        "What card can a resident get, and what is its loan limit?",
        "What should I bring, and where should I go if the office is shut?",
        'What is the rule in "What should I write, and where should I go?"?',
    ],
)
def test_conversational_questions_leave_joined_or_dependent_requests_intact(question):
    assert _conversational_questions(question) == []


def test_numbered_questions_can_combine_more_than_sixteen_citations(tmp_path):
    topics = ("Mercury", "Venus", "Jupiter")
    for topic in topics:
        for index in range(6):
            (tmp_path / f"{topic}-{index}.txt").write_text(f"{topic} record {index}.")
    corpus = load_corpus(tmp_path)
    by_doc = {doc.id: doc.path for doc in corpus.documents}
    expected = [
        [chunk.id for chunk in corpus.chunks if by_doc[chunk.document_id].startswith(topic)]
        for topic in topics
    ]
    model = ScriptedModel(
        *[
            {"status": "answer", "text": f"There are six {topic} records.", "citations": citations}
            for topic, citations in zip(topics, expected, strict=True)
        ]
    )
    definition = _definition()
    definition.retrieval.top_k = 8
    question = "\n".join(f"{index}. What about {topic}?" for index, topic in enumerate(topics, 1))
    response = AgentRuntime(definition, corpus, model).answer(question)
    assert response.citations == [citation for group in expected for citation in group]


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
    row_evidence = next(
        item for item in model.calls[-1][2]["evidence"] if item["source"] == "rates.csv"
    )
    assert model.calls[-1][2]["tool_results"][0]["citations"] == [row_evidence["id"]]
    assert set(result.citations) == {row.chunk_id, "tool:calculator"}


def test_unselected_tool_cannot_be_called(records):
    class UnconstrainedModel:
        def generate(self, schema_type, *, system, user):
            return ToolPlan(tool_id="weather_forecast", arguments={"latitude": 0, "longitude": 0})

    runtime = AgentRuntime(_definition("calculator"), records, UnconstrainedModel())
    with pytest.raises(ToolError, match="unavailable tool"):
        runtime.answer("What is the weather?")


def test_runtime_recovers_from_an_invalid_calculator_expression(records):
    model = ScriptedModel(
        {"tool_id": "calculator", "arguments": {"expression": "daily_rate * 2"}},
        {"expression": "7 * 2"},
        {"status": "answer", "text": "Total: 14.", "citations": ["tool:calculator"]},
    )
    answer, trace = AgentRuntime(_definition("calculator"), records, model).answer_with_trace(
        "What is the total for two units at 7 each?"
    )
    assert answer.status == "answer"
    assert len(trace.tool_rejections) == 1
    assert model.calls[1][2]["validation_error"] == trace.tool_rejections[0]
    assert trace.tool_results[0].data["value"] == "14"


@pytest.mark.parametrize(
    ("question", "status", "text"),
    [
        ("Is TL-04 available for pickup tomorrow?", "refuse", "no live stock information"),
        ("Which items are available for pickup tomorrow?", "refuse", "no live stock information"),
        ("Can you add the sales tax for two TL-04 units?", "refuse", "sales tax"),
        ("Reserve two TL-04 units for me and confirm the reservation.", "refuse", "reservation"),
        (
            "A renter asked for an extension before the confirmed return time. Has their deadline changed already?",
            "answer",
            "Only a confirmed extension changes it.",
        ),
        (
            "When several SKUs are requested, what must be done to calculate the total amount due?",
            "answer",
            "calculate each line separately",
        ),
    ],
)
def test_rental_policy_is_grounded_without_calling_pricing_tools(question, status, text):
    docs = Path(__file__).resolve().parents[1] / "examples/rental/docs"
    model = ScriptedModel(*([{"in_scope": True}] if status == "answer" else []))
    runtime = AgentRuntime(_definition("csv_lookup", "calculator"), load_corpus(docs), model)
    answer, trace = runtime.answer_with_trace(question)
    assert answer.status == status and text in answer.text
    assert not trace.tool_results
    assert {piece.source_path for piece in trace.evidence} == {"rental-terms.md"}


@pytest.mark.parametrize(
    "question",
    [
        "What is the total amount due at pickup for 1 drone and 2 tablets rented for 5 days?",
        "Quote 2 TL-04 units and 1 drone for 3 days.",
        "How much would it cost to rent a drone?",
        "What is the refundable deposit for 2 drones?",
    ],
)
def test_runtime_prices_only_verified_rental_items(question):
    docs = Path(__file__).resolve().parents[1] / "examples/rental/docs"
    model = ScriptedModel()
    runtime = AgentRuntime(_definition("csv_lookup", "calculator"), load_corpus(docs), model)
    answer, trace = runtime.answer_with_trace(question)
    assert answer.status == "refuse" and "match to the rate card" in answer.text
    assert not trace.tool_results and not model.calls


def test_rental_terms_alone_do_not_support_a_price_quote(tmp_path):
    terms = Path(__file__).resolve().parents[1] / "examples/rental/docs/rental-terms.md"
    (tmp_path / terms.name).write_bytes(terms.read_bytes())
    model = ScriptedModel()
    runtime = AgentRuntime(_definition(), load_corpus(tmp_path), model)
    answer, trace = runtime.answer_with_trace("Quote 2 TL-04 units for 3 days.")
    assert answer.status == "refuse" and "match to the rate card" in answer.text
    assert not trace.tool_results and not model.calls


def test_refundable_deposit_total_uses_the_matched_row_and_quantity_only():
    docs = Path(__file__).resolve().parents[1] / "examples/rental/docs"
    runtime = AgentRuntime(
        _definition("csv_lookup", "calculator"),
        load_corpus(docs),
        ScriptedModel({"in_scope": True}),
    )
    answer, trace = runtime.answer_with_trace("What is the refundable deposit for 2 TL-04 units?")
    assert answer.status == "answer" and answer.text == "Refundable deposit: INR 2,000"
    lookup, calculator = trace.tool_results
    assert lookup.data["matches"][0]["sku"] == "TL-04"
    assert calculator.data["expression"] == "1000 * 2"
    assert {item.source_path for item in trace.evidence} == {"rate-card.csv", "rental-terms.md"}


def test_catalogue_clarification_resolves_only_a_supported_item_choice():
    docs = Path(__file__).resolve().parents[1] / "examples/rental/docs"
    runtime = AgentRuntime(
        _definition("csv_lookup", "calculator"),
        load_corpus(docs),
        ScriptedModel({"in_scope": True}, {"in_scope": True}),
    )
    answer, trace = runtime.answer_with_trace("Quote 2 lights for 3 days.")
    assert answer.status == "clarify" and not trace.tool_results
    assert trace.follow_up is not None
    assert trace.follow_up.resolve("The light, please.") is None
    assert trace.follow_up.resolve("The tripod plus tax.") is None
    assert "follow_up" not in trace.model_dump()
    question = trace.follow_up.resolve("The tripod one, please.")
    assert question == "quote 2 Tripod Area Light for 3 days."
    assert runtime.answer(question).text.endswith("Pickup total: INR 8,100")


def test_confirmed_sku_uses_the_approved_daily_rate_without_another_scope_decision():
    docs = Path(__file__).resolve().parents[1] / "examples/rental/docs"
    definition = _definition("csv_lookup", "calculator")
    scope = {
        "supported_topics": ["Calculate rental charge based on SKU, rental days, and quantity"],
        "excluded_topics": [],
    }
    original_prompt = definition.system_prompt
    definition.system_prompt = (
        original_prompt + "\n\nScope restrictions from intake:\n" + json.dumps(scope)
    )
    model = ScriptedModel({"in_scope": True})
    runtime = AgentRuntime(definition, load_corpus(docs), model)
    answer, trace = runtime.answer_with_trace("What is the daily rate for a light?")
    assert answer.status == "clarify" and trace.follow_up is not None
    question = trace.follow_up.resolve("TL-09")
    assert question == "What is the daily rate for Tripod Area Light?"
    answer, trace = runtime.answer_with_trace(question)
    assert answer.text == "Daily rate in INR for Tripod Area Light: 750"
    assert [tool.tool_id for tool in trace.tool_results] == ["csv_lookup"]
    assert len(model.calls) == 1

    scope["excluded_topics"] = ["Provide daily rates"]
    excluded = _definition("csv_lookup", "calculator")
    excluded.system_prompt = (
        original_prompt + "\n\nScope restrictions from intake:\n" + json.dumps(scope)
    )
    assert (
        AgentRuntime(excluded, runtime.corpus, ScriptedModel()).answer(question).status == "refuse"
    )


@pytest.mark.parametrize(
    ("excluded", "status"), [([], "answer"), (["Explain extensions"], "refuse")]
)
def test_extension_policy_respects_the_declared_rental_scope(excluded, status):
    docs = Path(__file__).resolve().parents[1] / "examples/rental/docs"
    definition = _definition("csv_lookup", "calculator")
    definition.system_prompt += "\n\nScope restrictions from intake:\n" + json.dumps(
        {
            "supported_topics": [
                "Explain return process, including late fees and extension requests"
            ],
            "excluded_topics": excluded,
        }
    )
    model = ScriptedModel()
    answer = AgentRuntime(definition, load_corpus(docs), model).answer(
        "A renter asked for an extension before the confirmed return time. Has their deadline changed already?"
    )
    assert answer.status == status
    assert not model.calls


def test_standalone_bare_reference_asks_for_clarification(records):
    model = ScriptedModel()
    result = AgentRuntime(_definition(), records, model).answer("Can I extend it?")
    assert result.status == "clarify"
    assert result.text.endswith("?")
    assert result.citations == []
    assert not model.calls


def test_runtime_clarifies_shared_catalogue_label_with_source_rows(tmp_path):
    (tmp_path / "rates.csv").write_text(
        "sku,item,daily rate in INR\nA,Desk Light,100\nB,Tripod Light,250\n", encoding="utf-8"
    )
    corpus = load_corpus(tmp_path)
    model = ScriptedModel({"in_scope": True})
    response, trace = AgentRuntime(_definition("csv_lookup"), corpus, model).answer_with_trace(
        "What is the daily rate for this light?"
    )
    assert response.status == "clarify"
    assert response.text == "Do you mean Desk Light or Tripod Light?"
    assert response.citations == [row.chunk_id for row in corpus.csv_rows[corpus.documents[0].id]]
    assert set(response.citations) <= {chunk.chunk_id for chunk in trace.evidence}
    assert [call[0] for call in model.calls] == [ScopeDecision]


def test_runtime_clarifies_missing_tier_using_retrieved_policy(tmp_path):
    (tmp_path / "policy.md").write_text(
        "# Booking rules\n\n"
        "A Silver pass allows up to two rooms at a time. "
        "A Gold pass allows up to six rooms at a time.\n",
        encoding="utf-8",
    )
    model = ScriptedModel({"in_scope": True})
    corpus = load_corpus(tmp_path)
    response = AgentRuntime(_definition(), corpus, model).answer(
        "How many rooms can I book at once with my pass?"
    )
    assert response == ChatResponse(
        status="clarify",
        text="Do you mean Silver pass or Gold pass?",
        citations=[corpus.chunks[0].id],
    )
    assert [call[0] for call in model.calls] == [ScopeDecision]


def test_source_backed_clarification_cannot_bypass_scope(tmp_path):
    (tmp_path / "policy.md").write_text(
        "# Booking rules\n\n"
        "A Silver pass allows up to two rooms at a time. "
        "A Gold pass allows up to six rooms at a time.\n",
        encoding="utf-8",
    )
    corpus = load_corpus(tmp_path)
    definition = _definition()
    definition.system_prompt = "Explain office hours. Refuse questions about room bookings."
    model = ScriptedModel({"in_scope": False})
    response, trace = AgentRuntime(definition, corpus, model).answer_with_trace(
        "How many rooms can I book at once with my pass?"
    )
    assert response.status == "refuse"
    assert response.citations == []
    assert trace.stop_reason == "out_of_scope"
    assert "Refuse questions about room bookings" in model.calls[0][1]
    assert model.calls[0][2] == {
        "question": "How many rooms can I book at once with my pass?",
        "proposed_clarification": "Do you mean Silver pass or Gold pass?",
    }


def test_refusal_omits_unverified_details_and_citations(records):
    cite = records.chunks[0].id
    raw = {
        "status": "refuse",
        "text": "Staff cannot change any account setting.",
        "citations": [cite],
    }
    model = ScriptedModel(raw)
    response, trace = AgentRuntime(_definition(), records, model).answer_with_trace(
        "What is the book loan fee?"
    )
    assert response.status == "refuse"
    assert response.citations == []
    assert "Staff" not in response.text
    assert trace.rejected_responses == [ChatResponse.model_validate(raw)]


def test_generated_clarification_cannot_bypass_scope(records):
    model = ScriptedModel(
        {"status": "clarify", "text": "Which tax applies to this loan?", "citations": []},
        {"in_scope": False},
    )
    response, trace = AgentRuntime(_definition(), records, model).answer_with_trace(
        "How much tax is added to book loan charges?"
    )
    assert response.status == "refuse"
    assert trace.stop_reason == "out_of_scope"
    assert model.calls[-1][2]["proposed_clarification"] == "Which tax applies to this loan?"


def test_declarative_clarification_is_retried_as_a_direct_answer(records):
    invalid = {"status": "clarify", "text": "Loans last fourteen days.", "citations": ["E1"]}
    model = ScriptedModel(invalid, {**invalid, "status": "answer"})
    reply, trace = AgentRuntime(_definition(), records, model).answer_with_trace(
        "How long do standard book loans last?"
    )

    assert reply.status == "answer" and reply.text == "Loans last fourteen days."
    assert reply.citations == [records.chunks[0].id]
    assert [item.status for item in trace.rejected_responses] == ["clarify"]
    assert [schema for schema, _, _ in model.calls] == [ChatResponse, ChatResponse]


def test_declared_action_exclusion_bypasses_inference(records):
    definition = _definition()
    definition.system_prompt += (
        "\n\nScope restrictions from intake:\n"
        '{"supported_topics":["Explain book loans"],"excluded_topics":["Renew book loans"]}'
    )
    model = ScriptedModel()
    response, trace = AgentRuntime(definition, records, model).answer_with_trace(
        "Please renew book loans."
    )
    assert response.status == "refuse"
    assert trace.stop_reason == "out_of_scope"
    assert model.calls == []


def test_explicit_source_availability_uses_the_rule_and_checks_scope(tmp_path):
    (tmp_path / "passes.md").write_text("Loaner tablets are unavailable on Campus and Day passes.")
    corpus = load_corpus(tmp_path)
    model = ScriptedModel({"in_scope": True})
    response = AgentRuntime(_definition(), corpus, model).answer(
        "Are loaner tablets available for Campus and Day passholders?"
    )
    assert response.status == "answer"
    assert response.text == "Loaner tablets are unavailable on Campus and Day passes."
    assert response.citations == [corpus.chunks[0].id]
    assert [call[0] for call in model.calls] == [ScopeDecision]


def test_source_permission_includes_the_adjacent_prerequisite(tmp_path):
    (tmp_path / "passes.md").write_text(
        "A pass can be renewed for two days if the member is eligible. Renew before expiry."
    )
    corpus = load_corpus(tmp_path)
    model = ScriptedModel({"in_scope": True})
    response = AgentRuntime(_definition(), corpus, model).answer(
        "Can a pass be renewed for two days if the member is eligible?"
    )
    assert response.status == "answer"
    assert "if the member is eligible" in response.text
    assert "Renew before expiry." in response.text
    assert response.citations == [corpus.chunks[0].id]
    assert [call[0] for call in model.calls] == [ScopeDecision]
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
