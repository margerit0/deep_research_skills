"""C2–C6 at durable transactions and actual fake HTTP request boundaries."""

import asyncio
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI
import pytest

from deep_research.research_budget import profile_snapshot
from deep_research.submission_journal import SubmissionConflict, SubmissionJournal
from deep_research.usage_accounting import (
    UsageBudgetExceeded, advance_budget_stage, budget_snapshot,
    mark_dispatched, operation_scope, receipt_usage, record_local,
    release_operation, request_attempt, reserve_operation, settle_operation,
    summary_disabled, usage_scope,
)


BASELINE = json.loads((Path(__file__).parent / "fixtures/research-cost-baseline.json").read_text(encoding="utf-8"))


def test_c23_review_recorded_in_writing_is_counted_once_as_review():
    from deep_research.usage_stages import acceptance_stage, detailed_stage
    review = {"phase": "writing", "operation": "report_review", "kind": "model", "node_id": "final_report_generation"}
    assert detailed_stage(review) == acceptance_stage(review) == "review"
    assert acceptance_stage({**review, "phase": "revision"}) == "revision"
    assert detailed_stage({**review, "phase": "revision"}) == "review"
    assert detailed_stage({**review, "operation": "model_request"}) == "writing"


@pytest.fixture
def journal(tmp_path):
    return SubmissionJournal(tmp_path / "submissions.sqlite3")


def state(research="research", **policy):
    return {"active_research_id": research, "active_turn_id": "turn",
            "effective_config": {"research_budget": {**profile_snapshot("standard"), **policy}}}


def scope(journal, research="research", run="run", node="supervisor", **policy):
    return usage_scope(state(research, **policy), node, journal=journal, thread_id="thread", run_id=run)


def test_last_query_slot_and_duplicate_delivery_are_atomic(journal):
    def reserve(index):
        with scope(journal, query_limit=1, stage_query_limits=[1, 0, 0]):
            reservation = reserve_operation("query", ["task", index], "query", stage=0)
            if reservation.allowed:
                mark_dispatched(reservation)
            return reservation
    with ThreadPoolExecutor(max_workers=8) as pool:
        reservations = list(pool.map(reserve, range(16)))
    assert sum(row.allowed for row in reservations) == 1
    winner = next(row for row in reservations if row.allowed)
    with scope(journal, query_limit=1, stage_query_limits=[1, 0, 0]):
        with pytest.raises(UsageBudgetExceeded, match="cannot_release"):
            release_operation(winner)
        with pytest.raises(UsageBudgetExceeded, match="not_owned"):
            settle_operation(replace(winner, token="expired-holder"))
        settle_operation(winner)
        settle_operation(winner)
        assert budget_snapshot()["queries"] == {"used": 1, "reserved": 0, "remaining": 0}
    with scope(journal, research="another", query_limit=1, stage_query_limits=[1, 0, 0]):
        assert reserve_operation("query", "new", "query").allowed


def test_cancel_before_dispatch_releases_but_unknown_send_survives_restart(journal):
    with scope(journal, query_limit=1, stage_query_limits=[1, 0, 0]):
        reservation = reserve_operation("query", "cancelled", "query")
        release_operation(reservation)
        replacement = reserve_operation("query", "replacement", "query")
        mark_dispatched(replacement)
    reopened = SubmissionJournal(journal.path)
    with scope(reopened, query_limit=1, stage_query_limits=[1, 0, 0]):
        duplicate = reserve_operation("query", "replacement", "query")
        assert not duplicate.allowed and duplicate.status == "sent"
        assert not reserve_operation("query", "different", "query").allowed


def test_stage_carryover_cannot_borrow_from_the_future(journal):
    with scope(journal, query_limit=3, stage_query_limits=[1, 1, 1]):
        first = reserve_operation("query", "first", "query", stage=0)
        mark_dispatched(first)
        settle_operation(first)
        assert reserve_operation("query", "early", "query", stage=0).reason == "query_stage_exhausted"
        assert reserve_operation("query", "early", "query", stage=1).reason == "budget_stage_mismatch"
        advance_budget_stage(1)
        second = reserve_operation("query", "second", "query", stage=1)
        release_operation(second)
        advance_budget_stage(2)
        assert budget_snapshot()["queries"]["remaining"] == 2
        with pytest.raises(UsageBudgetExceeded, match="stage_invalid"):
            advance_budget_stage(0)


def test_queries_and_physical_search_retries_have_separate_counts(journal):
    with scope(journal):
        record_local("query", "reused", "cached")
        for query, attempts in (("empty", 1), ("retried", 3)):
            reservation = reserve_operation("query", query, "query")
            mark_dispatched(reservation)
            for ordinal in range(attempts):
                try:
                    with request_attempt(messages=query, operation="search"):
                        if ordinal < attempts - 1:
                            raise TimeoutError("private body must never be recorded")
                except TimeoutError:
                    pass
            settle_operation(reservation)
        totals = receipt_usage(journal, "thread", "research", "run")["run_totals"]
    assert (totals["new_queries"], totals["search_requests"], totals["retries"], totals["local_reuse"]) == (2, 4, 2, 1)


def test_final_summary_slot_is_atomic_at_the_actual_attempt(journal):
    def send(index):
        try:
            with scope(journal, node="tool_node", summary_limit=1):
                with operation_scope("page_summary", ["page", index]):
                    with request_attempt(SimpleNamespace(model_name="fixture")):
                        return True
        except UsageBudgetExceeded:
            return False
    with ThreadPoolExecutor(max_workers=6) as pool:
        assert sum(pool.map(send, range(12))) == 1
    snapshot = receipt_usage(journal, "thread", "research", "run")
    assert snapshot["run_totals"]["model_requests"] == 1
    assert snapshot["budget"]["summaries"]["remaining"] == 0


