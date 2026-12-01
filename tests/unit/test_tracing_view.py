import json

from researchkit.tracing_view import agent_totals, describe, list_runs, read_events


def _write(run_dir, events, finished=True):
    run_dir.mkdir(parents=True)
    (run_dir / "trace.jsonl").write_text(
        "".join(json.dumps(e) + "\n" for e in events) + '{"partial'
    )
    if finished:
        (run_dir / "result.json").write_text("{}")


EVENTS = [
    {
        "ts": 1.0,
        "run_id": "r",
        "agent": "orchestrator",
        "event": "start",
        "attrs": {"question": "Why kelp?"},
    },
    {
        "ts": 1.1,
        "run_id": "r",
        "agent": "researcher[s1]",
        "event": "tool.search",
        "attrs": {"query": "kelp", "hits": ["a", "b"]},
    },
    {
        "ts": 1.2,
        "run_id": "r",
        "agent": "researcher[s1]",
        "event": "llm",
        "attrs": {
            "schema": "ExtractOut",
            "gen_ai.request.model": "m",
            "gen_ai.usage.input_tokens": 100,
            "gen_ai.usage.output_tokens": 20,
            "cost_usd": 0.01,
            "cost_known": True,
        },
    },
]


def test_read_events_skips_partial_trailing_line(tmp_path):
    _write(tmp_path / "r", EVENTS)
    assert len(read_events(tmp_path / "r")) == 3


def test_list_runs_finds_nested_eval_runs_and_marks_running(tmp_path):
    _write(tmp_path / "a", EVENTS)
    _write(tmp_path / "eval-x" / "runs" / "b", EVENTS, finished=False)
    runs = {r.run_id: r for r in list_runs(tmp_path)}
    assert runs["a"].finished and not runs["b"].finished
    assert runs["a"].question == "Why kelp?"


def test_describe_and_totals():
    assert describe(EVENTS[1]) == 'search "kelp" -> 2 hits'
    assert "100 in / 20 out" in describe(EVENTS[2])
    totals = {r["agent"]: r for r in agent_totals(EVENTS)}
    assert totals["researcher[s1]"]["searches"] == 1
    assert totals["researcher[s1]"]["tokens"] == 120
