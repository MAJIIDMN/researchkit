"""Imports every built-in adapter module so each registers itself with its registry."""

import researchkit.agents.heuristic
import researchkit.agents.llm
import researchkit.agents.rules
import researchkit.core.trace
import researchkit.evals.judges
import researchkit.llm.anthropic_client
import researchkit.llm.openai_compat
import researchkit.llm.scripted
import researchkit.orchestrators
import researchkit.tools.fixture
import researchkit.tools.http
import researchkit.tools.tavily  # noqa: F401
