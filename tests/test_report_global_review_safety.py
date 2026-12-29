"""Bind global progress and revision permission to actual offline review receipts."""

import asyncio
from copy import deepcopy
import hashlib
import json
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage

from tests.test_full_workflow import full, isolated_storage  # noqa: F401
from tests.revision_architecture_fixtures import RawReviewer, fixture
from deep_research import report_review, report_streaming, submission_journal
from deep_research.event_journal import EventIdentity, EventJournal
from deep_research.report_issues import compare_issue_sets, full_blocking_count
from deep_research.report_claims import report_claims
from deep_research.report_repair import plan_claim_revision
from deep_research.report_review import ReportReviewContext, review_record
from deep_research.report_streaming import ReportRecorder
from deep_research.report_versions import keep_report_version
from deep_research.submission_journal import SubmissionJournal


class WholeOnlyGlobalReviewer(RawReviewer):
    """Return whole-report findings only to the reader that sees the whole draft."""

    async def ainvoke(self, messages):
        if "本次只核验本批" not in messages[0].content:
            return await super().ainvoke(messages)
        globals_, self.globals = self.globals, []
        try:
            return await super().ainvoke(messages)
        finally:
            self.globals = globals_


class UnlocatedFindingReviewer(RawReviewer):
    """Preserve the raw zero position as an explicitly unlocated defect."""

    async def ainvoke(self, messages):
        response = await super().ainvoke(messages)
        if "<Claims to check>" in messages[-1].content and self.globals:
            payload = json.loads(response.content)
            if self.globals[0] in payload.get("issues", []):
                payload["issue_relations"] = [{"issue_index": payload["issues"].index(self.globals[0]),
                                              "target_ids": [], "context_ids": [],
                                              "location": "uncertain", "type": "contradiction"}]
                response.content = json.dumps(payload, ensure_ascii=False)
        return response


class ReadonlyGlobalReviewer(RawReviewer):
    async def ainvoke(self, messages):
        response = await super().ainvoke(messages)
        payload = json.loads(response.content)
        relations = payload.get("issue_relations", [])
        for index, reason in enumerate(payload.get("issues", [])):
            if reason in self.globals:
                relations.append({"issue_index": index, "target_ids": [],
                                  "context_ids": [int(re.search(r"claim (\d+)", reason)[1])],
                                  "location": "global", "type": "contradiction"})
        if relations:
            payload["issue_relations"] = relations
            response.content = json.dumps(payload, ensure_ascii=False)
        return response


def reviewed(state, report, *, rows=(), globals_=(), run="old-run", model=None):
    model = model or RawReviewer(rows, globals_=globals_)
    result = asyncio.run(report_review.review_report(model, state, report))
    return {**review_record(report, "writer-" + run, {"status": "completed", **result}),
            "research_id": state["active_research_id"], "turn_id": state["active_turn_id"], "run_id": run}, model


def accepted_revision(tmp_path, monkeypatch, state, report, previous, output, model):
    """Reserve a real report action, seal its parent and invoke the actual retry node."""
    journal = SubmissionJournal(tmp_path / "accepted.sqlite3")
    events = EventJournal(tmp_path / "reports.sqlite3")
    thread = str(uuid4())
    record = journal.reserve(thread, state["active_turn_id"], {
        "research_id": state["active_research_id"], "text": "Synthetic report revision", "expected_turn_id": None,
    })
    parent = record["attempts"][-1]
    recorder = ReportRecorder(EventIdentity(thread, parent["run_id"], record["research_id"], record["turn_id"]),
                              parent["attempt_id"], lambda _: None, journal=events)
    recorder.sequence = events.begin(recorder.identity)
    recorder.start()
    recorder.delta(report)
    recorder.emit("finished", sha256=previous["report_sha256"])
    recorder.close()
    previous = deepcopy(previous)
    previous.update(writing_attempt_id=recorder.writing_attempt_id, run_id=parent["run_id"])
    record = journal.reserve_recovery(record, str(uuid4()), parent["run_id"], str(uuid4()), "final_report_generation",
                                      kind="review", report_sha256=previous["report_sha256"])
    attempt = record["attempts"][-1]
    config = {"configurable": {"thread_id": thread, "run_id": attempt["run_id"]},
              "metadata": {"atlas_attempt_id": attempt["attempt_id"], "atlas_report_action": "revise_report",
                           "atlas_report_review_retry": True}}
    monkeypatch.setenv("ATLAS_SUBMISSION_DB", str(journal.path))
    monkeypatch.setattr(report_streaming, "get_report_journal", lambda: events)
    monkeypatch.setattr(report_streaming, "get_config", lambda: config)
    monkeypatch.setattr(report_streaming, "get_stream_writer", lambda: lambda _: None)
    monkeypatch.setattr(full, "atlas_run_config", lambda: config)
    monkeypatch.setattr(submission_journal, "atlas_run_config", lambda: config)
    monkeypatch.setattr(full, "report_task_replies", lambda *_: [])
    writer = SimpleNamespace(ainvoke=(AsyncMock(side_effect=[AIMessage(content=value) for value in output])
                                     if isinstance(output, list) else AsyncMock(return_value=AIMessage(content=output))))
    monkeypatch.setattr(full, "selected_model", lambda *_: writer)

    async def audit(_writer, current, candidate, **kwargs):
        return await report_review.review_report(model, current, candidate, **kwargs)

    monkeypatch.setattr(full, "review_report", audit)
    inputs = {**state, "report_reviews": [previous], "research_status": "partial", "research_phase": "writing",
              "supervisor_status": "completed", "notes": ["Saved synthetic evidence"]}
    result = asyncio.run(full.retry_report_review(inputs, thread, parent, attempt))
    return result, writer, previous


