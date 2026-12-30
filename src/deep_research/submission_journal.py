"""Durable submission identities and execution attempts for the Atlas local API.

The intent, including its run UUID, commits BEFORE native run creation. A node
must claim the recorded attempt before any model/tool call. Losing a response
can therefore never turn the same request into a second native run identity.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from deep_research.atlas_runtime import flush_native, submissions_enabled
from deep_research.event_journal import INSTANCE_ID

_SCHEMA_LOCK = threading.Lock()
SAFE_NODES = {
    "clarify_with_user": "clarify",
    "write_research_brief": "brief",
    "final_report_generation": "writing",
}
TERMINAL = {"awaiting_input", "succeeded", "failed", "partial"}


class SubmissionConflict(ValueError):
    """A key or predecessor does not describe the already accepted operation."""


def report_command_attempt(record):
    """Find the report command that opened a terminal checkpoint."""
    attempts = {item["run_id"]: item for item in record["attempts"]}
    attempt = record["attempts"][-1]
    while attempt["kind"] == "resume":
        attempt = attempts[attempt["parent_run_id"]]
    return attempt if attempt["kind"] in {"review", "write"} else None


def report_review_attempt(record):
    attempt = report_command_attempt(record)
    return attempt if attempt and attempt["kind"] == "review" else None


def review_candidate_attempt(record):
    """Find the run that owns the saved candidate."""
    if attempt := report_review_attempt(record):
        return next(item for item in record["attempts"] if item["run_id"] == attempt["parent_run_id"])
    return None


def digest(payload) -> str:
    return hashlib.sha256(
        json.dumps(
            payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        ).encode()
    ).hexdigest()


def state_digest(state) -> str:
    """Compare the inputs used by recoverable nodes without storing credentials."""
    messages = []
    for message in state.get("messages", []):
        if isinstance(message, dict):
            messages.append(
                {key: message.get(key) for key in ("id", "type", "content", "name")}
            )
        else:
            messages.append(
                {
                    key: getattr(message, key, None)
                    for key in ("id", "type", "content", "name")
                }
            )
    return digest(
        {
            **{
                key: state.get(key)
                for key in (
                    "active_research_id",
                    "active_turn_id",
                    "research_status",
                    "research_phase",
                    "research_brief",
                    "notes",
                    "sources",
                    "research_errors",
                    "supervisor_status",
                    "effective_config",
                    "final_report",
                    "report_research_id",
                )
            },
            "messages": messages,
            # Missing optional fields preserve legacy checkpoint digests.
            **{
                key: state[key]
                for key in (
                    "user_requirements",
                    "research_constraints",
                    "source_evidence",
                    "report_reviews",
                    "workflow_binding",
                    "organized_notes",
                    "scoping",
                )
                if key in state
            },
        }
    )


def get_submission_journal():
    if not submissions_enabled():
        return None
    return SubmissionJournal(
        Path(
            os.getenv("ATLAS_SUBMISSION_DB")
            or ".langgraph_api/atlas-submissions.sqlite3"
        ).resolve()
    )


class SubmissionJournal:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connection(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA foreign_keys=ON")
            with _SCHEMA_LOCK:
                if db.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
                    db.execute("PRAGMA journal_mode=WAL")
                version = db.execute("PRAGMA user_version").fetchone()[0]
                if version not in (0, 1, 2):
                    raise ValueError("Unsupported submission journal")
                if version == 0:
                    db.executescript("""
                        CREATE TABLE IF NOT EXISTS submissions (
                            thread_id TEXT NOT NULL, turn_id TEXT NOT NULL,
                            research_id TEXT NOT NULL, payload TEXT NOT NULL,
                            payload_hash TEXT NOT NULL, created REAL NOT NULL,
                            PRIMARY KEY (thread_id, turn_id)
                        );
                        CREATE TABLE IF NOT EXISTS attempts (
                            thread_id TEXT NOT NULL, turn_id TEXT NOT NULL,
                            attempt_id TEXT NOT NULL, run_id TEXT NOT NULL UNIQUE,
                            kind TEXT NOT NULL, checkpoint_id TEXT, checkpoint_node TEXT,
                            parent_run_id TEXT, owner_id TEXT, last_node TEXT,
                            state_hash TEXT, dispatched INTEGER NOT NULL DEFAULT 0,
                            rejected INTEGER NOT NULL DEFAULT 0,
                            completed_checkpoint TEXT,
                            created REAL NOT NULL,
                            PRIMARY KEY (thread_id, turn_id, attempt_id),
                            FOREIGN KEY (thread_id, turn_id) REFERENCES submissions(thread_id, turn_id)
                        );
                        PRAGMA user_version=2;
                    """)
                elif version == 1:
                    db.execute(
                        "ALTER TABLE attempts ADD COLUMN completed_checkpoint TEXT"
                    )
                    db.execute("PRAGMA user_version=2")
                    db.commit()
            with db:
                db.execute("BEGIN IMMEDIATE")
                db.execute(
                    "CREATE TABLE IF NOT EXISTS submission_configurations (thread_id TEXT NOT NULL, turn_id TEXT NOT NULL, snapshot TEXT NOT NULL, PRIMARY KEY(thread_id, turn_id), FOREIGN KEY(thread_id, turn_id) REFERENCES submissions(thread_id, turn_id))"
                )
                db.execute("""
                    CREATE TABLE IF NOT EXISTS research_rounds (
                        thread_id TEXT NOT NULL, research_id TEXT NOT NULL, iteration INTEGER NOT NULL,
                        origin_turn TEXT NOT NULL, input_hash TEXT NOT NULL, decision TEXT NOT NULL,
                        PRIMARY KEY(thread_id, research_id, iteration),
                        FOREIGN KEY(thread_id, origin_turn) REFERENCES submissions(thread_id, turn_id)
                    )
                """)
                db.execute("""
                    CREATE TABLE IF NOT EXISTS research_tasks (
                        id TEXT PRIMARY KEY, thread_id TEXT NOT NULL, research_id TEXT NOT NULL,
                        topic TEXT NOT NULL, status TEXT NOT NULL, owner TEXT, result TEXT,
                        answer_turn TEXT, answer TEXT
                    )
                """)
                db.execute("""
                    CREATE INDEX IF NOT EXISTS research_tasks_scope ON research_tasks(thread_id, research_id)
                """)
                db.execute("""
                    CREATE TABLE IF NOT EXISTS research_task_plans (
                        task_id TEXT PRIMARY KEY, thread_id TEXT NOT NULL, research_id TEXT NOT NULL,
                        origin_turn TEXT NOT NULL, iteration INTEGER NOT NULL, input_hash TEXT NOT NULL,
                        plan_sha256 TEXT NOT NULL, plan TEXT NOT NULL,
                        FOREIGN KEY(task_id) REFERENCES research_tasks(id)
                    )
                """)
                db.execute("""
                    CREATE TABLE IF NOT EXISTS research_source_reads (
                        thread_id TEXT NOT NULL, research_id TEXT NOT NULL, turn_id TEXT NOT NULL,
                        scope_hash TEXT NOT NULL, url TEXT NOT NULL,
                        producer_task_id TEXT NOT NULL, result TEXT NOT NULL,
                        PRIMARY KEY(thread_id, research_id, turn_id, scope_hash, url),
                        FOREIGN KEY(thread_id, turn_id) REFERENCES submissions(thread_id, turn_id),
                        FOREIGN KEY(producer_task_id) REFERENCES research_tasks(id)
                    )
                """)
                db.execute("""
                    CREATE TABLE IF NOT EXISTS research_task_snapshots (
                        thread_id TEXT NOT NULL, turn_id TEXT NOT NULL, tasks TEXT NOT NULL,
                        PRIMARY KEY(thread_id, turn_id),
                        FOREIGN KEY(thread_id, turn_id) REFERENCES submissions(thread_id, turn_id)
                    )
                """)
                db.execute("""
                    CREATE TABLE IF NOT EXISTS research_manager_batches (
                        thread_id TEXT NOT NULL, research_id TEXT NOT NULL, turn_id TEXT NOT NULL,
                        iteration INTEGER NOT NULL, batch INTEGER NOT NULL, plan TEXT NOT NULL,
                        PRIMARY KEY(thread_id, research_id, turn_id, iteration, batch),
                        FOREIGN KEY(thread_id, turn_id) REFERENCES submissions(thread_id, turn_id)
                    )
                """)
                db.execute("""
                    CREATE TABLE IF NOT EXISTS research_task_reassignments (
                        task_id TEXT PRIMARY KEY, turn_id TEXT NOT NULL, batch INTEGER NOT NULL, approach TEXT NOT NULL,
                        reason TEXT NOT NULL, previous_attempt TEXT NOT NULL,
                        FOREIGN KEY(task_id) REFERENCES research_tasks(id)
                    )
                """)
                db.execute("""
                    CREATE TABLE IF NOT EXISTS research_worker_queue (
                        id INTEGER PRIMARY KEY CHECK(id=1), capacity INTEGER NOT NULL CHECK(capacity>0)
                    )
                """)
                db.execute("""
                    CREATE TABLE IF NOT EXISTS research_worker_jobs (
                        id INTEGER PRIMARY KEY, task_id TEXT NOT NULL, turn_id TEXT NOT NULL,
                        generation INTEGER NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL,
                        owner TEXT, lease_until REAL, delivery TEXT,
                        UNIQUE(task_id, turn_id, generation),
                        FOREIGN KEY(task_id) REFERENCES research_tasks(id)
                    )
                """)
                db.execute("""
                    CREATE INDEX IF NOT EXISTS research_worker_jobs_status ON research_worker_jobs(status, id)
                """)
                db.execute("""
                    CREATE UNIQUE INDEX IF NOT EXISTS research_worker_jobs_active
                    ON research_worker_jobs(task_id) WHERE status IN ('queued', 'running')
                """)
                db.execute("""
                    CREATE TABLE IF NOT EXISTS research_source_claims (
                        thread_id TEXT NOT NULL, research_id TEXT NOT NULL, turn_id TEXT NOT NULL,
                        scope_hash TEXT NOT NULL, url TEXT NOT NULL, job_id INTEGER NOT NULL,
                        PRIMARY KEY(thread_id, research_id, turn_id, scope_hash, url),
                        FOREIGN KEY(job_id) REFERENCES research_worker_jobs(id)
                    )
                """)
                db.execute("""
                    CREATE TABLE IF NOT EXISTS report_review_steps (
                        thread_id TEXT NOT NULL, turn_id TEXT NOT NULL,
                        step_hash TEXT NOT NULL, decision TEXT NOT NULL,
                        PRIMARY KEY(thread_id, turn_id, step_hash),
                        FOREIGN KEY(thread_id, turn_id) REFERENCES submissions(thread_id, turn_id)
                    )
                """)
                db.execute("""
                    CREATE TABLE IF NOT EXISTS report_review_sources (
                        run_id TEXT PRIMARY KEY, evidence TEXT NOT NULL,
                        FOREIGN KEY(run_id) REFERENCES attempts(run_id)
                    )
                """)
                db.execute("""CREATE TABLE IF NOT EXISTS report_action_parents (
                    run_id TEXT PRIMARY KEY, report_sha256 TEXT,
                    report_policy_version INTEGER, report_action TEXT,
                    FOREIGN KEY(run_id) REFERENCES attempts(run_id))""")
                columns = {row[1] for row in db.execute("PRAGMA table_info(report_action_parents)")}
                if "report_policy_version" not in columns:
                    db.execute("ALTER TABLE report_action_parents ADD COLUMN report_policy_version INTEGER")
                if "report_action" not in columns:
                    db.execute("ALTER TABLE report_action_parents ADD COLUMN report_action TEXT")
                db.execute("""CREATE TABLE IF NOT EXISTS report_delivery_states (
                    thread_id TEXT NOT NULL, turn_id TEXT NOT NULL,
                    payload_hash TEXT NOT NULL, configuration_hash TEXT NOT NULL,
                    snapshot TEXT NOT NULL,
                    PRIMARY KEY(thread_id, turn_id),
                    FOREIGN KEY(thread_id, turn_id) REFERENCES submissions(thread_id, turn_id))""")
                from deep_research.usage_accounting import initialize_usage_tables
                initialize_usage_tables(db)
                yield db
        finally:
            db.close()

    def get(self, thread_id, turn_id):
        with self.connection() as db:
            return self.get_in_connection(db, thread_id, turn_id)

    @staticmethod
    def get_in_connection(db, thread_id, turn_id):
        """Read a complete acceptance without opening a nested transaction."""
        row = db.execute(
            "SELECT * FROM submissions WHERE thread_id=? AND turn_id=?",
            (thread_id, turn_id),
        ).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["payload"] = json.loads(result["payload"])
        configuration = db.execute(
            "SELECT snapshot FROM submission_configurations WHERE thread_id=? AND turn_id=?",
            (thread_id, turn_id),
        ).fetchone()
        result["configuration"] = (
            json.loads(configuration[0]) if configuration else None
        )
        result["attempts"] = [
            dict(item)
            for item in db.execute(
                """SELECT attempts.*, report_review_sources.evidence AS supplemental_evidence
                   FROM attempts LEFT JOIN report_review_sources USING (run_id)
                   WHERE thread_id=? AND turn_id=? ORDER BY attempts.rowid""",
                (thread_id, turn_id),
            )
        ]
        for item in result["attempts"]:
            raw = item.pop("supplemental_evidence")
            if raw is not None:
                item["supplemental_evidence"] = json.loads(raw)
            parent = db.execute("SELECT report_sha256, report_policy_version, report_action FROM report_action_parents WHERE run_id=?", (item["run_id"],)).fetchone()
            if parent:
                if parent[0] is not None:
                    item["report_sha256"] = parent[0]
                if parent[1] is not None:
                    item["report_policy_version"] = parent[1]
                if parent[2] is not None:
                    item["report_action"] = parent[2]
        # Old databases need no workflow migration just to read their receipts.
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='workflow_submission_bindings'"
        ).fetchone():
            from deep_research.workflow_store import WorkflowStore

            binding = WorkflowStore.submission_binding(db, thread_id, turn_id)
            if binding is not None:
                result["workflow_binding"] = binding.model_dump(mode="json")
        return result

    def latest(self, thread_id):
        with self.connection() as db:
            row = db.execute(
                "SELECT turn_id FROM submissions WHERE thread_id=? ORDER BY rowid DESC LIMIT 1",
                (thread_id,),
            ).fetchone()
        return self.get(thread_id, row[0]) if row else None

    def research_runs_through(self, thread_id, research_id, turn_id):
        with self.connection() as db:
            return [
                row["run_id"] for row in db.execute(
                    """SELECT a.run_id FROM attempts a JOIN submissions s USING (thread_id, turn_id)
                       WHERE s.thread_id=? AND s.research_id=? AND a.rejected=0
                         AND s.rowid <= (SELECT rowid FROM submissions WHERE thread_id=? AND turn_id=?)""",
                    (thread_id, research_id, thread_id, turn_id),
                )
            ]

    def report_review_step(self, thread_id, turn_id, step_hash, decision=None):
        with self.connection() as db:
            if decision is not None:
                inserted = db.execute(
                    "INSERT OR IGNORE INTO report_review_steps VALUES (?, ?, ?, ?)",
                    (thread_id, turn_id, step_hash, json.dumps(decision, ensure_ascii=False)),
                )
                return inserted.rowcount == 1
            row = db.execute(
                "SELECT decision FROM report_review_steps WHERE thread_id=? AND turn_id=? AND step_hash=?",
                (thread_id, turn_id, step_hash),
            ).fetchone()
            return json.loads(row[0]) if row else None

    def save_report_delivery(self, thread_id, turn_id, state):
        """Commit a finished manuscript before its independent advisory request.

        This small ledger survives a missing terminal checkpoint and expiry of
        streaming events. It stores no source text and grants no execution right.
        """
        from deep_research.report_versions import valid_report_version

        with self.connection() as db:
            record = self.get_in_connection(db, thread_id, turn_id)
            if (not record or state.get("active_research_id") != record["research_id"]
                    or state.get("active_turn_id") != turn_id
                    or digest(record["payload"]) != record["payload_hash"]
                    or record.get("configuration") != state.get("effective_config")):
                raise SubmissionConflict("report_delivery_identity_changed")
            runs = {(row["run_id"], row["attempt_id"]) for row in record["attempts"] if not row["rejected"]}
            versions = state.get("report_versions", [])
            if (not versions or any(not valid_report_version(row, record["research_id"])
                    or row.get("turn_id") != turn_id
                    or (row.get("run_id"), row.get("attempt_id")) not in runs for row in versions)):
                raise SubmissionConflict("report_delivery_identity_changed")
            snapshot = {"report_versions": versions, "report_selection": state.get("report_selection", {})}
            db.execute("""INSERT INTO report_delivery_states VALUES (?,?,?,?,?)
                ON CONFLICT(thread_id,turn_id) DO UPDATE SET snapshot=excluded.snapshot""",
                (thread_id, turn_id, record["payload_hash"], digest(record.get("configuration")),
                 json.dumps(snapshot, ensure_ascii=False)))

    def report_delivery(self, record):
        """Read this acceptance's independently committed reports, never run work."""
        with self.connection() as db:
            row = db.execute("SELECT * FROM report_delivery_states WHERE thread_id=? AND turn_id=?",
                             (record["thread_id"], record["turn_id"])).fetchone()
            if (not row or row["payload_hash"] != record["payload_hash"]
                    or row["configuration_hash"] != digest(record.get("configuration"))):
                return {}
            return json.loads(row["snapshot"])

    def reserve(self, thread_id, turn_id, payload, configuration=None):
        with self.connection() as db:
            self.reserve_in_connection(db, thread_id, turn_id, payload, configuration)
            return self.get_in_connection(db, thread_id, turn_id)

    @staticmethod
    def reserve_in_connection(db, thread_id, turn_id, payload, configuration=None):
        """Reserve identities inside the caller's acceptance transaction."""
        encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        prior = db.execute(
            "SELECT payload_hash FROM submissions WHERE thread_id=? AND turn_id=?",
            (thread_id, turn_id),
        ).fetchone()
        if prior:
            if prior[0] != digest(payload):
                raise SubmissionConflict("submission_payload_conflict")
            return
        from deep_research.tool_calls_live import accept_in_connection
        accept_in_connection(db, thread_id, turn_id, payload, configuration)
        db.execute(
            "INSERT INTO submissions VALUES (?, ?, ?, ?, ?, ?)",
            (
                thread_id,
                turn_id,
                payload["research_id"],
                encoded,
                digest(payload),
                time.time(),
            ),
        )
        db.execute(
            "INSERT INTO attempts (thread_id, turn_id, attempt_id, run_id, kind, created) VALUES (?, ?, ?, ?, 'submit', ?)",
            (thread_id, turn_id, turn_id, str(uuid4()), time.time()),
        )
        if configuration is not None:
            db.execute(
                "INSERT INTO submission_configurations VALUES (?, ?, ?)",
                (
                    thread_id,
                    turn_id,
                    json.dumps(configuration, ensure_ascii=False),
                ),
            )
            from deep_research.usage_accounting import freeze_research_usage
            freeze_research_usage(db, thread_id, payload["research_id"], configuration)

    def reserve_recovery(
        self, record, attempt_id, parent_run_id, checkpoint_id, node, *, kind="resume", supplemental_evidence=None,
        report_sha256=None, report_policy_version=None, report_action=None,
    ):
        from deep_research.tool_calls_live import selected
        if selected():
            raise SubmissionConflict("tool_calls_live_recovery_forbidden")
        with self.connection() as db:
            if record.get("workflow_binding"):
                from deep_research.workflow_store import WorkflowStore

                WorkflowStore.verify_record(db, record, for_execution=True)
                saved = self.get_in_connection(
                    db, record["thread_id"], record["turn_id"]
                )
                if saved["configuration"] != record["configuration"]:
                    raise SubmissionConflict("configuration_snapshot_mismatch")
            prior = db.execute(
                "SELECT * FROM attempts WHERE thread_id=? AND turn_id=? AND attempt_id=?",
                (record["thread_id"], record["turn_id"], attempt_id),
            ).fetchone()
            if prior:
                source = db.execute(
                    "SELECT evidence FROM report_review_sources WHERE run_id=?", (prior["run_id"],)
                ).fetchone()
                parent = db.execute("SELECT report_sha256, report_policy_version, report_action FROM report_action_parents WHERE run_id=?", (prior["run_id"],)).fetchone()
                if (
                    prior["kind"] != kind
                    or prior["parent_run_id"] != parent_run_id
                    or prior["checkpoint_id"] != checkpoint_id
                    or (json.loads(source[0]) if source else None) != supplemental_evidence
                    or (parent[0] if parent else None) != report_sha256
                    or (parent[1] if parent else None) != report_policy_version
                    or (parent[2] if parent else None) != report_action
                ):
                    raise SubmissionConflict("recovery_payload_conflict")
            else:
                latest = db.execute(
                    "SELECT run_id FROM attempts WHERE thread_id=? AND turn_id=? ORDER BY rowid DESC LIMIT 1",
                    (record["thread_id"], record["turn_id"]),
                ).fetchone()
                if latest[0] != parent_run_id:
                    raise SubmissionConflict("recovery_attempt_conflict")
                run_id = str(uuid4())
                db.execute(
                    "INSERT INTO attempts (thread_id, turn_id, attempt_id, run_id, kind, checkpoint_id, checkpoint_node, parent_run_id, created) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        record["thread_id"],
                        record["turn_id"],
                        attempt_id,
                        run_id,
                        kind,
                        checkpoint_id,
                        node,
                        parent_run_id,
                        time.time(),
                    ),
                )
                if supplemental_evidence is not None:
                    db.execute(
                        "INSERT INTO report_review_sources VALUES (?, ?)",
                        (run_id, json.dumps(supplemental_evidence, ensure_ascii=False)),
                    )
                if report_sha256 is not None or report_policy_version is not None or report_action is not None:
                    db.execute(
                        "INSERT INTO report_action_parents (run_id, report_sha256, report_policy_version, report_action) VALUES (?,?,?,?)",
                        (run_id, report_sha256, report_policy_version, report_action),
                    )
        return self.get(record["thread_id"], record["turn_id"])

    def mark(self, run_id, *, dispatched=False, rejected=False):
        with self.connection() as db:
            db.execute(
                "UPDATE attempts SET dispatched=MAX(dispatched, ?), rejected=MAX(rejected, ?) WHERE run_id=?",
                (int(dispatched), int(rejected), run_id),
            )

    def confirm_completed(self, run_id, checkpoint_id):
        with self.connection() as db:
            db.execute(
                "UPDATE attempts SET completed_checkpoint=? WHERE run_id=?",
                (checkpoint_id, run_id),
            )

    def enter_node(self, run_id, thread_id, node, state):
        with self.connection() as db:
            row = db.execute(
                "SELECT a.*, s.research_id FROM attempts a JOIN submissions s USING (thread_id, turn_id) WHERE a.run_id=? AND a.thread_id=?",
                (run_id, thread_id),
            ).fetchone()
            if (
                row is None
                or row["rejected"]
                or row["owner_id"] not in (None, INSTANCE_ID)
            ):
                raise SubmissionConflict("execution_requires_recovery")
            if row["kind"] in {"resume", "review", "write"} and row["owner_id"] is None:
                if (
                    node != row["checkpoint_node"]
                    or state.get("active_research_id") != row["research_id"]
                    or state.get("active_turn_id") != row["turn_id"]
                ):
                    raise SubmissionConflict("recovery_checkpoint_changed")
            saved = db.execute(
                "SELECT snapshot FROM submission_configurations WHERE thread_id=? AND turn_id=?",
                (thread_id, row["turn_id"]),
            ).fetchone()
            if (
                saved
                and node != "prepare_research"
                and json.loads(saved[0]) != state.get("effective_config")
            ):
                raise SubmissionConflict("configuration_snapshot_mismatch")
            record = self.get_in_connection(db, thread_id, row["turn_id"])
            if digest(record["payload"]) != record["payload_hash"]:
                raise SubmissionConflict("submission_payload_conflict")
            binding = record.get("workflow_binding")
            if binding is not None:
                from deep_research.workflow_store import WorkflowStore

                WorkflowStore.verify_record(db, record, for_execution=True)
                if (
                    node != "prepare_research" or "workflow_binding" in state
                ) and state.get("workflow_binding") != binding:
                    raise SubmissionConflict("workflow_binding_mismatch")
            db.execute(
                "UPDATE attempts SET owner_id=?, last_node=?, state_hash=?, dispatched=1 WHERE run_id=?",
                (INSTANCE_ID, node, state_digest(state), run_id),
            )


