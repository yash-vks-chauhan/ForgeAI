import pytest

from forgeai.eval_questions import verify_extractive_question
from forgeai.evalset import EvalCase, ExpectedFact, FactEvidence


def make_case(question: str, quote: str, *, source: str = "policy.md") -> EvalCase:
    return EvalCase(
        id="candidate",
        category="single",
        expected_status="answer",
        question=question,
        expectation="Answer from the source clause.",
        facts=[
            ExpectedFact(
                text=quote,
                evidence=[
                    FactEvidence(
                        chunk_id="doc:text:1",
                        quote=quote,
                        source_id="doc",
                        source_path=source,
                        source_sha256="a" * 64,
                        locator="words 1-10",
                    )
                ],
            )
        ],
    )


@pytest.mark.parametrize(
    ("question", "quote", "valid"),
    [
        (
            "How many days are included with pickup on March 1 and return on March 3?",
            "Rental days include both pickup and return dates.",
            False,
        ),
        (
            "What happens if equipment is returned after the confirmed pickup time?",
            "Return equipment to the pickup counter. A return after the confirmed return time incurs a fee.",
            False,
        ),
        (
            "What happens if equipment is returned before the confirmed return time?",
            "Equipment returned after the confirmed return time incurs a fee.",
            False,
        ),
        (
            "What happens if equipment is returned after the confirmed return time?",
            "Equipment returned after the confirmed return time incurs a fee.",
            True,
        ),
        (
            "If a renter requests an extension before the confirmed return time, what is the impact on the rental charge?",
            "A renter can request an extension before the confirmed return time. A request alone does not change the deadline.",
            False,
        ),
        (
            "If a renter requests an extension before the confirmed return time, what is the impact on the deadline?",
            "A renter can request an extension before the confirmed return time. A request alone does not change the deadline.",
            True,
        ),
        (
            "If staff arrive without a uniform, where do they sign in?",
            "Staff sign in at the front desk.",
            False,
        ),
        (
            "If staff arrive without a badge, where do they sign in?",
            "Staff who arrive without a badge sign in at the front desk.",
            True,
        ),
        (
            "Where do staff sign in when they arrive without a uniform?",
            "Staff sign in at the front desk.",
            False,
        ),
        (
            "If a coat is returned with damage, is the deposit refunded?",
            "The deposit is refunded if a coat is returned without damage.",
            False,
        ),
        (
            "Can I collect the packet on Monday?",
            "Packets are collected from the desk.",
            False,
        ),
        (
            "What is the deadline after 3 missed sessions?",
            "After three missed sessions, applicants must submit a form within one week.",
            True,
        ),
        (
            "How many people can enter when the weather is stormy?",
            "When the weather is stormy, only two people can enter.",
            True,
        ),
        (
            "What must a parent or guardian do to attend registration?",
            "A parent or guardian must attend registration, show proof of a current "
            "district address, and sign the consent form.",
            False,
        ),
        (
            "What must a parent or guardian do for registration?",
            "A parent or guardian must attend registration, show proof of a current "
            "district address, and sign the consent form.",
            True,
        ),
        (
            "What must a parent or guardian do to attend registration?",
            "To attend registration, a parent or guardian must sign the consent form.",
            True,
        ),
    ],
)
def test_extractive_question_requires_anchored_scenarios(question, quote, valid) -> None:
    assert verify_extractive_question(make_case(question, quote)) is valid


def test_csv_cases_use_a_distinct_question_validation_path() -> None:
    case = make_case("What is the total for 5 items?", "rate: 20", source="prices.csv")
    assert verify_extractive_question(case)


def test_question_can_use_an_organization_name_from_the_cited_document() -> None:
    case = make_case(
        "How much is the card replacement fee at Paperbridge Library?",
        "The card replacement fee is INR 40.",
    )

    def heading_contains(source: str, name: str) -> bool:
        return source == "doc" and name == "Paperbridge Library"

    assert verify_extractive_question(case, source_contains=heading_contains)
    assert not verify_extractive_question(case)


