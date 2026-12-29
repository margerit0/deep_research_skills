"""Exercise scoped edits without making provider or search calls."""

import asyncio
from copy import deepcopy
import hashlib
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from langchain_core.messages import AIMessage, AIMessageChunk
import pytest

from deep_research.report_repair import (
    InvalidClaimRepair, has_revision_progress, plan_claim_revision, plan_remaining_revision,
)
from deep_research.report_review import (
    ReportReviewContext, ReportReviewFormatError, report_claims, review_record, review_report,
)
from deep_research.report_streaming import stream_final_report
from deep_research.report_scope import missing_ids
from deep_research.source_evidence import capture_source_evidence, record_source_evidence
from tests.test_report_review_support import excerpt_checks, passage, selection_payload
from tests.test_report_claims import classification_record
from tests.test_report_streaming import capture  # noqa: F401

URL = "https://example.org/permissions"
DRAFT = "# 权限说明\n\n第一项有依据 [1]。\n\n- 进入目录需批准 [1]。\n\n### 来源\n[1] " + URL
FIX = "通常需批准，仅特殊模式例外 [1]。"
UPDATED = DRAFT.replace("进入目录需批准 [1]。", FIX)


def material():
    with capture_source_evidence() as records:
        record_source_evidence(URL, {"raw_content": "First finding.\nApproval is required.\nOnly special mode skips it."})
        record_source_evidence("https://example.org/z-other", {"raw_content": "UNRELATED_PAGE"})
    return {"sources": [{"url": row["url"]} for row in records], "source_evidence": records}


def refusal(candidate=DRAFT, **updates):
    return review_record(candidate, "original", {
        "status": "completed", "passed": False, "issues": ["Claim 2 漏掉权限例外"],
        "warnings": ["Don't change claim 1"], "suggestions": ["More history"], **updates,
    })


def edits(*items):
    return json.dumps({"edits": [{"claim_id": n, "replacement": text} for n, text in items]}, ensure_ascii=False)


def test_legacy_issue_selects_one_claim_and_preserves_unicode_spacing_and_references():
    state = material()
    plan = plan_claim_revision(state, DRAFT, refusal())
    assert list(plan.spans) == [2]
    request = plan.messages[-1].content
    assert "Only special mode" in request and "进入目录需批准" in request
    for excluded in ("第一项有依据", "UNRELATED_PAGE", "More history", "Don't change claim 1"):
        assert excluded not in request
    assert plan.apply(edits((2, FIX))) == UPDATED
    with pytest.raises(InvalidClaimRepair) as failure:
        plan.validate(UPDATED.replace("第一项", "其他"))
    assert failure.value.diagnostics == {"repair_error_code": "unverified_local_changes"}
    with pytest.raises(InvalidClaimRepair) as failure:
        plan.validate(UPDATED + " extra")
    assert failure.value.diagnostics == {"repair_error_code": "unverified_changes_after_final_target"}


def test_structured_targets_are_bound_by_position_even_for_duplicate_text():
    draft = "相同 [1]。 相同 [1]。 不变 [1]。 末条 [1]。\n### 来源\n[1] " + URL
    plan = plan_claim_revision(material(), draft, refusal(draft, issues=["范围", "时间", "条件"],
                                                          issue_claim_ids=[2, 4, 2]))
    assert list(plan.spans) == [2, 4]
    assert plan.apply(edits((4, "已修正 [1]。"), (2, FIX))) == (
        "相同 [1]。 " + FIX + " 不变 [1]。 已修正 [1]。\n### 来源\n[1] " + URL
    )


@pytest.mark.parametrize("extended", [False, True])
@pytest.mark.parametrize("cited", [False, True])
def test_mixed_missing_diagnostic_cannot_send_an_uncited_fact_to_local_repair(extended, cited):
    fact = "进入目录需批准 [1]。" if cited else "进入目录需批准。"
    draft = "第一项有依据 [1]。\n\n" + fact + "\n\n### 来源\n[1] " + URL
    diagnostic = "断言 2 缺少网页原文或已受理的用户补答支持。"
    if extended:
        diagnostic += "请使用可核对的依据改写，或删去无依据的断言并明确仍缺少的信息。"
    prior = refusal(draft, issues=["Claim 1 第一项漏掉限定", diagnostic], issue_claim_ids=[1, 2])
    assert missing_ids(prior) == []
    plan = plan_claim_revision(material(), draft, prior)
    if cited:
        assert plan is not None and list(plan.spans) == [1, 2]
        assert [target["issues"] for target in json.loads(plan.messages[-1].content)["targets"]] == [
            [prior["issues"][0]], [diagnostic],
        ]
    else:
        assert list(plan.spans) == [1]
        assert plan.deferred_claim_ids == (2,) and plan.deferred_issue_indexes == (1,)
        assert [target["issues"] for target in json.loads(plan.messages[-1].content)["targets"]] == [[prior["issues"][0]]]
        before = deepcopy(prior)
        revised = plan.apply(edits((1, "第一项已补齐限定 [1]。")))
        assert fact in revised and prior == before
        with pytest.raises(InvalidClaimRepair):
            plan.apply(edits((1, "第一项已补齐限定 [1]。"), (2, "擅自补证 [1]。")))
    assert plan_claim_revision(material(), draft, {**prior, "issue_claim_ids": [1, 1]}) is None


