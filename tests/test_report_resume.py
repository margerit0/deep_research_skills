"""Verify writer receipts and parser migration without gateway traffic."""

import asyncio
from copy import deepcopy
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage

from deep_research import report_streaming as streaming, submission_api, submission_journal
from deep_research.report_claims import CLAIM_PARSER_VERSION, legacy_report_claims, parse_claims, report_claims
from deep_research.report_repair import InvalidClaimRepair, plan_claim_revision
from deep_research.report_review import review_record
from tests.test_full_workflow import full, harness, invoke, isolated_storage, request  # noqa: F401
from tests.test_report_claims import classification_record
from tests.test_report_repair import DRAFT, FIX, UPDATED, edits, material, refusal
from tests.test_report_streaming import capture  # noqa: F401
from tests.test_submission_journal import journal, snapshot_fixture  # noqa: F401


@pytest.mark.parametrize("outcome", ["passed", "repaired", "stopped", "invalid"])
def test_legacy_renumbering_rechecks_before_any_edit(harness, monkeypatch, outcome):
    candidate = DRAFT.replace("# 权限说明", "## 2. 权限说明")
    assert legacy_report_claims(candidate)[0]["text"] == "## 2."
    assert len(report_claims(candidate)) == 2
    legacy = refusal(candidate, issues=["过期的标题诊断"], issue_claim_ids=[1])
    legacy.pop("claim_parser_version")
    original = deepcopy(legacy)
    state = {**material(), "active_research_id": "r", "active_turn_id": "t",
             "research_status": "partial", "research_phase": "writing", "supervisor_status": "completed",
             "notes": ["Saved notes"], "report_reviews": [legacy],
             "research_errors": [{"code": "report_failed", "node": "final_report_generation"}]}
    saved = {}
    monkeypatch.setattr(full, "report_review_step_store", lambda *_: (
        lambda k, v=None: saved.setdefault(k, v) if v is not None else saved.get(k)
    ))
    monkeypatch.setattr(full, "load_report_candidate", lambda *_: candidate)
    monkeypatch.setattr(full, "report_task_replies", lambda *_: [])
    updated = candidate.replace("进入目录需批准 [1]。", FIX)

    async def audit(_writer, current, report, **kwargs):
        if report == candidate:
            harness.writer.assert_not_awaited()
            if outcome == "stopped":
                context = current["_report_review_context"]
                context.reads = context.read_limit - 1
            if outcome != "passed":
                return {"passed": False, "issues": ["新证据发现条件遗漏"], "issue_claim_ids": [2]}
        else:
            assert report == updated
            assert list(current["_claim_repair"].spans) == [2]
        return {"passed": True, "issues": []}

    full.review_report.side_effect = audit
    harness.writer.return_value = AIMessage(content="{}" if outcome == "invalid" else edits((2, FIX)))
    result = invoke(full.retry_report_review(
        state, "thread", {"run_id": "old", "attempt_id": "start"}, {"run_id": "recover"},
    ))
    history = result["report_reviews"]
    assert state["report_reviews"] == [original] and history[0] == original
    assert history[1]["report_sha256"] == legacy["report_sha256"]
    assert history[1]["claim_parser_version"] == CLAIM_PARSER_VERSION
    assert history[1]["writing_attempt_id"] != legacy["writing_attempt_id"]
    assert "revision_of_report_sha256" not in history[1]
    assert harness.writer.await_count == {"repaired": 1, "invalid": 2}.get(outcome, 0)
    assert full.review_report.await_count == (2 if outcome == "repaired" else 1)
    harness.researcher.assert_not_awaited()
    if outcome in {"stopped", "invalid"}:
        assert result["research_status"] == "partial" and not result.get("final_report")
        assert len(history) == 2 and history[1]["issue_claim_ids"] == [2]
        assert ("revision_failure" in history[1]) == (outcome == "invalid")
        if outcome == "invalid":
            assert history[1]["revision_failure"]["diagnostics"] == {
                "repair_error_code": "invalid_claim_edit_format",
            }
    else:
        assert result["research_status"] == "succeeded" and not result["research_errors"]
        assert result["final_report"] == (candidate if outcome == "passed" else updated)
        if outcome == "repaired":
            assert history[2]["revision_of_report_sha256"] == history[1]["report_sha256"]
            payload = harness.writer.await_args.args[0][-1].content
            assert "新证据发现条件遗漏" in payload and "过期的标题诊断" not in payload


