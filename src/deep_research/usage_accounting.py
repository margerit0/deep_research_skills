"""Durable request receipts and research quotas at the outbound boundary.

The submission database is the authority. Activity events are observations,
never another source of requests. Only hashes, safe identifiers and measured
usage are retained here; prompts, pages, responses and credentials are not.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal, InvalidOperation
import hashlib
import json
import os
import sqlite3
import threading
import time
from uuid import uuid4
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.runnables.base import RunnableBindingBase
import httpx


_scope = ContextVar("research_usage_scope", default=None)
_request = ContextVar("research_usage_request", default=None)
_logical = ContextVar("research_usage_logical", default=None)
_mode = ContextVar("research_usage_mode", default="native")
_tool_decision = ContextVar("research_tool_decision", default=None)
_dispatch_lock = threading.Lock()
TOKEN_FIELDS = ("input_tokens", "output_tokens", "total_tokens", "cache_read_tokens", "reasoning_tokens")
PHASES = {
    "clarify_with_user": "scoping", "write_research_brief": "brief",
    "supervisor": "supervisor", "supervisor_tools": "investigation",
    "llm_call": "investigation", "tool_node": "investigation",
    "compress_research": "compression", "final_report_generation": "writing",
}


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def initialize_usage_tables(db):
    """Add tables without changing or backfilling historical submissions."""
    db.execute("""CREATE TABLE IF NOT EXISTS research_usage_budgets (
        thread_id TEXT NOT NULL, research_id TEXT NOT NULL, policy TEXT,
        rates TEXT NOT NULL, stage INTEGER NOT NULL DEFAULT 0,
        sequence INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(thread_id,research_id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS research_usage_operations (
        id TEXT PRIMARY KEY, thread_id TEXT NOT NULL, research_id TEXT NOT NULL,
        turn_id TEXT NOT NULL, run_id TEXT NOT NULL, attempt_id TEXT,
        node_id TEXT NOT NULL, task_id TEXT, phase TEXT NOT NULL,
        operation TEXT NOT NULL, step_hash TEXT NOT NULL, dimension TEXT,
        stage INTEGER NOT NULL, status TEXT NOT NULL, owner TEXT NOT NULL,
        token TEXT NOT NULL, result TEXT, reason TEXT, local_outcome TEXT,
        UNIQUE(thread_id,research_id,operation,step_hash))""")
    db.execute("""CREATE INDEX IF NOT EXISTS research_usage_scope
        ON research_usage_operations(thread_id,research_id,run_id)""")
    db.execute("""CREATE TABLE IF NOT EXISTS research_usage_attempts (
        id TEXT PRIMARY KEY, operation_id TEXT NOT NULL, ordinal INTEGER NOT NULL,
        run_id TEXT, turn_id TEXT, accepted_attempt_id TEXT,
        kind TEXT NOT NULL, model_revision TEXT, provider TEXT,
        mode TEXT NOT NULL DEFAULT 'native',
        is_retry INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL, known_sent INTEGER NOT NULL DEFAULT 0,
        reason TEXT, input_tokens INTEGER, output_tokens INTEGER,
        total_tokens INTEGER, cache_read_tokens INTEGER, reasoning_tokens INTEGER,
        actual_amount TEXT, currency TEXT, estimated_amount TEXT, rate_version TEXT,
        hidden_retries INTEGER NOT NULL DEFAULT 0, settled_order INTEGER,
        started_at REAL, dispatched_at REAL,
        UNIQUE(operation_id,ordinal),
        FOREIGN KEY(operation_id) REFERENCES research_usage_operations(id))""")
    if "mode" not in {row[1] for row in db.execute("PRAGMA table_info(research_usage_attempts)")}:
        db.execute("ALTER TABLE research_usage_attempts ADD COLUMN mode TEXT NOT NULL DEFAULT 'native'")
    columns = {row[1] for row in db.execute("PRAGMA table_info(research_usage_attempts)")}
    for column in ("run_id", "turn_id", "accepted_attempt_id"):
        if column not in columns:
            db.execute(f"ALTER TABLE research_usage_attempts ADD COLUMN {column} TEXT")
    if "is_retry" not in columns:
        db.execute("ALTER TABLE research_usage_attempts ADD COLUMN is_retry INTEGER NOT NULL DEFAULT 0")
    if "dispatch_metered" not in columns:
        db.execute("ALTER TABLE research_usage_attempts ADD COLUMN dispatch_metered INTEGER NOT NULL DEFAULT 0")
    for column in ("started_at", "dispatched_at"):
        if column not in columns:
            db.execute(f"ALTER TABLE research_usage_attempts ADD COLUMN {column} REAL")
    # Validated decisions belong to private execution storage, not to the
    # public usage ledger. No malformed assistant payload is retained.
    db.execute("""CREATE TABLE IF NOT EXISTS research_tool_decisions (
        operation_id TEXT PRIMARY KEY, role TEXT NOT NULL, input_hash TEXT NOT NULL,
        run_id TEXT NOT NULL, owner TEXT NOT NULL, state TEXT NOT NULL,
        correction_claimed INTEGER NOT NULL DEFAULT 0,
        original_batch TEXT, final_response TEXT, reason TEXT,
        FOREIGN KEY(operation_id) REFERENCES research_usage_operations(id))""")


def configured_usage_rates():
    try:
        rates = json.loads(os.getenv("ATLAS_USAGE_RATES") or "[]")
    except (TypeError, ValueError):
        return []
    return [row for row in rates if isinstance(row, dict)] if isinstance(rates, list) else []


def freeze_research_usage(db, thread_id, research_id, configuration):
    """Freeze server pricing and quotas in the original acceptance transaction."""
    policy = (configuration or {}).get("research_budget")
    if not policy:
        return
    rates = []
    if policy.get("pricing_revision"):
        from deep_research.run_configuration import archive
        definition = archive(policy["pricing_revision"])
        if definition.get("kind") != "pricing":
            raise UsageBudgetExceeded("pricing_revision_unavailable")
        rates = definition.get("rates", [])
    encoded = json.dumps(policy, sort_keys=True)
    previous = db.execute("SELECT policy FROM research_usage_budgets WHERE thread_id=? AND research_id=?", (thread_id, research_id)).fetchone()
    if previous and previous[0] != encoded:
        raise UsageBudgetExceeded("budget_snapshot_mismatch")
    db.execute("INSERT OR IGNORE INTO research_usage_budgets(thread_id,research_id,policy,rates) VALUES(?,?,?,?)",
               (thread_id, research_id, encoded, json.dumps(rates)))


class UsageBudgetExceeded(ValueError):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


@dataclass
class Reservation:
    allowed: bool
    reason: str | None = None
    status: str = "rejected"
    id: str | None = None
    token: str | None = None
    ledger: object | None = field(default=None, repr=False)
    result: object | None = None


@dataclass
class UsageScope:
    ledger: object | None
    thread_id: str
    research_id: str
    turn_id: str
    run_id: str
    attempt_id: str
    command_id: str
    node_id: str
    phase: str
    policy: dict | None
    task_id: str | None = None
    calls: dict = field(default_factory=dict)
    managed: bool = False
    worker_job_id: int | None = None


class UsageLedger:
    def __init__(self, journal):
        self.journal = journal

    @contextmanager
    def connection(self):
        with self.journal.connection() as db:
            initialize_usage_tables(db)
            yield db

    @staticmethod
    def _bump(db, scope):
        db.execute("UPDATE research_usage_budgets SET sequence=sequence+1 WHERE thread_id=? AND research_id=?",
                   (scope.thread_id, scope.research_id))

    @staticmethod
    def _fence(db, scope):
        from deep_research.event_journal import INSTANCE_ID
        if scope.worker_job_id is not None:
            owned = db.execute("""SELECT 1 FROM research_worker_jobs
                WHERE id=? AND status='running' AND owner=? AND lease_until>?""",
                (scope.worker_job_id, INSTANCE_ID, time.time())).fetchone()
            if not owned:
                raise UsageBudgetExceeded("research_worker_lease_lost")
        elif scope.managed:
            owned = db.execute("""SELECT 1 FROM attempts WHERE run_id=? AND thread_id=? AND turn_id=?
                AND owner_id=? AND rejected=0 AND run_id=(SELECT run_id FROM attempts
                    WHERE thread_id=? AND turn_id=? ORDER BY rowid DESC LIMIT 1)""",
                (scope.run_id, scope.thread_id, scope.turn_id, INSTANCE_ID, scope.thread_id, scope.turn_id)).fetchone()
            if not owned:
                raise UsageBudgetExceeded("execution_owner_lost")

    def ensure(self, scope, rates=None):
        with self.connection() as db:
            row = db.execute("SELECT policy FROM research_usage_budgets WHERE thread_id=? AND research_id=?",
                             (scope.thread_id, scope.research_id)).fetchone()
            policy = json.dumps(scope.policy, sort_keys=True) if scope.policy else None
            if row:
                if row[0] != policy:
                    raise UsageBudgetExceeded("budget_snapshot_mismatch")
                return
            if rates is None:
                if scope.policy:
                    reference = scope.policy.get("pricing_revision")
                    if reference:
                        from deep_research.run_configuration import archive
                        prices = archive(reference)
                        if prices.get("kind") != "pricing":
                            raise UsageBudgetExceeded("pricing_revision_unavailable")
                        rates = prices.get("rates", [])
                    else:
                        rates = []
                else:
                    rates = configured_usage_rates()
            db.execute("INSERT INTO research_usage_budgets(thread_id,research_id,policy,rates) VALUES(?,?,?,?)",
                       (scope.thread_id, scope.research_id, policy, json.dumps(rates if isinstance(rates, list) else [])))

    @staticmethod
    def _counts(db, scope, dimension, stage=None):
        if dimension == "summary":
            rows = db.execute("""SELECT a.status FROM research_usage_attempts a
                JOIN research_usage_operations o ON o.id=a.operation_id
                WHERE o.thread_id=? AND o.research_id=? AND a.kind='summary'""",
                (scope.thread_id, scope.research_id)).fetchall()
        else:
            rows = db.execute("""SELECT status FROM research_usage_operations
                WHERE thread_id=? AND research_id=? AND dimension=?""",
                (scope.thread_id, scope.research_id, dimension)).fetchall()
        used = sum(row[0] in {"sent", "unknown", "completed", "failed"} for row in rows)
        reserved = sum(row[0] == "reserved" for row in rows)
        return used, reserved

    def _available(self, db, scope, dimension, stage):
        if not scope.policy or dimension is None:
            return None
        limit = scope.policy[{"query": "query_limit", "summary": "summary_limit", "supervisor": "supervisor_limit"}[dimension]]
        used, reserved = self._counts(db, scope, dimension)
        if used + reserved >= limit:
            return dimension + "_budget_exhausted"
        if dimension == "query":
            row = db.execute("SELECT stage FROM research_usage_budgets WHERE thread_id=? AND research_id=?",
                             (scope.thread_id, scope.research_id)).fetchone()
            current = row[0]
            if stage is not None and stage != current:
                return "budget_stage_mismatch"
            stages = scope.policy.get("stage_query_limits")
            if stages:
                if isinstance(stages, dict):
                    stages = list(stages.values())
                if used + reserved >= sum(stages[:current + 1]):
                    return "query_stage_exhausted"
        return None

    def reserve(self, scope, operation, step_key, dimension=None, stage=None):
        step = _hash(step_key)
        identifier = _hash([scope.thread_id, scope.research_id, operation, step])
        with self.connection() as db:
            self._fence(db, scope)
            row = db.execute("SELECT * FROM research_usage_operations WHERE id=?", (identifier,)).fetchone()
            if (row and row["status"] == "reserved" and scope.managed
                    and row["run_id"] != scope.run_id and row["owner"] == scope.command_id):
                # No send intention was committed. The accepted resume fences
                # the old holder before transferring its unused reservation.
                token = str(uuid4())
                db.execute("UPDATE research_usage_operations SET token=?,run_id=?,attempt_id=? WHERE id=?",
                           (token, scope.run_id, scope.attempt_id, identifier))
                self._bump(db, scope)
                return Reservation(True, None, "reserved", identifier, token, self)
            if row and row["status"] != "released":
                return Reservation(False, "operation_" + row["status"], row["status"], identifier, None, self,
                                   json.loads(row["result"]) if row["result"] else None)
            reason = self._available(db, scope, dimension, stage)
            if reason:
                return Reservation(False, reason)
            current = db.execute("SELECT stage FROM research_usage_budgets WHERE thread_id=? AND research_id=?",
                                 (scope.thread_id, scope.research_id)).fetchone()[0]
            token = str(uuid4())
            values = (identifier, scope.thread_id, scope.research_id, scope.turn_id, scope.run_id,
                      scope.attempt_id, scope.node_id, scope.task_id, scope.phase, operation,
                      step, dimension, current, "reserved", scope.command_id, token)
            if row:
                db.execute("UPDATE research_usage_operations SET status='reserved',owner=?,token=?,reason=NULL WHERE id=?",
                           (scope.command_id, token, identifier))
            else:
                db.execute("""INSERT INTO research_usage_operations
                    (id,thread_id,research_id,turn_id,run_id,attempt_id,node_id,task_id,phase,
                     operation,step_hash,dimension,stage,status,owner,token)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", values)
            self._bump(db, scope)
        return Reservation(True, None, "reserved", identifier, token, self)

    def change(self, scope, reservation, status, result=None, reason=None):
        if not reservation or not reservation.allowed:
            raise UsageBudgetExceeded("reservation_not_owned")
        with self.connection() as db:
            self.change_in_connection(db, scope, reservation, status, result, reason)
        reservation.status = status

    def change_in_connection(self, db, scope, reservation, status, result=None, reason=None):
        """Commit a business decision with its tasks using the same transaction."""
        self._fence(db, scope)
        row = db.execute("SELECT status,token FROM research_usage_operations WHERE id=?", (reservation.id,)).fetchone()
        if not reservation.allowed or not row or row["token"] != reservation.token:
            raise UsageBudgetExceeded("reservation_not_owned")
        if status == "released" and row["status"] != "reserved":
            raise UsageBudgetExceeded("dispatched_reservation_cannot_release")
        if status == "sent" and row["status"] != "reserved":
            raise UsageBudgetExceeded("operation_already_dispatched")
        if row["status"] in {"completed", "failed"}:
            return
        db.execute("UPDATE research_usage_operations SET status=?,result=?,reason=? WHERE id=? AND token=?",
                   (status, json.dumps({"receipt_hash": _hash(result)}) if result is not None else None,
                    reason, reservation.id, reservation.token))
        self._bump(db, scope)

    def local(self, scope, operation, step_key, outcome):
        reservation = self.reserve(scope, operation, step_key)
        if reservation.allowed:
            with self.connection() as db:
                db.execute("UPDATE research_usage_operations SET status='completed',local_outcome=? WHERE id=? AND token=?",
                           (outcome, reservation.id, reservation.token))
                self._bump(db, scope)
        return reservation

    def advance(self, scope, stage):
        if type(stage) is not int or not 0 <= stage <= 2:
            raise UsageBudgetExceeded("budget_stage_invalid")
        with self.connection() as db:
            current = db.execute("SELECT stage FROM research_usage_budgets WHERE thread_id=? AND research_id=?",
                                 (scope.thread_id, scope.research_id)).fetchone()[0]
            if stage < current or stage > current + 1:
                raise UsageBudgetExceeded("budget_stage_invalid")
            db.execute("UPDATE research_usage_budgets SET stage=? WHERE thread_id=? AND research_id=?",
                       (stage, scope.thread_id, scope.research_id))
            self._bump(db, scope)

    def disabled(self, scope, model_revision):
        with self.connection() as db:
            return self._disabled(db, scope, model_revision)

    @staticmethod
    def _disabled(db, scope, model_revision):
        rows = db.execute("""SELECT a.status,a.reason,a.kind FROM research_usage_attempts a
                JOIN research_usage_operations o ON o.id=a.operation_id
                WHERE o.thread_id=? AND o.research_id=? AND a.model_revision=?
                  AND a.settled_order IS NOT NULL
                ORDER BY a.settled_order""", (scope.thread_id, scope.research_id, model_revision)).fetchall()
        streak = 0
        for row in rows:
            streak = streak + 1 if row[2] == "summary" and row[0] == "failed" and row[1] == "incomplete" else 0
            if streak >= 3:
                return True
        return False

    def start_attempt(self, scope, operation, step_key, kind, model_revision, provider=None, mode="native"):
        identifier = _hash([scope.thread_id, scope.research_id, operation, _hash(step_key)])
        with self.connection() as db:
            self._fence(db, scope)
            decision = db.execute("SELECT * FROM research_tool_decisions WHERE operation_id=?", (identifier,)).fetchone()
            if decision:
                active_decision = _tool_decision.get()
                if (active_decision is None or decision["owner"] != active_decision.owner
                        or decision["run_id"] != scope.run_id or decision["state"] != "reading"):
                    raise UsageBudgetExceeded("tool_decision_not_owned")
                count = db.execute("SELECT count(*) FROM research_usage_attempts WHERE operation_id=? AND status!='released'",
                                   (identifier,)).fetchone()[0]
                if count >= active_decision.maximum:
                    raise UsageBudgetExceeded("model_request_budget_exhausted")
                if mode == "correction" and db.execute("""SELECT 1 FROM research_usage_attempts
                    WHERE operation_id=? AND mode='correction' AND status!='released'""", (identifier,)).fetchone():
                    raise UsageBudgetExceeded("correction_already_sent")
            row = db.execute("SELECT * FROM research_usage_operations WHERE id=?", (identifier,)).fetchone()
        if row is None:
            reserved = self.reserve(scope, operation, step_key)
            if not reserved.allowed:
                raise UsageBudgetExceeded(reserved.reason)
            identifier = reserved.id
        with self.connection() as db:
            self._fence(db, scope)
            active = db.execute("SELECT * FROM research_usage_attempts WHERE operation_id=? AND status IN ('reserved','sent','unknown')",
                                (identifier,)).fetchone()
            if active:
                if (scope.managed and active["status"] == "reserved" and active["dispatch_metered"] == 1
                        and active["run_id"] != scope.run_id and row["owner"] == scope.command_id):
                    # The fenced old process never reached its metered transport.
                    # A sent, unmetered or same-process request remains unknown.
                    db.execute("UPDATE research_usage_attempts SET status='released',reason='resume_before_transport' WHERE id=?",
                               (active["id"],))
                    db.execute("UPDATE research_usage_operations SET status='reserved',run_id=?,attempt_id=? WHERE id=?",
                               (scope.run_id, scope.attempt_id, identifier))
                else:
                    raise UsageBudgetExceeded("request_receipt_unknown")
            if kind == "summary" and scope.policy:
                if self._disabled(db, scope, model_revision):
                    raise UsageBudgetExceeded("summary_model_disabled")
                reason = self._available(db, scope, "summary", None)
                if reason:
                    raise UsageBudgetExceeded(reason)
            ordinal = db.execute("SELECT COALESCE(MAX(ordinal),0)+1 FROM research_usage_attempts WHERE operation_id=?", (identifier,)).fetchone()[0]
            retried = bool(db.execute("SELECT 1 FROM research_usage_attempts WHERE operation_id=? AND (known_sent=1 OR status IN ('sent','unknown')) LIMIT 1", (identifier,)).fetchone())
            attempt = _hash([identifier, ordinal])
            db.execute("""INSERT INTO research_usage_attempts
                (id,operation_id,ordinal,run_id,turn_id,accepted_attempt_id,kind,model_revision,provider,mode,is_retry,started_at,status)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,'reserved')""",
                (attempt, identifier, ordinal, scope.run_id, scope.turn_id, scope.attempt_id, kind, model_revision, provider, mode, int(retried), time.time()))
            self._bump(db, scope)
        return attempt

    def mark_attempt_sent(self, scope, identifier):
        with self.connection() as db:
            self._fence(db, scope)
            row = db.execute("SELECT operation_id,status FROM research_usage_attempts WHERE id=?", (identifier,)).fetchone()
            if not row or row["status"] != "reserved":
                raise UsageBudgetExceeded("request_reservation_not_owned")
            # This intention is written after admission and before transport.
            # If the process dies here it remains unknown, rather than being
            # released or added to confirmed request totals.
            db.execute("UPDATE research_usage_attempts SET status='sent',dispatched_at=? WHERE id=?", (time.time(), identifier))
            db.execute("UPDATE research_usage_operations SET status='sent' WHERE id=?", (row["operation_id"],))
            self._bump(db, scope)

    def meter_attempt(self, scope, identifier):
        """Prove a dispatch hook exists before permitting an unsent resume."""
        with self.connection() as db:
            self._fence(db, scope)
            db.execute("UPDATE research_usage_attempts SET dispatch_metered=1 WHERE id=? AND status='reserved'", (identifier,))

    def release_attempt(self, scope, identifier, reason=None):
        with self.connection() as db:
            row = db.execute("SELECT operation_id,status FROM research_usage_attempts WHERE id=?", (identifier,)).fetchone()
            if not row or row["status"] != "reserved":
                raise UsageBudgetExceeded("dispatched_request_cannot_release")
            db.execute("UPDATE research_usage_attempts SET status='released',reason=? WHERE id=?", (reason, identifier))
            prior = db.execute("SELECT status FROM research_usage_attempts WHERE operation_id=? AND status IN ('completed','failed','sent','unknown') ORDER BY ordinal DESC LIMIT 1", (row["operation_id"],)).fetchone()
            if not db.execute("SELECT 1 FROM research_tool_decisions WHERE operation_id=?", (row["operation_id"],)).fetchone():
                db.execute("UPDATE research_usage_operations SET status=? WHERE id=?", (prior[0] if prior else "released", row["operation_id"]))
            self._bump(db, scope)

    def finish_attempt(self, scope, identifier, *, outcome="completed", reason=None, usage=None, actual=None, hidden_retries=False):
        measured = normalize_usage(usage)
        with self.connection() as db:
            row = db.execute("SELECT a.*,o.thread_id,o.research_id FROM research_usage_attempts a JOIN research_usage_operations o ON o.id=a.operation_id WHERE a.id=?", (identifier,)).fetchone()
            if not row or row["thread_id"] != scope.thread_id or row["research_id"] != scope.research_id:
                raise UsageBudgetExceeded("request_identity_mismatch")
            fields = {key: measured[key] if measured.get(key) is not None else row[key] for key in TOKEN_FIELDS}
            amount, currency = _actual(actual)
            amount = amount if amount is not None else row["actual_amount"]
            currency = currency if currency is not None else row["currency"]
            rates = json.loads(db.execute("SELECT rates FROM research_usage_budgets WHERE thread_id=? AND research_id=?", (scope.thread_id, scope.research_id)).fetchone()[0])
            estimate, estimated_currency, rate_version = _estimate(
                fields, rates, row["model_revision"], row["kind"], row["provider"],
                row["dispatched_at"] if row["dispatched_at"] is not None else row["started_at"],
            )
            if amount is not None:
                estimate, rate_version = None, None
            elif estimated_currency:
                currency = estimated_currency
            current = db.execute("SELECT sequence FROM research_usage_budgets WHERE thread_id=? AND research_id=?", (scope.thread_id, scope.research_id)).fetchone()[0]
            # Late metadata updates an original receipt, never creates an attempt.
            settled = row["settled_order"] or current + 1
            final = row["status"] if row["settled_order"] is not None else outcome
            db.execute("""UPDATE research_usage_attempts SET status=?,known_sent=1,reason=?,
                input_tokens=?,output_tokens=?,total_tokens=?,cache_read_tokens=?,reasoning_tokens=?,
                actual_amount=?,currency=?,estimated_amount=?,rate_version=?,hidden_retries=?,settled_order=? WHERE id=?""",
                (final, reason if row["settled_order"] is None else row["reason"], *(fields[key] for key in TOKEN_FIELDS),
                 amount, currency, estimate, rate_version, int(hidden_retries or row["hidden_retries"]), settled, identifier))
            if not db.execute("SELECT 1 FROM research_tool_decisions WHERE operation_id=?", (row["operation_id"],)).fetchone():
                db.execute("UPDATE research_usage_operations SET status=? WHERE id=?", (final, row["operation_id"]))
            self._bump(db, scope)

    def summary(self, thread_id, research_id, run_id):
        with self.connection() as db:
            budget = db.execute("SELECT * FROM research_usage_budgets WHERE thread_id=? AND research_id=?", (thread_id, research_id)).fetchone()
            if not budget:
                return None
            ops = [dict(row) for row in db.execute("SELECT * FROM research_usage_operations WHERE thread_id=? AND research_id=?", (thread_id, research_id))]
            attempts = [dict(row) for row in db.execute("""SELECT a.*,o.run_id AS operation_run_id,o.phase,o.operation,o.task_id
                FROM research_usage_attempts a JOIN research_usage_operations o ON o.id=a.operation_id
                WHERE o.thread_id=? AND o.research_id=?""", (thread_id, research_id))]
            for row in attempts:
                if row["run_id"] is None:
                    row["run_id"] = row["operation_run_id"]
            policy = json.loads(budget["policy"]) if budget["policy"] else None
            view = None
            if policy:
                scope = UsageScope(self, thread_id, research_id, "", run_id, "", "", "", "", policy)
                view = {key: policy[key] for key in ("version", "profile", "query_limit", "summary_limit", "supervisor_limit", "source_target")}
                view.update(stage=budget["stage"], reason=None)
                for dimension, key in (("query", "queries"), ("summary", "summaries"), ("supervisor", "supervisor")):
                    used, reserved = self._counts(db, scope, dimension)
                    maximum = policy[{"query": "query_limit", "summary": "summary_limit", "supervisor": "supervisor_limit"}[dimension]]
                    view[key] = {"used": used, "reserved": reserved, "remaining": max(0, maximum - used - reserved)}
                    if used + reserved >= maximum:
                        view["reason"] = dimension + "_budget_exhausted"
        run_attempts = [row for row in attempts if row["run_id"] == run_id]
        run_ops = [row for row in ops if row["run_id"] == run_id]
        stages = sorted({(row["phase"], row["operation"]) for row in ops})
        return {"version": 1, "as_of": budget["sequence"], "research_id": research_id, "run_id": run_id,
                "budget": view, "run_totals": _totals(run_attempts, run_ops), "research_totals": _totals(attempts, ops),
                "by_stage": [{"phase": phase, "operation": operation, "totals": _totals(
                    [row for row in run_attempts if (row["phase"], row["operation"]) == (phase, operation)],
                    [row for row in run_ops if (row["phase"], row["operation"]) == (phase, operation)])} for phase, operation in stages],
                "coverage": _coverage(attempts), "costs": {"run": _costs(run_attempts), "research": _costs(attempts)}}


def _number(value):
    return value if type(value) is int and value >= 0 else None


def normalize_usage(value):
    """Keep absent components absent; cache/reasoning are subsets of totals."""
    if value is None:
        return {}
    if hasattr(value, "usage_metadata"):
        metadata = getattr(value, "response_metadata", {}) or {}
        value = metadata.get("token_usage") or metadata.get("usage") or value.usage_metadata or {}
    elif hasattr(value, "model_dump"):
        value = value.model_dump()
    if not isinstance(value, dict):
        return {}
    if isinstance(value.get("usage"), dict):
        value = value["usage"]
    incoming = _number(value.get("input_tokens", value.get("prompt_tokens")))
    outgoing = _number(value.get("output_tokens", value.get("completion_tokens")))
    total = _number(value.get("total_tokens"))
    details_in = value.get("input_token_details") or value.get("input_tokens_details") or value.get("prompt_tokens_details") or {}
    details_out = value.get("output_token_details") or value.get("output_tokens_details") or value.get("completion_tokens_details") or {}
    details_in = details_in if isinstance(details_in, dict) else {}
    details_out = details_out if isinstance(details_out, dict) else {}
    return {"input_tokens": incoming, "output_tokens": outgoing,
            "total_tokens": total if total is not None else (incoming + outgoing if incoming is not None and outgoing is not None else None),
            "cache_read_tokens": _number(value.get("cache_read_tokens", details_in.get("cache_read", details_in.get("cached_tokens")))),
            "reasoning_tokens": _number(value.get("reasoning_tokens", details_out.get("reasoning", details_out.get("reasoning_tokens"))))}


def _decimal(value):
    try:
        item = Decimal(str(value))
        return item if item.is_finite() and item >= 0 else None
    except (InvalidOperation, TypeError, ValueError):
        return None


def _actual(value):
    if not isinstance(value, dict) or not isinstance(value.get("currency"), str) or not value["currency"].strip():
        return None, None
    number = _decimal(value.get("amount"))
    return (format(number, "f"), value["currency"]) if number is not None else (None, None)


def _rate_timestamp(value):
    if isinstance(value, (float, int)) and not isinstance(value, bool):
        return float(value) if _decimal(value) is not None else None
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed.timestamp() if parsed.tzinfo is not None else None
        except (ValueError, OverflowError):
            pass
    return None


def _estimate(fields, rates, model_revision, kind, provider=None, dispatched_at=None):
    for rate in rates:
        if (not isinstance(rate, dict) or rate.get("model_revision") != model_revision or not rate.get("version")
                or not isinstance(rate.get("currency"), str) or not rate["currency"].strip()):
            continue
        if rate.get("provider") is not None and rate["provider"] != provider:
            continue
        if any(
            key in rate and (
                (boundary := _rate_timestamp(rate[key])) is None or dispatched_at is None
                or (dispatched_at < boundary if key == "valid_from" else dispatched_at >= boundary)
            )
            for key in ("valid_from", "valid_until")
        ):
            continue
        unit = _decimal(rate.get("unit"))
        if unit is None or unit == 0:
            continue
        if kind == "search":
            price = _decimal(rate.get("search_request"))
            if price is not None:
                return format(price / unit, "f"), rate["currency"], str(rate["version"])
        incoming, outgoing, cached = (fields.get(key) for key in ("input_tokens", "output_tokens", "cache_read_tokens"))
        normal, cache, output = (_decimal(rate.get(key)) for key in ("input", "cache_read", "output"))
        if None not in (incoming, outgoing, cached, normal, cache, output) and cached <= incoming:
            return format(((incoming - cached) * normal + cached * cache + outgoing * output) / unit, "f"), rate["currency"], str(rate["version"])
    return None, None, None


def _totals(attempts, operations):
    sent = [row for row in attempts if row["known_sent"]]
    totals = {"model_requests": sum(row["kind"] != "search" for row in sent),
              "search_requests": sum(row["kind"] == "search" for row in sent),
              "new_queries": sum(row["dimension"] == "query" and row["status"] in {"sent", "completed", "failed", "unknown"} for row in operations),
              "retries": sum(row["is_retry"] for row in sent),
              "corrections": sum(row["mode"] == "correction" for row in sent),
              "fallbacks": sum(row["mode"] == "fallback" for row in sent),
              "local_reuse": sum(row["local_outcome"] == "cached" for row in operations),
              "original_reads": sum(row["local_outcome"] == "original" for row in operations),
              "failed_requests": sum(row["status"] == "failed" for row in sent),
              "unknown_requests": sum(not row["known_sent"] and row["status"] != "released" for row in attempts)}
    for key in TOKEN_FIELDS:
        known = [row[key] for row in sent if row[key] is not None]
        totals[key] = sum(known) if known else None
    return totals


def _coverage(attempts):
    attempts = [row for row in attempts if row["status"] != "released"]
    confirmed = [row for row in attempts if row["known_sent"]]
    complete = sum(all(row[key] is not None for key in ("input_tokens", "output_tokens")) for row in confirmed)
    unknown = len(attempts) - len(confirmed)
    hidden = sum(row["hidden_retries"] for row in confirmed)
    return {"complete": complete == len(confirmed) and not unknown and not hidden,
            "requests_observed": len(confirmed), "token_complete_requests": complete,
            "token_incomplete_requests": len(confirmed) - complete,
            "unknown_dispatches": unknown, "hidden_retry_requests": hidden}


def _costs(attempts):
    actual, estimated, unknown = {}, {}, 0
    for row in attempts:
        if row["status"] == "released":
            continue
        if not row["known_sent"]:
            unknown += 1
            continue
        if row["actual_amount"] is not None:
            group, amount = actual, row["actual_amount"]
        elif row["estimated_amount"] is not None:
            group, amount = estimated, row["estimated_amount"]
        else:
            unknown += 1
            continue
        item = group.setdefault(row["currency"], {"currency": row["currency"], "amount": Decimal(0), "requests": 0, "rate_versions": set()})
        item["amount"] += Decimal(amount)
        item["requests"] += 1
        if row["rate_version"]:
            item["rate_versions"].add(row["rate_version"])
    def public(group):
        return [{**item, "amount": format(item["amount"], "f"), "rate_versions": sorted(item["rate_versions"])} for _, item in sorted(group.items())]
    return {"actual": public(actual), "estimated": public(estimated), "unknown_requests": unknown}


@contextmanager
def usage_scope(state, node_id, *, journal=None, thread_id=None, run_id=None, rates=None, managed=False, worker_job_id=None):
    """Carry accepted ownership through async nodes and copied thread contexts."""
    previous = _scope.get()
    if previous is not None and thread_id is None:
        from deep_research.research_events import current_research_task_id
        current = replace(previous, node_id=node_id,
                          phase=previous.phase if previous.phase in {"revision", "verification", "supplement"} else PHASES.get(node_id, "investigation"),
                          task_id=current_research_task_id() or previous.task_id, calls={})
        token = _scope.set(current)
        try:
            yield current
        finally:
            _scope.reset(token)
        return
    from deep_research.submission_journal import atlas_run_config, get_submission_journal
    from deep_research.research_events import current_research_task_id
    config = atlas_run_config()
    ids = config.get("configurable", {}) if config else {}
    thread_id = thread_id or (str(ids["thread_id"]) if "thread_id" in ids else None)
    run_id = run_id or (str(ids["run_id"]) if "run_id" in ids else None)
    policy = (state.get("effective_config") or {}).get("research_budget")
    if policy and policy.get("version") != 1:
        raise UsageBudgetExceeded("budget_version_unsupported")
    journal = journal or (get_submission_journal() if thread_id else None)
    ledger = UsageLedger(journal) if journal else None
    turn = state.get("active_turn_id") or state.get("turn_id") or ""
    research = state.get("active_research_id") or state.get("research_id") or ""
    attempt_id = run_id or ""
    command_id = attempt_id
    phase = PHASES.get(node_id, "investigation")
    if config:
        metadata = config.get("metadata", {})
        if metadata.get("atlas_report_action") == "revise_report" or metadata.get("atlas_report_revision"):
            phase = "revision"
        elif metadata.get("atlas_report_action") == "add_report_evidence":
            phase = "supplement"
        elif metadata.get("atlas_report_review_retry"):
            phase = "verification"
    if ledger and (config or managed):
        record = journal.get(thread_id, turn)
        if not record or record["research_id"] != research:
            raise UsageBudgetExceeded("usage_identity_mismatch")
        if ((record.get("configuration") is not None and record["configuration"] != state.get("effective_config"))
                or record.get("configuration") is None and policy):
            raise UsageBudgetExceeded("budget_snapshot_mismatch")
        by_run = {item["run_id"]: item for item in record["attempts"]}
        owner = by_run.get(run_id)
        if not owner:
            raise UsageBudgetExceeded("usage_identity_mismatch")
        attempt_id = owner["attempt_id"]
        while owner["kind"] == "resume":
            owner = by_run[owner["parent_run_id"]]
        command_id = owner["attempt_id"]
    current = UsageScope(ledger, thread_id or "", research, turn, run_id or "", attempt_id, command_id,
                         node_id, phase, policy, current_research_task_id(), managed=bool(config or managed), worker_job_id=worker_job_id)
    if ledger:
        try:
            ledger.ensure(current, rates)
        except (OSError, sqlite3.Error) as exc:
            if policy:
                raise UsageBudgetExceeded("budget_journal_unavailable") from exc
            current.ledger = None
    token = _scope.set(current)
    try:
        yield current
    finally:
        _scope.reset(token)


def active_budget():
    scope = _scope.get()
    return scope.policy if scope else None


def _operation_context(scope, operation):
    from deep_research.research_events import current_research_task_id
    scope = replace(scope, task_id=current_research_task_id() or scope.task_id)
    logical = _logical.get()
    if logical and logical[1]:
        return replace(scope, phase=logical[1])
    if operation in {"compression", "page_summary", "search"} and scope.phase not in {"revision", "verification", "supplement", "scoping"}:
        return replace(scope, phase=operation)
    return scope


def reserve_operation(operation, step_key, dimension=None, stage=None, maximum=None):
    scope = _scope.get()
    if scope is None or scope.ledger is None:
        return Reservation(False, "budget_journal_unavailable") if scope and scope.policy else None
    scope = _operation_context(scope, operation)
    try:
        return scope.ledger.reserve(scope, operation, step_key, dimension, stage)
    except (OSError, sqlite3.Error):
        return Reservation(False, "budget_journal_unavailable")


def saved_operation(operation, step_key):
    """Read an existing receipt without reserving any new operation."""
    scope = _scope.get()
    if scope is None or scope.ledger is None:
        return None
    identifier = _hash([scope.thread_id, scope.research_id, operation, _hash(step_key)])
    with scope.ledger.connection() as db:
        row = db.execute("SELECT status,result FROM research_usage_operations WHERE id=?", (identifier,)).fetchone()
    if row is None or row["status"] in {"released", "reserved"}:
        return None
    return Reservation(False, "operation_" + row["status"], row["status"], identifier, None, scope.ledger,
                       json.loads(row["result"]) if row["result"] else None)


def mark_dispatched(reservation):
    if reservation is not None:
        reservation.ledger.change(_scope.get(), reservation, "sent")


def settle_operation(reservation, result=None, outcome="succeeded", reason=None):
    if reservation is not None:
        reservation.ledger.change(_scope.get(), reservation, "completed" if outcome == "succeeded" else "failed", result, reason)


def release_operation(reservation):
    if reservation is not None:
        reservation.ledger.change(_scope.get(), reservation, "released")


def record_local(operation, step_key, outcome="cached"):
    scope = _scope.get()
    if scope and scope.ledger:
        scope = _operation_context(scope, operation)
        return scope.ledger.local(scope, operation, step_key, outcome)


def budget_snapshot():
    scope = _scope.get()
    if scope and scope.ledger:
        return scope.ledger.summary(scope.thread_id, scope.research_id, scope.run_id)["budget"]
    return None


def advance_budget_stage(stage):
    scope = _scope.get()
    if scope and scope.ledger:
        scope.ledger.advance(scope, stage)
    elif scope and scope.policy:
        raise UsageBudgetExceeded("budget_journal_unavailable")


def model_identity(model, scope=None):
    while isinstance(model, RunnableBindingBase):
        model = model.bound
    from deep_research.run_configuration import active_model_revision, archive
    scope = scope or _scope.get()
    role = {"scoping": "SCOPING", "brief": "SCOPING", "supervisor": "SUPERVISOR",
            "investigation": "RESEARCHER", "compression": "COMPRESSION", "writing": "FINAL_REPORT",
            "verification": "FINAL_REPORT", "revision": "FINAL_REPORT", "supplement": "FINAL_REPORT",
            "page_summary": "SUMMARIZATION"}.get(scope.phase if scope else "")
    revision = active_model_revision(role) if role else None
    provider = type(model).__name__
    if revision:
        try:
            provider = archive(revision).get("provider") or provider
        except ValueError:
            pass
    return revision or _hash([type(model).__name__, getattr(model, "model_name", None)]), provider


def usage_enabled():
    scope = _scope.get()
    return bool(scope and (scope.ledger or scope.policy))


def current_usage_identity():
    scope = _scope.get()
    if scope is None:
        return None
    return {key: getattr(scope, key) for key in ("thread_id", "research_id", "turn_id", "run_id", "attempt_id", "command_id")}


def summary_disabled(model_revision=None):
    scope = _scope.get()
    if not scope or not scope.ledger or not scope.policy:
        return False
    if model_revision is None:
        from deep_research.run_configuration import active_model_revision
        model_revision = active_model_revision("SUMMARIZATION")
    return scope.ledger.disabled(scope, model_revision)


@contextmanager
def logical_operation(step_key, *, phase=None, operation=None):
    token = _logical.set((step_key, phase, operation))
    try:
        yield
    finally:
        _logical.reset(token)


def operation_scope(operation, step_key, phase=None):
    return logical_operation(step_key, phase=phase, operation=operation)


@contextmanager
def request_mode(mode):
    # A one-send correction may use a JSON compatibility reader, but it is
    # still the correction in the same logical operation.
    token = _mode.set("correction" if _mode.get() == "correction" else
                      mode if mode in {"native", "fallback", "correction"} else "native")
    try:
        yield
    finally:
        _mode.reset(token)


class RequestObservation:
    def __init__(self, scope=None, identifier=None):
        self.scope, self.id, self.measured, self.actual, self.hidden_retries = scope, identifier, {}, None, False
        self.raw_usage_seen = False
        self.stream_usage_seen = False
        self.strict_dispatch = False
        self.dispatched = False

    def observe(self, value):
        raw = isinstance(value, dict) and isinstance(value.get("usage"), dict)
        if not ((self.raw_usage_seen or self.stream_usage_seen) and hasattr(value, "usage_metadata")):
            self.raw_usage_seen = self.raw_usage_seen or raw
            usage = normalize_usage(value)
            # Each complete streaming frame supersedes earlier cumulative values.
            self.measured.update({key: item for key, item in usage.items() if item is not None})
        metadata = getattr(value, "response_metadata", {}) or (value if isinstance(value, dict) else {})
        cost = metadata.get("cost") or metadata.get("actual_cost")
        if isinstance(cost, dict):
            self.actual = cost

    def observe_stream(self, value):
        if self.raw_usage_seen:
            return
        measured = normalize_usage(value)
        known = {key: item for key, item in measured.items() if item is not None}
        if known:
            self.measured.update(known)
            self.stream_usage_seen = True


class UsageStreamObserver(BaseCallbackHandler):
    """Capture each stream's final cumulative usage before LangChain adds chunks."""
    run_inline = True

    def __init__(self, observation):
        self.observation = observation

    def on_llm_new_token(self, token, *, chunk=None, **kwargs):
        if chunk is not None:
            self.observation.observe_stream(getattr(chunk, "message", chunk))


def mark_usage_dispatched():
    current = _request.get()
    if current and current.id and not current.dispatched:
        current.scope.ledger.mark_attempt_sent(current.scope, current.id)
        current.dispatched = True


def _http_dispatch(request):
    current = _request.get()
    from deep_research.tool_calls_live import comparison_selected
    if comparison_selected() and (current is None or not current.id):
        from deep_research.run_configuration import ConfigurationError
        raise ConfigurationError("comparison_live_unmetered_dispatch_forbidden")
    if current and current.dispatched:
        from deep_research.tool_calls_live import comparison_selected
        if comparison_selected():
            from deep_research.run_configuration import ConfigurationError
            raise ConfigurationError("comparison_live_unmetered_retry_forbidden")
    if current and not current.dispatched:
        from deep_research.tool_calls_live import audit_dispatch
        audit_dispatch(current, request)
    mark_usage_dispatched()


async def _async_http_dispatch(request):
    _http_dispatch(request)


def install_sdk_dispatch_hooks(client):
    """Observe the HTTP boundary after SDK validation and model admission."""
    transport = getattr(client, "_client", None)
    if not isinstance(transport, (httpx.Client, httpx.AsyncClient)):
        return False
    hook = _async_http_dispatch if isinstance(transport, httpx.AsyncClient) else _http_dispatch
    with _dispatch_lock:
        hooks = transport.event_hooks.setdefault("request", [])
        if hook not in hooks:
            hooks.append(hook)
    return True


def _install_model_dispatch(model):
    while isinstance(model, RunnableBindingBase):
        model = model.bound
    installed = False
    for name in ("root_client", "root_async_client", "client", "async_client"):
        client = getattr(model, name, None)
        installed = install_sdk_dispatch_hooks(client) or installed
    return installed


def require_dispatch_metering():
    current = _request.get()
    if current:
        current.strict_dispatch = True
        if current.id:
            current.scope.ledger.meter_attempt(current.scope, current.id)


@contextmanager
def request_attempt(model=None, messages=None, *, operation="model_request", kind=None, step_key=None):
    """One context for one real send; wrappers reuse it instead of double counting."""
    existing = _request.get()
    if existing is not None:
        yield existing
        return
    scope = _scope.get()
    if scope is None or scope.ledger is None:
        if scope and scope.policy:
            raise UsageBudgetExceeded("budget_journal_unavailable")
        yield RequestObservation()
        return
    logical = _logical.get()
    if logical:
        step_key = step_key or logical[0]
        operation = logical[2] or operation
    scope = _operation_context(scope, operation)
    if kind is None:
        kind = "search" if operation == "search" else ("summary" if operation == "page_summary" else "model")
    revision, provider = model_identity(model, scope)
    if kind == "search":
        from deep_research.run_configuration import active_tavily_revision, archive
        selected = active_tavily_revision()
        revision, provider = selected or _hash(["tavily"]), "tavily"
        if selected:
            provider = archive(selected).get("provider") or provider
    if kind == "summary":
        from deep_research.run_configuration import active_model_revision
        revision = active_model_revision("SUMMARIZATION") or revision
    # Accepted command identity isolates new explicit actions while resumes keep
    # the same operation. No raw input is written to the ledger.
    step = [scope.turn_id, scope.command_id, scope.node_id, scope.task_id,
            step_key if step_key is not None else _hash(messages)]
    observation = RequestObservation(scope)
    observation.kind, observation.revision, observation.provider = kind, revision, provider
    from deep_research.tool_calls_live import require_model
    require_model(model, scope, kind, revision)
    observation.strict_dispatch = _install_model_dispatch(model)
    observation.id = scope.ledger.start_attempt(scope, operation, step, kind, revision, provider, _mode.get())
    if observation.strict_dispatch:
        scope.ledger.meter_attempt(scope, observation.id)
    token = _request.set(observation)
    try:
        yield observation
    except BaseException as exc:
        from deep_research.activity_events import safe_reason
        if observation.strict_dispatch and not observation.dispatched:
            scope.ledger.release_attempt(scope, observation.id, safe_reason(exc))
        else:
            scope.ledger.finish_attempt(scope, observation.id, outcome="failed", reason=safe_reason(exc),
                                        usage=observation.measured, actual=observation.actual, hidden_retries=observation.hidden_retries)
        raise
    else:
        if observation.strict_dispatch and not observation.dispatched:
            scope.ledger.release_attempt(scope, observation.id)
        else:
            scope.ledger.finish_attempt(scope, observation.id, usage=observation.measured, actual=observation.actual,
                                        hidden_retries=observation.hidden_retries)
    finally:
        _request.reset(token)


def observe_usage(value):
    current = _request.get()
    if current:
        current.observe(value)


def receipt_usage(journal, thread_id, research_id, run_id):
    try:
        return UsageLedger(journal).summary(thread_id, research_id, run_id)
    except (OSError, sqlite3.Error, ValueError):
        return None
