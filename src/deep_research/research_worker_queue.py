"""SQLite queue for Worker processes that share an Atlas submission journal."""

import asyncio
import json
import os
import time

from deep_research.event_journal import INSTANCE_ID
from deep_research.submission_journal import SubmissionConflict

LEASE_SECONDS = 30
POLL_SECONDS = 0.25


def background_workers_enabled():
    return os.getenv("ATLAS_RESEARCH_WORKERS") == "external"


def enqueue(tasks, task_id, payload, capacity):
    from deep_research.research_plan import verify_plan
    plan = tasks.execution_plan(task_id)
    if plan is not None and (payload.get("plan") != plan or verify_plan(payload["state"], plan, payload["call"])):
        raise SubmissionConflict("research_worker_plan_changed")
    with tasks.journal.connection() as db:
        task = tasks.task(db, task_id)
        generation = int(bool(db.execute(
            "SELECT 1 FROM research_task_reassignments WHERE task_id=?", (task_id,),
        ).fetchone()))
        job = db.execute(
            """SELECT id FROM research_worker_jobs
               WHERE task_id=? AND (status IN ('queued', 'running') OR (turn_id=? AND generation=?))
               ORDER BY id DESC LIMIT 1""",
            (task_id, tasks.turn_id, generation),
        ).fetchone()
        if job:
            return job["id"]
        if capacity is None or task["status"] != "pending":
            return None
        db.execute(
            """INSERT INTO research_worker_queue VALUES (1, ?)
               ON CONFLICT(id) DO UPDATE SET capacity=excluded.capacity""",
            (capacity,),
        )
        job = db.execute(
            """INSERT INTO research_worker_jobs (task_id, turn_id, generation, status, payload)
               VALUES (?, ?, ?, 'queued', ?)""",
            (task_id, tasks.turn_id, generation, json.dumps(payload, ensure_ascii=False)),
        )
        return job.lastrowid


def _mark_unknown(db, job):
    db.execute("UPDATE research_worker_jobs SET status='receipt_unknown' WHERE id=?", (job["id"],))
    db.execute("DELETE FROM research_source_claims WHERE job_id=?", (job["id"],))
    db.execute(
        """UPDATE research_tasks SET status='receipt_unknown'
           WHERE id=? AND status='running' AND owner=?""",
        (job["task_id"], job["owner"]),
    )


def claim_next(journal):
    with journal.connection() as db:
        now = time.time()
        for expired in db.execute(
            "SELECT id, task_id, owner FROM research_worker_jobs WHERE status='running' AND lease_until<=?",
            (now,),
        ).fetchall():
            _mark_unknown(db, expired)
        quota = db.execute("SELECT capacity FROM research_worker_queue WHERE id=1").fetchone()
        if quota is None or db.execute(
            "SELECT count(*) FROM research_worker_jobs WHERE status='running'"
        ).fetchone()[0] >= quota["capacity"]:
            return None
        job = db.execute(
            """SELECT j.id, j.task_id, j.turn_id, j.payload, t.thread_id, t.research_id, t.topic, t.result, t.answer,
                      p.plan AS stored_plan, p.plan_sha256
               FROM research_worker_jobs j JOIN research_tasks t ON t.id=j.task_id
               LEFT JOIN research_task_plans p ON p.task_id=t.id
               WHERE j.status='queued' AND t.status='pending' ORDER BY j.id LIMIT 1""",
        ).fetchone()
        if job is None:
            return None
        payload = json.loads(job["payload"])
        if job["stored_plan"] is not None:
            from deep_research.research_plan import verify_plan
            plan = json.loads(job["stored_plan"])
            reason = ("task_plan_input_changed" if payload.get("plan") != plan or job["topic"] != plan.get("objective")
                      or job["plan_sha256"] != plan.get("plan_sha256")
                      or payload.get("state", {}).get("research_id") != job["research_id"]
                      else verify_plan(payload["state"], plan, payload.get("call")))
            if reason:
                result = {"dispatch_status": "not_dispatched", "failure_reason": reason}
                db.execute("UPDATE research_worker_jobs SET status='finished',delivery=? WHERE id=?",
                           (json.dumps(["rejected", result]), job["id"]))
                db.execute("UPDATE research_tasks SET status='rejected',result=? WHERE id=? AND status='pending'",
                           (json.dumps(result), job["task_id"]))
                return None
        db.execute(
            "UPDATE research_worker_jobs SET status='running', owner=?, lease_until=? WHERE id=?",
            (INSTANCE_ID, now + LEASE_SECONDS, job["id"]),
        )
        db.execute("UPDATE research_tasks SET status='running', owner=? WHERE id=?", (INSTANCE_ID, job["task_id"]))
        return {**dict(job), "payload": payload, "saved": json.loads(job["result"] or "{}")}


def renew(journal, job_id):
    with journal.connection() as db:
        now = time.time()
        updated = db.execute(
            """UPDATE research_worker_jobs SET lease_until=?
               WHERE id=? AND status='running' AND owner=? AND lease_until>?""",
            (now + LEASE_SECONDS, job_id, INSTANCE_ID, now),
        )
        return updated.rowcount == 1


def abandon(journal, job_id):
    with journal.connection() as db:
        job = db.execute(
            "SELECT * FROM research_worker_jobs WHERE id=? AND status='running' AND owner=?",
            (job_id, INSTANCE_ID),
        ).fetchone()
        if job:
            _mark_unknown(db, job)


def delivery(journal, job_id):
    with journal.connection() as db:
        job = db.execute("SELECT * FROM research_worker_jobs WHERE id=?", (job_id,)).fetchone()
        if job is None:
            raise SubmissionConflict("research_worker_job_missing")
        if job["status"] == "finished":
            status, result = json.loads(job["delivery"])
            return status, result
        if job["status"] == "running" and job["lease_until"] <= time.time():
            _mark_unknown(db, job)
            return "receipt_unknown", {}
        if job["status"] == "receipt_unknown":
            return "receipt_unknown", {}
    return None


async def wait_for_delivery(journal, job_id):
    while True:
        if result := await asyncio.to_thread(delivery, journal, job_id):
            return result
        await asyncio.sleep(POLL_SECONDS)
