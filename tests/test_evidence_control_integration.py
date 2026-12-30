"""Join the public evidence fixtures to the actual graph and revision owner."""

from copy import deepcopy
import asyncio
import hashlib
from uuid import uuid4
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage

from tests.test_full_workflow import full, harness, invoke, isolated_storage, request  # noqa: F401
from tests.test_report_evidence_control import (
    FixedReviewer, FixedWriter, LOCAL_IDS, material, mixed_review, projection,  # noqa: F401
)
from deep_research import report_review
from deep_research.report_review import ReportReviewContext


@pytest.mark.parametrize("count", [0, 3, 12])
def test_r1_actual_revision_owner_uses_complete_findings_after_display_clipping(mixed_review, count):
    state, report, review, model = mixed_review
    current = projection(review, count=count)
    context = ReportReviewContext()
    context.conditions = review.get("source_conditions", [])
    state = {**state, "_report_review_context": context}
    before = dict(model.calls)
    repair = full.next_revision(state, report, current)
    assert repair is not None and 39 in repair.spans and 37 not in repair.spans
    assert set(repair.spans) <= set(LOCAL_IDS)
    assert 37 in repair.deferred_claim_ids
    assert model.calls == before


def test_s1_retained_first_review_contains_only_readonly_current_draft_advice(mixed_review, monkeypatch):
    state, report, review, model = mixed_review
    original = deepcopy(review)
    context = ReportReviewContext()
    state = {**state, "_report_review_context": context}
    monkeypatch.setattr(full, "atlas_run_config", lambda: {})
    before = context.reads, context.requests, context.drafts, context.revision_allocation
    owned = full.retain_candidate(state, report, review, "first-writer", identity={
        "report_run_id": "first-run", "report_turn_id": state["active_turn_id"],
        "report_attempt_id": "first-attempt", "thread_id": "synthetic-thread",
    })
    advice = owned["revision_advice"]
    assert advice["version"] == 1 and advice["report_sha256"] == owned["report_sha256"]
    assert advice["action"] == "revise_report" and 39 in advice["selected_claim_ids"]
    assert 37 in advice["deferred_claim_ids"] and 37 not in advice["selected_claim_ids"]
    assert len(state["report_versions"]) == 1
    assert state["report_versions"][0]["review"]["revision_advice"] == advice
    assert state["report_versions"][0]["parent_report_sha256"] is None
    assert review == original
    assert before == (context.reads, context.requests, context.drafts, context.revision_allocation)


def test_l3_s1_full_graph_delivers_first_rejected_report_without_automatic_revision(harness, monkeypatch):
    state, report = material()
    reviewer = FixedReviewer([(number, f"断言 {number} 仍需保留关键限定。") for number in LOCAL_IDS],
                             missing=(27, 35, 36, 37))
    harness.researcher.return_value.update(sources=state["sources"], source_evidence=state["source_evidence"])
    harness.writer.return_value = AIMessage(content=report)

    async def audit(_writer, current, candidate, **kwargs):
        return await report_review.review_report(reviewer, current, candidate, **kwargs)

    monkeypatch.setattr(full, "review_report", audit)
    # This delivery scenario retains all adopted pages. The separate L2
    # fixture exercises its exact-page allowlist, which excludes these pages.
    topic = state["user_requirements"].split("；允许来源", 1)[0] + "。"
    result = invoke(harness.graph.ainvoke(request(topic,
                                                state["active_research_id"], state["active_turn_id"]), harness.config))
    assert harness.writer.await_count == 1
    assert result["research_status"] == "partial" and not result.get("final_report")
    assert len(result["report_versions"]) == 1
    first = result["report_reviews"][-1]
    assert first["status"] == "completed" and first["passed"] is False
    assert len(first["verification_summary"]["verified_ids"]) == 31
    assert len(first["verification_summary"]["pending_ids"]) == 11
    assert first["revision_advice"]["report_sha256"] == first["report_sha256"]
    assert first["revision_advice"]["action"] == "revise_report", first["revision_advice"]
    assert "revision_of_report_sha256" not in first
    assert all(version["parent_report_sha256"] is None for version in result["report_versions"])


