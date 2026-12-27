import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI

from deep_research.report_review import (
    ConditionSelection, ReportReviewContext, ReportReviewFormatError,
    ReportReviewRequestError, read_review_json, review_report,
)
from deep_research.review_diagnostics import safe_provider_error


@pytest.mark.parametrize("field,value,location", [
    ("conditions", [{"condition": "ok", "source": {"source_id": 1, "start_line": 1, "end_line": 1}}] * 6, ["conditions"]),
    ("prerequisites_absent_reason", "PRIVATE" * 100, ["prerequisites_absent_reason"]),
    ("conditions", [{"condition": "PRIVATE" * 200, "source": {"source_id": 1, "start_line": 1, "end_line": 1}}], ["conditions", 0, "condition"]),
])
def test_schema_failure_locates_overlong_field_without_saving_input(field, value, location):
    payload = {"prerequisites": [], "prerequisites_absent_reason": "none", "conditions": []}
    payload[field] = value
    model = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content=json.dumps(payload))))
    with pytest.raises(ReportReviewFormatError) as caught:
        asyncio.run(read_review_json(model, ConditionSelection, "prompt", "input", ReportReviewContext()))
    diagnostics = caught.value.diagnostics
    assert diagnostics["validation_errors"][0]["location"] == location
    assert diagnostics["validation_error_types"] == ["too_long" if isinstance(value, list) and len(value) > 5 else "string_too_long"]
    assert "PRIVATE" not in json.dumps(diagnostics)


def test_unknown_field_names_and_error_codes_are_not_diagnostics():
    raw = json.dumps({"passed": True, "issues": [], **{f"PRIVATE_KEY_{i}": "secret" for i in range(20)}})
    model = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content=raw)))
    with pytest.raises(ReportReviewFormatError) as caught:
        asyncio.run(review_report(model, {}, "candidate"))
    diagnostics = caught.value.diagnostics
    assert diagnostics["validation_error_count"] == 20
    assert len(diagnostics["validation_errors"]) == 16
    assert diagnostics["validation_errors_truncated"] is True
    assert "PRIVATE" not in json.dumps(diagnostics)
    assert safe_provider_error({"type": "secret", "code": "secret", "message": "secret"}) == {"type": "unknown", "code": "unknown"}
    assert safe_provider_error({"type": [], "code": {}}) == {"type": "unknown", "code": "unknown"}


def test_http_200_stream_error_is_unavailable_and_keeps_only_safe_sdk_metadata(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setattr("deep_research.model_transport.asyncio.sleep", AsyncMock())
    calls = []
    def handler(request):
        calls.append(request)
        data = {"error": {"message": "PRIVATE_RESPONSE", "type": "server_error", "code": "internal_server_error"}}
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, text="data: " + json.dumps(data) + "\n\n")
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            model = ChatOpenAI(model="test", api_key="test", base_url="https://test.invalid/v1", http_async_client=client, max_retries=0)
            return await review_report(model, {}, "candidate")
    with pytest.raises(ReportReviewRequestError) as caught:
        asyncio.run(run())
    assert len(calls) == 3
    diagnostic = caught.value.diagnostics
    assert diagnostic["review_requests"] == diagnostic["step_attempts"] == 3
    assert diagnostic["review_model_reads"] == 1
    assert diagnostic["decision_available"] is False
    assert diagnostic["elapsed_seconds"] >= 0
    assert diagnostic["provider_error"] == {"type": "server_error", "code": "internal_server_error"}
    assert "PRIVATE" not in json.dumps(diagnostic) + str(caught.value)


def test_grok_transport_retries_do_not_consume_successive_review_steps(monkeypatch):
    monkeypatch.setattr("deep_research.model_transport.wait_exponential_jitter", lambda **_: lambda _: 0)
    from deep_research.report_review import ReviewDecision

    failure = AIMessage(content='{"passed":true')
    success = AIMessage(content='{"passed":true,"issues":[]}', response_metadata={"finish_reason": "stop"})
    model = SimpleNamespace(model_name="grok-4.7", ainvoke=AsyncMock(side_effect=[failure, failure, success] * 4))
    context = ReportReviewContext()

    async def verify():
        for step in range(4):
            decision, _, _ = await read_review_json(model, ReviewDecision, "prompt", f"input-{step}", context)
            assert decision.passed

    asyncio.run(verify())
    assert model.ainvoke.await_count == context.requests == 12
    assert (context.reads, context.transport_retries) == (4, 8)
    assert list(context.step_attempts.values()) == [3] * 4
