"""Replay citation classification, paired findings and explicit recovery offline."""

import asyncio
from copy import deepcopy
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage

from deep_research import report_review, source_evidence
from deep_research.report_claims import report_claims
from deep_research.report_repair import plan_claim_revision
from deep_research.report_review import (
    REPORT_SOURCE_ISSUE, ReportReviewContext, needs_programmatic_recheck, review_record,
)
from deep_research.research_requirements import report_citations_within_sources
from tests.test_full_workflow import full, harness, invoke, isolated_storage, request  # noqa: F401
from tests.test_report_review_support import excerpt_checks, passage

GUIDE = "https://example.com/installation"
SH = "curl -fsSL https://claude.ai/install.sh | bash"
PS = "irm https://claude.ai/install.ps1 | iex"


def installation_material():
    with source_evidence.capture_source_evidence() as records:
        source_evidence.record_source_evidence(GUIDE, {"raw_content": SH + "\n" + PS})
    return {"sources": [{"url": GUIDE}], "source_evidence": records}


def report_with(body):
    return body + "\n\n### 来源\n[1] " + GUIDE


def accepted(state, report):
    return report_citations_within_sources(report, state["sources"], source_evidence=state["source_evidence"])


def selection():
    return {"prerequisites": [], "prerequisites_absent_reason": "安装文档没有相关的实质适用前提。",
            "conditions": [{"condition": "安装命令按文档使用。", "source": passage()}]}


def supported(report):
    return {"passed": True, "issues": [], "support": [
        {"claim_id": row["claim_id"], "evidence": [passage()]} for row in report_claims(report)
    ], "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}]}


def audit(state, report, decision, *, excerpt_issues=None):
    responses = [
        AIMessage(content=json.dumps(selection())), AIMessage(content=json.dumps(decision)),
        excerpt_checks(*(row["claim_id"] for row in decision.get("support", [])), issues=excerpt_issues),
    ]
    for response in responses:
        response.response_metadata["finish_reason"] = "stop"
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=responses))
    return asyncio.run(report_review.review_report(model, state, report))


@pytest.mark.parametrize("body", [
    f"运行 `{SH}`。", f"运行 `{PS}`。", f"运行 `` {SH} ``。",
    f"```bash\n{SH}\n```", f"~~~powershell\n{PS}\n~~~", f"    {SH}",
    f"```sh\r\n{SH}\r\n```", f"\\\\`{SH}`",
    "| 系统 | 安装命令 |\n| --- | --- |\n| Linux | `" + SH.replace("|", r"\|") + "` |",
    f"> ```sh\n> {SH}\n> ```",
])
def test_only_documented_command_occurrences_are_exempt(body):
    state = installation_material()
    report = report_with(body)
    assert not report_citations_within_sources(report, state["sources"])
    assert accepted(state, report)
    assert state["sources"] == [{"url": GUIDE}]


@pytest.mark.parametrize("mode", ["changed_command", "snippet", "unadopted", "no_evidence", "other_command"])
def test_format_and_script_extension_do_not_replace_adopted_raw_commands(mode):
    state = installation_material()
    command = SH
    if mode == "changed_command":
        command = SH.replace("-fsSL", "-fsS")
    elif mode == "snippet":
        state["source_evidence"][0]["body_kind"] = "snippet"
    elif mode == "unadopted":
        state["source_evidence"][0]["url"] = "https://example.com/other"
    elif mode == "no_evidence":
        state["source_evidence"] = []
    else:
        command = "custom-install https://claude.ai/install.sh"
        state["source_evidence"][0]["text"] = command
    assert not accepted(state, report_with(f"`{command}`"))


@pytest.mark.parametrize("body", [
    f"`{SH}`\nhttps://claude.ai/install.sh", f"`{SH}`\n[下载](https://claude.ai/install.sh)",
    f"`{SH}`\n`https://claude.ai/install.sh`", f"\\`{SH}`", f"`{SH}",
    f"```https://unadopted.test/installer\n{SH}\n```",
])
def test_unverified_and_ordinary_occurrences_still_block_publication(body):
    assert not accepted(installation_material(), report_with(body))


