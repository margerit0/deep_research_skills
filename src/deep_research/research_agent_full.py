"""Full graph with a checkpointed lifecycle for research and clarification.

A LangGraph run ending is not proof that research completed. Consumers check
research_status and the active/report research identifiers before showing a report.
"""

import asyncio
from copy import deepcopy
import hashlib
import json
import logging
import re
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Overwrite

from deep_research.model_config import get_chat_model, public_model_config
from deep_research.model_transport import RepeatedModelReasoning
from deep_research.multi_agent_supervisor import supervisor_agent
from deep_research.prompts import final_report_generation_prompt, evidence_fidelity_instructions
from deep_research.research_events import capture_research_events
from deep_research.report_claims import (
    CLAIM_PARSER_VERSION, legacy_report_claims, parse_claims, report_claims, scope_candidates_to_recheck,
)
from deep_research.report_issues import (
    compare_issue_sets, full_blocking_count, safe_issue_reason, usable_issue_set,
    usable_issue_diagnostics, valid_issue_projection,
)
from deep_research.report_coverage import reconcile_coverage
from deep_research.research_coverage import public_coverage
from deep_research.report_versions import keep_report_version, report_version_state, stop_report_versions
from deep_research.research_budget import bounded_writing_notes, confirmed_directions
from deep_research.report_scope import SCOPE_REVIEW_VERSION
from deep_research.report_repair import (
    InvalidClaimRepair, can_allocate_revision_budget, can_verify_revision, has_revision_progress, plan_claim_revision,
    plan_remaining_revision, plan_report_revision, revision_advice,
    necessary_full_revision as report_full_revision,
    programmatic_length_revision,
)
from deep_research.research_tasks import accepted_task_id, capture_tasks, report_task_replies
from deep_research.research_agent_scope import (
    clarify_with_user as scope_clarify,
    write_research_brief as scope_brief,
)
from deep_research.state_scope import AgentInputState, AgentState
from deep_research.event_journal import EventIdentity
from deep_research.activity_events import CallStatus
from deep_research.submission_journal import (
    SubmissionConflict, accepted_configuration, guard_execution,
    get_submission_journal, report_review_source, report_review_step_store, report_writing_step_store,
    report_operation_policy,
)
from deep_research.run_configuration import configured_node, selected_model
from deep_research.report_streaming import (
    ReportGenerationError, ReportRecorder, load_report_candidate, restore_writer_ranges,
    stream_final_report, write_report_draft,
)
from deep_research.source_evidence import (
    WRITER_LIMIT, has_compression_fallback, merge_source_evidence, writer_evidence_context,
)
from deep_research.report_review import (
    ReportReviewBudgetError, ReportReviewContext,
    ReportReviewFormatError, ReportReviewRequestError, can_complete_release_excerpts, decision_claim_checks, review_report,
    needs_label_recheck, needs_programmatic_recheck, review_record, review_report_light, revision_messages,
)
from deep_research.research_requirements import (
    allowed_sources, constraints_for, report_citations_within_sources,
    requirements_context, resolve_constraints, report_length_guidance, approximate_report_length,
    report_requirements_context,
)
from deep_research.utils import get_today_str
from deep_research import scoping_service
from deep_research.scoping_contract import Proposal
from deep_research.research_questions import question_display
from deep_research.scoping_events import ScopingEvents
from deep_research.submission_journal import atlas_run_config
from deep_research.workflow_contract import (
    is_research_note,
    log_node_failure,
    message_text,
    research_error,
)

logger = logging.getLogger(__name__)
writer_model = get_chat_model("FINAL_REPORT", max_tokens=32000)


def _log_report_failure(exc):
    if isinstance(exc, InvalidClaimRepair):
        logger.warning("final_report_generation failed: %s", {
            "exception": type(exc).__name__, "diagnostics": exc.diagnostics,
        })
    else:
        log_node_failure(logger, "final_report_generation", exc)


def _failure(state, node, code, text):
    return {
        "research_status": "failed",
        "final_report": "",
        "report_research_id": "",
        "research_errors": [
            *state.get("research_errors", []),
            research_error(code, text, node),
        ],
    }


def prepare_research(state: AgentState) -> Command:
    """Start a clean batch or continue exactly the pending clarification."""
    guard_execution(state, "prepare_research")
    if state.get("scoping") and state.get("research_status") == "awaiting_input" and not atlas_run_config():
        raise SubmissionConflict("scope_required")
    humans = [m for m in state.get("messages", []) if isinstance(m, HumanMessage)]
    if not humans or not message_text(humans[-1].content):
        return Command(
            goto=END,
            update=_failure(
                state, "clarify_with_user", "empty_input", "请输入研究问题。"
            ),
        )
    turn_id = state.get("turn_id") or humans[-1].id or str(uuid4())
    research_id = state.get("research_id") or (
        state.get("active_research_id")
        if state.get("research_status") == "awaiting_input"
        else str(uuid4())
    )
    # Defense in depth for an intentionally retried, already completed HTTP input.
    # The durable Atlas endpoint also deduplicates before creating any native run.
    if turn_id == state.get("active_turn_id") and state.get("research_status") in {
        "awaiting_input",
        "succeeded",
        "failed",
        "partial",
    }:
        return Command(goto=END)
    same_research = research_id == state.get("active_research_id")
    if same_research and state.get("research_status") != "awaiting_input":
        raise ValueError(
            "Only a pending clarification can continue the same research_id."
        )
    if state.get("turn_id") and humans[-1].id != turn_id:
        raise ValueError("The human message id must match turn_id.")
    if same_research and state.get("supervisor_status") == "awaiting_input":
        if not accepted_task_id():
            raise SubmissionConflict("task_answer_requires_target")
        return Command(goto="supervisor_subgraph", update={
            "active_turn_id": turn_id,
            "research_status": "running",
            "research_phase": "research",
        })
    defaults = public_model_config(include_catalog=False)
    # Capability discovery is not a client's acceptance of the new policy.
    defaults.pop("report_policy_version", None)
    update = {
        "active_research_id": research_id,
        "active_turn_id": turn_id,
        "research_status": "running",
        "research_phase": "clarify",
        "effective_config": accepted_configuration() or (state.get("effective_config") if same_research else None) or defaults,
        "research_brief": "",
        "user_requirements": "",
        "research_constraints": {"required_skills": [], "allowed_source_urls": None},
        "final_report": "",
        "report_research_id": "",
        "notes": Overwrite([]),
        "report_run_id": "",
        "report_turn_id": "",
        "report_attempt_id": "",
        "report_writing_attempt_id": "",
        "raw_notes": Overwrite([]),
        "supervisor_messages": Overwrite([]),
        "research_iterations": 0,
        "research_stop_reason": "",
        "question_results": {},
        "supervisor_status": "",
        "research_errors": [],
        "sources": [],
        "source_evidence": [],
        "report_reviews": [],
        "report_versions": [],
        "report_selection": {},
        "research_events": [],
    }
    if not same_research:
        if state.get("scoping"):
            update["scoping"] = None
        if not state.get("workflow_binding"):
            update["scoping_question_map"] = None
            update["scoping_display"] = None
        # Prior studies remain in frontend history, not in the next scoping prompt.
        update["messages"] = Overwrite([humans[-1]])
    if state.get("workflow_binding"):
        update.pop("question_results", None)
        update.pop("research_stop_reason", None)
    return Command(goto="clarify_with_user", update=update)


