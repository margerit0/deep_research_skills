import json
import subprocess
import sys
import time

import pytest
from langchain_core.messages import AIMessage

from deep_research.research_tasks import ResearchTasks, read_tasks
from deep_research.research_worker_queue import delivery, enqueue
from deep_research.submission_journal import SubmissionJournal


WORKER = """
import asyncio
import os
import sys
import time
from pathlib import Path

from deep_research import research_worker_queue
from deep_research.source_evidence import capture_source_evidence, record_source_evidence
from deep_research.research_worker import run_one
from deep_research.submission_journal import SubmissionJournal

directory, name, mode = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
journal = SubmissionJournal(directory / 'submissions.sqlite3')

async def execute(state, call, tasks, *, job):
    (directory / (name + '.started')).write_text(call['id'])
    if mode == 'crash':
        os._exit(17)
    if mode.startswith('share'):
        url = 'https://example.com/manual?version=1'

        def read():
            (directory / (name + '.read')).touch()
            if mode == 'share-crash':
                os._exit(17)
            while not (directory / 'release').exists():
                time.sleep(0.02)
            return {'title': 'Manual', 'raw_content': 'Shared facts', 'retrieval': 'specified_url'}, 'accepted', 200

        (directory / (name + '.before-read')).touch()
        while len(list(directory.glob('*.before-read'))) != 2:
            await asyncio.sleep(0.02)
        if mode == 'share-follow':
            while not (directory / 'first.read').exists():
                await asyncio.sleep(0.02)
        result, _, _ = await asyncio.to_thread(tasks.read_shared_source, job['task_id'], url, [url], read, job_id=job['id'])
        with capture_source_evidence() as records:
            record_source_evidence(url, result)
        tasks.finish(job['task_id'], 'completed', {'source_evidence': records}, job_id=job['id'])
        return
    while not (directory / 'release').exists():
        await asyncio.sleep(0.02)
    tasks.finish(job['task_id'], 'completed', {'compressed_research': 'Confirmed evidence'}, job_id=job['id'])

async def main():
    if mode in {'crash', 'share-crash'}:
        research_worker_queue.LEASE_SECONDS = 2 if mode == 'share-crash' else 1
    (directory / (name + '.ready')).touch()
    while not (directory / 'start').exists():
        await asyncio.sleep(0.02)
    worked = await run_one(journal, execute)
    if not worked:
        (directory / (name + '.idle')).touch()

asyncio.run(main())
"""


def wait_until(check, timeout=15):
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, "Timed out waiting for a Worker transition"
        time.sleep(0.025)


def test_progress_rejects_expired_worker_and_keeps_confirmed_sources(tmp_path):
    from deep_research.research_worker_queue import claim_next
    from deep_research.submission_journal import SubmissionConflict
    journal = SubmissionJournal(tmp_path / "submissions.sqlite3")
    record = journal.reserve("thread", "turn", {"research_id": "r", "text": "query"})
    tasks = ResearchTasks(journal, "thread", record, {})
    call = {"id": "A", "name": "ConductResearch", "args": {"research_topic": "A"}}
    tasks.save_decision(1, AIMessage(content="", tool_calls=[call]), [call])
    task = tasks.task_id(1, "A")
    job = enqueue(tasks, task, {}, 1)
    assert claim_next(journal)["task_id"] == task
    progress = {"sources": [{"url": "https://example.com", "title": "a"}], "source_evidence": []}
    tasks.save_progress(task, progress, job_id=job)
    with journal.connection() as db:
        db.execute("UPDATE research_worker_jobs SET lease_until=0 WHERE id=?", (job,))
    with pytest.raises(SubmissionConflict):
        tasks.save_progress(task, {"sources": [], "source_evidence": []}, job_id=job)
    assert delivery(journal, job) == ("receipt_unknown", {})
    item, = read_tasks(journal, "thread", "r")
    assert item["sources"] == progress["sources"] and item["status"] == "receipt_unknown"
    assert claim_next(journal) is None


