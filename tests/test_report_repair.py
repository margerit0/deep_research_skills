"""Exercise scoped edits without making provider or search calls."""

import asyncio
from copy import deepcopy
import hashlib
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from langchain_core.messages import AIMessage, AIMessageChunk
import pytest

from deep_research.report_repair import InvalidClaimRepair, plan_claim_revision, plan_remaining_revision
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
        assert plan is None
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
    expected = [1, 2, 3] if old_kind == "scope_candidate" else [2, 3]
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
    assert [row["claim_id"] for row in plan.verified] == ([1, 2, 3, 4] if context_version else [4])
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
    assert (list(plan.spans) if plan else None) == ([2, 4] if mode == "valid" else None)
    if plan:
        assert list(plan.apply(edits((2, "错误前提已按原文收窄 [1]。"), (4, "第四项全部修正 [1]。"))))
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
    {"issues": ["Claim 2 invalid", "缺少核心问题"]}, {"issue_claim_ids": [0]}, {"issue_claim_ids": [1]},
    {"issue_claim_ids": [2, 2]}, {"report_sha256": "a" * 64}, {"passed": True},
    {"status": "unavailable"}, {"supplemental_correction": {"claim_id": 2}},
])
def test_ambiguous_or_unowned_edits_are_not_applied(change):
    assert plan_claim_revision(material(), DRAFT, {**refusal(), **change}) is None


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