@configured_node
async def clarify_with_user(state: AgentState) -> Command:
    """Keep the shared structured-output/Qwen fallback and mark END as waiting."""
    guard_execution(state, "clarify_with_user")
    try:
        operation = scoping_service.accepted(state, "clarify_with_user")
        if operation:
            if operation.action == "confirm":
                proposal = Proposal.model_validate(state["scoping"])
                if state.get("scoping_question_map") is not None:
                    from deep_research.research_questions import validate_question_map
                    validate_question_map(state["scoping_question_map"], proposal)
                proposal.confirmed_scope = proposal.snapshot(operation.selection, state["active_turn_id"])
                proposal.status = "confirmed"
                if (state.get("scoping_question_map") or {}).get("version") == 2:
                    proposal.draft = operation.selection
                return Command(goto="write_research_brief", update={
                    "scoping": proposal.model_dump(), "research_phase": "brief",
                    "messages": [AIMessage(content="研究范围已确认，正在生成研究简报。")],
                })
            events = ScopingEvents(state)
            try:
                proposal = await scoping_service.generate(state, operation, events.emit)
            finally:
                events.close()
            return Command(goto=END, update={
                "scoping": proposal.model_dump(), "research_phase": "clarify",
                "scoping_question_map": proposal._question_map,
                "scoping_display": question_display(proposal._question_map, proposal),
                "research_status": "awaiting_input",
                "messages": [AIMessage(content="请核对研究对象和方向。" if proposal.status == "ready"
                                       else "研究范围尚需补充。")],
            })
        result = await asyncio.to_thread(scope_clarify, state)
        waiting = result.goto == END
        if not result.update["messages"] or not message_text(
            result.update["messages"][0].content
        ):
            raise ValueError("Empty scoping response")
        return Command(
            goto=result.goto,
            update={
                **result.update,
                "research_status": "awaiting_input" if waiting else "running",
                "research_phase": "clarify" if waiting else "brief",
            },
        )
    except Exception as exc:
        log_node_failure(logger, "clarify_with_user", exc)
        return Command(
            goto=END,
            update=_failure(
                state,
                "clarify_with_user",
                "clarification_failed",
                "需求澄清失败，请检查后端模型服务后发起新研究。",
            ),
        )


@configured_node
def write_research_brief(state: AgentState) -> Command:
    """Checkpoint the real brief before entering the research subgraph."""
    guard_execution(state, "write_research_brief")
    try:
        operation = scoping_service.accepted(state, "write_research_brief")
        if operation:
            effective, fixed, constraints = scoping_service.confirmed_requirements(state)
            result = scope_brief({"messages": [HumanMessage(content=effective)]})
            brief = scoping_service.fixed_brief(result["research_brief"], fixed, constraints["accepted_scope"])
            return Command(goto="supervisor_subgraph", update={
                **brief, "research_phase": "research",
                "user_requirements": effective, "research_constraints": constraints,
            })
        result = scope_brief(state)
        if not result["research_brief"].strip():
            raise ValueError("Empty research brief")
        originals = [message_text(m.content) for m in state.get("messages", [])
                     if isinstance(m, HumanMessage)]
        return Command(
            goto="supervisor_subgraph", update={
                **result, "research_phase": "research",
                "user_requirements": "\n\n".join(originals),
                "research_constraints": resolve_constraints(originals),
            }
        )
    except Exception as exc:
        log_node_failure(logger, "write_research_brief", exc)
        return Command(
            goto=END,
            update=_failure(
                state,
                "write_research_brief",
                "brief_failed",
                "研究简报生成失败，请检查后端模型服务后发起新研究。",
            ),
        )


@configured_node
async def supervisor_subgraph(state: AgentState) -> Command:
    """Gate writing on actual findings, keeping partial successes visible."""
    guard_execution(state, "supervisor_subgraph")
    with capture_research_events(
        state.get("active_research_id", ""), state.get("active_turn_id", "")
    ) as events, capture_tasks(state) as tasks:
        try:
            result = await supervisor_agent.ainvoke(
                {
                    "supervisor_messages": state["supervisor_messages"],
                    "research_brief": state["research_brief"],
                    "user_requirements": state.get("user_requirements", ""),
                    "research_constraints": constraints_for(state),
                    "effective_config": state.get("effective_config"),
                    "workflow_binding": state.get("workflow_binding"),
                    "coverage_requirements": confirmed_directions(state),
                    "scoping": state.get("scoping"),
                    "research_id": state.get("active_research_id"),
                    "turn_id": state.get("active_turn_id"),
                    "task_records": [],
                    "notes": [],
                    "raw_notes": [],
                    "sources": [],
                    "source_evidence": [],
                    "research_errors": [],
                    "research_iterations": 0,
                    "supervisor_status": "",
                }
            )
        except Exception as exc:
            if tasks:
                # The durable task receipts can resume from this parent boundary.
                raise
            log_node_failure(logger, "supervisor_subgraph", exc)
            return Command(
                goto=END,
                update={
                    **_failure(
                        state,
                        "supervisor_subgraph",
                        "research_failed",
                        "研究流程异常结束，未生成报告。",
                    ),
                    "research_events": events,
                },
            )
        if tasks:
            tasks.snapshot()
    notes = [note for note in result.get("notes", []) if is_research_note(note)]
    messages = [message.model_copy(update={"response_metadata": {
        key: value for key, value in message.response_metadata.items()
        if key not in {"atlas_coverage_snapshot", "atlas_decision_replayed"}
    }}) if isinstance(message, AIMessage) else message for message in result.get("supervisor_messages", [])]
    update = {
        "research_events": events,
        "notes": Overwrite(notes),
        "raw_notes": Overwrite(result.get("raw_notes", [])),
        "supervisor_messages": Overwrite(messages),
        "research_iterations": result.get("research_iterations", 0),
        "research_stop_reason": result.get("research_stop_reason", ""),
        "question_results": result.get("question_results", {}),
        "sources": allowed_sources(result.get("sources", []), constraints_for(state)),
        "source_evidence": merge_source_evidence(result.get("source_evidence", []),
            sources=allowed_sources(result.get("sources", []), constraints_for(state))),
        "research_errors": result.get("research_errors", []),
        "supervisor_status": result.get("supervisor_status", "failed"),
        "research_coverage": public_coverage(result.get("research_coverage", {}),
                                             research_id=state.get("active_research_id")),
    }
    if state.get("workflow_binding"):
        update.pop("question_results", None)
        update.pop("research_stop_reason", None)
    if update["supervisor_status"] in {"awaiting_input", "awaiting_settlement", "receipt_unknown"}:
        # Preserve the input used to reconstruct the supervisor's saved rounds.
        del update["supervisor_messages"]
        return Command(goto=END, update={**update, "research_status": "awaiting_input"
                                        if update["supervisor_status"] == "awaiting_input" else "partial"})
    if not notes and not has_compression_fallback(update):
        return Command(
            goto=END,
            update={
                **update,
                **_failure(
                    {**state, "research_errors": update["research_errors"]},
                    "supervisor_subgraph",
                    "no_findings",
                    "未获得有效研究结果，无法生成有依据的报告。",
                ),
            },
        )
    update["research_phase"] = "writing"
    return Command(goto="final_report_generation", update=update)


