"""Complete review findings and conservative relationships between report versions.

This module consumes the existing readers' decisions. It never calls a model,
infers permission from a citation number, or changes a historical review.
"""

from copy import deepcopy
from collections import Counter
import hashlib
import json
import re

from deep_research.report_claims import CLAIM_PARSER_VERSION, claim_context_signature, parse_claims

ISSUE_SET_VERSION = 1
ISSUE_DIAGNOSTICS_VERSION = 1
_DIAGNOSTIC_CODES = {
    "statement": "statement_error", "condition": "missing_condition",
    "contradiction": "conflicting_statement", "excerpt": "unverified_excerpt",
    "citation": "citation_mismatch", "evidence_missing": "needs_evidence",
    "scope": "scope_boundary", "global": "global_review_incomplete",
}
_PROGRAM_CODES = {
    "needs_evidence", "citation_mismatch", "missing_citation", "report_length",
    "capture_status_contradiction", "author_note_unverified", "scope_boundary",
    "capture_review_required",
}
_NAME = r"(?:claims?|断言|编号|第)\s*#?\s*"
_MENTION = re.compile(_NAME + r"(\d{1,3})(?!\d|\.\d)", re.I)
_TAIL = re.compile(r"\s*(?:以及|[,，、/&与和及]|and\b)\s*(?:" + _NAME + r")?(\d{1,3})(?!\d|\.\d)", re.I)
_RANGE = re.compile(_NAME + r"(\d{1,3})\s*(?:至|到|[-–—]|or\b|to\b|或)\s*(?:" + _NAME + r")?(\d{1,3})", re.I)
_GROUP = re.compile(_NAME + r"(?P<numbers>\d+(?:\s*(?:以及|[,，、/&与和及]|and\b)\s*(?:" + _NAME + r")?\d+)+)", re.I)
_READ_ONLY = re.compile(r"只读(?:对照|语境|关联)?|仅(?:为|作|供).{0,8}(?:对照|语境|理解)|read.only|context.only", re.I)


def _sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _issue_strategy(row):
    return ("no_safe_edit" if row.get("location") == "uncertain" else
            "repair_citation" if row.get("type") == "citation" else
            "recheck_archive" if row.get("type") == "excerpt" else
            "supplement" if row.get("type") == "evidence_missing" else
            "joint_revision" if row.get("location") == "joint" else
            "full_revision" if row.get("location") == "global" else "local_revision")


def _usable_issue_row(row, limit):
    if (not isinstance(row, dict)
            or any(not isinstance(row.get(key), str) or not row[key].strip()
                   for key in ("issue_id", "type", "severity", "strategy", "status", "reason"))
            or row.get("type") not in ("statement", "condition", "contradiction", "excerpt", "citation",
                                       "evidence_missing", "scope", "global")
            or row.get("severity") != "blocking" or row.get("status") != "open"
            or row.get("location") not in ("single", "joint", "global", "uncertain")
            or row.get("strategy") != _issue_strategy(row)):
        return False
    positions = [row.get("target_ids"), row.get("context_ids"), row.get("potential_ids", [])]
    if any(not isinstance(numbers, list) or len(numbers) > 160
           or any(type(number) is not int or not 1 <= number <= min(limit, 160) for number in numbers)
           or len(set(numbers)) != len(numbers) for numbers in positions):
        return False
    targets, context, potential = map(set, positions)
    return (not context & (targets | potential)
            and (row["location"] != "single" or len(targets) == 1)
            and (row["location"] != "joint" or len(targets) > 1)
            and (row["location"] != "global" or not targets))


