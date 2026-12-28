"""Comparison limits are not proof of any external fact."""
import asyncio
import hashlib
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from deep_research.report_review import ReportReviewContext, ReportReviewFormatError, report_claims, review_record, review_report
from deep_research.report_repair import plan_claim_revision
from deep_research.report_claims import CLAIM_PARSER_VERSION
from deep_research.report_scope import author_scope_candidate, is_scope_note, missing_ids, narrow_comparison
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
AUTHOR_BOUNDARIES = (
    "本文仅依据已引用的具体官方条文作出判断，未引用的维度不纳入结论。",
    "本文的结论范围以所引官方文档条文为限，未列出的维度不据此推断。",
)
AUTHOR_BOUNDARY_EXAMPLES = (
    *AUTHOR_BOUNDARIES,
    "本报告仅依据所引熔盐储热试验记录作出判断。",
    "本文只根据已引用的胶片成像资料给出判断，未引用的方面不纳入判断。",
    "本次研究仅基于所引固态电池文档形成结论，未涉及的内容不据此推断。",
    "本报告的判断范围只以所引档案与实测记录为限，未列出的方面不作判断。",
    "本文的结论边界仅以所引用的历史档案和口述记录为限。",
    "本次研究只依据所引Qubit实验论文得出结论，未覆盖的部分不作推断。",
    "- **边界**：本文的判断范围以已引用的多语言声学资料为限。",
    "本文仅依据所引陨石矿纹档案作出判断。",
)
INVALID_AUTHOR_BOUNDARIES = (
    "本报告仅依据网络资料作出判断。",
    "本文仅依据已引用的甲支持离线文档作出判断。",
    "本文仅依据所引材料已经证明甲更快的文档作出判断。",
    "本文的结论范围以所引默认无需认证资料为限。",
    "本文仅依据所引可靠资料作出判断。",
    "本文仅依据所引完整文档作出判断。",
    "本文仅依据所引权威官方条文作出判断。",
    "本文仅依据所引真实原文作出判断。",
    "本文仅依据所引准确记录作出判断。",
    "本文的结论范围以所引全部官方条文为限。",
    "本文的结论范围以所引唯一文档为限。",
    "本文的结论范围以所引经认证文档为限。",
    "本文仅依据所引充分证据作出判断。",
    "所引资料均为官方权威来源。",
    "本文引用的资料完整可靠。",
    "本文仅依据所引资料作出判断，甲支持离线。",
    "本文仅依据所引资料作出判断；建议选择甲。",
    "本文的结论范围以所引资料为限，未列出的维度没有风险。",
    "本文的结论范围以所引资料为限，未引用的方面更可靠。",
    "本文的结论范围以所引资料为限，未列出的维度也安全。",
    "假设本文仅依据所引资料作出判断。",
    "本文仅依据所引如果甲成功资料作出判断。",
    "本文仅依据所引30%增益记录作出判断。",
    "本文的结论范围以所引版本3文档为限。",
    "本文仅依据所引资料作出判断。[1]",
    "本文仅依据所引资料 [1] 作出判断。",
    f"本文的结论范围以所引{REF.rsplit(' ', 1)[-1]}资料为限。",
    "本文仅依据所引未知词组作出判断。",
    "本文仅依据所引资料作出判断。\n甲更便宜。",
    "本文的结论范围以所引文档为限，这是最可靠的证据。",
    "本文仅依据所引只有甲胜出资料作出判断。",
    "本报告仅依据所引资料作出判断，未引用的维度不纳入结论，建议选择甲。",
    "本文仅依据所引资料作出判断，没有其他证据。",
    "本文仅依据所引资料作出判断，未列出的维度均已验证。",
)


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


@pytest.mark.parametrize("text", [
    "本报告只比较定位、并行工作流、生态扩展、适用场景与限制四个维度；不比较成本与许可，也不对性能作优劣判断。",
    "本文仅讨论功能限制与扩展方式。",
    "本次研究只比较工作流限制、技术细节与适用条件。",
])
def test_closed_compound_topics_are_report_scope(text):
    assert is_scope_note(text)


