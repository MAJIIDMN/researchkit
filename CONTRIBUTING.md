# Contributing

Bug reports, new stage adapters (search providers, planners, critics) and better eval questions are welcome.

## Setup

```bash
git clone https://github.com/MAJIIDMN/multi-agent-research-team && cd multi-agent-research-team
make setup                     # uv sync with dev tools and the llm, web and ui extras
uv run pre-commit install
make lint test ablation        # all offline: no keys, no network
```

## Pull requests

- One change per pull request, with tests. `make lint test ablation` must pass.
- Commit messages follow Conventional Commits: `feat(critic): flag single-source claims`.
- New adapter: follow [docs/extending.md](docs/extending.md). It needs a registered name, a params model and tests that run offline (use `ScriptedLLM` and the fixture corpus).
- Prompt changes affect results. Say in the description which questions you ran and how the ablation table changed. Paste real output; do not round or estimate numbers.
- Do not commit API keys, `.env`, `runs/` or `.cache/`. Tavily's terms do not allow redistributing search results.

## Reporting a bug

Open an issue with the command, the config, the question and what went wrong. For a bad report, attach the run's `trace.jsonl` and `result.json` from `runs/<id>/` if they hold nothing private.
