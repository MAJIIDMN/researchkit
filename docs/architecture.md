# Architecture

`researchkit` runs one research question through a fixed pipeline. Every stage is a Protocol in `src/researchkit/core/stages.py`, and YAML picks the implementation by name. The orchestrator never checks which implementation it got.

```mermaid
flowchart LR
    Q[question] --> P[Planner]
    P -->|SubQuestion x N| R1[Researcher s1]
    P --> R2[Researcher s2]
    P --> RN[Researcher sN]
    R1 & R2 & RN -->|claim, url, verbatim quote| NS[(NotesStore)]
    NS --> C{Critic}
    C -->|follow-ups, at most max_critic_rounds| R1
    C -->|approved, budget spent or rounds used| W[Writer]
    W --> V[validate_report]
    V --> REP[report.md + result.json]
    R1 -.->|search, fetch| TB[Toolbox]
    TB --> S[SearchProvider]
    TB --> F[Fetcher]
```

## One run

1. `runtime.build_context` builds a `RunContext` from the config: the notes store, budget, tracer, a metered LLM, and the toolbox. Every adapter factory receives it.
2. The planner returns up to `budget.max_researchers` sub-questions. Each one names what the other researchers cover, so they do not search for the same thing.
3. Researchers run in an `asyncio.TaskGroup`. Each one has a timeout and turns its own errors into `Findings(error=...)`, so one failed researcher does not cancel the others. Results are added to the notes in plan order, not completion order, so runs are reproducible.
4. The critic reviews the notes and may return follow-up sub-questions. These run as another research round. The loop stops when the critic approves, when `max_critic_rounds` is reached, or when the budget is spent.
5. The writer turns the notes into Markdown with `[n]` citations. If it fails, the extractive writer produces the report instead, so a run always ends with one.
6. `validate_report` flags any cited URL that no researcher fetched, and any `[n]` with no matching source. It runs on every report, whichever writer produced it.

## Shared services

| Service | File | What it guarantees |
|---|---|---|
| Budget | `core/budget.py` | Checked before each LLM call; caps on calls and USD |
| MeteredLLM | `llm/metered.py` | Concurrency cap, cost from `configs/pricing.yaml`, one trace event per call |
| Toolbox | `tools/toolbox.py` | Per-provider concurrency, a tool-call allowance per researcher, query dedup across researchers, page cache |
| NotesStore | `core/notes.py` | Findings deduplicated by (url, quote); the set of fetched pages that citations are checked against |
| Tracer | `core/trace.py` | JSONL events with OTel GenAI attribute names (`gen_ai.request.model`, `gen_ai.usage.input_tokens`) |

## Stages and adapters

| Stage | Offline adapter | Live adapter |
|---|---|---|
| search | `fixture`: TF-IDF over `data/fixtures` | `tavily` |
| fetcher | `fixture` | `http`: httpx2 + trafilatura with an SSRF guard |
| llm | `scripted` | `anthropic`, `openai_compat` |
| planner | `heuristic` (one sub-question per clause), `passthrough` | `llm` |
| researcher | `extractive` (verbatim sentences) | `llm` (quotes checked verbatim against the page) |
| critic | `none`, `rules` (coverage thresholds) | `llm` |
| writer | `extractive` | `llm` (sees numbered sources and never writes a URL) |
| judge | `heuristic` (shape only) | `llm` (one call, every rubric item 0 to 1) |
| trace | `memory`, `jsonl` | |

## Ablation systems

The three systems the eval compares are configs, not code:

- `single`: `passthrough` planner, `none` critic, one researcher with the team's total tool budget (4 x 6 calls).
- `multi_no_critic`: the multi-agent team with the `none` critic.
- `multi`: the multi-agent team with the critic loop.

`configs/systems/` holds the offline versions and `configs/live/` the Claude + Tavily versions.

## Untrusted input

Fetched pages are data, never instructions. The LLM researcher wraps each page in `<untrusted_page>` tags, and its prompt says to ignore instructions inside them. No agent has a tool with side effects beyond search and fetch. The HTTP fetcher accepts only http(s), checks that every resolved address and every redirect hop is public, and caps the body size. DNS rebinding between that check and the connection is not covered, so run live fetches from a network without access to internal services.
