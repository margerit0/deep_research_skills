
"""多智能体监督者 (Multi-Agent Supervisor)——协调多个专业智能体共同完成研究。

本模块实现了一种监督者模式 (Supervisor Pattern)，其中：
1. 一个监督者 (Supervisor) 智能体负责统筹研究活动并分派任务
2. 多个研究员 (Researcher) 智能体独立处理各自的具体子主题
3. 研究结果经汇总与压缩后用于生成最终报告

监督者通过并行执行研究来提升效率，同时为每个研究主题
维护相互隔离的上下文窗口 (context window)。
"""

import asyncio
import logging
import hashlib
import json
from functools import partial
from uuid import uuid4

from typing_extensions import Literal

from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    BaseMessage,
    SystemMessage,
    ToolMessage,
    filter_messages
)
from langchain_core.messages import messages_from_dict
from langgraph.graph import StateGraph, START, END
from langgraph.types import Command
from pydantic import ValidationError

from deep_research.call_retries import retry_read
from deep_research.model_config import get_chat_model
from deep_research.model_transport import ainvoke_with_stream_retry, RESEARCH_READ_ATTEMPTS
from deep_research.run_configuration import selected_model
from deep_research.research_requirements import (
    allowed_sources, constraints_for, requirements_context, resolve_constraints, share_specified_sources,
)
from deep_research.source_evidence import has_compression_fallback, merge_source_evidence
from deep_research.prompts import lead_researcher_prompt
from deep_research.research_events import emit_research_event, researcher_task
from deep_research.research_manager import ManagerDecision, manage_round, manager_enabled, worker_concurrency
from deep_research.research_budget import (
    bounded_supervisor_messages, confirmed_directions, coverage_prompt, policy_for,
    query_stage, research_source_inventory, validate_coverage,
)
from deep_research.research_tasks import current_tasks, capture_progress, PausedRead, USE_MATERIAL
from deep_research.activity_events import task_progress, safe_reason
from deep_research.accepted_research_scope import validate_scope_call, safe_scope_text, scope_for
from deep_research.research_admission import admitted_gap, observe_research, search_allowed
from deep_research.submission_journal import SubmissionConflict
from deep_research.research_worker_queue import background_workers_enabled, enqueue, wait_for_delivery
from deep_research.research_agent_skills import researcher_agent_skills as researcher_agent
from deep_research.state_multi_agent_supervisor import (
    MAX_CONCURRENT_RESEARCHERS,
    SupervisorState,
    ConductResearch,
    InitialResearchPlan,
    ResearchDelegation,
    ResearchComplete,
    LightConductResearch, LightResearchComplete, LightInitialResearchPlan,
)
from deep_research.structured_output_fallback import (
    StructuredOutputStreamError, invoke_with_structured_output_fallback, _DecisionBudget,
)
from deep_research.utils import get_today_str, think_tool
from deep_research.workflow_contract import is_research_note, merge_sources, message_text, research_error, log_node_failure
from deep_research.agent_tool_calls import (
    ToolBatch, ToolIssue, correction_messages, merge_correction, paired_history,
    validate_tool_calls, validated_response,
)
from deep_research.tool_decision import ToolDecision
from deep_research.usage_accounting import UsageBudgetExceeded, request_mode

logger = logging.getLogger(__name__)

def get_notes_from_tool_calls(messages: list[BaseMessage]) -> list[str]:
    """从监督者消息历史中的 ToolMessage 对象里提取研究笔记。

    本函数用于获取子智能体以 ToolMessage 内容形式返回的压缩研究发现。
    当监督者通过 ConductResearch 工具调用将研究任务委派给子智能体时，
    每个子智能体会把压缩后的研究发现作为 ToolMessage 的 content 返回。
    本函数提取所有此类 ToolMessage 的内容，以汇编成最终的研究笔记。

    Args:
        messages: 监督者对话历史中的消息列表

    Returns:
        从 ToolMessage 对象中提取出的研究笔记字符串列表
    """
    return [
        m.content if isinstance(m.content, str) else message_text(m.content)
        for m in filter_messages(messages, include_types="tool")
        if m.name == "ConductResearch" and m.status != "error" and is_research_note(m.content)
    ]


def _finish(state, messages, errors):
    """Keep successful work, but never turn an empty/failed investigation into success."""
    coverage = state.get("research_coverage")
    if policy_for(state):
        coverage = validate_coverage(state, [])
        light = (state.get("effective_config") or {}).get("report_policy_version") == 2
        limited = (not coverage["complete"] if not light else bool(coverage.get("required_pages_missing") or
                   any(row.get("gaps") or row.get("conflicts") or row.get("status") == "limited"
                       for row in coverage.get("directions", []))))
        if limited and not any(error["code"] == "coverage_gap" for error in errors):
            errors = [*errors, research_error(
                "coverage_gap", "部分用户方向、必读来源或限定尚无完整证据，已保留实际缺口。", "supervisor_subgraph"
            )]
    notes = get_notes_from_tool_calls(messages)
    accepted = scope_for(state)
    question_results = None
    if accepted and accepted.get("schema_revision") == 3 and coverage is not None:
        from deep_research.research_questions import question_result_summary
        question_results = question_result_summary(accepted, coverage)
    from collections import Counter
    already_saved = Counter(state.get("notes", []))
    new_notes = []
    for note in notes:
        if already_saved[note]:
            already_saved[note] -= 1
        else:
            new_notes.append(note)
    light = (state.get("effective_config") or {}).get("report_policy_version") == 2 and not state.get("workflow_binding")
    if light:
        from deep_research.research_outcome import assess_light_research
        outcome = assess_light_research(coverage=coverage, records=state.get("task_records", []), errors=errors,
            has_materials=bool(notes or any(is_research_note(note) for note in state.get("notes", []))
                               or has_compression_fallback({**state, "research_errors": errors})),
            coverage_required=bool(policy_for(state)), expected_ids=[row["id"] for row in confirmed_directions(state)],
            owner=state.get("research_id") or state.get("active_research_id"))
        status, errors = outcome["supervisor_status"], outcome["research_errors"]
    elif notes:
        pending = (bool(coverage and not coverage.get("complete"))
                   if (state.get("effective_config") or {}).get("report_policy_version") == 2 else False)
        if question_results is not None:
            pending = question_results["has_independent_limits"]
        status = "partial" if errors or pending else "completed"
    else:
        status = "partial" if has_compression_fallback({**state, "research_errors": errors}) else "failed"
    if not notes and not state.get("notes") and not errors:
        errors = [research_error("no_research", "未获得有效的研究笔记。", "supervisor_subgraph")]
    if any(error["code"] in {"supervisor_receipt_unknown", "researcher_receipt_unknown"} for error in errors):
        status = "receipt_unknown"
    elif any(record.get("status") == "awaiting_input" for record in state.get("task_records", [])):
        status = "awaiting_input"
    elif any(record.get("status") in {"running", "pending"} for record in state.get("task_records", [])):
        status = "awaiting_settlement"
    return Command(goto=END, update={
        "notes": new_notes,
        "supervisor_status": status,
        "research_errors": errors,
        **({"research_coverage": coverage} if coverage is not None else {}),
        **({"question_results": question_results} if question_results is not None else {}),
        **({"research_stop_reason": state["research_stop_reason"]} if state.get("research_stop_reason") else {}),
    })

