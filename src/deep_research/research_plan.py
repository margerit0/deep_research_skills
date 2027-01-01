"""Build a task once at admission; subsequent readers verify the same plan."""

from copy import deepcopy

from deep_research.research_questions import sha256, scope_digest


PLAN_VERSION = 1


def bind_question_call(state, call, scope, *, diagnostics=None):
    from deep_research.accepted_research_scope import _contains, _matching_directions, _named_objects, excluded_terms
    args = call.get("args")
    if (not isinstance(args, dict) or not isinstance(args.get("research_topic"), str)
            or not args["research_topic"].strip()):
        return None
    rows = {row["id"]: row for row in scope["questions"]}
    ids = args.get("question_ids") or args.get("direction_ids") or _matching_directions(args, scope)
    if (not isinstance(ids, list) or not ids or any(not isinstance(key, str) or key not in rows for key in ids)
            or (args.get("question_ids") and args.get("direction_ids")
                and set(args["question_ids"]) != set(args["direction_ids"]))):
        return None
    object_ids = args.get("object_ids") or sorted({identity for key in ids for identity in rows[key]["object_ids"]})
    applicable = {identity for key in ids for identity in rows[key]["object_ids"]}
    if not isinstance(object_ids, list) or not set(object_ids) <= applicable:
        return None
    objective = args["research_topic"].strip()
    modern = scope.get("question_policy_version") == 2
    if (not modern and set(_named_objects(objective, scope["objects"])) - set(object_ids)
            or any(_contains(objective, term) for term in excluded_terms(scope))):
        return None
    dimensions = args.get("dimensions") or [rows[key]["text"] for key in ids]
    dimension_table = {identity: value for row in scope["directions"] if row["id"] in ids
                       for identity, value in row["dimension_ids"].items()}
    if (not isinstance(dimensions, list) or any(not isinstance(text, str) or not text.strip() for text in dimensions)
            or any(key not in dimension_table for key in args.get("dimension_ids", []))
            or any(any(_contains(text, term) for term in excluded_terms(scope)) for text in dimensions)):
        return None
    result = deepcopy(call)
    result["args"].update(research_topic=objective, question_ids=sorted(set(ids)),
                          direction_ids=sorted(set(ids)), object_ids=sorted(set(object_ids)), dimensions=dimensions)
    if modern:
        from deep_research.research_objectives import normalize_objectives
        normalized, reason = normalize_objectives(result["args"], scope)
        if reason:
            if diagnostics is not None:
                diagnostics["reason"] = reason
            return None
        result["args"] = normalized["args"]
        result["_objective_binding"] = normalized
    return result


def _bindings(scope, args):
    if not scope or scope.get("schema_revision") != 3:
        return []
    ids, objects = set(args.get("question_ids", [])), set(args.get("object_ids", []))
    return [{"question_id": row["id"], "object_ids": sorted(objects & set(row["object_ids"])),
             "conditions": [{"text": item["text"], "object_ids": sorted(
                 objects & set(item["object_ids"] or row["object_ids"]))}
                            for item in row["conditions"] if not item["object_ids"] or objects & set(item["object_ids"])]}
            for row in sorted(scope["questions"], key=lambda row: row["id"]) if row["id"] in ids]


def _source_constraints(state, scope):
    from deep_research.research_requirements import constraints_for
    constraints = constraints_for(state)
    allowed = constraints.get("allowed_source_urls")
    return {"allowed_source_urls": sorted(allowed) if allowed is not None else None,
            "required_pages": sorted(scope.get("required_pages", [])) if scope else [],
            "excluded": sorted(scope.get("excluded", [])) if scope else [],
            "source_rules": sorted(scope.get("source_rules", [])) if scope else []}


def _scope_sha(scope):
    return scope_digest(scope) if scope and scope.get("schema_revision") == 3 else sha256(scope)


def build_plan(state, original, *, diagnostics=None):
    """The single construction boundary for normal, fallback, and repaired calls."""
    from deep_research.accepted_research_scope import scope_for, validate_scope_call
    call = validate_scope_call(state, original, diagnostics=diagnostics)
    if call is None:
        return None, None
    scope, args = scope_for(state), call["args"]
    # Optional defaults and display spellings are not independent work.
    delegation = {key: value for key, value in args.items() if key != "coverage" and value not in (None, [], "")}
    for key in ("question_ids", "direction_ids", "object_ids", "dimensions", "dimension_ids"):
        if key in delegation:
            delegation[key] = sorted(set(delegation[key]))
    modern = bool(scope and scope.get("question_policy_version") == 2)
    plan = {"version": 2 if modern else PLAN_VERSION, "research_id": state.get("research_id") or state.get("active_research_id") or "",
            "admission_iteration": state.get("research_iterations", 1),
            "confirmation_turn_id": scope.get("turn_id") if scope else state.get("turn_id"),
            "scope_sha256": _scope_sha(scope), "objective": args["research_topic"],
            "question_ids": sorted(args.get("question_ids", [])), "bindings": _bindings(scope, args),
            "source_constraints": _source_constraints(state, scope), "delegation": delegation}
    if modern:
        binding = call.pop("_objective_binding")
        plan.update(target_bindings=binding["bindings"], context_object_ids=binding["context_object_ids"],
                    source_instruction_removed=binding["source_instruction_removed"])
    plan["plan_sha256"] = sha256(plan)
    call["_execution_plan"] = deepcopy(plan)
    return call, plan


