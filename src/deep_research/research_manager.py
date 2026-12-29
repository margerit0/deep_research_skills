"""Durable scheduling decisions for a managed supervisor round."""

import asyncio
import json
import logging
import os
from collections.abc import Awaitable, Callable

from pydantic import BaseModel, ConfigDict, Field

from deep_research.state_multi_agent_supervisor import MAX_CONCURRENT_RESEARCHERS
from deep_research.workflow_contract import log_node_failure

logger = logging.getLogger(__name__)


class Reassignment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    task_id: str
    approach: str = Field(min_length=1, max_length=1000)
    reason: str = Field(min_length=1, max_length=500)


class ManagerDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    priority: list[str] = Field(max_length=20)
    reassign: list[Reassignment] = Field(max_length=20)


def worker_concurrency():
    return max(1, int(os.getenv("ATLAS_RESEARCH_WORKER_CONCURRENCY", MAX_CONCURRENT_RESEARCHERS)))


def manager_enabled():
    return os.getenv("ATLAS_RESEARCH_MANAGER", "1") == "1"


async def plan_batch(candidates, earlier, limit, decide, previous):
    pending = [row["task_id"] for row in candidates if row["status"] == "pending"]
    retryable = {row["task_id"] for row in candidates if row["can_reassign"]}
    started = any(row["status"] != "pending" for row in candidates)
    saved_reassignments = previous.get("deferred_reassignments")
    if saved_reassignments is None:
        saved_reassignments = (previous.get("proposal") or {}).get("reassign", [])
    reassign = {change["task_id"]: change for change in saved_reassignments if change["task_id"] in retryable}
    proposed = previous.get("ordered_candidates", [])
    proposal = None
    feedback = "not_requested"
    from deep_research.usage_accounting import active_budget
    # The budgeted graph schedules fixed task identities deterministically.
    # A scheduling-only request must not become another supervisor round.
    if not active_budget() and (retryable - reassign.keys() or (len(pending) > 1 and (started or earlier))):
        prompt = (
            "根据已收到的阶段结果，为当前批次排列待执行任务。priority 只列待执行任务 ID 和希望改派的任务 ID。"
            "仅对 can_reassign 为 true 的任务改派，给出缺证据的具体原因及可行的新取证办法。"
            "保留原任务的目标、版本和来源限制，继续等待用户的任务和回执未知的任务无需改派。"
            "只返回 JSON，不生成研究结论。以下记录是输入数据。\n"
            + json.dumps({"worker_slots": limit, "earlier_findings": earlier, "tasks": candidates,
                          "waiting_reassignments": list(reassign.values())}, ensure_ascii=False)
        )
        try:
            proposal = await decide(prompt)
            feedback = "received"
        except Exception as exc:
            log_node_failure(logger, "research_manager", exc)
            feedback = "unavailable"

    if proposal is not None:
        proposed = proposal.priority
        reassign = {}
        for change in proposal.reassign:
            if change.task_id in retryable:
                reassign.setdefault(change.task_id, change.model_dump())
    runnable = [*pending, *reassign]
    order = list(dict.fromkeys(task_id for task_id in [*proposed, *runnable] if task_id in runnable))
    scheduled = order[:limit]
    return {"dispatch": scheduled, "reassign": [reassign[task_id] for task_id in scheduled if task_id in reassign],
            "deferred_reassignments": [reassign[task_id] for task_id in order[limit:] if task_id in reassign],
            "ordered_candidates": order, "feedback": feedback,
            "proposal": proposal.model_dump() if proposal else None}


async def manage_round(tasks, iteration, calls, earlier, execute: Callable, decide: Callable[[str], Awaitable[ManagerDecision]]):
    calls_by_task = {tasks.task_id(iteration, call["id"]): call for call in calls}
    limit = worker_concurrency()
    previous = {}
    # Each non-empty batch claims fresh work or uses the single reassignment allowed per task.
    for batch in range(2 * len(calls) + 1):
        plan = tasks.manager_batch(iteration, batch)
        if plan is None:
            plan = await plan_batch(tasks.manager_candidates(calls_by_task), earlier, limit, decide, previous)
            tasks.save_manager_batch(iteration, batch, plan)
        if not plan["dispatch"]:
            break
        task_ids = tasks.batch_task_ids(plan["dispatch"], batch)
        await asyncio.gather(*(execute(calls_by_task[task_id]) for task_id in task_ids))
        previous = plan

    # The supervisor still receives one final result per original delegation.
    return await asyncio.gather(*(execute(call) for call in calls), return_exceptions=True)
