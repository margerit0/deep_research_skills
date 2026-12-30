"""Durable identities and checkpoint evidence; no real provider calls."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import sqlite3
from types import SimpleNamespace
from uuid import uuid4

from langchain_core.messages import HumanMessage
import pytest
import httpx

from deep_research import submission_journal as module
from deep_research import research_tasks
from deep_research.atlas_runtime import submissions_enabled
from deep_research import submission_api
from deep_research.report_review import source_span
from deep_research.source_evidence import capture_source_evidence, record_source_evidence
from deep_research.submission_api import recovery_boundary, report_review_boundary
from deep_research.submission_journal import (
    SubmissionConflict,
    SubmissionJournal,
    state_digest,
)


@pytest.fixture
def journal(tmp_path, monkeypatch):
    journal = SubmissionJournal(tmp_path / "submissions.sqlite3")
    monkeypatch.setattr("deep_research.workflow_runtime.get_submission_journal", lambda: journal)
    return journal


def reserve(journal):
    return journal.reserve(
        str(uuid4()),
        str(uuid4()),
        {"research_id": str(uuid4()), "text": "研究问题", "expected_turn_id": None},
    )


def test_confirmation_identity_and_recovery_intent(journal):
    payload = {"research_id": "r", "text": "确认并开始研究", "expected_turn_id": "p",
               "scope": {"version": 1, "action": "confirm", "base_turn_id": "p",
                         "selection": {"objects": {}, "direction_ids": ["one"], "custom_directions": []}}}
    first = journal.reserve("thread", "turn", payload)
    assert journal.reserve("thread", "turn", payload)["attempts"] == first["attempts"]
    with pytest.raises(SubmissionConflict):
        journal.reserve("thread", "turn", {**payload, "scope": {}})
    record, snapshot = snapshot_fixture(journal, "clarify_with_user", "clarify")
    record["payload"]["scope"] = payload["scope"]
    assert not recovery_boundary(record, snapshot)["allowed"]


def test_same_submission_commits_one_identity_even_under_concurrent_acceptance(journal):
    thread, turn = str(uuid4()), str(uuid4())
    payload = {"research_id": "study", "text": "Question", "expected_turn_id": None}
    with ThreadPoolExecutor(max_workers=8) as pool:
        records = list(
            pool.map(lambda _: journal.reserve(thread, turn, payload), range(24))
        )
    assert len({record["attempts"][0]["run_id"] for record in records}) == 1
    assert len(journal.get(thread, turn)["attempts"]) == 1
    assert journal.get(thread, turn)["attempts"][0]["owner_id"] is None


@pytest.mark.parametrize(
    "field,value",
    [
        ("text", "Changed"),
        ("research_id", "other"),
        ("expected_turn_id", "another-turn"),
    ],
)
def test_reusing_turn_with_changed_payload_is_rejected(journal, field, value):
    record = reserve(journal)
    with pytest.raises(SubmissionConflict, match="payload_conflict"):
        journal.reserve(
            record["thread_id"], record["turn_id"], {**record["payload"], field: value}
        )
    assert (
        journal.get(record["thread_id"], record["turn_id"])["payload"]
        == record["payload"]
    )


def test_another_process_cannot_enter_started_attempt(journal, monkeypatch):
    record = reserve(journal)
    attempt = record["attempts"][0]
    journal.enter_node(attempt["run_id"], record["thread_id"], "prepare_research", {})
    monkeypatch.setattr(module, "INSTANCE_ID", "different-process")
    with pytest.raises(SubmissionConflict, match="execution_requires_recovery"):
        journal.enter_node(
            attempt["run_id"], record["thread_id"], "prepare_research", {}
        )


def test_recovery_id_is_durable_and_competing_attempt_rejected(journal):
    record = reserve(journal)
    parent = record["attempts"][0]["run_id"]
    attempt = str(uuid4())
    first = journal.reserve_recovery(
        record, attempt, parent, "checkpoint", "final_report_generation"
    )
    second = SubmissionJournal(journal.path).reserve_recovery(
        record, attempt, parent, "checkpoint", "final_report_generation"
    )
    assert first["attempts"] == second["attempts"]
    with pytest.raises(SubmissionConflict, match="attempt_conflict"):
        journal.reserve_recovery(
            record, str(uuid4()), parent, "checkpoint", "final_report_generation"
        )
    with pytest.raises(SubmissionConflict, match="payload_conflict"):
        journal.reserve_recovery(
            record, attempt, parent, "another-checkpoint", "final_report_generation"
        )


def test_report_supplement_is_durably_bound_to_the_recovery_attempt(journal):
    record = reserve(journal)
    parent = record["attempts"][0]["run_id"]
    attempt = str(uuid4())
    evidence = {"url": "https://docs.example.com/release#support", "section_id": "support", "text": "Phase II began."}
    args = (record, attempt, parent, "checkpoint", "final_report_generation")
    first = journal.reserve_recovery(*args, kind="review", supplemental_evidence=evidence)
    reopened = SubmissionJournal(journal.path)
    assert reopened.get(record["thread_id"], record["turn_id"]) == first
    assert first["attempts"][-1]["supplemental_evidence"] == evidence
    with pytest.raises(SubmissionConflict, match="payload_conflict"):
        reopened.reserve_recovery(*args, kind="review", supplemental_evidence={
            **evidence, "text": "A later revision.",
        })


@pytest.mark.parametrize("kind,action,expected", [
    ("review", "revise_report", "revise_report"),
    ("review", "retry_report_review", "retry_report_review"),
    ("review", "add_report_evidence", "add_report_evidence"),
    ("review", None, "retry_report_review"),
    ("review", "unrecognized_action", "retry_report_review"),
    ("write", None, "retry_report_generation"),
])
def test_nested_report_resume_preserves_original_action_without_new_permission(journal, monkeypatch, kind, action, expected):
    record = journal.reserve("thread", "turn", {"research_id": "research", "text": "Question", "expected_turn_id": None})
    record = journal.reserve_recovery(record, "report-command", record["attempts"][-1]["run_id"], "checkpoint", "final_report_generation", kind=kind)
    command = record["attempts"][-1]
    record = journal.reserve_recovery(record, "resume-one", command["run_id"], "checkpoint", "final_report_generation")
    record = journal.reserve_recovery(record, "resume-two", record["attempts"][-1]["run_id"], "checkpoint", "final_report_generation")
    record["attempts"][-2]["owner_id"] = "previous-instance"
    metadata = {"atlas_turn_id": "turn", "atlas_research_id": "research", "atlas_attempt_id": command["attempt_id"]}
    if action is not None:
        metadata["atlas_report_action"] = action
    original = {"thread_id": "thread", "run_id": command["run_id"], "status": "error", "metadata": metadata}
    conn = SimpleNamespace(store={"runs": [original]})
    snapshot = SimpleNamespace(values={"active_research_id": "research", "active_turn_id": "turn"},
                               next=(), config={"configurable": {"checkpoint_id": "checkpoint"}})
    created, stopped = [], []

    async def read(*_):
        return snapshot

    async def stop(_conn, run_id, status):
        stopped.append((str(run_id), status))

    async def create(_conn, thread_id, payload, _headers, run_id):
        created.append(payload)
        conn.store["runs"].append({"thread_id": thread_id, "run_id": run_id, "status": "pending", "metadata": payload["metadata"]})

    monkeypatch.setattr(submission_api, "read_snapshot", read)
    monkeypatch.setattr(submission_api, "recovery_boundary", lambda *_: {"allowed": True, "node": "final_report_generation"})
    monkeypatch.setattr(submission_api, "native_modules", lambda: (None, None, SimpleNamespace(set_status=stop)))
    monkeypatch.setattr(submission_api, "create_native", create)
    monkeypatch.setattr(submission_api, "flush_native", lambda: None)
    asyncio.run(submission_api.dispatch(conn, journal, record, {}))
    asyncio.run(submission_api.dispatch(conn, journal, record, {}))
    assert len(created) == len(stopped) == 1
    assert created[0]["input"] is None
    assert created[0]["metadata"]["atlas_report_action"] == expected
    assert created[0]["command"] == {"goto": "final_report_generation"}
    assert journal.get("thread", "turn")["attempts"][-1]["dispatched"]


def test_semantic_review_recovery_requires_missing_proof_and_configured_origin(journal, monkeypatch):
    record = reserve(journal)
    attempt = record["attempts"][0]
    decision = {"status": "completed", "passed": False, "rejected_source_support": [{"claim_id": 3}]}
    snapshot = SimpleNamespace(
        values={
            "active_research_id": record["research_id"], "active_turn_id": record["turn_id"],
            "research_status": "partial", "research_phase": "writing", "supervisor_status": "completed",
            "report_reviews": [decision],
        },
        next=(), config={"configurable": {"checkpoint_id": "checkpoint"}},
        metadata={"run_id": attempt["run_id"]},
    )
    tasks = [{"status": "completed"}]
    monkeypatch.setattr(submission_api, "load_report_candidate", lambda *_: "Saved draft.")
    monkeypatch.delenv("ATLAS_REPORT_SOURCE_ORIGINS", raising=False)
    assert report_review_boundary(record, attempt, snapshot, tasks) is None
    monkeypatch.setenv("ATLAS_REPORT_SOURCE_ORIGINS", "https://docs.example.com")
    assert report_review_boundary(record, attempt, snapshot, tasks)["reason"] == "add_report_evidence"
    assert report_review_boundary(record, attempt, snapshot, [{"status": "awaiting_input"}]) is None
    decision.pop("rejected_source_support")
    assert report_review_boundary(record, attempt, snapshot, tasks) is None


@pytest.mark.parametrize("issue", [
    None, "no_tasks", "awaiting_input", "receipt_unknown", "snippet", "invalid_source_range",
    "candidate_missing", "configuration_changed",
])
@pytest.mark.parametrize("failure", ["incomplete_claim_support", "json_invalid", "visible_range",
                                     "invalid_evidence_gap", "invalid_batch_support",
                                     "invalid_report_scope_support", "invalid_excerpt_support_kind",
                                     "incomplete_report_scope_review", "empty_source_passage"])
def test_partial_research_can_retry_incomplete_review_with_saved_sources(journal, monkeypatch, issue, failure):
    record = reserve(journal)
    attempt = record["attempts"][0]
    url = "https://example.com/public"
    body_field = "content" if issue == "snippet" else "raw_content"
    with capture_source_evidence() as records:
        record_source_evidence(url, {body_field: "Retrieved public text."})
    review = {
        "status": "unavailable", "error_type": "ReportReviewFormatError",
        "diagnostics": {"validation_error_types": [
            "invalid_source_range" if issue == "invalid_source_range" else failure
        ]},
    }
    if failure == "visible_range" and issue != "invalid_source_range":
        review["diagnostics"] = {
            "validation_error_types": ["invalid_source_range"], "source_count": 21,
            "source_id": 3, "start_line": 72, "end_line": 72, "visible_line_count": 71,
        }
    snapshot = SimpleNamespace(
        values={
            "active_research_id": record["research_id"], "active_turn_id": record["turn_id"],
            "research_status": "partial", "research_phase": "writing", "supervisor_status": "partial",
            "report_reviews": [review], "sources": [{"url": url}], "source_evidence": records,
            "research_errors": [{"code": "compression_failed"}],
        },
        next=(), config={"configurable": {"checkpoint_id": "checkpoint"}},
        metadata={"run_id": attempt["run_id"]},
    )
    tasks = [] if issue == "no_tasks" else [
        {"status": "completed"}, {"status": issue if issue in {"awaiting_input", "receipt_unknown"} else "failed"},
    ]
    if issue == "configuration_changed":
        snapshot.values["effective_config"] = {"models": []}

    def candidate(identity, attempt_id, saved_review):
        assert identity == submission_api.EventIdentity(
            record["thread_id"], attempt["run_id"], record["research_id"], record["turn_id"],
        )
        assert attempt_id == attempt["attempt_id"]
        assert saved_review is review
        return None if issue == "candidate_missing" else "Saved draft."

    monkeypatch.setattr(submission_api, "load_report_candidate", candidate)
    result = report_review_boundary(record, attempt, snapshot, tasks)
    if issue is None:
        assert result == {"allowed": True, "checkpoint_id": "checkpoint",
                          "node": "final_report_generation", "reason": "retry_report_review"}
    else:
        assert result is None


@pytest.mark.parametrize("failure", ["invalid_report_scope_receipt", "unknown_scope_diagnostic"])
def test_scope_receipt_identity_failure_does_not_become_model_review_recovery(journal, monkeypatch, failure):
    record = reserve(journal)
    attempt = record["attempts"][0]
    snapshot = SimpleNamespace(values={
        "active_research_id": record["research_id"], "active_turn_id": record["turn_id"],
        "research_status": "partial", "research_phase": "writing", "supervisor_status": "completed",
        "report_reviews": [{"status": "unavailable", "error_type": "ReportReviewFormatError",
                            "diagnostics": {"validation_error_types": [failure]}}],
        "source_evidence": [{"body_kind": "raw_content", "text": "Archived source."}],
        "effective_config": record["configuration"],
    }, next=(), config={"configurable": {"checkpoint_id": "checkpoint"}},
        metadata={"run_id": attempt["run_id"]})
    monkeypatch.setattr(submission_api, "load_report_candidate", lambda *_: "Saved draft.")
    assert report_review_boundary(record, attempt, snapshot, [{"status": "completed"}]) is None


def test_partial_research_can_fill_saved_excerpt_then_request_new_evidence(journal, monkeypatch):
    record = reserve(journal)
    attempt = record["attempts"][0]
    url = "https://docs.example.com/proposals/202"
    claim = "Python 3.14 的该功能处于官方支持阶段，仍为可选。"
    phase = "Phase II would make the feature officially supported but still optional."
    body = "# PEP 202\nStatus:\n:   Final\nPython-Version:\n:   3.14\nCouncil accepts PEP 202.\n" + phase
    with capture_source_evidence() as records:
        record_source_evidence(url, {"raw_content": body})
    review = {
        "status": "completed", "passed": False, "rejected_source_support": [{
            "claim_id": 1, "claim_sha256": hashlib.sha256(claim.encode()).hexdigest(),
            "evidence": [source_span(records[0], body.index(phase), phase)],
        }],
    }
    snapshot = SimpleNamespace(
        values={
            "active_research_id": record["research_id"], "active_turn_id": record["turn_id"],
            "research_status": "partial", "research_phase": "writing", "supervisor_status": "partial",
            "report_reviews": [review], "sources": [{"url": url}], "source_evidence": records,
            "research_errors": [{"code": "compression_failed"}],
        },
        next=(), config={"configurable": {"checkpoint_id": "checkpoint"}},
        metadata={"run_id": attempt["run_id"]},
    )
    tasks = [{"status": "completed"}, {"status": "failed"}]
    monkeypatch.setattr(submission_api, "load_report_candidate", lambda *_: claim)
    monkeypatch.delenv("ATLAS_REPORT_SOURCE_ORIGINS", raising=False)
    assert report_review_boundary(record, attempt, snapshot, tasks)["reason"] == "retry_report_review"
    assert len(review["rejected_source_support"][0]["evidence"]) == 1
    review["rejected_source_support"][0]["evidence"].append(source_span(records[0], 0, body))
    assert report_review_boundary(record, attempt, snapshot, tasks) is None
    monkeypatch.setenv("ATLAS_REPORT_SOURCE_ORIGINS", "https://docs.example.com")
    assert report_review_boundary(record, attempt, snapshot, tasks)["reason"] == "add_report_evidence"
    assert report_review_boundary(record, attempt, snapshot, [{"status": "pending"}]) is None


@pytest.mark.parametrize("failure", ["ReportReviewBudgetError", "ReportReviewRequestError", "ReportReviewFormatError"])
def test_interrupted_review_requires_settled_tasks_and_material_with_partial_supervisor(journal, monkeypatch, failure):
    record = reserve(journal)
    attempt = record["attempts"][0]
    review = {"status": "unavailable", "error_type": failure,
              "diagnostics": {"validation_error_types": ["incomplete_excerpt_review"]}}
    values = {
        "active_research_id": record["research_id"], "active_turn_id": record["turn_id"],
        "research_status": "partial", "research_phase": "writing", "supervisor_status": "partial",
        "report_reviews": [review], "notes": ["Verified notes"],
        "source_evidence": [{"body_kind": "raw_content", "text": "Archived source."}],
    }
    snapshot = SimpleNamespace(values=values, next=(), config={"configurable": {"checkpoint_id": "checkpoint"}},
                               metadata={"run_id": attempt["run_id"]})
    monkeypatch.setattr(submission_api, "load_report_candidate", lambda *_: "saved")
    tasks = [{"status": "failed"}, {"status": "completed"}]
    assert report_review_boundary(record, attempt, snapshot, tasks)["reason"] == "retry_report_review"
    assert report_review_boundary(record, attempt, snapshot, tasks + [{"status": "pending"}]) is None
    assert report_review_boundary(record, attempt, snapshot, tasks[:1]) is None
    values["source_evidence"] = []
    assert report_review_boundary(record, attempt, snapshot, tasks) is None


@pytest.mark.parametrize("legacy", [True, False])
@pytest.mark.parametrize("failure", ["ReportReviewBudgetError", "empty_source_passage"])
@pytest.mark.parametrize("issue", [
    None, "candidate_missing", "candidate_unfinished", "hash_changed", "configuration_changed",
    "awaiting_input", "receipt_unknown", "research_changed", "run_changed",
])
def test_review_recovery_verifies_real_candidate_and_original_boundary(journal, monkeypatch, issue, legacy, failure):
    from deep_research.event_journal import EventIdentity, EventJournal
    from deep_research.report_streaming import ReportRecorder
    from deep_research.report_review import review_record

    record = reserve(journal)
    attempt = record["attempts"][0]
    path = journal.path.parent / "reports.sqlite3"
    monkeypatch.setenv("ATLAS_REPORT_EVENT_DB", str(path))
    identity = EventIdentity(record["thread_id"], attempt["run_id"], record["research_id"], record["turn_id"])
    events = EventJournal(path)
    events.begin(identity)
    recorder = ReportRecorder(identity, attempt["attempt_id"], lambda _: None, journal=events)
    candidate = "Saved revised candidate."
    recorder.start()
    if issue != "candidate_missing":
        recorder.delta(candidate)
        if issue != "candidate_unfinished":
            recorder.emit("finished", sha256=hashlib.sha256(candidate.encode()).hexdigest())
    recorder.emit("failed")
    recorder.close()
    review = review_record(candidate, recorder.writing_attempt_id, {
        "status": "unavailable", "error_type": "ReportReviewBudgetError"
        if failure == "ReportReviewBudgetError" else "ReportReviewFormatError",
        **({"diagnostics": {"budget_kind": "total_requests", "limit": 12, "used": 12}}
           if failure == "ReportReviewBudgetError" and not legacy else {}),
        **({"diagnostics": {"validation_error_types": ["empty_source_passage"],
                             **({"source_id": 6, "start_line": 15, "end_line": 15,
                                 "source_count": 90, "visible_line_count": 34} if not legacy else {})}}
           if failure == "empty_source_passage" else {}),
    })
    if issue == "hash_changed":
        review["report_sha256"] = "0" * 64
    snapshot = SimpleNamespace(
        values={
            "active_research_id": record["research_id"], "active_turn_id": record["turn_id"],
            "research_status": "partial", "research_phase": "writing", "supervisor_status": "completed",
            "report_reviews": [review],
        },
        next=(), config={"configurable": {"checkpoint_id": "checkpoint"}},
        metadata={"run_id": attempt["run_id"]},
    )
    if issue == "configuration_changed":
        snapshot.values["effective_config"] = {"models": []}
    if issue == "research_changed":
        snapshot.values["active_research_id"] = "another-research"
    if issue == "run_changed":
        snapshot.metadata["run_id"] = str(uuid4())
    tasks = [{"status": issue if issue in {"awaiting_input", "receipt_unknown"} else "completed"}]
    result = report_review_boundary(record, attempt, snapshot, tasks)
    assert result == ({"allowed": True, "checkpoint_id": "checkpoint", "node": "final_report_generation",
                       "reason": "retry_report_review"} if issue is None else None)


def test_recovery_entry_cannot_silently_start_a_different_node(journal):
    record = reserve(journal)
    record = journal.reserve_recovery(
        record,
        str(uuid4()),
        record["attempts"][0]["run_id"],
        "checkpoint",
        "final_report_generation",
    )
    with pytest.raises(SubmissionConflict, match="checkpoint_changed"):
        journal.enter_node(
            record["attempts"][-1]["run_id"],
            record["thread_id"],
            "supervisor_subgraph",
            {
                "active_turn_id": record["turn_id"],
                "active_research_id": record["research_id"],
            },
        )


def test_message_digest_matches_native_json_representation():
    message = HumanMessage(content="Question", id="turn")
    assert state_digest({"messages": [message]}) == state_digest(
        {"messages": [message.model_dump()]}
    )


def test_report_replies_only_include_usable_tasks_and_visible_submissions(journal, monkeypatch):
    thread_id, research_id = "thread", "research"
    monkeypatch.setattr(research_tasks, "get_submission_journal", lambda: journal)
    monkeypatch.setattr(research_tasks, "get_config", lambda: {
        "configurable": {"thread_id": thread_id},
        "metadata": {"atlas_submission_version": 1},
    })
    submissions = [
        (thread_id, research_id, "original", None),
        (thread_id, research_id, "first", "B"),
        (thread_id, research_id, "unseen", "B"),
        (thread_id, research_id, "accepted", "B"),
        (thread_id, research_id, "later", "B"),
        (thread_id, research_id, "failed", "C"),
        (thread_id, research_id, "with-source", "F"),
        (thread_id, "old-research", "old", "D"),
        ("other-thread", research_id, "other", "E"),
    ]
    for thread, research, turn, task in submissions:
        journal.reserve(thread, turn, {
            "research_id": research, "text": f"content of {turn}", "task_id": task,
        })
    with journal.connection() as db:
        db.executemany(
            """INSERT INTO research_tasks(id,thread_id,research_id,topic,status,answer_turn)
               VALUES (?, ?, ?, ?, ?, ?)""",
            [
                ("A", thread_id, research_id, "A topic", "completed", None),
                ("B", thread_id, research_id, "B topic", "completed", "accepted"),
                ("C", thread_id, research_id, "C topic", "failed", "failed"),
                ("F", thread_id, research_id, "F topic", "failed", "with-source"),
                ("D", thread_id, "old-research", "D topic", "completed", "old"),
                ("E", "other-thread", research_id, "E topic", "completed", "other"),
            ],
        )
        url = "https://example.com/public"
        with capture_source_evidence() as records:
            record_source_evidence(url, {"raw_content": "Retrieved public text."})
        db.execute("UPDATE research_tasks SET result=? WHERE id='F'", (json.dumps({
            "sources": [{"url": url}], "source_evidence": records,
            "research_errors": [{"code": "compression_failed"}],
        }),))
    state = {
        "active_research_id": research_id,
        "messages": [
            HumanMessage(id=turn, content=f"content of {turn}")
            for _, _, turn, _ in submissions if turn != "unseen"
        ],
    }
    expected = [
        {"task_id": "B", "topic": "B topic", "turn_id": turn, "text": f"content of {turn}"}
        for turn in ("first", "accepted")
    ]
    assert research_tasks.report_task_replies(state) == [
        *expected, {"task_id": "F", "topic": "F topic", "turn_id": "with-source", "text": "content of with-source"},
    ]


def snapshot_fixture(journal, node="final_report_generation", phase="writing", **overrides):
    record = reserve(journal)
    state = {
        "active_research_id": record["research_id"],
        "active_turn_id": record["turn_id"],
        "research_status": "running",
        "research_phase": phase,
        "notes": ["Verified notes"],
        **overrides,
    }
    journal.enter_node(
        record["attempts"][0]["run_id"], record["thread_id"], node, state
    )
    record = journal.get(record["thread_id"], record["turn_id"])
    snapshot = SimpleNamespace(
        values=state,
        next=(node,),
        config={"configurable": {"checkpoint_id": str(uuid4())}},
        metadata={"run_id": record["attempts"][0]["run_id"]},
    )
    return record, snapshot


@pytest.mark.parametrize("node,phase", module.SAFE_NODES.items())
def test_only_matching_verified_parent_boundary_is_recoverable(journal, node, phase):
    record, snapshot = snapshot_fixture(journal, node, phase)
    assert recovery_boundary(record, snapshot)["allowed"]


@pytest.mark.parametrize("nested", [False, True])
def test_interrupted_report_command_receipt_keeps_resume_separate_from_new_report_permission(journal, monkeypatch, nested):
    record = reserve(journal)
    parent = record["attempts"][-1]
    report = "对象保留实际限定 [1]。\n\n### 来源\n[1] https://example.org/offline-report"
    sha = hashlib.sha256(report.encode()).hexdigest()
    review = {"status": "completed", "passed": False, "issues": ["仍需核对限定。"], "issue_claim_ids": [1],
              "report_sha256": sha, "writing_attempt_id": "parent-writer", "research_id": record["research_id"],
              "run_id": parent["run_id"], "turn_id": record["turn_id"]}
    version = {"version_id": sha, "report_sha256": sha, "parent_report_sha256": None,
               "research_id": record["research_id"], "run_id": parent["run_id"], "turn_id": record["turn_id"],
               "attempt_id": parent["attempt_id"], "writing_attempt_id": "parent-writer",
               "complete": True, "text": report, "review": review}
    selection = {"version": 1, "preferred_report_sha256": sha, "latest_report_sha256": sha,
                 "action_report_sha256": sha, "reason": "first_complete_report", "stop_reason": None}
    record = journal.reserve_recovery(record, "report-command", parent["run_id"], "parent-checkpoint",
                                      "final_report_generation", kind="review", report_sha256=sha)
    if nested:
        record = journal.reserve_recovery(record, "resume-command", record["attempts"][-1]["run_id"],
                                          "interrupted-checkpoint", "final_report_generation")
    current = record["attempts"][-1]
    values = {"active_research_id": record["research_id"], "active_turn_id": record["turn_id"],
              "research_status": "running", "research_phase": "writing", "notes": ["Verified notes"],
              "report_reviews": [review], "report_versions": [version], "report_selection": selection}
    with monkeypatch.context() as old_owner:
        old_owner.setattr(module, "INSTANCE_ID", "previous-instance")
        journal.enter_node(current["run_id"], record["thread_id"], "final_report_generation", values)
    record = journal.get(record["thread_id"], record["turn_id"])
    snapshot = SimpleNamespace(values=values, next=(),
                               config={"configurable": {"checkpoint_id": "interrupted-checkpoint"}},
                               metadata={"run_id": parent["run_id"]})
    run = {"thread_id": record["thread_id"], "run_id": current["run_id"], "status": "error",
           "metadata": {"atlas_research_id": record["research_id"], "atlas_turn_id": record["turn_id"]}}
    conn = SimpleNamespace(store={"threads": [{"thread_id": record["thread_id"]}], "runs": [run]})

    async def read(*_):
        return snapshot

    monkeypatch.setattr(submission_api, "get_submission_journal", lambda: journal)
    monkeypatch.setattr(submission_api, "read_snapshot", read)
    payload = asyncio.run(submission_api.receipt(conn, record))
    assert payload["status"] == "interrupted"
    assert payload["recovery"] == {"allowed": True, "checkpoint_id": "interrupted-checkpoint",
                                   "node": "final_report_generation", "reason": "model_call_may_repeat"}
    assert payload["report_versions"][0]["text"] == report
    assert payload["report_selection"]["action_report_sha256"] is None
    assert journal.get(record["thread_id"], record["turn_id"])["attempts"] == record["attempts"]
    assert conn.store["runs"] == [run]


@pytest.mark.parametrize("body_field,allowed", [("raw_content", True), ("content", False)])
def test_writing_recovery_after_compression_failure_requires_original_text(journal, body_field, allowed):
    url = "https://example.com/public"
    with capture_source_evidence() as records:
        record_source_evidence(url, {body_field: "Retrieved public text."})
    record, snapshot = snapshot_fixture(
        journal, notes=[], sources=[{"url": url}], source_evidence=records,
        research_errors=[{"code": "compression_failed"}],
    )
    assert recovery_boundary(record, snapshot)["allowed"] is allowed


@pytest.mark.parametrize(
    "code,reviews,task_status,allowed",
    [
        ("report_generation_failed", [{"passed": False}], "completed", True),
        ("report_failed", [], "completed", True),
        ("report_failed", [{"passed": False}], "completed", False),
        ("report_generation_failed", [], "awaiting_input", False),
    ],
)
def test_retry_terminal_report_generation(journal, code, reviews, task_status, allowed):
    record, snapshot = snapshot_fixture(journal)
    attempt = record["attempts"][0]
    snapshot.next = ()
    snapshot.values.update(
        research_status="partial",
        report_reviews=reviews,
        research_errors=[{"code": code, "node": "final_report_generation"}],
    )
    tasks = [{"status": task_status}]

    boundary = submission_api.report_write_boundary(record, attempt, snapshot, tasks)
    assert bool(boundary) is allowed
    if boundary:
        assert boundary["reason"] == "retry_report_generation"
        snapshot.values["notes"] = []
        assert submission_api.report_write_boundary(record, attempt, snapshot, tasks) is None


@pytest.mark.parametrize("damage", [
    None, "unknown", "waiting", "run", "turn", "candidate", "issues", "proof", "config", "published",
])
def test_rejected_candidate_can_be_revised_only_with_verified_material(journal, monkeypatch, damage):
    record, snapshot = snapshot_fixture(journal)
    attempt = record["attempts"][0]
    snapshot.next = ()
    url = "https://example.com/content"
    with capture_source_evidence() as records:
        record_source_evidence(url, {"raw_content": "An optional feature."})
    snapshot.values.update(
        research_status="partial", supervisor_status="partial",
        sources=[{"url": url}], source_evidence=[] if damage == "proof" else records,
        report_reviews=[{"status": "completed", "passed": False,
                         "issues": [] if damage == "issues" else ["Optional, not required."]}],
    )
    if damage == "run":
        snapshot.metadata["run_id"] = "different"
    if damage == "turn":
        snapshot.values["active_turn_id"] = "different"
    if damage == "config":
        record["configuration"] = {"different": True}
    if damage == "published":
        snapshot.values["final_report"] = "Published"
    tasks = [{"status": "completed"}, {
        "status": {"unknown": "receipt_unknown", "waiting": "awaiting_input"}.get(damage, "failed")
    }]
    monkeypatch.setattr(submission_api, "load_report_candidate", lambda *_: None if damage == "candidate" else "Saved")
    boundary = report_review_boundary(record, attempt, snapshot, tasks)
    assert (boundary["reason"] if boundary else None) == ("revise_report" if damage is None else None)


def test_header_only_diagnostic_offers_review_without_generation(journal, monkeypatch):
    record, snapshot = snapshot_fixture(journal)
    attempt = record["attempts"][0]
    snapshot.next = ()
    url = "https://example.com/article"
    with capture_source_evidence() as records:
        record_source_evidence(url, {"raw_content": "The tool has limits."})
    snapshot.values.update(
        research_status="partial", supervisor_status="partial", sources=[{"url": url}], source_evidence=records,
        report_reviews=[{"status": "completed", "passed": False, "issue_claim_ids": [0],
                         "issues": ["断言 1、3 缺少网页原文或已受理的用户补答支持。请使用可核对的依据改写，或删去无依据的断言并明确仍缺少的信息。"]}],
    )
    monkeypatch.setattr(submission_api, "load_report_candidate", lambda *_: "**甲。** 正文甲。\n\n**乙。** 正文乙。")
    tasks = [{"status": "completed"}, {"status": "failed"}]
    assert report_review_boundary(record, attempt, snapshot, tasks)["reason"] == "retry_report_review"
    tasks[1]["status"] = "receipt_unknown"
    assert report_review_boundary(record, attempt, snapshot, tasks) is None


@pytest.mark.parametrize("damage", ["turn", "run", "state", "next", "missing"])
def test_stale_or_incomplete_checkpoint_is_not_recoverable(journal, damage):
    record, snapshot = snapshot_fixture(journal)
    if damage == "turn":
        snapshot.values["active_turn_id"] = "other"
    elif damage == "run":
        snapshot.metadata["run_id"] = "other"
    elif damage == "state":
        snapshot.values["notes"] = ["Other notes"]
    elif damage == "next":
        snapshot.next = ("final_report_generation", "supervisor_subgraph")
    else:
        snapshot.config = None
    assert not recovery_boundary(record, snapshot)["allowed"]


def test_interrupted_research_subgraph_requires_a_new_study(journal):
    record, snapshot = snapshot_fixture(journal, "supervisor_subgraph", "research")
    assert recovery_boundary(record, snapshot) == {
        "allowed": False,
        "reason": "research_node_not_resumable",
    }


def test_nonpersistent_fixture_does_not_advertise_recovery(monkeypatch):
    monkeypatch.setenv("LANGGRAPH_DISABLE_FILE_PERSISTENCE", "true")
    assert not submissions_enabled()


def test_completed_checkpoint_is_retained_when_another_turn_is_accepted(journal):
    first = reserve(journal)
    journal.confirm_completed(first["attempts"][0]["run_id"], "completed-checkpoint")
    journal.reserve(
        first["thread_id"],
        str(uuid4()),
        {"research_id": "next", "text": "next", "expected_turn_id": first["turn_id"]},
    )
    restored = SubmissionJournal(journal.path).get(first["thread_id"], first["turn_id"])
    assert restored["attempts"][0]["completed_checkpoint"] == "completed-checkpoint"


def test_recovery_rejects_a_changed_model_configuration(journal):
    record, snapshot = snapshot_fixture(journal)
    snapshot.values["effective_config"] = {"models": [{"model": "different"}]}
    record["attempts"][0]["state_hash"] = state_digest(snapshot.values)
    assert recovery_boundary(record, snapshot) == {
        "allowed": False,
        "reason": "configuration_changed",
    }


def test_schema_migration_preserves_original_run_and_recovery_identity(journal):
    record = reserve(journal)
    with sqlite3.connect(journal.path) as db:
        db.execute("ALTER TABLE attempts DROP COLUMN completed_checkpoint")
        db.execute("PRAGMA user_version=1")
    restored = journal.get(record["thread_id"], record["turn_id"])
    assert restored["attempts"] == record["attempts"]


def test_empty_database_setting_uses_the_default_file(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ATLAS_SUBMISSION_DB", "")
    monkeypatch.setattr(module, "submissions_enabled", lambda: True)
    assert (
        module.get_submission_journal().path
        == tmp_path / ".langgraph_api/atlas-submissions.sqlite3"
    )


def test_acceptance_order_survives_a_wall_clock_adjustment(journal, monkeypatch):
    first = reserve(journal)
    monkeypatch.setattr(module.time, "time", lambda: 1)
    second_turn = str(uuid4())
    journal.reserve(
        first["thread_id"],
        second_turn,
        {"research_id": "next", "text": "next", "expected_turn_id": first["turn_id"]},
    )
    assert journal.latest(first["thread_id"])["turn_id"] == second_turn


def test_storage_version_failure_is_not_reported_as_a_definite_input_rejection(
    monkeypatch,
):
    from deep_research import submission_api
    from deep_research.atlas_api import app

    def unavailable():
        raise ValueError("Private storage diagnostic")

    monkeypatch.setattr(submission_api, "get_submission_journal", unavailable)

    async def request():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://fixture"
        ) as client:
            return await client.post(
                f"/atlas/threads/{uuid4()}/submissions/{uuid4()}", json={}
            )

    response = asyncio.run(request())
    assert response.status_code == 503
    assert response.json() == {"reason": "submission_temporarily_unavailable"}
