"""Shared state for one run: findings, the pages behind them, and which queries were already run.

Researchers share one store, so a query or URL used by one is skipped by the others.
"""

from __future__ import annotations

from researchkit.core.schemas import Finding, Findings, Page


class NotesStore:
    def __init__(self) -> None:
        self._findings: list[Finding] = []
        self._seen: set[tuple[str, str]] = set()
        self._pages: dict[str, Page] = {}
        self._queries: set[str] = set()

    @staticmethod
    def _query_key(query: str) -> str:
        return " ".join(query.lower().split())

    def query_seen(self, query: str) -> bool:
        return self._query_key(query) in self._queries

    def claim_query(self, query: str) -> bool:
        """True the first time a normalised query is seen; False means another worker ran it."""
        key = self._query_key(query)
        if key in self._queries:
            return False
        self._queries.add(key)
        return True

    def release_query(self, query: str) -> None:
        self._queries.discard(self._query_key(query))

    def add_page(self, page: Page) -> None:
        if page.error is None:
            self._pages[page.url] = page

    def page(self, url: str) -> Page | None:
        return self._pages.get(url)

    def add(self, result: Findings) -> int:
        """Adds findings whose (url, quote) pair is new. Returns how many were added."""
        added = 0
        for finding in result.findings:
            key = (finding.url, " ".join(finding.quote.split()))
            if key not in self._seen:
                self._seen.add(key)
                self._findings.append(finding)
                added += 1
        return added

    @property
    def findings(self) -> list[Finding]:
        return list(self._findings)

    @property
    def sources(self) -> list[str]:
        return sorted(self._pages)

    def knows_url(self, url: str) -> bool:
        return url in self._pages or any(f.url == url for f in self._findings)
