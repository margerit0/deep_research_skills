"""Wire-level checks: complete streams, strict schema, and shared Qwen fallback."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from langchain_openai import ChatOpenAI
from langchain_core.exceptions import OutputParserException
from langchain_core.rate_limiters import BaseRateLimiter
from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from deep_research.structured_output_fallback import (
    StructuredOutputStreamError, invoke_with_structured_output_fallback,
    invoke_with_validated_output, structured_output_strategy,
)
from deep_research.state_scope import ResearchQuestion
from deep_research.model_config import init_configured_chat_model


class Brief(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    research_brief: str


def event(payload):
    return 'data: ' + json.dumps(payload, ensure_ascii=False) + '\r\n\r\n'


def stream(text='{"research_brief":"中文简报"}', finish='stop', done=True):
    body = ': heartbeat\r\n\r\n'
    for part in [text[:12], text[12:]]:
        body += event({'choices': [{'index': 0, 'delta': {'content': part}}]})
    if finish is not None:
        body += event({'choices': [{'index': 0, 'delta': {}, 'finish_reason': finish}]})
    body += event({'choices': [], 'usage': {'prompt_tokens': 5, 'completion_tokens': 0}})
    return body + ('data: [DONE]\r\n\r\n' if done else '')


def model_for(handler, **kwargs):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return ChatOpenAI(model='z-ai/glm-5.3', api_key='test', base_url='https://model.invalid/v1',
                      http_client=client, max_retries=0,
                      metadata={'structured_output_strategy': 'json_object'}, **kwargs)


@pytest.mark.parametrize("strategy", ["native", "json_stream", "json_raw"])
def test_grok_http_reads_preserve_defaults_in_native_and_compatibility_paths(monkeypatch, strategy):
    from deep_research import structured_output_fallback as fallback
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    sent = []

    def handler(request):
        sent.append(request)
        assert request.extensions["timeout"] == {
            "connect": 10.0, "read": 240.0, "write": 60.0, "pool": 60.0,
        }
        if strategy == "json_raw":
            return httpx.Response(200, json={"choices": [{"index": 0, "finish_reason": "stop",
                "message": {"role": "assistant", "content": '{"research_brief":"complete"}'}}]})
        envelope = {"id": "completion", "object": "chat.completion.chunk", "created": 1, "model": "grok-4.7"}
        body = event({**envelope, "choices": [{"index": 0, "delta": {
            "role": "assistant", "content": '{"research_brief":"complete"}'}, "finish_reason": None}]})
        body += event({**envelope, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
        body += "data: [DONE]\n\n"
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=body)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        model = init_configured_chat_model(model="grok-4.7", model_provider="openai",
            api_key="test", base_url="https://model.invalid/v1", http_client=client)
        if strategy == "json_raw":
            monkeypatch.setattr(fallback, "OpenAI", lambda **_: model.root_client)
            result = fallback.invoke_with_raw_http_json_fallback(model, Brief, "question", stream=False)
        else:
            options = {"strategy": "json_object"} if strategy == "json_stream" else {}
            result = invoke_with_validated_output(model, Brief, "question", **options)
    assert result.research_brief == "complete" and len(sent) == 1
    payload = json.loads(sent[0].content)
    assert payload["reasoning_effort"] == "xhigh" and "reasoning" not in payload


def grok_stream(text='{"research_brief":"complete"}', *, delta=None, finish="stop", done=True):
    envelope = {"id": "completion", "object": "chat.completion.chunk", "created": 1, "model": "grok-4.7"}
    body = event({**envelope, "choices": [{"index": 0, "delta": {"content": text, **(delta or {})},
                                          "finish_reason": None}]})
    body += event({**envelope, "choices": [{"index": 0, "delta": {}, "finish_reason": finish}]})
    return body + ("data: [DONE]\n\n" if done else "")


@pytest.fixture
def grok_wire(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setattr("deep_research.structured_output_fallback.time.sleep", Mock())
    replies, sent = [], []

    def handle(request):
        sent.append(json.loads(request.content))
        assert request.url.path == "/v1/chat/completions"
        assert request.extensions["timeout"]["read"] == 240
        assert request.extensions["timeout"]["connect"] == 10
        reply = replies.pop(0)
        if isinstance(reply, int):
            return httpx.Response(reply, text="<html>PRIVATE Gateway error</html>")
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=reply)

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        model = init_configured_chat_model(model="grok-4.7", model_provider="openai",
            api_key="test", base_url="https://model.invalid/v1", http_client=client,
            reasoning_effort="high", rate_limiter=Mock(spec=BaseRateLimiter))
        yield model, replies, sent


@pytest.mark.parametrize("delta", [{}, {"role": None}, {"role": "assistant"}])
def test_grok_scoping_role_optional_on_complete_text(grok_wire, delta):
    model, replies, sent = grok_wire
    replies.append(grok_stream(delta=delta))
    assert invoke_with_validated_output(model, Brief, "已搜索").research_brief == "complete"
    assert len(sent) == 1
    assert sent[0]["response_format"]["type"] == "json_schema"
    assert sent[0]["response_format"]["json_schema"]["strict"] is True


@pytest.mark.parametrize("body", [
    grok_stream(delta={"role": "user"}),
    grok_stream(delta={"refusal": "PRIVATE"}),
    grok_stream(delta={"tool_calls": [{"index": 0}]}),
    grok_stream(delta={"function_call": {"name": "PRIVATE"}}),
    grok_stream(finish="length"),
    grok_stream(finish="content_filter"),
    event({"choices": [{"index": 0, "delta": {}}, {"index": 1, "delta": {}}]}) + grok_stream(),
    event({"error": {"message": "PRIVATE", "code": "invalid_api_key"}}) + grok_stream(),
])
def test_grok_scoping_never_repairs_unsafe_streams(grok_wire, body):
    model, replies, sent = grok_wire
    replies.append(body)
    with pytest.raises(StructuredOutputStreamError) as error:
        invoke_with_validated_output(model, Brief, "question")
    assert "PRIVATE" not in str(error.value.diagnostics)
    assert len(sent) == 1


@pytest.mark.parametrize("body", [grok_stream(done=False), grok_stream(finish=None), grok_stream(" ")])
def test_grok_scoping_discards_incomplete_text_without_correction(grok_wire, body):
    model, replies, sent = grok_wire
    replies.extend([body, grok_stream('{"research_brief":"retry"}')])
    assert invoke_with_validated_output(model, Brief, "question").research_brief == "retry"
    assert len(sent) == 2 and sent[0] == sent[1]


def test_grok_scoping_504_switches_format_for_this_decision_only(grok_wire, monkeypatch):
    from deep_research.activity_events import CallStatus

    observed = []
    monkeypatch.setattr(CallStatus, "emit",
                        lambda self, kind, **details: observed.append((self.id, kind, details)))
    model, replies, sent = grok_wire
    replies.extend([504, grok_stream(done=False), grok_stream('{"research_brief":42}'),
                    grok_stream(), grok_stream()])
    for prompt in ["已搜索的材料", "另一次决策"]:
        assert invoke_with_validated_output(model, Brief, prompt).research_brief == "complete"
    assert [p["response_format"]["type"] for p in sent] == [
        "json_schema", "json_object", "json_object", "json_object", "json_schema"]
    assert sent[0]["messages"] == sent[1]["messages"] == sent[2]["messages"]
    correction = sent[3]["messages"][0]["content"]
    assert "research_brief：请核对字段类型" in correction and "已搜索的材料" in correction
    assert correction.count("上次结果未通过校验") == 1 and "PRIVATE" not in str(sent)
    assert all(p["reasoning_effort"] == "high" and p["stream"] for p in sent)
    assert model.rate_limiter.acquire.call_count == 5
    assert len({call for call, _, _ in observed}) == 2
    assert [d["reason"] for _, kind, d in observed if kind == "failed"] == [
        "server", "incomplete", "validation"]
    assert [d["delay"] for _, kind, d in observed if kind == "retry_wait"] == [1, 2, 0]
    assert observed[1][2]["http_status"] == 504 and "PRIVATE" not in str(observed)


@pytest.mark.parametrize("status,attempts", [(504, 6), (401, 1), (403, 1)])
def test_grok_scoping_limits_http_errors(grok_wire, status, attempts):
    from openai import APIStatusError

    model, replies, sent = grok_wire
    replies.extend([status] * attempts)
    with pytest.raises(APIStatusError) as caught:
        invoke_with_validated_output(model, Brief, "已搜索")
    assert caught.value.status_code == status and len(sent) == attempts
    assert all(p["messages"] == sent[0]["messages"] for p in sent)
    assert all(p["response_format"]["type"] == "json_object" for p in sent[1:])


def test_grok_scoping_retry_preserves_search_and_correction_budget(grok_wire, monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock

    from deep_research import scoping_reads, scoping_service
    from tests.test_scoping_service import HITS, LOOKUP, READY, START, STATE

    model, replies, sent = grok_wire
    search = AsyncMock(return_value=HITS)
    monkeypatch.setattr(scoping_reads, "search_once", search)
    monkeypatch.setattr(scoping_service, "decide",
                        lambda schema, prompt: invoke_with_validated_output(model, schema, prompt))
    bad = {**READY, "directions": []}
    replies.extend([grok_stream(json.dumps(LOOKUP)), grok_stream(json.dumps(bad)), 504, 504,
                    grok_stream(done=False), grok_stream(json.dumps(bad)), grok_stream(json.dumps(READY))])
    result = asyncio.run(scoping_service.generate(STATE, START, Mock()))
    assert result.status == "ready" and search.await_count == 1 and len(sent) == 7
    assert sent[1]["response_format"]["json_schema"]["name"] == "ScopingDecision"
    assert sent[2]["messages"] == sent[3]["messages"] == sent[4]["messages"] == sent[5]["messages"]
    prompt = sent[-1]["messages"][0]["content"]
    assert "Orca Systems 文档" in prompt and "对比 Claude Code 和 Orca" in prompt
    assert prompt.count("directions：ready 必须提供至少一个具体研究方向") == 2
    assert sent[-1]["response_format"]["type"] == "json_object"


def test_grok_504_format_follows_proposal_across_search_but_not_concurrent_proposals(grok_wire, monkeypatch):
    import asyncio

    from deep_research import scoping_reads, scoping_service
    from tests.test_scoping_service import HITS, LOOKUP, READY, START, STATE

    model, replies, sent = grok_wire
    replies.extend([
        504, grok_stream(json.dumps(LOOKUP)),
        grok_stream(json.dumps(LOOKUP)), grok_stream(json.dumps(READY)),
        *([503] * 4), grok_stream(json.dumps({**READY, "directions": []})), grok_stream(json.dumps(READY)),
    ])
    monkeypatch.setattr(scoping_service, "decide",
                        lambda schema, prompt: invoke_with_validated_output(model, schema, prompt))
    searches = []

    async def run():
        resume = asyncio.Event()
        waiting = asyncio.Event()

        async def search(query, timeout):
            searches.append(query)
            if len(searches) == 1:
                waiting.set()
                await resume.wait()
            return HITS

        monkeypatch.setattr(scoping_reads, "search_once", search)
        first = asyncio.create_task(scoping_service.generate(STATE, START, Mock()))
        await asyncio.wait_for(waiting.wait(), 5)
        other = await scoping_service.generate({**STATE, "active_turn_id": "other"}, START, Mock())
        resume.set()
        assert (await first).status == other.status == "ready"

    asyncio.run(run())
    assert searches == ["Orca coding", "Orca coding"]
    assert [p["response_format"]["type"] for p in sent] == [
        "json_schema", "json_object", "json_schema", "json_schema", *(["json_object"] * 6),
    ]
    assert all(p["reasoning_effort"] == "high" and p["stream"] for p in sent)
    prompt = sent[-1]["messages"][0]["content"]
    assert "JSON Schema" in prompt and "Orca Systems 文档" in prompt
    assert "directions：ready 必须提供至少一个具体研究方向" in prompt


def test_json_object_uses_one_streamed_request_and_keeps_model_options():
    requests = []
    def handler(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, headers={'content-type': 'text/event-stream'}, content=stream().encode())
    limiter = Mock(spec=BaseRateLimiter)
    model = model_for(handler, rate_limiter=limiter, temperature=0.25)
    result = invoke_with_structured_output_fallback(model.bind(max_tokens=1234, reasoning_effort='high'), Brief, 'frozen input')
    assert result.research_brief == '中文简报'
    assert len(requests) == 1
    assert requests[0]['stream'] is True
    assert requests[0]['response_format'] == {'type': 'json_object'}
    assert requests[0].get('max_completion_tokens', requests[0].get('max_tokens')) == 1234
    assert requests[0]['reasoning_effort'] == 'high'
    assert requests[0]['temperature'] == 0.25
    assert 'tools' not in requests[0]
    limiter.acquire.assert_called_once_with(blocking=True)


@pytest.mark.parametrize("mode", ["text", "native", "json_stream", "json_raw"])
def test_chat_reasoning_effort_keeps_protocol_in_every_read(monkeypatch, mode):
    from deep_research import structured_output_fallback as fallback

    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    sent = []

    def handle(request):
        assert request.url.path == "/v1/chat/completions"
        payload = json.loads(request.content)
        sent.append(payload)
        assert payload["reasoning_effort"] == "xhigh" and "reasoning" not in payload
        text = '{"research_brief":"complete"}'
        if mode == "json_stream":
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=stream(text=text))
        return httpx.Response(200, json={"id": "fixture", "object": "chat.completion", "created": 1,
            "model": "gpt-4.1", "choices": [{"index": 0, "finish_reason": "stop",
                "message": {"role": "assistant", "content": text}}]})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        base = init_configured_chat_model(model="gpt-4.1", model_provider="openai", api_key="test",
            base_url="https://model.invalid/v1", http_client=client, max_retries=0,
            reasoning_effort="xhigh" if mode == "native" else "high")
        model = base if mode == "native" else base.bind(reasoning_effort="xhigh")
        if mode == "text":
            assert "complete" in model.invoke("question").content
        elif mode == "json_raw":
            monkeypatch.setattr(fallback, "OpenAI", lambda **_: base.root_client)
            assert fallback.invoke_with_raw_http_json_fallback(model, Brief, "question").research_brief == "complete"
        else:
            options = {"strategy": "json_object"} if mode == "json_stream" else {}
            assert invoke_with_validated_output(model, Brief, "question", **options).research_brief == "complete"
    assert len(sent) == 1


@pytest.mark.parametrize("outcome", ["success", "interrupted", "invalid"])
def test_six_requests_across_transport_and_validation(monkeypatch, outcome):
    monkeypatch.setattr("deep_research.structured_output_fallback.time.sleep", Mock())
    sent = []

    def handle(request):
        sent.append(json.loads(request.content))
        if len(sent) <= 2:
            raise httpx.ReadTimeout("timeout", request=request)
        if len(sent) <= 4 or outcome == "interrupted":
            body = stream(done=False)
        elif len(sent) == 5 or outcome == "invalid":
            body = stream(text='{"secret":"PRIVATE"}')
        else:
            body = stream()
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=body)

    model = model_for(handle).model_copy(update={"model_name": "grok-4.7"})
    if outcome == "success":
        assert invoke_with_validated_output(model, Brief, "question").research_brief == "中文简报"
    else:
        with pytest.raises(ValueError):
            invoke_with_validated_output(model, Brief, "question")
    assert len(sent) == 6
    assert "PRIVATE" not in str(sent)
    if outcome != "interrupted":
        assert "research_brief：缺少必填字段" in sent[-1]["messages"][0]["content"]


@pytest.mark.parametrize("valid", [False, True])
def test_two_shared_corrections_with_safe_feedback(valid):
    sent = []
    responses = ['{"research_brief":42}', '{"research_brief":" "}',
                 '{"research_brief":"ok"}' if valid else '{"research_brief":false}']

    def handle(request):
        sent.append(json.loads(request.content)["messages"][0]["content"])
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              text=stream(text=responses[len(sent) - 1]))

    if valid:
        assert invoke_with_validated_output(model_for(handle), ResearchQuestion, "question").research_brief == "ok"
    else:
        with pytest.raises(ValueError, match="failed validation"):
            invoke_with_validated_output(model_for(handle), ResearchQuestion, "question")
    assert len(sent) == 3
    assert "research_brief：请核对" in sent[1]
    assert "research_brief：当前操作对应的文本不能为空" in sent[2]


def test_native_and_json_fallback_share_attempts(monkeypatch):
    monkeypatch.setattr("deep_research.structured_output_fallback.time.sleep", Mock())
    native = Mock(side_effect=[TimeoutError()] * 3 + [TypeError("unsupported")])
    model = SimpleNamespace(
        with_structured_output=lambda schema: SimpleNamespace(invoke=native),
        invoke=Mock(side_effect=TimeoutError()),
    )
    with pytest.raises(TimeoutError):
        invoke_with_validated_output(model, Brief, "question", base_url="https://test.invalid")
    assert native.call_count == 4 and model.invoke.call_count == 2


@pytest.mark.parametrize("wrapped", [False, True])
def test_native_parser_reports_safe_structured_cause_to_model(wrapped):
    sent = []

    def invoke(messages):
        sent.append(messages[0].content)
        if len(sent) == 1:
            try:
                ResearchQuestion.model_validate({"research_brief": 42})
            except ValidationError as error:
                if wrapped:
                    raise OutputParserException("PRIVATE parser output", llm_output="PRIVATE") from error
                raise
        assert "research_brief：请核对字段类型：必须为字符串 [string_type]" in sent[-1]
        return ResearchQuestion(research_brief="ok")

    model = SimpleNamespace(with_structured_output=lambda schema: SimpleNamespace(invoke=invoke))
    assert invoke_with_validated_output(model, ResearchQuestion, "original question").research_brief == "ok"
    assert len(sent) == 2 and "PRIVATE" not in str(sent)


def test_json_parser_feedback_includes_position_without_untrusted_text():
    sent = []

    def invoke(messages):
        sent.append(messages[0].content)
        if len(sent) == 1:
            try:
                json.loads('{\n"research_brief":PRIVATE}')
            except json.JSONDecodeError as error:
                raise OutputParserException("PRIVATE parser output") from error
        assert "第 2 行，第 18 列" in sent[-1] and "[json_invalid]" in sent[-1]
        return ResearchQuestion(research_brief="ok")

    model = SimpleNamespace(with_structured_output=lambda schema: SimpleNamespace(invoke=invoke))
    assert invoke_with_validated_output(model, ResearchQuestion, "question").research_brief == "ok"
    assert "PRIVATE" not in str(sent)


def test_unknown_validator_message_and_extra_field_are_not_echoed():
    from deep_research.structured_output_fallback import _correction_feedback

    class CheckedBrief(Brief):
        @model_validator(mode="after")
        def check(self):
            raise ValueError("PRIVATE arbitrary validator message")

    for schema, payload in [(Brief, {"research_brief": "ok", "PRIVATE": "PRIVATE"}),
                            (CheckedBrief, {"research_brief": "PRIVATE"})]:
        with pytest.raises(ValidationError) as caught:
            schema.model_validate(payload)
        feedback = _correction_feedback(schema, caught.value)
        assert "PRIVATE" not in feedback
        assert "上次结果未通过校验" in feedback


@pytest.mark.parametrize("recovers", [True, False])
def test_recorded_schema_drift_keeps_full_contract_and_previous_corrections(recovers):
    from deep_research.responses_compat import ResponsesClient
    from deep_research.scoping_service import Decision

    fixture = json.loads((Path(__file__).parent / "fixtures/scoping-schema-drift-20261226.json").read_text(encoding="utf-8"))
    for response, count in zip(fixture["responses"], fixture["expected_error_counts"]):
        with pytest.raises(ValidationError) as error:
            Decision.model_validate(response)
        assert error.value.error_count() == count

    sent = []
    valid = dict(action="ready", queries=[], read_ids=[], objects=[],
                 directions=[dict(id="d1", title="比较定位与配合方式", checked=True)], excluded=[], notice=None)

    def handler(request):
        payload = json.loads(request.content)
        sent.append(payload)
        assert request.url.path == "/v1/responses"
        assert payload["reasoning"]["effort"] == "xhigh"
        wire_format = payload["text"]["format"]
        assert wire_format["type"] == "json_schema" and wire_format["strict"] is True
        assert wire_format["schema"]["$defs"]["Subject"]["required"] == ["slot", "name", "candidates", "selected", "status"]
        content = payload["input"][0]["content"]
        if isinstance(content, list):
            content = content[0]["text"]
        assert content.startswith("原任务：对比 Claude Code 和 Orca；已有材料：来源 s7 至 s12。")
        contract = json.loads(content.split("仅返回 JSON，不添加未声明的字段。\n", 1)[1].split("\n\n上次结果", 1)[0])
        assert contract == Decision.model_json_schema()
        if len(sent) >= 2:
            assert "directions.0.title：缺少必填字段" in content
            assert "objects.1.candidates.1.description：缺少必填字段" in content
            feedback = content.split("上次结果未通过校验", 1)[1]
            assert "summary" not in feedback and "draft_selection" not in feedback
        if len(sent) == 3:
            assert "objects.0.name：缺少必填字段" in content
            assert "objects.0.candidates.0.source_ids：缺少必填字段" in content
            assert content.count("上次结果未通过校验") == 2
        response = valid if recovers and len(sent) == 3 else fixture["responses"][len(sent) - 1]
        return httpx.Response(200, json={"id": "completion", "object": "chat.completion", "model": "mock",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(response)}}]})

    with ResponsesClient(transport=httpx.MockTransport(handler)) as http:
        model = init_configured_chat_model(model="deepseek-v4.1-flash-1017", model_provider="openai-responses",
            api_key="test", base_url="https://model.invalid/v1", http_client=http, max_retries=0, reasoning_effort="xhigh")
        prompt = "原任务：对比 Claude Code 和 Orca；已有材料：来源 s7 至 s12。"
        if recovers:
            assert invoke_with_validated_output(model, Decision, prompt).action == "ready"
        else:
            with pytest.raises(ValueError, match="failed validation"):
                invoke_with_validated_output(model, Decision, prompt)
    assert len(sent) == 3


def test_grok_json_read_can_recover_after_three_incomplete_streams(monkeypatch):
    monkeypatch.setattr("deep_research.model_transport.wait_exponential_jitter", lambda **_: lambda _: 0)
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, headers={'content-type': 'text/event-stream'}, text=stream(done=len(requests) == 4))

    model = model_for(handler).model_copy(update={'model_name': 'grok-4.7'})
    result = invoke_with_structured_output_fallback(model, Brief, 'input')
    assert result.research_brief == '中文简报'
    assert len(requests) == 4 and all(item['stream'] is True for item in requests)


@pytest.mark.parametrize('body,reason', [
    (stream(done=False), 'incomplete_response'),
    (stream(finish=None), 'incomplete_response'),
    (stream(finish='length'), 'incomplete_response'),
    (stream(text='{"research_brief":"cut off'), 'schema_validation'),
    (stream(text='{"research_brief":123}'), 'schema_validation'),
    (stream(text='{"research_brief":"ok","extra":"PRIVATE"}'), 'schema_validation'),
    (stream(text='```json\n{"research_brief":"ok"}\n```'), 'schema_validation'),
])
def test_unusable_streams_are_rejected_without_repair_or_retry(body, reason):
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(200, headers={'content-type': 'text/event-stream'}, text=body)
    with pytest.raises(StructuredOutputStreamError) as caught:
        invoke_with_structured_output_fallback(model_for(handler), Brief, 'input')
    assert caught.value.diagnostics['reason'] == reason
    assert len(calls) == 1
    assert 'PRIVATE' not in str(caught.value) + json.dumps(caught.value.diagnostics)


@pytest.mark.parametrize('event_prefix', ['', 'event: error\r\n'])
def test_http_200_with_stream_error_keeps_safe_diagnostics(event_prefix):
    calls = []
    def handler(request):
        calls.append(request)
        body = stream(done=False) + event_prefix + event({'error': {'message': 'PRIVATE', 'code': 'request_timeout'}})
        return httpx.Response(200, headers={'content-type': 'text/event-stream'}, text=body)
    with pytest.raises(StructuredOutputStreamError) as caught:
        invoke_with_structured_output_fallback(model_for(handler), Brief, 'input')
    assert caught.value.diagnostics['provider_error']['code'] == 'request_timeout'
    assert 'PRIVATE' not in str(caught.value) + json.dumps(caught.value.diagnostics)
    assert len(calls) == 1


def test_qwen_null_choices_retries_twice_with_no_think_and_diagnostics():
    requests = []
    def handler(request):
        requests.append(json.loads(request.content))
        body = event({'model': 'Qwen/test', 'object': '', 'choices': None, 'usage': {'total_tokens': 0}}) + 'data: [DONE]\n\n'
        return httpx.Response(200, headers={'content-type': 'text/event-stream'}, text=body)
    model = model_for(handler).model_copy(update={'model_name': 'Qwen/test'})
    with pytest.raises(ValueError, match='choices_type=NoneType'):
        invoke_with_structured_output_fallback(model, Brief, 'input')
    assert len(requests) == 2
    assert all(r['messages'][0]['content'].startswith('/no_think\n') and r['enable_thinking'] is False for r in requests)


def test_default_native_and_explicit_precedence():
    assert structured_output_strategy(SimpleNamespace()) == 'native'
    assert structured_output_strategy(SimpleNamespace(metadata={'structured_output_strategy': 'json_object'}), 'native') == 'native'
    with pytest.raises(ValueError, match='Unknown'):
        structured_output_strategy(SimpleNamespace(), 'unsupported')


def test_summary_opt_in_uses_same_helper(monkeypatch):
    for key, value in {'SUMMARIZATION_MODEL': 'dummy/model', 'LLM_API_KEY': 'test',
                       'OPENAI_API_KEY': 'test', 'TAVILY_API_KEY': 'test'}.items():
        monkeypatch.setenv(key, value)
    from deep_research import utils
    from deep_research.state_research import Summary
    calls = []
    def handler(request):
        calls.append(json.loads(request.content))
        text = json.dumps({'summary': 'summary', 'key_excerpts': 'quote'})
        return httpx.Response(200, headers={'content-type': 'text/event-stream'}, text=stream(text=text))
    model = model_for(handler)
    monkeypatch.setattr(utils, 'summarization_model', model)
    monkeypatch.setattr(utils, 'selected_model', lambda role, fallback: fallback)
    result = utils.summarize_webpage_content('actual source')
    assert '<summary>\nsummary\n</summary>' in result
    assert len(calls) == 1 and calls[0]['response_format']['type'] == 'json_object'
    assert json.dumps(Summary.model_json_schema(), ensure_ascii=False) in calls[0]['messages'][0]['content']
