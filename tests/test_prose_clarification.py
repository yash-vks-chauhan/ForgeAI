from pathlib import Path

import pytest

from forgeai.documents import Chunk, load_corpus
from forgeai.prose_clarification import try_prose_clarification

LIMITS = (
    "## Reserving studio rooms\n\n"
    "A Basic pass allows up to two studio rooms at a time. "
    "A Team pass permits up to four studio rooms at a time. "
    "A Partner pass permits up to six studio rooms at a time."
)
RATES = (
    "A reserved berth incurs USD 8 per calendar hour, capped at USD 40 per berth. "
    "A reserved bay is charged USD 6 per calendar hour, capped at USD 30 per bay."
)


def _chunk(text, document="policy"):
    return Chunk(f"{document}:text:1", document, "words 1-120", text)


@pytest.mark.parametrize(
    "policy",
    [
        "Branch deliveries require 1 inspection form. Partner deliveries require one inspection form.",
        "Branch deliveries require one inspection form. Partner deliveries require two dispatch forms.",
        "## Examples\n\nBranch deliveries require one inspection form. Partner deliveries require two inspection forms.",
    ],
)
def test_required_count_needs_different_rules_for_the_same_object(policy):
    question = "How many inspection forms do we need for deliveries?"
    assert try_prose_clarification(question, [_chunk(policy)]) is None


@pytest.mark.parametrize("alias_clause", ["Staff call either item", "Staff never call either item"])
def test_shared_item_name_only_clarifies_when_documents_explicitly_use_it(alias_clause):
    chunk = _chunk(
        "The soft sleeve is available only at North Station. "
        f"The rigid box is available only at South Station. {alias_clause} a transport pack."
    )
    assert try_prose_clarification("Where can I get the soft sleeve?", [chunk]) is None
    result = try_prose_clarification("Which location has the transport pack?", [chunk])
    if "never" in alias_clause:
        assert result is None
    else:
        assert result is not None
        assert result.response.status == "clarify"
        assert result.response.text == "Do you mean the soft sleeve or the rigid box?"
        assert result.response.citations == [chunk.id]


def test_example_only_alias_does_not_supply_an_operating_rule(tmp_path):
    (tmp_path / "training.md").write_text(
        "## Worked examples\n\n### Training scenario\n\n"
        "The soft sleeve is available only at North Station. "
        "The rigid box is available only at South Station. Staff call either item a transport pack.",
        encoding="utf-8",
    )
    corpus = load_corpus(tmp_path, chunk_words=20, overlap_words=8)
    question = "Where can I get the transport pack?"
    assert try_prose_clarification(question, corpus.search(question), corpus=corpus) is None


def test_shared_label_can_explicitly_apply_to_both_items():
    guide = _chunk(
        "The fabric strip is available only at North Desk. "
        "The folding holder is available only at South Desk. People call both items a travel set."
    )
    result = try_prose_clarification("Which desk has the travel set?", [guide])
    assert result is not None
    assert result.response.text == "Do you mean the fabric strip or the folding holder?"
    assert result.response.citations == [guide.id]


@pytest.mark.parametrize("qualifier", ["", ", if I'm an ordinary member"])
def test_personal_count_asks_for_missing_tier(qualifier):
    chunk = _chunk(LIMITS)
    result = try_prose_clarification(
        f"How many studio rooms can I reserve at once with my pass{qualifier}?", [chunk]
    )

    assert result is not None
    assert result.response.status == "clarify"
    assert result.response.text == "Do you mean Basic pass, Team pass, or Partner pass?"
    assert result.response.citations == [chunk.id]
    assert result.evidence == (chunk,)


@pytest.mark.parametrize(
    "question",
    [
        "How many studio rooms can I reserve at once with my Team pass?",
        "How many studio rooms can I reserve at once with my pass, if I'm a team member?",
        "How many studio rooms can I reserve at once with my pass, if I'm an ordinary Team member?",
        "How many studio rooms can I cancel at once with my pass?",
        "How many rehearsal rooms can I reserve at once with my pass?",
        "Compare how many studio rooms I can reserve with a Basic pass and a Team pass.",
    ],
)
def test_personal_count_defers_when_tier_action_or_subject_does_not_match(question):
    assert try_prose_clarification(question, [_chunk(LIMITS)]) is None