@pytest.mark.parametrize("diagnostic", [
    "断言 2 缺少网页证据或已受理的用户补答支持。",
    "断言 2 建议补充一句说明。",
])
def test_approximate_or_unknown_mixed_diagnostics_keep_the_existing_local_boundary(diagnostic):
    draft = "第一项有依据 [1]。\n\n进入目录需批准。\n\n### 来源\n[1] " + URL
    prior = refusal(draft, issues=["Claim 1 第一项漏掉限定", diagnostic], issue_claim_ids=[1, 2])
    assert missing_ids({"passed": False, "issues": [diagnostic]}) == []
    plan = plan_claim_revision(material(), draft, prior)
    assert plan is not None and list(plan.spans) == [1, 2]


def proof_for(draft, state):
    source = state["source_evidence"][0]
    anchor = {k: source[k] for k in ("url", "body_sha256", "start", "end")}
    anchor["quote_sha256"] = hashlib.sha256(source["text"].encode()).hexdigest()
    return [{"claim_id": row["claim_id"], "claim_sha256": hashlib.sha256(row["text"].encode()).hexdigest(),
             "evidence": [anchor]} for row in report_claims(draft)]


@pytest.mark.parametrize("old_kind", [None, "paragraph", "scope_candidate"])
def test_only_new_scope_candidates_lose_their_old_factual_proof(old_kind):
    state = material()
    draft = ("本文仅依据所引地形资料作出判断。\n\n第一项有依据 [1]。\n\n"
             "进入目录需批准 [1]。\n\n### 来源\n[1] " + URL)
    prior = refusal(draft, issues=["Claim 3 漏掉权限例外"], issue_claim_ids=[3],
                    scope_review_version=1, verified_claim_support=proof_for(draft, state),
                    claim_context_version=1)
    if old_kind:
        prior.update(classification_record(draft))
        prior["claim_locations"][0]["kind"] = old_kind
    plan = plan_claim_revision(state, draft, prior)
    expected = [1, 2] if old_kind == "scope_candidate" else [2]
    assert [row["claim_id"] for row in plan.verified] == expected
    assert list(plan.spans) == [3]
    updated = plan.apply(edits((3, FIX)))
    reusable = plan.reusable(updated, report_claims(updated), {"sources": state["source_evidence"]})
    assert list(reusable) == ([1, 2] if old_kind == "scope_candidate" else [2])
    assert prior["verified_claim_support"] == proof_for(draft, state)


@pytest.mark.parametrize("context_version", [None, 1])
def test_located_premise_and_conclusion_are_edited_together_without_editing_context(context_version):
    state = material()
    draft = ("第一项是无条件要求 [1]。 因此前提可直接使用 [1]。 相邻事实保持原话 [1]。\n\n"
             "独立段有依据 [1]。\n### 来源\n[1] " + URL)
    prior = refusal(draft, issues=["断言 1 前提遗漏例外", "断言 2 结论依赖错误前提"],
                    issue_claim_ids=[1, 2], verified_claim_support=proof_for(draft, state))
    if context_version:
        prior["claim_context_version"] = context_version
    plan = plan_claim_revision(state, draft, prior)
    assert list(plan.spans) == [1, 2]
    targets = json.loads(plan.messages[-1].content)["targets"]
    assert [row["claim_id"] for row in targets] == [1, 2]
    assert [row["claim_id"] for row in targets[0]["context"]] == [2, 3]
    assert [row["claim_id"] for row in targets[1]["context"]] == [1, 3]
    assert all("evidence" not in row for target in targets for row in target["context"])
    assert [row["claim_id"] for row in plan.verified] == ([3, 4] if context_version else [4])
    updated = plan.apply(edits((1, "第一项通常要求，特殊模式例外 [1]。"),
                               (2, "仅在此前提满足时可直接使用 [1]。")))
    assert "相邻事实保持原话 [1]。\n\n独立段有依据 [1]。" in updated
    # The unchanged conclusion's paragraph meaning changed. Its old proof is
    # not reused, while a separate paragraph keeps its independent proof.
    assert list(plan.reusable(updated, report_claims(updated), {"sources": state["source_evidence"]})) == [4]
    with pytest.raises(InvalidClaimRepair):
        plan.apply(edits((1, "第一项通常要求，特殊模式例外 [1]。"),
                         (2, "仅在此前提满足时可直接使用 [1]。"), (3, "擅自修改相邻事实 [1]。")))


