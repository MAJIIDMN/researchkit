"""The staged pipeline: plan -> parallel research -> critique (bounded rounds) -> write -> check.

A single-agent baseline is the same pipeline with the `passthrough` planner and `none` critic, so
ablations differ only in config. Adapter failures become `RunResult.errors`; the run still returns a
report unless it was cancelled or hit the run deadline.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from researchkit.core.budget import BudgetExceeded
from researchkit.core.citations import validate_report
from researchkit.core.context import RunContext
from researchkit.core.registry import (
    CRITICS,
    ORCHESTRATORS,
    PLANNERS,
    RESEARCHERS,
    WRITERS,
    NoParams,
)
from researchkit.core.schemas import Critique, Findings, Report, RunResult, SubQuestion


class Pipeline:
    def __init__(self, ctx: RunContext) -> None:
        cfg = ctx.config
        self.ctx = ctx
        self.planner = PLANNERS.create(cfg.planner, ctx=ctx)
        self.researcher = RESEARCHERS.create(cfg.researcher, ctx=ctx)
        self.critic = CRITICS.create(cfg.critic, ctx=ctx)
        self.writer = WRITERS.create(cfg.writer, ctx=ctx)
        self.errors: list[str] = []

    async def run(self, question: str) -> RunResult:
        ctx, budget = self.ctx, self.ctx.config.budget
        started = time.perf_counter()
        ctx.tracer.emit("orchestrator", "start", question=question, system=ctx.config.name)

        plan = await self._plan(question)
        await self._research(plan)
        critiques: list[Critique] = []
        for round_ in range(1, budget.max_critic_rounds + 1):
            if ctx.budget.exhausted:
                self.errors.append("critic skipped: budget exhausted")
                break
            critique = await self._guard(
                "critic", self.critic.critique(question, plan, ctx.notes.findings, round_)
            )
            if critique is None:
                break
            critiques.append(critique)
            if critique.approved or not critique.follow_ups:
                break
            follow_ups = critique.follow_ups[: budget.max_researchers]
            plan = plan + follow_ups
            await self._research(follow_ups)

        report = await self._write(question, plan)
        result = RunResult(
            run_id=ctx.run_id,
            system=ctx.config.name,
            question=question,
            report=report,
            plan=plan,
            notes=ctx.notes.findings,
            critiques=critiques,
            sources=ctx.notes.sources,
            errors=self.errors,
            usage=ctx.budget.usage,
            data_cost_usd=round(ctx.open_data.spent_usd, 6) if ctx.open_data else 0.0,
            data_purchases=ctx.open_data.purchases if ctx.open_data else 0,
            duration_s=round(time.perf_counter() - started, 3),
        )
        ctx.tracer.emit(
            "orchestrator",
            "end",
            duration_s=result.duration_s,
            cost_usd=result.usage.cost_usd,
            citations=len(report.citations),
            invalid_citations=len(report.invalid_citations),
        )
        return result

    async def _plan(self, question: str) -> list[SubQuestion]:
        plan = await self._guard("planner", self.planner.plan(question))
        if not plan:
            plan = [SubQuestion(id="s1", question=question, queries=[question])]
        return plan[: self.ctx.config.budget.max_researchers]

    async def _research(self, tasks: list[SubQuestion]) -> None:
        # TaskGroup cancels siblings on an unhandled error, so each worker converts its own
        # failures into Findings(error=...) and only cancellation propagates.
        async with asyncio.TaskGroup() as group:
            running = [group.create_task(self._one(task)) for task in tasks]
        for result in (t.result() for t in running):
            if result.error:
                self.errors.append(f"researcher[{result.sub_question_id}]: {result.error}")
            self.ctx.notes.add(result)

    async def _one(self, task: SubQuestion) -> Findings:
        agent = f"researcher[{task.id}]"
        self.ctx.tracer.emit(agent, "start", question=task.question, round=task.round)
        try:
            async with asyncio.timeout(self.ctx.config.budget.researcher_timeout_s):
                result = await self.researcher.research(task)
        except TimeoutError:
            result = Findings(sub_question_id=task.id, error="timed out")
        except Exception as e:
            result = Findings(sub_question_id=task.id, error=f"{type(e).__name__}: {e}")
        self.ctx.tracer.emit(agent, "end", findings=len(result.findings), error=result.error)
        return result

    async def _write(self, question: str, plan: list[SubQuestion]) -> Report:
        self.ctx.tracer.emit("writer", "start", findings=len(self.ctx.notes.findings))
        report = await self._guard(
            "writer", self.writer.write(question, plan, self.ctx.notes.findings)
        )
        if report is None:
            fallback = WRITERS.create({"impl": "extractive"}, ctx=self.ctx)
            report = await fallback.write(question, plan, self.ctx.notes.findings)
            self.errors.append("writer fell back to extractive")
        return validate_report(report, self.ctx.notes)

    async def _guard(self, agent: str, coro: Any) -> Any:
        try:
            return await coro
        except BudgetExceeded as e:
            self.errors.append(f"{agent}: {e}")
        except Exception as e:
            self.errors.append(f"{agent}: {type(e).__name__}: {e}")
            self.ctx.tracer.emit(agent, "error", error=str(e))
        return None


@ORCHESTRATORS.register("pipeline")
def _pipeline(params: NoParams, ctx: RunContext, **_: Any) -> Pipeline:
    return Pipeline(ctx)
