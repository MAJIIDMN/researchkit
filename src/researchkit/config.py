"""Run configuration.

Team structure lives in YAML; a file may `extends:` another, and keys are deep-merged so an ablation
variant lists only what it changes. Secrets live in the environment (`.env`), never in YAML.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from researchkit.core.registry import StageSpec


class BudgetConfig(BaseModel):
    """Hard caps checked before work starts, so a run cannot loop or spend without bound."""

    model_config = ConfigDict(extra="forbid")

    max_researchers: int = Field(4, ge=1, description="Sub-questions researched per round.")
    max_tool_calls_per_researcher: int = Field(6, ge=1, description="Searches + fetches.")
    max_critic_rounds: int = Field(2, ge=0, description="Follow-up research rounds after critique.")
    max_llm_calls: int | None = Field(None, ge=1)
    max_cost_usd: float | None = Field(None, gt=0)
    researcher_timeout_s: float = Field(120, gt=0)
    run_timeout_s: float = Field(900, gt=0)


class ConcurrencyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    llm: int = Field(4, ge=1)
    search: int = Field(4, ge=1)
    fetch: int = Field(8, ge=1)


class OpenDataConfig(BaseModel):
    """Paid open data: researchers buy World Bank series per call from an x402-paid MCP server."""

    model_config = ConfigDict(extra="forbid")

    server: str = Field(
        ...,
        description="Streamable HTTP URL of a paid mcp-open-data server, or 'fixture' for the "
        "offline Marrow Isle stub (local facilitator, throwaway key, nothing settles).",
    )
    payees: list[str] = Field(
        default_factory=list,
        description="Addresses the wallet may pay; required for a remote server.",
    )
    max_usd_per_report: float = Field(0.01, gt=0, description="Data spend cap for one report.")
    max_usd_per_call: float = Field(0.002, gt=0)
    max_usd_per_day: float | None = Field(
        1.0, gt=0, description="Needs `ledger` to hold across runs."
    )
    ledger: str | None = Field(None, description="JSONL of every payment; the daily cap reads it.")
    indicators_per_search: int = Field(
        2, ge=1, le=10, description="Data hits added to each search."
    )
    default_countries: list[str] = Field(
        default_factory=list, description="ISO3 codes used when a query names no country."
    )
    most_recent_years: int = Field(15, ge=1, le=60)
    url_base: str = Field(
        "https://data.worldbank.org/indicator",
        description="Data hits link here; fetches of it are paid.",
    )


class ResearchConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = "default"
    description: str = ""
    plugins: list[str] = Field(
        default_factory=list,
        description="Modules imported first, so project-specific adapters can register themselves.",
    )
    orchestrator: StageSpec = StageSpec(impl="pipeline")
    llm: StageSpec = StageSpec(impl="scripted")
    search: StageSpec = StageSpec(impl="fixture")
    fetcher: StageSpec = StageSpec(impl="fixture")
    planner: StageSpec = StageSpec(impl="heuristic")
    researcher: StageSpec = StageSpec(impl="extractive")
    critic: StageSpec = StageSpec(impl="rules")
    writer: StageSpec = StageSpec(impl="extractive")
    judge: StageSpec = StageSpec(impl="heuristic")
    trace: StageSpec = StageSpec(impl="memory")
    budget: BudgetConfig = BudgetConfig()
    concurrency: ConcurrencyConfig = ConcurrencyConfig()
    pricing: str = Field(
        "configs/pricing.yaml", description="Per-model prices for cost accounting."
    )
    runs_dir: str = "runs"
    open_data: OpenDataConfig | None = Field(
        None, description="Add paid World Bank data to search and fetch; needs the `data` extra."
    )

    @field_validator("plugins")
    @classmethod
    def _import_plugins(cls, modules: list[str]) -> list[str]:
        for module in modules:
            try:
                importlib.import_module(module)
            except ImportError as e:
                raise ValueError(f"Cannot import plugin {module!r}: {e}") from e
        return modules


class Settings(BaseSettings):
    """API keys. Adapters that need one fail with a clear message when it is missing."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # SecretStr keeps keys out of reprs, logs and tracebacks; read them with `secret()`.
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    openai_base_url: str | None = None
    tavily_api_key: SecretStr | None = None
    data_wallet_key: SecretStr | None = None  # testnet key that pays for open data


def secret(value: SecretStr | None) -> str | None:
    return value.get_secret_value() if value else None


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _read_yaml(path: Path, seen: tuple[Path, ...] = ()) -> dict[str, Any]:
    path = path.resolve()
    if path in seen:
        raise ValueError(f"Circular extends: {' -> '.join(str(p) for p in (*seen, path))}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a mapping")
    parent = data.pop("extends", None)
    if parent is None:
        return data
    return deep_merge(_read_yaml(path.parent / parent, (*seen, path)), data)


def parse_override(item: str) -> dict[str, Any]:
    """`budget.max_critic_rounds=0` -> {"budget": {"max_critic_rounds": 0}}. Values are YAML."""
    key, sep, raw = item.partition("=")
    if not sep or not key:
        raise ValueError(f"Override must look like key.path=value, got {item!r}")
    value: Any = yaml.safe_load(raw)
    for part in reversed(key.split(".")):
        value = {part: value}
    return value


def load_config(path: str | Path, overrides: list[str] | None = None) -> ResearchConfig:
    data = _read_yaml(Path(path))
    for item in overrides or []:
        data = deep_merge(data, parse_override(item))
    return ResearchConfig.model_validate(data)
