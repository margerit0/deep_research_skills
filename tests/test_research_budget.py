"""Use the real tool, selection, evidence capture and researcher state without a network."""

import asyncio
import os
from unittest.mock import AsyncMock, Mock

import pytest
from langchain_core.messages import AIMessage, ToolMessage

for role in ("SCOPING", "SUPERVISOR", "RESEARCHER", "COMPRESSION", "SUMMARIZATION", "FINAL_REPORT"):
    os.environ.setdefault(f"{role}_MODEL", "dummy/model")
for name in ("OPENAI_API_KEY", "LLM_API_KEY", "TAVILY_API_KEY"):
    os.environ.setdefault(name, "test-key")


def queries(*names):
    return AIMessage(content="", tool_calls=[
        {"name": "tavily_search", "id": f"tool-{i}", "args": {"query": name}}
        for i, name in enumerate(names)
    ])


def page(url, text="valid evidence"):
    return {"title": url, "url": url, "content": text}


def test_stages_stop_oversized_tool_turns_and_preserve_ids(monkeypatch):
    from deep_research import research_agent_skills as worker, utils

    calls = []

    def search(names, **kwargs):
        calls.append(names[0])
        assert kwargs["max_results"] == 3
        return [{"results": [page(f"https://example.org/{names[0]}/{i}") for i in range(3)]}]

    monkeypatch.setattr(utils, "tavily_search_multiple", search)
    state = {}
    for expected in [15, 22, 25]:
        turn = queries(*(f"q{expected}-{i}" for i in range(9)))
        state = worker.tool_node({**state, "researcher_messages": [turn]})
        assert len(state["sources"]) == len(state["source_evidence"]) == expected
        assert state["search_count"] == len(calls)
        assert [x.tool_call_id for x in state["researcher_messages"]] == [t["id"] for t in turn.tool_calls]
        assert state["researcher_messages"][-1].status == "error"
        assert worker.after_tools(state) == ("llm_call" if expected < 25 else "compress_research")

    turn = queries(calls[0], "excess")
    final = worker.tool_node({**state, "researcher_messages": [turn]})
    assert [m.status for m in final["researcher_messages"]] == ["success", "error"]
    assert len(calls) == 9
    assert worker.prepare_requirements(final).goto == "compress_research"


def test_invalid_empty_and_repeated_pages_never_reach_summary(monkeypatch):
    from deep_research import research_agent_skills as worker, utils

    urls = ["https://example.org/1", "https://example.org/2", "https://docs.example.org/3"]
    old = [{"url": f"https://example.org/{i}", "title": "saved"} for i in range(1, 15)]
    items = [page(urls[0] + "#section"), page("bad"), page("https://a.org", "  "),
             page("https://news.example.org"), page(urls[2]), page("https://preferred.org")]
    monkeypatch.setattr(utils, "tavily_search_multiple", lambda *a, **k: [{"results": items}])
    seen = []
    def process(results):
        seen.extend(results)
        return results

    monkeypatch.setattr(utils, "process_search_results", process)
    result = worker.tool_node({"researcher_messages": [queries("test")], "sources": old,
                               "user_requirements": "Prefer https://preferred.org"})
    assert seen == ["https://preferred.org"]
    assert len(result["sources"]) == 15
    assert worker.tool_node({"researcher_messages": [queries("test")], "sources": old})["sources"][-1]["url"] == urls[2]


def test_empty_search_counts_and_old_receipts_restore(monkeypatch):
    from deep_research import research_agent_skills as worker, utils
    from deep_research.research_budget import query_count

    calls = []
    def search(names, **kwargs):
        calls.extend(names)
        return [{"results": []}]

    monkeypatch.setattr(utils, "tavily_search_multiple", search)
    state = worker.tool_node({"researcher_messages": [queries("one", "two")], "search_count": 14})
    assert calls == ["one"] and state["search_count"] == 15 and not state["sources"]
    assert worker.after_tools(state) == "compress_research"
    assert query_count({"successful_searches": {"key": "receipt"}}) == 1


