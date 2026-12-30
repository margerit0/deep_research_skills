"""Read-only public views retain identity without publishing private evidence."""

from copy import deepcopy
import asyncio
import json
from types import SimpleNamespace

import pytest

from tests.test_research_coverage import coverage_state, decision
from deep_research.research_budget import validate_coverage
from tests.test_report_evidence_control import mixed_review, projection  # noqa: F401
from tests.test_submission_journal import journal, snapshot_fixture  # noqa: F401


PRIVATE = "PRIVATE_ORIGINAL_BODY_PROMPT_AND_ACCEPTED_REPLY"


def test_s1_public_coverage_keeps_details_and_discards_private_observations():
    from deep_research.research_coverage import public_coverage
    state = coverage_state()
    findings = decision(state)
    findings[0]["gaps"] = [{"id": "version-gap", "kind": "condition", "object_id": "alpha",
                             "dimension": "运行形态", "reason": PRIVATE}]
    coverage = validate_coverage(state, findings)
    original = deepcopy(coverage)
    coverage["private_prompt"] = PRIVATE
    coverage["directions"][0]["private_quote"] = PRIVATE
    result = public_coverage(coverage)
    encoded = json.dumps(result, ensure_ascii=False)
    assert PRIVATE not in encoded and "observations" not in result
    assert result["version"] == result["details_version"] == 1
    assert result["source_count"] == 3 and result["complete"] is False
    assert result["directions"][0]["status"] == "limited"
    assert result["directions"][0]["object_ids"] == ["alpha", "beta-desktop"]
    assert result["directions"][0]["dimensions"] == ["定位", "运行形态"]
    assert result["directions"][0]["gaps"]
    assert coverage["observations"] == original["observations"]


@pytest.mark.parametrize("damage", ["private", "bad_kind", "wrong_direction", "wrong_object", "wrong_label",
                                     "wrong_material", "bad_link", "bad_focus", "bad_subject", "bad_extension"])
def test_t25_explanation_item_isolation_keeps_valid_state_and_never_publishes_private_data(damage):
    from tests.research_gaps_scope_fixtures import scope_sample, sample_finding
    from deep_research.research_coverage import public_coverage
    state, terms = scope_sample()
    coverage = validate_coverage(state, sample_finding(state, terms))
    original = public_coverage(coverage)
    item = next(row for row in coverage["explanation"]["items"] if row["kind"] == "scope_difference")
    mutated = deepcopy(item)
    if damage == "private":
        mutated.update(reason=PRIVATE, judgment=PRIVATE, prompt=PRIVATE, excerpt=PRIVATE, task_reply=PRIVATE)
        mutated["evidence"][0]["quote"] = PRIVATE
    elif damage == "bad_kind":
        mutated["kind"] = [PRIVATE]
    elif damage == "wrong_direction":
        mutated["direction_id"] = "other-research-direction"
    elif damage == "wrong_object":
        mutated["object_id"] = "unaccepted-object"
    elif damage == "wrong_label":
        mutated["object_label"] = PRIVATE
    elif damage == "wrong_material":
        mutated["evidence"][0]["url"] = state["sources"][0]["url"]
    elif damage == "bad_link":
        mutated["evidence"][0]["url"] = "https://user:secret@research.example.invalid/?token=" + PRIVATE
    elif damage == "bad_focus":
        mutated["focus"] = [PRIVATE]
    elif damage == "bad_subject":
        mutated["subject"] = PRIVATE
    else:
        coverage["explanation"]["version"] = 2
    if damage != "bad_extension":
        coverage["explanation"]["items"] = [mutated, item, True, {"kind": PRIVATE}]
    result = public_coverage(coverage, research_id=state["research_id"])
    assert result["directions"] == original["directions"] and result["complete"] is False
    assert PRIVATE not in json.dumps(result, ensure_ascii=False)
    if damage != "bad_extension":
        assert item in result["explanation"]["items"]
        assert public_coverage(result, research_id=state["research_id"]) == result
    else:
        assert "explanation" not in result


