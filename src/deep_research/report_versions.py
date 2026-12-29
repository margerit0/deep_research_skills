"""Keep readable report versions separate from publication and action ownership."""

from copy import deepcopy
import hashlib
import json
import re

from deep_research.report_claims import parse_claims
from deep_research.report_issues import (
    compare_issue_sets, full_blocking_count, usable_issue_diagnostics, usable_issue_set, valid_issue_projection,
)
from deep_research.research_requirements import normalized_url


_ADVICE_CODES = {
    "needs_evidence", "needs_review", "no_safe_edit", "review_budget", "untrusted_issue_set",
    "claim_limit", "unsafe_dependency_group", "unlocatable_claim", "unverified_reference",
    "invalid_revision_evidence", "cited_source_unavailable", "incomplete_revision_group",
    "revision_review_report_mismatch", "invalid_revision_references", "invalid_required_spans",
    "invalid_required_span", "required_span_research_mismatch", "uncited_required_source",
    "required_source_version_unavailable", "ambiguous_required_quote", "required_quote_unavailable",
    "invalid_required_range", "required_range_unavailable", "required_quote_mismatch",
    "required_quote_digest_mismatch", "required_batch_mismatch", "original_writer_version_unavailable",
    "required_writer_version_mismatch", "ambiguous_cited_source_version", "required_evidence_budget",
    "revision_sources_unavailable", "required_span_not_visible", "original_writer_range_not_visible",
}


def public_revision_advice(advice, report_sha256, claim_limit):
    """A safe draft-bound preview, never a recovery or writing permission."""
    if (not isinstance(advice, dict) or type(advice.get("version")) is not int or advice["version"] != 1
            or not isinstance(report_sha256, str) or re.fullmatch(r"[a-f0-9]{64}", report_sha256) is None
            or advice.get("report_sha256") != report_sha256
            or type(claim_limit) is not int or not 1 <= claim_limit <= 160
            or not isinstance(advice.get("action"), str)
            or advice["action"] not in {"revise_report", "supplement", "review_report", "none"}):
        return None
    selected, deferred = advice.get("selected_claim_ids"), advice.get("deferred_claim_ids")
    if (any(not isinstance(values, list) or len(values) > 160
            or any(type(number) is not int or not 1 <= number <= claim_limit for number in values)
            or len(set(values)) != len(values) for values in (selected, deferred))
            or set(selected) & set(deferred)
            or advice["action"] != "revise_report" and selected):
        return None
    reasons = advice.get("deferred_reasons")
    if not isinstance(reasons, list) or len(reasons) > 161:
        return None
    public_reasons, seen = [], set()
    for reason in reasons:
        if not isinstance(reason, dict):
            return None
        number, code = reason.get("claim_id"), reason.get("code")
        if (type(number) is not int or number not in {0, *deferred} or number in seen
                or not isinstance(code, str) or not code.strip()):
            return None
        seen.add(number)
        public_reasons.append({"claim_id": number, "code": code if code in _ADVICE_CODES else "no_safe_edit"})
    return {"version": 1, "report_sha256": report_sha256, "action": advice["action"],
            "selected_claim_ids": sorted(selected), "deferred_claim_ids": sorted(deferred),
            "deferred_reasons": sorted(public_reasons, key=lambda row: row["claim_id"])}