def test_quoted_source_inside_page_does_not_spend_an_extra_slot(monkeypatch):
    from deep_research import research_agent_skills as worker, utils

    url = "https://example.org/actual"
    hit = {"url": url, "content": "quote\n--- SOURCE 4: unrelated ---\nURL: https://other.org/"}
    monkeypatch.setattr(utils, "tavily_search_multiple", lambda *a, **k: [{"results": [{}, hit]}])
    state = worker.tool_node({"researcher_messages": [queries("one", "two")]})
    assert [s["url"] for s in state["sources"]] == [url]
    assert len(state["source_evidence"]) == 1 and state["source_evidence"][0]["text"] == hit["content"]


def test_oversized_page_keeps_url_and_all_content():
    from deep_research.compression import INPUT_TARGET, batches, cost

    text = "深度研究" * 50_000
    header = "--- SOURCE 1: Title ---\nURL: https://example.org/page\n\nSUMMARY:\n"
    parts = list(batches("instructions", "topic", ["Search results: \n\n" + header + text]))
    assert len(parts) > 1
    contents = []
    for batch in parts:
        assert sum(cost(m.content) for m in batch) <= INPUT_TARGET
        for msg in batch[3:-1]:
            assert msg.content.startswith(header)
            contents.append(msg.content.removeprefix(header))
    assert "".join(contents) == text


def test_batch_resume_keeps_confirmed_note_and_does_not_repeat_search(monkeypatch):
    from deep_research import research_agent_skills as worker
    from deep_research.research_tasks import PausedRead, capture_progress

    state = {"search_count": 14, "researcher_messages": [
        ToolMessage(content=letter * 105_000, name="tavily_search", tool_call_id=letter)
        for letter in ("A", "B")
    ]}
    model = AsyncMock(side_effect=[AIMessage(content="one"), TimeoutError(), AIMessage(content="two")])
    monkeypatch.setattr(worker, "is_compatible_model", lambda _: True)
    monkeypatch.setattr(worker, "ainvoke_compression", model)
    with capture_progress(Mock(), "id", None, {}), pytest.raises(PausedRead) as paused:
        worker.compress_research(state)
    saved = paused.value.payload
    assert saved["search_count"] == 14 and list(saved["compression_batches"].values()) == ["one"]
    result = worker.compress_research({**state, **saved})
    assert result["compressed_research"] == "one\n\ntwo"
    assert model.await_count == 3
    assert model.await_args_list[1].args[1] == model.await_args_list[2].args[1]


def test_total_budget_cancels_pending_batch_without_publishing_partial_note(monkeypatch):
    from deep_research import research_agent_skills as worker

    calls = []
    async def read(model, messages):
        calls.append("start")
        try:
            await asyncio.sleep(10)
        finally:
            calls.append("close")

    monkeypatch.setattr(worker, "is_compatible_model", lambda _: True)
    monkeypatch.setattr(worker, "ainvoke_compression", read)
    monkeypatch.setattr(worker, "COMPRESSION_TOTAL", 0.05)
    state = {"researcher_messages": [ToolMessage(content="original", name="tavily_search", tool_call_id="a")]}
    result = worker.compress_research(state)
    assert calls == ["start", "close"] and result["raw_notes"] == ["original"]
    assert result["research_errors"][0]["code"] == "compression_failed"