def test_t24_parent_checkpoint_and_get_receipt_keep_same_explanation_without_execution(journal, monkeypatch):
    from deep_research import submission_api
    from deep_research.research_coverage import public_coverage
    from tests.research_gaps_scope_fixtures import scope_sample, sample_finding
    record, snapshot = snapshot_fixture(journal)
    state, terms = scope_sample()
    coverage = validate_coverage(state, sample_finding(state, terms))
    coverage["research_id"] = record["research_id"]
    parent = public_coverage(coverage, research_id=record["research_id"])
    parent["private_prompt"] = PRIVATE
    snapshot.values["research_coverage"] = parent
    attempt = record["attempts"][-1]
    run = {"thread_id": record["thread_id"], "run_id": attempt["run_id"], "status": "running",
           "metadata": {"atlas_research_id": record["research_id"], "atlas_turn_id": record["turn_id"]}}
    conn = SimpleNamespace(store={"threads": [{"thread_id": record["thread_id"]}], "runs": [run]})
    async def read(*_):
        return snapshot
    monkeypatch.setattr(submission_api, "get_submission_journal", lambda: journal)
    monkeypatch.setattr(submission_api, "read_snapshot", read)
    before = deepcopy(journal.get(record["thread_id"], record["turn_id"]))
    result = asyncio.run(submission_api.receipt(conn, record))
    assert result["research_coverage"] == public_coverage(parent, research_id=record["research_id"])
    item = next(row for row in result["research_coverage"]["explanation"]["items"] if row["kind"] == "scope_difference")
    assert item["subject"] == "subagent" and len(item["evidence"]) == 2
    assert result["research_coverage"]["settled_round"] == 3
    assert PRIVATE not in json.dumps(result, ensure_ascii=False)
    assert conn.store["runs"] == [run] and journal.get(record["thread_id"], record["turn_id"])["attempts"] == before["attempts"]


def test_t25_bounded_explanations_keep_each_affected_direction_and_accurate_omission():
    from deep_research.coverage_explanations import public_explanation
    directions = [{"id": f"direction-{index}", "text": "必要规则", "dimensions": ["必要规则"],
                   "object_ids": [], "source_urls": []} for index in range(160)]
    items = [{"direction_id": row["id"], "dimension": "必要规则", "kind": kind, "evidence": []}
             for row in directions for kind in ["missing_condition", "conflicting_evidence"]]
    result = public_explanation({"version": 1, "items": items}, directions)
    assert len(result["items"]) == 256 and result["omitted_count"] == 64
    assert {row["direction_id"] for row in result["items"]} == {row["id"] for row in directions}
    assert public_explanation(result, directions) == result


def test_t25_missing_canonical_object_label_isolates_self_reported_extension_name():
    from tests.research_gaps_scope_fixtures import scope_sample, sample_finding
    from deep_research.research_coverage import public_coverage
    state, terms = scope_sample()
    original = public_coverage(validate_coverage(state, sample_finding(state, terms)))
    coverage = deepcopy(original)
    coverage["directions"][0].pop("object_labels")
    item = next(row for row in coverage["explanation"]["items"] if row["kind"] == "scope_difference")
    item["object_label"] = PRIVATE
    result = public_coverage(coverage, research_id=state["research_id"])
    assert PRIVATE not in json.dumps(result, ensure_ascii=False)
    assert all("object_id" not in row for row in result["explanation"]["items"])
    assert result["directions"][0]["status"] == "limited" and result["complete"] is False
    assert public_coverage(original, research_id=state["research_id"])["explanation"] == original["explanation"]
    item.pop("object_id")
    direction_only = public_coverage(coverage, research_id=state["research_id"])
    assert len(direction_only["explanation"]["items"]) == 1
    assert "object_label" not in direction_only["explanation"]["items"][0]
    assert direction_only["explanation"]["items"][0]["dimension"] == terms["dimension"]


@pytest.mark.parametrize("version", [True, 2, "1"])
def test_s3_unknown_coverage_details_do_not_recover_a_confirmed_result(version):
    from deep_research.research_coverage import public_coverage
    state = coverage_state()
    coverage = validate_coverage(state, decision(state))
    coverage["details_version"] = version
    result = public_coverage(coverage)
    assert result["complete"] is False and not any(row.get("confirmed") for row in result["directions"])
    assert PRIVATE not in json.dumps(result)