def usable_issue_set(review, report=None):
    """Only a known, complete finding set bound to this draft can supply facts."""
    findings = review.get("issue_set")
    locations = review.get("claim_locations")
    limit = len(parse_claims(report)) if report is not None else len(locations) if isinstance(locations, list) else 160
    if (not isinstance(findings, dict) or type(findings.get("version")) is not int
            or findings["version"] != ISSUE_SET_VERSION or findings.get("complete") is not True
            or not isinstance(findings.get("report_sha256"), str)
            or re.fullmatch(r"[a-f0-9]{64}", findings["report_sha256"]) is None
            or findings.get("report_sha256") != review.get("report_sha256")
            or report is not None and findings["report_sha256"] != _sha(report)
            or not isinstance(findings.get("issues"), list)
            or not all(_usable_issue_row(row, limit) for row in findings["issues"])
            or len({row["issue_id"] for row in findings["issues"]}) != len(findings["issues"])):
        return None
    return findings


def valid_issue_projection(review, findings, limit):
    """A bounded display may reorder or omit rows, but cannot invent ownership."""
    reasons, positions = review.get("issues", []), review.get("issue_claim_ids", [])
    if (not isinstance(reasons, list) or not isinstance(positions, list)
            or len(positions) != len(reasons)
            or any(type(number) is not int or not 0 <= number <= limit for number in positions)
            or any(type(reason) is not str or not reason.strip() for reason in reasons)):
        return False
    allowed_reasons, allowed_positions = compatible_positions(findings["issues"], review, [])
    pairs = list(zip(allowed_positions, allowed_reasons))
    return all(any(number == owned and full.startswith(safe_issue_reason(reason))
                   for owned, full in pairs) for number, reason in zip(positions, reasons))


def _diagnostic_actions(issue, findings):
    strategy = issue["strategy"]
    if issue.get("diagnostic_source") == "program" and issue.get("diagnostic_code") == "capture_review_required":
        return ["review_report"]
    if strategy == "no_safe_edit":
        # Cross mentions can become a complete joint defect only when every
        # counterpart owns its own finding. The full grouping check preserves
        # explicitly ambiguous/read-only relationships as blocked information.
        return (["revise_report"] if any(not blocked and set(issue["target_ids"]) <= set(group)
                and bool(issue["target_ids"]) and set(issue.get("potential_ids", [])) <= set(group)
                for group, blocked in issue_groups(findings)) else [])
    return (["supplement"] if strategy == "supplement" else
            ["repair_citation"] if strategy == "repair_citation" else
            ["review_report", "revise_report"] if strategy == "recheck_archive" else
            ["full_revision"] if strategy == "full_revision" else
            ["revise_report"])


def build_issue_diagnostics(report, findings):
    """Version operation constraints separately from the existing finding ledger.

    Reader labels can restrict an operation. They never supply the source,
    location, execution permission or review budget needed to perform it.
    """
    items = []
    for issue in findings["issues"]:
        program = (issue.get("diagnostic_source") == "program"
                   and issue.get("diagnostic_code") in _PROGRAM_CODES)
        code = issue["diagnostic_code"] if program else _DIAGNOSTIC_CODES[issue["type"]]
        anchors = []
        for observation in issue.get("observations", []):
            for anchor in observation.get("evidence", []):
                if anchor not in anchors:
                    anchors.append(deepcopy(anchor))
        items.append({
            "issue_id": issue["issue_id"], "source": "program" if program else "semantic",
            "code": code, "target_ids": list(issue["target_ids"]),
            "context_ids": list(issue["context_ids"]), "type": issue["type"],
            "strategy": issue["strategy"], "allowed_actions": _diagnostic_actions(issue, findings),
            "required_evidence": anchors,
            "required_permission": ("supplement" if issue["strategy"] == "supplement" else "revise_report"),
        })
    return {"version": ISSUE_DIAGNOSTICS_VERSION, "report_sha256": _sha(report),
            "complete": findings["complete"], "items": items}


