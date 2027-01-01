"""Rebuild coverage from source-bound judgments without another model request.

The observations contain identities and excerpt digests, never a second copy
of private page bodies. Material arrival, semantic judgment and permission to
query a concrete open issue are deliberately separate facts.
"""

from collections import defaultdict
from copy import deepcopy
import hashlib
import json
import re
from urllib.parse import urlsplit

from deep_research.accepted_research_scope import scope_for, object_names
from deep_research.research_requirements import allowed_sources, constraints_for, extract_urls, normalized_url
from deep_research.source_evidence import research_evidence_inventory, task_material_record, validate_evidence_record
from deep_research.coverage_explanations import (FOCUSES, KINDS, ROLES, SUBJECTS, SUBJECT_TERMS,
                                               explanation_from_coverage, public_explanation, public_url)


DETAILS_VERSION = 1
_UNKNOWN = re.compile(r"尚未(?:判断|核实|确认)|待(?:判断|核实|确认)|无法判断|未作判断|未知|不确定|\b(?:unknown|undetermined|pending|unconfirmed)\b", re.I)
_GENERIC = re.compile(r"该方向尚无可核对的同研究来源依据|尚未调查|未作判断|待判断|使用已有材料|用已有材料|普通恢复|继续研究|进一步研究|更多来源|\b(?:resume|more sources)\b", re.I)
_CONCRETE = re.compile(r"缺少|缺失|尚缺|未取得|未返回|未满足|不一致|冲突|矛盾|条件|版本|权限|限定|交叉核对|\b(?:missing|conflict|condition|version|permission|required|cross.check)\b", re.I)


def public_coverage(coverage, *, research_id=None):
    """Expose coverage facts without judgments, excerpts or accepted replies.

    The server retains the full observation ledger for replay. Public reasons
    come from controlled categories; a model's free text is never copied into
    this view. An explicit unknown format cannot recover a confirmed result.
    """
    if not isinstance(coverage, dict) or not coverage:
        return {}
    detailed = "details_version" in coverage
    known = (type(coverage.get("version")) is int and coverage["version"] == 1
             and ("details_version" not in coverage or
                  type(coverage["details_version"]) is int and coverage["details_version"] == DETAILS_VERSION)
             and (research_id is None or coverage.get("research_id", research_id) == research_id))
    count = coverage.get("source_count")
    known = known and type(count) is int and count >= 0

    def texts(value, limit=2000):
        return list(dict.fromkeys(item.strip()[:limit] for item in value
                                  if isinstance(item, str) and item.strip())) if isinstance(value, list) else []

    def urls(value):
        return list(dict.fromkeys(url for item in texts(value, 4096)
                                  if (url := public_url(item))))

    rows = coverage.get("directions")
    rows_valid = isinstance(rows, list) and len(rows) <= 160
    directions, seen = [], set()
    for row in rows if rows_valid else []:
        if (not isinstance(row, dict) or not isinstance(row.get("id"), str)
                or not row["id"].strip() or row["id"] in seen
                or not isinstance(row.get("text"), str) or not row["text"].strip()):
            rows_valid = False
            continue
        seen.add(row["id"])
        object_ids = texts(row.get("object_ids", []), 200)
        dimensions = texts(row.get("dimensions", [] if detailed else [row["text"]]))
        gaps, conflicts = [], []
        valid = known and type(row.get("confirmed")) is bool
        if detailed:
            valid = valid and all(key in row for key in ("object_ids", "dimensions", "status", "source_urls", "gaps", "conflicts")) and bool(dimensions)
        for key in ("object_ids", "dimensions", "source_urls", "gaps", "conflicts"):
            raw = row.get(key, [])
            maximum = 10000 if key == "source_urls" else 1000 if key in {"gaps", "conflicts"} else 160
            valid = (valid and isinstance(raw, list) and len(raw) <= maximum
                     and all(isinstance(item, str) and item.strip() for item in raw))
        if row.get("gaps"):
            gaps.append("尚有未解决的研究条件或必要依据。")
        if row.get("conflicts"):
            conflicts.append("仍有未解决的同版证据冲突。")
        # These categories are local facts. Keep no free-form reason, support
        # judgment, origin reply or private quote from their internal records.
        active = row.get("active_gaps", [])
        if isinstance(active, list):
            valid = valid and all(isinstance(item, dict) and item.get("kind") in ("required_page", "conflict", "condition")
                                  and isinstance(item.get("gap_id"), str) and item["gap_id"].strip()
                                  for item in active)
            if any(isinstance(item, dict) and item.get("kind") == "required_page" for item in active):
                gaps.append("必读页面尚未取得完整可核对正文。")
            if any(isinstance(item, dict) and item.get("kind") == "conflict" for item in active) and not conflicts:
                conflicts.append("仍有未解决的同版证据冲突。")
            if any(isinstance(item, dict) and item.get("kind") == "condition" for item in active) and not gaps:
                gaps.append("尚有未解决的研究条件或必要依据。")
        else:
            valid = False
        pending = row.get("pending", [])
        if isinstance(pending, list):
            valid = valid and all(isinstance(item, dict) and isinstance(item.get("dimension"), str)
                                  and item["dimension"].strip() and
                                  (item.get("object_id") is None or isinstance(item["object_id"], str))
                                  for item in pending)
        else:
            valid = False
        source_urls = urls(row.get("source_urls", []))
        if len(source_urls) != len(texts(row.get("source_urls", []), 4096)):
            valid = False
        status = row.get("status", "confirmed" if row.get("confirmed") is True else "pending")
        if (not isinstance(status, str) or status not in {"pending", "limited", "confirmed"}
                or (status == "confirmed") != (row.get("confirmed") is True)):
            valid = False
        if not valid:
            gaps.append("覆盖记录无法完整确认。")
        confirmed = valid and row.get("confirmed") is True and not gaps and not conflicts
        projected = {"id": row["id"][:200], "text": row["text"].strip()[:2000],
                           "status": "confirmed" if confirmed else "limited" if gaps or conflicts or status == "limited" else "pending",
                           "confirmed": confirmed, "object_ids": object_ids[:160], "dimensions": dimensions[:160],
                           "source_urls": source_urls[:10000], "gaps": list(dict.fromkeys(gaps)),
                           "conflicts": conflicts}
        labels = row.get("object_labels", {})
        if isinstance(labels, dict):
            projected["object_labels"] = {key: name.strip()[:200] for key, name in labels.items()
                                           if key in object_ids and isinstance(name, str) and name.strip()
                                           and not re.search(r"[<>\x00-\x1f]", name)}
        object_urls = row.get("object_source_urls")
        if isinstance(object_urls, dict):
            projected["object_source_urls"] = {key: [url for url in urls(values) if url in source_urls]
                                               for key, values in object_urls.items()
                                               if key in object_ids and isinstance(values, list) and len(values) <= 10000}
        directions.append(projected)
    missing = coverage.get("required_pages_missing", [])
    missing_urls = urls(missing)
    missing_valid = (isinstance(missing, list) and len(missing) <= 1000
                     and all(isinstance(item, str) and item.strip() for item in missing)
                     and len(missing_urls) == len(texts(missing, 4096)))
    if not rows_valid or not missing_valid:
        for row in directions:
            row.update(confirmed=False, status="limited")
            if "覆盖记录无法完整确认。" not in row["gaps"]:
                row["gaps"].append("覆盖记录无法完整确认。")
    result = {"version": 1, "details_version": DETAILS_VERSION,
              "complete": bool(known and rows_valid and missing_valid and coverage.get("complete") is True
                               and directions and all(row["confirmed"] for row in directions) and not missing_urls),
              "source_count": count if type(count) is int and count >= 0 else 0,
              "directions": directions, "required_pages_missing": missing_urls[:1000]}
    owner = coverage.get("research_id")
    if isinstance(owner, str) and owner.strip():
        result["research_id"] = owner[:200]
    for key in ("settled_round", "observation_count"):
        if type(coverage.get(key)) is int and coverage[key] >= 0:
            result[key] = coverage[key]
    if known:
        value = coverage.get("explanation") if "explanation" in coverage else explanation_from_coverage(coverage)
        explanation = public_explanation(value, directions, missing_urls)
        if explanation is not None:
            result["explanation"] = explanation
    return result


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _unique(rows):
    values = {_canonical(row): row for row in rows}
    return [values[key] for key in sorted(values)]


