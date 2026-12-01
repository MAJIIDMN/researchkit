"""Reads run folders for the trace viewer: which runs exist, their events, and one-line summaries."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class RunInfo:
    run_id: str
    path: Path
    finished: bool
    question: str


def list_runs(runs_dir: str | Path) -> list[RunInfo]:
    """Newest first. Eval runs are nested (`eval-*/runs/<id>`), so the search is recursive."""
    runs = []
    for trace in Path(runs_dir).rglob("trace.jsonl"):
        events = read_events(trace.parent, limit=1)
        question = events[0]["attrs"].get("question", "") if events else ""
        runs.append(
            RunInfo(
                trace.parent.name, trace.parent, (trace.parent / "result.json").exists(), question
            )
        )
    return sorted(runs, key=lambda r: r.path.stat().st_mtime, reverse=True)


def read_events(run_dir: Path, limit: int | None = None) -> list[dict[str, Any]]:
    """Skips a trailing partial line, which a run still writing can leave behind."""
    events = []
    try:
        with (run_dir / "trace.jsonl").open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    events.append(json.loads(line))
                except ValueError:
                    continue
                if limit and len(events) >= limit:
                    break
    except FileNotFoundError:
        return []
    return events


def describe(event: dict[str, Any]) -> str:
    a = event.get("attrs", {})
    kind = event.get("event")
    if kind == "tool.search":
        return f'search "{a.get("query")}" -> {len(a.get("hits", []))} hits'
    if kind == "tool.skip":
        return f'skipped duplicate search "{a.get("query")}"'
    if kind == "tool.fetch":
        status = a.get("error") or f"{a.get('chars', 0):,} chars"
        return f"fetch {a.get('url')} ({status})"
    if kind == "llm":
        return (
            f"{a.get('schema')} on {a.get('gen_ai.request.model')}: "
            f"{a.get('gen_ai.usage.input_tokens', 0):,} in / {a.get('gen_ai.usage.output_tokens', 0):,} out, "
            f"${a.get('cost_usd', 0):.4f}"
            + ("" if a.get("cost_known", True) else " (price unknown)")
        )
    if kind == "plan":
        return "planned: " + " | ".join(a.get("sub_questions", []))
    if kind == "critique":
        issues = a.get("issues") or []
        return f"round {a.get('round')}: " + ("; ".join(issues) if issues else "approved")
    if kind == "finding.rejected":
        return f"rejected quote not found in {a.get('url')}"
    if kind == "end" and event.get("agent") == "orchestrator":
        return (
            f"done in {a.get('duration_s')}s, ${a.get('cost_usd', 0):.4f}, "
            f"{a.get('citations')} citations ({a.get('invalid_citations')} invalid)"
        )
    if kind == "end":
        return f"{a.get('findings', 0)} findings" + (
            f", error: {a['error']}" if a.get("error") else ""
        )
    if kind == "start":
        return a.get("question", "")
    return ", ".join(f"{k}={v}" for k, v in a.items())


def agent_totals(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Per agent: tool calls, llm calls, tokens and cost, in order of first appearance."""
    rows: dict[str, dict[str, Any]] = {}
    for e in events:
        row = rows.setdefault(
            e["agent"],
            {
                "agent": e["agent"],
                "searches": 0,
                "fetches": 0,
                "llm_calls": 0,
                "tokens": 0,
                "cost_usd": 0.0,
            },
        )
        a = e.get("attrs", {})
        if e["event"] == "tool.search":
            row["searches"] += 1
        elif e["event"] == "tool.fetch":
            row["fetches"] += 1
        elif e["event"] == "llm":
            row["llm_calls"] += 1
            row["tokens"] += a.get("gen_ai.usage.input_tokens", 0) + a.get(
                "gen_ai.usage.output_tokens", 0
            )
            row["cost_usd"] += a.get("cost_usd", 0.0)
    for row in rows.values():
        row["cost_usd"] = round(row["cost_usd"], 4)
    return list(rows.values())
