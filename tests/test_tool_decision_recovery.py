"""Crash boundaries, lease fencing and local replay without another paid send."""

from concurrent.futures import ThreadPoolExecutor
import json

import pytest


@pytest.mark.parametrize("changed", ["constraints", "history"])
def test_s16_recovery_cannot_replace_saved_scope_or_worker_goal_before_sending(tmp_path, monkeypatch, changed):
    import asyncio
    from copy import deepcopy
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from langchain_core.messages import messages_to_dict
    from deep_research import multi_agent_supervisor as supervisor
    from tests.question_plan_fixtures import persisted_tasks
    state, _, _, tasks, _, calls = persisted_tasks(tmp_path)
    call = calls[0]
    saved = {"recovery": "research", "constraints": deepcopy(state["research_constraints"]),
             "history": messages_to_dict([HumanMessage(content=call["args"]["research_topic"])]),
             "sources": [], "source_evidence": []}
    if changed == "constraints":
        saved["constraints"]["required_skills"] = ["unapproved-method"]
    else:
        saved["history"] = messages_to_dict([HumanMessage(content="replaced objective")])
    monkeypatch.setattr(tasks, "claim", lambda _: ("running", saved, "恢复此任务"))
    model = AsyncMock(side_effect=AssertionError("corrupt recovery must send nothing"))
    monkeypatch.setattr(supervisor, "researcher_agent", SimpleNamespace(ainvoke=model))
    with pytest.raises(SubmissionConflict, match="research_task_plan_context_changed"):
        asyncio.run(supervisor.investigate(state, call, tasks))
    model.assert_not_awaited()


def test_s15_plan_insert_and_decision_settlement_share_one_transaction(tmp_path):
    from deep_research.agent_tool_calls import ToolBatch
    from deep_research.multi_agent_supervisor import admitted_delegations
    from tests.question_plan_fixtures import confirm, delegations, question_proposal
    state, _ = confirm(question_proposal())
    journal = SubmissionJournal(tmp_path / "plan-atomic.sqlite3")
    record = journal.reserve("thread", "confirmed", {"research_id": state["research_id"],
        "text": "public synthetic confirmation", "expected_turn_id": None}, state["effective_config"])
    with journal.connection() as db:
        db.execute("UPDATE attempts SET owner_id=?", (INSTANCE_ID,))
    tasks = ResearchTasks(journal, "thread", record, state)
    batch, admitted, rejected = admitted_delegations(state, ToolBatch(delegations(state)[:1]), 1, tasks)
    assert not rejected
    response = AIMessage(content="", tool_calls=batch.calls, response_metadata={"atlas_task_plans": batch.plans})
    messages = [HumanMessage(content=state["research_brief"])]
    with scope(state, journal, record):
        decision = ToolDecision("SUPERVISOR", "supervisor_decision", "supervisor:1", messages, dimension="supervisor")
        with decision, request_attempt(messages="one physical request") as usage:
            usage.observe(AIMessage(content="", usage_metadata={"input_tokens": 4, "output_tokens": 2, "total_tokens": 6}))
        decision.save_validated(response)
        with journal.connection() as db:
            db.execute("CREATE TRIGGER fail_plan BEFORE INSERT ON research_task_plans BEGIN SELECT RAISE(ABORT, 'injected plan insert'); END")
        with pytest.raises(Exception, match="injected plan insert"):
            tasks.save_decision(1, response, admitted, tool_decision=decision)
        with journal.connection() as db:
            assert all(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
                       for table in ("research_rounds", "research_tasks", "research_task_plans"))
            assert db.execute("SELECT count(*) FROM research_usage_attempts").fetchone()[0] == 1
            db.execute("DROP TRIGGER fail_plan")
        tasks.save_decision(1, response, admitted, tool_decision=decision)
        tasks.save_decision(1, response, admitted, tool_decision=decision)
    assert tasks.execution_plan(tasks.task_id(1, admitted[0]["id"])) == batch.plans[admitted[0]["id"]]
    with journal.connection() as db:
        assert db.execute("SELECT count(*) FROM research_usage_attempts").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM research_task_plans").fetchone()[0] == 1


