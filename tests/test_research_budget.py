"""Use the real tool, selection, evidence capture and researcher state without a network."""

import asyncio
import os
from unittest.mock import AsyncMock, Mock

import pytest


def test_t40_c18_pending_questions_do_not_authorize_another_discovery_round(monkeypatch):
    from deep_research.agent_tool_calls import ToolBatch
    from deep_research.multi_agent_supervisor import admitted_delegations, supervisor_tools
    from deep_research.research_admission import search_allowed
    from tests.question_plan_fixtures import evidence_state
    state, findings = evidence_state()
    from deep_research.research_budget import validate_coverage
    state["research_coverage"] = validate_coverage(state, findings[:2])
    state["research_iterations"] = 2
    q3 = state["research_constraints"]["accepted_scope"]["questions"][2]
    call = {"id": "pending-only", "name": "ConductResearch", "args": {
        "research_topic": "再次核对适用限制", "question_ids": [q3["id"]]}}
    assert not search_allowed(state)
    batch, admitted, rejected = admitted_delegations(state, ToolBatch([call]), 2, None)
    assert not admitted and rejected[0]["reason"] == "follow_up_not_authorized"
    state["supervisor_messages"] = [ToolMessage(content="已取得有效材料。", name="ConductResearch", tool_call_id="prior"),
        AIMessage(content="", tool_calls=batch.calls, response_metadata={"atlas_rejected_plans": rejected})]
    from deep_research import multi_agent_supervisor as supervisor
    monkeypatch.setattr(supervisor, "current_tasks", lambda: None)
    result = asyncio.run(supervisor_tools(state))
    assert result.goto == "__end__" and result.update["notes"] == ["已取得有效材料。"]
    assert result.update["supervisor_status"] == "completed" and result.update["research_errors"] == []
    assert result.update["question_results"]["questions"][2]["status"] == "pending"
    assert not result.update["question_results"]["has_independent_limits"]


def test_t40_concrete_necessary_gap_is_required_for_new_question_followup():
    from deep_research.agent_tool_calls import ToolBatch
    from deep_research.multi_agent_supervisor import admitted_delegations
    from deep_research.research_budget import validate_coverage
    from tests.question_plan_fixtures import evidence_state
    state, findings = evidence_state()
    q3 = state["research_constraints"]["accepted_scope"]["questions"][2]
    findings[2].update(support=[], judgment="缺少特定版本的必要条件", gaps=[{
        "id": "specific-version", "kind": "condition", "object_id": "beta", "dimension": q3["text"],
        "reason": "Beta Desktop 缺少版本对应的适用限制条件", "necessity": "necessary"}])
    state.update(research_iterations=2, research_coverage=validate_coverage(state, findings))
    gap = state["research_coverage"]["directions"][2]["active_gaps"][0]
    call = {"id": "followup", "name": "ConductResearch", "args": {
        "research_topic": "核对 Beta Desktop 的特定版本适用限制", "question_ids": [q3["id"]],
        "object_ids": ["beta"], "gap_id": gap["gap_id"], "evidence_gap": gap["reason"]}}
    assert len(admitted_delegations(state, ToolBatch([call]), 2, None)[1]) == 1
    without = {**call, "args": {key: value for key, value in call["args"].items() if key not in {"gap_id", "evidence_gap"}}}
    assert admitted_delegations(state, ToolBatch([without]), 2, None)[1] == []


def test_t39_a_frozen_initial_task_cannot_search_an_already_answered_question():
    from deep_research.research_admission import search_allowed
    from deep_research.research_budget import validate_coverage
    from tests.question_plan_fixtures import evidence_state
    state, findings = evidence_state()
    state["research_coverage"] = validate_coverage(state, findings[:2])
    assert not state["research_coverage"]["complete"]
    q1 = state["research_constraints"]["accepted_scope"]["questions"][0]
    state["budget_context"] = {"direction_ids": [q1["id"]], "initial_discovery": True}
    assert not search_allowed(state)
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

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


def accepted_coverage_state():
    from tests.evidence_control_fixtures import baseline, confirmed_state
    from deep_research.scoping_service import confirmed_requirements
    state, fixture = confirmed_state(), baseline()
    state["messages"] = [HumanMessage(content="只比较 Alpha 与 Beta Desktop。必须核对 " + fixture["pages"][1]["url"])]
    effective, brief, constraints = confirmed_requirements(state)
    state.update(research_id=fixture["research_id"], user_requirements=effective, research_brief=brief,
                 research_constraints=constraints, sources=fixture["pages"],
                 source_evidence=fixture["pages"], task_records=fixture["tasks"],
                 effective_config=budgeted_state()["effective_config"])
    # The strict compatibility case reads an explicitly stored two-dimension
    # snapshot. Reconstructing it from today's natural-language projection
    # would test a different protocol and silently remove the second dimension.
    from copy import deepcopy
    state["coverage_requirements"] = deepcopy(constraints["accepted_scope"]["directions"])
    main = state["coverage_requirements"][0]
    main["dimensions"] = ["定位", "运行形态"]
    main["object_dimensions"] = {key: main["dimensions"] for key in main["object_ids"]}
    return state


