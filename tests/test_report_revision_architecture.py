"""Exercise complete raw-review -> grouping -> editing -> version safety paths offline."""

import asyncio
from copy import deepcopy
import hashlib
import json

import pytest

from deep_research import report_review
from deep_research.report_claims import report_claims
from deep_research.report_issues import compare_issue_sets, decision_issue_records, full_blocking_count, issue_groups
from deep_research.report_repair import plan_claim_revision, plan_remaining_revision, plan_citation_revision
from deep_research.report_review import ReportReviewContext, review_record, source_span
from deep_research.report_versions import keep_report_version, public_versions
from tests.revision_architecture_fixtures import RawReviewer, fixture, r1_groups, r1_rows, r2_rows, tagged, URL
from tests.test_full_workflow import full, harness, isolated_storage  # noqa: F401


def audit(state, report, rows, relationships=None, globals_=()):
    model = RawReviewer(rows, relationships, globals_)
    decision = asyncio.run(report_review.review_report(model, state, report))
    return review_record(report, "writer-fixed", {"status": "completed", **decision}), model


@pytest.mark.parametrize("prefix", ["", "交叉意见，", "中文意见："])
def test_r1_raw_cross_mention_keeps_independent_targets_and_author_proof(monkeypatch, prefix):
    monkeypatch.setattr(report_review, "plan_batches", r1_groups)
    state, report = fixture(author=True)
    rows, relations = r1_rows(prefix)
    original = deepcopy(rows)
    review, model = audit(state, report, rows, relations)
    assert rows == original and review["issue_claim_ids"][0] == 0
    assert review["verification_summary"]["eligible_ids"] == [number for number in range(1, 36) if number != 26]
    author = next(row for row in review["verified_claim_support"] if row["claim_id"] == 26)
    assert author["presentation_note"] and author["presentation_verification"]["excerpt_receipt_key"]
    plan = plan_claim_revision(state, report, review)
    assert list(plan.spans) == [11, 14, 16, 24]
    uncertain = next(row for row in review["issue_set"]["issues"] if row["target_ids"] == [27])
    assert uncertain["location"] == "uncertain" and uncertain["potential_ids"] == [8, 27]
    assert model.calls["claim_review"] == model.calls["excerpt_review"] == 5
    assert model.calls["consistency_review"] == 0


def test_r1_explicit_read_only_context_does_not_authorize_its_correct_position(monkeypatch):
    monkeypatch.setattr(report_review, "plan_batches", r1_groups)
    state, report = fixture(author=True)
    rows, relations = r1_rows(relation={"target_ids": [27], "context_ids": [8], "location": "single"})
    review, _ = audit(state, report, rows, relations)
    assert list(plan_claim_revision(state, report, review).spans) == [11, 14, 16, 24, 27]
    assert 8 not in {number for row in review["issue_set"]["issues"] for number in row["target_ids"]}
    corrupt = deepcopy(review)
    corrupt["report_sha256"] = "0" * 64
    assert plan_claim_revision(state, report, corrupt) is None


@pytest.mark.parametrize("positions", [[], [0], [8]])
def test_a_read_only_mention_never_becomes_an_edit_target(positions):
    records = decision_issue_records({"issues": ["claim 8 仅为正确的只读对照。"], "issue_claim_ids": positions},
                                     [{"claim_id": number} for number in range(1, 36)])
    assert records[0]["location"] == "uncertain" and records[0]["target_ids"] == []


def test_r2_raw_batches_keep_late_counterpart_before_twelve_position_limit():
    state, report = fixture(86)
    rows, relations, globals_ = r2_rows()
    review, model = audit(state, report, rows, relations, globals_)
    assert len(review["issues"]) == len(review["issue_claim_ids"]) == 12
    assert 59 not in review["issue_claim_ids"]
    assert review["verification_summary"]["pending_ids"] == [*range(1, 17), 18, 59, 68, 80]
    assert full_blocking_count(review) == 22
    groups = issue_groups(review["issue_set"])
    assert ((15, 59), False) in groups and ((18, 68, 80), False) in groups
    plan = plan_claim_revision(state, report, review)
    assert len(plan.spans) <= 12
    assert (15 in plan.spans) == (59 in plan.spans)
    assert len(set(plan.spans) & {18, 68, 80}) in {0, 3}
    assert model.calls["claim_review"] == 11
    assert model.calls["consistency_review"] == 0


