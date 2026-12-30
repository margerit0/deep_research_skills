"""Real isolated task records and public reads for the T16 workbench fixture."""

import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace

from langchain_core.messages import AIMessage, HumanMessage

from deep_research import submission_api
from deep_research.research_tasks import ResearchTasks, read_tasks
from deep_research.submission_journal import SubmissionJournal
from tests.offline_isolation import counters


def test_t16_actual_public_receipts_keep_refusals_separate_from_task_outcomes(tmp_path, monkeypatch):
    cases = []
    for last_status in ("completed", "failed", "receipt_unknown", "awaiting_input"):
        journal = SubmissionJournal(tmp_path / f"{last_status}.sqlite3")
        record = journal.reserve("t16-synthetic-thread", "t16-synthetic-turn", {
            "research_id": "t16-synthetic-research", "text": "合成场馆研究", "expected_turn_id": None,
        })
        calls = [{"id": f"planned-{index}", "name": "ConductResearch", "args": {
            "research_topic": f"合成计划 {index + 1}", "direction_ids": ["opening-hours"],
        }} for index in range(9)]
        decision = AIMessage(content="", tool_calls=calls)
        state = {
            "active_research_id": record["research_id"], "active_turn_id": record["turn_id"],
            "research_id": record["research_id"], "research_status": "running", "research_phase": "research",
            "messages": [HumanMessage(id=record["turn_id"], content=record["payload"]["text"])],
            "supervisor_messages": [decision], "research_brief": "合成场馆开放时间",
            "notes": [], "sources": [], "research_errors": [],
        }
        tasks = ResearchTasks(journal, record["thread_id"], record, state)
        tasks.save_decision(1, decision, calls)
        for index, call in enumerate(calls):
            task_id = tasks.task_id(1, call["id"])
            if index < 5:
                tasks.reject_pending(task_id, {
                    "failure_reason": "scope_not_authorized" if index < 3 else "follow_up_not_authorized",
                })
                continue
            assert tasks.claim(task_id)[0] == "running"
            status = last_status if index == 8 else "completed"
            result = {"compressed_research": f"合成派发 {index - 4} 的已确认笔记。"} if status == "completed" else {}
            if status == "failed":
                result["research_errors"] = [{"code": "researcher_failed", "message": "合成派发实际失败。"}]
            elif status == "awaiting_input":
                result["clarification_question"] = "请补充合成场馆适用范围。"
            tasks.finish(task_id, status, result)
        tasks.snapshot()
        records = tasks.records()
        refusals = tasks.rejected_plans()
        assert len(records) == 4
        assert len(refusals) == 5
        assert {row["status"] for row in records} == {"completed", last_status}
        assert sorted(row["reason"] for row in refusals) == ["follow_up_not_authorized"] * 2 + ["scope_not_authorized"] * 3
        state["notes"] = [row["result"]["compressed_research"] for row in records if row["status"] == "completed"]
        attempt = record["attempts"][-1]
        journal.enter_node(attempt["run_id"], record["thread_id"], "supervisor_subgraph", state)
        record = journal.get(record["thread_id"], record["turn_id"])
        run = {
            "thread_id": record["thread_id"], "run_id": attempt["run_id"], "status": "running",
            "metadata": {"atlas_research_id": record["research_id"], "atlas_turn_id": record["turn_id"]},
        }
        conn = SimpleNamespace(store={"threads": [{"thread_id": record["thread_id"]}], "runs": [run]})
        snapshot = SimpleNamespace(
            values=state, next=("supervisor_subgraph",), metadata={"run_id": attempt["run_id"]},
            config={"configurable": {"checkpoint_id": "t16-synthetic-running-checkpoint"}},
        )

        async def read(*_):
            return snapshot

        monkeypatch.setattr(submission_api, "get_submission_journal", lambda: journal)
        monkeypatch.setattr(submission_api, "get_event_journal", lambda: None)
        monkeypatch.setattr(submission_api, "read_snapshot", read)
        payload = asyncio.run(submission_api.receipt(conn, record))
        assert payload["status"] == "accepted"
        assert payload["recovery"] == {"allowed": False, "reason": "execution_active"}
        assert payload["tasks"] == read_tasks(journal, record["thread_id"], record["research_id"], turn_id=record["turn_id"])
        assert len(payload["tasks"]) == 4
        assert [row["status"] for row in payload["tasks"]] == ["completed"] * 3 + [last_status]
        assert not {row["id"] for row in payload["tasks"]} & {row["plan_id"] for row in refusals}
        assert journal.get(record["thread_id"], record["turn_id"])["attempts"] == record["attempts"]
        assert conn.store["runs"] == [run]
        cases.append({
            "last_status": last_status, "rejected_plan_count": len(refusals), "dispatched_task_count": len(records),
            "rejected_plan_ids": [row["plan_id"] for row in refusals], "receipt": payload,
        })
    boundary = counters()
    assert boundary["blocked_connections"] == boundary["blocked_storage_attempts"] == boundary["real_external_requests"] == 0
    if output := os.environ.get("STABILIZE_T16_EVIDENCE"):
        destination = Path(output).resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps({
            "version": 1, "synthetic": True,
            "provenance": "ResearchTasks.save_decision/reject_pending/claim/finish/snapshot + submission_api.receipt",
            "runtime_substitute": "read-only synthetic native run and checkpoint; no dispatch or model transport",
            "isolation": boundary, "cases": cases,
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
