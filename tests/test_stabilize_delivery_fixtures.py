"""Freeze the public historical facts before running new-policy regressions."""

from copy import deepcopy

import pytest

from tests.evidence_control_fixtures import digest
from tests.stabilize_delivery_fixtures import h1, h2, h3, h4, unfamiliar


def test_h1_keeps_both_original_statistics_and_missing_77_detail():
    from deep_research.report_claims import report_claims

    fixture = h1()
    old, revised = fixture["legacy_review"]["verification_summary"], fixture["legacy_revision_review"]["verification_summary"]
    assert [len(old[key]) for key in ("eligible_ids", "verified_ids", "pending_ids", "findings")] == [107, 94, 13, 12]
    assert [len(revised[key]) for key in ("eligible_ids", "verified_ids", "pending_ids")] == [35, 29, 6]
    assert 77 in old["pending_ids"] and not any(row["claim_id"] == 77 for row in old["findings"])
    assert fixture["legacy_review"]["report_sha256"] == digest(fixture["report"])
    assert fixture["differences"]
    assert len(report_claims(fixture["report"])) == 107
    assert len(report_claims(fixture["revision_report"])) == 35


def test_h2_keeps_local_labels_last_round_and_sixteen_same_capture_excerpts():
    fixture = h2()
    assert len(fixture["tasks"]) == 7 and len(fixture["rounds"]) == 4
    assert [len(row["task_ids"]) for row in fixture["rounds"]] == [3, 0, 2, 2]
    assert not fixture["end_of_round_has_complete"]
    summary = fixture["legacy_review"]["verification_summary"]
    assert [len(summary[key]) for key in ("eligible_ids", "verified_ids", "pending_ids")] == [42, 31, 11]
    assert len(fixture["independent_proofs"]) == 34
    assert len({row["url"] for row in fixture["references"] if row["local_id"] == 1}) == 7
    assert len(fixture["nine_locations"]) == 9 and len(fixture["sixteen_excerpts"]) == 16
    assert len({row["url"] for row in fixture["sixteen_excerpts"]}) == 5
    archive = {(row["url"], row["body_sha256"]): row for row in fixture["review_material"]}
    for excerpt in fixture["sixteen_excerpts"]:
        assert excerpt["text"] == archive[excerpt["url"], excerpt["body_sha256"]]["text"][excerpt["start"]:excerpt["end"]]


@pytest.mark.parametrize("factory,count,bytes_", [(h3, 35, 9921), (h4, 59, 12255)])
def test_h3_h4_delivery_has_continuous_bytes_and_recomputed_synthetic_digest(factory, count, bytes_):
    fixture = factory()
    assert len(fixture["report_events"]) == count
    assert len(fixture["report"].encode()) == bytes_
    assert "".join(row["text"] for row in fixture["report_events"]) == fixture["report"]
    offset = 0
    for row in fixture["report_events"]:
        assert row["offset"] == offset
        offset += len(row["text"].encode())
    assert offset == fixture["report_complete"]["bytes"]
    assert fixture["report_complete"]["sha256"] == digest(fixture["report"])
    assert fixture["differences"]


def test_h3_does_not_prefill_optional_quote_coordinates_or_new_permissions():
    from deep_research.report_claims import report_claims

    fixture = h3()
    summary = fixture["legacy_review"]["verification_summary"]
    assert [len(summary[key]) for key in ("eligible_ids", "verified_ids", "pending_ids")] == [53, 44, 9]
    assert len(fixture["pages"]) == 46 and len(fixture["first_inputs"]) == 6
    anchors = [anchor for row in fixture["legacy_review"]["rejected_source_support"] for anchor in row["evidence"]]
    assert len(anchors) == 3 and all("start" not in anchor and "end" not in anchor for anchor in anchors)
    assert fixture["old_plans"] == {"total": 9, "rejected_before_dispatch": 6, "succeeded": 3}
    assert "recovery" not in fixture and "allowed" not in fixture
    assert len(report_claims(fixture["report"])) == 53


def test_h4_preserves_bad_light_success_and_missing_usage_as_raw_history():
    fixture = h4()
    original = deepcopy(fixture)
    assert len(fixture["report"]) == 6956
    assert fixture["legacy_review_prefix_characters"] == 277225
    assert fixture["legacy_review"]["passed"] is True
    assert fixture["legacy_review"]["revision_advice"]["action"] == "none"
    assert [row["severity"] for row in fixture["light_issues"]] == ["important", "important", "general", "suggestion"]
    assert fixture["legacy_observation"]["selection_reason"] == "verification_passed"
    assert sum(row["end"] - row["start"] for row in fixture["writer_ranges"]) == 48000
    assert fixture["legacy_usage"]["formal"] == {"model_requests": 42, "search_requests": 16, "total_tokens": 644965}
    assert "total_tokens" not in fixture["legacy_usage"]["light_review"]
    assert [row["dispatched"] for row in fixture["five_rejections_four_successes"]] == [False] * 5 + [True] * 4
    assert fixture == original


@pytest.mark.parametrize("names", [("甲馆", "乙馆"), ("North Gallery", "River Museum"), ("Salle A", "Salle B")])
def test_n_keeps_object_specific_questions_and_distinct_notice_versions(names):
    fixture = unfamiliar(names=names, reverse=True)
    assert [row["objects"] for row in fixture["scope"]["directions"]] == [["venue-left", "venue-right"], ["venue-left"], ["venue-right"]]
    duplicates = [row for row in fixture["pages"] if row["url"] == fixture["pages"][-1]["url"]]
    assert len(duplicates) == 2 and len({row["body_sha256"] for row in duplicates}) == 2
    assert "South City" in fixture["pages"][1]["text"]
