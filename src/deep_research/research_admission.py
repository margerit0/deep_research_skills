"""Check the same open evidence gap at delegation and the final search send."""

from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
import hashlib

from deep_research.research_requirements import allowed_sources, constraints_for, extract_urls, normalized_url


_live = ContextVar("research_admission_receipts", default=None)


class QueryNotAdmitted(ValueError):
    def __init__(self):
        super().__init__("query_gap_no_longer_open")


@contextmanager
def observe_research(tasks, state, task_id=None):
    token = _live.set({"tasks": tasks, "state": state, "task_id": task_id})
    try:
        yield
    finally:
        _live.reset(token)


def live_research_state(state):
    from deep_research.source_evidence import merge_source_evidence
    from deep_research.workflow_contract import merge_sources
    current = deepcopy(state)
    reader = _live.get()
    if reader is None:
        return current
    tasks = reader["tasks"]
    parent = reader["state"]
    if not current.get("research_coverage"):
        current["research_coverage"] = deepcopy(parent.get("research_coverage") or {})
    if not current.get("coverage_requirements") and parent.get("coverage_requirements") is not None:
        current["coverage_requirements"] = deepcopy(parent["coverage_requirements"])
    # Failure to read the authoritative store cannot authorize another query.
    try:
        records = tasks.records() if tasks else list(parent.get("task_records", []))
    except (OSError, ValueError):
        current["_admission_unavailable"] = True
        return current
    sources = [*current.get("sources", []), *parent.get("sources", [])]
    evidence = [*current.get("source_evidence", []), *parent.get("source_evidence", [])]
    owner = tasks.scope[1] if tasks else parent.get("research_id") or parent.get("active_research_id")
    observations = list((current.get("research_coverage") or {}).get("observations", []))
    for record in records:
        result = record.get("result", {})
        sources.extend(result.get("sources", []))
        evidence.extend({**item, "research_id": item.get("research_id", owner)}
                        for item in result.get("source_evidence", []))
        coverage = result.get("budget_context", {}).get("research_coverage") or {}
        if coverage.get("version") == 1 and coverage.get("details_version") == 1:
            observations.extend(coverage.get("observations", []))
    sources = allowed_sources(merge_sources(sources), constraints_for(state))
    current.update(research_id=owner, task_records=records, sources=sources,
                   source_evidence=merge_source_evidence(evidence, sources=sources))
    current["research_coverage"] = {**(current.get("research_coverage") or {}), "observations": observations}
    return current


def _coverage_from_current(current):
    from deep_research.research_budget import validate_coverage
    if current.get("_admission_unavailable"):
        return {"complete": False, "directions": [], "required_pages_missing": [], "unavailable": True}
    return validate_coverage(current, [])


def current_coverage(state):
    return _coverage_from_current(live_research_state(state))


def accepted_reply_permission(state, *, records=None):
    """Only an actual accepted task answer can supply a new reply gap."""
    reader = _live.get()
    if reader is None:
        return None
    tasks, task_id = reader["tasks"], reader["task_id"]
    from deep_research.research_tasks import RESUME_TASK, USE_MATERIAL
    if (not tasks or not task_id or tasks.answer_id != task_id or not isinstance(tasks.answer, str)
            or not tasks.answer.strip() or tasks.answer in {RESUME_TASK, USE_MATERIAL}):
        return None
    if records is None:
        records = tasks.records()
    record = next((row for row in records if row["task_id"] == task_id), None)
    if record is None or record.get("result", {}).get("recovery"):
        return None
    result = record.get("result", {})
    question = result.get("clarification_question")
    if not question and result.get("continuation"):
        question = "原任务已登记的待答范围"
    if not question:
        return None
    return {"version": 1, "gap_id": "task-reply:" + task_id + ":" + tasks.turn_id,
            "kind": "task_reply", "task_id": task_id, "accepted_turn_id": tasks.turn_id,
            "question_sha256": hashlib.sha256(question.encode()).hexdigest(),
            "reason": "本任务已收到澄清回答，尚需核对其限定范围：" + question[:800]}