# ===== 配置 (CONFIGURATION) =====

supervisor_tool_definitions = [ConductResearch, ResearchComplete, think_tool]
light_supervisor_tool_definitions = [LightConductResearch, LightResearchComplete, think_tool]
supervisor_model = get_chat_model("SUPERVISOR")
supervisor_model_with_tools = supervisor_model.bind_tools(supervisor_tool_definitions)

# 系统常量
# 单个研究员智能体的最大工具调用迭代次数
# 用于防止无限循环，并控制每个主题的研究深度
max_researcher_iterations = 6 # think_tool 与 ConductResearch 的调用次数之和

# 监督者可同时启动的研究智能体的最大并发数量
# 该值会传入 lead_researcher_prompt，用于限制并行研究任务的数量
INITIAL_DELEGATION_FAILED = "atlas_initial_delegation_failed"


def validated_first_delegations(response, *, light=False):
    calls = response.tool_calls
    ids = {call.get("id") for call in calls}
    if (response.invalid_tool_calls or len(ids) != len(calls) or not all(ids)
            or any(call["name"] != "ConductResearch" for call in calls)):
        return None
    try:
        schema = LightInitialResearchPlan if light else InitialResearchPlan
        return schema.model_validate({"delegations": [call["args"] for call in calls]})
    except ValidationError:
        return None


class _OnePlanRead(_DecisionBudget):
    def __init__(self, decision):
        super().__init__(1)
        self.decision = decision
        self.mode = "correction"

    def read(self, request, *, mode=None):
        self.decision.before_attempt()
        with request_mode("correction"):
            return super().read(request, mode="correction")


async def initial_delegation_fallback(state, *, decision=None, messages=None, batch=None):
    model = selected_model("SUPERVISOR", supervisor_model)
    prompt = (
        "为已明确范围的研究提交实际执行计划。每个独立范围对应一个 delegations 条目。"
        "可直接查证的任务立即派发。只有确实缺少用户独有信息的任务才填写 clarification_question，"
        "该任务在检索前会自动询问这个问题，其他任务照常开始。"
        "为每项写明要核实的事实、检索要求和限定来源。不要回答研究问题，不要声称已经执行。"
        + requirements_context(state)
    )
    if messages:
        # Preserve the exact bounded view, including system instructions and
        # legitimate paired history. Never append the broken assistant output.
        prompt = "\n\n".join(message_text(message.content) for message in
                                correction_messages(messages, batch or ToolBatch(), first=True))
        prompt += "\n返回 JSON 对象 delegations，仅生成尚未合法委派的位置。"
    read_budget = _OnePlanRead(decision) if decision else _DecisionBudget(1)
    try:
        from deep_research.usage_accounting import operation_scope
        with operation_scope("supervisor_decision", f"supervisor:{state.get('research_iterations', 0) + 1}", phase="supervisor"):
            plan = await asyncio.to_thread(
                invoke_with_structured_output_fallback, model,
                LightInitialResearchPlan if (state.get("effective_config") or {}).get("report_policy_version") == 2 else InitialResearchPlan,
                prompt, strategy="json_object",
                _budget=read_budget,
            )
    except StructuredOutputStreamError as exc:
        if exc.diagnostics["reason"] != "schema_validation":
            raise
        log_node_failure(logger, "initial_delegation", exc)
        return AIMessage(content="", name=INITIAL_DELEGATION_FAILED)
    return AIMessage(content="", response_metadata={"delegation_plan": "json_object"}, tool_calls=[
        {"name": "ConductResearch", "id": f"call_{uuid4().hex}",
         "args": delegation.model_dump(exclude_none=True)}
        for delegation in plan.delegations
    ])


def tool_correction_authorized(state):
    return ((state.get("effective_config") or {}).get("report_policy_version") == 2
            and bool(policy_for(state)) and not state.get("workflow_binding"))


def admitted_delegations(state, batch, iteration, tasks):
    """Freeze scope and reject non-work before making a task claimable."""
    from deep_research.research_plan import build_plan, work_signature
    if tasks:
        state = tasks.execution_state(state)
    calls, admitted, rejected, seen, plans = [], [], [], set(), {}
    seen_gaps = set()
    records = tasks.records() if tasks else state.get("task_records", [])
    policy = policy_for(state)
    maximum = (policy["first_delegations"] if iteration == 1 else MAX_CONCURRENT_RESEARCHERS) if policy else len(batch.calls)
    for original in batch.calls:
        if original["name"] != "ConductResearch":
            calls.append(original)
            continue
        from deep_research.research_admission import bind_local_gap
        prepared, gap_reason = bind_local_gap(state, original)
        diagnostics = {}
        call, plan = build_plan({**state, "research_iterations": iteration}, prepared, diagnostics=diagnostics) if prepared else (None, None)
        reason = gap_reason or (None if call else diagnostics.get("reason", "scope_not_authorized"))
        if call:
            args = call["args"]
            signature = work_signature(plan)
            with observe_research(tasks, state):
                permission = admitted_gap(state, call) if policy else None
                permitted = search_allowed({**state, "budget_context": {
                    **state.get("budget_context", {}), "gap_permission": permission,
                    "evidence_gap": permission.get("reason") if permission else None,
                    "direction_ids": args.get("direction_ids", [])}}) if policy else True
            repeated = any(record.get("work_signature") == signature or (
                record.get("plan") is None and record.get("research_topic") == args["research_topic"]
                and set(record.get("direction_ids", [])) == set(args.get("direction_ids", []))
                and set(record.get("object_ids", [])) == set(args.get("object_ids", [])))
                for record in records if record.get("status") != "rejected")
            gap_key = permission.get("gap_id") if permission and plan["version"] == 2 else None
            repeated_gap = gap_key and any(
                (record.get("plan") or {}).get("delegation", {}).get("gap_id") == gap_key
                and record.get("status") != "rejected"
                and record.get("result", {}).get("dispatch_status") != "not_dispatched"
                for record in records)
            if signature in seen or gap_key and (gap_key in seen_gaps or repeated_gap):
                reason = "duplicate_plan"
            elif len(admitted) >= maximum:
                reason = "delegation_limit"
            elif policy and not args.get("clarification_question") and (
                    not permitted or (not permission and (repeated or args.get("gap_id") or args.get("evidence_gap")))):
                reason = "follow_up_not_authorized"
            seen.add(signature)
            if gap_key:
                seen_gaps.add(gap_key)
        calls.append({key: value for key, value in (call or original).items() if key != "_execution_plan"})
        if reason:
            rejected.append({"tool_call_id": original["id"], "reason": reason})
        else:
            admitted.append(call)
            plans[call["id"]] = plan
    return ToolBatch(calls, batch.issues, batch.findings, plans, batch.diagnostics), admitted, rejected


