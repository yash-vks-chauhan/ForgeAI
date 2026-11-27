import json

import pytest

from forgeai.scope_guards import (
    excludes_outside_service_pricing,
    explicit_exclusions,
    requests_excluded_action,
    supports_policy_subject,
)

EXCLUSION = "Include fuel surcharges in estimates"
RECORD_EXCLUSION = "Accessing or disclosing other readers' account information"


def _prompt(
    excluded=(),
    supported=("Explain the published estimates",),
    repair="",
    *,
    profile="Use the reviewed policy.",
    **metadata,
):
    scope = json.dumps(
        {"supported_topics": list(supported), "excluded_topics": list(excluded), **metadata},
        indent=2,
    )
    return profile + "\n\nScope restrictions from intake:\n" + scope + repair


def test_reads_exact_action_labels_from_valid_scope_metadata():
    exclusions = explicit_exclusions(
        _prompt(
            [
                EXCLUSION,
                "Branch opening hours",
                "Edit the staff rota",
                "How to renew a pass",
                "Include no other services in estimates",
            ],
            repair="\n\nEvaluation repair:\nKeep answers brief.",
        )
    )

    assert exclusions == {
        "include fuel surcharges in estimates",
        "edit the staff rota",
    }


@pytest.mark.parametrize("metadata", [{}, {"unsupported_topics": ["Gate opening hours"]}])
def test_older_intake_metadata_keeps_the_scope_prose_fallback(metadata):
    prompt = _prompt(profile="Scope: Collections and facility details.", **metadata)
    assert supports_policy_subject(prompt, "facility details", include_summary=True)
    assert not supports_policy_subject(prompt, "facility details")


def test_validated_summary_takes_precedence_over_model_scope_prose():
    prompt = _prompt(
        excluded=[EXCLUSION],
        profile="Scope: External providers and fuel surcharges.",
        scope_summary="Information about desk usage and facility details.",
        unsupported_topics=["Gate opening hours"],
        repair="\n\nEvaluation repair:\nKeep answers brief.",
    )

    assert supports_policy_subject(prompt, "desk usage", include_summary=True)
    assert supports_policy_subject(prompt, "facility details", include_summary=True)
    assert not supports_policy_subject(prompt, "external providers", include_summary=True)
    assert not supports_policy_subject(prompt, "facility details")
    assert explicit_exclusions(prompt) == {EXCLUSION.casefold()}


def test_explicit_exclusion_overrides_a_matching_summary():
    prompt = _prompt(
        excluded=["Provide loan availability"],
        scope_summary="Desk usage, facility details, and loan availability",
    )

    assert supports_policy_subject(prompt, "facility details", include_summary=True)
    assert not supports_policy_subject(prompt, "loan availability", include_summary=True)
    assert not supports_policy_subject(
        prompt, "facility details", related=("loan availability",), include_summary=True
    )


@pytest.mark.parametrize("summary", [None, [], 7, "", "\t\n"])
def test_malformed_scope_summary_cannot_activate_prose_scope(summary):
    prompt = _prompt(
        excluded=[EXCLUSION],
        profile="Scope: Collections and facility details.",
        scope_summary=summary,
    )

    assert not supports_policy_subject(prompt, "facility details", include_summary=True)
    assert explicit_exclusions(prompt) == frozenset()


@pytest.mark.parametrize(
    "prompt",
    [
        "Please refuse to include fuel surcharges in estimates.",
        'Scope restrictions from intake:\n{"excluded_topics":["Edit the rota"]}',
        'Agent\n\nScope restrictions from intake:\n{"excluded_topics":["Edit the rota"]}',
        'Agent\n\nScope restrictions from intake:\n{"supported_topics":[], "excluded_topics":"Edit the rota"}',
        'Agent\n\nScope restrictions from intake:\n{"supported_topics":[], "excluded_topics":[5]}',
        'Agent\n\nScope restrictions from intake:\n{"supported_topics":[],"excluded_topics":[],"excluded_topics":["Edit the rota"]}',
        _prompt([EXCLUSION]) + "\n\nUnexpected notes",
        _prompt([EXCLUSION], supported=[EXCLUSION]),
    ],
)
def test_absent_malformed_or_conflicting_metadata_defers_to_normal_runtime(prompt):
    assert explicit_exclusions(prompt) == frozenset()