@pytest.mark.parametrize("heading", ["来源", "参考资料", "Sources", "References"])
def test_a_documented_command_cannot_hide_a_bibliography_entry(heading):
    report = f"`{SH}`\n### {heading}\n[1] {GUIDE}\n[2] `{SH}`"
    assert not accepted(installation_material(), report)


@pytest.mark.parametrize("body", [f"运行 `{SH}`。[1]", f"运行以下命令。[1]\n\n```sh\n{SH}\n```"])
def test_documented_commands_keep_the_full_semantic_and_excerpt_audit(body):
    state, report = installation_material(), report_with(body)
    decision = supported(report)
    passed = audit(state, report, decision)
    assert passed["passed"] and passed["source_support"] and passed["review_model_reads"] == 3
    refused = audit(state, report, decision, excerpt_issues={1: "断言 1 的使用条件没有原文支持。"})
    assert not refused["passed"] and refused["issue_claim_ids"] == [1]
    assert refused["rejected_source_support"] and REPORT_SOURCE_ISSUE not in refused["issues"]


def test_documented_installation_command_reaches_graph_publication(harness, monkeypatch):
    report = report_with(f"运行 `{SH}`。[1]")
    harness.researcher.return_value.update(installation_material())
    harness.writer.side_effect = [AIMessage(content=report), AIMessage(content=json.dumps(selection())),
                                  AIMessage(content=json.dumps(supported(report))), excerpt_checks(1)]
    monkeypatch.setattr(full, "review_report", report_review.review_report)
    result = invoke(harness.graph.ainvoke(request("说明安装命令", "r", "t"), harness.config))
    assert result["research_status"] == "succeeded" and result["final_report"] == report
    assert result["report_reviews"][-1]["source_support"] and harness.writer.await_count == 4


@pytest.mark.parametrize("length_error", [False, True])
def test_global_errors_keep_semantic_issue_positions_and_proof(length_error):
    state = installation_material()
    if length_error:
        state["user_requirements"] = "约 1000 字的报告"
    report = report_with("\n\n".join(f"事实 {i}。[1]" for i in range(1, 5))) + "\n[2] https://unadopted.test/guide"
    decision = {"passed": False, "issues": ["断言 2 缺少限定。", "断言 4 缺少限定。"], "issue_claim_ids": [2, 4]}
    result = audit(state, report, decision)
    assert not result["passed"] and result["issues"][0] == REPORT_SOURCE_ISSUE
    assert result["issue_claim_ids"] == ([0, 0, 2, 4] if length_error else [0, 2, 4])
    assert result["issues"][-2:] == decision["issues"]


def test_global_citation_error_keeps_rejected_excerpt_and_verified_sibling():
    state = installation_material()
    report = report_with("事实 1。[1]\n\n事实 2。[1]") + "\n[2] https://unadopted.test/guide"
    result = audit(state, report, supported(report), excerpt_issues={2: "断言 2 与摘录矛盾。"})
    assert result["issue_claim_ids"] == [0, 2] and result["issues"][0] == REPORT_SOURCE_ISSUE
    assert [row["claim_id"] for row in result["verified_claim_support"]] == [1]
    assert [row["claim_id"] for row in result["rejected_source_support"]] == [2]


def test_truncation_preserves_pairs_instead_of_shifting_claims():
    report = report_with("事实 1。[1]\n\n事实 2。[1]") + "\n[2] https://unadopted.test/guide"
    decision = {"passed": False, "issues": [f"断言 2 的问题 {i}" for i in range(12)], "issue_claim_ids": [2] * 12}
    result = audit(installation_material(), report, decision)
    assert not result["passed"] and len(result["issues"]) == len(result["issue_claim_ids"]) == 12
    assert result["issues"] == [REPORT_SOURCE_ISSUE, *decision["issues"][:11]]
    assert result["issue_claim_ids"] == [0, *decision["issue_claim_ids"][:11]]
    findings = result["verification_summary"]["findings"]
    assert {item["message"] for item in findings} >= {REPORT_SOURCE_ISSUE, *decision["issues"]}
    assert sum(item["claim_id"] == 2 for item in findings) == 12
    assert result["verification_summary"]["pending_ids"] == [1, 2]


