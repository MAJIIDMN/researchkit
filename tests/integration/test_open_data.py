"""Researchers buying open data per call: x402 paywall, capped wallet, citations, cost accounting."""

import json

import pytest

pytest.importorskip("mcpkit.payments.wallet")

from researchkit.config import OpenDataConfig, Settings, load_config
from researchkit.core.schemas import Page
from researchkit.core.trace import MemorySink, Tracer
from researchkit.runtime import build_context, run_question
from researchkit.tools.opendata import OpenDataFetcher, OpenDataSource, format_value, render_series

pytestmark = pytest.mark.anyio

DATA = "https://data.marrow-isle.example/indicator"
QUESTION = "How did the population change after the cod fishery collapsed?"


def fixture_source(**overrides) -> tuple[OpenDataSource, MemorySink]:
    sink = MemorySink()
    params = {"server": "fixture", "default_countries": ["MRW"], "url_base": DATA, **overrides}
    config = OpenDataConfig(**params)
    return OpenDataSource(config, Settings(_env_file=None), Tracer("t", [sink])), sink


async def test_multi_data_system_buys_data_and_reports_its_cost(tmp_path):
    cfg = load_config("configs/systems/multi_data.yaml", [f"runs_dir={tmp_path}"])
    result = await run_question(QUESTION, build_context(cfg, run_id="t"))
    assert result.errors == []
    assert result.report.invalid_citations == []
    assert result.data_purchases >= 1
    assert result.data_cost_usd == pytest.approx(0.001 * result.data_purchases)
    assert any(s.startswith(DATA) for s in result.sources)
    saved = json.loads((tmp_path / "t" / "trace.jsonl").read_text().splitlines()[-1])
    assert saved["event"] == "open_data.close"


async def test_search_adds_data_hits_and_fetch_renders_paid_rows():
    source, sink = fixture_source()
    async with source:
        hits = await source.search("population of the island", 2)
        page = await source.fetch(hits[0].url)
    assert hits[0].url == f"{DATA}/MRW.POP?locations=MRW"
    assert "Marrow Isle: Population, total was 12,500 in 1990." in page.text
    assert source.purchases == 1 and source.spent_usd == pytest.approx(0.001)
    assert any(e.event == "tool.pay" for e in sink.events)


async def test_report_cap_refuses_the_second_purchase_without_failing():
    source, sink = fixture_source(max_usd_per_report=0.001)
    async with source:
        first = await source.fetch(f"{DATA}/MRW.POP?locations=MRW")
        second = await source.fetch(f"{DATA}/MRW.KELP?locations=MRW")
    assert first.error is None
    assert second.error and "total cap" in second.error
    assert source.purchases == 1
    assert any(e.event == "tool.pay_refused" for e in sink.events)


async def test_failed_data_call_is_not_charged():
    source, _ = fixture_source()
    async with source:
        page = await source.fetch(f"{DATA}/MRW.NOPE?locations=MRW")
    assert page.error and "Unknown indicator" in page.error
    assert source.purchases == 0


async def test_fetcher_sends_other_urls_to_the_base_fetcher():
    class Base:
        async def fetch(self, url: str) -> Page:
            return Page(url=url, text="web page")

    source, _ = fixture_source()
    async with source:
        page = await OpenDataFetcher(Base(), source).fetch("https://marrow-isle.example/economy")
    assert page.text == "web page" and source.purchases == 0


async def test_country_names_in_the_query_win_over_the_default():
    source, _ = fixture_source(default_countries=["XYZ"])
    async with source:
        assert await source.countries_in("tern pairs on Marrow Isle") == ["MRW"]
        assert await source.countries_in("tern pairs") == ["XYZ"]


@pytest.mark.parametrize(
    ("overrides", "message"),
    [({}, "payees"), ({"payees": ["0x" + "11" * 20]}, "DATA_WALLET_KEY")],
)
async def test_remote_server_needs_payees_and_a_wallet_key(overrides, message):
    config = OpenDataConfig(server="http://127.0.0.1:9/mcp", **overrides)
    source = OpenDataSource(config, Settings(_env_file=None), Tracer("t", [MemorySink()]))
    with pytest.raises(RuntimeError, match=message):
        await source.__aenter__()


def test_render_series_and_number_format():
    data = {
        "indicator_name": "Wet kelp production",
        "rows": [
            {"country": "Marrow Isle", "year": 2020, "value": None},
            {"country": "Marrow Isle", "year": 2025, "value": 18000.0},
        ],
        "attribution": "Office",
        "license": "CC BY 4.0",
    }
    assert render_series(data) == (
        "Marrow Isle: Wet kelp production was 18,000 in 2025.\n\nSource: Office. License: CC BY 4.0."
    )
    assert [format_value(v) for v in (11.0, 3.14159, 4925.456)] == ["11", "3.14", "4,925.46"]
