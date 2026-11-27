import json

import pytest

from forgeai.branch_clarification import requests_branch_details, try_branch_clarification
from forgeai.contracts import AgentDefinition
from forgeai.documents import load_corpus
from forgeai.runtime import AgentRuntime, ScopeDecision

POLICY = "Ask which option the visitor has and give the relevant details for both while they check."
QUESTION = (
    "I might have booked Evening Portraits or Morning Watercolour. "
    "What should I bring and when do I check in?"
)


class Selector:
    def __init__(self, *, first, second):
        self.response = {"first": first, "second": second}
        self.calls = []

    def generate(self, schema, *, system, user):
        self.calls.append(json.loads(user))
        return schema.model_validate(self.response)


@pytest.fixture
def workshop(tmp_path):
    (tmp_path / "check-in.csv").write_text(
        "session,location,rule,detail\n"
        "Evening Portraits,Glass foyer,Check-in starts,30 minutes before class\n"
        "Morning Watercolour,South studio,Check-in starts,5 minutes before class\n",
        encoding="utf-8",
    )
    (tmp_path / "kit.md").write_text(
        "# Workshop kit\n\n"
        "For Evening Portraits, bring a soft pencil and a sketchbook. "
        "Morning Watercolour requires two brushes and a thick paper pad. "
        "The names Evening Portraits and Morning Watercolour appear on the web page.\n",
        encoding="utf-8",
    )
    return load_corpus(tmp_path)


def test_clarifies_and_displays_exactly_supported_details_for_both_options(workshop):
    model = Selector(first=[2, 3], second=[2, 3])
    scope_calls = []

    def in_scope(question, clarification):
        scope_calls.append((question, clarification))
        return True

    output = try_branch_clarification(
        QUESTION,
        system_prompt=POLICY,
        corpus=workshop,
        model=model,
        in_scope=in_scope,
    )

    assert output is not None
    assert output.response.status == "clarify"
    assert output.response.text.splitlines()[0] == (
        "Which applies to you, Evening Portraits or Morning Watercolour?"
    )
    assert scope_calls == [(QUESTION, output.response.text)]
    assert output.response.text.split("**Evening Portraits**")[1].split("**Morning Watercolour**")[
        0
    ] == (
        "\n- Check-in starts — 30 minutes before class\n"
        "- For Evening Portraits, bring a soft pencil and a sketchbook.\n\n"
    )
    assert output.response.text.endswith(
        "- Check-in starts — 5 minutes before class\n"
        "- Morning Watercolour requires two brushes and a thick paper pad."
    )
    assert {chunk.id for chunk in output.evidence} == set(output.response.citations)
    assert {chunk.locator for chunk in output.evidence if chunk.locator.startswith("row")} == {
        "row 2",
        "row 3",
    }
    [selection] = model.calls
    assert len(selection["options"][0]["facts"]) == 3
    assert all(
        "appear on the web page" not in fact["text"]
        for option in selection["options"]
        for fact in option["facts"]
    )


@pytest.mark.parametrize(
    ("policy", "question"),
    [
        ("Ask which one they mean before choosing an option.", QUESTION),
        ("Ask which one they mean and do not include details for both.", QUESTION),
        (POLICY, QUESTION.replace("Evening Portraits", "Night Animation")),
        (POLICY, "Compare Evening Portraits or Morning Watercolour. What should I bring?"),
        (POLICY, "I might have booked Evening Portraits. What should I bring?"),
    ],
)
def test_requires_opt_in_and_two_verified_choices(workshop, policy, question):
    model = Selector(first=[1], second=[1])
    output = try_branch_clarification(
        question,
        system_prompt=policy,
        corpus=workshop,
        model=model,
        in_scope=lambda *_: True,
    )
    assert output is None
    assert model.calls == []


def test_does_not_release_details_when_the_requested_property_is_excluded(workshop):
    model = Selector(first=[2, 3], second=[2, 3])
    received = []

    def scope(question, proposed):
        received.append((question, proposed))
        return "Check-in starts" not in proposed

    output = try_branch_clarification(
        QUESTION,
        system_prompt=POLICY + " Check-in time is outside scope.",
        corpus=workshop,
        model=model,
        in_scope=scope,
    )
    assert output is None
    [(question, proposed)] = received
    assert question == QUESTION
    assert "Check-in starts — 30 minutes before class" in proposed
    assert "Check-in starts — 5 minutes before class" in proposed


@pytest.mark.parametrize(
    "instructions",
    [
        POLICY,
        "Provide the details for both options while asking the visitor which one they have.",
        "If you don't know the service, ask which applies and list the information for each option.",
    ],
)
def test_detects_explicit_conditional_answering_policy(instructions):
    assert requests_branch_details(instructions)


@pytest.mark.parametrize(("first", "second"), [([], [1]), ([1], [20]), ([0], [1])])
def test_rejects_unverified_choices_from_the_selector(workshop, first, second):
    output = try_branch_clarification(
        QUESTION,
        system_prompt=POLICY,
        corpus=workshop,
        model=Selector(first=first, second=second),
        in_scope=lambda *_: True,
    )
    assert output is None


def test_runtime_preserves_the_clarification_and_citations_before_splitting(workshop):
    class ScopedSelector(Selector):
        def generate(self, schema, *, system, user):
            if schema is ScopeDecision:
                return ScopeDecision(in_scope=True)
            return super().generate(schema, system=system, user=user)

    definition = AgentDefinition(system_prompt=POLICY, tool_ids=["csv_lookup"])
    model = ScopedSelector(first=[2, 3], second=[2, 3])
    runtime = AgentRuntime(definition, workshop, model)
    compound = QUESTION.replace("bring and when", "bring, and when")

    response, trace = runtime.answer_with_trace(compound)

    assert response.status == "clarify"
    assert response.text.count("?") == 1
    assert "30 minutes before class" in response.text and "5 minutes before class" in response.text
    assert response.citations == [item.chunk_id for item in trace.evidence]
    assert trace.stop_reason == "generated"
    assert trace.tool_results == []
    assert len(model.calls) == 1


@pytest.mark.parametrize("mentions_place", [True, False])
def test_retains_only_an_explicitly_referenced_shared_location(tmp_path, mentions_place):
    (tmp_path / "collection.csv").write_text(
        "item,location_or_contact,rule,detail\n"
        "Glazing Kit,Supply Kiosk,Pickup window,Monday 10:00–14:00\n"
        "Printmaking Kit,Supply Kiosk,Pickup window,Friday 12:00–16:00\n",
        encoding="utf-8",
    )
    (tmp_path / "kit.md").write_text(
        "For the Glazing Kit, show a confirmation email. "
        "For the Printmaking Kit, present a participant card.",
        encoding="utf-8",
    )
    end = " at the kiosk?" if mentions_place else "?"
    question = (
        "I could have ordered Glazing Kit or Printmaking Kit. When can I collect it "
        "and what documents should I show" + end
    )
    output = try_branch_clarification(
        question,
        system_prompt=POLICY,
        corpus=load_corpus(tmp_path),
        model=Selector(first=[2, 3], second=[2, 3]),
        in_scope=lambda *_: True,
    )

    assert output is not None
    assert output.response.status == "clarify"
    assert output.response.text.count("Supply Kiosk") == int(mentions_place)
    assert {chunk.locator for chunk in output.evidence if chunk.locator.startswith("row")} == {
        "row 2",
        "row 3",
    }