def test_repeated_compression_splits_once_and_resumes_only_failed_part(monkeypatch):
    from deep_research import research_agent_skills as worker
    from deep_research.model_transport import CompressionRepeatedReasoning
    from deep_research.research_tasks import PausedRead, capture_progress

    urls = ["https://example.org/a", "https://example.org/b"]
    state = {"search_count": 1, "researcher_messages": [
        ToolMessage(content="\n".join(
            f"--- SOURCE {index}: Page ---\nURL: {url}\n\nSUMMARY:\n" + "Evidence " * 200
            for index, url in enumerate(urls, 1)
        ), name="tavily_search", tool_call_id="search"),
    ]}
    model = AsyncMock(side_effect=[
        CompressionRepeatedReasoning(), AIMessage(content="first"), TimeoutError(), AIMessage(content="second"),
    ])
    monkeypatch.setattr(worker, "is_compatible_model", lambda _: True)
    monkeypatch.setattr(worker, "ainvoke_compression", model)
    monkeypatch.setattr(worker, "get_today_str", lambda: "2026-12-27")
    with capture_progress(Mock(), "id", None, {}), pytest.raises(PausedRead) as paused:
        worker.compress_research(state)
    saved = paused.value.payload
    assert len(saved["compression_splits"]) == 1
    assert list(saved["compression_batches"].values()) == ["first"]
    monkeypatch.setattr(worker, "get_today_str", lambda: "2026-12-28")
    result = worker.compress_research({**state, **saved})
    assert result["compressed_research"] == "first\n\nsecond"
    assert [source["url"] for source in result["sources"]] == urls
    assert model.await_count == 4
    assert model.await_args_list[2].args[1] == model.await_args_list[3].args[1]


def budgeted_state(profile="standard", **extra):
    from deep_research.research_budget import profile_snapshot
    return {"research_id": "shared-research", "turn_id": "shared-turn",
            "effective_config": {"research_budget": profile_snapshot(profile)}, **extra}


def test_shared_query_phases_local_reuse_empty_hit_and_transmission_retry(tmp_path, monkeypatch):
    """C3 exercises the real tool: two new queries, four actual search sends."""
    from deep_research import research_agent_skills as worker, utils, call_retries
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope, request_attempt, receipt_usage
    calls = []
    failures = 0

    class Client:
        def search(self, query, **kwargs):
            nonlocal failures
            with request_attempt(operation="search"):
                calls.append(query)
                if query == "retry" and failures < 2:
                    failures += 1
                    raise TimeoutError("offline controlled failure")
                return {"results": [] if query == "empty" else [page("https://example.org/retry")]}

    monkeypatch.setattr(utils, "synchronous_search_client", lambda _: Client())
    monkeypatch.setattr(call_retries.time, "sleep", lambda _: None)
    cached = "--- SOURCE 1: Saved ---\nURL: https://example.org/cached\n\nSUMMARY:\nSaved evidence."
    journal = SubmissionJournal(tmp_path / "queries.sqlite3")
    state = budgeted_state(researcher_messages=[queries("cached", "empty", "retry")],
                           successful_searches={'{"query": "cached"}': cached}, budget_task_id="task-a")
    with usage_scope(state, "tool_node", journal=journal, thread_id="thread", run_id="run"):
        result = worker.tool_node(state)
    assert calls == ["empty", "retry", "retry", "retry"]
    assert result["search_count"] == 3  # Includes one historical successful query.
    usage = receipt_usage(journal, "thread", "shared-research", "run")
    assert usage["run_totals"]["new_queries"] == 2
    assert usage["run_totals"]["search_requests"] == 4
    assert usage["run_totals"]["local_reuse"] == 1
    assert usage["budget"]["queries"]["used"] == 2
    # A replay does not dispatch the empty query or a completed search again.
    with usage_scope(state, "tool_node", journal=journal, thread_id="thread", run_id="run"):
        worker.tool_node(state)
    assert len(calls) == 4


@pytest.mark.parametrize("profile,first,second,total", [("quick", 8, 10, 12), ("standard", 16, 20, 24), ("deep", 26, 33, 40)])
def test_shared_stage_limits_carry_unused_quota_forward(tmp_path, profile, first, second, total):
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope, reserve_operation, mark_dispatched, settle_operation, advance_budget_stage
    from deep_research.research_budget import remaining_queries
    journal = SubmissionJournal(tmp_path / "stages.sqlite3")
    state = budgeted_state(profile)
    with usage_scope(state, "tool_node", journal=journal, thread_id="thread", run_id="run"):
        assert remaining_queries(state) == first
        for index in range(first):
            reserved = reserve_operation("search", f"q-{index}", dimension="query", stage=0)
            assert reserved.allowed
            mark_dispatched(reserved)
            settle_operation(reserved)
        assert not reserve_operation("search", "early-crosscheck", dimension="query", stage=0).allowed
        advance_budget_stage(1)
        assert remaining_queries(state) == second - first
        advance_budget_stage(2)
        assert remaining_queries(state) == total - first