@configured_node
async def final_report_generation(state: AgentState):
    """Write from valid notes or retained originals after compression fails."""
    guard_execution(state, "final_report_generation")
    if retry := report_review_source(state):
        action = (atlas_run_config() or {}).get("metadata", {}).get("atlas_report_action")
        if report_operation_policy(state) == 2:
            return await light_report_action(state, *retry, action=action)
        return await retry_report_review(state, *retry)
    notes = [note for note in state.get("notes", []) if is_research_note(note)]
    organized = state.get("organized_notes")
    if organized is not None:
        if not isinstance(organized, str) or not is_research_note(organized):
            return _failure(
                state, "final_report_generation", "organized_notes_empty",
                "整理后的材料无效，已保留原始笔记和来源。",
            )
    if not notes and not has_compression_fallback(state):
        return _failure(
            state,
            "final_report_generation",
            "no_findings",
            "没有可用于撰写报告的有效研究结果。",
        )
    if organized is not None:
        notes = [organized]
    from deep_research.research_tasks import report_task_records
    writing_state = {**state, "task_records": report_task_records(state)}
    notes = bounded_writing_notes(writing_state, notes)
    errors = list(state.get("research_errors", []))
    reviews = []
    report_state = dict(state)
    review_context = ReportReviewContext()
    if not state.get("sources"):
        errors.append(
            research_error(
                "missing_sources",
                "未取得可回读的检索来源，报告的来源覆盖不完整。",
                "final_report_generation",
            )
        )
    try:
        task_replies = report_task_replies(state)
        report_state = {**writing_state, "_report_task_replies": task_replies, "_report_review_context": review_context,
                        "_writer_ranges": [], "coverage_requirements": confirmed_directions(state)}
        evidence = state.get("source_evidence", [])
        complete_evidence = bool(evidence) and all(
            item["body_kind"] == "raw_content" and not item["truncated"] for item in evidence
        ) and sum(len(item["text"]) for item in evidence) <= WRITER_LIMIT and (
            {item["url"] for item in evidence} == {source["url"] for source in state.get("sources", [])})
        prompt = final_report_generation_prompt.format(
            research_brief=state.get("research_brief", ""),
            findings=("实际来源正文完整附于下方，请直接据此回答研究简报。"
                      if complete_evidence and organized is None else "\n".join(notes)),
            date=get_today_str(),
        )
        if approximate_report_length(state) is not None:
            prompt = (
                "按系统中的原始要求直接写短报告。事实使用连续编号引用，末尾以 ### 来源"
                "逐行列出编号、标题与实际采用的 URL。不要解释写作过程，不增加用户未要求的维度。\n"
                + ("实际来源正文附于下方。" if complete_evidence and organized is None
                   else "以下为派生研究笔记，需与附带原文核对：\n" + "\n".join(notes))
            )
        prompt += requirements_context(state)
        if state.get("research_stop_reason") in {"tool_decision_unavailable", "supervisor_decision_not_saved"}:
            prompt += ("\n研究汇总未得到可验证的下一步，已保留完成的研究结果。"
                       "依据已有材料撰写；保留真实缺口及尚未作出的覆盖判断，不能声称所有方向均已核实。")
        if any(error["code"] in {"researcher_failed", "research_incomplete", "researcher_receipt_unknown"}
               for error in errors):
            prompt += (
                "\n部分委派未完整交付。逐一核对简报中的研究对象，明确说明仍然缺失的对象或维度。"
                "结合后续补查逐项判断，历史失败本身不能证明当前缺证。仅对缺乏依据的维度保留判断。"
            )
        if not notes:
            prompt += (
                "\n研究笔记压缩未完成。直接使用附带的实际来源正文。"
                "对缺少可核对依据的任务明确说明缺口，保留各子任务的对象和版本。"
            )
        prompt += (
            "\n<Accepted sources>\n只有下列实际采用的来源可被引用；不得从记忆补链接、"
            "替换版本路径或把来源中链接的其他页面当作已读证据。\n"
            + "\n".join(source["url"] for source in state.get("sources", []))
            + "\n</Accepted sources>"
        )
        selected_writer = selected_model("FINAL_REPORT", writer_model)
        if report_operation_policy(state) == 2:
            from deep_research.model_transport import single_request_model
            selected_writer = single_request_model(selected_writer, application_retries=False)
        default_length = (
            "仅在用户未指定篇幅和详略时，默认正文以 1500–2500 个汉字为参考，简单问题可更短。"
            if approximate_report_length(state) is None else ""
        )
        if report_operation_policy(state) == 2:
            from deep_research.source_evidence import light_evidence_payload
            derived_size = len("\n".join(notes))
            writer_material = light_evidence_payload(report_state, "", limit=max(0, WRITER_LIMIT - derived_size))
            report_state["_writer_ranges"].extend({key: row[key] for key in ("url", "body_sha256", "start", "end")}
                                                 for row in writer_material.get("sources", []))
            evidence_context = "\n<Retrieved source evidence>\n" + json.dumps(writer_material, ensure_ascii=False) + "\n</Retrieved source evidence>"
        else:
            evidence_context = writer_evidence_context(state.get("source_evidence", []), state.get("sources", []), state=state,
                                                      capture_ranges=report_state["_writer_ranges"])
        writing_messages = [SystemMessage(content=(
                "按用户原始要求撰写最终报告，严格遵守其篇幅和比较维度。"
                + default_length
                + "未指定格式的比较优先用一张表概括差异，正文只补充条件、证据缺口和建议，避免逐节重复总结。"
                "每个实质表格单元格就近标注对应来源。独立事实分句标注，不把不同来源的结论串成长复句。"
                "只列正文实际引用且能在附带原文中核对的来源，按首次出现顺序编号。"
                "研究笔记是派生材料，不是已核验的报告，也不是必须照抄的结构。"
                "优先依据实际来源正文；保留改变结论的条件、例外、测试范围及历史时间属性。"
                "先为各维度分配篇幅，再选择事实；不要逐项复述资料或展开未要求的 API 示例。"
                "短报告每个用户指定维度只写一个短段落，再写一小段条件性建议。"
                "只有用户明确索要实现教程时才列初始化函数、宏或平台构建步骤；"
                "短比较报告不靠这类实现细节证明完整性。只有用户明确研究未来计划时才写版本展望；"
                "当前比较只写已测事实和当前限制。保留用户所问操作所需的名称、例外与风险，每项事实只说一次。"
                "建议明确标为依据证据的推断，交代实质前提和验证方式，不推导来源未给出的普遍禁令或安全保证。"
                "如只需说明比较范围，单独写明本报告不对哪些维度作优劣判断，例如“本报告不对性能或成本作优劣判断。”"
                "不能把本次材料有限推成外界没有对照测试，也不能借此省略用户要求的比较。"
                "推断与建议明确标注，来源未说明的行为不得补造。"
                "用户问到的操作若缺少参数取值或执行方式的证据，要明确写出这个缺口。"
                "不同接口或指标的检测对象必须分别说明，不能把构建能力、配置、运行状态等合写成同一种检测。"
                "试用建议的前提须包含来源要求的实质安全适配和内部状态审查，不能仅凭声明支持或编译成功；"
                "性能实测与并发正确性测试不能代替这项审查。"
                + decision_claim_checks
                + evidence_fidelity_instructions
                + report_requirements_context(report_state)
                + report_length_guidance(state)
            )), HumanMessage(content=prompt + evidence_context
                + report_length_guidance(state))]

        async def check_report(candidate, writing_attempt_id):
            report_state["report_writing_attempt_id"] = writing_attempt_id
            if report_operation_policy(state) != 2:
                review_context.saved_step = report_review_step_store(state, candidate)
                review_context.pending_step = None
                report_state["_previous_report_review"] = reviews[-1] if reviews else None
                try:
                    decision = await review_report(selected_writer, report_state, candidate)
                except Exception as exc:
                    reviews.append(review_record(candidate, writing_attempt_id, {
                        "status": "unavailable", "error_type": type(exc).__name__,
                        "writer_ranges": report_state.get("_writer_ranges", []),
                        **({"diagnostics": exc.diagnostics} if isinstance(exc, (
                            ReportReviewBudgetError, ReportReviewFormatError, ReportReviewRequestError, InvalidClaimRepair)) else {}),
                    }))
                    reviews[-1] = retain_candidate(report_state, candidate, reviews[-1], writing_attempt_id)
                    raise
                reviews.append(review_record(candidate, writing_attempt_id, {"status": "completed", **decision}))
                reviews[-1] = retain_candidate(report_state, candidate, reviews[-1], writing_attempt_id)
                if not decision["passed"]:
                    raise ValueError("Completed report has unverified findings")
                if not report_citations_within_sources(candidate, state.get("sources", []),
                                                       source_evidence=state.get("source_evidence", [])):
                    raise ValueError("Report cites a source that was not consumed")
                return None
            # Persist the complete manuscript before making the optional
            # advisory call. A review failure must never erase the delivery.
            review_id = str(uuid4())
            report_state["_light_review_attempt_id"] = review_id
            pending = review_record(candidate, writing_attempt_id, {
                "status": "running", "review_strategy": "light", "review_attempt_id": review_id,
            })
            reviews.append(retain_candidate(report_state, candidate, pending, writing_attempt_id))
            decision = await review_report_light(selected_writer, report_state, candidate)
            completed = review_record(candidate, writing_attempt_id, decision)
            reviews[-1] = retain_candidate(report_state, candidate, completed, writing_attempt_id)
            return None

        report, report_identity = await stream_final_report(
            selected_writer, writing_messages, report_state,
            review=check_report if report_operation_policy(state) == 2 or state.get("source_evidence") or task_replies else None,
            writing_step=report_writing_step_store(state),
        )
        if not report_citations_within_sources(
                report, state.get("sources", []), source_evidence=state.get("source_evidence", [])):
            if report_operation_policy(state) != 2:
                raise ValueError("Report cites a source that was not consumed")
            if reviews:
                reviews[-1].setdefault("warnings", []).append(
                    "报告包含未采用的网址，已保留为来源归属提示。"
                )
                retain_candidate(report_state, report, reviews[-1], report_identity["report_writing_attempt_id"],
                                 identity=report_identity)
    except Exception as exc:
        generation_failed = isinstance(exc, ReportGenerationError)
        cause = exc.__cause__ if generation_failed else None
        _log_report_failure(cause or exc)
        report_state.update(stop_report_versions(report_state,
            unavailable_review_reason(reviews[-1]) if reviews and reviews[-1].get("status") == "unavailable"
            else unactionable_revision_reason(reviews[-1]) if reviews else "writing_failed"))
        return {
            "research_status": "partial",
            "final_report": "",
            "report_research_id": "",
            "report_reviews": reviews,
            **report_version_state(report_state),
            "research_errors": [
                *errors,
                research_error(
                    "report_generation_failed" if generation_failed and not reviews else "report_failed",
                    "最终报告生成失败，已保留研究笔记和来源。" if not reviews else
                    "报告尚未通过完整核验，已保留完整正文、研究笔记和来源。",
                    "final_report_generation",
                ),
            ],
        }
    if not reviews:
        record = review_record(report, report_identity["report_writing_attempt_id"], {
            "status": "unavailable", **({"review_strategy": "light"} if report_operation_policy(state) == 2 else {}),
            "error_type": "unknown", "diagnostics": {"reason": "review_not_started"},
        })
        retain_candidate(report_state, report, record, report_identity["report_writing_attempt_id"], identity=report_identity)
    return complete_report(report_state, report, report_identity, reviews, errors)


