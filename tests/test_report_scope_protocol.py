"""Unfamiliar author boundaries require two complete, independently typed decisions."""

import asyncio
import copy
import hashlib
import json
from collections import Counter
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage

from deep_research import report_review
from deep_research.report_claims import parse_claims, report_claims, scope_candidates_to_recheck
from deep_research.report_repair import ClaimRevision
from deep_research.report_review import (
    ExcerptReview, GroundedReviewDecision, ReportReviewContext, ReportReviewFormatError,
    review_record, review_report, review_source_excerpts, source_anchor,
)
from deep_research.report_scope import author_scope_candidate, is_scope_note
from deep_research.source_evidence import report_evidence
from tests.test_report_review_support import passage, review_state, selection_payload
from tests.test_report_scope import AUTHOR_BOUNDARIES, FACT, NOTE, REF


BOUNDARY = ("本报告只比较部署与连接、并发写入与事务、备份恢复、适用工作负载及限制；"
            "不对性能或成本作优劣判断，也不做无同负载实测的排名。")


def sha(value):
    if not isinstance(value, str):
        value = json.dumps(value, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(value.encode()).hexdigest()


def answer(payload, *, complete=True):
    return AIMessage(content=json.dumps(payload, ensure_ascii=False),
                     response_metadata={"finish_reason": "stop"} if complete else {})


def material(scope=BOUNDARY):
    return scope + "\n\n" + FACT + REF


def decisions():
    first = {"passed": True, "issues": [],
             "condition_coverage": [{"condition_id": 1, "claim_ids": [2]}],
             "support": [{"claim_id": 1, "support_kind": "report_scope", "evidence": []},
                         {"claim_id": 2, "evidence": [passage()]}]}
    second = {"checks": [{"claim_id": 1, "support_kind": "report_scope", "issue": ""},
                          {"claim_id": 2, "issue": ""}]}
    return first, second


def reader(first=None, second=None, *, complete=True, selection=True):
    default_first, default_second = decisions()
    values = [first if first is not None else default_first,
              second if second is not None else default_second]
    if selection:
        values.insert(0, selection_payload())
    return SimpleNamespace(ainvoke=AsyncMock(side_effect=[answer(value, complete=complete) for value in values]))


def store(values):
    def saved(key, *value):
        if value:
            values[key] = value[0]
        return values.get(key)
    return saved


def run(model, report=None, *, state=None, context=None):
    state = review_state() if state is None else state
    if context is not None:
        state = {**state, "_report_review_context": context}
    return asyncio.run(review_report(model, state, material() if report is None else report))


@pytest.mark.parametrize("scope", [BOUNDARY, *AUTHOR_BOUNDARIES])
def test_two_explicit_types_bind_complete_decisions_and_replay_without_requests(scope):
    saved, context = {}, ReportReviewContext()
    context.saved_step = store(saved)
    model = reader()
    report = material(scope)
    result = run(model, report, context=context)
    assert result["passed"] and model.ainvoke.await_count == 3
    assert result["scope_review_version"] == 1
    assert set(context.step_seconds) == {"source_conditions", "claim_review", "excerpt_review"}
    note, fact = result["source_support"]
    assert note["scope_note"] and not note["evidence"] and "scope_candidate" not in note
    assert fact["evidence"] and fact["claim_id"] == 2
    receipt = note["scope_verification"]
    assert receipt["version"] == 1 and receipt["report_sha256"] == sha(report)
    claim = GroundedReviewDecision.model_validate(saved[receipt["claim_receipt_key"]])
    excerpt = ExcerptReview.model_validate(saved[receipt["excerpt_receipt_key"]])
    assert claim.support[0].support_kind == excerpt.checks[0].support_kind == "report_scope"
    assert receipt["claim_decision_sha256"] == sha(claim.model_dump(mode="json"))
    assert receipt["excerpt_decision_sha256"] == sha(excerpt.model_dump(mode="json"))
    assert note["claim_sha256"] == sha(scope)
    assert author_scope_candidate(scope) and not is_scope_note(scope)
    again = ReportReviewContext()
    again.saved_step = store(saved)
    no_model = SimpleNamespace(ainvoke=AsyncMock(side_effect=AssertionError("No fresh read allowed")))
    replay = run(no_model, report, context=again)
    assert replay["passed"] and replay["source_support"] == result["source_support"]
    assert (again.requests, no_model.ainvoke.await_count) == (0, 0)


def test_changed_report_cannot_reuse_the_two_old_scope_receipts():
    saved, before = {}, ReportReviewContext()
    before.saved_step = store(saved)
    original = run(reader(), context=before)
    changed_report = material(BOUNDARY.replace("备份恢复", "内存布局"))
    after = ReportReviewContext()
    after.saved_step = store(saved)
    model = reader(selection=False)
    changed = run(model, changed_report, context=after)
    assert changed["passed"] and after.requests == model.ainvoke.await_count == 2
    old = original["source_support"][0]["scope_verification"]
    new = changed["source_support"][0]["scope_verification"]
    assert new["report_sha256"] == sha(changed_report) != old["report_sha256"]
    assert new["claim_step_sha256"] != old["claim_step_sha256"]
    assert new["excerpt_step_sha256"] != old["excerpt_step_sha256"]


def test_changed_complete_first_decision_requires_a_new_independent_check():
    saved, before = {}, ReportReviewContext()
    before.saved_step = store(saved)
    original = run(reader(), context=before)
    old = original["source_support"][0]["scope_verification"]
    saved[old["claim_step_sha256"]]["warnings"] = ["范围说明可更简练。"]
    after = ReportReviewContext()
    after.saved_step = store(saved)
    _, second = decisions()
    model = SimpleNamespace(ainvoke=AsyncMock(return_value=answer(second)))
    changed = run(model, context=after)
    new = changed["source_support"][0]["scope_verification"]
    assert changed["passed"] and after.requests == model.ainvoke.await_count == 1
    assert new["claim_step_sha256"] == old["claim_step_sha256"]
    assert new["claim_decision_sha256"] != old["claim_decision_sha256"]
    assert new["excerpt_step_sha256"] != old["excerpt_step_sha256"]


@pytest.mark.parametrize("field", ["kind", "evidence", "reply", "missing", "duplicate"])
def test_tampered_first_receipt_cannot_supply_scope_or_hide_a_fact(field):
    saved, before = {}, ReportReviewContext()
    before.saved_step = store(saved)
    result = run(reader(), context=before)
    receipt = result["source_support"][0]["scope_verification"]
    bad = copy.deepcopy(saved[receipt["claim_step_sha256"]])
    if field == "kind":
        bad["support"][1]["support_kind"] = "report_scope"
        bad["support"][1]["evidence"] = []
    elif field == "evidence":
        bad["support"][0]["evidence"] = [passage()]
    elif field == "reply":
        bad["support"][0]["task_reply_ids"] = [1]
    elif field == "missing":
        bad["support"].pop(0)
    else:
        bad["support"].append(copy.deepcopy(bad["support"][0]))
    saved[receipt["claim_step_sha256"]] = bad
    after = ReportReviewContext()
    after.format_retries = after.format_limit
    after.saved_step = store(saved)
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=AssertionError("No request for tampered receipt")))
    with pytest.raises(ReportReviewFormatError):
        run(model, context=after)
    assert (after.requests, model.ainvoke.await_count) == (0, 0)


