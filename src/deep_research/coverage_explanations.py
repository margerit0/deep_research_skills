"""Controlled research explanations; private observations never cross this view."""

from copy import deepcopy
import ipaddress
import json
import re
from urllib.parse import parse_qsl, urlsplit

from deep_research.research_requirements import normalized_url


KINDS = {"pending", "missing_condition", "scope_difference", "conflicting_evidence",
         "required_page_missing", "required_page_partial", "task_incomplete", "budget_limited", "detail_unavailable"}
FOCUSES = {"native_capability", "integration_capability", "applicable_version", "necessary_condition",
           "comparable_benchmark", "time_scope", "region_scope"}
SUBJECTS = {"subagent", "parallel_workspace", "orchestration", "benchmark", "group_booking",
            "opening_hours", "holiday_hours", "fees", "accessibility"}
ROLES = {"capability_table", "integration_guide", "native_feature_list", "official_document",
         "comparison", "required_page", "terms", "schedule", "quote"}
SUBJECT_TERMS = {
    "subagent": r"子代理|sub[ -]?agents?",
    "parallel_workspace": r"并行工作区|parallel workspaces?",
    "orchestration": r"编排|orchestrat",
    "benchmark": r"基准|benchmark|同工作负载",
    "group_booking": r"团体预约|group book|group reserv",
    "opening_hours": r"开放时间|opening hours",
    "holiday_hours": r"假日|节假日|holiday",
    "fees": r"费用|报价|fees|pricing",
    "accessibility": r"无障碍|accessib",
}


def public_url(value):
    """Only public HTTP(S) links, retaining non-sensitive version parameters."""
    if not isinstance(value, str) or len(value) > 4096:
        return None
    url = normalized_url(value)
    if not url:
        return None
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")) or "." not in host:
        return None
    try:
        if not ipaddress.ip_address(host).is_global:
            return None
    except ValueError:
        pass
    if any(re.search(r"token|secret|passw|credential|api.?key|auth|signature|session|email", key, re.I)
           for key, _ in parse_qsl(parsed.query)):
        return None
    return url


def _label(value, maximum=2000):
    return (isinstance(value, str) and bool(value.strip()) and len(value) <= maximum
            and not re.search(r"[<>\x00-\x1f]", value))