async def validate_supervisor_decision(state, selected, messages, decision, *, first):
    definitions = light_supervisor_tool_definitions if (state.get("effective_config") or {}).get("report_policy_version") == 2 else supervisor_tool_definitions
    if decision.response is not None:
        return decision.response
    response = AIMessage(content="")
    if decision.batch is not None:
        batch = decision.batch
    else:
        response = await ainvoke_with_stream_retry(selected, messages)
        batch = validate_tool_calls(response, definitions)
    # A valid later completion takes precedence over accompanying plans and
    # parameter errors. Coverage observations remain subject to evidence rules.
    complete = [call for call in batch.calls if call["name"] == "ResearchComplete"]
    if not first and complete:
        return validated_response(response, ToolBatch(complete[:1], [], batch.findings))
    delegations = [call for call in batch.calls if call["name"] == "ConductResearch"]
    if first:
        if delegations:
            batch.calls = [call for call in batch.calls if call["name"] != "ResearchComplete"]
        else:
            batch.calls = []
            if not batch.needs_correction:
                batch.issues.append(ToolIssue(1, "ConductResearch", "args.research_topic", "initial_plan",
                    "首轮必须提交真实研究主题和取证要求，不能提前完成"))
                batch.diagnostics.append({"stage": "initial", "position": 1, "name": "ConductResearch",
                    "path": "args.research_topic", "code": "initial_plan", "outcome": "invalid"})
    decision.save_batch(batch)
    needs = batch.needs_correction
    authorized = tool_correction_authorized(state) or (first and current_tasks() is not None and not state.get("workflow_binding"))
    corrected = False
    correction_failed = False
    from deep_research.model_transport import can_limit_tool_correction
    if needs and authorized and can_limit_tool_correction(selected) and decision.claim_correction():
        corrected = True
        try:
            with request_mode("correction"):
                if first and not batch.calls:
                    repaired = await initial_delegation_fallback(state, decision=decision, messages=messages, batch=batch)
                    rebuilt = validate_tool_calls(repaired, definitions, stage="correction")
                    rebuilt.calls = [call for call in rebuilt.calls if call["name"] == "ConductResearch"]
                    # A complete first-round JSON plan is a decision-level
                    # recovery, not a guessed pairing to individual bad calls.
                    rebuilt.diagnostics = [*batch.diagnostics, *rebuilt.diagnostics,
                        *({"stage": "correction", "position": position, "outcome": "unpaired"}
                          for position in sorted({item.position for item in batch.issues if item.correctable})),
                        {"stage": "correction", "position": 0, "mode": "structured_fallback",
                         "outcome": "accepted" if rebuilt.calls and not rebuilt.needs_correction else "no_valid_result"}]
                    batch = rebuilt
                    correction_failed = not bool(batch.calls) or batch.needs_correction
                    response = repaired
                else:
                    repaired = await ainvoke_with_stream_retry(selected, correction_messages(messages, batch, first=first))
                    batch = merge_correction(batch, repaired, definitions, first=first)
                    correction_failed = batch.needs_correction
        except Exception as exc:
            from deep_research.model_transport import tool_correction_failure
            if not tool_correction_failure(exc):
                raise
            log_node_failure(logger, "tool_correction", exc)
            from deep_research.agent_tool_calls import record_correction_failure
            record_correction_failure(batch)
            correction_failed = True
    elif needs:
        correction_failed = True
    stop = correction_failed or (needs and not corrected)
    reason = "tool_decision_unavailable" if stop else None
    return validated_response(response, batch, stop=stop, reason=reason, corrected=corrected)


async def manager_decision(prompt):
    from deep_research.usage_accounting import operation_scope
    with operation_scope("supervisor_decision", "manager:" + hashlib.sha256(prompt.encode()).hexdigest(), phase="supervisor"):
        return await asyncio.to_thread(
            invoke_with_structured_output_fallback, selected_model("SUPERVISOR", supervisor_model),
            ManagerDecision, prompt, strategy="json_object",
            _budget=_DecisionBudget(RESEARCH_READ_ATTEMPTS),
        )

# ===== 监督者节点 (SUPERVISOR NODES) =====

