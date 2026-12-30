"""Idempotent Atlas acceptance and explicit, checked execution recovery."""

from __future__ import annotations

import logging
import sqlite3
from types import SimpleNamespace
from json import JSONDecodeError
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from deep_research.atlas_runtime import (
    flush_native,
    native_modules,
    workflow_graph_registered,
)
from deep_research.event_journal import INSTANCE_ID, EventIdentity, get_event_journal
from deep_research.research_tasks import can_recover, read_tasks
from deep_research.report_review import can_complete_release_excerpts, needs_label_recheck, out_of_bounds_review
from deep_research.report_streaming import load_report_candidate
from deep_research.report_claims import parse_claims
from deep_research.report_issues import usable_issue_diagnostics, usable_issue_set, valid_issue_projection
from deep_research.source_evidence import (
    allowed_report_source_url,
    fetch_report_source,
    has_compression_fallback,
    merge_source_evidence,
    normalized_report_source_url,
    report_source_origins,
)
from deep_research.run_configuration import (
    ConfigurationError,
    REPORT_POLICY_VERSION,
    Selection,
    normalize_selection,
    resolve_selection,
    validate_snapshot,
)
from deep_research.submission_journal import (
    SAFE_NODES,
    TERMINAL,
    SubmissionConflict,
    digest,
    get_submission_journal,
    report_command_attempt,
    review_candidate_attempt,
    state_digest,
)
from deep_research.workflow_contract import is_research_note, merge_sources
from deep_research.workflow_definition import WorkflowRef
from deep_research.workflow_store import WorkflowStore, WorkflowStoreError
from deep_research.workflow_validation import WorkflowContractError
from deep_research.scoping_contract import CONFIRM, SWITCH, Operation, Proposal

logger = logging.getLogger(__name__)


class Submission(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    research_id: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=50000)
    expected_turn_id: str | None = Field(max_length=128)
    selection: Selection | None = None
    workflow_ref: WorkflowRef | None = None
    task_id: str | None = Field(default=None, min_length=1, max_length=128)
    scope: Operation | None = None
    report_policy_version: int | None = Field(default=None, ge=1, le=2)

    @model_validator(mode="after")
    def check_operation(self):
        if self.scope:
            button = {"confirm": CONFIRM, "switch": SWITCH}.get(self.scope.action)
            if self.task_id or (button and self.text != button):
                raise ValueError("Invalid scope operation")
        return self

    def payload(self):
        body = self.model_dump()
        for key in ("selection", "workflow_ref", "task_id", "scope", "report_policy_version"):
            if body[key] is None:
                del body[key]
        if "selection" in body:
            body["selection"] = normalize_selection(body["selection"])
        return body


def check_scope(submission, values, previous=None):
    """Run after duplicate reconciliation and before allocating any identities."""
    op = submission.scope
    same = submission.research_id == values.get("active_research_id")
    saved = values.get("scoping")
    active = saved or (previous or {}).get("payload", {}).get("scope")
    if submission.task_id:
        if active and (not saved or Proposal.model_validate(saved).status != "confirmed"):
            raise SubmissionConflict("scope_required")
        return
    if not same:
        if active and values.get("research_status") == "awaiting_input":
            raise SubmissionConflict("scope_required")
        if op and op.action != "start":
            raise SubmissionConflict("scope_changed")
        return
    if not op:
        if active:
            raise SubmissionConflict("scope_required")
        return
    if (op.action == "start" or not saved or values.get("research_phase") != "clarify"
            or values.get("research_status") != "awaiting_input"
            or values.get("active_turn_id") != op.base_turn_id):
        raise SubmissionConflict("scope_changed")
    if previous and (
        previous["turn_id"] != op.base_turn_id
        or previous["research_id"] != submission.research_id
        or not previous["payload"].get("scope")
        or previous["payload_hash"] != digest(previous["payload"])
    ):
        raise SubmissionConflict("scope_changed")
    proposal = Proposal.model_validate(saved)
    if (proposal.research_id != submission.research_id
            or proposal.proposal_turn_id != op.base_turn_id or proposal.status == "confirmed"):
        raise SubmissionConflict("scope_changed")
    proposal.check(op)
    if values.get("scoping_question_map") is not None:
        from deep_research.research_questions import validate_question_map
        validate_question_map(values["scoping_question_map"], proposal)


def check_scope_workflow(operation, revision):
    if operation and not any(n.type == "clarify_with_user" for n in revision.document.definition.nodes):
        raise SubmissionConflict("workflow_scoping_required")


