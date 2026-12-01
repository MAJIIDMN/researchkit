"""Offline baselines that use no LLM: a clause-splitting planner and an extractive researcher.

They make the pipeline runnable and testable without keys; their scores are a floor, not a target.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from researchkit.core.context import RunContext
from researchkit.core.registry import PLANNERS, RESEARCHERS, NoParams
from researchkit.core.schemas import Finding, Findings, SubQuestion
from researchkit.core.text import content_tokens, sentences
from researchkit.tools.toolbox import ToolCallLimit

_SPLIT = re.compile(r"\s*(?:;|\?|,\s*and\s+|\s+and\s+|,)\s*", re.IGNORECASE)


class HeuristicPlannerParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min_clause_tokens: int = Field(
        2, description="Clauses with fewer content words are merged away."
    )


class HeuristicPlanner:
    """One sub-question per clause of the question; each also searches the full question."""

    def __init__(self, params: HeuristicPlannerParams, ctx: RunContext) -> None:
        self.params = params
        self.ctx = ctx

    async def plan(self, question: str) -> list[SubQuestion]:
        clauses = [
            c
            for c in _SPLIT.split(question)
            if len(content_tokens(c)) >= self.params.min_clause_tokens
        ]
        clauses = clauses or [question]
        clauses = clauses[: self.ctx.config.budget.max_researchers]
        plan = []
        for i, clause in enumerate(clauses, start=1):
            others = [c for c in clauses if c != clause]
            plan.append(
                SubQuestion(
                    id=f"s{i}",
                    question=clause,
                    objective=f"Find sourced facts for: {clause}",
                    boundaries=[f"Covered by another researcher: {o}" for o in others],
                    queries=[clause, question] if clause != question else [question],
                )
            )
        self.ctx.tracer.emit("planner", "plan", sub_questions=[s.question for s in plan])
        return plan


class PassthroughPlanner:
    """No decomposition: the whole question goes to one researcher. Used by the single-agent baseline."""

    def __init__(self, ctx: RunContext) -> None:
        self.ctx = ctx

    async def plan(self, question: str) -> list[SubQuestion]:
        self.ctx.tracer.emit("planner", "plan", sub_questions=[question])
        return [SubQuestion(id="s1", question=question, objective=question, queries=[question])]


class ExtractiveResearcherParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hits_per_query: int = 3
    max_findings: int = 4
    min_overlap: int = Field(
        2, description="Shared content words a sentence needs to count as relevant."
    )


class ExtractiveResearcher:
    """Searches, fetches the top hits, and keeps the sentences that share the most words with the
    task. Each finding quotes its sentence verbatim, so citations are checkable."""

    def __init__(self, params: ExtractiveResearcherParams, ctx: RunContext) -> None:
        self.params = params
        self.ctx = ctx

    async def research(self, task: SubQuestion) -> Findings:
        agent = f"researcher[{task.id}]"
        session = self.ctx.tools.session(
            agent, self.ctx.config.budget.max_tool_calls_per_researcher
        )
        # The question alone: planner objectives often add boilerplate words that would match anything.
        target = set(content_tokens(task.question))
        # Short questions would otherwise need every word in one sentence.
        threshold = min(self.params.min_overlap, max(1, len(target) // 2))
        scored: list[tuple[int, str, str]] = []
        sources: list[str] = []
        error = None
        try:
            for query in task.queries or [task.question]:
                for hit in await session.search(query, self.params.hits_per_query):
                    page = await session.fetch(hit.url)
                    if page.error:
                        continue
                    sources.append(page.url)
                    for sentence in sentences(page.text):
                        score = len(target & set(content_tokens(sentence)))
                        if score >= threshold:
                            scored.append((score, page.url, sentence))
        except ToolCallLimit:
            self.ctx.tracer.emit(agent, "tool.limit")
        except Exception as e:
            error = f"{type(e).__name__}: {e}"

        scored.sort(key=lambda s: (-s[0], s[1], s[2]))
        seen: set[str] = set()
        findings = []
        for _, url, sentence in scored:
            if sentence in seen:
                continue
            seen.add(sentence)
            findings.append(
                Finding(claim=sentence, url=url, quote=sentence, sub_question_id=task.id)
            )
            if len(findings) == self.params.max_findings:
                break
        return Findings(
            sub_question_id=task.id, findings=findings, sources=sorted(set(sources)), error=error
        )


@PLANNERS.register("heuristic", params=HeuristicPlannerParams)
def _planner(params: HeuristicPlannerParams, ctx: RunContext, **_: Any) -> HeuristicPlanner:
    return HeuristicPlanner(params, ctx)


@PLANNERS.register("passthrough")
def _passthrough(params: NoParams, ctx: RunContext, **_: Any) -> PassthroughPlanner:
    return PassthroughPlanner(ctx)


@RESEARCHERS.register("extractive", params=ExtractiveResearcherParams)
def _researcher(
    params: ExtractiveResearcherParams, ctx: RunContext, **_: Any
) -> ExtractiveResearcher:
    return ExtractiveResearcher(params, ctx)