def test_three_incomplete_settlements_latch_disable_even_with_late_success(journal):
    with scope(journal, node="tool_node") as current:
        ledger = current.ledger
        # One request is already in flight before the three failures settle.
        pending = ledger.start_attempt(current, "page_summary", "in-flight", "summary", "revision")
        for index in range(3):
            attempt = ledger.start_attempt(current, "page_summary", index, "summary", "revision")
            ledger.finish_attempt(current, attempt, outcome="failed", reason="incomplete")
        ledger.finish_attempt(current, pending)
        assert summary_disabled("revision")
        with pytest.raises(UsageBudgetExceeded, match="disabled"):
            ledger.start_attempt(current, "page_summary", "after", "summary", "revision")
        assert ledger.start_attempt(current, "page_summary", "other-model", "summary", "other-revision")
    with scope(SubmissionJournal(journal.path), node="tool_node"):
        assert summary_disabled("revision")


def test_other_settled_request_breaks_incomplete_streak_and_late_tokens_do_not_reorder(journal):
    with scope(journal) as current:
        ledger = current.ledger
        for index in range(2):
            failed = ledger.start_attempt(current, "page_summary", index, "summary", "same-revision")
            ledger.finish_attempt(current, failed, outcome="failed", reason="incomplete")
        other = ledger.start_attempt(current, "compression", "other", "model", "same-revision")
        ledger.finish_attempt(current, other)
        for index in range(2, 4):
            failed = ledger.start_attempt(current, "page_summary", index, "summary", "same-revision")
            ledger.finish_attempt(current, failed, outcome="failed", reason="incomplete")
        assert not summary_disabled("same-revision")
        ledger.finish_attempt(current, other, usage={"input_tokens": 10})
        third = ledger.start_attempt(current, "page_summary", "third", "summary", "same-revision")
        ledger.finish_attempt(current, third, outcome="failed", reason="incomplete")
        assert summary_disabled("same-revision")


def test_expired_worker_cannot_dispatch_or_release_but_late_original_usage_can_settle(journal):
    import time
    from deep_research.event_journal import INSTANCE_ID
    with journal.connection() as db:
        db.execute("INSERT INTO research_tasks(id,thread_id,research_id,topic,status,owner) VALUES ('task','thread','research','topic','running',?)", (INSTANCE_ID,))
        db.execute("""INSERT INTO research_worker_jobs(id,task_id,turn_id,generation,status,payload,owner,lease_until)
            VALUES (1,'task','turn',0,'running','{}',?,?)""", (INSTANCE_ID, time.time() + 100))
    with usage_scope(state(), "tool_node", journal=journal, thread_id="thread", run_id="run", worker_job_id=1) as current:
        reservation = reserve_operation("query", "unsent", "query")
        pending = current.ledger.start_attempt(current, "page_summary", "sent", "summary", "revision")
        with journal.connection() as db:
            db.execute("UPDATE research_worker_jobs SET lease_until=0 WHERE id=1")
        with pytest.raises(UsageBudgetExceeded, match="lease_lost"):
            mark_dispatched(reservation)
        with pytest.raises(UsageBudgetExceeded, match="lease_lost"):
            release_operation(reservation)
        with pytest.raises(UsageBudgetExceeded, match="lease_lost"):
            with request_attempt(messages="never sent"):
                pytest.fail("stale worker cannot send")
        current.ledger.finish_attempt(current, pending, usage={"input_tokens": 10, "output_tokens": 5})
    result = receipt_usage(journal, "thread", "research", "run")
    assert result["run_totals"]["model_requests"] == 1
    assert result["run_totals"]["total_tokens"] == 15
    assert result["budget"]["queries"]["reserved"] == 1


def test_confirmed_unsent_reservation_transfers_to_current_accepted_resume(journal):
    from deep_research.event_journal import INSTANCE_ID
    saved = state()
    record = journal.reserve("thread", "turn", {"research_id": "research", "text": "question", "expected_turn_id": None}, saved["effective_config"])
    original = record["attempts"][0]
    with journal.connection() as db:
        db.execute("UPDATE attempts SET owner_id=? WHERE run_id=?", (INSTANCE_ID, original["run_id"]))
    with usage_scope(saved, "supervisor", journal=journal, thread_id="thread", run_id=original["run_id"], managed=True):
        first = reserve_operation("query", "same-step", "query")
    recovered = journal.reserve_recovery(record, "resume", original["run_id"], "checkpoint", "supervisor")
    latest = recovered["attempts"][-1]
    with journal.connection() as db:
        db.execute("UPDATE attempts SET owner_id=? WHERE run_id=?", (INSTANCE_ID, latest["run_id"]))
    with usage_scope(saved, "supervisor", journal=journal, thread_id="thread", run_id=latest["run_id"], managed=True):
        transferred = reserve_operation("query", "same-step", "query")
        assert transferred.allowed and transferred.id == first.id and transferred.token != first.token
        with pytest.raises(UsageBudgetExceeded, match="not_owned"):
            mark_dispatched(first)
        mark_dispatched(transferred)
        settle_operation(transferred)
        assert budget_snapshot()["queries"] == {"used": 1, "reserved": 0, "remaining": 23}