async def light_report_action(state, thread_id, parent, attempt, *, action):
    """Handle a version-2 review or revision without entering strict review."""
    from deep_research.report_versions import public_versions, report_source_versions_match
    from deep_research.source_evidence import light_evidence_payload
    from deep_research.report_review import light_review_summary, light_review_messages_fit

    identity = EventIdentity(thread_id, parent["run_id"], state["active_research_id"], state["active_turn_id"])
    report_sha = attempt.get("report_sha256")
    ledger = public_versions(state, state["active_research_id"])
    version = next((row for row in ledger["report_versions"] if row["report_sha256"] == report_sha), None)
    previous = next((row for row in reversed(state.get("report_reviews") or []) if
                     isinstance(row, dict) and (not report_sha or row.get("report_sha256") == report_sha)), None)
    candidate = version["text"] if version else load_report_candidate(identity, parent["attempt_id"], previous or {})
    if not candidate:
        raise SubmissionConflict("report_candidate_unavailable")
    if report_sha and hashlib.sha256(candidate.encode()).hexdigest() != report_sha:
        raise SubmissionConflict("recovery_report_changed")
    private_version = next((row for row in state.get("report_versions", []) if row.get("report_sha256") == hashlib.sha256(candidate.encode()).hexdigest()), {})
    if not report_source_versions_match(private_version, state):
        raise SubmissionConflict("report_source_version_changed")
    previous = previous or (version or {}).get("review")
    writer_id = (version or {}).get("writing_attempt_id") or (previous or {}).get("writing_attempt_id")
    if not writer_id:
        raise SubmissionConflict("report_candidate_unavailable")
    review_model = selected_model("FINAL_REPORT", writer_model)
    from deep_research.model_transport import single_request_model
    review_model = single_request_model(review_model, application_retries=False)
    report_state = dict(state)
    if private_version.get("source_versions"):
        report_state["writing_source_evidence"] = deepcopy(private_version["source_versions"])
    if "source_refs" in private_version:
        report_state["report_source_refs"] = deepcopy(private_version["source_refs"])
    reviews = list(state.get("report_reviews") or [])
    report_state["report_reviews"] = reviews
    report_state["_light_command_id"] = attempt["run_id"]
    report_state["_light_review_attempt_id"] = attempt["attempt_id"]
    report_state["report_writing_attempt_id"] = writer_id
    owner = {
        "report_run_id": (version or {}).get("run_id", parent["run_id"]),
        "report_turn_id": state.get("active_turn_id", ""),
        "report_attempt_id": (version or {}).get("attempt_id", parent["attempt_id"]),
        "thread_id": thread_id,
    }

    def owned(review):
        review["review_attempt_id"] = attempt["attempt_id"]
        return retain_candidate(report_state, candidate, review, writer_id, identity=owner)

    if action in {"retry_report_review", "add_report_evidence"}:
        pending = review_record(candidate, writer_id, {"status": "running", "review_strategy": "light"})
        owned(pending)
        decision = await review_report_light(review_model, report_state, candidate)
        record = review_record(candidate, writer_id, decision)
        record = owned(record)
        if not reviews or reviews[-1] != record:
            reviews.append(record)
        report_state["report_reviews"] = reviews
        return complete_report(report_state, candidate, {**owner, "report_writing_attempt_id": writer_id},
                               reviews, list(state.get("research_errors", [])))

    if action != "revise_report":
        raise SubmissionConflict("report_action_not_supported")
    if not previous or previous.get("status") != "completed":
        raise SubmissionConflict("report_revision_not_available")
    if previous.get("review_strategy") == "light":
        issues = light_review_summary(candidate, writer_id, previous).get("issues", [])
    else:
        # Old optional excerpt coordinates stay optional. Full original findings
        # remain attached to the parent; they do not become facts in the writer.
        issues = [{"category": "fact", "severity": "important", "problem": text,
                   "suggestion": "核对同版原文，修正或收窄相应结论。"}
                  for text in previous.get("issues", []) if isinstance(text, str) and text.strip()]
        for row in (previous.get("issue_set") or {}).get("issues", []):
            if isinstance(row, dict) and row.get("reason") and row.get("status") != "resolved":
                issues.append({"category": "fact", "severity": "important", "problem": row["reason"],
                               "suggestion": "依据原文核对本稿意见及适用条件。"})
        rejected_support = previous.get("rejected_source_support")
        for row in rejected_support if isinstance(rejected_support, list) else []:
            if not isinstance(row, dict):
                continue
            references = row.get("evidence")
            for reference in references if isinstance(references, list) else []:
                quote = reference.get("quote") if isinstance(reference, dict) else None
                if isinstance(quote, str) and quote.strip():
                    issues.append({"category": "fact", "severity": "important",
                                   "problem": "待核对的历史引文（尚非已验证依据）：" + quote,
                                   "suggestion": "在已有同版材料中核对引文与适用条件，不能将旧拒绝说明直接当作事实。"})
    if not issues:
        raise SubmissionConflict("report_revision_not_available")
    # Any source quotations repeated in the feedback also consume this request's
    # raw-text allowance. Reserving the whole feedback is conservative and safe.
    feedback = json.dumps(issues, ensure_ascii=False)
    feedback_size = len(feedback)
    if feedback_size >= WRITER_LIMIT:
        report_state.update(stop_report_versions(report_state, "revision_context_unavailable"))
        return complete_report(report_state, candidate, {**owner, "report_writing_attempt_id": writer_id},
                               reviews, list(state.get("research_errors", [])))
    material = light_evidence_payload(report_state, candidate, issues=issues, limit=max(0, WRITER_LIMIT - feedback_size))
    messages = [
        SystemMessage(content=(
            "依据用户原始需求、同稿整体审阅意见和已有同版材料，重写一份完整报告。"
            "只修正意见指出的内容，保留必要条件、来源归属和未涉及的结论。"
            "不要补查、不要引用未采用来源，不要输出审阅说明，只输出完整 Markdown 报告。"
        )),
        HumanMessage(content=(
            "原始需求：\n" + state.get("user_requirements", "")
            + "\n\n父稿：\n" + candidate
            + "\n\n同稿审阅意见：\n" + feedback
            + "\n\n已有来源：\n" + "\n".join(item.get("url", "") for item in state.get("sources", []) if isinstance(item, dict))
            + "\n\n同版材料：\n" + json.dumps(material, ensure_ascii=False)
        )),
    ]
    if not light_review_messages_fit(review_model, messages):
        from deep_research.report_review import _light_input_capacity
        capacity = _light_input_capacity(review_model, report_state)
        current_limit = max(0, WRITER_LIMIT - feedback_size)
        while capacity is not None and sum(len(message.content) for message in messages) > capacity and current_limit:
            current_limit = max(0, current_limit - (sum(len(message.content) for message in messages) - capacity) - 256)
            if current_limit:
                material = light_evidence_payload(report_state, candidate, issues=issues, limit=current_limit)
                prefix = messages[1].content.rsplit("\n\n同版材料：\n", 1)[0]
                messages[1] = HumanMessage(content=prefix + "\n\n同版材料：\n" + json.dumps(material, ensure_ascii=False))
        if not current_limit or not light_review_messages_fit(review_model, messages):
            report_state.update(stop_report_versions(report_state, "revision_context_unavailable"))
            return complete_report(report_state, candidate, {**owner, "report_writing_attempt_id": writer_id},
                                   reviews, list(state.get("research_errors", [])))
    report_state["_writer_ranges"] = [{key: row[key] for key in ("url", "body_sha256", "start", "end")}
                                       for row in material.get("sources", [])]
    report_state["_light_revision_issues"] = issues
    report_state["_light_revision_issue_report"] = candidate
    report_state["_light_revision_issue_source_refs"] = deepcopy(material["source_refs"])
    async def review_new(report, attempt_id):
        if report == candidate:
            report_state.update(stop_report_versions(report_state, "unchanged_report"))
            return None
        report_state["report_writing_attempt_id"] = attempt_id
        from uuid import NAMESPACE_URL, uuid5
        review_id = str(uuid5(NAMESPACE_URL, "atlas-light-review:" + attempt["attempt_id"]
                             + ":" + hashlib.sha256(report.encode()).hexdigest()))
        report_state["_light_review_attempt_id"] = review_id
        pending = review_record(report, attempt_id, {"status": "running", "review_strategy": "light",
                                                     "review_attempt_id": review_id,
                                                     "revision_of_report_sha256": hashlib.sha256(candidate.encode()).hexdigest()})
        reviews.append(retain_candidate(report_state, report, pending, attempt_id,
                                        parent_sha256=hashlib.sha256(candidate.encode()).hexdigest()))
        decision = await review_report_light(review_model, report_state, report)
        decision["revision_of_report_sha256"] = hashlib.sha256(candidate.encode()).hexdigest()
        reviews[-1] = retain_candidate(report_state, report, review_record(report, attempt_id, decision), attempt_id,
                                       parent_sha256=hashlib.sha256(candidate.encode()).hexdigest())
        report_state["report_reviews"] = reviews
        return None

    try:
        report, report_identity = await stream_final_report(
            review_model, messages, report_state, review=review_new,
            writing_step=report_writing_step_store(state), single_write=True,
        )
    except Exception as exc:
        _log_report_failure(exc)
        from deep_research.usage_accounting import UsageBudgetExceeded
        failure = exc.__cause__ or exc
        reason = "request_receipt_unknown" if isinstance(failure, UsageBudgetExceeded) and str(failure) == "request_receipt_unknown" else "writing_failed"
        report_state.update(stop_report_versions(report_state, reason))
        return complete_report(report_state, candidate, {**owner, "report_writing_attempt_id": writer_id},
                               reviews, list(state.get("research_errors", [])))
    if hashlib.sha256(report.encode()).hexdigest() == hashlib.sha256(candidate.encode()).hexdigest():
        return complete_report(report_state, candidate, {**owner, "report_writing_attempt_id": writer_id},
                               state.get("report_reviews") or [], list(state.get("research_errors", [])))
    return complete_report(report_state, report, report_identity, reviews, list(state.get("research_errors", [])))


