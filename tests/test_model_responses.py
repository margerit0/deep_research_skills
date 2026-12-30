"""Responses wire routing, structured output and shared request limits."""

import asyncio
import json
from unittest.mock import Mock

import httpx
import pytest
from pydantic import BaseModel, ConfigDict

from deep_research.model_config import init_configured_chat_model
from deep_research.model_transport import invoke_with_stream_retry
from deep_research.responses_compat import AsyncResponsesClient, ResponsesClient
from deep_research.structured_output_fallback import (
    extract_message_text, invoke_with_raw_http_json_fallback, invoke_with_validated_output,
)


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    answer: str


def response(text="ok", *, output=None):
    return {"id": "resp_fixture", "object": "response", "created_at": 1,
        "model": "deepseek-v4.1-flash-1017", "status": "completed", "error": None,
        "incomplete_details": None, "parallel_tool_calls": True, "tools": [], "tool_choice": "auto",
        "output": output if output is not None else [{"type": "message", "id": "msg_fixture",
            "role": "assistant", "status": "completed", "content": [{"type": "output_text",
                "text": text, "annotations": []}]}],
        "usage": {"input_tokens": 2, "output_tokens": 3, "total_tokens": 5,
            "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}}}


def configured(client, model="deepseek-v4.1-flash-1017", **kwargs):
    return init_configured_chat_model(model=model, model_provider="openai-responses",
        api_key="fixture-key", base_url="https://responses.invalid/v1", http_client=client, max_retries=0, **kwargs)


@pytest.mark.parametrize("mode", ["text", "native", "json", "raw_json", "tool"])
@pytest.mark.parametrize("effort", [None, "xhigh"])
def test_selected_responses_protocol_for_text_schema_and_tools(monkeypatch, mode, effort):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    sent = []
    def handle(request):
        assert request.url.path == "/v1/responses"
        payload = json.loads(request.content)
        assert "input" in payload and "messages" not in payload
        assert "reasoning_effort" not in payload
        assert payload.get("reasoning") == ({"effort": effort} if effort else None)
        sent.append(payload)
        if mode == "native":
            assert payload["text"]["format"]["type"] == "json_schema"
        if mode in {"json", "raw_json"}:
            assert payload["text"]["format"]["type"] == "json_object"
        if mode == "tool":
            assert payload["tools"][0]["name"] == "lookup"
            assert "function" not in payload["tools"][0]
            body = response(output=[{"type": "function_call", "id": "fc_fixture",
                "call_id": "call_fixture", "name": "lookup", "arguments": '{"query":"Orca"}', "status": "completed"}])
        else:
            body = response("ok" if mode == "text" else '{"answer":"ok"}')
        return httpx.Response(200, json=body)
    with ResponsesClient(transport=httpx.MockTransport(handle)) as client:
        model = configured(client, reasoning_effort=effort)
        if mode == "text":
            assert extract_message_text(model.invoke("question")) == "ok"
        elif mode == "tool":
            tool = {"type": "function", "function": {"name": "lookup", "description": "lookup",
                "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}}
            result = model.bind_tools([tool]).invoke("question")
            assert result.tool_calls[0]["name"] == "lookup" and result.tool_calls[0]["args"] == {"query": "Orca"}
        elif mode == "raw_json":
            assert invoke_with_raw_http_json_fallback(model, Answer, "question").answer == "ok"
        else:
            options = {"strategy": "json_object"} if mode == "json" else {}
            assert invoke_with_validated_output(model, Answer, "question", **options).answer == "ok"
    assert len(sent) == 1


def test_responses_schema_fallback_shares_six_requests(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setattr("deep_research.structured_output_fallback.time.sleep", Mock())
    sent = []
    def handle(request):
        assert request.url.path == "/v1/responses"
        payload = json.loads(request.content)
        assert payload["reasoning"] == {"effort": "xhigh"}
        sent.append(payload)
        if len(sent) <= 4:
            raise httpx.ReadTimeout("timeout", request=request)
        if len(sent) == 5:
            return httpx.Response(400, json={"error": {"message": "unsupported schema", "type": "invalid_request_error", "code": None}})
        assert payload["text"]["format"]["type"] == "json_object"
        return httpx.Response(200, json=response('{"answer":"ok"}'))
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        assert invoke_with_validated_output(configured(client, reasoning_effort="xhigh"), Answer, "question").answer == "ok"
    assert len(sent) == 6


@pytest.mark.parametrize("name, mode, reasoning", [
    ("deepseek-v4.1-flash-1017", "text", None),
    ("x-ai/Grok-4.7", "text", {"effort": "xhigh"}),
    ("x-ai/Grok-4.7", "json_schema", {"effort": "xhigh"}),
    ("x-ai/Grok-4.7", "json_object", {"effort": "xhigh"}),
    ("x-ai/Grok-4.7", "fallback", {"effort": "xhigh"}),
])
def test_responses_buffered_stream_keeps_text_and_completed_status(monkeypatch, name, mode, reasoning):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    sent = []
    text = "ok" if mode == "text" else '{"answer":"ok"}'
    def handle(request):
        assert request.url.path == "/v1/responses"
        payload = json.loads(request.content)
        assert payload["stream"] is True
        sent.append(payload)
        if mode == "fallback" and len(sent) == 1:
            return httpx.Response(400, json={"error": {"message": "unsupported schema"}})
        completed = {**response(text), "model": name, "text": payload.get("text")}
        events = [
            {"type": "response.output_item.added", "output_index": 0, "item": {**completed["output"][0], "content": []}},
            {"type": "response.output_text.delta", "item_id": "msg_fixture", "output_index": 0, "content_index": 0, "delta": text, "logprobs": []},
            {"type": "response.output_item.done", "output_index": 0, "item": completed["output"][0]},
            {"type": "response.completed", "response": completed},
        ]
        body = "".join("data: " + json.dumps({**e, "sequence_number": i}) + "\n\n" for i, e in enumerate(events))
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=body)
    with ResponsesClient(transport=httpx.MockTransport(handle)) as client:
        model = configured(client, model=name)
        if mode == "text":
            result = invoke_with_stream_retry(model, "question")
            assert extract_message_text(result) == "ok"
            assert result.response_metadata["status"] == "completed"
        else:
            options = {"strategy": "json_object"} if mode == "json_object" else {}
            assert invoke_with_validated_output(model, Answer, "question", **options).answer == "ok"
            formats = ["json_schema", "json_object"] if mode == "fallback" else [mode]
            assert [p["text"]["format"]["type"] for p in sent] == formats
    assert len(sent) == (2 if mode == "fallback" else 1)
    assert all("reasoning_effort" not in p and p.get("reasoning") == reasoning for p in sent)


def compression_stream(summary, text="valid note", *, text_first=False):
    final = response(text)
    delta = {"type": "response.output_text.delta", "item_id": "msg_fixture", "output_index": 1,
             "content_index": 0, "delta": text, "logprobs": []}
    events = [{"type": "response.reasoning_summary_text.delta", "item_id": "rs_fixture",
               "output_index": 0, "summary_index": 0, "delta": summary[i:i+173]}
              for i in range(0, len(summary), 173)]
    events.insert(0 if text_first else len(events), delta)
    events.append({"type": "response.completed", "response": final})
    body = "".join("data: " + json.dumps({**e, "sequence_number": i}) + "\n\n"
                   for i, e in enumerate(events))
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=body)


@pytest.mark.parametrize("period", [513, 904, 2048, 3734])
def test_deepseek_compression_retries_same_input_after_loop(monkeypatch, period):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setattr("deep_research.model_transport.wait_exponential_jitter", lambda **_: lambda _: 0)
    requests = []

    def handle(request):
        requests.append(json.loads(request.content))
        assert request.extensions["timeout"] == {"connect": 10, "read": 240, "write": 60, "pool": 60}
        if len(requests) == 1:
            raise httpx.ConnectTimeout("TLS handshake stalled", request=request)
        if len(requests) == 2:
            return compression_stream(("日" * (period - 1) + "月") * 20, "discard")
        return compression_stream("".join(f"step {i} " for i in range(5000)))

    with ResponsesClient(transport=httpx.MockTransport(handle)) as client:
        model = configured(client, reasoning_effort="medium", from_archive=True)
        result = invoke_with_stream_retry(model, "original evidence", compression=True)
    assert extract_message_text(result) == "valid note"
    assert len(requests) == 3 and all(item == requests[0] for item in requests)
    assert requests[0]["reasoning"] == {"effort": "medium"}
    assert "max_output_tokens" not in requests[0]


@pytest.mark.parametrize("mode", ["exhaust", "decision", "other_model", "after_text", "near_match"])
def test_deepseek_compression_loop_scope(monkeypatch, mode):
    from deep_research.model_transport import IncompleteModelStream

    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setattr("deep_research.model_transport.wait_exponential_jitter", lambda **_: lambda _: 0)
    requests = []

    def handle(request):
        requests.append(request)
        summary = "private" * 1500
        if mode == "near_match":
            summary = summary[:5000] + "different" + summary[5000:]
        return compression_stream(summary, text_first=mode == "after_text")

    with ResponsesClient(transport=httpx.MockTransport(handle)) as client:
        name = "fixture" if mode == "other_model" else "deepseek-v4.1-flash-1017"
        model = configured(client, model=name)
        if mode == "exhaust":
            with pytest.raises(IncompleteModelStream) as failure:
                invoke_with_stream_retry(model, "material", compression=True)
            assert "private" not in str(failure.value)
            assert len(requests) == 4
        else:
            result = invoke_with_stream_retry(model, "material", compression=mode != "decision")
            assert extract_message_text(result) == "valid note"
            assert len(requests) == 1
        if mode == "other_model":
            assert model.request_timeout is None


def test_compression_loop_windows_are_independent():
    from types import SimpleNamespace
    from deep_research.model_transport import CompressionLoopGuard, IncompleteModelStream

    def feed(guard, text):
        blocks = [{"type": "reasoning", "summary": [{"text": text}]}]
        guard.on_llm_new_token("", chunk=SimpleNamespace(message=SimpleNamespace(content=blocks)))

    first, second = CompressionLoopGuard(), CompressionLoopGuard()
    feed(first, "1234" * 1024)
    feed(second, "1234" * 1024)
    with pytest.raises(IncompleteModelStream):
        feed(first, "1234" * 1024)
    feed(second, "5678" * 1024)


@pytest.mark.parametrize("period", [3734, 65536])
def test_long_period_guard_with_irregular_prefix(period):
    from deep_research.model_transport import CompressionLoopGuard, IncompleteModelStream

    guard = CompressionLoopGuard()
    guard._observe("".join(str(n) for n in range(12000)))
    with pytest.raises(IncompleteModelStream):
        guard._observe(("a" * (period - 1) + "b") * 6)


@pytest.mark.parametrize("mode", ["loop", "loop_twice", "empty", "no_text", "after_text", "cancel"])
def test_async_compression_closes_streams_and_retries_only_recoverable_reads(monkeypatch, mode):
    from deep_research import model_transport as transport

    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setattr(transport, "wait_exponential_jitter", lambda **_: lambda _: 0)
    if mode == "no_text":
        monkeypatch.setattr(transport, "COMPRESSION_FIRST_TEXT", 0.15)
    if mode == "after_text":
        monkeypatch.setattr(transport, "COMPRESSION_ATTEMPT", 0.15)
    requests, closed = [], []

    class StalledStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            if mode == "cancel":
                raise asyncio.CancelledError
            if mode == "after_text":
                yield compression_stream("", "partial").content.split(b"\n\n")[0] + b"\n\n"
            while True:
                await asyncio.sleep(0.01)
                yield b": heartbeat\n\n"

        async def aclose(self):
            closed.append(True)

    def handle(request):
        requests.append(json.loads(request.content))
        if mode == "loop_twice":
            return compression_stream(("a" * 3733 + "b") * 6, "discard")
        if len(requests) > 1:
            return compression_stream("valid")
        if mode == "empty":
            return compression_stream("thought", "   ")
        if mode == "loop":
            return compression_stream(("a" * 3733 + "b") * 6, "discard")
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=StalledStream())

    async def run():
        async with AsyncResponsesClient(transport=httpx.MockTransport(handle)) as client:
            model = configured(None, http_async_client=client)
            async with asyncio.timeout(5):
                return await transport.ainvoke_compression(model, "same evidence")

    if mode == "cancel":
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(run())
        assert len(requests) == 1
    elif mode == "loop_twice":
        with pytest.raises(transport.CompressionRepeatedReasoning):
            asyncio.run(run())
        assert len(requests) == 2 and requests[0] == requests[1]
    else:
        assert extract_message_text(asyncio.run(run())) == "valid note"
        assert len(requests) == 2 and requests[0] == requests[1]
    if mode in {"no_text", "after_text", "cancel"}:
        assert closed == [True]


def completion_body(text="ok", tools=None):
    return {"id": "chatcmpl_fixture", "object": "chat.completion", "created": 1,
        "model": "deepseek-v4.1-flash-1017", "choices": [{"index": 0,
            "finish_reason": "tool_calls" if tools else "stop",
            "message": {"role": "assistant", "content": text, "tool_calls": tools or []}}],
        "usage": {"prompt_tokens": 2, "completion_tokens": 3, "total_tokens": 5}}


@pytest.mark.parametrize("mode", ["text", "native", "tool"])
def test_gateway_completion_body_on_responses_route_is_normalized(monkeypatch, mode):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    sent = []
    def handle(request):
        assert request.url.path == "/v1/responses"
        sent.append(json.loads(request.content))
        tools = [{"id": "call_fixture", "type": "function",
            "function": {"name": "lookup", "arguments": '{"query":"Orca"}'}}] if mode == "tool" else None
        return httpx.Response(200, json=completion_body('{"answer":"ok"}' if mode == "native" else "ok", tools))
    with ResponsesClient(transport=httpx.MockTransport(handle)) as client:
        model = configured(client)
        if mode == "native":
            assert invoke_with_validated_output(model, Answer, "question").answer == "ok"
        else:
            result = model.invoke("question")
            assert result.usage_metadata["total_tokens"] == 5
            if mode == "tool":
                assert result.tool_calls[0]["args"] == {"query": "Orca"}
            else:
                assert extract_message_text(result) == "ok"
    assert len(sent) == 1 and "input" in sent[0] and "messages" not in sent[0]


class Fragments(httpx.SyncByteStream, httpx.AsyncByteStream):
    def __init__(self, body):
        self.body, self.emitted, self.closed = body, 0, False

    def __iter__(self):
        for start in range(0, len(self.body), 3):
            piece = self.body[start:start + 3]
            self.emitted += len(piece)
            yield piece

    async def __aiter__(self):
        for piece in self:
            yield piece

    def close(self):
        self.closed = True

    async def aclose(self):
        self.close()


def completion_stream(tool=False, complete=True):
    deltas = [{"role": "assistant", "content": "中文"}, {"content": "完成"}]
    if tool:
        deltas = [{"role": "assistant", "tool_calls": [{"index": 0, "id": "call_fixture",
            "type": "function", "function": {"name": "lookup", "arguments": '{"query":"'}}]},
            {"tool_calls": [{"index": 0, "function": {"arguments": 'Orca"}'}}]}]
    records = [{"id": "chatcmpl_fixture", "object": "chat.completion.chunk", "model": "fixture",
        "created": 1, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]} for delta in deltas]
    if complete:
        records.append({"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls" if tool else "stop"}]})
    records.append({"choices": [], "usage": {"prompt_tokens": 2, "completion_tokens": 3, "total_tokens": 5}})
    return ("".join("data: " + json.dumps(row, ensure_ascii=False) + "\r\n\r\n" for row in records)
        + "data: [DONE]\r\n\r\n").encode()


