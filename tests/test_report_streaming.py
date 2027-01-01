"""Real streaming machinery with explicit model substitutes; no provider calls."""

import asyncio
from contextlib import nullcontext
import json
from types import SimpleNamespace
from uuid import uuid4

from langchain_core.messages import AIMessageChunk
import pytest
from starlette.testclient import TestClient
from tenacity import wait_none

from deep_research import report_streaming as reports
from deep_research.event_journal import EventIdentity, EventJournal
from deep_research.model_transport import RepeatedModelReasoning


@pytest.fixture
def capture(tmp_path, monkeypatch):
    identity = EventIdentity(str(uuid4()), str(uuid4()), "research", "turn")
    attempt = str(uuid4())
    path = tmp_path / "reports.sqlite3"
    monkeypatch.setenv("ATLAS_REPORT_EVENT_DB", str(path))
    monkeypatch.setenv("ATLAS_EVENT_DB", str(tmp_path / "research.sqlite3"))
    journal = EventJournal(path)
    seen = []

    def publish(payload):
        assert payload["type"] == "atlas.report_event"
        event = payload["event"]
        assert journal.read(identity, limit=100)["events"][-1] == event
        seen.append(event)

    monkeypatch.setattr(
        reports,
        "get_config",
        lambda: {
            "configurable": {
                "thread_id": identity.thread_id,
                "run_id": identity.run_id,
            },
            "metadata": {"atlas_attempt_id": attempt},
        },
    )
    monkeypatch.setattr(reports, "get_stream_writer", lambda: publish)
    monkeypatch.setattr(reports, "wait_exponential_jitter", lambda: wait_none())
    return SimpleNamespace(
        identity=identity,
        attempt=attempt,
        events=seen,
        journal=journal,
        state={"active_research_id": "research", "active_turn_id": "turn"},
    )


def test_first_paragraph_commits_while_model_is_still_blocked(capture):
    async def check():
        release = asyncio.Event()

        async def stream(_):
            yield AIMessageChunk(content="# 真正文\n\n首段 🌌")
            await release.wait()
            yield AIMessageChunk(content="。\n\n结束。")

        task = asyncio.create_task(
            reports.stream_final_report(
                SimpleNamespace(astream=stream), [], capture.state
            )
        )
        try:
            async with asyncio.timeout(3):
                while not any(event["kind"] == "delta" for event in capture.events):
                    await asyncio.sleep(0.01)
            assert not task.done()
            assert not any(event["kind"] == "finished" for event in capture.events)
            release.set()
            report, ownership = await task
            assert report == "# 真正文\n\n首段 🌌。\n\n结束。"
            assert ownership["report_attempt_id"] == capture.attempt
            assert ownership["report_run_id"] == capture.identity.run_id
            assert (
                ownership["report_writing_attempt_id"]
                == capture.events[0]["writing_attempt_id"]
            )
            assert capture.events[-1]["offset"] == len(report.encode())
        finally:
            release.set()
            await task

    asyncio.run(check())
    page = capture.journal.read(capture.identity)
    assert page["sealed"] and not page["gap"]
    assert page["events"] == capture.events


def test_midstream_retry_has_new_attempt_and_does_not_join_old_text(capture):
    calls = 0

    async def stream(_):
        nonlocal calls
        calls += 1
        if calls == 1:
            yield AIMessageChunk(content="失败草稿")
            raise ConnectionError("private provider error")
        yield AIMessageChunk(content="成功尝试的正文")

    report, ownership = asyncio.run(
        reports.stream_final_report(SimpleNamespace(astream=stream), [], capture.state)
    )
    assert calls == 2 and report == "成功尝试的正文"
    starts = [event for event in capture.events if event["kind"] == "started"]
    assert len({event["writing_attempt_id"] for event in starts}) == 2
    assert len({event["run_id"] for event in capture.events}) == 1
    assert ownership["report_writing_attempt_id"] == starts[-1]["writing_attempt_id"]
    assert [event["kind"] for event in capture.events] == [
        "started",
        "delta",
        "failed",
        "started",
        "delta",
        "finished",
    ]
    assert "private provider error" not in json.dumps(capture.events)