def test_cumulative_tokens_and_late_actual_cost_do_not_add_twice(journal):
    with scope(journal) as current:
        current.ledger.ensure(current)
        with current.ledger.connection() as db:
            db.execute("UPDATE research_usage_budgets SET rates=?", (json.dumps([BASELINE["fictional_rate"]]),))
        identifier = current.ledger.start_attempt(current, "model_request", "step", "model", "fixture-model")
        # Updating the same receipt twice is a snapshot replacement.
        current.ledger.finish_attempt(current, identifier, usage={"input_tokens": 500, "output_tokens": 100})
        final = {"input_tokens": 1000, "output_tokens": 200,
                 "input_tokens_details": {"cached_tokens": 400}, "output_tokens_details": {"reasoning_tokens": 50}}
        current.ledger.finish_attempt(current, identifier, usage=final)
        first = receipt_usage(journal, "thread", "research", "run")
        assert first["run_totals"]["total_tokens"] == 1200
        assert first["costs"]["run"]["estimated"][0]["amount"] == "2.4"
        current.ledger.finish_attempt(current, identifier, actual={"amount": "2.1", "currency": "TEST"})
        current.ledger.finish_attempt(current, identifier, actual={"amount": "2.1", "currency": "TEST"})
        after = receipt_usage(journal, "thread", "research", "run")
        assert after["run_totals"]["model_requests"] == 1
        assert after["run_totals"]["total_tokens"] == 1200
        assert after["costs"]["run"]["estimated"] == []
        assert after["costs"]["run"]["actual"][0]["amount"] == "2.1"


def test_local_and_reserved_operations_keep_task_and_logical_phase(journal):
    from deep_research.research_events import researcher_task

    with scope(journal):
        with researcher_task("call-a", "Direction A", 1, task_id="task-a"):
            record_local("page_summary", "original-page", outcome="original")
            with operation_scope("compression", "compressed", phase="compression"):
                record_local("compression", "compressed", outcome="cached")
            query = reserve_operation("search", "query-a", dimension="query")
            mark_dispatched(query)
            settle_operation(query)
        with researcher_task("call-b", "Direction B", 1, task_id="task-b"):
            with operation_scope("report_review", "reuse", phase="verification"):
                record_local("report_review", "reuse", outcome="cached")
    with journal.connection() as db:
        records = {(row["operation"], row["phase"], row["task_id"]) for row in db.execute("SELECT * FROM research_usage_operations")}
    assert records == {("page_summary", "page_summary", "task-a"),
                       ("compression", "compression", "task-a"),
                       ("search", "search", "task-a"),
                       ("report_review", "verification", "task-b")}
    totals = receipt_usage(journal, "thread", "research", "run")["run_totals"]
    assert (totals["model_requests"], totals["local_reuse"], totals["original_reads"], totals["new_queries"]) == (0, 2, 1, 1)


@pytest.mark.parametrize("provider,window,expected", [
    ("fixture", {"valid_from": "2025-01-01T00:00:00Z", "valid_until": "2025-01-02T00:00:00Z"}, "2.4"),
    ("fixture", {"valid_from": "2025-01-02T00:00:00Z"}, None),
    ("fixture", {"valid_until": "2025-01-01T00:00:00Z"}, None),
    ("fixture", {"valid_from": "2025-01-01T00:00:00"}, None),
    ("other-provider", {}, None),
])
def test_estimated_rates_match_provider_and_actual_dispatch_time(journal, monkeypatch, provider, window, expected):
    monkeypatch.setattr("deep_research.usage_accounting.time.time", lambda: 1735689600)
    rate = {**BASELINE["fictional_rate"], "provider": provider, **window}
    with usage_scope(state(), "supervisor", journal=journal, thread_id="thread", run_id="run", rates=[rate]) as current:
        attempt = current.ledger.start_attempt(current, "model_request", "priced", "model", "fixture-model", "fixture")
        current.ledger.mark_attempt_sent(current, attempt)
        # Settlement may happen after the tariff changed; use dispatch time.
        monkeypatch.setattr("deep_research.usage_accounting.time.time", lambda: 1735862400)
        current.ledger.finish_attempt(current, attempt, usage={"input_tokens": 1000, "output_tokens": 200, "cache_read_tokens": 400})
    costs = receipt_usage(journal, "thread", "research", "run")["costs"]["run"]
    assert ([item["amount"] for item in costs["estimated"]] or [None]) == [expected]
    assert costs["unknown_requests"] == int(expected is None)


def test_invalid_optional_price_and_usage_details_preserve_known_request(journal):
    rate = {**BASELINE["fictional_rate"], "currency": {"invalid": "currency"}}
    with usage_scope(state(), "supervisor", journal=journal, thread_id="thread", run_id="run", rates=[rate]) as current:
        attempt = current.ledger.start_attempt(current, "model_request", "missing-details", "model", "fixture-model")
        current.ledger.finish_attempt(current, attempt, usage={"input_tokens": 1000, "output_tokens": 200,
                                      "input_tokens_details": "unavailable", "output_tokens_details": ["unavailable"]},
                                      actual={"amount": "2.1", "currency": ""})
    snapshot = receipt_usage(journal, "thread", "research", "run")
    assert snapshot["run_totals"]["model_requests"] == 1
    assert snapshot["run_totals"]["total_tokens"] == 1200
    assert snapshot["run_totals"]["cache_read_tokens"] is None
    assert snapshot["run_totals"]["reasoning_tokens"] is None
    assert snapshot["costs"]["run"] == {"actual": [], "estimated": [], "unknown_requests": 1}