async def supervisor(state: SupervisorState) -> Command[Literal["supervisor_tools", "__end__"]]:
    """统筹协调研究活动。

    分析研究简报 (Research brief) 与当前进展，以决定：
    - 哪些研究主题需要调查
    - 是否进行并行研究
    - 研究何时完成

    Args:
        state: 当前监督者状态，包含消息记录与研究进展

    Returns:
        携带更新后状态、前往 supervisor_tools 节点的 Command
    """
    supervisor_messages = state.get("supervisor_messages", [])
    policy = policy_for(state)
    light = (state.get("effective_config") or {}).get("report_policy_version") == 2

    # 准备包含当前日期与约束条件的系统消息
    if policy:
        state = {**state, "research_coverage": validate_coverage(state, [])}
        if state["research_coverage"]["complete"]:
            return _finish(state, supervisor_messages, list(state.get("research_errors", [])))
    system_message = lead_researcher_prompt.format(
        date=get_today_str(), 
        max_concurrent_research_units=MAX_CONCURRENT_RESEARCHERS,
        max_researcher_iterations=policy["supervisor_limit"] if policy else max_researcher_iterations
    )
    if policy:
        old_limit = f"- **限制工具调用次数** - 如果你始终找不到合适的来源，在调用 think_tool 和 ConductResearch 总计达到 {policy['supervisor_limit']} 次后，必须停止。"
        system_message = system_message.replace(old_limit,
            f"- 本档最多 {policy['supervisor_limit']} 轮逻辑决策。一次并行委派仍是一轮，纯思考也是一轮；"
            "最后一轮仍可在余额内补查，收齐合法在途结果后本地收尾。")
    tasks = current_tasks()
    iteration = state.get("research_iterations", 0) + 1
    if policy and iteration > policy["supervisor_limit"]:
        if light:
            return _finish({**state, "research_stop_reason": "budget_exhausted"}, supervisor_messages,
                           list(state.get("research_errors", [])))
        return _finish(state, supervisor_messages, [*state.get("research_errors", []), research_error(
            "iteration_limit", "研究达到共享主管决策上限，已保留材料和覆盖缺口。", "supervisor_subgraph")])
    coverage_context = coverage_prompt(state)
    if policy:
        system_message += (f"\n本研究固定为{policy['label']}档，首轮最多 {policy['first_delegations']} 个任务，"
                           f"最多 {policy['supervisor_limit']} 轮逻辑决策，当前第 {iteration} 轮，"
                           f"本次之后剩余 {max(0, policy['supervisor_limit'] - iteration)} 轮。"
                           "先分配不同用户方向，证据充分可提前停止。")
    if tasks is not None:
        system_message += (
            "\n本次研究启用任务级澄清。请用 ConductResearch 委派所有独立范围。"
            "当某个范围缺少用户独有的信息时，在该委派的 clarification_question 填写待确认的问题，"
            "运行时只向该任务提出这个问题，收到回答后开始检索。"
            "能立即取证的其他范围可与它在同一轮并行委派。"
        )
        if iteration == 1:
            system_message += "首轮只返回 ConductResearch 工具调用，所有可独立执行的范围在这一轮一并委派。"
    messages = [SystemMessage(content=system_message + coverage_context)] + paired_history(bounded_supervisor_messages(
        state, context_chars=len(coverage_context)))
    messages[0].content += requirements_context(state)
    messages[0].content += ("\n每个 ConductResearch 必须有非空 research_topic 和取证要求。"
                           "只提交已有材料的覆盖判断并收尾时使用 ResearchComplete。"
                           "按确认问题决定如何取证，允许多问共享任务或同问核对不同必要条件。"
                           "每项保留具体取证重点，缺少可选技术 ID 不代表调查全部方向。")

    # 对下一步研究行动做出决策
    response = tasks.decision(iteration) if tasks else None
    replayed = response is not None
    if response is None:
        if tasks and (missing := tasks.missing_decision_reason(iteration)):
            if missing == "supervisor_decision_not_saved":
                tasks.save_decision(iteration, validated_response(AIMessage(content=""), ToolBatch(),
                    stop=True, reason=missing), [])
                return _finish({**state, "research_stop_reason": missing}, supervisor_messages,
                               list(state.get("research_errors", [])))
            return _finish({**state, "research_stop_reason": missing}, supervisor_messages,
                           [*state.get("research_errors", []), research_error(
                               "supervisor_receipt_unknown", "主管请求回执未知，已保留材料等待对账。", "supervisor_subgraph")])
        decision = ToolDecision("SUPERVISOR", "supervisor_decision", f"supervisor:{iteration}", messages,
                                dimension="supervisor" if policy else None)
        if not decision.allowed:
            reason = decision.reason
            errors = list(state.get("research_errors", []))
            if reason in {"request_receipt_unknown", "tool_decision_active", "tool_decision_recovery_not_authorized"}:
                errors.append(research_error("supervisor_receipt_unknown", "主管决定仍待对账，已保留已有成果。", "supervisor_subgraph"))
            elif reason != "supervisor_decision_not_saved":
                errors.append(research_error("iteration_limit" if reason == "supervisor_budget_exhausted" else "supervisor_failed",
                                             "主管额度已用完。" if reason == "supervisor_budget_exhausted" else "主管决定暂不可确认，已保留成果。",
                                             "supervisor_subgraph"))
            return _finish({**state, "research_stop_reason": reason}, supervisor_messages, errors)
        try:
            selected = selected_model("SUPERVISOR", supervisor_model_with_tools,
                                      tools=light_supervisor_tool_definitions if light else supervisor_tool_definitions)
            with decision:
                response = await validate_supervisor_decision(state, selected, messages, decision,
                                                              first=bool(tasks and iteration == 1))
        except Exception as exc:
            if isinstance(exc, (SubmissionConflict, UsageBudgetExceeded)):
                raise
            import sqlite3
            if isinstance(exc, (sqlite3.Error, OSError)) and not isinstance(exc, (TimeoutError, ConnectionError)):
                raise
            log_node_failure(logger, "supervisor", exc)
            errors = [*state.get("research_errors", []), research_error(
                "supervisor_failed", "研究协调器调用失败，已保留此前取得的研究结果。", "supervisor_subgraph"
            )]
            response = validated_response(AIMessage(content=""), decision.batch or ToolBatch(), stop=True,
                                          reason="supervisor_read_failed")
            decision.save_validated(response, "supervisor_read_failed")
            if tasks:
                tasks.save_decision(iteration, response, [], tool_decision=decision)
            else:
                decision.commit(response)
            return _finish(state, supervisor_messages, errors)
        if decision.response is not None:
            # A validated receipt survived before final commit. Use its original
            # observation snapshot rather than recalculating on later evidence.
            response = decision.response
        else:
            findings = response.response_metadata.get("atlas_independent_coverage", [])
            coverage = validate_coverage(state, findings) if policy else None
            from deep_research.research_questions import sha256
            submitted = {item.get("decision_id") for item in findings if isinstance(item, dict) and item.get("decision_id")}
            signatures = {sha256(item) for item in findings if isinstance(item, dict)}
            if coverage:
                submitted.update(item["decision_id"] for item in coverage.get("observations", [])
                                 if item.get("material_request_sha256") in signatures)
            admissible_state = {**state, "_current_coverage_decision_ids": sorted(submitted),
                                **({"research_coverage": coverage} if coverage else {})}
            batch, research_calls, rejected = admitted_delegations(admissible_state,
                ToolBatch(response.tool_calls), iteration, tasks)
            if any(call["name"] == "ResearchComplete" for call in batch.calls):
                research_calls = []
            response = response.model_copy(update={"tool_calls": batch.calls, "response_metadata": {
                **response.response_metadata, "atlas_admitted_call_ids": [call["id"] for call in research_calls],
                "atlas_rejected_plans": rejected,
                "atlas_task_plans": batch.plans,
                **({"atlas_coverage_snapshot": coverage} if coverage is not None and tasks else {}),
            }})
            decision.save_validated(response, response.response_metadata.get("atlas_tool_validation", {}).get("reason"))
        research_calls = [call for call in response.tool_calls
                          if call["id"] in response.response_metadata.get("atlas_admitted_call_ids", [])]
        if tasks:
            tasks.save_decision(iteration, response, research_calls, tool_decision=decision)
        else:
            decision.commit(response)

    if replayed and policy:
        response = response.model_copy(update={"response_metadata": {
            **response.response_metadata, "atlas_decision_replayed": True,
        }})

    return Command(
        goto="supervisor_tools",
        update={
            "supervisor_messages": [response],
            "research_iterations": iteration
        }
    )

