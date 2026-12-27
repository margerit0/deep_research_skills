"""Exercise scoped edits without making provider or search calls."""

import asyncio
from copy import deepcopy
import hashlib
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from langchain_core.messages import AIMessage, AIMessageChunk
import pytest

from deep_research.report_repair import InvalidClaimRepair, plan_claim_revision
from deep_research.report_review import (
    ReportReviewContext, ReportReviewFormatError, report_claims, review_record, review_report,
)
from deep_research.report_streaming import stream_final_report
from deep_research.source_evidence import capture_source_evidence, record_source_evidence
from tests.test_report_review_support import excerpt_checks, passage, selection_payload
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
    with pytest.raises(InvalidClaimRepair):
        plan.validate(UPDATED.replace("第一项", "其他"))
    with pytest.raises(InvalidClaimRepair):
        plan.validate(UPDATED + " extra")


def test_structured_targets_are_bound_by_position_even_for_duplicate_text():
    draft = "相同 [1]。 相同 [1]。 不变 [1]。 末条 [1]。\n### 来源\n[1] " + URL
    plan = plan_claim_revision(material(), draft, refusal(draft, issues=["范围", "时间", "条件"],
                                                          issue_claim_ids=[2, 4, 2]))
    assert list(plan.spans) == [2, 4]
    assert plan.apply(edits((4, "已修正 [1]。"), (2, FIX))) == (
        "相同 [1]。 " + FIX + " 不变 [1]。 已修正 [1]。\n### 来源\n[1] " + URL
    )


@pytest.mark.parametrize("change", [
    {"issues": ["断言 2、3 有误"]}, {"issues": ["Claim 1 and 2"]}, {"issues": ["Claim 1–2"]},
    {"issues": ["Source 2 line 3"]}, {"issues": ["Claim 20 invalid"]},
    {"issues": ["Claim 2 invalid", "缺少核心问题"]}, {"issue_claim_ids": [0]}, {"issue_claim_ids": [1]},
    {"issue_claim_ids": [2, 2]}, {"report_sha256": "a" * 64}, {"passed": True},
    {"status": "unavailable"}, {"supplemental_correction": {"claim_id": 2}},
])
def test_ambiguous_or_unowned_edits_are_not_applied(change):
    assert plan_claim_revision(material(), DRAFT, {**refusal(), **change}) is None


@pytest.mark.parametrize("invalid", [
    "New full report", "{}", edits(), edits((1, FIX)), edits((2, FIX), (2, FIX)),
    edits((2, "删除引用。")), edits((2, "改引用 [2]。")), edits((2, "拆分。两句 [1]。")),
    edits((2, "新章节\n### 新标题 [1]。")), edits((2, "网址 https://invalid.test [1]。")),
    edits((2, "进入目录需批准 [1]。")), edits((2, "链接 [1](file:///bad)。")),
])
def test_malformed_or_out_of_scope_edit_rejected(invalid):
    with pytest.raises(InvalidClaimRepair):
        plan_claim_revision(material(), DRAFT, refusal()).apply(invalid)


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

    run = stream_final_report(SimpleNamespace(astream=stream), [], capture.state, review=review)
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