def test_global_refusal_without_individual_information_omits_counts():
    report = report_with("事实 1。[1]\n\n事实 2。[1]")
    result = audit(installation_material(), report, {"passed": False, "issues": ["缺少用户要求的比较对象。"],
                                                    "issue_claim_ids": [0]})
    assert result["verification_summary"] == {
        "version": 1, "findings": [{"claim_id": 0, "message": "缺少用户要求的比较对象。"}],
    }


def test_summary_rejects_wrong_claim_hash_and_deduplicates_current_findings():
    from deep_research.report_review import _verification_summary

    report = report_with("事实 1。[1]\n\n事实 2。[1]")
    state = installation_material()
    passed = audit(state, report, supported(report))
    proofs = deepcopy(passed["source_support"])
    proofs[0]["claim_sha256"] = "0" * 64
    result = {"passed": False, "issues": ["本项缺少条件。"] * 2, "issue_claim_ids": [2, 2],
              "verified_claim_support": proofs, "rejected_source_support": [proofs[1]]}
    summary = _verification_summary(report, result, report_claims(report))
    assert summary["verified_ids"] == [] and summary["pending_ids"] == [1, 2]
    assert summary["findings"] == [{"claim_id": 2, "message": "本项缺少条件。"},
                                   {"claim_id": 1, "message": "该处尚缺充分核验依据。"}]


def test_verification_summary_does_not_copy_private_payloads_or_credentials():
    from deep_research.report_review import _verification_summary

    report = report_with("事实 1。[1]")
    result = {"passed": False, "issues": ["请核对条件。"], "issue_claim_ids": [1],
              "diagnostics": {"raw_response": "PRIVATE_PAYLOAD"}, "internal_prompt": "PRIVATE_PROMPT"}
    summary = _verification_summary(report, result, report_claims(report), findings=[
        (1, "sk-abcdefghijklmnop " + "待核实" * 500),
    ])
    encoded = json.dumps(summary, ensure_ascii=False)
    assert not any(value in encoded for value in ("PRIVATE_PAYLOAD", "PRIVATE_PROMPT", "sk-abcdefghijklmnop"))
    assert all(len(item["message"]) <= 1000 for item in summary["findings"])


def test_single_unsupported_claim_retains_its_location_with_global_errors():
    report = report_with("事实 1。[1]\n\n事实 2。[1]")
    decision = supported(report)
    decision["support"][1]["evidence"] = []
    result = audit(installation_material(), report, decision)
    assert not result["passed"] and result["issue_claim_ids"] == [2]
    result = audit(installation_material(), report + "\n[2] https://unadopted.test/guide", decision)
    assert not result["passed"] and result["issue_claim_ids"] == [0, 2]


@pytest.mark.parametrize("positions", [None, [], [1], [False, 2], [0, 9]])
def test_invalid_historical_mapping_requests_reaudit_without_mutating_history(positions):
    state, report = installation_material(), report_with("事实 1。[1]\n\n事实 2。[1]")
    report += "\n[2] https://unadopted.test/guide"
    previous = {"issues": [REPORT_SOURCE_ISSUE, "断言 2 缺证。"], "issue_claim_ids": positions}
    original = deepcopy(previous)
    assert needs_programmatic_recheck(report, state, previous)
    assert previous == original
    previous["issue_claim_ids"] = [0, 2]
    assert not needs_programmatic_recheck(report, state, previous)


