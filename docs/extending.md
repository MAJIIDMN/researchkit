# Extending researchkit

Every stage is chosen by `impl:` in YAML. To add an implementation, register a factory, then name it in a config. The pipeline needs no changes.

## Add an adapter

```python
# myproject/critics.py
from pydantic import BaseModel, ConfigDict

from researchkit.core.registry import CRITICS
from researchkit.core.schemas import Critique


class StrictParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min_sources: int = 3


class StrictCritic:
    def __init__(self, params, ctx):
        self.params, self.ctx = params, ctx

    async def critique(self, question, plan, notes, round):
        urls = {f.url for f in notes}
        return Critique(approved=len(urls) >= self.params.min_sources)


@CRITICS.register("strict", params=StrictParams)
def _strict(params, ctx, **_):
    return StrictCritic(params, ctx)
```

```yaml
# configs/systems/multi_strict.yaml
extends: multi.yaml
name: multi_strict
plugins: [myproject.critics]
critic: {impl: strict, min_sources: 3}
```

`plugins` are imported before the config is validated, so the new name exists by the time the pipeline builds. Unknown params are rejected, which catches typos in YAML.

## Rules adapters must follow

- Researchers return `Findings(error=...)` for ordinary failures instead of raising.
- Fetchers return `Page(error=...)` instead of raising.
- Call the LLM through `ctx.llm.for_agent(name)` so the budget, cost and trace apply.
- Call search and fetch through `ctx.tools.session(agent, max_calls)` so the call allowance and dedup apply.
- Writers may cite only URLs that appear in the notes; `validate_report` flags anything else.
- Do not add retry loops around SDK calls: the Anthropic and OpenAI SDKs already retry twice.

## Test offline

Use `ScriptedLLM` to queue structured responses by schema class name, and the `make_ctx` fixture in `tests/conftest.py` for a context over the fixture corpus. See `tests/unit/test_llm_agents.py` for examples.

## Change a stage from the command line

```bash
uv run researchkit run "When did the tidal plant open?" -s critic.impl=none -s budget.max_researchers=2
uv run researchkit stages     # list every registered name
```