def test_earlier_local_edit_does_not_invalidate_later_paragraph_context_by_offsets():
    state = material()
    draft = "进入目录需批准 [1]。\n\n第一项有依据 [1]。 同段另一项有依据 [1]。\n### 来源\n[1] " + URL
    prior = refusal(draft, issues=["断言 1 权限例外缺失"], issue_claim_ids=[1],
                    verified_claim_support=proof_for(draft, state), claim_context_version=1)
    plan = plan_claim_revision(state, draft, prior)
    updated = plan.apply(edits((1, FIX)))
    assert list(plan.reusable(updated, report_claims(updated), {"sources": state["source_evidence"]})) == [2, 3]


@pytest.mark.parametrize("mode", ["valid", "other_paragraph", "old_context", "no_proof", "stale_anchor"])
def test_last_revision_can_fix_unchanged_sibling_rejected_after_context_edit(mode):
    state = {**material(), "_report_review_context": ReportReviewContext()}
    separator = "\n\n" if mode == "other_paragraph" else " "
    draft = ("原句有一个遗漏 [1]。" + separator + "这里保留一个错误前提 [1]。" + separator + "第三项遗漏 [1]。\n\n"
             "独立第四项遗漏 [1]。\n### 来源\n[1] " + URL)
    previous = refusal(draft, issues=["断言 1 需改", "断言 3 需改", "断言 4 需改"], issue_claim_ids=[1, 3, 4],
                       claim_context_version=1, verified_claim_support=proof_for(draft, state))
    if mode == "old_context":
        previous.pop("claim_context_version")
    if mode == "no_proof":
        previous["verified_claim_support"] = []
    if mode == "stale_anchor":
        previous["verified_claim_support"][1]["evidence"][0]["quote_sha256"] = "b" * 64
    repair = plan_claim_revision(state, draft, previous)
    updated = repair.apply(edits((1, "原句已经补齐限定 [1]。"), (3, "第三项已修正 [1]。"),
                                 (4, "第四项已修正 [1]。")))
    review = refusal(updated, issues=["断言 2 与修改后前提冲突", "断言 4 仍有遗漏"], issue_claim_ids=[2, 4])
    plan = plan_remaining_revision(state, updated, review, previous, repair)
    assert (list(plan.spans) if plan else None) == ([2, 4] if mode == "valid" else [4])
    if plan:
        requested = [(2, "错误前提已按原文收窄 [1]。"), (4, "第四项全部修正 [1]。")] if mode == "valid" else [(4, "第四项全部修正 [1]。")]
        assert list(plan.apply(edits(*requested)))
        if mode != "valid":
            assert plan.deferred_claim_ids == (2,)
    review["issue_claim_ids"][0] = 0
    assert plan_remaining_revision(state, updated, review, previous, repair) is None


@pytest.mark.parametrize("new_premise_verified", [False, True, "fresh", "stale_hash", "stale_anchor"])
def test_last_revision_can_fix_a_newly_located_consistency_premise_only_after_progress(new_premise_verified):
    state = {**material(), "_report_review_context": ReportReviewContext()}
    draft = "前提有误 [1]。 第一问题 [1]。 第二问题 [1]。 第三问题 [1]。\n### 来源\n[1] " + URL
    previous = refusal(draft, issues=["断言 2 第一问题", "断言 3 第二问题", "断言 4 第三问题"],
                       issue_claim_ids=[2, 3, 4])
    repair = plan_claim_revision(state, draft, previous)
    updated = repair.apply(edits((2, "第一问题已局部修正 [1]。"), (3, "第二问题已修正 [1]。"),
                                 (4, "第三问题已修正 [1]。")))
    remaining = refusal(updated, issues=["断言 1 与结论的前提冲突", "断言 2 结论与前提冲突"],
                        issue_claim_ids=[1, 2], rejection_step="consistency_review",
                        reused_claim_ids=[1] if new_premise_verified is True else [])
    if new_premise_verified in {"fresh", "stale_hash", "stale_anchor"}:
        row = proof_for(updated, state)[0]
        if new_premise_verified == "stale_hash":
            row["claim_sha256"] = "a" * 64
        if new_premise_verified == "stale_anchor":
            row["evidence"][0]["quote_sha256"] = "b" * 64
        remaining["verified_claim_support"] = [row]
    plan = plan_remaining_revision(state, updated, remaining, previous, repair)
    assert (list(plan.spans) if plan else None) == ([1, 2] if new_premise_verified in {True, "fresh"} else None)
    unchanged = {**remaining, "issues": previous["issues"], "issue_claim_ids": previous["issue_claim_ids"]}
    assert plan_remaining_revision(state, updated, unchanged, previous, repair) is None


