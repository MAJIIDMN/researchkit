"""Runs several system configs over the same questions and renders one comparison table."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from researchkit.config import ResearchConfig, Settings
from researchkit.evals.dataset import EvalQuestion
from researchkit.evals.runner import evaluate

COLUMNS = [
    ("system", "System"),
    ("overall", "Rubric score"),
    ("citation_support", "Citation support"),
    ("citation_validity", "Citation validity"),
    ("key_fact_recall", "Key-fact recall"),
    ("unique_sources", "Unique sources"),
    ("seconds_per_report", "Time (s)"),
    ("cost_usd_per_report", "Cost (USD)"),
    ("data_usd_per_report", "Data (USD)"),
    ("llm_calls_per_report", "LLM calls"),
]


def _fmt(key: str, value: Any) -> str:
    if value is None:
        return "n/a"
    if key in ("cost_usd_per_report", "data_usd_per_report"):
        return f"{value:.4f}"
    if isinstance(value, float):
        return f"{value:.3f}" if key == "seconds_per_report" else f"{value:.2f}"
    return str(value)


def render_table(summaries: list[dict[str, Any]], judge: str, dataset: str) -> str:
    n = summaries[0]["questions"] if summaries else 0
    lines = [
        f"Dataset: `{dataset}` ({n} questions). Judge: `{judge}`. Means per report.",
        "",
        "| " + " | ".join(label for _, label in COLUMNS) + " |",
        "|" + "|".join("---" for _ in COLUMNS) + "|",
    ]
    for s in summaries:
        lines.append("| " + " | ".join(_fmt(k, s.get(k)) for k, _ in COLUMNS) + " |")
    return "\n".join(lines) + "\n"


async def ablate(
    configs: list[ResearchConfig],
    questions: list[EvalQuestion],
    rubric: dict[str, str],
    out_dir: Path,
    dataset: str,
    settings: Settings | None = None,
) -> str:
    names = [c.name for c in configs]
    if len(names) != len(set(names)):
        raise ValueError(f"System names must be unique, got {names}")
    summaries = []
    for cfg in configs:
        _, summary = await evaluate(cfg, questions, rubric, out_dir / cfg.name, settings)
        summaries.append(summary)
    judges = sorted({c.judge.impl for c in configs})
    table = render_table(summaries, ", ".join(judges), dataset)
    (out_dir / "ablation.json").write_text(json.dumps(summaries, indent=2), encoding="utf-8")
    (out_dir / "ablation.md").write_text(table, encoding="utf-8")
    return table