def test_s2_public_advice_rejects_other_draft_and_strips_unregistered_fields():
    from deep_research.report_versions import public_revision_advice
    advice = {"version": 1, "report_sha256": "a" * 64, "action": "revise_report",
              "selected_claim_ids": [6, 23, 39], "deferred_claim_ids": [37],
              "deferred_reasons": [{"claim_id": 37, "code": "needs_evidence", "quote": PRIVATE}],
              "internal_prompt": PRIVATE, "task_reply": PRIVATE}
    original = deepcopy(advice)
    result = public_revision_advice(advice, "a" * 64, 42)
    assert result is not None and result["selected_claim_ids"] == [6, 23, 39]
    assert PRIVATE not in json.dumps(result) and advice == original
    assert public_revision_advice(advice, "b" * 64, 42) is None
    assert public_revision_advice({**advice, "version": 2}, "a" * 64, 42) is None
    assert public_revision_advice({**advice, "selected_claim_ids": [43]}, "a" * 64, 42) is None


@pytest.mark.parametrize("damage", ["boolean_id", "overlap", "duplicate", "action", "reason_id", "reason_type"])
def test_s3_public_advice_does_not_restore_malformed_new_permissions(damage):
    from deep_research.report_versions import public_revision_advice
    advice = {"version": 1, "report_sha256": "a" * 64, "action": "revise_report",
              "selected_claim_ids": [6], "deferred_claim_ids": [37],
              "deferred_reasons": [{"claim_id": 37, "code": "needs_evidence"}]}
    if damage == "boolean_id":
        advice["selected_claim_ids"] = [True]
    elif damage == "overlap":
        advice["deferred_claim_ids"] = [6]
    elif damage == "duplicate":
        advice["selected_claim_ids"] = [6, 6]
    elif damage == "action":
        advice["action"] = ["revise_report"]
    elif damage == "reason_id":
        advice["deferred_reasons"][0]["claim_id"] = 6
    else:
        advice["deferred_reasons"] = [PRIVATE]
    assert public_revision_advice(advice, "a" * 64, 42) is None


def test_s1_public_advice_keeps_whole_report_reasons_and_controls_unknown_codes():
    from deep_research.report_versions import public_revision_advice
    advice = {"version": 1, "report_sha256": "a" * 64, "action": "none",
              "selected_claim_ids": [], "deferred_claim_ids": [37],
              "deferred_reasons": [{"claim_id": 0, "code": "untrusted_issue_set"},
                                   {"claim_id": 37, "code": PRIVATE}]}
    result = public_revision_advice(advice, "a" * 64, 42)
    assert result["deferred_reasons"] == [{"claim_id": 0, "code": "untrusted_issue_set"},
                                         {"claim_id": 37, "code": "no_safe_edit"}]


def test_s3_old_coverage_missing_details_retains_its_original_readonly_boundary():
    from deep_research.research_coverage import public_coverage
    coverage = {"version": 1, "source_count": 1, "complete": True,
                "directions": [{"id": "chosen", "text": "定位", "confirmed": True,
                                "source_urls": ["https://example.org/accepted"], "gaps": [], "conflicts": []}],
                "required_pages_missing": []}
    result = public_coverage(coverage)
    assert result["complete"] is True and result["directions"][0]["confirmed"] is True
    assert "details_version" not in coverage
    assert public_coverage(result)["complete"] is True
    coverage["required_pages_missing"] = [True]
    result = public_coverage(coverage)
    assert result["complete"] is False and result["directions"][0]["confirmed"] is False


@pytest.mark.parametrize("damage", ["boolean_gap", "unknown_gap", "missing_dimensions", "invalid_pending"])
def test_s3_corrupt_new_direction_details_do_not_recover_confirmation(damage):
    from deep_research.research_coverage import public_coverage
    state = coverage_state()
    coverage = validate_coverage(state, decision(state))
    assert coverage["complete"] is True
    row = coverage["directions"][0]
    if damage == "boolean_gap":
        row["active_gaps"] = [True]
    elif damage == "unknown_gap":
        row["active_gaps"] = [{"kind": "unrecognized", "reason": PRIVATE}]
    elif damage == "missing_dimensions":
        row.pop("dimensions")
    else:
        row["pending"] = [True]
    result = public_coverage(coverage)
    assert result["complete"] is False and result["directions"][0]["confirmed"] is False
    assert PRIVATE not in json.dumps(result, ensure_ascii=False)