@pytest.mark.parametrize("variant,expected", [("joint", {18, 68, 80, 64}), ("read_only", {18, 80, 64}), ("uncertain", {64})])
def test_r2_joint_read_only_and_uncertain_positions_are_not_interchangeable(monkeypatch, variant, expected):
    state, report = fixture(86)
    rows, relationships, _ = r2_rows(variant=variant)
    rows = [(number, text) for number, text in rows if number in {18, 68, 80}]
    rows.append((64, "断言 64 漏掉独立操作限定。"))

    def groups(claims, labels, sources, supplemental_ids, **kwargs):
        first = [18, 68, 80, 64, 21, 22, 23, 24]
        ordered = [*first, *(row["claim_id"] for row in claims if row["claim_id"] not in first)]
        by_id = {row["claim_id"]: row for row in claims}
        return [([by_id[number] for number in ordered[start:start + 8]], {1}) for start in range(0, len(ordered), 8)]

    monkeypatch.setattr(report_review, "plan_batches", groups)
    review, _ = audit(state, report, rows, relationships)
    plan = plan_claim_revision(state, report, review)
    assert plan and set(plan.spans) == expected
    if variant == "read_only":
        assert 68 not in plan.spans and 68 in review["verification_summary"]["verified_ids"]
    if variant == "uncertain":
        assert {18, 68, 80} <= set(plan.deferred_claim_ids)


def test_r2_complete_twenty_two_to_twenty_one_authorizes_independent_old_groups():
    state, report = fixture(86)
    rows, relations, globals_ = r2_rows()
    previous, _ = audit(state, report, rows, relations, globals_)
    repair = plan_claim_revision(state, report, previous)
    edits = {"edits": [{"claim_id": number, "replacement": report[start:end].replace("保留", "明确保留")}
                       for number, (start, end) in repair.spans.items()]}
    revised = repair.apply(json.dumps(edits, ensure_ascii=False))
    newer_rows, newer_relations, newer_globals = r2_rows(improved=True)
    review, _ = audit(state, revised, newer_rows, newer_relations, newer_globals)
    assert full_blocking_count(previous) == 22 and full_blocking_count(review) == 21
    context = ReportReviewContext()
    context.plan(86)
    context.drafts, context.reads, context.requests = 2, 42, 43
    context.elapsed = context.seconds - 874.14
    context.previous_conditions = previous
    for step, seconds in (("claim_review", 100.0), ("excerpt_review", 100.0), ("consistency_review", 104.59)):
        context.record_step_seconds(step, seconds)
        context.record_step_seconds(step, seconds)
    state = {**state, "_report_review_context": context}
    remaining = plan_remaining_revision(state, revised, review, previous, repair)
    assert remaining and len(remaining.spans) <= 12
    assert review["review_budget"]["revision_reservation"]["estimated_seconds"] == 504.59
    assert review["review_budget"]["revision_reservation"]["remaining_seconds"] == 874.14
    assert not {1, 2} & remaining.spans.keys()
    mixed = deepcopy(review)
    added = {"reason": "断言 85 有新增限定问题。", "type": "condition", "location": "single", "target_ids": [85],
             "context_ids": [], "potential_ids": [85], "ambiguous": False, "issue_id": "new-85", "severity": "blocking",
             "status": "open", "strategy": "local_revision"}
    mixed["issue_set"]["issues"].append(added)
    # Keep the same full progress input; the new target cannot gain permission,
    # and does not cancel an independent authorized remaining group.
    selected = plan_remaining_revision(state, revised, mixed, previous, repair)
    assert selected and 85 not in selected.spans
    unchanged = deepcopy(review)
    unchanged["verification_summary"]["pending_ids"] = previous["verification_summary"]["pending_ids"]
    assert plan_remaining_revision(state, revised, unchanged, previous, repair) is None


