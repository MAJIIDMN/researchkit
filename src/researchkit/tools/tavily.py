"""Tavily web search. Terms allow internal use only: cached results stay in git-ignored `.cache/`."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from researchkit.config import Settings, secret
from researchkit.core.registry import SEARCH
from researchkit.core.schemas import SearchHit
from researchkit.tools.cache import JsonCache


class TavilyParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    search_depth: Literal["basic", "advanced", "fast", "ultra-fast"] = Field(
        "basic", description="basic costs 1 credit per search, advanced 2."
    )
    topic: Literal["general", "news", "finance"] = "general"
    include_domains: list[str] = Field(default_factory=list)
    exclude_domains: list[str] = Field(default_factory=list)
    cache_dir: str | None = ".cache/tavily"
    timeout_s: float = 30


class TavilySearch:
    def __init__(
        self, params: TavilyParams, client: Any = None, api_key: str | None = None
    ) -> None:
        self.params = params
        if client is None:
            if not api_key:
                raise ValueError("Tavily search needs TAVILY_API_KEY (see .env.example)")
            from tavily import AsyncTavilyClient

            client = AsyncTavilyClient(api_key=api_key)
        self._client = client
        self._cache = JsonCache(params.cache_dir)

    async def search(self, query: str, k: int) -> list[SearchHit]:
        p = self.params
        key = f"{p.search_depth}|{p.topic}|{sorted(p.include_domains)}|{sorted(p.exclude_domains)}|{k}|{query}"
        cached = self._cache.get(key)
        if cached is None:
            response = await self._client.search(
                query,
                search_depth=p.search_depth,
                topic=p.topic,
                max_results=k,
                include_domains=p.include_domains or None,
                exclude_domains=p.exclude_domains or None,
                timeout=p.timeout_s,
            )
            cached = [
                {
                    "url": r["url"],
                    "title": r.get("title", ""),
                    "snippet": r.get("content", ""),
                    "score": r.get("score", 0.0),
                }
                for r in response.get("results", [])
                if r.get("url", "").startswith(("http://", "https://"))
            ]
            self._cache.set(key, cached)
        return [SearchHit.model_validate(h) for h in cached[:k]]


@SEARCH.register("tavily", params=TavilyParams)
def _tavily(params: TavilyParams, settings: Settings | None = None, **_: Any) -> TavilySearch:
    return TavilySearch(params, api_key=secret(settings.tavily_api_key) if settings else None)