@pytest.mark.parametrize("profile", ["quick", "standard", "deep"])
def test_actual_supervisor_input_and_writer_notes_are_bounded(tmp_path, monkeypatch, profile):
    """C8 captures actual model messages, including repeated tool material."""
    from copy import deepcopy
    import json
    from deep_research import multi_agent_supervisor as supervisor
    from deep_research.research_budget import bounded_writing_notes, coverage_prompt
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope
    notes = [("背景材料。" * 6200) + f"仅在对象 {i} 的指定版本可用；反例和限定必须保留。" for i in range(4)]
    messages = []
    expected_ids = []
    for index, note in enumerate(notes):
        calls = [
            {"id": f"task-{index}", "name": "ConductResearch", "args": {"research_topic": note}},
            {"id": f"reflection-{index}", "name": "think_tool", "args": {"reflection": note}},
        ]
        raw_calls = [{"id": call["id"], "type": "function", "function": {
            "name": call["name"], "arguments": json.dumps(call["args"], ensure_ascii=False),
        }} for call in calls]
        messages.append(AIMessage(content=note, tool_calls=calls, additional_kwargs={"tool_calls": raw_calls}))
        for call in calls:
            messages.append(ToolMessage(content=note, name=call["name"], tool_call_id=call["id"]))
            expected_ids.append(call["id"])
    state = budgeted_state(profile, supervisor_messages=messages, notes=notes,
                           user_requirements="比较版本条件，必须保留反例。")
    original = deepcopy(state)
    captured = []

    async def decide(model, sent):
        captured.extend(sent)
        return AIMessage(content="", tool_calls=[{"id": "done", "name": "ResearchComplete", "args": {}}])

    monkeypatch.setattr(supervisor, "current_tasks", lambda: None)
    monkeypatch.setattr(supervisor, "selected_model", lambda *a, **k: "offline")
    monkeypatch.setattr(supervisor, "ainvoke_with_stream_retry", decide)
    journal = SubmissionJournal(tmp_path / "context.sqlite3")
    with usage_scope(state, "supervisor", journal=journal, thread_id="thread", run_id="run"):
        asyncio.run(supervisor.supervisor(state))
    policy = state["effective_config"]["research_budget"]
    tool_messages = [m for m in captured if isinstance(m, ToolMessage)]
    history_ai = [m for m in captured if isinstance(m, AIMessage)]
    argument_chars = sum(len(json.dumps(call["args"], ensure_ascii=False)) for m in history_ai for call in m.tool_calls)
    assert sum(len(m.content) for m in tool_messages) + argument_chars + len(coverage_prompt(state)) <= policy["supervisor_context_chars"]
    assert [m.tool_call_id for m in tool_messages] == expected_ids
    assert [call["id"] for m in history_ai for call in m.tool_calls] == expected_ids
    assert all(not m.content and not m.additional_kwargs for m in history_ai)
    assert all(call["args"] == {} for m in history_ai for call in m.tool_calls)
    selected = bounded_writing_notes(state)
    assert sum(len(note) for note in selected) <= policy["writing_context_chars"]
    assert all(f"对象 {i}" in "".join(selected) for i in range(4))
    assert state == original