def coverage_decision(state, decision_id="decision-1", *, gaps=(), conflicts=()):
    from deep_research.research_budget import confirmed_directions
    from tests.evidence_control_fixtures import digest
    rows = []
    for direction in confirmed_directions(state):
        support = []
        for index, object_id in enumerate(direction["object_ids"]):
            page = state["source_evidence"][index]
            for dimension in direction["dimensions"]:
                support.append({"object_id": object_id, "dimension": dimension,
                                "judgment": "已核对当前对象在该必要维度的明确条件",
                                "evidence": [{"url": page["url"], "body_sha256": page["body_sha256"],
                                              "start": page["start"], "end": page["end"],
                                              "text_sha256": digest(page["text"])}]})
        rows.append({"direction_id": direction["id"], "decision_id": decision_id,
                     "judgment": "所有选中对象和必要维度已经按同版正文核对",
                     "source_urls": [page["url"] for page in state["source_evidence"][:2]],
                     "support": support, "gaps": list(gaps), "conflicts": list(conflicts)})
    return rows


def test_coverage_requires_all_objects_dimensions_and_explicit_judgment():
    """T5/T7: a legal ID and one same-name page cannot answer the comparison."""
    from copy import deepcopy
    from deep_research.research_budget import validate_coverage
    state = accepted_coverage_state()
    full = coverage_decision(state)
    assert validate_coverage(state, full)["complete"]
    variants = []
    no_judgment = deepcopy(full)
    for row in no_judgment:
        row.pop("judgment")
    variants.append(no_judgment)
    only_one = deepcopy(full)
    for row in only_one:
        row["support"] = [item for item in row["support"] if item["object_id"] == "alpha"]
    variants.append(only_one)
    no_dimension = deepcopy(full)
    no_dimension[0]["support"] = no_dimension[0]["support"][:-1]
    variants.append(no_dimension)
    wrong_object = deepcopy(full)
    wrong_object[0]["support"][0]["object_id"] = "beta-terminal"
    variants.append(wrong_object)
    wrong_version = deepcopy(full)
    wrong_version[0]["support"][0]["evidence"][0]["body_sha256"] = "0" * 64
    variants.append(wrong_version)
    for findings in variants:
        assert not validate_coverage(state, findings)["complete"]
    pending = validate_coverage(state, [])
    assert pending["source_count"] == 67
    assert pending["directions"][0]["status"] == "pending"
    assert pending["directions"][0]["source_urls"]


def test_coverage_conflicts_are_order_independent_and_require_specific_resolution():
    """T6: an empty round, duplicates and unrelated replies cannot close a conflict."""
    from deep_research.research_budget import validate_coverage
    state = accepted_coverage_state()
    complete = coverage_decision(state, "supported")
    contradictory = coverage_decision(state, "conflicting", conflicts=["同版代理支持范围仍冲突"])
    first = validate_coverage(state, [*complete, *contradictory])
    second = validate_coverage(state, [*contradictory, *complete, *complete])
    assert first == second and not first["complete"]
    replay = validate_coverage({**state, "research_coverage": first}, [])
    assert replay == first
    unrelated = coverage_decision(state, "unrelated")
    assert not validate_coverage({**state, "research_coverage": first}, unrelated)["complete"]
    resolved = coverage_decision(state, "resolved")
    for row in resolved:
        row.update(resolves=["conflicting"], after=["conflicting", "supported"])
    final = validate_coverage({**state, "research_coverage": first}, resolved)
    assert final["complete"] and all(not row["conflicts"] for row in final["directions"])