async def supervisor_tools(state: SupervisorState) -> Command[Literal["supervisor", "__end__"]]:
    """Run delegations independently and preserve both successful notes and failures."""
    supervisor_messages = state.get("supervisor_messages", [])
    most_recent_message = supervisor_messages[-1]
    state = {**state, "execution_plans": most_recent_message.response_metadata.get("atlas_task_plans", {})}
    light = (state.get("effective_config") or {}).get("report_policy_version") == 2
    validated = validate_tool_calls(most_recent_message, light_supervisor_tool_definitions if light else supervisor_tool_definitions)
    calls = validated.calls
    validation = most_recent_message.response_metadata.get("atlas_tool_validation", {})
    stopped = validation.get("stop") is True or validated.needs_correction
    if stopped:
        state = {**state, "research_stop_reason": validation.get("reason") or "tool_decision_unavailable"}
    errors = [dict(error) for error in state.get("research_errors", [])]
    gaps = {error["task_id"]: error for error in errors
            if error.get("task_id") and error["code"] == "researcher_failed"}
    if most_recent_message.name == INITIAL_DELEGATION_FAILED:
        errors.append(research_error(
            "supervisor_no_delegation", "研究协调器未返回可执行的委派计划。", "supervisor_subgraph"
        ))
    completed = any(call["name"] == "ResearchComplete" for call in calls)
    iteration = state.get("research_iterations", 0)
    policy = policy_for(state)
    if policy:
        findings = [item for call in calls if call["name"] in {"ResearchComplete", "ConductResearch"}
                    for item in call["args"].get("coverage", [])]
        before = validate_coverage(state, [])
        snapshot = most_recent_message.response_metadata.get("atlas_coverage_snapshot") if current_tasks() else None
        owner = state.get("research_id") or state.get("active_research_id") or ""
        if (isinstance(snapshot, dict) and type(snapshot.get("version")) is int and snapshot["version"] == 1
                and type(snapshot.get("details_version")) is int and snapshot["details_version"] == 1
                and snapshot.get("research_id") == owner and isinstance(snapshot.get("observations"), list)):
            before = validate_coverage({**state, "research_coverage": {
                **before, "observations": [*before["observations"], *snapshot["observations"]],
            }}, [])
        coverage = validate_coverage({**state, "research_coverage": before}, findings)
        if most_recent_message.response_metadata.get("atlas_decision_replayed") is True:
            original_ids = {row["observation_id"] for row in before["observations"]}
            for observation in coverage["observations"]:
                if observation["observation_id"] not in original_ids:
                    observation["evidence_observed"] = False
            coverage = validate_coverage({**state, "research_coverage": coverage}, [])
        state = {**state, "research_coverage": coverage}
    exceeded = iteration > policy["supervisor_limit"] if policy else iteration >= max_researcher_iterations
    has_research = any(call["name"] == "ConductResearch" for call in calls)
    if (completed and (light or not policy or state["research_coverage"]["complete"] or not has_research)) or not calls or exceeded:
        if light:
            state = {**state, "research_stop_reason": state.get("research_stop_reason") or
                     ("materials_sufficient" if completed else "no_effective_next_step")}
        if exceeded and not completed:
            errors.append(research_error(
                "iteration_limit", "研究达到协调轮次上限，覆盖范围可能不完整。", "supervisor_subgraph"
            ))
        return _finish(state, supervisor_messages, errors)

    tool_messages = []
    all_raw_notes = []
    sources = state.get("sources", [])
    evidence = state.get("source_evidence", [])
    task_records = list(state.get("task_records", []))
    rejected_plans = list(state.get("rejected_plans", []))
    refused = {row["tool_call_id"]: row["reason"] for row in most_recent_message.response_metadata.get("atlas_rejected_plans", [])}
    try:
        unknown = [call for call in calls if call["name"] not in {"think_tool", "ConductResearch", "ResearchComplete"}]
        if unknown:
            raise ValueError("Unsupported supervisor tool")
        for call in calls:
            if call["name"] == "think_tool":
                tool_messages.append(ToolMessage(
                    content=retry_read(lambda: think_tool.invoke(call["args"])),
                    name="think_tool", tool_call_id=call["id"]
                ))

        research_calls = [call for call in calls if call["name"] == "ConductResearch" and call["id"] not in refused]
        for call in calls:
            if call["id"] in refused:
                rejected_plans.append({"plan_id": f"round-{iteration}:{call['id']}", "research_id": state.get("research_id"),
                                       "round": iteration, "tool_call_id": call["id"], "reason": refused[call["id"]]})
                tool_messages.append(ToolMessage(content="该计划未派发，已有材料保持有效。", name=call["name"],
                                                 tool_call_id=call["id"], status="error"))
        if policy and iteration == 1 and len(research_calls) > policy["first_delegations"]:
            for postponed in research_calls[policy["first_delegations"]:]:
                tool_messages.append(ToolMessage(
                    content="首轮共享委派名额已满，计划未派发。已有成果保持有效；后续只可针对仍有效的具体缺口继续。",
                    name="ConductResearch", tool_call_id=postponed["id"], status="error"))
            research_calls = research_calls[:policy["first_delegations"]]

    except Exception as exc:
        log_node_failure(logger, "supervisor_tools", exc)
        errors.append(research_error("supervisor_tools_failed", "研究工具执行失败。", "supervisor_subgraph"))
        return _finish(state, supervisor_messages, errors)

    tasks = current_tasks()
    if tasks and research_calls and manager_enabled():
        results = await manage_round(
            tasks, iteration, research_calls, get_notes_from_tool_calls(supervisor_messages)[-3:],
            lambda call: execute_research(state, call, tasks), manager_decision,
        )
    else:
        results = await asyncio.gather(
            *[execute_research(state, call, tasks) for call in research_calls], return_exceptions=True
        )
    waiting = False
    unknown_receipt = False
    for call, delivery in zip(research_calls, results):
        if isinstance(delivery, BaseException):
            raise delivery
        status, result = delivery
        if status == "rejected" and result.get("dispatch_status") == "not_dispatched":
            plan_id = tasks.task_id(iteration, call["id"]) if tasks else f"round-{iteration}:{call['id']}"
            diagnostic = {"plan_id": plan_id, "research_id": state.get("research_id"),
                          "round": iteration, "tool_call_id": call["id"],
                          "reason": result.get("failure_reason", "not_dispatched")}
            rejected_plans = [row for row in rejected_plans if row["plan_id"] != plan_id] + [diagnostic]
            tool_messages.append(ToolMessage(content="该计划未派发：" + diagnostic["reason"] + "。已有材料和任务回执保持有效。",
                name="ConductResearch", tool_call_id=call["id"], status="error"))
            continue
        if status == "receipt_unknown":
            result = {}
        task_id = tasks.task_id(iteration, call["id"]) if tasks else f"round-{iteration}:{call['id']}"
        task_record = {"task_id": task_id, "research_id": state.get("research_id"),
                       "round": iteration, "tool_call_id": call["id"], "status": status,
                       "direction_ids": call["args"].get("direction_ids", []),
                       "object_ids": call["args"].get("object_ids", []),
                       "dimensions": call["args"].get("dimensions", []),
                       "question_ids": call["args"].get("question_ids", []),
                       "question_bindings": state.get("execution_plans", {}).get(call["id"], {}).get("bindings", []),
                       "research_topic": call["args"]["research_topic"], "result": result}
        task_records = [row for row in task_records if row["task_id"] != task_id] + [task_record]
        from deep_research.source_evidence import bind_task_references
        bindings = bind_task_references([task_record], research_id=state.get("research_id"))
        bound_by_version = {}
        for binding in bindings:
            if binding.get("url") and binding.get("body_sha256"):
                bound_by_version.setdefault((binding["url"], binding["body_sha256"]), []).append(binding)
        result = {**result, "source_evidence": [{**item, **({"note_bindings": bound_by_version[item["url"], item["body_sha256"]]}
            if (item.get("url"), item.get("body_sha256")) in bound_by_version else {})}
            for item in result.get("source_evidence", [])]}
        sources = merge_sources(sources, allowed_sources(result.get("sources", []), constraints_for(state)))
        evidence = merge_source_evidence(evidence, result.get("source_evidence", []), sources=sources)
        if status == "awaiting_input":
            waiting = True
            continue
        all_raw_notes.extend(result.get("raw_notes", []))
        errors.extend(result.get("research_errors", []))
        content = result.get("compressed_research") if status == "completed" else None
        valid = bool(content)
        task_id = tasks.task_id(iteration, call["id"]) if tasks else None
        if valid and task_id and not result.get("research_errors"):
            original = call["args"].get("follow_up_for")
            if isinstance(original, str) and original in gaps:
                gap = gaps[original]
                gap["follow_up_task_ids"] = [*gap.get("follow_up_task_ids", []), task_id]
        if not valid:
            missing = status == "receipt_unknown"
            unknown_receipt |= missing
            reason = "任务回执未知，已保留其他研究结果。" if missing else "一个研究任务未获得有效结果，研究覆盖可能不完整。"
            if has_compression_fallback(result):
                reason = "已取得可回读的原文，写作时可直接使用。笔记压缩失败无需重复检索这项材料。"
            else:
                errors.append(research_error(
                    "researcher_receipt_unknown" if missing else "researcher_failed",
                    reason, "supervisor_subgraph"
                ))
                if task_id and not missing:
                    errors[-1].update(task_id=task_id, follow_up_task_ids=[])
                    reason += f" 原任务 ID 为 {task_id}，另行补查该范围时在 follow_up_for 填此 ID。"
            content = f"## 研究未完成\n{reason}\n覆盖缺口：{call['args']['research_topic']}。请核对是否需要补证，不能据此推断事实。"
        tool_messages.append(ToolMessage(
            content=content, name="ConductResearch", tool_call_id=call["id"],
            status="success" if valid else "error",
        ))

    update = {
        "supervisor_messages": tool_messages,
        "raw_notes": all_raw_notes,
        "sources": sources,
        "source_evidence": evidence,
        "research_errors": errors,
        "task_records": tasks.records() if tasks else task_records,
        "rejected_plans": tasks.rejected_plans() if tasks else rejected_plans,
    }
    if policy:
        # All deliveries in this phase have now settled. Only later phases
        # inherit unused quota; no worker can borrow it before this boundary.
        current_stage = query_stage(state)
        next_stage = min(current_stage + 1, iteration, 2)
        if research_calls and not waiting and not unknown_receipt and current_stage < next_stage:
            from deep_research.usage_accounting import advance_budget_stage
            advance_budget_stage(next_stage)
        update["research_coverage"] = validate_coverage({**state, **update}, [])
    if waiting:
        update["supervisor_status"] = "awaiting_input"
        update["notes"] = get_notes_from_tool_calls([*supervisor_messages, *tool_messages])
    elif unknown_receipt:
        result = _finish({**state, **update}, [*supervisor_messages, *tool_messages], errors)
        result.update.update(update)
        return result
    elif stopped or (refused and not research_calls):
        final_state = {**state, **update, "research_stop_reason": state.get("research_stop_reason") or "no_effective_next_step"}
        result = _finish(final_state, [*supervisor_messages, *tool_messages], errors)
        result.update.update({**update, **result.update})
        return result
    elif policy and iteration >= policy["supervisor_limit"]:
        final_state = {**state, **update}
        light = (state.get("effective_config") or {}).get("report_policy_version") == 2
        if light:
            final_state["research_stop_reason"] = "budget_exhausted"
        if not light and not update["research_coverage"]["complete"] and not any(error["code"] == "iteration_limit" for error in errors):
            errors.append(research_error("iteration_limit", "主管额度已用完，已收齐本轮结果并保留尚待判断的范围。", "supervisor_subgraph"))
        result = _finish(final_state, [*supervisor_messages, *tool_messages], errors)
        result.update.update({**update, **result.update})
        return result
    elif policy and (state.get("effective_config") or {}).get("report_policy_version") == 2:
        final_state = {**state, **update}
        if update["research_coverage"]["complete"] or (research_calls and
                all(status == "rejected" for status, _ in results)):
            final_state["research_stop_reason"] = ("materials_sufficient" if update["research_coverage"]["complete"]
                                                   else "no_effective_next_step")
            result = _finish(final_state, [*supervisor_messages, *tool_messages], errors)
            result.update.update({**update, **result.update})
            return result
    return Command(goto=END if waiting else "supervisor", update=update)