def test_missing_zero_mixed_currency_and_hidden_retry_coverage(journal):
    with scope(journal) as current:
        for index, tokens, amount, hidden in (
            (0, {"input_tokens": 0, "output_tokens": 0}, {"amount": "0", "currency": "USD"}, False),
            (1, {"input_tokens": 10}, {"amount": "1.25", "currency": "EUR"}, True),
            (2, {}, None, False),
        ):
            identifier = current.ledger.start_attempt(current, "model_request", index, "model", "unknown-model")
            current.ledger.finish_attempt(current, identifier, usage=tokens, actual=amount, hidden_retries=hidden)
        current.ledger.start_attempt(current, "model_request", "crashed-send", "model", "unknown-model")
        snapshot = receipt_usage(journal, "thread", "research", "run")
        assert snapshot["run_totals"]["input_tokens"] == 10
        assert snapshot["run_totals"]["output_tokens"] == 0
        assert snapshot["run_totals"]["unknown_requests"] == 1
        assert snapshot["coverage"] == {"complete": False, "requests_observed": 3,
            "token_complete_requests": 1, "token_incomplete_requests": 2, "unknown_dispatches": 1, "hidden_retry_requests": 1}
        assert {row["currency"] for row in snapshot["costs"]["run"]["actual"]} == {"USD", "EUR"}
        assert snapshot["costs"]["run"]["unknown_requests"] == 2


def test_historical_initial_and_two_independent_actions_replay_exactly(journal):
    historical = {"active_research_id": "research", "active_turn_id": "turn", "effective_config": {}}
    with usage_scope(historical, "supervisor", journal=journal, thread_id="thread", run_id="initial") as current:
        for phase, count in BASELINE["initial"]["model_attempts"].items():
            for index in range(count):
                part = replace(current, phase=phase)
                identifier = current.ledger.start_attempt(part, "model_request", [phase, index], "model", "historical")
                current.ledger.finish_attempt(part, identifier)
    assert receipt_usage(journal, "thread", "research", "initial")["run_totals"]["model_requests"] == 196
    for name in ("revision_a", "revision_b"):
        fixture = BASELINE[name]
        with usage_scope(historical, "final_report_generation", journal=journal, thread_id="thread", run_id=name) as current:
            for index in range(fixture["review_final"]):
                identifier = current.ledger.start_attempt(current, "report_review", [name, index], "model", "historical")
                current.ledger.finish_attempt(current, identifier)
                current.ledger.finish_attempt(current, identifier)
                if index + 1 == fixture["review_before"]:
                    assert receipt_usage(journal, "thread", "research", name)["run_totals"]["model_requests"] == fixture["review_before"]
            identifier = current.ledger.start_attempt(current, "report_generation", name, "model", "historical")
            current.ledger.finish_attempt(current, identifier)
            for index in range(fixture["local_reuse"]):
                record_local("report_review", [name, "cache", index], "cached")
        result = receipt_usage(journal, "thread", "research", name)
        assert result["run_totals"]["model_requests"] == fixture["review_final"] + 1
        assert result["run_totals"]["search_requests"] == 0
        assert result["run_totals"]["local_reuse"] == fixture["local_reuse"]
    result = receipt_usage(journal, "thread", "research", "revision_b")
    assert result["research_totals"]["model_requests"] == 196 + 21 + 43
    assert result["budget"] is None
    assert result["costs"]["research"]["unknown_requests"] == 260


def test_c3_public_replay_separates_preresearch_and_counts_sent_attempts_once(journal):
    """Synthetic A counters use no rate, provider, network or historical DB."""
    phases = [("brief", 1, 3668), ("supervisor", 4, 30890), ("investigation", 20, 153493),
              ("page_summary", 4, 45802), ("compression", 7, 207723),
              ("writing", 1, 54417), ("verification", 20, 493434)]
    state = {"active_research_id": "public-c3", "active_turn_id": "formal-turn", "effective_config": {}}
    incoming_left, cache_left = 626422, 93412
    with usage_scope(state, "write_research_brief", journal=journal, thread_id="public-thread", run_id="formal") as current:
        for phase, count, total in phases:
            incoming = incoming_left if phase == "verification" else total * 626422 // 989427
            incoming_left -= incoming
            for index in range(count):
                part = replace(current, phase=phase)
                correction = phase == "verification" and index >= 18
                logical_index = index - 18 if correction else 0 if phase == "page_summary" else index
                identifier = current.ledger.start_attempt(part, "model_request", [phase, logical_index],
                    "summary" if phase == "page_summary" else "model", "public-model",
                    mode="correction" if correction else "native")
                current.ledger.mark_attempt_sent(part, identifier)
                tokens = total // count + int(index < total % count)
                input_tokens = incoming // count + int(index < incoming % count)
                cached = min(input_tokens, cache_left)
                cache_left -= cached
                usage = {"input_tokens": input_tokens, "output_tokens": tokens - input_tokens,
                         "total_tokens": tokens, "cache_read_tokens": cached}
                failed = phase == "page_summary" and index < 3
                for _ in range(2):
                    current.ledger.finish_attempt(part, identifier, usage=usage,
                        outcome="failed" if failed else "completed",
                        reason="incomplete" if failed else None)
        for index in range(24):
            identifier = current.ledger.start_attempt(current, "search", ["formal", index], "search", None)
            current.ledger.mark_attempt_sent(current, identifier)
            for _ in range(2):
                current.ledger.finish_attempt(current, identifier)
        for index in range(18):
            record_local("model_request", ["cached-review", index], "cached")
    assert incoming_left == cache_left == 0
    formal = receipt_usage(journal, "public-thread", "public-c3", "formal")
    totals = formal["run_totals"]
    assert (totals["model_requests"], totals["search_requests"], totals["total_tokens"]) == (57, 24, 989427)
    assert (totals["input_tokens"], totals["output_tokens"], totals["cache_read_tokens"]) == (626422, 363005, 93412)
    assert totals["corrections"] == 2 and totals["local_reuse"] == 18
    assert totals["failed_requests"] == 3 and totals["retries"] == 5
    assert formal["costs"]["run"] == {"actual": [], "estimated": [], "unknown_requests": 81}
    observed = {row["phase"]: row["totals"] for row in formal["by_stage"] if row["operation"] == "model_request"}
    assert all((observed[phase]["model_requests"], observed[phase]["total_tokens"]) == (count, tokens)
               for phase, count, tokens in phases)
    with usage_scope({**state, "active_turn_id": "pre-turn"}, "clarify_with_user", journal=journal,
                     thread_id="public-thread", run_id="preresearch") as current:
        for index in range(2):
            identifier = current.ledger.start_attempt(current, "model_request", ["pre", index], "model", "public-model")
            current.ledger.mark_attempt_sent(current, identifier)
            current.ledger.finish_attempt(current, identifier, usage={"input_tokens": 4000, "output_tokens": 1413})
            identifier = current.ledger.start_attempt(current, "search", ["pre", index], "search", None)
            current.ledger.mark_attempt_sent(current, identifier)
            current.ledger.finish_attempt(current, identifier)
    result = receipt_usage(journal, "public-thread", "public-c3", "formal")
    assert result["run_totals"] == formal["run_totals"]
    assert (result["research_totals"]["model_requests"], result["research_totals"]["search_requests"],
            result["research_totals"]["total_tokens"]) == (59, 26, 1000253)
    assert result["costs"]["research"] == {"actual": [], "estimated": [], "unknown_requests": 85}
    assert result["budget"] is None


