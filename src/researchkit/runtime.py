"""Builds a run's shared context from config and runs one question end to end."""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from datetime import UTC, datetime
from pathlib import Path

from researchkit.config import ResearchConfig, Settings
from researchkit.core.budget import Budget
from researchkit.core.context import RunContext
from researchkit.core.notes import NotesStore
from researchkit.core.registry import FETCHERS, LLM_CLIENTS, ORCHESTRATORS, SEARCH, TRACE_SINKS
from researchkit.core.schemas import RunResult
from researchkit.core.trace import Tracer
from researchkit.llm.metered import MeteredLLM
from researchkit.llm.pricing import load_prices
from researchkit.tools.toolbox import Toolbox


def new_run_id() -> str:
    return f"{datetime.now(UTC):%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"


def build_context(
    config: ResearchConfig,
    settings: Settings | None = None,
    run_id: str | None = None,
    extra_sinks: list | None = None,
) -> RunContext:
    settings = settings or Settings()
    run_id = run_id or new_run_id()
    run_dir = Path(config.runs_dir) / run_id
    tracer = Tracer(
        run_id, [TRACE_SINKS.create(config.trace, run_dir=run_dir), *(extra_sinks or [])]
    )
    budget = Budget(config.budget.max_llm_calls, config.budget.max_cost_usd)
    notes = NotesStore()
    llm = MeteredLLM(
        LLM_CLIENTS.create(config.llm, settings=settings),
        budget,
        tracer,
        load_prices(config.pricing),
        config.concurrency.llm,
    )
    search = SEARCH.create(config.search, settings=settings)
    fetcher = FETCHERS.create(config.fetcher, settings=settings)
    open_data = None
    if config.open_data is not None:
        from researchkit.tools.opendata import OpenDataFetcher, OpenDataSearch, OpenDataSource

        open_data = OpenDataSource(config.open_data, settings, tracer)
        search, fetcher = OpenDataSearch(search, open_data), OpenDataFetcher(fetcher, open_data)
    tools = Toolbox(
        search,
        fetcher,
        notes,
        tracer,
        config.concurrency.search,
        config.concurrency.fetch,
    )
    return RunContext(
        run_id, run_dir, config, settings, notes, budget, tracer, llm, tools, open_data
    )


async def run_question(question: str, ctx: RunContext) -> RunResult:
    orchestrator = ORCHESTRATORS.create(ctx.config.orchestrator, ctx=ctx)
    try:
        async with contextlib.AsyncExitStack() as stack:
            # Entered here, in the task that runs the question, so the MCP connection's task group
            # opens and closes in one task while researchers share it from their own tasks.
            if ctx.open_data is not None:
                await stack.enter_async_context(ctx.open_data)
            async with asyncio.timeout(ctx.config.budget.run_timeout_s):
                return await orchestrator.run(question)
    finally:
        ctx.tracer.close()


def run(question: str, config: ResearchConfig, settings: Settings | None = None) -> RunResult:
    """Synchronous entry point: one question, one fresh context."""
    return asyncio.run(run_question(question, build_context(config, settings)))


def save_result(result: RunResult, run_dir: Path) -> Path:
    """Writes report.md and result.json next to the trace. Returns the report path."""
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "result.json").write_text(result.model_dump_json(indent=2), encoding="utf-8")
    report = run_dir / "report.md"
    report.write_text(result.report.markdown, encoding="utf-8")
    return report