def test_coverage_uses_real_sources_and_does_not_promote_identification_link(tmp_path, monkeypatch):
    from deep_research import multi_agent_supervisor as supervisor
    from deep_research.research_budget import confirmed_directions, explicit_required_pages, validate_coverage
    from deep_research.source_evidence import capture_source_evidence, record_source_evidence
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope, receipt_usage
    urls = ["https://example.org/conditions", "https://example.org/required", "https://example.org/late-counterexample"]
    with capture_source_evidence() as evidence:
        for url in urls:
            record_source_evidence(url, {"title": url, "raw_content": "A supported condition and its exception."})
    state = budgeted_state(sources=[{"url": url, "title": url} for url in urls], source_evidence=evidence,
        scoping={"confirmed_scope": {"directions": ["条件", "对象比较", "例外"]}},
        user_requirements="对象 A https://identify.org/\n必须阅读 https://example.org/required")
    requirements = confirmed_directions(state)
    assert explicit_required_pages(state) == [urls[1]]
    findings = [{"direction_id": row["id"], "source_urls": [url], "gaps": [], "conflicts": []}
                for row, url in zip(requirements, urls)]
    assert validate_coverage(state, findings)["complete"]
    assert not validate_coverage(state, [{**row, "source_urls": ["https://invented.org/"]} for row in findings])["complete"]
    assert not validate_coverage(state, [findings[0], findings[1]])["complete"]
    messages = [AIMessage(content="", tool_calls=[{"name": "ResearchComplete", "id": "stop", "args": {"coverage": findings}}])]
    state.update(supervisor_messages=messages)
    journal = SubmissionJournal(tmp_path / "coverage.sqlite3")
    with usage_scope(state, "supervisor_tools", journal=journal, thread_id="thread", run_id="run"):
        result = asyncio.run(supervisor.supervisor_tools(state))
    assert result.goto == "__end__" and result.update["research_coverage"]["complete"]
    assert receipt_usage(journal, "thread", "shared-research", "run")["run_totals"]["model_requests"] == 0


def test_budgeted_pages_prefer_contiguous_local_originals_without_model(tmp_path):
    from deep_research.page_summaries import process_pages
    from deep_research.source_evidence import capture_source_evidence
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope, receipt_usage
    body = "完整原文；仅在指定平台和版本可用。" * 100
    state = budgeted_state()
    journal = SubmissionJournal(tmp_path / "originals.sqlite3")
    read = Mock(side_effect=AssertionError("local original must not start a model"))
    with usage_scope(state, "tool_node", journal=journal, thread_id="thread", run_id="run"), capture_source_evidence() as evidence:
        pages = process_pages({"https://example.org/page": {"title": "Page", "raw_content": body}}, read)
    assert body in pages["https://example.org/page"]["content"] and evidence[0]["text"] == body
    assert receipt_usage(journal, "thread", "shared-research", "run")["run_totals"]["model_requests"] == 0
    assert receipt_usage(journal, "thread", "shared-research", "run")["run_totals"]["original_reads"] == 1


def test_offline_cost_comparison_uses_same_pages_without_sacrificing_key_evidence(tmp_path):
    from scripts.offline_cost_acceptance import run_offline_comparison
    comparison = run_offline_comparison(tmp_path)
    before, after = (comparison["results"][name] for name in ("legacy", "standard"))
    assert after["summary_attempts"] < before["summary_attempts"]
    assert after["model_requests"] < before["model_requests"]
    assert after["summary_attempts"] <= 24 and after["new_queries"] <= 24
    assert after["supervisor_derived_chars"] <= 12000 and after["writing_derived_chars"] <= 24000
    for result in (before, after):
        assert result["required_sources_preserved"] and result["late_counterexamples_preserved"]
        assert result["direction_coverage_complete"] and not result["published"]
        assert result["known_input_tokens"] is None and result["known_output_tokens"] is None
    assert comparison["report_quality"] == "not_evaluated"


def test_source_target_requires_a_recorded_gap_before_new_query(tmp_path, monkeypatch):
    from deep_research import research_agent_skills as worker, utils
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope
    calls = []
    def search(queries, **kw):
        from deep_research.research_budget import dispatch_query
        dispatch_query()
        calls.extend(queries)
        return [{"results": []}]
    monkeypatch.setattr(utils, "tavily_search_multiple", search)
    journal = SubmissionJournal(tmp_path / "target.sqlite3")
    state = budgeted_state(researcher_messages=[queries("missing-condition")], budget_task_id="target-task",
                           budget_context={"source_count": 45})
    with usage_scope(state, "tool_node", journal=journal, thread_id="thread", run_id="run"):
        blocked = worker.tool_node(state)
        assert not calls and blocked["researcher_messages"][0].status == "error"
        allowed = worker.tool_node({**state, "budget_context": {"source_count": 45, "evidence_gap": "A required version condition is missing."}})
    assert calls == ["missing-condition"] and allowed["search_count"] == 1


