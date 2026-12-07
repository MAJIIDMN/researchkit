"""Paid open data for researchers: World Bank series bought per call over MCP with x402.

`OpenDataSource` holds one MCP connection and one capped wallet per run, shared by every
researcher. `OpenDataSearch` adds indicator hits to whatever the base search returns, using the
server's free tools (indicator search, country list). `OpenDataFetcher` sends fetches of those hits
to the paid `wb_get_indicator_data` tool and renders the rows as sentences, so researchers quote and
cite data exactly like a web page. Everything else falls through to the base fetcher.

The wallet decides what to pay, not the model: allow-listed payees, a per-call cap and a per-report
cap from `OpenDataConfig`. A refused or failed purchase becomes `Page(error=...)`, so a researcher
carries on without the data instead of failing.
"""

from __future__ import annotations

import asyncio
import re
from contextlib import AsyncExitStack
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qs, urlsplit

from researchkit.config import OpenDataConfig, Settings, secret
from researchkit.core.schemas import Page, SearchHit
from researchkit.core.stages import Fetcher, SearchProvider
from researchkit.core.trace import Tracer

AGENT = "open_data"
FREE_SEARCH = "wb_search_indicators"
FREE_COUNTRIES = "wb_list_countries"
PAID_DATA = "wb_get_indicator_data"


class OpenDataSource:
    """Async context manager: enter it in the task that runs the question, before any researcher."""

    def __init__(self, config: OpenDataConfig, settings: Settings, tracer: Tracer) -> None:
        self.config = config
        self.tracer = tracer
        self._settings = settings
        self._stack: AsyncExitStack | None = None
        self._client: Any = None
        self._countries: dict[str, str] | None = None
        self._countries_lock = asyncio.Lock()
        self.wallet: Any = None

    @property
    def spent_usd(self) -> float:
        return float(self.wallet.spent_usd) if self.wallet else 0.0

    @property
    def purchases(self) -> int:
        return len(self.wallet.payments) if self.wallet else 0

    async def __aenter__(self) -> OpenDataSource:
        try:
            from mcp import Client
            from mcpkit.payments.wallet import SpendPolicy, Wallet
        except ImportError as e:
            raise RuntimeError("open_data needs the data extra: uv sync --extra data") from e

        cfg = self.config
        if cfg.server == "fixture":
            from eth_account import Account

            from researchkit.tools.opendata_fixture import FIXTURE_PAYEE, build_fixture_server

            target: Any = build_fixture_server()
            payees = cfg.payees or [FIXTURE_PAYEE]
            key = (
                Account.create().key.hex()
            )  # the local facilitator checks signatures, not balances
        else:
            target, payees = cfg.server, cfg.payees
            key = secret(self._settings.data_wallet_key)
            if not payees:
                raise RuntimeError("open_data.payees must list the server's payment address.")
            if not key:
                raise RuntimeError("Set DATA_WALLET_KEY to a testnet key funded with test USDC.")
        policy = SpendPolicy(
            payees=payees,
            max_per_call_usd=Decimal(str(cfg.max_usd_per_call)),
            max_total_usd=Decimal(str(cfg.max_usd_per_report)),
            max_daily_usd=Decimal(str(cfg.max_usd_per_day)) if cfg.max_usd_per_day else None,
        )
        self.wallet = Wallet(key, policy, cfg.ledger)
        self._stack = AsyncExitStack()
        self._client = await self._stack.enter_async_context(Client(target))
        self.tracer.emit(AGENT, "open_data.connect", server=cfg.server, wallet=self.wallet.address)
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._stack is not None:
            await self._stack.aclose()
            self._stack = None
        self.tracer.emit(
            AGENT, "open_data.close", spent_usd=self.spent_usd, purchases=self.purchases
        )

    async def _call(self, name: str, arguments: dict[str, Any], meta: dict[str, Any] | None) -> Any:
        if self._client is None:
            raise RuntimeError("OpenDataSource used outside `async with`.")
        return await self._client.call_tool(name, arguments, meta=meta)

    async def search(self, query: str, k: int) -> list[SearchHit]:
        result = await self._call(FREE_SEARCH, {"query": query[:100], "limit": k}, None)
        if result.is_error or not result.structured_content:
            return []
        countries = await self.countries_in(query)
        if not countries:
            return []
        locations = "-".join(countries)
        return [
            SearchHit(
                url=f"{self.config.url_base}/{item['id']}?locations={locations}",
                title=f"{item['name']} ({locations})",
                snippet=f"Data series: {item['name']}"
                + (f", {item['unit']}" if item.get("unit") else ""),
            )
            for item in result.structured_content.get("indicators", [])[:k]
        ]

    async def countries_in(self, text: str) -> list[str]:
        """ISO3 codes of countries named in `text` (by name or code), else the configured default."""
        names = await self._country_names()
        found = []
        for iso3, name in names.items():
            if re.search(rf"\b{re.escape(name)}\b", text, re.IGNORECASE) or re.search(
                rf"\b{iso3}\b", text
            ):
                found.append(iso3)
        return sorted(found)[:20] or list(self.config.default_countries)

    async def _country_names(self) -> dict[str, str]:
        async with self._countries_lock:
            if self._countries is None:
                result = await self._call(FREE_COUNTRIES, {"limit": 300}, None)
                rows = (
                    []
                    if result.is_error
                    else (result.structured_content or {}).get("countries", [])
                )
                self._countries = {row["iso3"]: row["name"] for row in rows}
            return self._countries

    def owns(self, url: str) -> bool:
        return url.startswith(self.config.url_base + "/")

    async def fetch(self, url: str) -> Page:
        from mcpkit.payments.wallet import PaymentFailed, PaymentRefused

        parts = urlsplit(url)
        indicator = parts.path.rstrip("/").rsplit("/", 1)[-1]
        countries = [c for c in parse_qs(parts.query).get("locations", [""])[0].split("-") if c]
        if not indicator or not countries:
            return Page(url=url, error="data URL needs an indicator id and ?locations=")
        arguments = {
            "indicator_id": indicator,
            "countries": countries,
            "most_recent": self.config.most_recent_years,
        }
        try:
            result = await self.wallet.call_tool(self._call, PAID_DATA, arguments)
        except (PaymentRefused, PaymentFailed) as e:
            self.tracer.emit(AGENT, "tool.pay_refused", url=url, reason=str(e))
            return Page(url=url, error=f"data not bought: {e}")
        if result.is_error:
            text = result.content[0].text if result.content else "tool error"
            return Page(url=url, error=f"data tool failed: {text}")
        payment = self.wallet.payments[-1] if self.wallet.payments else None
        if payment is not None:
            self.tracer.emit(
                AGENT,
                "tool.pay",
                url=url,
                usd=str(payment.amount_usd),
                transaction=payment.transaction,
            )
        data = result.structured_content or {}
        return Page(url=url, title=data.get("indicator_name", indicator), text=render_series(data))