def test_cancelled_writer_closes_stream_without_starting_another_attempt(capture):
    calls = 0
    closed = []

    async def check():
        waiting = asyncio.Event()

        async def stream(_):
            nonlocal calls
            calls += 1
            try:
                yield AIMessageChunk(content="已保存的草稿")
                if calls == 1:
                    waiting.set()
                    await asyncio.Event().wait()
                yield AIMessageChunk(content="不应重新生成")
            finally:
                closed.append(calls)

        task = asyncio.create_task(
            reports.stream_final_report(
                SimpleNamespace(astream=stream),
                [],
                capture.state,
            )
        )
        async with asyncio.timeout(3):
            await waiting.wait()
            while not any(event["kind"] == "delta" for event in capture.events):
                await asyncio.sleep(0.01)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(check())
    assert calls == 1
    assert closed == [1]
    assert [event["kind"] for event in capture.events] == ["started", "delta", "failed"]
    assert capture.journal.read(capture.identity)["sealed"]


@pytest.mark.parametrize("mode", ["empty", "disconnected", "auth"])
def test_retry_budget_and_empty_output(capture, mode):
    calls = 0

    class AuthError(Exception):
        status_code = 401

    async def stream(_):
        nonlocal calls
        calls += 1
        if mode == "auth":
            raise AuthError()
        if mode == "disconnected":
            raise ConnectionError()
        yield AIMessageChunk(content="")

    with pytest.raises(Exception):
        asyncio.run(
            reports.stream_final_report(
                SimpleNamespace(astream=stream), [], capture.state
            )
        )
    assert calls == (1 if mode == "auth" else 3)
    assert not any(event["kind"] == "finished" for event in capture.events)
    assert capture.journal.read(capture.identity)["sealed"]


@pytest.mark.parametrize("mode", ["no_text", "after_text", "total", "loop"])
def test_writer_closes_stalled_or_repeating_streams(capture, monkeypatch, mode):
    monkeypatch.setattr(reports, "REPORT_FIRST_TEXT", 0.06 if mode == "no_text" else 1)
    monkeypatch.setattr(reports, "REPORT_ATTEMPT", 0.06 if mode == "after_text" else 1)
    monkeypatch.setattr(reports, "REPORT_TOTAL", 0.06 if mode == "total" else 4)
    closed = []

    async def stream(_):
        try:
            if mode == "after_text":
                yield AIMessageChunk(content="Partial report")
            elif mode == "loop":
                yield AIMessageChunk(content=[{
                    "type": "reasoning", "summary": [{"text": ("a" * 3733 + "b") * 6}],
                }])
            while True:
                await asyncio.sleep(0.01)
                yield AIMessageChunk(content=[{"type": "reasoning", "summary": [{"text": "still thinking"}]}])
        finally:
            closed.append(True)

    with pytest.raises(reports.ReportGenerationError) as failed:
        asyncio.run(reports.stream_final_report(SimpleNamespace(astream=stream), [], capture.state))
    expected = RepeatedModelReasoning if mode == "loop" else TimeoutError
    assert isinstance(failed.value.__cause__, expected)
    assert len(closed) == (1 if mode == "total" else reports.MAX_WRITING_ATTEMPTS)
    assert capture.journal.read(capture.identity)["sealed"]


def test_review_time_does_not_spend_writer_budget(capture, monkeypatch):
    monkeypatch.setattr(reports, "REPORT_TOTAL", 0.3)

    async def stream(messages):
        yield AIMessageChunk(content="Revised report" if messages else "Initial report")

    async def review(report, _):
        await asyncio.sleep(0.35)
        return None

    text, _ = asyncio.run(reports.stream_final_report(
        SimpleNamespace(astream=stream), [], capture.state, review=review,
    ))
    assert text == "Initial report"