@pytest.mark.parametrize("action,legacy_question", [("answer", False), ("answer", True), ("resume", False), ("material", False)])
def test_task_answer_records_a_gap_after_siblings_reach_source_target(tmp_path, monkeypatch, action, legacy_question):
    """An accepted version answer permits gap-directed work, never a budget reset."""
    from types import SimpleNamespace
    from langchain_core.messages import HumanMessage, messages_to_dict
    from deep_research import multi_agent_supervisor as supervisor, research_agent_skills as worker, utils
    from deep_research.research_budget import dispatch_query
    from deep_research.research_requirements import constraints_for
    from deep_research.research_tasks import ResearchTasks, read_tasks, RESUME_TASK, USE_MATERIAL
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import (
        usage_scope, receipt_usage, request_attempt, mark_usage_dispatched,
        reserve_operation, mark_dispatched, settle_operation,
    )
    journal = SubmissionJournal(tmp_path / "answered-gap.sqlite3")
    sources = [{"url": f"https://example.org/known-{i}", "title": "Known evidence"} for i in range(45)]
    state = budgeted_state(research_iterations=1, sources=sources,
                           research_coverage={"complete": True, "directions": [], "required_pages_missing": []})
    record = journal.reserve("thread", "turn", {"research_id": "shared-research", "text": "Version comparison", "expected_turn_id": None})
    tasks = ResearchTasks(journal, "thread", record, state)
    question = "内部试点采用哪个版本？"
    call = {"id": "version-task", "name": "ConductResearch", "args": {"research_topic": "Check the pilot version"}}
    if not legacy_question:
        call["args"]["clarification_question"] = question
    siblings = [{"id": f"sibling-{i}", "name": "ConductResearch", "args": {"research_topic": f"Direction {i}"}} for i in range(2)]
    calls = [*siblings, call]
    tasks.save_decision(1, AIMessage(content="", tool_calls=calls), calls)
    for index, sibling in enumerate(siblings):
        task_id = tasks.task_id(1, sibling["id"])
        tasks.claim(task_id)
        tasks.finish(task_id, "completed", {"compressed_research": "Confirmed sibling evidence", "sources": sources[:23] if index == 0 else sources[23:]})
    task_id = tasks.task_id(1, call["id"])
    tasks.claim(task_id)
    saved = {"clarification_question": question, "sources": [], "source_evidence": []}
    if legacy_question:
        saved["continuation"] = {"loaded_required_skills": [], "messages": messages_to_dict([
            HumanMessage(content=call["args"]["research_topic"]),
            AIMessage(content="", tool_calls=[{"id": "ask-version", "name": "request_user_input", "args": {"question": question}}]),
        ])}
    elif action != "answer":
        saved.update(recovery="decision", history=messages_to_dict([HumanMessage(content="Check the pilot version")]),
                     constraints=constraints_for(state), loaded_required_skills=[])
    tasks.finish(task_id, "awaiting_input", saved)
    siblings_before = [row for row in read_tasks(journal, "thread", "shared-research") if row["id"] != task_id]
    answer = {"answer": "Version 2.0", "resume": RESUME_TASK, "material": USE_MATERIAL}[action]
    reply = journal.reserve("thread", "answer", {"research_id": "shared-research", "text": answer,
                                                 "task_id": task_id, "expected_turn_id": "turn"})
    answering = ResearchTasks(journal, "thread", reply, state)
    answering.accept_answer()
    with usage_scope(state, "supervisor_tools", journal=journal, thread_id="thread", run_id="original-run"):
        old = reserve_operation("search", "already-known-query", dimension="query", stage=0)
        mark_dispatched(old)
        settle_operation(old)
    sent, captured = [], []

    def search(names, **kwargs):
        dispatch_query()
        with request_attempt(operation="search"):
            mark_usage_dispatched()
            sent.extend(names)
            return [{"results": [page("https://example.org/pilot-version-2", "Version 2.0 has a documented exception.")]}]

    async def research(inputs):
        captured.append(inputs)
        assert inputs["budget_context"]["source_count"] == 45
        inputs = {**inputs, "researcher_messages": [queries("pilot-version-2")]}
        with usage_scope(inputs, "tool_node"):
            result = worker.tool_node(inputs)
        return {**result, "compressed_research": "Documented version finding" if result["sources"] else ""}

    monkeypatch.setattr(utils, "tavily_search_multiple", search)
    monkeypatch.setattr(supervisor, "researcher_agent", SimpleNamespace(ainvoke=research))
    with usage_scope({**state, "turn_id": "answer"}, "supervisor_tools", journal=journal, thread_id="thread", run_id="answer-run"):
        status, output = asyncio.run(supervisor.investigate(state, call, answering))
        replay = asyncio.run(supervisor.investigate(state, call, answering))
    assert replay == (status, output)
    assert len(sent) == (1 if action == "answer" else 0)
    assert len(captured) == (0 if action == "material" else 1)
    gap = output["budget_context"]["evidence_gap"]
    if action == "answer":
        assert question in gap
    else:
        assert gap is None
    assert [row for row in read_tasks(journal, "thread", "shared-research") if row["id"] != task_id] == siblings_before
    usage = receipt_usage(journal, "thread", "shared-research", "answer-run")
    assert usage["budget"]["queries"]["used"] == (2 if action == "answer" else 1)
    assert usage["budget"]["queries"]["reserved"] == 0
    assert usage["run_totals"]["search_requests"] == len(sent)


