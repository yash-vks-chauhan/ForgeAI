"""Structured model calls with the same validation for local and hosted inference."""

import hashlib
import json
import os
from copy import copy
from dataclasses import dataclass
from importlib.resources import files
from typing import Protocol, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from forgeai.budget import BudgetExceeded, RunBudget

DEFAULT_MODEL = "qwen3:4b-instruct-2507-q4_K_M"
HOSTED_MODEL = "@cf/ibm-granite/granite-4.0-h-micro"
Schema = TypeVar("Schema", bound=BaseModel)
_PROMPTS = {
    prompt.name: prompt.read_bytes()
    for prompt in sorted(files("forgeai").joinpath("prompts").iterdir(), key=lambda item: item.name)
    if prompt.name.endswith(".md")
}


class ModelError(RuntimeError):
    """A provider call or its response could not be used."""


class ModelClient(Protocol):
    def generate(self, schema_type: type[Schema], *, system: str, user: str) -> Schema: ...


def read_prompt(name: str) -> str:
    return _PROMPTS[f"{name}.md"].decode("utf-8")


def prompt_hashes() -> dict[str, str]:
    return {name: hashlib.sha256(content).hexdigest() for name, content in _PROMPTS.items()}


@dataclass(frozen=True)
class ModelOutput:
    content: object
    usage: tuple[int, int] | None


def _usage(payload: dict, prompt: str, completion: str) -> tuple[int, int] | None:
    first, second = payload.get(prompt), payload.get(completion)
    if isinstance(first, int) and isinstance(second, int):
        return (first, second)
    return None


class JsonModel:
    budget: RunBudget | None = None
    provider: str
    model_id: str
    request_timeout: float = 120
    context_tokens: int | None = None

    def with_budget(self, budget: RunBudget) -> "JsonModel":
        scoped = copy(self)
        scoped.budget = budget
        return scoped

    def _request(self, messages: list[dict[str, str]], schema: dict, output: int) -> ModelOutput:
        if self.budget is None:
            return self._complete(messages, schema, timeout=self.request_timeout, output=output)
        timeout = min(self.request_timeout, self.budget.check())
        # UTF-8 bytes bound the number of byte-pair input tokens. Reserve overhead for role markers.
        input_max = sum(len(message["content"].encode()) for message in messages) + 256
        if self.context_tokens is not None:
            input_max = min(input_max, self.context_tokens)
        reserved = self.budget.reserve(input_max, output)
        try:
            response = self._complete(messages, schema, timeout=timeout, output=output)
        except ModelError:
            if self.budget.elapsed >= self.budget.seconds:
                raise BudgetExceeded("latency") from None
            raise
        self.budget.reconcile(reserved, response.usage)
        if self.budget.elapsed > self.budget.seconds:
            raise BudgetExceeded("latency")
        return response

    def generate(self, schema_type: type[Schema], *, system: str, user: str) -> Schema:
        schema = schema_type.model_json_schema()
        output = schema.pop("x-max-output-tokens", None)
        if output is None:
            output = {
                "ChatResponse": 280,
                "AvailableToolPlan": 192,
                "_CsvLookupArgs": 128,
                "_CalculatorArgs": 128,
                "_DateArgs": 96,
                "_WeatherArgs": 96,
                "AgentDraft": 640,
                "ToolSelection": 320,
                "CoverageReview": 640,
            }.get(schema_type.__name__, 1100)
        system = f"{system}\nReturn exactly one JSON object matching this schema:\n"
        system += json.dumps(schema, separators=(",", ":"))
        for attempt in range(2):
            instructions = system
            if attempt:
                instructions += (
                    "\nThe previous response failed validation. Check all field types and bounds."
                )
            messages = [
                {"role": "system", "content": instructions},
                {"role": "user", "content": user},
            ]
            raw = self._request(messages, schema, output).content
            try:
                if isinstance(raw, dict):
                    return schema_type.model_validate(raw)
                if isinstance(raw, str):
                    response = raw.strip()
                    if response.startswith("```") and response.endswith("```"):
                        response = response.partition("\n")[2].removesuffix("```").strip()
                    return schema_type.model_validate_json(response)
            except ValidationError:
                continue
        raise ModelError(f"Model returned invalid {schema_type.__name__} after two attempts.")

    def _complete(
        self,
        messages: list[dict[str, str]],
        schema: dict,
        *,
        timeout: float,
        output: int,
    ) -> ModelOutput:
        raise NotImplementedError