async def execute_research(state, call, tasks):
    from deep_research.research_plan import build_plan, verify_plan
    if tasks:
        state = tasks.execution_state(state)
    iteration = state.get("research_iterations", 1)
    task_id = tasks.task_id(iteration, call["id"]) if tasks else None
    plan = tasks.execution_plan(task_id) if tasks else state.get("execution_plans", {}).get(call["id"])
    plan = plan or call.get("_execution_plan")
    reason = None
    if plan is None:
        # Unmanaged old callers enter admission here. Durable legacy records
        # retain their saved topic; new question records require a saved plan.
        accepted = scope_for(state)
        if accepted and accepted.get("schema_revision") == 3:
            reason = "task_plan_missing"
        elif tasks:
            reason = tasks.verify_legacy_call(task_id, call, state)
        else:
            call, plan = build_plan(state, call)
            reason = None if call else "scope_not_authorized"
    if plan is not None:
        reason = verify_plan(state, plan, call)
        call = {**call, "_execution_plan": plan}
    if reason:
        output = {"failure_reason": reason, "dispatch_status": "not_dispatched"}
        if tasks:
            tasks.reject_pending(task_id, output)
        return "rejected", output
    if policy_for(state):
        task_id = tasks.task_id(state.get("research_iterations", 1), call["id"]) if tasks else None
        saved = next((row for row in tasks.records() if row["task_id"] == task_id), None) if tasks else None
        has_receipt = saved is not None and (saved["status"] in {"completed", "failed", "awaiting_input", "receipt_unknown", "running"}
                                             or tasks.has_worker_job(task_id))
        with observe_research(tasks, state, task_id):
            permission = admitted_gap(state, call)
            permitted = search_allowed({**state, "budget_context": {**state.get("budget_context", {}),
                "gap_permission": permission, "evidence_gap": permission.get("reason") if permission else None,
                "direction_ids": call["args"].get("direction_ids", [])}})
        if not has_receipt and not permitted and not call["args"].get("clarification_question"):
            output = {"failure_reason": "follow_up_not_authorized", "dispatch_status": "not_dispatched"}
            if tasks:
                tasks.reject_pending(task_id, output)
            return "rejected", output
    if tasks:
        from deep_research.usage_accounting import current_usage_identity
        iteration = state.get("research_iterations", 1)
        job_id = enqueue(
            tasks, tasks.task_id(iteration, call["id"]),
            {"call": {key: value for key, value in call.items() if key != "_execution_plan"}, "plan": plan, "state": {
                "research_iterations": iteration,
                "research_brief": state.get("research_brief", ""),
                "user_requirements": state.get("user_requirements", ""),
                "research_constraints": constraints_for(state),
                "effective_config": tasks.worker_configuration,
                "workflow_binding": state.get("workflow_binding"),
                "coverage_requirements": confirmed_directions(state),
                "research_coverage": state.get("research_coverage"),
                "sources": state.get("sources", []),
                "source_evidence": state.get("source_evidence", []),
                "research_id": state.get("research_id") or tasks.scope[1],
                "turn_id": state.get("turn_id") or tasks.turn_id,
                "_usage_identity": current_usage_identity(),
            }},
            worker_concurrency() if background_workers_enabled() else None,
        )
        if job_id is not None:
            return await wait_for_delivery(tasks.journal, job_id)
    return await investigate(state, call, tasks)