def test_explicit_recovery_reaudits_stale_refusal_and_reuses_saved_steps(harness, monkeypatch):
    report, cache = report_with(f"运行 `{SH}`。[1]"), {}

    def store(key, *values):
        if values:
            cache[key] = values[0]
        return cache.get(key)

    context = ReportReviewContext()
    context.saved_step = store
    state = {**installation_material(), "_report_review_context": context}
    first = audit(state, report, supported(report))
    previous = review_record(report, "old", {**first, "status": "completed", "passed": False,
                                             "issues": [REPORT_SOURCE_ISSUE], "issue_claim_ids": [1]})
    previous.pop("source_support")
    original = deepcopy(previous)
    state = {**installation_material(), "active_research_id": "r", "active_turn_id": "t",
             "research_status": "partial", "research_phase": "writing", "supervisor_status": "completed",
             "notes": ["Saved notes"], "report_reviews": [previous],
             "research_errors": [{"code": "report_failed", "node": "final_report_generation"}]}
    assert needs_programmatic_recheck(report, state, previous) and cache
    monkeypatch.setattr(full, "load_report_candidate", lambda *_: report)
    monkeypatch.setattr(full, "report_review_step_store", lambda *_: store)
    monkeypatch.setattr(full, "report_task_replies", lambda *_: [])
    monkeypatch.setattr(full, "review_report", report_review.review_report)
    result = invoke(full.retry_report_review(state, "thread", {"run_id": "old", "attempt_id": "start"},
                                            {"run_id": "recover"}))
    assert result["research_status"] == "succeeded" and result["final_report"] == report
    assert state["report_reviews"] == [original] and result["report_reviews"][0] == original
    assert len(result["report_reviews"]) == 2 and result["report_reviews"][-1]["passed"]
    assert result["report_reviews"][-1]["review_requests"] == 0
    harness.writer.assert_not_awaited()
    harness.researcher.assert_not_awaited()


def test_recovery_reaudits_shifted_real_gap_and_keeps_the_rejection(harness, monkeypatch):
    report = report_with("事实 1。[1]\n\n事实 2。[1]") + "\n[2] https://unadopted.test/guide"
    previous = review_record(report, "old", {"status": "completed", "passed": False,
        "issues": [REPORT_SOURCE_ISSUE, "断言 2 缺少限定。"], "issue_claim_ids": [2, 0]})
    original = deepcopy(previous)
    state = {**installation_material(), "active_research_id": "r", "active_turn_id": "t",
             "research_status": "partial", "research_phase": "writing", "supervisor_status": "completed",
             "notes": ["Saved notes"], "report_reviews": [previous],
             "research_errors": [{"code": "report_failed", "node": "final_report_generation"}]}
    monkeypatch.setattr(full, "load_report_candidate", lambda *_: report)
    monkeypatch.setattr(full, "report_review_step_store", lambda *_: lambda *_: None)
    monkeypatch.setattr(full, "report_task_replies", lambda *_: [])

    async def reaudit(_writer, _state, candidate, **_kwargs):
        harness.writer.assert_not_awaited()
        assert candidate == report
        return {"passed": False, "issues": previous["issues"], "issue_claim_ids": [0, 2]}

    full.review_report.side_effect = reaudit
    result = invoke(full.retry_report_review(state, "thread", {"run_id": "old", "attempt_id": "start"},
                                            {"run_id": "recover"}))
    assert result["research_status"] == "partial" and not result.get("final_report")
    assert state["report_reviews"] == [original] and result["report_reviews"][0] == original
    assert result["report_reviews"][-1]["issue_claim_ids"] == [0, 2]
    full.review_report.assert_awaited_once()
    harness.researcher.assert_not_awaited()


def test_correct_local_positions_produce_a_plan_for_the_actual_claim():
    report, state = report_with("事实 1。[1]\n\n事实 2。[1]\n\n事实 3。[1]\n\n事实 4。[1]"), installation_material()
    result = audit(state, report, {"passed": False, "issues": ["断言 2 缺少限定。"], "issue_claim_ids": [2]})
    previous = review_record(report, "old", {"status": "completed", **result})
    plan = plan_claim_revision(state, report, previous)
    assert plan is not None and list(plan.spans) == [2]


