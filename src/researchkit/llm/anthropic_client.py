"""Claude adapter (Anthropic Messages API) with structured output.

The SDK already retries 408/409/429/5xx twice; no retry loop is added here, or attempts multiply.
"""

from __future__ import annotations

from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from researchkit.config import Settings, secret
from researchkit.core.registry import LLM_CLIENTS
from researchkit.core.schemas import Usage
from researchkit.llm.schema import parse_json, strict_schema

T = TypeVar("T", bound=BaseModel)

# Server-side refusal fallback is available for these models (beta), per the Claude API docs.
_FALLBACK_MODELS = {
    "claude-fable-5-2",
    "claude-fable-5-1",
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-sonnet-5-5",
}
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMRefusal(RuntimeError):
    pass


class AnthropicParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str = "claude-opus-5-5"
    effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    max_tokens: int = Field(
        16000, description="Non-streaming ceiling that stays under SDK timeouts."
    )
    timeout_s: float = 300
    refusal_fallback: bool = Field(True, description="Use server-side fallbacks where supported.")


class AnthropicLLM:
    def __init__(
        self, params: AnthropicParams, client: Any = None, api_key: str | None = None
    ) -> None:
        self.params = params
        self.model = params.model
        if client is None:
            import anthropic

            client = anthropic.AsyncAnthropic(api_key=api_key, timeout=params.timeout_s)
        self._client = client

    async def generate_structured(self, system: str, user: str, schema: type[T]) -> tuple[T, Usage]:
        p = self.params
        request: dict[str, Any] = {
            "model": p.model,
            "max_tokens": p.max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "output_config": {
                "effort": p.effort,
                "format": {"type": "json_schema", "schema": strict_schema(schema)},
            },
        }
        if p.refusal_fallback and p.model in _FALLBACK_MODELS:
            response = await self._client.beta.messages.create(
                **request, betas=[_FALLBACK_BETA], fallbacks="default"
            )
        else:
            response = await self._client.messages.create(**request)

        if response.stop_reason == "refusal":
            details = getattr(response, "stop_details", None)
            raise LLMRefusal(f"{p.model} refused: {getattr(details, 'category', None)}")
        if response.stop_reason == "max_tokens":
            raise RuntimeError(
                f"{p.model} hit max_tokens={p.max_tokens} before finishing {schema.__name__}"
            )
        text = "".join(b.text for b in response.content if b.type == "text")
        usage = Usage(
            calls=1,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )
        return parse_json(text, schema), usage


@LLM_CLIENTS.register("anthropic", params=AnthropicParams)
def _anthropic(params: AnthropicParams, settings: Settings | None = None, **_: Any) -> AnthropicLLM:
    # api_key=None lets the SDK resolve ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN or an `ant` profile.
    return AnthropicLLM(params, api_key=secret(settings.anthropic_api_key) if settings else None)
