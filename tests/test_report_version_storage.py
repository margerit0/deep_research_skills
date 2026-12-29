"""Read version references from the existing sealed report journal without execution."""

from copy import deepcopy
import hashlib
from unittest.mock import AsyncMock

from deep_research.event_journal import EventIdentity, EventJournal
from deep_research.report_review import review_record
from deep_research.report_streaming import ReportRecorder
from deep_research.report_versions import keep_report_version, public_versions, report_version_state
from tests.revision_architecture_fixtures import fixture


def write_finished(journal, report, *, run="run-1", failed_after=False):
    identity = EventIdentity("thread-fixed", run, "synthetic-research", "synthetic-turn")
    recorder = ReportRecorder(identity, "attempt-" + run, lambda _: None, journal=journal, sequence=journal.begin(identity))
    recorder.start()
    recorder.delta(report)
    recorder.emit("finished", sha256=hashlib.sha256(report.encode()).hexdigest())
    if failed_after:
        recorder.emit("failed")
    recorder.close()
    return recorder


def owned_review(report, recorder, status="completed"):
    return review_record(report, recorder.writing_attempt_id, {
        "status": status, **({"passed": False, "issues": ["仍缺少相应限定。"], "issue_claim_ids": [1]} if status == "completed" else {}),
        "run_id": recorder.identity.run_id, "turn_id": recorder.identity.turn_id, "research_id": recorder.identity.research_id,
    })


def identity(recorder):
    return {"thread_id": recorder.identity.thread_id, "report_run_id": recorder.identity.run_id,
            "report_turn_id": recorder.identity.turn_id, "report_attempt_id": recorder.attempt_id}


def test_managed_checkpoint_stores_references_and_read_operations_never_execute(tmp_path, monkeypatch):
    journal = EventJournal(tmp_path / "reports.sqlite3")
    monkeypatch.setattr("deep_research.report_streaming.get_report_journal", lambda: journal)
    write = AsyncMock(side_effect=AssertionError("Reading a report must not execute a model"))
    monkeypatch.setattr("deep_research.report_streaming.write_report_draft", write)
    state, report = fixture(2)
    recorder = write_finished(journal, report, failed_after=True)
    result = keep_report_version(state, report, owned_review(report, recorder), identity(recorder))
    persisted = report_version_state(result)
    assert "text" not in persisted["report_versions"][0]
    restored = public_versions(persisted, state["active_research_id"])
    assert restored["report_versions"][0]["text"] == report
    assert restored["report_selection"]["action_report_sha256"] is None
    assert public_versions(persisted, "another-research")["report_versions"] == []
    damaged = deepcopy(persisted)
    damaged["report_versions"][0]["attempt_id"] = "another-attempt"
    assert public_versions(damaged, state["active_research_id"])["report_versions"] == []
    write.assert_not_awaited()


def test_same_body_new_unavailable_review_preserves_history_and_never_borrows_passed_state(tmp_path, monkeypatch):
    journal = EventJournal(tmp_path / "reports.sqlite3")
    monkeypatch.setattr("deep_research.report_streaming.get_report_journal", lambda: journal)
    state, report = fixture(2)
    first = write_finished(journal, report)
    passed = owned_review(report, first)
    passed.update(passed=True, issues=[], issue_claim_ids=[])
    baseline = report_version_state(keep_report_version(state, report, passed, identity(first)))
    latest = write_finished(journal, report, run="run-2")
    current = owned_review(report, latest, "unavailable")
    updated = report_version_state(keep_report_version({**state, **baseline}, report, current, identity(latest)))
    restored = public_versions(updated, state["active_research_id"])
    version = restored["report_versions"][0]
    assert len(version["review_history"]) == 2 and version["review"]["status"] == "unavailable"
    assert "passed" not in version["review"]
    assert version["writing_attempt_id"] == latest.writing_attempt_id
