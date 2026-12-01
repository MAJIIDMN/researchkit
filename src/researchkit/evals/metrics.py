"""Deterministic report metrics computed from the run's own notes, with no judge involved."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from pydantic import BaseModel

from researchkit.core.citations import cited_indices
from researchkit.core.notes import NotesStore
from researchkit.core.schemas import Report
from researchkit.core.text import overlap, sentences

_MARKERS = re.compile(r"\s*\[\d+\]")


class ReportMetrics(BaseModel):
    cited_statements: int
    citation_coverage: float | None
    citation_validity: float | None
    citation_support: float | None
    key_fact_recall: float | None
    unique_sources: int
    unique_domains: int


def _statements(markdown: str) -> list[str]:
    out = []
    for line in markdown.splitlines():
        line = line.strip().lstrip("-*").strip()
        if line and not line.startswith("#") and not re.match(r"^\d+\.\s*<", line):
            out.extend(sentences(line))
    return out


def citation_support(
    report: Report, notes: NotesStore, threshold: float = 0.6
) -> tuple[int, float | None]:
    """Share of cited statements whose cited page contains most of the statement's content words.

    A lexical proxy for FACT-style citation accuracy; the llm judge's citation_quality score is the
    semantic check.
    """
    cited = supported = 0
    for statement in _statements(report.markdown):
        indices = [i for i in cited_indices(statement) if 1 <= i <= len(report.citations)]
        if not indices:
            continue
        cited += 1
        claim = _MARKERS.sub("", statement)
        pages = [notes.page(report.citations[i - 1]) for i in indices]
        if any(p is not None and overlap(claim, p.text) >= threshold for p in pages):
            supported += 1
    return cited, (supported / cited if cited else None)


def key_fact_recall(markdown: str, key_facts: list[str]) -> float | None:
    if not key_facts:
        return None
    text = " ".join(markdown.lower().split())
    return sum(" ".join(f.lower().split()) in text for f in key_facts) / len(key_facts)


def compute(report: Report, notes: NotesStore, key_facts: list[str]) -> ReportMetrics:
    cited, support = citation_support(report, notes)
    statements = len(_statements(report.markdown))
    n = len(report.citations)
    # validate_report lists bad URLs as is and dangling markers as "[n] (no such citation)".
    dangling = sum(u.startswith("[") for u in report.invalid_citations)
    bad_urls = len(report.invalid_citations) - dangling
    return ReportMetrics(
        cited_statements=cited,
        citation_coverage=cited / statements if statements else None,
        citation_validity=(n - bad_urls) / (n + dangling) if n + dangling else None,
        citation_support=support,
        key_fact_recall=key_fact_recall(report.markdown, key_facts),
        unique_sources=len(set(report.citations)),
        unique_domains=len({urlparse(u).netloc for u in report.citations}),
    )