class OllamaModel(JsonModel):
    provider = "ollama"
    context_tokens = 8192

    def __init__(self, model_id: str = DEFAULT_MODEL, base_url: str = "http://127.0.0.1:11434"):
        self.model_id = model_id
        self.base_url = base_url.rstrip("/")

    def _complete(
        self,
        messages: list[dict[str, str]],
        schema: dict,
        *,
        timeout: float,
        output: int,
    ) -> ModelOutput:
        payload = {
            "model": self.model_id,
            "messages": messages,
            "format": schema,
            "stream": False,
            "keep_alive": "5m",
            "options": {
                "temperature": 0,
                "seed": 42,
                "num_ctx": self.context_tokens,
                "num_predict": output,
            },
        }
        try:
            response = httpx.post(f"{self.base_url}/api/chat", json=payload, timeout=timeout)
            response.raise_for_status()
            result = response.json()
            return ModelOutput(
                result["message"]["content"], _usage(result, "prompt_eval_count", "eval_count")
            )
        except httpx.TimeoutException as error:
            raise ModelError(f"Ollama exceeded its {timeout:.1f}-second request limit.") from error
        except httpx.HTTPStatusError as error:
            raise ModelError(
                f"Ollama returned HTTP {error.response.status_code} for {self.model_id}. "
                "Check that the model is available."
            ) from error
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as error:
            raise ModelError(
                "Could not read an Ollama response. Check that the local server is running."
            ) from error


class CloudflareModel(JsonModel):
    provider = "cloudflare"
    request_timeout = 50

    def __init__(self, account_id: str, token: str):
        if len(account_id) != 32 or any(char not in "0123456789abcdef" for char in account_id):
            raise ModelError("CLOUDFLARE_ACCOUNT_ID must be the account's 32-character ID.")
        self.account_id = account_id
        self.token = token
        self.model_id = HOSTED_MODEL

    @classmethod
    def from_environment(cls) -> "CloudflareModel":
        account_id = os.environ.get("CLOUDFLARE_ACCOUNT_ID")
        token = os.environ.get("CLOUDFLARE_API_TOKEN")
        if not account_id or not token:
            raise ModelError(
                "Set CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN for a Workers AI Free account."
            )
        return cls(account_id.strip().lower(), token.strip())

    def _complete(
        self,
        messages: list[dict[str, str]],
        schema: dict,
        *,
        timeout: float,
        output: int,
    ) -> ModelOutput:
        url = f"https://api.cloudflare.com/client/v4/accounts/{self.account_id}/ai/run/{self.model_id}"
        try:
            response = httpx.post(
                url,
                headers={"Authorization": f"Bearer {self.token}"},
                json={
                    "messages": messages,
                    "temperature": 0,
                    "max_tokens": output,
                    "response_format": {"type": "json_schema", "json_schema": schema},
                },
                timeout=timeout,
            )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or not payload.get("success"):
                raise ModelError("Workers AI did not accept the request.")
            result = payload["result"]
            content = (
                result["response"]
                if "response" in result
                else result["choices"][0]["message"]["content"]
            )
            usage = result.get("usage")
            return ModelOutput(
                content,
                _usage(usage, "prompt_tokens", "completion_tokens")
                if isinstance(usage, dict)
                else None,
            )
        except httpx.HTTPStatusError as error:
            if error.response.status_code == 429:
                raise BudgetExceeded("provider") from error
            raise ModelError(f"Workers AI returned HTTP {error.response.status_code}.") from error
        except (httpx.HTTPError, IndexError, KeyError, ValueError, TypeError) as error:
            raise ModelError("Could not read a Workers AI response.") from error
