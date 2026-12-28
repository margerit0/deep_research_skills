"""Offline model contracts and the two archive views of a draft."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage

from deep_research import source_evidence
from deep_research.report_review import (
    ReportReviewContext, ReportReviewFormatError, review_report, source_excerpt,
)
from tests.test_report_review_support import (
    excerpt_checks, passage, review_state, run_review, selection_payload,
)


def approved(**notes):
    return {"passed": True, "issues": [],
            "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}],
            "support": [{"claim_id": 1, "evidence": [passage()]}], **notes}


def response(payload):
    return AIMessage(content=json.dumps(payload))


def test_graded_feedback_still_requires_proof_and_rejects_unaccepted_url():
    notes = {"warnings": ["引用编号可更精确"], "suggestions": ["可补充旧版差异"]}
    evidence = review_state()
    good = run_review(evidence, "仅盐水中测得增益。", approved(**notes))
    assert good["passed"] and good["issues"] == [] and good["source_support"]
    assert good["warnings"] == notes["warnings"] and good["suggestions"] == notes["suggestions"]
    bad = run_review(evidence, "仅盐水中测得增益。[1]\n### 来源\n[1] https://wrong.test", approved(**notes))
    assert not bad["passed"] and "未采用" in bad["issues"][0] and "source_support" not in bad
    missing = run_review(evidence, "仅盐水中测得增益。", approved(
        **notes, support=[{"claim_id": 1, "evidence": []}]))
    assert not missing["passed"] and "缺少" in missing["issues"][0]
    critical = run_review(evidence, "无条件删除分支。", {
        "passed": False, "issues": ["遗漏未合并时的保留例外"], **notes})
    assert not critical["passed"] and critical["issues"] and critical["warnings"]


def test_misplaced_number_is_a_warning_only_with_independent_support():
    with source_evidence.capture_source_evidence() as records:
        source_evidence.record_source_evidence("https://a.test/diff", {"raw_content": "Compare diffs.\nPick one."})
        source_evidence.record_source_evidence("https://b.test/race", {"raw_content": "Run trials.\nPick a winner."})
    state = {"sources": [{"url": item["url"]} for item in records], "source_evidence": records}
    bibliography = "\n### 来源\n[5] https://a.test/diff\n[6] https://b.test/race"
    report = "比较 diff。[6]" + bibliography
    sources = source_evidence.report_evidence(state, report)["sources"]
    source_id = next(i for i, item in enumerate(sources, 1) if item["url"] == "https://a.test/diff")
    result = run_review(state, report, approved(support=[{"claim_id": 1, "evidence": [passage(source=source_id)]}]))
    assert result["passed"] and "[5]" in result["warnings"][0]
    bad = run_review(state, "比较 diff。[9]" + bibliography, approved())
    assert not bad["passed"] and "不存在" in bad["issues"][0]


@pytest.mark.parametrize("invalid", [
    {"passed": True, "issues": ["实质错误"]},
    {"passed": False, "issues": [], "warnings": ["一般问题"]},
    {"evidence_gaps": [{"claim_id": 1, "source_id": 1}]},
    {"passed": False, "issues": ["缺证"], "evidence_gaps": [{"claim_id": 1, "source_id": 2}]},
])
def test_contradictory_grades_and_unknown_sources_fail_closed(invalid):
    with pytest.raises(ReportReviewFormatError):
        run_review(review_state(), "Claim.", approved(**invalid))


def test_excerpt_review_distinguishes_minor_feedback_from_unsupported_claims():
    checks = {"checks": [{"claim_id": 1, "issue": "", "warning": "标注可调整", "suggestion": "可补背景"}]}
    for issue in ("", "内容不实"):
        checks["checks"][0]["issue"] = issue
        model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
            response(selection_payload()), response(approved()), response(checks),
        ]))
        result = asyncio.run(review_report(model, review_state(), "Claim."))
        if not issue:
            assert result["passed"] and result["warnings"] == ["标注可调整"]
            assert result["suggestions"] == ["可补背景"]
        else:
            assert not result["passed"] and result["rejected_source_support"]


@pytest.mark.parametrize("report,warning", [
    ("Orca 的核心卖点之一是远程运行和 diff 审阅。", "核心卖点是作者评价，可改为突出能力。"),
    ("Orca 可通过 SSH 远程监督 agent 并审阅 diff。", "远程监督可更准确写为远程运行与审阅。"),
    ("若需要远程运行并审阅修改，建议试用 Orca。", "试用建议基于已证实功能，仍应按实际任务评估。"),
])
def test_supported_summaries_and_conditional_advice_share_the_moderate_standard(report, warning):
    with source_evidence.capture_source_evidence() as records:
        source_evidence.record_source_evidence("https://example.com/remote", {
            "raw_content": "Orca runs agents remotely over SSH and shows diffs for review.\n",
        })
    state = {"sources": [{"url": records[0]["url"]}], "source_evidence": records}
    condition = {"prerequisites": [], "prerequisites_absent_reason": "No separate prerequisite is stated.",
                 "conditions": [{"condition": "Remote agent execution can use SSH.", "source": passage(1, 1)}]}
    decision = approved(warnings=[warning], support=[{"claim_id": 1, "evidence": [passage(1, 1)]}])
    checks = {"checks": [{"claim_id": 1, "issue": "", "warning": warning}]}
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[response(item) for item in
                                                         (condition, decision, checks)]))
    result = asyncio.run(review_report(model, state, report))
    assert result["passed"] and result["issues"] == [] and result["source_support"]
    assert warning in result["warnings"]
    for call in model.ainvoke.await_args_list[1:]:
        prompt = call.args[0][0].content
        assert "审核按已有材料的实质含义判断" in prompt
        assert "关键权限风险" in prompt and "跨对象扩展来源结论" in prompt


def large_state(monkeypatch, *, protect=False):
    monkeypatch.setattr(source_evidence, "WRITER_LIMIT", 8000)
    with source_evidence.capture_source_evidence() as records:
        for i in range(4):
            body = ("Overview\n" + "x" * 3200 + "\n" + "The option creates a copy.\n" + "y" * 1800
                    if i == 0 else "background " * 600)
            source_evidence.record_source_evidence(f"https://a.test/{i}", {
                "raw_content": body, "retrieval": "specified_url" if protect and i else "search",
            })
    return {"sources": [{"url": record["url"]} for record in records], "source_evidence": records}


def test_command_definition_precedes_first_visible_mention_and_is_not_proof(monkeypatch):
    monkeypatch.setattr(source_evidence, "WRITER_LIMIT", 8000)
    url = "https://a.test/guide"
    text = ("x" * 1490 + "\nUse `--worktree` to create a directory.\n" + "." * 2200
            + "\nlaunch_option --worktree\n" + "b" * 3000)
    with source_evidence.capture_source_evidence() as records:
        source_evidence.record_source_evidence(url, {"raw_content": text})
        for i in range(3):
            source_evidence.record_source_evidence(f"https://a.test/bg{i}", {"raw_content": "b" * 5000})
    state = {"sources": [{"url": item["url"]} for item in records], "source_evidence": records,
             "notes": [f"launch_option [1]\n[1] {url}"]}
    before = source_evidence.report_evidence(state)
    assert "to create" not in before["sources"][0]["text"]
    report = f"launch_option `--worktree` creates a directory.[1]\n### 来源\n[1] {url}"
    after = source_evidence.report_evidence(state, report)
    page = after["sources"][0]
    assert "to create" in page["text"] and "launch_option" in page["text"]
    assert page["text"] == text[page["start"]:page["end"]]
    assert sum(len(item["text"]) for item in after["sources"]) == 8000
    assert source_evidence.report_evidence(state) == before


def test_distant_definition_uses_separate_lines_in_the_same_version(monkeypatch):
    from deep_research.report_review import SourcePassage, source_anchor

    monkeypatch.setattr(source_evidence, "WRITER_LIMIT", 4000)
    url = "https://trial.test/cli"
    body = "Overview\n" + "x" * 8200 + "\n--example creates a directory.\n" + "z" * 1700
    with source_evidence.capture_source_evidence() as records:
        source_evidence.record_source_evidence(url, {"raw_content": body})
        source_evidence.record_source_evidence("https://trial.test/bg", {"raw_content": "." * 5000})
    report = f"Overview[1]\n### 来源\n[1] {url}"
    query = {(url, records[0]["body_sha256"]): "Find the --example flag"}
    state = {"sources": [{"url": item["url"]} for item in records], "source_evidence": records}
    original = source_evidence.report_evidence(state, report)
    expanded = source_evidence.report_evidence({**state, "_archive_queries": query}, report)
    assert sum(len(r["text"]) for r in expanded["sources"]) == 4000
    first, _, extra = expanded["sources"]
    assert first == original["sources"][0] and first["end"] < extra["start"]
    assert first["body_sha256"] == extra["body_sha256"] == records[0]["body_sha256"]
    assert extra["text"] == body[extra["start"]:extra["end"]]
    line = next(i for i, value in enumerate(extra["text"].splitlines(), 1) if "--example" in value)
    anchor = source_anchor(SourcePassage(source_id=3, start_line=line, end_line=line), expanded, "", "stop")
    assert anchor["start"] == body.index("--example")
    assert source_excerpt(anchor, expanded).strip() == "--example creates a directory."
    wrong = {(url, "a" * 64): "Find the --example flag"}
    assert source_evidence.report_evidence({**state, "_archive_queries": wrong}, report) == original


@pytest.mark.parametrize("mode", ["supported", "still_missing", "protected", "no_budget", "different_version"])
def test_archive_recheck_is_bounded_and_never_treats_a_keyword_as_support(monkeypatch, mode):
    state = large_state(monkeypatch, protect=mode == "protected")
    report = "Overview 创建副本。[1]\n### 来源\n[1] https://a.test/0"
    if mode == "different_version":
        # An unaccepted URL with a matching phrase is never eligible for the recheck.
        state["source_evidence"][0]["text"] = "Overview\nUnknown."
        state["source_evidence"][0]["end"] = len("Overview\nUnknown.")
        state["source_evidence"][0]["truncated"] = True
    if mode == "no_budget":
        monkeypatch.setattr("deep_research.report_review.MAX_REVIEW_MODEL_READS", 3)
    context = ReportReviewContext()
    state["_report_review_context"] = context
    gap = {"passed": False, "issues": ["Creation not established."],
           "evidence_gaps": [{"claim_id": 1, "source_id": 1}]}
    selected = {"prerequisites": [{"condition": "Scope", "source": passage(1, 1)}], "conditions": []}
    answers = [response(selected), response(gap)]
    if mode == "supported":
        answers += [response(approved(support=[{"claim_id": 1, "evidence": [passage(3, 3)]}])), excerpt_checks(1)]
    elif mode == "still_missing":
        answers.append(response(gap))
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=answers))
    result = asyncio.run(review_report(model, state, report))
    assert model.ainvoke.await_count == len(answers)
    assert result["passed"] == (mode == "supported")
    if mode in {"supported", "still_missing"}:
        assert result["archive_check"]["status"] == "rechecked"
        assert "The option creates" not in model.ainvoke.await_args_list[1].args[0][1].content
        assert "The option creates" in model.ainvoke.await_args_list[2].args[0][1].content
    else:
        assert result["archive_check"]["status"] == (
            "budget_exhausted" if mode == "no_budget" else "no_additional_context"
        )
    if mode == "supported":
        anchor = result["source_support"][0]["evidence"][0]
        assert source_excerpt(anchor, {"sources": state["source_evidence"]}) == "The option creates a copy.\n"
        assert anchor["body_sha256"] == state["source_evidence"][0]["body_sha256"]
