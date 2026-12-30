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
                                  if (url := normalized_url(item))))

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
            if pending:
                gaps.append("必要对象或维度尚待同版依据和明确判断。")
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
        directions.append({"id": row["id"][:200], "text": row["text"].strip()[:2000],
                           "status": "confirmed" if confirmed else "limited" if gaps or conflicts or status == "limited" else "pending",
                           "confirmed": confirmed, "object_ids": object_ids[:160], "dimensions": dimensions[:160],
                           "source_urls": source_urls[:10000], "gaps": list(dict.fromkeys(gaps)),
                           "conflicts": conflicts})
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


def visible_materials(state):
    """Build a deterministic view whose IDs bind only visible same-version text."""
    owner = state.get("active_research_id") or state.get("research_id") or ""
    _, _, archives = _archives(state, owner or None)
    values = {}
    for record, task in archives:
        if _directory(record):
            continue
        body = record["text"]
        if len(body) <= 1200:
            spans = [(0, len(body))]
        else:
            # Local selection keeps substantive conditions and exceptions; it
            # never invokes a model or replaces the full source archive.
            matches = list(re.finditer(r"(?m)^.*(?:仅|条件|例外|不支持|unless|except|only|supports|require).*$", body, re.I))
            spans = [(max(0, match.start() - 160), min(len(body), match.start() + 1040)) for match in matches[:3]]
            if not spans:
                spans = [(0, min(1000, len(body)))]
        for start, end in spans:
            excerpt = body[start:end]
            if not excerpt.strip():
                continue
            ref = {"url": normalized_url(record["url"]), "body_sha256": record["body_sha256"],
                   "start": start, "end": end, "text_sha256": _digest(excerpt)}
            identity = "material-" + _digest(_canonical([owner, ref]))[:16]
            entry = values.setdefault(identity, {"id": identity, "url": ref["url"], "title": record.get("title", ""),
                                                "text": excerpt, "reference": ref, "task_ids": []})
            if task and task.get("task_id") and task["task_id"] not in entry["task_ids"]:
                entry["task_ids"].append(task["task_id"])
    from deep_research.research_budget import policy_for
    policy = policy_for(state)
    limit = min(1800, policy["supervisor_context_chars"] // 6) if policy else 1800
    selected, used = [], 0
    for key in sorted(values):
        row = values[key]
        row["text"] = row["text"][:480]
        row["reference"].update(end=row["reference"]["start"] + len(row["text"]),
                                text_sha256=_digest(row["text"]))
        size = len(_canonical({k: row[k] for k in ("id", "url", "title", "text")}))
        if used + size + 1 > limit:
            continue
        selected.append(row)
        used += size + 1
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


def _reference(ref, object_id, objects, archives, excluded, excluded_names=()):
    url = normalized_url(ref.get("url", "")) if isinstance(ref.get("url"), str) else None
    start, end = ref.get("start"), ref.get("end")
    if (not url or type(start) is not int or type(end) is not int or start >= end
            or not isinstance(ref.get("body_sha256"), str) or not re.fullmatch(r"[a-f0-9]{64}", ref["body_sha256"])
            or not isinstance(ref.get("text_sha256"), str) or not re.fullmatch(r"[a-f0-9]{64}", ref["text_sha256"])):
        return None
    for record, task in archives:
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
              excluded_names=()):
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
        references = [_reference(ref, item["object_id"], objects, archives, excluded, excluded_names)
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


def _issue(value, evaluated, requirement, objects):
    observation = evaluated["observation"]
    pairs = _required_pairs(requirement)
    obj, dimension = value.get("object_id"), value.get("dimension")
    in_scope = (obj is None or obj in {pair[0] for pair in pairs}) and (dimension is None or dimension in {pair[1] for pair in pairs})
    applicable = {(object_id, dim) for object_id, dim in pairs
                  if (obj is None or object_id == obj) and (dimension is None or dim == dimension)}
    reason = value["reason"]
    concrete = bool(in_scope and not value.get("invalid") and not _GENERIC.search(reason)
                    and _CONCRETE.search(reason))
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
    # The explicit support establishes the requirement group for a concrete
    # conflict. A pending placeholder without such a group grants no query.
    concrete = concrete and bool(obj or dimension or evaluated["support"] or required_url)
    if value["kind"] == "required_page" and not required_url:
        concrete = False
    identity = value.get("gap_id") or value["kind"] + "-" + _digest(_canonical([
        observation["research_id"], requirement["id"], observation["decision_id"] or observation["observation_id"],
        obj, dimension, reason]))[:24]
    result = {"gap_id": identity, "kind": value["kind"], "reason": reason,
              "source_versions": value.get("source_versions", _versions(evaluated["support"])),
              "origin_decision_ids": [observation["decision_id"] or observation["observation_id"]],
              "concrete": concrete, "_pairs": applicable if in_scope else set()}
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


def _required_issue(requirement, url, versions=()):
    return {"gap_id": "required-page-" + _digest(requirement["id"] + url)[:24],
            "kind": "required_page", "reason": "必读页面尚无完整可核对正文：" + url,
            "required_url": url, "source_versions": list(versions), "origin_decision_ids": [],
            "concrete": True, "_pairs": _required_pairs(requirement)}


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
    missing_pages = sorted(set(required_pages) - full_urls)
    old = state.get("research_coverage")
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
                              excluded_names=(scope or {}).get("excluded_objects", []))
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
    directions = []
    for requirement in requirements:
        pairs = _required_pairs(requirement)
        evaluated = [_evaluate(row, pairs, objects, archives, excluded, materials, require_observed=True,
                               excluded_names=(scope or {}).get("excluded_objects", []))
                     for row in observations if row["direction_id"] == requirement["id"]]
        issues = [_issue(value, row, requirement, objects) for row in evaluated
                  for key in ("gaps", "conflicts") for value in row["observation"][key]]
        issues.extend(_opposite_judgments(evaluated, requirement))
        by_id, ancestors = _relations(evaluated)
        for identity, values in by_id.items():
            if len(values) > 1:
                issues.append({"gap_id": "decision-conflict-" + _digest(requirement["id"] + identity)[:24],
                               "kind": "conflict", "reason": "同一决策身份存在不一致的覆盖回执。",
                               "origin_decision_ids": [identity], "source_versions": _versions(item for row in values for item in row["support"]),
                               "concrete": True, "_pairs": pairs})
        for url in missing_pages:
            issues.append(_required_issue(requirement, url))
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
        support = _unique(item for row in evaluated if row["judged"] for item in row["support"])
        answered = {(item["object_id"], item["dimension"]) for item in support}
        pending = [{"object_id": obj, "dimension": dim, "reason": "该对象和必要维度尚待同版摘录与明确判断。"}
                   for obj, dim in sorted(pairs - answered, key=lambda pair: (pair[0] or "", pair[1]))]
        scope_unavailable = scope is not None and scope.get("version") != 1
        confirmed = bool(answered >= pairs and evaluated and not active and not scope_unavailable)
        attempted = any(row["observation"]["judgment"] for row in evaluated)
        status = "confirmed" if confirmed else "limited" if active or attempted or scope_unavailable else "pending"
        gaps = sorted(set(issue["reason"] for issue in active if issue["kind"] != "conflict"))
        conflicts = sorted(set(issue["reason"] for issue in active if issue["kind"] == "conflict"))
        if scope_unavailable:
            gaps.append("已受理范围版本不可确认。")
        history = [{**_public_issue(issue), "status": "open"} for issue in active]
        history.extend({**row, "status": "resolved"} for row in resolved)
        directions.append({**deepcopy(requirement), "status": status, "confirmed": confirmed,
                           "source_urls": list(materials), "gaps": gaps, "conflicts": conflicts,
                           "support": support, "pending": pending,
                           "judgments": _unique({"decision_id": row["observation"]["decision_id"],
                                                  "judgment": row["observation"]["judgment"],
                                                  "after": row["observation"]["after"],
                                                  "resolves": row["observation"]["resolves"]}
                                                 for row in evaluated if row["judged"]),
                           "active_gaps": _unique(_public_issue(issue) for issue in active if issue["concrete"]),
                           "resolved_gaps": _unique(resolved), "history": _unique(history)})
    return {"version": 1, "details_version": DETAILS_VERSION, "research_id": owner,
            "directions": directions, "required_pages_missing": missing_pages,
            "source_count": len(source_urls), "observations": observations,
            "complete": bool(requirements) and all(row["confirmed"] for row in directions) and not missing_pages}
