from datetime import date

import httpx
import pytest

from forgeai.documents import load_corpus
from forgeai.tools import TOOL_IDS, WEATHER_ENDPOINT, ToolError, ToolRegistry


@pytest.fixture
def tool_registry(tmp_path):
    (tmp_path / "rates.csv").write_text(
        "sku,item,price\nA,Stand,12.75\nB,Light,36\n", encoding="utf-8"
    )
    return ToolRegistry(load_corpus(tmp_path), TOOL_IDS)


def test_lookup_returns_exact_row_and_grounding(tool_registry):
    doc = tool_registry.corpus.documents[0]
    result = tool_registry.run("csv_lookup", {"document_id": doc.id, "column": "SKU", "value": "a"})
    row = tool_registry.corpus.csv_rows[doc.id][0]
    assert result.data["matches"] == [{"sku": "A", "item": "Stand", "price": "12.75"}]
    assert result.citations == (row.chunk_id,)


def test_decimal_calculator(tool_registry):
    result = tool_registry.run("calculator", {"expression": "3 * 0.1 + (12.75 / 3)"})
    assert result.data["value"] == "4.55"
    assert [item["value"] for item in result.data["components"]] == ["0.3", "4.25"]
    assert result.citations == ("tool:calculator",)


@pytest.mark.parametrize("expression", ["abs(13)", "2 ** 8", "a * 8", "2 / 0", "-"])
def test_calculator_rejects_unsupported_expressions(tool_registry, expression):
    with pytest.raises(ToolError):
        tool_registry.run("calculator", {"expression": expression})


def test_disabled_tool_is_rejected(tool_registry):
    registry = ToolRegistry(tool_registry.corpus, ["calculator"])
    with pytest.raises(ToolError, match="not selected"):
        registry.run("current_date", {})


def test_current_date_defaults_to_ist(tool_registry):
    result = tool_registry.run("current_date", {})
    assert date.fromisoformat(result.data["date"])
    assert result.data["timezone"] == "Asia/Kolkata"


def test_weather_uses_only_fixed_endpoint(monkeypatch, tool_registry):
    def lookup(url, **kwargs):
        assert url == WEATHER_ENDPOINT
        assert kwargs["params"]["latitude"] == 13.08
        assert kwargs["timeout"] == 5.0
        assert kwargs["follow_redirects"] is False
        return httpx.Response(
            200,
            request=httpx.Request("GET", url),
            json={
                "daily": {
                    "time": ["2026-11-26", "2026-11-27"],
                    "temperature_2m_max": [31.0, 30.7],
                    "temperature_2m_min": [25.1, 25.4],
                    "precipitation_sum": [0.2, 0.0],
                }
            },
        )

    monkeypatch.setattr(httpx, "get", lookup)
    result = tool_registry.run("weather_forecast", {"latitude": 13.08, "longitude": 80.27})
    assert result.citations == ("tool:weather_forecast",)
    assert result.data["forecast"]["precipitation_sum"] == [0.2, 0.0]
    with pytest.raises(ToolError):
        tool_registry.run("weather_forecast", {"latitude": 91, "longitude": 80.27})
    with pytest.raises(ToolError):
        tool_registry.run(
            "weather_forecast", {"latitude": 13.08, "longitude": 80.27, "url": "elsewhere"}
        )


def test_calculator_bundle_runs_labeled_expressions_in_one_call(tool_registry):
    result = tool_registry.run(
        "calculator",
        {"expression": "charge=2 * 450 * 3\nrefundable_deposit=2 * 1000\npickup_total=2700+2000"},
    )
    assert result.data["results"] == [
        {"label": "charge", "expression": "2 * 450 * 3", "value": "2700"},
        {"label": "refundable_deposit", "expression": "2 * 1000", "value": "2000"},
        {"label": "pickup_total", "expression": "2700+2000", "value": "4700"},
    ]
    assert result.citations == ("tool:calculator",)


@pytest.mark.parametrize(
    "expression",
    [
        "Total charge=3\ntotal_charge=5",
        "one=1\ntwo=2\nthree=3\nfour=4\nfive=5",
        "result=abs(12)",
        "result=3 ** 6",
        "result=1 / 0",
        "result=1\nthird line is missing the separator",
        "result=4=4",
        "result=2 * unit_price",
        "1 + " + (" " * 130) + "2",
    ],
)
def test_calculator_bundle_preserves_bounds_and_arithmetic_restrictions(tool_registry, expression):
    with pytest.raises(ToolError):
        tool_registry.run("calculator", {"expression": expression})