def usable_issue_diagnostics(review, findings):
    """Missing legacy constraints and corrupt new constraints are distinct inputs."""
    if "issue_diagnostics" not in review:
        return {}
    diagnostic = review.get("issue_diagnostics")
    if (not isinstance(diagnostic, dict)
            or type(diagnostic.get("version")) is not int
            or diagnostic["version"] != ISSUE_DIAGNOSTICS_VERSION
            or diagnostic.get("report_sha256") != findings["report_sha256"]
            or diagnostic.get("complete") is not True
            or not isinstance(diagnostic.get("items"), list)):
        return None
    by_id = {row["issue_id"]: row for row in findings["issues"]}
    output = {}
    for row in diagnostic["items"]:
        if not isinstance(row, dict):
            return None
        identity = row.get("issue_id")
        issue = by_id.get(identity) if isinstance(identity, str) else None
        if issue is None or identity in output:
            return None
        source, code = row.get("source"), row.get("code")
        if (source not in {"program", "semantic"}
                or not isinstance(code, str)
                or (source == "semantic" and code != _DIAGNOSTIC_CODES[issue["type"]])
                or (source == "program" and (code not in _PROGRAM_CODES
                    or issue.get("diagnostic_source") != "program"
                    or issue.get("diagnostic_code") != code))
                or any(row.get(key) != issue[key] for key in ("type", "strategy", "target_ids", "context_ids"))
                or row.get("allowed_actions") != _diagnostic_actions(issue, findings)
                or row.get("required_permission") != (
                    "supplement" if issue["strategy"] == "supplement" else "revise_report")
                or not isinstance(row.get("required_evidence"), list)
                or any(not isinstance(anchor, dict) for anchor in row["required_evidence"])):
            return None
        output[identity] = row
    return output


def global_issue_reviewed(before, after, issue_id):
    """Confirm that a current full-report step actually received this old defect."""
    receipt = after.get("whole_report_review")
    if (after.get("status") != "completed" or not isinstance(receipt, dict)
            or type(receipt.get("version")) is not int or receipt.get("version") != 1
            or receipt.get("complete") is not True
            or receipt.get("report_sha256") != after.get("report_sha256")
            or receipt.get("previous_report_sha256") != before.get("report_sha256")
            or receipt.get("kind") not in ("combined", "consistency")
            or not isinstance(receipt.get("reviewed_global_issue_ids"), list)
            or issue_id not in receipt["reviewed_global_issue_ids"]):
        return False
    step = receipt.get("review_step_sha256")
    decision = receipt.get("review_decision_sha256")
    return (isinstance(step, str) and re.fullmatch(r"[a-f0-9]{64}", step) is not None
            and isinstance(decision, str) and re.fullmatch(r"[a-f0-9]{64}", decision) is not None
            and isinstance(receipt.get("review_receipt_key"), str)
            and receipt.get("review_receipt_key") in (step, "validated_review_v1:" + step))


def safe_issue_reason(value):
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(value)).strip()
    text = re.sub(r"(?i)\b(?:sk-[A-Za-z0-9_-]{8,}|Bearer\s+\S+)", "[已隐藏]", text)
    return re.sub(r"(?i)\b(?:api[_-]?key|access[_-]?token|password|secret)\s*[:=]\s*\S+", "[已隐藏]", text)[:1000]


def mentioned_ids(reason, limit=160):
    """Named positions are blocking context, never independent edit permission."""
    numbers = set()
    for match in _MENTION.finditer(reason):
        numbers.add(int(match[1]))
        cursor = match.end()
        while following := _TAIL.match(reason, cursor):
            numbers.add(int(following[1]))
            cursor = following.end()
    for match in _RANGE.finditer(reason):
        low, high = sorted((int(match[1]), int(match[2])))
        numbers.update(range(max(1, low), min(limit, high) + 1))
    return {number for number in numbers if 1 <= number <= limit}


def _kind(reason):
    for pattern, kind in (
        (r"矛盾|冲突|contradict|conflict", "contradiction"),
        (r"未采用的网址|来源表|引文编号|引用关系|citation|bibliography", "citation"),
        (r"摘录|引文无法|excerpt|quote", "excerpt"),
        (r"缺少.*(?:证据|依据|网页原文)|缺证|无据|unsupported", "evidence_missing"),
        (r"条件|限定|遗漏|missing|omitted", "condition"),
        (r"用户.*(?:要求|问题)|范围|scope", "scope"),
        (r"篇幅|全文|整稿|结构|汉字", "global"),
    ):
        if re.search(pattern, reason, re.I):
            return kind
    return "statement"