@pytest.mark.parametrize(
    "text",
    [
        LIMITS.replace("## Reserving studio rooms", "## Canceling studio rooms"),
        LIMITS.replace("at a time. A", "at a time.\n\nA"),
        LIMITS.replace("up to four", "up to two").replace("up to six", "up to two"),
        LIMITS.replace("four studio rooms at a time.", "four studio rooms at a time on Sundays."),
        LIMITS + "\n\nAn ordinary member always has a Basic pass.",
    ],
)
def test_personal_count_requires_co_located_parallel_limits_without_resolved_context(text):
    query = "How many studio rooms can I reserve at once with my pass, if I'm an ordinary member?"
    assert try_prose_clarification(query, [_chunk(text)]) is None


def test_personal_rate_asks_for_one_referent_using_matching_source_rules():
    chunk = _chunk(RATES)
    result = try_prose_clarification(
        "How much does a reserved item cost per hour for me, if I have a berth "
        "or a bay that is reserved?",
        [chunk],
    )

    assert result is not None
    assert result.response.status == "clarify"
    assert result.response.text == "Do you mean reserved berth or reserved bay?"
    assert result.response.citations == [chunk.id]


@pytest.mark.parametrize(
    "rates",
    [
        RATES.replace("reserved bay", "occupied bay"),
        RATES.replace("per calendar hour", "per day", 1),
        RATES.replace("USD 6", "USD 8"),
        RATES.replace("USD 6", "EUR 6"),
        RATES.replace(". A reserved bay", ".\n\nA reserved bay"),
    ],
)
def test_personal_rate_defers_if_source_rules_differ_in_topic_or_conditions(rates):
    question = (
        "How much does a reserved item cost per hour for me, if I have a berth "
        "or a bay that is reserved?"
    )
    assert try_prose_clarification(question, [_chunk(rates)]) is None


def test_rate_comparison_and_multiple_source_contexts_defer():
    assert (
        try_prose_clarification(
            "How much do both the reserved berth and reserved bay cost per hour?", [_chunk(RATES)]
        )
        is None
    )
    question = (
        "How much does a reserved item cost per hour for me, if I have a berth "
        "or a bay that is reserved?"
    )
    assert try_prose_clarification(question, [_chunk(RATES), _chunk(RATES, "other_policy")]) is None


def test_studio_check_in_asks_which_preparation_path_applies():
    corpus = load_corpus(Path(__file__).parent / "fixtures" / "rehearsal" / "docs")
    question = "Do I need to check in at the studio?"

    result = try_prose_clarification(question, corpus.search(question))

    assert result is not None
    assert result.response.status == "clarify"
    assert "Live presenters" in result.response.text
    assert "Prerecorded shows" in result.response.text
    assert len(result.evidence) == 1
    [evidence] = result.evidence
    assert "Live presenters must check in at the studio 15 minutes before transmission." in (
        evidence.text
    )
    assert "Prerecorded shows do not require studio check-in." in evidence.text
    assert result.response.citations == [evidence.id]


OBLIGATIONS = (
    "## Preparing to ride\n\n"
    "Onsite riders must sign in at the depot 10 minutes before departure. "
    "Remote riders need not sign in at the depot."
)


@pytest.mark.parametrize(
    "question",
    [
        "Do I need to sign in at the depot?",
        "Do we have to sign-in at the depot?",
        "Must I sign in at the depot?",
        "Am I required to sign in at the depot?",
        "Are we required to sign in at the depot?",
    ],
)
def test_personal_obligation_supports_equivalent_question_forms(question):
    chunk = _chunk(OBLIGATIONS)
    result = try_prose_clarification(question, [chunk])

    assert result is not None
    assert result.response.status == "clarify"
    assert (
        result.response.text == "Which applies to your situation, Onsite riders or Remote riders?"
    )
    assert result.response.citations == [chunk.id]


@pytest.mark.parametrize(
    "question",
    [
        "Do I need to sign in at the depot as a remote rider?",
        "As an onsite rider, must I sign in at the depot?",
        "Do both onsite and remote riders need to sign in at the depot?",
        "Do I need to sign in at the garage?",
        "Do I need to check out at the depot?",
        "Do I need to sign in at the depot if I have already signed online?",
    ],
)
def test_personal_obligation_defers_for_explicit_conditions_and_unrelated_actions(question):
    assert try_prose_clarification(question, [_chunk(OBLIGATIONS)]) is None


@pytest.mark.parametrize(
    "policy",
    [
        OBLIGATIONS.replace("Remote riders", "Onsite riders"),
        OBLIGATIONS.replace("Onsite riders", "All riders"),
        OBLIGATIONS.replace("need not", "must"),
        OBLIGATIONS.replace("need not", "must not"),
        OBLIGATIONS.replace("need not sign in", "need not check out"),
        OBLIGATIONS.replace(". Remote riders", ".\n\nRemote riders"),
        OBLIGATIONS.replace("Onsite riders", "Example riders"),
    ],
)
def test_personal_obligation_requires_distinct_qualifiers_and_parallel_rules(policy):
    assert try_prose_clarification("Must I sign in at the depot?", [_chunk(policy)]) is None