def test_s15_s17_new_plan_is_shared_by_queue_and_restart_and_unknown_is_not_replayed(tmp_path):
    from copy import deepcopy
    from deep_research.research_worker_queue import claim_next, delivery, enqueue
    from deep_research.research_plan import verify_plan
    from tests.question_plan_fixtures import persisted_tasks
    state, journal, record, tasks, response, calls = persisted_tasks(tmp_path)
    jobs = []
    for call in calls:
        plan = response.response_metadata["atlas_task_plans"][call["id"]]
        task_id = tasks.task_id(1, call["id"])
        assert tasks.execution_plan(task_id) == plan
        payload = {"call": {key: value for key, value in call.items() if key != "_execution_plan"},
                   "plan": plan, "state": {key: value for key, value in state.items() if key != "messages"}}
        jobs.append(enqueue(tasks, task_id, payload, 1))
        assert enqueue(tasks, task_id, payload, 1) == jobs[-1]
    reopened = SubmissionJournal(journal.path)
    restarted = ResearchTasks(reopened, "thread", record, deepcopy(state))
    job = claim_next(reopened)
    assert verify_plan(state, job["payload"]["plan"], job["payload"]["call"]) is None
    restarted.finish(job["task_id"], "completed", {"compressed_research": "已核对固定目标"}, job_id=job["id"])
    second = claim_next(reopened)
    with reopened.connection() as db:
        db.execute("UPDATE research_worker_jobs SET lease_until=0 WHERE id=?", (second["id"],))
    assert delivery(reopened, second["id"]) == ("receipt_unknown", {})
    third = claim_next(reopened)
    assert third["task_id"] not in {job["task_id"], second["task_id"]}
    assert restarted.execution_plan(third["task_id"])["objective"] == third["payload"]["call"]["args"]["research_topic"]
    with reopened.connection() as db:
        assert db.execute("SELECT count(*) FROM research_task_plans").fetchone()[0] == 3
        assert db.execute("SELECT count(*) FROM research_usage_attempts").fetchone()[0] == 0


def test_s16_queued_goal_tampering_is_refused_before_worker_claim(tmp_path):
    from deep_research.research_worker_queue import claim_next, delivery, enqueue
    from tests.question_plan_fixtures import persisted_tasks
    state, journal, _, tasks, response, calls = persisted_tasks(tmp_path)
    call = calls[0]
    payload = {"call": {key: value for key, value in call.items() if key != "_execution_plan"},
               "plan": response.response_metadata["atlas_task_plans"][call["id"]],
               "state": {key: value for key, value in state.items() if key != "messages"}}
    job_id = enqueue(tasks, tasks.task_id(1, call["id"]), payload, 1)
    payload["call"]["args"]["research_topic"] = "丢掉原问题后的其他目标"
    with journal.connection() as db:
        db.execute("UPDATE research_worker_jobs SET payload=? WHERE id=?", (json.dumps(payload), job_id))
    assert claim_next(journal) is None
    status, result = delivery(journal, job_id)
    assert status == "rejected" and result["dispatch_status"] == "not_dispatched"
    assert result["failure_reason"] == "task_plan_input_changed"
from langchain_core.messages import AIMessage, HumanMessage

from deep_research.agent_tool_calls import validate_tool_calls, validated_response
from deep_research.event_journal import INSTANCE_ID
from deep_research.multi_agent_supervisor import light_supervisor_tool_definitions
from deep_research.research_tasks import ResearchTasks
from deep_research.submission_journal import SubmissionConflict, SubmissionJournal
from deep_research.tool_decision import ToolDecision
from deep_research.usage_accounting import UsageBudgetExceeded, receipt_usage, request_attempt, request_mode, usage_scope
from tests.tool_call_fixtures import completion, delegation, t26_state


