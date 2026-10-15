"""Polite HTTP (SPEC §2.4): one request at a time per host, 10 in total, an honest User-Agent, one
retry with backoff, redirects followed by hand (max 10) so every hop is recorded."""
import asyncio
import json
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from .config import Config


@dataclass
class FetchResult:
    url: str
    final_url: str
    status: int | None = None
    chain: list[tuple[str, int]] = field(default_factory=list)  # (url, status) per hop
    body: str = ""
    content_type: str = ""
    error: str | None = None
    error_kind: str | None = None  # dns | connect | tls | timeout | redirects | other


def classify_error(e: Exception) -> tuple[str, str]:
    text = f"{type(e).__name__}: {e}"
    low = text.lower()
    if isinstance(e, httpx.TimeoutException):
        return "timeout", text
    if isinstance(e, httpx.ConnectError):
        if any(s in low for s in ("ssl", "certificate", "tls", "handshake")):
            return "tls", text
        if any(s in low for s in ("nodename nor servname", "name or service not known", "getaddrinfo",
                                  "name resolution", "no address associated")):
            return "dns", text
        return "connect", text
    if isinstance(e, (httpx.RemoteProtocolError, httpx.ReadError)):
        return "connect", text
    return "other", text


class PoliteClient:
    def __init__(self, cfg: Config):
        h = cfg.raw["http"]
        self.user_agent = h["user_agent"]
        self.max_redirects = int(h.get("max_redirects", 10))
        self.retries = int(h.get("retries", 1))
        self.total = asyncio.Semaphore(int(h.get("total_concurrency", 10)))
        per_host = int(h.get("per_host_concurrency", 1))
        self.hosts: dict[str, asyncio.Semaphore] = defaultdict(lambda: asyncio.Semaphore(per_host))
        self.requests_made = 0
        self.client = httpx.AsyncClient(
            follow_redirects=False,
            timeout=httpx.Timeout(connect=float(h["connect_timeout_s"]), read=float(h["read_timeout_s"]),
                                  write=20.0, pool=120.0),
            headers={"User-Agent": self.user_agent,
                     "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
                     "Accept-Language": "en-US,en;q=0.9"},
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )

    async def aclose(self) -> None:
        await self.client.aclose()

    async def __aenter__(self) -> "PoliteClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def _once(self, method: str, url: str, max_bytes: int, **kw: Any) -> tuple[int, dict[str, str], bytes]:
        host = urlparse(url).hostname or ""
        async with self.total, self.hosts[host]:
            self.requests_made += 1
            req = self.client.build_request(method, url, **kw)
            resp = await self.client.send(req, stream=True)
            try:
                chunks, size = [], 0
                async for chunk in resp.aiter_bytes():
                    chunks.append(chunk)
                    size += len(chunk)
                    if size >= max_bytes:
                        break
                return resp.status_code, dict(resp.headers), b"".join(chunks)[:max_bytes]
            finally:
                await resp.aclose()

    async def request(self, method: str, url: str, max_bytes: int = 2_000_000, **kw: Any) -> tuple[int, dict[str, str], bytes]:
        """One request with one retry (backoff) on network errors, 429 and 5xx. Raises on final failure."""
        last_exc: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                status, headers, body = await self._once(method, url, max_bytes, **kw)
            except httpx.HTTPError as e:
                last_exc = e
                if classify_error(e)[0] == "dns" or attempt == self.retries:
                    raise
            else:
                if (status == 429 or status >= 500) and attempt < self.retries:
                    last_exc = None
                else:
                    return status, headers, body
            await asyncio.sleep(2.0 * (attempt + 1))
        assert last_exc is not None
        raise last_exc

    async def fetch_page(self, url: str, max_bytes: int = 600_000) -> FetchResult:
        result = FetchResult(url=url, final_url=url)
        current = url
        for _ in range(self.max_redirects + 1):
            try:
                status, headers, body = await self.request("GET", current, max_bytes=max_bytes)
            except Exception as e:  # noqa: BLE001 - every failure becomes a verdict
                result.error_kind, result.error = classify_error(e)
                result.final_url = current
                return result
            result.chain.append((current, status))
            if status in (301, 302, 303, 307, 308) and headers.get("location"):
                current = urljoin(current, headers["location"])
                continue
            result.status, result.final_url = status, current
            result.content_type = headers.get("content-type", "")
            result.body = body.decode("utf-8", errors="replace")
            return result
        result.final_url, result.error_kind, result.error = current, "redirects", f"More than {self.max_redirects} redirects"
        return result

    async def get_json(self, url: str, max_bytes: int = 30_000_000) -> tuple[int, Any]:
        """GET JSON, following redirects (APIs move: Workable's now redirects to apply.workable.com)."""
        for _ in range(self.max_redirects + 1):
            status, headers, body = await self.request("GET", url, max_bytes=max_bytes,
                                                       headers={"Accept": "application/json"})
            if status in (301, 302, 303, 307, 308) and headers.get("location"):
                url = urljoin(url, headers["location"])
                continue
            return status, _json(body)
        return status, None

    async def post_json(self, url: str, payload: Any, headers: dict[str, str] | None = None) -> tuple[int, Any]:
        status, _, body = await self.request(
            "POST", url, json=payload, headers={"Accept": "application/json", **(headers or {})})
        return status, _json(body)


def _json(body: bytes) -> Any:
    try:
        return json.loads(body)
    except ValueError:
        return None