def test_personal_obligation_defers_when_several_source_contexts_match():
    assert (
        try_prose_clarification(
            "Must I sign in at the depot?",
            [_chunk(OBLIGATIONS), _chunk(OBLIGATIONS, "other-source")],
        )
        is None
    )


DURATIONS = (
    "A Standard permit allows up to two camera kits at a time, with an initial term of three "
    "business days. A Premium permit allows up to four camera kits at a time, with an initial "
    "term of five business days."
)


@pytest.mark.parametrize(
    ("question", "source", "alternatives"),
    [
        (
            "How many studio rooms am I allowed at a time?",
            LIMITS,
            ("Basic pass", "Team pass", "Partner pass"),
        ),
        (
            "How many studio rooms are we permitted at any one time?",
            LIMITS,
            ("Basic pass", "Team pass", "Partner pass"),
        ),
        (
            "How long is my initial term for camera kits?",
            DURATIONS,
            ("Standard permit", "Premium permit"),
        ),
        (
            "How long is our validity period?",
            "A day pass has a validity period of one day. "
            "A weekly pass has a validity period of seven days.",
            ("day pass", "weekly pass"),
        ),
        (
            "How much are we charged per calendar hour for our reserved item?",
            RATES,
            ("reserved berth", "reserved bay"),
        ),
        (
            "How much am I charged per hour for my berth?",
            "A basic berth incurs USD 4 per hour. A premium berth incurs USD 6 per hour.",
            ("basic berth", "premium berth"),
        ),
    ],
)
def test_open_personal_questions_reuse_parallel_source_rules(question, source, alternatives):
    chunk = _chunk(source)
    result = try_prose_clarification(question, [chunk])

    assert result is not None
    assert result.response.status == "clarify"
    assert all(label in result.response.text for label in alternatives)
    assert result.response.citations == [chunk.id]
    assert result.evidence == (chunk,)


@pytest.mark.parametrize(
    ("question", "source"),
    [
        ("How many studio rooms am I allowed at a time with my Basic pass?", LIMITS),
        ("How many rehearsal rooms am I allowed at a time?", LIMITS),
        (
            "How many studio rooms am I allowed at a time?",
            "A school membership allows up to two studio rooms at a time. "
            "A guest pass permits up to four studio rooms at a time.",
        ),
        ("How long is my initial term for microphones?", DURATIONS),
        ("How long is my initial term for camera kits with a Premium permit?", DURATIONS),
        (
            "How long is my initial term for camera kits?",
            DURATIONS.replace("five business", "three business"),
        ),
        (
            "How long is my initial term for camera kits?",
            DURATIONS.replace("five business", "five calendar"),
        ),
        (
            "How much am I charged per calendar hour for my item?",
            RATES,
        ),
        (
            "How much am I charged per calendar hour for my reserved berth?",
            RATES,
        ),
        (
            "How much am I charged per calendar hour for my reserved item?",
            RATES.replace("reserved bay", "occupied bay"),
        ),
        (
            "How much am I charged per calendar hour for my reserved item?",
            RATES.replace("USD 6", "EUR 6"),
        ),
        (
            "How much am I charged per hour for my premium berth?",
            "A premium berth incurs USD 4 per hour.\n\n"
            "A gold premium berth incurs USD 6 per hour. "
            "A silver premium berth incurs USD 8 per hour.",
        ),
        (
            "Compare how long my initial term lasts for Standard and Premium permits.",
            DURATIONS,
        ),
    ],
)
def test_open_personal_questions_defer_when_subject_or_condition_is_already_fixed(question, source):
    assert try_prose_clarification(question, [_chunk(source)]) is None


def test_open_personal_duration_rejects_multiple_competing_source_contexts():
    assert (
        try_prose_clarification(
            "How long is my initial term for camera kits?",
            [_chunk(DURATIONS), _chunk(DURATIONS, "another-source")],
        )
        is None
    )


@pytest.mark.parametrize(
    ("question", "alternatives"),
    [
        (
            "How much am I charged per calendar day for my overdue item?",
            ("overdue book", "overdue activity kit"),
        ),
        (
            "How long is my initial loan for books?",
            ("Adult card", "Youth card", "Visitor card"),
        ),
        (
            "How many books am I allowed at a time?",
            ("Adult card", "Youth card", "Visitor card"),
        ),
    ],
)
def test_open_personal_question_shapes_against_library_source(question, alternatives):
    corpus = load_corpus(Path(__file__).resolve().parents[1] / "examples/library/docs")
    result = try_prose_clarification(question, corpus.search(question))

    assert result is not None
    assert result.response.status == "clarify"
    assert all(label in result.response.text for label in alternatives)
    assert result.response.citations == [result.evidence[0].id]
    assert all(label in result.evidence[0].text for label in alternatives)


