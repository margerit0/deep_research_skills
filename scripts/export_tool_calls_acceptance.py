"""Read an existing local acceptance scene without importing graphs or sending requests."""

import argparse
from collections import Counter, defaultdict
from datetime import datetime, UTC
import hashlib
import json
from pathlib import Path
import sqlite3

from deep_research.usage_stages import acceptance_stage, detailed_stage
from deep_research.usage_accounting import _costs


def records(path, query, parameters=()):
    if not path.is_file():
        return []
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute(query, parameters)]


def reconcile_audit(attempts, audit):
    sent = [row for row in attempts if row["known_sent"]]
    expected, actual = Counter(row["id"] for row in sent), Counter(row["request_id"] for row in audit)
    by_id = {row["id"]: row for row in sent}
    mismatches = []
    for row in audit:
        attempt = by_id.get(row["request_id"])
        if attempt is None:
            continue
        fields = ("thread_id", "research_id", "turn_id", "run_id", "node_id", "task_id", "phase", "kind", "model_revision", "provider")
        changed = [field for field in fields if row.get(field) != attempt.get(field)]
        if changed:
            mismatches.append({"request_id": row["request_id"], "fields": changed})
    return {"matches": expected == actual and not mismatches,
            "missing": list((expected - actual).elements()), "extra": list((actual - expected).elements()),
            "duplicates": {key: count for key, count in actual.items() if count > 1}, "identity_mismatches": mismatches}


def scene_receipt(directory, browser):
    """Recover only the original qualification's accepted identity, read-only."""
    receipt = browser.get("latestReceipt") or browser.get("lastReadOnlyReceipt") or {}
    license_path = directory.parent / "comparison-directions-deepseek-live-authorization.json"
    if directory.name != "comparison-directions-deepseek-live" or not license_path.is_file():
        return receipt
    license = json.loads(license_path.read_text(encoding="utf-8"))
    if (license.get("version") != 1 or license.get("change") != "recommend-selectable-research-directions"
            or Path(license.get("scene", "")).resolve() != directory):
        raise ValueError("The original scene qualification is unavailable")
    thread, research = license.get("thread_id"), license.get("research_id")
    if receipt.get("thread_id") and (receipt["thread_id"] != thread or receipt.get("research_id") != research):
        raise ValueError("Browser and original qualification identities differ")
    if receipt.get("thread_id") and receipt.get("research_id"):
        return receipt
    turn = license.get("confirmation_turn") or license.get("proposal_turn")
    if not thread or not research or not turn:
        return {}
    database = directory / "submissions.sqlite3"
    accepted = records(database, "SELECT * FROM submissions WHERE thread_id=? AND turn_id=? AND research_id=?", (thread, turn, research))
    if len(accepted) != 1:
        return {"thread_id": thread, "research_id": research, "turn_id": turn, "status": "acceptance_unknown"}
    attempts = records(database, "SELECT * FROM attempts WHERE thread_id=? AND turn_id=? AND rejected=0 ORDER BY created", (thread, turn))
    configs = records(database, "SELECT snapshot FROM submission_configurations WHERE thread_id=? AND turn_id=?", (thread, turn))
    deliveries = records(database, "SELECT * FROM report_delivery_states WHERE thread_id=? AND turn_id=?", (thread, turn))
    configuration = json.loads(configs[0]["snapshot"]) if len(configs) == 1 else None
    fingerprint = lambda value: hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    delivery = {}
    if (len(deliveries) == 1 and deliveries[0]["payload_hash"] == accepted[0]["payload_hash"]
            and fingerprint(json.loads(accepted[0]["payload"])) == accepted[0]["payload_hash"]
            and deliveries[0]["configuration_hash"] == fingerprint(configuration)):
        delivery = json.loads(deliveries[0]["snapshot"])
    return {"thread_id": thread, "research_id": research, "turn_id": turn,
            "run_id": attempts[-1]["run_id"] if attempts else None, "status": "stored_identity_only",
            "configuration": configuration, **delivery}


def review_chronology(finished, reviews, versions, audit):
    """Retries are physical sends within one logical same-manuscript review."""
    operations = {row.get("operation_id") for row in reviews}
    wire = {row["request_id"]: row for row in audit}
    hashes = {row.get("report_sha256") for row in versions if row.get("complete") is True}
    persisted = bool(reviews and len(operations) == 1 and None not in operations and len(hashes) == 1
                     and all(next(iter(hashes)) in wire.get(row["id"], {}).get("persisted_report_hashes", []) for row in reviews))
    events = [row for row in finished if row.get("report_sha256") in hashes]
    chronology = None
    if reviews and len(operations) == 1 and len(events) == 1 and all(row.get("dispatched_at") is not None for row in reviews):
        chronology = datetime.fromisoformat(events[0]["at"]).timestamp() < min(row["dispatched_at"] for row in reviews)
    return {"logical_reviews": len(operations), "finished_before_dispatch": chronology, "persisted_before_dispatch": persisted}


