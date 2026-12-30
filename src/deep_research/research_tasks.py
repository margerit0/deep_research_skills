"""Durable supervisor decisions and per-delegation receipts for Atlas runs."""

import json
import time
import hashlib
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock
from uuid import NAMESPACE_URL, uuid5

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage, messages_to_dict
from langgraph.config import get_config

from deep_research.event_journal import INSTANCE_ID
from deep_research.research_requirements import constraints_for
from deep_research.source_evidence import SOURCE_LIMIT, has_compression_fallback, merge_source_evidence
from deep_research.workflow_contract import merge_sources
from deep_research.submission_journal import (
    SubmissionConflict,
    digest,
    get_submission_journal,
)


_active = ContextVar("research_tasks", default=None)
_progress = ContextVar("research_progress", default=None)
_materials = ContextVar("research_materials", default=None)
RESUME_TASK = "恢复此任务"
USE_MATERIAL = "用已有材料继续"


@contextmanager
def capture_progress(tasks, task_id, job_id, saved):
    """Keep the last confirmed state separate from uncommitted subgraph output."""
    latest = dict(saved)
    def persist(values):
        tasks.save_progress(task_id, values, job_id=job_id)
        latest.update(values)
    token = _progress.set(persist if tasks else None)
    material_token = _materials.set({"tasks": tasks, "task_id": task_id, "job_id": job_id,
                                     "latest": latest, "queries": set()} if tasks else None)
    try:
        yield latest
    finally:
        _progress.reset(token)
        _materials.reset(material_token)


def save_page_archive(record):
    """Persist an admitted source before any page model can start."""
    scope = _materials.get()
    if scope is None or record is None:
        return
    from deep_research.research_budget import current_query_identity
    latest = scope["latest"]
    sources = merge_sources(latest.get("sources", []), [
        {key: record[key] for key in ("url", "title", "retrieval") if key in record}
    ])
    evidence = merge_source_evidence(latest.get("source_evidence", []), [record], sources=sources)
    count = max(latest.get("search_count", 0), len(latest.get("successful_searches", {})))
    query = current_query_identity()
    if query is not None and query not in scope["queries"]:
        scope["queries"].add(query)
        count += 1
    if persist := _progress.get():
        persist({"sources": sources, "source_evidence": evidence, "search_count": count})


def cached_page_summary(url, body_sha256, model_revision):
    scope = _materials.get()
    if scope is None or model_revision is None:
        return None
    return scope["tasks"].page_summary(scope["task_id"], url, body_sha256, model_revision,
                                      job_id=scope["job_id"])


def save_page_summary(url, body_sha256, model_revision, summary):
    scope = _materials.get()
    if scope is None or model_revision is None:
        return
    scope["tasks"].page_summary(scope["task_id"], url, body_sha256, model_revision,
                                summary=summary, job_id=scope["job_id"])


def save_search_progress(sources, evidence, searches, tool_ids, search_count):
    if persist := _progress.get():
        persist(dict(sources=sources, source_evidence=evidence,
                     successful_searches=searches, search_call_ids=tool_ids, search_count=search_count))


class PausedRead(Exception):
    """Only raised at a known read boundary, never for a pending tool."""

    def __init__(self, state, stage, cause):
        from deep_research.activity_events import safe_reason
        super().__init__("Research model temporarily unavailable")
        # Reconstruct only tool call pairs and public inputs. Provider metadata
        # and reasoning blocks must never become part of the task receipt.
        history = []
        for msg in state["researcher_messages"]:
            if isinstance(msg, HumanMessage):
                history.append(HumanMessage(content=msg.content, name=msg.name))
            elif isinstance(msg, AIMessage) and msg.tool_calls:
                calls = [call for call in msg.tool_calls if call["name"] in {"tavily_search", "load_skill"}]
                if calls:
                    history.append(AIMessage(content="", tool_calls=calls))
            elif isinstance(msg, ToolMessage) and msg.name in {"tavily_search", "load_skill"}:
                history.append(ToolMessage(content=msg.content, name=msg.name,
                                           tool_call_id=msg.tool_call_id, status=msg.status))
        self.payload = {
            "recovery": stage, "failure_reason": safe_reason(cause),
            "history": messages_to_dict(history),
            "loaded_required_skills": state.get("loaded_required_skills", []),
            "search_count": state.get("search_count", len(state.get("successful_searches", {}))),
            "compression_batches": state.get("compression_batches", {}),
            **({key: state[key] for key in ("compression_splits", "compression_date") if key in state}),
            "constraints": constraints_for(state),
        }


