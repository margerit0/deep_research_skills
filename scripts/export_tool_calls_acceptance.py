"""Read an existing local acceptance scene without importing graphs or sending requests."""

import argparse
from collections import Counter, defaultdict
from datetime import datetime, UTC
import hashlib
import json
from pathlib import Path
import sqlite3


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    directory = args.directory.resolve()
    root = Path(__file__).resolve().parents[1]
    if not directory.is_relative_to(root / ".local") or directory == root / ".local":
        parser.error("Use the explicitly named scene inside this checkout's .local")
    browser = json.loads((directory / "browser-acceptance.json").read_text(encoding="utf-8"))
    receipt = browser.get("latestReceipt") or browser.get("lastReadOnlyReceipt") or {}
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
    tasks = records(database, "SELECT id,topic,status,result FROM research_tasks WHERE thread_id=? AND research_id=? ORDER BY rowid",
                    (thread, research))
    for task in tasks:
        result = json.loads(task.pop("result") or "{}")
        note = result.get("compressed_research", "")
        task.update(note_characters=len(note), note_sha256=hashlib.sha256(note.encode()).hexdigest(),
                    source_count=len(result.get("sources", [])), error_codes=[row.get("code") for row in result.get("research_errors", [])])
    audit = [json.loads(line) for line in (directory / "dispatch.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    dispatched = {row["request_id"]: row for row in audit}
    stages = defaultdict(list)
    for attempt in attempts:
        phase = attempt["phase"]
        stage = ("pre_research" if phase in {"scoping", "brief"} else "writing" if phase == "writing"
                 else "review" if phase == "verification" else "revision" if phase == "revision" else "research")
        stages[stage].append(attempt)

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
        return result

    report_events = records(directory / "reports.sqlite3", "SELECT payload FROM research_events WHERE thread_id=? ORDER BY sequence", (thread,))
    report_events = [{key: event.get(key) for key in ("kind", "at", "sequence", "writing_attempt_id", "report_sha256", "offset")}
                     for row in report_events if (event := json.loads(row["payload"])).get("research_id") == research]
    finished = [row for row in report_events if row["kind"] == "finished"]
    reviews = [row for row in attempts if row["phase"] == "verification" and row["known_sent"]]
    writing = [row for row in attempts if row["phase"] == "writing" and row["known_sent"]]
    chronology = None
    if len(finished) == len(reviews) == 1:
        chronology = datetime.fromisoformat(finished[0]["at"]).timestamp() < reviews[0]["dispatched_at"]
    versions = receipt.get("report_versions", [])
    summary = {"version": 1, "observed_at": datetime.now(UTC).isoformat(), "build": browser.get("build"),
        "identity": {"thread_id": thread, "research_id": research, "proposal": browser.get("proposal", {}).get("run_id"),
                     "confirmation": receipt.get("run_id")}, "browser_result": browser.get("result"),
        "receipt_status": receipt.get("status"), "research_status": browser.get("finalState", {}).get("values", {}).get("research_status"),
        "research_phase": browser.get("finalState", {}).get("values", {}).get("research_phase"),
        "by_stage": {stage: totals(stages[stage]) for stage in ("pre_research", "research", "writing", "review", "revision")},
        "by_role": dict(Counter(row["role"] for row in audit if row["kind"] != "search")),
        "totals": totals(attempts), "usage_summary": receipt.get("usage_summary"),
        "rounds": rounds, "tasks": tasks, "writer_requests": len(writing), "review_requests": len(reviews),
        "manuscript_finished_before_review_dispatch": chronology, "report_events": report_events,
        "report_persisted_before_review_dispatch": len(versions) == 1 and len(reviews) == 1
            and versions[0].get("report_sha256") in dispatched.get(reviews[0]["id"], {}).get("persisted_report_hashes", []),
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