def test_writer_progress_publishes_only_safe_phases(capture):
    phases = []

    async def stream(_):
        yield AIMessageChunk(content=[{"type": "reasoning", "summary": [{"text": "PRIVATE"}]}])
        yield AIMessageChunk(content="Public report")

    async def write():
        recorder = reports.ReportRecorder.create(capture.state)
        recorder.start()
        try:
            status = SimpleNamespace(emit=lambda kind, *, phase: phases.append((kind, phase)))
            return await reports.write_report_draft(SimpleNamespace(astream=stream), [], recorder, status=status)
        finally:
            recorder.close()

    assert asyncio.run(write()) == "Public report"
    assert phases == [("running", "reasoning"), ("running", "writing")]
    assert "PRIVATE" not in json.dumps(capture.events)


@pytest.mark.parametrize("responses", [False, True])
def test_grok_truncated_writer_attempts_are_never_reviewed(capture, monkeypatch, responses):
    monkeypatch.setattr(reports, "wait_exponential_jitter", lambda: lambda _: 0)
    calls = 0
    reviewed = []

    async def stream(_):
        nonlocal calls
        calls += 1
        if calls < 4:
            yield AIMessageChunk(content="discard this")
            return
        metadata = {"status": "completed"} if responses else {"finish_reason": "stop"}
        yield AIMessageChunk(content="complete report", response_metadata=metadata)

    async def review(report, identity):
        reviewed.append(report)

    report, _ = asyncio.run(reports.stream_final_report(
        SimpleNamespace(model_name="grok-4.7", astream=stream, use_responses_api=responses),
        [], capture.state, review=review,
    ))
    assert report == "complete report" and reviewed == [report]
    assert calls == 4
    kinds = [event["kind"] for event in capture.events]
    assert kinds.count("failed") == 3 and kinds.count("finished") == 1


def test_reasoning_tool_fields_and_secrets_across_chunks_are_filtered(
    capture, monkeypatch
):
    monkeypatch.setenv("REPORT_TEST_API_KEY", "secret-that-spans-chunks")

    async def stream(_):
        yield AIMessageChunk(
            content=[
                {"type": "reasoning", "text": "PRIVATE REASONING"},
                {"type": "text", "text": "正文 secret-that-"},
            ],
            additional_kwargs={"reasoning_content": "PRIVATE FIELD"},
        )
        yield AIMessageChunk(content="spans-chunks 末尾")

    report, _ = asyncio.run(
        reports.stream_final_report(SimpleNamespace(astream=stream), [], capture.state)
    )
    assert report == "正文 [redacted] 末尾"
    assert "PRIVATE" not in json.dumps(capture.events)
    assert "secret-that" not in json.dumps(capture.events)


def test_storage_and_observer_failures_leave_business_output_usable(
    capture, monkeypatch
):
    monkeypatch.setattr(
        EventJournal,
        "append",
        lambda *args: (_ for _ in ()).throw(OSError("private path")),
    )
    monkeypatch.setattr(
        reports,
        "get_stream_writer",
        lambda: lambda _: (_ for _ in ()).throw(RuntimeError()),
    )

    async def stream(_):
        yield AIMessageChunk(content="可保留的报告")

    result, _ = asyncio.run(
        reports.stream_final_report(SimpleNamespace(astream=stream), [], capture.state)
    )
    assert result == "可保留的报告"
    page = capture.journal.read(capture.identity)
    assert page["gap"] and page["sealed"] and page["last_sequence"] == 3


