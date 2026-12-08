# researchkit

A reusable toolkit for multi-agent research systems. A Planner, parallel Researchers, a Critic and a Writer produce cited reports, and every stage is a swappable adapter chosen in YAML, so a project only writes configs, datasets and the adapters it needs.

[![ci](https://github.com/MAJIIDMN/researchkit/actions/workflows/ci.yml/badge.svg)](https://github.com/MAJIIDMN/researchkit/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)

Projects built on it:

| Project | What it adds |
|---|---|
| [multi-agent-research-team](https://github.com/MAJIIDMN/multi-agent-research-team) | Live Claude + Tavily systems and an ablation of single vs multi-agent on cost and quality |

## What it does

- **Swappable stages.** Planner, researcher, critic, writer, judge, search, fetcher, LLM and trace sink are Protocols chosen by name in YAML. `uv run researchkit stages` lists them.
- **Parallel researchers** in an `asyncio.TaskGroup`, each with a timeout and a tool-call allowance. One failing researcher does not cancel the others.
- **Bounded critic loop.** The critic can send follow-up sub-questions for at most `max_critic_rounds` rounds, and only while budget remains.
- **Checked citations.** Researchers must quote the fetched page verbatim (the LLM researcher drops quotes it cannot find). Every report is validated: a cited URL that was never fetched, or an `[n]` with no source, is flagged in `result.json`.
- **Budget and cost.** Hard caps on LLM calls and USD per report, checked before each call. Cost uses dated prices in `configs/pricing.yaml`.
- **Two LLM adapters**: Anthropic (structured outputs, server-side refusal fallback) and any OpenAI-compatible endpoint (OpenAI, vLLM, Ollama, LM Studio).
- **Web tools**: Tavily search and an HTTP fetcher with an SSRF guard (public addresses only, redirects re-checked, body size capped).
- **Offline baseline.** Heuristic agents, a fixture corpus and a scripted LLM run the whole pipeline with no key, no GPU and no network. CI uses it.
- **Trace.** JSONL events per run with OpenTelemetry GenAI attribute names, plus a Streamlit viewer that follows a run live.
- **Paid open data.** Researchers can buy World Bank series per call from an [x402](https://docs.x402.org)-paid MCP server, through a wallet whose caps code enforces (per call, per report, per day, allow-listed payee). Data spend is reported next to model spend.
- **Ablation** of the systems in one command, with a Markdown table.

## Architecture

```mermaid
flowchart LR
    Q[question] --> P[Planner]
    P -->|sub-questions| R[Researchers in parallel]
    R -->|claim, url, verbatim quote| N[(Notes)]
    N --> C{Critic}
    C -->|follow-ups, bounded rounds| R
    C -->|approved or budget spent| W[Writer]
    W --> V[Citation check]
    V --> OUT[report.md + result.json + trace.jsonl]
```

- **Planner**: splits the question into sub-questions. Each one states what the other researchers cover, so they do not search for the same thing.
- **Researchers**: search, fetch pages and record findings as claim + URL + verbatim quote. Search queries are deduplicated across researchers.
- **Critic**: reviews coverage and either approves or returns follow-up sub-questions.
- **Writer**: writes Markdown with `[n]` citations from the notes. It sees numbered sources and never writes URLs itself. If it fails, the extractive writer produces the report instead.
- **Citation check**: runs on every report, whichever writer produced it.

Details: [docs/architecture.md](docs/architecture.md). Adding a stage: [docs/extending.md](docs/extending.md).

## Start a project

1. Create the project in its own repository and depend on a tagged release:

   ```toml
   [project]
   dependencies = ["researchkit[llm,web]"]   # extras: llm, web, ui, data

   [tool.uv.sources]
   researchkit = { git = "https://github.com/MAJIIDMN/researchkit", tag = "v0.2.0" }
   ```

2. Copy `configs/` from this repo as a starting point and change the systems, budgets and models. Configs in a `configs/live/` folder are flagged in the viewer as spending money.
3. Put your question set in a JSONL file like `evals/toy_questions.jsonl` and a rubric like `evals/rubric.yaml`.
4. Add your own adapters in your package and list it under `plugins:` in the config ([docs/extending.md](docs/extending.md)).
5. Run it from the project directory:

   ```bash
   uv run researchkit run "Your question" -c configs/systems/multi.yaml
   uv run researchkit ablation -c configs/systems/single.yaml -c configs/systems/multi.yaml -d evals/my_questions.jsonl
   uv run researchkit serve          # trace viewer over ./configs and ./runs (ui extra)
   ```

## Built-in adapters

```text
orchestrator  pipeline
llm           anthropic, openai_compat, scripted
search        fixture, tavily
fetcher       fixture, http
planner       heuristic, llm, passthrough
researcher    extractive, llm
critic        llm, none, rules
writer        extractive, llm
judge         heuristic, llm
trace         jsonl, memory
```

The `data` extra adds an open-data source that buys World Bank series from an x402-paid MCP server with the tool names of [mcp-open-data](https://github.com/MAJIIDMN/mcp-open-data), through [mcpkit](https://github.com/MAJIIDMN/mcpkit)'s capped wallet; `opendata_fixture` serves the same tools offline over the fictional Marrow Isle corpus.

## Develop

Needs Python 3.11+ and [uv](https://docs.astral.sh/uv/). Everything below is offline: heuristic agents, the fixture corpus in `data/fixtures` and a scripted LLM.

```bash
make setup      # uv sync with every extra
make lint test
make ablation   # the example systems on the toy questions
```

A change belongs here only if it helps every project. Release with a new tag, then bump it in the projects.

## License

MIT
