import json

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest


def test_viewer_renders_a_finished_run(tmp_path, monkeypatch):
    run = tmp_path / "runs" / "r1"
    run.mkdir(parents=True)
    event = {
        "ts": 1.0,
        "run_id": "r1",
        "agent": "orchestrator",
        "event": "start",
        "attrs": {"question": "Why kelp?"},
    }
    (run / "trace.jsonl").write_text(json.dumps(event) + "\n")
    (run / "report.md").write_text("# Why kelp?\n")
    result = {
        "system": "multi",
        "usage": {},
        "duration_s": 0.1,
        "sources": [],
        "errors": [],
        "report": {"invalid_citations": []},
    }
    (run / "result.json").write_text(json.dumps(result))
    app = str(
        (__import__("pathlib").Path(__file__).parents[2] / "app" / "trace_viewer.py").resolve()
    )
    monkeypatch.chdir(tmp_path)
    at = AppTest.from_file(app, default_timeout=30).run()
    assert not at.exception
    assert [s.value for s in at.subheader] == ["Why kelp?"]
    assert [t.label for t in at.tabs] == ["Timeline", "Report", "Agents", "Result"]


def test_viewer_explains_empty_state(tmp_path, monkeypatch):
    app = str(
        (__import__("pathlib").Path(__file__).parents[2] / "app" / "trace_viewer.py").resolve()
    )
    monkeypatch.chdir(tmp_path)
    at = AppTest.from_file(app, default_timeout=30).run()
    assert not at.exception
    assert any("No runs yet" in c.value for c in at.caption)