def guard_execution(state, node):
    """Fence only Atlas managed runs; independent graphs/evaluators are unchanged."""
    from langgraph.config import get_config

    try:
        config = get_config()
    except RuntimeError:
        return
    if config.get("metadata", {}).get("atlas_submission_version") != 1:
        return
    journal = get_submission_journal()
    if journal is None:
        raise SubmissionConflict("execution_journal_unavailable")
    configurable = config["configurable"]
    journal.enter_node(
        str(configurable["run_id"]), str(configurable["thread_id"]), node, state
    )
    # The claim commits first; a crash before this barrier cannot allow a second
    # process to execute the same attempt. No provider calls occur before both.
    flush_native(checkpoints=True)


def atlas_run_config():
    from langgraph.config import get_config

    try:
        config = get_config()
    except RuntimeError:
        return None
    return config if config.get("metadata", {}).get("atlas_submission_version") == 1 else None


def report_operation_policy(state):
    """An accepted report command owns its policy; the old research stays frozen."""
    metadata = (atlas_run_config() or {}).get("metadata", {})
    return metadata.get("atlas_report_policy_version", (state.get("effective_config") or {}).get("report_policy_version"))


def report_review_step_store(state, candidate):
    """Scope validated review progress to the accepted turn, draft and model."""
    config = atlas_run_config()
    if not config:
        return None
    journal = get_submission_journal()
    thread_id = str(config["configurable"]["thread_id"])
    turn_id = state["active_turn_id"]
    scope = digest([state.get("effective_config"), candidate])

    def step(key, decision=None):
        return journal.report_review_step(thread_id, turn_id, digest([scope, key]), decision)

    return step