def accepted(tmp_path):
    state = t26_state()
    journal = SubmissionJournal(tmp_path / "durable.sqlite3")
    record = journal.reserve("thread", "confirmed", {"research_id": state["research_id"],
        "text": "synthetic scope", "expected_turn_id": None}, state["effective_config"])
    with journal.connection() as db:
        db.execute("UPDATE attempts SET owner_id=?", (INSTANCE_ID,))
    return state, journal, record


def scope(state, journal, record):
    return usage_scope(state, "supervisor", journal=journal, thread_id="thread",
                       run_id=record["attempts"][-1]["run_id"], managed=True)


def resume(state, journal, record):
    record = journal.reserve_recovery(record, "resume", record["attempts"][-1]["run_id"], "checkpoint", "supervisor_subgraph")
    with journal.connection() as db:
        db.execute("UPDATE attempts SET owner_id=? WHERE run_id=?", (INSTANCE_ID, record["attempts"][-1]["run_id"]))
    return record


def first_bad(decision):
    with decision:
        decision.before_attempt()
        with request_attempt(messages="original physical request") as usage:
            usage.observe(AIMessage(content="", usage_metadata={"input_tokens": 7, "output_tokens": 3, "total_tokens": 10}))
        decision.save_batch(validate_tool_calls(AIMessage(content="", tool_calls=[delegation("bad")]), light_supervisor_tool_definitions))


@pytest.mark.parametrize("boundary", ["before_correction", "after_send", "validated"])
def test_s11_recovery_uses_only_proven_unsent_correction_or_saved_decision(tmp_path, boundary):
    state, journal, record = accepted(tmp_path)
    messages = [HumanMessage(content="same original context")]
    with scope(state, journal, record):
        decision = ToolDecision("SUPERVISOR", "supervisor_decision", "supervisor:2", messages, dimension="supervisor")
        first_bad(decision)
        if boundary != "before_correction":
            assert decision.claim_correction()
            if boundary == "after_send":
                with decision, request_mode("correction"):
                    # Process dies after the durable send intention, before any
                    # completion. Deliberately leave this actual attempt open.
                    from deep_research.usage_accounting import _scope
                    current = _scope.get()
                    identifier = current.ledger.start_attempt(current, "supervisor_decision", decision.request_key,
                                                               "model", "same-revision", mode="correction")
                    current.ledger.mark_attempt_sent(current, identifier)
            else:
                with decision, request_mode("correction"), request_attempt(messages="correction") as usage:
                    usage.observe(AIMessage(content="", usage_metadata={"input_tokens": 5, "output_tokens": 2, "total_tokens": 7}))
                decision.save_validated(validated_response(completion(), validate_tool_calls(completion(), light_supervisor_tool_definitions)))
    record = resume(state, journal, record)
    before = receipt_usage(journal, "thread", state["research_id"], record["attempts"][-1]["run_id"])["research_totals"]
    with scope(state, journal, record):
        recovered = ToolDecision("SUPERVISOR", "supervisor_decision", "supervisor:2", messages, dimension="supervisor")
        if boundary == "before_correction":
            assert recovered.allowed and recovered.batch.needs_correction and recovered.remaining == 3
            assert recovered.claim_correction()
            with recovered, request_mode("correction"), request_attempt(messages="one correction") as usage:
                usage.observe(AIMessage(content=""))
            assert not recovered.claim_correction()
        elif boundary == "after_send":
            assert not recovered.allowed and recovered.reason == "request_receipt_unknown"
        else:
            assert recovered.response.tool_calls[0]["name"] == "ResearchComplete"
            recovered.commit(recovered.response)
    after = receipt_usage(journal, "thread", state["research_id"], record["attempts"][-1]["run_id"])["research_totals"]
    assert after["model_requests"] - before["model_requests"] == (1 if boundary == "before_correction" else 0)
    assert after["input_tokens"] == before["input_tokens"]