@pytest.mark.parametrize("field", ["kind", "missing", "duplicate", "fact_kind"])
def test_tampered_independent_type_is_not_an_empty_issue_approval(field):
    saved, before = {}, ReportReviewContext()
    before.saved_step = store(saved)
    result = run(reader(), context=before)
    receipt = result["source_support"][0]["scope_verification"]
    bad = copy.deepcopy(saved[receipt["excerpt_step_sha256"]])
    if field == "kind":
        bad["checks"][0].pop("support_kind")
    elif field == "missing":
        bad["checks"].pop(0)
    elif field == "duplicate":
        bad["checks"].append(copy.deepcopy(bad["checks"][0]))
    else:
        bad["checks"][1]["support_kind"] = "report_scope"
    saved[receipt["excerpt_step_sha256"]] = bad
    after = ReportReviewContext()
    after.format_retries = after.format_limit
    after.saved_step = store(saved)
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=AssertionError("No request for tampered receipt")))
    with pytest.raises(ReportReviewFormatError):
        run(model, context=after)
    assert (after.requests, model.ainvoke.await_count) == (0, 0)


@pytest.mark.parametrize("scope", [BOUNDARY, *AUTHOR_BOUNDARIES])
def test_old_untyped_empty_support_is_a_gap_and_never_becomes_a_scope_note(scope):
    first, _ = decisions()
    first["support"][0].pop("support_kind")
    model = reader(first)
    result = run(model, material(scope))
    assert not result["passed"] and result["issue_claim_ids"] == [1]
    assert result["scope_review_version"] == 1
    assert "source_support" not in result and model.ainvoke.await_count == 2


@pytest.mark.parametrize("scope", [
    BOUNDARY, *AUTHOR_BOUNDARIES, "本文仅依据所引甲压倒乙文档作出判断。",
])
def test_independent_semantic_rejection_keeps_the_scope_candidate_blocked(scope):
    assert author_scope_candidate(scope) and not is_scope_note(scope)
    _, second = decisions()
    second["checks"][0]["issue"] = "话题混入了未经证明的实质前提。"
    model = reader(second=second)
    result = run(model, material(scope))
    assert not result["passed"] and result["issue_claim_ids"] == [1]
    assert "source_support" not in result and model.ainvoke.await_count == 3
    record = review_record(material(scope), "rejected", {"status": "completed", **result})
    assert record["claim_locations"][0]["kind"] == "scope_candidate"
    assert scope_candidates_to_recheck(material(scope), record) == []


def test_an_unfamiliar_predicate_requires_semantic_rejection_even_after_first_scope_typing():
    text = "本报告只比较甲压倒乙与调度策略。"
    assert author_scope_candidate(text) and not is_scope_note(text)
    _, second = decisions()
    second["checks"][0]["issue"] = "甲压倒乙是未证明的事实，不是纯研究名词。"
    model = reader(second=second)
    result = run(model, material(text))
    assert not result["passed"] and result["issue_claim_ids"] == [1]
    assert "source_support" not in result and model.ainvoke.await_count == 3


@pytest.mark.parametrize("bad", [
    "本文只比较甲支持离线与内存布局。",
    "本报告只比较采样策略，因为外界没有实测。",
    "本报告只比较感知范围 30% 与调度策略。",
    "本文仅讨论采样策略 [1]。",
    "本报告只比较假设甲支持离线与调度策略。",
    "本报告只比较采样策略；建议选择甲。",
])
def test_substantive_text_cannot_request_a_scope_support_type(bad):
    assert not author_scope_candidate(bad)
    model = reader()
    context = ReportReviewContext()
    context.format_retries = context.format_limit
    with pytest.raises(ReportReviewFormatError) as error:
        run(model, material(bad), context=context)
    assert error.value.diagnostics["validation_error_types"] == ["invalid_report_scope_support"]
    assert model.ainvoke.await_count == 2


