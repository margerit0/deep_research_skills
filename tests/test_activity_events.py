"""Observe actual retry boundaries without calling a model or search provider."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from starlette.testclient import TestClient

from deep_research import activity_events as activity, call_retries, model_transport
from deep_research.event_journal import EventIdentity
from deep_research.research_events import capture_research_events, researcher_task
from deep_research.structured_output_fallback import _DecisionBudget


@pytest.fixture
def observed(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_EVENT_DB", str(tmp_path / "research.sqlite3"))
    identity = EventIdentity(str(uuid4()), str(uuid4()), "research", "turn")
    monkeypatch.setattr(activity, "get_config", lambda: {"configurable": identity.public()})
    seen = []

    def writer(payload):
        event = payload["event"]
        assert activity.get_activity_journal().read(identity)["events"][-1] == event
        seen.append(event)

    monkeypatch.setattr(activity, "get_stream_writer", lambda: writer)
    monkeypatch.setattr(call_retries.time, "sleep", Mock())
    state = dict(active_research_id=identity.research_id, active_turn_id=identity.turn_id)
    return state, identity, seen


def test_tool_exhaustion_keeps_six_reads_and_safe_wait_events(observed):
    state, identity, seen = observed
    request = Mock(side_effect=TimeoutError("Bearer PRIVATE https://secret.invalid"))
    with activity.capture_activity(state, "clarify_with_user"), activity.activity_tool("search"):
        with pytest.raises(TimeoutError):
            call_retries.retry_read(request)
    assert request.call_count == 6
    assert [e["attempt"] for e in seen if e["kind"] == "running"] == list(range(1, 7))
    waits = [e for e in seen if e["kind"] == "retry_wait"]
    assert [e["attempt"] for e in waits] == list(range(2, 7))
    assert [e["delay_ms"] for e in waits] == [1000, 2000, 4000, 8000, 16000]
    assert all(e["reason"] == "timeout" for e in waits)
    assert len({e["call_id"] for e in seen}) == 1
    assert "PRIVATE" not in json.dumps(seen) and "secret.invalid" not in json.dumps(seen)
    log = activity.get_activity_journal().read(identity)
    assert log["sealed"] and not log["gap"]


def test_scoping_corrections_share_call_identity_and_total_budget(observed):
    state, _, seen = observed
    request = Mock(side_effect=[httpx.ReadTimeout("private")] * 4 + ["invalid", "valid"])
    with activity.capture_activity(state, "clarify_with_user"):
        budget = _DecisionBudget()
        assert budget.read(request) == "invalid"
        budget.status.retry(reason="validation")
        assert budget.read(request) == "valid"
    assert request.call_count == 6
    assert len({e["call_id"] for e in seen}) == 1
    assert seen[-3]["kind"] == "retry_wait" and seen[-3]["reason"] == "validation"
    assert seen[-2]["attempt"] == 6 and seen[-1]["kind"] == "finished"


def test_parallel_tasks_and_nested_model_have_independent_operations(observed):
    state, _, seen = observed
    task_ids = [str(uuid4()), str(uuid4())]

    async def execute():
        async def task(index):
            with researcher_task(str(index), "Public topic", 1, task_id=task_ids[index]), activity.activity_tool("search"):
                async def search():
                    await asyncio.sleep(0)
                    model_transport.retry_grok_read(SimpleNamespace(model_name="other"), lambda: "summary")
                    return "result"
                assert await call_retries.retry_async_read(search) == "result"
        with activity.capture_activity(state, "supervisor_subgraph"), capture_research_events("research", "turn"):
            await asyncio.gather(task(0), task(1))

    asyncio.run(execute())
    assert {e["task_id"] for e in seen} == set(task_ids)
    for task_id in task_ids:
        events = [e for e in seen if e["task_id"] == task_id]
        assert {e["operation"] for e in events} == {"search", "model_request"}
        assert len({e["call_id"] for e in events}) == 2
    assert [e["sequence"] for e in seen] == list(range(1, len(seen) + 1))


def test_cancelled_async_read_never_retries(observed):
    state, _, seen = observed
    request = Mock()
    async def read():
        request()
        raise asyncio.CancelledError()
    async def execute():
        with activity.capture_activity(state, "clarify_with_user"):
            with pytest.raises(asyncio.CancelledError):
                await call_retries.retry_async_read(read)
    asyncio.run(execute())
    assert request.call_count == 1
    assert [e["kind"] for e in seen] == ["running", "failed"]
    assert seen[-1]["reason"] == "cancelled"


def test_observer_and_storage_failures_do_not_change_result(observed, monkeypatch):
    state, _, _ = observed
    monkeypatch.setattr(activity, "get_activity_journal", Mock(side_effect=OSError("private")))
    monkeypatch.setattr(activity, "get_stream_writer", lambda: Mock(side_effect=RuntimeError("offline")))
    with activity.capture_activity(state, "write_research_brief"):
        assert call_retries.retry_read(lambda: "result") == "result"


def test_existing_langchain_compression_retry_is_observed_without_extra_reads(observed):
    from langchain_core.runnables import RunnableLambda
    state, _, seen = observed
    request = Mock(side_effect=[TimeoutError(), TimeoutError(), "compressed"])
    model = RunnableLambda(lambda _: request()).with_retry(wait_exponential_jitter=False, stop_after_attempt=3)
    with activity.capture_activity(state, "supervisor_subgraph"):
        assert model_transport.invoke_with_stream_retry(model, []) == "compressed"
    assert request.call_count == 3
    assert [e["attempt"] for e in seen if e["kind"] == "running"] == [1, 2, 3]
    assert [e["attempt"] for e in seen if e["kind"] == "retry_wait"] == [2, 3]
    assert all("delay_ms" not in e for e in seen if e["kind"] == "retry_wait")


def test_summary_prioritizes_direct_and_top_hits_preserving_all_evidence(observed, monkeypatch):
    from deep_research import page_summaries as pages
    from deep_research.source_evidence import capture_source_evidence
    state, _, seen = observed
    monkeypatch.setattr(pages, "active_model_revision", lambda _: "priority-test")
    items = {
        f"https://example.org/{name}": {"title": name, "raw_content": name * 1700, "score": score}
        for name, score in (("low", .3), ("high", .95), ("mid", .65), ("direct", .1))
    }
    items["https://example.org/direct"]["retrieval"] = "specified_url"
    read = Mock(return_value="summary")
    with capture_source_evidence() as recorded, activity.capture_activity(state, "supervisor_subgraph"):
        results = pages.process_pages(items, read)
    assert [item["url"] for item in recorded] == list(results) == list(items)
    assert read.call_count == 3
    assert "lowlow" in results["https://example.org/low"]["content"]
    assert [item["content"] for item in list(results.values())[1:]] == ["summary"] * 3
    assert sum(x.get("outcome") == "original" for x in seen) == 1
    assert not any(x["kind"] == "failed" for x in seen)
    assert pages.process_pages(items, read)["https://example.org/low"]["content"] == "summary"
    assert read.call_count == 4


@pytest.mark.parametrize("release_after", [1, 100])
def test_summary_queue_wait_is_shared_and_within_deadline(observed, monkeypatch, release_after):
    from deep_research import page_summaries as pages
    from deep_research.source_evidence import capture_source_evidence

    state, _, seen = observed
    now = 0
    waits = []

    def acquire(*, timeout):
        nonlocal now
        waits.append(timeout)
        now += min(timeout, max(0, release_after - now))
        return now >= release_after

    monkeypatch.setattr(pages, "time", SimpleNamespace(monotonic=lambda: now))
    monkeypatch.setattr(pages, "_slots", SimpleNamespace(acquire=acquire, release=Mock()))
    monkeypatch.setattr(pages, "TIMEOUT", 20)
    monkeypatch.setattr(pages, "active_model_revision", lambda _: None)
    items = {url: {"title": url, "raw_content": url * 150} for url in
             ("https://first.test", "https://second.test")}
    read = Mock(return_value="summary")
    with capture_source_evidence() as recorded, activity.capture_activity(state, "supervisor_subgraph"):
        results = pages.process_pages(items, read)
    assert [item["url"] for item in recorded] == list(results) == list(items)
    if release_after == 1:
        assert waits == [2, 1] and read.call_count == 2
        assert all(page["content"] == "summary" for page in results.values())
    else:
        assert waits == [2, 0] and not read.called
        assert [event["reason"] for event in seen] == ["capacity", "capacity"]
        assert all(items[url]["raw_content"] in page["content"] for url, page in results.items())


def test_summary_recovers_from_503_with_status_without_repeating_search(observed, monkeypatch):
    from deep_research import page_summaries as pages
    state, _, seen = observed
    monkeypatch.setattr(pages, "active_model_revision", lambda _: None)
    response = httpx.Response(503, request=httpx.Request("GET", "https://private.invalid"))
    read = Mock(side_effect=[httpx.HTTPStatusError("PRIVATE", request=response.request, response=response), "ok"])
    with activity.capture_activity(state, "supervisor_subgraph"):
        result = pages.process_pages({"url": {"title": "a", "raw_content": "x"*2000}}, read, attempts=2)
    assert result["url"]["content"] == "ok" and read.call_count == 2
    assert [x["kind"] for x in seen] == ["running", "failed", "retry_wait", "running", "finished"]
    assert seen[1]["http_status"] == 503 and seen[1]["reason"] == "server"
    assert seen[-1]["outcome"] == "summarized" and seen[-1]["attempt"] == 2
    assert "private" not in json.dumps(seen).lower()


def test_activity_api_is_isolated_and_read_only(observed):
    from deep_research import atlas_api
    state, identity, seen = observed
    with activity.capture_activity(state, "write_research_brief"):
        assert model_transport.retry_grok_read(SimpleNamespace(model_name="other"), lambda: "brief") == "brief"
    response = TestClient(atlas_api.app).get(
        f"/atlas/threads/{identity.thread_id}/runs/{identity.run_id}/activity-events",
        params={"research_id": identity.research_id, "turn_id": identity.turn_id})
    assert response.status_code == 200 and response.json()["events"] == seen
    assert response.json()["sealed"]
    wrong = TestClient(atlas_api.app).get(
        f"/atlas/threads/{identity.thread_id}/runs/{identity.run_id}/activity-events",
        params={"research_id": "wrong", "turn_id": identity.turn_id})
    assert wrong.status_code == 409