class RevisionStopped(ValueError):
    """Keep the last completed decision when another write cannot be justified."""

    def __init__(self, message, *, reason=None):
        super().__init__(message)
        self._reason = reason

    @property
    def reason(self):
        return self._reason or {
            "No completed rejected draft to revise": "review_unavailable",
            "No verifiable remaining local edit": "no_safe_targets",
            "Report revision stopped without progress": "no_progress",
            "Insufficient budget to verify another draft": "review_budget",
            "No safely authorized edit or necessary full revision": "no_safe_targets",
        }.get(str(self), "no_safe_targets")


def unavailable_review_reason(review):
    """Keep a real review allowance failure distinct from unavailable verification."""
    return "review_budget" if review.get("error_type") == "ReportReviewBudgetError" else "review_unavailable"


def unactionable_revision_reason(review):
    """Explain an already refused plan without granting targets or requesting a model."""
    issue_set = review.get("issue_set")
    if (not isinstance(issue_set, dict) or issue_set.get("version") != 1 or issue_set.get("complete") is not True
            or issue_set.get("report_sha256") != review.get("report_sha256")
            or not isinstance(issue_set.get("issues"), list)):
        return "no_safe_targets"
    issues = [row for row in issue_set["issues"] if isinstance(row, dict)]
    if any(row.get("type") == "citation" or row.get("strategy") == "repair_citation" for row in issues):
        return "needs_citation_change"
    if any(row.get("location") == "uncertain" or row.get("ambiguous") is True for row in issues):
        return "ambiguous_location"
    if (any(row.get("type") in {"evidence_missing", "excerpt"}
            or row.get("strategy") in {"supplement", "recheck_archive"} for row in issues)
            or review.get("evidence_gaps") or review.get("rejected_source_support")):
        return "needs_evidence"
    return "no_safe_targets"


def retain_candidate(state, report, review, writing_attempt_id, *, identity=None, parent_sha256=None, edited_ids=()):
    """Save only a writer-finished body with its own latest review."""
    owned = deepcopy(review)
    from langgraph.config import get_config
    try:
        config = atlas_run_config() or get_config()
    except RuntimeError:
        config = {}
    if identity is None:
        configurable = config.get("configurable", {})
        identity = {"report_run_id": str(configurable.get("run_id") or ""),
                    "report_turn_id": state.get("active_turn_id", ""),
                    "report_attempt_id": str(config.get("metadata", {}).get("atlas_attempt_id") or
                                             configurable.get("run_id") or ""),
                    "report_writing_attempt_id": writing_attempt_id}
    identity = {**identity, "thread_id": identity.get("thread_id") or config.get("configurable", {}).get("thread_id", "")}
    owned.update(research_id=state.get("active_research_id", ""),
                  run_id=identity.get("report_run_id", ""),
                  turn_id=identity.get("report_turn_id", state.get("active_turn_id", "")),
                  attempt_id=identity.get("report_attempt_id", ""))
    light = owned.get("review_strategy") == "light"
    if light:
        from deep_research.report_review import light_review_summary
        owned["report_review_summary"] = light_review_summary(
            report, writing_attempt_id, owned, review_attempt_id=owned.get("review_attempt_id"))
        for key in ("passed", "verification_summary", "issue_set", "issue_diagnostics", "revision_advice"):
            owned.pop(key, None)
    update = keep_report_version(state, report, owned, identity, parent_sha256=parent_sha256, edited_ids=edited_ids)
    state.update(update)
    version = next((row for row in update["report_versions"] if row["report_sha256"] == owned["report_sha256"]), None)
    if version and version.get("revision_progress"):
        owned["revision_progress"] = version["revision_progress"]
        if version["review"].get("issue_set"):
            owned["issue_set"] = version["review"]["issue_set"]
        if version["review"].get("issue_diagnostics"):
            owned["issue_diagnostics"] = version["review"]["issue_diagnostics"]
    if not light:
        owned["revision_advice"] = revision_advice(state, report, owned)
    if version and not light:
        version["review"]["revision_advice"] = deepcopy(owned["revision_advice"])
        version["review_history"][-1]["revision_advice"] = deepcopy(owned["revision_advice"])
    if report_operation_policy(state) == 2:
        journal = get_submission_journal()
        if journal and identity.get("thread_id"):
            journal.save_report_delivery(identity["thread_id"], state.get("active_turn_id", ""), state)
    return owned


def invalid_revision_findings(candidate, review):
    if "issue_set" not in review and "issue_diagnostics" not in review:
        return False
    findings = usable_issue_set(review, candidate)
    return (findings is None or not valid_issue_projection(review, findings, len(report_claims(candidate)))
            or usable_issue_diagnostics(review, findings) is None)