@pytest.mark.parametrize("change", [
    {"issues": ["断言 2、3 有误"]}, {"issues": ["Claim 1 and 2"]}, {"issues": ["Claim 1–2"]},
    {"issues": ["Source 2 line 3"]}, {"issues": ["Claim 20 invalid"]},
    {"issue_claim_ids": [0]}, {"issue_claim_ids": [1]},
    {"issue_claim_ids": [2, 2]}, {"report_sha256": "a" * 64}, {"passed": True},
    {"status": "unavailable"}, {"supplemental_correction": {"claim_id": 2}},
])
def test_ambiguous_or_unowned_edits_are_not_applied(change):
    assert plan_claim_revision(material(), DRAFT, {**refusal(), **change}) is None


@pytest.mark.parametrize("structured", [False, True])
def test_unlocated_problem_is_retained_while_an_independent_local_problem_is_repaired(structured):
    prior = refusal(issues=["Claim 2 invalid", "缺少核心问题"],
                    **({"issue_claim_ids": [2, 0]} if structured else {}))
    original = deepcopy(prior)
    plan = plan_claim_revision(material(), DRAFT, prior)
    assert list(plan.spans) == [2] and plan.deferred_issue_indexes == (1,)
    assert plan.apply(edits((2, FIX))) == UPDATED
    assert prior == original


@pytest.mark.parametrize("extended", [False, True])
def test_all_uncited_missing_facts_keep_the_existing_full_revision_boundary(extended):
    draft = "第一项缺少依据。\n\n第二项缺少依据。"
    issues = [f"断言 {number} 缺少网页原文或已受理的用户补答支持。" for number in (1, 2)]
    if extended:
        issues = [issue + "请使用可核对的依据改写，或删去无依据的断言并明确仍缺少的信息。" for issue in issues]
    assert plan_claim_revision(material(), draft, refusal(draft, issues=issues, issue_claim_ids=[1, 2])) is None


@pytest.mark.parametrize("failure", ["unknown_reference", "unavailable_source", "structure"])
def test_one_unusable_target_does_not_discard_an_independent_supported_target(failure):
    if failure == "structure":
        draft = "```text\n第二项默认无需批准\n```\n\n第一项有依据 [1]。\n\n### 来源\n[1] " + URL
        ids, selected, deferred = [1, 2], [2], (1,)
    else:
        draft = "第一项有依据 [1]。\n\n第二项需修正 [2]。\n\n### 来源\n[1] " + URL
        if failure == "unavailable_source":
            draft += "\n[2] https://example.org/unavailable"
        ids, selected, deferred = [1, 2], [1], (2,)
    prior = refusal(draft, issues=["第一处有误", "第二处有误"], issue_claim_ids=ids)
    plan = plan_claim_revision(material(), draft, prior)
    assert list(plan.spans) == selected and plan.deferred_claim_ids == deferred
    revised = plan.apply(edits((selected[0], "第一项已保留限定 [1]。")))
    untouched = report_claims(draft)[deferred[0] - 1]["text"]
    assert untouched in revised


@pytest.mark.parametrize("joint", ["same_issue", "explicit_list", "paragraph_dependency"])
def test_uncited_premise_defers_the_whole_joint_group_but_not_an_independent_problem(joint):
    draft = "错误前提缺少依据。 因此前提可直接使用 [1]。\n\n独立事实需限定 [1]。\n### 来源\n[1] " + URL
    missing = "断言 1 缺少网页原文或已受理的用户补答支持。"
    shared = "断言 1、2 的前提与结论不一致。" if joint == "explicit_list" else "前提与结论需要同时修正。"
    if joint == "paragraph_dependency":
        issues, ids = [missing, "断言 2 结论依赖错误前提", "断言 3 缺少限定"], [1, 2, 3]
    else:
        issues, ids = [shared, shared, missing, "断言 3 缺少限定"], [1, 2, 1, 3]
    prior = refusal(draft, issues=issues, issue_claim_ids=ids)
    plan = plan_claim_revision(material(), draft, prior)
    assert list(plan.spans) == [3] and plan.deferred_claim_ids == (1, 2)
    revised = plan.apply(edits((3, "独立事实已补齐限定 [1]。")))
    assert draft.split("\n\n")[0] == revised.split("\n\n")[0]


