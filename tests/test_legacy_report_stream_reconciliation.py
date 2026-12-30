"""Reconcile only a proved incomplete legacy stream, before native recovery."""

from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import pytest

from deep_research.event_journal import EventIdentity, EventJournal
from deep_research import report_streaming as streaming
from deep_research.submission_journal import SubmissionJournal, digest
from deep_research.usage_accounting import UsageBudgetExceeded, UsageLedger, UsageScope


@pytest.fixture
def interrupted(tmp_path, monkeypatch):
    journal = SubmissionJournal(tmp_path / "submissions.sqlite3")
    state = {"active_research_id": "research", "active_turn_id": "turn", "notes": ["Retained research"],
             "research_status": "running", "research_phase": "writing"}
    record = journal.reserve("thread", "turn", {"research_id": "research", "text": "Compare conditions",
                                               "expected_turn_id": None})
    parent = record["attempts"][-1]
    journal.enter_node(parent["run_id"], "thread", "final_report_generation", state)
    ledger = UsageLedger(journal)
    scope = UsageScope(ledger, "thread", "research", "turn", parent["run_id"], "turn", "turn",
                       "final_report_generation", "writing", None, managed=True)
    ledger.ensure(scope)
    request = ledger.start_attempt(scope, "report_generation", "writer-input", "model", "writer-revision")
    ledger.meter_attempt(scope, request)
    ledger.mark_attempt_sent(scope, request)
    reports = EventJournal(tmp_path / "reports.sqlite3")
    identity = EventIdentity("thread", parent["run_id"], "research", "turn")
    reports.begin(identity)
    recorder = streaming.ReportRecorder(identity, "turn", lambda _: None, journal=reports)
    recorder.start()
    recorder.delta("Received partial manuscript")
    with reports.connection() as db:
        db.execute("UPDATE event_runs SET owner_id='terminated-instance'")
    with journal.connection() as db:
        db.execute("UPDATE attempts SET owner_id='terminated-instance'")
    record = journal.get("thread", "turn")
    parent = record["attempts"][-1]
    record = journal.reserve_recovery(record, str(uuid4()), parent["run_id"], str(uuid4()), "final_report_generation")
    native = {"thread_id": "thread", "run_id": parent["run_id"], "status": "interrupted",
              "metadata": {"atlas_research_id": "research", "atlas_turn_id": "turn", "atlas_attempt_id": "turn"}}
    monkeypatch.setattr(streaming, "get_report_journal", lambda: reports)
    return SimpleNamespace(journal=journal, state=state, record=record, parent=parent, native=native,
                           ledger=ledger, scope=scope, request=request, reports=reports, recorder=recorder)


def settle(f):
    return streaming.settle_interrupted_legacy_writer(f.journal, f.record, f.parent, f.native, f.state)


def request_row(f):
    with f.ledger.connection() as db:
        return dict(db.execute("SELECT * FROM research_usage_attempts WHERE id=?", (f.request,)).fetchone())


def test_received_incomplete_legacy_stream_settles_once_then_allows_original_writer_retry(interrupted):
    f = interrupted
    before = request_row(f)
    assert (before["status"], before["known_sent"], before["total_tokens"]) == ("sent", 0, None)
    assert settle(f)
    first = request_row(f)
    assert (first["status"], first["known_sent"], first["reason"]) == ("failed", 1, "interrupted_report_stream")
    assert first["total_tokens"] is None and first["actual_amount"] is None
    assert not settle(f) and request_row(f) == first
    recovered = f.record["attempts"][-1]
    f.journal.enter_node(recovered["run_id"], "thread", "final_report_generation", f.state)
    scope = replace(f.scope, run_id=recovered["run_id"], attempt_id=recovered["attempt_id"])
    retry = f.ledger.start_attempt(scope, "report_generation", "writer-input", "model", "writer-revision")
    assert retry != f.request
    with f.ledger.connection() as db:
        assert db.execute("SELECT ordinal,is_retry FROM research_usage_attempts WHERE id=?", (retry,)).fetchone()[:] == (2, 1)


