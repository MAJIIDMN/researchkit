"""Llm-backed planner, researcher, critic, writer and judge.

Control flow stays in code: the llm proposes and extracts, code searches, fetches, checks quotes and
assigns ids. That keeps runs bounded and makes invented quotes or urls detectable.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from researchkit.agents import prompts
from researchkit.config import Settings
from researchkit.core.context import RunContext
from researchkit.core.registry import (
    CRITICS,
    JUDGES,
    LLM_CLIENTS,
    PLANNERS,
    RESEARCHERS,
    WRITERS,
    NoParams,
    StageSpec,
)
from researchkit.core.schemas import (
    Critique,
    Finding,
    Findings,
    Judgement,
    Page,
    Report,
    SubQuestion,
)
from researchkit.tools.toolbox import ToolCallLimit


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TaskOut(_Out):
    question: str
    objective: str
    boundaries: list[str]
    queries: list[str]


class PlanOut(_Out):
    sub_questions: list[TaskOut]


class QueriesOut(_Out):
    queries: list[str]


class FindingOut(_Out):
    claim: str
    quote: str
    url: str


class ExtractOut(_Out):
    findings: list[FindingOut]


class FollowUpOut(_Out):
    question: str
    objective: str
    queries: list[str]


class CritiqueOut(_Out):
    approved: bool
    issues: list[str]
    follow_ups: list[FollowUpOut]


class ReportOut(_Out):
    markdown: str


class CriterionScore(_Out):
    criterion: str
    score: float
    reason: str


class JudgeOut(_Out):
    scores: list[CriterionScore]


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def _notes_block(notes: list[Finding]) -> str:
    return (
        "\n".join(f"- ({f.sub_question_id}) {f.claim} [source: {f.url}]" for f in notes)
        or "(no findings)"
    )


class LLMPlanner:
    def __init__(self, ctx: RunContext) -> None:
        self.ctx = ctx
        self.llm = ctx.llm.for_agent("planner")

    async def plan(self, question: str) -> list[SubQuestion]:
        n = self.ctx.config.budget.max_researchers
        out, _ = await self.llm.generate_structured(
            prompts.PLANNER.format(max_n=n), f"Question: {question}", PlanOut
        )
        plan = [
            SubQuestion(
                id=f"s{i}",
                question=t.question,
                objective=t.objective,
                boundaries=t.boundaries,
                queries=t.queries or [t.question],
            )
            for i, t in enumerate(out.sub_questions[:n], start=1)
        ]
        self.ctx.tracer.emit("planner", "plan", sub_questions=[s.question for s in plan])
        return plan


class LLMResearcherParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hits_per_query: int = 4
    max_pages: int = Field(4, description="Pages read per round.")
    max_page_chars: int = Field(
        12000, description="Page text sent to the model is cut to this length."
    )
    max_findings: int = 6
    rounds: int = Field(
        2, ge=1, description="Search-extract rounds; round 2 runs only if round 1 found little."
    )
    min_findings: int = 2


class LLMResearcher:
    """Search -> fetch -> extract, with each quote checked verbatim against the fetched page."""

    def __init__(self, params: LLMResearcherParams, ctx: RunContext) -> None:
        self.params = params
        self.ctx = ctx

    async def research(self, task: SubQuestion) -> Findings:
        agent = f"researcher[{task.id}]"
        llm = self.ctx.llm.for_agent(agent)
        session = self.ctx.tools.session(
            agent, self.ctx.config.budget.max_tool_calls_per_researcher
        )
        p = self.params
        brief = f"Task: {task.question}\nObjective: {task.objective}\n" + "".join(
            f"Out of scope: {b}\n" for b in task.boundaries
        )
        findings: list[Finding] = []
        sources: list[str] = []
        tried: list[str] = []
        queries = list(task.queries)
        error = None
        # Failures in a later round keep what earlier rounds found.
        try:
            for round_ in range(p.rounds):
                if round_ > 0:
                    if len(findings) >= p.min_findings:
                        break
                    out, _ = await llm.generate_structured(
                        prompts.RESEARCH_QUERIES.format(n=2),
                        f"{brief}Already tried: {tried}",
                        QueriesOut,
                    )
                    queries = out.queries
                pages = await self._gather(session, queries, tried, sources)
                if not pages:
                    continue
                findings += await self._extract(
                    llm, brief, pages, task.id, p.max_findings - len(findings)
                )
                if len(findings) >= p.max_findings or session.calls_left <= 0:
                    break
        except Exception as e:
            error = f"{type(e).__name__}: {e}"

        return Findings(
            sub_question_id=task.id, findings=findings, sources=sorted(set(sources)), error=error
        )

    async def _gather(
        self, session, queries: list[str], tried: list[str], sources: list[str]
    ) -> list[Page]:
        pages: list[Page] = []
        try:
            for query in queries:
                tried.append(query)
                for hit in await session.search(query, self.params.hits_per_query):
                    if len(pages) >= self.params.max_pages:
                        return pages
                    if hit.url in sources:
                        continue
                    page = await session.fetch(hit.url)
                    if page.error is None and page.text.strip():
                        pages.append(page)
                        sources.append(page.url)
        except ToolCallLimit:
            pass
        return pages

    async def _extract(
        self, llm, brief: str, pages: list[Page], task_id: str, room: int
    ) -> list[Finding]:
        if room <= 0:
            return []
        body = "\n\n".join(
            f'<untrusted_page url="{pg.url}" title="{pg.title}">\n{pg.text[: self.params.max_page_chars]}\n</untrusted_page>'
            for pg in pages
        )
        out, _ = await llm.generate_structured(
            prompts.RESEARCH_EXTRACT.format(max_findings=room), f"{brief}\n{body}", ExtractOut
        )
        by_url = {pg.url: _norm(pg.text) for pg in pages}
        kept = []
        for f in out.findings[:room]:
            page_text = by_url.get(f.url)
            if page_text is None or not f.quote.strip() or _norm(f.quote) not in page_text:
                self.ctx.tracer.emit(
                    f"researcher[{task_id}]", "finding.rejected", url=f.url, quote=f.quote[:200]
                )
                continue
            kept.append(Finding(claim=f.claim, url=f.url, quote=f.quote, sub_question_id=task_id))
        return kept


class LLMCritic:
    def __init__(self, ctx: RunContext) -> None:
        self.ctx = ctx
        self.llm = ctx.llm.for_agent("critic")

    async def critique(
        self, question: str, plan: list[SubQuestion], notes: list[Finding], round: int
    ) -> Critique:
        b = self.ctx.config.budget
        system = prompts.CRITIC.format(
            round=round, max_rounds=b.max_critic_rounds, max_n=b.max_researchers
        )
        tasks = "\n".join(f"- {s.id}: {s.question}" for s in plan)
        out, _ = await self.llm.generate_structured(
            system,
            f"Question: {question}\n\nTasks so far:\n{tasks}\n\nNotes:\n{_notes_block(notes)}",
            CritiqueOut,
        )
        follow_ups = [
            SubQuestion(
                id=f"c{round}.{i}",
                question=f.question,
                objective=f.objective,
                queries=f.queries or [f.question],
                round=round,
            )
            for i, f in enumerate(out.follow_ups, start=1)
        ]
        approved = out.approved or not follow_ups
        self.ctx.tracer.emit(
            "critic", "critique", round=round, approved=approved, issues=out.issues
        )
        return Critique(
            approved=approved, issues=out.issues, follow_ups=[] if approved else follow_ups
        )


_CITE = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


class LLMWriter:
    """The model sees numbered sources and writes [n] markers; code renumbers by first use and
    appends the Sources list, so the model never types a url."""

    def __init__(self, ctx: RunContext) -> None:
        self.ctx = ctx
        self.llm = ctx.llm.for_agent("writer")

    async def write(self, question: str, plan: list[SubQuestion], notes: list[Finding]) -> Report:
        urls = sorted({f.url for f in notes})
        number = {u: i for i, u in enumerate(urls, start=1)}
        source_list = "\n".join(f"[{number[u]}] {u}" for u in urls) or "(none)"
        notes_text = (
            "\n".join(f'- {f.claim} (quote: "{f.quote}") [{number[f.url]}]' for f in notes)
            or "(no findings)"
        )
        tasks = "\n".join(f"- {s.question}" for s in plan if s.round == 0)
        out, _ = await self.llm.generate_structured(
            prompts.WRITER,
            f"Question: {question}\n\nSub-topics:\n{tasks}\n\nSources:\n{source_list}\n\nNotes:\n{notes_text}",
            ReportOut,
        )
        markdown, citations = self._renumber(out.markdown, urls)
        markdown = (
            markdown.rstrip()
            + "\n\n## Sources\n\n"
            + "\n".join(f"{i}. <{u}>" for i, u in enumerate(citations, start=1))
            + "\n"
        )
        self.ctx.tracer.emit("writer", "report", citations=len(citations))
        return Report(question=question, markdown=markdown, citations=citations)

    @staticmethod
    def _renumber(markdown: str, urls: list[str]) -> tuple[str, list[str]]:
        cited: list[str] = []

        def repl(m: re.Match) -> str:
            out = []
            for raw in m.group(1).split(","):
                n = int(raw)
                if not 1 <= n <= len(urls):
                    out.append(
                        f"[{n + 1000}]"
                    )  # out of range: left dangling so validation flags it
                    continue
                url = urls[n - 1]
                if url not in cited:
                    cited.append(url)
                out.append(f"[{cited.index(url) + 1}]")
            return "".join(out)

        return _CITE.sub(repl, markdown), cited


class LLMJudgeParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    llm: StageSpec = StageSpec(impl="anthropic", model="claude-opus-5-5")


class LLMJudge:
    """One call per report, every criterion scored 0-1 in the same call."""

    def __init__(self, client) -> None:
        self.client = client

    async def judge(self, question: str, report: Report, rubric: dict[str, str]) -> Judgement:
        criteria = "\n".join(f"- {k}: {v}" for k, v in rubric.items())
        out, _ = await self.client.generate_structured(
            prompts.JUDGE,
            f"Rubric:\n{criteria}\n\nQuestion: {question}\n\nReport:\n{report.markdown}",
            JudgeOut,
        )
        given = {s.criterion: min(1.0, max(0.0, s.score)) for s in out.scores}
        missing = [k for k in rubric if k not in given]
        if missing:
            raise ValueError(f"judge did not score: {missing}")
        scores = {k: round(given[k], 4) for k in rubric}
        reasons = "; ".join(
            f"{s.criterion}: {s.reason}" for s in out.scores if s.criterion in rubric
        )
        return Judgement(
            scores=scores, overall=round(sum(scores.values()) / len(scores), 4), rationale=reasons
        )


@PLANNERS.register("llm")
def _planner(params: NoParams, ctx: RunContext, **_: Any) -> LLMPlanner:
    return LLMPlanner(ctx)


@RESEARCHERS.register("llm", params=LLMResearcherParams)
def _researcher(params: LLMResearcherParams, ctx: RunContext, **_: Any) -> LLMResearcher:
    return LLMResearcher(params, ctx)


@CRITICS.register("llm")
def _critic(params: NoParams, ctx: RunContext, **_: Any) -> LLMCritic:
    return LLMCritic(ctx)


@WRITERS.register("llm")
def _writer(params: NoParams, ctx: RunContext, **_: Any) -> LLMWriter:
    return LLMWriter(ctx)


@JUDGES.register("llm", params=LLMJudgeParams)
def _judge(params: LLMJudgeParams, settings: Settings | None = None, **_: Any) -> LLMJudge:
    return LLMJudge(LLM_CLIENTS.create(params.llm, settings=settings))