def test_r3_actual_independent_excerpt_contains_both_parallel_items_and_other_limit():
    state, report = fixture(2)
    body = "iOS: available only in selected mode.\n" + "Additional local context.\n" + "Android: requires approval.\nAnother restriction applies."
    source = state["source_evidence"][0]
    source.update(text=body, body_sha256=hashlib.sha256(body.encode()).hexdigest(), start=0,
                  end=len(body), body_characters=len(body), truncated=False)
    claims = report_claims(report)
    support = [{"claim_id": number, "claim_sha256": hashlib.sha256(claims[number - 1]["text"].encode()).hexdigest(),
                "evidence": [source_span(source, 0, body.splitlines()[0])]} for number in (1, 2)]
    model = RawReviewer(excerpt_issues={2: "Another restriction remains unverified."})
    context = ReportReviewContext()
    context.plan(2)
    result = {"warnings": [], "suggestions": []}
    refused = asyncio.run(report_review.review_source_excerpts(model, claims, support, {"sources": [source]}, context,
                                                               result, report=report))
    actual = tagged(model.inputs[-1], "Claim source excerpts")
    assert all("iOS:" in row["excerpts"][0]["text"] and "Android:" in row["excerpts"][0]["text"] for row in actual)
    assert 2 in refused and len(result["excerpt_repairs"]) == 2
    assert all(row["evidence"][0]["end"] == len(body) for row in support)
    source["body_sha256"] = "bad-version"
    with pytest.raises(ValueError):
        report_review.complete_contiguous_excerpts(support, {"sources": [source]})


def test_r4_citation_repair_requires_verified_exact_adopted_alternative():
    state, report = fixture(2)
    wrong = report.replace(URL, "https://example.org/revision-fixture")
    source = state["source_evidence"][0]
    anchor = source_span(source, 0, source["text"])
    proof = [{"claim_id": row["claim_id"], "claim_sha256": hashlib.sha256(row["text"].encode()).hexdigest(),
              "evidence": [anchor]} for row in report_claims(wrong)]
    review = review_record(wrong, "old", {"status": "completed", "passed": False,
        "issues": [report_review.REPORT_SOURCE_ISSUE], "issue_claim_ids": [0], "verified_claim_support": proof})
    plan = plan_citation_revision(state, wrong, review)
    assert plan and plan.strategy == "citation_repair" and plan.citation_report == report
    with pytest.raises(ValueError):
        plan.validate(report.replace("对象1", "另一对象"))
    assert plan_citation_revision(state, wrong, {**review, "verified_claim_support": []}) is None
    assert plan_citation_revision(state, wrong, {**review, "status": "unavailable"}) is None


def test_r4_same_report_recheck_does_not_grant_semantic_writing(harness, monkeypatch):  # noqa: F811
    state, report = fixture(2)
    previous, _ = audit(state, report, [(1, "断言 1 遗漏模式例外。")])
    state.update(report_reviews=[previous], research_status="partial", research_phase="writing", supervisor_status="completed",
                 notes=["Saved synthetic materials"])
    saved = {}

    def step(key, value=None):
        if value is None:
            return saved.get(key)
        saved[key] = value
        return True

    monkeypatch.setattr(full, "atlas_run_config", lambda: {"metadata": {"atlas_report_action": "retry_report_review"}})
    monkeypatch.setattr(full, "report_review_step_store", lambda *_: step)
    monkeypatch.setattr(full, "load_report_candidate", lambda *_: report)
    monkeypatch.setattr(full, "report_task_replies", lambda *_: [])
    full.review_report.return_value = {key: value for key, value in previous.items() if key not in {"writing_attempt_id", "status"}}
    result = asyncio.run(full.retry_report_review(state, "thread", {"run_id": "old", "attempt_id": "old-attempt"},
                                                {"run_id": "recheck"}))
    assert result["research_status"] == "partial" and full.review_report.await_count == 1
    assert not any("supplement_revision" in key for key in saved)
    harness.writer.assert_not_awaited()
    harness.researcher.assert_not_awaited()