def decision_issue_records(decision, claims, report=None):
    """Normalize raw findings before legacy pairing or cross-batch clipping."""
    data = decision.model_dump() if hasattr(decision, "model_dump") else decision
    reasons = data.get("issues", [])
    supplied = data.get("issue_claim_ids", [])
    all_claims = parse_claims(report) if report is not None else []
    allowed = {row.claim_id for row in all_claims} or {row["claim_id"] for row in claims}
    limit = max(allowed, default=0)
    valid_pairs = (isinstance(supplied, list) and len(supplied) == len(reasons)
                   and all(type(number) is int and number in allowed | {0} for number in supplied))
    one_to_many = (len(reasons) == 1 and isinstance(supplied, list) and len(supplied) > 1
                   and len(set(supplied)) == len(supplied) and set(supplied) <= allowed)
    relations = data.get("issue_relations", [])
    relations = {row.get("issue_index"): row for row in relations if isinstance(row, dict)}
    records = []
    for index, reason in enumerate(reasons):
        if not isinstance(reason, str):
            continue
        names = mentioned_ids(reason, limit)
        primary = supplied[index] if valid_pairs else 0
        targets = [primary] if primary else []
        context = []
        location = "single" if primary else "global"
        ambiguous = bool(_RANGE.search(reason))
        explicit = relations.get(index)
        if explicit is not None:
            proposed, readonly = explicit.get("target_ids", []), explicit.get("context_ids", [])
            declared = explicit.get("location", "single" if len(proposed) == 1 else "joint")
            sound = (isinstance(proposed, list) and isinstance(readonly, list)
                     and all(type(number) is int and number in allowed for number in [*proposed, *readonly])
                     and len(set(proposed)) == len(proposed) and len(set(readonly)) == len(readonly)
                     and not set(proposed) & set(readonly)
                     and declared in {"single", "joint", "global", "uncertain"}
                     and (declared != "single" or len(proposed) == 1)
                     and (declared != "joint" or len(proposed) > 1)
                     and (declared != "global" or not proposed)
                     and (not primary or primary in proposed or primary in readonly))
            if sound:
                targets, context, location = list(proposed), list(readonly), declared
                ambiguous = declared == "uncertain"
            else:
                location, ambiguous = "uncertain", True
        elif one_to_many:
            targets = list(supplied)
            groups = list(_GROUP.finditer(reason))
            group = groups[0] if len(groups) == 1 else None
            sound_list = not names
            if group is not None:
                numbers = [int(number) for number in re.findall(r"\d+", group["numbers"])]
                rest = reason[:group.start()] + reason[group.end():]
                sound_list = (len(numbers) == len(targets) and set(numbers) == set(targets)
                              and not _MENTION.search(rest)
                              and not re.match(r"\s*(?:至|到|[-–—]|or\b|to\b|或)\s*(?:" + _NAME + r")?\d+", reason[group.end():], re.I))
            if not ambiguous and sound_list and (not names or names == set(targets)) and not _READ_ONLY.search(reason):
                location = "joint"
            else:
                location = "uncertain"
        elif primary and names - {primary}:
            if _READ_ONLY.search(reason) and not ambiguous:
                context = sorted(names - {primary})
            else:
                location = "uncertain"
        elif not primary and names:
            if len(names) == 1 and not ambiguous and not supplied and not _READ_ONLY.search(reason):
                targets, location = sorted(names), "single"
            else:
                location = "uncertain"
        if explicit is None and len(names) == 1 and _READ_ONLY.search(reason):
            targets, context, location, ambiguous = [], sorted(names), "uncertain", True
        if primary and names and primary not in names and explicit is None:
            location, ambiguous = "uncertain", True
        records.append({
            "reason": safe_issue_reason(reason), "type": explicit.get("type", _kind(reason)) if explicit else _kind(reason),
            "location": location, "target_ids": sorted(targets), "context_ids": sorted(context),
            "potential_ids": sorted((names | set(targets)) - set(context)),
            "ambiguous": ambiguous, "issue_index": index,
        })
    return records