def test_last_shared_query_is_claimed_once_by_two_actual_worker_tools(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from deep_research import research_agent_skills as worker, utils
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import (usage_scope, reserve_operation, mark_dispatched,
        settle_operation, advance_budget_stage, receipt_usage, request_attempt)
    journal = SubmissionJournal(tmp_path / "concurrent.sqlite3")
    base = budgeted_state()
    calls = []
    with usage_scope(base, "tool_node", journal=journal, thread_id="thread", run_id="run"):
        advance_budget_stage(1)
        advance_budget_stage(2)
        for index in range(23):
            receipt = reserve_operation("search", f"already-{index}", dimension="query", stage=2)
            mark_dispatched(receipt)
            settle_operation(receipt)

    def search(queries, **kwargs):
        from deep_research.research_budget import dispatch_query
        dispatch_query()
        with request_attempt(operation="search"):
            calls.extend(queries)
            return [{"results": []}]
    monkeypatch.setattr(utils, "tavily_search_multiple", search)

    def execute(task):
        state = {**base, "researcher_messages": [queries(f"same-words-{task}")], "budget_task_id": f"task-{task}"}
        with usage_scope(state, "tool_node", journal=journal, thread_id="thread", run_id="run"):
            return worker.tool_node(state)
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(execute, (0, 1)))
    assert len(calls) == 1
    assert sorted(item["researcher_messages"][0].status for item in outcomes) == ["error", "success"]
    assert receipt_usage(journal, "thread", "shared-research", "run")["budget"]["queries"]["used"] == 24
    execute(0)
    execute(1)
    assert len(calls) == 1
    other = {**base, "research_id": "other-research", "researcher_messages": [queries("independent")], "budget_task_id": "other-task"}
    with usage_scope(other, "tool_node", journal=journal, thread_id="thread", run_id="other-run"):
        worker.tool_node(other)
    assert len(calls) == 2


