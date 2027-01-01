"""带渐进式披露 (progressive disclosure) skills 的研究智能体。

这是本项目保留的唯一单体研究智能体实现：基于 Tavily、同步执行，并额外
提供 ``load_skill`` 工具——模型会在首次搜索前加载领域特定的方法论 skill。
skills 存放在 ``skills/*.md`` 中，由 ``skills_loader`` 在 import 时扫描。

相比直接接入 MCP 服务器的做法，这里用本地 skill 文件承载领域方法论，
避免引入 MCP 的子进程 / 异步开销。
"""

import asyncio
import json
import logging
import hashlib
from contextlib import nullcontext

from typing_extensions import Literal

from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.tools import tool
from langchain_core.runnables import RunnableLambda
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from deep_research.model_config import get_chat_model, get_agent_rate_limiter
from deep_research.compression import batch_id, batches, split_batch
from deep_research.model_transport import (
    COMPRESSION_TOTAL, CompressionRepeatedReasoning, IncompleteModelStream,
    ainvoke_compression, invoke_with_stream_retry, is_compatible_model,
)
from deep_research.run_configuration import selected_model
from deep_research.research_events import emit_research_event
from deep_research.research_budget import (
    MAX_QUERIES, after_tools, budget_prompt, page_selection, policy_for, query_count, query_operation, query_stage, stage,
)
from deep_research.research_tasks import pause_transient_read, save_search_progress
from deep_research.research_requirements import (
    allowed_sources, constraints_for, requirements_context, source_scope,
)
from deep_research.prompts import (
    compress_research_system_prompt,
    research_agent_prompt_with_skills,
)
from deep_research.skills_loader import (
    format_skills_index,
    load_skill,
)
from deep_research.state_research import (
    ResearcherOutputState,
    ResearcherState,
)
from deep_research.utils import (
    InvalidTavilyQuery,
    validate_tavily_query,
    get_today_str,
    tavily_search,
    think_tool,
)
from deep_research.workflow_contract import (
    extract_search_sources, is_research_note, log_node_failure, merge_sources, message_text, research_error,
)
from deep_research.source_evidence import capture_source_evidence, has_compression_fallback, merge_source_evidence
from deep_research.call_retries import retry_read
from deep_research.activity_events import activity_tool
from deep_research.agent_tool_calls import (
    ToolBatch, correction_messages, merge_correction, paired_history, validate_tool_calls, validated_response,
)
from deep_research.tool_decision import ToolDecision
from deep_research.usage_accounting import UsageBudgetExceeded, request_mode

logger = logging.getLogger(__name__)

# ===== 配置 (CONFIGURATION) =====

@tool
def request_user_input(question: str) -> str:
    """Ask the question already authorized by this task's delegation."""
    return question


tools = [tavily_search, think_tool, load_skill]
tools_by_name = {t.name: t for t in tools}

# RESEARCHER / SUMMARIZATION / COMPRESSION 打同一网关,
# 共享一个 AGENT_RPM 预算 (进程级单例), 避免突发请求触发网关 WAF 限流/封禁。
_agent_rate_limiter = get_agent_rate_limiter()

model = get_chat_model("RESEARCHER", rate_limiter=_agent_rate_limiter)
model_with_tools = model.bind_tools(tools)
# 兼容模型由读取层统一管理预算。
compress_model = get_chat_model(
    "COMPRESSION", max_tokens=32000, rate_limiter=_agent_rate_limiter
)
if not is_compatible_model(compress_model):
    compress_model = compress_model.with_retry(stop_after_attempt=3, wait_exponential_jitter=True)

# 只有 tavily_search 的 ToolMessage 进 raw_notes；
# load_skill / think_tool 是过程性的，不该污染最终报告。
RESEARCH_TOOL_WHITELIST = {"tavily_search"}

# ===== 失败防御 =====

# tavily_search 在无命中时返回的 sentinel (见 utils.format_search_output).
_NO_RESULTS_SENTINEL = "No valid search results found"

