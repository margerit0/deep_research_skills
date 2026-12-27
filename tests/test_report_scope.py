"""Comparison limits are not proof of any external fact."""
import asyncio
import hashlib
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from deep_research.report_review import ReportReviewFormatError, report_claims, review_record, review_report
from deep_research.report_repair import plan_claim_revision
from deep_research.report_scope import is_scope_note, narrow_comparison
from deep_research.report_scope import inline_labels
from deep_research.report_review import needs_label_recheck
from deep_research.report_streaming import stream_final_report
from tests.test_report_repair import answer
from tests.test_report_review_support import excerpt_checks, passage, review_state, selection_payload
from tests.test_report_streaming import capture  # noqa: F401

LIMIT = "- **边界**：缺少同一仓库、同一 Alpha 版本、同一任务集下的对照测试，因此不能判断谁更快或更省；上述选择只基于定位与工作流，不构成性能或成本优劣结论。"
NOTE = "- **边界**：本报告不对性能或成本作优劣判断。"
FACT = "仅盐水中测得增益。[1]"
REF = "\n\n### 来源\n[1] https://example.com/v1"
ISSUE = "断言 2 缺少网页原文或已受理的用户补答支持。请使用可核对的依据改写，或删去无依据的断言并明确仍缺少的信息。"


def approval(ids=(1,), *, covered=1):
    return answer({
        "passed": True, "issues": [],
        "condition_coverage": [{"condition_id": 1, "claim_ids": [covered]}],
        "support": [{"claim_id": n, "evidence": [passage()] if n == 1 else []} for n in ids],
    })


@pytest.mark.parametrize("text", [
    "未找到对照研究。", "本报告不对成本作优劣判断，甲便宜 30%。",
    "本报告不对性能作优劣判断。[1]", "本报告不对性能作优劣判断，建议选择甲。",
    "不存在任何可查证的研究。", "本报告不对安全权限作优劣判断。", "测试显示甲更快。",
    "缺少同负载的对照测试，但甲快 30%，因此不能判断谁更快。", "本报告不对性能作优劣判断。\n甲更快。",
])
def test_mixed_or_substantive_claim_never_classified_as_scope(text):
    assert not is_scope_note(text)
    assert not narrow_comparison(text)


def test_only_scoped_limits_qualify_without_an_external_assertion():
    assert narrow_comparison(LIMIT) == NOTE and not is_scope_note(LIMIT)
    assert narrow_comparison("缺少同负载的对照测试，无法判断谁更快。") == "本报告不对性能作优劣判断。"
    assert is_scope_note(NOTE)
    assert is_scope_note("本文不对成本作优劣判断。")
    assert not asyncio.run(review_report(None, review_state(), NOTE))["passed"]


@pytest.mark.parametrize("ids", [(1,), (1, 2)])
def test_real_claim_ids_preserved_and_scope_cannot_generate_fake_evidence(ids):
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
        answer(selection_payload()), approval(ids), excerpt_checks(1),
    ]))
    result = asyncio.run(review_report(model, review_state(), FACT + "\n\n" + NOTE + REF))
    assert result["passed"] and model.ainvoke.await_count == 3
    fact, note = result["source_support"]
    assert fact["claim_id"] == 1 and fact["evidence"]
    assert note == {"claim_id": 2, "claim_sha256": hashlib.sha256(NOTE.encode()).hexdigest(),
                    "evidence": [], "scope_note": True}
    assert NOTE not in model.ainvoke.await_args.args[0][-1].content


def test_scope_alone_cannot_prove_a_condition():
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[answer(selection_payload()), approval(covered=2)]))
    with pytest.raises(ReportReviewFormatError):
        asyncio.run(review_report(model, review_state(), FACT + "\n" + NOTE + REF))


