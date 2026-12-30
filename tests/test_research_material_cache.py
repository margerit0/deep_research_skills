"""Private source archives survive page-model work and process-local cache loss."""

import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage

for role in ("SCOPING", "SUPERVISOR", "RESEARCHER", "SUMMARIZATION", "COMPRESSION", "FINAL_REPORT"):
    os.environ.setdefault(f"{role}_MODEL", "offline-fixture/model")
for name in ("LLM_API_KEY", "OPENAI_API_KEY", "TAVILY_API_KEY"):
    os.environ.setdefault(name, "offline-fixture-key")

from deep_research import page_summaries as pages
from deep_research.research_tasks import ResearchTasks, capture_progress
from deep_research.source_evidence import capture_source_evidence
from deep_research.submission_journal import SubmissionConflict, SubmissionJournal
from deep_research.research_worker_queue import claim_next, enqueue
from deep_research.usage_accounting import request_attempt, usage_scope


def task(journal, *, thread="thread", research="research", turn="turn", iteration=1, call_id="task", worker=False):
    record = journal.get(thread, turn) or journal.reserve(thread, turn, {"research_id": research, "text": "Read accepted material"})
    tasks = ResearchTasks(journal, thread, record, {})
    call = {"name": "ConductResearch", "id": call_id, "args": {"research_topic": "Documented version condition"}}
    tasks.save_decision(iteration, AIMessage(content="", tool_calls=[call]), [call])
    identifier = tasks.task_id(iteration, call_id)
    if worker:
        job_id = enqueue(tasks, identifier, {}, 1)
        assert claim_next(journal)["id"] == job_id
    else:
        assert tasks.claim(identifier)[0] == "running"
        job_id = None
    return tasks, identifier, job_id


def test_archive_is_committed_before_summary_and_cache_survives_memory_loss(tmp_path, monkeypatch):
    journal = SubmissionJournal(tmp_path / "materials.sqlite3")
    tasks, task_id, _ = task(journal)
    body = "An original documented condition and its limitations. " * 240
    url = "https://example.org/manual?version=1"
    monkeypatch.setattr(pages, "active_model_revision", lambda _: "revision-a")
    pages._cache.clear()
    reads = []

    def summarize(text):
        with journal.connection() as db:
            saved = json.loads(db.execute("SELECT result FROM research_tasks WHERE id=?", (task_id,)).fetchone()[0])
        assert saved["sources"][0]["url"] == url
        assert saved["source_evidence"][0]["text"] == body
        reads.append(text)
        with request_attempt(operation="page_summary"):
            return "A successful exact-input summary."

    with usage_scope({"research_id": "research", "turn_id": "turn"}, "tool_node", journal=journal, thread_id="thread", run_id="run"), \
         capture_progress(tasks, task_id, None, {}), capture_source_evidence():
        first = pages.process_pages({url: {"title": "Manual", "raw_content": body}}, summarize)
    assert reads == [body]
    pages._cache.clear()
    restored = ResearchTasks(SubmissionJournal(tmp_path / "materials.sqlite3"), "thread", journal.get("thread", "turn"), {})
    never_read = Mock(side_effect=AssertionError("confirmed summary must survive process-local cache loss"))
    with capture_progress(restored, task_id, None, {}), capture_source_evidence():
        second = pages.process_pages({url: {"title": "Manual", "raw_content": body}}, never_read)
    assert second == first
    never_read.assert_not_called()


WORKER = r"""
import json
import sys
from pathlib import Path
from langchain_core.messages import AIMessage
from deep_research import page_summaries as pages
from deep_research.research_tasks import ResearchTasks, capture_progress
from deep_research.source_evidence import capture_source_evidence
from deep_research.submission_journal import SubmissionJournal
root = Path(sys.argv[1])
material = json.loads((root / 'material.json').read_text())
journal = SubmissionJournal(root / 'materials.sqlite3')
record = journal.get('thread', 'turn')
tasks = ResearchTasks(journal, 'thread', record, {})
call = {'name':'ConductResearch','id':'authorized-new-task','args':{'research_topic':'Read the confirmed material'}}
tasks.save_decision(2, AIMessage(content='', tool_calls=[call]), [call])
task_id = tasks.task_id(2, call['id'])
assert tasks.claim(task_id)[0] == 'running'
pages.active_model_revision = lambda _: 'revision-a'
def no_model(text):
    raise AssertionError('A second process must not resend a confirmed summary')
with capture_progress(tasks, task_id, None, {}), capture_source_evidence():
    result = pages.process_pages({material['url']:{'title':'Manual','raw_content':material['body']}}, no_model)
print(json.dumps(result))
"""


