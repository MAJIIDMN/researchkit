"""Live trace viewer: start a run or open an old one, and follow who did what.

researchkit serve        # http://localhost:8501, from the project directory (configs/ and runs/)
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import streamlit as st

from researchkit.tracing_view import agent_totals, describe, list_runs, read_events

RUNS_DIR = Path("runs")
SYSTEMS = sorted(
    str(p) for p in Path("configs").glob("*/*.yaml") if p.parent.name in ("systems", "live")
)

st.set_page_config(page_title="Research team trace", layout="wide")

with st.sidebar:
    st.header("New run")
    question = st.text_area("Question", placeholder="Ask a research question")
    default = "configs/systems/multi.yaml"
    system = st.selectbox(
        "System", SYSTEMS, index=SYSTEMS.index(default) if default in SYSTEMS else 0
    )
    if not SYSTEMS:
        st.caption("No system configs found. Start the viewer from the repository root.")
    elif system.startswith("configs/live"):
        st.caption(
            "Live systems call Claude and Tavily and spend credits (capped per report in the config)."
        )
    if st.button("Start", disabled=not (question.strip() and system)):
        subprocess.Popen(
            [
                sys.executable,
                "-m",
                "researchkit.cli",
                "run",
                question.strip(),
                "-c",
                system,
                "--no-show",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        st.toast("Run started. It appears at the top of the list in a moment.")

    st.header("Runs")
    runs = list_runs(RUNS_DIR) if RUNS_DIR.exists() else []
    if not runs:
        st.caption("No runs yet. Start one above or run `make run`.")
    labels = {
        f"{'' if r.finished else '(running) '}{r.question[:60] or r.run_id}  ·  {r.run_id}": r
        for r in runs
    }
    choice = st.radio("Open", list(labels), label_visibility="collapsed") if labels else None


@st.fragment(run_every=1.0)
def show(run_dir: Path) -> None:
    events = read_events(run_dir)
    if not events:
        st.info("Waiting for the first trace event...")
        return
    finished = (run_dir / "result.json").exists()
    st.subheader(events[0]["attrs"].get("question", run_dir.name))
    st.caption(f"{run_dir.name} · {'finished' if finished else 'running'} · {len(events)} events")

    timeline, report, agents, result = st.tabs(["Timeline", "Report", "Agents", "Result"])
    with timeline:
        t0 = events[0]["ts"]
        st.dataframe(
            [
                {
                    "t (s)": round(e["ts"] - t0, 2),
                    "agent": e["agent"],
                    "event": e["event"],
                    "detail": describe(e),
                }
                for e in events
            ],
            hide_index=True,
            width="stretch",
        )
    with report:
        path = run_dir / "report.md"
        st.markdown(
            path.read_text(encoding="utf-8")
            if path.exists()
            else "The report appears when the writer finishes."
        )
    with agents:
        st.dataframe(agent_totals(events), hide_index=True, width="stretch")
    with result:
        if finished:
            data = json.loads((run_dir / "result.json").read_text(encoding="utf-8"))
            if data["errors"]:
                st.warning("\n".join(data["errors"]))
            if data["report"]["invalid_citations"]:
                st.error("Invalid citations: " + ", ".join(data["report"]["invalid_citations"]))
            st.json({k: data[k] for k in ("system", "usage", "duration_s", "sources")})
        else:
            st.caption(f"Running since {datetime.fromtimestamp(events[0]['ts']):%H:%M:%S}.")


if choice:
    show(labels[choice].path)
else:
    st.write("Pick a run in the sidebar, or start one.")