@pytest.mark.parametrize("kind", ["accepted", "mixed", "excluded"])
def test_worker_rechecks_frozen_scope_after_queue_and_restart(tmp_path, monkeypatch, kind):
    """L1/L2: independent execution uses the same scope as ordinary delegation."""
    import asyncio
    from unittest.mock import AsyncMock
    from types import SimpleNamespace
    from langchain_core.messages import HumanMessage
    from tests.test_full_workflow import supervisor
    from tests.evidence_control_fixtures import confirmed_state, baseline
    from deep_research.scoping_service import confirmed_requirements
    from deep_research.research_worker import run_one
    state = confirmed_state()
    state["messages"] = [HumanMessage(content=state["user_requirements"])]
    effective, fixed, constraints = confirmed_requirements(state)
    state.update(user_requirements=effective, research_brief=fixed, research_constraints=constraints,
                 research_iterations=1)
    fixture = baseline()
    topic = {"accepted": "核对 Beta Desktop 的版本变化与运行形态",
             "mixed": "核对 Beta Desktop 的版本变化与运行形态；独立调查 Beta Terminal 的安装与命令",
             "excluded": "独立调查 Beta Terminal 的安装与命令"}[kind]
    call = {"id": "scope-worker", "name": "ConductResearch", "args": {
        "research_topic": topic, "direction_ids": [fixture["tasks"][0]["direction_ids"][0]]}}
    journal = SubmissionJournal(tmp_path / "scope.sqlite3")
    record = journal.reserve("thread", "turn", {"research_id": fixture["research_id"], "text": fixed})
    tasks = ResearchTasks(journal, "thread", record, state)
    tasks.save_decision(1, AIMessage(content="", tool_calls=[call]), [call])
    task_id = tasks.task_id(1, call["id"])
    queued_state = {key: value for key, value in state.items() if key != "messages"}
    job_id = enqueue(tasks, task_id, {"state": queued_state, "call": call}, 1)
    worker = AsyncMock(return_value={"compressed_research": "可靠材料", "sources": []})
    monkeypatch.setattr(supervisor, "researcher_agent", SimpleNamespace(ainvoke=worker))
    assert asyncio.run(run_one(journal, supervisor.investigate))
    status, _ = delivery(journal, job_id)
    assert status == ("rejected" if kind == "excluded" else "completed")
    if kind == "excluded":
        worker.assert_not_awaited()
        assert read_tasks(journal, "thread", fixture["research_id"]) == []
    else:
        inputs = worker.await_args.args[0]
        assert "Beta Terminal" not in inputs["research_topic"]
        assert "版本变化" in inputs["research_topic"]
        assert inputs["research_constraints"]["accepted_scope"] == constraints["accepted_scope"]


def test_processes_compete_under_one_quota_and_preserve_receipts(tmp_path):
    journal = SubmissionJournal(tmp_path / "submissions.sqlite3")
    state = {"research_brief": "Get evidence", "research_iterations": 1}
    jobs = {}
    for name in "AB":
        research = name.lower()
        thread = f"thread-{research}"
        record = journal.reserve(thread, f"turn-{research}", {"research_id": research, "text": name})
        tasks = ResearchTasks(journal, thread, record, state)
        call = {"id": name, "name": "ConductResearch", "args": {"research_topic": name}}
        tasks.save_decision(1, AIMessage(content="", tool_calls=[call]), [call])
        payload = {"call": call, "state": state}
        task_id = tasks.task_id(1, name)
        jobs[name] = enqueue(tasks, task_id, payload, 1), tasks, task_id, payload

    children = []

    def start(name, mode):
        child = subprocess.Popen([sys.executable, "-c", WORKER, str(tmp_path), name, mode])
        children.append(child)
        return child

    try:
        first = start("first", "finish")
        second = start("second", "finish")
        wait_until(lambda: len(list(tmp_path.glob("*.ready"))) == 2)
        (tmp_path / "start").touch()
        wait_until(lambda: bool(list(tmp_path.glob("*.idle"))) and bool(list(tmp_path.glob("*.started"))))
        started = sorted(path.read_text() for path in tmp_path.glob("*.started"))
        assert started == ["A"]
        assert read_tasks(journal, "thread-a", "a")[0]["status"] == "running"
        waiting, = read_tasks(journal, "thread-b", "b")
        assert (waiting["status"], waiting["queue_status"]) == ("pending", "waiting_for_quota")
        assert delivery(journal, jobs["B"][0]) is None
        (tmp_path / "release").touch()
        assert first.wait(timeout=15) == second.wait(timeout=15) == 0

        job_id, tasks, task_id, payload = jobs["A"]
        assert delivery(journal, job_id) == ("completed", {"compressed_research": "Confirmed evidence"})
        assert enqueue(tasks, task_id, payload, 1) == job_id
        crash = start("crashed", "crash")
        assert crash.wait(timeout=15) == 17
        wait_until(lambda: delivery(journal, jobs["B"][0]) == ("receipt_unknown", {}))
        restarted = start("restarted", "finish")
        assert restarted.wait(timeout=15) == 0
        assert (tmp_path / "restarted.idle").exists()
        assert sorted(path.read_text() for path in tmp_path.glob("*.started")) == ["A", "B"]
        assert read_tasks(journal, "thread-b", "b")[0]["status"] == "receipt_unknown"
        assert read_tasks(journal, "thread-a", "a")[0]["note"] == "Confirmed evidence"
        with journal.connection() as db:
            recorded = db.execute("SELECT payload FROM research_worker_jobs ORDER BY id").fetchall()
        assert [json.loads(row["payload"])["call"]["id"] for row in recorded] == ["A", "B"]
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=10)