def test_actual_http_retries_and_final_stream_usage(journal, monkeypatch):
    from deep_research.model_transport import invoke_with_stream_retry
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setattr("deep_research.model_transport.wait_exponential_jitter", lambda **_: lambda _: 0)
    calls = []
    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            raise httpx.ReadTimeout("private input", request=request)
        values = [
            {"choices": [{"index": 0, "delta": {"role": "assistant", "content": "done"}, "finish_reason": None}]},
            {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
            {"choices": [], "usage": {"prompt_tokens": 500, "completion_tokens": 100, "total_tokens": 600}},
            {"choices": [], "usage": {"prompt_tokens": 1000, "completion_tokens": 200, "total_tokens": 1200,
                "prompt_tokens_details": {"cached_tokens": 400}, "completion_tokens_details": {"reasoning_tokens": 50}}},
        ]
        for value in values:
            value.update(id="completion", object="chat.completion.chunk", model="fixture", created=1)
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"},
            text="".join("data: " + json.dumps(value) + "\n\n" for value in values) + "data: [DONE]\n\n")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        model = ChatOpenAI(model="fixture", api_key="fake", base_url="https://example.invalid/v1", http_client=client, max_retries=2)
        with scope(journal):
            assert invoke_with_stream_retry(model, "PRIVATE INPUT SHOULD NOT BE SAVED").content == "done"
    result = receipt_usage(journal, "thread", "research", "run")
    assert len(calls) == result["run_totals"]["model_requests"] == 2
    assert result["run_totals"]["retries"] == 1
    assert result["run_totals"]["total_tokens"] == 1200
    assert result["run_totals"]["cache_read_tokens"] == 400
    assert all(request.headers.get("x-stainless-retry-count", "0") == "0" for request in calls)
    with journal.connection() as db:
        saved = json.dumps([dict(row) for row in db.execute("SELECT * FROM research_usage_operations")])
    assert "PRIVATE" not in saved and "example.invalid" not in saved


@pytest.fixture
def summary_pipeline(monkeypatch):
    monkeypatch.setenv("SUMMARIZATION_MODEL", "fixture")
    monkeypatch.setenv("SUMMARIZATION_PROVIDER", "openai")
    monkeypatch.setenv("SUMMARIZATION_STRUCTURED_OUTPUT_STRATEGY", "native")
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("ATLAS_SUBMISSIONS_ENABLED", "false")
    for name in ("LLM_API_KEY", "OPENAI_API_KEY", "TAVILY_API_KEY"):
        monkeypatch.setenv(name, "offline-fixture-key")
    from deep_research import page_summaries, utils

    monkeypatch.setattr(page_summaries, "_cache", OrderedDict())
    return page_summaries, utils