def test_independent_process_reuses_only_the_same_research_and_model_capture(tmp_path, monkeypatch):
    journal = SubmissionJournal(tmp_path / "materials.sqlite3")
    tasks, task_id, _ = task(journal)
    body = "An original capture with a continuous documented condition. " * 240
    url = "https://example.org/manual?version=1"
    monkeypatch.setattr(pages, "active_model_revision", lambda _: "revision-a")
    pages._cache.clear()
    with capture_progress(tasks, task_id, None, {}), capture_source_evidence():
        first = pages.process_pages({url: {"title": "Manual", "raw_content": body}}, lambda _: "Persisted summary.")
    (tmp_path / "material.json").write_text(json.dumps({"url": url, "body": body}), encoding="utf-8")
    completed = subprocess.run([sys.executable, "-c", WORKER, str(tmp_path)], cwd=Path(__file__).resolve().parents[1],
                               text=True, capture_output=True, timeout=30)
    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout) == first
    pages._cache.clear()
    another, another_id, _ = task(journal, thread="another-thread", research="another-research", turn="another-turn")
    read = Mock(return_value="Independent research summary.")
    with capture_progress(another, another_id, None, {}), capture_source_evidence():
        pages.process_pages({url: {"title": "Manual", "raw_content": body}}, read)
    read.assert_called_once_with(body)


@pytest.mark.parametrize("change", ["revision", "body", "url"])
def test_changed_input_cannot_reuse_a_confirmed_summary(tmp_path, monkeypatch, change):
    journal = SubmissionJournal(tmp_path / "materials.sqlite3")
    tasks, task_id, _ = task(journal)
    body, url, revision = "Continuous source data. " * 480, "https://example.org/manual?version=1", "revision-a"
    monkeypatch.setattr(pages, "active_model_revision", lambda _: revision)
    pages._cache.clear()
    with capture_progress(tasks, task_id, None, {}), capture_source_evidence():
        pages.process_pages({url: {"title": "Manual", "raw_content": body}}, lambda _: "Old exact-input summary.")
    pages._cache.clear()
    if change == "revision":
        revision = "revision-b"
    elif change == "body":
        body += "Changed source version."
    else:
        url = "https://example.org/manual?version=2"
    read = Mock(return_value="New input summary.")
    with capture_progress(tasks, task_id, None, {}), capture_source_evidence():
        pages.process_pages({url: {"title": "Manual", "raw_content": body}}, read)
    read.assert_called_once_with(body)


def test_expired_worker_cannot_commit_archives_or_replace_material_cache(tmp_path, monkeypatch):
    journal = SubmissionJournal(tmp_path / "materials.sqlite3")
    tasks, task_id, job_id = task(journal, worker=True)
    body, url = "A complete source capture. " * 400, "https://example.org/manual"
    monkeypatch.setattr(pages, "active_model_revision", lambda _: "revision-a")
    pages._cache.clear()
    with capture_progress(tasks, task_id, job_id, {}), capture_source_evidence():
        pages.process_pages({url: {"title": "Manual", "raw_content": body}}, lambda _: "Confirmed before lease expiration.")
    with journal.connection() as db:
        db.execute("UPDATE research_worker_jobs SET lease_until=0 WHERE id=?", (job_id,))
    pages._cache.clear()
    never_read = Mock(side_effect=AssertionError("expired Worker cannot dispatch"))
    with capture_progress(tasks, task_id, job_id, {}), capture_source_evidence(), \
         pytest.raises(SubmissionConflict, match="research_worker_lease_lost"):
        pages.process_pages({url: {"title": "Manual", "raw_content": body}}, never_read)
    never_read.assert_not_called()
    with journal.connection() as db:
        assert db.execute("SELECT summary FROM research_page_summaries").fetchone()[0] == "Confirmed before lease expiration."