def public_explanation(value, directions, missing=()):
    """Rebuild allowlisted fields item by item, including repeated projections."""
    if not isinstance(value, dict) or type(value.get("version")) is not int or value["version"] != 1:
        return None
    rows = value.get("items")
    if not isinstance(rows, list):
        return None
    by_id = {row["id"]: row for row in directions}
    result, seen = [], set()
    for item in rows:
        if not isinstance(item, dict) or not isinstance(item.get("kind"), str) or item["kind"] not in KINDS:
            continue
        direction = by_id.get(item.get("direction_id")) if isinstance(item.get("direction_id"), str) else None
        if direction is None:
            continue
        dimension = item.get("dimension")
        if not _label(dimension) or dimension not in direction.get("dimensions", [direction["text"]]):
            continue
        current = {"direction_id": direction["id"], "dimension": dimension, "kind": item["kind"]}
        obj = item.get("object_id")
        if obj is not None:
            labels = direction.get("object_labels", {})
            if not isinstance(obj, str) or obj not in direction.get("object_ids", []) or not _label(item.get("object_label"), 200):
                continue
            if not isinstance(labels, dict) or labels.get(obj) != item["object_label"]:
                continue
            current.update(object_id=obj, object_label=item["object_label"])
        for key, enum in (("focus", FOCUSES), ("subject", SUBJECTS)):
            if isinstance(item.get(key), str) and item[key] in enum:
                current[key] = item[key]
        if item.get("budget") in ("query", "summary", "supervisor") and item["kind"] == "budget_limited":
            current["budget"] = item["budget"]
        evidence = []
        allowed = set(direction.get("source_urls", []))
        if obj is not None and isinstance(direction.get("object_source_urls"), dict):
            allowed &= set(direction["object_source_urls"].get(obj, []))
        if item["kind"] in {"required_page_missing", "required_page_partial"}:
            allowed |= set(missing)
        for source in item.get("evidence", []) if isinstance(item.get("evidence", []), list) else []:
            if not isinstance(source, dict) or not isinstance(source.get("role"), str) or source["role"] not in ROLES:
                continue
            url = public_url(source.get("url"))
            if url and url in allowed:
                link = {"role": source["role"], "url": url}
                if link not in evidence:
                    evidence.append(link)
            if len(evidence) == 4:
                break
        current["evidence"] = evidence
        # A missing side must never imply a proven difference of two scopes.
        if current["kind"] == "scope_difference" and len({row["role"] for row in evidence}) < 2:
            current.update(kind="detail_unavailable")
            current.pop("subject", None)
            current.pop("focus", None)
        key = json.dumps(current, sort_keys=True, ensure_ascii=False)
        if key not in seen:
            seen.add(key)
            result.append(current)
    # Prefer explicit independent limitations to their derived pending item.
    affected = {(row["direction_id"], row.get("object_id"), row["dimension"]) for row in result
                if row["kind"] != "pending"}
    result = [row for row in result if row["kind"] != "pending" or
              (row["direction_id"], row.get("object_id"), row["dimension"]) not in affected]
    result.sort(key=lambda row: (row["kind"] == "pending", row["direction_id"], row.get("object_id", ""),
                                 row["dimension"], row["kind"], json.dumps(row["evidence"], sort_keys=True)))
    omitted = value.get("omitted_count", 0)
    omitted = omitted if type(omitted) is int and omitted >= 0 else 0
    groups = {}
    for row in result:
        groups.setdefault(row["direction_id"], []).append(row)
    selected = []
    while any(groups.values()) and len(selected) < 256:
        for key in sorted(groups):
            if groups[key] and len(selected) < 256:
                selected.append(groups[key].pop(0))
    total_omitted = omitted + max(0, len(result) - len(selected))
    response = {"version": 1, "items": selected}
    if total_omitted:
        response["omitted_count"] = total_omitted
    return response


def explanation_from_coverage(coverage):
    """Use server-validated active items and accepted object/dimension labels."""
    items = []
    for direction in coverage.get("directions", []):
        labels = direction.get("object_labels", {})
        dimensions = direction.get("dimensions") or [direction["text"]]
        for issue in direction.get("active_gaps", []):
            kind = issue.get("category")
            if kind not in KINDS:
                kind = {"condition": "missing_condition", "conflict": "conflicting_evidence",
                        "required_page": "required_page_missing"}.get(issue.get("kind"), "detail_unavailable")
            dimension = issue.get("dimension")
            if dimension not in dimensions:
                dimension = dimensions[0] if len(dimensions) == 1 else None
            if dimension is None:
                continue
            item = {"direction_id": direction["id"], "dimension": dimension, "kind": kind,
                    "evidence": deepcopy(issue.get("public_evidence", []))}
            obj = issue.get("object_id")
            if obj in labels:
                item.update(object_id=obj, object_label=labels[obj])
            for key in ("focus", "subject", "budget"):
                if key in issue:
                    item[key] = issue[key]
            if issue.get("required_url") and public_url(issue["required_url"]):
                item["evidence"] = [{"role": "required_page", "url": public_url(issue["required_url"])}]
            items.append(item)
        for pending in direction.get("pending", []):
            item = {"direction_id": direction["id"], "dimension": pending["dimension"], "kind": "pending", "evidence": []}
            if pending.get("object_id") in labels:
                item.update(object_id=pending["object_id"], object_label=labels[pending["object_id"]])
            items.append(item)
        if not direction.get("active_gaps") and (direction.get("gaps") or direction.get("conflicts")):
            items.append({"direction_id": direction["id"], "dimension": dimensions[0],
                          "kind": "detail_unavailable", "evidence": []})
    return public_explanation({"version": 1, "items": items}, coverage.get("directions", []),
                              coverage.get("required_pages_missing", [])) or {"version": 1, "items": []}