@pytest.mark.parametrize("scope", [BOUNDARY, *AUTHOR_BOUNDARIES])
def test_noncomplete_first_decision_cannot_create_a_scope_receipt(scope):
    model = reader(complete=False)
    context = ReportReviewContext()
    with pytest.raises(ReportReviewFormatError) as error:
        run(model, material(scope), context=context)
    assert error.value.diagnostics["validation_error_types"] == ["incomplete_report_scope_review"]
    assert model.ainvoke.await_count == 2
    assert context.format_retries == 0


@pytest.mark.parametrize("scope", [BOUNDARY, *AUTHOR_BOUNDARIES])
def test_noncomplete_independent_decision_cannot_confirm_the_scope_type(scope):
    first, second = decisions()
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[answer(selection_payload()), answer(first),
                                                         answer(second, complete=False)]))
    context = ReportReviewContext()
    with pytest.raises(ReportReviewFormatError) as error:
        run(model, material(scope), context=context)
    assert error.value.diagnostics["validation_error_types"] == ["incomplete_report_scope_review"]
    assert model.ainvoke.await_count == 3
    assert context.format_retries == 0


@pytest.mark.parametrize("step", ["claim", "excerpt"])
def test_new_type_errors_use_one_safe_correction_with_the_identical_input(step):
    first, second = decisions()
    bad = copy.deepcopy(first if step == "claim" else second)
    if step == "claim":
        bad["support"][0]["evidence"] = [passage()]
        bad["warnings"] = ["RAW_SCOPE_RESPONSE_MUST_NOT_BE_ECHOED"]
        values = (selection_payload(), bad, first, second)
        pair = (1, 2)
    else:
        bad["checks"][0].pop("support_kind")
        bad["checks"][0]["warning"] = "RAW_SCOPE_RESPONSE_MUST_NOT_BE_ECHOED"
        values = (selection_payload(), first, bad, second)
        pair = (2, 3)
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[answer(value) for value in values]))
    context = ReportReviewContext()
    result = run(model, context=context)
    assert result["passed"] and (context.reads, context.requests, context.format_retries) == (3, 4, 1)
    initial, corrected = (model.ainvoke.await_args_list[n].args[0] for n in pair)
    assert initial[-1].content == corrected[-1].content
    assert "RAW_SCOPE_RESPONSE_MUST_NOT_BE_ECHOED" not in corrected[0].content
    assert "不能" in corrected[0].content and result["source_support"][0]["scope_note"]
    assert "仅编号 [1]" in corrected[0].content


@pytest.mark.parametrize("step", ["claim", "excerpt"])
def test_the_third_invalid_type_stops_after_two_format_corrections(step):
    first, second = decisions()
    bad = copy.deepcopy(first if step == "claim" else second)
    if step == "claim":
        bad["support"][0]["evidence"] = [passage()]
        values = (selection_payload(), bad, bad, bad)
        error_type, requests = "invalid_report_scope_support", 4
    else:
        bad["checks"][0].pop("support_kind")
        values = (selection_payload(), first, bad, bad, bad)
        error_type, requests = "invalid_excerpt_support_kind", 5
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[answer(value) for value in values]))
    context = ReportReviewContext()
    with pytest.raises(ReportReviewFormatError) as error:
        run(model, context=context)
    assert error.value.diagnostics["validation_error_types"] == [error_type]
    assert context.requests == model.ainvoke.await_count == requests and context.format_retries == 2


@pytest.mark.parametrize("step", ["claim", "excerpt"])
def test_an_invalid_cached_type_is_preserved_with_a_separate_corrected_receipt(step):
    saved, before = {}, ReportReviewContext()
    before.saved_step = store(saved)
    original = run(reader(), context=before)
    receipt = original["source_support"][0]["scope_verification"]
    key = receipt["claim_step_sha256" if step == "claim" else "excerpt_step_sha256"]
    bad = copy.deepcopy(saved[key])
    first, second = decisions()
    if step == "claim":
        bad["support"][0]["evidence"] = [passage()]
        values = (first, second)
    else:
        bad["checks"][0].pop("support_kind")
        values = (second,)
    saved[key] = copy.deepcopy(bad)
    after = ReportReviewContext()
    after.saved_step = store(saved)
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[answer(value) for value in values]))
    changed = run(model, context=after)
    assert changed["passed"] and after.format_retries == 1
    assert after.requests == model.ainvoke.await_count == len(values)
    assert saved[key] == bad and "validated_review_v1:" + key in saved
    note = changed["source_support"][0]["scope_verification"]
    actual_key = note["claim_receipt_key" if step == "claim" else "excerpt_receipt_key"]
    assert actual_key == "validated_review_v1:" + key
    assert sha(saved[actual_key]) == note["claim_decision_sha256" if step == "claim" else "excerpt_decision_sha256"]
    again = ReportReviewContext()
    again.saved_step = store(saved)
    no_model = SimpleNamespace(ainvoke=AsyncMock(side_effect=AssertionError("Corrected cache must replay")))
    replay = run(no_model, context=again)
    assert replay["passed"] and again.requests == no_model.ainvoke.await_count == 0


