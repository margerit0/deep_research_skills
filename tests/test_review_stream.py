"""Offline review deadlines, progress and protocol boundaries."""

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from langchain_core.messages import AIMessageChunk
from langchain_openai import ChatOpenAI

from deep_research import activity_events, review_stream
from deep_research.report_review import (
    ReportReviewBudgetError, ReportReviewContext, ReportReviewRequestError, review_report,
)
from deep_research.responses_compat import AsyncResponsesClient
from tests.test_activity_events import observed
from tests.test_model_responses import compression_stream
from tests.test_report_review_budget import accepted, evidence_state, selection, streamed


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setattr("deep_research.model_transport.wait_exponential_jitter", lambda **_: lambda _: 0)


def reasoning(text):
    return AIMessageChunk(content=[{"type": "reasoning", "summary": [{"text": text}]}])


@pytest.mark.parametrize("kind,limit", [
    ("idle", "IDLE_SECONDS"), ("no_text", "NO_TEXT_SECONDS"), ("attempt", "ATTEMPT_SECONDS"),
    ("reasoning_loop", None), ("incomplete", None),
])
def test_bounded_review_closes_stream_and_sanitizes_progress(monkeypatch, observed, kind, limit):
    state, identity, seen = observed
    if limit:
        monkeypatch.setattr(review_stream, limit, 0.035)
    closed = []
    context = ReportReviewContext()
    context.saved_step = lambda *args: pytest.fail("partial decision saved") if len(args) > 1 else None

    async def stream(_):
        try:
            if kind == "reasoning_loop":
                yield reasoning("PRIVATE" * 1500)
            if kind == "incomplete":
                yield AIMessageChunk(content='{"passed":true,"issues":[]}')
                return
            while True:
                if kind == "attempt":
                    yield AIMessageChunk(content="PRIVATE")
                elif kind == "no_text":
                    yield reasoning("PRIVATE")
                else:
                    yield AIMessageChunk(content=" ")
                await asyncio.sleep(0.005)
        finally:
            closed.append(True)

    with activity_events.capture_activity(state, "final_report_generation"):
        with pytest.raises(ReportReviewRequestError) as caught:
            asyncio.run(review_report(SimpleNamespace(astream=stream), {"_report_review_context": context}, "draft"))
    assert len(closed) == context.requests == (2 if kind == "reasoning_loop" else 3)
    diagnostics = caught.value.diagnostics
    assert diagnostics.get("timeout", diagnostics["reason"]) == kind
    assert seen[-1]["reason"] == ("timeout" if limit else kind)
    assert seen[-1]["review"]["step"] == "claim_review"
    assert seen[-1]["review"]["characters"] > 0 if kind in {"attempt", "incomplete"} else not seen[-1]["review"]["characters"]
    assert "PRIVATE" not in json.dumps([seen, diagnostics])
    assert activity_events.get_activity_journal().read(identity)["events"] == seen


@pytest.mark.parametrize("cancel", [False, True])
def test_round_counts_prior_review_time_and_propagates_cancellation(monkeypatch, observed, cancel):
    state, _, seen = observed
    monkeypatch.setattr(review_stream, "ROUND_SECONDS", 10)
    context = ReportReviewContext()
    context.elapsed = 9.9
    closed = []
    started = asyncio.Event()

    async def stream(_):
        try:
            started.set()
            yield reasoning("PRIVATE")
            await asyncio.sleep(2)
        finally:
            closed.append(True)

    async def run():
        task = asyncio.create_task(review_report(SimpleNamespace(astream=stream),
                                                 {"_report_review_context": context}, "draft"))
        await started.wait()
        if cancel:
            task.cancel()
        await task

    with activity_events.capture_activity(state, "final_report_generation"):
        with pytest.raises(asyncio.CancelledError if cancel else ReportReviewBudgetError) as caught:
            asyncio.run(run())
    assert closed == [True] and context.requests == 1
    assert seen[-1]["reason"] == ("cancelled" if cancel else "timeout")
    if not cancel:
        assert seen[-1]["review"]["timeout"] == "round"
        assert caught.value.diagnostics["budget_kind"] == "review_seconds"


@pytest.mark.parametrize("responses", [False, True])
def test_sdk_completion_saves_only_checked_steps_and_resumes_excerpt(responses, observed):
    state, _, seen = observed
    cache, sent = {}, []
    replies = [selection(), accepted(), None, None, None, {"checks": [{"claim_id": 1, "issue": ""}]}]

    def handle(request):
        sent.append(json.loads(request.content))
        assert request.extensions["timeout"]["connect"] == (10 if responses else 15)
        answer = replies.pop(0)
        if answer is None:
            raise httpx.ReadError("PRIVATE", request=request)
        return compression_stream("PRIVATE", json.dumps(answer)) if responses else streamed(answer)

    def store(key, *value):
        if not value:
            return cache.get(key)
        assert key not in cache
        cache[key] = value[0]

    async def run():
        async with AsyncResponsesClient(transport=httpx.MockTransport(handle)) as client:
            model = ChatOpenAI(model="test", api_key="test", base_url="https://test.invalid/v1",
                               use_responses_api=responses, max_retries=2, http_async_client=client,
                               timeout=httpx.Timeout(240, connect=10 if responses else 30))
            context = ReportReviewContext()
            context.saved_step = store
            return await review_report(model.bind(temperature=0), evidence_state(context), "Only in saline water.[1]")

    with activity_events.capture_activity(state, "final_report_generation"):
        with pytest.raises(ReportReviewRequestError):
            asyncio.run(run())
        assert len(cache) == 2
        result = asyncio.run(run())
    assert result["passed"] and result["review_requests"] == 1 and len(sent) == 6
    assert len(cache) == 3 and sent[2] == sent[5]
    assert [e["review"]["step"] for e in seen if e.get("outcome") == "cached"] == [
        "source_conditions", "claim_review",
    ]
    assert seen[-1]["review"]["checked"] == seen[-1]["review"]["total"] == 1
    assert "PRIVATE" not in json.dumps([seen, cache])
