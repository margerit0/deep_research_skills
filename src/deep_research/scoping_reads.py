"""Cancellable, bounded reads for one proposal. Only the leaf adapter retries."""

import asyncio
import ipaddress
import os
import re
import socket
import time
from urllib.parse import urljoin

import httpx
from tavily import AsyncTavilyClient
from tavily.errors import TimeoutError as TavilyTimeout

from deep_research.call_retries import retry_async_read, transient_read
from deep_research.activity_events import activity_tool
from deep_research.research_requirements import _PageText, _SourceScope, normalized_url
from deep_research.scoping_contract import Source, public_url
from deep_research.run_configuration import selected_tavily_client


def safe_query(text):
    if (
        not text.strip()
        or len(text) > 120
        or re.search(
            r"(?i)[@\r\n\\]|(?:https?://|localhost|\.local\b|\.internal\b|[a-z]:/|"
            r"token|password|api[_ -]?key|secret|bearer|sk-|凭据|密码|密钥|身份证|手机号)|"
            r"\b\d+(?:\.\d+){3}\b|(?:\d[ -]?){7,}|[a-z0-9_-]{32,}|[?&]\w+=|::|(?:[\da-f]{1,4}:){3}",
            text,
        )
    ):
        raise ValueError("Unsafe query")
    return " ".join(text.split())


async def search_once(query, timeout):
    client = selected_tavily_client(
        AsyncTavilyClient(api_base_url=os.getenv("TAVILY_API_URL") or None), asynchronous=True,
    )
    try:
        public_query = safe_query(query)
        from deep_research.usage_accounting import request_attempt
        # The remaining transport timeout changes between attempts of this query.
        with request_attempt(messages=[public_query], operation="search") as usage:
            from deep_research.tool_calls_live import selected, audit_dispatch, comparison_selected
            if comparison_selected():
                from deep_research.tavily_transport import install_comparison_search_dispatch
                from deep_research.usage_accounting import require_dispatch_metering
                install_comparison_search_dispatch(client)
                require_dispatch_metering()
            elif selected():
                from deep_research.usage_accounting import mark_usage_dispatched
                audit_dispatch(usage)
                mark_usage_dispatched()
            data = await client.search(
                public_query, max_results=3, include_raw_content=False, timeout=timeout
            )
            usage.observe(data)
    except TavilyTimeout as exc:
        raise TimeoutError() from exc
    if (
        not isinstance(data, dict)
        or data.get("error")
        or data.get("detail")
        or not isinstance(data.get("results"), list)
    ):
        raise ValueError("Invalid search payload")
    return data["results"][:3]


async def pinned(url):
    """Connect only to a checked public address, retaining TLS hostname verification."""
    target = httpx.URL(public_url(url))
    addresses = await asyncio.get_running_loop().getaddrinfo(
        target.host, target.port or (443 if target.scheme == "https" else 80), type=socket.SOCK_STREAM
    )
    ips = [ipaddress.ip_address(row[4][0]) for row in addresses]
    if not ips or any(not ip.is_global or ip.is_multicast for ip in ips):
        raise ValueError("Unsafe host")
    return target.copy_with(host=str(ips[0])), target


async def read_once(url, scope, remaining):
    current = url
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False) as client:
        for _ in range(6):
            if not scope.permits(current):
                raise ValueError("Redirect outside source scope")
            address, original = await pinned(current)
            async with client.stream(
                "GET",
                address,
                headers={"Host": original.netloc.decode(), "Connection": "close"},
                extensions={"sni_hostname": original.host},
                timeout=min(remaining(), 25),
            ) as response:
                if response.is_redirect and response.headers.get("location"):
                    current = urljoin(current, response.headers["location"])
                    continue
                response.raise_for_status()
                mime = response.headers.get("content-type", "").split(";")[0].lower()
                if mime not in ("text/plain", "text/html", "application/xhtml+xml", "text/markdown"):
                    raise ValueError("Unsupported document")
                data = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=16384):
                    if len(data) + len(chunk) > 1_000_000:
                        raise ValueError("Document too large")
                    data.extend(chunk)
                text = data.decode("utf-8", errors="replace")
                title = original.host
                if "html" in mime:
                    page = _PageText()
                    page.feed(text)
                    text = " ".join("".join(page.parts).split())
                    title = "".join(page.title).strip() or title
                if not text.strip() or re.match(
                    r'(?i)^\s*(?:\{\s*"(?:error|detail)"\s*:|(?:401|403|404|429|5\d\d)\s|'
                    r"access denied|unauthorized|forbidden|internal server error|bad gateway|quota exceeded)",
                    text,
                ):
                    raise ValueError("Empty body")
                return dict(title=title, url=url, content=text)
    raise ValueError("Too many redirects")