def test_rejected_local_audit_cannot_resolve_unreviewed_global_or_upgrade_default(tmp_path, monkeypatch):
    state, report = fixture(10)
    previous, _ = reviewed(state, report, rows=[(1, "claim 1 missing a required condition.")],
                           globals_=["A global contradiction between the conclusions remains."])
    repair = plan_claim_revision(state, report, previous)
    edits = {"edits": [{"claim_id": number, "replacement": report[start:end].replace("保留", "明确保留")}
                       for number, (start, end) in repair.spans.items()]}
    model = RawReviewer([(1, "claim 1 missing a required condition.")])
    result, writer, parent = accepted_revision(tmp_path, monkeypatch, state, report, previous,
                                               json.dumps(edits, ensure_ascii=False), model)
    current = result["report_reviews"][-1]
    assert writer.ainvoke.await_count == 1
    assert model.calls == {"claim_review": 1}
    assert "whole_report_review" not in current
    assert current["verification_summary"]["pending_ids"] == [1]
    assert full_blocking_count(parent) == 2 and full_blocking_count(current) == 1
    progress = result["report_versions"][-1]["revision_progress"]
    global_id = next(row["issue_id"] for row in parent["issue_set"]["issues"] if row["location"] == "global")
    assert not progress["comparable"] and progress["resolved_issue_ids"] == []
    assert global_id in progress["unmatched_issue_ids"]
    assert result["report_selection"]["preferred_report_sha256"] == parent["report_sha256"]
    assert result["report_selection"]["reason"] == "comparison_unavailable"
    assert result["report_selection"]["stop_reason"] == "no_progress"
    assert result["research_status"] == "partial" and not result.get("final_report")


@pytest.mark.parametrize("record_kind", ["legacy", "legacy_named_zero", "unlocated"])
@pytest.mark.parametrize("local_improvement", [False, True])
def test_unreviewed_unlocated_defects_cannot_supply_progress_but_real_local_progress_remains_usable(
        tmp_path, monkeypatch, record_kind, local_improvement):
    state, report = fixture(10)
    rows = [(1, "claim 1 missing a required condition."), (2, "claim 2 missing a required condition.")]
    globals_ = ["The original claim 1 and claim 2 conclusions still contradict."] if record_kind == "legacy_named_zero" else [
        "A global contradiction between the conclusions remains."]
    reviewer = UnlocatedFindingReviewer(rows, globals_=globals_) if record_kind == "unlocated" else RawReviewer(rows, globals_=globals_)
    previous, _ = reviewed(state, report, model=reviewer)
    if record_kind.startswith("legacy"):
        previous.pop("issue_set")
        previous.pop("issue_diagnostics", None)
        assert previous["issue_claim_ids"][-1] == 0
    else:
        unlocated = next(row for row in previous["issue_set"]["issues"] if not row["target_ids"] and not row["potential_ids"])
        assert unlocated["location"] == "uncertain"
    original = deepcopy(previous)
    repair = plan_claim_revision(state, report, previous)
    edits = {"edits": [{"claim_id": number, "replacement": report[start:end].replace("保留", "明确保留")}
                       for number, (start, end) in repair.spans.items()]}
    first_output = json.dumps(edits, ensure_ascii=False)
    first_report = repair.apply(first_output)
    second_output = json.dumps({"edits": [{"claim_id": 2, "replacement": next(
        row["replacement"] for row in edits["edits"] if row["claim_id"] == 2).replace("明确保留", "明确保留相关")}]}, ensure_ascii=False)
    model = RawReviewer(rows[1:] if local_improvement else rows)
    result, writer, parent = accepted_revision(tmp_path, monkeypatch, state, report, previous,
                                               [first_output, second_output] if local_improvement else first_output, model)
    assert previous == original
    current = next(row for row in result["report_reviews"] if row["report_sha256"] == hashlib.sha256(first_report.encode()).hexdigest())
    assert "whole_report_review" not in current
    assert current["verification_summary"]["pending_ids"] == ([2] if local_improvement else [1, 2])
    assert result["report_selection"]["preferred_report_sha256"] == parent["report_sha256"]
    assert result["research_status"] == "partial" and not result.get("final_report")
    assert writer.ainvoke.await_count == (2 if local_improvement else 1)
    if local_improvement:
        assert not any(row.get("revision_failure") for row in result["report_reviews"])
        targets = json.loads(writer.ainvoke.await_args_list[1].args[0][-1].content)["targets"]
        assert [row["claim_id"] for row in targets] == [2]
    else:
        assert model.calls == {"claim_review": 1}
        assert result["report_selection"]["stop_reason"] == "no_progress"