class Recovery(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    research_id: str = Field(min_length=1, max_length=128)
    parent_run_id: str
    checkpoint_id: str
    report_source_url: str | None = Field(default=None, min_length=1, max_length=2048)
    report_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    report_policy_version: int | None = Field(default=None, ge=1, le=2)
    report_action: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("parent_run_id", "checkpoint_id")
    @classmethod
    def valid_uuid(cls, value):
        return str(UUID(value))

    @field_validator("report_source_url")
    @classmethod
    def valid_report_source(cls, value):
        if value is None:
            return None
        if normalized := normalized_report_source_url(value):
            return normalized
        raise ValueError("Report source must be an HTTPS URL")


def response(payload, status=200):
    return JSONResponse(
        payload, status_code=status, headers={"Cache-Control": "no-store"}
    )


async def create_native(conn, thread_id, payload, headers, run_id):
    return await native_modules()[4](
        conn, thread_id, payload, headers, run_id=UUID(run_id)
    )


def native_run(conn, thread_id, run_id):
    return next(
        (
            run
            for run in conn.store["runs"]
            if str(run["thread_id"]) == thread_id and str(run["run_id"]) == run_id
        ),
        None,
    )


async def read_snapshot(conn, thread_id, checkpoint_id=None):
    configurable = {"thread_id": thread_id}
    if checkpoint_id:
        configurable["checkpoint_id"] = checkpoint_id
    return await native_modules()[3].State.get(conn, {"configurable": configurable})


def matching_state(record, snapshot):
    values = snapshot.values
    return (
        values.get("active_research_id") == record["research_id"]
        and values.get("active_turn_id") == record["turn_id"]
        and values.get("workflow_binding") == record.get("workflow_binding")
    )


def completed_state(record, attempt, snapshot):
    """Check that a terminal snapshot belongs to the exact accepted attempt."""
    return (
        matching_state(record, snapshot)
        and not snapshot.next
        and bool((snapshot.config or {}).get("configurable", {}).get("checkpoint_id"))
        and snapshot.values.get("research_status") in TERMINAL
        and str((snapshot.metadata or {}).get("run_id", "")) == attempt["run_id"]
    )


def recovery_input_error(record, values, node):
    if "payload" in record and digest(record["payload"]) != record["payload_hash"]:
        return "checkpoint_unverified"
    if record.get("payload", {}).get("scope"):
        try:
            from deep_research.scoping_contract import verify_progress

            verify_progress(record, values, node)
        except ValueError:
            return "checkpoint_unverified"
    effective = values.get("effective_config")
    configuration = record.get("configuration")
    if configuration is not None:
        if effective != configuration:
            return "configuration_changed"
        try:
            validate_snapshot(configuration)
        except (ConfigurationError, KeyError, ValueError):
            return "configuration_changed"
    elif effective:
        from deep_research.model_config import public_model_config

        if effective.get("models") != public_model_config()["models"]:
            return "configuration_changed"
    if node == "final_report_generation":
        organized = values.get("organized_notes")
        if organized is not None and (not isinstance(organized, str) or not is_research_note(organized)):
            return "checkpoint_unverified"
        if not (
            any(is_research_note(note) for note in values.get("notes", [])) or has_compression_fallback(values)
        ):
            return "checkpoint_unverified"
    return None


def recovery_boundary(record, snapshot):
    attempt = record["attempts"][-1]
    denied = {"allowed": False, "reason": "checkpoint_unverified"}
    if not matching_state(record, snapshot) or not snapshot.config:
        return denied
    # A report command updates the sealed parent checkpoint before invoking
    # the writer node. The persisted checkpoint may retain the parent's run
    # metadata and have no next node if its process exited mid-call.
    report_command = (
        report_command_attempt(record)
        if not snapshot.next and attempt["checkpoint_node"] == "final_report_generation"
        else None
    )
    if len(snapshot.next) == 1:
        node = snapshot.next[0]
    elif report_command:
        node = "final_report_generation"
    else:
        return denied
    values = snapshot.values
    if node == "supervisor_subgraph":
        if not can_recover(record, values):
            return {"allowed": False, "reason": "research_node_not_resumable"}
        phase = "research"
    elif node in SAFE_NODES:
        phase = SAFE_NODES[node]
    else:
        return {"allowed": False, "reason": "research_node_not_resumable"}
    if record.get("workflow_binding"):
        from deep_research.workflow_runtime import validate_record

        try:
            validate_record(record, for_execution=True)
        except (WorkflowContractError, WorkflowStoreError) as exc:
            return {"allowed": False, "reason": exc.reason}
    if (
        values.get("research_status") != "running"
        or values.get("research_phase") != phase
    ):
        return denied
    snapshot_run = str((snapshot.metadata or {}).get("run_id", ""))
    if snapshot_run != attempt["run_id"] and (
        not report_command or snapshot_run != report_command["parent_run_id"]
    ):
        return denied
    # A recorded node entry proves the complete input used before interruption.
    # Reject rolled-back, partially persisted, or externally edited checkpoints.
    if attempt["last_node"] != node or attempt["state_hash"] != state_digest(values):
        return denied
    if reason := recovery_input_error(record, values, node):
        return {"allowed": False, "reason": reason}
    checkpoint_id = snapshot.config.get("configurable", {}).get("checkpoint_id")
    if not checkpoint_id:
        return denied
    reason = "model_call_may_repeat"
    if node == "supervisor_subgraph":
        tasks = read_tasks(get_submission_journal(), record["thread_id"], record["research_id"])
        from deep_research.research_tasks import decision_recovery_status
        diagnosis = decision_recovery_status(get_submission_journal(), record, values)
        if diagnosis and diagnosis["reason"] == "request_receipt_unknown":
            return {"allowed": False, "reason": "supervisor_request_receipt_unknown"}
        reason = "resume_saved_research_material" if diagnosis else "continue_without_unknown_tasks" if any(
            task["status"] == "receipt_unknown" for task in tasks
        ) else "resume_research_tasks"
    return {
        "allowed": True,
        "checkpoint_id": str(checkpoint_id),
        "node": node,
        "reason": reason,
    }


def report_write_boundary(record, attempt, snapshot, tasks):
    node = "final_report_generation"
    values = snapshot.values
    if (
        record.get("workflow_binding")
        or not completed_state(record, attempt, snapshot)
        or values.get("research_status") != "partial"
        or values.get("research_phase") != "writing"
        or attempt.get("last_node") != node
        or values.get("final_report")
        or any(task["status"] not in {"completed", "failed"} for task in tasks)
    ):
        return None
    errors = {
        error["code"] for error in values.get("research_errors", []) if error.get("node") == node
    }
    # Older writers also used report_generation_failed for a failed revision.
    # Never clear a reviewed draft by routing that checkpoint through "write".
    reviews = values.get("report_reviews") or []
    if reviews and reviews[-1].get("report_sha256") and reviews[-1].get("writing_attempt_id"):
        return None
    if "report_generation_failed" not in errors and (
        "report_failed" not in errors or values.get("report_reviews")
    ):
        return None
    if recovery_input_error(record, values, node):
        return None
    return {
        "allowed": True,
        "checkpoint_id": str(snapshot.config["configurable"]["checkpoint_id"]),
        "node": node,
        "reason": "retry_report_generation",
    }


def report_review_boundary(record, attempt, snapshot, tasks, *, report_policy_version=None):
    values = snapshot.values
    reviews = values.get("report_reviews") or []
    if report_policy_version == 2:
        if (not completed_state(record, attempt, snapshot) or record.get("workflow_binding")
                or not reviews or any(task["status"] not in {"completed", "failed"} for task in tasks)
                or recovery_input_error(record, values, "final_report_generation")):
            return None
        # Reconciliation of an accepted command is different from authorizing
        # another command. An unsettled physical report request must not gain
        # a new identity and another send through a fresh button.
        journal = get_submission_journal()
        command = report_command_attempt(record) or attempt
        if journal:
            with journal.connection() as db:
                unsettled = db.execute("""SELECT 1 FROM research_usage_attempts a
                    JOIN research_usage_operations o ON o.id=a.operation_id
                    WHERE o.thread_id=? AND o.research_id=? AND o.owner=?
                      AND (o.operation='report_generation' OR (o.operation='report_review' AND a.kind='light_review'))
                      AND (a.status IN ('sent','unknown') OR (a.status='reserved' AND a.dispatch_metered=0)) LIMIT 1""",
                    (record["thread_id"], record["research_id"], command["attempt_id"])).fetchone()
            if unsettled:
                return None
        review = reviews[-1]
        if not isinstance(review, dict):
            return None
        if any(
            key in review and review[key] != expected
            for key, expected in (("research_id", record["research_id"]),
                                  ("turn_id", record["turn_id"]))
        ):
            return None
        report_sha = review.get("report_sha256") or (values.get("report_selection") or {}).get("action_report_sha256")
        from deep_research.source_evidence import validate_evidence_record
        materials = values.get("source_evidence", [])
        if (not isinstance(report_sha, str) or not materials
                or not any(row.get("body_kind") == "raw_content" and row.get("text", "").strip() for row in materials)
                or any(not validate_evidence_record(row, archive_record=row)
                       or row.get("research_id", record["research_id"]) != record["research_id"] for row in materials)):
            return None
        readable = report_version_payload(values, record["research_id"])
        version = next((row for row in readable["report_versions"] if row["report_sha256"] == report_sha), None)
        if not version:
            return None
        from deep_research.report_versions import report_source_versions_match
        private_version = next((row for row in values.get("report_versions", []) if row.get("report_sha256") == report_sha), {})
        if not report_source_versions_match(private_version, values):
            return None
        if any(review.get(key, version.get(key)) != version.get(key) for key in
               ("writing_attempt_id", "run_id", "turn_id", "research_id")):
            return None
        safe_review = version["review"]
        if safe_review.get("status") == "unavailable":
            reason = "retry_report_review"
        elif safe_review.get("status") == "completed" and (
            (safe_review.get("report_review_summary") or {}).get("issues")
            or safe_review.get("light_issues") or safe_review.get("issues") or safe_review.get("issue_set", {}).get("issues")
            or safe_review.get("warnings") or safe_review.get("suggestions")
        ):
            reason = "revise_report"
        else:
            return None
        return {
            "allowed": True,
            "checkpoint_id": str(snapshot.config["configurable"]["checkpoint_id"]),
            "node": "final_report_generation",
            "reason": reason,
            "report_sha256": report_sha,
            "report_policy_version": 2,
            "report_action": reason,
        }
    if (values.get("effective_config") or {}).get("report_policy_version") == 2 or any(
        isinstance(row, dict) and row.get("review_strategy") == "light" for row in reviews[-1:]
    ):
        return None
    if (
        not completed_state(record, attempt, snapshot)
        or values.get("research_status") != "partial"
        or values.get("research_phase") != "writing"
        or record.get("workflow_binding")
        or values.get("final_report")
        or not reviews
    ):
        return None
    research_completed = values.get("supervisor_status") == "completed" and all(
        task["status"] == "completed" for task in tasks
    )
    review = reviews[-1]
    if not isinstance(review, dict) or any(
        key in review and review[key] != expected for key, expected in (
            ("research_id", record["research_id"]), ("run_id", attempt["run_id"]),
            ("turn_id", record["turn_id"]), ("attempt_id", attempt["attempt_id"]),
        )
    ):
        return None
    diagnostics = review.get("diagnostics") or {}
    if not isinstance(diagnostics, dict):
        return None
    unavailable = review.get("status") == "unavailable" and (
        review.get("error_type") in {"ReportReviewRequestError", "ReportReviewBudgetError"}
        or (
            review.get("error_type") == "ReportReviewFormatError"
            and (diagnostics.get("validation_error_types")
                 in (["incomplete_claim_support"], ["json_invalid"], ["incomplete_excerpt_review"],
                     ["incomplete_condition_coverage"], ["incomplete_response"],
                     ["invalid_evidence_gap"], ["invalid_batch_support"],
                     ["invalid_report_scope_support"], ["invalid_excerpt_support_kind"],
                     ["incomplete_report_scope_review"], ["empty_source_passage"])
                 or out_of_bounds_review(diagnostics))
        )
    )
    has_material = (
        any(item.get("body_kind") == "raw_content" and item.get("text", "").strip()
            for item in values.get("source_evidence", []))
        and not recovery_input_error(record, values, "final_report_generation")
    )
    revision = (
        review.get("status") == "completed" and review.get("passed") is False
        and bool(review.get("issues") or review.get("issue_set"))
        and not review.get("required_supplemental_correction")
        and has_material
    )
    # A failed delegation can leave a usable report and later successful follow-ups.
    if not research_completed and not (
        values.get("supervisor_status") == "partial"
        and tasks
        and all(task["status"] in {"completed", "failed"} for task in tasks)
        and (has_compression_fallback(values) or (
            (revision or (unavailable and has_material) or review.get("revision_of_report_sha256"))
            and any(task["status"] == "completed" for task in tasks)
        ))
    ):
        return None
    rejected = (
        review.get("rejected_source_support")
        if review.get("status") == "completed" and review.get("passed") is False
        else None
    )
    legacy_truncation = (
        review.get("status") == "unavailable"
        and review.get("error_type") == "ReportReviewFormatError"
        and diagnostics.get("validation_error_types") == ["invalid_source_range"]
        and "source_count" not in diagnostics
        and any(item.get("truncated") for item in values.get("source_evidence", []))
        and bool(report_source_origins())
    )
    if not unavailable and not rejected and not legacy_truncation and not revision:
        return None
    if values.get("effective_config") != record.get("configuration"):
        return None
    identity = EventIdentity(record["thread_id"], attempt["run_id"], record["research_id"], record["turn_id"])
    try:
        candidate = load_report_candidate(identity, attempt["attempt_id"], review)
        if not candidate:
            return None
        if review.get("status") == "completed" and ("issue_set" in review or "issue_diagnostics" in review):
            findings = usable_issue_set(review, candidate)
            if (findings is None or not valid_issue_projection(review, findings, len(parse_claims(candidate)))
                    or usable_issue_diagnostics(review, findings) is None):
                return None
        if (unavailable or (rejected and can_complete_release_excerpts(candidate, values, rejected))
                or (revision and needs_label_recheck(candidate, review))):
            reason = "retry_report_review"
        elif (rejected or legacy_truncation) and report_source_origins():
            reason = "add_report_evidence"
        elif revision:
            reason = "revise_report"
        else:
            return None
    except (OSError, sqlite3.Error, KeyError, ValueError) as exc:
        logger.warning("Saved report unavailable (%s)", type(exc).__name__)
        return None
    return {
        "allowed": True,
        "checkpoint_id": str(snapshot.config["configurable"]["checkpoint_id"]),
        "node": "final_report_generation",
        "reason": reason,
    }


def report_version_payload(values, research_id, *, action_sha256=None):
    """Read only verified complete versions; reading never authorizes execution."""
    from deep_research.report_versions import public_versions
    payload = public_versions(values, research_id)
    if payload.get("report_selection"):
        ids = {row["report_sha256"] for row in payload.get("report_versions", [])}
        payload["report_selection"]["action_report_sha256"] = action_sha256 if action_sha256 in ids else None
    return payload


def readable_report_snapshot(record, snapshot):
    """Add committed bodies and a verified legacy candidate to a read view only."""
    if not matching_state(record, snapshot):
        return snapshot
    values = dict(snapshot.values)
    journal = get_submission_journal()
    saved = journal.report_delivery(record) if journal else {}
    if saved.get("report_versions"):
        by_hash = {row["report_sha256"]: row for row in values.get("report_versions", [])}
        by_hash.update({row["report_sha256"]: row for row in saved["report_versions"]})
        values["report_versions"] = list(by_hash.values())
        values["report_selection"] = saved.get("report_selection", values.get("report_selection", {}))
    if not values.get("report_versions"):
        review = next((row for row in reversed(values.get("report_reviews") or []) if isinstance(row, dict)), None)
        attempt = record["attempts"][-1]
        if review and all(review.get(key, expected) == expected for key, expected in (
            ("research_id", record["research_id"]), ("turn_id", record["turn_id"]), ("run_id", attempt["run_id"])
        )):
            identity = EventIdentity(record["thread_id"], attempt["run_id"], record["research_id"], record["turn_id"])
            report = load_report_candidate(identity, attempt["attempt_id"], review)
            if report:
                from deep_research.report_versions import keep_report_version
                owned = {**review, "research_id": record["research_id"], "run_id": attempt["run_id"],
                         "turn_id": record["turn_id"], "attempt_id": attempt["attempt_id"]}
                values.update(keep_report_version(values, report, owned, {
                    "thread_id": record["thread_id"], "report_run_id": attempt["run_id"],
                    "report_turn_id": record["turn_id"], "report_attempt_id": attempt["attempt_id"]}))
    if hasattr(snapshot, "_replace"):
        return snapshot._replace(values=values)
    return SimpleNamespace(values=values, next=snapshot.next, config=snapshot.config,
                           metadata=getattr(snapshot, "metadata", None))


def report_parent_boundary(boundary, values):
    if not boundary:
        return boundary
    reviews = values.get("report_reviews") or []
    if reviews and reviews[-1].get("report_sha256"):
        return {**boundary, "report_sha256": reviews[-1]["report_sha256"]}
    return boundary


async def receipt(conn, record, *, report_policy_version=None):
    thread_id = record["thread_id"]
    attempt = record["attempts"][-1]
    run = native_run(conn, thread_id, attempt["run_id"])
    payload = {
        "version": 1,
        "thread_id": thread_id,
        "research_id": record["research_id"],
        "turn_id": record["turn_id"],
        "attempt_id": attempt["attempt_id"],
        "run_id": attempt["run_id"],
        "event_run_id": next(
            item["run_id"]
            for item in reversed(record["attempts"])
            if item["checkpoint_node"] != "final_report_generation"
        ),
        **({"scope": record["payload"]["scope"]} if record.get("payload", {}).get("scope") else {}),
        "attempts": [
            {key: item[key] for key in ("attempt_id", "run_id", "kind")}
            for item in record["attempts"]
        ],
        "status": "accepted",
        **(
            {"configuration": record["configuration"]}
            if record.get("configuration")
            else {}
        ),
        **(
            {"workflow_binding": record["workflow_binding"]}
            if record.get("workflow_binding")
            else {}
        ),
        "reason": "accepted",
        "retry_allowed": False,
        "recovery": {"allowed": False, "reason": "execution_active"},
        "run": None
        if run is None
        else {
            "thread_id": thread_id,
            "run_id": str(run["run_id"]),
            "status": run["status"],
            "metadata": {
                "atlas_research_id": record["research_id"],
                "atlas_turn_id": record["turn_id"],
            },
        },
    }
    from deep_research.usage_accounting import receipt_usage
    if usage := receipt_usage(get_submission_journal(), thread_id, record["research_id"], attempt["run_id"]):
        payload["usage_summary"] = usage
    thread = next(
        (item for item in conn.store["threads"] if str(item["thread_id"]) == thread_id),
        None,
    )
    if thread is None:
        return {**payload, "status": "blocked", "reason": "thread_missing"}
    if record.get("workflow_binding"):
        from deep_research.workflow_runtime import validate_record

        try:
            validate_record(record)
        except (WorkflowContractError, WorkflowStoreError) as exc:
            return {**payload, "status": "blocked", "reason": exc.reason}
    if attempt["rejected"]:
        return {**payload, "status": "rejected", "reason": "thread_conflict"}
    journal = get_submission_journal()
    tasks = read_tasks(journal, thread_id, record["research_id"], turn_id=record["turn_id"])
    if tasks:
        try:
            if events := get_event_journal():
                run_ids = journal.research_runs_through(thread_id, record["research_id"], record["turn_id"])
                work = events.task_work(thread_id, record["research_id"], run_ids, payload["event_run_id"])
                payload["task_work"] = {task["id"]: work[task["id"]] for task in tasks if task["id"] in work}
        except (OSError, sqlite3.Error, ValueError):
            logger.warning("Research task work history unavailable")
        payload["tasks"] = tasks
    if run is None:
        if attempt["owner_id"] is None:
            return {
                **payload,
                "status": "retryable",
                "reason": "dispatch_unconfirmed",
                "retry_allowed": True,
            }
        return {**payload, "status": "blocked", "reason": "run_missing"}
    if (
        run["metadata"].get("atlas_turn_id") != record["turn_id"]
        or run["metadata"].get("atlas_research_id") != record["research_id"]
        or record.get("workflow_binding")
        and (
            run["metadata"].get("atlas_workflow_ref")
            != record["workflow_binding"]["workflow_ref"]
            or run["metadata"].get("atlas_workflow_hash")
            != record["workflow_binding"]["semantic_hash"]
        )
    ):
        return {**payload, "status": "blocked", "reason": "run_identity_mismatch"}
    try:
        pinned = attempt["completed_checkpoint"]
        requested_checkpoint = pinned
        snapshot = await read_snapshot(conn, thread_id, requested_checkpoint)
        if not pinned and completed_state(record, attempt, snapshot):
            # Reading the latest state can apply a worker's pending node writes
            # before it commits the next checkpoint. Only seal the same terminal
            # state when it is independently readable by its exact checkpoint ID.
            requested_checkpoint = str(snapshot.config["configurable"]["checkpoint_id"])
            snapshot = await read_snapshot(conn, thread_id, requested_checkpoint)
    except Exception:
        return {**payload, "status": "blocked", "reason": "checkpoint_unavailable"}
    snapshot = readable_report_snapshot(record, snapshot)
    from deep_research.research_tasks import decision_recovery_status
    if diagnosis := decision_recovery_status(journal, record, snapshot.values):
        payload["supervisor_decision_status"] = diagnosis
    if snapshot.values.get("active_research_id") == record["research_id"]:
        payload.update(report_version_payload(snapshot.values, record["research_id"]))
        from deep_research.research_coverage import public_coverage
        if coverage := public_coverage(snapshot.values.get("research_coverage"), research_id=record["research_id"]):
            payload["research_coverage"] = coverage
    if completed_state(record, attempt, snapshot) and requested_checkpoint == str(
        snapshot.config["configurable"]["checkpoint_id"]
    ):
        write_boundary = report_write_boundary(record, attempt, snapshot, tasks)
        report_boundary = report_parent_boundary(write_boundary or report_review_boundary(
            record, attempt, snapshot, tasks, report_policy_version=report_policy_version), snapshot.values)
        payload.update(report_version_payload(snapshot.values, record["research_id"],
                                              action_sha256=(report_boundary or {}).get("report_sha256")))
        if (report_boundary and run["status"] in ("pending", "running")
                and attempt["owner_id"] in (None, INSTANCE_ID)):
            return payload
        if not pinned:
            # Confirmation must outlive both a crash and subsequent turns. This
            # persists evidence only: it does not create/resume or mark a run.
            flush_native(checkpoints=True)
            get_submission_journal().confirm_completed(
                attempt["run_id"], requested_checkpoint
            )
        return {
            **payload,
            "status": "completed",
            "checkpoint_id": requested_checkpoint,
            "reason": "checkpoint_completed",
            "recovery": report_boundary or {"allowed": False, "reason": "already_completed"},
        }
    if pinned:
        return {**payload, "status": "blocked", "reason": "checkpoint_unavailable"}
    if attempt["owner_id"] not in (None, INSTANCE_ID) or run["status"] not in (
        "pending",
        "running",
    ):
        if attempt["owner_id"] is None:
            return {
                **payload,
                "status": "retryable",
                "reason": "execution_not_started",
                "retry_allowed": True,
            }
        boundary = (
            recovery_boundary(record, snapshot)
            if attempt["owner_id"] != INSTANCE_ID
            else {"allowed": False, "reason": "restart_required"}
        )
        return {
            **payload,
            "status": "interrupted",
            "reason": boundary["reason"],
            "recovery": boundary,
        }
    return payload


async def dispatch(conn, journal, record, headers):
    attempt = record["attempts"][-1]
    if attempt["owner_id"] is not None or attempt["rejected"]:
        return
    if record.get("configuration"):
        validate_snapshot(record["configuration"])
    from deep_research.workflow_runtime import GRAPH_ID, validate_record

    workflow = validate_record(record, for_execution=True)
    if workflow and not workflow_graph_registered():
        raise WorkflowContractError("workflow_runtime_unavailable")
    run = native_run(conn, record["thread_id"], attempt["run_id"])
    if run is not None and (
        run["metadata"].get("atlas_turn_id") != record["turn_id"]
        or run["metadata"].get("atlas_research_id") != record["research_id"]
        or run["metadata"].get("atlas_attempt_id") != attempt["attempt_id"]
        or workflow
        and (
            run["metadata"].get("atlas_workflow_ref")
            != workflow[0].workflow_ref.model_dump()
            or run["metadata"].get("atlas_workflow_hash") != workflow[0].semantic_hash
        )
    ):
        raise SubmissionConflict("run_identity_mismatch")
    if run is not None and run["status"] in ("pending", "running"):
        return
    if attempt["kind"] in {"review", "write"}:
        snapshot = await read_snapshot(conn, record["thread_id"])
        snapshot = readable_report_snapshot({**record, "attempts": record["attempts"][:-1]}, snapshot)
        tasks = read_tasks(
            journal, record["thread_id"], record["research_id"], turn_id=record["turn_id"],
        )
        if attempt["kind"] == "write":
            parent = record["attempts"][-2]
            parent_run = native_run(conn, record["thread_id"], parent["run_id"])
            if not parent_run or parent_run["status"] in ("pending", "running"):
                raise SubmissionConflict("recovery_not_available")
            boundary = report_write_boundary(record, parent, snapshot, tasks)
        else:
            boundary = report_review_boundary(record, review_candidate_attempt(record), snapshot, tasks,
                                              report_policy_version=attempt.get("report_policy_version"))
        boundary = report_parent_boundary(boundary, snapshot.values)
        if not boundary or boundary["checkpoint_id"] != attempt["checkpoint_id"]:
            raise SubmissionConflict("recovery_checkpoint_changed")
        if attempt.get("report_sha256") is not None and attempt["report_sha256"] != boundary.get("report_sha256"):
            raise SubmissionConflict("recovery_report_changed")
        if attempt.get("report_action") is not None and attempt["report_action"] != boundary.get("reason"):
            raise SubmissionConflict("report_action_mismatch")
        supplement = attempt.get("supplemental_evidence")
        if bool(supplement) != (boundary["reason"] == "add_report_evidence"):
            raise SubmissionConflict("recovery_payload_conflict")
    elif attempt["kind"] == "resume":
        snapshot = await read_snapshot(conn, record["thread_id"])
        if (
            not matching_state(record, snapshot)
            or not snapshot.config
            or str(snapshot.config["configurable"].get("checkpoint_id"))
            != attempt["checkpoint_id"]
        ):
            raise SubmissionConflict("recovery_checkpoint_changed")
        # This is also used after a crash between recovery reservation and
        # dispatch. The same attempt key must finish the original acceptance.
        parent = next(
            item
            for item in record["attempts"]
            if item["run_id"] == attempt["parent_run_id"]
        )
        if parent["owner_id"] in (None, INSTANCE_ID):
            raise SubmissionConflict("recovery_not_available")
        boundary = recovery_boundary({**record, "attempts": record["attempts"][:-1]}, snapshot)
        if not boundary["allowed"] or boundary["node"] != attempt["checkpoint_node"]:
            raise SubmissionConflict("recovery_checkpoint_changed")
        await native_modules()[2].set_status(
            conn, UUID(attempt["parent_run_id"]), "interrupted"
        )
        from deep_research.report_streaming import settle_interrupted_legacy_writer

        settle_interrupted_legacy_writer(
            journal, record, parent, native_run(conn, record["thread_id"], parent["run_id"]), snapshot.values,
        )
    elif run is None:
        snapshot = await read_snapshot(conn, record["thread_id"])
        if (
            snapshot.values.get("active_turn_id")
            != record["payload"]["expected_turn_id"]
        ):
            raise SubmissionConflict("thread_changed")
    other = [
        item
        for item in conn.store["runs"]
        if str(item["thread_id"]) == record["thread_id"]
        and str(item["run_id"]) != attempt["run_id"]
        and item["status"] in ("pending", "running")
    ]
    if other:
        raise SubmissionConflict("thread_conflict")
    if run is None:
        payload = {
            "assistant_id": GRAPH_ID if workflow else "research_agent_full",
            "input": None
            if attempt["kind"] in {"resume", "review", "write"}
            else {
                "research_id": record["research_id"],
                "turn_id": record["turn_id"],
                "messages": [
                    {
                        "type": "human",
                        "id": record["turn_id"],
                        "content": record["payload"]["text"],
                    }
                ],
            },
            "metadata": {
                "atlas_research_id": record["research_id"],
                "atlas_turn_id": record["turn_id"],
                "atlas_attempt_id": attempt["attempt_id"],
                "atlas_submission_version": 1,
                **(
                    {
                        "atlas_workflow_ref": workflow[0].workflow_ref.model_dump(),
                        "atlas_workflow_hash": workflow[0].semantic_hash,
                    }
                    if workflow
                    else {}
                ),
            },
            "multitask_strategy": "reject",
            "if_not_exists": "reject",
            "durability": "sync",
            "stream_mode": ["custom"],
            "stream_resumable": True,
        }
        if review_candidate_attempt(record):
            payload["metadata"]["atlas_report_review_retry"] = True
        if attempt["kind"] in {"review", "write"}:
            payload["metadata"]["atlas_report_action"] = boundary["reason"]
            if attempt.get("report_policy_version") is not None:
                payload["metadata"]["atlas_report_policy_version"] = attempt["report_policy_version"]
        elif attempt["kind"] == "resume" and (command := report_command_attempt(record)):
            original = native_run(conn, record["thread_id"], command["run_id"])
            action = (original or {}).get("metadata", {}).get("atlas_report_action")
            # Continue the accepted action, never derive new writing permission
            # from a later review. Historical commands without this field only
            # retain their review or initial-generation permission.
            payload["metadata"]["atlas_report_action"] = action if action in {
                "revise_report", "retry_report_review", "add_report_evidence",
                "retry_report_generation",
            } else ("retry_report_review" if command["kind"] == "review" else "retry_report_generation")
            if command.get("report_policy_version") is not None:
                payload["metadata"]["atlas_report_policy_version"] = command["report_policy_version"]
        if attempt["kind"] in {"review", "write"}:
            update = {"research_status": "running", "research_phase": "writing",
                      **({key: snapshot.values[key] for key in ("report_versions", "report_selection") if key in snapshot.values})}
            if attempt["kind"] == "write":
                update.update(
                    report_reviews=[],
                    research_errors=[
                        error for error in snapshot.values.get("research_errors", [])
                        if error.get("node") != "final_report_generation"
                        or error["code"] not in {"report_failed", "report_generation_failed"}
                    ],
                )
            if supplement:
                sources = merge_sources(snapshot.values.get("sources", []), [supplement])
                update.update(
                    sources=sources,
                    source_evidence=merge_source_evidence(
                        snapshot.values.get("source_evidence", []), [supplement], sources=sources,
                    ),
                )
            payload["command"] = {
                "goto": "final_report_generation",
                "update": update,
            }
        elif attempt["kind"] == "resume" and not snapshot.next:
            payload["command"] = {"goto": attempt["checkpoint_node"]}
        if attempt["checkpoint_id"]:
            payload["checkpoint_id"] = attempt["checkpoint_id"]
        await create_native(
            conn, record["thread_id"], payload, headers, attempt["run_id"]
        )
    else:
        # No node ever claimed this identity, so no external call can be repeated.
        await native_modules()[2].set_status(conn, UUID(attempt["run_id"]), "pending")
    flush_native()
    journal.mark(attempt["run_id"], dispatched=True)


async def submit(request):
    return await handle(request, "submit")


async def get_receipt(request):
    return await handle(request, "read")


async def recover(request):
    return await handle(request, "recover")


async def handle(request, operation):
    try:
        journal = get_submission_journal()
        if journal is None:
            return response({"reason": "submission_contract_unavailable"}, 503)
        connect, lock, _, _, _ = native_modules()
        thread_id, turn_id = (
            str(request.path_params["thread_id"]),
            str(request.path_params["turn_id"]),
        )
        body = None
        reader_policy = None
        if operation == "read" and request.query_params.get("report_policy_version") is not None:
            if request.query_params["report_policy_version"] != str(REPORT_POLICY_VERSION):
                return response({"reason": "report_policy_version_unsupported"}, 400)
            reader_policy = REPORT_POLICY_VERSION
        if operation == "submit":
            submission = Submission.model_validate(await request.json())
            body = submission.payload()
            if not body["text"].strip():
                return response({"reason": "invalid_submission"}, 400)
        elif operation == "recover":
            body = Recovery.model_validate(await request.json()).model_dump()
        async with connect() as conn, lock:
            record = journal.get(thread_id, turn_id)
            if operation == "read":
                if record is None:
                    # A missing ledger key is not a license to retry a legacy run.
                    exists = any(
                        str(item["thread_id"]) == thread_id
                        for item in conn.store["threads"]
                    )
                    return response(
                        {
                            "reason": "submission_unknown"
                            if exists
                            else "thread_missing"
                        },
                        404,
                    )
                return response(await receipt(conn, record, report_policy_version=reader_policy))
            if record is not None and body["research_id"] != record["research_id"]:
                raise SubmissionConflict("submission_payload_conflict")
            if operation == "submit":
                if record is not None and digest(body) != record["payload_hash"]:
                    raise SubmissionConflict("submission_payload_conflict")
                if record is None:
                    if not any(
                        str(item["thread_id"]) == thread_id
                        for item in conn.store["threads"]
                    ):
                        return response({"reason": "thread_missing"}, 404)
                    latest = journal.latest(thread_id)
                    if latest:
                        prior = await receipt(conn, latest)
                        if prior["status"] != "completed":
                            raise SubmissionConflict("thread_conflict")
                        if prior["run"] and prior["run"]["status"] in (
                            "pending",
                            "running",
                        ):
                            # A complete, owned checkpoint can outlive the native
                            # worker's final status write. Do not strand the thread.
                            await native_modules()[2].set_status(
                                conn, UUID(prior["run_id"]), "success"
                            )
                    if any(
                        str(item["thread_id"]) == thread_id
                        and item["status"] in ("pending", "running")
                        for item in conn.store["runs"]
                    ):
                        raise SubmissionConflict("thread_conflict")
                    snapshot = await read_snapshot(conn, thread_id)
                    if body["expected_turn_id"] != snapshot.values.get(
                        "active_turn_id"
                    ):
                        raise SubmissionConflict("thread_changed")
                    if (
                        body["research_id"] == snapshot.values.get("active_research_id")
                        and snapshot.values.get("research_status") != "awaiting_input"
                    ):
                        raise SubmissionConflict("research_already_completed")
                    tasks = read_tasks(journal, thread_id, body["research_id"])
                    same_research = body["research_id"] == snapshot.values.get("active_research_id")
                    if tasks and not same_research:
                        raise SubmissionConflict("research_already_completed")
                    pending = {
                        task["id"] for task in tasks if task["status"] == "awaiting_input"
                    }
                    task_id = body.get("task_id")
                    if task_id and (not same_research or task_id not in pending):
                        raise SubmissionConflict("task_not_awaiting_input")
                    if task_id and any(t["id"] == task_id and t.get("recovery") for t in tasks):
                        from deep_research.research_tasks import RESUME_TASK, USE_MATERIAL
                        if body["text"] not in (RESUME_TASK, USE_MATERIAL):
                            raise SubmissionConflict("invalid_task_recovery")
                    if same_research and pending and not task_id:
                        raise SubmissionConflict("task_answer_requires_target")
                    try:
                        check_scope(submission, snapshot.values, latest)
                    except SubmissionConflict:
                        raise
                    except ValueError:
                        return response({"reason": "invalid_scope_selection"}, 400)
                    store = WorkflowStore(journal)
                    has_history = bool(
                        latest
                        or (snapshot.config or {})
                        .get("configurable", {})
                        .get("checkpoint_id")
                        or snapshot.values.get("messages")
                        or any(
                            str(item["thread_id"]) == thread_id
                            for item in conn.store["runs"]
                        )
                    )
                    reference = body.get("workflow_ref")
                    candidate = store.selection(
                        thread_id,
                        WorkflowRef.model_validate(reference) if reference else None,
                        has_history=has_history,
                    )
                    if candidate:
                        from deep_research.workflow_runtime import require_executable

                        check_scope_workflow(submission.scope, candidate[1])
                        if not workflow_graph_registered():
                            raise WorkflowContractError("workflow_runtime_unavailable")
                        require_executable(candidate[1])
                    if snapshot.values.get("workflow_binding") is not None and (
                        candidate is None
                        or snapshot.values["workflow_binding"]
                        != candidate[0].model_dump(mode="json")
                    ):
                        raise WorkflowContractError("workflow_binding_mismatch")
                    # The native thread must survive even if we exit after intent
                    # commit but before native run creation has completed.
                    flush_native()
                    previous = snapshot.values.get("effective_config")
                    continuing = body["research_id"] == snapshot.values.get(
                        "active_research_id"
                    )
                    requested_policy = body.get("report_policy_version")
                    if requested_policy is not None and requested_policy != REPORT_POLICY_VERSION:
                        raise SubmissionConflict("report_policy_version_unsupported")
                    if continuing and previous and requested_policy is not None:
                        saved_policy = previous.get("report_policy_version")
                        if saved_policy != requested_policy:
                            raise SubmissionConflict("report_policy_version_locked")
                    if (
                        continuing
                        and previous
                        and previous.get("configuration_version") == 1
                    ):
                        if (
                            body.get("selection", previous["selection"])
                            != previous["selection"]
                        ):
                            raise SubmissionConflict(
                                "clarification_configuration_conflict"
                            )
                        validate_snapshot(previous)
                        configuration = previous
                    elif continuing:
                        # Legacy clarification keeps its existing contract. It
                        # cannot be silently upgraded into a selectable run.
                        if body.get("selection"):
                            raise SubmissionConflict("legacy_configuration_locked")
                        if previous:
                            from deep_research.model_config import public_model_config

                            if (
                                previous.get("models")
                                != public_model_config(include_catalog=False)["models"]
                            ):
                                raise SubmissionConflict("configuration_changed")
                        configuration = None
                    else:
                        defaults = (
                            candidate[1].document.definition.defaults.selection
                            if candidate
                            else None
                        )
                        configuration = resolve_selection(
                            body.get("selection")
                            or (defaults.model_dump(mode="json") if defaults else None),
                            **({"supports_research_budget": False} if candidate else {}),
                            report_policy_version=requested_policy,
                        )
                    record = store.accept(
                        thread_id,
                        turn_id,
                        body,
                        configuration,
                        candidate,
                        has_history=has_history,
                    )
                # Reposting the original turn always reconciles the latest attempt;
                # it never restarts the initial input after a recovery was accepted.
                await dispatch(conn, journal, record, request.headers)
            else:
                if record is None:
                    return response({"reason": "submission_unknown"}, 404)
                attempt_id = str(request.path_params["attempt_id"])
                prior = next(
                    (
                        item
                        for item in record["attempts"]
                        if item["attempt_id"] == attempt_id
                    ),
                    None,
                )
                if prior:
                    prior_source = (prior.get("supplemental_evidence") or {}).get("url")
                    if (
                        prior["kind"] not in {"resume", "review", "write"}
                        or prior["parent_run_id"] != body["parent_run_id"]
                        or prior["checkpoint_id"] != body["checkpoint_id"]
                        or prior_source != body.get("report_source_url")
                        or prior.get("report_sha256") != body.get("report_sha256")
                        or prior.get("report_policy_version") != body.get("report_policy_version")
                        or prior.get("report_action") != body.get("report_action")
                    ):
                        raise SubmissionConflict("recovery_payload_conflict")
                    if prior["run_id"] == record["attempts"][-1]["run_id"]:
                        await dispatch(conn, journal, record, request.headers)
                    return response(await receipt(conn, record, report_policy_version=body.get("report_policy_version")))
                current = await receipt(conn, record, report_policy_version=body.get("report_policy_version"))
                boundary = current["recovery"]
                recovery_kind = None
                if current["status"] == "completed":
                    recovery_kind = {
                        "retry_report_generation": "write",
                        "retry_report_review": "review",
                        "revise_report": "review",
                        "add_report_evidence": "review",
                    }.get(boundary["reason"])
                if not boundary["allowed"] or (current["status"] != "interrupted" and not recovery_kind):
                    raise SubmissionConflict("recovery_not_available")
                if (
                    current["run_id"] != body["parent_run_id"]
                    or boundary["checkpoint_id"] != body["checkpoint_id"]
                ):
                    raise SubmissionConflict("recovery_checkpoint_changed")
                if body.get("report_sha256") is not None and body["report_sha256"] != boundary.get("report_sha256"):
                    raise SubmissionConflict("recovery_report_changed")
                is_report_action = boundary.get("reason") in {
                    "revise_report", "retry_report_review", "add_report_evidence",
                }
                if body.get("report_policy_version") is not None or body.get("report_action") is not None:
                    if body.get("report_policy_version") != REPORT_POLICY_VERSION or not is_report_action:
                        raise SubmissionConflict("report_policy_version_unsupported")
                    if body.get("report_action") != boundary.get("reason"):
                        raise SubmissionConflict("report_action_mismatch")
                    if not body.get("report_sha256"):
                        raise SubmissionConflict("report_action_requires_policy_version")
                elif is_report_action and (current.get("configuration") or {}).get("report_policy_version") == REPORT_POLICY_VERSION:
                    # A v2 report action must be explicit. Legacy clients may
                    # still read the receipt, but cannot obtain new write/review
                    # authority by omitting the negotiated fields.
                    raise SubmissionConflict("report_action_requires_policy_version")
                source_url = body.get("report_source_url")
                needs_source = boundary["reason"] == "add_report_evidence"
                if bool(source_url) != needs_source:
                    return response({"reason": "report_source_required" if needs_source else "unexpected_report_source"}, 400)
                supplemental_evidence = None
                if recovery_kind:
                    snapshot = await read_snapshot(conn, thread_id)
                    if not snapshot.config or str(snapshot.config["configurable"]["checkpoint_id"]) != body["checkpoint_id"]:
                        raise SubmissionConflict("recovery_checkpoint_changed")
                    # The exact terminal checkpoint outlived its native worker.
                    # Finish only this orphan before reserving another run.
                    if current["run"]["status"] in ("pending", "running"):
                        await native_modules()[2].set_status(conn, UUID(current["run_id"]), "success")
                if source_url:
                    if allowed_report_source_url(source_url) != source_url:
                        return response({"reason": "report_source_origin_not_allowed"}, 400)
                    if any(item["url"] == source_url for item in snapshot.values.get("source_evidence", [])):
                        return response({"reason": "report_source_already_present"}, 400)
                    supplemental_evidence = await fetch_report_source(source_url)
                    if not supplemental_evidence:
                        return response({"reason": "report_source_unavailable"}, 422)
                    latest_snapshot = await read_snapshot(conn, thread_id)
                    if not latest_snapshot.config or str(latest_snapshot.config["configurable"]["checkpoint_id"]) != body["checkpoint_id"]:
                        raise SubmissionConflict("recovery_checkpoint_changed")
                record = journal.reserve_recovery(
                    record,
                    attempt_id,
                    body["parent_run_id"],
                    body["checkpoint_id"],
                    boundary["node"],
                    kind=recovery_kind or "resume",
                    supplemental_evidence=supplemental_evidence,
                    report_sha256=body.get("report_sha256"),
                    report_policy_version=body.get("report_policy_version"),
                    report_action=body.get("report_action"),
                )
                # Only a verified recovery request retires an orphaned running run.
                if current["status"] == "interrupted":
                    await native_modules()[2].set_status(
                        conn, UUID(body["parent_run_id"]), "interrupted"
                    )
                flush_native()
                await dispatch(conn, journal, record, request.headers)
            return response(await receipt(conn, journal.get(thread_id, turn_id),
                                          report_policy_version=(body or {}).get("report_policy_version")))
    except WorkflowStoreError as exc:
        return response(exc.payload(), exc.status)
    except WorkflowContractError as exc:
        status = (
            503
            if exc.reason
            in {
                "workflow_runtime_unavailable",
                "workflow_runtime_incompatible",
                "node_implementation_unavailable",
                "workflow_archive_invalid",
                "workflow_definition_invalid",
                "workflow_binding_missing",
            }
            else 409
        )
        return response({"reason": exc.reason}, status)
    except SubmissionConflict as exc:
        return response({"reason": str(exc)}, 409)
    except (ValidationError, JSONDecodeError, ConfigurationError):
        return response({"reason": "invalid_submission"}, 400)
    except HTTPException as exc:
        if (
            exc.status_code == 409
            and record
            and native_run(conn, thread_id, record["attempts"][-1]["run_id"]) is None
        ):
            journal.mark(record["attempts"][-1]["run_id"], rejected=True)
        return response(
            {
                "reason": "thread_conflict"
                if exc.status_code == 409
                else "native_request_rejected"
            },
            exc.status_code,
        )
    except Exception as exc:
        # Storage and native diagnostics belong in backend logs, never HTTP bodies.
        logger.warning("Atlas submission unavailable (%s)", type(exc).__name__)
        return response({"reason": "submission_temporarily_unavailable"}, 503)
