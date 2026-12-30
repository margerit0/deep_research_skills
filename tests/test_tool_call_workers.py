"""Real in-process Worker graph with deterministic model and Tavily substitutes."""

import asyncio
import json
import hashlib
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


def test_s15_independent_process_reads_the_same_question_plan_without_reconstruction(tmp_path, monkeypatch):
    monkeypatch.setenv("LANGGRAPH_DISABLE_FILE_PERSISTENCE", "false")
    from deep_research.research_worker_queue import enqueue, delivery
    from tests.question_plan_fixtures import persisted_tasks
    state, journal, _, tasks, response, calls = persisted_tasks(tmp_path)
    call = calls[0]
    plan = response.response_metadata["atlas_task_plans"][call["id"]]
    payload = {"call": {key: value for key, value in call.items() if key != "_execution_plan"}, "plan": plan,
               "state": {key: value for key, value in state.items() if key != "messages"}}
    job = enqueue(tasks, tasks.task_id(1, call["id"]), payload, 1)
    run = subprocess.run([sys.executable, "-m", "tests.tool_call_worker_process", str(tmp_path), "question-plan"],
                         capture_output=True, text=True, timeout=45)
    assert run.returncode == 0, run.stderr
    observed = json.loads((tmp_path / "worker-observations.json").read_text(encoding="utf-8"))
    assert not observed.get("errors"), observed
    assert observed["objectives"] == [plan["objective"]] and observed["queries"] == [plan["objective"]]
    assert observed["model_reads"] == 2 and observed["compression_reads"] == 1
    assert observed["isolation"]["blocked_connections"] == observed["isolation"]["real_external_requests"] == 0
    status, result = delivery(journal, job)
    assert status == "completed" and result["compressed_research"]
    before = tasks.execution_plan(tasks.task_id(1, call["id"]))
    repeated = subprocess.run([sys.executable, "-m", "tests.tool_call_worker_process", str(tmp_path), "question-plan"],
                              capture_output=True, text=True, timeout=45)
    assert repeated.returncode == 0
    assert json.loads((tmp_path / "worker-observations.json").read_text(encoding="utf-8"))["model_reads"] == 0
    assert tasks.execution_plan(tasks.task_id(1, call["id"])) == before
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from deep_research import research_agent_skills as worker, utils
from deep_research.research_budget import dispatch_query, profile_snapshot
from deep_research.submission_journal import SubmissionJournal
from deep_research.usage_accounting import receipt_usage, usage_scope


def inputs():
    return {"research_id": "worker-study", "turn_id": "turn", "budget_task_id": "task-one",
            "research_topic": "核对公开版本条件", "user_requirements": "核对公开版本条件",
            "researcher_messages": [HumanMessage(content="核对公开版本条件")],
            "research_constraints": {"required_skills": [], "allowed_source_urls": None},
            "effective_config": {"report_policy_version": 2, "research_budget": profile_snapshot("standard")}}


@pytest.mark.parametrize("query", [None, 42, "site:docs.example.org"])
def test_e18_invalid_search_is_corrected_before_query_reservation(tmp_path, monkeypatch, query):
    state, sent, messages = inputs(), [], []
    bad = {} if query is None else {"query": query}
    responses = iter([AIMessage(content="", tool_calls=[{"id": "bad", "name": "tavily_search", "args": bad}]),
        AIMessage(content="", tool_calls=[{"id": "repair_1", "name": "tavily_search", "args": {"query": "documented version condition"}}]),
        AIMessage(content="已取得材料，结束检索。")])
    def decide(current):
        messages.append(current)
        if len(messages) == 2:
            assert not sent
        return next(responses)
    def search(queries, **kwargs):
        dispatch_query()
        sent.extend(queries)
        return [{"results": [{"title": "Conditions", "url": "https://docs.example.org/condition",
                               "content": "The documented feature requires a supported version."}]}]
    monkeypatch.setattr(worker, "model_with_tools", SimpleNamespace(invoke=decide))
    monkeypatch.setattr(utils, "tavily_search_multiple", search)
    monkeypatch.setattr(worker, "compress_model", SimpleNamespace(invoke=lambda _: AIMessage(content="已确认版本条件 [1]。")))
    journal = SubmissionJournal(tmp_path / "worker.sqlite3")
    with usage_scope(state, "supervisor_tools", journal=journal, thread_id="thread", run_id="run"):
        result = asyncio.run(worker.researcher_agent_skills.ainvoke(state))
    assert sent == ["documented version condition"] and len(messages) == 3
    assert "args.query" in messages[1][-1].content
    assert result["compressed_research"] == "已确认版本条件 [1]。"
    tool_messages = [message for message in result["researcher_messages"] if isinstance(message, ToolMessage)]
    assert [(message.tool_call_id, message.status) for message in tool_messages] == [("bad", "success")]
    totals = receipt_usage(journal, "thread", state["research_id"], "run")["run_totals"]
    assert totals["corrections"] == 1 and totals["new_queries"] == 1 and totals["model_requests"] == 4


