"""Local, immutable projection of the user's accepted research scope.

Generated prose can organize a scope, but it cannot add an object, direction or
required page. This module is shared by delegation and independent Workers.
"""

from copy import deepcopy
import hashlib
import re

from deep_research.research_requirements import extract_urls, normalized_url


def direction_id(text):
    return "direction-" + hashlib.sha256(text.encode()).hexdigest()[:16]


def required_pages(texts):
    pages = []
    for text in texts:
        for block in re.split(r"\n|[。；;]", text):
            if re.search(r"必读|必须(?:阅读|查阅|核对)|请(?:阅读|查阅|核对)|\b(?:must (?:read|consult)|required (?:page|source)|read this)\b", block, re.I):
                pages.extend(extract_urls(block))
    return list(dict.fromkeys(key for url in pages if (key := normalized_url(url))))


def scope_snapshot(proposal, texts):
    fixed = proposal.confirmed_scope
    objects = [obj.model_dump() for obj in fixed.objects]
    selected = {obj["id"] for obj in objects}
    excluded_objects = [candidate.name for obj in proposal.objects
                        for candidate in obj.candidates if candidate.id not in selected]
    directions = []
    for text in dict.fromkeys([*fixed.directions, *fixed.custom_directions]):
        # Keep the accepted direction intact. Splitting on punctuation turns a
        # natural-language requirement into unrelated mandatory dimensions and
        # makes every fragment look applicable to every object.
        dimensions = [text.strip()]
        named_objects = [
            obj["id"] for obj in objects
            if _contains(text, obj["name"])
        ]
        applicable = named_objects or [obj["id"] for obj in objects]
        directions.append({"id": direction_id(text), "text": text,
                           "object_ids": applicable, "dimensions": dimensions,
                           "object_dimensions": {object_id: dimensions for object_id in applicable}})
    return {"version": 1, "research_id": proposal.research_id, "turn_id": fixed.turn_id,
            "objects": objects, "directions": directions, "excluded": list(fixed.excluded),
            "excluded_objects": list(dict.fromkeys(excluded_objects)),
            "locator_pages": list(dict.fromkeys(url for obj in objects for url in obj["urls"])),
            "required_pages": required_pages(texts)}


def _valid_scope(scope, state):
    if (not isinstance(scope, dict) or type(scope.get("version")) is not int or scope["version"] != 1
            or not isinstance(scope.get("research_id"), str) or not scope["research_id"]):
        return False
    owner = state.get("active_research_id") or state.get("research_id")
    if owner and scope["research_id"] != owner:
        return False
    def strings(values, *, nonempty=False):
        return (isinstance(values, list) and (bool(values) or not nonempty)
                and all(isinstance(value, str) and value.strip() for value in values)
                and len(set(values)) == len(values))
    objects, directions = scope.get("objects"), scope.get("directions")
    if not isinstance(objects, list) or not isinstance(directions, list) or not directions:
        return False
    if any(not isinstance(obj, dict) or not isinstance(obj.get("id"), str) or not obj["id"]
           or not isinstance(obj.get("name"), str) or not obj["name"].strip()
           or not strings(obj.get("urls")) or any(not normalized_url(url) for url in obj["urls"])
           for obj in objects):
        return False
    object_ids = {obj["id"] for obj in objects}
    if len(object_ids) != len(objects):
        return False
    if any(not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"]
           or not isinstance(row.get("text"), str) or not row["text"].strip()
           or not strings(row.get("object_ids")) or not set(row["object_ids"]) <= object_ids
           or not strings(row.get("dimensions"), nonempty=True)
           or ("object_dimensions" in row and (
               not isinstance(row["object_dimensions"], dict)
               or set(row["object_dimensions"]) - set(row["object_ids"])
               or any(object_id not in object_ids or not strings(values, nonempty=True)
                      for object_id, values in row["object_dimensions"].items())))
           for row in directions):
        return False
    if len({row["id"] for row in directions}) != len(directions):
        return False
    if any(not strings(scope.get(key)) for key in ("excluded", "excluded_objects", "locator_pages", "required_pages")):
        return False
    return all(normalized_url(url) for key in ("locator_pages", "required_pages") for url in scope[key])