@pytest.mark.parametrize("outcome", ["complete", "incomplete", "disconnected"])
def test_page_summary_pipeline_keeps_final_cumulative_usage(journal, monkeypatch, summary_pipeline, outcome):
    from deep_research.run_configuration import active_model_revision

    pages, utils = summary_pipeline
    values = [{"choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [{
        "index": 0, "id": "summary-call", "type": "function", "function": {
            "name": "Summary", "arguments": json.dumps({"summary": "An offline summary", "key_excerpts": "An offline quotation"}),
        },
    }]}, "finish_reason": None}]}]
    if outcome != "disconnected":
        values.append({"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls" if outcome == "complete" else "length"}]})
    values.extend([
        {"choices": [], "usage": {"prompt_tokens": 500, "completion_tokens": 100, "total_tokens": 600}},
        {"choices": [], "usage": {"prompt_tokens": 1000, "completion_tokens": 200, "total_tokens": 1200,
            "prompt_tokens_details": {"cached_tokens": 400}, "completion_tokens_details": {"reasoning_tokens": 50}}},
    ])
    for value in values:
        value.update(id="summary-completion", object="chat.completion.chunk", model="fixture", created=1)
    payload = "".join("data: " + json.dumps(value) + "\n\n" for value in values)
    calls = []

    class DisconnectedSummaryStream(httpx.SyncByteStream):
        def __iter__(self):
            yield payload.encode()
            raise httpx.ReadError("Offline summary stream interrupted")

    def handler(request):
        calls.append(request)
        if outcome == "disconnected":
            return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, stream=DisconnectedSummaryStream())
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, text=payload + "data: [DONE]\n\n")

    rate = {**BASELINE["fictional_rate"], "model_revision": active_model_revision("SUMMARIZATION")}
    body = "An offline original paragraph with a documented condition. " * 200
    url = "https://example.org/summary-usage"
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        model = ChatOpenAI(model="fixture", api_key="offline-fixture-key", base_url="https://example.invalid/v1",
                           http_client=client, max_retries=0)
        monkeypatch.setattr(utils, "summarization_model", model)
        with usage_scope(state(), "tool_node", journal=journal, thread_id="thread", run_id="run", rates=[rate]):
            results = pages.process_pages({url: {"title": "Offline page", "raw_content": body, "content": "Offline snippet", "score": 1}},
                                          lambda text: utils.summarize_webpage_content(text, propagate=True))
    snapshot = receipt_usage(journal, "thread", "research", "run")
    totals = snapshot["run_totals"]
    assert len(calls) == totals["model_requests"] == 1
    assert json.loads(calls[0].content)["stream"] is True
    assert totals["total_tokens"] == 1200
    assert (totals["input_tokens"], totals["output_tokens"], totals["cache_read_tokens"], totals["reasoning_tokens"]) == (1000, 200, 400, 50)
    assert totals["unknown_requests"] == 0 and totals["retries"] == 0
    assert totals["failed_requests"] == int(outcome != "complete")
    assert snapshot["budget"]["summaries"] == {"used": 1, "reserved": 0, "remaining": 23}
    assert snapshot["costs"]["run"]["estimated"][0]["amount"] == "2.4"
    assert snapshot["costs"]["run"]["unknown_requests"] == 0
    assert ("An offline summary" in results[url]["content"]) == (outcome == "complete")
    if outcome != "complete":
        assert "实际来源原文" in results[url]["content"]