@pytest.mark.parametrize("mode,code", [
    ("format", "invalid_claim_edit_format"), ("targets", "claim_edit_targets_changed"),
    ("references", "claim_edit_structure_changed"), ("boundaries", "claim_boundaries_changed"),
    ("custom", "invalid_claim_repair"),
])
def test_failed_private_revision_keeps_safe_diagnostics_and_original_public_draft(
        harness, capture, monkeypatch, caplog, mode, code):
    previous = refusal()
    original = deepcopy(previous)
    state = {**material(), **capture.state, "research_status": "partial", "research_phase": "writing",
             "supervisor_status": "completed", "notes": ["Saved notes"], "report_reviews": [previous],
             "research_errors": [{"code": "report_failed", "node": "final_report_generation"}]}
    saved = {}
    monkeypatch.setattr(full, "report_review_step_store", lambda *_: (
        lambda key, value=None: saved.setdefault(key, value) if value is not None else saved.get(key)
    ))
    monkeypatch.setattr(full, "load_report_candidate", lambda *_: DRAFT)
    monkeypatch.setattr(full, "report_task_replies", lambda *_: [])
    private = "PRIVATE_JSON_AND_INPUT"
    output = {
        "format": private,
        "targets": edits((1, private + " [1]。")),
        "references": edits((2, private + " [2]。")),
        "boundaries": edits((2, private + "。第二句 [1]。")),
    }
    if mode == "custom":
        # A custom message must not enter the generic logger's provider-payload exception.
        harness.writer.side_effect = InvalidClaimRepair(
            "Raw HTTP fallback received invalid choices payload: " + private,
        )
    else:
        harness.writer.return_value = AIMessage(content=output[mode])
    result = invoke(full.retry_report_review(
        state, capture.identity.thread_id, {"run_id": "old", "attempt_id": "start"},
        {"run_id": capture.identity.run_id},
    ))
    assert result["research_status"] == "partial" and not result.get("final_report")
    assert state["report_reviews"] == [original] and result["report_reviews"][0] == original
    latest = result["report_reviews"][-1]
    assert latest["status"] == "completed" and latest["passed"] is False
    assert latest["report_sha256"] == previous["report_sha256"] and latest["issues"] == previous["issues"]
    failure = latest["revision_failure"]
    assert failure["error_type"] == "InvalidClaimRepair" and failure["diagnostics"] == {"repair_error_code": code}
    starts = [event["writing_attempt_id"] for event in capture.events if event["kind"] == "started"]
    assert len(starts) == 3 and len(set(starts)) == 3
    assert latest["writing_attempt_id"] == starts[0] and failure["writing_attempt_id"] == starts[-1]
    assert "".join(event.get("text", "") for event in capture.events) == DRAFT
    assert all(event["kind"] in {"started", "failed"} for event in capture.events
               if event["writing_attempt_id"] in starts[1:])
    assert streaming.load_report_candidate(capture.identity, capture.attempt, latest) == DRAFT
    assert capture.journal.read(capture.identity)["sealed"]
    retry = harness.writer.await_args_list[1].args[0][-1].content
    assert code in retry and private not in retry and private not in caplog.text
    assert harness.writer.await_count == 2 and not any(key.endswith(":finished") for key in saved)
    full.review_report.assert_not_awaited()
    harness.researcher.assert_not_awaited()


