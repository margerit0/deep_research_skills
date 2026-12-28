"""Match failed delegations to reviewed claims from later, successful work."""

from pydantic import BaseModel, ConfigDict, Field


class TaskCoverage(BaseModel):
    """Link an original scope to verified claims from one follow-up."""

    model_config = ConfigDict(extra="forbid", strict=True)
    task_id: str = Field(min_length=1, max_length=128)
    follow_up_task_id: str = Field(min_length=1, max_length=128)
    claim_ids: list[int] = Field(min_length=1, max_length=160)


def coverage_candidates(state):
    """Use only settled, scoped events. Legacy errors have no task IDs."""
    errors = [e for e in state.get("research_errors", []) if e["code"] == "researcher_failed"]
    if not errors or state.get("supervisor_status") != "partial":
        return []
    tasks = {}
    for event in state.get("research_events", []):
        if (event.get("research_id") != state.get("active_research_id")
                or event.get("turn_id") != state.get("active_turn_id")):
            continue
        key = event["task_id"]
        if event["kind"] == "delegated":
            tasks[key] = {"topic": event.get("topic", ""), "round": event["round"]}
        elif key in tasks and event["kind"] in {"completed", "failed"}:
            tasks[key]["status"] = event["kind"]
    failed = {k for k, t in tasks.items() if t.get("status") == "failed"}
    legacy = all("task_id" not in e for e in errors)
    if len(errors) != len(failed) or (not legacy and {e.get("task_id") for e in errors} != failed):
        return []
    candidates = []
    for key in sorted(failed):
        original = tasks[key]
        if not original["topic"].strip() or original["topic"].endswith("…（已截断）"):
            continue
        links = None if legacy else next(e for e in errors if e["task_id"] == key).get("follow_up_task_ids", [])
        for later, task in tasks.items():
            if (task.get("status") == "completed" and task["round"] > original["round"]
                    and (links is None or later in links)):
                # Delegations often append long, imperative search checklists.
                # They must never become extra user requirements at review.
                scope = original["topic"].strip().splitlines()[0]
                follow_up = task["topic"].strip().splitlines()
                if not follow_up or len(scope) > 300:
                    continue
                candidates.append({"task_id": key, "topic": scope, "follow_up_task_id": later,
                                   "follow_up_topic": follow_up[0][:300]})
    return candidates


def verified_coverage(state, candidates, proposals, support):
    """Only count claims whose verified source versions were used by the named follow-up."""
    pairs = {(c["task_id"], c["follow_up_task_id"]) for c in candidates}
    verified = {}
    uses = {}
    for record in state.get("source_evidence", []):
        if record.get("body_kind") == "raw_content":
            uses[record["url"], record["body_sha256"]] = {
                u["consumer_task_id"] for u in record.get("task_uses", [])
                if u["consumer_turn_id"] == state["active_turn_id"]
            }
    for claim in support:
        verified[claim["claim_id"]] = set().union(*(
            uses.get((a["url"], a["body_sha256"]), set()) for a in claim["evidence"]
        ))
    return [p.model_dump() for p in proposals
            if (p.task_id, p.follow_up_task_id) in pairs
            and all(p.follow_up_task_id in verified.get(cid, ()) for cid in p.claim_ids)]


def reconcile_coverage(state, reviews, errors):
    """Preserve the historical failure and retire only a proven coverage gap."""
    if not reviews or not reviews[-1].get("passed") or not reviews[-1].get("task_coverage"):
        return errors, state.get("supervisor_status")
    review = reviews[-1]
    resolved = {item["task_id"] for item in review["task_coverage"]}
    failed = [e for e in errors if e["code"] == "researcher_failed"]
    # Pre-link checkpoints cannot attribute a subset of anonymous errors.
    cleared = [e for e in failed if e.get("task_id") in resolved
               or ("task_id" not in e and len(failed) == len(resolved))]
    remaining = [e for e in errors if e not in cleared]
    if cleared:
        review["resolved_research_errors"] = cleared
    status = state.get("supervisor_status")
    if cleared and status == "partial" and not any(e["node"] != "final_report_generation" for e in remaining):
        status = "completed"
    return remaining, status
