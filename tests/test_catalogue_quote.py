from pathlib import Path

import pytest

from forgeai.catalogue_quote import try_catalogue_quote
from forgeai.documents import load_corpus
from forgeai.tools import ToolRegistry

TERMS = (
    "Multiply the daily rate by the rental days and quantity to obtain the rental charge. "
    "Multiply the deposit by the quantity, without multiplying it by the rental days. "
    "The amount due at pickup is the rental charge plus the refundable deposit."
)
ROWS = (
    "sku,item,daily_rate_inr,refundable_deposit_inr\nP-08,Cedar Stand,450,1000\nH-99,Clamp,20,100\n"
)


def _registry(path: Path, *, csv: str = ROWS, terms: str = TERMS, allowed=None) -> ToolRegistry:
    (path / "inventory.csv").write_text(csv, encoding="utf-8")
    (path / "commercial-policy.md").write_text(terms, encoding="utf-8")
    return ToolRegistry(
        load_corpus(path), ["csv_lookup", "calculator"] if allowed is None else allowed
    )


@pytest.mark.parametrize(
    "question",
    [
        "What is the pickup quote for two P-08 units for 3 rental days? "
        "Give the rental charge, refundable deposit and total separately.",
        "Please quote Cedar Stand x 2 for a 3-day rental.",
        "Give an estimate for Cedar Stand for three days, quantity=2.",
        "Quote two Cedar Stand for 3 days in INR.",
    ],
)
def test_quote_uses_verified_policy_and_exact_tools(tmp_path, question):
    result = try_catalogue_quote(question, _registry(tmp_path))
    assert result is not None
    assert result.response.status == "answer"
    assert result.response.text == (
        "Rental charge: INR 2,700\nRefundable deposit: INR 2,000\nPickup total: INR 4,700"
    )
    assert len(result.evidence) == 2
    assert set(result.response.citations) == {
        *(chunk.id for chunk in result.evidence),
        "tool:calculator",
    }
    lookup, calculation = result.tool_results
    assert lookup.tool_id == "csv_lookup" and lookup.data["match_count"] == 1
    assert lookup.data["column"] in {"item", "sku"}
    assert calculation.data["results"][0]["expression"] == "450 * 3 * 2"


def test_quote_supports_formula_variants_and_currency_labels(tmp_path):
    result = try_catalogue_quote(
        "Quote three calendar days for 2 Model 500 units in USD.",
        _registry(
            tmp_path,
            csv="part_number,item,rate_per_day_usd,refundable_deposit_per_unit_usd\n"
            "500,Model 500,$12.50,USD 3.75\n",
            terms=(
                "- Rental charge = daily rate × number of rental days × quantity\n"
                "- Refundable deposit = per-unit deposit times quantity\n"
                "- Pickup total = rental charge + refundable deposit"
            ),
        ),
    )
    assert result is not None and result.response.text.splitlines() == [
        "Rental charge: USD 75",
        "Refundable deposit: USD 7.5",
        "Pickup total: USD 82.5",
    ]


@pytest.mark.parametrize(
    "question",
    [
        "Quote Cedar Stand for 3 days.",
        "Quote Cedar Stand for two units.",
        "Quote Cedar Stand for 0 days with qty=2.",
        "Quote Cedar Stand for 3 days and 1.5 units.",
        "Quote Cedar Stand for 2-3 days and two units.",
        "Quote Cedar Stand for 3 days and two units including taxes.",
        "Quote Cedar Stand for 3 days with quantity=2 and charge me.",
        "Quote Cedar Stand for 3 days with quantity=2 and refund the deposit.",
        "Quote Cedar Stand for 3 days and see if it is available.",
        "Quote Cedar Stand and Clamp for 3 days, two units.",
        "Quote MISSING-P-08 for 3 days, two units.",
        "What is the daily rate for Cedar Stand, two units for 3 days?",
        "Quote Cedar Stand in GBP for 3 days, two units.",
    ],
)
def test_quote_abstains_on_unsupported_requests(tmp_path, question):
    assert try_catalogue_quote(question, _registry(tmp_path)) is None


@pytest.mark.parametrize(
    ("changes", "query"),
    [
        ({"allowed": ["csv_lookup"]}, "Quote two Cedar Stand for 3 days."),
        ({"terms": "A refundable deposit is always 150."}, "Quote two Cedar Stand for 3 days."),
        (
            {"terms": TERMS.replace("and quantity", "")},
            "Quote two Cedar Stand for 3 days.",
        ),
        (
            {"csv": ROWS.replace("refundable_deposit_inr", "refundable_deposit_aud")},
            "Quote two Cedar Stand for 3 days.",
        ),
        (
            {"csv": ROWS + "S-11,Cedar Stand,25,80\n"},
            "Quote two Cedar Stand for 3 days.",
        ),
    ],
)
def test_quote_requires_both_tools_complete_policy_and_unique_compatible_row(
    tmp_path, changes, query
):
    assert try_catalogue_quote(query, _registry(tmp_path, **changes)) is None


@pytest.mark.parametrize(
    "window",
    ["if I pick them up on Friday and return them Sunday", "from 2026-11-27 to 2026-11-29"],
)
def test_quote_counts_documented_inclusive_pickup_and_return_dates(window):
    docs = Path(__file__).resolve().parents[1] / "examples/rental/docs"
    registry = ToolRegistry(load_corpus(docs), ("csv_lookup", "calculator"))
    quote = try_catalogue_quote(
        f"What is the pickup quote for 2 units of TL-04 {window}?", registry
    )
    assert quote is not None and quote.response.text.endswith("Pickup total: INR 4,700")
    assert quote.tool_results[1].data["results"][0]["expression"] == "450 * 3 * 2"


def test_quote_prices_distinct_lines_and_calculates_a_grand_total():
    docs = Path(__file__).resolve().parents[1] / "examples/rental/docs"
    registry = ToolRegistry(load_corpus(docs), ("csv_lookup", "calculator"))
    quote = try_catalogue_quote(
        "Quote 2 units of TL-04 and 1 unit of TL-09 for 3 rental days. Give each line and the grand total.",
        registry,
    )
    assert quote is not None and quote.response.text.endswith("Grand total at pickup: INR 8,750")
    assert "TL-04 (2 units): INR 4,700" in quote.response.text
    assert "TL-09 (1 unit): INR 4,050" in quote.response.text
    assert quote.tool_results[-1].data["expression"] == "4700 + 4050"
    assert (
        try_catalogue_quote(
            "Quote 2 units of TL-04 and 1 unit of missing TL-99 for 3 rental days.", registry
        )
        is None
    )
