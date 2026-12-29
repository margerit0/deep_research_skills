"""Validate public input relationships before they drive behavior regressions."""

from copy import deepcopy
import re

import pytest

from tests.evidence_control_fixtures import (
    baseline, capture_fixture, compression_inputs, confirmed_state, dependency_view, digest,
    window_fixture,
)


def test_seven_task_four_round_public_shape_and_local_provenance():
    fixture = baseline()
    original = deepcopy(fixture)
    assert [len(task["source_ids"]) for task in fixture["tasks"]] == [15, 18, 15, 6, 6, 6, 6]
    assert [len(round_["task_ids"]) for round_ in fixture["rounds"]] == [3, 0, 2, 2]
    counts = []
    accepted = set()
    for round_ in fixture["rounds"]:
        accepted.update(number for task in fixture["tasks"] if task["task_id"] in round_["task_ids"]
                        for number in task["source_ids"])
        counts.append(len(accepted))
    assert counts == [47, 47, 59, 67]
    references = fixture["references"]
    assert len(references) == 71
    assert len({row["url"] for row in references}) == 66
    labels = {row["local_id"] for row in references}
    ambiguous = {label for label in labels if len({row["url"] for row in references if row["local_id"] == label}) > 1}
    assert len(ambiguous) == 15
    assert len({row["url"] for row in references if row["local_id"] == 1}) == 7
    critical = next(row for row in references if row["task_id"] == "task-7" and row["local_id"] == 3)
    wrong = next(row for row in references if row["task_id"] == "task-7" and row["local_id"] == 6)
    assert critical["critical"] and critical["url"] != wrong["url"]
    assert critical["title"] == wrong["title"] == "Projects"
    assert critical["body_sha256"] != wrong["body_sha256"]
    assert "parallel desktop" in critical["text"] and "grouping" in wrong["text"]
    for task in fixture["tasks"]:
        assert set(re.findall(r"https://[^\s]+", task["notes"])) == {row["url"] for row in task["references"]}
        for row in task["references"]:
            assert row["unit"] in task["notes"]
            assert row["body_sha256"] == digest(row["text"])
    assert fixture == original
    assert baseline() == original


@pytest.mark.parametrize("retained,count,citations,missing,affected,lost", [
    ([1, 2, 3], 47, [1, 4, 6, 8, 11, 12], 13,
     [1, 2, 3, 8, 10, 11, 12, 15, 17, 20, 22, 24, 25, 26, 29, 34, 38, 40, 41], [2, 3, 8, 11, 20]),
    ([1, 2, 3, 4, 5], 59, [1, 8, 12], 6,
     [8, 11, 12, 15, 34, 38, 40], [8, 11]),
    ([1, 2, 4, 5, 6, 7], 53, [10], 3, [28, 30, 42], [28, 30, 42]),
    ([1, 2, 4, 5], 45, [1, 8, 10, 12], 9,
     [8, 11, 12, 15, 28, 30, 34, 38, 40, 42], [8, 11, 28, 30, 42]),
])
def test_table_b_removes_real_source_versions_and_original_proofs(retained, count, citations, missing, affected, lost):
    fixture = baseline()
    original = deepcopy(fixture)
    view = dependency_view(retained, fixture)
    assert view["source_count"] == count
    assert view["missing_citations"] == citations
    assert len(view["missing_writing_sources"]) == missing
    assert view["affected_verified_ids"] == affected
    assert view["lost_all_proof_ids"] == lost
    assert fixture == original
    complete = dependency_view(range(1, 8), fixture)
    assert complete["source_count"] == 67
    assert not any(complete[key] for key in complete if key != "source_count")


def test_public_delivery_is_one_complete_report_with_separate_blockers():
    from deep_research.report_claims import parse_claims

    fixture = baseline()
    assert len(fixture["claims"]) == 42 and len(fixture["independent_proofs"]) == 34
    assert len(fixture["proofs"]) == len(fixture["verified_ids"]) == 31
    assert len(fixture["pending_ids"]) == 11
    assert set(fixture["independent_proofs"]) - set(fixture["proofs"]) == {7, 14, 21}
    assert len(fixture["writing_source_ids"]) == 24 and len(fixture["citations"]) == 12
    report, events = fixture["report"], fixture["report_events"]
    assert len(report) == 4461 and len(report.encode()) == 7281
    assert len(parse_claims(report)) == 42
    assert len(events) == 24 and "".join(event["text"] for event in events) == report
    offset = 0
    for event in events:
        assert event["offset"] == offset
        offset += len(event["text"].encode())
    assert offset == fixture["report_complete"]["bytes"]
    assert fixture["report_complete"]["sha256"] == digest(report)
    assert fixture["status"]["manual_revisions"] == 0 and not fixture["status"]["passed"]
    assert fixture["confirmed_scope"]["excluded"]
    assert fixture["confirmed_scope"]["custom_directions"]
    assert "必须核对" in fixture["user_requirements"]
    for number in (27, 35, 36, 37):
        assert not re.search(r"\[\d+\]", fixture["claims"][number - 1]["text"])