@pytest.mark.parametrize("reason", ["generic", "arbitrary", "closed", "valid"])
def test_followup_checks_concrete_gap_before_actual_search(tmp_path, monkeypatch, reason):
    """T1/T2: only a current, scoped unresolved item can spend another query."""
    from types import SimpleNamespace
    from deep_research import multi_agent_supervisor as supervisor, research_agent_skills as worker, utils
    from deep_research.research_budget import validate_coverage, confirmed_directions, dispatch_query
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope, receipt_usage
    state = accepted_coverage_state()
    direction = confirmed_directions(state)[0]
    gap = {"id": "missing-version", "kind": "condition", "object_id": "beta-desktop",
           "dimension": direction["dimensions"][1], "reason": "Beta Desktop 的运行形态仍缺少所需版本限定"}
    state["research_coverage"] = validate_coverage(state, coverage_decision(state, "needs-version", gaps=[gap]))
    if reason == "closed":
        resolved = coverage_decision(state, "version-resolved")
        for row in resolved:
            row.update(after=["needs-version"], resolves=["needs-version"])
        state["research_coverage"] = validate_coverage(state, resolved)
    call = {"id": "followup", "name": "ConductResearch", "args": {
        "research_topic": "核对 Beta Desktop 的运行形态与版本限定", "direction_ids": [direction["id"]],
        "evidence_gap": {"generic": "该方向尚无可核对的同研究来源依据。",
                         "arbitrary": "Please search again", "closed": gap["reason"], "valid": gap["reason"]}[reason],
        "gap_id": "missing-version" if reason in {"closed", "valid"} else None}}
    sent = []
    def search(names, **kwargs):
        dispatch_query()
        sent.extend(names)
        return [{"results": []}]
    monkeypatch.setattr(utils, "tavily_search_multiple", search)
    async def research(inputs):
        result = worker.tool_node({**inputs, "researcher_messages": [queries("Beta Desktop supported version")]})
        return {**result, "compressed_research": "定向核查已有合法回执"}
    researcher = AsyncMock(side_effect=research)
    monkeypatch.setattr(supervisor, "researcher_agent", SimpleNamespace(ainvoke=researcher))
    journal = SubmissionJournal(tmp_path / "admission.sqlite3")
    with usage_scope(state, "supervisor_tools", journal=journal, thread_id="thread", run_id="run"):
        status, _ = asyncio.run(supervisor.execute_research(state, call, None))
    usage = receipt_usage(journal, "thread", state["research_id"], "run")["run_totals"]
    assert len(sent) == (1 if reason == "valid" else 0)
    assert usage["new_queries"] == (1 if reason == "valid" else 0)
    assert usage["model_requests"] == 0
    assert status == ("completed" if reason == "valid" else "rejected")
    if reason != "valid":
        researcher.assert_not_awaited()


@pytest.mark.parametrize("profile", ["quick", "standard", "deep"])
def test_last_supervisor_round_delivers_without_an_extra_decision(tmp_path, monkeypatch, profile):
    """T3/T4/C1: the final allowed round can deliver real evidence locally."""
    from types import SimpleNamespace
    from deep_research import multi_agent_supervisor as supervisor
    from deep_research.research_budget import profile_snapshot
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope, receipt_usage
    policy = profile_snapshot(profile)
    call = {"id": "last", "name": "ConductResearch", "args": {"research_topic": "Check a necessary remaining version condition"}}
    state = budgeted_state(profile, research_iterations=policy["supervisor_limit"],
                           research_brief="Check the documented condition", user_requirements="Check the documented condition",
                           supervisor_messages=[AIMessage(content="", tool_calls=[call])])
    researcher = AsyncMock(return_value={"compressed_research": "真实末轮条件材料 [1]", "sources": []})
    monkeypatch.setattr(supervisor, "current_tasks", lambda: None)
    monkeypatch.setattr(supervisor, "researcher_agent", SimpleNamespace(ainvoke=researcher))
    model = AsyncMock(side_effect=AssertionError("No further supervisor decision is authorized"))
    monkeypatch.setattr(supervisor, "ainvoke_with_stream_retry", model)
    journal = SubmissionJournal(tmp_path / "last-round.sqlite3")
    with usage_scope(state, "supervisor_tools", journal=journal, thread_id="thread", run_id="run"):
        result = asyncio.run(supervisor.supervisor_tools(state))
    assert result.goto == "__end__"
    assert result.update["notes"] == ["真实末轮条件材料 [1]"]
    assert result.update["research_coverage"]["source_count"] == 0
    assert not result.update["research_coverage"]["complete"]
    assert [error["code"] for error in result.update["research_errors"]] == ["iteration_limit", "coverage_gap"]
    researcher.assert_awaited_once()
    model.assert_not_awaited()
    assert receipt_usage(journal, "thread", "shared-research", "run")["run_totals"]["model_requests"] == 0