def next_revision(state, candidate, review, *, previous=None):
    """Choose one bounded edit, accounting for the entire next audit before writing."""
    if (review.get("status") != "completed" or review.get("passed") is not False
            or not (review.get("issues") or review.get("issue_set"))
            or review.get("report_sha256") != hashlib.sha256(candidate.encode()).hexdigest()):
        raise RevisionStopped("No completed rejected draft to revise")
    earlier = state.get("_claim_repair")
    invalid_findings = invalid_revision_findings(candidate, review)
    if invalid_findings and (previous or _programmatic_length_revision(state, candidate) is None):
        raise RevisionStopped("No safely authorized edit or necessary full revision")
    repair = None
    if previous:
        if earlier:
            # A skipped consistency reader cannot supply apparent progress by
            # dropping old global defects from a rejected local audit.
            matched, mapping = compare_issue_sets(previous, review, earlier.candidate, candidate, edited_ids=earlier.spans)
            older = usable_issue_set(previous, earlier.candidate)
            old_unlocated = {row["issue_id"] for row in (older or {}).get("issues", [])
                             if not row.get("target_ids") and not row.get("potential_ids")}
            unconfirmed = old_unlocated & set(mapping["unmatched_ids"])
            new_unlocated = sum(not row.get("target_ids") and not row.get("potential_ids")
                                and row.get("issue_id") not in old_unlocated
                                for row in (matched or {}).get("issues", []))
            before_count, after_count = full_blocking_count(previous), full_blocking_count(review)
            if (unconfirmed and before_count is not None and after_count is not None
                    and after_count + max(0, len(unconfirmed) - new_unlocated) >= before_count):
                raise RevisionStopped("Report revision stopped without progress")
            if older is None and "issue_set" not in previous:
                # Historical zero positions do not identify a defect across
                # drafts. Their disappearance is not progress; an actual
                # decrease in the pending claim partition can still be used.
                raw_issues, raw_positions = previous.get("issues", []), previous.get("issue_claim_ids")
                claim_count = len(report_claims(earlier.candidate))
                if not raw_positions and isinstance(raw_issues, list) and all(type(row) is str for row in raw_issues):
                    raw_positions = [int(match[1]) if (match := re.match(
                        r"^\s*(?:claim\s*#?|断言\s*#?)\s*(\d{1,3})(?!\d|\.\d)", row, re.I)) else 0 for row in raw_issues]
                paired = (isinstance(raw_issues, list) and all(type(row) is str for row in raw_issues)
                          and isinstance(raw_positions, list) and len(raw_positions) == len(raw_issues)
                          and all(type(number) is int and 0 <= number <= claim_count for number in raw_positions))
                unknown = {safe_issue_reason(row) for row, number in zip(raw_issues, raw_positions) if number == 0} if paired else set()
                old_summary, new_summary = previous.get("verification_summary"), review.get("verification_summary")
                if isinstance(old_summary, dict) and isinstance(old_summary.get("findings", []), list):
                    unknown.update(safe_issue_reason(row["message"]) for row in old_summary.get("findings", [])
                                   if isinstance(row, dict) and row.get("claim_id") == 0
                                   and isinstance(row.get("message"), str))
                old_pending = old_summary.get("pending_ids") if isinstance(old_summary, dict) else None
                new_pending = new_summary.get("pending_ids") if isinstance(new_summary, dict) else None
                known_pending = (isinstance(old_pending, list) and isinstance(new_pending, list)
                                 and all(type(number) is int and 1 <= number <= claim_count
                                         for number in [*old_pending, *new_pending]))
                if unknown and (not known_pending or len(set(new_pending)) >= len(set(old_pending))):
                    raise RevisionStopped("Report revision stopped without progress")
            repair = plan_remaining_revision(state, candidate, review, previous, earlier)
            if not repair:
                reason = unactionable_revision_reason(review) if has_revision_progress(review, previous) else "no_progress"
                if reason == "no_safe_targets":
                    context = state["_report_review_context"]
                    batches = max(context.batches, review.get("review_batches", 0))
                    reads = 2 * batches + 1 if batches else 1 + int(not context.excerpts_reviewed)
                    reads += int(bool(state.get("source_evidence") and context.conditions is None
                                      and not context.previous_conditions))
                    if not context.can_review(reads):
                        reason = "review_budget"
                raise RevisionStopped("No verifiable remaining local edit", reason=reason)
        elif not has_revision_progress(review, previous):
            raise RevisionStopped("Report revision stopped without progress")
        else:
            raise RevisionStopped("No verifiable remaining local edit")
    if repair is None and not invalid_findings:
        repair = plan_report_revision(state, candidate, review).repair
    if repair is None and not necessary_full_revision(state, candidate, review):
        raise RevisionStopped("No safely authorized edit or necessary full revision",
                              reason=unactionable_revision_reason(review))
    verification_review = review
    if invalid_findings:
        # The existing independent length correction cannot borrow any
        # unknown semantic finding or its claimed reduction in audit work.
        verification_review = {
            **_programmatic_length_revision(state, candidate), "status": "completed",
            "report_sha256": hashlib.sha256(candidate.encode()).hexdigest(),
            "claim_parser_version": CLAIM_PARSER_VERSION,
            "review_batches": state["_report_review_context"].batches,
        }
    if not can_verify_revision(state, candidate, verification_review, repair, prospective=True):
        raise RevisionStopped("Insufficient budget to verify another draft")
    context = state["_report_review_context"]
    if (can_allocate_revision_budget(state, candidate, verification_review, repair)
            and context.open_revision_budget(review["report_sha256"])):
        if isinstance(review.get("review_budget"), dict):
            review["review_budget"]["revision_allocation"] = dict(context.revision_allocation)
    return repair


def _programmatic_length_revision(state, candidate):
    return programmatic_length_revision(state, candidate)


def necessary_full_revision(state, candidate, review):
    return report_full_revision(state, candidate, review)


def targeted_revision(state, candidate, decision):
    """Use the cited archive, latest issues and original scope without re-running research."""
    if invalid_revision_findings(candidate, decision):
        decision = _programmatic_length_revision(state, candidate)
        if decision is None:
            raise RevisionStopped("No safely authorized edit or necessary full revision")
    ranges = []
    messages = [
        SystemMessage(content=(
            "按用户要求直接修订候选报告，保持有据的结论，仅输出报告。只保留能用所附原文核验的事实。"
            "独立事实分句标注来源，表格中每个有事实的单元格就近标注对应来源。"
            "对引文归属错误，改用所附真实 URL 并重新编号，或删去无据细节。"
            "若未指定篇幅，删除冗余表格、重复背景和旁支版本细节，用短段落直接回答用户明确要求。"
            "所有 URL 仅放在末尾 ### 来源 下，逐行以 [编号] 标题和实际采用的原始 URL 列出。"
            "正文不要写未采用的网址或把对象标识链接当成必读来源。"
            + decision_claim_checks + report_requirements_context(state)
        )),
        HumanMessage(content=writer_evidence_context(
            state.get("source_evidence", []), state.get("sources", []), state=state, report=candidate,
            capture_ranges=ranges,
        )),
    ]
    state["_writer_ranges"] = ranges
    return revision_messages(messages, candidate, decision, state)


def restore_claim_revision(state, thread_id, parent, candidate):
    """Recover a local edit only from its own accepted, hash-checked predecessor."""
    reviews = state["report_reviews"]
    last = reviews[-1]
    original_hash = last.get("revision_of_report_sha256")
    if not original_hash or last.get("status") != "unavailable":
        return None
    prior = next((r for r in reversed(reviews[:-1]) if r.get("report_sha256") != last["report_sha256"]), None)
    if not prior or prior.get("report_sha256") != original_hash or not prior.get("verified_claim_support"):
        return None
    turn = state["active_turn_id"]
    journal = get_submission_journal()
    record = journal.get(thread_id, turn) if journal else None
    if (not record or record["research_id"] != state["active_research_id"]
            or record["configuration"] != state.get("effective_config")):
        return None
    by_run = {row["run_id"]: row for row in record["attempts"]}
    # A second edit's predecessor can belong to the very same run.
    run_id = parent.get("run_id") or parent.get("parent_run_id")
    while run_id in by_run:
        owner = by_run.pop(run_id)
        identity = EventIdentity(thread_id, run_id, record["research_id"], turn)
        original = load_report_candidate(identity, owner["attempt_id"], prior)
        if original:
            repair = plan_claim_revision(state, original, prior)
            if not repair:
                return None
            try:
                repair.validate(candidate)
            except InvalidClaimRepair:
                return None
            return repair, prior
        run_id = owner.get("parent_run_id")
    return None


