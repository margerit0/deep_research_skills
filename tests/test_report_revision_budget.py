"""Reserve time before writing another draft without making model or search requests."""

import asyncio
import json
import time
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage

from deep_research import report_review
from deep_research.report_repair import can_verify_revision, plan_claim_revision
from deep_research.report_review import (
    ReportReviewBudgetError, ReportReviewContext, ReportReviewFormatError, ReviewDecision, read_review_json,
)
from tests.test_report_repair import URL, edits, material, proof_for, refusal


def budget_case(*, layout="separate", marker=1, remaining=110, samples=True, count=23):
    claims = [f"第 {number} 项事实 [1]。" for number in range(1, count + 1)]
    if layout == "shared":
        body = " ".join(claims)
    elif layout == "other_shared":
        body = claims[0] + "\n\n" + " ".join(claims[1:])
    elif layout == "last_separate":
        body = " ".join(claims[:-1]) + "\n\n" + claims[-1]
    else:
        body = "\n\n".join(claims)
    draft = body + "\n### 来源\n[1] " + URL
    context = ReportReviewContext()
    context.plan(count)
    context.drafts, context.reads, context.requests = 2, (20 if count > 8 else 0), (21 if count > 8 else 0)
    context.elapsed = context.seconds - remaining
    context.conditions = []
    if samples:
        for step, seconds in (("claim_review", 20), ("excerpt_review", 30), ("consistency_review", 40)):
            context.record_step_seconds(step, seconds)
            context.record_step_seconds(step, seconds)
    state = {**material(), "_report_review_context": context}
    proof = proof_for(draft, state)[1:]
    review = refusal(draft, issues=["断言 1 缺少限定"], issue_claim_ids=[1],
                     verified_claim_support=proof,
                     review_batches=(count + 7) // 8 if count > 8 else 0, review_budget={})
    if marker is not None:
        review["claim_context_version"] = marker
    repair = plan_claim_revision(state, draft, review)
    assert repair is not None
    return state, draft, review, repair


def reservation(review):
    return review["review_budget"]["revision_reservation"]


def test_git_time_exhaustion_stops_before_another_local_write():
    state, draft, review, repair = budget_case(remaining=47.39)
    assert not can_verify_revision(state, draft, review, repair)
    assert reservation(review) == {"pending_batches": 1, "estimated_seconds": 90.0, "remaining_seconds": 47.39}
    context = state["_report_review_context"]
    assert (context.seconds, context.drafts, context.reads, context.requests) == (1008, 2, 20, 21)


@pytest.mark.parametrize("layout,allowed,pending", [("separate", True, 1), ("shared", False, 3)])
def test_modified_paragraph_neighbors_change_the_time_needed(layout, allowed, pending):
    state, draft, review, repair = budget_case(layout=layout)
    assert can_verify_revision(state, draft, review, repair) is allowed
    assert reservation(review)["pending_batches"] == pending


@pytest.mark.parametrize("mode", ["stale_anchor", "stale_hash", "missing_proof", "different_candidate"])
def test_unusable_proofs_reserve_a_full_audit(mode):
    state, draft, review, repair = budget_case()
    if mode == "missing_proof":
        review["verified_claim_support"] = []
    elif mode == "different_candidate":
        review["report_sha256"] = "a" * 64
    else:
        for item in review["verified_claim_support"]:
            if mode == "stale_anchor":
                item["evidence"][0]["quote_sha256"] = "a" * 64
            else:
                item["claim_sha256"] = "a" * 64
    assert not can_verify_revision(state, draft, review, repair)
    assert reservation(review)["pending_batches"] == 3


@pytest.mark.parametrize("marker,allowed", [(None, False), (1, True)])
def test_legacy_context_proofs_do_not_shrink_pending_work(marker, allowed):
    state, draft, review, repair = budget_case(layout="other_shared", marker=marker)
    assert can_verify_revision(state, draft, review, repair) is allowed


def test_second_revision_estimates_its_current_targets():
    state, draft, previous, earlier = budget_case(layout="last_separate")
    updated = earlier.apply(edits((1, "第 1 项事实已保留限定 [1]。")))
    # The first paragraph has just been reverified; the next edit is separate.
    current = refusal(updated, issues=["断言 23 缺少限定"], issue_claim_ids=[23],
                      verified_claim_support=proof_for(updated, state)[:-1],
                      claim_context_version=1, review_batches=3, review_budget={})
    assert can_verify_revision(state, updated, current, earlier)
    assert reservation(current)["pending_batches"] == 1


def test_complete_refusal_positions_cannot_shrink_the_next_audit_using_raw_excerpt_support():
    state, draft, review, _ = budget_case()
    review["verification_summary"] = {"version": 1, "pending_ids": list(range(1, 18)), "findings": [
        {"claim_id": number, "message": f"断言 {number} 仍需核验"} for number in range(1, 18)]}
    original_proof = list(review["verified_claim_support"])
    repair = plan_claim_revision(state, draft, review)
    assert [row["claim_id"] for row in repair.verified] == list(range(18, 24))
    assert not can_verify_revision(state, draft, review, repair)
    assert reservation(review)["pending_batches"] == 3
    assert review["verified_claim_support"] == original_proof


@pytest.mark.parametrize("joint_issue", ["Claims 1 and 8 must be corrected together", "断言 1或8 必须核对", "断言 1到8 必须核对"])
def test_unowned_positions_in_a_joint_issue_cannot_reduce_the_verification_budget(joint_issue):
    state, draft, review, _ = budget_case()
    review["issues"] = [joint_issue, "Claim 23 漏掉限定"]
    review["issue_claim_ids"] = [1, 23]
    review["verification_summary"] = {"version": 1, "pending_ids": [*range(1, 8), 23], "findings": []}
    original_proof = list(review["verified_claim_support"])
    repair = plan_claim_revision(state, draft, review)
    assert list(repair.spans) == [23] and repair.deferred_claim_ids == (1,)
    assert 8 in repair.blocked_claim_ids and 8 not in repair.spans
    assert [row["claim_id"] for row in repair.verified] == list(range(9, 23))
    assert can_verify_revision(state, draft, review, repair)
    # Eight declared pending positions plus the unowned related position need two batches.
    assert reservation(review)["pending_batches"] == 2
    assert review["verified_claim_support"] == original_proof


def test_unknown_conditions_need_time_but_saved_conditions_do_not():
    state, draft, review, repair = budget_case(remaining=100)
    context = state["_report_review_context"]
    context.conditions = None
    assert not can_verify_revision(state, draft, review, repair)
    context.previous_conditions = [{"condition_id": 1}]
    assert can_verify_revision(state, draft, review, repair)


def test_no_observed_model_step_keeps_the_previous_admission_behavior():
    state, draft, review, repair = budget_case(remaining=47.39, samples=False)
    assert can_verify_revision(state, draft, review, repair)
    assert reservation(review)["estimated_seconds"] is None


def test_time_admission_does_not_replace_request_or_draft_limits():
    state, draft, review, repair = budget_case()
    context = state["_report_review_context"]
    context.requests = context.request_limit
    assert not can_verify_revision(state, draft, review, repair)
    context.requests, context.drafts = 21, 3
    assert not can_verify_revision(state, draft, review, repair)


def test_full_rewrite_reserves_all_batches_even_with_unmodified_proof():
    state, draft, review, _ = budget_case()
    assert not can_verify_revision(state, draft, review)
    assert reservation(review)["pending_batches"] == 3


def test_sparse_step_samples_use_all_successful_steps():
    context = ReportReviewContext()
    context.record_step_seconds("claim_review", 90)
    context.record_step_seconds("excerpt_review", 30)
    assert context.estimate_review_seconds(1) == 180
    assert context.estimate_review_seconds(3) == 300


def test_small_report_keeps_the_combined_review_cost():
    context = ReportReviewContext()
    for _ in range(2):
        context.record_step_seconds("claim_review", 30)
        context.record_step_seconds("excerpt_review", 20)
    assert context.estimate_review_seconds(1, batched=False) == 50
    context.excerpts_reviewed = True
    assert context.estimate_review_seconds(1, batched=False) == 30


def test_successful_step_includes_its_format_correction_and_skips_cache_time(monkeypatch):
    clock, cache, calls = [0.0], {}, []
    monkeypatch.setattr(report_review, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    context = ReportReviewContext()

    def store(key, *value):
        if value:
            cache[key] = value[0]
        return cache.get(key)

    async def invoke(messages):
        calls.append(messages)
        clock[0] += 5 if len(calls) == 1 else 7
        payload = "invalid JSON" if len(calls) == 1 else json.dumps({"passed": False, "issues": ["Missing evidence"]})
        return AIMessage(content=payload, response_metadata={"finish_reason": "stop"})

    context.saved_step = store
    model = SimpleNamespace(ainvoke=invoke)
    asyncio.run(read_review_json(model, ReviewDecision, "Check", "Saved draft", context))
    context.save_step()
    assert context.step_seconds == {"claim_review": [12.0]}
    clock[0] += 1000
    asyncio.run(read_review_json(model, ReviewDecision, "Check", "Saved draft", context))
    context.save_step()
    assert context.step_seconds == {"claim_review": [12.0]}
    assert context.requests == len(calls) == 2


def test_failed_step_does_not_become_a_latency_sample(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(report_review, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    context = ReportReviewContext()

    async def invoke(_):
        clock[0] += 10
        return AIMessage(content="invalid JSON", response_metadata={"finish_reason": "stop"})

    with pytest.raises(ReportReviewFormatError):
        asyncio.run(read_review_json(SimpleNamespace(ainvoke=invoke), ReviewDecision, "Check", "Saved draft", context))
    assert context.requests == 3 and not context.step_seconds


def test_live_review_time_is_shared_and_writing_time_is_excluded(monkeypatch):
    clock, durations = [100.0], iter([7, 3])
    monkeypatch.setattr(report_review, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    context = ReportReviewContext()
    context.elapsed = 5
    state = {"_report_review_context": context}

    async def audit(*_):
        before = context.elapsed
        clock[0] += next(durations)
        assert context.live_elapsed() > before
        assert not context.can_review(1, seconds=context.seconds - before)
        return {"passed": True, "issues": []}

    monkeypatch.setattr(report_review, "_review_with_archive", audit)
    first = asyncio.run(report_review.review_report(None, state, "First claim."))
    assert first["review_budget"]["elapsed_seconds"] == context.elapsed == 12
    assert context.active_started is None
    clock[0] += 1000
    assert context.live_elapsed() == 12
    second = asyncio.run(report_review.review_report(None, state, "Revised claim."))
    assert second["review_budget"]["elapsed_seconds"] == context.elapsed == 15
    assert context.active_started is None


def complete_review(monkeypatch, state, draft, review, *, drafts=2, duration=1.0, cached=False):
    """Finish the real review owner around one substituted, fully parsed decision."""
    context = state["_report_review_context"]
    clock, calls = [100.0], []
    context.drafts = drafts - 1
    context.elapsed -= duration
    monkeypatch.setattr(report_review, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    payload = {"passed": review["passed"], "issues": review["issues"]}

    async def invoke(messages):
        calls.append(messages)
        clock[0] += duration
        return AIMessage(content=json.dumps(payload), response_metadata={"finish_reason": "stop"})

    async def audit(*_):
        if cached:
            clock[0] += duration
            context.saved_step = lambda _key, *values: None if values else payload
        decision, *_ = await read_review_json(SimpleNamespace(ainvoke=invoke), ReviewDecision,
                                             "Audit the saved candidate", draft, context)
        return {**review, "passed": decision.passed, "issues": decision.issues}

    monkeypatch.setattr(report_review, "_review_with_archive", audit)
    result = asyncio.run(report_review.review_report(None, state, draft))
    review["review_budget"] = result["review_budget"]
    assert context.completed_report_sha256 == review["report_sha256"]
    assert context.active_started is None
    return clock, calls


def next_revision(state, draft, review, **kwargs):
    # This module loads test environment defaults before importing the graph.
    from tests.test_full_workflow import full

    return full.next_revision(state, draft, review, **kwargs)


def test_prospective_time_check_does_not_allocate_before_plan_validation(monkeypatch):
    state, draft, review, repair = budget_case(remaining=47.39)
    _, calls = complete_review(monkeypatch, state, draft, review)
    context = state["_report_review_context"]
    before = context.reads, context.requests, context.drafts, len(calls)
    assert not can_verify_revision(state, draft, review, repair)
    assert can_verify_revision(state, draft, review, repair, prospective=True)
    assert reservation(review)["projected_seconds"] == 1800
    assert context.seconds == 1008 and context.revision_allocation is None
    assert (context.reads, context.requests, context.drafts, len(calls)) == before


def test_verified_local_write_opens_one_shared_hard_pool(monkeypatch):
    state, draft, review, _ = budget_case(remaining=47.39)
    clock, calls = complete_review(monkeypatch, state, draft, review)
    context = state["_report_review_context"]
    before = context.reads, context.requests, context.drafts, len(calls)
    repair = next_revision(state, draft, review)
    assert list(repair.spans) == [1]
    assert context.revision_allocation == {"initial_seconds": 1008, "seconds": 1800, "draft": 3}
    assert review["review_budget"]["revision_allocation"] == context.revision_allocation
    assert context.seconds == 1800 and context.elapsed == pytest.approx(960.61)
    assert (context.reads, context.requests, context.drafts, len(calls)) == before
    allocation = dict(context.revision_allocation)
    clock[0] += 1000  # Writing time cannot replenish the shared audit clock.
    assert next_revision(state, draft, review).spans == repair.spans
    assert context.revision_allocation == allocation and context.elapsed == pytest.approx(960.61)


def remaining_case(monkeypatch, *, target=2, progress=True):
    state, draft, _, _ = budget_case(remaining=47.39)
    previous = refusal(draft, issues=["断言 1 缺少限定", "断言 2 缺少限定"], issue_claim_ids=[1, 2],
                       verified_claim_support=proof_for(draft, state)[2:], claim_context_version=1)
    earlier = plan_claim_revision(state, draft, previous)
    updated = earlier.apply(edits((1, "第一项已补齐限定 [1]。"), (2, "第二项已补齐部分限定 [1]。")))
    ids = [target] if progress else [1, 2]
    review = refusal(updated, issues=[f"断言 {number} 仍缺少限定" for number in ids], issue_claim_ids=ids,
                     verified_claim_support=[row for row in proof_for(updated, state) if row["claim_id"] not in ids],
                     claim_context_version=1, review_batches=3, review_budget={})
    state["_claim_repair"] = earlier
    complete_review(monkeypatch, state, updated, review)
    return state, updated, review, previous


def test_last_revision_can_plan_before_committing_the_larger_pool(monkeypatch):
    state, draft, review, previous = remaining_case(monkeypatch)
    context = state["_report_review_context"]
    assert context.seconds == 1008
    repair = next_revision(state, draft, review, previous=previous)
    assert list(repair.spans) == [2]
    assert context.seconds == 1800 and context.revision_allocation["draft"] == 3


@pytest.mark.parametrize("mode", ["no_progress", "new_target"])
def test_invalid_remaining_plan_cannot_commit_a_prospective_pool(monkeypatch, mode):
    from tests.test_full_workflow import full

    state, draft, review, previous = remaining_case(monkeypatch, target=23 if mode == "new_target" else 2,
                                                   progress=mode != "no_progress")
    context = state["_report_review_context"]
    with pytest.raises(full.RevisionStopped) as stopped:
        next_revision(state, draft, review, previous=previous)
    assert stopped.value.reason == ("no_progress" if mode == "no_progress" else "no_safe_targets")
    assert context.seconds == 1008 and context.revision_allocation is None


@pytest.mark.parametrize("mode", ["unavailable", "tampered_hash", "approved", "bad_reference"])
def test_invalid_first_plan_cannot_allocate_a_pool(monkeypatch, mode):
    from tests.test_full_workflow import full

    state, draft, review, _ = budget_case(remaining=47.39)
    if mode == "bad_reference":
        draft = draft.replace("第 1 项事实 [1]", "第 1 项事实 [2]")
        review = refusal(draft, issues=["断言 1 引用无效"], issue_claim_ids=[1], review_budget={}, review_batches=3)
    complete_review(monkeypatch, state, draft, review)
    if mode == "unavailable":
        review["status"] = "unavailable"
    elif mode == "tampered_hash":
        review["report_sha256"] = "a" * 64
    elif mode == "approved":
        review["passed"], review["issues"] = True, []
    context = state["_report_review_context"]
    with pytest.raises(full.RevisionStopped):
        next_revision(state, draft, review)
    assert context.seconds == 1008 and context.revision_allocation is None


@pytest.mark.parametrize("count,batches,initial", [(23, 3, 1008), (30, 4, 1152)])
def test_complete_full_rewrite_reserves_all_claims_and_opens_one_pool(monkeypatch, count, batches, initial):
    state, draft, review, _ = budget_case(count=count, remaining=47.39)
    review["issues"], review["issue_claim_ids"] = ["全文篇幅及结构需要调整"], [0]
    _, calls = complete_review(monkeypatch, state, draft, review, drafts=1, duration=20)
    context = state["_report_review_context"]
    before = context.reads, context.requests, context.drafts, len(calls)
    assert plan_claim_revision(state, draft, review) is None
    assert not can_verify_revision(state, draft, review)
    assert can_verify_revision(state, draft, review, prospective=True)
    assert reservation(review)["pending_batches"] == batches
    assert reservation(review)["estimated_seconds"] == 140
    assert context.seconds == initial and context.revision_allocation is None
    assert next_revision(state, draft, review) is None  # The caller uses the bounded full writer.
    assert context.revision_allocation == {"initial_seconds": initial, "seconds": 1800, "draft": 2}
    assert (context.reads, context.requests, context.drafts, len(calls)) == before


def test_full_rewrite_cannot_allocate_when_complete_cost_exceeds_the_hard_pool(monkeypatch):
    from tests.test_full_workflow import full

    state, draft, review, _ = budget_case(remaining=47.39)
    review["issues"], review["issue_claim_ids"] = ["全文结构需要调整"], [0]
    context = state["_report_review_context"]
    context.step_seconds = {step: [200, 200] for step in ("claim_review", "excerpt_review", "consistency_review")}
    complete_review(monkeypatch, state, draft, review, drafts=1, duration=200)
    with pytest.raises(full.RevisionStopped) as stopped:
        next_revision(state, draft, review)
    assert stopped.value.reason == "review_budget"
    assert reservation(review)["pending_batches"] == 3
    assert reservation(review)["estimated_seconds"] == 1000
    assert context.seconds == 1008 and context.revision_allocation is None


@pytest.mark.parametrize("reason", ["missing_completion", "active_review", "bad_reference"])
def test_full_rewrite_requires_completed_identity_and_valid_citation_ownership(monkeypatch, reason):
    from tests.test_full_workflow import full

    state, draft, review, _ = budget_case(remaining=47.39)
    if reason == "bad_reference":
        draft = draft.replace("第 1 项事实 [1]", "第 1 项事实 [2]")
        review = refusal(draft, review_budget={}, review_batches=3)
    review["issues"], review["issue_claim_ids"] = ["全文结构需要调整"], [0]
    clock, _ = complete_review(monkeypatch, state, draft, review, drafts=1, duration=20)
    context = state["_report_review_context"]
    if reason == "missing_completion":
        context.completed_report_sha256 = None
    elif reason == "active_review":
        context.active_started = clock[0]
    with pytest.raises(full.RevisionStopped):
        next_revision(state, draft, review)
    assert context.seconds == 1008 and context.revision_allocation is None


def test_full_rewrite_cached_decision_without_cost_samples_cannot_open_a_pool(monkeypatch):
    state, draft, review, _ = budget_case(remaining=47.39, samples=False)
    review["issues"], review["issue_claim_ids"] = ["全文结构需要调整"], [0]
    complete_review(monkeypatch, state, draft, review, drafts=1, cached=True)
    assert next_revision(state, draft, review) is None
    context = state["_report_review_context"]
    assert not context.step_seconds and context.seconds == 1008 and context.revision_allocation is None


def test_full_rewrite_second_draft_uses_the_original_shared_pool(monkeypatch):
    from tests.test_full_workflow import full

    state, draft, review, _ = budget_case(remaining=47.39)
    review["issues"], review["issue_claim_ids"] = ["全文结构需要调整", "全文篇幅需要调整"], [0, 0]
    complete_review(monkeypatch, state, draft, review, drafts=1, duration=20)
    assert next_revision(state, draft, review) is None
    context = state["_report_review_context"]
    allocation = dict(context.revision_allocation)
    revised = draft.replace("第 1 项事实", "第 1 项事实保留限定")
    current = refusal(revised, issues=["全文篇幅需要调整"], issue_claim_ids=[0], review_budget={}, review_batches=3)
    context.elapsed = 1500
    complete_review(monkeypatch, state, revised, current, drafts=2, duration=20)
    with pytest.raises(full.RevisionStopped):
        next_revision(state, revised, current, previous=review)
    assert context.seconds == 1800 and context.revision_allocation == allocation
    assert "revision_reservation" not in current["review_budget"]
    complete_review(monkeypatch, state, revised, current, drafts=3, duration=20)
    with pytest.raises(full.RevisionStopped):
        next_revision(state, revised, current)
    assert context.revision_allocation == allocation


@pytest.mark.parametrize("mode", ["expired", "drafts", "reads", "requests"])
def test_all_original_limits_apply_before_time_allocation(monkeypatch, mode):
    from tests.test_full_workflow import full

    state, draft, review, _ = budget_case(remaining=47.39)
    complete_review(monkeypatch, state, draft, review)
    context = state["_report_review_context"]
    if mode == "expired":
        context.elapsed = context.seconds
    elif mode == "drafts":
        context.drafts = 3
    elif mode == "reads":
        context.reads = context.read_limit - 6
    else:
        context.requests = context.request_limit - 6
    with pytest.raises(full.RevisionStopped):
        next_revision(state, draft, review)
    assert context.seconds == 1008 and context.revision_allocation is None


def test_hard_pool_shortage_stops_the_next_write(monkeypatch):
    from tests.test_full_workflow import full

    state, draft, review, _ = budget_case()
    complete_review(monkeypatch, state, draft, review, drafts=1)
    next_revision(state, draft, review)
    context = state["_report_review_context"]
    allocation = dict(context.revision_allocation)
    context.elapsed = 1750
    complete_review(monkeypatch, state, draft, review)
    with pytest.raises(full.RevisionStopped):
        next_revision(state, draft, review)
    assert context.seconds == 1800 and context.revision_allocation == allocation


@pytest.mark.parametrize("remaining,allowed", [(30, False), (60, True)])
def test_small_reports_keep_the_original_round_time(monkeypatch, remaining, allowed):
    from tests.test_full_workflow import full

    state, draft, review, _ = budget_case(count=3, remaining=remaining)
    complete_review(monkeypatch, state, draft, review)
    context = state["_report_review_context"]
    if allowed:
        assert next_revision(state, draft, review) is not None
    else:
        with pytest.raises(full.RevisionStopped):
            next_revision(state, draft, review)
    assert context.seconds == 480 and context.revision_allocation is None
    assert (context.read_limit, context.request_limit) == (5, 12)


@pytest.mark.parametrize("count,limits", [(80, (124, 134)), (86, (136, 147)), (107, (172, 186))])
def test_long_reports_start_with_the_expanded_hard_pool(monkeypatch, count, limits):
    state, draft, review, _ = budget_case(count=count, remaining=400)
    _, calls = complete_review(monkeypatch, state, draft, review)
    context = state["_report_review_context"]
    before = context.reads, context.requests, context.drafts, len(calls)
    assert next_revision(state, draft, review) is not None
    assert context.seconds == 1800 and context.revision_allocation is None
    assert (context.read_limit, context.request_limit) == limits
    assert "revision_allocation" not in review["review_budget"]
    assert "projected_seconds" not in reservation(review)
    assert (context.reads, context.requests, context.drafts, len(calls)) == before


def test_cached_completion_does_not_open_a_new_pool(monkeypatch):
    state, draft, review, _ = budget_case(remaining=47.39, samples=False)
    _, calls = complete_review(monkeypatch, state, draft, review, cached=True)
    context = state["_report_review_context"]
    assert next_revision(state, draft, review) is not None
    assert not calls and not context.step_seconds and context.seconds == 1008
    assert context.revision_allocation is None


def test_unavailable_review_clears_the_completed_identity(monkeypatch):
    from tests.test_full_workflow import full

    state, draft, review, _ = budget_case()
    complete_review(monkeypatch, state, draft, review, drafts=1)
    context = state["_report_review_context"]
    samples = {key: list(values) for key, values in context.step_seconds.items()}

    async def unavailable(*_):
        raise ConnectionError("offline")

    monkeypatch.setattr(report_review, "_review_with_archive", unavailable)
    with pytest.raises(ConnectionError):
        asyncio.run(report_review.review_report(None, state, draft))
    assert context.completed_report_sha256 is None and context.active_started is None
    assert context.step_seconds == samples and not context.can_open_revision_budget(review["report_sha256"])
    unavailable_record = {**review, "status": "unavailable"}
    with pytest.raises(full.RevisionStopped):
        next_revision(state, draft, unavailable_record)
    assert context.seconds == 1008 and context.revision_allocation is None


def test_allocated_round_keeps_the_monkeypatched_hard_deadline(monkeypatch):
    from deep_research import review_stream

    owner = report_review._review_with_archive
    monkeypatch.setattr(review_stream, "ROUND_SECONDS", 0.2)
    state, draft, review, _ = budget_case(remaining=0.18)
    context = state["_report_review_context"]
    context.step_seconds = {step: [seconds / 1000 for seconds in values]
                            for step, values in context.step_seconds.items()}
    complete_review(monkeypatch, state, draft, review, drafts=1, duration=0.001)
    next_revision(state, draft, review)
    context = state["_report_review_context"]
    assert context.initial_seconds == pytest.approx(0.42)
    assert context.seconds == context.hard_seconds == 0.75
    allocation = dict(context.revision_allocation)
    monkeypatch.setattr(report_review, "time", time)
    monkeypatch.setattr(report_review, "_review_with_archive", owner)
    closed = []
    requests = context.requests

    async def stream(_):
        try:
            await asyncio.sleep(2)
        finally:
            closed.append(True)
        yield AIMessage(content="")

    with pytest.raises(ReportReviewBudgetError) as caught:
        asyncio.run(report_review.review_report(SimpleNamespace(astream=stream), state, draft))
    assert caught.value.diagnostics["budget_kind"] == "review_seconds"
    assert caught.value.diagnostics["limit"] == 0.75 and closed == [True, True]
    assert context.requests == requests + 2
    assert context.seconds == 0.75 and context.revision_allocation == allocation
    assert context.completed_report_sha256 is None and context.active_started is None
    assert not context.open_revision_budget(review["report_sha256"])