def test_an_opinions_explicit_citations_must_be_visible_even_when_the_original_fragment_is_uncited():
    draft = "片段自身缺少引用。\n\n独立事实需限定 [1]。\n### 来源\n[1] " + URL
    draft += "\n[2] https://example.org/unavailable"
    prior = refusal(draft, issues=["断言 1 的引用 [2] 不在可见原文中", "断言 2 缺少限定"], issue_claim_ids=[1, 2])
    plan = plan_claim_revision(material(), draft, prior)
    assert list(plan.spans) == [2] and plan.deferred_claim_ids == (1,)


def partial_remaining_case():
    state = {**material(), "_report_review_context": ReportReviewContext()}
    draft = "第一项有误 [1]。\n\n第二项有误 [1]。\n\n第三项缺少依据。\n### 来源\n[1] " + URL
    missing = "断言 3 缺少网页原文或已受理的用户补答支持。"
    previous = refusal(draft, issues=["断言 1 缺少限定", "断言 2 缺少限定", missing], issue_claim_ids=[1, 2, 3])
    repair = plan_claim_revision(state, draft, previous)
    updated = repair.apply(edits((1, "第一项已补齐限定 [1]。"), (2, "第二项已补齐部分限定 [1]。")))
    return state, updated, previous, repair, missing


def test_remaining_local_revision_preserves_a_deferred_fact_after_real_review_progress():
    state, updated, previous, repair, missing = partial_remaining_case()
    current = refusal(updated, issues=["断言 2 仍缺少限定", missing], issue_claim_ids=[2, 3])
    remaining = plan_remaining_revision(state, updated, current, previous, repair)
    assert list(remaining.spans) == [2] and remaining.deferred_claim_ids == (3,)
    assert "第三项缺少依据。" in remaining.apply(edits((2, "第二项已补齐全部限定 [1]。")))


def test_filtering_current_targets_cannot_create_progress_in_the_complete_review():
    state, updated, previous, repair, missing = partial_remaining_case()
    current = refusal(updated, issues=["断言 2 仍缺少限定", missing], issue_claim_ids=[2, 3],
                      verification_summary={"version": 1, "pending_ids": [1, 2, 3], "findings": [
                          {"claim_id": 1, "message": "断言 1 仍缺少限定"},
                          {"claim_id": 2, "message": "断言 2 仍缺少限定"}, {"claim_id": 3, "message": missing}]})
    assert list(plan_claim_revision(state, updated, current).spans) == [2]
    assert plan_remaining_revision(state, updated, current, previous, repair) is None


def test_findings_beyond_the_twelve_detail_limit_prevent_false_second_revision_progress():
    state = {**material(), "_report_review_context": ReportReviewContext()}
    draft = "\n\n".join(f"第 {number} 项有误 [1]。" for number in range(1, 14)) + "\n### 来源\n[1] " + URL
    previous = refusal(draft, issues=[f"断言 {number} 缺少限定" for number in range(1, 13)],
                       issue_claim_ids=list(range(1, 13)), verification_summary={
                           "version": 1, "pending_ids": list(range(1, 14)), "findings": [
                               {"claim_id": number, "message": f"断言 {number} 缺少限定"} for number in range(1, 14)]})
    repair = plan_claim_revision(state, draft, previous)
    updated = repair.apply(edits(*[(number, f"第 {number} 项已部分修正 [1]。") for number in range(1, 13)]))
    current = refusal(updated, issues=[f"断言 {number} 仍缺少限定" for number in range(2, 13)],
                      issue_claim_ids=list(range(2, 13)), verification_summary={
                          "version": 1, "pending_ids": list(range(1, 14)), "findings": [
                              {"claim_id": number, "message": f"断言 {number} 仍缺少限定"} for number in range(1, 14)]})
    assert set(plan_claim_revision(state, updated, current).spans) < set(repair.spans)
    assert plan_remaining_revision(state, updated, current, previous, repair) is None
    assert report_claims(draft)[12]["text"] == report_claims(updated)[12]["text"]