@pytest.mark.parametrize("historical,intervening,expected_sent,expected_failed,disabled", [
    ("H3", False, 5, 3, False), ("H4", False, 7, 5, True), ("H4", True, 7, 5, False),
])
def test_historical_summary_sequences_use_actual_settlement_order_and_preserve_originals(
    tmp_path, monkeypatch, historical, intervening, expected_sent, expected_failed, disabled,
):
    from deep_research import run_configuration
    from deep_research.model_transport import IncompleteModelStream
    from deep_research.research_budget import profile_snapshot
    from deep_research.usage_accounting import operation_scope, receipt_usage, summary_disabled
    from tests.stabilize_delivery_fixtures import sample

    fixture = sample(historical)
    journal = SubmissionJournal(tmp_path / "historical-summaries.sqlite3")
    tasks, task_id, _ = task(journal, research=fixture["research_id"])
    state = {"active_research_id": fixture["research_id"], "active_turn_id": "turn",
             "effective_config": {"research_budget": profile_snapshot("standard")}}
    model = type("SummaryTransport", (), {"model_name": "fixture-summary"})()
    monkeypatch.setattr(pages, "active_model_revision", lambda _: "summary-revision")
    monkeypatch.setattr(run_configuration, "active_model_revision", lambda _: "summary-revision")
    pages._cache.clear()
    calls = []
    expected_archives = []

    with usage_scope(state, "tool_node", journal=journal, thread_id="thread", run_id="run"), \
         capture_progress(tasks, task_id, None, {}), capture_source_evidence():
        for index, outcome in enumerate(fixture["summary_observations"]):
            body = (f"Stored historical source {index}; its condition is not a model summary. " * 180)
            url = f"https://public.example.invalid/summary/{index}"
            expected_archives.append((url, body))

            def transport(text):
                with request_attempt(model, operation="page_summary"):
                    calls.append((url, outcome))
                    if outcome == "incomplete":
                        raise IncompleteModelStream("Controlled incomplete historical summary")
                    return "A complete source-bound summary."

            result = pages.process_pages({url: {"title": "Historical source", "raw_content": body}}, transport)
            if outcome == "incomplete":
                assert body in result[url]["content"]
            if intervening and index == 4:
                # An actual successful request by the same configured model
                # interrupts the streak before the next failed summary settles.
                with operation_scope("compression", "intervening-success", phase="compression"):
                    with request_attempt(model, operation="compression"):
                        assert model.model_name == "fixture-summary"
        assert summary_disabled("summary-revision") is disabled
    assert len(calls) == expected_sent
    assert sum(outcome == "incomplete" for _, outcome in calls) == expected_failed
    with journal.connection() as db:
        archived = json.loads(db.execute("SELECT result FROM research_tasks WHERE id=?", (task_id,)).fetchone()[0])
    assert {(row["url"], row["text"]) for row in archived["source_evidence"]} == set(expected_archives)
    usage = receipt_usage(journal, "thread", fixture["research_id"], "run")
    assert usage["run_totals"]["model_requests"] == expected_sent + intervening
    assert usage["run_totals"]["failed_requests"] == expected_failed
    if disabled:
        with usage_scope(state, "tool_node", journal=journal, thread_id="thread", run_id="recovered-run"), \
             capture_source_evidence():
            never_send = Mock(side_effect=AssertionError("confirmed stop must survive restart"))
            body = "A new long page retains its original conditions. " * 220
            results = pages.process_pages({"https://public.example.invalid/after-restart": {"title": "Later page", "raw_content": body}}, never_send)
            assert body in results["https://public.example.invalid/after-restart"]["content"]
            never_send.assert_not_called()