@pytest.mark.parametrize("step", ["claim", "excerpt"])
def test_exhausted_format_allowance_cannot_request_a_type_correction(step):
    first, second = decisions()
    if step == "claim":
        first["support"][0]["evidence"] = [passage()]
        requests = 2
    else:
        second["checks"][0].pop("support_kind")
        requests = 3
    model = reader(first, second)
    context = ReportReviewContext()
    context.format_retries = context.format_limit
    with pytest.raises(ReportReviewFormatError):
        run(model, context=context)
    assert context.requests == model.ainvoke.await_count == requests
    assert context.format_retries == context.format_limit


@pytest.mark.parametrize("step", ["claim", "excerpt"])
@pytest.mark.parametrize("repairs", [1, 2])
def test_a_type_correction_cannot_erase_an_existing_critical_finding(step, repairs):
    first, second = decisions()
    issue = "原决定已指出实质事实错误。"
    if step == "claim":
        bad = copy.deepcopy(first)
        bad.update(passed=False, issues=[issue], issue_claim_ids=[2])
        bad["support"][0]["evidence"] = [passage()]
        values = (selection_payload(), *[bad] * repairs, first)
        target = 2
    else:
        bad = copy.deepcopy(second)
        bad["checks"][0].pop("support_kind")
        bad["checks"][0]["issue"] = issue
        values = (selection_payload(), first, *[bad] * repairs, second)
        target = 1
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[answer(value) for value in values]))
    context = ReportReviewContext()
    result = run(model, context=context)
    assert not result["passed"] and result["issue_claim_ids"] == [target]
    assert issue in result["issues"][0] and "source_support" not in result
    assert context.format_retries == repairs and model.ainvoke.await_count == len(values)
    assert issue not in model.ainvoke.await_args_list[-1].args[0][0].content


@pytest.mark.parametrize("mode", ["changed_location", "same_text_two_locations"])
def test_a_type_correction_preserves_each_original_critical_location(mode):
    first, _ = decisions()
    first["support"].append({"claim_id": 3, "evidence": [passage(3, 3)]})
    issue = "遗漏了影响结论的实质适用条件。"
    bad, corrected = copy.deepcopy(first), copy.deepcopy(first)
    bad["support"][0]["evidence"] = [passage()]
    if mode == "changed_location":
        bad.update(passed=False, issues=[issue], issue_claim_ids=[2])
        corrected.update(passed=False, issues=[issue], issue_claim_ids=[3])
        expected = [3, 2]
    else:
        bad.update(passed=False, issues=[issue, issue], issue_claim_ids=[2, 3])
        expected = [2, 3]
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[answer(value) for value in
                                                         (selection_payload(), bad, corrected)]))
    context = ReportReviewContext()
    report = BOUNDARY + "\n\n" + FACT + "\n\n密封需检查。[1]" + REF
    result = run(model, report, context=context)
    assert not result["passed"] and result["issue_claim_ids"] == expected
    assert result["issues"] == [issue, issue] and "source_support" not in result
    assert context.requests == model.ainvoke.await_count == 3 and context.format_retries == 1


def test_a_type_correction_rejects_when_twelve_findings_cannot_preserve_an_original_location():
    first, _ = decisions()
    issue = "必须保留原断言的实质错误。"
    bad = copy.deepcopy(first)
    bad.update(passed=False, issues=[issue], issue_claim_ids=[2])
    bad["support"][0]["evidence"] = [passage()]
    corrected = copy.deepcopy(first)
    corrected.update(passed=False, issues=[f"其他严重错误 {n}。" for n in range(12)], issue_claim_ids=[2] * 12)
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[answer(value) for value in
                                                         (selection_payload(), bad, corrected)]))
    context = ReportReviewContext()
    with pytest.raises(ReportReviewFormatError) as error:
        run(model, context=context)
    assert error.value.diagnostics["validation_error_types"] == ["scope_correction_dropped_findings"]
    assert context.requests == model.ainvoke.await_count == 3 and context.format_retries == 1


def test_scope_receipt_identity_failure_is_local_and_cannot_request_correction():
    report = material()
    claims = report_claims(report)
    support = [{"claim_id": 1, "claim_sha256": sha(BOUNDARY), "evidence": [], "scope_candidate": True,
                "scope_verification": {"version": 1, "report_sha256": "0" * 64,
                                       "claim_step_sha256": "1" * 64, "claim_receipt_key": "1" * 64,
                                       "claim_decision_sha256": "2" * 64}}]
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=AssertionError("Identity mismatch is local")))
    context = ReportReviewContext()
    with pytest.raises(ReportReviewFormatError) as error:
        asyncio.run(review_source_excerpts(model, claims[:1], support, report_evidence(review_state()),
                                          context, {"warnings": [], "suggestions": []}, report=report))
    assert error.value.diagnostics["validation_error_types"] == ["invalid_report_scope_receipt"]
    assert (context.requests, context.format_retries, model.ainvoke.await_count) == (0, 0, 0)


def test_scope_can_neither_supply_a_condition_nor_publish_a_scope_only_report():
    first, _ = decisions()
    first["condition_coverage"][0]["claim_ids"] = [1]
    context = ReportReviewContext()
    context.format_retries = context.format_limit
    model = reader(first)
    with pytest.raises(ReportReviewFormatError) as error:
        run(model, context=context)
    assert error.value.diagnostics["validation_error_types"] == ["invalid_condition_coverage"]
    assert model.ainvoke.await_count == 2
    unused = SimpleNamespace(ainvoke=AsyncMock(side_effect=AssertionError("Scope alone has no report")))
    alone = run(unused, BOUNDARY)
    assert not alone["passed"] and unused.ainvoke.await_count == 0