@pytest.mark.parametrize("description", ["Claims 1 and 2 must be corrected together", "断言 1–2 必须同时修正", "Claim 1 or 2 is wrong"])
def test_unowned_joint_or_ambiguous_targets_are_deferred_as_a_group(description):
    draft = "第一项有误 [1]。\n\n第二项有误 [1]。\n\n第三项有误 [1]。\n### 来源\n[1] " + URL
    prior = refusal(draft, issues=[description, "第三项需要限定"], issue_claim_ids=[1, 3])
    plan = plan_claim_revision(material(), draft, prior)
    assert list(plan.spans) == [3] and plan.deferred_claim_ids == (1,)


@pytest.mark.parametrize("description", ["Claims 1 and 2 must be corrected together", "断言 1或2 必须核对", "断言 1到2 必须核对"])
def test_an_explicit_joint_defect_cannot_reuse_an_unowned_related_fact(description):
    state = material()
    draft = "第一项有误 [1]。\n\n第二项有误 [1]。\n\n第三项有误 [1]。\n### 来源\n[1] " + URL
    prior = refusal(draft, issues=[description, "Claim 3 漏掉限定"],
                    issue_claim_ids=[1, 3], verified_claim_support=proof_for(draft, state), claim_context_version=1)
    original = deepcopy(prior)
    plan = plan_claim_revision(state, draft, prior)
    assert list(plan.spans) == [3] and plan.deferred_claim_ids == (1,)
    assert plan.blocked_claim_ids == (1, 2, 3) and not plan.verified
    # Blocking an unowned position is not permission to edit it.
    assert 2 not in plan.spans
    plan.verified.append(prior["verified_claim_support"][1])
    updated = plan.apply(edits((3, "第三项已补齐限定 [1]。")))
    assert not plan.reusable(updated, report_claims(updated), {"sources": state["source_evidence"]})
    assert prior == original


@pytest.mark.parametrize("description", [
    "断言 1–2 必须同时修正", "Claims 1 to 2 must be corrected together", "Claim 1 or 2 is wrong",
    "断言 1或2 必须核对", "断言 1到2 必须核对",
])
def test_ambiguous_joint_defects_also_defer_other_owned_possible_positions(description):
    draft = "第一项有误 [1]。\n\n第二项有误 [1]。\n\n第三项有误 [1]。\n### 来源\n[1] " + URL
    prior = refusal(draft, issues=[description, "Claim 2 漏掉限定", "Claim 3 漏掉限定"], issue_claim_ids=[1, 2, 3])
    plan = plan_claim_revision(material(), draft, prior)
    assert list(plan.spans) == [3] and plan.deferred_claim_ids == (1, 2)
    updated = plan.apply(edits((3, "第三项已补齐限定 [1]。")))
    assert "第一项有误 [1]。\n\n第二项有误 [1]。" in updated


def test_ambiguous_range_blocks_unowned_proofs_without_adding_edit_positions():
    state = material()
    draft = "\n\n".join(f"第 {number} 项有误 [1]。" for number in range(1, 5)) + "\n### 来源\n[1] " + URL
    prior = refusal(draft, issues=["Claims 1 to 3 must be corrected together", "Claim 3 漏掉限定", "Claim 4 漏掉限定"],
                    issue_claim_ids=[1, 3, 4], verified_claim_support=proof_for(draft, state), claim_context_version=1)
    plan = plan_claim_revision(state, draft, prior)
    assert list(plan.spans) == [4] and plan.deferred_claim_ids == (1, 3)
    assert 2 in plan.blocked_claim_ids and 2 not in plan.spans and not plan.verified


def test_rejected_deferred_excerpt_cannot_be_reused_as_a_passed_fact():
    state = material()
    draft = "第一项有误 [1]。\n\n```text\n第二项有误\n```\n\n第三项有依据 [1]。\n### 来源\n[1] " + URL
    prior = refusal(draft, issues=["第一项缺少限定", "第二项与来源条件冲突"], issue_claim_ids=[1, 2],
                    verified_claim_support=proof_for(draft, state), claim_context_version=1)
    original = deepcopy(prior)
    plan = plan_claim_revision(state, draft, prior)
    assert list(plan.spans) == [1] and plan.deferred_claim_ids == (2,)
    assert [row["claim_id"] for row in plan.verified] == [3]
    # Even accidentally reintroduced excerpt support cannot override the full refusal.
    plan.verified.append(prior["verified_claim_support"][1])
    updated = plan.apply(edits((1, "第一项已补齐限定 [1]。")))
    reused = plan.reusable(updated, report_claims(updated), {"sources": state["source_evidence"]})
    assert list(reused) == [3] and prior == original