@pytest.mark.parametrize(
    ("question", "quote"),
    [
        (
            "What is the refundable deposit in INR for renting a single Compact Mixing Drill?",
            "A written quote is valid for 48 hours from issue and does not reserve stock.",
        ),
        (
            "What is the refundable deposit in INR for renting a single Cordless Driver?",
            "The rate card gives the rental rate in INR for one unit on one calendar day "
            "and its refundable security deposit.",
        ),
        (
            "What is the refundable deposit in INR for the cordless driver?",
            "The reimbursement form requires a refundable deposit of INR 900.",
        ),
        (
            "What is the refundable deposit for the work light?",
            "The work light costs INR 450 and has a refundable deposit due at pickup.",
        ),
        (
            "How many people can enter the hall?",
            "People entering the hall must wait for two minutes before opening the door.",
        ),
        (
            "How long is the permit valid?",
            "Permit inspections begin within 48 hours of a request.",
        ),
        ("Where are the lockers?", "The membership policy sets the application fee."),
    ],
)
def test_property_requires_relevant_cited_evidence(question, quote) -> None:
    case = make_case(question, quote)

    def lookup(source, _name):
        return source == "different-source"

    assert not verify_extractive_question(case, source_contains=lookup)


@pytest.mark.parametrize(
    ("question", "quote"),
    [
        ("How much is a work light's refundable deposit?", "The work light deposit is INR 1000."),
        ("What is the refundable deposit for this camera?", "This camera holds a 100 USD deposit."),
        ("How many guests can enter the hall?", "Only four guests may enter the hall."),
        ("How long is the permit valid?", "The permit is valid for 14 days."),
        ("How long is the permit valid?", "The permit is valid for 45 minutes."),
    ],
)
def test_literal_quantities_support_the_requested_property(question, quote) -> None:
    assert verify_extractive_question(make_case(question, quote))


@pytest.mark.parametrize(
    ("question", "quote"),
    [
        (
            "Can a damaged card be exchanged, and if so, what are the conditions?",
            "A damaged card can be exchanged without charge if the old card is surrendered.",
        ),
        (
            "Who can replace a lost card after identity verification?",
            "Desk staff can replace a lost card after verifying identity.",
        ),
        (
            "How soon after verification does a new card become active?",
            "New cards work immediately after the desk verifies the application.",
        ),
    ],
)
def test_common_question_transitions_preserve_valid_evidence(question, quote) -> None:
    assert verify_extractive_question(make_case(question, quote))


@pytest.mark.parametrize(
    ("question", "quote"),
    [
        (
            "How is the deposit calculated for multiple bookings?",
            "Multiply the deposit by the quantity at checkout.",
        ),
        (
            "What amounts are included at checkout, and how are they determined?",
            "Checkout charges include fees and deposits.",
        ),
    ],
)
def test_single_question_cannot_require_unquoted_facts(question, quote) -> None:
    assert not verify_extractive_question(make_case(question, quote))


@pytest.mark.parametrize(
    ("question", "quote", "valid"),
    [
        (
            "How is the rental charge calculated based on SKU, rental days, and quantity?",
            "The rate card gives the rental rate in INR for one unit on one calendar day "
            "and its refundable security deposit.",
            False,
        ),
        (
            "How does the assistant calculate the rental charge for a pickup quote "
            "based on SKU, rental days, and quantity?",
            "A same-day rental counts as one day.",
            False,
        ),
        (
            "How is the rental charge calculated based on SKU, rental days, and quantity?",
            "Multiply the deposit by the quantity, without multiplying it by the rental days.",
            False,
        ),
        (
            "How is the rental charge calculated based on SKU, rental days, and quantity?",
            "Multiply the daily rate by the rental days and quantity to obtain the rental charge.",
            True,
        ),
        (
            "How does the assistant calculate the rental charge for a pickup quote?",
            "Multiply the daily rate by the rental days and quantity to obtain the rental charge.",
            True,
        ),
        (
            "How are late fees applied to a rental agreement?",
            "Multiply the deposit by the quantity, without multiplying it by the rental days.",
            False,
        ),
        (
            "How are late fees applied to a rental agreement?",
            "A return after the confirmed time incurs one extra day of the booked daily "
            "rate per unit for each started 24-hour period of lateness.",
            True,
        ),
        (
            "How do late fees apply to a rental agreement?",
            "An overdue return incurs an extra day of rental charges.",
            True,
        ),
    ],
)
def test_operation_request_requires_its_measure_and_rule(question, quote, valid) -> None:
    assert verify_extractive_question(make_case(question, quote)) is valid


def test_address_proof_requires_a_qualifying_document() -> None:
    question = "What documents can applicants present to prove their address?"
    assert not verify_extractive_question(
        make_case(question, "Applicants present photo identification and proof of address.")
    )
    assert verify_extractive_question(
        make_case(question, "A recent water bill is accepted as proof of address.")
    )


