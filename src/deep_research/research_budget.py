"""Per-researcher limits. Search discovery and page consumption are distinct."""

import re
import hashlib
import os
from copy import deepcopy
from contextlib import contextmanager
from contextvars import ContextVar
from urllib.parse import urlsplit

from deep_research.research_requirements import extract_urls, normalized_url

MAX_QUERIES = 15
STAGES = ((15, "初查"), (22, "深入研究"), (25, "查漏核验"))
MAX_SOURCES = STAGES[-1][0]
_selection = ContextVar("research_page_selection", default=None)
_page_requirements = ContextVar("research_page_requirements", default="")
_query_execution = ContextVar("research_query_execution", default=None)
_source_inventory = ContextVar("research_source_inventory", default=None)

POLICY_VERSION = 1
PROFILES = {
    "quick": {"label": "快速", "query_limit": 12, "summary_limit": 10, "supervisor_limit": 3,
              "first_delegations": 2, "stage_query_limits": [8, 2, 2], "source_target": 20,
              "supervisor_context_chars": 8000, "writing_context_chars": 12000},
    "standard": {"label": "标准", "query_limit": 24, "summary_limit": 24, "supervisor_limit": 4,
                 "first_delegations": 3, "stage_query_limits": [16, 4, 4], "source_target": 45,
                 "supervisor_context_chars": 12000, "writing_context_chars": 24000},
    "deep": {"label": "深度", "query_limit": 40, "summary_limit": 50, "supervisor_limit": 6,
             "first_delegations": 3, "stage_query_limits": [26, 7, 7], "source_target": 80,
             "supervisor_context_chars": 20000, "writing_context_chars": 40000},
}


def budget_enabled():
    return os.getenv("ATLAS_RESEARCH_BUDGET", "1") == "1"


def profile_snapshot(profile):
    if profile not in PROFILES:
        raise ValueError("research_budget_profile_unknown")
    return {"version": POLICY_VERSION, "profile": profile, **deepcopy(PROFILES[profile])}


def budget_catalog():
    if not budget_enabled():
        return {}
    return {"research_budget_policy_version": POLICY_VERSION,
            "default_research_budget_profile": "standard",
            "research_budget_profiles": [
                {"id": name, **{k: v for k, v in profile_snapshot(name).items() if k != "profile"}}
                for name in PROFILES
            ]}


def policy_for(state=None):
    from deep_research.run_configuration import active_research_budget
    policy = ((state or {}).get("effective_config") or {}).get("research_budget")
    return policy if policy is not None else active_research_budget()


def shared_snapshot(state=None):
    if not policy_for(state):
        return None
    from deep_research.usage_accounting import budget_snapshot
    return budget_snapshot()


def query_stage(state=None):
    snapshot = shared_snapshot(state)
    return min(2, max(0, int(snapshot.get("stage", 0)))) if snapshot else 0


def remaining_queries(state=None):
    snapshot = shared_snapshot(state)
    if snapshot is None:
        return None
    queries = snapshot.get("queries", {})
    if isinstance(queries, dict):
        policy = policy_for(state)
        stage_limit = sum(policy["stage_query_limits"][:int(snapshot.get("stage", 0)) + 1])
        return max(0, min(queries.get("remaining", 0), stage_limit - queries.get("used", 0) - queries.get("reserved", 0)))
    remaining = snapshot.get("remaining", {})
    value = remaining.get("query", remaining.get("queries"))
    return value if isinstance(value, int) else 0


@contextmanager
def query_operation(reservation, step_key=None):
    execution = {"reservation": reservation, "step_key": step_key, "dispatched": False, "local": False}
    token = _query_execution.set(execution)
    try:
        yield execution
    finally:
        _query_execution.reset(token)


def current_query_identity():
    execution = _query_execution.get()
    if execution is None or not execution["dispatched"]:
        return None
    return execution.get("step_key") or getattr(execution["reservation"], "id", None)


def dispatch_query():
    execution = _query_execution.get()
    if execution is not None and not execution["dispatched"]:
        if execution["reservation"] is not None:
            from deep_research.usage_accounting import mark_dispatched
            mark_dispatched(execution["reservation"])
        execution["dispatched"] = True


def reuse_query_locally():
    execution = _query_execution.get()
    if execution is not None:
        execution["local"] = True
        if execution["reservation"] is not None:
            from deep_research.usage_accounting import release_operation
            release_operation(execution["reservation"])


@contextmanager
def research_source_inventory(tasks):
    """Read committed task evidence without replacing the quota authority."""
    def read():
        import json
        urls = set()
        with tasks.journal.connection() as db:
            for row in db.execute("SELECT result FROM research_tasks WHERE thread_id=? AND research_id=?", tasks.scope):
                result = json.loads(row["result"]) if row["result"] else {}
                for source in result.get("sources", []):
                    if isinstance(source, dict) and (url := normalized_url(source.get("url", ""))):
                        urls.add(url)
        return urls
    token = _source_inventory.set(read if tasks is not None else None)
    try:
        yield
    finally:
        _source_inventory.reset(token)