@pytest.mark.parametrize("boundary", ["decision", "task", "settlement", "after_commit"])
def test_s12_final_decision_task_and_settlement_roll_back_together(tmp_path, boundary, monkeypatch):
    state, journal, record = accepted(tmp_path)
    messages = [HumanMessage(content="atomic input")]
    response = AIMessage(content="", tool_calls=[delegation("valid", "合法独立方向")])
    batch = validate_tool_calls(response, light_supervisor_tool_definitions)
    response = validated_response(response, batch)
    tasks = ResearchTasks(journal, "thread", record, state)
    with scope(state, journal, record):
        decision = ToolDecision("SUPERVISOR", "supervisor_decision", "supervisor:1", messages, dimension="supervisor")
        with decision, request_attempt(messages="physical") as usage:
            usage.observe(AIMessage(content="", usage_metadata={"input_tokens": 4, "output_tokens": 2, "total_tokens": 6}))
        decision.save_validated(response)
        with journal.connection() as db:
            if boundary == "decision":
                db.execute("CREATE TRIGGER fail_decision BEFORE INSERT ON research_rounds BEGIN SELECT RAISE(ABORT, 'injected'); END")
            if boundary == "task":
                db.execute("CREATE TRIGGER fail_task BEFORE INSERT ON research_tasks BEGIN SELECT RAISE(ABORT, 'injected'); END")
        original = decision.ledger.change_in_connection
        if boundary == "settlement":
            def interrupted(*args, **kwargs):
                original(*args, **kwargs)
                raise RuntimeError("injected after settlement")
            monkeypatch.setattr(decision.ledger, "change_in_connection", interrupted)
        if boundary == "after_commit":
            tasks.save_decision(1, response, response.tool_calls, tool_decision=decision)
        else:
            with pytest.raises(Exception, match="injected"):
                tasks.save_decision(1, response, response.tool_calls, tool_decision=decision)
        with journal.connection() as db:
            expected = 1 if boundary == "after_commit" else 0
            assert db.execute("SELECT count(*) FROM research_rounds").fetchone()[0] == expected
            assert db.execute("SELECT count(*) FROM research_tasks").fetchone()[0] == expected
            assert db.execute("SELECT state FROM research_tool_decisions").fetchone()[0] == ("finalized" if expected else "validated")
            assert db.execute("SELECT count(*) FROM research_usage_attempts").fetchone()[0] == 1
            db.execute("DROP TRIGGER IF EXISTS fail_decision")
            db.execute("DROP TRIGGER IF EXISTS fail_task")
    monkeypatch.setattr(decision.ledger, "change_in_connection", original)
    record = resume(state, journal, record)
    tasks = ResearchTasks(journal, "thread", record, state)
    def restore():
        with scope(state, journal, record):
            recovered = ToolDecision("SUPERVISOR", "supervisor_decision", "supervisor:1", messages, dimension="supervisor")
            if tasks.decision(1) is None:
                try:
                    tasks.save_decision(1, recovered.response, recovered.response.tool_calls, tool_decision=recovered)
                except UsageBudgetExceeded as exc:
                    assert exc.reason == "tool_decision_not_owned"
            return tasks.decision(1)
    with ThreadPoolExecutor(2) as executor:
        answers = list(executor.map(lambda _: restore(), range(2)))
    assert any(answer is not None for answer in answers)
    assert all(answer is None or answer.tool_calls == response.tool_calls for answer in answers)
    assert tasks.decision(1).tool_calls == response.tool_calls
    with journal.connection() as db:
        assert db.execute("SELECT count(*) FROM research_rounds").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM research_tasks").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM research_usage_attempts").fetchone()[0] == 1
    totals = receipt_usage(journal, "thread", state["research_id"], record["attempts"][-1]["run_id"])["research_totals"]
    assert totals["model_requests"] == 1 and totals["total_tokens"] == 6


