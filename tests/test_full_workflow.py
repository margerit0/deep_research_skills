"""Checkpointed full-graph tests. All model/search calls are substitutes."""

import asyncio
import hashlib
import json
import os
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage, messages_to_dict
from langgraph.checkpoint.memory import InMemorySaver

for role in (
    "SCOPING",
    "SUPERVISOR",
    "RESEARCHER",
    "SUMMARIZATION",
    "COMPRESSION",
    "FINAL_REPORT",
):
    os.environ.setdefault(f"{role}_MODEL", "dummy/model")
for key in ("LLM_API_KEY", "OPENAI_API_KEY", "TAVILY_API_KEY"):
    os.environ.setdefault(key, "test-key")

from deep_research import atlas_api, model_config, multi_agent_supervisor as supervisor
from deep_research import research_agent_full as full, research_agent_scope as scope
from deep_research import research_agent_skills as worker
from deep_research.research_events import (
    capture_research_events,
    emit_research_event,
    researcher_task,
)
from deep_research.utils import format_search_output
from deep_research.workflow_contract import extract_search_sources, merge_sources
from tests.test_report_streaming import capture  # noqa: F401


SOURCE = {"title": "Source A", "url": "https://example.com/research"}


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    """Keep even configuration capability discovery away from the default store."""
    for variable, filename in (
        ("ATLAS_SUBMISSION_DB", "submissions.sqlite3"),
        ("ATLAS_CONFIG_DB", "configs.sqlite3"),
        ("ATLAS_EVENT_DB", "events.sqlite3"),
        ("ATLAS_REPORT_EVENT_DB", "reports.sqlite3"),
    ):
        monkeypatch.setenv(variable, str(tmp_path / filename))


def invoke(coro):
    return asyncio.run(coro)


def request(topic, research_id, turn_id):
    return {
        "messages": [HumanMessage(content=topic, id=turn_id)],
        "research_id": research_id,
        "turn_id": turn_id,
    }


@pytest.fixture
def harness():
    history = []

    def structured(_model, schema, prompt):
        history.append(prompt)
        if schema is scope.ResearchQuestion:
            return scope.ResearchQuestion(research_brief="Current brief")
        return scope.ClarifyWithUser(
            need_clarification=False, question="", verification="开始研究。"
        )

    async def plan(messages):
        has_result = any(
            isinstance(m, ToolMessage) and m.name == "ConductResearch" for m in messages
        )
        return AIMessage(
            content="",
            tool_calls=[
                {
                    "id": "done" if has_result else "task",
                    "name": "ResearchComplete" if has_result else "ConductResearch",
                    "args": {} if has_result else {"research_topic": "Current topic"},
                }
            ],
        )

    researcher = AsyncMock(
        return_value={
            "compressed_research": "Valid finding [1]",
            "raw_notes": ["Raw A"],
            "sources": [SOURCE],
        }
    )
    writer = AsyncMock(
        return_value=AIMessage(
            content="# Current report\n\nFinding [1].\n\n[1] https://example.com/research"
        )
    )
    planner = AsyncMock(side_effect=plan)
    with (
        patch.object(
            scope, "invoke_with_structured_output_fallback", side_effect=structured
        ) as scoping,
        patch.object(
            supervisor, "supervisor_model_with_tools", SimpleNamespace(ainvoke=planner)
        ),
        patch.object(
            supervisor, "researcher_agent", SimpleNamespace(ainvoke=researcher)
        ),
        patch.object(full, "writer_model", SimpleNamespace(ainvoke=writer)),
        patch.object(full, "review_report", AsyncMock(return_value={"passed": True, "issues": []})),
    ):
        yield SimpleNamespace(
            graph=full.deep_researcher_builder.compile(checkpointer=InMemorySaver()),
            config={"configurable": {"thread_id": "checkpoint-test"}},
            scoping=scoping,
            researcher=researcher,
            writer=writer,
            planner=planner,
            history=history,
        )


def test_scoping_proposal_waits_until_explicit_confirmation(harness, monkeypatch):
    from deep_research import scoping_service as service
    from deep_research.scoping_contract import Start, Edit
    op = Start(version=1, action="start")
    monkeypatch.setattr(full, "atlas_run_config", lambda: {"managed": True})
    monkeypatch.setattr(service, "accepted", lambda *_: op)
    monkeypatch.setattr(full, "ScopingEvents", Mock())
    def decide(schema, prompt):
        return schema(action="ready", queries=[], read_ids=[], notice=None, objects=[],
                      directions=[dict(id="d", title="架构", checked=True),
                                  dict(id="price", title="价格", checked=True)], excluded=[])
    decision = Mock(side_effect=decide)
    monkeypatch.setattr(service, "decide", decision)
    def submit(text, turn):
        return invoke(harness.graph.ainvoke(request(text, "r", turn), harness.config))
    first = submit("比较架构", "p")
    assert first["scoping"]["status"] == "ready" and first["research_status"] == "awaiting_input"
    op = Edit(version=1, action="revise", base_turn_id="p", selection=dict(
        objects={}, direction_ids=["d"], custom_directions=["工具调度"]))
    second = submit("开始，只看底层架构", "p2")
    assert second["research_status"] == "awaiting_input"
    harness.scoping.assert_not_called()
    harness.planner.assert_not_awaited()
    harness.writer.assert_not_awaited()
    op = op.model_copy(update={"action": "confirm", "base_turn_id": "p2"})
    from deep_research.accepted_research_scope import direction_id
    hplan = AIMessage(content="", tool_calls=[{
        "id": "scoped-task", "name": "ConductResearch", "args": {
            "research_topic": "核对已确认的架构方向", "direction_ids": [direction_id("架构")]}}])
    harness.planner.side_effect = [hplan, AIMessage(content="", tool_calls=[{
        "id": "scoped-done", "name": "ResearchComplete", "args": {}}])]
    final = submit("确认并开始研究", "p3")
    assert final["research_status"] == "succeeded"
    assert "架构、工具调度" in final["research_brief"] and "明确排除：价格" in final["research_brief"]
    assert "确认并开始研究" not in final["user_requirements"] and decision.call_count == 2
    op = None
    fresh = invoke(harness.graph.ainvoke(request("新问题", "new", "p4"), harness.config))
    assert fresh["scoping"] is None


def test_confirmed_scope_rejects_excluded_tasks_before_actual_worker(harness, monkeypatch):
    """L1: borrowing a selected direction does not authorize another object."""
    from tests.evidence_control_fixtures import baseline, confirmed_state
    from deep_research.scoping_service import confirmed_requirements
    fixture = baseline()
    state = confirmed_state()
    state["messages"] = [HumanMessage(content=state["user_requirements"])]
    effective, fixed, constraints = confirmed_requirements(state)
    state.update(user_requirements=effective, research_brief=fixed, research_constraints=constraints)
    for index, args in enumerate(fixture["unsafe_delegations"]):
        call = {"id": f"excluded-{index}", "name": "ConductResearch",
                "args": {key: value for key, value in args.items() if key != "task_id"}}
        status, result = invoke(supervisor.execute_research(state, call, None))
        assert status == "rejected" and result["failure_reason"] == "scope_not_authorized"
        assert result["dispatch_status"] == "not_dispatched" and not result.get("research_errors")
    harness.researcher.assert_not_awaited()
    call = {"id": "accepted", "name": "ConductResearch", "args": {
        "research_topic": "核对 Beta Desktop 的版本变化与运行形态；独立调查 Beta Terminal 的安装与命令",
        "direction_ids": [fixture["tasks"][0]["direction_ids"][0]]}}
    status, _ = invoke(supervisor.execute_research(state, call, None))
    assert status == "completed"
    actual = harness.researcher.await_args.args[0]
    assert "Beta Desktop 的版本变化与运行形态" in actual["research_topic"]
    assert "独立调查 Beta Terminal" not in actual["research_topic"]
    assert actual["research_constraints"]["accepted_scope"] == constraints["accepted_scope"]


def test_report_approval_does_not_clear_independent_research_limits(harness):
    """L4: report proof and direction coverage retain independent meaning."""
    state = {"active_research_id": "limited", "supervisor_status": "completed",
             "research_coverage": {"version": 1, "complete": False, "directions": []}}
    result = full.complete_report(state, "已核验的正文", {}, [{"passed": True}], [])
    assert result["final_report"] == "已核验的正文" and result["research_status"] == "partial"
    assert result["supervisor_status"] == "partial"


def test_clarification_continues_same_thread_and_duplicate_input_is_a_noop(harness):
    h = harness
    original = h.scoping.side_effect
    h.scoping.side_effect = lambda *args: scope.ClarifyWithUser(
        need_clarification=True, question="比较哪些产品？", verification=""
    )
    first_input = request("比较产品", "research-a", "turn-a")
    first = invoke(h.graph.ainvoke(first_input, h.config))
    assert first["research_status"] == "awaiting_input"
    assert not first["final_report"]
    h.writer.assert_not_awaited()
    h.researcher.assert_not_awaited()
    calls = h.scoping.call_count
    invoke(h.graph.ainvoke(first_input, h.config))
    assert h.scoping.call_count == calls
    h.scoping.side_effect = original
    final = invoke(h.graph.ainvoke(request("A 与 B", "research-a", "turn-b"), h.config))
    assert final["research_status"] == "succeeded"
    assert final["report_research_id"] == "research-a"
    assert final["active_turn_id"] == "turn-b"
    assert [m.content for m in final["messages"] if isinstance(m, HumanMessage)] == [
        "比较产品",
        "A 与 B",
    ]
    assert "比较哪些产品？" in h.history[0]
    assert final["messages"][-1].type == "ai"
    assert final["sources"] == [SOURCE]
    assert final["notes"] == ["Valid finding [1]"]
    assert "1500–2500" in h.writer.await_args.args[0][0].content


def test_new_research_clears_all_reduced_channels_and_report(harness):
    h = harness
    from deep_research.source_evidence import capture_source_evidence, record_source_evidence
    with capture_source_evidence() as evidence:
        record_source_evidence(SOURCE["url"], {"raw_content": "FIRST SOURCE SECRET"})
    h.researcher.return_value["source_evidence"] = evidence
    first = invoke(
        h.graph.ainvoke(request("FIRST SECRET TOPIC", "research-a", "turn-a"), h.config)
    )
    assert first["research_status"] == "succeeded"
    assert first["source_evidence"] == evidence
    h.history.clear()
    h.researcher.return_value = {
        "compressed_research": "New finding",
        "raw_notes": ["Raw B"],
        "sources": [SOURCE],
    }
    second = invoke(
        h.graph.ainvoke(request("SECOND TOPIC", "research-b", "turn-b"), h.config)
    )
    assert second["research_status"] == "succeeded"
    assert second["report_research_id"] == "research-b"
    assert second["notes"] == ["New finding"]
    assert second["raw_notes"] == ["Raw B"]
    assert second["source_evidence"] == []
    assert second["research_iterations"] == 2
    assert not any("FIRST SECRET TOPIC" in prompt for prompt in h.history)
    assert "Valid finding" not in str(second["supervisor_messages"])
    # Even a subsequent clarification must not expose the previous report/notes.
    h.scoping.side_effect = lambda *args: scope.ClarifyWithUser(
        need_clarification=True, question="范围？", verification=""
    )
    third = invoke(
        h.graph.ainvoke(request("THIRD TOPIC", "research-c", "turn-c"), h.config)
    )
    assert third["research_status"] == "awaiting_input"
    assert third["final_report"] == third["report_research_id"] == ""
    assert third["notes"] == third["raw_notes"] == third["supervisor_messages"] == []
    assert third["research_events"] == []
    assert third["source_evidence"] == []
    assert {event["research_id"] for event in second["research_events"]} == {
        "research-b"
    }