@pytest.mark.parametrize(
    ("question", "quote", "valid"),
    [
        (
            "What is the maximum number of tool kits an apprentice can borrow at once?",
            "An apprentice may borrow up to four tool kits at once, for a loan of 21 days.",
            True,
        ),
        (
            "What is the maximum number of tool kits an apprentice can borrow at once?",
            "An apprentice permit is available to residents who are at least 16 years old.",
            False,
        ),
        (
            "What is the maximum number of tool kits an apprentice can borrow at once?",
            "An apprentice may exchange a damaged tool kit for free after showing identification.",
            False,
        ),
        (
            "What is the maximum number of tool kits allowed?",
            "Members may borrow tool kits for up to 14 calendar days.",
            False,
        ),
        (
            "What is the maximum number of tool kits allowed?",
            "Members can borrow six first-aid kits or reserve tool kits at the desk.",
            False,
        ),
        (
            "What is the maximum number of tool kits allowed?",
            "Members who borrow tool kits must wait 14 calendar days before another loan.",
            False,
        ),
        (
            "What is the permitted count of visitor passes?",
            "Visitor passes are limited to 5 for each organizer.",
            True,
        ),
        (
            "What is the total number of visitor passes available?",
            "The total number of visitor passes available is twenty-one.",
            True,
        ),
        (
            "What is the maximum number of visitor passes?",
            "The duration for visitor passes is 12 weeks.",
            False,
        ),
        (
            "What is the maximum number of visitor passes?",
            "Visitor passes are 12 USD each.",
            False,
        ),
    ],
)
def test_number_of_questions_require_a_count_of_the_same_object(question, quote, valid):
    assert verify_extractive_question(make_case(question, quote)) is valid


@pytest.mark.parametrize(
    ("quote", "valid"),
    [
        ("The planned case count still applies.", False),
        ("The planned case count is three.", True),
        ("There are 3 planned cases.", True),
    ],
)
def test_named_case_count_requires_an_actual_value(quote, valid):
    assert verify_extractive_question(make_case("What is the planned case count?", quote)) is valid


def test_relative_remainder_requires_a_named_set_for_standalone_question():
    assert not verify_extractive_question(
        make_case(
            "What is the status of the other planned cases?",
            "The other planned cases are held for inspection.",
        )
    )
    assert verify_extractive_question(
        make_case(
            "What happened to the other planned cases for Slot B?",
            "The other planned cases for Slot B are held for inspection.",
        )
    )


def test_direction_to_ask_for_identity_is_not_an_answer_key_for_identity():
    assert not verify_extractive_question(
        make_case(
            "What item is the visitor asking about when they use the shared name?",
            "Ask which item the visitor wants when they use the shared name.",
        )
    )


@pytest.mark.parametrize("category", ["single", "cross"])
def test_every_expected_fact_must_relate_to_the_question(category):
    desk = make_case(
        "Can the service desk authorize individual bookings?",
        "The service desk does not authorize individual bookings.",
    )
    unrelated = make_case(
        "Where are spare cables stored?",
        "Spare cables are stored at reception.",
    )
    with_unrelated_fact = desk.model_copy(
        update={"category": category, "facts": [*desk.facts, *unrelated.facts]}
    )
    assert not verify_extractive_question(with_unrelated_fact)


@pytest.mark.parametrize(
    ("question", "quote", "valid"),
    [
        (
            "What is the borrowing limit for tool kits for an apprentice?",
            "An apprentice may borrow up to four tool kits at once.",
            True,
        ),
        (
            "What are the borrowing limits for tool kits for an apprentice?",
            "An apprentice permit is available to residents aged 7 through 15.",
            False,
        ),
        (
            "What is the borrowing limit for tool kits for an apprentice?",
            "An apprentice may freely exchange damaged tool kits after showing ID.",
            False,
        ),
        (
            "What is the borrowing limit for tool kits?",
            "Members may borrow tool kits for 14 calendar days.",
            False,
        ),
        (
            "What is the borrowing limit for tool kits?",
            "Members may borrow $5 tool kits at the front counter.",
            False,
        ),
        (
            "What is the borrowing limit for tool kits in days?",
            "Members may borrow tool kits for 14 calendar days.",
            True,
        ),
        (
            "What is the borrowing limit for tool kits in days?",
            "Members may borrow four tool kits at once.",
            False,
        ),
        (
            "What are the reservation limits on rehearsal rooms?",
            "Members may reserve up to three rehearsal rooms at once.",
            True,
        ),
    ],
)
def test_object_limit_questions_require_the_requested_quantity_or_measure(question, quote, valid):
    assert verify_extractive_question(make_case(question, quote)) is valid