def test_open_personal_count_defers_when_a_separate_source_has_its_own_rule():
    assert (
        try_prose_clarification(
            "How many studio rooms am I allowed at a time?",
            [
                _chunk(LIMITS),
                _chunk(
                    "A guest membership allows up to five studio rooms at a time.",
                    "different-source",
                ),
            ],
        )
        is None
    )


ROLE_PERMISSION = (
    "A provisional operator may use the calibration station only while a trained technician is present. "
    "A qualified operator may use the calibration station independently."
)
ROLE_FILING = (
    "A daytime coordinator files the transfer sheet within 20 minutes of closing. "
    "An overnight coordinator sends the transfer sheet with the register, in the same submission."
)


@pytest.mark.parametrize(
    ("question", "source", "expected"),
    [
        (
            "Which conditions apply if we use the calibration station?",
            ROLE_PERMISSION,
            "provisional operator or qualified operator",
        ),
        (
            "When must we submit our transfer sheet?",
            ROLE_FILING,
            "daytime coordinator or overnight coordinator",
        ),
    ],
)
def test_personal_role_question_asks_which_explicit_rule_applies(question, source, expected):
    chunk = _chunk(source)
    result = try_prose_clarification(question, [chunk])

    assert result is not None
    assert result.response.status == "clarify"
    assert expected in result.response.text
    assert result.response.citations == [chunk.id]
    assert result.evidence == (chunk,)


@pytest.mark.parametrize(
    ("question", "source"),
    [
        (
            "What conditions apply when I use the calibration station as a qualified operator?",
            ROLE_PERMISSION,
        ),
        ("What conditions apply when I use the packing station?", ROLE_PERMISSION),
        ("Compare the two operator rules for using the calibration station.", ROLE_PERMISSION),
        (
            "What conditions apply when I use the calibration station?",
            ROLE_PERMISSION.replace("qualified operator", "trained technician"),
        ),
        (
            "What conditions apply when I use the calibration station?",
            ROLE_PERMISSION.replace(". A qualified", ".\n\nA qualified"),
        ),
        (
            "What conditions apply when I use the calibration station?",
            ROLE_PERMISSION + " A qualified operator cannot use the calibration station.",
        ),
        ("When should I file the transfer sheet for daytime work?", ROLE_FILING),
        ("When should I file the inventory sheet?", ROLE_FILING),
        (
            "When should I file the transfer sheet?",
            ROLE_FILING.replace(
                "the transfer sheet with the register", "the shipping sheet with the register"
            ),
        ),
        (
            "When should I file the transfer sheet?",
            ROLE_FILING
            + " A relief coordinator files the transfer sheet after verifying the register.",
        ),
        ("When should I file the transfer sheet?", f"## Examples\n\n{ROLE_FILING}"),
    ],
)
def test_personal_role_question_defers_on_fixed_subject_or_nonparallel_source(question, source):
    assert try_prose_clarification(question, [_chunk(source)]) is None


@pytest.mark.parametrize(
    ("question", "source"),
    [
        ("What conditions apply when I use the calibration station?", ROLE_PERMISSION),
        ("When should I file the transfer sheet?", ROLE_FILING),
    ],
)
def test_personal_role_question_defers_with_competing_source_contexts(question, source):
    first_rule = source.split(". ", maxsplit=1)[0] + "."
    assert (
        try_prose_clarification(question, [_chunk(source), _chunk(first_rule, "other-guide")])
        is None
    )


@pytest.mark.parametrize(
    ("question", "source", "labels"),
    [
        (
            "When should I file the show log?",
            "programme-records.md",
            ("live presenter", "prerecorded presenter"),
        ),
        (
            "What conditions apply when I operate the live console?",
            "studio-operations.md",
            ("trainee presenter", "certified presenter"),
        ),
    ],
)
def test_personal_role_questions_against_original_cedar_documents(question, source, labels):
    corpus = load_corpus(Path(__file__).parent / "fixtures" / "rehearsal" / "docs")
    result = try_prose_clarification(question, corpus.search(question))

    assert result is not None
    assert result.response.status == "clarify"
    assert all(label in result.response.text for label in labels)
    assert [
        item.path for item in corpus.documents if item.id == result.evidence[0].document_id
    ] == [source]
    assert result.response.citations == [result.evidence[0].id]