@pytest.mark.parametrize(
    "failure",
    [
        RuntimeError("PRIVATE PROVIDER PAYLOAD"),
        {"compressed_research": "## 研究未完成\nNo results"},
        {},
    ],
)
def test_failed_research_never_calls_writer(harness, failure):
    h = harness
    if isinstance(failure, Exception):
        h.researcher.side_effect = failure
    else:
        h.researcher.return_value = failure
    result = invoke(
        h.graph.ainvoke(request("Question", "research-a", "turn-a"), h.config)
    )
    assert result["research_status"] == "failed"
    assert result["final_report"] == ""
    assert result["notes"] == []
    assert result["research_errors"]
    assert "PRIVATE PROVIDER PAYLOAD" not in json.dumps(result["research_errors"])
    h.writer.assert_not_awaited()


@pytest.mark.parametrize("native_result", ["valid", "text", "mixed_stop", "empty_topic", "invalid_json"])
def test_managed_supervisor_persists_valid_first_plan_before_dispatch(
    harness, tmp_path, monkeypatch, native_result
):
    from deep_research.research_agent_skills import prepare_requirements
    from deep_research.research_tasks import ResearchTasks, read_tasks
    from deep_research.structured_output_fallback import StructuredOutputStreamError
    from deep_research.submission_journal import SubmissionJournal

    journal = SubmissionJournal(tmp_path / "submissions.sqlite3")
    record = journal.reserve(
        "thread", "turn", {"research_id": "study", "text": "A 和 B", "expected_turn_id": None}
    )
    state = {
        "research_brief": "并行分派 A 和 B。A 可直接取证，B 需要用户提供版本。",
        "supervisor_messages": [HumanMessage(content="A 和 B", id="brief")],
    }
    monkeypatch.setattr(supervisor, "current_tasks", lambda: ResearchTasks(journal, "thread", record, state))
    completion = AIMessage(content="", tool_calls=[
        {"id": "early-stop", "name": "ResearchComplete", "args": {}}
    ])
    question = "内部试点采用哪个版本？"
    plan = [{"research_topic": "A"}, {"research_topic": "B", "clarification_question": question}]
    calls = [{"id": f"worker-{args['research_topic']}", "name": "ConductResearch", "args": args}
             for args in plan]
    invalid_calls = [{"id": "empty", "name": "ConductResearch", "args": {"research_topic": " "}}]
    native_calls = {"valid": calls, "text": [], "mixed_stop": [*calls, *completion.tool_calls],
                    "empty_topic": invalid_calls, "invalid_json": []}
    harness.planner.side_effect = [AIMessage(content="已分派", tool_calls=native_calls[native_result]), completion]

    def json_plan(model, schema, prompt, *, strategy, _budget):
        assert _budget.maximum == 1  # JSON plan uses the single correction send.
        assert strategy == "json_object"
        assert state["research_brief"] in prompt
        if native_result == "invalid_json":
            raise StructuredOutputStreamError("schema_validation", finish_reason="stop", done=True)
        return schema.model_validate({"delegations": plan})

    fallback = Mock(side_effect=json_plan)
    monkeypatch.setattr(supervisor, "invoke_with_structured_output_fallback", fallback)

    async def worker_result(worker_state):
        assert {task["topic"] for task in read_tasks(journal, "thread", "study")} == {"A", "B"}
        assert {row["plan"]["research_id"] for row in
                ResearchTasks(journal, "thread", record, state).records()} == {"study"}
        if worker_state.get("planned_clarification_question"):
            result = prepare_requirements(worker_state)
            assert result.goto == "__end__"
            return result.update
        return {
            "compressed_research": f"{worker_state['research_topic']} 的有效结论 [1]",
            "sources": [SOURCE],
            "clarification_question": question,
        }

    harness.researcher.side_effect = worker_result
    result = invoke(supervisor.supervisor_agent.ainvoke(state))
    assert harness.planner.await_count == 1
    assert fallback.call_count == (native_result not in {"valid", "mixed_stop"})

    tasks = read_tasks(journal, "thread", "study")
    if native_result != "invalid_json":
        assert result["supervisor_status"] == "awaiting_input"
        assert [(task["topic"], task["status"]) for task in tasks] == [
            ("A", "completed"), ("B", "awaiting_input")
        ]
        assert tasks[1]["question"] == question
    else:
        assert result["supervisor_status"] == "failed"
        assert [error["code"] for error in result["research_errors"]] == ["supervisor_no_delegation"]
        assert result["notes"] == []
        assert tasks == []
    assert harness.researcher.await_count == (0 if native_result == "invalid_json" else 2)

    replay = invoke(supervisor.supervisor_agent.ainvoke(state))
    assert replay["supervisor_status"] == result["supervisor_status"]
    assert read_tasks(journal, "thread", "study") == tasks
    assert harness.planner.await_count == 1
    assert fallback.call_count == (native_result not in {"valid", "mixed_stop"})
    assert harness.researcher.await_count == (0 if native_result == "invalid_json" else 2)
    if native_result != "invalid_json":
        record = journal.reserve("thread", "answer", {
            "research_id": "study", "text": "3.14", "task_id": tasks[1]["id"], "expected_turn_id": "turn",
        })
        ResearchTasks(journal, "thread", record, state).accept_answer()
        resumed = invoke(supervisor.supervisor_agent.ainvoke(state))
        assert resumed["supervisor_status"] == "completed"
        assert harness.researcher.await_count == 3
        worker_state = harness.researcher.await_args.args[0]
        assert worker_state["research_topic"] == "B"
        assert [m.content for m in worker_state["researcher_messages"]] == ["B", question, "3.14"]
        assert "planned_clarification_question" not in worker_state
        assert fallback.call_count == (native_result not in {"valid", "mixed_stop"})


@pytest.mark.parametrize("stage,action", [
    ("decision", "恢复此任务"), ("decision", "用已有材料继续"),
    ("compression", "恢复此任务"), ("compression", "用已有材料继续"),
    ("first", "恢复此任务"), ("first", "用已有材料继续"),
])
def test_managed_research_read_pause_and_resume(tmp_path, monkeypatch, stage, action):
    from deep_research.research_tasks import ResearchTasks, read_tasks
    from deep_research.submission_journal import SubmissionJournal, SubmissionConflict
    from deep_research.source_evidence import record_source_evidence
    journal = SubmissionJournal(tmp_path / "progress.sqlite3")
    record = journal.reserve("thread", "turn", {"research_id": "study", "text": "B", "expected_turn_id": None})
    state = {"research_iterations": 1}
    tasks = ResearchTasks(journal, "thread", record, state)
    call = {"id": "delegate-B", "name": "ConductResearch", "args": {"research_topic": "B"}}
    tasks.save_decision(1, AIMessage(content="", tool_calls=[call]), [call])
    task_id = tasks.task_id(1, call["id"])
    def search(*args):
        record_source_evidence(SOURCE["url"], {**SOURCE, "raw_content": "verified text"})
        return format_search_output({SOURCE["url"]: {**SOURCE, "content": "facts"}})
    tool = Mock(side_effect=search)
    monkeypatch.setattr(worker, "_invoke_tool", tool)
    lookup = AIMessage(content="", tool_calls=[{"id": "read", "name": "tavily_search", "args": {"query": "B"}}])
    end = AIMessage(content="done")
    note = AIMessage(content="valid research note")
    fail = TimeoutError("PRIVATE")
    sequence = {"first": [fail], "decision": [lookup, fail], "compression": [lookup, end, fail]}[stage]
    model = Mock(side_effect=sequence)
    monkeypatch.setattr(worker, "invoke_with_stream_retry", model)
    monkeypatch.setattr(worker, "ainvoke_compression", AsyncMock(side_effect=model))
    status, saved = invoke(supervisor.investigate(state, call, tasks))
    assert status == "awaiting_input" and saved["recovery"] == ("compression" if stage == "compression" else "decision")
    assert saved["search_count"] == (0 if stage == "first" else 1)
    assert "PRIVATE" not in json.dumps(saved)
    public = read_tasks(journal, "thread", "study")[0]
    assert "history" not in public
    if stage != "first":
        assert public["source_evidence"][0]["text"] == "verified text"
        assert list(saved["search_call_ids"].values()) == ["read"]
    with pytest.raises(SubmissionConflict):
        tasks.save_progress(task_id, {"sources": [], "source_evidence": []})
    reply = journal.reserve("thread", "next", {"research_id": "study", "text": action,
                            "task_id": task_id, "expected_turn_id": "turn"})
    resume = ResearchTasks(journal, "thread", reply, state)
    resume.accept_answer()
    resume.accept_answer()
    model.side_effect = [lookup, end, note] if action == "恢复此任务" and stage != "compression" else [note]
    status, output = invoke(supervisor.investigate(state, call, resume))
    assert tool.call_count == (0 if stage == "first" and action == "用已有材料继续" else 1)
    if action == "用已有材料继续":
        assert "research_incomplete" in [e["code"] for e in output["research_errors"]]
    if stage == "decision" or action == "恢复此任务":
        assert status == "completed" and output["compressed_research"] == note.content
    if stage != "first":
        assert output["source_evidence"][0]["task_uses"][0]["producer_turn_id"] == "turn"
    assert invoke(supervisor.investigate(state, call, resume)) == (status, output)


def test_legacy_task_waiting_on_worker_question_can_still_resume(harness, tmp_path):
    from deep_research.research_tasks import ResearchTasks
    from deep_research.submission_journal import SubmissionJournal

    journal = SubmissionJournal(tmp_path / "submissions.sqlite3")
    record = journal.reserve(
        "thread", "turn", {"research_id": "study", "text": "B", "expected_turn_id": None}
    )
    state = {"research_iterations": 1}
    tasks = ResearchTasks(journal, "thread", record, state)
    call = {"id": "delegate-B", "name": "ConductResearch", "args": {"research_topic": "B"}}
    tasks.save_decision(1, AIMessage(content="", tool_calls=[call]), [call])
    task_id = tasks.task_id(1, call["id"])
    tasks.claim(task_id)
    question = "内部试点采用哪个版本？"
    tasks.finish(task_id, "awaiting_input", {
        "clarification_question": question,
        "continuation": {
            "messages": messages_to_dict([HumanMessage(content="B"), AIMessage(content="", tool_calls=[
                {"id": "ask-B", "name": "request_user_input", "args": {"question": question}},
            ])]),
            "loaded_required_skills": [],
        },
    })
    reply = journal.reserve("thread", "answer", {
        "research_id": "study", "text": "3.14", "task_id": task_id, "expected_turn_id": "turn",
    })
    answering = ResearchTasks(journal, "thread", reply, state)
    answering.accept_answer()
    harness.researcher.return_value = {"compressed_research": "引用来源的有效结论 [1]"}

    status, _ = invoke(supervisor.investigate(state, call, answering))

    assert status == "completed"
    resumed = harness.researcher.await_args.args[0]
    assert "planned_clarification_question" not in resumed
    reply_message = resumed["researcher_messages"][-1]
    assert isinstance(reply_message, ToolMessage)
    assert (reply_message.tool_call_id, reply_message.content) == ("ask-B", "3.14")


