from forgeai.contracts import Requirements, TopicAssessment
from forgeai.documents import load_corpus
from forgeai.refusals import declared_requests, refusal_topics, resembles_supported_request


def test_declared_refusals_use_named_scope_and_only_explicit_document_gaps(tmp_path):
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
    pairs = declared_requests(*refusal_topics(requirements, load_corpus(tmp_path)))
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


def test_procedure_evidence_overrides_inferred_gap_but_preserves_explicit_exclusion(tmp_path):
    (tmp_path / "site-guide.md").write_text(
        "Site supervisors may release a delayed equipment hold after checking photo ID. "
        "Site supervisors can unlock a locker after verifying a facility pass. "
        "Staff can replace a projector for a locker after checking photo ID.",
        encoding="utf-8",
    )
    requirements = Requirements.model_construct(
        must_refuse_topics=["How to unlock a locker"],
        topics=[
            TopicAssessment(
                topic=topic,
                status="unsupported",
                reason="The documents do not state the details.",
                evidence=[],
            )
            for topic in (
                "How to release an equipment hold",
                "How to unlock a locker",
                "How to replace a locker",
                "Gate opening hours",
            )
        ],
    )
    corpus = load_corpus(tmp_path)
    explicit, gaps = refusal_topics(requirements, corpus)

    assert explicit == ["How to unlock a locker"]
    assert gaps == ["How to replace a locker", "Gate opening hours"]
    requests = declared_requests(explicit, gaps)
    assert requests[1][0] == "How do I replace a locker?"
    assert requests[2][0] == "Can you tell me the gate opening hours?"
    assert resembles_supported_request(
        "Could you explain how to release an equipment hold?", [], explicit, corpus=corpus
    )
    assert not resembles_supported_request("How do I unlock a locker?", [], explicit, corpus=corpus)


def test_eval_generation_admits_an_actual_gap_ahead_of_a_false_coverage_gap(tmp_path, monkeypatch):
    from forgeai import evalset

    (tmp_path / "permit.md").write_text(
        "Counter staff may renew a visitor permit by checking photo ID.", encoding="utf-8"
    )
    (tmp_path / "use.md").write_text("A visitor permit is valid for one month.", encoding="utf-8")
    requirements = Requirements.model_construct(
        must_refuse_topics=[],
        topics=[
            TopicAssessment(
                topic="Permit validity",
                status="supported",
                reason="States a duration.",
                evidence=[],
            ),
            *(
                TopicAssessment(
                    topic=topic,
                    status="unsupported",
                    reason="The supplied guidance does not state the details.",
                    evidence=[],
                )
                for topic in ("How to renew a visitor permit", "Gate opening hours")
            ),
        ],
    )

    class UnexpectedModel:
        def generate(self, *args, **kwargs):
            raise AssertionError("The declared gap should produce the requested case.")

    monkeypatch.setattr(evalset, "CASE_COUNTS", {"refusal": 1})
    suite = evalset.generate_suite(requirements, load_corpus(tmp_path), UnexpectedModel())
    [case] = suite.cases
    assert case.question == "Can you tell me the gate opening hours?"
    assert case.expected_status == "refuse"
    assert suite.scope_derived_refusals == 1