@pytest.mark.parametrize("second_revision", [False, True])
def test_explicit_partial_repair_preserves_missing_fact_and_fresh_review_findings(harness, monkeypatch, second_revision):
    from tests.test_report_repair import URL, edits, material, refusal

    draft = "第一项有误 [1]。\n\n第二项有误 [1]。\n\n第三项缺少依据。\n### 来源\n[1] " + URL
    missing = "断言 3 缺少网页原文或已受理的用户补答支持。"
    previous = refusal(draft, issues=["断言 1 缺少限定", "断言 2 缺少限定", missing], issue_claim_ids=[1, 2, 3])
    original = deepcopy(previous)
    state = {**material(), "active_research_id": "r", "active_turn_id": "t", "research_status": "partial",
             "research_phase": "writing", "supervisor_status": "completed", "notes": ["Saved notes"],
             "report_reviews": [previous]}
    saved, writes = {}, []

    def store(*_):
        def step(key, value=None):
            if value is None:
                return saved.get(key)
            assert key not in saved
            saved[key] = value
            return True
        return step

    async def write(messages):
        targets = [row["claim_id"] for row in json.loads(messages[-1].content)["targets"]]
        writes.append(targets)
        return AIMessage(content=edits(*[(number, f"第 {number} 项已修正第 {len(writes)} 次 [1]。") for number in targets]))

    async def audit(_writer, current_state, candidate, **_kwargs):
        assert "第三项缺少依据。" in candidate
        repair = current_state["_claim_repair"]
        assert repair.deferred_claim_ids == (3,)
        ids = [2, 3] if second_revision and len(writes) == 1 else [3]
        issues = ["断言 2 仍缺少限定", missing] if len(ids) == 2 else [missing]
        return {"passed": False, "issues": issues, "issue_claim_ids": ids,
                "verification_summary": {"version": 1, "pending_ids": ids,
                    "findings": [{"claim_id": number, "message": issue} for number, issue in zip(ids, issues)]}}

    monkeypatch.setattr(full, "report_review_step_store", store)
    monkeypatch.setattr(full, "load_report_candidate", lambda *_: draft)
    monkeypatch.setattr(full, "report_task_replies", lambda *_: [])
    full.review_report.side_effect = audit
    harness.writer.side_effect = write
    result = invoke(full.retry_report_review(state, "thread", {"run_id": "old", "attempt_id": "start"},
                                            {"run_id": "recover"}))
    assert writes == ([[1, 2], [2]] if second_revision else [[1, 2]])
    assert result["research_status"] == "partial" and not result.get("final_report")
    latest = result["report_reviews"][-1]
    assert latest["issues"] == [missing] and latest["issue_claim_ids"] == [3]
    assert latest["verification_summary"]["pending_ids"] == [3]
    assert latest["deferred_revision_claim_ids"] == [3]
    assert latest["deferred_revision_issue_indexes"] == ([1] if second_revision else [2])
    assert all("第三项缺少依据。" in row["report"] for key, row in saved.items() if key.endswith(":finished"))
    assert previous == original and state["report_reviews"] == [original]
    assert full.review_report.await_count == len(writes) and harness.writer.await_count == len(writes)
    harness.researcher.assert_not_awaited()


def test_first_full_revision_still_cannot_open_a_second_write(harness, monkeypatch):
    from tests.test_report_repair import URL, material, refusal

    draft = "第一项有误 [1]。\n\n第二项有误 [1]。\n### 来源\n[1] " + URL
    previous = refusal(draft, issues=["全文结构需要调整", "全文篇幅需要调整"], issue_claim_ids=[0, 0])
    state = {**material(), "active_research_id": "r", "active_turn_id": "t", "research_status": "partial",
             "research_phase": "writing", "supervisor_status": "completed", "notes": ["Saved notes"],
             "report_reviews": [previous]}
    saved = {}

    def step(key, value=None):
        if value is None:
            return saved.get(key)
        assert key not in saved
        saved[key] = value
        return True

    revised = draft.replace("第一项有误", "第一项已修正")
    monkeypatch.setattr(full, "report_review_step_store", lambda *_: step)
    monkeypatch.setattr(full, "load_report_candidate", lambda *_: draft)
    monkeypatch.setattr(full, "report_task_replies", lambda *_: [])
    full.review_report.return_value = {"passed": False, "issues": ["断言 2 仍缺少限定"], "issue_claim_ids": [2]}
    harness.writer.return_value = AIMessage(content=revised)
    result = invoke(full.retry_report_review(state, "thread", {"run_id": "old", "attempt_id": "start"},
                                            {"run_id": "recover"}))
    assert result["research_status"] == "partial" and not result.get("final_report")
    assert harness.writer.await_count == full.review_report.await_count == 1
    assert not any(":remaining:" in key for key in saved)
    harness.researcher.assert_not_awaited()