def test_four_logical_rounds_keep_all_seven_actual_task_deliveries(tmp_path, monkeypatch):
    """T2/T3/T7: 3 delegates, think, 2 delegates, 2 delegates never starts a fifth read."""
    from copy import deepcopy
    from types import SimpleNamespace
    from tests.evidence_control_fixtures import baseline
    from deep_research import multi_agent_supervisor as supervisor
    from deep_research.research_budget import confirmed_directions
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope, receipt_usage
    fixture, seed = baseline(), accepted_coverage_state()
    direction = confirmed_directions(seed)[0]
    gap = {"id": "remaining-form", "kind": "condition", "object_id": "beta-desktop",
           "dimension": direction["dimensions"][1], "reason": "Beta Desktop 的运行形态仍需核对版本限定及必要交叉核查"}
    findings = coverage_decision(seed, "third-round-judgment", gaps=[gap])
    calls = []
    for index, task in enumerate(fixture["tasks"], 1):
        args = {"research_topic": task["research_topic"], "direction_ids": [direction["id"]]}
        if index >= 4:
            args.update(gap_id=gap["id"], evidence_gap=gap["reason"])
        if index in (4, 5):
            args["coverage"] = deepcopy(findings)
        calls.append({"id": f"task-{index}", "name": "ConductResearch", "args": args})
    decisions = iter([
        AIMessage(content="", tool_calls=calls[:3]),
        AIMessage(content="", tool_calls=[{"id": "think", "name": "think_tool", "args": {"reflection": "核对已取得材料，不新增范围。"}}]),
        AIMessage(content="", tool_calls=calls[3:5]), AIMessage(content="", tool_calls=calls[5:]),
    ])
    received = []
    async def decide(model, messages):
        received.append(messages)
        return next(decisions)
    researcher = AsyncMock(side_effect=[{"compressed_research": task["notes"],
        "raw_notes": [task["notes"]], "sources": task["sources"],
        "source_evidence": task["source_evidence"]} for task in fixture["tasks"]])
    monkeypatch.setattr(supervisor, "current_tasks", lambda: None)
    monkeypatch.setattr(supervisor, "selected_model", lambda *a, **kw: "offline")
    monkeypatch.setattr(supervisor, "ainvoke_with_stream_retry", decide)
    monkeypatch.setattr(supervisor, "researcher_agent", SimpleNamespace(ainvoke=researcher))
    state = {**seed, "sources": [], "source_evidence": [], "task_records": [], "research_iterations": 0,
             "supervisor_messages": [HumanMessage(content=seed["research_brief"])], "notes": [], "raw_notes": []}
    journal = SubmissionJournal(tmp_path / "four-rounds.sqlite3")
    with usage_scope(state, "supervisor_subgraph", journal=journal, thread_id="thread", run_id="run"):
        result = asyncio.run(supervisor.supervisor_agent.ainvoke(state))
    assert len(received) == 4 and researcher.await_count == 7
    assert result["research_iterations"] == 4 and result["supervisor_status"] == "partial"
    assert result["research_coverage"]["source_count"] == 67 and not result["research_coverage"]["complete"]
    assert len(result["notes"]) == 7 and sum(map(len, result["notes"])) == 78096
    assert result["notes"][-2:] == [task["notes"] for task in fixture["tasks"][-2:]]
    assert {error["code"] for error in result["research_errors"]} == {"iteration_limit", "coverage_gap"}
    assert receipt_usage(journal, "thread", fixture["research_id"], "run")["budget"]["supervisor"]["used"] == 4


@pytest.mark.parametrize("profile", ["quick", "standard", "deep"])
def test_confirmed_coverage_finishes_within_budget_without_another_model(tmp_path, monkeypatch, profile):
    """T4/L4: reaching an allowed boundary does not invent an iteration failure."""
    from deep_research import multi_agent_supervisor as supervisor
    from deep_research.research_budget import validate_coverage, profile_snapshot
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope, receipt_usage
    state = accepted_coverage_state()
    policy = profile_snapshot(profile)
    state.update(effective_config={"research_budget": policy}, research_iterations=policy["supervisor_limit"],
                 supervisor_messages=[ToolMessage(content="可写且已保存的真实材料", name="ConductResearch", tool_call_id="prior")])
    state["research_coverage"] = validate_coverage(state, coverage_decision(state, "complete"))
    model = AsyncMock(side_effect=AssertionError("A confirmed direction needs no further decision"))
    monkeypatch.setattr(supervisor, "ainvoke_with_stream_retry", model)
    journal = SubmissionJournal(tmp_path / "complete.sqlite3")
    with usage_scope(state, "supervisor", journal=journal, thread_id="thread", run_id="run"):
        result = asyncio.run(supervisor.supervisor(state))
    assert result.goto == "__end__" and result.update["supervisor_status"] == "completed"
    assert result.update["research_errors"] == []
    model.assert_not_awaited()
    assert receipt_usage(journal, "thread", state["research_id"], "run")["run_totals"]["model_requests"] == 0