def test_report_replay_is_separate_from_research_and_rejects_wrong_owner(capture):
    from deep_research.atlas_api import app

    async def stream(_):
        yield AIMessageChunk(content="独立正文")

    asyncio.run(
        reports.stream_final_report(SimpleNamespace(astream=stream), [], capture.state)
    )
    client = TestClient(app)
    path = f"/atlas/threads/{capture.identity.thread_id}/runs/{capture.identity.run_id}"
    query = "?research_id=research&turn_id=turn"
    page = client.get(path + "/report-events" + query).json()
    assert page["events"] == capture.events
    assert client.get(path + "/events" + query).json()["status"] == "missing"
    assert (
        client.get(path + "/report-events?research_id=another&turn_id=turn").status_code
        == 409
    )


def test_two_concurrent_writers_keep_distinct_identities(capture, monkeypatch):
    async def check():
        async def stream(messages):
            yield AIMessageChunk(content=messages[0])
            await asyncio.sleep(0)
            yield AIMessageChunk(content=" 结束")

        # Capture construction happens in each task's native config context.
        from contextvars import ContextVar

        current = ContextVar("test_report_config")
        monkeypatch.setattr(reports, "get_config", current.get)
        monkeypatch.setattr(reports, "get_stream_writer", lambda: lambda _: None)

        async def one(label):
            run = str(uuid4())
            current.set({"configurable": {"thread_id": str(uuid4()), "run_id": run}})
            text, owner = await reports.stream_final_report(
                SimpleNamespace(astream=stream), [label], capture.state
            )
            assert owner["report_run_id"] == run
            return text, owner

        result = await asyncio.gather(one("甲"), one("乙"))
        assert [text for text, _ in result] == ["甲 结束", "乙 结束"]
        assert (
            result[0][1]["report_writing_attempt_id"]
            != result[1][1]["report_writing_attempt_id"]
        )

    asyncio.run(check())


@pytest.mark.parametrize("boundary", ["native_context", "stream_writer", "foreign_usage"])
def test_report_journal_retains_owned_identity_without_native_stream_context(capture, monkeypatch, boundary):
    from deep_research.usage_accounting import usage_scope
    monkeypatch.setattr("deep_research.submission_journal.get_submission_journal", lambda: None)
    def unavailable():
        raise RuntimeError("native stream context unavailable")
    scope = nullcontext()
    if boundary == "native_context":
        monkeypatch.setattr(reports, "get_config", unavailable)
        monkeypatch.setattr(reports, "get_stream_writer", unavailable)
        scope = usage_scope(capture.state, "final_report_generation", thread_id=capture.identity.thread_id, run_id=capture.identity.run_id)
    elif boundary == "stream_writer":
        monkeypatch.setattr(reports, "get_stream_writer", unavailable)
    else:
        scope = usage_scope({"active_research_id": "foreign", "active_turn_id": "foreign"},
            "final_report_generation", thread_id="foreign-thread", run_id="foreign-run")
    generated, reviewed = [], []
    async def stream(_):
        generated.append(1)
        yield AIMessageChunk(content="# Complete report\n\nOriginal public body.")
    async def review(text, writing_attempt):
        finished = capture.journal.read(capture.identity)["events"][-1]
        assert finished["kind"] == "finished" and finished["writing_attempt_id"] == writing_attempt
        reviewed.append(text)
    with scope:
        text, identity = asyncio.run(reports.stream_final_report(
            SimpleNamespace(astream=stream), [], capture.state, review=review))
    assert generated == [1] and reviewed == [text]
    assert identity["report_run_id"] == capture.identity.run_id
    assert identity["report_attempt_id"] == (capture.identity.run_id if boundary == "native_context" else capture.attempt)
    stored = capture.journal.read(capture.identity)
    assert stored["sealed"] and not stored["gap"]
    assert all(row["research_id"] == "research" and row["turn_id"] == "turn" for row in stored["events"])