def test_a_hidden_full_review_rejection_also_invalidates_raw_excerpt_support():
    state = material()
    draft = "第一项有误 [1]。\n\n第二项有依据 [1]。\n\n第三项仍需核实 [1]。\n### 来源\n[1] " + URL
    prior = refusal(draft, issues=["第一项缺少限定"], issue_claim_ids=[1],
                    verified_claim_support=proof_for(draft, state), claim_context_version=1,
                    verification_summary={"version": 1, "pending_ids": [1, 3], "findings": [
                        {"claim_id": 1, "message": "第一项缺少限定"}, {"claim_id": 3, "message": "未提供详细意见"}]})
    original = deepcopy(prior)
    plan = plan_claim_revision(state, draft, prior)
    assert [row["claim_id"] for row in plan.verified] == [2]
    updated = plan.apply(edits((1, "第一项已補齐限定 [1]。")))
    assert list(plan.reusable(updated, report_claims(updated), {"sources": state["source_evidence"]})) == [2]
    assert prior == original


@pytest.mark.parametrize("summary", [
    {"version": 1, "findings": None}, {"version": 1, "pending_ids": None},
    {"version": 1, "pending_ids": [1000]}, {"version": 1, "pending_ids": [True]},
    {"version": 1, "findings": [{"claim_id": 1000, "message": "错误"}]},
    {"version": 1, "findings": [{"claim_id": True, "message": "错误"}]},
    {"version": 1, "findings": [{}]}, {"version": 1, "findings": {"claim_id": 1}},
])
def test_malformed_optional_summaries_never_grant_revision_progress(summary):
    previous = refusal(issues=["第一问题", "第二问题"], issue_claim_ids=[1, 2], verification_summary=summary)
    current = refusal(UPDATED, issues=["第一问题"], issue_claim_ids=[1])
    assert not has_revision_progress(current, previous)


def test_clipping_detail_text_cannot_create_progress_for_the_same_blocked_position():
    message = "问题" * 550
    summary = {"version": 1, "pending_ids": [1], "findings": [{"claim_id": 1, "message": message[:1000]}]}
    previous = refusal(issues=[message], issue_claim_ids=[1], verification_summary=summary)
    current = refusal(UPDATED, issues=[message[:1000]], issue_claim_ids=[1], verification_summary=summary)
    assert not has_revision_progress(current, previous)


def test_a_current_review_cannot_claim_progress_by_losing_full_pending_information():
    previous = refusal(issues=["第一问题", "第二问题"], issue_claim_ids=[1, 2],
                       verification_summary={"version": 1, "pending_ids": [1, 2, 3], "findings": []})
    current = refusal(UPDATED, issues=["第一问题"], issue_claim_ids=[1],
                      verification_summary={"version": 1, "findings": [{"claim_id": 1, "message": "第一问题"}]})
    assert not has_revision_progress(current, previous)


def test_historical_detail_lists_over_the_writer_limit_do_not_form_an_impossible_edit_request():
    draft = "\n\n".join(f"第 {number} 项有误 [1]。" for number in range(1, 14)) + "\n### 来源\n[1] " + URL
    prior = refusal(draft, issues=[f"第 {number} 项有误" for number in range(1, 14)], issue_claim_ids=list(range(1, 14)))
    assert plan_claim_revision(material(), draft, prior) is None


@pytest.mark.parametrize("invalid,code", [
    ("New full report", "invalid_claim_edit_format"), ("{}", "invalid_claim_edit_format"),
    (edits(), "invalid_claim_edit_format"), (edits((1, FIX)), "claim_edit_targets_changed"),
    (edits((2, FIX), (2, FIX)), "claim_edit_targets_changed"),
    (edits((2, "删除引用。")), "claim_edit_structure_changed"),
    (edits((2, "改引用 [2]。")), "claim_edit_structure_changed"),
    (edits((2, "拆分。两句 [1]。")), "claim_boundaries_changed"),
    (edits((2, "新章节\n### 新标题 [1]。")), "claim_edit_structure_changed"),
    (edits((2, "网址 https://invalid.test [1]。")), "claim_edit_structure_changed"),
    (edits((2, "进入目录需批准 [1]。")), "claim_edit_structure_changed"),
    (edits((2, "链接 [1](file:///bad)。")), "claim_edit_structure_changed"),
])
def test_malformed_or_out_of_scope_edit_rejected(invalid, code):
    with pytest.raises(InvalidClaimRepair) as failure:
        plan_claim_revision(material(), DRAFT, refusal()).apply(invalid)
    assert failure.value.diagnostics == {"repair_error_code": code}


