import json
from pathlib import Path

import pytest

from forgeai.budget import BudgetExceeded, RunBudget
from forgeai.contracts import (
    AgentDefinition,
    ChatResponse,
    Requirements,
    TopicAssessment,
    VerifiedExcerpt,
)
from forgeai.documents import load_corpus
from forgeai.judge import JudgeVerdict
from forgeai.model import ModelError
from forgeai.runtime import AgentRuntime, ScopeDecision
from forgeai.suggested_questions import generate_suggested_questions

VALIDITY = "Orientation tickets expire 14 days after issue."
REPLACEMENT = "Replacement tickets are available from the reception desk."


@pytest.fixture
def workshop(tmp_path: Path):
    (tmp_path / "tickets.md").write_text(f"{VALIDITY}\n\n{REPLACEMENT}", encoding="utf-8")
    corpus = load_corpus(tmp_path)
    chunk = corpus.chunks[0]
    requirements = Requirements(
        brief="Help workshop members understand their orientation tickets and desk support.",
        scope="Orientation ticket expiry and replacement",
        audience="Workshop members",
        tone="Direct",
        must_answer_topics=["Ticket validity", "Replacement tickets", "Opening hours"],
        must_refuse_topics=["Change another member's ticket"],
        topics=[
            TopicAssessment(
                topic="Ticket validity",
                status="supported",
                reason="The policy gives a duration.",
                evidence=[
                    VerifiedExcerpt(chunk_id=chunk.id, quote=VALIDITY, source_path="tickets.md")
                ],
            ),
            TopicAssessment(
                topic="Replacement tickets",
                status="supported",
                reason="The policy names a desk.",
                evidence=[
                    VerifiedExcerpt(chunk_id=chunk.id, quote=REPLACEMENT, source_path="tickets.md")
                ],
            ),
            TopicAssessment(
                topic="Opening hours", status="unsupported", reason="No schedule", evidence=[]
            ),
        ],
        clarifications=[],
        assumptions=[],
        sources=[],
        skipped_inputs=[],
    )
    return requirements, corpus


def draft(question, quote=VALIDITY, *, topic=1, ref=1):
    return {
        "question": question,
        "topic": topic,
        "answer": quote,
        "refs": [ref],
    }


class StarterModel:
    def __init__(self, drafts, replies, *, ranks=None):
        self.drafts = drafts
        self.replies = replies
        self.generation_inputs = []
        self.asked = []
        self.reviews = []
        self.ranks = ranks or [0]
        self.options = []

    def generate(self, schema, *, system, user):
        payload = json.loads(user)
        if schema is ChatResponse:
            question = payload["question"]
            self.asked.append(question)
            reply = self.replies[question]
            if isinstance(reply, Exception):
                raise reply
            return schema.model_validate(reply)
        if schema is JudgeVerdict:
            return schema.model_validate(
                {
                    "behavior_matches": "on weekends" not in payload["question"],
                    "facts": [
                        {"number": item["number"], "status": "supported"}
                        for item in payload["expected_facts"]
                    ],
                    "unsupported_claims": [],
                    "reason": "Checked against the ticket policy.",
                }
            )
        if schema is ScopeDecision:
            return schema.model_validate({"in_scope": True})
        if schema.__name__ == "_CatalogueRecommendations":
            self.options.extend(payload["options"].values())
            return schema.model_validate({"choices": self.ranks})
        if schema.__name__ == "_StarterReview":
            candidates = payload["candidates"]
            self.reviews.extend(candidates)
            return schema.model_validate(
                {
                    "accepted": [
                        item["number"]
                        for item in candidates
                        if "after a replacement" not in item["question"]
                    ],
                }
            )
        self.generation_inputs.append(payload)
        if isinstance(self.drafts, Exception):
            raise self.drafts
        return schema.model_validate({"questions": self.drafts})


def generate(workshop, model, *, excluded=()):
    requirements, corpus = workshop
    runtime = AgentRuntime(
        AgentDefinition(system_prompt="Explain orientation tickets."), corpus, model
    )
    return generate_suggested_questions(
        requirements,
        corpus,
        runtime,
        model,
        RunBudget(10, 8000),
        excluded_questions=list(excluded),
    )


def test_suggestions_use_verified_source_and_filter_fabrication_scope_and_duplicates(workshop):
    question = "How long do orientation tickets stay valid after issue?"
    frozen = "When does my orientation ticket expire?"
    model = StarterModel(
        [
            draft("What time does the reception desk open?", topic=3),
            draft("Can general visitors cancel a ticket?", ref=99),
            draft(
                "Where can I pick up a replacement orientation ticket?",
                quote=REPLACEMENT,
                topic=2,
                ref=1,
            ),
            draft(frozen),
            draft("How long are tickets valid?\nWhat should I bring?"),
            draft(question),
            draft("How many days is an orientation ticket valid?"),
        ],
        {question: {"status": "answer", "text": VALIDITY, "citations": ["E1"]}},
    )
    suggestions = generate(workshop, model, excluded=[frozen])
    assert [item.question for item in suggestions] == [question]
    assert suggestions[0].sources[0].chunk_id == workshop[1].chunks[0].id
    assert suggestions[0].sources[0].source_path == "tickets.md"
    assert model.asked == [question]
    (payload,) = model.generation_inputs
    assert payload["brief"] == workshop[0].brief
    assert payload["unsupported_topics"] == ["Opening hours"]
    assert [topic["topic"] for topic in payload["topics"]] == [
        "Ticket validity",
        "Replacement tickets",
    ]
    assert frozen not in json.dumps(payload)