def known_source_count(state):
    urls = {key for source in state.get("sources", []) if (key := normalized_url(source.get("url", "")))}
    if read := _source_inventory.get():
        urls |= read()
    return max(len(urls), state.get("budget_context", {}).get("source_count", 0))


def explicit_required_pages(state):
    """Object identification links do not create a must-read requirement."""
    from deep_research.research_requirements import constraints_for
    urls = constraints_for(state).get("allowed_source_urls")
    if urls is not None:
        return list(urls)
    text = state.get("user_requirements", "")
    required = []
    for block in re.split(r"\n|[。；;]", text):
        if re.search(r"必读|必须(?:阅读|查阅|核对)|请(?:阅读|查阅|核对)|\b(?:must (?:read|consult)|required (?:page|source)|read this)\b", block, re.I):
            required.extend(extract_urls(block))
    return list(dict.fromkeys(key for url in required if (key := normalized_url(url))))


def confirmed_directions(state):
    existing = state.get("coverage_requirements")
    if existing is not None:
        return deepcopy(existing)
    scoping = state.get("scoping") or {}
    fixed = scoping.get("confirmed_scope") or {}
    directions = [*fixed.get("directions", []), *fixed.get("custom_directions", [])]
    if not directions:
        original = state.get("user_requirements") or state.get("research_brief") or state.get("research_topic", "")
        directions = [original] if original else []
    return [{"id": "direction-" + hashlib.sha256(text.encode()).hexdigest()[:16], "text": text}
            for text in dict.fromkeys(directions)]


def validate_coverage(state, findings):
    """Validate source membership; model self-assessment alone is insufficient."""
    from deep_research.research_requirements import allowed_sources, constraints_for
    requirements = confirmed_directions(state)
    allowed = allowed_sources(state.get("sources", []), constraints_for(state))
    source_urls = {normalized_url(source["url"]) for source in allowed}
    evidence_urls = {normalized_url(item["url"]) for item in state.get("source_evidence", [])
                     if isinstance(item.get("text"), str) and item["text"].strip()
                     and item.get("body_sha256")}
    valid_urls = source_urls & evidence_urls
    by_id = {}
    for item in findings or []:
        if hasattr(item, "model_dump"):
            item = item.model_dump()
        if isinstance(item, dict) and item.get("direction_id") not in by_id:
            by_id[item.get("direction_id")] = item
    result = []
    for requirement in requirements:
        finding = by_id.get(requirement["id"], {})
        raw_urls = finding.get("source_urls", [])
        raw_urls = raw_urls if isinstance(raw_urls, list) else []
        urls = list(dict.fromkeys(key for url in raw_urls if isinstance(url, str)
                                 if (key := normalized_url(url)) in valid_urls))
        invalid = len(urls) != len(set(url for url in raw_urls if isinstance(url, str))) or any(not isinstance(url, str) for url in raw_urls)
        gaps = [str(text)[:1000] for text in finding.get("gaps", [])][:32] if isinstance(finding.get("gaps", []), list) else ["缺口记录无效。"]
        conflicts = [str(text)[:1000] for text in finding.get("conflicts", [])][:32] if isinstance(finding.get("conflicts", []), list) else ["冲突记录无效。"]
        if not urls or invalid:
            gaps.append("该方向尚无可核对的同研究来源依据。")
        result.append({**requirement, "source_urls": urls, "gaps": list(dict.fromkeys(gaps)),
                       "conflicts": conflicts, "confirmed": bool(urls) and not invalid and not gaps and not conflicts})
    missing_pages = sorted(set(explicit_required_pages(state)) - valid_urls)
    return {"version": 1, "directions": result, "required_pages_missing": missing_pages,
            "source_count": len(source_urls),
            "complete": bool(requirements) and all(row["confirmed"] for row in result) and not missing_pages}


