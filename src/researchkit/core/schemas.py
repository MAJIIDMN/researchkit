"""Typed messages passed between stages. Stages share these types, never each other's code."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SubQuestion(_Model):
    """One researcher's task. Boundaries tell it what other researchers cover, to avoid overlap."""

    id: str
    question: str
    objective: str = ""
    boundaries: list[str] = Field(default_factory=list)
    queries: list[str] = Field(default_factory=list, description="Suggested search queries.")
    round: int = Field(0, description="0 = planner, 1+ = critic follow-up round.")


class SearchHit(_Model):
    url: str
    title: str = ""
    snippet: str = ""
    score: float = 0.0


class Page(_Model):
    url: str
    title: str = ""
    text: str = ""
    error: str | None = None


class Finding(_Model):
    """A claim with the URL and verbatim quote that support it."""

    claim: str
    url: str
    quote: str
    sub_question_id: str


class Findings(_Model):
    """A researcher's result. Failures are returned in `error`, not raised, so one bad worker
    cannot stop the run."""

    sub_question_id: str
    findings: list[Finding] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list, description="URLs fetched, cited or not.")
    error: str | None = None


class Critique(_Model):
    approved: bool
    issues: list[str] = Field(default_factory=list)
    follow_ups: list[SubQuestion] = Field(default_factory=list)


class Report(_Model):
    question: str
    markdown: str
    citations: list[str] = Field(default_factory=list, description="Cited URLs, numbered from 1.")
    invalid_citations: list[str] = Field(
        default_factory=list, description="Cited URLs that no researcher fetched."
    )


class Usage(_Model):
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            calls=self.calls + other.calls,
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cost_usd=self.cost_usd + other.cost_usd,
        )


class TraceEvent(_Model):
    """One step of a run. Attribute keys follow OTel GenAI names where one exists
    (`gen_ai.request.model`, `gen_ai.usage.input_tokens`)."""

    ts: float
    run_id: str
    agent: str
    event: str
    attrs: dict[str, Any] = Field(default_factory=dict)


class Judgement(_Model):
    scores: dict[str, float] = Field(description="Rubric criterion -> score in [0, 1].")
    overall: float
    rationale: str = ""


class RunResult(_Model):
    run_id: str
    system: str
    question: str
    report: Report
    plan: list[SubQuestion] = Field(default_factory=list)
    notes: list[Finding] = Field(default_factory=list)
    critiques: list[Critique] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    data_cost_usd: float = 0.0
    data_purchases: int = 0
    duration_s: float = 0.0