@pytest.mark.parametrize("status", ["refuse", "clarify", "answer"])
def test_suggestions_drop_questions_the_selected_agent_does_not_answer_completely(workshop, status):
    question = "How long do orientation tickets stay valid on weekends?"
    model = StarterModel(
        [draft(question)],
        {
            question: {
                "status": status,
                "text": "Which ticket do you mean?" if status == "clarify" else VALIDITY,
                "citations": ["E1"],
            }
        },
    )
    assert generate(workshop, model) == []
    assert model.asked == [question]


def test_model_failure_returns_no_suggestions(workshop):
    assert generate(workshop, StarterModel(ModelError("Provider unavailable"), {})) == []


def test_rental_suggestions_exclude_unknown_items_before_model_review(workshop):
    docs = Path(__file__).resolve().parents[1] / "examples/rental/docs"
    corpus = load_corpus(docs)
    row = next(chunk for chunk in corpus.chunks if "sku: TL-04" in chunk.text)
    terms = next(chunk for chunk in corpus.chunks if "Multiply the daily rate by" in chunk.text)
    requirements = workshop[0].model_copy(
        update={
            "brief": "Explain equipment rental charges and deposits.",
            "topics": [
                TopicAssessment(
                    topic="Calculate rental charge based on SKU, rental days, and quantity",
                    status="supported",
                    reason="The rate card lists a daily rate for each SKU.",
                    evidence=[
                        VerifiedExcerpt(
                            chunk_id=terms.id,
                            quote="Multiply the daily rate by the rental days and quantity to obtain the rental charge.",
                            source_path="rental-terms.md",
                        )
                    ],
                )
            ],
        }
    )
    supported = "What is the daily rate for TL-04?"
    model = StarterModel(
        [
            draft(
                "What is the total amount due at pickup for 1 drone and 2 tablets rented for 5 days?",
                "INR 1,900",
            ),
            draft(supported, "INR 450"),
        ],
        {},
    )
    runtime = AgentRuntime(
        AgentDefinition(system_prompt=requirements.brief, tool_ids=["csv_lookup", "calculator"]),
        corpus,
        model,
    )
    suggestions = generate_suggested_questions(
        requirements, corpus, runtime, model, RunBudget(10, 8000), excluded_questions=[]
    )
    assert [item["question"] for item in model.reviews] == [supported]
    assert [item.question for item in suggestions] == [supported]
    assert suggestions[0].sources[0].chunk_id == row.id
    assert model.generation_inputs[0]["rental_catalogue_items"][0] == ["LED Work Light", "TL-04"]
    assert model.generation_inputs[0]["topics"][0]["evidence"][0]["quote"] == "daily_rate_inr: 450"


def test_model_ranks_new_rate_card_questions_without_generating_items(workshop):
    docs = Path(__file__).resolve().parents[1] / "examples/rental/docs"
    corpus = load_corpus(docs)
    requirements = workshop[0].model_copy(
        update={
            "brief": "Look up daily rates and refundable deposits by SKU in the rate card.",
            "must_answer_topics": ["Look up daily rates and refundable deposits by SKU"],
        }
    )
    model = StarterModel([], {}, ranks=[2, 1, 2, 4, 5])
    runtime = AgentRuntime(
        AgentDefinition(system_prompt=requirements.brief, tool_ids=["csv_lookup", "calculator"]),
        corpus,
        model,
    )
    frozen = "What is the daily rate in INR for LED Work Light?"
    choices = generate_suggested_questions(
        requirements,
        corpus,
        runtime,
        model,
        RunBudget(10, 8000),
        excluded_questions=[frozen],
        previous_suggestions=("What happens if equipment is returned late?",),
    )
    assert frozen not in model.options
    assert [item.question for item in choices] == [model.options[index] for index in (1, 0, 3, 4)]
    assert all(item.sources[0].source_path == "rate-card.csv" for item in choices)
    assert not model.generation_inputs and not model.asked


def test_suggestions_drop_questions_that_already_give_the_requested_value(workshop):
    model = StarterModel(
        [draft("How long do tickets that expire 14 days after issue last?", "14 days after issue")],
        {},
    )
    assert generate(workshop, model) == []
    assert not model.asked


def test_suggestions_reject_a_false_premise_before_running_the_agent(workshop):
    question = "How long are orientation tickets valid after a replacement?"
    compound = "When do orientation tickets expire, and where can they be replaced?"
    model = StarterModel([draft(question), draft(compound)], {})
    assert generate(workshop, model) == []
    assert not model.asked
    [review] = model.reviews
    assert review["question"] == question
    assert VALIDITY in review["source_context"][0]


def test_budget_expiry_keeps_questions_that_already_passed(workshop):
    first = "How long do orientation tickets stay valid after issue?"
    second = "Where do I get a replacement orientation ticket?"
    model = StarterModel(
        [draft(first), draft(second, REPLACEMENT, topic=2, ref=2)],
        {
            first: {"status": "answer", "text": VALIDITY, "citations": ["E1"]},
            second: BudgetExceeded("latency"),
        },
    )
    assert [item.question for item in generate(workshop, model)] == [first]


def test_no_model_call_when_all_topics_lack_verified_evidence(workshop):
    requirements, corpus = workshop
    requirements.topics = requirements.topics[-1:]
    model = StarterModel([], {})
    assert generate((requirements, corpus), model) == []
    assert model.generation_inputs == []
