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
def query_operation(reservation, step_key=None, *, admission=None):
    execution = {"reservation": reservation, "step_key": step_key, "dispatched": False, "local": False,
                 "admission": admission}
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


def has_query_reservation():
    """The final send may spend its own slot; claiming it reduced remaining to zero."""
    execution = _query_execution.get()
    if execution is None or execution["dispatched"] or execution["local"]:
        return False
    reservation = execution["reservation"]
    return bool(reservation and reservation.allowed and reservation.status == "reserved"
                and reservation.id and reservation.token)


def dispatch_query():
    execution = _query_execution.get()
    if execution is not None and not execution["dispatched"]:
        if execution.get("admission") and not execution["admission"]():
            from deep_research.research_admission import QueryNotAdmitted
            raise QueryNotAdmitted()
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
    from deep_research.accepted_research_scope import scope_for
    accepted = scope_for(state)
    if accepted is not None:
        return list(accepted.get("required_pages", []))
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
    from deep_research.accepted_research_scope import scope_for
    accepted = scope_for(state)
    if accepted is not None and accepted.get("schema_revision") == 3:
        return deepcopy(accepted["directions"])
    existing = state.get("coverage_requirements")
    if existing is not None:
        return deepcopy(existing)
    if accepted is not None:
        return deepcopy(accepted.get("directions", []))
    scoping = state.get("scoping") or {}
    fixed = scoping.get("confirmed_scope") or {}
    directions = [*fixed.get("directions", []), *fixed.get("custom_directions", [])]
    if not directions:
        original = state.get("user_requirements") or state.get("research_brief") or state.get("research_topic", "")
        directions = [original] if original else []
    return [{"id": "direction-" + hashlib.sha256(text.encode()).hexdigest()[:16], "text": text}
            for text in dict.fromkeys(directions)]


def validate_coverage(state, findings):
    """Keep material arrival separate from source-bound semantic judgments."""
    from deep_research.research_coverage import rebuild_coverage
    return rebuild_coverage(state, findings, confirmed_directions(state), explicit_required_pages(state))