@pytest.mark.parametrize("when", ["before_send", "after_send"])
def test_gap_closed_at_final_send_releases_only_an_unsent_reservation(tmp_path, monkeypatch, when):
    """T8: late evidence stops unsent work and preserves a legitimately sent result."""
    from deep_research import research_agent_skills as worker, utils
    from deep_research.research_admission import observe_research
    from deep_research.research_budget import confirmed_directions, validate_coverage, dispatch_query
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope, receipt_usage
    parent = accepted_coverage_state()
    direction = confirmed_directions(parent)[0]
    gap = {"id": "dispatch-gap", "kind": "condition", "object_id": "beta-desktop",
           "dimension": direction["dimensions"][1], "reason": "Beta Desktop 的运行形态版本仍缺少交叉核对"}
    findings = coverage_decision(parent, "open-dispatch")
    next(row for row in findings if row["direction_id"] == direction["id"])["gaps"] = [gap]
    parent["research_coverage"] = validate_coverage(parent, findings)
    actual_gap = parent["research_coverage"]["directions"][0]["active_gaps"][0]
    state = {"research_id": parent["research_id"], "turn_id": "dispatch-turn",
             "effective_config": parent["effective_config"], "research_constraints": parent["research_constraints"],
             "researcher_messages": [queries("Beta Desktop supported version")], "budget_task_id": "dispatch-task",
             "budget_context": {"source_count": 67, "direction_ids": [direction["id"]],
                                "gap_permission": actual_gap, "evidence_gap": gap["reason"]}}
    sent = []
    def close():
        findings = coverage_decision(parent, "closed-dispatch")
        for row in findings:
            row.update(after=["open-dispatch"], resolves=["open-dispatch"])
        parent["research_coverage"] = validate_coverage(parent, findings)
        assert parent["research_coverage"]["complete"]
    def search(names, **kwargs):
        if when == "before_send":
            close()
        dispatch_query()
        sent.extend(names)
        if when == "after_send":
            close()
        return [{"results": [page("https://example.org/legitimate-late", "Beta Desktop supported version")]}]
    monkeypatch.setattr(utils, "tavily_search_multiple", search)
    journal = SubmissionJournal(tmp_path / "final-send.sqlite3")
    with usage_scope(state, "tool_node", journal=journal, thread_id="thread", run_id="run"), observe_research(None, parent):
        output = worker.tool_node(state)
    budget = receipt_usage(journal, "thread", state["research_id"], "run")["budget"]["queries"]
    assert budget["reserved"] == 0
    assert len(sent) == budget["used"] == (0 if when == "before_send" else 1)
    assert output["researcher_messages"][0].status == ("error" if when == "before_send" else "success")


def test_final_query_admission_uses_one_receipt_snapshot_and_rechecks_a_late_close():
    """T8: one consistent read per check, followed by a fresh final-send check."""
    from copy import deepcopy
    from deep_research.research_admission import QueryNotAdmitted, observe_research, search_allowed
    from deep_research.research_budget import query_operation, dispatch_query, validate_coverage
    from tests.test_research_coverage import coverage_state, decision
    state = coverage_state()
    pending = validate_coverage(state, [])
    complete = validate_coverage(state, decision(state))
    state["research_coverage"] = pending

    class Tasks:
        scope = ("thread", "coverage-research")
        answer_id = answer = None
        reads = 0
        closed = False

        def records(self):
            self.reads += 1
            records = deepcopy(state["task_records"])
            coverage = complete if self.closed or self.reads > 1 else pending
            records[0]["result"]["budget_context"] = {"research_coverage": coverage}
            return records

    tasks = Tasks()
    with observe_research(tasks, state):
        assert search_allowed(state) and tasks.reads == 1
        tasks.closed = True
        with query_operation(None, admission=lambda: search_allowed(state)) as execution:
            with pytest.raises(QueryNotAdmitted):
                dispatch_query()
            assert not execution["dispatched"]
        assert tasks.reads == 2
    closed = Tasks()
    closed.closed = True
    with observe_research(closed, state):
        assert not search_allowed(state) and closed.reads == 1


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
    findings = [{"direction_id": row["id"], "decision_id": "accepted-page-check",
                 "judgment": "已核对该方向的完整条件与例外。", "source_urls": [url],
                 "support": [{"object_id": None, "dimension": row["text"],
                              "judgment": "该必要条件与例外已有同版原文依据。",
                              "evidence": [{key: record[key] for key in
                                            ("url", "body_sha256", "start", "end", "text_sha256")}]}],
                 "gaps": [], "conflicts": []}
                for row, url, record in zip(requirements, urls, evidence)]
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
        unverified = worker.tool_node({**state, "budget_context": {"source_count": 45, "evidence_gap": "A required version condition is missing."}})
    assert not calls and unverified["researcher_messages"][0].status == "error"
    assert unverified["search_count"] == 0
    # The explicit same-version scoped positive is exercised through actual
    # delegation and final search in test_followup_checks_concrete_gap_before_actual_search.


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