def compatible_positions(records, decision, claims):
    """Keep one-to-one legacy details without authorizing uncertain targets."""
    reasons, positions = [], []
    for row in records:
        targets = row["target_ids"] if row["location"] in {"single", "joint"} else []
        if not targets:
            reasons.append(row["reason"])
            positions.append(0)
        else:
            for number in targets:
                text = row["reason"]
                if row["location"] == "joint":
                    groups = list(_GROUP.finditer(text))
                    if len(groups) == 1:
                        group = groups[0]
                        before, after = text[:group.start()], text[group.end():]
                        detail = after.lstrip() if not before.strip() else before + "本条断言" + after
                        text = f"断言 {number} " + detail
                    elif not _MENTION.search(text):
                        text = f"断言 {number} " + text
                reasons.append(text)
                positions.append(number)
    return reasons, positions


def build_issue_set(report, result, *, records=(), findings=(), research_id="", complete=True):
    """Bind complete observations to exact report, partition and evidence identities."""
    claims = parse_claims(report)
    by_id = {row.claim_id: row for row in claims}
    raw = list(deepcopy(records))
    if not raw:
        raw = decision_issue_records(result, [{"claim_id": row.claim_id} for row in claims], report)
    seen_reason = {row.get("reason") for row in raw}
    compatible, positions = compatible_positions(raw, result, [])
    known_pairs = set(zip(positions, compatible))
    pairs = [*findings, *zip(result.get("issue_claim_ids", []), result.get("issues", []))]
    for number, reason in pairs:
        text = safe_issue_reason(reason)
        if text in seen_reason or (number, text) in known_pairs:
            continue
        seen_reason.add(text)
        raw.extend(decision_issue_records({"issues": [text], "issue_claim_ids": [number]},
                                         [{"claim_id": row.claim_id} for row in claims], report))
    for key in ("evidence_gaps", "rejected_source_support"):
        for row in result.get(key, []):
            number = row.get("claim_id")
            if type(number) is int and number in by_id and not any(
                    number in item["target_ids"] or number in item["potential_ids"] for item in raw):
                raw.append({"reason": "该处尚缺充分核验依据。", "type": "evidence_missing",
                            "location": "single", "target_ids": [number], "context_ids": [],
                            "potential_ids": [number], "ambiguous": False, "issue_index": len(raw)})
    summary = result.get("verification_summary") or {}
    for number in summary.get("pending_ids", []):
        if number in by_id and not any(number in item["target_ids"] or number in item["potential_ids"] for item in raw):
            raw.append({"reason": "该处尚缺充分核验依据。", "type": "evidence_missing", "location": "single",
                        "target_ids": [number], "context_ids": [], "potential_ids": [number],
                        "ambiguous": False, "issue_index": len(raw)})
    output, identities = [], set()
    proof = [*result.get("source_support", []), *result.get("verified_claim_support", []),
             *result.get("rejected_source_support", [])]
    for row in raw:
        targets = [number for number in row["target_ids"] if number in by_id]
        potential = [number for number in row["potential_ids"] if number in by_id]
        context = [number for number in row["context_ids"] if number in by_id]
        signature = (row["type"], row["reason"], tuple(targets), tuple(context), row["location"])
        if signature in identities:
            continue
        identities.add(signature)
        anchors = [{"claim_id": item["claim_id"], **deepcopy(anchor)}
                   for item in proof if item.get("claim_id") in targets
                   for anchor in item.get("evidence", [])]
        locations = [{"claim_id": number, "start": by_id[number].start, "end": by_id[number].end,
                      "claim_key": by_id[number].key, "sha256": _sha(report[by_id[number].start:by_id[number].end]),
                      "semantic_sha256": _sha(by_id[number].text),
                      "context_sha256": claim_context_signature(report, number)} for number in sorted(set(targets + context))]
        identity = json.dumps([research_id, row["type"], row["reason"],
                               [by_id[number].key for number in targets], context], ensure_ascii=False)
        strategy = _issue_strategy(row)
        output.append({**row, "target_ids": targets, "context_ids": context, "potential_ids": potential,
                       "issue_id": "issue-" + _sha(identity)[:24], "severity": "blocking", "strategy": strategy,
                       "status": "open", "observations": [{"report_sha256": _sha(report),
                       "claim_parser_version": CLAIM_PARSER_VERSION, "review_step_sha256": row.get("review_step_sha256"),
                       "review_batch": row.get("review_batch"), "locations": locations, "evidence": anchors}]})
    return {"version": ISSUE_SET_VERSION, "report_sha256": _sha(report), "complete": bool(complete), "issues": output}