@pytest.mark.parametrize("mode", ["pass", "reject", "unavailable", "transport"])
def test_review_preserves_first_complete_draft_without_automatic_revision(capture, mode):
    calls, decisions = [], []

    async def stream(messages):
        calls.append(messages)
        if mode == "transport" and len(calls) == 1:
            yield AIMessageChunk(content="中断草稿")
            raise ConnectionError("interrupted")
        yield AIMessageChunk(content="原稿" if not messages else "修订稿")

    async def review(report, attempt_id):
        decisions.append((report, attempt_id))
        if mode == "unavailable":
            raise RuntimeError("review unavailable")
        if mode in {"reject", "transport"}:
            return ["Revise using source conditions"]
        return None

    async def run():
        return await reports.stream_final_report(SimpleNamespace(astream=stream), [], capture.state, review=review)

    if mode in {"reject", "unavailable", "transport"}:
        with pytest.raises((ValueError, RuntimeError)):
            asyncio.run(run())
    else:
        report, owner = asyncio.run(run())
        assert report == "原稿"
        assert owner["report_writing_attempt_id"] == decisions[-1][1]
    assert len(calls) == (2 if mode == "transport" else 1)
    assert len(decisions) == 1
    assert len({item["writing_attempt_id"] for item in capture.events if item["kind"] == "started"}) == len(calls)
    assert any(item.get("text") == "原稿" for item in capture.events)
    assert capture.events[-1]["kind"] == "finished"
    assert sum(item["kind"] == "failed" for item in capture.events) == (1 if mode == "transport" else 0)
    assert capture.journal.read(capture.identity)["sealed"]


@pytest.mark.parametrize("outcome", ["passed", "rejected", "timeout", "cancelled"])
def test_finished_body_is_delivered_before_same_run_review_and_survives_it(capture, outcome):
    import hashlib

    body = " \r\n# 原始报告 🌌\r\n\r\n证据与结论。\r\n "
    calls = []

    async def check():
        entered, release = asyncio.Event(), asyncio.Event()

        async def stream(_):
            calls.append("write")
            yield AIMessageChunk(content=body, response_metadata={"finish_reason": "stop"})

        async def review(candidate, writing_attempt_id):
            assert candidate == body.strip()
            assert writing_attempt_id == capture.events[-1]["writing_attempt_id"]
            entered.set()
            await release.wait()
            if outcome == "rejected":
                return ["Explicit revision required"]
            if outcome == "timeout":
                raise TimeoutError("private timeout")

        task = asyncio.create_task(reports.stream_final_report(
            SimpleNamespace(astream=stream), [], capture.state, review=review,
        ))
        await entered.wait()
        assert not task.done()
        finished = capture.events[-1]
        assert finished["kind"] == "finished"
        assert finished["offset"] == len(body.encode("utf-8"))
        assert finished["sha256"] == hashlib.sha256(body.strip().encode()).hexdigest()
        assert {event["run_id"] for event in capture.events} == {capture.identity.run_id}
        assert not capture.journal.read(capture.identity)["sealed"]
        if outcome == "cancelled":
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            release.set()
            if outcome in {"rejected", "timeout"}:
                with pytest.raises(ValueError if outcome == "rejected" else TimeoutError):
                    await task
            else:
                report, _ = await task
                assert report == body.strip()

    asyncio.run(check())
    assert calls == ["write"]
    assert [event["kind"] for event in capture.events] == ["started", "delta", "finished"]
    assert capture.journal.read(capture.identity)["sealed"]


def test_explicitly_truncated_non_grok_body_is_never_finished_or_reviewed(capture):
    calls, reviewed = [], []

    async def stream(_):
        calls.append("write")
        yield AIMessageChunk(content="Unfinished report", response_metadata={"finish_reason": "length"})

    async def review(*args):
        reviewed.append(args)

    with pytest.raises(reports.ReportGenerationError):
        asyncio.run(reports.stream_final_report(
            SimpleNamespace(astream=stream), [], capture.state, review=review,
        ))
    assert len(calls) == reports.MAX_WRITING_ATTEMPTS and reviewed == []
    assert not any(event["kind"] == "finished" for event in capture.events)