def coverage_prompt(state):
    if not policy_for(state):
        return ""
    import json
    current = state.get("research_coverage") or validate_coverage(state, [])
    text = ("\n按已确认方向分配任务，不重复全面介绍同一对象。初查后只核对未确认限定、冲突和必要补查。"
            "必读页面与对象识别链接分开处理，来源目标不是必须花完的额度。证据充分时用 ResearchComplete，"
            "在 coverage 中逐项填写真实方向 ID、已采用 source_urls、gaps 和 conflicts；缺少来源不能自述为完成。\n"
            + json.dumps(current, ensure_ascii=False))
    limit = min(4000, policy_for(state)["supervisor_context_chars"] // 3)
    if len(text) > limit:
        compact = {"complete": current["complete"], "source_count": current["source_count"],
                   "required_pages_missing": current["required_pages_missing"],
                   "directions": [{"id": row["id"], "confirmed": row["confirmed"],
                                   "source_urls": row["source_urls"][:2], "gaps": row["gaps"][:1]}
                                  for row in current["directions"]]}
        text = "\n以下为有界覆盖视图，完整方向和缺口另存；未展示不代表已解决。\n" + json.dumps(compact, ensure_ascii=False)
    return text[:limit]


_IMPORTANT = re.compile(r"限定|条件|除非|仅(?:在|限|能)|不支持|不能|未(?:知|核实|确认)|缺口|冲突|矛盾|反例|例外|限制|however|unless|except|only|not supported|conflict|unknown", re.I)


def bounded_materials(materials, limit, requirements=""):
    """Select deterministic, traceable excerpts without another model call."""
    if sum(len(text) for text in materials) <= limit:
        return list(materials)
    terms = set(re.findall(r"[a-z0-9_.-]{3,}|[\u4e00-\u9fff]{2}", requirements.lower()))
    chunks, seen = [], set()
    for index, body in enumerate(materials):
        # Keep short adjacent sentences together. Large paragraphs are split
        # before ranking so an end-of-page exception can survive the budget.
        parts = re.split(r"(?<=[。！？.!?])\s*|\n(?=\n)", body)
        offset = 0
        for part in parts:
            if not part:
                continue
            for start in range(0, len(part), 1200):
                text = part[start:start + 1200]
                normalized = " ".join(text.split())
                if normalized and normalized not in seen:
                    seen.add(normalized)
                    score = (bool(_IMPORTANT.search(text)), bool(extract_urls(text)),
                             len(terms & set(re.findall(r"[a-z0-9_.-]{3,}|[\u4e00-\u9fff]{2}", text.lower()))))
                    chunks.append((score, index, offset + start, text))
            offset += len(part)
    chunks.sort(key=lambda row: (row[0], -row[2]), reverse=True)
    selected, used = {}, 0
    for _, index, offset, text in chunks:
        label = f"【笔记 {index + 1} 有界摘录；完整材料已保存】\n"
        overhead = len(label) if index not in selected else 2
        room = limit - used - overhead
        if room <= 0:
            continue
        # A label is itself derived input and consumes the same window.
        excerpt = text[:room]
        selected.setdefault(index, []).append((offset, excerpt))
        used += overhead + len(excerpt)
        if used >= limit:
            break
    return [f"【笔记 {index + 1} 有界摘录；完整材料已保存】\n" + "\n\n".join(
                text for _, text in sorted(selected[index])) for index in sorted(selected)]


def bounded_writing_notes(state, notes=None):
    materials = list(notes if notes is not None else state.get("notes", []))
    policy = policy_for(state)
    if not policy:
        return materials
    return bounded_materials(materials, policy["writing_context_chars"], state.get("user_requirements", ""))


def bounded_supervisor_messages(state, *, context_chars=0):
    policy = policy_for(state)
    messages = list(state.get("supervisor_messages", []))
    if not policy:
        return messages
    from langchain_core.messages import AIMessage, ToolMessage
    from deep_research.workflow_contract import message_text
    # Executed arguments can contain the same notes as a tool reply (including
    # a second raw copy in additional_kwargs). Keep the native pairing in this
    # reading view, but leave those arguments in the original execution record.
    history = []
    argument_chars = 0
    for message in messages:
        if isinstance(message, AIMessage):
            calls = [{**call, "args": {}} for call in message.tool_calls]
            invalid = [{**call, "args": "{}", "error": None} for call in message.invalid_tool_calls]
            argument_chars += 2 * (len(calls) + len(invalid))
            message = message.model_copy(update={
                "content": "", "tool_calls": calls, "invalid_tool_calls": invalid,
                "additional_kwargs": {},
            })
        history.append(message)
    derived = [message for message in history if isinstance(message, ToolMessage)]
    # Allocate per tool ID, including an empty bounded reply for a duplicate,
    # to retain native tool-call pairing in every decision.
    limit = max(0, policy["supervisor_context_chars"] - context_chars - argument_chars)
    excerpts = {}
    remaining = limit
    for index, message in enumerate(derived):
        allowance = remaining // (len(derived) - index)
        body = bounded_materials([message_text(message.content)], allowance,
                                 state.get("user_requirements", ""))
        text = "".join(body)
        remaining -= len(text)
        excerpts[id(message)] = message.model_copy(update={"content": text})
    return [excerpts.get(id(message), message) for message in history]


def query_count(state):
    return max(state.get("search_count", 0), len(state.get("successful_searches", {})))


def stage(count):
    return next((entry for entry in STAGES if count < entry[0]), STAGES[-1])


def budget_prompt(state):
    count = len(state.get("sources", []))
    limit, label = stage(count)
    shared = shared_snapshot(state)
    shared_text = (f"\n共享研究处于第 {query_stage(state) + 1} 阶段，当前最多还能发出 {remaining_queries(state)} 次新查询。"
                   "后续核对和必要补查额度在阶段结算之前不可借用。" if shared is not None else "")
    return (
        f"\n当前阶段为{label}，已有 {count}/{MAX_SOURCES} 个来源，本阶段还能采用 {limit-count} 个，"
        f"剩余 {MAX_QUERIES-query_count(state)} 次新查询。优先查询用户指定页面、官方文档和一手资料。"
        "初查覆盖主要维度，深入研究补关键细节，最后核验争议与例外。无需用完额度。"
        + shared_text
    )


def after_tools(state):
    if len(state.get("sources", [])) >= MAX_SOURCES or query_count(state) >= MAX_QUERIES:
        return "compress_research"
    remaining = remaining_queries(state)
    if remaining is not None and remaining <= 0:
        return "compress_research"
    return "llm_call"


@contextmanager
def page_selection(sources, slots, requirements):
    seen = {normalized_url(s["url"]) for s in sources}
    preferred = {normalized_url(url) for url in extract_urls(requirements)}
    token = _selection.set((seen, slots, preferred))
    requirement_token = _page_requirements.set(requirements)
    try:
        yield
    finally:
        _selection.reset(token)
        _page_requirements.reset(requirement_token)


def local_page_excerpt(body):
    """Use one actual contiguous passage when it fits the local evidence view."""
    from deep_research.usage_accounting import active_budget
    if not active_budget():
        return None
    requirements = _page_requirements.get()
    # A complete medium-size page needs no semantic summarization. Long pages
    # are locally narrowed only when a paragraph contains the task's signals.
    if len(body) <= 8000:
        return "以下为实际来源完整原文，无网页摘要模型请求。\n" + body
    terms = set(re.findall(r"[a-z0-9_.-]{3,}|[\u4e00-\u9fff]{2}", requirements.lower()))
    best = None
    for match in re.finditer(r"[^\n]+(?:\n(?!\n)[^\n]+)*", body):
        text = match.group()
        hits = terms & set(re.findall(r"[a-z0-9_.-]{3,}|[\u4e00-\u9fff]{2}", text.lower()))
        if hits and len(text) <= 8000 and (best is None or len(hits) > best[0]):
            best = (len(hits), match.start(), match.end())
    if best:
        _, start, end = best
        # Include adjacent complete paragraphs for conditions and exceptions.
        lo = body.rfind("\n\n", max(0, start - 1200), start)
        hi = body.find("\n\n", end, min(len(body), end + 1200))
        start = max(0, lo + 2) if lo >= 0 else start
        end = hi if hi >= 0 else end
        return (f"以下为实际来源连续原文摘录 [{start}, {end})；其余原文已保存，未展示部分不能据此推断。\n"
                + body[start:end])
    return None


def remaining_pages(maximum):
    current = _selection.get()
    return min(maximum, current[1], 3) if current else maximum


def seen_pages():
    current = _selection.get()
    return current[0] if current else set()


def select_pages(results, query, maximum):
    """Filter before any summarization or evidence writes, only for workers."""
    current = _selection.get()
    if current is None:
        return results
    seen, _, preferred = current
    sites = re.findall(r"(?i)(?<!\S)site:(?:https?://)?([^/\s]+)", query.lower())

    def rank(candidate):
        url, item = candidate
        host = urlsplit(url).hostname
        specified = item.get("retrieval") == "specified_url" or normalized_url(url) in preferred
        targeted = any(host == site or host.endswith("." + site) for site in sites)
        primary = host.startswith(("docs.", "developer.", "support.")) or host.endswith((".gov", ".edu"))
        score = item.get("score")
        return specified, targeted, primary, score if isinstance(score, (int, float)) else 0

    candidates = []
    for url, item in results.items():
        key = normalized_url(url) if isinstance(url, str) else None
        if not key or key in seen:
            continue
        raw = item.get("raw_content")
        snippet = item.get("content")
        if not isinstance(raw, str) or not raw.strip():
            if not isinstance(snippet, str) or not snippet.strip():
                continue
            item = {**item, "raw_content": None}
        title = " ".join(str(item.get("title") or url).splitlines())
        candidates.append((url, {**item, "title": title}))
    selected = {}
    taken = set()
    for url, item in sorted(candidates, key=rank, reverse=True):
        if len(selected) >= remaining_pages(maximum):
            break
        key = normalized_url(url)
        if key not in taken:
            selected[url] = item
            taken.add(key)
    return selected
