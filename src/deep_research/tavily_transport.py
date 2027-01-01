"""Keep synchronous Tavily searches reliable through the selected SOCKS proxy.

The SDK's async search uses HTTPX with remote SOCKS name resolution. Reuse that
transport without changing the selected endpoint, credential or retry policy.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
import os
from pathlib import Path
import ssl
from urllib.parse import urlsplit

import httpx
import requests
from requests.utils import get_environ_proxies, select_proxy
from tavily import AsyncTavilyClient


class _SocksTavilySearch:
    def __init__(self, client, proxy):
        self.base_url, self.api_key, self.proxies = client.base_url, client.api_key, client.proxies
        self._client = AsyncTavilyClient(
            api_key=self.api_key, api_base_url=self.base_url, proxies=self.proxies,
        )
        verified = True
        # Preserve requests' explicit CA overrides as well as HTTPX's defaults.
        if bundle := os.getenv("REQUESTS_CA_BUNDLE") or os.getenv("CURL_CA_BUNDLE"):
            directory = Path(bundle).is_dir()
            verified = ssl.create_default_context(
                cafile=None if directory else bundle, capath=bundle if directory else None,
            )
        # Routing is already resolved using requests' precedence. An explicit
        # proxy keeps priority over environment NO_PROXY, including in HTTPX.
        self._client._client_creator = lambda: httpx.AsyncClient(
            headers=client.headers, base_url=self.base_url, proxy=proxy, verify=verified,
        )

    def search(self, *args, **kwargs):
        async def read():
            try:
                return await self._client.search(*args, **kwargs)
            except httpx.ConnectError as exc:
                cause = exc
                while cause is not None:
                    if isinstance(cause, ssl.SSLError):
                        raise requests.exceptions.SSLError("Tavily TLS handshake failed") from None
                    cause = cause.__cause__
                raise

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(read())
        # Sync tools can run on an async node's thread. Preserve that loop and
        # carry its accepted configuration into this bounded helper thread.
        context = copy_context()
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="tavily-search") as executor:
            return executor.submit(context.run, lambda: asyncio.run(read())).result()


def synchronous_search_client(client):
    """Adapt only the actual SOCKS route; leave HTTP and direct clients intact."""
    proxies = {**get_environ_proxies(client.base_url), **(client.proxies or {})}
    proxy = select_proxy(client.base_url, proxies)
    from deep_research.tool_calls_live import comparison_selected
    if comparison_selected() or proxy and urlsplit(proxy).scheme.lower() in {"socks5", "socks5h"}:
        client = _SocksTavilySearch(client, proxy)
    from deep_research.usage_accounting import usage_enabled
    return _MeteredTavilySearch(client) if usage_enabled() else client


def install_comparison_search_dispatch(client):
    """Instrument the SDK's actual HTTPX search, including helper threads."""
    target = getattr(client, "_client", client)
    creator = getattr(target, "_client_creator", None)
    if not callable(creator):
        from deep_research.run_configuration import ConfigurationError
        raise ConfigurationError("comparison_live_search_transport_unavailable")
    if getattr(target, "_atlas_comparison_dispatch", False):
        return
    def create():
        transport = creator()
        if not isinstance(transport, httpx.AsyncClient):
            from deep_research.run_configuration import ConfigurationError
            raise ConfigurationError("comparison_live_search_transport_unavailable")
        from deep_research.usage_accounting import _async_http_dispatch
        hooks = transport.event_hooks.setdefault("request", [])
        if _async_http_dispatch not in hooks:
            hooks.append(_async_http_dispatch)
        return transport
    target._client_creator = create
    target._atlas_comparison_dispatch = True


class _MeteredTavilySearch:
    def __init__(self, client):
        self.client = client

    def __getattr__(self, name):
        return getattr(self.client, name)

    def search(self, *args, **kwargs):
        from deep_research.usage_accounting import request_attempt
        with request_attempt(messages=[args, kwargs], operation="search") as usage:
            from deep_research.tool_calls_live import audit_dispatch, comparison_selected
            from deep_research.usage_accounting import mark_usage_dispatched, require_dispatch_metering
            if comparison_selected():
                install_comparison_search_dispatch(self.client)
                require_dispatch_metering()
            else:
                audit_dispatch(usage)
                mark_usage_dispatched()
            result = self.client.search(*args, **kwargs)
            usage.observe(result)
            return result
