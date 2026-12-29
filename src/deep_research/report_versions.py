"""Keep readable report versions separate from publication and action ownership."""

from copy import deepcopy
import hashlib
import json

from deep_research.report_claims import parse_claims
from deep_research.report_issues import compare_issue_sets, full_blocking_count, usable_issue_set


def _sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _valid_metadata(version, research_id):
    if not isinstance(version, dict) or version.get("complete") is not True or version.get("research_id") != research_id:
        return False
    review = version.get("review")
    return (isinstance(review, dict) and version.get("report_sha256") == version.get("version_id")
            and bool(version.get("writing_attempt_id")) and bool(version.get("run_id")) and bool(version.get("turn_id"))
            and review.get("report_sha256") == version.get("report_sha256")
            and review.get("writing_attempt_id") == version.get("writing_attempt_id")
            and review.get("research_id") == research_id and review.get("run_id") == version.get("run_id")
            and review.get("turn_id") == version.get("turn_id"))


def _hydrate_version(version, research_id):
    """Resolve an exact finished body from the existing report journal, never execute."""
    if not _valid_metadata(version, research_id):
        return None
    hydrated = deepcopy(version)
    text = hydrated.get("text")
    if text is None and version.get("thread_id") and version.get("attempt_id"):
        from deep_research.event_journal import EventIdentity
        from deep_research.report_streaming import load_report_candidate
        text = load_report_candidate(EventIdentity(version["thread_id"], version["run_id"], research_id, version["turn_id"]),
                                     version["attempt_id"], version["review"])
    if not isinstance(text, str) or not text.strip() or version["report_sha256"] != _sha(text):
        return None
    hydrated["text"] = text
    return hydrated


def valid_report_version(version, research_id):
    """A saved version must prove its own complete text and review ownership."""
    return _hydrate_version(version, research_id) is not None


def _requirements(state):
    return _sha(json.dumps([state.get("user_requirements", ""), state.get("research_constraints", {}),
                            state.get("effective_config", {})], sort_keys=True, ensure_ascii=False))


def _progress(previous, current, mapping, edited_ids):
    review = current["review"]
    summary = review.get("verification_summary") or {}
    return {"version": 1, "comparable": mapping["comparable"], "modified_ids": sorted(set(edited_ids)),
            "reused_ids": list(review.get("reused_claim_ids", [])), "pending_ids": list(summary.get("pending_ids", [])),
            "deferred_ids": list(review.get("deferred_revision_claim_ids", [])),
            "resolved_issue_ids": list(mapping["resolved_ids"]), "new_issue_ids": list(mapping["new_ids"]),
            "unmatched_issue_ids": list(mapping["unmatched_ids"]),
            "blocking_before": full_blocking_count(previous["review"]) if previous else None,
            "blocking_after": full_blocking_count(review)}


def _retention(previous, current, edited_ids):
    old, new = previous["review"], current["review"]
    if new.get("status") != "completed":
        return False, "verification_unavailable"
    if "issue_set" in new and usable_issue_set(new, current["text"]) is None:
        return False, "comparison_unavailable"
    if new.get("passed") is True:
        return True, "verification_passed"
    if old.get("status") != "completed":
        return True, "completed_verification_available"
    if previous.get("requirements_sha256") != current.get("requirements_sha256"):
        return False, "requirements_changed"
    before, after = full_blocking_count(old), full_blocking_count(new)
    matched, mapping = compare_issue_sets(old, new, previous["text"], current["text"], edited_ids=edited_ids)
    if isinstance(matched, dict):
        new["issue_set"] = matched
    if not mapping["comparable"] or before is None or after is None:
        return False, "comparison_unavailable"
    if mapping["new_ids"]:
        return False, "new_blocking_issues"
    old_claims, new_claims = parse_claims(previous["text"]), parse_claims(current["text"])
    new_keys = {claim.key: claim.claim_id for claim in new_claims}
    correspondence = {claim.claim_id: new_keys[claim.key] for claim in old_claims if claim.key in new_keys}
    correspondence.update({number: number for number in edited_ids})
    old_pending = set((old.get("verification_summary") or {}).get("pending_ids", []))
    mapped_pending = {correspondence[number] for number in old_pending if number in correspondence}
    if set((new.get("verification_summary") or {}).get("pending_ids", [])) - mapped_pending:
        return False, "verified_content_regressed"
    if not mapping["resolved_ids"]:
        return False, "no_mapped_issue_resolved"
    required = set(previous.get("required_direction_ids", []))
    old_coverage = old.get("requirement_coverage", [])
    new_coverage = new.get("requirement_coverage", [])
    old_directions = {row["direction_id"] for row in old_coverage if row.get("verified")}
    new_directions = {row["direction_id"] for row in new_coverage if row.get("verified")}
    if required and not required <= old_directions & new_directions:
        return False, "requirement_coverage_unconfirmed"
    if old_directions - new_directions:
        return False, "requirement_coverage_regressed"
    if not after < before:
        return False, "no_verified_improvement"
    return True, "verified_improvement"