def _text(value, limit=1000):
    return value.strip()[:limit] if isinstance(value, str) else ""


def _strings(value):
    return sorted(set(item for item in value if isinstance(item, str) and item.strip())) if isinstance(value, list) else []


def _plain(value):
    return value.model_dump() if hasattr(value, "model_dump") else value


def _versions(support):
    return _unique({"url": ref["url"], "body_sha256": ref["body_sha256"]}
                   for item in support for ref in item.get("evidence", [])
                   if isinstance(ref.get("url"), str) and isinstance(ref.get("body_sha256"), str))


def _normalize_issue(value, kind):
    value = _plain(value)
    if isinstance(value, str):
        return {"reason": _text(value), "kind": kind}
    if not isinstance(value, dict):
        return {"reason": "缺口或冲突记录格式无效。", "kind": kind, "invalid": True}
    result = {"reason": _text(value.get("reason") or value.get("text")),
              "kind": value.get("kind", kind)}
    if value.get("invalid") is True:
        result["invalid"] = True
    for key in ("object_id", "dimension", "required_url"):
        if isinstance(value.get(key), str) and value[key].strip():
            result[key] = value[key].strip()
        elif value.get(key) is not None:
            result["invalid"] = True
    identity = value.get("gap_id") or value.get("id")
    if isinstance(identity, str) and identity.strip():
        result["gap_id"] = identity
    versions = value.get("source_versions")
    if isinstance(versions, list):
        result["source_versions"] = _unique({"url": row["url"], "body_sha256": row["body_sha256"]}
            for row in versions if isinstance(row, dict) and isinstance(row.get("url"), str)
            and isinstance(row.get("body_sha256"), str))
    if not isinstance(result["kind"], str) or result["kind"] not in {"condition", "conflict", "required_page"}:
        result.update(kind=kind, invalid=True)
    if not result["reason"]:
        result.update(reason=result["reason"] or "缺口或冲突缺少具体说明。", invalid=True)
    for key, enum in (("category", KINDS), ("focus", FOCUSES), ("subject", SUBJECTS)):
        if isinstance(value.get(key), str) and value[key] in enum:
            result[key] = value[key]
    if value.get("necessity") in ("necessary", "additional", "undetermined"):
        result["necessity"] = value["necessity"]
    if isinstance(value.get("local_ref"), str):
        result["local_ref"] = value["local_ref"]
    # These references have already been bound by the program, not by model
    # supplied URLs, hashes or coordinates. Frozen observations preserve them.
    if isinstance(value.get("public_evidence"), list):
        result["public_evidence"] = _unique({"url": row["url"], "role": row["role"]}
            for row in value["public_evidence"] if isinstance(row, dict)
            and isinstance(row.get("url"), str) and isinstance(row.get("role"), str) and row["role"] in ROLES)
    if isinstance(value.get("evidence_versions"), list):
        result["evidence_versions"] = _unique({"url": row["url"], "body_sha256": row["body_sha256"]}
            for row in value["evidence_versions"] if isinstance(row, dict)
            and isinstance(row.get("url"), str) and isinstance(row.get("body_sha256"), str))
    return result


def _normalize(value, owner, direction_ids):
    value = _plain(value)
    if (not isinstance(value, dict) or not isinstance(value.get("direction_id"), str)
            or value["direction_id"] not in direction_ids):
        return None
    if value.get("research_id", owner) != owner:
        return None
    errors = _strings(value.get("invalid_reasons", []))
    raw_urls = value.get("source_urls", [])
    if not isinstance(raw_urls, list) or any(not isinstance(url, str) or not normalized_url(url) for url in raw_urls):
        errors.append("invalid_source_urls")
    urls = sorted(set(normalized_url(url) for url in raw_urls if isinstance(url, str) and normalized_url(url))) if isinstance(raw_urls, list) else []
    support = []
    raw_support = value.get("support", [])
    if not isinstance(raw_support, list):
        errors.append("invalid_support")
        raw_support = []
    for item in raw_support:
        item = _plain(item)
        if not isinstance(item, dict):
            errors.append("invalid_support")
            continue
        object_id = item.get("object_id")
        if object_id is not None and not isinstance(object_id, str):
            errors.append("invalid_object_id")
            object_id = None
        references = item.get("evidence", [])
        if not isinstance(references, list):
            errors.append("invalid_evidence")
            references = []
        refs = []
        for reference in references:
            reference = _plain(reference)
            if not isinstance(reference, dict):
                errors.append("invalid_evidence")
                continue
            refs.append({key: reference.get(key) for key in ("url", "body_sha256", "start", "end", "text_sha256")})
        support.append({"object_id": object_id or None, "dimension": _text(item.get("dimension")),
                        "judgment": _text(item.get("judgment")), "evidence": _unique(refs)})
    issues = {}
    for key, kind in (("gaps", "condition"), ("conflicts", "conflict")):
        raw = value.get(key, [])
        if not isinstance(raw, list):
            errors.append("invalid_" + key)
            raw = [{"reason": "缺口或冲突记录格式无效。", "kind": kind, "invalid": True}]
        issues[key] = _unique(_normalize_issue(item, kind) for item in raw)
    result = {"research_id": owner or "", "direction_id": value["direction_id"],
              "decision_id": _text(value.get("decision_id"), 128) or None,
              "judgment": _text(value.get("judgment")) or None,
              "source_urls": urls, "support": _unique(support), **issues,
              "after": _strings(value.get("after", [])), "resolves": _strings(value.get("resolves", [])),
              "invalid_reasons": sorted(set(errors))}
    signature = value.get("material_request_sha256")
    if isinstance(signature, str) and re.fullmatch(r"[a-f0-9]{64}", signature):
        result["material_request_sha256"] = signature
    result["observation_id"] = "observation-" + _digest(_canonical(result))[:24]
    return result