def pause_transient_read(state, stage, exc):
    from deep_research.model_transport import retryable_model_read
    if _progress.get() and retryable_model_read(exc):
        raise PausedRead(state, stage, exc) from exc


_SOURCE_KEY = "thread_id=? AND research_id=? AND turn_id=? AND scope_hash=? AND url=?"


def current_tasks():
    return _active.get()


def accepted_task_id():
    try:
        config = get_config()
    except RuntimeError:
        return None
    metadata = config.get("metadata", {})
    if metadata.get("atlas_submission_version") != 1:
        return None
    record = get_submission_journal().get(
        str(config["configurable"]["thread_id"]), metadata["atlas_turn_id"]
    )
    return record["payload"].get("task_id")


def input_digest(state):
    messages = [
        message if isinstance(message, dict) else message.model_dump(mode="json")
        for message in state.get("supervisor_messages", [])
    ]
    return digest(
        {
            "brief": state.get("research_brief"),
            "requirements": state.get("user_requirements", ""),
            "constraints": constraints_for(state),
            "configuration": state.get("effective_config"),
            "workflow": state.get("workflow_binding"),
            "messages": [
                {
                    key: message.get(key)
                    for key in ("id", "type", "content", "name", "tool_calls")
                }
                for message in messages
            ],
        }
    )


def read_tasks(journal, thread_id, research_id, *, turn_id=None):
    with journal.connection() as db:
        if turn_id:
            snapshot = db.execute(
                """SELECT tasks FROM research_task_snapshots
                   WHERE thread_id=? AND turn_id=?""",
                (thread_id, turn_id),
            ).fetchone()
            if snapshot:
                return json.loads(snapshot["tasks"])
            earlier = db.execute(
                """SELECT 1 FROM research_rounds r
                   JOIN submissions origin ON origin.thread_id=r.thread_id AND origin.turn_id=r.origin_turn
                   JOIN submissions requested ON requested.thread_id=r.thread_id AND requested.turn_id=?
                   WHERE r.thread_id=? AND r.research_id=? AND r.iteration=1
                         AND requested.rowid < origin.rowid""",
                (turn_id, thread_id, research_id),
            ).fetchone()
            if earlier:
                return []
        return _public_tasks(db, (thread_id, research_id))


def report_task_replies(state):
    """Read accepted replies for tasks with usable results in the writing checkpoint."""
    try:
        config = get_config()
    except RuntimeError:
        return []
    metadata = config.get("metadata", {})
    if metadata.get("atlas_submission_version") != 1:
        return []
    visible_turns = {
        message.id for message in state.get("messages", []) if isinstance(message, HumanMessage)
    }
    journal = get_submission_journal()
    with journal.connection() as db:
        rows = db.execute(
            """SELECT task.id AS task_id, task.topic, task.status, task.result, reply.turn_id, reply.payload
               FROM research_tasks task
               JOIN submissions accepted
                 ON accepted.thread_id=task.thread_id AND accepted.research_id=task.research_id
                 AND accepted.turn_id=task.answer_turn
               JOIN submissions reply
                 ON reply.thread_id=task.thread_id AND reply.research_id=task.research_id
                 AND reply.rowid<=accepted.rowid AND json_extract(reply.payload, '$.task_id')=task.id
               WHERE task.thread_id=? AND task.research_id=? AND task.status IN ('completed', 'failed')
               ORDER BY reply.rowid""",
            (str(config["configurable"]["thread_id"]), state["active_research_id"]),
        )
        return [
            {"task_id": row["task_id"], "topic": row["topic"], "turn_id": row["turn_id"],
             "text": json.loads(row["payload"])["text"]}
            for row in rows if row["turn_id"] in visible_turns
            and row["turn_id"] not in json.loads(row["result"] or "{}").get("recovery_turns", []) and (
                row["status"] == "completed" or has_compression_fallback(json.loads(row["result"] or "{}"))
            )
        ]


def report_task_records(state):
    """Private receipts for the current accepted research; never a public projection."""
    try:
        config = get_config()
    except RuntimeError:
        return list(state.get("task_records", []))
    if config.get("metadata", {}).get("atlas_submission_version") != 1:
        return list(state.get("task_records", []))
    journal = get_submission_journal()
    if journal is None:
        return []
    record = journal.get(str(config["configurable"]["thread_id"]), state["active_turn_id"])
    if not record or record["research_id"] != state["active_research_id"]:
        return []
    return ResearchTasks(journal, record["thread_id"], record, state).records()