def render_series(data: dict[str, Any]) -> str:
    """One sentence per observation, newest first, plus the license line."""
    name = data.get("indicator_name", data.get("indicator_id", "The indicator"))
    rows = sorted(
        (r for r in data.get("rows", []) if r.get("value") is not None),
        key=lambda r: (r["country"], -r["year"]),
    )
    lines = [f"{r['country']}: {name} was {format_value(r['value'])} in {r['year']}." for r in rows]
    if data.get("attribution") or data.get("license"):
        lines.append(f"Source: {data.get('attribution', '')}. License: {data.get('license', '')}.")
    return "\n\n".join(lines)


def format_value(value: float) -> str:
    if float(value).is_integer():
        return f"{int(value):,}"
    return f"{value:,.2f}" if abs(value) >= 100 else f"{value:.3g}"


class OpenDataSearch:
    """Base search hits first, then data hits; a failing data search never hides the web results."""

    def __init__(self, base: SearchProvider, source: OpenDataSource) -> None:
        self.base = base
        self.source = source

    async def search(self, query: str, k: int) -> list[SearchHit]:
        hits = await self.base.search(query, k)
        try:
            data = await self.source.search(query, self.source.config.indicators_per_search)
        except Exception as e:
            self.source.tracer.emit(
                AGENT, "tool.error", tool="search", error=f"{type(e).__name__}: {e}"
            )
            data = []
        return hits + data


class OpenDataFetcher:
    def __init__(self, base: Fetcher, source: OpenDataSource) -> None:
        self.base = base
        self.source = source

    async def fetch(self, url: str) -> Page:
        if not self.source.owns(url):
            return await self.base.fetch(url)
        try:
            return await self.source.fetch(url)
        except Exception as e:
            return Page(url=url, error=f"data fetch failed: {type(e).__name__}: {e}")