@pytest.mark.parametrize("failure,reason", [
    ("unspecified", "no_safe_targets"), ("legacy", "no_safe_targets"),
    ("unknown_structure", "no_safe_targets"), ("incomplete", "no_safe_targets"),
    ("ambiguous", "ambiguous_location"), ("citation", "needs_citation_change"), ("evidence", "needs_evidence"),
])
def test_explicit_revision_without_safe_targets_stops_before_writing(harness, monkeypatch, failure, reason):  # noqa: F811
    state, report = fixture(2)
    if failure == "ambiguous":
        previous, _ = audit(state, report, [(1, "claim 1 与 claim 2 的关系尚不能确认。")])
    elif failure == "citation":
        report = report.replace(URL, "https://example.org/revision-fixture")
        previous, _ = audit(state, report, [(1, "该处尚缺充分核验依据。")])
        previous["verified_claim_support"] = []
    else:
        message = "缺少网页证据，不能确认关键事实。" if failure == "evidence" else "尚需独立核对。"
        previous, _ = audit(state, report, (), globals_=[message])
        if failure == "legacy":
            previous.pop("issue_set")
        elif failure == "unknown_structure":
            previous["issue_set"]["version"] = 999
        elif failure == "incomplete":
            previous["issue_set"]["complete"] = False
    state.update(report_reviews=[previous], research_status="partial", research_phase="writing", supervisor_status="completed",
                 notes=["Saved synthetic materials"])
    monkeypatch.setattr(full, "atlas_run_config", lambda: {"metadata": {"atlas_report_action": "revise_report"}})
    monkeypatch.setattr(full, "report_review_step_store", lambda *_: lambda *_: None)
    monkeypatch.setattr(full, "load_report_candidate", lambda *_: report)
    monkeypatch.setattr(full, "report_task_replies", lambda *_: [])
    result = asyncio.run(full.retry_report_review(state, "thread", {"run_id": "old", "attempt_id": "old-attempt"},
                                                {"run_id": "revision"}))
    assert result["research_status"] == "partial"
    assert result["report_selection"]["stop_reason"] == reason
    full.review_report.assert_not_awaited()
    harness.writer.assert_not_awaited()
    harness.researcher.assert_not_awaited()


@pytest.mark.parametrize("failure,reason", [("budget", "review_budget"), ("format", "review_unavailable")])
def test_retry_review_persists_canonical_failure_without_writing(harness, monkeypatch, failure, reason):  # noqa: F811
    state, report = fixture(2)
    previous = review_record(report, "old", {"status": "unavailable", "error_type": "ReportReviewRequestError"})
    state.update(report_reviews=[previous], research_status="partial", research_phase="writing", supervisor_status="completed")
    error = (full.ReportReviewBudgetError("total_requests", limit=12, used=12, review_step="claim_review", requests=12)
             if failure == "budget" else full.ReportReviewFormatError("", "stop", ["incomplete_response"]))
    monkeypatch.setattr(full, "atlas_run_config", lambda: {"metadata": {"atlas_report_action": "retry_report_review"}})
    monkeypatch.setattr(full, "report_review_step_store", lambda *_: lambda *_: None)
    monkeypatch.setattr(full, "load_report_candidate", lambda *_: report)
    monkeypatch.setattr(full, "report_task_replies", lambda *_: [])
    full.review_report.side_effect = error
    result = asyncio.run(full.retry_report_review(state, "thread", {"run_id": "old", "attempt_id": "old-attempt"},
                                                {"run_id": "recheck"}))
    assert result["research_status"] == "partial" and result["report_selection"]["stop_reason"] == reason
    assert result["report_reviews"][-1]["error_type"] == type(error).__name__
    full.review_report.assert_awaited_once()
    harness.writer.assert_not_awaited()
    harness.researcher.assert_not_awaited()


@pytest.mark.parametrize("duplicate", [False, True])
def test_r1_rewritten_numbering_matches_unique_cli_object_without_inventing_resolved_count(duplicate):
    state, report = fixture(author=True)
    report = report.replace("对象12的结论保留其限定 [1]。", "能启动任意 CLI 不等同于拥有深度集成 [1]。")
    if duplicate:
        report = report.replace("对象13的结论保留其限定 [1]。", "能启动任意 CLI 不等同于拥有深度集成 [1]。")
    old, _ = audit(state, report, [(number, f"断言 {number} 遗漏 CLI 集成限定。") for number in (1, 2, 3, 4, 5, 6, 7, 12, 14, 22)])
    body, bibliography = report.split("\n\n### 来源\n")
    paragraphs = body.split("\n\n")
    paragraphs[11], paragraphs[12] = paragraphs[12], paragraphs[11]
    rewritten = "\n\n".join(paragraphs[:30]) + "\n\n### 来源\n" + bibliography
    new, _ = audit(state, rewritten, [(13, "断言 13 遗漏 CLI 集成限定。")])
    matched, mapping = compare_issue_sets(old, new, report, rewritten)
    old_id = next(row["issue_id"] for row in old["issue_set"]["issues"] if row["target_ids"] == [12])
    assert not mapping["comparable"] and mapping["resolved_ids"] == []
    assert len(old["verification_summary"]["eligible_ids"]) == 34
    assert len(new["verification_summary"]["eligible_ids"]) == 29
    if duplicate:
        assert old_id in mapping["unmatched_ids"]
    else:
        assert next(row["issue_id"] for row in matched["issues"] if row["target_ids"] == [13]) == old_id