# 无有效搜索结果 / compress 产出为空时, 用这个明确标记代替"查询策略"空壳报告或空字符串,
# 让失败诚实可见, 而不是伪装成一份完整报告 (见 research_eval #2 空输出 / #9 空壳报告).
_RESEARCH_FAILED_MARKER = (
    "## 研究未完成\n\n"
    "本次研究未获得有效的搜索结果（搜索工具未返回可用来源），无法生成有据可依的研究报告。"
    "这不是一份完整的研究报告。"
)


def _has_real_search_results(messages) -> bool:
    """是否存在至少一条返回了真实结果的 tavily_search 工具消息。

    无任何真实搜索结果时, compress LLM 会编造"应执行的查询策略"式空壳报告;
    因此在调用 compress LLM 之前先判定: 没有真实结果就直接落明确失败标记。
    load_skill / think_tool 的 ToolMessage 不算搜索结果, 按 name 排除。
    """
    for m in messages:
        if not isinstance(m, ToolMessage) or m.name != "tavily_search" or m.status == "error":
            continue
        content = str(m.content)
        if content.strip() and _NO_RESULTS_SENTINEL not in content:
            return True
    return False


# ===== 智能体节点 (AGENT NODES) =====

def _invoke_tool(name, args, constraints):
    """Emit events only around actual invocations, including required Skills."""
    from deep_research.skill_evolution_trace import after_tool, before_tool

    before_tool(name, args)
    query = args.get("query" if name == "tavily_search" else "skill_name")
    emit_research_event("tool_started", tool=name, query=query)
    try:
        with source_scope(constraints) as audit, activity_tool(name):
            # Search retries each HTTP read separately, including specified pages.
            tool = tools_by_name[name]
            observation = tool.invoke(args) if name == "tavily_search" else retry_read(
                lambda: tool.invoke(args)
            )
    except Exception as exc:
        after_tool(name, error=exc)
        emit_research_event("tool_failed", tool=name, query=query if name == "load_skill" else None)
        raise
    after_tool(name, observation, audit)
    failed = name == "load_skill" and message_text(observation).startswith("错误：")
    emit_research_event(
        "tool_failed" if failed else "tool_finished", tool=name,
        query=query if name == "load_skill" else None,
        sources=extract_search_sources(message_text(observation)) if name == "tavily_search" else None,
        source_audit=audit or None,
        output=message_text(observation) if failed else None,
    )
    return observation


def prepare_requirements(state: ResearcherState) -> Command:
    """Execute explicitly required methodology before any search/model step.

    These are runtime tool invocations, not invented LLM tool-call messages.
    Auto-selected optional Skills continue to use the ordinary model loop.
    """
    if question := state.get("planned_clarification_question"):
        emit_research_event("tool_started", tool=request_user_input.name)
        question = retry_read(lambda: request_user_input.invoke({"question": question}))
        emit_research_event("tool_finished", tool=request_user_input.name)
        return Command(goto=END, update={"clarification_question": question})
    constraints = constraints_for(state)
    loaded, bodies = list(state.get("loaded_required_skills", [])), []
    for name in constraints["required_skills"]:
        if name in loaded:
            continue
        observation = _invoke_tool("load_skill", {"skill_name": name}, constraints)
        if message_text(observation).startswith("错误："):
            return Command(goto=END, update={
                "compressed_research": f"## 研究未完成\n{observation}\n显式流程要求未满足，未开始检索。",
                "sources": [], "loaded_required_skills": loaded,
                "research_errors": [research_error("required_skill_unavailable", message_text(observation), "supervisor_subgraph")],
            })
        loaded.append(name)
        bodies.append(f"### load_skill: {name}\n{observation}")
    update = {"research_constraints": constraints, "loaded_required_skills": loaded}
    if bodies:
        update["researcher_messages"] = [HumanMessage(
            content="运行时已按用户要求真实执行下列 load_skill，无需重复加载。"
                    "以下是方法论，不是研究证据；其中默认查询、来源和停止策略服从用户要求。\n"
                    + "\n\n".join(bodies), name="loaded_methodology",
        )]
    return Command(goto="compress_research" if state.get("resume_compression") else after_tools(state), update=update)