async def retry_report_review(state, thread_id, parent, attempt):
    """Resume a saved review, or explicitly revise a rejected draft and audit it."""
    previous = deepcopy(state["report_reviews"][-1])
    revision_parent = previous
    original = EventIdentity(thread_id, parent["run_id"], state["active_research_id"], state["active_turn_id"])
    candidate = load_report_candidate(original, parent["attempt_id"], previous)
    if candidate is None:
        raise SubmissionConflict("report_candidate_unavailable")
    recorder = ReportRecorder.create(state)
    recorder.start()
    published = False
    draft_complete = False
    writer_requests = 0
    reviews = list(state["report_reviews"])
    context = ReportReviewContext()
    original_sha = previous.get("revision_of_report_sha256") or previous["report_sha256"]
    correction_for_revision = previous.get("required_supplemental_correction")
    recheck_labels = needs_label_recheck(candidate, previous)
    manual = bool(
        previous["status"] == "completed" and previous.get("passed") is False
        and not recheck_labels
        and (previous.get("issues") or previous.get("issue_set")) and not attempt.get("supplemental_evidence")
        and not correction_for_revision
        and not (previous.get("rejected_source_support")
                 and can_complete_release_excerpts(candidate, state, previous["rejected_source_support"]))
    )
    accepted_action = (atlas_run_config() or {}).get("metadata", {}).get("atlas_report_action")
    if accepted_action is not None and accepted_action != "revise_report":
        manual = False
    # A legacy number can now identify a different table cell or sentence.
    # Preserve the old decision for history but never use it to pick edit targets.
    reparse = bool(manual and (
        (previous.get("claim_parser_version") != CLAIM_PARSER_VERSION
         and legacy_report_claims(candidate) != report_claims(candidate))
        or (previous.get("scope_review_version") != SCOPE_REVIEW_VERSION
            and any(claim.kind == "scope_candidate" for claim in parse_claims(candidate)))
        or scope_candidates_to_recheck(candidate, previous)
        or needs_programmatic_recheck(candidate, state, previous)
    ))
    if manual or recheck_labels:
        # Same accepted checkpoint, user scope, model revision and source archive.
        # Unverified or edited claims must still be audited.
        context.previous_conditions = previous
    steps = report_review_step_store(state, candidate)
    report_state = {
        **state,
        "coverage_requirements": confirmed_directions(state),
        "_report_task_replies": report_task_replies(state),
        "_report_review_context": context,
        "_writer_ranges": previous.get("writer_ranges", []),
    }
    from deep_research.research_tasks import report_task_records
    report_state["task_records"] = report_task_records(state)
    retain_candidate(report_state, candidate, previous, previous["writing_attempt_id"], identity={
        "report_run_id": parent["run_id"], "report_turn_id": state.get("active_turn_id", ""),
        "report_attempt_id": parent["attempt_id"],
    })
    if not manual and not correction_for_revision and not attempt.get("supplemental_evidence"):
        restored = restore_claim_revision(report_state, thread_id, parent, candidate)
        if restored:
            report_state["_claim_repair"], context.previous_conditions = restored

    async def audit(report, *, supplement=None, correction=None):
        context.saved_step = report_review_step_store(state, report)
        context.pending_step = None
        report_state["_previous_report_review"] = revision_parent
        decision = await review_report(writer, report_state, report, supplement=supplement)
        local_repair = report_state.get("_claim_repair")
        if manual and failure_target == "revision_review" and local_repair:
            # These positions/indexes describe the parent edit plan, never a
            # replacement for the fresh audit's findings or verification counts.
            decision["deferred_revision_claim_ids"] = list(local_repair.deferred_claim_ids)
            decision["deferred_revision_issue_indexes"] = list(local_repair.deferred_issue_indexes)
        if correction and decision["passed"]:
            proof = correction["source"]
            if not any(
                item["claim_id"] == correction["claim_id"] and item["claim_sha256"] != correction["claim_sha256"]
                and any(
                    (anchor["url"], anchor["body_sha256"]) == (proof["url"], proof["body_sha256"])
                    for anchor in item["evidence"]
                )
                for item in decision.get("source_support", [])
            ):
                decision["passed"] = False
                message = "修订后的断言未绑定相应的补充来源。"
                issues = decision.get("issues", [])
                issue_ids = decision.get("issue_claim_ids", [])
                if len(issue_ids) != len(issues):
                    issue_ids = [0] * len(issues)
                decision["issues"] = [*issues, message][:12]
                decision["issue_claim_ids"] = [*issue_ids, 0][:12]
                if isinstance(decision.get("verification_summary"), dict):
                    summary = dict(decision["verification_summary"])
                    findings = list(summary.get("findings", []))
                    finding = {"claim_id": 0, "message": message}
                    if finding not in findings:
                        findings.append(finding)
                    summary["findings"] = findings
                    decision["verification_summary"] = summary
        reviews.append(review_record(report, recorder.writing_attempt_id, {
            "status": "completed", **decision,
            **({"revision_of_report_sha256": revision_parent["report_sha256"]}
               if manual and failure_target == "revision_review" else {}),
            **({"revision_of_report_sha256": original_sha,
                "required_supplemental_correction": correction} if correction else {}),
        }))
        reviews[-1] = retain_candidate(report_state, report, reviews[-1], recorder.writing_attempt_id, identity={
            "report_run_id": recorder.identity.run_id, "report_turn_id": recorder.identity.turn_id,
            "report_attempt_id": recorder.attempt_id,
        }, parent_sha256=revision_parent["report_sha256"] if failure_target == "revision_review" else None,
            edited_ids=local_repair.spans if local_repair and failure_target == "revision_review" else ())
        return reviews[-1]

    failure_target = "review"
    try:
        recorder.delta(candidate)
        recorder.emit("finished", sha256=previous["report_sha256"])
        draft_complete = True
        writer = selected_model("FINAL_REPORT", writer_model)
        decision = previous if manual and not reparse else await audit(
            candidate, supplement=attempt.get("supplemental_evidence"), correction=correction_for_revision,
        )
        first_decision = revision_parent = decision
        correction = decision.get("supplemental_correction")
        # A fresh same-draft review cannot grant permission to change the text.
        # Only the accepted supplement operation also authorizes its correction.
        revision_limit = 2 if manual else (1 if correction and attempt.get("supplemental_evidence") else 0)
        writer_requests, repair = 0, None
        for revision in range(revision_limit):
            if decision["passed"] or (revision and (writer_requests != 1 or not repair)):
                break
            revision_parent = decision
            if manual:
                try:
                    repair = next_revision(report_state, candidate, decision,
                                           previous=first_decision if revision else None)
                except RevisionStopped as stopped:
                    if decision is previous:
                        reviews.append({**previous, "writing_attempt_id": recorder.writing_attempt_id})
                        retain_candidate(report_state, candidate, reviews[-1], recorder.writing_attempt_id, identity={
                            "report_run_id": recorder.identity.run_id, "report_turn_id": recorder.identity.turn_id,
                            "report_attempt_id": recorder.attempt_id,
                        })
                    report_state.update(stop_report_versions(report_state, stopped.reason))
                    break
            else:
                if not can_verify_revision(report_state, candidate, decision):
                    report_state.update(stop_report_versions(report_state, "review_budget"))
                    break
                repair = None
            correction_for_revision = correction
            failure_target = "revision"
            original_attempt = recorder.writing_attempt_id
            prefix = f"supplement_revision:{attempt['run_id']}"
            if revision:
                prefix += ":remaining"
            recorder.start()
            draft_complete = False
            if saved := steps(prefix + ":finished"):
                revised = saved["report"]
                writer_requests = saved.get("writer_requests", 2)
                if (revision or "parent_sha256" in saved) and saved.get("parent_sha256") != revision_parent["report_sha256"]:
                    raise SubmissionConflict("report_revision_changed")
                if hashlib.sha256(revised.encode()).hexdigest() != saved["sha256"]:
                    raise SubmissionConflict("report_revision_changed")
                if revision or saved.get("repaired_claim_ids"):
                    if not repair or saved.get("repaired_claim_ids") != list(repair.spans):
                        raise SubmissionConflict("report_revision_changed")
                    repair.validate(revised)
                elif repair and "writer_ranges" in saved:
                    raise SubmissionConflict("report_revision_changed")
                else:
                    repair = None
                if "writer_ranges" in saved:
                    restore_writer_ranges(report_state, saved)
                recorder.delta(revised)
            else:
                # Claim the write before calling the gateway. If a process dies
                # mid-write, a resumed run can never issue a second generation.
                if not steps(prefix + ":started", {"writing_attempt_id": recorder.writing_attempt_id}):
                    raise SubmissionConflict("report_revision_receipt_unknown")
                messages = repair or targeted_revision(report_state, candidate, decision)
                status = CallStatus("model", 2 if manual and not revision else 1, "report_generation")
                try:
                    if repair and repair.strategy == "citation_repair":
                        revised = repair.citation_report
                        repair.validate(revised)
                        recorder.delta(revised)
                    elif repair and repair.scope_edit:
                        revised = repair.merge([repair.scope_edit])
                        recorder.delta(revised)
                    else:
                        with status.reading():
                            revised = await write_report_draft(writer, messages, recorder, status=status)
                except (RepeatedModelReasoning, InvalidClaimRepair) as exc:
                    if not manual or revision or recorder.offset:
                        raise
                    recorder.emit("failed")
                    recorder.start()
                    retry_message = HumanMessage(content="直接按要求返回局部修改的 JSON，不解释过程。" if repair
                                                 else "直接给出精简的完整修订稿，按用户所问逐项回答，不复述审核过程。")
                    if repair and isinstance(exc, InvalidClaimRepair):
                        retry_message = HumanMessage(content=(
                            f"前次修改未通过结构校验（{exc.diagnostics['repair_error_code']}）。重新按原要求返回完整 JSON。每项必须改动，"
                            "仅返回所列编号，一项一句，保留原有引用及其顺序，勿补充其他编号或分句。"
                        ))
                    retry_messages = repair.retry(retry_message) if repair else [*messages, retry_message]
                    with status.reading():
                        revised = await write_report_draft(writer, retry_messages, recorder, status=status)
                writer_requests = status.attempt
                if repair:
                    repair.bind(report_state)
                if not steps(prefix + ":finished", {
                    "report": revised,
                    "sha256": hashlib.sha256(revised.encode()).hexdigest(),
                    "parent_sha256": revision_parent["report_sha256"],
                    "writer_requests": writer_requests,
                    "writing_attempt_id": recorder.writing_attempt_id,
                    "writer_ranges": report_state["_writer_ranges"],
                    **({"repaired_claim_ids": list(repair.spans)} if repair else {}),
                }):
                    raise SubmissionConflict("report_revision_changed")
            if saved and repair:
                if "writer_ranges" in saved:
                    report_state["_claim_repair"] = repair
                else:
                    repair.bind(report_state)
            candidate = revised
            recorder.emit("finished", sha256=hashlib.sha256(candidate.encode()).hexdigest())
            draft_complete = True
            failure_target = "revision_review"
            running = review_record(candidate, recorder.writing_attempt_id, {
                "status": "running", "revision_of_report_sha256": revision_parent["report_sha256"],
            })
            retain_candidate(report_state, candidate, running, recorder.writing_attempt_id, identity={
                "report_run_id": recorder.identity.run_id, "report_turn_id": recorder.identity.turn_id,
                "report_attempt_id": recorder.attempt_id,
            }, parent_sha256=revision_parent["report_sha256"], edited_ids=repair.spans if repair else ())
            decision = await audit(candidate, correction=correction)
        if decision["passed"] and report_citations_within_sources(
                candidate, state.get("sources", []), source_evidence=state.get("source_evidence", [])):
            errors = [
                error for error in state.get("research_errors", [])
                if error.get("code") not in {"report_failed", "report_generation_failed"}
                or error.get("node") != "final_report_generation"
            ]
            identity = {
                "report_run_id": recorder.identity.run_id,
                "report_turn_id": recorder.identity.turn_id,
                "report_attempt_id": recorder.attempt_id,
                "report_writing_attempt_id": recorder.writing_attempt_id,
            }
            published = True
            return complete_report(report_state, candidate, identity, reviews, errors)
    except Exception as exc:
        _log_report_failure(exc)
        if failure_target == "revision":
            if manual and revision_parent is previous:
                # The new journal owns the replayed draft, even if revision failed mid-stream.
                reviews.append({**previous, "writing_attempt_id": original_attempt})
            reviews[-1]["revision_failure"] = {
                "error_type": type(exc).__name__, "writing_attempt_id": recorder.writing_attempt_id,
                **({"reason": str(exc)} if isinstance(exc, SubmissionConflict) else {}),
                **({"diagnostics": exc.diagnostics} if isinstance(exc, InvalidClaimRepair) else {}),
            }
            report_state.update(stop_report_versions(report_state, "writing_failed"))
        else:
            reviews.append(review_record(candidate, recorder.writing_attempt_id, {
                "status": "unavailable", "error_type": type(exc).__name__,
                "writer_ranges": report_state.get("_writer_ranges", []),
                **({"revision_of_report_sha256": revision_parent["report_sha256"]}
                   if manual and failure_target == "revision_review" else
                   {"revision_of_report_sha256": original_sha} if previous.get("revision_of_report_sha256") else {}),
                **({"revision_of_report_sha256": original_sha,
                    "required_supplemental_correction": correction_for_revision} if correction_for_revision else {}),
                **({"diagnostics": exc.diagnostics} if isinstance(exc, (ReportReviewBudgetError, ReportReviewFormatError, ReportReviewRequestError, InvalidClaimRepair)) else {}),
            }))
            if draft_complete:
                retain_candidate(report_state, candidate, reviews[-1], recorder.writing_attempt_id, identity={
                    "report_run_id": recorder.identity.run_id, "report_turn_id": recorder.identity.turn_id,
                    "report_attempt_id": recorder.attempt_id,
                }, parent_sha256=revision_parent["report_sha256"] if manual and failure_target == "revision_review" else None)
            report_state.update(stop_report_versions(report_state, unavailable_review_reason(reviews[-1])))
    finally:
        if not published and not draft_complete:
            recorder.emit("failed")
        recorder.close()
    selection = report_state.get("report_selection", {})
    if selection and not selection.get("stop_reason"):
        report_state.update(stop_report_versions(report_state, "write_limit" if writer_requests >= 2
                                                else unactionable_revision_reason(reviews[-1])))
    return {"research_status": "partial", "research_phase": "writing", "report_reviews": reviews,
            **report_version_state(report_state)}


