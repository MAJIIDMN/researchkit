"""Adapter for any OpenAI-compatible chat completions endpoint (OpenAI, OpenRouter, vLLM, Ollama)."""

from __future__ import annotations

import json
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from researchkit.config import Settings, secret
from researchkit.core.registry import LLM_CLIENTS
from researchkit.core.schemas import Usage
from researchkit.llm.schema import parse_json, strict_schema

T = TypeVar("T", bound=BaseModel)


class OpenAICompatParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str
    base_url: str | None = Field(None, description="Falls back to OPENAI_BASE_URL.")
    response_format: Literal["json_schema", "json_object"] = Field(
        "json_schema", description="json_object for servers without schema-constrained decoding."
    )
    max_tokens: int = 16000
    timeout_s: float = 300


class OpenAICompatLLM:
    def __init__(
        self,
        params: OpenAICompatParams,
        client: Any = None,
        api_key: str | None = None,
        base_url: str | None = None,
    ) -> None:
        self.params = params
        self.model = params.model
        if client is None:
            import openai

            # Local servers (Ollama, vLLM) accept any key; the SDK refuses an empty one.
            client = openai.AsyncOpenAI(
                api_key=api_key or "not-needed",
                base_url=params.base_url or base_url,
                timeout=params.timeout_s,
            )
        self._client = client

    async def generate_structured(self, system: str, user: str, schema: type[T]) -> tuple[T, Usage]:
        p = self.params
        json_schema = strict_schema(schema)
        if p.response_format == "json_schema":
            response_format: dict[str, Any] = {
                "type": "json_schema",
                "json_schema": {"name": schema.__name__, "schema": json_schema, "strict": True},
            }
        else:
            response_format = {"type": "json_object"}
            system = f"{system}\n\nReply with one JSON object matching this schema:\n{json.dumps(json_schema)}"
        response = await self._client.chat.completions.create(
            model=p.model,
            max_completion_tokens=p.max_tokens,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format=response_format,
        )
        choice = response.choices[0]
        if choice.finish_reason == "length":
            raise RuntimeError(
                f"{p.model} hit max_tokens={p.max_tokens} before finishing {schema.__name__}"
            )
        refusal = getattr(choice.message, "refusal", None)
        if refusal:
            raise RuntimeError(f"{p.model} refused: {refusal}")
        u = response.usage
        usage = Usage(
            calls=1,
            input_tokens=getattr(u, "prompt_tokens", 0) or 0,
            output_tokens=getattr(u, "completion_tokens", 0) or 0,
        )
        return parse_json(choice.message.content or "", schema), usage


@LLM_CLIENTS.register("openai_compat", params=OpenAICompatParams)
def _openai(
    params: OpenAICompatParams, settings: Settings | None = None, **_: Any
) -> OpenAICompatLLM:
    return OpenAICompatLLM(
        params,
        api_key=secret(settings.openai_api_key) if settings else None,
        base_url=settings.openai_base_url if settings else None,
    )