def _gap_from_current(state, coverage, call=None):
    from deep_research.research_budget import confirmed_directions
    if coverage.get("unavailable"):
        return None
    if reply := accepted_reply_permission(state, records=state.get("task_records", [])):
        return reply
    args = (call or {}).get("args", {})
    context = state.get("budget_context") or {}
    candidate = context.get("gap_permission") or {}
    gap_id = args.get("gap_id") or candidate.get("gap_id")
    reason = args.get("evidence_gap") or context.get("evidence_gap")
    selected = set(args.get("direction_ids") or context.get("direction_ids") or
                   [row["id"] for row in confirmed_directions(state)])
    objects = set(args.get("object_ids") or context.get("object_ids") or [])
    for direction in coverage.get("directions", []):
        if direction.get("id") not in selected:
            continue
        for gap in direction.get("active_gaps", []):
            matched = gap.get("gap_id") == gap_id if gap_id else isinstance(reason, str) and reason == gap.get("reason")
            if matched:
                if not gap.get("gap_id") or gap.get("kind") not in {"condition", "conflict", "required_page"}:
                    continue
                if objects and gap.get("object_id") and gap["object_id"] not in objects:
                    continue
                return {"version": 1, "direction_id": direction["id"], **gap}
    # An exact, explicitly required page remains a concrete gap while its
    # complete body is missing. Locator pages never enter this list.
    urls = {normalized_url(url) for url in extract_urls(reason or "")}
    for url in coverage.get("required_pages_missing", []):
        if (gap_id == "required-page:" + url if gap_id else normalized_url(url) in urls):
            return {"version": 1, "gap_id": "required-page:" + url, "kind": "required_page",
                    "reason": "必读页面尚未取得完整正文：" + url, "url": url}
    return None


def admitted_gap(state, call=None):
    current = live_research_state(state)
    return _gap_from_current(current, _coverage_from_current(current), call)


def bind_local_gap(state, call):
    """Bind a local reference only to one valid gap in the current decision."""
    args = call.get("args", {})
    reference = args.get("gap_ref")
    if not reference:
        return call, None
    coverage = state.get("research_coverage") or {}
    current_decisions = set(state.get("_current_coverage_decision_ids", []))
    ids = set(args.get("question_ids") or args.get("direction_ids") or [])
    objects = set(args.get("object_ids") or [])
    matches = [row for row in coverage.get("gap_bindings", []) if row.get("local_ref") == reference
               and row.get("question_id") in ids and (not objects or row.get("object_id") in objects)
               and set(row.get("decision_ids", [])) & current_decisions]
    if len(matches) != 1 or args.get("gap_id") and args["gap_id"] != matches[0]["gap_id"]:
        return None, "gap_reference_not_verified"
    result = deepcopy(call)
    result["args"].pop("gap_ref", None)
    result["args"]["gap_id"] = matches[0]["gap_id"]
    return result, None


def search_allowed(state):
    from deep_research.research_budget import has_query_reservation, known_source_count, policy_for, remaining_queries
    policy = policy_for(state)
    if not policy:
        return True
    if remaining_queries(state) == 0 and not has_query_reservation():
        return False
    current = live_research_state(state)
    coverage = _coverage_from_current(current)
    if coverage.get("unavailable"):
        return False
    if _gap_from_current(current, coverage):
        return True
    context = state.get("budget_context") or {}
    if coverage.get("complete") or context.get("coverage_complete"):
        return False
    from deep_research.accepted_research_scope import scope_for
    accepted = scope_for(current)
    if accepted and accepted.get("schema_revision") == 3:
        selected = set(context.get("direction_ids") or context.get("question_ids") or [])
        confirmed = {row["id"] for row in coverage.get("directions", []) if row.get("confirmed") is True}
        if selected and selected <= confirmed:
            return False
        initial = context.get("initial_discovery", state.get("research_iterations", 0) <= 1)
        if not initial:
            return False
    return known_source_count(current) < policy["source_target"]