class Reads:
    def __init__(self, constraints, emit, clock=time.monotonic):
        self.scope = _SourceScope(constraints)
        self.emit = emit
        self.clock = clock
        self.remaining = 300.0
        self.queries = set()
        self.pages = set()
        self.sources = {}
        self.material = {}
        self.limited = False

    def add(self, item, via):
        url = public_url(item["url"])
        if not self.scope.permits(url):
            raise ValueError("Out of scope")
        existing = next(
            (s for s in self.sources.values() if normalized_url(s.url) == normalized_url(url)), None
        )
        if existing and (via == "user" or existing.via == "read"):
            return existing.id
        text = item["content"].strip()
        if (
            not text
            or item.get("error")
            or re.match(
                r'(?i)^(?:\{\s*"(?:error|detail)"\s*:|(?:401|403|404|429|5\d\d)\s|'
                r"access denied|unauthorized|forbidden|internal server error|bad gateway|quota exceeded)",
                text,
            )
        ):
            raise ValueError("Invalid content")
        if not existing and len(self.sources) >= 32:
            raise ValueError("Source limit")
        key = (
            existing.id
            if existing
            else next(f"s{i}" for i in range(1, 33) if f"s{i}" not in self.sources)
        )
        source = Source(id=key, title=item["title"].strip()[:500], url=url, via=via)
        self.sources[key] = source
        self.material[key] = text[:4000]
        if via != "user":
            self.emit("read" if via == "read" else "hit", url=url)
        return key

    async def perform(self, read, operation="tool_call"):
        if self.remaining <= 0:
            self.limited = True
            return None
        started = self.clock()
        deadline = started + self.remaining
        attempts = 0

        def left():
            now = deadline - self.clock()
            if now <= 0:
                raise TimeoutError()
            return now

        async def attempt():
            nonlocal attempts
            left()
            attempts += 1
            return await read(left)

        try:
            with activity_tool(operation):
                async with asyncio.timeout(self.remaining):
                    result = await retry_async_read(attempt)
                    left()
                    self.emit("completed", attempts=attempts)
                    return result
        except Exception as exc:
            self.limited = True
            reason = (
                "deadline"
                if self.clock() >= deadline
                else "transient"
                if transient_read(exc)
                else "unavailable"
            )
            self.emit("limited", attempts=attempts, reason=reason)
            return None
        finally:
            self.remaining = max(0, deadline - self.clock())

    async def collect(self, queries, ids):
        for query in queries:
            if len(self.queries) >= 4 or self.scope.allowed is not None or not self.remaining:
                break
            query = safe_query(query)
            if query.casefold() in self.queries:
                continue
            self.queries.add(query.casefold())
            self.emit("query", query=query)
            items = await self.perform(lambda left, query=query: search_once(query, left()), "search")
            for item in (items or [])[:3]:
                try:
                    self.add(item, "search")
                except (ValueError, KeyError, TypeError, AttributeError):
                    self.limited = True
        for key in ids:
            if len(self.pages) >= 2 or not self.remaining:
                break
            url = self.sources[key].url
            if url in self.pages:
                continue
            self.pages.add(url)
            item = await self.perform(lambda left, url=url: read_once(url, self.scope, left), "read_page")
            if item:
                self.add(item, "read")

    def evidence(self):
        """Reserve room for each source within the shared excerpt limit."""
        remaining = 16000
        rows = []
        sources = sorted(self.sources.values(), key=lambda s: s.via != "read")
        for index, source in enumerate(sources):
            # Leave space for later disambiguation hits even after long first-round excerpts.
            limit = min(4000, remaining // (len(sources) - index))
            content = self.material.get(source.id, "")[:limit]
            rows.append({**source.model_dump(), "content": content})
            remaining -= len(content)
        return rows
