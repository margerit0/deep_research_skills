"""Pure settlement of lightweight research facts, independent of stop labels."""

from deep_research.research_requirements import normalized_url


def coverage_valid(coverage, expected_ids=(), owner=None):
    if (not isinstance(coverage, dict) or type(coverage.get("version")) is not int or coverage["version"] != 1
            or type(coverage.get("complete")) is not bool or coverage.get("integrity_unavailable") is True
            or type(coverage.get("source_count")) is not int or coverage["source_count"] < 0
            or coverage.get("details_version", 1) != 1
            or owner and coverage.get("research_id", owner) != owner):
        return False
    rows = coverage.get("directions")
    if not isinstance(rows, list) or not rows or any(not isinstance(row, dict) for row in rows):
        return False
    ids = [row.get("id") for row in rows]
    if any(not isinstance(key, str) or not key for key in ids) or len(set(ids)) != len(ids):
        return False
    if expected_ids and set(ids) != set(expected_ids):
        return False
    missing = coverage.get("required_pages_missing")
    if not isinstance(missing, list) or any(not isinstance(url, str) or not normalized_url(url) for url in missing):
        return False
    for row in rows:
        if (not isinstance(row.get("text"), str) or not row["text"].strip()
                or row.get("status") not in {"pending", "confirmed", "limited"}
                or type(row.get("confirmed")) is not bool
                or (row["status"] == "confirmed") != row["confirmed"]):
            return False
        for key in ("dimensions", "object_ids", "source_urls", "gaps", "conflicts"):
            values = row.get(key)
            if not isinstance(values, list) or any(not isinstance(item, str) or not item.strip() for item in values):
                return False
        if not row["dimensions"] or any(not normalized_url(url) for url in row["source_urls"]):
            return False
        if not isinstance(row.get("active_gaps", []), list) or not isinstance(row.get("pending", []), list):
            return False
        for gap in row.get("active_gaps", []):
            if not isinstance(gap, dict) or not gap.get("gap_id") or gap.get("kind") not in {"condition", "conflict", "required_page"}:
                return False
    if coverage["complete"] and (missing or any(
            row["status"] != "confirmed" or row["gaps"] or row["conflicts"] or row.get("active_gaps")
            or row.get("pending") for row in rows)):
        return False
    return True


def independent_limits(coverage):
    return bool(coverage.get("required_pages_missing") or any(
        row.get("status") == "limited" or row.get("gaps") or row.get("conflicts") or row.get("active_gaps")
        for row in coverage.get("directions", [])))


def _resolved_failure(error, coverage, records):
    if error.get("code") != "researcher_failed" or not error.get("task_id"):
        return False
    task = next((row for row in records if row.get("task_id") == error["task_id"]), None)
    if not task or not task.get("direction_ids"):
        return False
    rows = {row["id"]: row for row in coverage.get("directions", [])}
    required, answered = set(), set()
    for identity in task["direction_ids"]:
        row = rows.get(identity)
        if row is None:
            return False
        required.update((identity, obj, dim) for obj in (task.get("object_ids") or row["object_ids"])
                        for dim in (task.get("dimensions") or row["dimensions"]))
        answered.update((identity, item.get("object_id"), item.get("dimension")) for item in row.get("support", []))
    return bool(required) and required <= answered


def assess_light_research(*, coverage, records, errors, has_materials, coverage_required=True,
                          expected_ids=(), owner=None, report_complete=False):
    """Return current business facts; callers retain original history and labels."""
    valid = coverage_valid(coverage, expected_ids, owner) if coverage_required else True
    limited = independent_limits(coverage) if valid and coverage is not None else coverage_required
    active_errors = [error for error in errors if not (
        error.get("code") == "coverage_gap" and valid and not limited
        or valid and coverage is not None and _resolved_failure(error, coverage, records))]
    unknown = any(error.get("code") in {"supervisor_receipt_unknown", "researcher_receipt_unknown"} for error in active_errors)
    unknown = unknown or any(row.get("status") == "receipt_unknown" for row in records)
    if unknown:
        supervisor, business = "receipt_unknown", "running"
    elif any(row.get("status") == "awaiting_input" for row in records):
        supervisor, business = "awaiting_input", "awaiting_input"
    elif any(row.get("status") in {"running", "pending"} for row in records):
        supervisor, business = "awaiting_settlement", "running"
    elif not has_materials:
        supervisor, business = "failed", "failed"
    else:
        failed = any(row.get("status") == "failed" and row.get("result", {}).get("dispatch_status") != "not_dispatched"
                     and not (valid and coverage is not None and _resolved_failure(
                         {"code": "researcher_failed", "task_id": row.get("task_id")}, coverage, records))
                     for row in records)
        # A failed task disappears from the active limit only when valid
        # same-version judgments cover its required pairs, not on HTTP success.
        supervisor = "partial" if limited or active_errors or failed else "completed"
        business = "partial" if supervisor == "partial" else "succeeded"
    return {"supervisor_status": supervisor, "research_status": business,
            "research_phase": "complete" if report_complete and supervisor in {"completed", "partial"} else "research",
            "coverage_valid": valid, "has_independent_limits": limited, "research_errors": active_errors}