@pytest.mark.parametrize("count,kind", [(2, "combined"), (10, "consistency")])
def test_completed_corresponding_full_review_can_resolve_global_and_keep_improved_draft(tmp_path, monkeypatch, count, kind):
    state, report = fixture(count)
    globals_ = ["全文结构需要重新组织。", "整稿还有另一个结构问题。"]
    # A small global-only refusal has no per-claim verification counts. Keep
    # the same genuinely blocked, uneditable claim in both drafts so the
    # production summary records the actual partition and all pending claims.
    rows = [(2, "claim 2 lacks a required condition.")] if count <= 8 else ()
    relations = {2: {"target_ids": [2], "context_ids": [], "location": "uncertain", "type": "condition"}}
    previous, _ = reviewed(state, report, model=WholeOnlyGlobalReviewer(rows, relations, globals_))
    revised = report.replace("\n\n### 来源", "\n\n\n### 来源")
    model = WholeOnlyGlobalReviewer(rows, relations, [globals_[1]])
    result, writer, parent = accepted_revision(tmp_path, monkeypatch, state, report, previous, revised, model)
    assert writer.ainvoke.await_count == 1
    current = result["report_reviews"][-1]
    receipt = current["whole_report_review"]
    assert receipt["kind"] == kind and receipt["complete"]
    assert receipt["report_sha256"] == hashlib.sha256(revised.encode()).hexdigest()
    assert receipt["previous_report_sha256"] == parent["report_sha256"]
    old_global_ids = {row["issue_id"] for row in parent["issue_set"]["issues"] if row["location"] == "global"}
    assert set(receipt["reviewed_global_issue_ids"]) == old_global_ids
    full_inputs = [text for text in model.inputs if "<Previous global issues>" in text]
    assert len(full_inputs) == 1 and all(issue in full_inputs[0] for issue in old_global_ids)
    assert model.calls["consistency_review"] == int(count > 8)
    progress = result["report_versions"][-1]["revision_progress"]
    assert progress["comparable"] and len(progress["resolved_issue_ids"]) == 1
    assert progress["new_issue_ids"] == progress["unmatched_issue_ids"] == []
    assert progress["blocking_after"] == progress["blocking_before"] - 1
    assert current["verification_summary"]["pending_ids"] == parent["verification_summary"]["pending_ids"]
    assert result["report_selection"]["preferred_report_sha256"] == current["report_sha256"]
    assert result["report_selection"]["reason"] == "verified_improvement"
    assert not current["passed"] and result["research_status"] == "partial"


def test_small_global_only_refusal_without_claim_counts_cannot_upgrade_default(tmp_path, monkeypatch):
    state, report = fixture(2)
    globals_ = ["全文结构需要重新组织。", "整稿还有另一个结构问题。"]
    previous, _ = reviewed(state, report, globals_=globals_)
    revised = report.replace("\n\n### 来源", "\n\n\n### 来源")
    result, writer, parent = accepted_revision(tmp_path, monkeypatch, state, report, previous, revised,
                                               RawReviewer(globals_=[globals_[1]]))
    writer.ainvoke.assert_awaited_once()
    current = result["report_reviews"][-1]
    assert current["whole_report_review"]["kind"] == "combined"
    assert full_blocking_count(parent) is full_blocking_count(current) is None
    progress = result["report_versions"][-1]["revision_progress"]
    assert progress["comparable"] and len(progress["resolved_issue_ids"]) == 1
    assert result["report_selection"]["preferred_report_sha256"] == parent["report_sha256"]
    assert result["report_selection"]["reason"] == "comparison_unavailable"


