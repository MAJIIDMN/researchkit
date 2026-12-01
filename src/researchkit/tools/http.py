"""Fetches arbitrary web pages for researchers, guarded against SSRF and oversized responses.

Every hop (including redirects) must be http(s) and resolve only to public addresses. The check runs
before the request, so DNS rebinding between check and connect is not covered; run live fetches from a
network without access to internal services if that matters.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from typing import Any
from urllib.parse import urljoin, urlsplit

from pydantic import BaseModel, ConfigDict, Field

from researchkit.core.registry import FETCHERS
from researchkit.core.schemas import Page
from researchkit.tools.cache import JsonCache


class UnsafeURL(ValueError):
    pass


def is_public_address(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


async def check_url(url: str, resolve=None) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise UnsafeURL(f"scheme not allowed: {parts.scheme or '(none)'}")
    if not parts.hostname:
        raise UnsafeURL("url has no host")
    if parts.username or parts.password:
        raise UnsafeURL("credentials in url")
    host = parts.hostname
    try:
        addresses = [host] if _is_ip(host) else await (resolve or _resolve)(host)
    except OSError as e:
        raise UnsafeURL(f"cannot resolve {host}: {e}") from e
    if not addresses:
        raise UnsafeURL(f"{host} did not resolve")
    blocked = [a for a in addresses if not is_public_address(a)]
    if blocked:
        raise UnsafeURL(f"{host} resolves to non-public address {blocked[0]}")


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


async def _resolve(host: str) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return sorted({info[4][0] for info in infos})


def extract_text(body: bytes, content_type: str, url: str) -> tuple[str, str]:
    """Returns (title, text). HTML goes through trafilatura; plain text is decoded as is."""
    if content_type.startswith("text/plain"):
        return "", body.decode("utf-8", errors="replace")
    import trafilatura

    html = body.decode("utf-8", errors="replace")
    text = trafilatura.extract(
        html, url=url, include_comments=False, include_tables=True, favor_precision=True
    )
    meta = trafilatura.extract_metadata(html, default_url=url)
    return (meta.title or "") if meta else "", text or ""


class HttpFetcherParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    timeout_s: float = 20
    max_bytes: int = Field(
        3_000_000, description="Larger bodies are cut off, not loaded into memory."
    )
    max_redirects: int = 5
    user_agent: str = "researchkit/0.1 (+https://github.com/MAJIIDMN/multi-agent-research-team)"
    cache_dir: str | None = ".cache/pages"


class HttpFetcher:
    """Never raises for network or content problems: returns `Page(error=...)`."""

    def __init__(self, params: HttpFetcherParams, client: Any = None, resolve=None) -> None:
        self.params = params
        self._resolve = resolve
        if client is None:
            import httpx2

            client = httpx2.AsyncClient(
                timeout=params.timeout_s,
                follow_redirects=False,
                headers={"User-Agent": params.user_agent},
            )
        self._client = client
        self._cache = JsonCache(params.cache_dir)

    async def fetch(self, url: str) -> Page:
        cached = self._cache.get(url)
        if cached is not None:
            return Page.model_validate(cached)
        try:
            # httpx timeouts apply per read; this bounds a server that drips bytes slowly.
            async with asyncio.timeout(self.params.timeout_s):
                page = await self._fetch(url)
        except TimeoutError:
            return Page(url=url, error=f"timed out after {self.params.timeout_s}s")
        except UnsafeURL as e:
            return Page(url=url, error=f"blocked: {e}")
        except Exception as e:
            return Page(url=url, error=f"{type(e).__name__}: {e}")
        if page.error is None:
            self._cache.set(url, page.model_dump())
        return page

    async def _fetch(self, url: str) -> Page:
        current = url
        for _ in range(self.params.max_redirects + 1):
            await check_url(current, self._resolve)
            async with self._client.stream("GET", current) as response:
                if response.status_code in (301, 302, 303, 307, 308):
                    location = response.headers.get("location")
                    if not location:
                        return Page(
                            url=url, error=f"redirect without location ({response.status_code})"
                        )
                    current = urljoin(current, location)
                    continue
                if response.status_code >= 400:
                    return Page(url=url, error=f"HTTP {response.status_code}")
                content_type = response.headers.get("content-type", "").lower()
                if not content_type.startswith(("text/html", "application/xhtml", "text/plain")):
                    return Page(
                        url=url, error=f"unsupported content type: {content_type or 'unknown'}"
                    )
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) >= self.params.max_bytes:
                        break
            title, text = await asyncio.to_thread(
                extract_text, bytes(body[: self.params.max_bytes]), content_type, current
            )
            if not text.strip():
                return Page(url=url, title=title, error="no extractable text")
            return Page(url=url, title=title, text=text)
        return Page(url=url, error=f"more than {self.params.max_redirects} redirects")


@FETCHERS.register("http", params=HttpFetcherParams)
def _http(params: HttpFetcherParams, **_: Any) -> HttpFetcher:
    return HttpFetcher(params)