def test_c23_two_page_operations_four_transfers_three_incomplete_and_late_success(journal, monkeypatch, summary_pipeline):
    """Exercise actual streaming, pipeline retries and the durable budget together."""
    import threading
    from deep_research.run_configuration import active_model_revision
    pages, utils = summary_pipeline
    first_b, second_a, second_b, third_settled = (threading.Event() for _ in range(4))
    lock, counts, calls = threading.Lock(), {"PAGE-A": 0, "PAGE-B": 0}, []
    monkeypatch.setattr(pages.random, "uniform", lambda *_: 0)

    def handler(request):
        label = "PAGE-A" if "PAGE-A" in request.content.decode() else "PAGE-B"
        with lock:
            counts[label] += 1
            ordinal = counts[label]
            calls.append((label, ordinal))
        if (label, ordinal) == ("PAGE-A", 1):
            assert first_b.wait(5)
        elif (label, ordinal) == ("PAGE-B", 1):
            first_b.set()
            assert second_a.wait(5)
        elif label == "PAGE-A":
            second_a.set()
            assert second_b.wait(5)
        else:
            second_b.set()
            assert third_settled.wait(5)
        complete = (label, ordinal) == ("PAGE-B", 2)
        values = [{"choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [{
            "index": 0, "id": "summary", "type": "function", "function": {
                "name": "Summary", "arguments": json.dumps({"summary": "Complete PAGE-B summary", "key_excerpts": "Original condition"})}}]},
            "finish_reason": None}]},
            *([{"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]}] if complete else []),
            {"choices": [], "usage": {"prompt_tokens": 400, "completion_tokens": 100, "total_tokens": 500}}]
        for value in values:
            value.update(id="summary", object="chat.completion.chunk", model="fixture", created=1)
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"},
            text="".join("data: " + json.dumps(value) + "\n\n" for value in values) + "data: [DONE]\n\n")

    def summarize(body):
        try:
            return utils.summarize_webpage_content(body, propagate=True)
        except Exception:
            if "PAGE-A" in body and counts["PAGE-A"] == 2:
                third_settled.set()
            raise

    originals = {f"https://example.org/{label}": {"title": label, "score": 1,
        "raw_content": label + " documented original condition. " * 400, "content": label} for label in counts}
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        model = ChatOpenAI(model="fixture", api_key="offline-fixture-key", base_url="https://example.invalid/v1",
                           http_client=client, max_retries=0)
        monkeypatch.setattr(utils, "summarization_model", model)
        with usage_scope(state(), "tool_node", journal=journal, thread_id="thread", run_id="run", rates=[]):
            results = pages.process_pages(originals, summarize, attempts=2)
            assert summary_disabled(active_model_revision("SUMMARIZATION")), receipt_usage(journal, "thread", "research", "run")
    snapshot = receipt_usage(journal, "thread", "research", "run")
    assert counts == {"PAGE-A": 2, "PAGE-B": 2} and len(calls) == 4
    assert snapshot["run_totals"]["model_requests"] == 4
    assert snapshot["run_totals"]["retries"] == 2 and snapshot["run_totals"]["failed_requests"] == 3
    assert snapshot["run_totals"]["total_tokens"] == 2000
    assert snapshot["budget"]["summaries"] == {"used": 4, "reserved": 0, "remaining": 20}
    assert snapshot["costs"]["run"] == {"actual": [], "estimated": [], "unknown_requests": 4}
    assert "实际来源原文" in results["https://example.org/PAGE-A"]["content"]
    assert "Complete PAGE-B summary" in results["https://example.org/PAGE-B"]["content"]
    assert len(pages._cache) == 1
    with journal.connection() as db:
        assert db.execute("SELECT COUNT(*) FROM research_usage_operations WHERE operation='page_summary'").fetchone()[0] == 2
        assert [tuple(row) for row in db.execute("SELECT ordinal,is_retry,status FROM research_usage_attempts ORDER BY rowid")] == [
            (1, 0, "failed"), (1, 0, "failed"), (2, 1, "failed"), (2, 1, "completed")]


def test_scoping_collect_keeps_one_logical_search_across_decreasing_timeouts(journal, monkeypatch):
    from deep_research import scoping_reads
    from tavily import AsyncTavilyClient

    calls, events = [], []

    async def handler(request):
        calls.append((json.loads(request.content)["query"], request.extensions["timeout"]["read"]))
        if len(calls) == 1:
            raise httpx.ReadTimeout("Offline search timed out", request=request)
        return httpx.Response(200, json={"results": [{"title": "Offline source", "url": "https://example.org/scoping", "content": "An offline source result"}]})

    client = AsyncTavilyClient(api_key="offline-fixture-key", api_base_url="https://example.invalid")
    client._client_creator = lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://example.invalid")
    monkeypatch.setattr(scoping_reads, "AsyncTavilyClient", lambda **_: client)
    monkeypatch.setattr("deep_research.call_retries.RETRY_DELAYS", (0,))
    now = 0

    def clock():
        nonlocal now
        now += 0.5
        return now

    async def collect():
        with scope(journal, node="clarify_with_user"):
            reads = scoping_reads.Reads({}, lambda kind, **data: events.append((kind, data)), clock)
            reads.remaining = 60
            await reads.collect(["offline topic"], [])
            first = receipt_usage(journal, "thread", "research", "run")
            assert first["run_totals"]["search_requests"] == 2
            assert first["run_totals"]["retries"] == 1
            assert first["run_totals"]["failed_requests"] == 1
            with journal.connection() as db:
                assert db.execute("SELECT COUNT(*) FROM research_usage_operations").fetchone()[0] == 1
                assert [tuple(row) for row in db.execute("SELECT ordinal,is_retry,status FROM research_usage_attempts ORDER BY ordinal")] == [(1, 0, "failed"), (2, 1, "completed")]
            await reads.collect(["another offline topic"], [])

    asyncio.run(collect())
    snapshot = receipt_usage(journal, "thread", "research", "run")
    assert [query for query, _ in calls] == ["offline topic", "offline topic", "another offline topic"]
    assert calls[0][1] > calls[1][1] > 0
    assert snapshot["run_totals"]["search_requests"] == 3 and snapshot["run_totals"]["retries"] == 1
    assert snapshot["budget"]["queries"]["used"] == 0
    assert [data["attempts"] for kind, data in events if kind == "completed"] == [2, 1]
    with journal.connection() as db:
        assert db.execute("SELECT COUNT(*) FROM research_usage_operations").fetchone()[0] == 2


def test_sdk_admission_timeout_never_consumes_an_outbound_summary(journal):
    from langchain_core.rate_limiters import BaseRateLimiter
    class RejectBeforeSend(BaseRateLimiter):
        def acquire(self, *, blocking=True):
            raise TimeoutError("Summary expired before model admission")
        async def aacquire(self, *, blocking=True):
            raise TimeoutError("Summary expired before model admission")
    calls = []
    with httpx.Client(transport=httpx.MockTransport(lambda request: calls.append(request))) as client:
        model = ChatOpenAI(model="fixture", api_key="fake", base_url="https://example.invalid/v1",
                           http_client=client, max_retries=0, rate_limiter=RejectBeforeSend())
        with scope(journal, summary_limit=1):
            for index in range(3):
                with operation_scope("page_summary", ["page", index]):
                    with pytest.raises(TimeoutError, match="before model admission"):
                        with request_attempt(model, "page"):
                            model.invoke("page")
            result = receipt_usage(journal, "thread", "research", "run")
    assert calls == []
    assert result["run_totals"]["model_requests"] == 0
    assert result["run_totals"]["unknown_requests"] == 0
    assert result["budget"]["summaries"] == {"used": 0, "reserved": 0, "remaining": 1}
    assert result["costs"]["run"]["unknown_requests"] == 0


def test_retry_receipts_keep_actual_run_identity_when_logical_operation_is_reused(journal):
    with scope(journal, run="original") as original:
        identifier = original.ledger.start_attempt(original, "model_request", "stable", "model", "revision")
        original.ledger.mark_attempt_sent(original, identifier)
        original.ledger.finish_attempt(original, identifier, outcome="failed", reason="connection")
        resumed = replace(original, run_id="resumed", attempt_id="second-attempt")
        second = resumed.ledger.start_attempt(resumed, "model_request", "stable", "model", "revision")
        resumed.ledger.mark_attempt_sent(resumed, second)
        resumed.ledger.finish_attempt(resumed, second)
    first = receipt_usage(journal, "thread", "research", "original")
    last = receipt_usage(journal, "thread", "research", "resumed")
    assert first["run_totals"]["model_requests"] == last["run_totals"]["model_requests"] == 1
    assert first["run_totals"]["retries"] == 0 and last["run_totals"]["retries"] == 1
    assert last["research_totals"]["model_requests"] == 2
    with journal.connection() as db:
        assert db.execute("SELECT run_id,accepted_attempt_id FROM research_usage_attempts WHERE id=?", (second,)).fetchone()["accepted_attempt_id"] == "second-attempt"


def test_final_stream_message_cost_is_observed_after_cumulative_tokens(journal):
    with scope(journal):
        with request_attempt(messages="stream") as observed:
            observed.observe_stream(AIMessage(content="", usage_metadata={"input_tokens": 1000, "output_tokens": 200, "total_tokens": 1200}))
            observed.observe(AIMessage(content="complete", usage_metadata={"input_tokens": 1500, "output_tokens": 300, "total_tokens": 1800},
                                       response_metadata={"actual_cost": {"amount": "2.1", "currency": "TEST"}}))
    result = receipt_usage(journal, "thread", "research", "run")
    assert result["run_totals"]["total_tokens"] == 1200
    assert result["costs"]["run"]["actual"][0]["amount"] == "2.1"


def test_new_budget_without_writable_journal_fails_closed(monkeypatch):
    monkeypatch.setattr("deep_research.submission_journal.atlas_run_config", lambda: None)
    with usage_scope(state(), "supervisor"):
        assert reserve_operation("query", "step", "query").reason == "budget_journal_unavailable"
        with pytest.raises(UsageBudgetExceeded, match="unavailable"):
            with request_attempt(messages="prompt"):
                pytest.fail("request must never be sent")


def test_recovery_parent_hash_is_bound_to_the_accepted_attempt(journal):
    record = journal.reserve("thread", "turn", {"research_id": "research", "text": "question", "expected_turn_id": None})
    parent = record["attempts"][0]["run_id"]
    args = (record, "action", parent, "checkpoint", "final_report_generation")
    saved = journal.reserve_recovery(*args, kind="review", report_sha256="a" * 64)
    assert journal.reserve_recovery(*args, kind="review", report_sha256="a" * 64) == saved
    with pytest.raises(SubmissionConflict, match="payload_conflict"):
        journal.reserve_recovery(*args, kind="review", report_sha256="b" * 64)
    assert journal.get("thread", "turn")["attempts"][-1]["report_sha256"] == "a" * 64


@pytest.mark.parametrize("status,metered,new_command,allowed", [
    ("reserved", True, False, True),
    ("reserved", False, False, False),
    ("sent", True, False, False),
    ("unknown", True, False, False),
    ("reserved", True, True, False),
])
def test_only_fenced_unsent_metered_request_can_resume(journal, status, metered, new_command, allowed):
    """An accepted resume releases no request that may already have been sent."""
    snapshot = state()
    record = journal.reserve("thread", "turn", {"research_id": "research", "text": "question", "expected_turn_id": None},
                             snapshot["effective_config"])
    parent = record["attempts"][-1]
    record = journal.reserve_recovery(record, "report-command", parent["run_id"], "checkpoint", "final_report_generation",
                                      kind="review", report_policy_version=2, report_action="revise_report")
    command = record["attempts"][-1]
    journal.enter_node(command["run_id"], "thread", "final_report_generation", snapshot)
    with usage_scope(snapshot, "final_report_generation", journal=journal, thread_id="thread", run_id=command["run_id"], managed=True) as old:
        attempt = old.ledger.start_attempt(old, "report_generation", "same-step", "model", "revision")
        if metered:
            old.ledger.meter_attempt(old, attempt)
        if status == "sent":
            old.ledger.mark_attempt_sent(old, attempt)
        elif status == "unknown":
            with journal.connection() as db:
                db.execute("UPDATE research_usage_attempts SET status='unknown' WHERE id=?", (attempt,))
        with pytest.raises(UsageBudgetExceeded, match="request_receipt_unknown"):
            old.ledger.start_attempt(old, "report_generation", "same-step", "model", "revision")
    record = journal.reserve_recovery(record, "accepted-resume", command["run_id"], "checkpoint", "final_report_generation",
                                      kind="review" if new_command else "resume")
    resumed = record["attempts"][-1]
    reopened = SubmissionJournal(journal.path)
    reopened.enter_node(resumed["run_id"], "thread", "final_report_generation", snapshot)
    with usage_scope(snapshot, "final_report_generation", journal=reopened, thread_id="thread", run_id=resumed["run_id"], managed=True) as current:
        if allowed:
            next_attempt = current.ledger.start_attempt(current, "report_generation", "same-step", "model", "revision")
            with reopened.connection() as db:
                prior = dict(db.execute("SELECT * FROM research_usage_attempts WHERE id=?", (attempt,)).fetchone())
                later = dict(db.execute("SELECT * FROM research_usage_attempts WHERE id=?", (next_attempt,)).fetchone())
            assert (prior["status"], prior["reason"], prior["known_sent"]) == ("released", "resume_before_transport", 0)
            assert later["run_id"] == resumed["run_id"] and later["is_retry"] == 0
            current.ledger.release_attempt(current, next_attempt)
        else:
            with pytest.raises(UsageBudgetExceeded, match="request_receipt_unknown"):
                current.ledger.start_attempt(current, "report_generation", "same-step", "model", "revision")
    with pytest.raises(UsageBudgetExceeded, match="execution_owner_lost"):
        old.ledger.start_attempt(old, "report_generation", "same-step", "model", "revision")
    assert receipt_usage(reopened, "thread", "research", resumed["run_id"])["run_totals"]["model_requests"] == 0
