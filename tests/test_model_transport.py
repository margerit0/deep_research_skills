"""Exercise the real ChatOpenAI stream parser and retry boundary with fake HTTP."""

import asyncio
import json

import httpx
import pytest
from unittest.mock import AsyncMock
from openai import PermissionDeniedError
from langchain_openai import ChatOpenAI

from deep_research.model_transport import IncompleteModelStream, streaming_options, ainvoke_with_stream_retry, invoke_with_stream_retry


@pytest.mark.parametrize("mode,expected_calls", [("recover", 4), ("exhaust", 4), ("forbidden", 1)])
def test_grok_retries_transient_reads_and_discards_incomplete_output(monkeypatch, mode, expected_calls):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setattr("deep_research.model_transport.wait_exponential_jitter", lambda **_: lambda _: 0)
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        if mode == "forbidden":
            return httpx.Response(403, json={"error": {"message": "blocked"}})
        if len(requests) == 1:
            raise httpx.ReadTimeout("no response", request=request)
        if len(requests) == 2:
            return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, text=": heartbeat\n\n")
        complete = mode == "recover" and len(requests) == 4
        body = event({"role": "assistant", "content": "complete" if complete else "discard me"})
        if complete:
            body += event({}, "stop") + "data: [DONE]\n\n"
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, text=body)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        model = ChatOpenAI(model="grok-4.7", api_key="test-key", base_url="https://test.invalid/v1",
                           http_client=client, max_retries=0, streaming=True)
        if mode == "recover":
            assert invoke_with_stream_retry(model, "Read the allowed page").content == "complete"
        else:
            with pytest.raises(PermissionDeniedError if mode == "forbidden" else IncompleteModelStream):
                invoke_with_stream_retry(model, "Read the allowed page")

    assert len(requests) == expected_calls and all(item["stream"] is True for item in requests)


TOOL = {"type": "function", "function": {
    "name": "lookup", "description": "Read evidence", "parameters": {
        "type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"],
    },
}}


@pytest.mark.parametrize("status,code,count", [
    (503, "unavailable", 4), (429, "rate_limit", 4), (429, "insufficient_quota", 1),
    (401, "unauthorized", 1), (400, "invalid", 1),
])
def test_research_http_budget(monkeypatch, status, code, count):
    from openai import APIStatusError
    from deep_research.model_config import get_chat_model
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("RESEARCHER_MODEL", "test/model")
    monkeypatch.setenv("RESEARCHER_PROVIDER", "openai")
    monkeypatch.setenv("RESEARCHER_API_KEY", "dummy")
    monkeypatch.setattr("deep_research.model_transport.wait_exponential_jitter", lambda **_: lambda _: 0)
    requests = []
    def handler(request):
        requests.append(request)
        if len(requests) == 4:
            return tool_response()
        return httpx.Response(status, json={"error": {"message": "unavailable", "code": code}})
    model = get_chat_model("RESEARCHER")
    assert model.max_retries == 0
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        monkeypatch.setattr(model.root_client, "_client", client)
        bound = model.bind_tools([TOOL])
        if count == 1:
            with pytest.raises(APIStatusError):
                invoke_with_stream_retry(bound, "read")
        else:
            assert invoke_with_stream_retry(bound, "read").tool_calls[0]["id"] == "call-1"
    assert len(requests) == count
    assert all(r.headers.get("x-stainless-retry-count", "0") == "0" for r in requests)