def test_unknown_claim_repair_diagnostics_never_render_or_retain_custom_messages():
    class PrivateMessage:
        def __str__(self):
            raise AssertionError("A custom diagnostic must not be rendered")

    class CustomString(str):
        def __str__(self):
            raise AssertionError("A custom diagnostic must not be rendered")

    for args in (
        (), ("PRIVATE_JSON_AND_INPUT",), ("Invalid claim edit format: PRIVATE_JSON_AND_INPUT",),
        ("Invalid claim edit format", "PRIVATE_JSON_AND_INPUT"),
        (PrivateMessage(),), (CustomString("Invalid claim edit format"),),
    ):
        assert InvalidClaimRepair(*args).diagnostics == {"repair_error_code": "invalid_claim_repair"}


@pytest.mark.parametrize("bad", [False, True])
def test_only_merged_markdown_reaches_report_journal(capture, bad):
    plan = plan_claim_revision(material(), DRAFT, refusal())
    output = edits((1 if bad else 2, FIX))

    async def stream(messages):
        if not messages:
            yield AIMessageChunk(content=DRAFT)
        else:
            for part in (output[:8], output[8:]):
                yield AIMessageChunk(content=part)

    async def review(report, _):
        return plan if report == DRAFT else None

    run = stream_final_report(SimpleNamespace(astream=stream), [], capture.state, review=review, allow_revision=True)
    if bad:
        with pytest.raises(InvalidClaimRepair):
            asyncio.run(run)
    else:
        report, ids = asyncio.run(run)
        assert report == UPDATED and ids["report_writing_attempt_id"] == capture.events[-1]["writing_attempt_id"]
    text = "".join(e.get("text", "") for e in capture.events)
    assert text == DRAFT + ("" if bad else UPDATED)
    assert capture.events[-1]["kind"] == ("failed" if bad else "finished")
    assert capture.journal.read(capture.identity)["sealed"]


def answer(payload):
    return AIMessage(content=json.dumps(payload))


def accepted(ids):
    return {"passed": True, "issues": [],
            "support": [{"claim_id": i, "evidence": [passage(1, 1) if i == 1 else passage(2, 3)]}
                        for i in ids],
            "condition_coverage": [{"condition_id": 1, "claim_ids": [2]}]}


@pytest.mark.parametrize("mode", ["valid", "stale_quote", "stale_version", "stale_claim", "no_proof", "missing_edit"])
def test_review_reuses_only_verified_unchanged_claims(mode):
    state = material()
    first_model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
        answer(selection_payload()), answer(accepted([1, 2])), excerpt_checks(1, 2, issues={2: "需保留例外"}),
    ]))
    first = asyncio.run(review_report(first_model, state, DRAFT))
    assert first["passed"] is False and first["issue_claim_ids"] == [2]
    assert [r["claim_id"] for r in first["verified_claim_support"]] == [1]
    prior = review_record(DRAFT, "initial", {"status": "completed", **deepcopy(first)})
    row = prior["verified_claim_support"][0]
    if mode == "stale_quote":
        row["evidence"][0]["quote_sha256"] = "a" * 64
    if mode == "stale_version":
        row["evidence"][0]["body_sha256"] = "b" * 64
    if mode == "stale_claim":
        row["claim_sha256"] = "c" * 64
    if mode == "no_proof":
        prior.pop("verified_claim_support")
    plan = plan_claim_revision(state, DRAFT, prior)
    plan.bind(state)
    context = ReportReviewContext()
    context.previous_conditions = prior
    state["_report_review_context"] = context
    ids = [2] if mode == "valid" else [1, 2]
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
        answer(accepted([1] if mode == "missing_edit" else ids)), excerpt_checks(*ids),
    ]))
    run = review_report(model, state, UPDATED)
    if mode == "missing_edit":
        with pytest.raises(ReportReviewFormatError):
            asyncio.run(run)
        return
    final = asyncio.run(run)
    assert final["passed"] and final["repaired_claim_ids"] == [2]
    assert final["reused_claim_ids"] == ([1] if mode == "valid" else [])
    assert final["revision_of_report_sha256"] == hashlib.sha256(DRAFT.encode()).hexdigest()
    assert [r["claim_sha256"] for r in final["source_support"]] == [
        hashlib.sha256(row["text"].encode()).hexdigest() for row in report_claims(UPDATED)]
    content = model.ainvoke.await_args_list[0].args[0][-1].content
    scope = json.loads(content.split("<Claims to check>\n")[1].split("\n</Claims to check>")[0])
    assert [claim["claim_id"] for claim in scope] == ids
    assert UPDATED in content
    assert model.ainvoke.await_count == 2