@pytest.mark.parametrize("path", ["automatic", "saved_review"])
def test_claim_repair_validation_failure_is_safely_recorded_as_unavailable(harness, monkeypatch, path):
    harness.researcher.return_value.update(material())
    harness.writer.return_value = AIMessage(content=DRAFT)
    full.review_report.side_effect = InvalidClaimRepair("Unverified local changes")
    if path == "automatic":
        result = invoke(harness.graph.ainvoke(request("Check conditions", "r", "t"), harness.config))
        assert harness.writer.await_count == 1
    else:
        previous = review_record(DRAFT, "old", {"status": "unavailable", "error_type": "ReportReviewRequestError"})
        state = {**material(), "active_research_id": "r", "active_turn_id": "t", "report_reviews": [previous]}
        monkeypatch.setattr(full, "report_review_step_store", lambda *_: lambda *_: None)
        monkeypatch.setattr(full, "load_report_candidate", lambda *_: DRAFT)
        monkeypatch.setattr(full, "report_task_replies", lambda *_: [])
        result = invoke(full.retry_report_review(
            state, "thread", {"run_id": "old", "attempt_id": "start"}, {"run_id": "recover"},
        ))
        harness.writer.assert_not_awaited()
        harness.researcher.assert_not_awaited()
    latest = result["report_reviews"][-1]
    assert result["research_status"] == "partial" and not result.get("final_report")
    assert latest["status"] == "unavailable" and latest["error_type"] == "InvalidClaimRepair"
    assert latest["diagnostics"] == {"repair_error_code": "unverified_local_changes"}
    full.review_report.assert_awaited_once()


@pytest.mark.parametrize("budget", [True, False])
def test_first_complete_draft_is_not_automatically_revised_even_with_budget(harness, budget):
    harness.researcher.return_value.update(material())
    harness.writer.side_effect = [AIMessage(content=DRAFT), AIMessage(content=edits((2, FIX)))]

    async def audit(_writer, state, candidate):
        if candidate == DRAFT:
            if not budget:
                context = state["_report_review_context"]
                context.requests = context.request_limit - 1
            return {"passed": False, "issues": ["权限例外缺失"], "issue_claim_ids": [2]}
        assert candidate == UPDATED
        return {"passed": True, "issues": []}

    full.review_report.side_effect = audit
    result = invoke(harness.graph.ainvoke(request("Check conditions", "r", "t"), harness.config))
    assert result["research_status"] == "partial"
    assert harness.writer.await_count == full.review_report.await_count == 1
    assert result["final_report"] == ""
    assert result["report_reviews"][0]["report_sha256"] == refusal()["report_sha256"]


@pytest.mark.parametrize("classification", ["legacy", "paragraph", "missing", "identity", "known", "ordinary"])
def test_old_markdown_scope_candidate_rechecks_before_using_stale_issues(harness, monkeypatch, classification):
    scope = ("本报告只比较地形资料与水文资料。" if classification == "legacy"
             else "本文仅依据所引地形资料作出判断。")
    candidate = (
        "# 地方资料研究\n\n" + scope + "\n\n"
        "进入目录需批准 [1]。\n\n### 来源\n[1] " + material()["sources"][0]["url"]
    )
    if classification == "ordinary":
        candidate = DRAFT
    else:
        assert parse_claims(candidate)[0].kind == "scope_candidate"
    old = refusal(candidate, issues=["旧审核的事实诊断"], issue_claim_ids=[2])
    assert old["claim_parser_version"] == CLAIM_PARSER_VERSION == 2
    if classification != "legacy":
        old.update(classification_record(candidate), scope_review_version=1)
    if classification == "paragraph":
        old["claim_locations"][0]["kind"] = "paragraph"
    elif classification == "missing":
        old.pop("claim_locations")
    elif classification == "identity":
        old["claim_locations"][0]["sha256"] = "0" * 64
    original = deepcopy(old)
    state = {**material(), "active_research_id": "r", "active_turn_id": "t",
             "research_status": "partial", "research_phase": "writing", "supervisor_status": "completed",
             "notes": ["Saved notes"], "report_reviews": [old],
             "research_errors": [{"code": "report_failed", "node": "final_report_generation"}]}
    saved = {}
    monkeypatch.setattr(full, "report_review_step_store", lambda *_: (
        lambda key, value=None: saved.setdefault(key, value) if value is not None else saved.get(key)
    ))
    monkeypatch.setattr(full, "load_report_candidate", lambda *_: candidate)
    monkeypatch.setattr(full, "report_task_replies", lambda *_: [])
    updated = candidate.replace("进入目录需批准 [1]。", FIX)
    needs_recheck = classification not in {"known", "ordinary"}

    async def audit(_writer, current, report, **kwargs):
        if needs_recheck:
            harness.writer.assert_not_awaited()
            assert report == candidate and "_claim_repair" not in current
        else:
            assert report == updated and harness.writer.await_count == 1
            assert "_claim_repair" in current
        return {"passed": True, "issues": [], "scope_review_version": 1}

    full.review_report.side_effect = audit
    harness.writer.return_value = AIMessage(content=edits((2, FIX)))
    result = invoke(full.retry_report_review(
        state, "thread", {"run_id": "old", "attempt_id": "start"}, {"run_id": "recover"},
    ))
    assert result["research_status"] == "succeeded"
    assert result["final_report"] == (candidate if needs_recheck else updated)
    assert state["report_reviews"] == [original] and result["report_reviews"][0] == original
    assert result["report_reviews"][-1]["scope_review_version"] == 1
    full.review_report.assert_awaited_once()
    assert harness.writer.await_count == int(not needs_recheck)
    harness.researcher.assert_not_awaited()