def _archives(state, owner):
    inventory = research_evidence_inventory(state)
    tasks = [task_material_record(task) for task in state.get("task_records", [])]
    tasks = [task for task in tasks if task and task.get("research_id", owner) == owner]
    sources = [source for source in state.get("sources", []) if isinstance(source, dict)]
    values = [(record, None) for record in state.get("source_evidence", [])]
    receipts = list(state.get("tool_receipts", []))
    for task in tasks:
        sources.extend(source for source in task.get("sources", []) if isinstance(source, dict))
        values.extend((record, task) for record in task.get("source_evidence", []))
        receipts.extend(task.get("tool_receipts", []))
    for receipt in receipts:
        if isinstance(receipt, dict) and receipt.get("research_id", owner) == owner:
            values.extend((record, None) for record in receipt.get("source_evidence", []))
    urls = {normalized_url(source["url"]) for source in allowed_sources(sources, constraints_for(state))
            if isinstance(source.get("url"), str) and normalized_url(source["url"])}
    records = []
    for value, task in values:
        if not isinstance(value, dict):
            continue
        record = deepcopy(value)
        record.setdefault("research_id", owner)
        if (normalized_url(record.get("url", "")) not in urls
                or not validate_evidence_record(record, owner, archive_record=record)):
            continue
        records.append((record, task))
    materials = sorted({normalized_url(row["url"]) for row in inventory["sources"]
                        if row["adopted"] and normalized_url(row["url"]) in urls})
    full = [(record, task) for record, task in records if record["body_kind"] == "raw_content"
            and not record["truncated"] and record["start"] == 0
            and record["end"] == record["body_characters"] and record["text"].strip()]
    return urls, materials, full


def _material_spans(body):
    """Select complete clauses before assigning IDs, never cut a key condition."""
    if len(body) <= 420:
        return [(0, len(body))]
    spans = []
    for block in re.finditer(r"(?m)^[ \t]*\|[^\n]*(?:\n[ \t]*\|[^\n]*)+", body):
        if len(block[0]) <= 600:
            spans.append(block.span())
    for match in re.finditer(r"[^\n]+", body):
        if len(match[0]) <= 420:
            spans.append(match.span())
            continue
        # Long prose is split at complete sentence boundaries. Overlong units
        # are unavailable, rather than represented by a misleading prefix.
        for sentence in re.finditer(r"[^。.!?！？;；]+(?:[。.!?！？;；]|$)", match[0]):
            if sentence[0].strip() and len(sentence[0]) <= 420:
                spans.append((match.start() + sentence.start(), match.start() + sentence.end()))
    return spans