@pytest.mark.parametrize("correct", [False, True])
def test_e19_e21_mixed_cached_new_and_bad_think_never_repeat_search(tmp_path, monkeypatch, correct):
    state, sent, compression = inputs(), [], []
    cached = utils.format_search_output({"https://docs.example.org/old": {"title": "Old", "url": "https://docs.example.org/old",
        "content": "Already confirmed original condition.", "raw_content": "Already confirmed original condition."}})
    key = json.dumps({"query": "old condition"}, sort_keys=True)
    state.update(successful_searches={key: cached}, search_call_ids={key: "old-id"}, search_count=1,
                 sources=[{"url": "https://docs.example.org/old", "title": "Old"}])
    state["researcher_messages"] += [AIMessage(content="", tool_calls=[{"id": "old-id", "name": "tavily_search", "args": {"query": "old condition"}}]),
                                      ToolMessage(name="tavily_search", tool_call_id="old-id", content=cached)]
    good = [{"id": "reuse", "name": "tavily_search", "args": {"query": " old condition ", "max_results": 3}},
            {"id": "new", "name": "tavily_search", "args": {"query": "new condition"}}]
    broken = {"id": "bad-think", "name": "think_tool", "args": {"reflection": 42}}
    repaired = {"id": "repair_3", "name": "think_tool", "args": {"reflection": "核对材料" if correct else 42}}
    responses = iter([AIMessage(content="", tool_calls=[*good, broken]), AIMessage(content="", tool_calls=[*good, repaired]),
                      AIMessage(content="取证完成。")])
    model = Mock(side_effect=lambda _: next(responses))
    def search(queries, **kwargs):
        dispatch_query()
        sent.extend(queries)
        return [{"results": [{"title": "New", "url": "https://docs.example.org/new", "content": "New documented condition."}]}]
    def compress(messages):
        compression.append(messages)
        return AIMessage(content="原条件和新增条件均已保存 [1][2]。")
    monkeypatch.setattr(worker, "model_with_tools", SimpleNamespace(invoke=model))
    monkeypatch.setattr(utils, "tavily_search_multiple", search)
    monkeypatch.setattr(worker, "compress_model", SimpleNamespace(invoke=compress))
    journal = SubmissionJournal(tmp_path / "mixed.sqlite3")
    with usage_scope(state, "supervisor_tools", journal=journal, thread_id="thread", run_id="run"):
        result = asyncio.run(worker.researcher_agent_skills.ainvoke(state))
    assert sent == ["new condition"] and len(compression) == 1
    assert model.call_count == (3 if correct else 2)
    assert "args.reflection" not in json.dumps([message.content for message in compression[0]], ensure_ascii=False)
    assert "bad-think" not in result["compressed_research"]
    receipts = [message for message in result["researcher_messages"] if isinstance(message, ToolMessage)]
    assert sum(message.tool_call_id == "reuse" for message in receipts) == 1
    assert sum(message.tool_call_id == "new" for message in receipts) == 1
    assert sum(message.tool_call_id == "bad-think" for message in receipts) == (1 if correct else 0)
    totals = receipt_usage(journal, "thread", state["research_id"], "run")["run_totals"]
    assert totals["corrections"] == 1 and totals["new_queries"] == 1


@pytest.mark.parametrize("tool", ["scope", "skill", "question"])
def test_e20_unauthorized_actions_never_buy_a_parameter_correction(tmp_path, monkeypatch, tool):
    state = inputs()
    if tool == "scope":
        from tests.test_research_coverage import coverage_state
        scoped = coverage_state()
        state.update(research_id=scoped["research_id"], research_constraints=scoped["research_constraints"])
        call = {"id": "denied", "name": "tavily_search", "args": {"query": "Beta Terminal installation"}}
    elif tool == "skill":
        call = {"id": "denied", "name": "load_skill", "args": {"skill_name": "unknown-skill"}}
    else:
        call = {"id": "denied", "name": "request_user_input", "args": {"question": "未经授权的问题"}}
    model = Mock(return_value=AIMessage(content="", tool_calls=[call]))
    search = Mock(side_effect=AssertionError("No search permission"))
    monkeypatch.setattr(worker, "model_with_tools", SimpleNamespace(invoke=model))
    monkeypatch.setattr(utils, "tavily_search_multiple", search)
    journal = SubmissionJournal(tmp_path / "denied.sqlite3")
    with usage_scope(state, "supervisor_tools", journal=journal, thread_id="thread", run_id="run"):
        result = asyncio.run(worker.researcher_agent_skills.ainvoke(state))
    assert model.call_count == 1 and search.call_count == 0 and result["sources"] == []
    assert result["compressed_research"].startswith("## 研究未完成")
    assert receipt_usage(journal, "thread", state["research_id"], "run")["run_totals"]["corrections"] == 0


