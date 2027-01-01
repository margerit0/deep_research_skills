"""Separate executable evidence targets, relation context and source policy.

This is a deterministic admission boundary, not another model planner. Known
relationship language can retain a confirmed peer as context; ambiguous or
independent investigation of that peer remains unauthorized.
"""

from copy import deepcopy
import re

from deep_research.research_requirements import _SCOPE_MARKER, extract_urls


def without_urls(text):
    for url in extract_urls(text):
        text = text.replace(url, " ")
    return text


def executable_topic(topic, targets=()):
    """Remove separable model source restrictions, preserving trusted user rules."""
    kept, removed = [], False
    for clause in re.split(r"[；;。\n]", topic):
        if not clause.strip():
            continue
        if extract_urls(clause) and re.fullmatch(r"\s*(?:定位(?:链接|线索|页)?|线索|locator|reference)?\s*[:：]?\s*", without_urls(clause), re.I):
            continue
        if _SCOPE_MARKER.search(clause) and extract_urls(clause):
            removed = True
            continue
        if re.search(r"仅(?:能|可)?(?:使用|依据|参考|检索|采用).*?(?:已确认|上述|以下|给定|定位|来源)|"
                     r"(?:only|exclusively).*?(?:confirmed|provided|listed|above|sources)", clause, re.I):
            removed = True
            continue
        kept.append(clause.strip())
    value = "；".join(kept)
    if not value and targets:
        value = "；".join(item["purpose"] for item in targets)
    return value, removed


def text_permission(text, scope, primary, contexts, *, query=False):
    from deep_research.accepted_research_scope import _contains, _named_objects, excluded_terms, object_names
    value = without_urls(text)
    if any(_contains(value, term) for term in excluded_terms(scope)):
        return "excluded_goal"
    # An unchecked question is not a global forbidden word. Only explicit
    # investigation of its full purpose is a detectable unauthorized target.
    for row in scope.get("unselected_questions", []):
        if any(_contains(value, term) for term in (row["text"], row["title"])):
            if not re.search(r"不(?:独立)?研究|不讨论|未选|不展开|not (?:research|investigate)|unselected", value, re.I):
                return "unselected_goal"
    # Scope vocabulary is a permission check, not a recommendation template.
    # Preserve necessary selected conditions and negative/background mentions.
    costs = r"成本|价格|费用|\b(?:cost|price|pricing)\b"
    if (any(re.search(costs, row["text"] + row["title"], re.I) for row in scope.get("unselected_questions", []))
            and not any(re.search(costs, row["text"], re.I) for row in scope["questions"])
            and re.search(costs, value, re.I)
            and not re.search(r"不(?:研究|讨论|展开|比较)|未选|忽略|without|not (?:research|discuss)|unselected", value, re.I)):
        return "unselected_goal"
    named = set(_named_objects(value, scope["objects"]))
    extras = named - set(primary)
    if extras - set(contexts):
        return "object_not_authorized"
    if not extras:
        return None
    # Strip source locators before interpreting natural-language purposes,
    # but keep actual URL policy and safety in the source retrieval layer.
    relation = re.compile(r"集成|接入|调度|编排|调用|配合|协作|兼容|替代|区别|差异|关系|在.+?中|作为.+?工具|"
                          r"\b(?:integrat\w*|connect\w*|orchestrat\w*|invoke\w*|compatib\w*|compar\w*|differences?|versus|vs|with|via|using|inside|in)\b", re.I)
    verbs = r"(?:独立|另外|另行|单独)?(?:研究|调查|核对|查证|评估|测试|分析|比较|对比)|\b(?:research|investigate|inspect|evaluate|test|analy[sz]e|compare)\b"
    for clause in re.split(r"[；;。\n]", value):
        peers = [obj for obj in scope["objects"] if obj["id"] in extras and any(_contains(clause, name) for name in object_names(obj))]
        if not peers:
            continue
        if not relation.search(clause):
            return "independent_context_goal"
        for obj in peers:
            for name in object_names(obj):
                if not name:
                    continue
                # A relation elsewhere in the sentence cannot hide an
                # independent peer property or an additional investigation.
                if re.search(r"(?:" + verbs + r")\s*" + re.escape(name) + r"\s*(?:的|['’]s\b|另一|其他)", clause, re.I):
                    return "independent_context_goal"
                if re.search(re.escape(name) + r"\s*(?:的|['’]s\b)\s*(?:另一|其他|额外)", clause, re.I):
                    return "independent_context_goal"
    return None


def target_bindings(args, scope):
    rows = {row["id"]: row for row in scope["questions"]}
    ids, primary = args["question_ids"], set(args["object_ids"])
    bindings = []
    for identity in ids:
        row = rows[identity]
        targets = primary & set(row["object_ids"])
        if row["object_ids"] and not targets:
            return None
        bindings.append({"question_id": identity, "object_ids": sorted(targets),
                         "context_object_ids": sorted(set(row["object_ids"]) - targets),
                         "conditions": deepcopy([item for item in row["conditions"]
                             if not item["object_ids"] or targets & set(item["object_ids"])])})
    if scope["objects"] and not primary:
        return None
    return bindings


def normalize_objectives(args, scope):
    """Check each question/object intersection instead of granting a union."""
    bindings = target_bindings(args, scope)
    if bindings is None:
        return None, "question_object_mismatch"
    lookup = {item["question_id"]: item for item in bindings}
    targets = args.get("evidence_targets") or []
    if not isinstance(targets, list):
        return None, "evidence_target_invalid"
    for target in targets:
        if not isinstance(target, dict) or target.get("question_id") not in lookup:
            return None, "evidence_target_invalid"
        binding = lookup[target["question_id"]]
        object_id = target.get("object_id")
        if object_id not in binding["object_ids"] and not (object_id is None and not binding["object_ids"]):
            return None, "question_object_mismatch"
        purpose = target.get("purpose")
        if not isinstance(purpose, str) or not purpose.strip():
            return None, "evidence_target_invalid"
        safe, removed = executable_topic(purpose)
        if removed or not safe or text_permission(safe, scope, binding["object_ids"], binding["context_object_ids"]):
            return None, "evidence_target_not_authorized"
    topic, removed = executable_topic(args["research_topic"], targets)
    primary = args["object_ids"]
    contexts = sorted({obj for item in bindings for obj in item["context_object_ids"]})
    if not topic:
        return None, "source_instruction_inseparable"
    if reason := text_permission(topic, scope, primary, contexts):
        return None, reason
    result = deepcopy(args)
    result["research_topic"] = topic
    if targets:
        result["evidence_targets"] = targets
    else:
        result.pop("evidence_targets", None)
    return {"args": result, "bindings": bindings, "context_object_ids": contexts,
            "source_instruction_removed": removed}, None


def query_permission(state, query, scope):
    context = state.get("budget_context") or {}
    plan = context.get("execution_plan")
    if not isinstance(plan, dict) or plan.get("version") != 2:
        return False
    from deep_research.research_plan import verify_plan
    if verify_plan(state, plan):
        return False
    from deep_research.research_requirements import constraints_for, normalized_url
    allowed = constraints_for(state).get("allowed_source_urls")
    if allowed is not None and any(normalized_url(url) not in {normalized_url(item) for item in allowed}
                                   for url in extract_urls(query)):
        return False
    return text_permission(query, scope, plan["delegation"]["object_ids"], plan["context_object_ids"], query=True) is None