def event(delta, finish=None):
    return "data: " + json.dumps({
        "id": "test-completion", "object": "chat.completion.chunk", "created": 1,
        "model": "test/model", "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }) + "\n\n"


def tool_response():
    return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, text=(
        event({"role": "assistant", "tool_calls": [{"index": 0, "id": "call-1", "type": "function",
                                                    "function": {"name": "lookup", "arguments": '{"query": "'}}]})
        + event({"tool_calls": [{"index": 0, "function": {"arguments": 'allowed page"}'}}]})
        + event({}, "tool_calls") + "data: [DONE]\n\n"
    ))


def test_sync_bound_tools_return_one_complete_parsed_message(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    requests = []
    def handler(request):
        requests.append(json.loads(request.content))
        return tool_response()
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        model = ChatOpenAI(model="test/model", api_key="test-key", base_url="https://test.invalid/v1", http_client=client, max_retries=0).bind_tools([TOOL])
        response = model.invoke("Read the allowed page", **streaming_options(model))
    assert requests[0]["stream"] is True
    assert response.type == "ai"
    assert response.tool_calls[0]["args"] == {"query": "allowed page"}


def test_async_bound_tools_use_stream_transport(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    requests = []
    def handler(request):
        requests.append(json.loads(request.content))
        return tool_response()
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            model = ChatOpenAI(model="test/model", api_key="test-key", base_url="https://test.invalid/v1", http_async_client=client, max_retries=0).bind_tools([TOOL])
            return await model.ainvoke("Read the allowed page", **streaming_options(model))
    response = asyncio.run(run())
    assert requests[0]["stream"] is True
    assert response.tool_calls[0]["name"] == "lookup"
    assert response.tool_calls[0]["args"] == {"query": "allowed page"}


def test_stream_option_preserves_whole_invoke_retry(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    requests = []
    def handler(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            return httpx.Response(500, json={"error": {"message": "temporary", "type": "server_error"}})
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, text=(
            event({"role": "assistant", "content": "Complete "})
            + event({"content": "finding"}) + event({}, "stop") + "data: [DONE]\n\n"
        ))
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        model = ChatOpenAI(model="test/model", api_key="test-key", base_url="https://test.invalid/v1", http_client=client, max_retries=0).with_retry(stop_after_attempt=2, wait_exponential_jitter=False)
        response = model.invoke("Compress evidence", **streaming_options(model))
    assert len(requests) == 2 and all(item["stream"] is True for item in requests)
    assert response.content == "Complete finding"


def test_other_callables_are_unchanged():
    assert streaming_options(object()) == {}


@pytest.mark.parametrize("mode,expected_requests", [("recover", 2), ("exhaust", 4), ("forbidden", 1)])
def test_interrupted_buffered_tool_response_retries_before_dispatch(monkeypatch, mode, expected_requests):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setattr("deep_research.model_transport.asyncio.sleep", AsyncMock())
    requests = []

    class InterruptedStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield event({"role": "assistant", "tool_calls": [{
                "index": 0, "id": "discard-partial", "type": "function",
                "function": {"name": "lookup", "arguments": '{"query":"unfinished'},
            }]}).encode()
            raise httpx.RemoteProtocolError("response body disconnected")

    def handler(request):
        requests.append(json.loads(request.content))
        if mode == "forbidden":
            return httpx.Response(403, json={"error": {"message": "blocked"}})
        if mode == "exhaust" or len(requests) == 1:
            return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, stream=InterruptedStream())
        return tool_response()

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            model = ChatOpenAI(model="test/model", api_key="test-key", base_url="https://test.invalid/v1",
                               http_async_client=client, max_retries=0).bind_tools([TOOL])
            return await ainvoke_with_stream_retry(model, "Read evidence")

    if mode == "recover":
        response = asyncio.run(run())
        assert response.tool_calls == [{"name": "lookup", "args": {"query": "allowed page"},
                                        "id": "call-1", "type": "tool_call"}]
    else:
        with pytest.raises(PermissionDeniedError if mode == "forbidden" else httpx.RemoteProtocolError):
            asyncio.run(run())
    assert len(requests) == expected_requests


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("complete", [False, True])
def test_c14_complete_bad_json_is_content_only_for_tool_decisions(monkeypatch, asynchronous, complete):
    from deep_research.tool_decision import ToolDecision
    from langchain_core.messages import HumanMessage
    monkeypatch.setattr("deep_research.model_transport.wait_exponential_jitter", lambda **_: lambda _: 0)
    requests = []
    def handler(request):
        requests.append(request)
        body = event({"role": "assistant", "tool_calls": [{"index": 0, "id": "bad", "type": "function",
            "function": {"name": "lookup", "arguments": '{"query": invalid}'}}]})
        if complete:
            body += event({}, "tool_calls") + "data: [DONE]\n\n"
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, text=body)
    messages = [HumanMessage(content="fixed task")]
    async def run_async():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            model = ChatOpenAI(model="test/model", api_key="test", base_url="https://test.invalid/v1",
                               http_async_client=client, max_retries=0).bind_tools([TOOL])
            with ToolDecision("RESEARCHER", "investigation", "fixed", messages):
                return await ainvoke_with_stream_retry(model, messages)
    def run_sync():
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            model = ChatOpenAI(model="test/model", api_key="test", base_url="https://test.invalid/v1",
                               http_client=client, max_retries=0).bind_tools([TOOL])
            with ToolDecision("RESEARCHER", "investigation", "fixed", messages):
                return invoke_with_stream_retry(model, messages)
    if complete:
        result = asyncio.run(run_async()) if asynchronous else run_sync()
        assert result.invalid_tool_calls and not result.tool_calls
    else:
        with pytest.raises(IncompleteModelStream):
            asyncio.run(run_async()) if asynchronous else run_sync()
    assert len(requests) == (1 if complete else 4)