def test_s4_c2_fixed_report_survives_confirmation_manual_write_and_process_restart(harness, monkeypatch, tmp_path):
    """Exercise the actual graph, explicit action and sealed writer receipts."""
    from tests.evidence_control_fixtures import confirmed_state
    from deep_research import report_streaming as streaming, submission_journal
    from deep_research.scoping_contract import CONFIRM, Edit, Proposal, Start
    from deep_research.report_versions import public_versions
    from deep_research.usage_accounting import receipt_usage, usage_scope

    source_state, report = material()
    original_material = deepcopy(source_state)
    topic = source_state["user_requirements"].split("；允许来源", 1)[0] + "。"
    scope = Proposal.model_validate(confirmed_state()["scoping"])
    selection = {"objects": {"left": "alpha", "right": "beta-desktop"},
                 "direction_ids": [scope.directions[0].id], "custom_directions": []}
    scope.status, scope.confirmed_scope = "ready", None
    operation = Start(version=1, action="start")
    generate = AsyncMock(return_value=scope)
    monkeypatch.setattr(full.scoping_service, "accepted", lambda *_: operation)
    monkeypatch.setattr(full.scoping_service, "generate", generate)

    journal = submission_journal.SubmissionJournal(tmp_path / "accepted.sqlite3")
    thread_id = "fixed-report-thread"
    # This integration fixture restores the original strict protocol. Service
    # capability advertisement is not an accepted report-policy upgrade.
    original_configuration = full.public_model_config(include_catalog=False)
    original_configuration.pop("report_policy_version", None)
    proposal_record = journal.reserve(thread_id, scope.proposal_turn_id, {
        "research_id": source_state["active_research_id"], "text": topic, "expected_turn_id": None,
    }, configuration=original_configuration)
    proposal_attempt = proposal_record["attempts"][-1]
    record = journal.reserve(thread_id, source_state["active_turn_id"], {
        "research_id": source_state["active_research_id"], "text": CONFIRM, "expected_turn_id": scope.proposal_turn_id,
    }, configuration=original_configuration)
    parent = record["attempts"][-1]
    config = {"configurable": {"thread_id": thread_id, "run_id": proposal_attempt["run_id"]},
              "metadata": {"atlas_attempt_id": proposal_attempt["attempt_id"]}}
    monkeypatch.setattr(full, "atlas_run_config", lambda: config)
    monkeypatch.setattr(submission_journal, "atlas_run_config", lambda: config)
    monkeypatch.setattr(submission_journal, "get_submission_journal", lambda: journal)
    monkeypatch.setattr(streaming, "get_config", lambda: config)
    monkeypatch.setattr(streaming, "get_stream_writer", lambda: lambda _: None)
    harness.config = config
    journal.enter_node(proposal_attempt["run_id"], thread_id, "clarify_with_user", {
        "active_research_id": source_state["active_research_id"], "active_turn_id": scope.proposal_turn_id,
        "effective_config": proposal_record["configuration"],
    })

    proposed = invoke(harness.graph.ainvoke(request(topic, source_state["active_research_id"],
                                                   scope.proposal_turn_id), config))
    assert proposed["research_status"] == "awaiting_input"
    harness.researcher.assert_not_awaited()
    harness.writer.assert_not_awaited()
    operation = Edit(version=1, action="confirm", base_turn_id=scope.proposal_turn_id, selection=selection)
    config = {"configurable": {"thread_id": thread_id, "run_id": parent["run_id"]},
              "metadata": {"atlas_attempt_id": parent["attempt_id"]}}
    journal.enter_node(parent["run_id"], thread_id, "clarify_with_user", {
        "active_research_id": source_state["active_research_id"], "active_turn_id": source_state["active_turn_id"],
        "effective_config": record["configuration"],
    })
    reviewer = FixedReviewer([(number, f"断言 {number} 仍需保留关键限定。") for number in LOCAL_IDS],
                             missing=(27, 35, 36, 37))
    harness.researcher.return_value.update(sources=source_state["sources"], source_evidence=source_state["source_evidence"])
    harness.writer.return_value = AIMessage(content=report)
    interrupted, writes, reviewed = False, FixedWriter(), []

    async def audit(_writer, current, candidate, **kwargs):
        nonlocal interrupted
        reviewed.append(candidate)
        if candidate != report and not interrupted:
            interrupted = True
            raise asyncio.CancelledError
        return await report_review.review_report(reviewer, current, candidate, **kwargs)

    monkeypatch.setattr(full, "review_report", audit)
    initial = invoke(harness.graph.ainvoke(request(CONFIRM, source_state["active_research_id"],
                                                 source_state["active_turn_id"]), config))
    assert initial["scoping"]["status"] == "confirmed"
    assert initial["research_status"] == "partial" and harness.writer.await_count == 1
    assert len(initial["report_versions"]) == 1
    first = initial["report_reviews"][-1]
    assert len(first["verification_summary"]["verified_ids"]) == 31
    assert len(first["verification_summary"]["pending_ids"]) == 11
    assert first["revision_advice"]["action"] == "revise_report"
    assert first["run_id"] == parent["run_id"] and first["attempt_id"] == parent["attempt_id"]
    journal.enter_node(parent["run_id"], thread_id, "final_report_generation", initial)
    record = journal.get(thread_id, source_state["active_turn_id"])
    command = journal.reserve_recovery(record, "explicit-revision", parent["run_id"], "fixed-checkpoint",
                                       "final_report_generation", kind="review", report_sha256=first["report_sha256"])
    attempt = command["attempts"][-1]
    config = {"configurable": {"thread_id": thread_id, "run_id": attempt["run_id"]},
              "metadata": {"atlas_attempt_id": attempt["attempt_id"], "atlas_report_action": "revise_report"}}
    harness.writer.side_effect = writes.ainvoke
    journal.enter_node(attempt["run_id"], thread_id, "final_report_generation", initial)
    with usage_scope(initial, "final_report_generation", journal=journal, thread_id=thread_id, run_id=attempt["run_id"]):
        with pytest.raises(asyncio.CancelledError):
            invoke(full.retry_report_review(initial, thread_id, parent, attempt))
    assert harness.writer.await_count == 2 and len(writes.inputs) == 1
    selected = {row["claim_id"] for row in writes.inputs[0]["targets"]}
    assert 39 in selected and 37 not in selected and selected <= set(LOCAL_IDS)
    assert len(initial["report_versions"]) == 1 and initial["report_reviews"][-1] == first
    revised = reviewed[-1]
    assert revised != report

    # Reopen the real SQLite journal and reserve a resume of the accepted
    # command. The original command ID still owns the finished writing step.
    journal = submission_journal.SubmissionJournal(journal.path)
    command = journal.get(thread_id, source_state["active_turn_id"])
    resume_id = str(uuid4())
    resumed = journal.reserve_recovery(command, resume_id, attempt["run_id"], "fixed-checkpoint",
                                       "final_report_generation")
    assert journal.reserve_recovery(command, resume_id, attempt["run_id"], "fixed-checkpoint",
                                    "final_report_generation")["attempts"] == resumed["attempts"]
    latest = resumed["attempts"][-1]
    config = {"configurable": {"thread_id": thread_id, "run_id": latest["run_id"]},
              "metadata": {"atlas_attempt_id": latest["attempt_id"], "atlas_report_action": "revise_report"}}
    journal.enter_node(latest["run_id"], thread_id, "final_report_generation", initial)
    with usage_scope(initial, "final_report_generation", journal=journal, thread_id=thread_id, run_id=latest["run_id"]):
        restored = invoke(full.retry_report_review(initial, thread_id, parent, attempt))
    assert restored["research_status"] == "partial" and harness.writer.await_count == 2
    assert len(writes.inputs) == 1 and reviewed[-1] == revised
    versions = public_versions(restored, source_state["active_research_id"])
    assert {row["text"] for row in versions["report_versions"]} == {report, revised}
    assert versions["report_selection"]["action_report_sha256"] is None
    assert versions["report_selection"]["preferred_report_sha256"] == hashlib.sha256(report.encode()).hexdigest()
    assert any(row["parent_report_sha256"] == first["report_sha256"] for row in versions["report_versions"])
    usage = receipt_usage(journal, thread_id, source_state["active_research_id"], attempt["run_id"])
    assert usage["run_totals"]["model_requests"] == 1
    assert usage["run_totals"]["search_requests"] == 0
    assert harness.researcher.await_count == 1 and generate.await_count == 1
    assert source_state == original_material
