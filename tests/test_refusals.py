from forgeai.contracts import Requirements, TopicAssessment
from forgeai.refusals import declared_requests, resembles_supported_request


def test_declared_refusals_use_named_scope_and_only_explicit_document_gaps():
    requirements = Requirements.model_construct(
        must_refuse_topics=["Requests for transfer of venue keys", "Personal vendor records"],
        topics=[
            TopicAssessment(
                topic="On-call hours",
                status="unsupported",
                reason="The documents do not state the on-call hours.",
                evidence=[],
            ),
            TopicAssessment(
                topic="Refund amount",
                status="unsupported",
                reason="Copied quote did not match.",
                evidence=[],
            ),
        ],
    )
    pairs = declared_requests(requirements)
    assert len(pairs) == 3
    assert all("Decline" in expectation for _, expectation in pairs)
    assert "transfer of venue keys" in pairs[0][0]
    assert "on-call hours" in pairs[2][0]


def test_in_scope_quote_questions_are_not_refusal_candidates():
    supported = ["Calculate the total pickup quote"]
    refused = ["Live inventory", "Shipping fees"]
    assert resembles_supported_request(
        "What is the total pickup quote for 3 days?", supported, refused
    )
    assert not resembles_supported_request(
        "Can you tell me your live inventory?", supported, refused
    )
