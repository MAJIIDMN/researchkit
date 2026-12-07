"""Runs a system config over a question set and writes per-question rows and a summary."""

from __future__ import annotations

import asyncio
import json
import statistics
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from researchkit.config import ResearchConfig, Settings
from researchkit.core.registry import JUDGES
from researchkit.evals.dataset import EvalQuestion
from researchkit.evals.metrics import compute
from researchkit.runtime import build_context, new_run_id, run_question, save_result


class EvalRow(BaseModel):
    id: str
    system: str
    run_id: str
    overall: float | None
    scores: dict[str, float]
    metrics: dict[str, Any]
    llm_calls: int
    cost_usd: float
    data_cost_usd: float = 0.0
    duration_s: float
    errors: list[str]


def _mean(values: list[float | None]) -> float | None:
    present = [v for v in values if v is not None]
    return round(statistics.fmean(present), 4) if present else None


def summarize(rows: list[EvalRow]) -> dict[str, Any]:
    if not rows:
        return {}
    criteria = sorted({k for r in rows for k in r.scores})
    metric_names = [
        "citation_coverage",
        "citation_validity",
        "citation_support",
        "key_fact_recall",
        "unique_sources",
    ]
    return {
        "system": rows[0].system,
        "questions": len(rows),
        "overall": _mean([r.overall for r in rows]),
        **{f"score.{c}": _mean([r.scores.get(c) for r in rows]) for c in criteria},
        **{m: _mean([r.metrics.get(m) for r in rows]) for m in metric_names},
        "cost_usd_per_report": _mean([r.cost_usd for r in rows]),
        "data_usd_per_report": _mean([r.data_cost_usd for r in rows]),
        "seconds_per_report": _mean([r.duration_s for r in rows]),
        "llm_calls_per_report": _mean([float(r.llm_calls) for r in rows]),
        "runs_with_errors": sum(bool(r.errors) for r in rows),
    }


async def evaluate(
    config: ResearchConfig,
    questions: list[EvalQuestion],
    rubric: dict[str, str],
    out_dir: Path,
    settings: Settings | None = None,
) -> tuple[list[EvalRow], dict[str, Any]]:
    """Questions run one at a time: parallel runs would blur per-report time and cost figures."""
    settings = settings or Settings()
    judge = JUDGES.create(config.judge, settings=settings)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows: list[EvalRow] = []
    for q in questions:
        run_cfg = config.model_copy(update={"runs_dir": str(out_dir / "runs")})
        ctx = build_context(run_cfg, settings, run_id=f"{q.id}-{new_run_id()}")
        result = await run_question(q.question, ctx)
        save_result(result, ctx.run_dir)
        errors = list(result.errors)
        try:
            judgement = await judge.judge(q.question, result.report, rubric)
        except Exception as e:  # one bad judge reply must not lose the other rows
            judgement = None
            errors.append(f"judge: {type(e).__name__}: {e}")
        metrics = compute(result.report, ctx.notes, q.key_facts)
        rows.append(
            EvalRow(
                id=q.id,
                system=config.name,
                run_id=result.run_id,
                overall=judgement.overall if judgement else None,
                scores=judgement.scores if judgement else {},
                metrics=metrics.model_dump(),
                llm_calls=result.usage.calls,
                cost_usd=round(result.usage.cost_usd, 6),
                data_cost_usd=result.data_cost_usd,
                duration_s=result.duration_s,
                errors=errors,
            )
        )
    summary = summarize(rows)
    (out_dir / "results.jsonl").write_text(
        "".join(r.model_dump_json() + "\n" for r in rows), encoding="utf-8"
    )
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return rows, summary


def run_eval(config, questions, rubric, out_dir, settings=None):
    return asyncio.run(evaluate(config, questions, rubric, Path(out_dir), settings))