def report_writing_step_store(state):
    """Share completed drafts only across resumes of this exact writer input."""
    config = atlas_run_config()
    if not config:
        return None
    journal = get_submission_journal()
    thread_id = str(config["configurable"]["thread_id"])
    turn_id = state["active_turn_id"]
    record = journal.get(thread_id, turn_id)
    if not record or record["research_id"] != state["active_research_id"]:
        raise SubmissionConflict("recovery_checkpoint_changed")
    owner = record["attempts"][-1]
    if owner["run_id"] != str(config["configurable"]["run_id"]):
        raise SubmissionConflict("recovery_checkpoint_changed")
    # A new explicit "write" starts its own chain. A prior resume of the
    # supervisor can itself own the first successful draft for this turn.
    by_run = {row["run_id"]: row for row in record["attempts"][:-1]}
    signature = state_digest(state)
    while owner["kind"] == "resume" and owner["checkpoint_node"] == "final_report_generation":
        owner = by_run.pop(owner["parent_run_id"], None)
        if not owner or owner["last_node"] != "final_report_generation" or owner["state_hash"] != signature:
            raise SubmissionConflict("recovery_checkpoint_changed")
    scope = ["writer", owner["run_id"], signature]
    if report_operation_policy(state) == 2:
        # An interrupted advisory operation may already have independently
        # committed its manuscript. Those output fields are not new writer input.
        command = report_command_attempt(record) or owner
        scope = ["light_writer", command["run_id"], command.get("report_sha256"),
                 command.get("report_action"), record["payload_hash"], record.get("configuration")]

    def step(index, decision=None):
        return journal.report_review_step(thread_id, turn_id, digest([scope, index]), decision)

    return step


def report_review_source(state):
    config = atlas_run_config()
    if not config or not config["metadata"].get("atlas_report_review_retry"):
        return None
    ids = config["configurable"]
    journal = get_submission_journal()
    thread_id = str(ids["thread_id"])
    record = journal.get(thread_id, state["active_turn_id"])
    if record and record["attempts"][-1]["run_id"] == str(ids["run_id"]):
        if parent := review_candidate_attempt(record):
            return thread_id, parent, report_review_attempt(record)
    raise SubmissionConflict("recovery_checkpoint_changed")


def accepted_configuration():
    """Use the server's durable snapshot rather than client-supplied model data."""
    from langgraph.config import get_config

    try:
        config = get_config()
    except RuntimeError:
        return None
    metadata = config.get("metadata", {})
    if metadata.get("atlas_submission_version") != 1:
        return None
    journal = get_submission_journal()
    record = journal.get(
        str(config["configurable"]["thread_id"]), metadata["atlas_turn_id"]
    )
    return record.get("configuration")