@pytest.mark.parametrize("failure", [None, "permission", "lease", "budget"])
def test_t44_v2_plan_survives_restart_and_uses_one_original_dispatch(tmp_path, monkeypatch, failure):
    import asyncio
    import time
    from copy import deepcopy
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from tests.comparison_direction_fixtures import persisted_comparison_task
    from deep_research import multi_agent_supervisor as supervisor
    from deep_research.research_worker import run_one
    from deep_research.research_plan import verify_plan
    from deep_research.accepted_research_scope import query_within_scope
    from deep_research.submission_journal import SubmissionConflict
    from deep_research.research_worker_queue import claim_next
    state, journal, record, tasks, call, plan = persisted_comparison_task(tmp_path)
    task_id = tasks.task_id(1, call["id"])
    queued = deepcopy({key: value for key, value in state.items() if key != "messages"})
    if failure == "permission":
        queued["research_constraints"]["allowed_source_urls"] = ["https://allowed.example.org/"]
    payload = {"state": queued, "call": {key: value for key, value in call.items() if key != "_execution_plan"}, "plan": plan}
    if failure == "permission":
        with pytest.raises(SubmissionConflict):
            enqueue(tasks, task_id, payload, 1)
        return
    job = enqueue(tasks, task_id, payload, 1)
    assert enqueue(tasks, task_id, payload, 1) == job
    reopened = SubmissionJournal(journal.path)
    assert verify_plan(state, plan, call) is None
    observed = []
    async def work(inputs):
        observed.append(inputs)
        assert query_within_scope(inputs, "Claude Code 在 Orca 中的原生能力")
        return {"compressed_research": "同一任务材料已保存 [1]。", "sources": []}
    worker = AsyncMock(side_effect=work)
    monkeypatch.setattr(supervisor, "researcher_agent", SimpleNamespace(ainvoke=worker))
    if failure == "lease":
        claimed = claim_next(reopened)
        with reopened.connection() as db:
            db.execute("UPDATE research_worker_jobs SET lease_until=? WHERE id=?", (time.time() - 1, job))
        assert claimed and claim_next(reopened) is None
        assert delivery(reopened, job)[0] == "receipt_unknown"
    elif failure == "budget":
        monkeypatch.setattr("deep_research.research_budget.remaining_queries", lambda *_: 0)
        assert asyncio.run(run_one(reopened, supervisor.investigate))
        assert delivery(reopened, job)[0] == "rejected"
    else:
        assert asyncio.run(run_one(reopened, supervisor.investigate))
        assert delivery(reopened, job)[0] == "completed"
        assert not asyncio.run(run_one(reopened, supervisor.investigate))
        assert observed[0]["budget_context"]["execution_plan"] == plan
    assert worker.await_count == (1 if failure is None else 0)


@pytest.mark.parametrize("reader_exits", [False, True])
def test_processes_share_a_page_read_and_recover_if_reader_exits(tmp_path, reader_exits):
    journal = SubmissionJournal(tmp_path / "submissions.sqlite3")
    state = {"research_brief": "Get two facts from one manual", "research_iterations": 1}
    record = journal.reserve("thread", "turn", {"research_id": "study", "text": state["research_brief"]})
    tasks = ResearchTasks(journal, "thread", record, state)
    calls = [{"id": name, "name": "ConductResearch", "args": {"research_topic": name}} for name in "AB"]
    tasks.save_decision(1, AIMessage(content="", tool_calls=calls), calls)
    jobs = {tasks.task_id(1, call["id"]): enqueue(
        tasks, tasks.task_id(1, call["id"]), {"call": call, "state": state}, 2,
    ) for call in calls}

    children = []
    try:
        modes = ("share-crash", "share-follow") if reader_exits else ("share", "share")
        for name, mode in zip(("first", "second"), modes):
            children.append(subprocess.Popen([sys.executable, "-c", WORKER, str(tmp_path), name, mode]))
        wait_until(lambda: len(list(tmp_path.glob("*.ready"))) == 2)
        (tmp_path / "start").touch()
        wait_until(lambda: len(list(tmp_path.glob("*.before-read"))) == 2 and bool(list(tmp_path.glob("*.read"))))
        # Both processes have entered the read path while the actual page is still blocked.
        time.sleep(0.4)
        (tmp_path / "release").touch()
        assert [child.wait(timeout=15) for child in children] == [17 if reader_exits else 0, 0]
        if reader_exits:
            failed = tasks.task_id(1, (tmp_path / "first.started").read_text())
            assert delivery(journal, jobs[failed]) == ("receipt_unknown", {})
            assert len(list(tmp_path.glob("*.read"))) == 2
            assert {task["status"] for task in read_tasks(journal, "thread", "study")} == {"completed", "receipt_unknown"}
            return
        assert len(list(tmp_path.glob("*.read"))) == 1
        a, b = read_tasks(journal, "thread", "study")
        assert a["status"] == b["status"] == "completed"
        assert a["source_evidence"][0]["body_sha256"] == b["source_evidence"][0]["body_sha256"]
        reused, = [evidence["task_uses"][0] for task in (a, b) for evidence in task["source_evidence"] if evidence.get("task_uses")]
        assert {reused["producer_task_id"], reused["consumer_task_id"]} == {a["id"], b["id"]}
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=10)