@pytest.mark.parametrize("heading", [
    "# Alpha Studio 与 Beta 的区别：定位、并行、生态与适用场景",
    "## 1. 比较范围",
    "### 工作流限制与生态扩展",
])
def test_only_closed_topic_headings_can_accompany_scope(heading):
    text = "本报告只比较定位、工作流与生态扩展；不比较成本与许可。"
    assert is_scope_note(heading + "\n\n" + text)
    assert not is_scope_note(heading)


@pytest.mark.parametrize("text", [
    "本文只比较生态扩展已经领先与工作流。",
    "本报告只比较工作流限制；建议选择甲。",
    "本文仅讨论功能比乙多与成本。",
    "本报告只比较生态扩展 30% 与性能。",
    "本报告只比较工作流限制，因为外界没有实测。",
    "本报告只比较安全权限与任意自定义词组。",
    "本报告只比较定位；甲支持内网。",
])
def test_compound_scope_never_accepts_facts_or_free_phrases(text):
    assert not is_scope_note(text)


@pytest.mark.parametrize("heading", [
    "# 甲支持本地运行 [1]",
    "## 甲比乙节省 30%",
    "### 假设甲支持离线",
    "# Alpha Is Better 与 Beta 的区别",
    "# Alpha requires additional permissions",
    "## 默认无需认证",
    "## 研究结果：甲更快",
    "## 甲与乙的区别：甲支持本地",
])
def test_factual_or_hypothetical_heading_cannot_be_hidden_by_scope(heading):
    assert not is_scope_note(heading + "\n\n本文仅讨论工作流限制。")


def test_compound_scope_with_topic_heading_keeps_fact_and_release_gate():
    scope = (
        "本报告只比较定位、并行工作流、生态扩展、适用场景与限制四个维度；"
        "不比较成本与许可，也不对性能作优劣判断。"
    )
    heading = "# Alpha Studio 与 Beta 的区别：定位、并行、生态与适用场景"
    report = heading + "\n\n" + scope + "\n\n" + FACT + REF
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
        answer(selection_payload()), answer({
            "passed": True, "issues": [],
            "condition_coverage": [{"condition_id": 1, "claim_ids": [2]}],
            "support": [{"claim_id": 2, "evidence": [passage()]}],
        }), excerpt_checks(2),
    ]))
    result = asyncio.run(review_report(model, review_state(), report))
    assert result["passed"] and model.ainvoke.await_count == 3
    note, fact = result["source_support"]
    assert note["scope_note"] and not note["evidence"]
    assert fact["claim_id"] == 2 and fact["evidence"]
    assert report_claims(report)[0]["text"] == scope
    assert not asyncio.run(review_report(None, review_state(), scope))["passed"]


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
    context, saved = ReportReviewContext(), {}
    context.saved_step = lambda key, *value: saved.update({key: value[0]}) if value else saved.get(key)
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
        answer(selection_payload()), approval(covered=2), approval(covered=2), approval(covered=2),
    ]))
    with pytest.raises(ReportReviewFormatError) as caught:
        asyncio.run(review_report(model, {**review_state(), "_report_review_context": context},
                                   FACT + "\n" + NOTE + REF))
    assert caught.value.diagnostics["validation_error_types"] == ["invalid_condition_coverage"]
    assert (context.reads, context.requests, context.format_retries) == (2, 4, 2)
    assert model.ainvoke.await_count == 4 and not any("support" in value for value in saved.values())
    attempts = [call.args[0] for call in model.ainvoke.await_args_list[1:]]
    assert all(messages[-1].content == attempts[0][-1].content for messages in attempts)
    corrected = attempts[-1]
    assert "不能为填齐编号虚构覆盖" in corrected[0].content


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

    text, _ = asyncio.run(stream_final_report(writer, [], capture.state, review=review, allow_revision=True))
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
    assert result["verification_summary"]["eligible_ids"] == [2]
    assert result["verification_summary"]["pending_ids"] == ([2] if reject else [])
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
        assert result["verification_summary"]["verified_ids"] == [2]


def test_inline_link_is_not_applied_to_an_independent_paragraph_or_a_bold_claim_with_citations():
    for report in ("**独立段落。**\n下一段。", "**第一项。**[1] 后文。", "**标题。**"):
        assert not inline_labels(report, report_claims(report))
    multi = "**甲。** 正文甲。\n\n**乙。** 正文乙。"
    assert needs_label_recheck(multi, {"passed": False, "issues": [ISSUE.replace("断言 2", "断言 1、3")]})
    assert not needs_label_recheck(multi, {"passed": False, "issues": [ISSUE.replace("断言 2", "断言 1、4")]})