@pytest.mark.parametrize("tool", [False, True])
@pytest.mark.parametrize("asynchronous", [False, True])
def test_gateway_stream_handles_utf8_tools_usage_and_async(monkeypatch, tool, asynchronous):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    fragments = Fragments(completion_stream(tool))
    def handle(request):
        assert request.url.path == "/v1/responses" and json.loads(request.content)["stream"] is True
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=fragments)
    if asynchronous:
        async def run():
            async with AsyncResponsesClient(transport=httpx.MockTransport(handle)) as client:
                model = init_configured_chat_model(model="fixture", model_provider="openai-responses",
                    api_key="fixture", base_url="https://responses.invalid/v1", http_async_client=client, max_retries=0)
                return await model.ainvoke("question", stream=True)
        result = asyncio.run(run())
    else:
        with ResponsesClient(transport=httpx.MockTransport(handle)) as client:
            result = invoke_with_stream_retry(configured(client), "question")
    assert result.usage_metadata["total_tokens"] == 5 and result.response_metadata["status"] == "completed"
    if tool:
        assert result.tool_calls[0]["args"] == {"query": "Orca"}
    else:
        assert extract_message_text(result) == "中文完成"
    assert fragments.closed


def test_gateway_stream_yields_before_end_and_closes_on_cancellation(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    fragments = Fragments(completion_stream())
    with ResponsesClient(transport=httpx.MockTransport(lambda request: httpx.Response(200,
            headers={"content-type": "text/event-stream"}, stream=fragments))) as client:
        iterator = configured(client).stream("question")
        for chunk in iterator:
            if extract_message_text(chunk):
                assert fragments.emitted < len(fragments.body)
                break
        iterator.close()
    assert fragments.closed


def test_gateway_incomplete_stream_is_not_converted_to_success(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    fragments = Fragments(completion_stream(complete=False))
    with ResponsesClient(transport=httpx.MockTransport(lambda request: httpx.Response(200,
            headers={"content-type": "text/event-stream"}, stream=fragments))) as client:
        with pytest.raises(ValueError, match="did not finish"):
            invoke_with_stream_retry(configured(client), "question")
    assert fragments.closed


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("bad", ["json", "missing"])
def test_c14_t30_responses_preserve_complete_bad_tool_parameters(monkeypatch, native, bad):
    from langchain_core.messages import HumanMessage
    from deep_research.tool_decision import ToolDecision
    requests = []
    arguments = '{"query": invalid}' if bad == "json" else '{}'
    def handle(request):
        requests.append(request)
        assert request.url.path == "/v1/responses"
        if native:
            item = {"type": "function_call", "id": "fc_bad", "call_id": "bad",
                    "name": "lookup", "arguments": arguments, "status": "completed"}
            body = response(output=[item])
            records = [{"type": "response.created", "response": {**body, "status": "in_progress", "output": []}},
                       {"type": "response.output_item.added", "output_index": 0,
                        "item": {**item, "arguments": "", "status": "in_progress"}},
                       {"type": "response.function_call_arguments.delta", "output_index": 0, "item_id": "fc_bad", "delta": arguments},
                       {"type": "response.function_call_arguments.done", "output_index": 0, "item_id": "fc_bad", "arguments": arguments},
                       {"type": "response.output_item.done", "output_index": 0, "item": item},
                       {"type": "response.completed", "response": body}]
            text = "".join("data: " + json.dumps({**record, "sequence_number": index}) + "\n\n"
                           for index, record in enumerate(records))
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=text)
        from tests.test_model_transport import event
        text = event({"role": "assistant", "tool_calls": [{"index": 0, "id": "bad", "type": "function",
            "function": {"name": "lookup", "arguments": arguments}}]}) + event({}, "tool_calls") + "data: [DONE]\n\n"
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=text)
    messages = [HumanMessage(content="original task")]
    with ResponsesClient(transport=httpx.MockTransport(handle)) as client:
        with ToolDecision("RESEARCHER", "investigation", "same-input", messages):
            result = invoke_with_stream_retry(configured(client), messages)
    assert len(requests) == 1 and result.response_metadata["status"] == "completed"
    if bad == "json":
        assert result.invalid_tool_calls and not result.tool_calls
    else:
        assert result.tool_calls[0]["args"] == {}