def test_failed_full_revision_preserves_owned_draft_and_review_recovery(journal, harness, monkeypatch):
    harness.researcher.return_value.update(material())
    rejected = {"passed": False, "issues": ["需补充另一个研究对象。"], "issue_claim_ids": [0]}
    full.review_report.return_value = rejected
    denied = ValueError("invalid generation")
    denied.status_code = 400
    harness.writer.side_effect = [AIMessage(content=DRAFT), denied]
    result = invoke(harness.graph.ainvoke(request("Compare subjects", "r", "t"), harness.config))
    assert result["research_status"] == "partial" and result["research_errors"][-1]["code"] == "report_failed"
    assert len(result["report_reviews"]) == 1 and result["report_reviews"][0]["issues"] == rejected["issues"]
    record, snapshot = snapshot_fixture(journal, **material())
    snapshot.next = ()
    # This exercises a genuine legacy record, before review ownership fields
    # existed. Explicit identities from the unrelated graph above must not be
    # transplanted into this acceptance; those now correctly fail closed.
    legacy_reviews = deepcopy(result["report_reviews"])
    for review in legacy_reviews:
        for key in ("research_id", "run_id", "turn_id", "attempt_id"):
            review.pop(key, None)
    # Older checkpoints used this code even though an earlier draft finished.
    snapshot.values.update(research_status="partial", supervisor_status="completed",
                           report_reviews=legacy_reviews,
                           research_errors=[{"code": "report_generation_failed", "node": "final_report_generation"}])
    args = record, record["attempts"][0], snapshot, [{"status": "completed"}]
    monkeypatch.setattr(submission_api, "load_report_candidate", lambda *_: DRAFT)
    assert submission_api.report_write_boundary(*args) is None
    assert submission_api.report_review_boundary(*args)["reason"] == "revise_report"