@pytest.mark.parametrize("scenario,queries,reads,compressions,status", [
    ("corrected", 1, 3, 1, "completed"), ("mixed", 2, 3, 1, "completed"),
    ("raw", 1, 3, 1, "failed"), ("empty", 0, 2, 0, "failed"),
])
def test_e18_e21_independent_worker_keeps_results_and_never_replays_a_finished_job(
        tmp_path, monkeypatch, scenario, queries, reads, compressions, status):
    from deep_research.research_tasks import ResearchTasks, read_tasks
    from deep_research.research_worker_queue import delivery, enqueue
    from deep_research.source_evidence import has_compression_fallback
    from deep_research import research_agent_full
    from deep_research.run_configuration import catalog, resolve_selection
    monkeypatch.setenv("LANGGRAPH_DISABLE_FILE_PERSISTENCE", "false")
    state = inputs()
    state["effective_config"] = resolve_selection({"version": 1, "models": catalog()["defaults"],
        "skills": {"mode": "manual", "allowed": []}, "research_budget_profile": "standard",
        "tavily_provider": "official"}, report_policy_version=2)
    state["research_iterations"] = 1
    journal = SubmissionJournal(tmp_path / "submissions.sqlite3")
    record = journal.reserve("thread", "turn", {"research_id": state["research_id"],
        "text": state["research_topic"]}, state["effective_config"])
    tasks = ResearchTasks(journal, "thread", record, state)
    call = {"id": "independent", "name": "ConductResearch", "args": {"research_topic": state["research_topic"]}}
    tasks.save_decision(1, AIMessage(content="", tool_calls=[call]), [call])
    identifier = tasks.task_id(1, call["id"])
    queued_state = {key: value for key, value in state.items() if key != "researcher_messages"}
    job = enqueue(tasks, identifier, {"call": call, "state": queued_state}, 1)
    command = [sys.executable, "-m", "tests.tool_call_worker_process", str(tmp_path), scenario]
    process = subprocess.run(command, capture_output=True, text=True, timeout=60)
    assert process.returncode == 0, process.stderr
    observations = json.loads((tmp_path / "worker-observations.json").read_text(encoding="utf-8"))
    assert len(observations["queries"]) == queries and observations["model_reads"] == reads, json.dumps(observations, indent=2)
    assert observations["compression_reads"] == compressions
    assert observations["isolation"]["real_external_requests"] == observations["isolation"]["blocked_connections"] == 0
    assert observations["isolation"]["blocked_storage_attempts"] == 0
    assert delivery(journal, job)[0] == status
    task, = read_tasks(journal, "thread", state["research_id"])
    assert task["status"] == status and bool(task.get("note")) == (status == "completed")
    assert bool(task["sources"]) == (queries > 0)
    if scenario == "raw":
        assert has_compression_fallback({**state, **delivery(journal, job)[1]})
    run_id = record["attempts"][0]["run_id"]
    totals = receipt_usage(journal, "thread", state["research_id"], run_id)["research_totals"]
    assert totals["corrections"] == 1 and totals["new_queries"] == queries
    assert totals["model_requests"] == reads + compressions
    restarted = subprocess.run(command, capture_output=True, text=True, timeout=60)
    assert restarted.returncode == 0, restarted.stderr
    assert receipt_usage(journal, "thread", state["research_id"], run_id)["research_totals"] == totals