def delegation_gap(state, call):
    permission = admitted_gap(state, call)
    return permission.get("reason") if permission else None


async def investigate(state, call, tasks, *, job=None):
    from deep_research.research_plan import verify_plan
    if tasks:
        state = tasks.execution_state(state)
    iteration = state.get("research_iterations", 1)
    task_id = tasks.task_id(iteration, call["id"]) if tasks else None
    plan = tasks.execution_plan(task_id) if tasks else call.get("_execution_plan")
    if job is not None and job["payload"].get("plan") != plan:
        reason = "task_plan_input_changed"
    elif plan is not None:
        reason = verify_plan(state, plan, call)
    elif tasks:
        reason = tasks.verify_legacy_call(task_id, call, state)
    else:
        accepted = scope_for(state)
        reason = "task_plan_missing" if accepted and accepted.get("schema_revision") == 3 else None
    if reason:
        output = {"failure_reason": reason, "dispatch_status": "not_dispatched"}
        if job is not None:
            tasks.finish(job["task_id"], "rejected", output, job_id=job["id"])
        return "rejected", output
    topic = call["args"]["research_topic"]
    if plan is None:
        # Legacy records predate frozen plans. Retain the original record and
        # render only clauses allowed by its original exclusion rules.
        topic = safe_scope_text(topic, scope_for(state))
    if job is not None:
        if job["task_id"] != task_id:
            raise ValueError("Research Worker job does not match the stored task")
        status, saved, answer = "running", job["saved"], job["answer"]
    else:
        status, saved, answer = tasks.claim(task_id) if tasks else ("running", {}, None)
    if status != "running":
        return status, saved

    if plan is not None and not call["args"].get("clarification_question"):
        with observe_research(tasks, state, task_id):
            permission = admitted_gap(state, call)
            permitted = search_allowed({**state, "budget_context": {**state.get("budget_context", {}),
                "gap_permission": permission, "direction_ids": call["args"].get("direction_ids", []),
                "initial_discovery": plan["admission_iteration"] == 1}})
        if not permitted:
            output = {"failure_reason": "follow_up_not_authorized", "dispatch_status": "not_dispatched"}
            if tasks:
                tasks.finish(task_id, "rejected", output, job_id=job["id"] if job else None)
            return "rejected", output

    messages = [HumanMessage(content=topic)]
    planned_question = None
    if tasks:
        try:
            from deep_research.state_multi_agent_supervisor import LightResearchDelegation
            delegation_schema = LightResearchDelegation if (state.get("effective_config") or {}).get("report_policy_version") == 2 else ResearchDelegation
            planned_question = delegation_schema.model_validate(call["args"]).clarification_question
        except ValidationError:
            # A malformed delegation cannot authorize asking the user.
            pass
    from deep_research.accepted_research_scope import scope_context
    accepted_context = scope_context(scope_for(state))
    if accepted_context:
        messages.insert(0, SystemMessage(content=accepted_context + "\n本任务只核对以下分工，不把其他对象的专属条件组合进来：\n" + topic))
    question_to_ask = planned_question if not answer else None
    continuation = saved.get("continuation", {})
    if saved.get("recovery"):
        messages = messages_from_dict(saved["history"])
    elif answer and continuation:
        # Older receipts may already be waiting on a tool call emitted by the Worker.
        messages = messages_from_dict(continuation["messages"])
        paused_calls = messages[-1].tool_calls
        question_call = next(tc for tc in paused_calls if tc["name"] == "request_user_input")
        for requested in paused_calls:
            messages.append(ToolMessage(
                tool_call_id=requested["id"], name=requested["name"],
                content=answer if requested["id"] == question_call["id"] else "此次调用在澄清前暂停，按需重新调用。",
            ))
    elif answer:
        if planned_question:
            messages.append(AIMessage(content=planned_question))
        messages.append(HumanMessage(content=answer))
    if plan is not None and (saved.get("recovery") or (answer and continuation)):
        original_topic = next((message.content for message in messages if isinstance(message, HumanMessage)), None)
        if original_topic != topic:
            raise SubmissionConflict("research_task_plan_context_changed")
    if tasks and not saved.get("recovery") and (approach := tasks.reassigned_approach(task_id)):
        approach = safe_scope_text(approach, scope_for(state))
        if approach:
            messages.append(HumanMessage(content="保持原任务及来源约束，采用以下补充取证办法。\n" + approach))
    constraints = constraints_for(state)
    if tasks:
        global_urls = constraints["allowed_source_urls"]
        reply_urls = resolve_constraints([answer or ""])["allowed_source_urls"]
        # A model-written topic may narrow the user's scope. Explicitly adding
        # a page for direct retrieval requires user input.
        task_urls = reply_urls
        if task_urls is None and global_urls is not None and (plan or {}).get("version") != 2:
            task_urls = resolve_constraints([topic])["allowed_source_urls"]
        if task_urls is not None:
            constraints = {**constraints, "allowed_source_urls": [
                url for url in task_urls if global_urls is None or url in global_urls
            ]}
    reader = partial(tasks.read_shared_source, task_id, job_id=job["id"] if job else None) if tasks else None
    recovery = saved.get("recovery")
    partial_result = recovery and answer == USE_MATERIAL
    if recovery:
        if plan is not None and saved.get("constraints") != constraints:
            raise SubmissionConflict("research_task_plan_context_changed")
        constraints = saved["constraints"]
        question_to_ask = None
    with observe_research(tasks, state, task_id):
        gap_permission = admitted_gap(state, call)
    evidence_gap = gap_permission.get("reason") if gap_permission else None
    if tasks and answer and not recovery and (planned_question or saved.get("clarification_question") or continuation):
        # Only a registered task's accepted clarification can establish this
        # new evidence gap. Recovery commands retain the original scope/limits.
        question = planned_question or saved.get("clarification_question") or "原任务待答范围"
        evidence_gap = evidence_gap or ("本任务已收到澄清回答，尚需核对其限定范围：" + question)[:1000]
    budget_context = {"source_count": len(state.get("sources", [])), "evidence_gap": evidence_gap,
                      "gap_permission": gap_permission, "direction_ids": call["args"].get("direction_ids", []),
                      "object_ids": call["args"].get("object_ids", []), "dimensions": call["args"].get("dimensions", []),
                      "question_ids": call["args"].get("question_ids", []),
                      "question_bindings": plan.get("bindings", []) if plan else [],
                      "execution_plan": plan,
                      "context_object_ids": plan.get("context_object_ids", []) if plan else [],
                      "initial_discovery": plan.get("admission_iteration") == 1 if plan else iteration == 1,
                      "research_coverage": state.get("research_coverage") or {},
                      "coverage_complete": (state.get("research_coverage") or {}).get("complete", False)}
    progress = capture_progress(tasks, task_id, job["id"] if job else None, saved)
    with researcher_task(call["id"], topic, iteration, task_id=task_id), share_specified_sources(reader), progress as latest, research_source_inventory(tasks), observe_research(tasks, state, task_id):
        try:
            inputs = {
                "research_id": state.get("research_id") or state.get("active_research_id", ""),
                "turn_id": state.get("turn_id") or state.get("active_turn_id", ""),
                "researcher_messages": messages, "research_topic": topic,
                "research_brief": state.get("research_brief", ""),
                "user_requirements": state.get("user_requirements", ""),
                "research_constraints": constraints,
                "budget_task_id": task_id or call["id"],
                "effective_config": tasks.worker_configuration if tasks else state.get("effective_config", {}),
                "workflow_binding": state.get("workflow_binding"),
                "coverage_requirements": confirmed_directions(state),
                "budget_context": budget_context,
                **({"planned_clarification_question": question_to_ask} if question_to_ask else {}),
                **({
                    "loaded_required_skills": continuation["loaded_required_skills"],
                    "source_evidence": saved.get("source_evidence", []),
                    "sources": saved.get("sources", []),
                } if continuation and answer and not recovery else {}),
            }
            if recovery:
                inputs.update({key: saved[key] for key in (
                    "successful_searches", "search_call_ids", "sources", "source_evidence", "loaded_required_skills",
                    "search_count", "compression_batches", "compression_splits", "compression_date",
                ) if key in saved})
                inputs["resume_compression"] = bool(partial_result or recovery == "compression")
                inputs["accept_partial"] = bool(partial_result)
            if partial_result and (not saved.get("sources") or recovery == "compression"):
                result = {key: saved.get(key, []) for key in ("sources", "source_evidence")}
                if result["sources"]:
                    result["research_errors"] = [research_error(
                        "compression_failed", "压缩读取中断，已保留原始材料。", "compress_research")]
            else:
                result = await researcher_agent.ainvoke(inputs)
            if partial_result:
                result["research_errors"] = [*result.get("research_errors", []), research_error(
                    "research_incomplete", "已按选择保留现有材料，该任务的研究覆盖不完整。", "supervisor_subgraph")]
        except PausedRead as exc:
            output = {**latest, **exc.payload}
            count = len(output.get("sources", []))
            output["clarification_question"] = (
                f"模型暂时不可用，本任务已保存 {count} 个来源。请选择“恢复此任务”或“用已有材料继续”。"
                + ("继续将跳过本任务。" if not count else "继续可能导致覆盖不完整。")
            )
            tasks.finish(task_id, "awaiting_input", output, job_id=job["id"] if job else None)
            task_progress("paused", count)
            emit_research_event("failed", sources=output.get("sources", []), output=output["clarification_question"])
            return "awaiting_input", output
        except SubmissionConflict:
            raise
        except Exception as exc:
            log_node_failure(logger, "researcher", exc)
            result = {key: latest.get(key, []) for key in ("sources", "source_evidence")}
            result["failure_reason"] = safe_reason(exc)

        raw_content = result.get("compressed_research")
        content = raw_content if isinstance(raw_content, str) and raw_content.strip() else message_text(raw_content)
        output = {
            key: result[key] for key in ("raw_notes", "research_errors", "failure_reason") if key in result
        }
        if policy_for(state):
            output["budget_context"] = budget_context
        if saved.get("recovery_turns"):
            output["recovery_turns"] = saved["recovery_turns"]
        sources = allowed_sources(result.get("sources", saved.get("sources", [])), constraints)
        output["sources"] = sources
        evidence = result.get("source_evidence", [])
        if tasks:
            evidence = [item if item.get("task_uses") else {**item, "task_uses": [tasks.evidence_use(task_id)]}
                        for item in evidence]
        output["source_evidence"] = merge_source_evidence(
            saved.get("source_evidence", []), evidence, sources=sources
        )
        if question_to_ask and result.get("clarification_question") == question_to_ask:
            status = "awaiting_input"
            output["clarification_question"] = question_to_ask
        else:
            status = "completed" if is_research_note(content) else "failed"
            output["compressed_research"] = content
            if result.get("evidence_missing") and not sources:
                output["evidence_missing"] = True
        if tasks:
            tasks.finish(task_id, status, output, job_id=job["id"] if job else None)
        if status != "awaiting_input":
            emit_research_event(
                status, sources=sources, output=content if status == "completed" else "该任务未返回有效的研究笔记。"
            )
        return status, output

# ===== 图构建 (GRAPH CONSTRUCTION) =====

# 构建监督者图 (supervisor graph)
supervisor_builder = StateGraph(SupervisorState)
supervisor_builder.add_node("supervisor", supervisor)
supervisor_builder.add_node("supervisor_tools", supervisor_tools)
supervisor_builder.add_edge(START, "supervisor")
supervisor_agent = supervisor_builder.compile()
