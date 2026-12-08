"""`researchkit` command line."""

from __future__ import annotations

import asyncio
from pathlib import Path

import typer

from researchkit.config import load_config
from researchkit.core import registry
from researchkit.runtime import build_context, run_question, save_result

# Locals in tracebacks would print API keys and fetched page text.
app = typer.Typer(
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_show_locals=False,
    help="Multi-agent research team.",
)

CONFIG = typer.Option("configs/systems/multi.yaml", "--config", "-c", help="System config (YAML).")
OVERRIDE = typer.Option(
    None, "--set", "-s", help="Config override, e.g. budget.max_critic_rounds=0."
)


@app.command()
def run(
    question: str = typer.Argument(..., help="The research question."),
    config: Path = CONFIG,
    override: list[str] = OVERRIDE,
    show: bool = typer.Option(True, help="Print the report."),
) -> None:
    """Research one question and write report.md, result.json and trace.jsonl under runs/<id>/."""
    cfg = load_config(config, override)
    ctx = build_context(cfg)
    result = asyncio.run(run_question(question, ctx))
    report = save_result(result, ctx.run_dir)
    if show:
        typer.echo(result.report.markdown)
    u = result.usage
    typer.echo(
        f"system={result.system} run={result.run_id} sources={len(result.sources)} "
        f"citations={len(result.report.citations)} invalid={len(result.report.invalid_citations)} "
        f"llm_calls={u.calls} cost=${u.cost_usd:.4f} time={result.duration_s:.2f}s",
        err=True,
    )
    for error in result.errors:
        typer.echo(f"warning: {error}", err=True)
    typer.echo(f"report: {report}", err=True)


@app.command("eval")
def eval_(
    config: Path = CONFIG,
    dataset: Path = typer.Option("evals/toy_questions.jsonl", "--dataset", "-d"),
    rubric: Path = typer.Option("evals/rubric.yaml", "--rubric"),
    override: list[str] = OVERRIDE,
    limit: int = typer.Option(None, help="Only the first N questions."),
    out: Path = typer.Option(None, help="Output folder (default runs/eval-<stamp>-<system>)."),
) -> None:
    """Run one system over a question set; writes results.jsonl and summary.json."""
    from researchkit.evals.dataset import load_questions, load_rubric
    from researchkit.evals.runner import run_eval
    from researchkit.runtime import new_run_id

    cfg = load_config(config, override)
    out = out or Path(cfg.runs_dir) / f"eval-{new_run_id()}-{cfg.name}"
    _, summary = run_eval(cfg, load_questions(dataset, limit), load_rubric(rubric), out)
    for key, value in summary.items():
        typer.echo(f"{key:<24} {value}")
    typer.echo(f"results: {out}", err=True)


@app.command()
def ablation(
    configs: list[Path] = typer.Option(
        [
            "configs/systems/single.yaml",
            "configs/systems/multi_no_critic.yaml",
            "configs/systems/multi.yaml",
        ],
        "--config",
        "-c",
        help="Repeat for each system to compare.",
    ),
    dataset: Path = typer.Option("evals/toy_questions.jsonl", "--dataset", "-d"),
    rubric: Path = typer.Option("evals/rubric.yaml", "--rubric"),
    override: list[str] = OVERRIDE,
    limit: int = typer.Option(None, help="Only the first N questions."),
    out: Path = typer.Option(None, help="Output folder (default runs/ablation-<stamp>)."),
) -> None:
    """Compare systems on the same questions; writes ablation.md and ablation.json."""
    from researchkit.evals.ablation import ablate
    from researchkit.evals.dataset import load_questions, load_rubric
    from researchkit.runtime import new_run_id

    cfgs = [load_config(c, override) for c in configs]
    out = out or Path(cfgs[0].runs_dir) / f"ablation-{new_run_id()}"
    table = asyncio.run(
        ablate(cfgs, load_questions(dataset, limit), load_rubric(rubric), out, str(dataset))
    )
    typer.echo(table)
    typer.echo(f"results: {out}", err=True)


@app.command()
def stages() -> None:
    """List the registered implementation names for every stage."""
    for name, reg in [
        ("orchestrator", registry.ORCHESTRATORS),
        ("llm", registry.LLM_CLIENTS),
        ("search", registry.SEARCH),
        ("fetcher", registry.FETCHERS),
        ("planner", registry.PLANNERS),
        ("researcher", registry.RESEARCHERS),
        ("critic", registry.CRITICS),
        ("writer", registry.WRITERS),
        ("judge", registry.JUDGES),
        ("trace", registry.TRACE_SINKS),
    ]:
        typer.echo(f"{name:<13} {', '.join(reg.names())}")


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", help="Bind address; 0.0.0.0 inside a container."),
    port: int = typer.Option(8501),
) -> None:
    """Open the trace viewer (needs the ui extra) over ./configs and ./runs."""
    import subprocess
    import sys
    from pathlib import Path

    viewer = Path(__file__).with_name("trace_app.py")
    args = [
        "run",
        str(viewer),
        f"--server.address={host}",
        f"--server.port={port}",
        "--server.headless=true",
    ]
    raise typer.Exit(subprocess.call([sys.executable, "-m", "streamlit", *args]))


if __name__ == "__main__":
    app()
