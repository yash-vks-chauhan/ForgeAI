import hashlib

import httpx
import pytest

from forgeai import model
from forgeai.budget import BudgetExceeded, RunBudget
from forgeai.contracts import ChatResponse, CoverageReview
from forgeai.model import CloudflareModel


def test_loaded_prompt_and_manifest_use_the_same_snapshot(monkeypatch):
    loaded = model.read_prompt("judge")
    monkeypatch.setattr(model, "files", lambda *args: pytest.fail("Prompt resource reloaded."))
    assert model.read_prompt("judge") == loaded
    assert model.prompt_hashes()["judge.md"] == hashlib.sha256(loaded.encode()).hexdigest()


def test_hosted_model_decodes_chat_completions_wrapper(monkeypatch):
    def fake_post(url, *, headers, json, timeout):
        assert url.endswith("/ai/run/@cf/ibm-granite/granite-4.0-h-micro")
        assert headers["Authorization"] == "Bearer test-token"
        assert json["response_format"] == {
            "type": "json_schema",
            "json_schema": ChatResponse.model_json_schema(),
        }
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "success": True,
                "result": {
                    "choices": [
                        {
                            "message": {
                                "content": '{"status":"answer","text":"Seven days.","citations":["A"]}'
                            }
                        }
                    ]
                },
            },
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    result = CloudflareModel("0" * 32, "test-token").generate(
        ChatResponse, system="Use evidence only.", user="Evidence A: Seven days."
    )
    assert result == ChatResponse(status="answer", text="Seven days.", citations=["A"])


def test_hosted_model_requests_nested_schema_and_decodes_structured_response(monkeypatch):
    coverage = {
        "topics": [
            {
                "topic_number": 1,
                "supported": True,
                "reason": "The policy gives the loan duration.",
                "evidence": [{"chunk_id": "E1", "quote": "Loan duration is seven days."}],
            }
        ]
    }

    def fake_post(url, *, headers, json, timeout):
        assert json["response_format"] == {
            "type": "json_schema",
            "json_schema": CoverageReview.model_json_schema(),
        }
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"success": True, "result": {"response": coverage}},
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    result = CloudflareModel("0" * 32, "test-token").generate(
        CoverageReview,
        system="Assess the numbered topics.",
        user="E1: Loan duration is seven days.",
    )

    assert result.model_dump() == coverage


def test_cloudflare_limit_stops_the_run_without_an_extra_inference(monkeypatch):
    def rate_limited(url, *, headers, json, timeout):
        return httpx.Response(429, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", rate_limited)
    budget = RunBudget()
    model = CloudflareModel("0" * 32, "test-token").with_budget(budget)
    with pytest.raises(BudgetExceeded, match="provider"):
        model.generate(ChatResponse, system="Use evidence.", user="What is the limit?")
    assert budget.calls == 1