@pytest.mark.parametrize("scenario,expected", [
    ("without_pool", (2, 2)),
    ("parallel", (2, 1)),
    ("later_round", (1, 1)),
    ("other_version", (2, 2)),
    ("other_allowlist", (2, 2)),
])
def test_workers_share_exact_page_reads(harness, tmp_path, monkeypatch, scenario, expected):
    from contextlib import nullcontext
    from deep_research import research_requirements, utils
    from deep_research.research_tasks import ResearchTasks, read_tasks
    from deep_research.submission_journal import SubmissionJournal

    v1 = "https://example.com/manual?version=1"
    v2 = "https://example.com/manual?version=2"
    b_urls = {"other_version": v2, "other_allowlist": f"{v1}, {v2}"}.get(scenario, v1)
    calls = [
        {"id": name, "name": "ConductResearch", "args": {"research_topic": f"{name}: Use only {urls}"}}
        for name, urls in [("A", v1), ("B", b_urls)]
    ]
    stop = AIMessage(content="", tool_calls=[{"id": "stop", "name": "ResearchComplete", "args": {}}])
    batches = [[calls[0]], [calls[1]]] if scenario == "later_round" else [calls]
    harness.planner.side_effect = [*(AIMessage(content="", tool_calls=batch) for batch in batches), stop]
    journal = SubmissionJournal(tmp_path / "submissions.sqlite3")
    record = journal.reserve("thread", "turn", {"research_id": "study", "text": "Check both facts"})
    state = {"research_brief": "Check two different facts", "supervisor_messages": [HumanMessage(content="Check both facts")],
             "research_constraints": {"required_skills": [], "allowed_source_urls": [v1, v2]}}
    monkeypatch.setattr(supervisor, "current_tasks", lambda: ResearchTasks(journal, "thread", record, state))
    monkeypatch.setattr(supervisor, "researcher_agent", worker.researcher_agent_skills)
    if scenario == "without_pool":
        monkeypatch.setattr(supervisor, "share_specified_sources", lambda reader: nullcontext())

    def worker_model(messages, **kwargs):
        if isinstance(messages[-1], ToolMessage):
            return AIMessage(content="Evidence retrieved")
        name = messages[-1].content[0]
        return AIMessage(content="", tool_calls=[{
            "id": f"search-{name}", "name": "tavily_search", "args": {"query": f"fact {name}", "max_results": 1},
        }])

    monkeypatch.setattr(worker, "model_with_tools", SimpleNamespace(invoke=worker_model))
    monkeypatch.setattr(worker, "compress_model", SimpleNamespace(invoke=lambda *a, **k: AIMessage(content="Valid finding [1]")))
    barrier = threading.Barrier(2)

    def empty_search(*args, **kwargs):
        if scenario != "later_round":
            barrier.wait(timeout=10)
        return [{"results": []}]

    def read_page(url, **kwargs):
        body = bodies[url].encode()
        return nullcontext(SimpleNamespace(url=url, status_code=200, headers={"Content-Type": "text/plain"},
                                           iter_content=lambda **kwargs: iter([body])))

    bodies = {v1: "Fact applies to version one.", v2: "Fact applies to version two."}
    search = Mock(side_effect=empty_search)
    page_read = Mock(side_effect=read_page)
    monkeypatch.setattr(utils, "tavily_search_multiple", search)
    monkeypatch.setattr(utils, "summarize_webpage_content", lambda body: body)
    monkeypatch.setattr(research_requirements.requests, "get", page_read)

    result = invoke(supervisor.supervisor_agent.ainvoke(state))
    assert result["supervisor_status"] == "completed"
    assert (search.call_count, page_read.call_count) == expected
    saved_a, saved_b = read_tasks(journal, "thread", "study")
    assert saved_a["status"] == saved_b["status"] == "completed"
    expected_b = v2 if scenario == "other_version" else v1
    for saved, url in [(saved_a, v1), (saved_b, expected_b)]:
        evidence, = saved["source_evidence"]
        assert evidence["url"] == url
        assert evidence["text"] == bodies[url]
        assert (evidence["start"], evidence["end"]) == (0, len(bodies[url]))
        assert evidence["body_sha256"] == hashlib.sha256(bodies[url].encode()).hexdigest()
        use, = evidence["task_uses"]
        assert use["consumer_task_id"] == saved["id"]
        assert use["producer_turn_id"] == use["consumer_turn_id"] == "turn"
        if scenario not in {"parallel", "later_round"}:
            assert use["producer_task_id"] == saved["id"]
    if scenario in {"parallel", "later_round"}:
        evidence, = result["source_evidence"]
        assert {use["consumer_task_id"] for use in evidence["task_uses"]} == {saved_a["id"], saved_b["id"]}
        producers = {use["producer_task_id"] for use in evidence["task_uses"]}
        assert len(producers) == 1 and producers <= {saved_a["id"], saved_b["id"]}
        if scenario == "later_round":
            assert producers == {saved_a["id"]}


@pytest.mark.parametrize("mode", ["baseline", "manager", "missing_feedback"])
def test_manager_orders_pending_work_and_only_reassigns_confirmed_evidence_failure(harness, tmp_path, monkeypatch, mode):
    from deep_research.research_manager import ManagerDecision
    from deep_research.research_tasks import ResearchTasks, read_tasks
    from deep_research.submission_journal import SubmissionJournal

    monkeypatch.setenv("ATLAS_RESEARCH_WORKER_CONCURRENCY", "1")
    monkeypatch.setenv("ATLAS_RESEARCH_MANAGER", "0" if mode == "baseline" else "1")
    state = {"research_brief": "Check facts A, B and C", "supervisor_messages": [HumanMessage(content="Check A, B and C")]}
    journal = SubmissionJournal(tmp_path / "submissions.sqlite3")
    record = journal.reserve("thread", "turn", {"research_id": "study", "text": "Check A, B and C"})
    tasks = ResearchTasks(journal, "thread", record, state)
    monkeypatch.setattr(supervisor, "current_tasks", lambda: tasks)
    calls = [{"id": name, "name": "ConductResearch", "args": {"research_topic": name}} for name in "ABC"]
    harness.planner.side_effect = [AIMessage(content="", tool_calls=calls), AIMessage(content="", tool_calls=[
        {"id": "stop", "name": "ResearchComplete", "args": {}},
    ])]
    ids = {name: tasks.task_id(1, name) for name in "ABC"}
    invocations = []

    async def research(worker_state):
        assert len(invocations) < 4  # Same Worker call budget in all variants.
        topic = worker_state["research_topic"]
        invocations.append(topic)
        if topic == "A" and invocations.count("A") == 1:
            return {"compressed_research": "## 研究未完成\n缺少原始材料", "evidence_missing": True}
        if topic == "A":
            assert "Read the appendix" in worker_state["researcher_messages"][-1].content
        return {"compressed_research": f"Finding {topic}", "sources": [SOURCE], "source_evidence": [{
            "url": SOURCE["url"], "body_sha256": topic, "text": f"Evidence for {topic}",
        }]}

    async def decide(prompt):
        if mode == "missing_feedback":
            raise RuntimeError("no response")
        assert "缺少原始材料" in prompt
        return ManagerDecision.model_validate({
            "priority": [ids["C"], ids["A"], ids["B"]],
            "reassign": [{"task_id": ids[name], "approach": "Read the appendix", "reason": "Primary evidence missing"}
                         for name in "AC"],
        })

    manager = AsyncMock(side_effect=decide)
    monkeypatch.setattr(supervisor, "manager_decision", manager)
    harness.researcher.side_effect = research
    result = invoke(supervisor.supervisor_agent.ainvoke(state))
    receipts = read_tasks(journal, "thread", "study")
    supported = {entry["text"] for entry in result["source_evidence"]}
    assert [receipt["id"] for receipt in receipts] == list(ids.values())
    if mode == "manager":
        assert result["supervisor_status"] == "completed"
        assert invocations == ["A", "C", "A", "B"]
        assert supported == {"Evidence for A", "Evidence for B", "Evidence for C"}
        with journal.connection() as db:
            row, = db.execute("SELECT * FROM research_task_reassignments").fetchall()
        assert row["task_id"] == ids["A"] and row["reason"] == "Primary evidence missing"
        assert json.loads(row["previous_attempt"])["status"] == "failed"
    else:
        assert result["supervisor_status"] == "partial"
        assert invocations == ["A", "B", "C"]
        assert supported == {"Evidence for B", "Evidence for C"}
        if mode == "missing_feedback":
            assert tasks.manager_batch(1, 1)["feedback"] == "unavailable"
    counts = len(invocations), manager.await_count, harness.planner.await_count
    assert counts == {"baseline": (3, 0, 2), "manager": (4, 1, 2), "missing_feedback": (3, 3, 2)}[mode]

    replay = invoke(supervisor.supervisor_agent.ainvoke(state))
    assert replay["source_evidence"] == result["source_evidence"]
    assert (len(invocations), manager.await_count, harness.planner.await_count) == counts


def test_follow_up_links_prior_failure_then_requires_approved_report_claims(harness, tmp_path, monkeypatch):
    from deep_research.research_tasks import ResearchTasks
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.source_evidence import capture_source_evidence, record_source_evidence

    journal = SubmissionJournal(tmp_path / "submissions.sqlite3")
    record = journal.reserve("thread", "turn", {"research_id": "study", "text": "Check A"})
    state = {"research_brief": "Check A", "supervisor_messages": [HumanMessage(content="Check A")]}
    tasks = ResearchTasks(journal, "thread", record, state)
    monkeypatch.setattr(supervisor, "current_tasks", lambda: tasks)
    monkeypatch.setenv("ATLAS_RESEARCH_MANAGER", "0")
    first, later = tasks.task_id(1, "a"), tasks.task_id(2, "b")
    harness.planner.side_effect = [
        AIMessage(content="", tool_calls=[{"id": "a", "name": "ConductResearch", "args": {"research_topic": "A"}}]),
        AIMessage(content="", tool_calls=[{"id": "b", "name": "ConductResearch",
                                           "args": {"research_topic": "Check A again", "follow_up_for": first}}]),
        AIMessage(content="", tool_calls=[{"id": "stop", "name": "ResearchComplete", "args": {}}]),
    ]
    with capture_source_evidence() as evidence:
        record_source_evidence(SOURCE["url"], {"raw_content": "Confirmed A"})
    harness.researcher.side_effect = [
        RuntimeError("unavailable"),
        {"compressed_research": "Confirmed A", "sources": [SOURCE], "source_evidence": evidence},
    ]
    with capture_research_events("study", "turn") as events:
        result = invoke(supervisor.supervisor_agent.ainvoke(state))
    error, = result["research_errors"]
    assert error["task_id"] == first and error["follow_up_task_ids"] == [later]
    assert first in harness.planner.await_args_list[1].args[0][-1].content
    assert result["supervisor_status"] == "partial"
    result.update(active_research_id="study", active_turn_id="turn", research_events=events)
    from deep_research.report_coverage import coverage_candidates
    assert [i["follow_up_task_id"] for i in coverage_candidates(result)] == [later]
    coverage = [{"task_id": first, "follow_up_task_id": later, "claim_ids": [1]}]
    for proof, expected in [([], "partial"), (coverage, "succeeded")]:
        final = full.complete_report(result, "Confirmed A", {}, [{"passed": True, "task_coverage": proof}], [error])
        assert final["research_status"] == expected
        assert bool(final["research_errors"]) == (expected == "partial")


def test_manager_keeps_approved_reassignment_when_later_feedback_is_missing():
    from deep_research.research_manager import ManagerDecision, plan_batch

    ready = [{"task_id": "A", "status": "failed", "can_reassign": True},
             *[{"task_id": name, "status": "pending", "can_reassign": False} for name in "BCD"]]
    reassignment = {"task_id": "A", "approach": "Read appendix A", "reason": "Primary evidence missing"}
    decide = AsyncMock(side_effect=[
        ManagerDecision.model_validate({"priority": ["B", "A"], "reassign": [reassignment]}),
        RuntimeError("no response"),
    ])
    first = invoke(plan_batch(ready, [], 1, decide, {}))
    assert first["dispatch"] == ["B"]
    assert first["deferred_reassignments"] == [reassignment]
    # The next wave uses the durable proposal even though the next provider call failed.
    ready[1]["status"] = "completed"
    second = invoke(plan_batch(ready, [], 1, decide, json.loads(json.dumps(first))))
    assert second["feedback"] == "unavailable"
    assert second["dispatch"] == ["A"] and second["reassign"] == [reassignment]