@pytest.mark.parametrize("profile", ["quick", "standard", "deep"])
def test_e1_e3_writing_materials_preserve_task_mapping_and_final_separator_budget(profile):
    from copy import deepcopy
    import re
    from deep_research.research_budget import bounded_writing_notes
    from deep_research.source_evidence import bind_task_references
    from deep_research.research_requirements import extract_urls
    from tests.evidence_control_fixtures import baseline

    fixture = baseline()
    state = budgeted_state(profile, active_research_id=fixture["research_id"],
                           notes=[task["notes"] for task in fixture["tasks"]],
                           task_records=fixture["tasks"], source_evidence=fixture["pages"],
                           sources=[{"url": page["url"]} for page in fixture["pages"]],
                           user_requirements="保留所有带出处的版本限定，以及 Projects 并行桌面任务限制。")
    original = deepcopy(state)
    selected = bounded_writing_notes(state)
    text = "\n".join(selected)
    assert len(text) <= state["effective_config"]["research_budget"]["writing_context_chars"]
    bindings = bind_task_references(fixture["tasks"], research_id=fixture["research_id"])
    by_token = {row["citation_token"]: row for row in bindings}
    retained = set(re.findall(r"\[task-\d+:\d+\]", text))
    assert retained and retained <= by_token.keys()
    assert "[task-7:3]" in retained
    for token in retained:
        assert by_token[token]["url"] in text
        assert by_token[token]["body_sha256"] in text
    assert "parallel desktop tasks" in text and "supported agents" in text
    if profile != "quick":
        assert retained == by_token.keys()
    assert set(extract_urls(text)) <= {page["url"] for page in fixture["pages"]}
    assert state == original


def test_e3_seven_exact_notes_include_the_six_joining_newlines_in_the_limit():
    from deep_research.research_budget import bounded_writing_notes
    from tests.evidence_control_fixtures import compression_inputs

    fixture = compression_inputs()
    state = budgeted_state(notes=fixture["exact_24000_notes"])
    selected = bounded_writing_notes(state)
    assert len("\n".join(selected)) <= 24000
    assert len(fixture["joined_24006"]) == 24006


@pytest.mark.parametrize("path_index", range(4))
def test_e2_complete_units_never_create_url_prefixes_or_cut_code_conditions(path_index):
    from deep_research.research_budget import bounded_materials
    from deep_research.research_requirements import extract_urls
    from tests.evidence_control_fixtures import compression_inputs

    unit = compression_inputs()["path_units"][path_index]
    cut = unit.index("10700") + 2 if "/issues/" in unit else (
        unit.index("edition=3") + 3 if "edition=3" in unit else (
        unit.index("#support") + 3 if "#support" in unit else unit.index("permissions") + 3))
    body = unit + "\n" + "low priority background " * 1000
    too_small = "\n".join(bounded_materials([body], cut, "edition and permissions"))
    assert not too_small or unit.strip() in too_small
    assert set(extract_urls(too_small)) <= set(extract_urls(unit))
    enough = "\n".join(bounded_materials([body], len(unit) + 120, "edition and permissions"))
    assert unit.strip() in enough
    assert len(enough) <= len(unit) + 120
    assert set(extract_urls(enough)) <= set(extract_urls(unit))


