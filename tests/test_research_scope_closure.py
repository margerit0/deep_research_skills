"""Executable A1/A2 counterexamples, using only synthetic scope and pages."""

import asyncio
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from deep_research.accepted_research_scope import scope_snapshot, validate_scope_call
from deep_research.research_budget import coverage_prompt, profile_snapshot, validate_coverage
from deep_research.scoping_contract import Proposal
from tests.evidence_control_fixtures import confirmed_state
from tests.test_research_coverage import coverage_state, decision


def _legacy_visible_materials(state):
    """Frozen pre-change selection, to keep the old S failure observable."""
    import json
    import hashlib
    import re
    from deep_research.research_coverage import _archives, _directory
    owner = state["research_id"]
    values = {}
    for record, _ in _archives(state, owner)[2]:
        if _directory(record):
            continue
        body = record["text"]
        if len(body) <= 1200:
            spans = [(0, len(body))]
        else:
            matches = list(re.finditer(r"(?m)^.*(?:仅|条件|例外|不支持|unless|except|only|supports|require).*$", body, re.I))
            spans = [(max(0, match.start() - 160), min(len(body), match.start() + 1040)) for match in matches[:3]]
            if not spans:
                spans = [(0, min(1000, len(body)))]
        for start, end in spans:
            reference = {"url": record["url"], "body_sha256": record["body_sha256"], "start": start, "end": end,
                         "text_sha256": hashlib.sha256(body[start:end].encode()).hexdigest()}
            identity = "material-" + hashlib.sha256(json.dumps([owner, reference], ensure_ascii=False,
                                                                sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]
            values[identity] = {"id": identity, "url": record["url"], "title": record["title"], "text": body[start:end][:480]}
    selected, used = [], 0
    for key in sorted(values):
        row = values[key]
        size = len(json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
        if used + size + 1 <= 1800:
            selected.append(row)
            used += size + 1
    return selected


@pytest.mark.parametrize("topic", ["tools", "venues"])
def test_t22_s_actual_supervisor_messages_cover_objects_both_scopes_and_late_condition(monkeypatch, tmp_path, topic):
    import json
    from deep_research import multi_agent_supervisor as supervisor
    from deep_research.research_coverage import visible_materials
    from langchain_core.utils.function_calling import convert_to_openai_tool
    from tests.research_gaps_scope_fixtures import capture, scope_sample
    state, terms = scope_sample(topic)
    original = state["sources"][2]
    body = "Background. " * 180 + original["text"]
    replacement = capture(original["url"], body, original["title"])
    state["sources"][2] = state["source_evidence"][2] = replacement
    for task in state["task_records"]:
        for key in ("sources", "source_evidence"):
            task["result"][key] = [replacement if row["url"] == replacement["url"] else row
                                   for row in task["result"][key]]
    old = _legacy_visible_materials(state)
    assert not any(terms["term"] in row["text"] and row["url"] == replacement["url"] for row in old)
    visible = visible_materials(state)
    assert {state["sources"][index]["url"] for index in range(3)} <= {row["url"] for row in visible}
    assert any(terms["term"] in row["text"] and "不能据此" in row["text"] for row in visible if row["url"] == replacement["url"])
    received, schemas = [], []
    def select(role, default, *, tools):
        schemas.extend(convert_to_openai_tool(tool) for tool in tools)
        return SimpleNamespace()
    async def invoke(model, messages):
        received.append(json.loads(json.dumps([message.model_dump(mode="json") for message in messages], ensure_ascii=False)))
        return AIMessage(content="", tool_calls=[])
    monkeypatch.setattr(supervisor, "selected_model", select)
    monkeypatch.setattr(supervisor, "current_tasks", lambda: None)
    monkeypatch.setattr(supervisor, "ainvoke_with_stream_retry", invoke)
    state["supervisor_messages"] = [HumanMessage(content="核对本次已确认的方向。")]
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope, receipt_usage
    journal = SubmissionJournal(tmp_path / "scope-materials.sqlite3")
    with usage_scope(state, "supervisor", journal=journal, thread_id="thread", run_id="run"):
        asyncio.run(supervisor.supervisor(state))
    assert len(received) == 1
    content = received[0][0]["content"]
    position = content.index('{"version":1,"details_version":1')
    payload, _ = json.JSONDecoder().raw_decode(content[position:])
    assert payload["materials"] == [{key: row[key] for key in ("id", "url", "title", "text")} for row in visible]
    assert payload["directions"][0]["object_ids"] == ["object-a", "object-b"]
    schema = json.dumps(schemas)
    assert "material_id" in schema and "category" in schema and "body_sha256" not in schema
    assert "text_sha256" not in schema and len(coverage_prompt(state)) <= 4000
    reordered = deepcopy(state)
    for key in ("sources", "source_evidence", "task_records"):
        reordered[key].reverse()
    assert visible_materials(reordered) == visible
    assert len(state["sources"]) == 43 and len(state["source_evidence"]) == 44
    usage = receipt_usage(journal, "thread", state["research_id"], "run")
    assert usage["budget"]["supervisor"]["used"] == 1 and usage["run_totals"]["search_requests"] == 0


def test_t22_t23_insufficient_supervisor_window_keeps_pending_without_new_search(monkeypatch):
    from deep_research.research_coverage import visible_materials, public_coverage
    from tests.research_gaps_scope_fixtures import scope_sample, sample_finding
    state, terms = scope_sample()
    original = sample_finding(state, terms, benchmark_only=True)
    state["effective_config"]["research_budget"]["supervisor_context_chars"] = 1800
    assert visible_materials(state) == []
    coverage = validate_coverage(state, original)
    assert not coverage["complete"] and coverage["directions"][0]["status"] == "pending"
    assert all(row["kind"] == "pending" for row in public_coverage(coverage)["explanation"]["items"])
    assert len(coverage_prompt(state)) <= 600


def accepted_comparison():
    raw = confirmed_state()["scoping"]
    raw["directions"][0]["title"] = "比较 Alpha 的定位与 Beta 的功能"
    raw["confirmed_scope"]["directions"] = [raw["directions"][0]["title"]]
    proposal = Proposal.model_validate(raw)
    return scope_snapshot(proposal, [])


@pytest.mark.parametrize("description", [
    "比较定位和功能", "定位、功能", "定位与功能。", "整体比较所选对象",
    "定位 / 功能", "核对已确认的整体定位及功能",
])
def test_h3_six_first_input_rewrites_use_ids_and_not_verbatim_dimensions(description):
    scope = accepted_comparison()
    row = scope["directions"][0]
    state = {"research_id": scope["research_id"], "research_constraints": {"accepted_scope": scope}}
    call = {"id": "first", "name": "ConductResearch", "args": {
        "research_topic": "核对 Alpha 与 Beta 的定位和功能", "direction_ids": [row["id"]],
        "object_ids": ["alpha", "beta-desktop"], "dimensions": [description]}}
    executable = validate_scope_call(state, call)
    assert executable is not None
    assert executable["args"]["object_ids"] == ["alpha", "beta-desktop"]
    assert executable["args"]["dimensions"] == row["dimensions"]
    assert call["args"]["dimensions"] == [description]


def test_h4_comparison_keeps_aliased_second_participant_and_original_direction_id():
    scope = accepted_comparison()
    row = scope["directions"][0]
    assert row["object_ids"] == ["alpha", "beta-desktop"]
    assert row["source_direction_id"] == confirmed_state()["scoping"]["directions"][0]["id"]
    assert scope["objects"][1]["aliases"] == ["Beta"]
    assert set(row["object_dimensions"]) == {"alpha", "beta-desktop"}


def test_h4_unselected_identity_and_unknown_dimension_id_are_never_executable():
    scope = accepted_comparison()
    row = scope["directions"][0]
    state = {"research_id": scope["research_id"], "research_constraints": {"accepted_scope": scope}}
    original = {"id": "denied", "name": "ConductResearch", "args": {
        "research_topic": "独立调查 Beta Terminal 的安装与命令", "direction_ids": [row["id"]]}}
    assert validate_scope_call(state, original) is None
    for field in ("direction_ids", "object_ids", "dimension_ids"):
        call = deepcopy(original)
        call["args"].update(research_topic="核对 Alpha 与 Beta 的定位及功能")
        call["args"][field] = ["unknown-identity"]
        assert validate_scope_call(state, call) is None
    damaged = deepcopy(state)
    damaged["research_constraints"]["accepted_scope"]["directions"][0]["dimension_ids"] = {"unknown-identity": row["dimensions"][0]}
    assert validate_scope_call(damaged, original) is None


@pytest.mark.parametrize("description", [
    "比較定位與功能", "定位、功能", "定位与功能。", "整体比较所选对象",
    "定位 / 功能", "核对已确认的整体定位及功能",
])
def test_h3_actual_worker_first_inputs_send_one_search_and_excluded_identity_sends_zero(monkeypatch, tmp_path, description):
    from deep_research import multi_agent_supervisor as supervisor, research_agent_skills as worker, utils
    from deep_research.research_budget import dispatch_query
    scope = accepted_comparison()
    direction = scope["directions"][0]
    sent, seen = [], []
    def decide(messages):
        seen.append(messages)
        if any(isinstance(m, ToolMessage) and m.name == "tavily_search" for m in messages):
            return AIMessage(content="已获得合规材料，停止新增检索。")
        return AIMessage(content="", tool_calls=[{"id": "search", "name": "tavily_search",
            "args": {"query": "Alpha Beta Desktop positioning functions"}}])
    def search(names, **kwargs):
        dispatch_query()
        sent.extend(names)
        return [{"results": [{"title": "Alpha and Beta Desktop", "url": "https://docs.example.org/comparison",
            "content": "Alpha and Beta Desktop have distinct workflow conditions."}]}]
    monkeypatch.setattr(utils, "tavily_search_multiple", search)
    monkeypatch.setattr(worker, "model_with_tools", SimpleNamespace(invoke=decide))
    monkeypatch.setattr(worker, "compress_model", SimpleNamespace(invoke=lambda _: AIMessage(content="已保存定位与功能材料 [1]。")))
    monkeypatch.setattr(supervisor, "researcher_agent", worker.researcher_agent_skills)
    state = {"research_id": scope["research_id"], "research_constraints": {"accepted_scope": scope,
        "required_skills": [], "allowed_source_urls": None}, "research_brief": "核对已确认范围", "research_iterations": 1,
        "effective_config": {"report_policy_version": 2, "research_budget": profile_snapshot("standard")}}
    call = {"id": "first", "name": "ConductResearch", "args": {
        "research_topic": "核对 Alpha 与 Beta 的定位和功能", "direction_ids": [direction["id"]], "dimensions": [description]}}
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope
    journal = SubmissionJournal(tmp_path / "first-input.sqlite3")
    with usage_scope(state, "supervisor_tools", journal=journal, thread_id="thread", run_id="run"):
        status, result = asyncio.run(supervisor.execute_research(state, call, None))
    assert status == "completed" and result["compressed_research"], (result, sent)
    assert sent == ["Alpha Beta Desktop positioning functions"]
    executable_topic = "\n".join(m.content for m in seen[0] if isinstance(m, HumanMessage))
    assert "Beta Desktop" in executable_topic and "Beta Terminal" not in executable_topic
    call["id"] = "excluded"
    call["args"]["research_topic"] = "独立调查 Beta CLI 的安装与命令"
    assert asyncio.run(supervisor.execute_research(state, call, None))[0] == "rejected"
    assert len(sent) == 1


@pytest.mark.parametrize("names", [("甲馆", "乙馆"), ("North Hall", "South Hall"), ("乙展馆", "甲展馆")])
def test_n_museum_subitems_keep_explicit_applicability_without_cartesian_expansion(names):
    raw = confirmed_state()["scoping"]
    left, right = names
    for slot, name in zip(raw["objects"], names):
        slot["name"] = name
        slot["candidates"][0]["name"] = name
    for obj, name in zip(raw["confirmed_scope"]["objects"], names):
        obj["name"] = name
    text = f"开放时间适用于双方，预约仅问{left}，无障碍入口仅问{right}"
    raw["directions"][0]["title"] = text
    raw["confirmed_scope"]["directions"] = [text]
    raw["confirmed_scope"]["custom_directions"] = []
    proposal = Proposal.model_validate(raw)
    scope = scope_snapshot(proposal, [])
    row = scope["directions"][0]
    assert row["object_ids"] == ["alpha", "beta-desktop"]
    assert row["object_dimensions"]["alpha"] == ["开放时间适用于双方", f"预约仅问{left}"]
    assert row["object_dimensions"]["beta-desktop"] == ["开放时间适用于双方", f"无障碍入口仅问{right}"]
    state = {"research_id": scope["research_id"], "research_constraints": {"accepted_scope": scope}}
    unknown = {"id": "outsider", "name": "ConductResearch", "args": {
        "research_topic": f"研究异地同名{left}", "direction_ids": [row["id"]], "object_ids": ["different-museum"]}}
    assert validate_scope_call(state, unknown) is None


def test_t16_five_rejected_plans_four_deliveries_and_no_false_execution_failure(monkeypatch):
    from deep_research import multi_agent_supervisor as supervisor
    scope = accepted_comparison()
    row = scope["directions"][0]
    calls = [{"id": f"planned-{i}", "name": "ConductResearch", "args": {
        "research_topic": "核对 Alpha 与 Beta 的定位和功能", "direction_ids": [row["id"]]}}
        for i in range(9)]
    async def execute(state, call, tasks):
        i = int(call["id"].rsplit("-", 1)[1])
        if i < 5:
            return "rejected", {"dispatch_status": "not_dispatched", "failure_reason":
                "scope_not_authorized" if i < 3 else "follow_up_not_authorized"}
        return "completed", {"compressed_research": f"已交付有效材料 {i}。"}
    monkeypatch.setattr(supervisor, "current_tasks", lambda: None)
    monkeypatch.setattr(supervisor, "execute_research", execute)
    state = {"research_id": scope["research_id"], "research_constraints": {"accepted_scope": scope},
             "research_iterations": 2, "supervisor_messages": [AIMessage(content="", tool_calls=calls)]}
    result = asyncio.run(supervisor.supervisor_tools(state))
    assert len(result.update["task_records"]) == 4
    assert len(result.update["rejected_plans"]) == 5
    assert all(r["status"] == "completed" for r in result.update["task_records"])
    assert result.update["research_errors"] == []
    assert len(result.update["supervisor_messages"]) == 9
    assert all("研究未完成" not in m.content for m in result.update["supervisor_messages"])


def test_h3_fixed_six_public_inputs_and_h4_five_rejections_remain_independent():
    from tests.stabilize_delivery_fixtures import h3, h4
    scope = accepted_comparison()
    scope["objects"][1]["aliases"].append("Beta ADE")
    row = scope["directions"][0]
    state = {"research_id": scope["research_id"], "research_constraints": {"accepted_scope": scope},
             "effective_config": {"report_policy_version": 2}}
    fixture = h3()
    for text in fixture["first_inputs"]:
        call = {"id": "first", "name": "ConductResearch", "args": {
            "research_topic": text, "direction_ids": [row["id"]], "dimensions": [text]}}
        accepted = validate_scope_call(state, call)
        assert accepted is not None and accepted["args"]["object_ids"] == ["alpha", "beta-desktop"]
    rejected = {"id": "wrong", "name": "ConductResearch", "args": {
        "research_topic": fixture["negative_input"], "direction_ids": [row["id"]]}}
    assert validate_scope_call(state, rejected) is None
    records = h4()["five_rejections_four_successes"]
    assert len([row for row in records if row["dispatched"]]) == 4
    assert [row["code"] for row in records if not row["dispatched"]] == ["scope_not_authorized"] * 3 + ["follow_up_not_authorized"] * 2


def test_t17_light_tools_bind_visible_material_ids_without_model_hashes(monkeypatch):
    from deep_research import multi_agent_supervisor as supervisor
    from deep_research.research_coverage import visible_materials
    from langchain_core.utils.function_calling import convert_to_openai_tool
    import json
    state = coverage_state()
    state["effective_config"]["report_policy_version"] = 2
    visible = visible_materials(state)
    assert visible and all(row["id"] and row["text"] for row in visible)
    full = decision(state, "current-visible")
    for item in full[0]["support"]:
        ref = item["evidence"][0]
        item["evidence"] = [next(row["id"] for row in visible if row["url"] == ref["url"])]
    result = validate_coverage(state, full)
    assert result["complete"]
    assert all(ref["body_sha256"] and ref["text_sha256"] for item in result["directions"][0]["support"]
               for ref in item["evidence"])
    received = []
    def select(role, default, *, tools):
        received.extend(convert_to_openai_tool(item) for item in tools)
        return SimpleNamespace()
    monkeypatch.setattr(supervisor, "selected_model", select)
    monkeypatch.setattr(supervisor, "current_tasks", lambda: None)
    monkeypatch.setattr(supervisor, "ainvoke_with_stream_retry", AsyncMock(return_value=AIMessage(content="", tool_calls=[])))
    state["supervisor_messages"] = [HumanMessage(content="核对确认范围")]
    asyncio.run(supervisor.supervisor(state))
    schema = json.dumps(received)
    assert "body_sha256" not in schema and "text_sha256" not in schema
    assert '"start"' not in schema and '"end"' not in schema
    assert visible[0]["id"] in coverage_prompt(state)


def test_t13_format_only_rejection_closes_locally_with_pending_material(monkeypatch):
    from deep_research import multi_agent_supervisor as supervisor
    state = coverage_state()
    state["effective_config"]["report_policy_version"] = 2
    state["budget_context"] = {"source_count": 45}
    state["research_iterations"] = 2
    call = {"id": "format", "name": "ConductResearch", "args": {
        "research_topic": "补齐 Alpha 与 Beta Desktop 的哈希和精确偏移", "direction_ids": ["comparison"],
        "evidence_gap": "补齐原文摘要哈希及偏移字段"}}
    state["supervisor_messages"] = [ToolMessage(content="已有可写的研究材料。", name="ConductResearch", tool_call_id="prior"),
                                    AIMessage(content="", tool_calls=[call])]
    writer = AsyncMock(side_effect=AssertionError("format repair cannot dispatch a researcher"))
    monkeypatch.setattr(supervisor, "current_tasks", lambda: None)
    monkeypatch.setattr(supervisor, "researcher_agent", SimpleNamespace(ainvoke=writer))
    result = asyncio.run(supervisor.supervisor_tools(state))
    assert result.goto == "__end__" and result.update["notes"] == ["已有可写的研究材料。"]
    assert result.update["research_stop_reason"] == "no_effective_next_step"
    assert result.update["research_coverage"]["directions"][0]["status"] == "pending"
    assert result.update["research_errors"] == []
    writer.assert_not_awaited()


@pytest.mark.parametrize("variant", ["unknown", "local_number", "foreign_version", "late_replay"])
def test_t19_short_material_ref_cannot_be_bound_outside_its_visible_snapshot(variant):
    from deep_research.research_coverage import visible_materials
    state = coverage_state()
    state["effective_config"]["report_policy_version"] = 2
    full_state = deepcopy(state)
    visible = visible_materials(full_state)
    findings = decision(full_state, "before-material")
    for item in findings[0]["support"]:
        ref = item["evidence"][0]
        item["evidence"] = [next(row["id"] for row in visible if row["url"] == ref["url"])]
    if variant == "late_replay":
        state.update(sources=[state["sources"][0], state["sources"][2]],
                     source_evidence=[state["source_evidence"][0], state["source_evidence"][2]],
                     task_records=[state["task_records"][0], state["task_records"][2]])
        before = validate_coverage(state, findings)
        arrived = validate_coverage({**full_state, "research_coverage": before}, [])
        assert not arrived["complete"]
        replayed = validate_coverage({**full_state, "research_coverage": arrived}, findings)
        assert not replayed["complete"] and not replayed["directions"][0]["conflicts"]
        findings[0]["decision_id"] = "after-material"
        assert validate_coverage({**full_state, "research_coverage": replayed}, findings)["complete"]
    else:
        findings[0]["support"][0]["evidence"] = [{"unknown": "material-unseen", "local_number": "[1]",
                                                 "foreign_version": "material-0000000000000000"}[variant]]
        assert not validate_coverage(state, findings)["complete"]


def test_t14_one_existing_completion_decision_stops_repeated_plan_without_new_research(monkeypatch):
    from deep_research import multi_agent_supervisor as supervisor
    from deep_research.research_coverage import visible_materials
    state = coverage_state()
    state["effective_config"]["report_policy_version"] = 2
    visible = visible_materials(state)
    findings = decision(state, "enough")
    for item in findings[0]["support"]:
        original = item["evidence"][0]
        item["evidence"] = [next(row["id"] for row in visible if row["url"] == original["url"])]
    repeated = {"id": "repeat", "name": "ConductResearch", "args": {
        "research_topic": "重复比较已有定位与功能", "direction_ids": ["comparison"]}}
    state.update(research_iterations=2, supervisor_messages=[
        ToolMessage(content="已保存可写材料。", name="ConductResearch", tool_call_id="prior"),
        AIMessage(content="", tool_calls=[{"id": "enough", "name": "ResearchComplete", "args": {"coverage": findings}}, repeated])])
    researcher = AsyncMock(side_effect=AssertionError("sufficient material must stop in the current decision"))
    monkeypatch.setattr(supervisor, "current_tasks", lambda: None)
    monkeypatch.setattr(supervisor, "researcher_agent", SimpleNamespace(ainvoke=researcher))
    result = asyncio.run(supervisor.supervisor_tools(state))
    assert result.goto == "__end__" and result.update["supervisor_status"] == "completed"
    assert result.update["research_coverage"]["complete"]
    assert result.update["research_errors"] == [] and result.update["notes"] == ["已保存可写材料。"]
    researcher.assert_not_awaited()


def test_t12_one_invalid_reference_preserves_other_valid_judgments_without_backdating():
    state = coverage_state()
    findings = decision(state, "partially-observed")
    findings[0]["support"][-1]["evidence"][0]["body_sha256"] = "0" * 64
    result = validate_coverage(state, findings)
    assert not result["complete"]
    assert len(result["directions"][0]["support"]) == 3
    assert len(result["directions"][0]["pending"]) == 1
    assert result["directions"][0]["source_urls"]
    assert validate_coverage({**state, "research_coverage": result}, []) == result


@pytest.mark.parametrize("number", range(7))
def test_h3_seven_abbreviated_sources_require_document_context_and_official_origin(number):
    from tests.test_research_coverage import capture
    state = coverage_state()
    obj = state["research_constraints"]["accepted_scope"]["objects"][1]
    obj["aliases"] = ["Beta"]
    page = capture(f"https://example.org/beta/guide-{number}",
                   "Beta supports parallel tasks only on its stable desktop edition.", f"Beta guide {number}")
    state["sources"][1] = state["source_evidence"][1] = page
    state["task_records"][1]["result"].update(sources=[page], source_evidence=[page],
        compressed_research="已取得当前任务的官方 Beta 材料 [1] " + page["url"])
    assert validate_coverage(state, decision(state, f"alias-{number}"))["complete"]
    for bad_page in (
        capture(f"https://other.example.org/beta/{number}", page["text"], page["title"]),
        capture(page["url"], "Gamma documents an unrelated workflow.", "Beta Desktop"),
        capture(page["url"], "Beta Terminal documents separate commands.", "Beta Terminal"),
    ):
        bad = deepcopy(state)
        bad["sources"][1] = bad["source_evidence"][1] = bad_page
        bad["task_records"][1]["result"].update(sources=[bad_page], source_evidence=[bad_page])
        assert not validate_coverage(bad, decision(bad, f"untrusted-{number}"))["complete"], (bad_page["url"], bad_page["title"], bad_page["text"])


def test_h2_light_four_rounds_keep_seven_deliveries_without_fifth_or_fake_iteration_error(monkeypatch, tmp_path):
    from deep_research import multi_agent_supervisor as supervisor
    from tests.evidence_control_fixtures import baseline
    from tests.test_research_budget import accepted_coverage_state, coverage_decision
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope, receipt_usage
    fixture, seed = baseline(), accepted_coverage_state()
    seed["effective_config"]["report_policy_version"] = 2
    direction = seed["coverage_requirements"][0]
    gap = {"id": "version-exception", "kind": "condition", "object_id": "beta-desktop",
           "dimension": direction["dimensions"][1], "reason": "Beta Desktop 运行形态仍缺少版本例外的交叉核对条件"}
    findings = coverage_decision(seed, "third-decision", gaps=[gap])
    # The actual light tool schema uses short visible material references.
    # This scenario tests the concrete gap, not a strict excerpt proof.
    for finding in findings:
        finding["support"] = []
    calls = []
    for i, task in enumerate(fixture["tasks"], 1):
        args = {"research_topic": task["research_topic"], "direction_ids": [direction["id"]]}
        if i >= 4:
            args.update(gap_id=gap["id"], evidence_gap=gap["reason"])
        if i in (4, 5):
            args["coverage"] = deepcopy(findings)
        calls.append({"id": f"task-{i}", "name": "ConductResearch", "args": args})
    decisions = iter([AIMessage(content="", tool_calls=calls[:3]),
        AIMessage(content="", tool_calls=[{"id": "think", "name": "think_tool", "args": {"reflection": "只核对已得材料"}}]),
        AIMessage(content="", tool_calls=calls[3:5]), AIMessage(content="", tool_calls=calls[5:])])
    received = []
    async def decide(model, messages):
        received.append(messages)
        return next(decisions)
    researcher = AsyncMock(side_effect=[{"compressed_research": task["notes"], "raw_notes": [task["notes"]],
        "sources": task["sources"], "source_evidence": task["source_evidence"]} for task in fixture["tasks"]])
    monkeypatch.setattr(supervisor, "current_tasks", lambda: None)
    monkeypatch.setattr(supervisor, "selected_model", lambda *a, **kw: SimpleNamespace())
    monkeypatch.setattr(supervisor, "ainvoke_with_stream_retry", decide)
    monkeypatch.setattr(supervisor, "researcher_agent", SimpleNamespace(ainvoke=researcher))
    state = {**seed, "sources": [], "source_evidence": [], "task_records": [], "research_iterations": 0,
        "supervisor_messages": [HumanMessage(content=seed["research_brief"])], "notes": [], "raw_notes": []}
    journal = SubmissionJournal(tmp_path / "light-four-rounds.sqlite3")
    with usage_scope(state, "supervisor_subgraph", journal=journal, thread_id="thread", run_id="run"):
        result = asyncio.run(supervisor.supervisor_agent.ainvoke(state))
    assert len(received) == 4 and researcher.await_count == 7 and result["research_iterations"] == 4
    assert result["research_coverage"]["source_count"] == 67 and result["supervisor_status"] == "partial"
    assert result["notes"][-2:] == [task["notes"] for task in fixture["tasks"][-2:]]
    assert len(result["notes"]) == 7 and {row["code"] for row in result["research_errors"]} == {"coverage_gap"}
    assert result["research_stop_reason"] == "budget_exhausted"
    assert receipt_usage(journal, "thread", fixture["research_id"], "run")["budget"]["supervisor"]["used"] == 4


@pytest.mark.parametrize("path", ["normal", "json_plan", "later_correction"])
def test_t31_three_directions_without_optional_ids_keep_actual_worker_queries_distinct(monkeypatch, tmp_path, path):
    import hashlib
    from deep_research import multi_agent_supervisor as supervisor, research_agent_skills as worker, utils
    from deep_research.agent_tool_calls import ToolBatch
    from deep_research.tool_decision import ToolDecision
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope
    from deep_research.research_events import capture_research_events
    from deep_research.research_budget import dispatch_query
    raw = deepcopy(confirmed_state()["scoping"])
    titles = ["定位", "隔离", "支持范围；Beta Desktop 的独立工作区"]
    raw["directions"] = [{"id": f"d-{i}", "title": title, "checked": True} for i, title in enumerate(titles)]
    raw["confirmed_scope"].update(directions=titles, custom_directions=[])
    raw["excluded"] = list(raw["confirmed_scope"]["excluded"])
    scope = scope_snapshot(Proposal.model_validate(raw), [])
    descriptions = ["定位", "隔离", "Beta Desktop 的独立工作区"]
    args = [{"research_topic": "核对" + text, "dimensions": [text]} for text in descriptions]
    good = AIMessage(content="", tool_calls=[{"id": f"original-{i}", "name": "ConductResearch", "args": value}
                                             for i, value in enumerate(args, 1)])
    bad = AIMessage(content="", tool_calls=[{"id": f"original-{i}", "name": "ConductResearch", "args": {"dimensions": [text]}}
                                            for i, text in enumerate(descriptions, 1)])
    repaired = AIMessage(content="", tool_calls=[{**call, "id": f"repair_{i}"} for i, call in enumerate(good.tool_calls, 1)])
    received, queries = [], []
    def worker_decide(messages):
        if any(isinstance(message, ToolMessage) and message.name == "tavily_search" for message in messages):
            return AIMessage(content="已取得本任务材料，结束检索。")
        topic = next(message.content for message in messages if isinstance(message, HumanMessage))
        return AIMessage(content="", tool_calls=[{"id": "query", "name": "tavily_search", "args": {"query": topic}}])
    def search(names, **kwargs):
        dispatch_query()
        queries.extend(names)
        url = "https://docs.example.org/" + hashlib.sha256(names[0].encode()).hexdigest()[:12]
        return [{"results": [{"title": names[0], "url": url, "content": "已确认本任务对象的必要条件。"}]}]
    async def investigate(inputs):
        received.append(inputs)
        return await worker.researcher_agent_skills.ainvoke(inputs)
    monkeypatch.setattr(worker, "model_with_tools", SimpleNamespace(invoke=worker_decide))
    monkeypatch.setattr(worker, "compress_model", SimpleNamespace(invoke=lambda _: AIMessage(content="本任务条件已确认 [1]。")))
    monkeypatch.setattr(utils, "tavily_search_multiple", search)
    monkeypatch.setattr(supervisor, "researcher_agent", SimpleNamespace(ainvoke=investigate))
    state = {"research_id": scope["research_id"], "turn_id": "turn", "research_iterations": 1,
        "research_constraints": {"accepted_scope": scope, "required_skills": [], "allowed_source_urls": None},
        "effective_config": {"report_policy_version": 2, "research_budget": profile_snapshot("standard")},
        "coverage_requirements": scope["directions"], "user_requirements": "分别核对三个方向", "sources": []}
    journal = SubmissionJournal(tmp_path / "distinct.sqlite3")
    messages = [HumanMessage(content="分别核对三个已确认方向")]
    async def run():
        with usage_scope(state, "supervisor", journal=journal, thread_id="thread", run_id="run"):
            decision = ToolDecision("SUPERVISOR", "supervisor_decision", "scope-input", messages)
            planner = AsyncMock(side_effect=[good] if path == "normal" else [AIMessage(content="no plan")] if path == "json_plan" else [bad, repaired])
            if path == "json_plan":
                monkeypatch.setattr(supervisor, "current_tasks", lambda: True)
                monkeypatch.setattr(supervisor, "invoke_with_structured_output_fallback",
                    lambda model, schema, prompt, **kwargs: schema.model_validate({"delegations": args}))
            else:
                monkeypatch.setattr(supervisor, "current_tasks", lambda: None)
            with decision:
                response = await supervisor.validate_supervisor_decision(state, SimpleNamespace(ainvoke=planner), messages, decision,
                                                                        first=path != "later_correction")
            batch, admitted, rejected = supervisor.admitted_delegations(state, ToolBatch(response.tool_calls), 1, None)
            assert len(admitted) == 3 and not rejected
            with capture_research_events(scope["research_id"], "turn") as events:
                results = await asyncio.gather(*(supervisor.execute_research(state, call, None) for call in admitted))
            assert all(status == "completed" for status, _ in results)
            return events
    events = asyncio.run(run())
    topics = [inputs["research_topic"] for inputs in received]
    assert len(set(topics)) == len(set(queries)) == 3
    assert "定位" in topics[0] and "隔离" not in topics[0]
    assert "隔离" in topics[1] and "定位" not in topics[1]
    assert "Beta Desktop" in topics[2] and "独立工作区" in topics[2] and "Alpha" not in topics[2]
    assert received[2]["budget_context"]["object_ids"] == ["beta-desktop"]
    assert len({event["task_id"] for event in events}) == 3


@pytest.mark.parametrize("expression", ["topic", "dimensions", "id", "both"])
@pytest.mark.parametrize("layout", ["legacy", "one-group", "three-groups", "reordered"])
def test_t35_t36_merged_proposal_keeps_three_actual_worker_objectives(monkeypatch, tmp_path, expression, layout):
    """Before refactoring: ID-only loses focus at execution; dimensions rejects two."""
    import hashlib
    from deep_research import multi_agent_supervisor as supervisor, research_agent_skills as worker, utils
    from deep_research.agent_tool_calls import ToolBatch
    from deep_research.research_tasks import ResearchTasks
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope
    from tests.question_plan_fixtures import QUESTION_TEXTS, checked_proposal, confirm, delegations, question_proposal

    state, _ = confirm(checked_proposal() if layout == "legacy" else question_proposal(layout))
    calls = delegations(state, expression)
    received, queries = {}, []
    def decide(messages):
        if any(isinstance(m, ToolMessage) and m.name == "tavily_search" for m in messages):
            return AIMessage(content="已取得本任务资料，结束。")
        objective = next(m.content for m in messages if isinstance(m, HumanMessage))
        from deep_research.research_events import current_research_task_id
        received[current_research_task_id()] = objective
        return AIMessage(content="", tool_calls=[{"id": "search", "name": "tavily_search", "args": {"query": objective}}])
    def search(names, **kwargs):
        from deep_research.research_budget import dispatch_query
        dispatch_query()
        queries.extend(names)
        return [{"results": [{"title": names[0],
            "url": "https://alpha.example.org/" + hashlib.sha256(names[0].encode()).hexdigest()[:12],
            "content": names[0] + "。本页只支持本任务的取证重点。"}]}]
    monkeypatch.setattr(worker, "model_with_tools", SimpleNamespace(invoke=decide))
    monkeypatch.setattr(worker, "compress_model", SimpleNamespace(invoke=lambda _: AIMessage(content="本任务已查明 [1]。")))
    monkeypatch.setattr(utils, "tavily_search_multiple", search)
    monkeypatch.setattr(supervisor, "researcher_agent", worker.researcher_agent_skills)
    monkeypatch.setattr(supervisor, "background_workers_enabled", lambda: False)
    journal = SubmissionJournal(tmp_path / "question-counterexample.sqlite3")
    record = journal.reserve("thread", state["turn_id"], {"research_id": state["research_id"],
        "text": "合成确认", "expected_turn_id": None}, state["effective_config"])
    tasks = ResearchTasks(journal, "thread", record, state)
    with usage_scope(state, "supervisor", journal=journal, thread_id="thread", run_id=record["attempts"][-1]["run_id"]):
        batch, admitted, rejected = supervisor.admitted_delegations(state, ToolBatch(calls), 1, tasks)
        assert len(admitted) == 3 and rejected == [], rejected
        response = AIMessage(content="", tool_calls=batch.calls)
        tasks.save_decision(1, response, admitted)
        results = asyncio.run(_execute_counterexample(supervisor, state, admitted, tasks))
    assert [status for status, _ in results] == ["completed"] * 3
    topics = [received[tasks.task_id(1, call["id"])] for call in admitted]
    assert topics == [call["args"]["research_topic"] for call in admitted]
    assert len(set(topics)) == len(set(queries)) == 3, topics
    for index, topic in enumerate(topics):
        assert "核对" + QUESTION_TEXTS[index] in topic
    records = tasks.records()
    assert len(records) == 3 and all(row["status"] == "completed" for row in records)
    assert len({row["result"]["sources"][0]["url"] for row in records}) == 3


async def _execute_counterexample(supervisor, state, calls, tasks):
    return await asyncio.gather(*(supervisor.execute_research(state, call, tasks) for call in calls))


@pytest.mark.parametrize("urls", ["both", "domain", "path", "none"])
def test_t41_locators_do_not_change_single_side_target_or_plan(urls):
    from deep_research.research_plan import build_plan, verify_plan
    from tests.comparison_direction_fixtures import LOCATORS, comparison_state, side_call
    state = comparison_state(origin=True)
    values = {"both": LOCATORS, "domain": LOCATORS[:1], "path": LOCATORS[1:], "none": []}[urls]
    call, plan = build_plan(state, side_call(state, urls=values))
    assert call is not None and plan["version"] == 2
    assert plan["delegation"]["object_ids"] == ["claude"] and plan["context_object_ids"] == ["orca"]
    assert plan["objective"] == "核对 Claude Code 的原生编码能力"
    assert verify_plan(state, plan, call) is None


@pytest.mark.parametrize("problem", ["peer", "mixed", "cancelled", "cross_question"])
def test_t43_valid_id_does_not_authorize_independent_or_cross_question_goals(problem):
    from deep_research.agent_tool_calls import ToolBatch
    from deep_research.multi_agent_supervisor import admitted_delegations
    from tests.comparison_direction_fixtures import comparison_proposal, side_call
    from tests.question_plan_fixtures import confirm
    p = comparison_proposal(origin=True)
    state, _ = confirm(p, direction_ids=[p.directions[0].id, p.directions[1].id])
    call = side_call(state)
    if problem == "peer":
        call["args"]["research_topic"] = "独立研究 Orca 的另一个功能"
    elif problem == "mixed":
        call["args"]["research_topic"] = "核对 Claude Code 在 Orca 中的能力，并独立研究 Orca 的另一个功能"
    elif problem == "cancelled":
        call["args"]["research_topic"] = "独立研究使用成本与授权"
    else:
        scope = deepcopy(state["research_constraints"]["accepted_scope"])
        scope["questions"][1]["object_ids"] = ["orca"]
        from deep_research.research_questions import question_directions, scope_digest
        scope["directions"] = question_directions(scope["questions"])
        scope["scope_sha256"] = scope_digest(scope)
        state["research_constraints"]["accepted_scope"] = scope
        call["args"]["question_ids"] = [q["id"] for q in scope["questions"]]
    _, admitted, rejected = admitted_delegations(state, ToolBatch([call]), 1, None)
    assert not admitted and len(rejected) == 1
    assert rejected[0]["reason"] in {"independent_context_goal", "unselected_goal", "question_object_mismatch"}


def test_t42_three_complementary_targets_reach_actual_worker_queries(monkeypatch, tmp_path):
    from deep_research import multi_agent_supervisor as supervisor, research_agent_skills as worker, utils
    from deep_research.agent_tool_calls import ToolBatch
    from deep_research.research_tasks import ResearchTasks
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope
    from tests.comparison_direction_fixtures import comparison_state
    state = comparison_state(origin=True)
    scope = state["research_constraints"]["accepted_scope"]
    purposes = [("claude", "核对 Claude Code 在 Orca 中使用时的原生编码能力"),
                ("orca", "核对 Orca 如何调度 Claude Code"),
                (None, "比较 Claude Code 与 Orca 的协作差异")]
    calls = [{"id": f"comparison-{i}", "name": "ConductResearch", "args": {
        "research_topic": topic, "question_ids": [scope["questions"][i]["id"]],
        "object_ids": [side] if side else ["claude", "orca"]}} for i, (side, topic) in enumerate(purposes)]
    received, queries = [], []
    def decide(messages):
        if any(isinstance(m, ToolMessage) and m.name == "tavily_search" for m in messages):
            return AIMessage(content="已取得当前任务材料，结束。")
        topic = next(m.content for m in messages if isinstance(m, HumanMessage))
        return AIMessage(content="", tool_calls=[{"id": "query", "name": "tavily_search", "args": {"query": topic}}])
    def search(names, **kwargs):
        from deep_research.research_budget import dispatch_query
        import hashlib
        dispatch_query()
        queries.extend(names)
        return [{"results": [{"title": names[0], "url": "https://docs.example.org/" + hashlib.sha256(names[0].encode()).hexdigest()[:12],
                               "content": names[0] + "。本页只支持当前任务的必要条件。"}]}]
    async def investigate(inputs):
        received.append(inputs)
        return await worker.researcher_agent_skills.ainvoke(inputs)
    monkeypatch.setattr(worker, "model_with_tools", SimpleNamespace(invoke=decide))
    monkeypatch.setattr(worker, "compress_model", SimpleNamespace(invoke=lambda _: AIMessage(content="当前任务材料已保存 [1]。")))
    monkeypatch.setattr(utils, "tavily_search_multiple", search)
    monkeypatch.setattr(supervisor, "researcher_agent", SimpleNamespace(ainvoke=investigate))
    journal = SubmissionJournal(tmp_path / "comparison-targets.sqlite3")
    record = journal.reserve("thread", state["turn_id"], {"research_id": state["research_id"], "text": "合成比较确认"})
    tasks = ResearchTasks(journal, "thread", record, state)
    with usage_scope(state, "supervisor", journal=journal, thread_id="thread", run_id=record["attempts"][-1]["run_id"]):
        batch, admitted, rejected = supervisor.admitted_delegations(state, ToolBatch(calls), 1, tasks)
        assert not rejected and len(admitted) == 3
        tasks.save_decision(1, AIMessage(content="", tool_calls=batch.calls, response_metadata={"atlas_task_plans": batch.plans}), admitted)
        results = asyncio.run(_execute_counterexample(supervisor, state, admitted, tasks))
    assert [status for status, _ in results] == ["completed"] * 3
    assert set(queries) == {topic for _, topic in purposes} and len(received) == 3
    for inputs in received:
        plan = inputs["budget_context"]["execution_plan"]
        assert inputs["research_topic"] == plan["objective"]
        assert inputs["budget_context"]["object_ids"] == plan["delegation"]["object_ids"]
    combined = {"id": "merged", "name": "ConductResearch", "args": {"research_topic": "比较 Claude Code 与 Orca 的定位和协作方式",
                "question_ids": [q["id"] for q in scope["questions"][:3]], "object_ids": ["claude", "orca"]}}
    _, admitted, rejected = supervisor.admitted_delegations(state, ToolBatch([combined]), 1, None)
    assert len(admitted) == 1 and not rejected