def verify_plan(state, plan, call=None):
    """Only integrity and eligibility references; never regenerate the objective."""
    from deep_research.accepted_research_scope import scope_for, _contains, _named_objects, excluded_terms
    if not isinstance(plan, dict) or type(plan.get("version")) is not int or plan["version"] not in {PLAN_VERSION, 2}:
        return "task_plan_version_unavailable"
    payload = {key: value for key, value in plan.items() if key != "plan_sha256"}
    if plan.get("plan_sha256") != sha256(payload):
        return "task_plan_integrity_changed"
    scope = scope_for(state)
    owner = state.get("research_id") or state.get("active_research_id") or ""
    if plan.get("research_id") != owner or (scope and scope.get("version") != 1):
        return "task_plan_scope_changed"
    if plan.get("scope_sha256") != _scope_sha(scope):
        return "task_plan_scope_changed"
    if scope and plan.get("confirmation_turn_id") != scope.get("turn_id"):
        return "task_plan_confirmation_changed"
    args = plan.get("delegation")
    if (not isinstance(args, dict) or args.get("research_topic") != plan.get("objective")
            or not isinstance(plan.get("objective"), str) or not plan["objective"].strip()):
        return "task_plan_integrity_changed"
    for key in ("question_ids", "direction_ids", "object_ids", "dimensions", "dimension_ids"):
        values = args.get(key, [])
        if not isinstance(values, list) or any(not isinstance(value, str) or not value.strip() for value in values):
            return "task_plan_integrity_changed"
    if scope and scope.get("schema_revision") == 3:
        question_ids = plan.get("question_ids")
        if not isinstance(question_ids, list) or any(not isinstance(key, str) for key in question_ids):
            return "task_plan_integrity_changed"
        ids = set(question_ids)
        applicable = {identity for row in scope["questions"] if row["id"] in ids for identity in row["object_ids"]}
        if (not ids or not ids <= {row["id"] for row in scope["questions"]}
                or ids != set(args.get("question_ids", []))
                or not set(args.get("object_ids", [])) <= applicable
                or plan.get("bindings") != _bindings(scope, args)
                or (plan["version"] == 1 and set(_named_objects(plan["objective"], scope["objects"])) - set(args.get("object_ids", [])))
                or any(_contains(plan["objective"], term) for term in excluded_terms(scope))):
            return "task_plan_scope_changed"
        if plan["version"] == 2:
            from deep_research.research_objectives import normalize_objectives
            normalized, reason = normalize_objectives(args, scope)
            if (scope.get("question_policy_version") != 2 or reason or normalized["args"] != args
                    or plan.get("target_bindings") != normalized["bindings"]
                    or plan.get("context_object_ids") != normalized["context_object_ids"]):
                return "task_plan_scope_changed"
    if plan.get("source_constraints") != _source_constraints(state, scope):
        return "task_plan_permission_changed"
    if call is not None:
        current = {key: value for key, value in call.get("args", {}).items()
                   if key != "coverage" and value not in (None, [], "")}
        for key in ("question_ids", "direction_ids", "object_ids", "dimensions", "dimension_ids"):
            if key in current:
                current[key] = sorted(set(current[key]))
        if current != args:
            return "task_plan_input_changed"
    return None


def work_signature(plan):
    """Only demonstrably equal evidence work is reused, never an entire direction."""
    return sha256({"scope_sha256": plan["scope_sha256"], "question_ids": sorted(plan["question_ids"]),
                   "bindings": plan["bindings"], "source_constraints": plan["source_constraints"],
                   "direction_ids": sorted(plan["delegation"].get("direction_ids", [])),
                   "object_ids": sorted(plan["delegation"].get("object_ids", [])),
                   "objective": " ".join(plan["objective"].casefold().split()),
                   **{key: plan["delegation"].get(key) for key in (
                       "evidence_gap", "gap_id", "evidence_role", "clarification_question")}})