@pytest.mark.parametrize("mismatch", [
    "advisory-policy", "advisory-command", "advisory-native", "review-action", "native-running", "native-missing",
    "wrong-native-research", "wrong-native-attempt", "wrong-parent", "changed-state", "wrong-event-owner",
    "wrong-event-research", "wrong-event-attempt", "wrong-offset", "event-gap", "expired-events", "aged-events", "no-text",
    "finished-manuscript", "saved-manuscript", "public-manuscript", "unmetered-request", "competing-recovery",
])
def test_unknown_or_unowned_stream_cannot_be_released_or_retried(interrupted, mismatch):
    f = interrupted
    if mismatch == "advisory-policy":
        f.record["configuration"] = {"report_policy_version": 2}
    elif mismatch == "advisory-command":
        f.record["attempts"][-1]["report_policy_version"] = 2
    elif mismatch == "advisory-native":
        f.native["metadata"]["atlas_report_policy_version"] = 2
    elif mismatch == "review-action":
        f.native["metadata"]["atlas_report_action"] = "revise_report"
    elif mismatch == "native-running":
        f.native["status"] = "running"
    elif mismatch == "native-missing":
        f.native = None
    elif mismatch.startswith("wrong-native-"):
        key = "atlas_research_id" if mismatch.endswith("research") else "atlas_attempt_id"
        f.native["metadata"][key] = "other"
    elif mismatch == "wrong-parent":
        f.parent = {**f.parent, "run_id": str(uuid4())}
    elif mismatch == "changed-state":
        f.state["notes"] = ["Changed input"]
    elif mismatch in {"wrong-event-owner", "wrong-event-research", "event-gap", "expired-events", "aged-events"}:
        field, value = {"wrong-event-owner": ("owner_id", "other"), "wrong-event-research": ("research_id", "other"),
                        "event-gap": ("gap", 1), "expired-events": ("expired", 1), "aged-events": ("updated", 0)}[mismatch]
        with f.reports.connection() as db:
            db.execute(f"UPDATE event_runs SET {field}=?", (value,))
    elif mismatch in {"wrong-event-attempt", "wrong-offset", "no-text"}:
        import json

        with f.reports.connection() as db:
            event = deepcopy(f.recorder.events[-1])
            event.update({"wrong-event-attempt": {"attempt_id": "other"}, "wrong-offset": {"offset": 1},
                          "no-text": {"text": ""}}[mismatch])
            db.execute("UPDATE research_events SET payload=? WHERE sequence=2", (json.dumps(event),))
    elif mismatch == "finished-manuscript":
        f.recorder.emit("finished", sha256="finished")
    elif mismatch == "saved-manuscript":
        scope = ["writer", f.parent["run_id"], f.parent["state_hash"]]
        f.journal.report_review_step("thread", "turn", digest([scope, 0]), {"report": "Complete draft"})
    elif mismatch == "public-manuscript":
        f.state["final_report"] = "Complete draft"
    elif mismatch == "unmetered-request":
        with f.ledger.connection() as db:
            db.execute("UPDATE research_usage_attempts SET dispatch_metered=0")
    elif mismatch == "competing-recovery":
        latest = f.record["attempts"][-1]
        f.journal.reserve_recovery(f.record, str(uuid4()), latest["run_id"], str(uuid4()), "final_report_generation")
    original = request_row(f)
    assert not settle(f) and request_row(f) == original
    latest = f.journal.get("thread", "turn")["attempts"][-1]
    # A second model send remains prohibited, regardless of the new run's
    # ownership. Missing text and mismatched evidence are not known failures.
    f.journal.enter_node(latest["run_id"], "thread", "final_report_generation", interrupted.state)
    scope = replace(f.scope, run_id=latest["run_id"], attempt_id=latest["attempt_id"])
    with pytest.raises(UsageBudgetExceeded, match="request_receipt_unknown"):
        f.ledger.start_attempt(scope, "report_generation", "writer-input", "model", "writer-revision")