def scope_for(state):
    constraints = state.get("research_constraints") or {}
    if "accepted_scope" in constraints:
        scope = constraints["accepted_scope"]
        if not _valid_scope(scope, state):
            return {"version": "unavailable"}
        return deepcopy(scope)
    raw = state.get("scoping")
    if not isinstance(raw, dict) or not raw.get("confirmed_scope"):
        return None
    # Pre-confirmation/direct graph callers may carry only legacy direction
    # hints. They retain their original requirements, not a fabricated snapshot.
    if "version" not in raw:
        return None
    from deep_research.scoping_contract import Proposal
    try:
        proposal = Proposal.model_validate(raw)
    except ValueError:
        return {"version": "unavailable"}
    snapshot = scope_snapshot(proposal, [state.get("user_requirements", "")])
    return snapshot if _valid_scope(snapshot, state) else {"version": "unavailable"}


def _contains(text, term):
    if not term:
        return False
    if re.fullmatch(r"[\w .-]+", term, re.ASCII):
        return bool(re.search(r"(?<![A-Za-z0-9_])" + re.escape(term) + r"(?![A-Za-z0-9_])", text, re.I))
    return term.casefold() in text.casefold()


def safe_scope_text(text, scope):
    """Keep whole clauses; ambiguous excluded clauses cannot become instructions."""
    if not scope or scope.get("version") != 1:
        return text
    excluded = [*scope.get("excluded_objects", []), *scope.get("excluded", [])]
    kept = []
    for clause in re.split(r"[。；;\n]", text):
        clause = clause.strip()
        if clause and not any(_contains(clause, term) for term in excluded):
            kept.append(clause)
    return "；".join(kept)


def scope_context(scope):
    if not scope or scope.get("version") != 1:
        return ""
    return ("已受理范围是唯一可执行目标；定位页仅用于避免认错对象。"
            "排除项仅作简短身份边界，不调查其安装、命令或其他独立功能。\n"
            + "研究对象：" + "、".join(obj["name"] for obj in scope["objects"])
            + "\n研究方向：" + "、".join(row["text"] for row in scope["directions"])
            + "\n明确排除：" + ("、".join(scope["excluded"]) or "无"))


def query_within_scope(state, query):
    scope = scope_for(state)
    if scope is None:
        return True
    if scope.get("version") != 1 or not isinstance(query, str):
        return False
    return not any(_contains(query, term) for term in
                   [*scope.get("excluded_objects", []), *scope.get("excluded", [])])


def validate_scope_call(state, call):
    """Return a safe executable call, or no permission. Legacy scope stays intact."""
    scope = scope_for(state)
    if scope is None:
        return deepcopy(call)
    if scope.get("version") != 1:
        return None
    args = call.get("args")
    if not isinstance(args, dict) or not isinstance(args.get("research_topic"), str):
        return None
    directions = {row["id"]: row for row in scope["directions"]}
    ids = args.get("direction_ids") or list(directions)
    if not isinstance(ids, list) or not ids or any(item not in directions for item in ids):
        return None
    objects = {obj["id"]: obj for obj in scope["objects"]}
    requested = args.get("object_ids") or list(dict.fromkeys(
        obj for key in ids for obj in directions[key].get("object_ids", [])))
    if not isinstance(requested, list) or any(obj not in objects for obj in requested):
        return None
    topic = safe_scope_text(args["research_topic"], scope)
    if not topic:
        return None
    # A topic with no accepted object identity is rebuilt from the selected
    # requirements. A legal direction ID is never an identity alias.
    if objects and not any(_contains(topic, obj["name"]) for obj in objects.values()):
        topic = "核对 " + "、".join(objects[key]["name"] for key in requested)
        topic += " 的已确认方向：" + "；".join(directions[key]["text"] for key in ids)
    permitted = {dimension for key in ids for dimension in directions[key].get("dimensions", [])}
    dimensions = args.get("dimensions") or sorted(permitted)
    if not isinstance(dimensions, list) or any(item not in permitted for item in dimensions):
        return None
    result = deepcopy(call)
    result["args"].update(research_topic=topic, direction_ids=list(dict.fromkeys(ids)),
                          object_ids=list(dict.fromkeys(requested)), dimensions=dimensions)
    if question := args.get("clarification_question"):
        result["args"]["clarification_question"] = safe_scope_text(question, scope) or None
    if gap := args.get("evidence_gap"):
        result["args"]["evidence_gap"] = safe_scope_text(gap, scope) or None
    return result