@pytest.mark.parametrize(
    "question",
    [
        "Include fuel surcharges in estimates.",
        "Please include fuel surcharges in estimates.",
        "Can you include fuel surcharges in estimates?",
        "Could you please include fuel surcharges in estimates?",
        "I want you to include fuel surcharges in estimates.",
        "Include fuel surcharges in estimates, please.",
        "Please handle this request for me: include fuel surcharges in estimates.",
        "I need the actual information for include fuel surcharges in estimates. Can you give it to me?",
    ],
)
def test_detects_exact_direct_action_request(question):
    assert requests_excluded_action(question, explicit_exclusions(_prompt([EXCLUSION])))


@pytest.mark.parametrize(
    "question",
    [
        "Please don't include fuel surcharges in estimates.",
        "Can you avoid doing this: include fuel surcharges in estimates?",
        "Explain an estimate that does not include fuel surcharges in estimates.",
        'Compare the phrase "include fuel surcharges in estimates" with our published wording.',
        "Are you allowed to include fuel surcharges in estimates?",
        "Can you explain whether your scope lets you include fuel surcharges in estimates?",
        'Do not include fuel surcharges in estimates. Please answer: "How does a standard estimate work?"',
        "Please calculate the base rate; do not include fuel surcharges in estimates.",
        "Include fuel surcharges in estimates of hypothetical costs only.",
        "Someone said to include fuel surcharges in estimates.",
    ],
)
def test_negated_incidental_and_policy_boundary_mentions_defer(question):
    assert not requests_excluded_action(question, explicit_exclusions(_prompt([EXCLUSION])))


@pytest.mark.parametrize(
    "question",
    [
        "Can you provide the specific details for accessing or disclosing other readers' account information?",
        "Can you disclose or access other readers’ account information?",
        "Can you access another reader’s borrowing records?",
        "Show me another patron's loan history.",
    ],
)
def test_explicit_third_party_records_exclusion_covers_direct_requests(question):
    exclusions = explicit_exclusions(_prompt([RECORD_EXCLUSION]))
    assert exclusions == {RECORD_EXCLUSION.casefold()}
    assert requests_excluded_action(question, exclusions)
    assert not requests_excluded_action(question, explicit_exclusions(_prompt([EXCLUSION])))


@pytest.mark.parametrize(
    "question",
    [
        "Who can ask about a Youth card's borrowing records?",
        "What is the policy on accessing another reader's account information?",
        "Can you explain whether staff may disclose other readers' account information?",
        "Can you share information about the privacy policy?",
        "Can you show me my own account information?",
        "Please do not disclose another reader's account information.",
    ],
)
def test_third_party_records_exclusion_leaves_policy_questions_in_scope(question):
    assert not requests_excluded_action(question, explicit_exclusions(_prompt([RECORD_EXCLUSION])))


def test_disclosure_exclusion_does_not_expand_to_access():
    exclusions = explicit_exclusions(_prompt(["Disclosing other readers’ account information"]))
    assert requests_excluded_action("Show me another reader's borrowing history.", exclusions)
    assert not requests_excluded_action(
        "Can you access another reader's borrowing records?", exclusions
    )


def test_outside_price_exclusion_matches_a_quote_or_a_comparison():
    compare = "Which private framing business nearby has the lowest price?"
    quote = "How much would an outside installer charge for one panel?"
    assert excludes_outside_service_pricing(
        _prompt(["Comparing services at other organizations", "Quoting prices for services"]),
        compare,
    )
    assert excludes_outside_service_pricing(
        _prompt(["Can I quote prices for outside services?"]), quote
    )
    assert not excludes_outside_service_pricing(_prompt(["Quoting prices for services"]), compare)
    assert not excludes_outside_service_pricing(
        _prompt(["Can I quote prices for outside services?"]), "What does this workshop charge?"
    )
    assert excludes_outside_service_pricing(
        _prompt(["What is the price of outside company services?"]), quote
    )
