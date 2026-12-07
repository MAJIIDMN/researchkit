"""Offline stand-in for a paid mcp-open-data server, with data about the fictional Marrow Isle.

It exposes the three World Bank tools `OpenDataSource` uses, with the same names and result shapes,
over numbers taken from the fixture corpus in `data/fixtures`, so offline reports stay consistent.
The real x402 paywall wraps it, with the local facilitator: signatures, amounts and nonces are
checked, and nothing settles on a chain. Used by tests, CI and the `multi_data` offline system.
"""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server import MCPServer
from mcpkit.config import ServerConfig
from mcpkit.errors import InputError
from mcpkit.payments.config import PaymentsConfig
from mcpkit.registry import TOOLSETS
from mcpkit.server import READ_ONLY, ToolContext, build_server
from pydantic import BaseModel, Field

from researchkit.core.text import content_tokens

FIXTURE_PAYEE = "0x000000000000000000000000000000000000dEaD"
FIXTURE_PRICE = "$0.001"
LICENSE = "Fictional fixture data for tests"
ATTRIBUTION = "Marrow Isle Statistics Office (fictional)"
COUNTRY = ("MRW", "Marrow Isle")

# indicator id -> (name, unit, {year: value}); every value appears in data/fixtures.
SERIES: dict[str, tuple[str, str, dict[int, float]]] = {
    "MRW.UNEMP": ("Unemployment rate", "% of labour force", {2010: 11, 2025: 4}),
    "MRW.POP": ("Population, total", "people", {1990: 12500, 2005: 9100, 2025: 9800}),
    "MRW.KELP": ("Wet kelp production", "tonnes", {2025: 18000}),
    "MRW.TERN": ("Marrow tern breeding pairs", "pairs", {2025: 3200}),
    "MRW.VISIT": ("Visitor arrivals", "visitors", {2025: 41000}),
    "MRW.TIDAL": ("Electricity from tidal power", "% of supply", {2025: 70}),
}


class Indicator(BaseModel):
    id: str
    name: str
    unit: str


class IndicatorSearch(BaseModel):
    query: str
    indicators: list[Indicator]


class CountryRow(BaseModel):
    iso3: str
    name: str


class CountryList(BaseModel):
    countries: list[CountryRow]


class Row(BaseModel):
    country_iso3: str
    country: str
    year: int
    value: float | None


class IndicatorData(BaseModel):
    indicator_id: str
    indicator_name: str
    rows: list[Row]
    countries_without_data: list[str]
    license: str = LICENSE
    attribution: str = ATTRIBUTION


class MarrowDataToolSet:
    name = "marrow_data"
    hosts: frozenset[str] = frozenset()

    def register(self, server: MCPServer, ctx: ToolContext) -> None:
        async def wb_search_indicators(
            query: Annotated[str, Field(min_length=2, max_length=100)],
            limit: Annotated[int, Field(ge=1, le=50)] = 10,
        ) -> IndicatorSearch:
            """Find indicator ids by keyword."""
            words = set(content_tokens(query))
            scored = sorted(
                (
                    (len(words & set(content_tokens(f"{name} {unit} {iid}"))), iid)
                    for iid, (name, unit, _) in SERIES.items()
                ),
                key=lambda s: (-s[0], s[1]),
            )
            hits = [
                Indicator(id=i, name=SERIES[i][0], unit=SERIES[i][1])
                for score, i in scored
                if score
            ]
            if not hits:
                raise InputError(f"No indicators match {query!r}.")
            return IndicatorSearch(query=query, indicators=hits[:limit])

        async def wb_list_countries(limit: Annotated[int, Field(ge=1, le=300)] = 50) -> CountryList:
            """List countries with ISO3 codes."""
            return CountryList(countries=[CountryRow(iso3=COUNTRY[0], name=COUNTRY[1])][:limit])

        async def wb_get_indicator_data(
            indicator_id: Annotated[str, Field(min_length=2, max_length=60)],
            countries: Annotated[list[str], Field(min_length=1, max_length=20)],
            most_recent: Annotated[int | None, Field(ge=1, le=60)] = None,
        ) -> IndicatorData:
            """Yearly values of one indicator for the given countries."""
            if indicator_id not in SERIES:
                raise InputError(f"Unknown indicator {indicator_id!r}; use wb_search_indicators.")
            name, _, values = SERIES[indicator_id]
            wanted = {c.upper() for c in countries}
            unknown = sorted(wanted - {COUNTRY[0]})
            if unknown and len(unknown) == len(wanted):
                raise InputError(f"Unknown country codes: {', '.join(unknown)}.")
            years = sorted(values, reverse=True)[: most_recent or len(values)]
            rows = [
                Row(country_iso3=COUNTRY[0], country=COUNTRY[1], year=y, value=values[y])
                for y in years
            ]
            return IndicatorData(
                indicator_id=indicator_id,
                indicator_name=name,
                rows=rows,
                countries_without_data=unknown,
            )

        for tool in (wb_search_indicators, wb_list_countries, wb_get_indicator_data):
            server.add_tool(tool, annotations=READ_ONLY)


@TOOLSETS.register("marrow_data")
def _marrow(_params: Any = None) -> MarrowDataToolSet:
    return MarrowDataToolSet()


def build_fixture_server() -> MCPServer:
    config = ServerConfig(
        name="marrow-open-data",
        toolsets=[{"impl": "marrow_data"}],
        payments=PaymentsConfig(
            facilitator="local",
            pay_to=FIXTURE_PAYEE,
            prices={"wb_get_indicator_data": FIXTURE_PRICE},
        ),
    )
    server, _ = build_server(config)
    return server
