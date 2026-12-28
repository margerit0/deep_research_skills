"""Verify synchronous SDK transport without network or provider selection."""

import asyncio
from contextvars import ContextVar
import json
import ssl
from types import SimpleNamespace
from unittest.mock import Mock

import certifi
import httpx
import pytest
import requests
from tavily import TavilyClient
from tavily.errors import InvalidAPIKeyError, UsageLimitExceededError

from deep_research import call_retries
from deep_research.tavily_transport import synchronous_search_client

_request_context = ContextVar("test_tavily_transport_context", default=None)


@pytest.fixture(autouse=True)
def isolated_proxies(monkeypatch):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
                 "TAVILY_HTTP_PROXY", "TAVILY_HTTPS_PROXY", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)


@pytest.mark.parametrize("base,key", [
    ("https://search-one.invalid", "first-test-key"),
    ("https://search-two.invalid/api/tavily", "second-test-key"),
])
@pytest.mark.parametrize("routing", ["inherited", "all", "explicit", "bypass", "http", "direct"])
def test_search_preserves_route_parameters_and_one_verified_request(monkeypatch, base, key, routing):
    inherited = "socks5://inherited-proxy.invalid:1080"
    explicit = "socks5h://explicit-proxy.invalid:1081"
    if routing != "direct":
        monkeypatch.setenv("ALL_PROXY" if routing == "all" else "HTTPS_PROXY", inherited)
    if routing in {"explicit", "bypass"}:
        monkeypatch.setenv("NO_PROXY", base.split("/")[2])
    if routing == "explicit":
        monkeypatch.setenv("TAVILY_HTTPS_PROXY", explicit)
    if routing == "http":
        monkeypatch.setenv("HTTPS_PROXY", "http://http-proxy.invalid:8080")
    requests_seen, settings = [], []
    original_async = httpx.AsyncClient

    def reply(request):
        requests_seen.append(request)
        assert _request_context.get() == base
        return httpx.Response(200, json={"results": [{"url": "https://source.invalid", "content": "Evidence"}]})

    def async_client(**kwargs):
        settings.append(kwargs.copy())
        kwargs.pop("proxy", None)
        kwargs.update(transport=httpx.MockTransport(reply), trust_env=False)
        return original_async(**kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", async_client)
    response = {"results": [{"url": "https://source.invalid", "content": "Evidence"}]}
    post = Mock(return_value=SimpleNamespace(status_code=200, json=lambda: response))
    monkeypatch.setattr(requests, "post", post)
    client = TavilyClient(api_key=key, api_base_url=base)
    original = (client.base_url, client.api_key, client.proxies)
    selected = synchronous_search_client(client)
    token = _request_context.set(base)
    try:
        result = selected.search("a specific fact", max_results=1, topic="news", include_raw_content=True, timeout=17)
    finally:
        _request_context.reset(token)
    assert result == response
    assert (client.base_url, client.api_key, client.proxies) == original
    if routing in {"bypass", "http", "direct"}:
        assert selected is client
        assert not requests_seen and not settings
        post.assert_called_once()
        call_url, headers, payload = post.call_args.args[0], post.call_args.kwargs["headers"], post.call_args.kwargs["data"]
    else:
        post.assert_not_called()
        assert len(requests_seen) == len(settings) == 1
        assert settings[0]["proxy"] == (explicit if routing == "explicit" else inherited)
        assert settings[0]["verify"] is True
        call_url, headers, payload = str(requests_seen[0].url), requests_seen[0].headers, requests_seen[0].content
    assert call_url == base + "/search"
    assert headers["Authorization"] == f"Bearer {key}"
    assert json.loads(payload) == {
        "query": "a specific fact", "max_results": 1, "topic": "news", "include_raw_content": True,
    }


@pytest.mark.parametrize("failure", [401, 429, 503, "certificate"])
def test_transport_preserves_errors_without_adding_attempts(monkeypatch, failure):
    monkeypatch.setenv("HTTPS_PROXY", "socks5://proxy.invalid:1080")
    attempts = []
    original_async = httpx.AsyncClient

    def reply(request):
        attempts.append(request)
        if failure == "certificate":
            try:
                raise ssl.SSLCertVerificationError("test certificate rejection")
            except ssl.SSLError as cause:
                raise httpx.ConnectError("TLS failed", request=request) from cause
        return httpx.Response(failure, json={"detail": {"error": "rejected"}})

    def async_client(**kwargs):
        assert kwargs["verify"] is True
        kwargs.pop("proxy")
        return original_async(**kwargs, transport=httpx.MockTransport(reply), trust_env=False)

    monkeypatch.setattr(httpx, "AsyncClient", async_client)
    sleep = Mock()
    monkeypatch.setattr(call_retries.time, "sleep", sleep)
    post = Mock()
    monkeypatch.setattr(requests, "post", post)
    client = synchronous_search_client(TavilyClient(api_key="test-key", api_base_url="https://chosen-search.invalid"))
    expected = {401: InvalidAPIKeyError, 429: UsageLimitExceededError,
                503: httpx.HTTPStatusError, "certificate": requests.exceptions.SSLError}[failure]
    with pytest.raises(expected):
        call_retries.retry_read(lambda: client.search("a fact", max_results=1))
    assert len(attempts) == (6 if failure == 503 else 1)
    assert sleep.call_count == (5 if failure == 503 else 0)
    assert all(str(request.url) == "https://chosen-search.invalid/search" for request in attempts)
    assert all(request.headers["Authorization"] == "Bearer test-key" for request in attempts)
    post.assert_not_called()


def test_sync_search_keeps_active_event_loop_context_and_custom_ca(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "socks5://proxy.invalid:1080")
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", certifi.where())
    attempts = []
    original_async = httpx.AsyncClient

    def reply(request):
        attempts.append(request)
        assert _request_context.get() == "accepted input"
        return httpx.Response(200, json={"results": []})

    def async_client(**kwargs):
        verified = kwargs["verify"]
        assert isinstance(verified, ssl.SSLContext)
        assert verified.check_hostname and verified.verify_mode == ssl.CERT_REQUIRED
        kwargs.pop("proxy")
        return original_async(**kwargs, transport=httpx.MockTransport(reply), trust_env=False)

    monkeypatch.setattr(httpx, "AsyncClient", async_client)

    async def run():
        loop = asyncio.get_running_loop()
        token = _request_context.set("accepted input")
        try:
            client = synchronous_search_client(TavilyClient(api_key="test-key"))
            assert client.search("a fact", max_results=1) == {"results": []}
            assert _request_context.get() == "accepted input"
        finally:
            _request_context.reset(token)
        assert asyncio.get_running_loop() is loop

    asyncio.run(run())
    assert len(attempts) == 1