def read_report_events(directory, thread, research):
    rows = records(directory / "reports.sqlite3", "SELECT payload FROM research_events WHERE thread_id=? ORDER BY sequence", (thread,))
    return [{**{key: event.get(key) for key in ("kind", "at", "sequence", "writing_attempt_id", "offset")},
             "report_sha256": event.get("report_sha256") or event.get("sha256")}
            for row in rows if (event := json.loads(row["payload"])).get("research_id") == research]


def task_execution_trace(tasks, audit, selected):
    """Match saved plans to the first actual Worker user input and query sends."""
    selected = set(selected)
    result = []
    for task in tasks:
        plan = task.get("plan") or {}
        workers = [row for row in audit if row.get("task_id") == task["id"] and row.get("phase") == "investigation"
                   and row.get("kind") != "search"]
        first = min(workers, key=lambda row: row.get("at", float("inf"))) if workers else {}
        questions = plan.get("question_ids", [])
        result.append({"task_id": task["id"], "objective": plan.get("objective"), "question_ids": questions,
            "object_ids": plan.get("delegation", {}).get("object_ids", []), "context_object_ids": plan.get("context_object_ids", []),
            "gap_id": plan.get("delegation", {}).get("gap_id"), "plan_version": plan.get("version"),
            "plan_input_matches": bool(plan and task["topic"] == plan.get("objective")
                                       and next(iter(first.get("user_input_texts", [])), None) == plan.get("objective")),
            "questions_authorized": bool(questions) and set(questions) <= selected,
            "queries": [{"request_id": row["request_id"], "query": row.get("query")} for row in audit
                        if row.get("task_id") == task["id"] and row.get("kind") == "search"]})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    directory = args.directory.resolve()
    root = Path(__file__).resolve().parents[1]
    if not directory.is_relative_to(root / ".local") or directory == root / ".local":
        parser.error("Use the explicitly named scene inside this checkout's .local")
    browser_path = directory / "browser-acceptance.json"
    browser = json.loads(browser_path.read_text(encoding="utf-8")) if browser_path.is_file() else {}
    receipt = scene_receipt(directory, browser)
    thread, research = receipt.get("thread_id"), receipt.get("research_id")
    if not thread or not research:
        parser.error("No accepted task identity is available; preserve the preflight evidence")
    database = directory / "submissions.sqlite3"
    attempts = records(database, """SELECT a.*,o.thread_id,o.research_id,o.node_id,o.operation,o.phase,o.task_id,o.dimension,o.stage
        FROM research_usage_attempts a JOIN research_usage_operations o ON a.operation_id=o.id
        WHERE o.thread_id=? AND o.research_id=? ORDER BY a.started_at,a.ordinal""", (thread, research))
    operations = records(database, """SELECT id,turn_id,run_id,node_id,task_id,phase,operation,dimension,stage,status,
        result,local_outcome,reason FROM research_usage_operations
        WHERE thread_id=? AND research_id=? ORDER BY rowid""", (thread, research))
    for operation in operations:
        result = operation.pop("result")
        operation["result_sha256"] = hashlib.sha256(result.encode()).hexdigest() if result is not None else None
    rounds = records(database, "SELECT iteration,decision FROM research_rounds WHERE thread_id=? AND research_id=? ORDER BY iteration",
                     (thread, research))
    for row in rounds:
        decision = json.loads(row.pop("decision"))
        row.update(calls=decision.get("tool_calls", []), validation=decision.get("response_metadata", {}).get("atlas_tool_validation"),
                   json_plan=decision.get("response_metadata", {}).get("delegation_plan"),
                   plans=decision.get("response_metadata", {}).get("atlas_task_plans", {}))
    tasks = records(database, """SELECT t.id,t.topic,t.status,t.result,p.plan FROM research_tasks t
        LEFT JOIN research_task_plans p ON p.task_id=t.id WHERE t.thread_id=? AND t.research_id=? ORDER BY t.rowid""",
                    (thread, research))
    for task in tasks:
        task["plan"] = json.loads(task["plan"]) if task["plan"] else None
        result = json.loads(task.pop("result") or "{}")
        note = result.get("compressed_research", "")
        task.update(note_characters=len(note), note_sha256=hashlib.sha256(note.encode()).hexdigest(),
                    source_count=len(result.get("sources", [])), sources=[{key: row.get(key) for key in ("url", "title")} for row in result.get("sources", [])],
                    evidence=[{key: row.get(key) for key in ("url", "body_sha256", "text_sha256", "start", "end", "body_kind")}
                              for row in result.get("source_evidence", [])],
                    error_codes=[row.get("code") for row in result.get("research_errors", [])])
    audit_path = directory / "dispatch.jsonl"
    audit = [json.loads(line) for line in audit_path.read_text(encoding="utf-8").splitlines() if line.strip()] if audit_path.is_file() else []
    dispatched = {row["request_id"]: row for row in audit}
    stages = defaultdict(list)
    detailed = defaultdict(list)
    for attempt in attempts:
        stages[acceptance_stage(attempt)].append(attempt)
        detailed[detailed_stage(attempt)].append(attempt)

    def totals(rows):
        sent = [row for row in rows if row["known_sent"]]
        result = {"model_requests": sum(row["kind"] != "search" for row in sent),
                  "search_requests": sum(row["kind"] == "search" for row in sent),
                  "summaries": sum(row["kind"] == "summary" for row in sent),
                  "corrections": sum(row["mode"] == "correction" for row in sent),
                  "fallbacks": sum(row["mode"] == "fallback" for row in sent),
                  "retries": sum(row["is_retry"] for row in sent), "failures": sum(row["status"] == "failed" for row in sent),
                  "unknown_receipts": sum(row["status"] in {"sent", "unknown", "reserved"} for row in rows),
                  "hidden_retries": sum(row["hidden_retries"] for row in rows),
                  "wire_audits": sum(row["id"] in dispatched for row in rows)}
        for field in ("input_tokens", "output_tokens", "total_tokens", "cache_read_tokens", "reasoning_tokens"):
            known = [row[field] for row in sent if row[field] is not None]
            result[field] = sum(known) if known else None
            result[field + "_missing_requests"] = sum(row[field] is None for row in sent if row["kind"] != "search")
        result["costs"] = _costs(rows)
        return result

    report_events = read_report_events(directory, thread, research)
    finished = [row for row in report_events if row["kind"] == "finished"]
    reviews = [row for row in attempts if detailed_stage(row) == "review" and row["known_sent"]]
    writing = [row for row in attempts if detailed_stage(row) == "writing" and row["known_sent"]]
    versions = receipt.get("report_versions", [])
    chronology = review_chronology(finished, reviews, versions, audit)
    selected_ids = [row["id"] for row in browser.get("confirmedQuestionScope", {}).get("questions", [])]
    summary = {"version": 1, "observed_at": datetime.now(UTC).isoformat(), "build": browser.get("build"),
        "identity": {"thread_id": thread, "research_id": research, "proposal": browser.get("proposal", {}).get("run_id"),
                     "confirmation": receipt.get("run_id")}, "browser_result": browser.get("result"),
        "receipt_status": receipt.get("status"), "research_status": browser.get("finalState", {}).get("values", {}).get("research_status"),
        "research_phase": browser.get("finalState", {}).get("values", {}).get("research_phase"),
        "by_stage": {stage: totals(stages[stage]) for stage in ("pre_research", "research", "writing", "review", "revision")},
        "by_detailed_stage": {stage: totals(detailed[stage]) for stage in (
            "scoping", "brief", "supervisor", "researcher", "search", "summary", "compression", "writing", "review")},
        "by_role": dict(Counter(row["role"] for row in audit if row["kind"] != "search")),
        "totals": totals(attempts), "usage_summary": receipt.get("usage_summary"),
        "rounds": rounds, "tasks": tasks, "task_execution_trace": task_execution_trace(tasks, audit, selected_ids),
        "writer_requests": len(writing), "review_requests": len(reviews),
        "logical_review_operations": chronology["logical_reviews"],
        "manuscript_finished_before_review_dispatch": chronology["finished_before_dispatch"], "report_events": report_events,
        "report_persisted_before_review_dispatch": chronology["persisted_before_dispatch"],
        "report_versions": [{"report_sha256": row.get("report_sha256"), "writing_attempt_id": row.get("writing_attempt_id"),
            "characters": len(row.get("text", "")), "complete": row.get("complete"),
            "review": row.get("report_review_summary") or row.get("review", {}).get("report_review_summary"),
            "text_hash_matches": hashlib.sha256(row.get("text", "").encode()).hexdigest() == row.get("report_sha256")} for row in versions],
        "before_refresh": browser.get("beforeRefresh"), "after_refresh": browser.get("afterRefresh"),
        "wire_attempt_ids_match": reconcile_audit(attempts, audit)["matches"],
        "audit_reconciliation": reconcile_audit(attempts, audit),
        "attempts": attempts, "operations": operations, "audit": audit}
    (directory / "reconciliation.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: summary[key] for key in ("browser_result", "receipt_status", "research_status", "research_phase",
        "by_stage", "by_role", "totals", "writer_requests", "review_requests", "manuscript_finished_before_review_dispatch",
        "report_persisted_before_review_dispatch",
        "wire_attempt_ids_match")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