@pytest.mark.parametrize("text", [
    "本报告只比较部署与连接、并发写入与事务、备份恢复、适用工作负载及限制；不对性能或成本作优劣判断，也不做无同负载实测的排名。",
    "本文仅讨论采样策略、边界处理与内存布局；不做无相同工作负载实测的排名。",
    "本次研究只考察感知范围与频率调度；不比较迁移方式。",
])
def test_unfamiliar_topics_are_only_author_scope_candidates(text):
    assert author_scope_candidate(text)
    assert not is_scope_note(text)


@pytest.mark.parametrize("text", [
    "本报告只比较采样策略，因为外界没有实测。",
    "本文仅讨论采样策略；若需内网部署，可选择甲。",
    "本报告只比较感知范围已经领先与频率调度。",
    "本报告只比较功能比乙多与迁移方式。",
    "本报告只比较感知范围 30% 与调度策略。",
    "本文仅讨论采样策略 [1]。",
    "本文仅讨论采样策略与任意自定义词组。",
    "本报告只比较 Alpha Is Better 与 Beta 的采样策略。",
    "本报告只比较采样策略；不对性能作优劣判断，也不做无同负载实测的排名，甲更快。",
    "# 假设甲支持离线\n本文仅讨论采样策略。",
])
def test_substantive_or_open_ended_text_cannot_enter_scope_typing(text):
    assert not author_scope_candidate(text)


@pytest.mark.parametrize("text", AUTHOR_BOUNDARY_EXAMPLES)
def test_author_evidence_boundaries_are_only_candidates(text):
    assert author_scope_candidate(text)
    assert not is_scope_note(text)


@pytest.mark.parametrize("text", INVALID_AUTHOR_BOUNDARIES)
def test_author_boundaries_cannot_hide_facts_or_source_guarantees(text):
    assert not author_scope_candidate(text)
    assert not is_scope_note(text)


@pytest.mark.parametrize("numbers", [(2,), (1, 7, 160)])
@pytest.mark.parametrize("extended", [False, True])
def test_only_exact_short_or_full_missing_diagnostics_supply_ids(numbers, extended):
    diagnostic = ISSUE.replace("断言 2", "断言 " + "、".join(map(str, numbers)))
    if not extended:
        diagnostic = diagnostic.partition("请使用")[0]
    assert missing_ids({"passed": False, "issues": [diagnostic]}) == list(numbers)


@pytest.mark.parametrize("diagnostic", [
    ISSUE.partition("请使用")[0][:-1],
    ISSUE.partition("请使用")[0] + "请补充来源。",
    ISSUE.replace("网页原文", "网页证据"),
    ISSUE[:-1],
])
def test_modified_or_incomplete_missing_diagnostics_do_not_supply_ids(diagnostic):
    assert missing_ids({"passed": False, "issues": [diagnostic]}) == []


@pytest.mark.parametrize("review", [
    {"passed": True, "issues": [ISSUE]},
    {"passed": False, "issues": [ISSUE, ISSUE]},
])
def test_missing_diagnostic_requires_a_rejected_single_issue(review):
    assert missing_ids(review) == []


@pytest.mark.parametrize("extended", [False, True])
@pytest.mark.parametrize("cited", [False, True])
def test_missing_fact_without_a_citation_cannot_enter_citation_preserving_repair(extended, cited):
    candidate = (FACT if cited else FACT.replace("[1]", "")) + REF
    diagnostic = ISSUE.replace("断言 2", "断言 1")
    if not extended:
        diagnostic = diagnostic.partition("请使用")[0]
    review = {
        "status": "completed", "passed": False,
        "report_sha256": hashlib.sha256(candidate.encode()).hexdigest(),
        "claim_parser_version": CLAIM_PARSER_VERSION,
        "issues": [diagnostic], "issue_claim_ids": [1],
    }
    plan = plan_claim_revision(review_state(), candidate, review)
    if cited:
        assert plan is not None and set(plan.spans) == {1} and plan.messages
    else:
        assert plan is None