def coverage_prompt(state):
    from deep_research.accepted_research_scope import scope_for
    policy = policy_for(state)
    if not policy:
        return ""
    import json
    current = validate_coverage(state, [])
    header = ("\n按已确认对象和必要维度分配任务，不重复全面介绍。材料已取得不等于方向已回答；"
              "pending 只表示待判断，不能当作无来源或新增查询许可。具体未关闭缺口才允许余额内补查。"
              "必读页与对象定位链接分开处理，无需花完来源目标或轮数。"
              "在已有响应的 coverage 中提交真实 direction_id、唯一 decision_id、明确 judgment，"
              "以及每个必要 object_id/dimension 的 support.judgment 和 evidence"
              "（url、body_sha256、原始 start/end、text_sha256）。仅网址、目录或 snippet 不能确认覆盖。"
              "gaps/conflicts 列明具体对象、条件和原因，已有 gap_id 原样引用；"
              "消解须用 after 指向已见决策、resolves 指向原 gap_id 或决策，并提供同对象维度的可核对依据。"
              "全部方向确认且必读页满足、无未决事项时用 ResearchComplete 提前收束。"
              "以下为有界视图，完整身份和历史另存；未展示不代表已解决。\n")
    light = (state.get("effective_config") or {}).get("report_policy_version") == 2
    if light:
        header = ("\n按已确认问题和必要条件判断，资料足够或无实质下一步可收尾。pending 是待判断，不是无来源。"
                  "coverage 的 judgment/support 只引用当前可见材料短标识，程序回查位置；不生成哈希、偏移或逐句证明。"
                  "gaps/conflicts 只列必要缺口，未要求的额外基准不制造限制；category/focus/subject 区分口径和待判断，"
                  "evidence 给 material_id 及实际 role，不返回私有引文。定位页不是必读页，不能自行限定来源。"
                  "已有缺口用 gap_id；本轮提交 id、对象、条件、necessity、材料及角色后可用 gap_ref 关联，先核验再准入，"
                  "文字不授予许可，不另开一轮取编号。object_ids 是调查主对象，同问题的关系背景不增加目标。"
                  "evidence_targets 可逐项声明 question_id、object_id、purpose。\n")
    limit = min(4000, policy["supervisor_context_chars"] // 3)
    payload = {"version": 1, "details_version": 1, "complete": current["complete"],
               "source_count": current["source_count"], "required_pages_missing": [],
               "directions": [], "omitted": False}
    if light:
        from deep_research.research_coverage import visible_materials
        payload["materials"] = [{key: row[key] for key in ("id", "url", "title", "text")}
                                for row in visible_materials(state)]
        accepted = scope_for(state)
        if accepted and accepted.get("schema_revision") == 3:
            for entry, row in zip(payload["materials"], visible_materials(state)):
                entry["question_ids"] = row.get("question_ids", [])

    def render(value):
        return header + json.dumps(value, ensure_ascii=False, separators=(",", ":"))

    for url in current["required_pages_missing"]:
        candidate = {**payload, "required_pages_missing": [*payload["required_pages_missing"], url]}
        if len(render(candidate)) <= limit:
            payload = candidate
        else:
            payload["omitted"] = True
    for row in current["directions"]:
        entry = {"id": row["id"], "status": row["status"], "confirmed": row["confirmed"],
                 "object_ids": row.get("object_ids", []), "dimensions": row.get("dimensions", [row.get("text", "")]),
                 "source_urls": [], "active_gaps": [],
                 "decision_ids": sorted({item["decision_id"] for item in row["judgments"] if item["decision_id"]})}
        if light and row.get("object_dimensions"):
            entry["object_dimensions"] = row["object_dimensions"]
        if light and row.get("dimension_ids"):
            entry["dimension_ids"] = row["dimension_ids"]
        candidate = {**payload, "directions": [*payload["directions"], entry]}
        if len(render(candidate)) > limit:
            entry = {"id": row["id"], "status": row["status"], "confirmed": row["confirmed"],
                     "pending_count": len(row["pending"]), "active_gap_count": len(row["active_gaps"])}
            candidate = {**payload, "directions": [*payload["directions"], entry], "omitted": True}
        if len(render(candidate)) > limit:
            payload["omitted"] = True
            continue
        payload = candidate
        for key, values in (("source_urls", row["source_urls"][:2]), ("active_gaps", row["active_gaps"])):
            if key not in entry:
                continue
            for value in values:
                updated = {**entry, key: [*entry[key], value]}
                candidate = {**payload, "directions": [*payload["directions"][:-1], updated]}
                if len(render(candidate)) <= limit:
                    payload, entry = candidate, updated
                else:
                    payload["omitted"] = True
    return render(payload)


_IMPORTANT = re.compile(r"限定|条件|除非|仅(?:在|限|能)|不支持|不能|未(?:知|核实|确认)|缺口|冲突|矛盾|反例|例外|限制|however|unless|except|only|not supported|conflict|unknown", re.I)


def _material_units(body):
    """Return whole lines or sentences, protecting links and inline/fenced code."""
    # A wrapped limitation belongs to the preceding fact even when that fact
    # already ends with a period or a source URL. Keep the original newline.
    lines, cursor = [], 0
    continuation = re.compile(r"\s*(?:only\b|unless\b|except\b|however\b|and\b|with\b|仅|除非|但|且|并且|条件|限制)", re.I)
    for line in body.splitlines(keepends=True):
        if (lines and continuation.match(line) and lines[-1][1].strip()
                and not re.match(r"\s*(?:`{3,}|~{3,})", lines[-1][1])):
            start, prior = lines[-1]
            lines[-1] = start, prior + line
        else:
            lines.append((cursor, line))
        cursor += len(line)
    offset, fenced, block, block_start = 0, False, [], 0
    for offset, line in lines:
        if re.match(r"\s*(?:`{3,}|~{3,})", line):
            if not fenced:
                block_start = offset
            block.append(line)
            fenced = not fenced
            if not fenced:
                yield block_start, "".join(block).strip()
                block = []
            continue
        if fenced:
            block.append(line)
            continue
        text = line.strip()
        if not text:
            continue
        if len(text) <= 1200:
            yield offset, text
            continue
        protected = [match.span() for match in re.finditer(
            r"`+[^\n]*?`+|\[[^\]\n]*\]\([^)\n]+\)|https?://[^\s<>`]+", line)]
        start = 0
        for match in re.finditer(r"[。！？]+|[.!?]+(?=\s|$)", line):
            if any(lo <= match.start() < hi for lo, hi in protected):
                continue
            end = match.end()
            unit = line[start:end].strip()
            if unit:
                yield offset + start, unit
            start = end
        tail = line[start:].strip()
        if tail:
            yield offset + start, tail
    # An unfinished fenced block is a lead, not a safe clipped code example.


def _material_terms(text):
    return set(re.findall(r"[a-z0-9_.-]{3,}", text.lower())) | set(re.findall(r"(?=([\u4e00-\u9fff]{2}))", text))


def _tasks_for_materials(state, materials):
    from deep_research.source_evidence import task_material_record

    tasks = [task_material_record(task) for task in state.get("task_records", [])]
    if tasks:
        return tasks
    # The unmanaged graph carries compact identities with the original source
    # archive, rather than adding a private task-result field to public output.
    records = state.get("source_evidence", [])
    owner = state.get("active_research_id") or state.get("research_id")
    rebuilt = []
    for note in materials:
        digest = hashlib.sha256(note.encode("utf-8")).hexdigest()
        by_task = {}
        for record in records:
            if record.get("research_id", owner) != owner:
                continue
            for binding in record.get("note_bindings", []):
                if binding.get("note_sha256") != digest or not binding.get("task_id"):
                    continue
                task_id = binding["task_id"]
                task = by_task.setdefault(task_id, {"task_id": task_id, "research_id": owner,
                    "notes": note, "sources": [], "source_evidence": [], "references": []})
                task["references"].append(binding)
                task["source_evidence"].append(record)
                task["sources"].append({"url": record["url"]})
        rebuilt.extend(by_task[key] for key in sorted(by_task))
    return rebuilt


def bounded_materials(materials, limit, requirements="", *, task_records=None, research_id=None):
    """Bind task-local citations, then select whole units within the final string.

    Labels, the retained source table and joining separators use the same
    allowance. Only complete units are selected; repeated prose from another
    task keeps that task's independent citation identity.
    """
    from deep_research.source_evidence import bind_task_references, task_material_record

    materials = [value for value in materials if isinstance(value, str)]
    if limit <= 0:
        return []
    tasks = [task_material_record(task) for task in task_records or []]
    if not tasks and len("\n".join(materials)) <= limit:
        return list(materials)
    terms = _material_terms(requirements)
    bindings = bind_task_references(tasks, research_id=research_id)
    contexts, chunks = [], []
    for index, body in enumerate(materials):
        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
        matches = [task for task in tasks if task.get("notes") == body]
        for task in matches or [None]:
            task_id = task.get("task_id") if task else None
            rows = {row["local_id"]: row for row in bindings if row["task_id"] == task_id and row["note_sha256"] == digest}
            context = {"index": index, "task_id": task_id, "bindings": rows}
            position = len(contexts)
            contexts.append(context)
            seen = set()
            for offset, text in _material_units(body):
                normalized = " ".join(text.split())
                if not normalized or normalized in seen:
                    continue
                seen.add(normalized)
                local_ids = {int(number) for number in re.findall(r"\[(\d+)\]", text)}
                bound = [rows[number] for number in local_ids if number in rows and rows[number]["status"] == "bound"]
                priority = (any(row.get("critical") for row in bound), bool(bound),
                            bool(_IMPORTANT.search(text)), bool(extract_urls(text)),
                            len(terms & _material_terms(text + " " + " ".join(row.get("title", "") for row in bound))))
                chunks.append((priority, position, offset, text, local_ids))
    # Interleave equally important task units. This does not promote counts to
    # coverage or discard late sources based on a fixed page target.
    positions = {}
    ranked = []
    for row in sorted(chunks, key=lambda row: (row[0], -row[2]), reverse=True):
        priority, context, *_ = row
        rank = positions.get((priority, context), 0)
        positions[priority, context] = rank + 1
        ranked.append((priority, -rank, -context, row))
    ranked.sort(key=lambda row: row[:3], reverse=True)

    def render(selected):
        result = []
        for index in sorted(selected):
            context = contexts[index]
            rows = context["bindings"]
            chosen = sorted(selected[index], key=lambda row: row[2])
            tokens = set()
            units = []
            for _, _, _, text, local_ids in chosen:
                if context["task_id"]:
                    def replace(match):
                        number = int(match[1])
                        token = rows.get(number, {}).get("citation_token", f"[{context['task_id']}:{number}]")
                        tokens.add(number)
                        return token
                    text = re.sub(r"\[(\d+)\]", replace, text)
                units.append(text)
            label = (f"【任务 {context['task_id']} 摘录；完整材料已保存，省略单元未展示】\n" if context["task_id"] else
                     f"【笔记 {context['index'] + 1} 摘录；任务引用未绑定，完整材料已保存】\n")
            table = []
            for number in sorted(tokens):
                row = rows.get(number, {})
                token = row.get("citation_token", f"[{context['task_id']}:{number}]")
                if row.get("status") == "bound":
                    table.append(f"{token} {row['url']} sha256={row['body_sha256']} [{row['start']},{row['end']})")
                else:
                    table.append(f"{token} 未绑定：{row.get('reason', 'missing_task_capture')}；仅作线索")
            result.append(label + "\n".join(units) + ("\n引用归属：\n" + "\n".join(table) if table else ""))
        return result

    selected = {}
    for *_, row in ranked:
        _, context, *_ = row
        candidate = {key: list(value) for key, value in selected.items()}
        candidate.setdefault(context, []).append(row)
        if len("\n".join(render(candidate))) <= limit:
            selected = candidate
    return render(selected)


def bounded_writing_notes(state, notes=None):
    materials = list(notes if notes is not None else state.get("notes", []))
    policy = policy_for(state)
    if not policy:
        return materials
    from deep_research.source_evidence import inventory_context

    limit = policy["writing_context_chars"]
    tasks = _tasks_for_materials(state, materials)
    inventory_state = {**state, "task_records": tasks}
    inventory = inventory_context(inventory_state, limit=min(1200, limit // 8)) if state.get("source_evidence") or tasks else ""
    notes = bounded_materials(materials, max(0, limit - len(inventory) - bool(inventory)),
                              state.get("user_requirements", ""), task_records=tasks,
                              research_id=state.get("active_research_id") or state.get("research_id"))
    return [*notes, inventory] if inventory else notes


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
    from deep_research.source_evidence import inventory_context, task_material_record
    tasks = [task_material_record(task) for task in state.get("task_records", [])]
    inventory = inventory_context(state, limit=min(900, limit // 8)) if derived and state.get("source_evidence") else ""
    excerpts = {}
    remaining = max(0, limit - len(inventory) - bool(inventory))
    seen = set()
    for index, message in enumerate(derived):
        allowance = remaining // (len(derived) - index)
        text = message_text(message.content)
        matches = [task for task in tasks if message.tool_call_id in {task.get("tool_call_id"), task.get("task_id")}]
        if len(matches) == 1 and matches[0].get("notes") and matches[0]["notes"] in text:
            text = matches[0]["notes"]
        key = message.tool_call_id, hashlib.sha256(text.encode("utf-8")).hexdigest()
        body = [] if key in seen else bounded_materials([text], allowance,
                state.get("user_requirements", ""), task_records=matches,
                research_id=state.get("active_research_id") or state.get("research_id"))
        seen.add(key)
        text = "".join(body)
        remaining -= len(text)
        if index == 0 and inventory:
            text = inventory + ("\n" + text if text else "")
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
    if state.get("tool_decision_stopped"):
        return "compress_research"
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