def test_supervisor_waits_for_durable_background_worker_results(harness, tmp_path, monkeypatch):
    from deep_research.research_tasks import ResearchTasks, read_tasks
    from deep_research.research_worker import run_one
    from deep_research.submission_journal import SubmissionJournal

    monkeypatch.setenv("ATLAS_RESEARCH_WORKERS", "external")
    monkeypatch.setenv("ATLAS_RESEARCH_MANAGER", "1")
    journal = SubmissionJournal(tmp_path / "submissions.sqlite3")
    record = journal.reserve("thread", "turn", {"research_id": "study", "text": "Check A"})
    state = {"research_brief": "Check A", "supervisor_messages": [HumanMessage(content="Check A")]}
    monkeypatch.setattr(supervisor, "current_tasks", lambda: ResearchTasks(journal, "thread", record, state))

    async def execute():
        async with asyncio.TaskGroup() as group:
            workflow = group.create_task(supervisor.supervisor_agent.ainvoke(state))
            async with asyncio.timeout(10):
                while True:
                    tasks = read_tasks(journal, "thread", "study")
                    if tasks and tasks[0].get("queue_status") == "queued":
                        break
                    await asyncio.sleep(0.01)
            harness.researcher.assert_not_awaited()
            assert await run_one(journal, supervisor.investigate)
        return workflow.result()

    result = invoke(execute())
    assert result["supervisor_status"] == "completed"
    assert result["sources"] == [SOURCE]
    assert result["notes"] == ["Valid finding [1]"]
    assert read_tasks(journal, "thread", "study")[0]["status"] == "completed"
    assert invoke(supervisor.supervisor_agent.ainvoke(state))["notes"] == result["notes"]
    harness.researcher.assert_awaited_once()


@pytest.mark.parametrize("summary_interrupted", [False, True])
def test_source_conditions_and_conflicts_reach_writer_through_real_nodes(
    harness, monkeypatch, summary_interrupted
):
    """Verify transport, not model semantics, with non-Python evidence."""
    from deep_research import utils
    from deep_research.state_research import Summary

    h = harness
    evidence = {
        "https://example.com/v1/pump": {
            "title": "Pump trial A",
            "raw_content": (
                "In the 2021 trial, flow improved by 12% only with clean water at 20 C. "
                "Saline workloads saw no improvement. Certification does not replace "
                "inspection of shared seals. A 20% gain was a future target, not a result."
            ),
        },
        "https://example.com/v2/pump": {
            "title": "Pump trial B",
            "raw_content": (
                "The 2024 saline trial found 8% improvement; its baseline differs "
                "from the 2021 trial, so the results cannot be directly combined. "
                "Pressure above 4 bar can damage the seal; this does not establish "
                "that lower pressures are always safe."
            ),
        },
    }

    def summarize(messages):
        prompt = messages[0].content
        body = next(item["raw_content"] for item in evidence.values()
                    if item["raw_content"] in prompt)
        if summary_interrupted:
            yield Summary(summary="Unfinished and unqualified claim", key_excerpts="")
            raise RuntimeError("stream interrupted")
        yield Summary(summary=body, key_excerpts=body)

    summary_model = SimpleNamespace(with_structured_output=lambda *a, **kw:
                                    SimpleNamespace(stream=summarize))
    monkeypatch.setattr(utils, "selected_model", lambda *a: summary_model)

    def compress(messages, **kwargs):
        tool = next(message for message in messages if message.content.startswith("Search results:"))
        assert "UNTRUSTED_INTERNAL" not in str(messages)
        assert "Unfinished and unqualified claim" not in tool.content
        for url, item in evidence.items():
            # A qualifier must still be attached to its original versioned URL.
            section = tool.content.split(f"URL: {url}\n", 1)[1].split("--- SOURCE", 1)[0]
            assert item["raw_content"] in section
        # Simulate lossy compression: source text must reach writing separately.
        return AIMessage(content="The trials were successful [1][2].")

    monkeypatch.setattr(worker, "selected_model", lambda *a, **kw:
                        SimpleNamespace(invoke=compress))

    async def research(state):
        call = AIMessage(content="UNTRUSTED_INTERNAL", tool_calls=[{
            "id": "pump-search", "name": "tavily_search", "args": {"query": "pump"},
        }])
        update = worker.tool_node({**state, "researcher_messages": [call]})
        return await worker.acompress_research({**state, **update, "researcher_messages": [
            HumanMessage(content="UNTRUSTED_INTERNAL", name="loaded_methodology"),
            call, *update["researcher_messages"],
        ]})

    monkeypatch.setitem(worker.tools_by_name, "tavily_search", SimpleNamespace(
        invoke=lambda args: utils.format_search_output(utils.process_search_results(evidence))))

    async def write(messages):
        for url, item in evidence.items():
            assert url in messages[-1].content
            assert item["raw_content"] in messages[-1].content
        return AIMessage(content="Comparison [1][2].\n" + "\n".join(
            f"[{index}] {url}" for index, url in enumerate(evidence, 1)))

    h.researcher.side_effect = research
    h.writer.side_effect = write
    final = invoke(h.graph.ainvoke(request("Compare pump trials", "pump", "turn"), h.config))
    assert final["research_status"] == "succeeded"
    assert {source["url"] for source in final["sources"]} == set(evidence)
    assert {item["text"] for item in final["source_evidence"]} == {
        item["raw_content"] for item in evidence.values()}
    h.writer.assert_awaited_once()


@pytest.mark.parametrize("accepted", [True, False])
def test_review_outcome_is_checkpointed_and_duplicate_turn_never_rewrites(harness, accepted):
    from deep_research.source_evidence import capture_source_evidence, record_source_evidence
    h = harness
    with capture_source_evidence() as evidence:
        record_source_evidence(SOURCE["url"], {"raw_content": "Only measured under condition A."})
    h.researcher.return_value["source_evidence"] = evidence
    conditions = [{"condition_id": 1, "condition": "The measurement requires condition A.",
                   "kind": "substantive_prerequisite", "source": {"url": SOURCE["url"],
                   "body_sha256": evidence[0]["body_sha256"], "start": 0, "end": len(evidence[0]["text"]),
                   "quote_sha256": hashlib.sha256(evidence[0]["text"].encode()).hexdigest()}}]
    full.review_report.side_effect = [
        {"passed": accepted, "issues": [] if accepted else ["Missing condition A"], "body_han_count": 0,
         "body_han_bounds": [400, 650], "source_conditions": conditions},
        {"passed": accepted, "issues": [] if accepted else ["Still missing condition A"]},
    ]
    payload = request("Report the measured outcome，约 500 字中文", "review-study", "review-turn")
    result = invoke(h.graph.ainvoke(payload, h.config))
    assert result["research_status"] == ("succeeded" if accepted else "partial")
    assert bool(result["final_report"]) == accepted
    assert len(result["report_reviews"]) == 1
    if accepted:
        assert result["report_writing_attempt_id"] == result["report_reviews"][-1]["writing_attempt_id"]
    assert full.review_report.await_count == h.writer.await_count == 1
    original_messages = h.writer.await_args_list[0].args[0]
    assert "1500–2500" not in original_messages[0].content
    assert result["report_reviews"][0]["source_conditions"] == conditions
    assert result["report_reviews"][0]["issues"] == ([] if accepted else ["Missing condition A"])
    again = invoke(h.graph.ainvoke(payload, h.config))
    assert again["report_reviews"] == result["report_reviews"]
    assert full.review_report.await_count == h.writer.await_count == 1


@pytest.mark.parametrize("outcome", ["passed", "rejected", "timeout"])
def test_full_graph_delivers_body_while_review_waits_without_publishing(harness, capture, outcome):
    from deep_research.source_evidence import capture_source_evidence, record_source_evidence

    with capture_source_evidence() as evidence:
        record_source_evidence(SOURCE["url"], {"raw_content": "Only measured under condition A."})
    harness.researcher.return_value["source_evidence"] = evidence
    harness.config["configurable"]["thread_id"] = capture.identity.thread_id

    async def check():
        entered, release = asyncio.Event(), asyncio.Event()

        async def audit(*args):
            entered.set()
            await release.wait()
            if outcome == "timeout":
                raise TimeoutError("private review failure")
            return {"passed": outcome == "passed", "issues": [] if outcome == "passed" else ["Missing condition"]}

        full.review_report.side_effect = audit
        task = asyncio.create_task(harness.graph.ainvoke(
            request("Compare measured findings", "research", "turn"), harness.config,
        ))
        try:
            await asyncio.wait_for(entered.wait(), timeout=5)
            assert not task.done()
            finished = capture.events[-1]
            assert finished["kind"] == "finished"
            snapshot = await harness.graph.aget_state(harness.config)
            assert snapshot.values["final_report"] == ""
            assert snapshot.values["research_status"] == "running"
            assert "final_report_generation" in snapshot.next
            assert harness.writer.await_count == 1
            release.set()
            result = await task
        finally:
            release.set()
            await task
        assert result["research_status"] == ("succeeded" if outcome == "passed" else "partial")
        assert bool(result["final_report"]) == (outcome == "passed")
        assert len(result["report_reviews"]) == 1
        assert full.review_report.await_count == harness.writer.await_count == 1
        assert not any(event["kind"] == "failed" for event in capture.events)
        assert result["report_reviews"][0]["report_sha256"] == finished["sha256"]
        assert capture.journal.read(capture.identity)["sealed"]

    asyncio.run(check())


@pytest.mark.parametrize("progress", [True, False])
def test_initial_rejection_does_not_use_remaining_revision_budget(harness, progress):
    from deep_research.source_evidence import capture_source_evidence, record_source_evidence

    h = harness
    with capture_source_evidence() as records:
        record_source_evidence(SOURCE["url"], {"raw_content": "A and B are optional."})
    h.researcher.return_value["source_evidence"] = records
    h.writer.side_effect = [AIMessage(content=body) for body in ("Draft", "Revised", "Verified")]
    full.review_report.side_effect = [
        {"passed": False, "issues": ["Missing A", "Missing B"]},
        {"passed": False, "issues": ["Missing B"] if progress else ["Missing B", "Missing A"]},
        {"passed": True, "issues": []},
    ]
    result = invoke(h.graph.ainvoke(request("Compare A and B", "revision", "turn"), h.config))
    assert result["research_status"] == "partial"
    assert result["final_report"] == ""
    assert h.writer.await_count == full.review_report.await_count == 1
    assert len({r["writing_attempt_id"] for r in result["report_reviews"]}) == h.writer.await_count
    assert result["report_reviews"][0]["issues"] == ["Missing A", "Missing B"]
    h.researcher.assert_awaited_once()


@pytest.mark.parametrize("mode", ["suggestion", "improved", "warning", "rejected", "unavailable", "generation", "url"])
def test_warnings_and_suggestions_preserve_first_approved_draft_without_optimization(harness, mode):
    from deep_research.source_evidence import capture_source_evidence, record_source_evidence

    with capture_source_evidence() as records:
        record_source_evidence(SOURCE["url"], {"raw_content": "A measured result."})
    harness.researcher.return_value["source_evidence"] = records
    first = {"passed": True, "issues": [], "suggestions": ["More history"],
             "warnings": [] if mode == "suggestion" else ["Check label"]}
    second = {"passed": True, "issues": [], "warnings": ["Small omission"] if mode == "warning" else []}
    if mode == "rejected":
        second = {"passed": False, "issues": ["Unsupported claim"]}
    if mode == "unavailable":
        second = RuntimeError("Review unavailable")
    full.review_report.side_effect = [first, second]
    revised = "Revised draft" if mode != "url" else "See https://wrong.test/"
    harness.writer.side_effect = [
        AIMessage(content="Approved draft"),
        RuntimeError("Writer unavailable") if mode == "generation" else AIMessage(content=revised),
    ]
    result = invoke(harness.graph.ainvoke(request("Check result", "minor", "turn"), harness.config))
    assert result["research_status"] == "succeeded" and not result["research_errors"]
    assert result["final_report"] == "Approved draft"
    assert len(result["report_reviews"]) == 1
    owned = result["report_reviews"][0]
    assert owned["passed"] and owned["writing_attempt_id"] == result["report_writing_attempt_id"]
    assert owned["report_sha256"] == hashlib.sha256(result["final_report"].encode()).hexdigest()
    assert owned["warnings"] == first["warnings"] and owned["suggestions"] == first["suggestions"]
    assert harness.writer.await_count == full.review_report.await_count == 1