def test_s3_public_version_keeps_text_and_history_without_private_diagnostic_evidence(mixed_review):
    from deep_research.report_versions import keep_report_version, public_versions
    state, report, review, _ = mixed_review
    owned = {**deepcopy(review), "research_id": state["active_research_id"], "run_id": "saved-run",
             "turn_id": state["active_turn_id"], "attempt_id": "saved-attempt"}
    owned["private_prompt"] = PRIVATE
    owned["issue_set"]["issues"][0]["observations"][0]["private_quote"] = PRIVATE
    owned["issue_diagnostics"]["items"][0]["required_evidence"] = [{"quote": PRIVATE}]
    owned["revision_advice"] = {"version": 1, "report_sha256": owned["report_sha256"],
                                "action": "revise_report", "selected_claim_ids": [39],
                                "deferred_claim_ids": [37],
                                "deferred_reasons": [{"claim_id": 37, "code": "needs_evidence", "quote": PRIVATE}]}
    identity = {"report_run_id": "saved-run", "report_turn_id": state["active_turn_id"],
                "report_attempt_id": "saved-attempt"}
    saved = keep_report_version(state, report, owned, identity)
    before = deepcopy(saved)
    result = public_versions(saved, state["active_research_id"])
    assert result["report_versions"][0]["text"] == report
    assert result["report_versions"][0]["review"]["revision_advice"]["selected_claim_ids"] == [39]
    assert PRIVATE not in json.dumps(result, ensure_ascii=False)
    assert saved == before and PRIVATE in json.dumps(saved, ensure_ascii=False)
    damaged = deepcopy(saved)
    damaged["report_versions"][0]["review"]["passed"] = True
    damaged["report_versions"][0]["review"]["issue_diagnostics"]["version"] = True
    latest = public_versions(damaged, state["active_research_id"])["report_versions"][0]["review"]
    assert latest["status"] == "unavailable" and "passed" not in latest and "revision_advice" not in latest


def test_s3_unavailable_public_review_strips_invalid_diagnostic_enums_and_nested_proofs(mixed_review):
    from deep_research.report_versions import keep_report_version, public_versions
    state, report, review, _ = mixed_review
    owned = {**deepcopy(review), "research_id": state["active_research_id"], "run_id": "saved-run",
             "turn_id": state["active_turn_id"], "attempt_id": "saved-attempt"}
    diagnostic = owned["issue_diagnostics"]["items"][0]
    diagnostic.update(source=PRIVATE, code=PRIVATE, allowed_actions=[PRIVATE], required_permission=PRIVATE)
    owned["verified_claim_support"] = [{"claim_id": 1, "claim_sha256": "a" * 64,
                                        "evidence": [{"url": "https://example.org/page", "quote": PRIVATE,
                                                      "prompt": PRIVATE, "accepted_reply": PRIVATE}],
                                        "task_replies": [{"task_id": "known", "turn_id": "known", "text": PRIVATE}],
                                        "scope_verification": {"version": 1, "quote": PRIVATE}}]
    saved = keep_report_version(state, report, owned, {"report_run_id": "saved-run"})
    result = public_versions(saved, state["active_research_id"])
    latest = result["report_versions"][0]["review"]
    assert latest["status"] == "unavailable" and "passed" not in latest
    assert latest["issue_diagnostics"]["complete"] is False
    assert PRIVATE not in json.dumps(result, ensure_ascii=False)


@pytest.mark.parametrize("damage", ["report", "research", "unavailable"])
def test_s3_public_history_never_recovers_another_drafts_or_unavailable_pass(mixed_review, damage):
    from deep_research.report_versions import keep_report_version, public_versions
    state, report, review, _ = mixed_review
    owned = {**deepcopy(review), "research_id": state["active_research_id"], "run_id": "saved-run",
             "turn_id": state["active_turn_id"], "attempt_id": "saved-attempt"}
    saved = keep_report_version(state, report, owned, {"report_run_id": "saved-run"})
    history = deepcopy(owned)
    history["passed"] = True
    if damage == "report":
        history["report_sha256"] = "b" * 64
    elif damage == "research":
        history["research_id"] = "another-research"
    else:
        history.update(status="unavailable", issue_set=True)
    saved["report_versions"][0]["review_history"] = [history, owned]
    result = public_versions(saved, state["active_research_id"])
    earlier = result["report_versions"][0]["review_history"][0]
    assert earlier["status"] == "unavailable" and "passed" not in earlier
    assert result["report_versions"][0]["text"] == report