def test_summary_stop_is_persistent_and_preserves_archived_originals(tmp_path, monkeypatch):
    from deep_research import page_summaries as pages
    from deep_research.model_transport import IncompleteModelStream
    from deep_research.source_evidence import capture_source_evidence
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope, request_attempt, summary_disabled
    journal = SubmissionJournal(tmp_path / "summaries.sqlite3")
    state = budgeted_state()
    calls = []
    body = "Long background without a local matching paragraph. " * 240

    def read(text):
        with request_attempt(operation="page_summary"):
            calls.append(text)
            raise IncompleteModelStream("Controlled incomplete summary")
    monkeypatch.setattr(pages.random, "uniform", lambda *args: 0)
    with usage_scope(state, "tool_node", journal=journal, thread_id="thread", run_id="run"), capture_source_evidence() as evidence:
        for index in range(3):
            result = pages.process_pages({f"https://example.org/{index}": {"title": "Page", "raw_content": body}}, read, attempts=2)
            assert body in result[f"https://example.org/{index}"]["content"]
        assert summary_disabled()
    assert len(calls) == 3 and all(item["text"] == body for item in evidence)
    with usage_scope(state, "tool_node", journal=journal, thread_id="thread", run_id="recovered-run"):
        pages.process_pages({"https://example.org/after-recovery": {"title": "Page", "raw_content": body}}, read, attempts=2)
    assert len(calls) == 3
    with usage_scope({**state, "research_id": "another-research"}, "tool_node", journal=journal, thread_id="thread", run_id="other-run"):
        assert not summary_disabled()
        pages.process_pages({"https://example.org/independent": {"title": "Page", "raw_content": body}}, read, attempts=2)
    assert len(calls) == 5


def test_replayed_supervisor_delivery_does_not_advance_budget_again(tmp_path, monkeypatch):
    from deep_research import multi_agent_supervisor as supervisor
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope, budget_snapshot
    journal = SubmissionJournal(tmp_path / "phase-replay.sqlite3")
    state = budgeted_state(research_iterations=1, supervisor_messages=[AIMessage(content="", tool_calls=[{
        "name": "ConductResearch", "id": "existing-task", "args": {"research_topic": "specific condition"}}])])

    async def execute(*args):
        return "completed", {"compressed_research": "A confirmed research note", "sources": [], "source_evidence": []}
    monkeypatch.setattr(supervisor, "current_tasks", lambda: None)
    monkeypatch.setattr(supervisor, "execute_research", execute)
    with usage_scope(state, "supervisor_tools", journal=journal, thread_id="thread", run_id="run"):
        asyncio.run(supervisor.supervisor_tools(state))
        assert budget_snapshot()["stage"] == 1
        asyncio.run(supervisor.supervisor_tools(state))
        assert budget_snapshot()["stage"] == 1


def test_budgeted_manager_uses_fixed_schedule_without_another_model(tmp_path):
    from deep_research.research_manager import plan_batch
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope
    journal = SubmissionJournal(tmp_path / "manager.sqlite3")
    state = budgeted_state()
    decision = AsyncMock(side_effect=AssertionError("budgeted scheduling must not add a model stage"))
    candidates = [{"task_id": name, "status": "pending", "can_reassign": False}
                  for name in ("first-direction", "second-direction")]
    with usage_scope(state, "supervisor_tools", journal=journal, thread_id="thread", run_id="run"):
        plan = asyncio.run(plan_batch(candidates, ["Earlier evidence"], 1, decision, {}))
    assert plan["dispatch"] == ["first-direction"] and plan["feedback"] == "not_requested"
    decision.assert_not_awaited()


def test_failed_search_client_setup_releases_an_unsent_query(tmp_path, monkeypatch):
    from deep_research import research_agent_skills as worker, utils
    from deep_research.run_configuration import ConfigurationError
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope, receipt_usage
    journal = SubmissionJournal(tmp_path / "client-setup.sqlite3")
    state = budgeted_state(researcher_messages=[queries("specific-condition")], budget_task_id="setup-task")
    def unavailable(client):
        raise ConfigurationError("tavily_credential_unavailable")
    monkeypatch.setattr(utils, "selected_tavily_client", unavailable)
    with usage_scope(state, "tool_node", journal=journal, thread_id="thread", run_id="run"), pytest.raises(ConfigurationError):
        worker.tool_node(state)
    usage = receipt_usage(journal, "thread", "shared-research", "run")
    assert usage["budget"]["queries"]["used"] == usage["budget"]["queries"]["reserved"] == 0
    assert usage["run_totals"]["search_requests"] == 0