@pytest.mark.parametrize("count", [2, 10])
def test_paraphrasing_global_findings_is_not_evidence_of_resolution(count):
    state, report = fixture(count)
    previous, _ = reviewed(state, report, globals_=["A global contradiction between conclusions remains."])
    revised = report.replace("\n\n### 来源", "\n\n\n### 来源")
    current_state = {**state, "_previous_report_review": previous}
    current, _ = reviewed(current_state, revised, globals_=["The same global contradiction between conclusions is unresolved."], run="new-run")
    _, mapping = compare_issue_sets(previous, current, report, revised)
    old_id = previous["issue_set"]["issues"][0]["issue_id"]
    assert not mapping["comparable"] and mapping["resolved_ids"] == mapping["new_ids"] == []
    assert old_id in mapping["unmatched_ids"]


def test_ambiguous_global_correspondence_cannot_reuse_one_finding_or_upgrade_default():
    state, report = fixture(10)
    reasons = ["The global conclusion for claim 1 remains inconsistent.",
               "The global conclusion for claim 2 remains inconsistent."]
    previous, _ = reviewed(state, report, model=ReadonlyGlobalReviewer(
        [(1, "claim 1 missing a required condition.")], globals_=reasons))
    # These are valid whole-report findings with different read-only contexts.
    # Number-normalized reasons still cannot establish a unique correspondence.
    globals_ = [row for row in previous["issue_set"]["issues"] if row["location"] == "global"]
    assert len(globals_) == 2 and globals_[0]["issue_id"] != globals_[1]["issue_id"]
    state.update(keep_report_version(state, report, previous,
                                    {"report_run_id": "old-run", "report_turn_id": state["active_turn_id"]}))
    revised = report.replace("保留", "明确保留", 1)
    current, _ = reviewed(state, revised, model=ReadonlyGlobalReviewer(globals_=reasons[:1]), run="new-run")
    assert "whole_report_review" not in current
    _, mapping = compare_issue_sets(previous, current, report, revised, edited_ids=[1])
    assert not mapping["comparable"] and mapping["resolved_ids"] == []
    assert {row["issue_id"] for row in globals_} <= set(mapping["unmatched_ids"])
    result = keep_report_version(state, revised, current,
                                 {"report_run_id": "new-run", "report_turn_id": state["active_turn_id"]},
                                 parent_sha256=previous["report_sha256"], edited_ids=[1])
    assert result["report_selection"]["preferred_report_sha256"] == previous["report_sha256"]
    assert result["report_selection"]["reason"] == "comparison_unavailable"


@pytest.mark.parametrize("damage", ["wrong_report", "wrong_parent", "wrong_step", "not_full", "unreviewed_issue",
                                    "invalid_kind", "invalid_receipt_key", "invalid_receipt_version"])
def test_only_exact_full_report_receipt_can_prove_global_resolution(damage):
    state, report = fixture(10)
    previous, _ = reviewed(state, report, globals_=["全文结构有误。"])
    revised = report.replace("\n\n### 来源", "\n\n\n### 来源")
    current, _ = reviewed({**state, "_previous_report_review": previous}, revised, run="new-run")
    receipt = current["whole_report_review"]
    if damage == "wrong_report":
        receipt["report_sha256"] = "0" * 64
    elif damage == "wrong_parent":
        receipt["previous_report_sha256"] = "0" * 64
    elif damage == "wrong_step":
        receipt["review_receipt_key"] = "unowned-step"
    elif damage == "not_full":
        receipt["kind"] = "claim_batch"
    elif damage == "unreviewed_issue":
        receipt["reviewed_global_issue_ids"] = []
    elif damage == "invalid_kind":
        receipt["kind"] = []
    elif damage == "invalid_receipt_key":
        receipt["review_receipt_key"] = {}
    else:
        receipt["version"] = True
    _, mapping = compare_issue_sets(previous, current, report, revised)
    assert not mapping["comparable"] and mapping["resolved_ids"] == []


@pytest.mark.parametrize("damage", ["unknown_version", "incomplete", "wrong_report", "missing_row_fields",
                                    "invalid_row_positions", "invalid_row_location", "duplicate_issue_ids",
                                    "nonblocking", "resolved", "unknown_strategy", "unknown_type",
                                    "out_of_partition", "inconsistent_strategy"])