def test_scope_support_does_not_resolve_a_failed_task():
    state = {**review_state(), "active_research_id": "r", "active_turn_id": "t",
             "supervisor_status": "partial",
             "research_errors": [{"code": "researcher_failed", "task_id": "failed",
                                  "node": "supervisor_subgraph", "follow_up_task_ids": ["later"]}],
             "research_events": [{"task_id": task, "research_id": "r", "turn_id": "t", "round": n,
                                  "kind": kind, "topic": "Salt water"}
                                 for task, n, outcome in (("failed", 1, "failed"), ("later", 2, "completed"))
                                 for kind in ("delegated", outcome)]}
    state["source_evidence"][0]["task_uses"] = [{"consumer_task_id": "later", "consumer_turn_id": "t"}]
    first, _ = decisions()
    first["task_coverage"] = [{"task_id": "failed", "follow_up_task_id": "later", "claim_ids": [1]}]
    result = run(reader(first), state=state)
    assert result["passed"] and result.get("task_coverage") == []


def test_a_factual_heading_cannot_disappear_before_a_scope_candidate():
    title = "## 假设甲支持离线\n\n"
    report = title + material()
    heading, scope, fact = parse_claims(report)
    assert heading.kind == "heading" and scope.kind == "scope_candidate" and fact.claim_id == 3
    first = {"passed": True, "issues": [], "condition_coverage": [{"condition_id": 1, "claim_ids": [3]}],
             "support": [{"claim_id": 1, "evidence": [passage()]},
                         {"claim_id": 2, "support_kind": "report_scope", "evidence": []},
                         {"claim_id": 3, "evidence": [passage()]}]}
    second = {"checks": [{"claim_id": 1, "issue": "标题假设没有原文依据。"},
                          {"claim_id": 2, "support_kind": "report_scope", "issue": ""},
                          {"claim_id": 3, "issue": ""}]}
    result = run(reader(first, second), report)
    assert not result["passed"] and result["issue_claim_ids"] == [1]


def test_inline_factual_label_invalidates_the_raw_scope_candidate_type():
    report = "**甲支持离线。** " + material()
    first = {"passed": True, "issues": [], "condition_coverage": [{"condition_id": 1, "claim_ids": [3]}],
             "support": [{"claim_id": 2, "support_kind": "report_scope", "evidence": []},
                         {"claim_id": 3, "evidence": [passage()]}]}
    model = reader(first)
    context = ReportReviewContext()
    context.format_retries = context.format_limit
    with pytest.raises(ReportReviewFormatError) as error:
        run(model, report, context=context)
    assert error.value.diagnostics["validation_error_types"] == ["invalid_report_scope_support"]
    assert model.ainvoke.await_count == 2


def test_scope_receipt_binds_the_full_decision_before_compatible_note_filtering():
    saved, context = {}, ReportReviewContext()
    context.saved_step = store(saved)
    first, second = decisions()
    first["support"].append({"claim_id": 3, "evidence": []})
    report = BOUNDARY + "\n\n" + FACT + "\n" + NOTE + REF
    result = run(reader(first, second), report, context=context)
    receipt = result["source_support"][0]["scope_verification"]
    complete = saved[receipt["claim_step_sha256"]]
    assert result["passed"] and len(complete["support"]) == 3
    assert receipt["claim_decision_sha256"] == sha(complete)
    assert result["source_support"][2]["scope_note"]


def test_naked_scope_note_and_old_heading_free_fact_hash_are_not_reusable():
    report = "# 工具对比\n\n## 范围与判断边界\n" + BOUNDARY + "\n" + FACT + "\n密封需检查。[1]" + REF
    claims = parse_claims(report)
    note, fact, target = claims
    evidence = report_evidence(review_state())
    anchor = source_anchor(GroundedReviewDecision.model_validate(decisions()[0]).support[1].evidence[0],
                           evidence, "", "stop")
    verified = [{"claim_id": 1, "claim_sha256": sha(note.text), "scope_note": True, "evidence": []},
                {"claim_id": 2, "claim_sha256": sha(FACT), "evidence": [anchor]}]
    plan = ClaimRevision(report, {3: (target.start, target.end)}, [], verified, [])
    revised = report[:target.start] + "内部密封需检查。[1]" + report[target.end:]
    assert fact.text != FACT and fact.text.endswith(FACT)
    assert plan.reusable(revised, report_claims(revised), evidence) == {}


