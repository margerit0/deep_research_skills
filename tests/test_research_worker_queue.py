import json
import subprocess
import sys
import time

from langchain_core.messages import AIMessage

from deep_research.research_tasks import ResearchTasks, read_tasks
from deep_research.research_worker_queue import delivery, enqueue
from deep_research.submission_journal import SubmissionJournal


WORKER = """
import asyncio
import os
import sys
from pathlib import Path

from deep_research import research_worker_queue
from deep_research.research_worker import run_one
from deep_research.submission_journal import SubmissionJournal

directory, name, mode = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
journal = SubmissionJournal(directory / 'submissions.sqlite3')

async def execute(state, call, tasks, *, job):
    (directory / (name + '.started')).write_text(call['id'])
    if mode == 'crash':
        os._exit(17)
    while not (directory / 'release').exists():
        await asyncio.sleep(0.02)
    tasks.finish(job['task_id'], 'completed', {'compressed_research': 'Confirmed evidence'}, job_id=job['id'])

async def main():
    if mode == 'crash':
        research_worker_queue.LEASE_SECONDS = 1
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