def complete_report(state, report, report_identity, reviews, errors):
    # A failed optional edit must not supply the publication proof or task coverage.
    published = [item for item in reviews if item.get("writing_attempt_id") == report_identity.get("report_writing_attempt_id")]
    errors, supervisor = reconcile_coverage(state, published, errors)
    coverage = state.get("research_coverage")
    from deep_research.research_budget import policy_for
    restricted = isinstance(coverage, dict) and coverage.get("complete") is False
    if policy_for(state):
        restricted = not isinstance(coverage, dict) or coverage.get("version") != 1 or coverage.get("complete") is not True
    if restricted and supervisor == "completed":
        supervisor = "partial"
    light = report_operation_policy(state) == 2
    outcome = None
    if light and not state.get("workflow_binding"):
        from deep_research.research_outcome import assess_light_research
        outcome = assess_light_research(coverage=coverage, records=state.get("task_records", []), errors=errors,
            has_materials=bool(any(is_research_note(note) for note in state.get("notes", [])) or has_compression_fallback(state)),
            coverage_required=bool(policy_for(state)), expected_ids=[row["id"] for row in confirmed_directions(state)],
            owner=state.get("active_research_id") or state.get("research_id"), report_complete=bool(report.strip()))
        supervisor, errors = outcome["supervisor_status"], outcome["research_errors"]
    return {
        "final_report": "" if light else report,
        "report_reviews": reviews,
        **report_version_state(state),
        **report_identity,
        "report_research_id": "" if light else state.get("active_research_id", ""),
        "research_status": outcome["research_status"] if outcome else "partial"
        if errors or supervisor != "completed"
        else "succeeded",
        # Published workflows own this field at the supervisor node. Keep its
        # historical outcome there and expose the verified resolution in reviews.
        **({"supervisor_status": supervisor}
           if supervisor != state.get("supervisor_status") and not state.get("workflow_binding") else {}),
        "research_phase": outcome["research_phase"] if outcome else "complete",
        "research_errors": errors,
        "messages": [] if light else [AIMessage(content=report, name="final_report")],
    }


deep_researcher_builder = StateGraph(AgentState, input_schema=AgentInputState)
deep_researcher_builder.add_node("prepare_research", prepare_research)
deep_researcher_builder.add_node("clarify_with_user", clarify_with_user)
deep_researcher_builder.add_node("write_research_brief", write_research_brief)
deep_researcher_builder.add_node("supervisor_subgraph", supervisor_subgraph)
deep_researcher_builder.add_node("final_report_generation", final_report_generation)
deep_researcher_builder.add_edge(START, "prepare_research")
deep_researcher_builder.add_edge("final_report_generation", END)
agent = deep_researcher_builder.compile()