def test_s14_expired_owner_and_wrong_input_cannot_finalize_or_send(tmp_path):
    state, journal, record = accepted(tmp_path)
    messages = [HumanMessage(content="original")]
    with scope(state, journal, record):
        decision = ToolDecision("SUPERVISOR", "supervisor_decision", "supervisor:1", messages, dimension="supervisor")
        first_bad(decision)
    record = resume(state, journal, record)
    with scope(state, journal, record):
        with pytest.raises(UsageBudgetExceeded, match="input_changed"):
            ToolDecision("SUPERVISOR", "supervisor_decision", "supervisor:1", [HumanMessage(content="different")])
    with usage_scope(state, "supervisor", journal=journal, thread_id="thread",
                     run_id=record["attempts"][0]["run_id"], managed=True):
        with pytest.raises(UsageBudgetExceeded, match="owner_lost"):
            decision.before_attempt()


@pytest.mark.parametrize("unknown", [False, True])
def test_s13_old_settled_summary_recovers_three_results_without_a_model_request(tmp_path, monkeypatch, unknown):
    import asyncio
    from contextlib import contextmanager
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from deep_research import multi_agent_supervisor as supervisor, research_agent_full as full, research_tasks
    from deep_research.usage_accounting import reserve_operation, mark_dispatched, settle_operation, operation_scope
    from tests.tool_call_fixtures import t26_plan, t26_result
    state, journal, record = accepted(tmp_path)
    tasks = ResearchTasks(journal, "thread", record, state)
    plan = t26_plan()
    tasks.save_decision(1, plan, plan.tool_calls)
    for call in plan.tool_calls:
        task_id = tasks.task_id(1, call["id"])
        tasks.claim(task_id)
        tasks.finish(task_id, "completed", t26_result(call["args"]["research_topic"]))
    with scope(state, journal, record):
        for iteration in (1, 2):
            reservation = reserve_operation("supervisor_decision", f"supervisor:{iteration}", dimension="supervisor")
            mark_dispatched(reservation)
            if iteration == 2 and unknown:
                continue
            with operation_scope("supervisor_decision", f"supervisor:{iteration}"), request_attempt(messages="old physical request") as usage:
                usage.observe(AIMessage(content="", usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}))
            settle_operation(reservation, result={"only": "safe digest, never original tools"})
    diagnosis = research_tasks.decision_recovery_status(journal, record, state)
    assert diagnosis["reason"] == ("request_receipt_unknown" if unknown else "supervisor_decision_not_saved")
    before = receipt_usage(journal, "thread", state["research_id"], record["attempts"][-1]["run_id"])
    assert before["budget"]["supervisor"]["remaining"] == 2
    record = resume(state, journal, record)
    tasks = ResearchTasks(journal, "thread", record, state)
    planner = AsyncMock(side_effect=AssertionError("Old paid decision must not be repeated"))
    monkeypatch.setattr(supervisor, "selected_model", lambda *a, **kw: SimpleNamespace(ainvoke=planner))
    monkeypatch.setattr(supervisor, "current_tasks", lambda: tasks)
    monkeypatch.setattr(research_tasks, "get_submission_journal", lambda: journal)
    monkeypatch.setattr(full, "guard_execution", lambda *_: None)
    @contextmanager
    def capture(_):
        yield tasks
    monkeypatch.setattr(full, "capture_tasks", capture)
    assert research_tasks.can_recover(record, state)
    with scope(state, journal, record):
        result = asyncio.run(full.supervisor_subgraph(state))
    assert result.goto == ("__end__" if unknown else "final_report_generation")
    assert len(result.update["notes"].value) == 3 and len(result.update["sources"]) == 40
    assert planner.await_count == 0
    after = receipt_usage(journal, "thread", state["research_id"], record["attempts"][-1]["run_id"])
    assert after["research_totals"] == before["research_totals"]
    assert result.update["research_stop_reason"] == ("request_receipt_unknown" if unknown else "supervisor_decision_not_saved")