@pytest.mark.parametrize("target", ["global", "local"])
def test_unusable_issue_set_never_authorizes_writing_in_an_accepted_action(tmp_path, monkeypatch, damage, target):
    state, report = fixture(2)
    previous, _ = reviewed(state, report, globals_=["全文结构需要重新组织。"] if target == "global" else (),
                           rows=[(1, "claim 1 missing a condition.")] if target == "local" else ())
    if damage == "unknown_version":
        previous["issue_set"]["version"] = 999
    elif damage == "incomplete":
        previous["issue_set"]["complete"] = False
    elif damage == "wrong_report":
        previous["issue_set"]["report_sha256"] = "0" * 64
    elif damage == "missing_row_fields":
        previous["issue_set"]["issues"][0].pop("severity")
        previous["issue_set"]["issues"][0].pop("context_ids")
    elif damage == "invalid_row_positions":
        previous["issue_set"]["issues"][0]["context_ids"] = "invalid"
    elif damage == "invalid_row_location":
        previous["issue_set"]["issues"][0]["location"] = []
    elif damage == "duplicate_issue_ids":
        previous["issue_set"]["issues"].append(deepcopy(previous["issue_set"]["issues"][0]))
    elif damage == "nonblocking":
        previous["issue_set"]["issues"][0]["severity"] = "warning"
    elif damage == "resolved":
        previous["issue_set"]["issues"][0]["status"] = "resolved"
    elif damage == "unknown_strategy":
        previous["issue_set"]["issues"][0]["strategy"] = "future_unknown_edit"
    elif damage == "unknown_type":
        previous["issue_set"]["issues"][0]["type"] = "future_unknown_type"
    elif damage == "out_of_partition":
        previous["issue_set"]["issues"][0]["context_ids"] = [len(report_claims(report)) + 1]
    else:
        previous["issue_set"]["issues"][0]["strategy"] = "no_safe_edit"
    original = deepcopy(previous)
    model = RawReviewer()
    result, writer, _ = accepted_revision(tmp_path, monkeypatch, state, report, previous, report, model)
    writer.ainvoke.assert_not_awaited()
    assert not model.calls
    assert result["report_selection"]["stop_reason"] == "no_safe_targets"
    assert result["research_status"] == "partial" and not result.get("final_report")
    assert previous == original
    assert not full.necessary_full_revision(state, report, previous)


@pytest.mark.parametrize("damage", ["unknown_version", "incomplete"])
def test_invalid_finding_set_cannot_supply_comparison_or_a_passed_version_upgrade(damage):
    state, report = fixture(2)
    previous, _ = reviewed(state, report, globals_=["全文结构有误。"])
    state.update(keep_report_version(state, report, previous, {"report_run_id": "old-run", "report_turn_id": state["active_turn_id"]}))
    revised = report.replace("\n\n### 来源", "\n\n\n### 来源")
    current, _ = reviewed({**state, "_previous_report_review": previous}, revised, run="new-run")
    assert current["passed"]
    if damage == "unknown_version":
        current["issue_set"]["version"] = 999
    else:
        current["issue_set"]["complete"] = False
    _, mapping = compare_issue_sets(previous, current, report, revised)
    assert not mapping["comparable"] and mapping["resolved_ids"] == []
    result = keep_report_version(state, revised, current, {"report_run_id": "new-run", "report_turn_id": state["active_turn_id"]},
                                 parent_sha256=previous["report_sha256"])
    assert result["report_selection"]["preferred_report_sha256"] == previous["report_sha256"]
    assert result["report_selection"]["reason"] == "comparison_unavailable"


@pytest.mark.parametrize("damage", ["unknown_version", "incomplete"])
def test_independent_programmatic_length_check_remains_available_without_unknown_findings(tmp_path, monkeypatch, damage):
    state, report = fixture(2)
    state["user_requirements"] = "请写约100字。"
    previous, _ = reviewed(state, report, globals_=["全文结构需要秘密改写全部结论。"])
    if damage == "unknown_version":
        previous["issue_set"]["version"] = 999
    else:
        previous["issue_set"]["complete"] = False
    assert full.necessary_full_revision(state, report, previous)
    state["_report_review_context"] = ReportReviewContext()
    assert full.next_revision(state, report, previous) is None
    messages = full.targeted_revision(state, report, previous)
    feedback = json.loads(messages[-1].content[messages[-1].content.index('{'):].split("\n", 1)[0])
    assert feedback["issues"] and "秘密改写" not in "\n".join(message.content for message in messages)
    assert "80–130" in " ".join(feedback["issues"])