def _public_tasks(db, scope):
    tasks = []
    now = time.time()
    quota = db.execute(
        """SELECT capacity <= (SELECT count(*) FROM research_worker_jobs
                                WHERE status='running' AND lease_until>?) AS full
           FROM research_worker_queue WHERE id=1""",
        (now,),
    ).fetchone()
    for row in db.execute(
        """SELECT t.*, j.status AS job_status, j.lease_until
           FROM research_tasks t LEFT JOIN research_worker_jobs j
               ON j.task_id=t.id AND j.status IN ('queued', 'running')
           WHERE t.thread_id=? AND t.research_id=? ORDER BY t.rowid""",
        scope,
    ):
        output = json.loads(row["result"]) if row["result"] else {}
        status = row["status"]
        if status == "rejected" or output.get("dispatch_status") == "not_dispatched":
            continue
        interrupted = (row["lease_until"] <= now) if row["job_status"] == "running" else row["owner"] != INSTANCE_ID
        if status == "running" and interrupted:
            status = "receipt_unknown"
        tasks.append(
            {
                "id": row["id"],
                "topic": row["topic"],
                "status": status,
                **({"recovery": output["recovery"]} if status == "awaiting_input" and output.get("recovery") else {}),
                "question": output.get("clarification_question")
                if status == "awaiting_input"
                else None,
                "note": output.get("compressed_research")
                if status == "completed"
                else None,
                "sources": output.get("sources", []),
                "source_evidence": output.get("source_evidence", []),
                **({"queue_status": "waiting_for_quota" if quota and quota["full"] else "queued"}
                   if row["job_status"] == "queued" else {}),
            }
        )
    return tasks


def can_recover(record, state):
    journal = get_submission_journal()
    if journal is None:
        return False
    scope = record["thread_id"], record["research_id"]
    with journal.connection() as db:
        first = db.execute(
            """SELECT input_hash, origin_turn FROM research_rounds
               WHERE thread_id=? AND research_id=? AND iteration=1""",
            scope,
        ).fetchone()
        return bool(
            first
            and first["input_hash"] == input_digest(state)
            and (
                first["origin_turn"] == record["turn_id"]
                or record.get("payload", {}).get("task_id")
            )
        )


def decision_recovery_status(journal, record, state):
    """Safe read-only diagnosis; never alter a checkpoint or recovery license."""
    if (journal is None or not record.get("payload") or
            state.get("active_research_id") != record["research_id"]):
        return None
    tasks = ResearchTasks(journal, record["thread_id"], record, state)
    with journal.connection() as db:
        row = db.execute("SELECT MAX(iteration) FROM research_rounds WHERE thread_id=? AND research_id=?", tasks.scope).fetchone()
    iteration = (row[0] or 0) + 1
    try:
        reason = tasks.missing_decision_reason(iteration)
    except SubmissionConflict:
        return None
    if reason:
        return {"version": 1, "iteration": iteration, "reason": reason}
    return None


@contextmanager
def capture_tasks(state):
    try:
        config = get_config()
    except RuntimeError:
        yield None
        return
    metadata = config.get("metadata", {})
    if metadata.get("atlas_submission_version") != 1:
        yield None
        return
    journal = get_submission_journal()
    thread_id = str(config["configurable"]["thread_id"])
    turn_id = state["active_turn_id"]
    record = journal.get(thread_id, turn_id)
    tasks = ResearchTasks(journal, thread_id, record, state)
    tasks.accept_answer()
    token = _active.set(tasks)
    try:
        yield tasks
    finally:
        _active.reset(token)