@pytest.mark.parametrize("material", ["raw", "none"])
def test_e21_exhausted_decision_preserves_only_confirmed_originals(tmp_path, monkeypatch, material):
    from deep_research.source_evidence import capture_source_evidence, record_source_evidence, has_compression_fallback
    state = inputs()
    if material == "raw":
        url = "https://docs.example.org/confirmed"
        with capture_source_evidence() as records:
            record_source_evidence(url, {"title": "Confirmed", "raw_content": "Confirmed original supported condition."})
        state.update(sources=[{"title": "Confirmed", "url": url}], source_evidence=records)
    model = Mock(return_value=AIMessage(content="", tool_calls=[{"id": "bad", "name": "tavily_search", "args": {}}]))
    compression = Mock(side_effect=AssertionError("No usable search receipt to recompress"))
    monkeypatch.setattr(worker, "model_with_tools", SimpleNamespace(invoke=model))
    monkeypatch.setattr(worker, "compress_model", SimpleNamespace(invoke=compression))
    journal = SubmissionJournal(tmp_path / "originals.sqlite3")
    with usage_scope(state, "supervisor_tools", journal=journal, thread_id="thread", run_id="run"):
        result = asyncio.run(worker.researcher_agent_skills.ainvoke(state))
    assert model.call_count == 2 and compression.call_count == 0
    assert result["compressed_research"].startswith("## 研究未完成")
    assert has_compression_fallback({**state, **result}) == (material == "raw")
    assert result["source_evidence"] == state.get("source_evidence", [])
    assert receipt_usage(journal, "thread", state["research_id"], "run")["run_totals"]["new_queries"] == 0


def test_worker_does_not_hide_programming_errors_as_a_parameter_correction(tmp_path, monkeypatch):
    state = inputs()
    model = Mock(side_effect=[AIMessage(content="", tool_calls=[{"id": "bad", "name": "tavily_search", "args": {}}]),
                             ValueError("injected application bug")])
    monkeypatch.setattr(worker, "model_with_tools", SimpleNamespace(invoke=model))
    journal = SubmissionJournal(tmp_path / "programming.sqlite3")
    with usage_scope(state, "supervisor_tools", journal=journal, thread_id="thread", run_id="run"):
        with pytest.raises(ValueError, match="injected application bug"):
            worker.llm_call(state)
    assert model.call_count == 2


@pytest.mark.parametrize("outcome", ["temporary", "permanent", "empty", "unknown"])
def test_e20_actual_tool_failures_do_not_buy_a_model_parameter_correction(tmp_path, monkeypatch, outcome):
    import httpx
    from deep_research import call_retries
    from deep_research.usage_accounting import mark_dispatched, request_attempt, reserve_operation
    state, sent = inputs(), []
    query = {"query": "documented condition"}
    model = Mock(side_effect=[AIMessage(content="", tool_calls=[{"id": "one", "name": "tavily_search", "args": query}]),
                             AIMessage(content="取证结束，缺失材料保持未知。")])
    monkeypatch.setattr(worker, "model_with_tools", SimpleNamespace(invoke=model))
    monkeypatch.setattr(call_retries.time, "sleep", lambda _: None)
    def search(queries, **kwargs):
        def leaf():
            with request_attempt(messages="controlled tool read", operation="search"):
                dispatch_query()
                sent.extend(queries)
                if outcome == "temporary" and len(sent) == 1:
                    raise TimeoutError("temporary tool read")
                if outcome == "permanent":
                    request = httpx.Request("POST", "https://test.invalid/search")
                    raise httpx.HTTPStatusError("rejected", request=request, response=httpx.Response(401, request=request))
                return {"results": []}
        return [call_retries.retry_read(leaf)]
    monkeypatch.setattr(utils, "tavily_search_multiple", search)
    journal = SubmissionJournal(tmp_path / "tool-failure.sqlite3")
    with usage_scope(state, "supervisor_tools", journal=journal, thread_id="thread", run_id="run"):
        if outcome == "unknown":
            normalized = worker._search_key(query)
            step = "query:task-one:one:" + hashlib.sha256(normalized.encode()).hexdigest()
            from deep_research.research_budget import query_stage
            reserved = reserve_operation("search", step, dimension="query", stage=query_stage(state))
            mark_dispatched(reserved)
        if outcome == "permanent":
            with pytest.raises(httpx.HTTPStatusError):
                asyncio.run(worker.researcher_agent_skills.ainvoke(state))
        else:
            result = asyncio.run(worker.researcher_agent_skills.ainvoke(state))
            assert not result["sources"] and result["compressed_research"].startswith("## 研究未完成")
        totals = receipt_usage(journal, "thread", state["research_id"], "run")["run_totals"]
    assert len(sent) == {"temporary": 2, "permanent": 1, "empty": 1, "unknown": 0}[outcome]
    assert model.call_count == (1 if outcome == "permanent" else 2) and totals["corrections"] == 0
    assert totals["new_queries"] == 1
    if outcome == "unknown":
        with journal.connection() as db:
            assert db.execute("SELECT status FROM research_usage_operations WHERE dimension='query'").fetchone()[0] == "sent"
