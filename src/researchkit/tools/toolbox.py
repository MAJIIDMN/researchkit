"""Gives each researcher metered access to search and fetch.

Concurrency is capped per provider, every call is traced, pages are cached in the shared notes,
and each task gets its own tool-call allowance.
"""

from __future__ import annotations

import asyncio

from researchkit.core.notes import NotesStore
from researchkit.core.schemas import Page, SearchHit
from researchkit.core.stages import Fetcher, SearchProvider
from researchkit.core.trace import Tracer


class ToolCallLimit(RuntimeError):
    pass


class Toolbox:
    def __init__(
        self,
        search: SearchProvider,
        fetcher: Fetcher,
        notes: NotesStore,
        tracer: Tracer,
        search_concurrency: int = 4,
        fetch_concurrency: int = 8,
    ) -> None:
        self._search = search
        self._fetcher = fetcher
        self.notes = notes
        self.tracer = tracer
        self._search_sem = asyncio.Semaphore(search_concurrency)
        self._fetch_sem = asyncio.Semaphore(fetch_concurrency)

    def session(self, agent: str, max_calls: int) -> ToolSession:
        return ToolSession(self, agent, max_calls)


class ToolSession:
    def __init__(self, box: Toolbox, agent: str, max_calls: int) -> None:
        self.box = box
        self.agent = agent
        self.calls_left = max_calls

    def _spend(self) -> None:
        if self.calls_left <= 0:
            raise ToolCallLimit(f"{self.agent} used all its tool calls")
        self.calls_left -= 1

    async def search(self, query: str, k: int = 5) -> list[SearchHit]:
        """Returns [] without spending a call when another researcher already ran the query."""
        notes = self.box.notes
        if notes.query_seen(query):
            self.box.tracer.emit(self.agent, "tool.skip", tool="search", query=query)
            return []
        # Claim only once the call is paid for, and give it back if the search fails, so a query
        # that never ran is not skipped by every other researcher.
        self._spend()
        notes.claim_query(query)
        try:
            async with self.box._search_sem:
                hits = await self.box._search.search(query, k)
        except BaseException:
            notes.release_query(query)
            raise
        self.box.tracer.emit(self.agent, "tool.search", query=query, hits=[h.url for h in hits])
        return hits

    async def fetch(self, url: str) -> Page:
        cached = self.box.notes.page(url)
        if cached is not None:
            return cached
        self._spend()
        async with self.box._fetch_sem:
            page = await self.box._fetcher.fetch(url)
        self.box.notes.add_page(page)
        self.box.tracer.emit(
            self.agent, "tool.fetch", url=url, chars=len(page.text), error=page.error
        )
        return page