@pytest.mark.parametrize("count", [0, 3, 12])
def test_s1_recovery_uses_full_current_findings_without_advice_authority(journal, monkeypatch, mixed_review, count):
    from deep_research import submission_api
    state, report, review, _ = mixed_review
    record, snapshot = snapshot_fixture(journal)
    attempt = record["attempts"][-1]
    owned = {**projection(review, count=count), "research_id": record["research_id"],
             "run_id": attempt["run_id"], "turn_id": record["turn_id"], "attempt_id": attempt["attempt_id"]}
    snapshot.next = ()
    snapshot.values.update(research_status="partial", supervisor_status="completed",
                           source_evidence=state["source_evidence"], report_reviews=[owned])
    monkeypatch.setattr(submission_api, "load_report_candidate", lambda *_: report)
    tasks = [{"status": "completed"}]
    boundary = submission_api.report_review_boundary(record, attempt, snapshot, tasks)
    assert boundary and boundary["reason"] == "revise_report"
    owned["revision_advice"] = {"version": 99, "selected_claim_ids": [37, 161], "action": "supplement"}
    assert submission_api.report_review_boundary(record, attempt, snapshot, tasks) == boundary
    owned["issue_diagnostics"]["version"] = 99
    assert submission_api.report_review_boundary(record, attempt, snapshot, tasks) is None


@pytest.mark.parametrize("identity", ["research_id", "run_id", "turn_id", "attempt_id"])
def test_s3_recovery_rejects_wrong_new_review_owner(journal, monkeypatch, mixed_review, identity):
    from deep_research import submission_api
    state, report, review, _ = mixed_review
    record, snapshot = snapshot_fixture(journal)
    attempt = record["attempts"][-1]
    owned = {**deepcopy(review), "research_id": record["research_id"], "run_id": attempt["run_id"],
             "turn_id": record["turn_id"], "attempt_id": attempt["attempt_id"]}
    owned[identity] = "another-owner"
    snapshot.next = ()
    snapshot.values.update(research_status="partial", supervisor_status="completed",
                           source_evidence=state["source_evidence"], report_reviews=[owned])
    monkeypatch.setattr(submission_api, "load_report_candidate", lambda *_: report)
    assert submission_api.report_review_boundary(record, attempt, snapshot, [{"status": "completed"}]) is None


@pytest.mark.parametrize("other_research", [False, True])
def test_s2_receipt_exposes_only_its_own_safe_coverage_without_new_execution(journal, monkeypatch, other_research):
    from deep_research import submission_api
    record, snapshot = snapshot_fixture(journal)
    state = coverage_state()
    coverage = validate_coverage(state, decision(state))
    coverage.update(research_id=record["research_id"], private_prompt=PRIVATE)
    snapshot.values["research_coverage"] = coverage
    if other_research:
        snapshot.values["active_research_id"] = "another-research"
    attempt = record["attempts"][-1]
    run = {"thread_id": record["thread_id"], "run_id": attempt["run_id"], "status": "running",
           "metadata": {"atlas_research_id": record["research_id"], "atlas_turn_id": record["turn_id"]}}
    conn = SimpleNamespace(store={"threads": [{"thread_id": record["thread_id"]}], "runs": [run]})

    async def read(*_):
        return snapshot

    monkeypatch.setattr(submission_api, "get_submission_journal", lambda: journal)
    monkeypatch.setattr(submission_api, "read_snapshot", read)
    result = asyncio.run(submission_api.receipt(conn, record))
    assert ("research_coverage" in result) is not other_research
    assert PRIVATE not in json.dumps(result, ensure_ascii=False)
    assert conn.store["runs"] == [run] and journal.get(record["thread_id"], record["turn_id"])["attempts"] == record["attempts"]