def test_e1_e3_actual_supervisor_input_keeps_pairs_and_bound_critical_reference(tmp_path, monkeypatch):
    from copy import deepcopy
    from deep_research import multi_agent_supervisor as supervisor
    from deep_research.research_budget import coverage_prompt
    from deep_research.research_requirements import extract_urls
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import receipt_usage, usage_scope
    from tests.evidence_control_fixtures import baseline

    fixture = baseline()
    messages = []
    for round_ in fixture["rounds"]:
        calls = [{"id": task_id, "name": "ConductResearch", "args": {"research_topic": "preserved task"}}
                 for task_id in round_["task_ids"]]
        if not calls:
            calls = [{"id": "only-think", "name": "think_tool", "args": {"reflection": "not a search"}}]
        messages.append(AIMessage(content="", tool_calls=calls))
        for call in calls:
            task = next((task for task in fixture["tasks"] if task["task_id"] == call["id"]), None)
            messages.append(ToolMessage(content=task["notes"] if task else "No new evidence.",
                                        tool_call_id=call["id"], name=call["name"]))
    state = budgeted_state(active_research_id=fixture["research_id"], supervisor_messages=messages,
                           task_records=fixture["tasks"], sources=[{"url": page["url"]} for page in fixture["pages"]],
                           source_evidence=fixture["pages"],
                           user_requirements="保留 Projects 的并行桌面任务限制与正确出处。")
    original = deepcopy(state)
    captured = []
    async def decide(model, sent):
        captured.extend(sent)
        return AIMessage(content="", tool_calls=[])
    monkeypatch.setattr(supervisor, "current_tasks", lambda: None)
    monkeypatch.setattr(supervisor, "selected_model", lambda *a, **k: "offline")
    monkeypatch.setattr(supervisor, "ainvoke_with_stream_retry", decide)
    journal = SubmissionJournal(tmp_path / "evidence-materials.sqlite3")
    with usage_scope(state, "supervisor", journal=journal, thread_id="thread", run_id="run"):
        asyncio.run(supervisor.supervisor(state))
    tools = [message for message in captured if isinstance(message, ToolMessage)]
    arguments = sum(2 * len(message.tool_calls) for message in captured if isinstance(message, AIMessage))
    assert sum(len(message.content) for message in tools) + arguments + len(coverage_prompt(state)) <= 12000
    assert [message.tool_call_id for message in tools] == [message.tool_call_id for message in messages if isinstance(message, ToolMessage)]
    text = "\n".join(message.content for message in tools)
    assert "[task-7:3]" in text and fixture["tasks"][6]["references"][2]["url"] in text
    assert set(extract_urls(text)) <= {page["url"] for page in fixture["pages"]}
    assert state == original
    assert receipt_usage(journal, "thread", fixture["research_id"], "run")["run_totals"]["model_requests"] == 0


def test_e1_writing_materials_rebuild_compact_bindings_by_note_digest_without_order():
    from copy import deepcopy
    from deep_research.research_budget import bounded_writing_notes
    from deep_research.source_evidence import bind_task_references
    from tests.evidence_control_fixtures import baseline

    fixture = baseline()
    bindings = bind_task_references(fixture["tasks"], research_id=fixture["research_id"])
    records = deepcopy(fixture["pages"])
    for record in records:
        record["note_bindings"] = [row for row in bindings if row["url"] == record["url"]]
    notes = [task["notes"] for task in fixture["tasks"]]
    state = budgeted_state(active_research_id=fixture["research_id"], notes=notes,
                           source_evidence=records, sources=[{"url": record["url"]} for record in records])
    forward = "\n".join(bounded_writing_notes(state))
    reverse = "\n".join(bounded_writing_notes({**state, "notes": list(reversed(notes))}))
    for token in ("[task-1:1]", "[task-2:1]", "[task-7:3]"):
        assert token in forward and token in reverse
    assert "[task-7:3]" not in "\n".join(bounded_writing_notes({**state, "notes": ["a changed note [3]"]}))