def test_confirmed_scope_is_a_valid_proposal_with_rejected_candidate_and_real_required_page():
    from deep_research.scoping_contract import Proposal, Selection

    state = confirmed_state()
    original = deepcopy(state)
    proposal = Proposal.model_validate(state["scoping"])
    selection = Selection(objects={"left": "alpha", "right": "beta-desktop"},
                          direction_ids=[proposal.directions[0].id],
                          custom_directions=proposal.confirmed_scope.custom_directions)
    assert proposal.snapshot(selection, state["active_turn_id"]) == proposal.confirmed_scope
    right = next(obj for obj in proposal.objects if obj.slot == "right")
    assert right.selected == "beta-desktop"
    assert {candidate.id for candidate in right.candidates} == {"beta-desktop", "beta-terminal"}
    assert proposal.confirmed_scope.excluded == ["展开 Beta Terminal 的安装与命令"]
    required_url = next(source.url for source in proposal.sources if source.id == "source-2")
    assert required_url in state["user_requirements"]
    assert required_url not in {url for obj in proposal.confirmed_scope.objects for url in obj.urls}
    assert f"允许来源限于 {required_url} 和 https://docs.example.org" in state["user_requirements"]
    assert state == original and confirmed_state() == original


def test_captured_body_is_absent_from_writing_and_survives_ordered_receipt_inputs():
    fixture = capture_fixture()
    original = deepcopy(fixture)
    page, counterexample = fixture["page"], fixture["counterexample"]
    assert len(page["text"]) == page["body_characters"] == page["end"] == 2065
    assert page["start"] == 0 and not page["truncated"]
    assert digest(page["text"]) == page["body_sha256"]
    assert page["task_uses"][0]["consumer_task_id"] == "task-2"
    assert page["url"] == counterexample["url"]
    assert page["body_sha256"] != counterexample["body_sha256"]
    assert digest(counterexample["text"]) == counterexample["body_sha256"]
    assert page["url"] not in {record["url"] for record in fixture["writing_source_evidence"]}
    assert "三个指定页面均未返回" in fixture["false_capture_claim"]["text"]
    assert len(fixture["requested_urls"]) == 3
    assert len(fixture["unknown_urls"]) == 2
    task_records = {record["task_id"]: record for record in fixture["task_records"]}
    for order in fixture["task_record_orders"]:
        assert {record["task_id"]: record for record in order} == task_records
    receipt_by_id = {receipt["receipt_id"]: receipt for receipt in fixture["receipts"]}
    assert {receipt["task_id"] for receipt in fixture["receipts"]
            if receipt["status"] == "not_found"} == {"task-5", "task-6"}
    expected_versions = {(record["url"], record["body_sha256"])
                         for record in fixture["expected_versions"]}
    for order in fixture["receipt_orders"]:
        assert {receipt["receipt_id"]: receipt for receipt in order} == receipt_by_id
        assert all(receipt == receipt_by_id[receipt["receipt_id"]] for receipt in order)
        versions = {(record["url"], record["body_sha256"])
                    for receipt in order for record in receipt["source_evidence"]}
        assert versions == expected_versions
    assert fixture == original and capture_fixture() == original


def test_material_counterexamples_have_the_declared_accounting_and_boundaries():
    inputs = compression_inputs()
    assert sum(map(len, inputs["raw_notes"])) == 78096
    assert sum(map(len, inputs["exact_24000_notes"])) == 24000
    assert len(inputs["joined_24006"]) == 24006
    assert "/issues/10700" in inputs["path_units"][0]
    assert "?item=1024&edition=3" in inputs["path_units"][1]
    assert "#support" in inputs["path_units"][2]
    assert "`agent.run(version='3.1.2')`" in inputs["path_units"][3]


def test_window_c_has_a_real_feasible_same_budget_thirteenth_span():
    fixture = window_fixture()
    original = deepcopy(fixture)
    records = {row["source_id"]: row for row in fixture["records"]}
    assert len(records) == 12 and len(fixture["required_spans"]) == 13
    for record in records.values():
        assert digest(record["text"]) == record["body_sha256"]
        assert len(record["text"]) == record["body_characters"]
    assert len(records[12]["text"]) == 10238
    covered = []
    for windows in (fixture["old_windows"], fixture["pinned_windows"]):
        assert sum(window["end"] - window["start"] for window in windows) == 48000
        assert {window["source_id"] for window in windows} == set(records)
        count = 0
        for span in fixture["required_spans"]:
            assert records[span["source_id"]]["text"][span["start"]:span["end"]] == span["text"]
            assert digest(span["text"]) == span["text_sha256"]
            count += any(window["source_id"] == span["source_id"] and
                         window["start"] <= span["start"] and span["end"] <= window["end"]
                         for window in windows)
        covered.append(count)
    assert covered == [12, 13]
    assert records[12]["text"].count(records[12]["text"][5226:5402]) == 1
    assert any(span["claim_id"] == 13 and "supported agents" in span["text"] for span in fixture["required_spans"])
    assert any(span["claim_id"] == 39 and "without taking control" in span["text"] for span in fixture["required_spans"])
    for old in fixture["original_writing_windows"]:
        assert any(new["source_id"] == old["source_id"] and new["start"] <= old["start"] and
                   old["end"] <= new["end"] for new in fixture["pinned_windows"])
    assert fixture == original