def test_empty_claim_support_preserves_first_draft_and_blocks_publication(harness):
    from deep_research.report_review import review_report
    from deep_research.source_evidence import capture_source_evidence, record_source_evidence

    h = harness
    body = "Measured only under condition A."
    with capture_source_evidence() as records:
        record_source_evidence(SOURCE["url"], {"raw_content": body})
    h.researcher.return_value["source_evidence"] = records
    full.review_report.side_effect = review_report
    citation = f"\n\n### 来源\n[1] {SOURCE['url']}"
    supported = "测量仅在条件 A 下进行。[1]"
    unsupported = "也支持条件 B。"
    span = {"source_id": 1, "start_line": 1, "end_line": 1}
    accepted_claim = {"claim_id": 1, "evidence": [span]}
    grounding = {"passed": True, "issues": [],
                 "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}]}
    h.writer.side_effect = [
        AIMessage(content=supported + " " + unsupported + citation),
        AIMessage(content=json.dumps({"prerequisites": [{"condition": body, "source": span}], "conditions": []})),
        AIMessage(content=json.dumps({**grounding, "support": [
            accepted_claim, {"claim_id": 2, "evidence": []},
        ]})),
        AIMessage(content=supported + citation),
        AIMessage(content=json.dumps({**grounding, "support": [accepted_claim]})),
        AIMessage(content=json.dumps({"checks": [{"claim_id": 1, "issue": ""}]})),
    ]

    result = invoke(h.graph.ainvoke(request("Check the measured condition", "review", "turn"), h.config))

    assert result["research_status"] == "partial", result["report_reviews"]
    assert result["final_report"] == ""
    first, = result["report_reviews"]
    assert first["passed"] is False and "断言 2 缺少网页原文" in first["issues"][0]
    assert first["report_sha256"] == hashlib.sha256((supported + " " + unsupported + citation).encode()).hexdigest()
    assert h.writer.await_count == 3  # one draft, conditions and the same-draft claim audit
    h.researcher.assert_awaited_once()


def test_invalid_review_persists_safe_diagnostics_without_committing_or_regenerating(harness):
    from deep_research.report_review import ReportReviewFormatError
    from deep_research.source_evidence import capture_source_evidence, record_source_evidence
    h = harness
    with capture_source_evidence() as evidence:
        record_source_evidence(SOURCE["url"], {"raw_content": "Measured under condition A."})
    h.researcher.return_value["source_evidence"] = evidence
    error = ReportReviewFormatError('PRIVATE_RESPONSE', 'length', ['incomplete_response'])
    full.review_report.side_effect = error
    payload = request("Report measured outcome", "invalid-review", "invalid-review-turn")
    result = invoke(h.graph.ainvoke(payload, h.config))
    assert result["research_status"] == "partial" and result["final_report"] == ""
    assert result["report_reviews"][0]["diagnostics"] == error.diagnostics
    assert result["report_selection"]["stop_reason"] == "review_unavailable"
    assert 'PRIVATE_RESPONSE' not in json.dumps(result["report_reviews"])
    assert result["source_evidence"] == evidence
    again = invoke(h.graph.ainvoke(payload, h.config))
    assert again["report_reviews"] == result["report_reviews"]
    assert full.review_report.await_count == h.writer.await_count == 1


def test_initial_report_budget_failure_retains_results_and_safe_diagnostics(harness):
    from deep_research.report_review import ReportReviewBudgetError
    from deep_research.source_evidence import capture_source_evidence, record_source_evidence

    h = harness
    with capture_source_evidence() as evidence:
        record_source_evidence(SOURCE["url"], {"raw_content": "Measured under condition A."})
    h.researcher.return_value["source_evidence"] = evidence
    original = "Original candidate.[1]"
    revised = "Measured under condition A.[1]"
    h.writer.side_effect = [AIMessage(content=original), AIMessage(content=revised)]
    error = ReportReviewBudgetError("total_requests", limit=12, used=12,
                                   review_step="claim_review", requests=12)
    full.review_report.side_effect = error
    result = invoke(h.graph.ainvoke(request("Check condition A", "budget", "turn"), h.config))
    assert result["research_status"] == "partial" and result["final_report"] == ""
    assert result["notes"] and result["sources"] == [SOURCE] and result["source_evidence"] == evidence
    last, = result["report_reviews"]
    assert last["status"] == "unavailable" and last["error_type"] == "ReportReviewBudgetError"
    assert last["diagnostics"] == error.diagnostics
    assert result["report_selection"]["stop_reason"] == "review_budget"
    assert last["report_sha256"] == hashlib.sha256(original.encode()).hexdigest()
    assert h.writer.await_count == full.review_report.await_count == 1
    h.researcher.assert_awaited_once()


@pytest.mark.parametrize("accepted", [True, False])
def test_budget_recovery_audits_saved_revised_draft_without_generation(harness, tmp_path, monkeypatch, accepted):
    from uuid import uuid4
    from deep_research import report_streaming as reports
    from deep_research.event_journal import EventIdentity, EventJournal
    from deep_research.report_review import review_record

    h = harness
    parent_run, parent_attempt, recovery_run = (str(uuid4()) for _ in range(3))
    identity = EventIdentity(str(uuid4()), parent_run, "budget-research", "budget-turn")
    events = EventJournal(tmp_path / "reports.sqlite3")
    events.begin(identity)
    recorder = reports.ReportRecorder(identity, parent_attempt, lambda _: None, journal=events)
    candidate = "Saved revised finding.[1]\n\n### 来源\n[1] " + SOURCE["url"]
    recorder.start()
    recorder.delta(candidate)
    sha = hashlib.sha256(candidate.encode()).hexdigest()
    recorder.emit("finished", sha256=sha)
    recorder.emit("failed")
    recorder.close()
    previous = review_record(candidate, recorder.writing_attempt_id, {
        "status": "unavailable", "error_type": "ReportReviewBudgetError",
    })
    state = {
        "active_research_id": identity.research_id, "active_turn_id": identity.turn_id,
        "research_status": "partial", "research_phase": "writing", "supervisor_status": "completed",
        "report_reviews": [previous], "notes": ["Saved notes"], "sources": [SOURCE],
        "research_errors": [{"code": "report_failed", "node": "final_report_generation"}],
    }
    monkeypatch.setattr(reports, "get_config", lambda: {
        "configurable": {"thread_id": identity.thread_id, "run_id": recovery_run},
    })
    monkeypatch.setattr(reports, "get_stream_writer", lambda: lambda _: None)
    monkeypatch.setattr(full, "report_review_step_store", lambda *_: None)
    monkeypatch.setattr(full, "report_task_replies", lambda *_: [])
    full.review_report.return_value = {"passed": accepted, "issues": [] if accepted else ["Missing evidence"]}
    result = invoke(full.retry_report_review(state, identity.thread_id,
                                            {"run_id": parent_run, "attempt_id": parent_attempt},
                                            {"run_id": recovery_run}))
    assert result["research_status"] == ("succeeded" if accepted else "partial")
    assert result.get("final_report", "") == (candidate if accepted else "")
    assert result["report_reviews"][0] == previous
    assert result["report_reviews"][-1]["report_sha256"] == sha
    assert full.review_report.await_args.args[2] == candidate
    assert full.review_report.await_args.args[1]["_report_review_context"].requests == 0
    h.writer.assert_not_awaited()
    h.researcher.assert_not_awaited()
    full.review_report.assert_awaited_once()


@pytest.mark.parametrize("new_correction", [False, True])
def test_same_draft_review_cannot_authorize_writing_after_a_new_rejection(harness, capture, monkeypatch, new_correction):
    from deep_research.report_review import review_record
    from tests.test_report_repair import DRAFT, material

    source = material()["source_evidence"][0]
    correction = {"claim_id": 1, "claim_sha256": "1" * 64,
                  "source": {key: source[key] for key in ("url", "body_sha256", "start", "end")}}
    previous = review_record(DRAFT, "old", {
        "status": "unavailable", "error_type": "ReportReviewRequestError",
        **({"required_supplemental_correction": correction} if new_correction else {}),
    })
    state = {**material(), **capture.state, "research_status": "partial", "research_phase": "writing",
             "supervisor_status": "completed", "report_reviews": [previous], "notes": ["Saved notes"]}
    monkeypatch.setattr(full, "load_report_candidate", lambda *_: DRAFT)
    monkeypatch.setattr(full, "report_review_step_store", lambda *_: lambda *_: None)
    monkeypatch.setattr(full, "report_task_replies", lambda *_: [])
    full.review_report.return_value = {"passed": False, "issues": ["Still unverified"], "issue_claim_ids": [1],
                                     **({"supplemental_correction": correction} if new_correction else {})}
    result = invoke(full.retry_report_review(
        state, capture.identity.thread_id, {"run_id": "original", "attempt_id": "start"},
        {"run_id": capture.identity.run_id},
    ))
    assert result["research_status"] == "partial" and not result.get("final_report")
    assert len(result["report_reviews"]) == 2
    assert result["report_reviews"][0] == previous
    assert result["report_reviews"][-1]["report_sha256"] == previous["report_sha256"]
    assert [event["kind"] for event in capture.events] == ["started", "delta", "finished"]
    harness.writer.assert_not_awaited()
    harness.researcher.assert_not_awaited()
    full.review_report.assert_awaited_once()


def test_supplemental_proof_rejection_keeps_global_issue_and_summary_paired(harness, capture, monkeypatch):
    from deep_research.report_review import review_record
    from tests.test_report_repair import DRAFT, material

    source = material()["source_evidence"][0]
    correction = {"claim_id": 1, "claim_sha256": "1" * 64,
                  "source": {key: source[key] for key in ("url", "body_sha256", "start", "end")}}
    previous = review_record(DRAFT, "old", {"status": "unavailable", "error_type": "ReportReviewRequestError",
                                           "required_supplemental_correction": correction})
    state = {**material(), **capture.state, "research_status": "partial", "research_phase": "writing",
             "supervisor_status": "completed", "report_reviews": [previous], "notes": ["Saved notes"]}
    monkeypatch.setattr(full, "load_report_candidate", lambda *_: DRAFT)
    monkeypatch.setattr(full, "report_review_step_store", lambda *_: lambda *_: None)
    monkeypatch.setattr(full, "report_task_replies", lambda *_: [])
    full.review_report.return_value = {"passed": True, "issues": [], "source_support": [], "issue_claim_ids": [],
                                     "verification_summary": {"version": 1, "eligible_ids": [1], "verified_ids": [1],
                                                              "pending_ids": [], "findings": []}}
    result = invoke(full.retry_report_review(
        state, capture.identity.thread_id, {"run_id": "original", "attempt_id": "start"},
        {"run_id": capture.identity.run_id},
    ))
    latest = result["report_reviews"][-1]
    assert result["research_status"] == "partial" and not result.get("final_report")
    assert latest["passed"] is False and latest["issue_claim_ids"] == [0]
    assert latest["verification_summary"]["findings"] == [{"claim_id": 0, "message": latest["issues"][0]}]
    assert latest["verification_summary"]["verified_ids"] == [1]
    harness.writer.assert_not_awaited()
    full.review_report.assert_awaited_once()


@pytest.mark.parametrize("damage", [None, "same_run", "wrong_turn", "missing", "unrelated_edit", "prior_hash", "config"])
def test_restore_local_repair_only_from_matching_history(harness, monkeypatch, damage):
    from tests.test_report_repair import DRAFT, UPDATED, material, refusal
    from deep_research.report_review import review_record

    prior = refusal(verified_claim_support=[{"claim_id": 1}])
    interrupted = review_record(UPDATED, "revision", {
        "status": "unavailable", "revision_of_report_sha256": prior["report_sha256"],
    })
    state = {**material(), "active_research_id": "r", "active_turn_id": "turn",
             "report_reviews": [prior, interrupted, interrupted], "effective_config": {"id": 1}}
    record = {"research_id": "r", "configuration": {"id": 2 if damage == "config" else 1},
              "attempts": [{"run_id": "old", "attempt_id": "writing"},
                           {"run_id": "revision", "attempt_id": "failed", "parent_run_id": "old"}]}

    class Journal:
        def get(self, thread, turn):
            return record if (thread, turn) == ("thread", "turn") else None

    monkeypatch.setattr(full, "get_submission_journal", Journal)
    monkeypatch.setattr(full, "load_report_candidate", lambda identity, _attempt, _review:
                        DRAFT if identity.run_id == "old" and damage != "missing" else None)
    if damage == "wrong_turn":
        state["active_turn_id"] = "another"
    if damage == "prior_hash":
        prior["report_sha256"] = "0" * 64
    candidate = UPDATED.replace("第一项", "其他") if damage == "unrelated_edit" else UPDATED
    parent = {"run_id": "old"} if damage == "same_run" else {"run_id": "revision", "parent_run_id": "old"}
    restored = full.restore_claim_revision(state, "thread", parent, candidate)
    if damage in (None, "same_run"):
        assert list(restored[0].spans) == [2] and restored[1] == prior
    else:
        assert restored is None


@pytest.mark.parametrize("accepted,loop", [(True, False), (False, False), (True, True)])
def test_explicit_revision_reuses_saved_draft_and_audits_new_text(harness, monkeypatch, accepted, loop):
    from deep_research.report_review import review_record
    from deep_research.source_evidence import capture_source_evidence, record_source_evidence

    with capture_source_evidence() as evidence:
        record_source_evidence(SOURCE["url"], {"raw_content": "The fee is estimated."})
    candidate = "Old text."
    previous = review_record(candidate, "old", {
        "status": "completed", "passed": False,
        "issues": ["全文结构需要调整：Fix the fee."], "issue_claim_ids": [0],
    })
    state = {"active_research_id": "r", "active_turn_id": "t", "research_status": "partial",
             "research_phase": "writing", "supervisor_status": "completed",
             "report_reviews": [previous], "notes": ["Saved notes"], "sources": [SOURCE],
             "source_evidence": evidence,
             "research_errors": [{"code": "report_failed", "node": "final_report_generation"}]}
    saved = {}
    def step(key, value=None):
        if value is None:
            return saved.get(key)
        assert key not in saved
        saved[key] = value
        return True

    monkeypatch.setattr(full, "report_review_step_store", lambda *_: step)
    monkeypatch.setattr(full, "load_report_candidate", lambda *_: candidate)
    monkeypatch.setattr(full, "report_task_replies", lambda *_: [])
    full.review_report.return_value = {"passed": accepted, "issues": [] if accepted else ["Still unsupported"]}
    harness.writer.return_value = AIMessage(content="The fee is estimated.")
    if loop:
        harness.writer.side_effect = [full.RepeatedModelReasoning("loop"), harness.writer.return_value]
    args = state, "thread", {"run_id": "original", "attempt_id": "start"}, {"run_id": "recovery"}
    result = invoke(full.retry_report_review(*args))
    assert result["research_status"] == ("succeeded" if accepted else "partial")
    assert result.get("final_report", "") == ("The fee is estimated." if accepted else "")
    assert result["report_reviews"][-1]["revision_of_report_sha256"] == previous["report_sha256"]
    assert full.review_report.await_args.args[2] == "The fee is estimated."
    assert "Fix the fee." in harness.writer.await_args_list[0].args[0][-1].content
    full.review_report.assert_awaited_once()
    invoke(full.retry_report_review(*args))
    assert harness.writer.await_count == (2 if loop else 1)
    harness.researcher.assert_not_awaited()


def test_explicit_claim_edit_rechecks_unverified_text_and_ignores_minor_rewrites(harness, monkeypatch):
    from deep_research.report_review import review_report
    from tests.test_report_repair import DRAFT, FIX, UPDATED, accepted, answer, edits, material
    from tests.test_report_review_support import excerpt_checks, selection_payload

    h = harness
    h.researcher.return_value.update(material())
    full.review_report.side_effect = review_report
    h.writer.side_effect = [
        AIMessage(content=DRAFT), answer(selection_payload()),
        answer({"passed": False, "issues": ["权限例外缺失"], "issue_claim_ids": [2],
                "warnings": ["改写标题"]}),
        AIMessage(content=edits((2, FIX))),
        answer({**accepted([1, 2]), "warnings": ["可改进措辞"]}), excerpt_checks(1, 2),
    ]
    result = invoke(h.graph.ainvoke(request("Check permissions", "repair", "turn"), h.config))
    assert result["research_status"] == "partial" and result["final_report"] == ""
    assert h.writer.await_count == 3  # initial writing and verification, without semantic editing
    saved = {}
    monkeypatch.setattr(full, "report_review_step_store", lambda *_: (
        lambda key, value=None: saved.setdefault(key, value) if value is not None else saved.get(key)
    ))
    monkeypatch.setattr(full, "load_report_candidate", lambda *_: DRAFT)
    result = invoke(full.retry_report_review(
        result, "thread", {"run_id": "original", "attempt_id": "start"}, {"run_id": "revision"},
    ))
    assert result["research_status"] == "succeeded" and result["final_report"] == UPDATED
    first, last = result["report_reviews"]
    assert last["revision_of_report_sha256"] == first["report_sha256"]
    assert last["repaired_claim_ids"] == [2] and last["reused_claim_ids"] == []
    assert last["warnings"] == ["可改进措辞"] and len(last["source_support"]) == 2
    assert h.writer.await_count == 6
    assert "第一项有依据" not in h.writer.await_args_list[3].args[0][-1].content
    h.researcher.assert_awaited_once()


@pytest.mark.parametrize("mode", ["success", "invalid", "loop", "tampered"])
def test_explicit_local_repair_replay_and_failure_keep_original(harness, monkeypatch, mode):
    from tests.test_report_repair import DRAFT, FIX, UPDATED, edits, material, refusal

    previous = refusal()
    state = {**material(), "active_research_id": "r", "active_turn_id": "t", "research_status": "partial",
             "research_phase": "writing", "supervisor_status": "completed", "notes": ["Saved notes"],
             "report_reviews": [previous],
             "research_errors": [{"code": "report_failed", "node": "final_report_generation"}]}
    saved = {}

    def step(key, value=None):
        if value is None:
            return saved.get(key)
        assert key not in saved
        saved[key] = value
        return True

    monkeypatch.setattr(full, "report_review_step_store", lambda *_: step)
    monkeypatch.setattr(full, "load_report_candidate", lambda *_: DRAFT)
    monkeypatch.setattr(full, "report_task_replies", lambda *_: [])
    harness.writer.return_value = AIMessage(content=edits((1 if mode == "invalid" else 2, FIX)))
    if mode == "loop":
        harness.writer.side_effect = [full.RepeatedModelReasoning("loop"), harness.writer.return_value]
    args = state, "thread", {"run_id": "original", "attempt_id": "start"}, {"run_id": "recovery"}
    result = invoke(full.retry_report_review(*args))
    if mode == "invalid":
        assert result["research_status"] == "partial" and not result.get("final_report")
        assert result["report_reviews"][-1]["report_sha256"] == previous["report_sha256"]
        assert result["report_reviews"][-1]["revision_failure"]["error_type"] == "InvalidClaimRepair"
        assert "revision_failure" not in previous
        full.review_report.assert_not_awaited()
    else:
        assert result["final_report"] == UPDATED
        assert full.review_report.await_args.args[2] == UPDATED
        assert full.review_report.await_args.args[1]["_claim_repair"].candidate == DRAFT
        finished = next(value for key, value in saved.items() if key.endswith(":finished"))
        assert finished["repaired_claim_ids"] == [2]
        if mode == "tampered":
            finished["report"] = UPDATED.replace("第一项", "额外修改")
            finished["sha256"] = hashlib.sha256(finished["report"].encode()).hexdigest()
        replayed = invoke(full.retry_report_review(*args))
        if mode == "tampered":
            assert replayed["research_status"] == "partial" and not replayed.get("final_report")
            full.review_report.assert_awaited_once()
        else:
            assert replayed["final_report"] == UPDATED
    assert harness.writer.await_count == (2 if mode in {"loop", "invalid"} else 1)
    harness.researcher.assert_not_awaited()


@pytest.mark.parametrize("mode", ["original", "consistency", "wrong_source", "tampered", "second_write_failed"])
def test_explicit_revision_completes_two_local_audits_without_replaying_writes(harness, monkeypatch, mode):
    from deep_research.report_review import review_record, review_report
    from tests.test_report_repair import edits
    from tests.test_review_batches import Reviewer, material

    state, draft = material()
    draft = draft.replace("\n", "\n\n")
    initial = invoke(review_report(Reviewer(), state, draft))
    previous = review_record(draft, "old", {
        "status": "completed", "passed": False, "issues": ["First issue", "Second issue"],
        "issue_claim_ids": [1, 4], "source_conditions": initial["source_conditions"],
        "claim_context_version": initial["claim_context_version"],
        "verified_claim_support": [p for p in initial["source_support"] if p["claim_id"] not in (1, 4)],
    })
    state.update(active_research_id="r", research_status="partial", research_phase="writing",
                 supervisor_status="partial", report_reviews=[previous], notes=["Saved notes"],
                 research_errors=[{"code": "researcher_failed", "node": "supervisor_subgraph",
                                   "task_id": "failed", "follow_up_task_ids": ["later"]}],
                 research_events=[
                     {"task_id": task, "turn_id": "turn", "research_id": "r", "round": n,
                      "topic": "Saline water", "kind": kind}
                     for n, task, outcome in [(1, "failed", "failed"), (2, "later", "completed")]
                     for kind in ("delegated", outcome)
                 ])
    state["source_evidence"][1]["task_uses"] = [{"consumer_turn_id": "turn", "consumer_task_id": "later"}]
    saved = {}

    def store(_state, candidate):
        def step(key, value=None):
            if value is None:
                return saved.get((candidate, key))
            if (candidate, key) in saved:
                return False
            saved[candidate, key] = value
            return True
        return step

    reviewer = Reviewer()
    writes = []
    second = 2 if mode in ("consistency", "wrong_source") else 4

    async def answer(messages):
        content = messages[-1].content
        if content.startswith('{"targets"'):
            targets = [row["claim_id"] for row in json.loads(content)["targets"]]
            writes.append(targets)
            if len(writes) == 2 and mode == "second_write_failed":
                return AIMessage(content="{}")
            return AIMessage(content=edits(*[
                (cid, f"Saline water only, edit {len(writes)} for sample {cid}[{(cid - 1) % 3 + 1}].")
                for cid in targets
            ]))
        response = await reviewer.ainvoke(messages)
        data = json.loads(response.content)
        if "<Verified sources>" in content:
            assert '"later": [2, 5, 8, 11, 14, 17]' in messages[0].content
            if len(writes) == 1:
                data = {"passed": False, "issues": ["Omitted a condition"], "issue_claim_ids": [2]}
            else:
                data["task_coverage"] = [{"task_id": "failed", "follow_up_task_id": "later",
                                          "claim_ids": [3 if mode == "wrong_source" else 5]}]
        if "checks" in data and len(writes) == 1 and second == 4:
            data["checks"][-1]["issue"] = "One issue remains"
        response.content = json.dumps(data)
        return response

    monkeypatch.setattr(full, "report_review_step_store", store)
    monkeypatch.setattr(full, "load_report_candidate", lambda *_: draft)
    monkeypatch.setattr(full, "report_task_replies", lambda *_: [])
    full.review_report.side_effect = review_report
    harness.writer.side_effect = answer
    args = state, "thread", {"run_id": "old", "attempt_id": "start"}, {"run_id": "recover"}
    result = invoke(full.retry_report_review(*args))
    assert writes == [[1, 4], [second]]
    first = result["report_reviews"][1]
    assert first["revision_of_report_sha256"] == previous["report_sha256"]
    assert first["repaired_claim_ids"] == [1, 4] and first["issue_claim_ids"] == [second]
    if mode == "second_write_failed":
        assert not result.get("final_report") and result["research_status"] == "partial"
        assert first["revision_failure"]["error_type"] == "InvalidClaimRepair"
        assert result["report_reviews"][-1] == first
        return
    last = result["report_reviews"][-1]
    assert last["revision_of_report_sha256"] == first["report_sha256"]
    assert last["repaired_claim_ids"] == [second] and len(last["reused_claim_ids"]) == 16
    assert last["passed"] and len(last["source_support"]) == 17
    assert last["review_model_reads"] == (6 if second == 2 else 5)
    assert result["research_status"] == ("partial" if mode == "wrong_source" else "succeeded")
    assert bool(result["research_errors"]) == (mode == "wrong_source")
    assert result["report_writing_attempt_id"] == last["writing_attempt_id"] != first["writing_attempt_id"]
    if mode == "tampered":
        receipt = next(v for (_, key), v in saved.items() if key.endswith(":remaining:finished"))
        receipt["parent_sha256"] = "0" * 64
    calls = harness.writer.await_count
    replay = invoke(full.retry_report_review(*args))
    assert harness.writer.await_count == calls
    harness.researcher.assert_not_awaited()
    if mode == "tampered":
        assert not replay.get("final_report")
        assert replay["report_reviews"][-1]["revision_failure"]["reason"] == "report_revision_changed"
    else:
        assert replay["final_report"] == result["final_report"]


@pytest.mark.parametrize("stop", [
    "unchanged", "new_target", "global", "unverified", "reads", "requests", "time", "loop",
])
def test_explicit_revision_stops_before_unjustified_second_write(harness, monkeypatch, stop):
    from deep_research.review_stream import ROUND_SECONDS
    from tests.test_report_repair import URL, edits, material, refusal

    draft = "第一项 [1]。 第二项 [1]。 第三项 [1]。\n### 来源\n[1] " + URL
    previous = refusal(draft, issues=["First issue", "Second issue"], issue_claim_ids=[1, 2])
    state = {**material(), "active_research_id": "r", "active_turn_id": "t",
             "report_reviews": [previous], "notes": ["Saved notes"]}
    saved = {}
    monkeypatch.setattr(full, "report_review_step_store", lambda *_: (
        lambda k, v=None: saved.setdefault(k, v) if v is not None else saved.get(k)
    ))
    monkeypatch.setattr(full, "load_report_candidate", lambda *_: draft)
    monkeypatch.setattr(full, "report_task_replies", lambda *_: [])
    output = AIMessage(content=edits((1, "改正第一项 [1]。"), (2, "改正第二项 [1]。")))
    harness.writer.side_effect = [full.RepeatedModelReasoning("loop"), output] if stop == "loop" else [output]

    async def audit(_writer, current, candidate, **kwargs):
        context = current["_report_review_context"]
        if stop == "reads":
            context.reads = context.read_limit - 2
        if stop == "requests":
            context.requests = context.request_limit - 2
        if stop == "time":
            context.elapsed = ROUND_SECONDS
        ids = {"unchanged": [1, 2], "global": [0], "new_target": [3], "unverified": [3]}.get(stop, [2])
        return {"passed": False, "issues": [f"Missing {i}" for i in ids], "issue_claim_ids": ids,
                "review_batches": 1, "reused_claim_ids": [] if stop == "unverified" else [3],
                **({"rejection_step": "consistency_review"} if stop == "unverified" else {})}

    full.review_report.side_effect = audit
    result = invoke(full.retry_report_review(state, "thread", {"run_id": "old", "attempt_id": "start"},
                                            {"run_id": "recovery"}))
    assert result["research_status"] == "partial" and not result.get("final_report")
    assert len(result["report_reviews"]) == 2 and "revision_failure" not in result["report_reviews"][-1]
    assert harness.writer.await_count == (2 if stop == "loop" else 1)
    expected_reason = ("write_limit" if stop == "loop" else "review_budget" if stop in {"reads", "requests", "time"}
                       else "no_progress" if stop == "unchanged" else "no_safe_targets")
    assert result["report_selection"]["stop_reason"] == expected_reason
    assert not any(":remaining:" in key for key in saved)
    full.review_report.assert_awaited_once()


def test_continue_scope_repair_reuses_legacy_review_and_requires_full_audit(harness, monkeypatch):
    from deep_research.report_review import review_record, review_report
    from tests.test_report_scope import FACT, ISSUE, LIMIT, NOTE, REF, approval
    from tests.test_report_repair import answer
    from tests.test_report_review_support import selection_payload, excerpt_checks, review_state

    candidate = FACT + "\n\n" + LIMIT + REF
    previous = review_record(candidate, "old", {
        "status": "completed", "passed": False, "issues": [ISSUE], "issue_claim_ids": [0],
    })
    state = {**review_state(), "active_research_id": "r", "active_turn_id": "t", "research_status": "partial",
             "research_phase": "writing", "supervisor_status": "completed",
             "report_reviews": [previous], "notes": ["Saved notes"],
             "research_errors": [{"code": "report_failed", "node": "final_report_generation"}]}
    saved = {}

    def step(key, value=None):
        if value is None:
            return saved.get(key)
        assert key not in saved
        saved[key] = value
        return True

    monkeypatch.setattr(full, "report_review_step_store", lambda *_: step)
    monkeypatch.setattr(full, "load_report_candidate", lambda *_: candidate)
    monkeypatch.setattr(full, "report_task_replies", lambda *_: [])
    full.review_report.side_effect = review_report
    harness.writer.side_effect = [
        item.model_copy(update={"response_metadata": {"finish_reason": "stop"}})
        for item in (answer(selection_payload()), approval(), excerpt_checks(1))
    ]
    args = state, "thread", {"run_id": "prior", "attempt_id": "old"}, {"run_id": "scope-edit"}
    for _ in range(2):
        result = invoke(full.retry_report_review(*args))
        assert result["research_status"] == "succeeded"
        assert result["final_report"] == candidate.replace(LIMIT, NOTE)
        latest = result["report_reviews"][-1]
        assert latest["repaired_claim_ids"] == [2] and latest["source_support"][1]["scope_note"]
        assert latest["source_support"][0]["evidence"]
        assert latest["revision_of_report_sha256"] == previous["report_sha256"]
    harness.researcher.assert_not_awaited()
    assert harness.writer.await_count == 3


def test_partial_parallel_failure_preserves_successful_sibling(harness):
    h = harness
    h.planner.side_effect = [
        AIMessage(
            content="",
            tool_calls=[
                {
                    "id": "one",
                    "name": "ConductResearch",
                    "args": {"research_topic": "One"},
                },
                {
                    "id": "two",
                    "name": "ConductResearch",
                    "args": {"research_topic": "Two"},
                },
            ],
        ),
        AIMessage(
            content="",
            tool_calls=[{"id": "done", "name": "ResearchComplete", "args": {}}],
        ),
    ]
    h.researcher.side_effect = [
        h.researcher.return_value,
        RuntimeError("researcher unavailable"),
    ]
    result = invoke(
        h.graph.ainvoke(request("Question", "research-a", "turn-a"), h.config)
    )
    assert result["research_status"] == "partial"
    assert result["final_report"]
    assert result["notes"] == ["Valid finding [1]"]
    assert result["sources"] == [SOURCE]


@pytest.mark.parametrize(
    "response",
    [
        RuntimeError("PRIVATE WRITER PAYLOAD"),
        AIMessage(content=""),
        AIMessage(content="## 研究未完成"),
    ],
)
def test_writer_failure_is_partial_with_notes(harness, response):
    h = harness
    if isinstance(response, Exception):
        h.writer.side_effect = response
    else:
        h.writer.return_value = response
    result = invoke(
        h.graph.ainvoke(request("Question", "research-a", "turn-a"), h.config)
    )
    assert result["research_status"] == "partial"
    assert result["final_report"] == result["report_research_id"] == ""
    assert result["notes"] and result["sources"]
    assert "PRIVATE WRITER PAYLOAD" not in str(result["research_errors"])


def test_supervisor_model_exception_is_failure(harness):
    harness.planner.side_effect = RuntimeError("Unavailable")
    result = invoke(
        harness.graph.ainvoke(
            request("Question", "research-a", "turn-a"), harness.config
        )
    )
    assert result["research_status"] == "failed"
    harness.writer.assert_not_awaited()


def test_scoping_failure_has_safe_status(harness):
    harness.scoping.side_effect = RuntimeError("sensitive gateway payload")
    result = invoke(
        harness.graph.ainvoke(
            request("Question", "research-a", "turn-a"), harness.config
        )
    )
    assert result["research_status"] == "failed"
    assert result["research_errors"][0]["code"] == "clarification_failed"
    assert "sensitive" not in str(result["research_errors"])


def test_thinking_and_failed_notes_are_not_research_evidence():
    messages = [
        ToolMessage(content="Private strategy", name="think_tool", tool_call_id="1"),
        ToolMessage(
            content="## 研究未完成\nNothing", name="ConductResearch", tool_call_id="2"
        ),
        ToolMessage(content="Valid finding", name="ConductResearch", tool_call_id="3"),
    ]
    assert supervisor.get_notes_from_tool_calls(messages) == ["Valid finding"]


def test_original_requirements_survive_brief_and_delegation_omissions(harness):
    h = harness
    original = (
        "先调用 load_skill，skill_name=product-comparison。"
        "仅使用 https://example.com/research。请用简单关键词查询，约 500 字。"
    )
    seen = []

    def research(messages):
        seen.append(messages)
        if any(isinstance(m, ToolMessage) and m.name == "tavily_search" for m in messages):
            return AIMessage(content="Ready to compress")
        return AIMessage(content="", tool_calls=[{
            "id": "search", "name": "tavily_search", "args": {"query": "simple keywords"},
        }])

    search = SimpleNamespace(invoke=lambda args: format_search_output({
        SOURCE["url"]: {"title": SOURCE["title"], "content": "Conditional evidence"},
    }))
    with (
        patch.object(supervisor, "researcher_agent", worker.researcher_agent_skills),
        patch.object(worker, "model_with_tools", SimpleNamespace(invoke=research)),
        patch.object(worker, "compress_model", SimpleNamespace(invoke=lambda _: AIMessage(content="Conditional finding [1]"))),
        patch.dict(worker.tools_by_name, {"tavily_search": search}),
    ):
        result = invoke(h.graph.ainvoke(request(original, "r-constraints", "t-constraints"), h.config))
    assert result["research_status"] == "succeeded"
    assert result["research_brief"] == "Current brief"  # model omitted every requirement
    assert result["user_requirements"] == original
    assert result["research_constraints"] == {
        "required_skills": ["product-comparison"],
        "allowed_source_urls": [SOURCE["url"]],
    }
    assert original in seen[0][0].content and "Current brief" in seen[0][0].content
    assert seen[0][1].content == "Current topic"  # scope remains distinct
    assert any(m.name == "loaded_methodology" and "产品对比方法论" in m.content for m in seen[0])
    events = result["research_events"]
    loaded = next(e for e in events if e["kind"] == "tool_finished" and e.get("tool") == "load_skill")
    searched = next(e for e in events if e["kind"] == "tool_started" and e.get("tool") == "tavily_search")
    assert loaded["query"] == "product-comparison"
    assert loaded["sequence"] < searched["sequence"]
    assert "产品对比方法论" not in str(result["raw_notes"])
    assert original in h.writer.call_args.args[0][0].content


def test_writer_cannot_publish_a_url_not_returned_by_search(harness):
    harness.writer.return_value = AIMessage(content="Unsupported fact [1].\n[1] https://example.com/other-version")
    result = invoke(harness.graph.ainvoke(request("Question", "r-citation", "t-citation"), harness.config))
    assert result["research_status"] == "partial"
    assert result["final_report"] == ""
    assert result["sources"] == [SOURCE]
    assert result["notes"]


def test_sources_are_deduplicated_from_search_records_and_urls_are_safe():
    output = "--- SOURCE 1: A ---\nURL: https://example.com/a\n\nSUMMARY: text"
    source = {"title": "A", "url": "https://example.com/a"}
    assert extract_search_sources(output) == [source]
    assert merge_sources(
        [source], [source, {"title": "Bad", "url": "javascript:alert(1)"}]
    ) == [source]
    assert (
        merge_sources(
            [{"title": "Credentials", "url": "https://user:secret@example.com"}]
        )
        == []
    )


def test_config_endpoint_only_exposes_constructed_model_whitelist():
    payload = invoke(atlas_api.config(None))
    assert payload.status_code == 200
    config = json.loads(payload.body)
    assert config["graph_id"] == "research_agent_full"
    assert config["skills_mode"] == "auto"
    assert len(config["models"]) == 6
    assert all(
        set(model) == {"role", "model", "provider", "max_tokens"}
        for model in config["models"]
    )
    assert "test-key" not in payload.body.decode()
    with patch.dict(model_config._model_snapshots, {}, clear=True):
        assert invoke(atlas_api.config(None)).status_code == 503


def test_qwen_payload_diagnostic_survives_full_graph_without_credentials(
    harness, caplog
):
    harness.scoping.side_effect = ValueError(
        "Raw HTTP fallback received invalid choices payload (attempt 2/2): "
        "model=Qwen/example, choices_type=NoneType, choices_len=n/a, "
        "usage={'total_tokens': 0}, keys=['choices', 'usage'], base_url='https://private-endpoint'"
    )
    result = invoke(
        harness.graph.ainvoke(
            request("Question", "research-a", "turn-a"), harness.config
        )
    )
    assert result["research_status"] == "failed"
    assert "choices_type=NoneType" in caplog.text
    assert "total_tokens" in caplog.text
    assert "private-endpoint" not in caplog.text
    assert "payload_diagnostic" not in str(result["research_errors"])


def test_research_events_stream_before_child_finishes_and_match_checkpoint(harness):
    """Use the actual nested graph and sync tools, not a mocked event writer."""
    release_search = threading.Event()

    def research(messages):
        used = {
            message.name for message in messages if isinstance(message, ToolMessage)
        }
        if "load_skill" not in used:
            calls = [
                {
                    "id": "skill",
                    "name": "load_skill",
                    "args": {"skill_name": "academic-research"},
                }
            ]
        elif "tavily_search" not in used:
            calls = [
                {
                    "id": "search",
                    "name": "tavily_search",
                    "args": {"query": "public query"},
                },
                {
                    "id": "think",
                    "name": "think_tool",
                    "args": {"reflection": "PRIVATE REASONING"},
                },
            ]
        else:
            calls = []
        return AIMessage(content="PRIVATE MODEL TEXT", tool_calls=calls)

    def search(_args):
        assert release_search.wait(10), (
            "The custom event must arrive while the child is running"
        )
        return format_search_output(
            {SOURCE["url"]: {"title": SOURCE["title"], "content": "RAW TOOL TEXT"}}
        )

    async def collect():
        seen, final = [], None
        try:
            async for mode, value in harness.graph.astream(
                request("Question", "research-stream", "turn-stream"),
                harness.config,
                stream_mode=["custom", "values"],
            ):
                if mode == "custom":
                    assert value["type"] in {"atlas.research_event", "atlas.report_event"}
                    if value["type"] == "atlas.report_event":
                        continue
                    event = value["event"]
                    seen.append(event)
                    if (
                        event["kind"] == "tool_started"
                        and event["tool"] == "tavily_search"
                    ):
                        release_search.set()
                else:
                    final = value
        finally:
            release_search.set()
        return seen, final

    with (
        patch.object(supervisor, "researcher_agent", worker.researcher_agent_skills),
        patch.object(worker, "model_with_tools", SimpleNamespace(invoke=research)),
        patch.object(
            worker,
            "compress_model",
            SimpleNamespace(
                invoke=lambda _: AIMessage(content="Valid compressed notes")
            ),
        ),
        patch.dict(
            worker.tools_by_name,
            {
                "tavily_search": SimpleNamespace(invoke=search),
                "load_skill": SimpleNamespace(invoke=lambda _: "PRIVATE SKILL BODY"),
                "think_tool": SimpleNamespace(invoke=lambda _: "PRIVATE REASONING"),
            },
        ),
    ):
        events, final = invoke(collect())
    assert final["research_status"] == "succeeded"
    assert events == final["research_events"]
    assert [event["sequence"] for event in events] == list(range(1, len(events) + 1))
    assert {event["research_id"] for event in events} == {"research-stream"}
    assert {event["turn_id"] for event in events} == {"turn-stream"}
    assert len({event["task_id"] for event in events}) == 1
    assert events[0]["kind"] == "delegated"
    assert events[-1]["kind"] == "completed"
    assert events[-1]["output"] == "Valid compressed notes"
    assert events[-1]["sources"] == [SOURCE]
    assert {"compression_started", "compression_finished"} <= {
        event["kind"] for event in events
    }
    serialized = json.dumps(events)
    assert "PRIVATE" not in serialized and "RAW TOOL TEXT" not in serialized
    assert "public query" in serialized and "academic-research" in serialized
    assert harness.graph.get_state(harness.config).values["research_events"] == events


@pytest.mark.parametrize("stop", ["no_effective_next_step", "tool_decision_unavailable", "supervisor_decision_not_saved", "materials_sufficient", "budget_exhausted"])
@pytest.mark.parametrize("limited", [False, True])
def test_l15_l16_same_facts_settle_identically_in_supervisor_and_report(stop, limited):
    from tests.comparison_direction_fixtures import material_state, native_gap_state
    from deep_research.research_budget import validate_coverage
    state = native_gap_state()[0] if limited else material_state(origin=True)
    state.update(research_iterations=4, research_stop_reason=stop, supervisor_status="completed")
    state["research_coverage"] = validate_coverage(state, [])
    messages = [ToolMessage(content=state["notes"][0], name="ConductResearch", tool_call_id="integrated")]
    result = supervisor._finish(state, messages, []).update
    assert result["supervisor_status"] == ("partial" if limited else "completed")
    complete = full.complete_report({**state, **result, "notes": [*state["notes"], *result["notes"]]}, "# 完整比较报告\n已经取得材料，尚未判断项目继续明确保留。", {}, [], result["research_errors"])
    assert complete["research_status"] == ("partial" if limited else "succeeded")
    assert complete["research_phase"] == "complete" and result["research_stop_reason"] == stop
    if not limited:
        assert any(row["status"] == "pending" for row in result["research_coverage"]["directions"])


@pytest.mark.parametrize("blocker", ["missing", "damaged", "false_complete", "no_material", "awaiting_input", "pending", "unknown", "failed"])
def test_l17_report_presence_cannot_override_blockers_or_damaged_facts(blocker):
    from tests.comparison_direction_fixtures import material_state
    from deep_research.research_budget import validate_coverage
    state = material_state(origin=True)
    state.update(research_coverage=validate_coverage(state, []), supervisor_status="completed", research_stop_reason="tool_decision_unavailable")
    errors = []
    if blocker == "missing":
        state.pop("research_coverage")
    elif blocker == "damaged":
        state["research_coverage"]["version"] = 99
    elif blocker == "false_complete":
        state["research_coverage"]["complete"] = True
    elif blocker == "no_material":
        state.update(notes=[], sources=[], source_evidence=[])
    elif blocker == "unknown":
        errors = [{"code": "researcher_receipt_unknown", "node": "supervisor_subgraph", "message": "实际外发待对账"}]
    else:
        state["task_records"][0]["status"] = blocker
    result = full.complete_report(state, "# 一份正文\n正文不是成功证明。", {}, [], errors)
    assert result["research_status"] != "succeeded"
    assert result["research_status"] == ("failed" if blocker == "no_material" else "awaiting_input" if blocker == "awaiting_input" else
                                         "running" if blocker in {"pending", "unknown"} else "partial")


def test_parallel_and_later_delegations_keep_distinct_task_outcomes(harness):
    def delegate(call_id, topic):
        return {
            "id": call_id,
            "name": "ConductResearch",
            "args": {"research_topic": topic},
        }

    harness.planner.side_effect = [
        AIMessage(
            content="", tool_calls=[delegate("same-id", "One"), delegate("two", "Two")]
        ),
        AIMessage(content="", tool_calls=[delegate("same-id", "Three")]),
        AIMessage(
            content="",
            tool_calls=[{"id": "done", "name": "ResearchComplete", "args": {}}],
        ),
    ]

    async def investigate(state):
        if state["research_topic"] == "Two":
            raise RuntimeError("PRIVATE PROVIDER PAYLOAD")
        await asyncio.sleep(0)
        return {"compressed_research": state["research_topic"], "sources": [SOURCE]}

    harness.researcher.side_effect = investigate
    final = invoke(
        harness.graph.ainvoke(
            request("Question", "research-rounds", "turn-rounds"), harness.config
        )
    )
    events = final["research_events"]
    delegated = [event for event in events if event["kind"] == "delegated"]
    assert [(event["round"], event["topic"]) for event in delegated] == [
        (1, "One"),
        (1, "Two"),
        (2, "Three"),
    ]
    assert len({event["task_id"] for event in delegated}) == 3
    outcomes = {
        event["task_id"]: event["kind"]
        for event in events
        if event["kind"] in {"failed", "completed"}
    }
    assert [outcomes[event["task_id"]] for event in delegated] == [
        "completed",
        "failed",
        "completed",
    ]
    assert final["research_status"] == "partial" and final["final_report"]
    assert "PRIVATE PROVIDER PAYLOAD" not in str(events)


def test_simultaneous_threads_do_not_share_event_recorders(harness):
    async def run_both():
        return await asyncio.gather(
            *[
                harness.graph.ainvoke(
                    request("Question", f"research-{i}", f"turn-{i}"),
                    {"configurable": {"thread_id": f"thread-{i}"}},
                )
                for i in range(2)
            ]
        )

    for index, result in enumerate(invoke(run_both())):
        assert result["research_status"] == "succeeded"
        assert result["research_events"]
        assert {event["research_id"] for event in result["research_events"]} == {
            f"research-{index}"
        }
        assert {event["turn_id"] for event in result["research_events"]} == {
            f"turn-{index}"
        }


def test_event_payload_redaction_and_stream_failure_do_not_break_research(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "secret-event-test-key")
    with capture_research_events("research", "turn") as events:
        with researcher_task("call", "topic secret-event-test-key", 1):
            emit_research_event(
                "tool_started", tool="think_tool", query="PRIVATE REASONING"
            )
            emit_research_event(
                "tool_started",
                tool="tavily_search",
                query="query secret-event-test-key",
            )
            emit_research_event("completed", output="x" * 9000, sources=[SOURCE])
    assert "secret-event-test-key" not in str(events)
    assert "PRIVATE REASONING" not in str(events)
    assert "[redacted]" in str(events)
    assert events[-1]["output"].endswith("…（已截断）")
    assert len(events[-1]["output"]) < 8050
    # A disconnected observer never changes the graph's business outcome.
    with patch(
        "deep_research.research_events.get_stream_writer",
        return_value=lambda _: (_ for _ in ()).throw(RuntimeError("closed")),
    ):
        with capture_research_events("research", "turn") as events:
            with researcher_task("call", "topic", 1):
                emit_research_event("completed", output="valid result")
    assert events[-1]["kind"] == "completed"