def owned(review, *, run="run-1"):
    return {**review, "research_id": "synthetic-research", "turn_id": "synthetic-turn", "run_id": run}


def test_r5_r6_versions_require_mapped_improvement_and_keep_unavailable_new_body_readable():
    state, report = fixture(10)
    old, _ = audit(state, report, [(number, f"断言 {number} 遗漏实质条件。") for number in range(1, 11)])
    old = owned(old)
    first = keep_report_version(state, report, old, {"report_run_id": "run-1", "report_turn_id": "synthetic-turn"})
    state.update(first)
    repair = plan_claim_revision(state, report, old)
    revised = repair.apply(json.dumps({"edits": [{"claim_id": number, "replacement": report[start:end].replace("保留", "明确保留")}
                                                 for number, (start, end) in repair.spans.items()]}, ensure_ascii=False))
    new, _ = audit(state, revised, [(number, f"断言 {number} 遗漏实质条件。") for number in (8, 9, 10)])
    new = owned(new, run="run-2")
    updated = keep_report_version(state, revised, new, {"report_run_id": "run-2", "report_turn_id": "synthetic-turn"},
                                  parent_sha256=old["report_sha256"], edited_ids=repair.spans)
    assert updated["report_selection"]["preferred_report_sha256"] == new["report_sha256"]
    assert updated["report_versions"][-1]["revision_progress"]["resolved_issue_ids"]
    shortened = "\n\n".join(revised.split("\n\n")[1:])
    shortened_review, _ = audit(state, shortened, [])
    shortened_review["passed"] = False
    shortened_review = owned(shortened_review, run="run-3")
    regressed = keep_report_version({**state, **updated}, shortened, shortened_review,
                                   {"report_run_id": "run-3", "report_turn_id": "synthetic-turn"},
                                   parent_sha256=new["report_sha256"])
    assert regressed["report_selection"]["preferred_report_sha256"] == new["report_sha256"]
    failed = owned(review_record(shortened, "writer-fixed", {"status": "unavailable"}), run="run-3")
    failed_versions = keep_report_version({**state, **regressed}, shortened, failed,
                                        {"report_run_id": "run-3", "report_turn_id": "synthetic-turn"})
    assert failed_versions["report_versions"][-1]["review"]["status"] == "unavailable"
    visible = public_versions(failed_versions, "synthetic-research")
    assert len(visible["report_versions"]) == 3 and visible["report_selection"]["action_report_sha256"] is None
    assert public_versions(failed_versions, "another-research")["report_versions"] == []


@pytest.mark.parametrize("failure", ["new_contradiction", "required_direction_lost", "required_direction_unknown"])
def test_r5_fewer_findings_do_not_promote_a_semantic_regression(failure):
    state, report = fixture(10)
    state["coverage_requirements"] = [{"id": "core-direction", "text": "对象1的操作要求"}]
    old, _ = audit(state, report, [(number, f"断言 {number} 遗漏实质条件。") for number in range(1, 11)])
    old = owned(old)
    old["requirement_coverage"] = [{"direction_id": "core-direction", "claim_ids": [1], "verified": True}]
    state.update(keep_report_version(state, report, old, {"report_run_id": "run-1", "report_turn_id": "synthetic-turn"}))
    repair = plan_claim_revision(state, report, old)
    revised = repair.apply(json.dumps({"edits": [{"claim_id": number, "replacement": report[start:end].replace("保留", "明确保留")}
                                                 for number, (start, end) in repair.spans.items()]}, ensure_ascii=False))
    rows = [(number, f"断言 {number} 遗漏实质条件。") for number in (8, 9, 10)]
    if failure == "new_contradiction":
        rows[0] = (8, "断言 8 新增严重矛盾。")
    new, _ = audit(state, revised, rows)
    new = owned(new, run="run-2")
    if failure != "required_direction_unknown":
        new["requirement_coverage"] = [{"direction_id": "core-direction", "claim_ids": [1],
                                        "verified": failure == "new_contradiction"}]
    updated = keep_report_version(state, revised, new, {"report_run_id": "run-2", "report_turn_id": "synthetic-turn"},
                                  parent_sha256=old["report_sha256"], edited_ids=repair.spans)
    assert updated["report_selection"]["preferred_report_sha256"] == old["report_sha256"]
    assert updated["report_selection"]["latest_report_sha256"] == new["report_sha256"]