class BatchReader:
    def __init__(self):
        self.calls = Counter()
        self.messages = []

    async def ainvoke(self, messages):
        self.messages.append(messages)
        content = messages[-1].content
        if "<Verified sources>" in content:
            self.calls["whole"] += 1
            group = json.loads(content.split("<Claims to check>")[1].split("</Claims to check>")[0])
            verified = json.loads(content.split("<Verified sources>")[1].split("</Verified sources>")[0])
            ids = {c["claim_id"] for c in group}
            assert {str(cid) for cid in ids} == set(verified)
            if "<Report scope notes>" in content:
                notes = json.loads(content.split("<Report scope notes>")[1].split("</Report scope notes>")[0])
                assert ids.isdisjoint(c["claim_id"] for c in notes)
            payload = {"passed": True, "issues": [],
                       "condition_coverage": [{"condition_id": 1, "claim_ids": [group[0]["claim_id"]]}]}
        elif "<Claim source excerpts>" in content:
            self.calls["excerpt"] += 1
            group = json.loads(content.split("<Claim source excerpts>")[1].split("</Claim source excerpts>")[0])
            payload = {"checks": [{"claim_id": c["claim_id"], "issue": "",
                                   **({"support_kind": c["support_kind"]} if "support_kind" in c else {})}
                                  for c in group]}
        elif "<Claims to check>" in content:
            self.calls["claim"] += 1
            group = json.loads(content.split("<Claims to check>")[1].split("</Claims to check>")[0])
            candidates = (json.loads(content.split("<Report scope candidates>")[1]
                                    .split("</Report scope candidates>")[0])
                          if "<Report scope candidates>" in content else {})
            payload = {"passed": True, "issues": [], "support": [
                {"claim_id": c["claim_id"],
                 **({"support_kind": "report_scope"} if str(c["claim_id"]) in candidates else {}),
                 "evidence": [] if str(c["claim_id"]) in candidates else [passage()]} for c in group]}
        else:
            self.calls["selection"] += 1
            payload = selection_payload()
        return answer(payload)


@pytest.mark.parametrize("scope", AUTHOR_BOUNDARIES)
@pytest.mark.parametrize("position", [0, 18])
def test_author_evidence_boundary_preserves_all_spans_and_only_types_its_current_batch(scope, position):
    paragraphs = [FACT] * 22
    paragraphs.insert(position, scope)
    report = "\n\n".join(paragraphs) + REF
    expected, cursor = [], 0
    for cid, text in enumerate(paragraphs, 1):
        expected.append((cid, cursor, cursor + len(text), text))
        cursor += len(text) + 2
    parsed = parse_claims(report)
    assert [(claim.claim_id, claim.start, claim.end, report[claim.start:claim.end])
            for claim in parsed] == expected
    candidate_id = position + 1
    assert [claim.claim_id for claim in parsed if claim.kind == "scope_candidate"] == [candidate_id]
    assert [claim.text for claim in parsed] == paragraphs
    saved, context, model = {}, ReportReviewContext(), BatchReader()
    context.saved_step = store(saved)
    result = run(model, report, context=context)
    assert result["passed"] and result["review_batches"] == 3
    assert model.calls == Counter(selection=1, claim=3, excerpt=3, whole=1)
    assert result["review_requests"] == result["review_model_reads"] == 8
    support = result["source_support"]
    assert {item["claim_id"] for item in support} == set(range(1, 24))
    assert [item["claim_id"] for item in support if item.get("scope_note")] == [candidate_id]
    note = next(item for item in support if item["claim_id"] == candidate_id)
    assert not note["evidence"] and note["claim_sha256"] == sha(scope)
    receipt = note["scope_verification"]
    for step, field in (("claim", "support"), ("excerpt", "checks")):
        decision = saved[receipt[step + "_receipt_key"]]
        assert sha(decision) == receipt[step + "_decision_sha256"]
        assert next(item for item in decision[field] if item["claim_id"] == candidate_id)["support_kind"] == "report_scope"
    for tag in ("Claims to check", "Claim source excerpts"):
        steps = [messages for messages in model.messages
                 if f"<{tag}>" in messages[-1].content and "<Verified sources>" not in messages[-1].content]
        assert len(steps) == 3
        for messages in steps:
            prompt, content = (message.content for message in messages)
            group = json.loads(content.split(f"<{tag}>")[1].split(f"</{tag}>")[0])
            candidate_present = any(item["claim_id"] == candidate_id for item in group)
            assert ("support_kind" in prompt) == candidate_present
            assert ("report_scope" in prompt) == candidate_present
            if tag == "Claims to check":
                assert ("<Report scope candidates>" in content) == candidate_present
        assert sum("report_scope" in messages[0].content for messages in steps) == 1


def test_archive_recheck_cannot_publish_scope_with_an_unsaved_first_decision():
    saved, context = {}, ReportReviewContext()
    context.saved_step = store(saved)

    class MissingSibling(BatchReader):
        def __init__(self):
            super().__init__()
            self.failed = self.excerpt_failed = False
            self.targets = ()

        async def ainvoke(self, messages):
            response = await super().ainvoke(messages)
            content = messages[-1].content
            payload = json.loads(response.content)
            if "<Claims to check>" in content and "<Verified sources>" not in content:
                group = json.loads(content.split("<Claims to check>")[1].split("</Claims to check>")[0])
                ids = [claim["claim_id"] for claim in group]
                if 1 in ids and not self.failed:
                    self.targets = tuple(sorted(cid for cid in ids if cid != 1)[:2])
                    assert len(self.targets) == 2
                    next(item for item in payload["support"] if item["claim_id"] == self.targets[0])["evidence"] = []
                    self.failed = True
            elif "<Claim source excerpts>" in content and not self.excerpt_failed and self.targets:
                for check in payload["checks"]:
                    if check["claim_id"] == self.targets[1]:
                        check["issue"] = "此项还需复查同页剩余原文。"
                        self.excerpt_failed = True
            return answer(payload)

    model = MissingSibling()
    report = BOUNDARY + "\n\n" + "\n".join(f"盐水适用场景 {n}。[1]" for n in range(9)) + REF
    result = run(model, report, context=context)
    assert result["passed"] and model.failed and model.excerpt_failed
    receipt = result["source_support"][0]["scope_verification"]
    first = saved[receipt["claim_receipt_key"]]
    second = saved[receipt["excerpt_receipt_key"]]
    assert sha(first) == receipt["claim_decision_sha256"]
    assert sha(second) == receipt["excerpt_decision_sha256"]
    assert next(item for item in first["support"] if item["claim_id"] == 1)["support_kind"] == "report_scope"
    assert next(item for item in second["checks"] if item["claim_id"] == 1)["support_kind"] == "report_scope"
    assert result["archive_check"]["status"] == "rechecked"