def _public_review(review, report_sha256, claim_limit, report, research_id):
    """Strip private additions while preserving established readable feedback."""
    fields = {"status", "passed", "review_strategy", "light_issues", "writing_attempt_id", "claim_parser_version", "claim_context_version", "report_sha256",
              "research_id", "run_id", "turn_id", "attempt_id", "issues", "issue_claim_ids", "warnings",
              "suggestions", "claim_locations", "verification_summary", "revision_progress", "issue_set",
              "issue_diagnostics", "repaired_claim_ids", "reused_claim_ids", "deferred_revision_claim_ids",
              "revision_of_report_sha256", "revision_strategy", "source_support", "verified_claim_support", "rejected_source_support",
              "whole_report_review", "requirement_coverage", "task_coverage", "error_type", "diagnostics",
              "review_budget", "required_supplemental_correction", "body_han_count", "body_han_bounds",
              "scope_review_version", "presentation_review_version"}
    if not isinstance(review, dict):
        return {}
    result = {key: deepcopy(value) for key, value in review.items() if key in fields}
    if result.get("status") != "completed":
        result.pop("passed", None)
    if isinstance(result.get("issue_set"), dict):
        findings = result["issue_set"]
        result["issue_set"] = {key: value for key, value in findings.items()
                               if key in {"version", "complete", "report_sha256", "issues"}}
        if isinstance(findings.get("issues"), list):
            issue_fields = {"issue_id", "type", "severity", "reason", "target_ids", "context_ids", "potential_ids",
                            "location", "strategy", "status", "diagnostic_source", "diagnostic_code"}
            result["issue_set"]["issues"] = [{key: value for key, value in issue.items() if key in issue_fields}
                                             if isinstance(issue, dict) else issue for issue in findings["issues"]]
    findings = usable_issue_set(review, report) if "issue_set" in review else None
    constraints = usable_issue_diagnostics(review, findings) if findings is not None else None
    if "issue_diagnostics" in review:
        result["issue_diagnostics"] = {"version": 1, "report_sha256": report_sha256,
                                       "complete": constraints is not None, "items": []}
        if constraints is not None:
            item_fields = {"issue_id", "source", "code", "type", "strategy", "target_ids", "context_ids",
                           "allowed_actions", "required_permission"}
            result["issue_diagnostics"]["items"] = [{key: deepcopy(value) for key, value in item.items() if key in item_fields}
                                                    for item in constraints.values()]
    for key in ("source_support", "verified_claim_support", "rejected_source_support"):
        if not isinstance(result.get(key), list):
            continue
        support_fields = {"claim_id", "claim_sha256", "group_sha256", "heading_for", "scope_note", "scope_candidate",
                          "scope_verification", "presentation_note", "presentation_verification", "task_replies"}
        anchor_fields = {"url", "body_sha256", "quote_sha256", "start", "end"}
        proof_fields = {"version", "kind", "report_sha256", "presentation_report_characters", "claim_step_sha256",
                        "claim_receipt_key", "claim_decision_sha256", "excerpt_step_sha256", "excerpt_receipt_key",
                        "excerpt_decision_sha256"}
        public_support = []
        for item in result[key]:
            if not isinstance(item, dict):
                continue
            safe = {field: value for field, value in item.items() if field in support_fields}
            anchors = item.get("evidence", [])
            safe["evidence"] = []
            for anchor in anchors if isinstance(anchors, list) else []:
                if not isinstance(anchor, dict):
                    continue
                evidence = {}
                for field, value in anchor.items():
                    if field not in anchor_fields:
                        continue
                    if field == "url" and isinstance(value, str) and normalized_url(value):
                        evidence[field] = value
                    elif field in {"body_sha256", "quote_sha256"} and isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value):
                        evidence[field] = value
                    elif field in {"start", "end"} and type(value) is int and value >= 0:
                        evidence[field] = value
                safe["evidence"].append(evidence)
            for proof in ("scope_verification", "presentation_verification"):
                if isinstance(safe.get(proof), dict):
                    safe[proof] = {field: value for field, value in safe[proof].items() if field in proof_fields and (
                        field == "version" and type(value) is int and value == 1
                        or field == "kind" and value == "report_presentation"
                        or field == "presentation_report_characters" and type(value) is int and 1 <= value <= 48000
                        or field.endswith("sha256") and isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value)
                        or field.endswith("receipt_key") and isinstance(value, str)
                        and re.fullmatch(r"(?:validated_review_v1:)?[a-f0-9]{64}", value)
                    )}
            if isinstance(safe.get("task_replies"), list):
                safe["task_replies"] = [{field: value for field, value in reply.items() if field in {"task_id", "turn_id"}}
                                        for reply in safe["task_replies"] if isinstance(reply, dict)]
            public_support.append(safe)
        result[key] = public_support
    advice = public_revision_advice(review.get("revision_advice"), report_sha256, claim_limit)
    if advice is not None:
        result["revision_advice"] = advice
    identity_matches = (review.get("report_sha256", report_sha256) == report_sha256
                        and review.get("research_id", research_id) == research_id)
    untrusted = (review.get("status") == "completed" and ("issue_set" in review or "issue_diagnostics" in review)
                 and (findings is None or not valid_issue_projection(review, findings, claim_limit) or constraints is None))
    if not identity_matches or untrusted:
        result.update(status="unavailable", error_type="ReportReviewFormatError")
        for key in ("passed", "source_support", "reused_claim_ids", "verification_summary", "revision_advice"):
            result.pop(key, None)
    return result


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
            original_issues = (entry["review"].get("issue_set") or {}).get("issues", [])
            matched_issues = matched.get("issues", [])
            diagnostics = entry["review"].get("issue_diagnostics")
            if (isinstance(diagnostics, dict) and type(diagnostics.get("version")) is int
                    and diagnostics["version"] == 1 and isinstance(diagnostics.get("items"), list)
                    and len(original_issues) == len(matched_issues)
                    and all(all(before.get(key) == after.get(key) for key in
                                ("type", "reason", "target_ids", "context_ids", "location", "strategy"))
                            for before, after in zip(original_issues, matched_issues))):
                identities = {before["issue_id"]: after["issue_id"]
                              for before, after in zip(original_issues, matched_issues)}
                diagnostics["items"] = [{**item, "issue_id": identities.get(item.get("issue_id"), item.get("issue_id"))}
                                        if isinstance(item, dict) else item for item in diagnostics["items"]]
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
    for version in versions:
        limit = len(parse_claims(version["text"]))
        version["review"] = _public_review(version["review"], version["report_sha256"], limit, version["text"], research_id)
        if isinstance(version.get("review_history"), list):
            version["review_history"] = [_public_review(review, version["report_sha256"], limit, version["text"], research_id)
                                         for review in version["review_history"]]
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