def issue_groups(issue_set):
    """Return indivisible explicit targets and isolate unresolved relationships."""
    issues = issue_set.get("issues", [])
    owned = {number for row in issues for number in row.get("target_ids", [])}
    groups = {number: {number} for number in owned}
    blocked = set()
    for row in issues:
        targets = set(row.get("target_ids", []))
        potential = set(row.get("potential_ids", []))
        if row.get("location") == "uncertain":
            # A named counterpart needs its own actual refusal. It cannot be
            # edited merely because it was mentioned in another finding.
            if row.get("ambiguous") or not potential <= owned or not targets:
                blocked.update(targets | (potential & owned))
            targets |= potential & owned
        if not targets:
            continue
        members = set().union(*(groups[number] for number in targets))
        for number in members:
            groups[number] = members
    unique = {tuple(sorted(members)) for members in groups.values()}
    return [(members, bool(set(members) & blocked)) for members in sorted(unique)]


def full_blocking_count(review):
    summary = review.get("verification_summary")
    issue_set = usable_issue_set(review)
    if issue_set is None:
        return None
    if not isinstance(summary, dict) or "pending_ids" not in summary:
        return None
    globals_ = {row["issue_id"] for row in issue_set["issues"] if not row.get("target_ids")
                and not row.get("potential_ids")}
    return len(set(summary["pending_ids"])) + len(globals_)


