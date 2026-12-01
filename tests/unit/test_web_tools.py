import httpx2
import pytest

from researchkit.tools.http import (
    HttpFetcher,
    HttpFetcherParams,
    UnsafeURL,
    check_url,
    is_public_address,
)
from researchkit.tools.tavily import TavilyParams, TavilySearch

pytestmark = pytest.mark.anyio

HTML = b"""<html><head><title>Kelp report</title></head><body><nav>Menu Home About</nav>
<article><h1>Kelp report</h1><p>Kelp farms on the east coast produced 18,000 tonnes of wet kelp in 2025,
most of it sold to processors on the mainland.</p><p>The cooperative sets a shared harvest schedule for
all of its forty-six member farms every spring.</p></article></body></html>"""


@pytest.mark.parametrize(
    "address, public",
    [
        ("8.8.8.8", True),
        ("127.0.0.1", False),
        ("10.1.2.3", False),
        ("169.254.169.254", False),
        ("192.168.0.1", False),
        ("::1", False),
        ("::ffff:127.0.0.1", False),
        ("224.0.0.1", False),
    ],
)
def test_is_public_address(address, public):
    assert is_public_address(address) is public


async def _public(host):
    return ["93.184.215.14"]


async def _private(host):
    return ["10.0.0.5"]


@pytest.mark.parametrize(
    "url",
    ["file:///etc/passwd", "ftp://x.example/a", "http://user:pw@x.example/", "http://127.0.0.1/"],
)
async def test_check_url_rejects_unsafe_urls(url):
    with pytest.raises(UnsafeURL):
        await check_url(url, _public)


async def test_check_url_rejects_hosts_resolving_to_private_ranges():
    with pytest.raises(UnsafeURL, match="non-public"):
        await check_url("https://internal.example/", _private)


def _fetcher(handler, resolve=_public, **params):
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    return HttpFetcher(HttpFetcherParams(cache_dir=None, **params), client=client, resolve=resolve)


async def test_fetch_extracts_article_text():
    page = await _fetcher(
        lambda r: httpx2.Response(200, content=HTML, headers={"content-type": "text/html"})
    ).fetch("https://news.example/kelp")
    assert page.error is None
    assert "18,000 tonnes" in page.text and "Menu Home" not in page.text


async def test_redirect_to_private_host_is_blocked():
    async def resolve(host):
        return ["10.0.0.1"] if host == "evil.example" else ["93.184.215.14"]

    def handler(request):
        return httpx2.Response(302, headers={"location": "http://evil.example/admin"})

    page = await _fetcher(handler, resolve=resolve).fetch("https://ok.example/")
    assert page.error and page.error.startswith("blocked")


async def test_non_text_content_and_http_errors_become_page_errors():
    pdf = _fetcher(
        lambda r: httpx2.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"})
    )
    assert "unsupported content type" in (await pdf.fetch("https://x.example/a.pdf")).error
    missing = _fetcher(lambda r: httpx2.Response(404))
    assert (await missing.fetch("https://x.example/gone")).error == "HTTP 404"


async def test_body_is_capped_at_max_bytes():
    big = b"word " * 50_000
    page = await _fetcher(
        lambda r: httpx2.Response(200, content=big, headers={"content-type": "text/plain"}),
        max_bytes=1000,
    ).fetch("https://x.example/big")
    assert len(page.text) == 1000


async def test_redirect_loop_stops():
    page = await _fetcher(
        lambda r: httpx2.Response(301, headers={"location": "/again"}), max_redirects=2
    ).fetch("https://x.example/")
    assert "redirects" in page.error


class _FakeTavily:
    def __init__(self):
        self.calls = []

    async def search(self, query, **kwargs):
        self.calls.append((query, kwargs))
        return {
            "results": [
                {"url": "https://a.example", "title": "A", "content": "snippet", "score": 0.9},
                {"url": "javascript:alert(1)", "title": "bad"},
            ]
        }


async def test_tavily_maps_results_drops_non_http_and_caches(tmp_path):
    fake = _FakeTavily()
    search = TavilySearch(TavilyParams(cache_dir=str(tmp_path)), client=fake)
    hits = await search.search("kelp", 5)
    assert [h.url for h in hits] == ["https://a.example"]
    assert fake.calls[0][1]["search_depth"] == "basic" and fake.calls[0][1]["max_results"] == 5
    await search.search("kelp", 5)
    assert len(fake.calls) == 1


def test_tavily_without_key_fails_clearly():
    with pytest.raises(ValueError, match="TAVILY_API_KEY"):
        TavilySearch(TavilyParams(cache_dir=None))


async def test_slow_server_hits_the_total_deadline():
    import asyncio

    class Drip(httpx2.AsyncByteStream):
        async def __aiter__(self):
            while True:
                await asyncio.sleep(0.05)
                yield b"x"

    page = await _fetcher(
        lambda r: httpx2.Response(200, stream=Drip(), headers={"content-type": "text/plain"}),
        timeout_s=0.3,
    ).fetch("https://slow.example/")
    assert page.error and "timed out" in page.error