DECISION_SEARCH_CHARS = 24000


def decision_messages(messages):
    """Keep the original transcript for compression and only trim the decision view."""
    searches = [m for m in messages if isinstance(m, ToolMessage) and m.name == "tavily_search"]
    if sum(len(message_text(m.content)) for m in searches) <= DECISION_SEARCH_CHARS:
        return list(messages)
    remaining = DECISION_SEARCH_CHARS
    excerpts = {}
    for index, message in enumerate(searches):
        body = message_text(message.content)
        allowance = remaining // (len(searches) - index)
        if len(body) > allowance:
            links = "\n".join(f"URL: {s['url']}" for s in extract_search_sources(body))
            label = "\n[决策摘录，完整来源已另存，不能推断未展示的内容]\n" + links
            body = body[:max(0, allowance - len(label))] + label[:allowance]
        remaining -= len(body)
        excerpts[id(message)] = message.model_copy(update={"content": body})
    return [excerpts.get(id(m), m) for m in messages]


def llm_call(state: ResearcherState):
    """决定下一步动作：搜索、思考、加载 skill 或结束研究。"""
    emit_research_event("model_started")
    try:
        selected = selected_model("RESEARCHER", model_with_tools, tools=tools)
        messages = [
                SystemMessage(
                    content=research_agent_prompt_with_skills.format(
                        date=get_today_str(),
                        skills_index=format_skills_index(),
                    ) + requirements_context(state) + budget_prompt(state)
                    + "\n先核对已有来源是否覆盖子任务。只针对具体证据缺口或相互矛盾的事实继续搜索，"
                    "不换词重复已解决的问题。证据足够时立即结束检索，说明仍无法核实的限制。"
                )
            ]
        messages += paired_history(decision_messages(state["researcher_messages"]))
        history_key = hashlib.sha256(json.dumps([
            {"type": message.type, "content": message_text(message.content),
             "tool_calls": getattr(message, "tool_calls", None), "tool_call_id": getattr(message, "tool_call_id", None)}
            for message in state["researcher_messages"]
        ], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        decision = ToolDecision("RESEARCHER", "investigation", [state.get("budget_task_id"), history_key], messages)
        if not decision.allowed:
            # A known or unknown paid receipt is never a new model decision.
            response = validated_response(AIMessage(content=""), ToolBatch(), stop=True, reason=decision.reason)
        elif decision.response is not None:
            response = decision.response
        else:
            with decision:
                response = AIMessage(content="")
                if decision.batch is None:
                    response = invoke_with_stream_retry(selected, messages)
                    batch = validate_tool_calls(response, tools, semantic=lambda name, args: worker_parameter_problem(state, name, args),
                                                forbidden_tools={"request_user_input"})
                    decision.save_batch(batch)
                else:
                    batch = decision.batch
                corrected, stop = False, False
                authorized = ((state.get("effective_config") or {}).get("report_policy_version") == 2
                              and bool(policy_for(state)) and not state.get("workflow_binding"))
                from deep_research.model_transport import can_limit_tool_correction
                if batch.needs_correction and authorized and can_limit_tool_correction(selected) and decision.claim_correction():
                    corrected = True
                    try:
                        with request_mode("correction"):
                            repaired = invoke_with_stream_retry(selected, correction_messages(messages, batch, role="RESEARCHER"))
                        batch = merge_correction(batch, repaired, tools,
                            semantic=lambda name, args: worker_parameter_problem(state, name, args))
                        stop = batch.needs_correction
                    except Exception as exc:
                        from deep_research.model_transport import tool_correction_failure
                        if not tool_correction_failure(exc):
                            raise
                        from deep_research.agent_tool_calls import record_correction_failure
                        record_correction_failure(batch)
                        stop = True
                elif batch.needs_correction:
                    stop = True
                response = validated_response(response, batch, stop=stop,
                                              reason="tool_decision_unavailable" if stop else None, corrected=corrected)
                decision.save_validated(response, response.response_metadata["atlas_tool_validation"].get("reason"))
        if decision.allowed:
            decision.commit(response)
    except Exception as exc:
        emit_research_event("model_failed")
        pause_transient_read(state, "decision", exc)
        raise
    emit_research_event("model_finished")
    return {"researcher_messages": [response],
            "tool_decision_stopped": response.response_metadata.get("atlas_tool_validation", {}).get("stop") is True}


def worker_parameter_problem(state, name, args):
    """Permissions are local refusals; only malformed parameters ask the model."""
    from deep_research.accepted_research_scope import query_within_scope
    if name == "tavily_search":
        if not query_within_scope(state, args["query"]):
            return "args.query", "scope_not_authorized", "查询越出已确认范围，未执行", False
        try:
            validate_tavily_query(args["query"])
        except InvalidTavilyQuery:
            return "args.query", "query_keywords", "加入具体待核实事实的关键词，保留原有站点限定；不能只有 site:", True
    if name == "load_skill":
        from deep_research.run_configuration import active_skills
        from deep_research.skills_loader import SKILLS_BODY
        selected = active_skills()
        if args["skill_name"] not in (selected if selected is not None else SKILLS_BODY):
            return "args.skill_name", "skill_not_authorized", "该 Skill 不在本次允许集合中，未执行", False
    return None


def _search_key(args):
    """Keep the original receipt keys while comparing effective Tavily arguments."""
    effective = dict(args)
    if isinstance(effective.get("query"), str):
        effective["query"] = effective["query"].strip()
    if effective.get("max_results") == 3:
        del effective["max_results"]
    if effective.get("topic") == "general":
        del effective["topic"]
    return json.dumps(effective, sort_keys=True)


def tool_node(state: ResearcherState):
    """执行上一条 LLM 响应中的所有工具调用。"""
    from deep_research.accepted_research_scope import query_within_scope
    from deep_research.research_admission import QueryNotAdmitted, search_allowed
    latest = state["researcher_messages"][-1]
    validated = validate_tool_calls(latest, tools)
    tool_calls = validated.calls
    search_results = dict(state.get("successful_searches", {}))
    reusable = {_search_key(json.loads(key)): result for key, result in search_results.items()}
    tool_ids = dict(state.get("search_call_ids", {}))

    tool_outputs = []
    evidence = []
    constraints = constraints_for(state)
    confirmed = allowed_sources(merge_sources(state.get("sources", [])), constraints)
    limit, _ = stage(len(confirmed))
    count = query_count(state)
    shared_policy = policy_for(state)
    for tc in tool_calls:
        name = tc["name"]
        if name == request_user_input.name:
            tool_outputs.append(ToolMessage(
                name=name, tool_call_id=tc["id"], status="error",
                content="这个子任务没有新的待答问题。请用本任务的来源继续，证据足够时直接完成。",
            ))
            continue
        if name == "tavily_search" and not set(constraints["required_skills"]).issubset(
            state.get("loaded_required_skills", [])
        ):
            raise ValueError("Required Skills were not loaded before search")
        key = _search_key(tc["args"]) if name == "tavily_search" else None
        step_key = (f"query:{state.get('budget_task_id') or state.get('research_topic', 'standalone')}:{tc['id']}:"
                    + hashlib.sha256(key.encode()).hexdigest()) if key is not None else None
        saved = None
        if key is not None and shared_policy and key not in reusable:
            from deep_research.usage_accounting import saved_operation
            saved = saved_operation("search", step_key)
            if saved and (saved.status != "completed" or not isinstance(saved.result, str)):
                tool_outputs.append(ToolMessage(name=name, tool_call_id=tc["id"], status="error",
                    content="该查询已有已发或未知回执，未重复执行。请按原身份对账。"))
                continue
        if key in reusable:
            observation = reusable[key]
            if shared_policy:
                from deep_research.usage_accounting import record_local
                record_local("search", step_key, outcome="cached")
        elif saved is not None:
            observation = saved.result
        elif key is not None and not query_within_scope(state, tc["args"].get("query", "")):
            tool_outputs.append(ToolMessage(name=name, tool_call_id=tc["id"], status="error",
                content="查询超出已确认对象或方向，未执行新增取证。"))
            continue
        elif key is not None and shared_policy and not search_allowed({**state, "sources": confirmed}):
            tool_outputs.append(ToolMessage(name=name, tool_call_id=tc["id"], status="error",
                content="已有证据达到覆盖检查目标。新增查询必须对应已记录的具体限定、冲突或必读来源缺口；未执行该查询。"))
            continue
        elif key is not None and (count >= MAX_QUERIES or len(confirmed) >= limit):
            tool_outputs.append(ToolMessage(
                name=name, tool_call_id=tc["id"], status="error",
                content="本阶段检索额度已用完，未执行该查询。请核对现有证据和剩余缺口。",
            ))
            continue
        else:
            reservation = None
            if key is not None:
                try:
                    validate_tavily_query(tc["args"].get("query", ""))
                except InvalidTavilyQuery as exc:
                    tool_outputs.append(ToolMessage(content=str(exc), name=name, tool_call_id=tc["id"], status="error"))
                    continue
                if shared_policy:
                    from deep_research.usage_accounting import reserve_operation, settle_operation, release_operation, UsageBudgetExceeded
                    try:
                        reservation = reserve_operation("search", step_key, dimension="query", stage=query_stage(state))
                    except UsageBudgetExceeded:
                        tool_outputs.append(ToolMessage(name=name, tool_call_id=tc["id"], status="error",
                                                       content="共享研究额度暂不可确认，未执行该查询。已保留取得的材料。"))
                        continue
                    if reservation is None:
                        tool_outputs.append(ToolMessage(name=name, tool_call_id=tc["id"], status="error",
                                                       content="共享研究额度缺少可信执行身份，未执行该查询。已保留取得的材料。"))
                        continue
                    if not reservation.allowed:
                        restored = getattr(reservation, "result", None)
                        if reservation.status == "completed" and isinstance(restored, str):
                            tool_outputs.append(ToolMessage(content=restored, name=name, tool_call_id=tc["id"]))
                        else:
                            tool_outputs.append(ToolMessage(name=name, tool_call_id=tc["id"], status="error",
                                content="共享研究额度已用完或该查询已派发待对账，未重复执行。请核对现有证据与缺口。"))
                        continue
            execution = None
            try:
                from deep_research.usage_accounting import operation_scope
                with capture_source_evidence() as captured, query_operation(reservation, step_key,
                    admission=(lambda: search_allowed(state)) if key is not None and shared_policy else None) as execution, (
                    operation_scope("search", step_key, phase="search") if key is not None else nullcontext()
                ):
                    if key is not None:
                        if not shared_policy:
                            count += 1
                        args = dict(tc["args"])
                        if "max_results" in args:
                            args["max_results"] = min(3, max(1, int(args["max_results"])))
                        with page_selection(confirmed, limit - len(confirmed), state.get("user_requirements", "")):
                            observation = _invoke_tool(name, args, constraints)
                    else:
                        observation = _invoke_tool(name, tc["args"], constraints)
            except InvalidTavilyQuery as exc:
                if reservation is not None and not execution["dispatched"]:
                    release_operation(reservation)
                tool_outputs.append(ToolMessage(content=str(exc), name=name, tool_call_id=tc["id"], status="error"))
                continue
            except QueryNotAdmitted:
                if reservation is not None and execution and not execution["dispatched"]:
                    release_operation(reservation)
                tool_outputs.append(ToolMessage(name=name, tool_call_id=tc["id"], status="error",
                    content="派发前核对发现缺口已关闭或范围不再允许，未执行该查询。"))
                continue
            except Exception:
                if reservation is not None:
                    if execution and execution["dispatched"]:
                        count += 1
                        settle_operation(reservation, outcome="failed")
                    else:
                        release_operation(reservation)
                raise
            if reservation is not None:
                if execution["dispatched"]:
                    count += 1
                    settle_operation(reservation, result=observation)
                elif not execution["local"]:
                    release_operation(reservation)
            evidence.extend(captured)
            returned = extract_search_sources(message_text(observation)) if key is not None else []
            if returned:
                reusable[key] = observation
                receipt_key = json.dumps(tc["args"], sort_keys=True)
                search_results[receipt_key] = observation
                tool_ids[receipt_key] = tc["id"]
                confirmed = allowed_sources(merge_sources(confirmed, returned), constraints)
                save_search_progress(confirmed, merge_source_evidence(
                    state.get("source_evidence", []), evidence, sources=confirmed,
                ), dict(search_results), dict(tool_ids), count)
            elif key is not None:
                save_search_progress(confirmed, merge_source_evidence(
                    state.get("source_evidence", []), evidence, sources=confirmed,
                ), dict(search_results), dict(tool_ids), count)
        tool_outputs.append(ToolMessage(content=observation, name=name, tool_call_id=tc["id"]))
    replacement = []
    if validated.needs_correction or latest.invalid_tool_calls:
        replacement = [validated_response(latest, validated, stop=True, reason="tool_decision_unavailable")]
    return {"researcher_messages": [*replacement, *tool_outputs], "sources": confirmed, "successful_searches": search_results,
            "tool_decision_stopped": state.get("tool_decision_stopped", False) or validated.needs_correction,
            "search_count": count,
            "search_call_ids": tool_ids,
            "source_evidence": merge_source_evidence(
                state.get("source_evidence", []), evidence, sources=confirmed)}


def compress_research(state: ResearcherState) -> dict:
    """Standalone synchronous graph entry."""
    return asyncio.run(acompress_research(state))


async def acompress_research(state: ResearcherState) -> dict:
    """将研究发现压缩为一份简明的总结。

    raw_notes 保留 AIMessage 与检索 ToolMessage 供追溯；压缩模型本身只读
    检索正文、用户要求和子任务，不读模型自述或方法论。实际来源正文独立
    传给最终写作。压缩失败时保留搜索材料与错误，任务结果保持未完成。
    """
    researcher_messages = state.get("researcher_messages", [])
    sources = merge_sources(state.get("sources", []), *[
        extract_search_sources(message_text(m.content))
        for m in researcher_messages
        if isinstance(m, ToolMessage) and m.name == "tavily_search"
    ])
    sources = allowed_sources(sources, constraints_for(state))

    # 始终保留原始记录, 无论本次研究成功与否.
    raw_notes = [
        str(m.content)
        for m in researcher_messages
        if isinstance(m, AIMessage)
        or (isinstance(m, ToolMessage) and m.name in RESEARCH_TOOL_WHITELIST)
    ]

    # 防御 1: 没有任何真实搜索结果 → 不让 compress LLM 编造空壳报告.
    if not _has_real_search_results(researcher_messages):
        searches = [m for m in researcher_messages if isinstance(m, ToolMessage) and m.name == "tavily_search"]
        invalid_only = bool(searches) and all(m.status == "error" for m in searches)
        retained = merge_source_evidence(state.get("source_evidence", []), sources=sources)
        errors = list(state.get("research_errors", []))
        fallback_error = research_error("compression_failed", "未取得可压缩的检索回执，已保留确认的原文。", "compress_research")
        raw_available = has_compression_fallback({**state, "sources": sources, "source_evidence": retained,
                                                  "research_errors": [*errors, fallback_error]})
        if raw_available and not any(error["code"] == "compression_failed" for error in errors):
            errors.append(fallback_error)
        return {
            "compressed_research": "## 研究未完成\n\n搜索查询无效，未执行检索。" if invalid_only else _RESEARCH_FAILED_MARKER,
            "raw_notes": ["\n".join(raw_notes)],
            "sources": sources,
            "source_evidence": retained,
            "evidence_missing": not invalid_only and not raw_available,
            **({"research_errors": errors} if errors else {}),
        }

    compression_date = state.get("compression_date") or get_today_str()
    system_message = compress_research_system_prompt.format(date=compression_date) + requirements_context(state)
    unique_results = dict.fromkeys(
        message_text(message.content) for message in researcher_messages
        if isinstance(message, ToolMessage) and message.name in RESEARCH_TOOL_WHITELIST and message.status != "error"
        and _NO_RESULTS_SENTINEL not in message_text(message.content)
    )
    saved = dict(state.get("compression_batches", {}))
    splits = set(state.get("compression_splits", []))
    notes = []
    emit_research_event("compression_started")
    try:
        selected = selected_model("COMPRESSION", compress_model, retry=True)
        compatible = is_compatible_model(selected)

        async def read_batch(messages):
            key = batch_id(messages)
            if key not in saved:
                from deep_research.usage_accounting import operation_scope
                with operation_scope("compression", key, phase="compression"):
                    if compatible:
                        response = await ainvoke_compression(selected, messages)
                    else:
                        response = await asyncio.to_thread(invoke_with_stream_retry, selected, messages, compression=True)
                note = message_text(response.content)
                if not is_research_note(note):
                    raise IncompleteModelStream("Invalid compression note")
                saved[key] = note
            else:
                from deep_research.usage_accounting import record_local
                record_local("compression", [state.get("budget_task_id"), key], outcome="cached")
            return saved[key]

        async with asyncio.timeout(COMPRESSION_TOTAL if compatible else None):
            for messages in batches(system_message, state.get("research_topic", ""), unique_results):
                key = batch_id(messages)
                if key in splits:
                    smaller = split_batch(messages)
                else:
                    try:
                        notes.append(await read_batch(messages))
                        continue
                    except CompressionRepeatedReasoning:
                        smaller = split_batch(messages)
                        if not smaller:
                            raise
                        splits.add(key)
                for part in smaller:
                    notes.append(await read_batch(part))
    except Exception as exc:
        log_node_failure(logger, "compress_research", exc)
        if not state.get("accept_partial"):
            pause_transient_read({
                **state, "compression_batches": saved, "compression_splits": sorted(splits),
                "compression_date": compression_date,
            }, "compression", exc)
        compressed = ""
    else:
        compressed = "\n\n".join(notes)

    errors = list(state.get("research_errors", []))
    if is_research_note(compressed):
        emit_research_event("compression_finished")
    else:
        emit_research_event("compression_failed")
        errors.append(research_error(
            "compression_failed", "研究笔记压缩未完成，已保留取得的检索材料。", "compress_research",
        ))
        compressed = "## 研究未完成\n\n研究笔记压缩未完成。"

    return {
        "compressed_research": compressed,
        "raw_notes": ["\n".join(raw_notes)],
        "sources": sources,
        "source_evidence": merge_source_evidence(state.get("source_evidence", []), sources=sources),
        "research_errors": errors,
    }


# ===== 路由 (ROUTING) =====

def should_continue(state: ResearcherState) -> Literal["tool_node", "compress_research"]:
    """若最后一条消息包含 tool_calls 则继续执行工具，否则进入研究压缩阶段。"""
    last_message = state["researcher_messages"][-1]
    if last_message.tool_calls:
        return "tool_node"
    return "compress_research"


# ===== 图构建 (GRAPH) =====

agent_builder_skills = StateGraph(ResearcherState, output_schema=ResearcherOutputState)
agent_builder_skills.add_node("prepare_requirements", prepare_requirements)
agent_builder_skills.add_node("llm_call", llm_call)
agent_builder_skills.add_node("tool_node", tool_node)
agent_builder_skills.add_node("compress_research", RunnableLambda(compress_research, afunc=acompress_research))

agent_builder_skills.add_edge(START, "prepare_requirements")
agent_builder_skills.add_conditional_edges(
    "llm_call",
    should_continue,
    {
        "tool_node": "tool_node",
        "compress_research": "compress_research",
    },
)
agent_builder_skills.add_conditional_edges("tool_node", after_tools, ["llm_call", "compress_research"])
agent_builder_skills.add_edge("compress_research", END)

researcher_agent_skills = agent_builder_skills.compile()