def compare_issue_sets(before, after, previous_report, report, *, edited_ids=()):
    """Map only exact intervals or a validated local edit; numbering proves nothing."""
    older, current = deepcopy(usable_issue_set(before, previous_report)), deepcopy(usable_issue_set(after, report))
    empty = {"comparable": False, "resolved_ids": [], "new_ids": [], "unmatched_ids": []}
    if older is None or current is None:
        return deepcopy(after.get("issue_set")), empty
    old_claims, new_claims = parse_claims(previous_report), parse_claims(report)
    if older.get("report_sha256") != _sha(previous_report) or current.get("report_sha256") != _sha(report):
        return current, empty
    mapping = {}
    old_counts = Counter(claim.text for claim in old_claims)
    new_counts = Counter(claim.text for claim in new_claims)
    by_key = {}
    for claim in new_claims:
        by_key.setdefault(claim.key, []).append(claim.claim_id)
    for claim in old_claims:
        matches = by_key.get(claim.key, [])
        if len(matches) == 1 and old_counts[claim.text] == new_counts[claim.text] == 1:
            mapping[claim.claim_id] = matches[0]
    # The caller only supplies edits validated against exact unchanged gaps.
    if edited_ids and len(old_claims) == len(new_claims):
        edited = set(edited_ids)
        local = edited <= set(range(1, len(old_claims) + 1))
        old_end = new_end = 0
        for old_claim, new_claim in zip(old_claims, new_claims):
            if (previous_report[old_end:old_claim.start] != report[new_end:new_claim.start]
                    or old_claim.claim_id not in edited and previous_report[old_claim.start:old_claim.end] != report[new_claim.start:new_claim.end]):
                local = False
                break
            old_end, new_end = old_claim.end, new_claim.end
        local = local and previous_report[old_end:] == report[new_end:]
        if local:
            mapping.update({number: number for number in range(1, len(old_claims) + 1)})
    used, resolved, unmatched = set(), [], []
    pending = set((after.get("verification_summary") or {}).get("pending_ids", []))
    reason_key = lambda value: re.sub(_NAME + r"\d{1,3}", "位置", value, flags=re.I)
    old_globals = [row for row in older["issues"] if row.get("location") == "global" and not row.get("target_ids")]
    new_globals = [row for row in current["issues"] if row.get("location") == "global" and not row.get("target_ids")]
    global_key = lambda row: (row.get("type"), reason_key(row["reason"]))
    old_global_keys, new_global_keys = Counter(map(global_key, old_globals)), Counter(map(global_key, new_globals))
    # A differently worded global finding may be the same unresolved defect.
    # It cannot be counted as both a newly introduced and a solved problem.
    ambiguous_globals = [row for row in new_globals
                         if old_global_keys[global_key(row)] != 1 or new_global_keys[global_key(row)] != 1]
    for old in older["issues"]:
        targets = old.get("target_ids", [])
        if not targets and old.get("location") == "global":
            matches = [row for row in current["issues"] if row.get("location") == "global"
                       and row.get("type") == old.get("type") and reason_key(row["reason"]) == reason_key(old["reason"])]
            if (len(matches) == 1 and old_global_keys[global_key(old)] == 1
                    and new_global_keys[global_key(matches[0])] == 1
                    and matches[0]["issue_id"] not in used):
                matches[0]["issue_id"] = old["issue_id"]
                matches[0]["observations"] = [*old.get("observations", []), *matches[0].get("observations", [])]
                used.add(old["issue_id"])
            elif (not matches and not ambiguous_globals
                  and global_issue_reviewed(before, after, old["issue_id"])):
                resolved.append(old["issue_id"])
            else:
                unmatched.append(old["issue_id"])
            continue
        if old.get("location") == "uncertain":
            potential = old.get("potential_ids", [])
            unchanged = all(number in mapping and old_claims[number - 1].text == new_claims[mapping[number] - 1].text
                            and claim_context_signature(previous_report, number) == claim_context_signature(report, mapping[number])
                            for number in potential)
            matches = [row for row in current["issues"] if row.get("location") == "uncertain"
                       and row.get("type") == old.get("type") and set(row.get("potential_ids", [])) == {
                           mapping[number] for number in potential if number in mapping}]
            if unchanged and potential and len(matches) == 1 and matches[0]["issue_id"] not in used:
                matches[0]["issue_id"] = old["issue_id"]
                matches[0]["observations"] = [*old.get("observations", []), *matches[0].get("observations", [])]
                used.add(old["issue_id"])
            else:
                unmatched.append(old["issue_id"])
            continue
        if not targets or any(number not in mapping for number in targets):
            unmatched.append(old["issue_id"])
            continue
        mapped = {mapping[number] for number in targets}
        matches = [row for row in current["issues"] if set(row.get("target_ids", [])) == mapped
                   and row.get("type") == old.get("type") and row.get("location") != "uncertain"
                   and reason_key(row["reason"]) == reason_key(old["reason"])]
        if len(matches) == 1 and matches[0]["issue_id"] not in used:
            found = matches[0]
            found["issue_id"] = old["issue_id"]
            found["observations"] = [*old.get("observations", []), *found.get("observations", [])]
            used.add(found["issue_id"])
        elif not matches and mapped.isdisjoint(pending) and after.get("status") == "completed":
            resolved.append(old["issue_id"])
        else:
            unmatched.append(old["issue_id"])
    comparable = not unmatched and all(number in mapping for number in range(1, len(old_claims) + 1))
    result = {"comparable": comparable, "resolved_ids": resolved if comparable else [],
              "new_ids": [row["issue_id"] for row in current["issues"] if row["issue_id"] not in used] if comparable else [],
              "unmatched_ids": unmatched}
    current["mapping"] = result
    return current, result