def test_factual_archive_retry_in_a_scope_report_uses_the_ordinary_protocol():
    saved, context = {}, ReportReviewContext()
    context.saved_step = store(saved)

    class FactualGap(BatchReader):
        target = None

        async def ainvoke(self, messages):
            response = await super().ainvoke(messages)
            if "<Claim source excerpts>" in messages[-1].content and self.target is None:
                group = json.loads(messages[-1].content.split("<Claim source excerpts>")[1]
                                   .split("</Claim source excerpts>")[0])
                if any(claim.get("support_kind") == "report_scope" for claim in group):
                    self.target = next(claim["claim_id"] for claim in group if claim["claim_id"] != 1)
                    payload = json.loads(response.content)
                    next(check for check in payload["checks"] if check["claim_id"] == self.target)["issue"] = (
                        "此项需核对同版原文的剩余上下文。"
                    )
                    return answer(payload)
            return response

    model = FactualGap()
    report = BOUNDARY + "\n\n" + "\n".join(f"盐水适用场景 {n}。[1]" for n in range(9)) + REF
    result = run(model, report, context=context)
    assert result["passed"] and model.target is not None and result["archive_check"]["status"] == "rechecked"
    retries = [messages for messages in model.messages if "原文复查。只对照本次所见原文" in messages[-1].content]
    assert len(retries) == 1
    retry = retries[0]
    targets = json.loads(retry[-1].content.split("<Claims to check>")[1].split("</Claims to check>")[0])
    assert [claim["claim_id"] for claim in targets] == [model.target]
    assert "support_kind" not in retry[0].content and "report_scope" not in retry[0].content
    assert "<Report scope candidates>" not in retry[-1].content
    assert sum("report_scope" in messages[0].content for messages in model.messages) == 2
    receipt = result["source_support"][0]["scope_verification"]
    assert sha(saved[receipt["claim_receipt_key"]]) == receipt["claim_decision_sha256"]
    assert sha(saved[receipt["excerpt_receipt_key"]]) == receipt["excerpt_decision_sha256"]


@pytest.mark.parametrize("scope", [NOTE, BOUNDARY])
def test_b10_known_and_unfamiliar_scopes_fit_the_same_existing_two_reads_per_batch(scope):
    report = scope + "\n\n" + "\n".join(f"盐水适用场景 {n}。[1]" for n in range(76)) + REF
    model = BatchReader()
    result = run(model, report)
    assert result["passed"] and result["review_batches"] == 10
    assert model.calls == Counter(selection=1, claim=10, excerpt=10, whole=1)
    assert result["review_requests"] == result["review_model_reads"] == 22
    assert result["review_budget"]["seconds"] == 1800
    assert "revision_allocation" not in result["review_budget"]
    assert len(result["source_support"]) == 77
    assert result["source_support"][0]["scope_note"] and not result["source_support"][0]["evidence"]
    if scope == NOTE:
        assert "scope_review_version" not in result
        assert "scope_verification" not in result["source_support"][0]
    else:
        assert result["scope_review_version"] == 1
        assert result["source_support"][0]["scope_verification"]["version"] == 1
    claim_steps = [messages for messages in model.messages
                   if "<Claims to check>" in messages[-1].content and "<Verified sources>" not in messages[-1].content]
    excerpt_steps = [messages for messages in model.messages if "<Claim source excerpts>" in messages[-1].content]
    assert len(claim_steps) == len(excerpt_steps) == 10
    for messages in claim_steps:
        candidates = "<Report scope candidates>" in messages[-1].content
        assert ("support_kind" in messages[0].content) == candidates
        assert ("report_scope" in messages[0].content) == candidates
        assert ("作者范围句法候选" in messages[0].content) == candidates
    for messages in excerpt_steps:
        candidates = '"support_kind": "report_scope"' in messages[-1].content
        assert ("support_kind" in messages[0].content) == candidates
        assert ("report_scope" in messages[0].content) == candidates
        assert ("第一步提出的类型" in messages[0].content) == candidates
    assert sum("report_scope" in messages[0].content for messages in claim_steps) == int(scope == BOUNDARY)
    assert sum("report_scope" in messages[0].content for messages in excerpt_steps) == int(scope == BOUNDARY)


@pytest.mark.parametrize("schema", [
    report_review.ClaimSupport, GroundedReviewDecision, report_review.BatchDecision,
    report_review.SupplementReviewDecision, report_review.SupplementBatchDecision,
    report_review.ExcerptCheck, ExcerptReview,
])
def test_ordinary_schema_does_not_advertise_the_scope_protocol(schema):
    document = json.dumps(schema.model_json_schema(), ensure_ascii=False)
    assert "support_kind" not in document and "report_scope" not in document