class ResearchTasks:
    def __init__(self, journal, thread_id, record, state):
        self.journal = journal
        self.scope = thread_id, record["research_id"]
        self.turn_id = record["turn_id"]
        self.input_hash = input_digest(state)
        self.worker_configuration = record.get("configuration") or state.get("effective_config")
        self.record = record
        self.state = self.execution_state(state)
        self.answer_id = record["payload"].get("task_id")
        self.answer = record["payload"]["text"] if self.answer_id else None
        self._source_locks = {}
        self._source_locks_guard = Lock()

    def execution_state(self, state):
        """Bind task ownership to the accepted submission, including old callers."""
        owner = state.get("research_id") or state.get("active_research_id")
        if owner and owner != self.scope[1]:
            raise SubmissionConflict("research_task_input_changed")
        return {**state, "research_id": self.scope[1],
                "turn_id": state.get("turn_id") or self.turn_id}

    def records(self):
        """Rebuild task membership from durable decisions and actual receipts."""
        with self.journal.connection() as db:
            membership = {}
            for row in db.execute("SELECT iteration,decision FROM research_rounds WHERE thread_id=? AND research_id=? ORDER BY iteration", self.scope):
                decision = AIMessage.model_validate_json(row["decision"])
                for call in decision.tool_calls:
                    if call["name"] == "ConductResearch":
                        membership[self.task_id(row["iteration"], call["id"])] = {
                            "tool_call_id": call["id"], "round": row["iteration"],
                            "direction_ids": call["args"].get("direction_ids", []),
                            "object_ids": call["args"].get("object_ids", []),
                            "dimensions": call["args"].get("dimensions", []),
                        }
            plans = {row["task_id"]: json.loads(row["plan"]) for row in db.execute(
                "SELECT task_id,plan FROM research_task_plans WHERE thread_id=? AND research_id=?", self.scope)}
            from deep_research.research_plan import work_signature
            return [{"task_id": row["id"], "research_id": self.scope[1],
                     "status": row["status"], "research_topic": row["topic"],
                     **({"plan": plans[row["id"]], "question_ids": plans[row["id"]]["question_ids"],
                         "question_bindings": plans[row["id"]]["bindings"],
                         "work_signature": work_signature(plans[row["id"]])} if row["id"] in plans else {}),
                     **membership[row["id"]], "result": json.loads(row["result"] or "{}")}
                    for row in db.execute("SELECT id,status,topic,result FROM research_tasks WHERE thread_id=? AND research_id=? ORDER BY id", self.scope)
                    if row["id"] in membership and row["status"] != "rejected"
                    and json.loads(row["result"] or "{}").get("dispatch_status") != "not_dispatched"]

    def execution_plan(self, task_id):
        """Read the plan owned by the original decision, including after an answer."""
        with self.journal.connection() as db:
            row = db.execute("""SELECT p.*, t.topic, r.input_hash AS decision_input, r.origin_turn AS decision_turn,
                r.decision FROM research_task_plans p JOIN research_tasks t ON t.id=p.task_id
                JOIN research_rounds r ON r.thread_id=p.thread_id AND r.research_id=p.research_id AND r.iteration=p.iteration
                WHERE p.task_id=? AND p.thread_id=? AND p.research_id=?""", (task_id, *self.scope)).fetchone()
            if row is None:
                return None
            plan = json.loads(row["plan"])
            decision = AIMessage.model_validate_json(row["decision"])
            call_id = next((call["id"] for call in decision.tool_calls
                            if self.task_id(row["iteration"], call["id"]) == task_id), None)
            expected = decision.response_metadata.get("atlas_task_plans", {}).get(call_id)
            if (row["input_hash"] != row["decision_input"] or row["origin_turn"] != row["decision_turn"]
                    or row["plan_sha256"] != plan.get("plan_sha256") or row["topic"] != plan.get("objective")
                    or expected != plan):
                return {"version": "unavailable"}
            return plan

    def verify_legacy_call(self, task_id, call, state):
        """Old saved topics remain literal; missing question ownership stays unknown."""
        from deep_research.accepted_research_scope import scope_for, safe_scope_text
        with self.journal.connection() as db:
            row = self.task(db, task_id)
            if call.get("args", {}).get("research_topic") != row["topic"]:
                return "task_plan_input_changed"
        scope = scope_for(state)
        if scope is None:
            return None
        if scope.get("version") != 1 or scope.get("schema_revision") == 3:
            return "task_plan_missing"
        directions = {value for row in scope["directions"] for value in (row["id"], row.get("source_direction_id"))}
        if (set(call["args"].get("direction_ids", [])) - directions
                or set(call["args"].get("object_ids", [])) - {obj["id"] for obj in scope["objects"]}
                or not safe_scope_text(row["topic"], scope)):
            return "scope_not_authorized"
        return None

    def rejected_plans(self):
        """Private plan diagnostics do not count as dispatched research tasks."""
        with self.journal.connection() as db:
            return [{"plan_id": row["id"], "research_id": self.scope[1],
                     "reason": json.loads(row["result"] or "{}").get("failure_reason", "not_dispatched")}
                    for row in db.execute("SELECT id,status,result FROM research_tasks WHERE thread_id=? AND research_id=?", self.scope)
                    if row["status"] == "rejected" or json.loads(row["result"] or "{}").get("dispatch_status") == "not_dispatched"]

    def has_worker_job(self, task_id):
        with self.journal.connection() as db:
            return db.execute("SELECT 1 FROM research_worker_jobs WHERE task_id=? AND status IN ('queued','running')",
                              (task_id,)).fetchone() is not None

    def reject_pending(self, task_id, result):
        """Save a refusal without taking over a queued or dispatched job."""
        with self.journal.connection() as db:
            db.execute("""UPDATE research_tasks SET status='rejected',result=? WHERE id=? AND thread_id=? AND research_id=?
                AND status='pending' AND NOT EXISTS(SELECT 1 FROM research_worker_jobs
                    WHERE task_id=research_tasks.id AND status IN ('queued','running'))""",
                (json.dumps({**result, "dispatch_status": "not_dispatched"}, ensure_ascii=False), task_id, *self.scope))

    def evidence_use(self, consumer, producer=None):
        return {
            "producer_task_id": producer or consumer, "producer_turn_id": self.turn_id,
            "consumer_task_id": consumer, "consumer_turn_id": self.turn_id,
        }

    def read_shared_source(self, task_id, url, allowed_urls, read=None, *, job_id=None):
        """Share successful exact-page reads under the same redirect policy and turn."""
        key = (*self.scope, self.turn_id, digest(allowed_urls), url)
        with self._source_locks_guard:
            lock = self._source_locks.setdefault(key, Lock())
        with lock:
            while True:
                with self.journal.connection() as db:
                    row = db.execute(
                        f"SELECT producer_task_id, result FROM research_source_reads WHERE {_SOURCE_KEY}", key,
                    ).fetchone()
                    if row:
                        result = json.loads(row["result"])
                        result["task_uses"] = [self.evidence_use(task_id, row["producer_task_id"])]
                        return result, "accepted", 200
                    if read is None:
                        return None, None, None
                    if job_id is None or self._claim_source(db, key, job_id):
                        break
                time.sleep(0.1)

            result = None
            try:
                result, reason, status = read()
                return result, reason, status
            finally:
                self._finish_source_read(key, task_id, result, job_id)

    @staticmethod
    def _owns_live_job(db, job_id, now):
        return db.execute(
            "SELECT 1 FROM research_worker_jobs WHERE id=? AND status='running' AND owner=? AND lease_until>?",
            (job_id, INSTANCE_ID, now),
        ).fetchone() is not None

    def _claim_source(self, db, key, job_id):
        now = time.time()
        if not self._owns_live_job(db, job_id, now):
            raise SubmissionConflict("research_worker_lease_lost")
        if db.execute(
            f"""SELECT 1 FROM research_source_claims WHERE {_SOURCE_KEY}
                AND EXISTS (SELECT 1 FROM research_worker_jobs
                            WHERE id=research_source_claims.job_id AND status='running' AND lease_until>?)""",
            (*key, now),
        ).fetchone():
            return False
        db.execute("INSERT OR REPLACE INTO research_source_claims VALUES (?, ?, ?, ?, ?, ?)", (*key, job_id))
        return True

    def _finish_source_read(self, key, task_id, result, job_id):
        cacheable = result and len(result["raw_content"]) <= SOURCE_LIMIT
        if job_id is None and not cacheable:
            return
        with self.journal.connection() as db:
            if job_id is not None:
                released = db.execute(
                    f"DELETE FROM research_source_claims WHERE {_SOURCE_KEY} AND job_id=?", (*key, job_id),
                )
                if released.rowcount != 1 or not self._owns_live_job(db, job_id, time.time()):
                    return
            if cacheable:
                db.execute(
                    "INSERT OR IGNORE INTO research_source_reads VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (*key, task_id, json.dumps(result, ensure_ascii=False)),
                )

    def accept_answer(self):
        if not self.answer_id:
            return
        with self.journal.connection() as db:
            row = self.task(db, self.answer_id)
            if row["answer_turn"] == self.turn_id:
                return
            if row["status"] != "awaiting_input":
                raise SubmissionConflict("task_not_awaiting_input")
            output = json.loads(row["result"] or "{}")
            if output.get("recovery"):
                if self.answer not in (RESUME_TASK, USE_MATERIAL):
                    raise SubmissionConflict("invalid_task_recovery")
                output.setdefault("recovery_turns", []).append(self.turn_id)
                db.execute("UPDATE research_tasks SET result=? WHERE id=?",
                           (json.dumps(output, ensure_ascii=False), self.answer_id))
            db.execute(
                """UPDATE research_tasks SET status='pending', owner=NULL, answer_turn=?, answer=?
                   WHERE id=?""",
                (self.turn_id, self.answer, self.answer_id),
            )

    def decision(self, iteration):
        with self.journal.connection() as db:
            row = db.execute(
                """SELECT * FROM research_rounds
                   WHERE thread_id=? AND research_id=? AND iteration=?""",
                (*self.scope, iteration),
            ).fetchone()
            if row:
                if row["input_hash"] != self.input_hash:
                    raise SubmissionConflict("research_task_input_changed")
                return AIMessage.model_validate_json(row["decision"])
        return None

    def task_id(self, iteration, call_id):
        return str(uuid5(NAMESPACE_URL, json.dumps([*self.scope, iteration, call_id])))

    def missing_decision_reason(self, iteration):
        """Reconcile old settled summaries without inventing a model decision."""
        from deep_research.usage_accounting import _hash
        with self.journal.connection() as db:
            first = db.execute("SELECT input_hash FROM research_rounds WHERE thread_id=? AND research_id=? AND iteration=1", self.scope).fetchone()
            if first and first["input_hash"] != self.input_hash:
                raise SubmissionConflict("research_task_input_changed")
            operation = db.execute("""SELECT * FROM research_usage_operations
                WHERE thread_id=? AND research_id=? AND operation='supervisor_decision' AND step_hash=?""",
                (*self.scope, _hash(f"supervisor:{iteration}"))).fetchone()
            if not operation:
                return None
            runs = {attempt["run_id"] for attempt in self.record["attempts"]}
            if operation["turn_id"] != self.turn_id or operation["run_id"] not in runs:
                raise SubmissionConflict("research_task_input_changed")
            if operation["status"] in {"sent", "unknown", "reserved"}:
                return "request_receipt_unknown"
            if operation["status"] in {"completed", "failed"}:
                unknown = db.execute("""SELECT 1 FROM research_tasks WHERE thread_id=? AND research_id=?
                    AND status IN ('running','receipt_unknown','pending','awaiting_input')""", self.scope).fetchone()
                return "request_receipt_unknown" if unknown else "supervisor_decision_not_saved"
        return None

    def save_decision(self, iteration, decision, research_calls, *, tool_decision=None):
        from deep_research.agent_tool_calls import validate_tool_calls
        from deep_research.multi_agent_supervisor import light_supervisor_tool_definitions, supervisor_tool_definitions
        from deep_research.accepted_research_scope import scope_for
        from deep_research.research_plan import verify_plan
        plans = dict(decision.response_metadata.get("atlas_task_plans", {}))
        for call in research_calls:
            plan = plans.get(call["id"]) or call.get("_execution_plan")
            scope = scope_for(self.state)
            if plan is not None:
                if verify_plan(self.state, plan, call):
                    raise SubmissionConflict("research_task_plan_changed")
                plans[call["id"]] = plan
            elif scope and scope.get("schema_revision") == 3:
                raise SubmissionConflict("research_task_plan_missing")
        if plans:
            decision = decision.model_copy(update={"response_metadata": {
                **decision.response_metadata, "atlas_task_plans": plans}})
        definitions = light_supervisor_tool_definitions if (self.worker_configuration or {}).get("report_policy_version") == 2 else supervisor_tool_definitions
        verified = validate_tool_calls(decision, definitions)
        if verified.needs_correction or len(verified.calls) != len(decision.tool_calls):
            raise SubmissionConflict("research_decision_not_validated")
        ids = [call.get("id") for call in research_calls]
        decision_calls = {call["id"]: call for call in decision.tool_calls}
        if (len(set(ids)) != len(ids) or any(not isinstance(identity, str) or not identity for identity in ids)
                or any(call.get("name") != "ConductResearch" or not decision_calls.get(call["id"])
                       or any(decision_calls[call["id"]].get(key) != call.get(key) for key in ("id", "name", "args"))
                       or not isinstance(call.get("args"), dict)
                       or not isinstance(call["args"].get("research_topic"), str)
                       or not call["args"]["research_topic"].strip() for call in research_calls)):
            raise SubmissionConflict("research_decision_not_validated")
        with self.journal.connection() as db:
            if tool_decision and tool_decision.ledger:
                if tool_decision.ledger.journal.path != self.journal.path:
                    raise SubmissionConflict("research_decision_journal_changed")
                tool_decision._owned(db)
            previous = db.execute("SELECT input_hash,decision FROM research_rounds WHERE thread_id=? AND research_id=? AND iteration=?",
                                  (*self.scope, iteration)).fetchone()
            if previous:
                if previous["input_hash"] != self.input_hash or digest(json.loads(previous["decision"])) != digest(decision.model_dump(mode="json")):
                    raise SubmissionConflict("research_decision_changed")
                return
            db.execute(
                "INSERT INTO research_rounds VALUES (?, ?, ?, ?, ?, ?)",
                (
                    *self.scope,
                    iteration,
                    self.turn_id,
                    self.input_hash,
                    decision.model_dump_json(),
                ),
            )
            db.executemany(
                """INSERT INTO research_tasks (id, thread_id, research_id, topic, status)
                   VALUES (?, ?, ?, ?, 'pending')""",
                [
                    (
                        self.task_id(iteration, call["id"]),
                        *self.scope,
                        call["args"]["research_topic"],
                    )
                    for call in research_calls
                ],
            )
            db.executemany("INSERT INTO research_task_plans VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [
                (self.task_id(iteration, call["id"]), *self.scope, self.turn_id, iteration, self.input_hash,
                 plans[call["id"]]["plan_sha256"], json.dumps(plans[call["id"]], ensure_ascii=False))
                for call in research_calls if call["id"] in plans])
            if tool_decision and tool_decision.ledger:
                tool_decision.commit_in_connection(db, decision)

    def task(self, db, task_id):
        row = db.execute(
            "SELECT * FROM research_tasks WHERE id=? AND thread_id=? AND research_id=?",
            (task_id, *self.scope),
        ).fetchone()
        if row is None:
            raise SubmissionConflict("research_task_missing")
        return row

    def manager_candidates(self, task_ids):
        with self.journal.connection() as db:
            candidates = []
            for task_id in task_ids:
                row = self.task(db, task_id)
                result = json.loads(row["result"]) if row["result"] else {}
                reassigned = db.execute(
                    "SELECT 1 FROM research_task_reassignments WHERE task_id=?", (task_id,)
                ).fetchone()
                candidates.append({
                    "task_id": task_id, "topic": row["topic"], "status": row["status"],
                    "finding": (result.get("compressed_research") or "")[:1200],
                    "sources": [source["url"] for source in result.get("sources", [])][:5],
                    "can_reassign": row["status"] == "failed" and bool(result.get("evidence_missing"))
                    and not reassigned and not row["answer_turn"] and not self.answer_id,
                })
            return candidates

    def manager_batch(self, iteration, batch):
        with self.journal.connection() as db:
            row = db.execute(
                """SELECT plan FROM research_manager_batches
                   WHERE thread_id=? AND research_id=? AND turn_id=? AND iteration=? AND batch=?""",
                (*self.scope, self.turn_id, iteration, batch),
            ).fetchone()
            return json.loads(row["plan"]) if row else None

    def save_manager_batch(self, iteration, batch, plan):
        with self.journal.connection() as db:
            for change in plan["reassign"]:
                task_id = change["task_id"]
                row = self.task(db, task_id)
                if row["status"] != "failed" or row["answer_turn"] or not json.loads(row["result"] or "{}").get("evidence_missing"):
                    raise SubmissionConflict("research_task_reassignment_conflict")
                db.execute(
                    "INSERT INTO research_task_reassignments VALUES (?, ?, ?, ?, ?, ?)",
                    (task_id, self.turn_id, batch, change["approach"], change["reason"],
                     json.dumps(dict(row), ensure_ascii=False)),
                )
                db.execute("UPDATE research_tasks SET status='pending', owner=NULL, result=NULL WHERE id=?", (task_id,))
            db.execute(
                "INSERT INTO research_manager_batches VALUES (?, ?, ?, ?, ?, ?)",
                (*self.scope, self.turn_id, iteration, batch, json.dumps(plan, ensure_ascii=False)),
            )

    def reassigned_approach(self, task_id):
        with self.journal.connection() as db:
            row = db.execute("SELECT approach FROM research_task_reassignments WHERE task_id=?", (task_id,)).fetchone()
            return row["approach"] if row else None

    def batch_task_ids(self, task_ids, batch):
        with self.journal.connection() as db:
            later = {row["task_id"] for row in db.execute(
                "SELECT task_id FROM research_task_reassignments WHERE turn_id=? AND batch>?",
                (self.turn_id, batch),
            )}
            return [task_id for task_id in task_ids if task_id not in later]

    def claim(self, task_id):
        with self.journal.connection() as db:
            row = self.task(db, task_id)
            result = json.loads(row["result"]) if row["result"] else {}
            status = row["status"]
            if status == "running":
                if row["owner"] == INSTANCE_ID:
                    raise SubmissionConflict("research_task_already_running")
                db.execute(
                    "UPDATE research_tasks SET status='receipt_unknown' WHERE id=?",
                    (task_id,),
                )
                status = "receipt_unknown"
            if status != "pending":
                return status, result, None
            db.execute(
                "UPDATE research_tasks SET status='running', owner=? WHERE id=?",
                (INSTANCE_ID, task_id),
            )
            return "running", result, row["answer"]

    def save_progress(self, task_id, values, *, job_id=None):
        with self.journal.connection() as db:
            row = self.task(db, task_id)
            if job_id is not None and not db.execute(
                """SELECT 1 FROM research_worker_jobs WHERE id=? AND task_id=? AND turn_id=?
                   AND status='running' AND owner=? AND lease_until>?""",
                (job_id, task_id, self.turn_id, INSTANCE_ID, time.time()),
            ).fetchone():
                raise SubmissionConflict("research_worker_lease_lost")
            if row["status"] != "running" or row["owner"] != INSTANCE_ID:
                raise SubmissionConflict("research_task_claim_lost")
            progress = {**json.loads(row["result"] or "{}"), **values}
            for item in progress["source_evidence"]:
                if not item.get("task_uses"):
                    item["task_uses"] = [self.evidence_use(task_id)]
            db.execute("UPDATE research_tasks SET result=? WHERE id=?",
                       (json.dumps(progress, ensure_ascii=False), task_id))
        from deep_research.activity_events import task_progress
        task_progress("saved", len(progress["sources"]))

    def page_summary(self, task_id, url, body_sha256, model_revision, *, summary=None, job_id=None):
        """Cache only a successful exact-input summary in this research scope."""
        if summary is not None and (not isinstance(summary, str) or not summary.strip() or len(summary) > SOURCE_LIMIT):
            return None
        with self.journal.connection() as db:
            row = self.task(db, task_id)
            if row["status"] != "running" or row["owner"] != INSTANCE_ID:
                raise SubmissionConflict("research_task_claim_lost")
            if job_id is not None and not db.execute(
                """SELECT 1 FROM research_worker_jobs WHERE id=? AND task_id=? AND turn_id=?
                   AND status='running' AND owner=? AND lease_until>?""",
                (job_id, task_id, self.turn_id, INSTANCE_ID, time.time()),
            ).fetchone():
                raise SubmissionConflict("research_worker_lease_lost")
            # Material content belongs to the private task store, never usage
            # metadata. This additive table does not change historical rows.
            db.execute("""CREATE TABLE IF NOT EXISTS research_page_summaries (
                thread_id TEXT NOT NULL, research_id TEXT NOT NULL,
                version INTEGER NOT NULL, url TEXT NOT NULL,
                body_sha256 TEXT NOT NULL, model_revision TEXT NOT NULL,
                summary TEXT NOT NULL, summary_sha256 TEXT NOT NULL,
                PRIMARY KEY(thread_id,research_id,version,url,body_sha256,model_revision))""")
            key = (*self.scope, 1, url, body_sha256, model_revision)
            if summary is not None:
                db.execute("INSERT OR IGNORE INTO research_page_summaries VALUES(?,?,?,?,?,?,?,?)",
                           (*key, summary, hashlib.sha256(summary.encode()).hexdigest()))
            cached = db.execute("""SELECT summary,summary_sha256 FROM research_page_summaries
                WHERE thread_id=? AND research_id=? AND version=? AND url=? AND body_sha256=? AND model_revision=?""", key).fetchone()
        if cached and hashlib.sha256(cached["summary"].encode()).hexdigest() == cached["summary_sha256"]:
            return cached["summary"]
        return None

    def finish(self, task_id, status, result, *, job_id=None):
        with self.journal.connection() as db:
            if job_id is not None:
                job = db.execute(
                    """UPDATE research_worker_jobs SET status='finished', lease_until=NULL, delivery=?
                       WHERE id=? AND task_id=? AND status='running' AND owner=? AND lease_until>?""",
                    (json.dumps([status, result], ensure_ascii=False), job_id, task_id, INSTANCE_ID, time.time()),
                )
                if job.rowcount != 1:
                    raise SubmissionConflict("research_worker_lease_lost")
            updated = db.execute(
                """UPDATE research_tasks SET status=?, result=?
                   WHERE id=? AND status='running' AND owner=?""",
                (status, json.dumps(result, ensure_ascii=False), task_id, INSTANCE_ID),
            )
            if updated.rowcount != 1:
                raise SubmissionConflict("research_task_claim_lost")

    def snapshot(self):
        with self.journal.connection() as db:
            db.execute(
                "INSERT OR REPLACE INTO research_task_snapshots VALUES (?, ?, ?)",
                (
                    self.scope[0],
                    self.turn_id,
                    json.dumps(_public_tasks(db, self.scope), ensure_ascii=False),
                ),
            )