def test_resume_replays_latest_legacy_write_with_original_ranges_and_new_ownership(
        journal, harness, monkeypatch):
    record, snapshot = snapshot_fixture(journal, **material())
    state = snapshot.values
    thread_id = record["thread_id"]
    source = state["source_evidence"][0]
    ranges = [{k: source[k] for k in ("url", "body_sha256", "start", "end")}]
    state["_writer_ranges"] = ranges
    monkeypatch.setattr(submission_journal, "get_submission_journal", lambda: journal)
    monkeypatch.setattr(streaming, "get_stream_writer", lambda: lambda _: None)
    harness.writer.side_effect = [AIMessage(content=DRAFT), AIMessage(content=edits((2, FIX)))]
    checked = []

    def run(record, *, legacy=False):
        attempt = record["attempts"][-1]
        config = {"configurable": {"thread_id": thread_id, "run_id": attempt["run_id"]},
                  "metadata": {"atlas_attempt_id": attempt["attempt_id"]}}
        monkeypatch.setattr(streaming, "get_config", lambda: config)
        monkeypatch.setattr(submission_journal, "atlas_run_config", lambda: config)
        step = submission_journal.report_writing_step_store(state)

        async def review(candidate, writing_attempt_id):
            checked.append((candidate, writing_attempt_id))
            if candidate == DRAFT:
                assert state["_writer_ranges"] == ranges
                plan = plan_claim_revision(state, DRAFT, refusal())
                plan.bind(state)
                return plan
            assert candidate == UPDATED
            if len(checked) == 2:
                raise asyncio.CancelledError

        return invoke(streaming.stream_final_report(
            full.writer_model, [], state, review=review, writing_step=step, allow_revision=legacy,
        ))

    with pytest.raises(asyncio.CancelledError):
        run(record, legacy=True)
    assert harness.writer.await_count == 2
    state["_writer_ranges"] = []
    resumed = journal.reserve_recovery(record, str(uuid4()), record["attempts"][-1]["run_id"],
                                       "frozen", "final_report_generation")
    final = resumed["attempts"][-1]
    journal.enter_node(final["run_id"], thread_id, "final_report_generation", state)
    report, owner = run(resumed)
    assert report == UPDATED and harness.writer.await_count == 2
    assert [text for text, _ in checked] == [DRAFT, UPDATED, UPDATED]
    assert len({attempt for _, attempt in checked}) == 3
    assert owner["report_run_id"] == final["run_id"] and owner["report_attempt_id"] == final["attempt_id"]
    identity = streaming.EventIdentity(thread_id, final["run_id"], record["research_id"], record["turn_id"])
    assert streaming.load_report_candidate(
        identity, final["attempt_id"], review_record(UPDATED, checked[-1][1], {}),
    ) == UPDATED
    with pytest.raises(submission_journal.SubmissionConflict):
        submission_journal.report_writing_step_store({**state, "notes": ["changed"]})
    for changed in ({"body_sha256": "0" * 64}, {"start": -1}, {"end": source["end"] + 1}):
        with pytest.raises(submission_journal.SubmissionConflict):
            streaming.restore_writer_ranges(state, {"writer_ranges": [{**ranges[0], **changed}]})


@pytest.mark.parametrize("conflict", ["missing_initial", "hash", "parent", "targets", "requests", "ranges"])
def test_conflicting_legacy_writer_receipt_chain_never_calls_model_or_review(capture, conflict):
    import hashlib
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    first = {
        "report": DRAFT, "sha256": hashlib.sha256(DRAFT.encode()).hexdigest(), "parent_sha256": None,
        "repaired_claim_ids": [], "generated": 1, "remaining": 700, "writer_ranges": [],
    }
    second = {
        "report": UPDATED, "sha256": hashlib.sha256(UPDATED.encode()).hexdigest(),
        "parent_sha256": first["sha256"], "repaired_claim_ids": [2], "generated": 2,
        "remaining": 680, "writer_ranges": [],
    }
    receipts = {0: first, 1: second}
    if conflict == "missing_initial":
        receipts.pop(0)
    elif conflict == "hash":
        second["sha256"] = "0" * 64
    elif conflict == "parent":
        second["parent_sha256"] = "0" * 64
    elif conflict == "targets":
        second["repaired_claim_ids"] = [0]
    elif conflict == "requests":
        second["generated"] = streaming.MAX_WRITING_ATTEMPTS + 1
    else:
        second["writer_ranges"] = [{"url": "https://unowned.example/", "body_sha256": "0" * 64,
                                   "start": 0, "end": 10}]
    writer, review = AsyncMock(), AsyncMock()
    with pytest.raises(streaming.ReportGenerationError) as failed:
        invoke(streaming.stream_final_report(
            SimpleNamespace(ainvoke=writer), [], capture.state, review=review,
            writing_step=lambda index, value=None: receipts.get(index),
        ))
    assert isinstance(failed.value.__cause__, submission_journal.SubmissionConflict)
    writer.assert_not_awaited()
    review.assert_not_awaited()
    assert not any(event["kind"] == "finished" for event in capture.events)
