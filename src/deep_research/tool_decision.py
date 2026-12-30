"""One physical request allowance and one durable correction per tool decision."""

from contextlib import ExitStack
import json
from uuid import uuid4

from langchain_core.messages import AIMessage

from deep_research.agent_tool_calls import ToolBatch
from deep_research.usage_accounting import (
    Reservation, UsageBudgetExceeded, _hash, _scope, _tool_decision, _operation_context, operation_scope,
)


class ToolDecision:
    def __init__(self, role, operation, step_key, messages, *, maximum=4, dimension=None):
        self.role, self.operation, self.step_key, self.maximum = role, operation, step_key, maximum
        self.owner = str(uuid4())
        self.input_hash = _hash([message.model_dump(mode="json") for message in messages])
        self.scope = _scope.get()
        if self.scope:
            self.scope = _operation_context(self.scope, operation)
        self.ledger = self.scope.ledger if self.scope else None
        self.reservation = None
        self.response = None
        self.batch = None
        self.reason = None
        self.allowed = True
        self.attempts = 0
        self.corrected = False
        if self.scope and self.scope.policy and not self.ledger:
            self.allowed, self.reason = False, "budget_journal_unavailable"
        if self.ledger:
            scope = self.scope
            self.request_key = [scope.turn_id, scope.command_id, scope.node_id, scope.task_id, step_key]
            self.id = _hash([scope.thread_id, scope.research_id, operation, _hash(self.request_key)])
            self._prepare(dimension)

    def _prepare(self, dimension):
        scope, ledger = self.scope, self.ledger
        # Reserve and claim in one short transaction. No model read runs while
        # this transaction is held.
        with ledger.connection() as db:
            ledger._fence(db, scope)
            operation = db.execute("SELECT * FROM research_usage_operations WHERE id=?", (self.id,)).fetchone()
            decision = db.execute("SELECT * FROM research_tool_decisions WHERE operation_id=?", (self.id,)).fetchone()
            if decision:
                if decision["role"] != self.role or decision["input_hash"] != self.input_hash:
                    raise UsageBudgetExceeded("tool_decision_input_changed")
                if decision["final_response"]:
                    self.response = AIMessage.model_validate_json(decision["final_response"])
                    self.reason = decision["reason"]
                    if decision["state"] == "finalized":
                        return
                elif decision["run_id"] == scope.run_id:
                    self.allowed, self.reason = False, "tool_decision_active"
                    return
                elif not scope.managed:
                    self.allowed, self.reason = False, "tool_decision_recovery_not_authorized"
                    return
                attempts = list(db.execute("SELECT * FROM research_usage_attempts WHERE operation_id=? ORDER BY ordinal", (self.id,)))
                for attempt in attempts:
                    if attempt["status"] in {"sent", "unknown"} or (
                            attempt["status"] == "reserved" and not attempt["dispatch_metered"]):
                        self.allowed, self.reason = False, "request_receipt_unknown"
                        return
                    if attempt["status"] == "reserved":
                        db.execute("UPDATE research_usage_attempts SET status='released',reason='resume_before_transport' WHERE id=?",
                                   (attempt["id"],))
                self.attempts = sum(attempt["status"] in {"completed", "failed"} for attempt in attempts)
                self.corrected = any(attempt["mode"] == "correction" and attempt["status"] != "released" for attempt in attempts)
                if decision["original_batch"]:
                    self.batch = ToolBatch.restore(json.loads(decision["original_batch"]))
                elif not self.response and any(attempt["status"] == "completed" for attempt in attempts):
                    self.allowed, self.reason = False, "supervisor_decision_not_saved"
                    return
                db.execute("UPDATE research_tool_decisions SET owner=?,run_id=? WHERE operation_id=?", (self.owner, scope.run_id, self.id))
                db.execute("UPDATE research_usage_operations SET run_id=?,attempt_id=? WHERE id=?", (scope.run_id, scope.attempt_id, self.id))
                self.reservation = Reservation(True, None, operation["status"], self.id, operation["token"], ledger)
                return
            if operation and operation["status"] not in {"reserved", "released"}:
                self.allowed, self.reason = False, "supervisor_decision_not_saved" if operation["status"] == "completed" else "request_receipt_unknown"
                return
            reason = ledger._available(db, scope, dimension, None)
            if reason:
                self.allowed, self.reason = False, reason
                return
            token = str(uuid4())
            stage = db.execute("SELECT stage FROM research_usage_budgets WHERE thread_id=? AND research_id=?",
                               (scope.thread_id, scope.research_id)).fetchone()[0]
            if not operation:
                db.execute("""INSERT INTO research_usage_operations
                    (id,thread_id,research_id,turn_id,run_id,attempt_id,node_id,task_id,phase,
                     operation,step_hash,dimension,stage,status,owner,token)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,'reserved',?,?)""",
                    (self.id, scope.thread_id, scope.research_id, scope.turn_id, scope.run_id, scope.attempt_id,
                     scope.node_id, scope.task_id, "supervisor" if self.role == "SUPERVISOR" else "investigation",
                     self.operation, _hash(self.request_key), dimension, stage, scope.command_id, token))
            else:
                db.execute("UPDATE research_usage_operations SET status='reserved',token=? WHERE id=?", (token, self.id))
            db.execute("INSERT INTO research_tool_decisions(operation_id,role,input_hash,run_id,owner,state) VALUES(?,?,?,?,?,'reading')",
                       (self.id, self.role, self.input_hash, scope.run_id, self.owner))
            ledger._bump(db, scope)
            self.reservation = Reservation(True, None, "reserved", self.id, token, ledger)

    @property
    def remaining(self):
        return max(0, self.maximum - self.attempts)

    def __enter__(self):
        self.stack = ExitStack()
        self.stack.enter_context(operation_scope(self.operation, self.step_key,
                                  phase="supervisor" if self.role == "SUPERVISOR" else "investigation"))
        self.context_token = _tool_decision.set(self)
        return self

    def __exit__(self, *args):
        _tool_decision.reset(self.context_token)
        self.stack.__exit__(*args)

    def _owned(self, db):
        self.ledger._fence(db, self.scope)
        row = db.execute("SELECT * FROM research_tool_decisions WHERE operation_id=?", (self.id,)).fetchone()
        if not row or row["owner"] != self.owner or row["run_id"] != self.scope.run_id:
            raise UsageBudgetExceeded("tool_decision_not_owned")
        return row

    def before_attempt(self):
        if not self.allowed or not self.remaining:
            raise UsageBudgetExceeded(self.reason or "model_request_budget_exhausted")
        if self.ledger:
            with self.ledger.connection() as db:
                self._owned(db)
        self.attempts += 1

    def save_batch(self, batch):
        self.batch = batch
        if self.ledger:
            with self.ledger.connection() as db:
                self._owned(db)
                db.execute("UPDATE research_tool_decisions SET original_batch=? WHERE operation_id=?",
                           (json.dumps(batch.snapshot(), ensure_ascii=False), self.id))

    def claim_correction(self):
        if not self.allowed or self.corrected or not self.remaining:
            return False
        if self.ledger:
            with self.ledger.connection() as db:
                self._owned(db)
                if db.execute("SELECT 1 FROM research_usage_attempts WHERE operation_id=? AND mode='correction' AND status!='released'",
                              (self.id,)).fetchone():
                    return False
                db.execute("UPDATE research_tool_decisions SET correction_claimed=1 WHERE operation_id=?", (self.id,))
        self.corrected = True
        return True

    def save_validated(self, response, reason=None):
        self.response, self.reason = response, reason
        if self.ledger:
            with self.ledger.connection() as db:
                self._owned(db)
                db.execute("UPDATE research_tool_decisions SET state='validated',final_response=?,reason=? WHERE operation_id=?",
                           (response.model_dump_json(), reason, self.id))

    def commit_in_connection(self, db, response):
        row = self._owned(db)
        if (_hash(json.loads(row["final_response"] or "null")) != _hash(response.model_dump(mode="json"))
                or row["state"] not in {"validated", "finalized"}):
            raise UsageBudgetExceeded("tool_decision_not_validated")
        self.ledger.change_in_connection(db, self.scope, self.reservation, "completed", response.tool_calls, self.reason)
        db.execute("UPDATE research_tool_decisions SET state='finalized' WHERE operation_id=?", (self.id,))

    def commit(self, response):
        if self.ledger and self.reservation:
            with self.ledger.connection() as db:
                self.commit_in_connection(db, response)