def test_e1_e2_three_same_input_selectors_are_compared_at_actual_supervisor_request(tmp_path, monkeypatch):
    """The frozen lossy controls isolate sentence splitting from whole-unit selection."""
    from copy import deepcopy
    import re
    from deep_research import multi_agent_supervisor as supervisor
    from deep_research.research_budget import bounded_supervisor_messages
    from deep_research.research_requirements import extract_urls
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope
    from tests.evidence_control_fixtures import baseline

    fixture = baseline()
    calls = [{"name": "ConductResearch", "id": task["task_id"], "args": {"research_topic": task["research_topic"]}}
             for task in fixture["tasks"]]
    messages = [AIMessage(content="", tool_calls=calls), *[
        ToolMessage(content=task["notes"], name="ConductResearch", tool_call_id=task["task_id"])
        for task in fixture["tasks"]]]
    state = budgeted_state(active_research_id=fixture["research_id"], supervisor_messages=messages,
                           source_evidence=fixture["pages"], task_records=fixture["tasks"],
                           sources=[{"url": row["url"]} for row in fixture["pages"]],
                           user_requirements="Preserve Projects and supported agents conditions.")
    original = deepcopy(state)

    def lossy_control(state, *, context_chars=0, sentence_only=False):
        # The old selector split punctuation, then cut arbitrary 1200-character
        # chunks and the final remaining space. Changing its sentence delimiter
        # still leaves the two string-cut boundaries in place.
        pattern = r"(?<=[。！？])\s*|(?<=[.!?])(?=\s)|\n(?=\n)" if sentence_only else r"(?<=[。！？.!?])\s*|\n(?=\n)"
        limit = 12000 - context_chars - 2 * len(calls)
        output, tools = [], [message for message in messages if isinstance(message, ToolMessage)]
        for index, message in enumerate(tools):
            allowance = limit // (len(tools) - index)
            pieces, seen = [], set()
            for part in re.split(pattern, message.content):
                for start in range(0, len(part), 1200):
                    text = part[start:start + 1200]
                    normalized = " ".join(text.split())
                    if normalized and normalized not in seen:
                        seen.add(normalized)
                        pieces.append(text)
            pieces.sort(key=lambda text: (bool(extract_urls(text)), "only" in text.lower()), reverse=True)
            text = "\n\n".join(pieces)[:allowance]
            limit -= len(text)
            output.append(message.model_copy(update={"content": text}))
        return [messages[0].model_copy(update={"tool_calls": [{**call, "args": {}} for call in calls]}), *output]

    captures = {}
    for strategy in ("original", "sentence_only", "bound"):
        sent = []
        async def decide(model, request):
            sent.extend(request)
            return AIMessage(content="", tool_calls=[])
        monkeypatch.setattr(supervisor, "current_tasks", lambda: None)
        monkeypatch.setattr(supervisor, "selected_model", lambda *a, **k: "offline")
        monkeypatch.setattr(supervisor, "ainvoke_with_stream_retry", decide)
        selector = bounded_supervisor_messages if strategy == "bound" else (
            lambda state, *, context_chars=0, strategy=strategy: lossy_control(
                state, context_chars=context_chars, sentence_only=strategy == "sentence_only"))
        monkeypatch.setattr(supervisor, "bounded_supervisor_messages", selector)
        journal = SubmissionJournal(tmp_path / f"selector-{strategy}.sqlite3")
        with usage_scope(state, "supervisor", journal=journal, thread_id="thread", run_id="run"):
            asyncio.run(supervisor.supervisor(state))
        tools = [message for message in sent if isinstance(message, ToolMessage)]
        assert [message.tool_call_id for message in tools] == [task["task_id"] for task in fixture["tasks"]]
        captures[strategy] = "\n".join(message.content for message in tools)
    original_urls, sentence_urls, bound_urls = (set(extract_urls(captures[key]))
                                                for key in ("original", "sentence_only", "bound"))
    known = {row["url"] for row in fixture["references"]}
    assert original_urls - known and not original_urls & known
    assert sentence_urls & known and sentence_urls & known != known
    assert bound_urls <= known and "[task-7:3]" in captures["bound"]
    import json
    statistics = {strategy: {
        "matched_urls": len(set(extract_urls(text)) & known),
        "broken_urls": len(set(extract_urls(text)) - known),
        "derived_characters": len(text),
        "bound_task_labels": len(set(re.findall(r"\[task-\d+:\d+\]", text))),
    } for strategy, text in captures.items()}
    (tmp_path / "selectors.json").write_text(json.dumps(statistics, indent=2), encoding="utf-8")
    assert state == original


def test_e2_wrapped_exceptions_are_selected_or_omitted_with_the_whole_fact():
    from deep_research.research_budget import bounded_materials

    fact = "[1] Desktop supports a documented feature.\nOnly for supported agents; never for preview versions."
    body = fact + "\n\n" + "background " * 2000
    short = "\n".join(bounded_materials([body], len(fact) - 10))
    assert not short or fact in short
    enough = "\n".join(bounded_materials([body], len(fact) + 100))
    assert fact in enough


def test_t45_t47_verified_followup_deduplicates_and_respects_remaining_budget(monkeypatch, tmp_path):
    from tests.comparison_direction_fixtures import native_gap_state
    from deep_research.agent_tool_calls import ToolBatch
    from deep_research.multi_agent_supervisor import admitted_delegations
    from deep_research.research_admission import search_allowed
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope
    state, _, call = native_gap_state()
    from copy import deepcopy
    duplicate = deepcopy(call)
    duplicate["id"] = "duplicate"
    duplicate["args"]["research_topic"] = "查证 Claude Code 原生能力的一手材料"
    batch, admitted, rejected = admitted_delegations(state, ToolBatch([call, duplicate]), 2, None)
    assert len(admitted) == 1 and rejected == [{"tool_call_id": "duplicate", "reason": "duplicate_plan"}]
    assert len(batch.plans) == 1
    state["effective_config"]["research_budget"]["query_limit"] = 0
    journal = SubmissionJournal(tmp_path / "no-balance.sqlite3")
    with usage_scope(state, "supervisor", journal=journal, thread_id="thread", run_id="run"):
        _, admitted, rejected = admitted_delegations(state, ToolBatch([call]), 2, None)
    assert not admitted and rejected[0]["reason"] == "follow_up_not_authorized"
    state["research_coverage"]["directions"][1]["active_gaps"] = []
    state["budget_context"] = {"initial_discovery": False}
    # The service does not turn pending questions into another discovery round.
    assert not search_allowed({**state, "research_coverage": {}, "task_records": [], "sources": [], "source_evidence": []})