@pytest.mark.parametrize("schema", [
    report_review.ScopeGroundedReviewDecision, report_review.ScopeBatchDecision,
    report_review.ScopeSupplementReviewDecision, report_review.ScopeSupplementBatchDecision,
    report_review.ScopeExcerptReview,
])
def test_candidate_schema_exposes_the_explicit_support_type(schema):
    document = json.dumps(schema.model_json_schema(), ensure_ascii=False)
    assert '"support_kind"' in document and '"report_scope"' in document


@pytest.mark.parametrize("scope", ["", NOTE])
def test_small_report_without_a_candidate_keeps_original_schema_and_prompts(scope):
    report = FACT + ("\n\n" + scope if scope else "") + REF
    first = {"passed": True, "issues": [], "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}],
             "support": [{"claim_id": 1, "evidence": [passage()]}]}
    second = {"checks": [{"claim_id": 1, "issue": ""}]}
    model = reader(first, second)
    result = run(model, report)
    assert result["passed"] and model.ainvoke.await_count == 3
    assert "scope_review_version" not in result and "scope_verification" not in result["source_support"][0]
    for call in model.ainvoke.await_args_list:
        prompt, content = (message.content for message in call.args[0])
        assert "support_kind" not in prompt and "report_scope" not in prompt
        assert "作者范围句法候选" not in prompt and "第一步提出的类型" not in prompt
        assert "<Report scope candidates>" not in content


def test_known_scope_local_revision_with_only_factual_pending_keeps_original_protocol():
    report = NOTE + "\n\n" + FACT + "\n\n密封需检查。[1]" + REF
    first = {"passed": True, "issues": [], "condition_coverage": [{"condition_id": 1, "claim_ids": [2]}],
             "support": [{"claim_id": 2, "evidence": [passage()]},
                         {"claim_id": 3, "evidence": [passage(3, 3)]}]}
    second = {"checks": [{"claim_id": 2, "issue": ""}, {"claim_id": 3, "issue": ""}]}
    context, state = ReportReviewContext(), review_state()
    original = run(reader(first, second), report, state=state, context=context)
    target = parse_claims(report)[2]
    repair = ClaimRevision(report, {3: (target.start, target.end)}, [], original["source_support"], [])
    revised = repair.apply(json.dumps({"edits": [{"claim_id": 3, "replacement": "内部密封可能需要检查。[1]"}]}))
    state["_claim_repair"] = repair
    payload = {"passed": True, "issues": [], "condition_coverage": [{"condition_id": 1, "claim_ids": [2]}],
               "support": [{"claim_id": 3, "evidence": [{**passage(3, 3),
                                                         "quote": "Internal seals may require inspection."}]}]}
    model = SimpleNamespace(ainvoke=AsyncMock(return_value=answer(payload)))
    result = run(model, revised, state=state, context=context)
    assert result["passed"] and result["reused_claim_ids"] == [2] and result["repaired_claim_ids"] == [3]
    assert model.ainvoke.await_count == 1 and "scope_review_version" not in result
    prompt, content = (message.content for message in model.ainvoke.await_args.args[0])
    assert "support_kind" not in prompt and "report_scope" not in prompt
    assert "<Report scope candidates>" not in content
    pending = json.loads(content.split("<Claims to check>")[1].split("</Claims to check>")[0])
    assert [claim["claim_id"] for claim in pending] == [3]


@pytest.mark.parametrize("step", ["claim", "excerpt"])
def test_hidden_scope_type_on_an_ordinary_fact_still_requires_one_correction(step):
    first = {"passed": True, "issues": [], "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}],
             "support": [{"claim_id": 1, "evidence": [passage()]}]}
    second = {"checks": [{"claim_id": 1, "issue": ""}]}
    bad = copy.deepcopy(first if step == "claim" else second)
    bad["support" if step == "claim" else "checks"][0]["support_kind"] = "report_scope"
    values = (selection_payload(), bad, first, second) if step == "claim" else (selection_payload(), first, bad, second)
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[answer(value) for value in values]))
    context = ReportReviewContext()
    result = run(model, FACT + REF, context=context)
    assert result["passed"] and context.format_retries == 1 and context.requests == 4
    assert result["source_support"][0]["evidence"] and not result["source_support"][0].get("scope_note")
    assert "scope_review_version" not in result
    pair = (1, 2) if step == "claim" else (2, 3)
    initial, corrected = (model.ainvoke.await_args_list[n].args[0] for n in pair)
    assert "support_kind" not in initial[0].content and "report_scope" not in initial[0].content
    assert initial[-1].content == corrected[-1].content and "仅编号 []" in corrected[0].content


def test_programmatic_length_issue_keeps_zero_and_the_existing_exact_targets(monkeypatch):
    monkeypatch.setattr("deep_research.report_review.approximate_report_length", lambda _: 1000)
    first = {"passed": False, "issues": ["断言需补充限定。"], "issue_claim_ids": [1]}
    model = reader(first)
    result = run(model, FACT + "\n" + NOTE + REF)
    assert not result["passed"] and len(result["issues"]) == 2
    assert result["issue_claim_ids"] == [0, 1]
    assert "程序实测正文" in result["issues"][0]


def test_programmatic_length_issue_does_not_guess_misaligned_previous_targets(monkeypatch):
    monkeypatch.setattr("deep_research.report_review.approximate_report_length", lambda _: 1000)
    first = {"passed": False, "issues": ["缺少限定。", "整体建议有误。"], "issue_claim_ids": [1]}
    result = run(reader(first), FACT + "\n" + NOTE + REF)
    assert not result["passed"] and len(result["issues"]) == 3
    assert result["issue_claim_ids"] == [0, 0, 0]