def keep_report_version(state, report, review, identity=None, *, parent_sha256=None, edited_ids=(), stop_reason=None):
    """Return durable snapshots after a finished body, including unavailable audits.

    This function can select a reading default. The API must independently
    validate action_report_sha256 against the current accepted receipt.
    """
    identity = identity or {}
    research_id = state.get("active_research_id", "")
    versions = [hydrated for row in state.get("report_versions", []) if (hydrated := _hydrate_version(row, research_id)) is not None]
    if not isinstance(report, str) or not report.strip() or review.get("report_sha256") != _sha(report):
        return {"report_versions": versions, "report_selection": deepcopy(state.get("report_selection", {}))}
    report_sha256 = _sha(report)
    entry = {
        "version_id": report_sha256, "report_sha256": report_sha256,
        "parent_report_sha256": parent_sha256 or review.get("revision_of_report_sha256"),
        "writing_attempt_id": review.get("writing_attempt_id", ""),
        "run_id": identity.get("report_run_id", identity.get("run_id", "")),
        "thread_id": identity.get("thread_id", ""),
        "turn_id": identity.get("report_turn_id", state.get("active_turn_id", "")),
        "attempt_id": identity.get("report_attempt_id", identity.get("attempt_id", "")),
        "research_id": research_id, "complete": True, "text": report,
        "requirements_sha256": _requirements(state), "review": deepcopy(review),
        "required_direction_ids": [row["id"] for row in state.get("coverage_requirements", [])],
    }
    existing = next((row for row in versions if row["report_sha256"] == report_sha256), None)
    if existing:
        entry["review_history"] = [*existing.get("review_history", [existing["review"]]), deepcopy(review)]
        versions[versions.index(existing)] = entry
    else:
        entry["review_history"] = [deepcopy(review)]
        versions.append(entry)
    parent = next((row for row in versions if row["report_sha256"] == entry["parent_report_sha256"]), None)
    mapping = {"comparable": False, "resolved_ids": [], "new_ids": [], "unmatched_ids": []}
    if parent:
        matched, mapping = compare_issue_sets(parent["review"], entry["review"], parent["text"], report,
                                             edited_ids=edited_ids)
        if isinstance(matched, dict):
            entry["review"]["issue_set"] = matched
    progress = _progress(parent, entry, mapping, edited_ids)
    entry["revision_progress"] = progress
    entry["review"]["revision_progress"] = progress
    old_selection = state.get("report_selection") or {}
    preferred = next((row for row in versions if row["report_sha256"] == old_selection.get("preferred_report_sha256")), None)
    if preferred is None:
        # Prefer a genuine completed audit when recovering an older readable
        # version. Never choose an earlier passed review for identical text.
        preferred = next((row for row in versions if row["review"].get("status") == "completed"), entry)
    reason = "first_complete_report"
    if preferred is entry:
        verified = review.get("passed") is True and ("issue_set" not in review or usable_issue_set(review, report) is not None)
        reason = "verification_passed" if verified else "latest_same_report_review" if existing else reason
    else:
        # Compare to the retained best version, even when the latest parent
        # was itself a regression. Only exact mappings or a direct local edit
        # can make that comparison reliable.
        comparison_edits = edited_ids if entry["parent_report_sha256"] == preferred["report_sha256"] else ()
        promote, reason = _retention(preferred, entry, comparison_edits)
        if promote:
            preferred = entry
    entry["retention_reason"] = reason
    selection = {"version": 1, "preferred_report_sha256": preferred["report_sha256"],
                 "latest_report_sha256": report_sha256, "action_report_sha256": report_sha256,
                 "reason": reason, "stop_reason": stop_reason}
    return {"report_versions": versions, "report_selection": selection}


def stop_report_versions(state, reason):
    selection = deepcopy(state.get("report_selection") or {})
    if selection:
        selection["stop_reason"] = reason
    return {"report_versions": deepcopy(state.get("report_versions", [])), "report_selection": selection}


def public_versions(state, research_id):
    """Filter safe readable snapshots; execution permission belongs to the API."""
    fields = {"version_id", "report_sha256", "parent_report_sha256", "writing_attempt_id", "run_id", "turn_id",
              "attempt_id", "research_id", "complete", "text", "review", "review_history", "revision_progress", "retention_reason"}
    versions = [{key: deepcopy(value) for key, value in hydrated.items() if key in fields}
                for row in state.get("report_versions", []) if (hydrated := _hydrate_version(row, research_id)) is not None]
    available = {row["report_sha256"] for row in versions}
    selection = state.get("report_selection") or {}
    if not available:
        return {"report_versions": [], "report_selection": {}}
    fallback = versions[-1]["report_sha256"]
    return {"report_versions": versions, "report_selection": {
        "version": 1,
        "preferred_report_sha256": selection.get("preferred_report_sha256") if selection.get("preferred_report_sha256") in available else fallback,
        "latest_report_sha256": selection.get("latest_report_sha256") if selection.get("latest_report_sha256") in available else fallback,
        "action_report_sha256": None,
        "reason": selection.get("reason", "restored_complete_report"), "stop_reason": selection.get("stop_reason"),
    }}


def report_version_state(state):
    """Persist report identities instead of copying managed bodies into checkpoints."""
    versions = deepcopy(state.get("report_versions", []))
    for row in versions:
        if row.get("thread_id") and row.get("attempt_id"):
            row.pop("text", None)
    return {"report_versions": versions, "report_selection": deepcopy(state.get("report_selection", {}))}