def visible_materials(state):
    """Round-robin necessary objects and pages; bind IDs to the selected text."""
    owner = state.get("active_research_id") or state.get("research_id") or ""
    _, _, archives = _archives(state, owner or None)
    scope = scope_for(state) or {}
    objects = {obj["id"]: obj for obj in scope.get("objects", [])}
    directions = scope.get("directions", [])
    dimensions = [term for row in directions for term in row.get("dimensions", [row.get("text", "")])]
    topical = []
    for dimension in dimensions:
        for pattern, subjects in [(r"编排|代理|orchestrat|agent", ["subagent", "orchestration"]),
                                  (r"工作区|workspace", ["parallel_workspace"]),
                                  (r"预约|booking|reserv", ["group_booking"]),
                                  (r"费用|成本|fees|cost", ["fees", "benchmark"]),
                                  (r"时间|假日|hours|holiday", ["opening_hours", "holiday_hours"]),
                                  (r"无障碍|accessib", ["accessibility"])]:
            if re.search(pattern, dimension, re.I):
                topical.extend(SUBJECT_TERMS[key] for key in subjects)
    excluded = _excluded_urls(state, scope)
    important = re.compile(r"仅|条件|例外|不支持|除非|unless|except|only|supports|require", re.I)
    groups, unique = defaultdict(list), {}
    for record, task in archives:
        if _directory(record):
            continue
        body = record["text"]
        candidates = []
        for start, end in _material_spans(body):
            excerpt = body[start:end]
            score = sum(_contains(excerpt, term) for term in dimensions if term) * 6
            score += 5 * sum(bool(re.search(pattern, excerpt, re.I)) for pattern in topical)
            score += 2 * bool(re.match(r"\s*\|", excerpt) and "\n" in excerpt)
            score += 3 * bool(important.search(excerpt))
            score += 2 * bool(re.search(r"说明|能力表|指南|official|guide|conditions", record.get("title", ""), re.I))
            candidates.append((-score, start, end))
        if not candidates:
            continue
        _, start, end = min(candidates)
        excerpt = body[start:end]
        ref = {"url": normalized_url(record["url"]), "body_sha256": record["body_sha256"],
               "start": start, "end": end, "text_sha256": _digest(excerpt)}
        applicable = [key for key in objects if _reference(ref, key, objects, [(record, task)], excluded,
                      scope.get("excluded_objects", [])) is not None]
        if objects and not applicable:
            continue
        identity = "material-" + _digest(_canonical([owner, ref]))[:16]
        duplicate = identity in unique
        row = unique.setdefault(identity, {"id": identity, "url": ref["url"], "title": record.get("title", "")[:160],
                                            "text": excerpt, "reference": ref, "task_ids": []})
        if scope.get("schema_revision") == 3:
            row["question_ids"] = sorted(set(row.get("question_ids", [])) | set(task.get("question_ids", []) if task else []))
        if task and task.get("task_id") and task["task_id"] not in row["task_ids"]:
            row["task_ids"].append(task["task_id"])
        if duplicate and scope.get("schema_revision") != 3:
            continue
        grouping = (["object:" + (identity or "") + "|question:" + key
                     for key in (task.get("question_ids", []) if task else [])
                     for identity in ([value for value in applicable if value in task.get("object_ids", [])] or [None])]
                    if scope.get("schema_revision") == 3 else applicable or [None])
        for key in grouping:
            groups[key].append((min(candidates)[0], row["url"], row["reference"]["body_sha256"], row))
    from deep_research.research_budget import policy_for
    policy = policy_for(state)
    context = policy["supervisor_context_chars"] if policy else 12000
    limit = min(1800, context // 6, max(0, context // 3 - 900))
    queues = {key: sorted(values, key=lambda item: item[:3]) for key, values in groups.items()}
    selected, seen, used = [], set(), 0
    while any(queues.values()):
        for key in sorted(queues, key=lambda item: item or ""):
            if not queues[key]:
                continue
            _, _, _, row = queues[key].pop(0)
            if row["id"] in seen:
                continue
            seen.add(row["id"])
            size = len(_canonical({k: row[k] for k in ("id", "url", "title", "text")}))
            if used + size + 1 <= limit:
                selected.append(row)
                used += size + 1
    for row in selected:
        row["task_ids"].sort()
    return selected


def _bind_visible_findings(state, findings, requirements):
    if (state.get("effective_config") or {}).get("report_policy_version") != 2:
        return findings
    catalog = {row["id"]: row for row in visible_materials(state)}
    requirement_table = {row["id"]: row for row in requirements}
    bound = []
    for raw in findings:
        value = deepcopy(_plain(raw))
        if not isinstance(value, dict):
            bound.append(value)
            continue
        raw_support = value.get("support", [])
        uses_short_refs = any(isinstance(ref, str) for item in (raw_support if isinstance(raw_support, list) else [])
                              if isinstance(item, dict) and isinstance(item.get("evidence"), list)
                              for ref in item["evidence"])
        uses_short_refs = uses_short_refs or any(isinstance(gap, dict) and bool(gap.get("evidence"))
                                                for key in ("gaps", "conflicts")
                                                for gap in (value.get(key, []) if isinstance(value.get(key, []), list) else []))
        if uses_short_refs:
            signature = _digest(_canonical(value))
            saved = next((row for row in (state.get("research_coverage") or {}).get("observations", [])
                          if isinstance(row, dict) and row.get("material_request_sha256") == signature), None)
            if saved:
                # Resolve an old short-ID request only against the first
                # visible snapshot, even after new sources arrive on replay.
                bound.append(deepcopy(saved))
                continue
            value["material_request_sha256"] = signature
        requirement = requirement_table.get(value.get("direction_id"), {})
        dimensions = requirement.get("dimensions") or [requirement.get("text", "")]
        if not value.get("decision_id") and value.get("judgment"):
            value["decision_id"] = "decision-" + _digest(_canonical(value))[:24]
        support = value.get("support", [])
        for item in support if isinstance(support, list) else []:
            if not isinstance(item, dict):
                continue
            if item.get("dimension_id"):
                item["dimension"] = requirement.get("dimension_ids", {}).get(item["dimension_id"], "")
            elif not item.get("dimension") and len(dimensions) == 1:
                item["dimension"] = dimensions[0]
            refs = item.get("evidence", [])
            if isinstance(refs, list):
                item["evidence"] = [deepcopy(catalog[ref]["reference"]) if isinstance(ref, str) and ref in catalog
                                    else {} if isinstance(ref, str) else ref for ref in refs]
        scope = scope_for(state) or {}
        objects = {obj["id"]: obj for obj in scope.get("objects", [])}
        _, _, archives = _archives(state, state.get("active_research_id") or state.get("research_id"))
        excluded = _excluded_urls(state, scope)
        for key in ("gaps", "conflicts"):
            for gap in value.get(key, []) if isinstance(value.get(key, []), list) else []:
                if not isinstance(gap, dict):
                    continue
                if scope.get("question_policy_version") == 2:
                    local = gap.pop("id", None)
                    gap.pop("gap_id", None)
                    if isinstance(local, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", local):
                        gap["local_ref"] = local
                gap.pop("public_evidence", None)
                gap.pop("evidence_versions", None)
                if gap.get("dimension_id"):
                    gap["dimension"] = requirement.get("dimension_ids", {}).get(gap["dimension_id"], "")
                elif not gap.get("dimension") and len(dimensions) == 1:
                    gap["dimension"] = dimensions[0]
                valid, versions, texts = [], [], []
                for source in gap.get("evidence", []) if isinstance(gap.get("evidence", []), list) else []:
                    if not isinstance(source, dict) or not isinstance(source.get("material_id"), str):
                        continue
                    material = catalog.get(source["material_id"])
                    role = source.get("role")
                    if (material is None or not isinstance(role, str) or role not in ROLES
                            or not isinstance(gap.get("object_id"), (str, type(None)))
                            or not isinstance(gap.get("dimension"), str)
                            or (gap.get("object_id"), gap.get("dimension")) not in _required_pairs(requirement)
                            or _reference(material["reference"], gap.get("object_id"), objects, archives, excluded,
                                          scope.get("excluded_objects", []), question_id=value.get("direction_id")
                                          if scope.get("schema_revision") == 3 else None) is None):
                        continue
                    text = material["title"] + "\n" + material["text"]
                    role_content = {"capability_table": r"能力表|capability table|\|.*\|",
                                    "integration_guide": r"集成|接入|外部|integrat|connect|\bexternal\b",
                                    "native_feature_list": r"原生|自身|功能清单|native|features",
                                    "official_document": r"官方|正式|official",
                                    "comparison": r"比较|对比|compare|comparison",
                                    "required_page": r"条款|terms|要求|conditions",
                                    "terms": r"条款|条件|terms|conditions",
                                    "schedule": r"开放|时间|安排|hours|schedule",
                                    "quote": r"报价|价格|费用|quote|price|fees"}
                    if not re.search(role_content[role], text, re.I):
                        continue
                    url = public_url(material["url"])
                    if not url:
                        continue
                    valid.append({"url": url, "role": role})
                    versions.append({"url": material["url"], "body_sha256": material["reference"]["body_sha256"]})
                    texts.append(material["text"])
                gap["public_evidence"] = _unique(valid)
                gap["evidence_versions"] = _unique(versions)
                subject = gap.get("subject")
                if (not isinstance(subject, str) or subject not in SUBJECT_TERMS or not texts
                        or not all(re.search(SUBJECT_TERMS[subject], text, re.I) for text in texts)):
                    # Explicit accepted benchmark requirements remain specific
                    # even before a body is obtained; other concepts need text.
                    if subject != "benchmark" or gap.get("focus") != "comparable_benchmark":
                        gap.pop("subject", None)
                if gap.get("category") == "scope_difference" and len({row["role"] for row in valid}) < 2:
                    gap["category"] = "detail_unavailable"
                    gap.pop("subject", None)
                    gap.pop("focus", None)
                if gap.get("category") == "conflicting_evidence" and len(_unique(versions)) < 2:
                    gap["category"] = "detail_unavailable"
                    gap.pop("subject", None)
        bound.append(value)
    return bound


def _contains(text, term):
    if not term:
        return False
    if re.fullmatch(r"[\w .-]+", term, re.ASCII):
        return bool(re.search(r"(?<![A-Za-z0-9_])" + re.escape(term) + r"(?![A-Za-z0-9_])", text, re.I))
    return term.casefold() in text.casefold()


def _excluded_urls(state, scope):
    chosen = {obj["id"] for obj in (scope or {}).get("objects", [])}
    scoping = state.get("scoping") or {}
    table = {row.get("id"): row.get("url") for row in scoping.get("sources", []) if isinstance(row, dict)}
    return {normalized_url(table[key]) for slot in scoping.get("objects", []) if isinstance(slot, dict)
            for obj in slot.get("candidates", []) if isinstance(obj, dict) and obj.get("id") not in chosen
            for key in obj.get("source_ids", []) if isinstance(table.get(key), str)} if scope else set()


def _directory(record):
    if record.get("retrieval") in {"directory", "locator"} or re.search(r"目录|table of contents|\b(?:directory|index page)\b", record.get("title", ""), re.I):
        return True
    body = record["text"]
    if not re.search(r"\[[^\]]+\]\(https?://", body):
        return False
    remainder = re.sub(r"\[[^\]]+\]\([^)]*\)", "", body)
    remainder = re.sub(r"(?m)^\s*#{1,6}[^\n]*$", "", remainder)
    return not re.sub(r"[\s\-*|#>\d.)]+", "", remainder)


def _reference(ref, object_id, objects, archives, excluded, excluded_names=(), *, question_id=None):
    url = normalized_url(ref.get("url", "")) if isinstance(ref.get("url"), str) else None
    start, end = ref.get("start"), ref.get("end")
    if (not url or type(start) is not int or type(end) is not int or start >= end
            or not isinstance(ref.get("body_sha256"), str) or not re.fullmatch(r"[a-f0-9]{64}", ref["body_sha256"])
            or not isinstance(ref.get("text_sha256"), str) or not re.fullmatch(r"[a-f0-9]{64}", ref["text_sha256"])):
        return None
    for record, task in archives:
        if question_id is not None and (not task or question_id not in task.get("question_ids", [])
                                       or (object_id is not None and object_id not in task.get("object_ids", []))):
            continue
        if (normalized_url(record["url"]) != url or record["body_sha256"] != ref["body_sha256"]
                or not record["start"] <= start < end <= record["end"] or _directory(record)):
            continue
        if _digest(record["text"][start:end]) != ref["text_sha256"]:
            continue
        if object_id is not None and objects:
            obj = objects.get(object_id)
            if obj is None or url in excluded:
                continue
            locator = {normalized_url(value) for value in obj.get("urls", [])}
            title = record.get("title", "")
            named = (_contains(record["text"][start:end], obj.get("name", ""))
                     and not any(_contains(title, name) for name in excluded_names))
            if not named:
                context = record["text"][:1200]
                parsed = urlsplit(url)
                origins = [urlsplit(value) for value in locator if value]
                same_origin = any(parsed.hostname == origin.hostname and (
                    parsed.hostname not in {"github.com", "gitlab.com"} or
                    parsed.path.strip("/").split("/")[:2] == origin.path.strip("/").split("/")[:2])
                    for origin in origins)
                named = bool(same_origin and any(_contains(title, name) and _contains(context, name)
                             for name in object_names(obj)) and not any(_contains(title + "\n" + context, name)
                             for name in excluded_names))
            if url in locator and not named and any(
                    other_id != object_id and any(_contains(title + "\n" + record["text"][:1200], name)
                                                  for name in object_names(other))
                    for other_id, other in objects.items()):
                continue
            # A legal task/direction assignment cannot change the identity of
            # an unrelated or separately named project's page.
            if url not in locator and not named:
                continue
        return {"url": url, "body_sha256": ref["body_sha256"], "start": start, "end": end,
                "text_sha256": ref["text_sha256"]}
    return None


def _required_pairs(requirement):
    objects = requirement.get("object_ids") or [None]
    dimensions = requirement.get("dimensions") or [requirement.get("text", "")]
    mapped = requirement.get("object_dimensions")
    if isinstance(mapped, dict) and objects != [None]:
        return {(object_id, dimension)
                for object_id, values in mapped.items()
                if object_id in objects
                for dimension in (values if isinstance(values, list) else [])}
    return {(obj, dimension) for obj in objects for dimension in dimensions}


def _support_identity(item):
    return _digest(_canonical({key: item.get(key) for key in ("object_id", "dimension", "judgment", "evidence")}))


def _evaluate(observation, pairs, objects, archives, excluded, materials, *, require_observed=False,
              excluded_names=(), question_id=None):
    support, invalid = [], bool(observation["invalid_reasons"])
    if any(url not in materials for url in observation["source_urls"]):
        invalid = True
    globally_invalid = invalid
    for item in observation["support"]:
        if require_observed and "observed_support" in observation and _support_identity(item) not in observation["observed_support"]:
            continue
        if ((item["object_id"], item["dimension"]) not in pairs or not item["judgment"]
                or _UNKNOWN.search(item["judgment"]) or not item["evidence"]):
            invalid = True
            continue
        references = [_reference(ref, item["object_id"], objects, archives, excluded, excluded_names, question_id=question_id)
                      for ref in item["evidence"]]
        if any(ref is None for ref in references):
            invalid = True
            continue
        support.append({**item, "evidence": _unique(references), "decision_id": observation["decision_id"]})
    judged = bool(observation["decision_id"] and observation["judgment"]
                  and not _UNKNOWN.search(observation["judgment"]) and support and not globally_invalid)
    if require_observed:
        judged = judged and observation.get("evidence_observed") is True
    return {"observation": observation, "support": _unique(support), "judged": judged,
            "invalid": invalid, "pairs": {(item["object_id"], item["dimension"]) for item in support}}


def _issue(value, evaluated, requirement, objects, *, necessity_text=None, authorized_required_pages=None, require_material=False):
    observation = evaluated["observation"]
    pairs = _required_pairs(requirement)
    obj, dimension = value.get("object_id"), value.get("dimension")
    in_scope = (obj is None or obj in {pair[0] for pair in pairs}) and (dimension is None or dimension in {pair[1] for pair in pairs})
    applicable = {(object_id, dim) for object_id, dim in pairs
                  if (obj is None or object_id == obj) and (dimension is None or dim == dimension)}
    reason = value["reason"]
    benchmark = re.compile(r"基准|benchmark|同工作负载|量化.*(?:速度|成本)|(?:速度|成本).*量化", re.I)
    if (necessity_text is not None
            and (value.get("focus") == "comparable_benchmark" or value.get("subject") == "benchmark"
                 or benchmark.search(reason)) and not benchmark.search(necessity_text)):
        return None
    # The lightweight decision already classifies semantics against the actual
    # visible same-version material. A lexical trigger in private prose is not
    # needed to preserve a proved, scoped difference. Unbound classifications
    # and generic pending prose still grant no follow-up permission.
    verified_difference = (value.get("category") in {"scope_difference", "conflicting_evidence"}
                           and len(value.get("public_evidence", [])) >= 2
                           and len(value.get("evidence_versions", [])) >= 2
                           and obj is not None and dimension is not None)
    verified_native_gap = (value.get("category") == "missing_condition" and value.get("focus") == "native_capability"
                           and value.get("necessity") == "necessary" and obj is not None and dimension is not None
                           and any(row.get("role") == "integration_guide" for row in value.get("public_evidence", []))
                           and bool(value.get("evidence_versions"))
                           and bool(re.search(r"原生|自身|native|能力|capabilit", necessity_text or requirement["text"], re.I)))
    concrete = bool(in_scope and not value.get("invalid") and
                    (verified_difference or verified_native_gap or not _GENERIC.search(reason) and _CONCRETE.search(reason)))
    explicit_benchmark = (bool(benchmark.search(necessity_text or requirement["text"]))
                          and (value.get("focus") == "comparable_benchmark" or value.get("subject") == "benchmark"))
    if (require_material and value.get("necessity") in {"additional", "undetermined"} and not explicit_benchmark
            or value.get("category") == "pending"):
        concrete = False
    if obj is None and objects:
        named = [key for key, item in objects.items() if _contains(reason, item.get("name", ""))]
        if len(named) == 1 and named[0] in {pair[0] for pair in pairs}:
            obj = named[0]
    if dimension is None:
        matches = {dim for _, dim in pairs if _contains(reason, dim)}
        if len(matches) == 1:
            dimension = next(iter(matches))
    required_url = value.get("required_url")
    if value["kind"] == "required_page" and not required_url:
        urls = {normalized_url(url) for url in extract_urls(reason) if normalized_url(url)}
        if len(urls) == 1:
            required_url = next(iter(urls))
    if (value["kind"] == "required_page" and authorized_required_pages is not None
            and required_url not in authorized_required_pages):
        return None
    # The explicit support establishes the requirement group for a concrete
    # conflict. A pending placeholder without such a group grants no query.
    concrete = concrete and bool(obj or dimension or evaluated["support"] or required_url)
    if require_material and (not concrete or not value.get("evidence_versions") and not evaluated["support"]):
        return None
    if value["kind"] == "required_page" and not required_url:
        concrete = False
    identity = value.get("gap_id") or value["kind"] + "-" + _digest(_canonical([
        observation["research_id"], requirement["id"], observation["decision_id"] or observation["observation_id"],
        obj, dimension, reason]))[:24]
    result = {"gap_id": identity, "kind": value["kind"], "reason": reason,
              "source_versions": value.get("source_versions", _versions(evaluated["support"])),
              "origin_decision_ids": [observation["decision_id"] or observation["observation_id"]],
              "concrete": concrete, "_pairs": applicable if in_scope else set()}
    if value.get("local_ref"):
        result["_local_ref"] = value["local_ref"]
    for key in ("category", "focus", "subject", "public_evidence", "evidence_versions"):
        if key in value:
            result[key] = deepcopy(value[key])
    if value.get("focus") == "comparable_benchmark" and necessity_text is not None:
        result.update(category="missing_condition", focus="comparable_benchmark", subject="benchmark")
    if obj is not None:
        result["object_id"] = obj
    if dimension is not None:
        result["dimension"] = dimension
    if required_url:
        result["required_url"] = required_url
    return result


def _relations(evaluated):
    by_id = defaultdict(list)
    for row in evaluated:
        observation = row["observation"]
        by_id[observation["decision_id"] or observation["observation_id"]].append(row)
    graph = {key: set(row["observation"]["after"]) for key, values in by_id.items() for row in values if len(values) == 1}
    def ancestors(key, seen=None):
        seen = set() if seen is None else seen
        if key in seen or key not in graph:
            return None
        result = set()
        for parent in graph[key]:
            branch = ancestors(parent, seen | {key})
            if branch is None:
                return None
            result |= {parent} | branch
        return result
    return by_id, {key: ancestors(key) for key in graph}


def _opposite_judgments(evaluated, requirement):
    """Preserve explicit opposing answers to the same versioned requirement.

    Free wording is not used to manufacture a positive answer. Only an
    explicit opposition is an additional reason to retain an open conflict.
    """
    statements = defaultdict(list)
    for row in evaluated:
        if not row["judged"]:
            continue
        for item in row["support"]:
            judgment = item["judgment"]
            negative = re.search(r"不支持|不满足|不可用|不能|\b(?:unsupported|not_supported|not supported|does not support)\b", judgment, re.I)
            positive = re.search(r"支持|满足|可用|\b(?:supported|supports|available)\b", judgment, re.I)
            polarity = -1 if negative else 1 if positive else 0
            if polarity:
                key = item["object_id"], item["dimension"], _canonical(_versions([item]))
                statements[key].append((polarity, row["observation"]["decision_id"]))
    issues = []
    for (obj, dimension, versions), statements_for_key in sorted(statements.items(), key=lambda item: _canonical(item[0])):
        if {polarity for polarity, _ in statements_for_key} != {-1, 1}:
            continue
        positive = {identity for polarity, identity in statements_for_key if polarity == 1}
        negative = {identity for polarity, identity in statements_for_key if polarity == -1}
        for first in sorted(positive):
            for second in sorted(negative):
                origins = sorted({first, second})
                identity = "judgment-conflict-" + _digest(_canonical([requirement["id"], obj, dimension, versions, origins]))[:24]
                issues.append({"gap_id": identity, "kind": "conflict", "object_id": obj, "dimension": dimension,
                               "reason": "同一对象和必要维度的同版证据存在相反判断。", "source_versions": json.loads(versions),
                               "origin_decision_ids": origins, "concrete": True, "_pairs": {(obj, dimension)}})
    # A specifically resolved earlier disagreement keeps its identity/history.
    # Its valid successor is an update, rather than a fresh disagreement with
    # the same superseded statement. Unrelated resolutions have no effect.
    by_id, ancestors = _relations(evaluated)
    remaining = []
    for issue in issues:
        updated = False
        for identity in issue["origin_decision_ids"]:
            rows = by_id.get(identity, [])
            if len(rows) != 1 or not rows[0]["judged"] or ancestors.get(identity) is None:
                continue
            observation = rows[0]["observation"]
            for previous in issues:
                if (previous["_pairs"] != issue["_pairs"] or identity in previous["origin_decision_ids"]
                        or not (set(issue["origin_decision_ids"]) - {identity} <= set(previous["origin_decision_ids"]))):
                    continue
                targets = {previous["gap_id"], *previous["origin_decision_ids"]}
                if (targets.intersection(observation["resolves"])
                        and set(previous["origin_decision_ids"]) <= ancestors[identity]):
                    updated = True
                    break
            if updated:
                break
        if not updated:
            remaining.append(issue)
    return remaining


def _public_issue(issue):
    return {key: deepcopy(value) for key, value in issue.items() if not key.startswith("_") and key != "concrete"}


def _required_issue(requirement, url, versions=(), *, partial=False):
    return {"gap_id": "required-page-" + _digest(requirement["id"] + url)[:24],
            "kind": "required_page", "reason": "必读页面尚无完整可核对正文：" + url,
            "category": "required_page_partial" if partial else "required_page_missing",
            "required_url": url, "source_versions": list(versions), "origin_decision_ids": [],
            "concrete": True, "_pairs": _required_pairs(requirement)}


def _execution_issues(state, requirement, answered):
    owner = state.get("active_research_id") or state.get("research_id") or ""
    remaining = _required_pairs(requirement) - answered
    issues = []
    for task in state.get("task_records", []):
        if (not isinstance(task, dict) or task.get("research_id") != owner
                or task.get("status") not in {"failed", "receipt_unknown", "awaiting_input"}
                or requirement["id"] not in task.get("direction_ids", [])):
            continue
        result = task.get("result") if isinstance(task.get("result"), dict) else {}
        if result.get("dispatch_status") == "not_dispatched":
            continue
        selected_objects = task.get("object_ids") or [pair[0] for pair in remaining]
        selected_dimensions = task.get("dimensions") or [pair[1] for pair in remaining]
        pairs = {(obj, dimension) for obj, dimension in remaining
                 if obj in selected_objects and dimension in selected_dimensions}
        if not pairs:
            continue
        code = result.get("failure_reason")
        budget = {"query_limit": "query", "query_budget_exhausted": "query", "summary_limit": "summary",
                  "summary_budget_exhausted": "summary", "iteration_limit": "supervisor"}.get(code) if isinstance(code, str) else None
        for obj, dimension in sorted(pairs, key=lambda pair: (pair[0] or "", pair[1])):
            issue = {"gap_id": "execution-" + _digest(_canonical([owner, task.get("task_id"), obj, dimension]))[:24],
                     "kind": "condition", "category": "budget_limited" if budget else "task_incomplete",
                     "reason": "实际任务尚未完成必要项。", "object_id": obj, "dimension": dimension,
                     "origin_decision_ids": [], "source_versions": [], "concrete": True, "_pairs": {(obj, dimension)}}
            if budget:
                issue["budget"] = budget
            issues.append(issue)
    from deep_research.research_budget import policy_for
    policy = policy_for(state)
    if ((state.get("effective_config") or {}).get("report_policy_version") != 2
            and state.get("research_stop_reason") == "budget_exhausted" and policy
            and type(state.get("research_iterations")) is int and state["research_iterations"] >= policy["supervisor_limit"]):
        for obj, dimension in sorted(remaining, key=lambda pair: (pair[0] or "", pair[1])):
            issues.append({"gap_id": "supervisor-limit-" + _digest(_canonical([owner, requirement["id"], obj, dimension]))[:24],
                           "kind": "condition", "category": "budget_limited", "budget": "supervisor",
                           "object_id": obj, "dimension": dimension, "reason": "主管逻辑决策额度已用尽。",
                           "origin_decision_ids": [], "source_versions": [], "concrete": True, "_pairs": {(obj, dimension)}})
    return issues


def _known_snapshot(value, owner):
    return (isinstance(value, dict) and type(value.get("version")) is int and value["version"] == 1
            and type(value.get("details_version")) is int and value["details_version"] == DETAILS_VERSION
            and value.get("research_id", owner) == owner)


def _saved_coverages(state, owner):
    """Recover frozen observations from private, same-research task receipts."""
    snapshots = []
    current = state.get("research_coverage")
    if _known_snapshot(current, owner):
        snapshots.append(current)
    for task in state.get("task_records", []):
        if not isinstance(task, dict) or task.get("research_id") != owner:
            continue
        result = task.get("result", task)
        context = result.get("budget_context") if isinstance(result, dict) else None
        saved = context.get("research_coverage") if isinstance(context, dict) else None
        if _known_snapshot(saved, owner) and saved.get("research_id") == owner:
            snapshots.append(saved)
    return snapshots


def rebuild_coverage(state, findings, requirements, required_pages):
    """Combine the same valid observation set identically across rounds/replay."""
    owner = state.get("active_research_id") or state.get("research_id") or ""
    scope = scope_for(state)
    objects = {obj["id"]: obj for obj in (scope or {}).get("objects", [])}
    source_urls, materials, archives = _archives(state, owner or None)
    full_urls = {normalized_url(record["url"]) for record, _ in archives}
    partial_urls = {normalized_url(record.get("url", "")) for record in state.get("source_evidence", [])
                    if isinstance(record, dict) and record.get("body_kind") == "raw_content" and record.get("text", "").strip()
                    and validate_evidence_record(record, owner or None, archive_record=record)} - full_urls
    missing_pages = sorted(set(required_pages) - full_urls)
    old = state.get("research_coverage")
    damaged = bool(old) and (not isinstance(old, dict) or type(old.get("version")) is not int or old.get("version") != 1
                            or old.get("details_version", DETAILS_VERSION) != DETAILS_VERSION
                            or not isinstance(old.get("directions"), list) or old.get("integrity_unavailable") is True)
    old = old if isinstance(old, dict) else {}
    incoming = list(_bind_visible_findings(state, findings or [], requirements))
    saved_observations = []
    snapshots = _saved_coverages(state, owner)
    for snapshot in snapshots:
        saved = snapshot.get("observations", [])
        saved_observations.extend(saved if isinstance(saved, list) else [])
    if type(old.get("version")) is int and old["version"] == 1 and "details_version" not in old:
        # Keep old negative records, never reinterpret a legacy true as a
        # semantic judgment that was absent from its original receipt.
        saved = old.get("directions", [])
        incoming.extend({"direction_id": row.get("id"), "gaps": row.get("gaps", []),
                         "conflicts": row.get("conflicts", [])} for row in (saved if isinstance(saved, list) else [])
                        if isinstance(row, dict) and (row.get("gaps") or row.get("conflicts")))
    by_requirement = {row["id"]: row for row in requirements}
    ids = set(by_requirement)
    excluded = _excluded_urls(state, scope)
    observations_by_id = {}
    for value in saved_observations:
        observation = _normalize(value, owner, ids)
        if observation is None:
            continue
        # This is server state, separate from the model's finding schema. A
        # missing or inconsistent saved identity cannot supply a new judgment.
        observed = (isinstance(value, dict) and value.get("evidence_observed") is True
                    and value.get("observation_id") == observation["observation_id"])
        previous = observations_by_id.get(observation["observation_id"])
        observation["evidence_observed"] = observed and (previous is None or previous["evidence_observed"])
        if isinstance(value.get("observed_support"), list):
            support_ids = [item for item in value["observed_support"] if isinstance(item, str) and re.fullmatch(r"[a-f0-9]{64}", item)]
            if previous is not None and "observed_support" in previous:
                support_ids = sorted(set(support_ids) & set(previous["observed_support"]))
            observation["observed_support"] = support_ids
        observations_by_id[observation["observation_id"]] = observation
    for value in incoming:
        observation = _normalize(value, owner, ids)
        if observation is None or observation["observation_id"] in observations_by_id:
            continue
        evaluated = _evaluate(observation, _required_pairs(by_requirement[observation["direction_id"]]),
                              objects, archives, excluded, materials,
                              excluded_names=(scope or {}).get("excluded_objects", []),
                              question_id=observation["direction_id"] if (scope or {}).get("schema_revision") == 3 else None)
        # Freeze whether the evidence was actually available at this decision.
        # A later capture or duplicate delivery cannot validate a premature
        # judgment; a later independent decision may assess the new material.
        observation["evidence_observed"] = evaluated["judged"]
        observation["observed_support"] = sorted({_support_identity(item) for item in evaluated["support"]})
        observations_by_id[observation["observation_id"]] = observation
    observations = _unique(observations_by_id.values())
    saved_by_id = {}
    for snapshot in snapshots:
        saved_directions = snapshot.get("directions", [])
        for row in saved_directions if isinstance(saved_directions, list) else []:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str):
                continue
            previous = saved_by_id.setdefault(row["id"], {})
            for key in ("active_gaps", "resolved_gaps", "history"):
                records = row.get(key, [])
                previous[key] = _unique([*previous.get(key, []), *records]) if isinstance(records, list) else previous.get(key, [])
    directions, gap_bindings = [], []
    for requirement in requirements:
        pairs = _required_pairs(requirement)
        evaluated = [_evaluate(row, pairs, objects, archives, excluded, materials, require_observed=True,
                               excluded_names=(scope or {}).get("excluded_objects", []),
                               question_id=requirement["id"] if (scope or {}).get("schema_revision") == 3 else None)
                     for row in observations if row["direction_id"] == requirement["id"]]
        necessity_text = None
        if (state.get("effective_config") or {}).get("report_policy_version") == 2:
            necessity_text = "\n".join([state.get("user_requirements", ""), requirement["text"],
                                       *requirement.get("dimensions", [])])
        issues = [issue for row in evaluated for key in ("gaps", "conflicts")
                  for value in row["observation"][key]
                    if (issue := _issue(value, row, requirement, objects, necessity_text=necessity_text,
                                      authorized_required_pages=required_pages,
                                      require_material=(scope or {}).get("question_policy_version") == 2)) is not None
                  and issue.get("category") != "pending"]
        issues.extend(_opposite_judgments(evaluated, requirement))
        by_id, ancestors = _relations(evaluated)
        for identity, values in by_id.items():
            if len(values) > 1:
                issues.append({"gap_id": "decision-conflict-" + _digest(requirement["id"] + identity)[:24],
                               "kind": "conflict", "reason": "同一决策身份存在不一致的覆盖回执。",
                               "origin_decision_ids": [identity], "source_versions": _versions(item for row in values for item in row["support"]),
                               "concrete": True, "_pairs": pairs})
        for url in missing_pages:
            issues.append(_required_issue(requirement, url, partial=url in partial_urls))
        support = _unique(item for row in evaluated if row["judged"] for item in row["support"])
        answered = {(item["object_id"], item["dimension"]) for item in support}
        issues.extend(_execution_issues(state, requirement, answered))
        previous = saved_by_id.get(requirement["id"], {})
        previous_issues = [row for key in ("active_gaps", "resolved_gaps", "history")
                           for row in (previous.get(key, []) if isinstance(previous.get(key, []), list) else [])
                           if isinstance(row, dict)]
        for url in sorted(set(required_pages) & full_urls):
            issue = _required_issue(requirement, url)
            if any(row.get("gap_id") == issue["gap_id"] and row.get("kind") == "required_page"
                   and row.get("required_url") == url for row in previous_issues):
                issue["source_versions"] = _unique({"url": url, "body_sha256": record["body_sha256"]}
                                                  for record, _ in archives if normalized_url(record["url"]) == url)
                issues.append(issue)
        active, resolved = [], []
        for issue in issues:
            closers = []
            targets = {issue["gap_id"], *issue["origin_decision_ids"]}
            for row in evaluated:
                observation = row["observation"]
                predecessors = ancestors.get(observation["decision_id"])
                if (row["judged"] and targets.intersection(observation["resolves"])
                        and predecessors is not None and set(issue["origin_decision_ids"]) <= predecessors
                        and issue["_pairs"] and issue["_pairs"] <= row["pairs"]
                        and issue["kind"] != "required_page"):
                    closers.append(observation["decision_id"])
            if issue["kind"] == "required_page" and issue.get("required_url") in full_urls:
                closers.append("source_capture")
            public = _public_issue(issue)
            if closers:
                resolved.append({**public, "resolved_by": sorted(set(closers))})
            else:
                active.append(issue)
        pending = [{"object_id": obj, "dimension": dim, "reason": "该对象和必要维度尚待同版摘录与明确判断。"}
                   for obj, dim in sorted(pairs - answered, key=lambda pair: (pair[0] or "", pair[1]))]
        gap_bindings.extend({"question_id": requirement["id"], "local_ref": issue["_local_ref"],
                             "gap_id": issue["gap_id"], "object_id": issue.get("object_id"),
                             "decision_ids": issue["origin_decision_ids"]}
                            for issue in active if issue["concrete"] and issue.get("_local_ref"))
        scope_unavailable = scope is not None and scope.get("version") != 1
        confirmed = bool(answered >= pairs and evaluated and not active and not scope_unavailable)
        status = "confirmed" if confirmed else "limited" if active or scope_unavailable else "pending"
        gaps = sorted(set(issue["reason"] for issue in active if issue["kind"] != "conflict"))
        conflicts = sorted(set(issue["reason"] for issue in active if issue["kind"] == "conflict"))
        if scope_unavailable:
            gaps.append("已受理范围版本不可确认。")
        history = [{**_public_issue(issue), "status": "open"} for issue in active]
        history.extend({**row, "status": "resolved"} for row in resolved)
        directions.append({**deepcopy(requirement), "status": status, "confirmed": confirmed,
                           "object_labels": {key: objects[key]["name"] for key in requirement.get("object_ids", []) if key in objects},
                           "object_source_urls": {key: sorted({ref["url"] for item in support if item["object_id"] == key
                                                               for ref in item["evidence"]} |
                                                              {ref["url"] for issue in active if issue.get("object_id") == key
                                                               for ref in issue.get("public_evidence", [])})
                                                  for key in requirement.get("object_ids", [])},
                           "source_urls": list(materials), "gaps": gaps, "conflicts": conflicts,
                           "support": support, "pending": pending,
                           "judgments": _unique({"decision_id": row["observation"]["decision_id"],
                                                  "judgment": row["observation"]["judgment"],
                                                  "after": row["observation"]["after"],
                                                  "resolves": row["observation"]["resolves"]}
                                                 for row in evaluated if row["judged"]),
                           "active_gaps": _unique(_public_issue(issue) for issue in active if issue["concrete"]),
                           "resolved_gaps": _unique(resolved), "history": _unique(history)})
    result = {"version": 1, "details_version": DETAILS_VERSION, "research_id": owner,
            "directions": directions, "required_pages_missing": missing_pages,
            "source_count": len(source_urls), "observations": observations,
            "complete": bool(requirements) and all(row["confirmed"] for row in directions) and not missing_pages}
    if scope and scope.get("question_policy_version") == 2:
        result["gap_bindings"] = _unique(gap_bindings)
    if damaged:
        result.update(integrity_unavailable=True, complete=False)
        for row in result["directions"]:
            row.update(confirmed=False, status="limited", gaps=[*row["gaps"], "覆盖记录无法完整确认。"])
    if type(state.get("research_iterations")) is int and state["research_iterations"] >= 0:
        result["settled_round"] = state["research_iterations"]
    result["observation_count"] = len(observations)
    result["explanation"] = explanation_from_coverage(result)
    return result
