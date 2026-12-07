"""Everything one run shares. Built once per run and handed to every adapter factory."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from researchkit.config import ResearchConfig, Settings
from researchkit.core.budget import Budget
from researchkit.core.notes import NotesStore
from researchkit.core.trace import Tracer
from researchkit.llm.metered import MeteredLLM
from researchkit.tools.toolbox import Toolbox


@dataclass
class RunContext:
    run_id: str
    run_dir: Path
    config: ResearchConfig
    settings: Settings
    notes: NotesStore
    budget: Budget
    tracer: Tracer
    llm: MeteredLLM
    tools: Toolbox
    open_data: Any = None  # tools.opendata.OpenDataSource when `open_data:` is configured
