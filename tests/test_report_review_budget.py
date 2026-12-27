"""Exercise independent review retries through the actual streamed SDK transport."""

import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest
from langchain_openai import ChatOpenAI

from deep_research import report_review
from deep_research.report_review import (
    ReportReviewBudgetError, ReportReviewContext, ReportReviewRequestError,
    ReviewDecision, read_review_json, review_report,
)
from deep_research.source_evidence import capture_source_evidence, record_source_evidence


def streamed(payload):
    return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, text="".join(
        "data: " + json.dumps({
            "id": "review", "object": "chat.completion.chunk", "created": 1,
            "model": "grok-test", "choices": [{"index": 0, "delta": delta,
                                                "finish_reason": "stop" if index == 2 else None}],
        }) + "\n\n"
        for index, delta in enumerate([
            {"role": "assistant"}, {"content": payload if isinstance(payload, str) else json.dumps(payload)}, {},
        ])
    ) + "data: [DONE]\n\n")


def gateway(responses, calls):
    def handler(request):
        calls.append(json.loads(request.content))
        item = responses.pop(0)
        return httpx.Response(item, json={"error": {"message": "PRIVATE_GATEWAY_TEXT"}}) \
            if isinstance(item, int) else streamed(item)
    return httpx.MockTransport(handler)


@pytest.fixture(autouse=True)
def offline_reads(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setattr("deep_research.model_transport.asyncio.sleep", AsyncMock())


def evidence_state(context):
    with capture_source_evidence() as records:
        record_source_evidence("https://example.com/measured", {
            "raw_content": "Measured gain was 3%\nonly in saline water."
        })
    return {"sources": [{"url": records[0]["url"]}], "source_evidence": records,
            "_report_review_context": context}


def selection():
    return {"prerequisites": [{"condition": "Use is limited to saline water.",
                              "source": {"source_id": 1, "start_line": 1, "end_line": 2}}],
            "conditions": []}


def accepted():
    return {"passed": True, "issues": [],
            "support": [{"claim_id": 1, "evidence": [
                {"source_id": 1, "start_line": 1, "end_line": 2},
            ]}], "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}]}


def test_earlier_504_retries_do_not_starve_revised_report_review():
    context = ReportReviewContext()
    state = evidence_state(context)
    calls = []
    responses = [504, 504, selection(), 504, {"passed": False, "issues": ["Missing condition"]},
                 504, accepted(), {"checks": [{"claim_id": 1, "issue": ""}]}]

    async def run():
        async with httpx.AsyncClient(transport=gateway(responses, calls)) as client:
            model = ChatOpenAI(model="grok-test", api_key="test-key", base_url="https://test.invalid/v1",
                               http_async_client=client, max_retries=0)
            first = await review_report(model, state, "Gain is unrestricted.[1]")
            revised = await review_report(model, state, "Measured gain is limited to saline water.[1]")
            return first, revised

    first, revised = asyncio.run(run())
    assert not first["passed"] and revised["passed"]
    assert context.reads == 4 and context.requests == len(calls) == 8
    assert context.transport_retries == 4
    assert max(context.step_attempts.values()) == 3
    assert len(context.step_attempts) == 4
    assert "Gain is unrestricted" not in calls[0]["messages"][1]["content"]
    assert "Gain is unrestricted" in calls[3]["messages"][1]["content"]
    assert not responses


def test_persistent_504_stops_at_step_limit_and_keeps_safe_diagnostics():
    context = ReportReviewContext()
    calls = []
    responses = [504, 504, 504]

    async def run():
        async with httpx.AsyncClient(transport=gateway(responses, calls)) as client:
            model = ChatOpenAI(model="grok-test", api_key="test-key", base_url="https://test.invalid/v1",
                               http_async_client=client, max_retries=0)
            await read_review_json(model, ReviewDecision, "Check the draft", "Saved candidate", context)

    with pytest.raises(ReportReviewRequestError) as caught:
        asyncio.run(run())
    assert len(calls) == context.requests == 3 and context.reads == 1
    assert caught.value.diagnostics["http_status"] == 504
    assert caught.value.diagnostics["step_attempts"] == 3
    assert caught.value.diagnostics["review_step"] == "claim_review"
    assert "PRIVATE_GATEWAY_TEXT" not in json.dumps(caught.value.diagnostics) + str(caught.value)
    with pytest.raises(ReportReviewBudgetError) as budget:
        asyncio.run(run())
    assert budget.value.diagnostics["budget_kind"] == "step_attempts"
    assert len(calls) == 3


def test_total_request_limit_stops_before_reviewing_a_new_candidate(monkeypatch):
    monkeypatch.setattr(report_review, "MAX_REVIEW_REQUESTS", 4)
    context = ReportReviewContext()
    state = evidence_state(context)
    calls = []
    responses = [504, 504, selection(), {"passed": False, "issues": ["Missing condition"]}]

    async def run():
        async with httpx.AsyncClient(transport=gateway(responses, calls)) as client:
            model = ChatOpenAI(model="grok-test", api_key="test-key", base_url="https://test.invalid/v1",
                               http_async_client=client, max_retries=0)
            first = await review_report(model, state, "Original candidate.[1]")
            assert not first["passed"]
            await review_report(model, state, "Revised candidate.[1]")

    with pytest.raises(ReportReviewBudgetError) as caught:
        asyncio.run(run())
    assert len(calls) == context.requests == 4
    assert caught.value.diagnostics == {
        "budget_kind": "total_requests", "limit": 4, "used": 4,
        "review_step": "claim_review", "review_requests": 4, "decision_available": False,
    }


def test_format_correction_uses_the_same_step_request_allowance():
    context = ReportReviewContext()
    calls = []
    responses = [504, "PRIVATE_INVALID_JSON", {"passed": False, "issues": ["Missing evidence"]}]

    async def run():
        async with httpx.AsyncClient(transport=gateway(responses, calls)) as client:
            model = ChatOpenAI(model="grok-test", api_key="test-key", base_url="https://test.invalid/v1",
                               http_async_client=client, max_retries=0)
            return await read_review_json(model, ReviewDecision, "Check the draft", "Saved candidate", context)

    decision, *_ = asyncio.run(run())
    assert not decision.passed
    assert context.requests == len(calls) == 3 and context.reads == 1
    assert context.format_retries == context.transport_retries == 1
    assert len(context.step_attempts) == 1
    assert calls[0]["messages"][1]["content"] == calls[-1]["messages"][1]["content"]
    assert "PRIVATE_INVALID_JSON" not in json.dumps(calls)
