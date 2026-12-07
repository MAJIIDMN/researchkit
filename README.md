# Multi-Agent Research Team

> A Planner, parallel Researchers, a Critic and a Writer collaborate on cited research reports, with evidence on whether multi-agent is worth the cost.

[![ci](https://github.com/MAJIIDMN/multi-agent-research-team/actions/workflows/ci.yml/badge.svg)](https://github.com/MAJIIDMN/multi-agent-research-team/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)

![Trace viewer showing one offline run: the planner splits the question, two researchers search and fetch pages](docs/images/trace-viewer.png)

*The trace viewer (`make serve`) on an offline run. An animated trace of a live run is TBD until live runs are recorded.*

Multi-agent research systems cost several times more tokens than one agent with tools. Whether the extra planners, critics and parallel workers buy better reports is an empirical question. This repository answers it with one pipeline and three configs: a single agent, a team without a critic, and a team with a critic loop. All three run on the same question set and are scored with the same metrics.

## Contents

[Results](#results) · [Features](#features) · [Architecture](#architecture) · [Quickstart](#quickstart) · [Live runs](#live-runs) · [Configuration](#configuration) · [Evaluation](#evaluation) · [Repository layout](#repository-layout) · [Development](#development) · [Design decisions](#design-decisions) · [Limitations](#limitations) · [Roadmap](#roadmap)

## Results

Live results (Claude + Tavily, LLM judge): **TBD**. No paid runs have been made yet. The table fills from `make ablation CONFIG=...` with the `configs/live/` systems.

| System | Rubric score | Citation precision | Unique sources | Time | Cost |
|---|---|---|---|---|---|
| Single agent | TBD | TBD | TBD | TBD | TBD |
| Multi-agent, no critic | TBD | TBD | TBD | TBD | TBD |
| Multi-agent + critic | TBD | TBD | TBD | TBD | TBD |

Offline smoke test on the fictional fixture corpus, **not final results**. These numbers come from heuristic agents with no LLM, so they show that the pipeline and metrics work, not how good the reports are. Reproduce with `make ablation`:

| System | Rubric score | Citation support | Citation validity | Key-fact recall | Unique sources | Time (s) | Cost (USD) | Data (USD) | LLM calls |
|---|---|---|---|---|---|---|---|---|---|
| single | 0.95 | 1.00 | 1.00 | 0.70 | 1.67 | 0.001 | 0.0000 | 0.0000 | 0.00 |
| multi_no_critic | 0.99 | 1.00 | 1.00 | 0.87 | 2.67 | 0.002 | 0.0000 | 0.0000 | 0.00 |
| multi | 0.99 | 1.00 | 1.00 | 0.87 | 2.67 | 0.002 | 0.0000 | 0.0000 | 0.00 |
| multi_data | 0.99 | 1.00 | 1.00 | 0.85 | 3.08 | 0.055 | 0.0000 | 0.0015 | 0.00 |

Offline, splitting the question across researchers raises key-fact recall from 0.70 to 0.87. The rules critic adds nothing on this corpus because the first round already meets its coverage thresholds. The heuristic judge only checks report shape, so its rubric score saturates near 1. Letting the team buy open data (`multi_data`, see [Paid open data](#paid-open-data-x402)) adds sources at $0.0015 of testnet USDC per report, but recall dips to 0.85: data fetches use tool calls that would otherwise go to web pages, and the extractive researcher rarely quotes a data row.

## Features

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

## Quickstart

Prerequisites: [uv](https://docs.astral.sh/uv/) 0.13+, GNU Make, git. uv installs Python 3.12 if it is missing. The offline path needs no API keys.

```bash
git clone https://github.com/MAJIIDMN/multi-agent-research-team && cd multi-agent-research-team
cp .env.example .env
make setup          # uv sync with dev tools and the llm, web, ui and data extras
make test           # 115 tests, offline
make run            # one question through the offline multi-agent team
make serve          # trace viewer on http://localhost:8501
```

`make run` output, from a clean clone (trimmed):

```text
# How did kelp farming change the economy, and how did the tern colony recover?

## How did kelp farming change the economy

- Unemployment fell from 11 percent in 2010 to 4 percent in 2025, a change the island council attributes to the growth of kelp farming. [1]
- In 2025 the island's kelp farms produced 18,000 tonnes of wet kelp, most of it sold to alginate processors on the mainland. [1]
...

## How did the tern colony recover

- The western cliffs host one of the largest colonies of the fictional Marrow tern, with about 3,200 breeding pairs counted in 2025. [3]
- Numbers have recovered since 2010, and marine station researchers link the recovery to fish sheltering in kelp farms. [3]
...

## Sources

1. <https://marrow-isle.example/economy>
2. <https://marrow-isle.example/tourism>
3. <https://marrow-isle.example/wildlife>

system=multi run=20261201T081815-1424e7 sources=4 citations=3 invalid=0 llm_calls=0 cost=$0.0000 time=0.00s
report: runs/20261201T081815-1424e7/report.md
```

Your own question: `make run QUESTION="When did the tidal plant open?"`. With Docker instead: `make docker`, then open http://localhost:8501.

## Live runs

Live runs spend money. Each one is capped at $1.00 of model spend per report (`budget.max_cost_usd` in `configs/live/base.yaml`).

1. Put `ANTHROPIC_API_KEY` and `TAVILY_API_KEY` in `.env`. Tavily's free tier is 1,000 credits a month; a basic search costs 1 credit.
2. Run one question:

   ```bash
   uv run researchkit run "What limits the energy density of sodium-ion batteries?" -c configs/live/multi.yaml
   ```

3. Compare the three systems on your own question set (JSONL with `id`, `question` and optional `key_facts`):

   ```bash
   make ablation SYSTEMS="configs/live/single.yaml configs/live/multi_no_critic.yaml configs/live/multi.yaml" DATASET=evals/my_questions.jsonl
   ```

| Setting | Value |
|---|---|
| Model, every agent and the judge | `claude-opus-5-5`, effort `medium` ($4 / $20 per million input / output tokens, 2026-12-01) |
| Cost per report | TBD, measured on the first live runs |
| Other models | Swap with `-s llm.model=claude-sonnet-5-5`, or use `configs/live/openai_compat.yaml` for an OpenAI-compatible endpoint |

Search results and fetched pages are cached in `.cache/` (git-ignored, because Tavily's terms forbid redistributing results).

## Paid open data (x402)

With `open_data:` in the config, researchers can buy data. Search adds World Bank indicator hits next to the web results, using the free tools of a paid [mcp-open-data](https://github.com/MAJIIDMN/mcp-open-data) server. Fetching such a hit calls its paid `wb_get_indicator_data` tool, pays $0.001 of testnet USDC on Base Sepolia, and renders the rows as sentences ("Marrow Isle: Population, total was 12,500 in 1990." in the offline fixture), so researchers quote and cite data exactly like a web page and the citation check still applies.

The model never decides what to pay. One wallet per report, shared by all researchers, pays only allow-listed payees and refuses anything above `max_usd_per_call`, `max_usd_per_report` or `max_usd_per_day`; reservations are taken under a lock, so parallel researchers cannot overspend between them. A refused or failed purchase becomes a page error and the researcher carries on. Failed tool calls are not charged.

```bash
uv sync --extra data
uv run researchkit run "How did the population change after the cod fishery collapsed?" -c configs/systems/multi_data.yaml
```

Offline, `fixture` serves fictional Marrow Isle data behind the real x402 paywall with a local facilitator: signatures, amounts and nonces are checked and nothing settles on chain. `result.json` records `data_cost_usd` and `data_purchases`, and the trace has a `tool.pay` event per purchase.

Live, against your own paid server (`make serve-paid` in mcp-open-data):

```bash
# .env: DATA_WALLET_KEY=<Base Sepolia key funded with test USDC from faucet.circle.com>
uv run researchkit run "How did GDP per capita change in Indonesia and Vietnam?" -c configs/live/multi_data.yaml
```

| Key (`open_data.`) | Default | Meaning |
|---|---|---|
| `server` | required | Streamable HTTP URL of a paid server, or `fixture` |
| `payees` | `[]` | Addresses the wallet may pay (required for a remote server) |
| `max_usd_per_call` / `max_usd_per_report` / `max_usd_per_day` | 0.002 / 0.01 / 1.00 | Spending caps; the daily cap reads `ledger` |
| `indicators_per_search` | 2 | Data hits added to each search |
| `default_countries` | `[]` | ISO3 codes used when a query names no country |

## Configuration

Systems are YAML files. `extends:` merges a parent config, and `-s key.path=value` overrides any field from the command line:

```yaml
# configs/systems/multi_no_critic.yaml
extends: multi.yaml
name: multi_no_critic
critic: {impl: none}
```

```bash
uv run researchkit run "When did the tidal plant open?" -s critic.impl=none -s budget.max_researchers=2
```

| Key | Default | Meaning |
|---|---|---|
| `budget.max_researchers` | 4 | Sub-questions the planner may create |
| `budget.max_tool_calls_per_researcher` | 6 | Searches + fetches per researcher (the single system gets 24) |
| `budget.max_critic_rounds` | 2 | Follow-up rounds the critic may request |
| `budget.researcher_timeout_s` / `run_timeout_s` | 120 / 900 | Timeouts per researcher and per run |
| `budget.max_llm_calls` / `max_cost_usd` | unset offline; 60 / $1.00 live | Hard caps checked before each LLM call |
| `plugins` | `[]` | Modules imported before validation, to register your own adapters |

Environment variables (`.env`): `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `TAVILY_API_KEY`, `DATA_WALLET_KEY` (testnet key for paid open data).

## Evaluation

| Metric | How it is computed |
|---|---|
| Rubric score | Judge scores accuracy, completeness, citation quality and structure from 0 to 1 (`evals/rubric.yaml`). `heuristic` offline, `llm` live |
| Citation validity | Share of citations whose URL a researcher actually fetched; `[n]` markers with no source count as invalid |
| Citation coverage | Share of report sentences that carry a citation (in `summary.json`; offline 0.92 single, 0.96 multi) |
| Citation support | Share of cited sentences whose words overlap the quoted evidence (lexical proxy, threshold 0.6) |
| Key-fact recall | Share of a question's `key_facts` found in the report |
| Unique sources, time, cost, LLM calls | From the run result |

`evals/toy_questions.jsonl` has 12 questions over the fictional Marrow Isle corpus in `data/fixtures/`. `make eval` runs one system and `make ablation` runs all three. Results go to `runs/` as JSONL, JSON and Markdown.

## Repository layout

```text
app/                  Streamlit trace viewer
configs/
  base.yaml           offline defaults
  systems/            single, multi_no_critic, multi (offline)
  live/               the same systems with Claude, Tavily and the HTTP fetcher
  pricing.yaml        dated model prices
data/fixtures/        fictional corpus for offline runs and tests
docs/                 architecture and extending guides
evals/                question set and rubric
src/researchkit/
  core/               Protocols, registry, schemas, budget, notes, trace, citation check
  agents/             heuristic, rules and LLM agents, prompts
  llm/                anthropic, openai_compat, scripted, metering, pricing
  tools/              fixture, tavily, http, toolbox
  evals/              metrics, judges, runner, ablation
  orchestrators.py    the pipeline
tests/                unit and integration tests, offline
```

## Development

```bash
make lint           # ruff check + format check
make format         # apply fixes
make test           # pytest, offline; tests marked `live` (paid APIs) are excluded by default
make ablation       # offline three-system comparison, as CI runs it
uv run pre-commit install
```

CI runs lint, tests and the offline ablation on Python 3.11 and 3.13, and posts the ablation table to the job summary. To add an adapter, register a factory and name it in YAML; [docs/extending.md](docs/extending.md) has a complete example.

## Design decisions

- **Own small asyncio kit instead of a framework.** The pipeline is under 150 lines over `asyncio.TaskGroup`. The ablation needs exact control over what changes between systems, and a framework would hide part of that. The `orchestrator` registry leaves room for a LangGraph runner.
- **One-call writer.** The writer gets all notes at once instead of writing sections in parallel. LangChain reported that parallel section writers in [Open Deep Research](https://blog.langchain.com/open-deep-research/) produced disjoint reports.
- **Verbatim quotes as evidence.** A finding is kept only if its quote appears in the fetched page. This makes citation validity checkable without an LLM.
- **The single agent is the same pipeline** with a passthrough planner, no critic and the team's whole tool budget. The comparison changes the team structure, not the code.
- **Offline first.** Every stage has an adapter that needs no key, so tests and CI are free and deterministic.

## Limitations

- The offline baseline proves the plumbing, not the quality. Its reports are extracted sentences, and on the toy corpus the critic never changes the outcome.
- Citation support is a lexical proxy. It can pass a paraphrase that changes meaning, or fail a correct one.
- An LLM judge from the same model family may favor its own writing. Swap `judge.llm` to another provider to check.
- Judge calls are not metered: the cost column covers the research run only, and the judge's spend is outside the per-report cap.
- The budget is checked before each call, so calls already in flight can push spend past the cap by up to `concurrency.llm` calls (4 by default).
- The SSRF guard checks addresses before connecting, so DNS rebinding between check and connect is not covered. Run live fetches from a network without access to internal services.
- Fetched pages can carry prompt injection. Pages are wrapped as untrusted data and agents have no side-effecting tools, which limits but does not remove the risk.
- PDFs and pages that need JavaScript are skipped.

## Roadmap

- Record live results for the table above on a public question set (DeepResearch Bench or a set written for this repo).
- Export traces to an OpenTelemetry collector (Langfuse, Phoenix) alongside the JSONL sink.
- A LangGraph orchestrator adapter for comparison with the asyncio pipeline.
- PDF extraction in the HTTP fetcher.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) and the [Code of Conduct](CODE_OF_CONDUCT.md).

## License

Code: [MIT](LICENSE). The fixture corpus in `data/fixtures/` is fictional and written for this repository, under the same license. Search results from Tavily and fetched web pages keep their owners' terms and are never committed.

## Credits

Built with [Pydantic](https://docs.pydantic.dev/), [Typer](https://typer.tiangolo.com/), [trafilatura](https://trafilatura.readthedocs.io/), [httpx](https://www.python-httpx.org/), [Tavily](https://tavily.com/), [Streamlit](https://streamlit.io/), the [Anthropic](https://github.com/anthropics/anthropic-sdk-python) and [OpenAI](https://github.com/openai/openai-python) SDKs, and [uv](https://docs.astral.sh/uv/). The planner, parallel researchers and one-call writer follow the orchestrator-workers pattern Anthropic describes in [How we built our multi-agent research system](https://www.anthropic.com/engineering/multi-agent-research-system).