@pytest.mark.parametrize("legacy", [True, False])
def test_repair_narrows_only_the_numbered_limit_and_preserves_every_other_byte(legacy):
    state = review_state()
    draft = FACT + "\n\n" + LIMIT + REF
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[answer(selection_payload()), approval((1, 2))]))
    decision = asyncio.run(review_report(model, state, draft))
    assert decision["passed"] is False and decision["issues"] == [ISSUE]
    assert decision["issue_claim_ids"] == [2]
    if legacy:
        decision["issue_claim_ids"] = [0]
    review = review_record(draft, "old", {"status": "completed", **decision})
    plan = plan_claim_revision(state, draft, review)
    assert plan.scope_edit and not plan.messages
    assert plan.merge([plan.scope_edit]) == draft.replace(LIMIT, NOTE)
    assert plan_claim_revision(state, draft, {**review, "issue_claim_ids": [1]}) is None
    assert plan_claim_revision(state, draft, {**review, "issues": [ISSUE, "Other issue"]}) is None


def test_scoped_edit_emits_new_markdown_and_still_requires_audit(capture):
    draft = FACT + "\n" + LIMIT + REF
    old = review_record(draft, "old", {"status": "completed", "passed": False,
                                         "issues": [ISSUE], "issue_claim_ids": [0]})
    plan = plan_claim_revision(review_state(), draft, old)
    writer = SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(content=draft)))
    calls = []

    async def review(report, _):
        calls.append(report)
        return plan if len(calls) == 1 else None

    text, _ = asyncio.run(stream_final_report(writer, [], capture.state, review=review))
    assert calls == [draft, draft.replace(LIMIT, NOTE)]
    assert report_claims(text)[1]["text"] == NOTE
    writer.ainvoke.assert_awaited_once()
    assert [event["kind"] for event in capture.events].count("finished") == 2


@pytest.mark.parametrize("reject", [False, True])
def test_inline_heading_is_part_of_the_semantic_check_and_keeps_original_ids(reject):
    title = "## 研究结果\n\n**增益范围。**"
    report = title + " " + FACT + "\n" + NOTE + REF
    issue = ISSUE.replace("断言 2", "断言 1")
    old = {"passed": False, "issues": [issue]}
    assert needs_label_recheck(report, old)
    assert not needs_label_recheck(report, {"passed": False, "issues": [ISSUE]})
    assert not needs_label_recheck(report, {"passed": False, "issues": [issue, "实质错误"]})
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
        answer(selection_payload()), answer({
            "passed": True, "issues": [], "support": [{"claim_id": 2, "evidence": [passage()]}],
            "condition_coverage": [{"condition_id": 1, "claim_ids": [2]}],
        }), excerpt_checks(2, issues={2: "标题与原文不符"} if reject else None)
    ]))
    result = asyncio.run(review_report(model, review_state(), report))
    assert result["passed"] is not reject
    prompt = model.ainvoke.await_args_list[1].args[0][-1].content.split("<Claims to check>")[1].split("</Claims")[0]
    import json
    assert json.loads(prompt) == [{"claim_id": 2, "text": title + " " + FACT}]
    assert "增益范围" in model.ainvoke.await_args_list[2].args[0][-1].content
    if not reject:
        header, fact, note = result["source_support"]
        assert header["heading_for"] == 2 and not header["evidence"]
        assert fact["evidence"] and note["scope_note"]
        assert fact["claim_sha256"] == hashlib.sha256(FACT.encode()).hexdigest()
        assert fact["group_sha256"] == hashlib.sha256((title + " " + FACT).encode()).hexdigest()


def test_inline_link_is_not_applied_to_an_independent_paragraph_or_a_bold_claim_with_citations():
    for report in ("**独立段落。**\n下一段。", "**第一项。**[1] 后文。", "**标题。**"):
        assert not inline_labels(report, report_claims(report))
    multi = "**甲。** 正文甲。\n\n**乙。** 正文乙。"
    assert needs_label_recheck(multi, {"passed": False, "issues": [ISSUE.replace("断言 2", "断言 1、3")]})
    assert not needs_label_recheck(multi, {"passed": False, "issues": [ISSUE.replace("断言 2", "断言 1、4")]})
