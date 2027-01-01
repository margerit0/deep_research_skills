"""Real report code and durable journals with counted outbound substitutes."""

import asyncio
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest


def test_l8_e24_initial_review_and_explicit_revision_keep_question_scope_and_real_limit(setup_report, monkeypatch):
    from tests.question_plan_fixtures import evidence_state
    from deep_research.research_budget import validate_coverage
    fixture, state, record, parent = setup_report.make()
    evidence, findings = evidence_state(research=state["active_research_id"], turn="turn")
    q3 = evidence["research_constraints"]["accepted_scope"]["questions"][2]
    findings[2].update(support=[], judgment="该版本的适用限制尚待核对", gaps=[{
        "id": "version-condition", "kind": "condition", "object_id": "beta", "dimension": q3["text"],
        "reason": "Beta Desktop 缺少特定版本的适用限制条件", "necessity": "necessary"}])
    state.update({key: evidence[key] for key in ("research_constraints", "research_brief", "user_requirements", "sources", "source_evidence", "task_records")})
    state.update(report_versions=[], report_selection={}, report_reviews=[], notes=[evidence["task_records"][0]["result"]["compressed_research"]],
                 supervisor_status="partial", research_status="running", research_phase="writing",
                 research_errors=[{"code": "coverage_gap", "node": "supervisor_subgraph", "message": "Beta Desktop 的特定版本条件尚未解决。"}],
                 research_coverage=validate_coverage(evidence, findings))
    scope_before = deepcopy(state["research_constraints"]["accepted_scope"])
    report = "# 合成问题报告\n\n运行状态：在已有文档条件下可用。[1]\n\n接口兼容性：按受支持版本核对。[1]\n\n适用限制：Beta Desktop 的特定版本条件尚未取得，不能推广到该版本。\n\n### 来源\n[1] Official " + state["sources"][0]["url"]
    issue = {"severity": "general", "category": "fact", "problem": "适用限制仍有特定版本条件待核对。", "suggestion": "保留明确局限，不补造事实。"}
    model = CountedModel(report, [issue])
    monkeypatch.setattr(full, "selected_model", lambda *_: model)
    with usage_scope(state, "final_report_generation", journal=setup_report.journal, thread_id="thread", run_id=parent["run_id"], managed=True):
        initial = asyncio.run(full.final_report_generation(state))
    assert model.calls == ["write", "review"]
    assert initial["research_status"] == "partial" and initial["report_versions"][0]["complete"]
    assert initial["report_reviews"][-1]["report_review_summary"]["status"] == "completed"
    for messages in model.inputs:
        text = "\n".join(message.content for message in messages)
        assert all(question["text"] in text for question in scope_before["questions"])
        assert state["source_evidence"][0]["text"] in text
    state.update(initial)
    old_scope = deepcopy(state["research_constraints"]["accepted_scope"])
    original_version = state["report_versions"][0]["report_sha256"]
    _, attempt = setup_report.command(record, state)
    revised = CountedModel(report.replace("不能推广到该版本", "尚不能据此推广到该版本"))
    result = run_action(setup_report, state, parent, attempt, revised, monkeypatch)
    assert revised.calls == ["write", "review"]
    assert state["research_constraints"]["accepted_scope"] == old_scope == scope_before
    assert result["research_status"] == "partial" and len(result["report_versions"]) == 2
    assert {row["report_sha256"] for row in result["report_versions"]} >= {original_version}
    assert result["report_reviews"][-1]["report_review_summary"]["status"] == "completed"
    for messages in revised.inputs:
        assert all(question["text"] in "\n".join(message.content for message in messages) for question in scope_before["questions"])
from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI

from deep_research import research_agent_full as full, report_streaming, submission_api, submission_journal
from deep_research.report_review import review_record
from deep_research.report_versions import keep_report_version, public_versions, report_version_state
from deep_research.run_configuration import resolve_selection
from deep_research.usage_accounting import receipt_usage, usage_scope
from tests.stabilize_delivery_fixtures import material_state, sample, unfamiliar, unfamiliar_long
from tests.gaps_citation_fixtures import gaps_sample


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def setup_report(tmp_path, monkeypatch):
    journal = submission_journal.SubmissionJournal(tmp_path / "submissions.sqlite3")
    monkeypatch.setattr(submission_journal, "get_submission_journal", lambda: journal)
    monkeypatch.setattr(full, "get_submission_journal", lambda: journal)
    monkeypatch.setattr(submission_api, "get_submission_journal", lambda: journal)
    monkeypatch.setattr("deep_research.workflow_runtime.get_submission_journal", lambda: journal)
    config = {}
    monkeypatch.setattr(full, "atlas_run_config", lambda: config)
    monkeypatch.setattr(submission_journal, "atlas_run_config", lambda: config)
    monkeypatch.setattr(report_streaming, "get_config", lambda: config)
    monkeypatch.setattr(report_streaming, "get_stream_writer", lambda: lambda _: None)
    monkeypatch.setattr(full, "guard_execution", lambda *_: None)

    def make(name="H4", policy=2, profile=None, *, fixture_data=None):
        fixture = fixture_data if fixture_data is not None else sample(name)
        state = material_state(fixture, policy_version=policy)
        state.update(active_turn_id="turn", notes=["Valid retained findings."], research_phase="complete",
                     supervisor_status="completed", research_errors=[])
        snapshot = resolve_selection(report_policy_version=policy)
        if profile:
            snapshot = resolve_selection({**snapshot["selection"], "research_budget_profile": profile}, report_policy_version=policy)
        state["effective_config"] = snapshot
        record = journal.reserve("thread", "turn", {"research_id": state["active_research_id"], "text": "Compare the accepted scope.",
                                                   "expected_turn_id": None}, snapshot)
        parent = record["attempts"][-1]
        config.update(configurable={"thread_id": "thread", "run_id": parent["run_id"]},
                      metadata={"atlas_submission_version": 1, "atlas_attempt_id": parent["attempt_id"]})
        original = deepcopy(fixture.get("legacy_review")) or review_record(fixture["report"], str(uuid4()), {
            "status": "completed", "review_strategy": "light", "light_issues": fixture["light_issues"],
            "review_attempt_id": str(uuid4()),
        })
        original.update(research_id=state["active_research_id"], run_id=parent["run_id"], turn_id="turn",
                        attempt_id=parent["attempt_id"], writing_attempt_id=str(uuid4()))
        state["report_writing_attempt_id"] = original["writing_attempt_id"]
        state["report_reviews"] = [original]
        state.update(keep_report_version(state, fixture["report"], original, {
            "thread_id": "thread", "report_run_id": parent["run_id"], "report_turn_id": "turn", "report_attempt_id": parent["attempt_id"]}))
        journal.enter_node(parent["run_id"], "thread", "final_report_generation", state)
        return fixture, state, journal.get("thread", "turn"), parent

    def command(record, state, action="revise_report"):
        parent = record["attempts"][-1]
        record = journal.reserve_recovery(record, str(uuid4()), parent["run_id"], "checkpoint", "final_report_generation",
                                          kind="review", report_sha256=state["report_reviews"][-1]["report_sha256"],
                                          report_policy_version=2, report_action=action)
        attempt = record["attempts"][-1]
        config.update(configurable={"thread_id": "thread", "run_id": attempt["run_id"]}, metadata={
            "atlas_submission_version": 1, "atlas_attempt_id": attempt["attempt_id"],
            "atlas_report_policy_version": 2, "atlas_report_action": action, "atlas_report_review_retry": True})
        journal.enter_node(attempt["run_id"], "thread", "final_report_generation", state)
        return parent, attempt

    return SimpleNamespace(journal=journal, config=config, make=make, command=command)


class CountedModel:
    def __init__(self, report, issues=(), *, unavailable=False, capacity=None):
        self.report, self.issues, self.unavailable = report, list(issues), unavailable
        self.calls, self.inputs = [], []
        self.metadata = {"max_input_characters": capacity} if capacity else {}

    async def ainvoke(self, messages):
        review = messages[0].content.startswith("对完整报告")
        self.calls.append("review" if review else "write")
        self.inputs.append(messages)
        if review:
            if self.unavailable:
                raise TimeoutError("controlled review timeout")
            text = json.dumps({"issues": self.issues}, ensure_ascii=False)
        else:
            text = self.report
        return AIMessage(content=text, response_metadata={"finish_reason": "stop"},
                         usage_metadata={"input_tokens": 500, "output_tokens": 100, "total_tokens": 600})


def run_action(setup, state, parent, attempt, model, monkeypatch):
    monkeypatch.setattr(full, "selected_model", lambda *_: model)
    with usage_scope(state, "final_report_generation", journal=setup.journal, thread_id="thread", run_id=attempt["run_id"], managed=True):
        return asyncio.run(full.light_report_action(state, "thread", parent, attempt, action=attempt["report_action"]))


@pytest.mark.parametrize("stop", ["no_effective_next_step", "tool_decision_unavailable", "supervisor_decision_not_saved", "materials_sufficient", "budget_exhausted"])
def test_l15_l18_initial_revision_same_report_review_and_reread_keep_question_identity(setup_report, monkeypatch, stop):
    from tests.comparison_direction_fixtures import material_state as comparison_materials
    from deep_research.research_budget import validate_coverage
    fixture, state, record, parent = setup_report.make()
    seed = comparison_materials(origin=True, research=state["active_research_id"], confirmation_turn="turn")
    state.update({key: seed[key] for key in ("research_constraints", "research_brief", "user_requirements", "sources", "source_evidence", "task_records", "notes")})
    state.update(report_versions=[], report_selection={}, report_reviews=[], coverage_requirements=[],
                 research_stop_reason=stop, research_iterations=4, supervisor_status="completed",
                 research_status="running", research_phase="writing", research_coverage=validate_coverage(seed, []))
    questions = state["research_constraints"]["accepted_scope"]["questions"]
    report = "# 合成比较报告\n\n" + "\n\n".join(q["text"] + "现有材料说明集成关系，其余仍待判断。[1]" for q in questions) + "\n\n### 来源\n[1] Orca integration " + state["sources"][0]["url"]
    issues = [{"severity": severity, "category": "fact", "problem": "需明确这个范围说明。", "suggestion": "保留同稿依据。"}
              for severity in ["important", "general", "general", "general"]]
    model = CountedModel(report, issues)
    monkeypatch.setattr(full, "selected_model", lambda *_: model)
    with usage_scope(state, "final_report_generation", journal=setup_report.journal, thread_id="thread", run_id=parent["run_id"], managed=True):
        initial = asyncio.run(full.final_report_generation(state))
    assert model.calls == ["write", "review"] and initial["research_status"] == "succeeded"
    assert initial["research_phase"] == "complete"
    ids = [q["id"] for q in questions]
    assert initial["report_versions"][0]["required_direction_ids"] == ids
    state.update(initial)
    original_sha = state["report_versions"][0]["report_sha256"]
    _, attempt = setup_report.command(record, state)
    suggestions = [{"severity": "suggestion", "category": "fact", "problem": "可以补充读者提示。", "suggestion": "仅作为建议。"} for _ in range(6)]
    revised = CountedModel(report.replace("现有材料说明", "同版材料说明"), suggestions)
    result = run_action(setup_report, state, parent, attempt, revised, monkeypatch)
    assert revised.calls == ["write", "review"] and result["research_status"] == "succeeded"
    assert len(result["report_versions"]) == 2 and all(row["required_direction_ids"] == ids for row in result["report_versions"])
    assert result["report_versions"][-1]["parent_report_sha256"] == original_sha
    state.update(result)
    latest = setup_report.journal.get("thread", "turn")
    previous, review_attempt = setup_report.command(latest, state, action="retry_report_review")
    reviewer = CountedModel(revised.report, suggestions)
    rereview = run_action(setup_report, state, previous, review_attempt, reviewer, monkeypatch)
    assert reviewer.calls == ["review"] and rereview["research_status"] == "succeeded"
    before = deepcopy(rereview["report_versions"])
    reopened = submission_journal.SubmissionJournal(setup_report.journal.path)
    assert reopened.get("thread", "turn")["attempts"][-1]["run_id"] == review_attempt["run_id"]
    assert report_version_state({**state, **rereview})["report_versions"] == before
    assert state["research_constraints"]["accepted_scope"]["questions"] == questions


def test_legacy_unpositioned_quote_clues_reach_actual_revision_and_recheck(setup_report, monkeypatch):
    fixture, state, record, _ = setup_report.make("H3", None)
    original = deepcopy(state["report_reviews"])
    parent, attempt = setup_report.command(record, state)
    revised = fixture["report"].replace("Supported desktop accounts need", "Documented supported desktop accounts need", 1)
    model = CountedModel(revised)
    result = run_action(setup_report, state, parent, attempt, model, monkeypatch)
    assert model.calls == ["write", "review"]
    writer = json.loads(model.inputs[0][-1].content.split("\n\n同版材料：\n", 1)[1])
    reviewer = json.loads(model.inputs[1][-1].content)
    for views in (writer["sources"], reviewer["same_version_material"]):
        text = "\n".join(row["text"] for row in views)
        assert all(quote in text for quote in fixture["quotes_without_coordinates"])
        assert sum(len(row["text"]) for row in views) <= 48000
    assert state["report_reviews"] == original
    assert result["report_versions"][-1]["report_sha256"] == sha(revised)
    usage = receipt_usage(setup_report.journal, "thread", state["active_research_id"], attempt["run_id"])
    assert usage["run_totals"]["model_requests"] == 2 and usage["run_totals"]["search_requests"] == 0


@pytest.mark.parametrize("theme,renumber,outcome", [("tools", False, "important"), ("venues", True, "important"),
                                                   ("tools", True, "clean"), ("venues", False, "same")])
def test_e14_e17_s_real_revision_and_recheck_inputs_preserve_conditions_and_default(setup_report, monkeypatch, theme, renumber, outcome):
    fixture, state, record, _ = setup_report.make(fixture_data=gaps_sample(theme, reverse=True))
    parent, attempt = setup_report.command(record, state)
    changed = gaps_sample(theme, renumber=renumber)
    revised = fixture["report"] if outcome == "same" else changed["revision_report"]
    important = {"category": "fact", "severity": "important", "problem": "The unchanged comparison table still has a material native capability conflict.",
                 "suggestion": "Preserve the version boundary and independently verify the comparison.", "source_refs": [changed["ref_numbers"][12]]}
    model = CountedModel(revised, [important] if outcome == "important" else [])
    result = run_action(setup_report, state, parent, attempt, model, monkeypatch)
    assert model.calls == (["write"] if outcome == "same" else ["write", "review"])
    writer_input = model.inputs[0][-1].content
    material = json.loads(writer_input.split("\n\n同版材料：\n", 1)[1])
    feedback = json.loads(writer_input.split("\n\n同稿审阅意见：\n", 1)[1].split("\n\n已有来源：\n", 1)[0])
    conservative_original = sum(len(row["text"]) for row in material["sources"]) + sum(len(json.dumps(row, ensure_ascii=False)) for row in feedback)
    assert conservative_original <= 48000
    assert material["issue_material"][2]["status"] == "unlocated"
    prompts = [material["sources"]]
    if outcome != "same":
        review = json.loads(model.inputs[1][-1].content)
        assert review["report"] == revised
        prompts.append(review["same_version_material"])
        assert sum(len(row["text"]) for row in review["same_version_material"]) <= 48000
        assert str(changed["ambiguous_ref"]) not in review["source_refs"]
        public = public_versions(result, state["active_research_id"])
        new = next(row for row in public["report_versions"] if row["report_sha256"] == sha(revised))
        assert {"ref": changed["ambiguous_ref"], "kind": "ambiguous_version"} in new["report_review_summary"]["material_limits"]["items"]
        assert "_light_material" not in json.dumps(public)
        assert public["report_selection"]["preferred_report_sha256"] == sha(fixture["report"] if outcome == "important" else revised)
        assert len(new["report_review_summary"]["issues"]) == (1 if outcome == "important" else 0)
    for sources in prompts:
        text = "\n".join(row["text"] for row in sources)
        assert fixture["key_passages"]["table_header"] in text
        assert all(row in text for row in fixture["key_passages"]["table_rows"])
        assert all(fixture["key_passages"][key] in text for key in ("guide", "terminology", "limitation", "exception"))
    usage = receipt_usage(setup_report.journal, "thread", state["active_research_id"], attempt["run_id"])
    assert usage["run_totals"]["model_requests"] == len(model.calls)
    assert usage["run_totals"]["search_requests"] == 0


def test_e16_s_smaller_context_reselects_locally_before_one_write_and_one_recheck(setup_report, monkeypatch):
    fixture, state, record, _ = setup_report.make(fixture_data=gaps_sample())
    parent, attempt = setup_report.command(record, state)
    model = CountedModel(fixture["revision_report"], capacity=50000)
    result = run_action(setup_report, state, parent, attempt, model, monkeypatch)
    assert model.calls == ["write", "review"]
    for messages in model.inputs:
        assert sum(len(message.content) for message in messages) <= 50000
    writer = json.loads(model.inputs[0][-1].content.rsplit("\n\n同版材料：\n", 1)[1])
    reviewer = json.loads(model.inputs[1][-1].content)
    assert writer["source_text_characters"] < 48000
    assert sum(len(row["text"]) for row in reviewer["same_version_material"]) < 48000
    for sources in (writer["sources"], reviewer["same_version_material"]):
        text = "\n".join(row["text"] for row in sources)
        assert fixture["key_passages"]["table_header"] in text
        assert all(row in text for row in fixture["key_passages"]["table_rows"])
    assert any(row["status"] != "visible" for row in writer["reference_material"])
    assert result["report_versions"]


@pytest.mark.parametrize("name,policy", [("H3", None), ("H4", 2)])
def test_same_body_stops_before_recheck_and_preserves_parent_review(setup_report, monkeypatch, name, policy):
    fixture, state, record, _ = setup_report.make(name, policy)
    original = deepcopy(state["report_reviews"])
    parent, attempt = setup_report.command(record, state)
    model = CountedModel(fixture["report"])
    result = run_action(setup_report, state, parent, attempt, model, monkeypatch)
    assert model.calls == ["write"]
    assert result["report_reviews"] == original
    assert len(result["report_versions"]) == 1
    assert not result["final_report"] and result["report_selection"]["stop_reason"] == "unchanged_report"


@pytest.mark.parametrize("outcome", ["clean", "important", "unavailable", "source_risk"])
def test_different_report_is_rechecked_once_and_default_is_protected(setup_report, monkeypatch, outcome):
    fixture, state, record, _ = setup_report.make()
    parent, attempt = setup_report.command(record, state)
    report = fixture["report"].replace("图形化 diff 应", "图形化 diff 的补丁接受条件应", 1)
    if outcome == "source_risk":
        report += "\nUnadopted reference https://unadopted.example.invalid/source"
    model = CountedModel(report, fixture["light_issues"][:1] if outcome == "important" else [], unavailable=outcome == "unavailable")
    result = run_action(setup_report, state, parent, attempt, model, monkeypatch)
    assert model.calls == ["write", "review"]
    versions = public_versions(result, state["active_research_id"])
    assert len(versions["report_versions"]) == 2
    selection = versions["report_selection"]
    assert selection["preferred_report_sha256"] == (sha(report) if outcome == "clean" else sha(fixture["report"]))
    assert "verification_passed" not in json.dumps(versions)
    revised = next(row for row in versions["report_versions"] if row["report_sha256"] == sha(report))
    assert revised["report_review_summary"]["writing_attempt_id"] == revised["writing_attempt_id"]
    assert not result["final_report"] and result["report_research_id"] == ""
    writer_input = model.inputs[0][-1].content
    for quote in [*fixture["official_quotes"], *fixture["mobile_quotes"]]:
        assert quote in writer_input
    usage = receipt_usage(setup_report.journal, "thread", state["active_research_id"], attempt["run_id"])
    assert usage["research_id"] == state["active_research_id"]
    assert usage["run_totals"]["model_requests"] == 2


@pytest.mark.parametrize("profile,note_limit", [("quick", 12000), ("standard", 24000), ("deep", 40000)])
def test_initial_report_counts_raw_note_copies_and_source_text_together(setup_report, monkeypatch, profile, note_limit):
    fixture, state, record, parent = setup_report.make(profile=profile)
    state.update(report_versions=[], report_selection={}, report_reviews=[], research_phase="writing", research_status="running",
                 notes=[fixture["pages"][0]["text"] * 12, fixture["pages"][1]["text"] * 8])
    model = CountedModel(fixture["report"])
    monkeypatch.setattr(full, "selected_model", lambda *_: model)
    with usage_scope(state, "final_report_generation", journal=setup_report.journal, thread_id="thread", run_id=parent["run_id"], managed=True):
        result = asyncio.run(full.final_report_generation(state))
    assert model.calls == ["write", "review"]
    writing_input = model.inputs[0][-1].content
    findings = writing_input.split("<研究发现>\n", 1)[1].split("\n</研究发现>", 1)[0]
    material = json.loads(writing_input.split("<Retrieved source evidence>\n", 1)[1].split("\n</Retrieved source evidence>", 1)[0])
    original_characters = sum(len(row["text"]) for row in material["sources"])
    assert 0 < len(findings) <= note_limit
    assert original_characters + len(findings) <= 48000
    review_input = json.loads(model.inputs[1][-1].content)
    assert review_input["report"] == fixture["report"]
    review_characters = sum(len(row["text"]) for row in review_input["same_version_material"])
    assert review_characters <= 48000
    assert not result["final_report"] and len(result["report_versions"]) == 1
    assert state["effective_config"] == record["configuration"]
    usage = receipt_usage(setup_report.journal, "thread", state["active_research_id"], parent["run_id"])
    assert usage["run_totals"]["model_requests"] == 2 and usage["run_totals"]["search_requests"] == 0
    if output := os.environ.get("STABILIZE_INITIAL_INPUT_DIR"):
        from tests.offline_isolation import counters
        boundary = counters()
        assert boundary["blocked_connections"] == boundary["blocked_storage_attempts"] == boundary["real_external_requests"] == 0
        destination = Path(output).resolve() / (profile + ".json")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps({
            "schema_version": 1, "synthetic": True, "profile": profile, "note_limit": note_limit,
            "provenance": "final_report_generation actual counted model messages; copied raw source text in original notes",
            "writing_input_sha256": sha("\n".join(message.content for message in model.inputs[0])),
            "derived_note_characters": len(findings), "source_characters": original_characters,
            "combined_conservative_raw_characters": original_characters + len(findings),
            "review_source_characters": review_characters, "model_calls": model.calls,
            "original_configuration_unchanged": True, "isolation": boundary,
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


@pytest.mark.parametrize("topic", ["venues", "exchanged", "plain_long"])
def test_unfamiliar_topic_revision_and_recheck_keep_original_capture_and_exceptions(setup_report, monkeypatch, topic):
    fixture = (unfamiliar_long() if topic == "plain_long" else
               unfamiliar(names=("River Museum", "North Gallery"), reverse=True) if topic == "exchanged" else unfamiliar())
    fixture, state, record, accepted = setup_report.make(fixture_data=fixture)
    snapshot = SimpleNamespace(values=state, next=(), config={"configurable": {"checkpoint_id": "checkpoint"}},
                               metadata={"run_id": accepted["run_id"]})
    boundary = submission_api.report_review_boundary(record, accepted, snapshot, [{"status": "completed"}], report_policy_version=2)
    assert boundary and boundary["reason"] == "revise_report" and boundary["report_sha256"] == sha(fixture["report"])
    parent, attempt = setup_report.command(record, state)
    revised = fixture["report"] + "\n\nThe requested exception remains explicitly limited."
    model = CountedModel(revised)
    result = run_action(setup_report, state, parent, attempt, model, monkeypatch)
    assert model.calls == ["write", "review"]
    writer_input = model.inputs[0][-1].content
    assert fixture["report"] in writer_input
    material = json.loads(writer_input.split("\n\n同版材料：\n", 1)[1])
    review_input = json.loads(model.inputs[1][-1].content)
    assert review_input["report"] == revised
    assert material["source_text_characters"] <= 48000
    assert sum(len(row["text"]) for row in review_input["same_version_material"]) <= 48000
    if topic == "plain_long":
        for condition in fixture["conditions"]:
            assert condition in "\n".join(row["text"] for row in material["sources"])
            assert condition in "\n".join(row["text"] for row in review_input["same_version_material"])
    else:
        current = fixture["writer_ranges"][0]
        assert material["source_refs"]["1"]["body_sha256"] == current["body_sha256"]
        assert review_input["source_refs"]["1"]["body_sha256"] == current["body_sha256"]
        assert "Reservation is required only on weekends." in "\n".join(row["text"] for row in material["sources"])
    visible = public_versions(result, state["active_research_id"])
    assert {row["text"] for row in visible["report_versions"]} == {fixture["report"], revised}
    assert visible["report_selection"]["preferred_report_sha256"] == sha(revised)
    assert "source_versions" not in json.dumps(visible)
    usage = receipt_usage(setup_report.journal, "thread", state["active_research_id"], attempt["run_id"])
    assert usage["run_totals"]["model_requests"] == 2 and usage["run_totals"]["search_requests"] == 0


def test_known_failed_review_gets_new_attempt_while_duplicate_reads_use_its_receipt(setup_report, monkeypatch):
    fixture, state, record, _ = setup_report.make()
    state["report_reviews"][-1].update(status="unavailable", error_type="ReportReviewRequestError")
    state["report_reviews"][-1].pop("light_issues", None)
    parent, attempt = setup_report.command(record, state, "retry_report_review")
    model = CountedModel(fixture["report"])
    first = run_action(setup_report, state, parent, attempt, model, monkeypatch)
    assert model.calls == ["review"]
    assert first["report_reviews"][-1]["report_review_summary"]["status"] == "completed"
    run_action(setup_report, state, parent, attempt, model, monkeypatch)
    assert model.calls == ["review"]
    assert state["effective_config"] == record["configuration"]


@pytest.mark.parametrize("failure", ["capacity", "feedback"])
def test_unfit_complete_input_keeps_manuscript_without_sending(setup_report, monkeypatch, failure):
    fixture, state, record, _ = setup_report.make()
    if failure == "feedback":
        state["report_reviews"][-1]["light_issues"][0]["problem"] = fixture["pages"][2]["text"] * 6
        # A strict legacy opinion may exceed modern public display bounds.
        state["report_reviews"][-1].pop("review_strategy")
        state["report_reviews"][-1]["issues"] = [fixture["pages"][2]["text"] * 6]
    parent, attempt = setup_report.command(record, state)
    model = CountedModel(fixture["report"] + "\nChanged.", capacity=10 if failure == "capacity" else None)
    result = run_action(setup_report, state, parent, attempt, model, monkeypatch)
    assert model.calls == []
    assert len(result["report_versions"]) == 1
    assert result["report_selection"]["stop_reason"] == "revision_context_unavailable"


@pytest.mark.parametrize("name,policy", [("H3", None), ("H4", 2)])
def test_reader_capability_uses_real_parent_validation_without_changing_original_configuration(setup_report, name, policy):
    fixture, state, record, parent = setup_report.make(name, policy)
    snapshot = SimpleNamespace(values=state, next=(), config={"configurable": {"checkpoint_id": "checkpoint"}},
                               metadata={"run_id": parent["run_id"]})
    before = deepcopy(state)
    modern = submission_api.report_review_boundary(record, parent, snapshot, [{"status": "completed"}], report_policy_version=2)
    assert modern and modern["reason"] == "revise_report" and modern["report_policy_version"] == 2
    assert modern["report_sha256"] == sha(fixture["report"])
    assert state == before and setup_report.journal.get("thread", "turn")["configuration"] == record["configuration"]
    if policy == 2:
        assert submission_api.report_review_boundary(record, parent, snapshot, [{"status": "completed"}]) is None
    for field, value in (("effective_config", {"corrupt": True}), ("active_research_id", "other")):
        damaged = SimpleNamespace(**{**snapshot.__dict__, "values": {**state, field: value}})
        assert submission_api.report_review_boundary(record, parent, damaged, [{"status": "completed"}], report_policy_version=2) is None
    assert submission_api.report_review_boundary(record, parent, snapshot, [{"status": "receipt_unknown"}], report_policy_version=2) is None


def test_legacy_light_issues_alone_keep_the_real_modern_revision_boundary(setup_report):
    fixture, state, record, parent = setup_report.make("H4", None)
    review = state["report_reviews"][-1]
    for key in ("warnings", "suggestions", "issues", "revision_advice", "passed"):
        review.pop(key, None)
    state["report_versions"][0]["review"] = deepcopy(review)
    state["report_versions"][0]["review_history"] = [deepcopy(review)]
    snapshot = SimpleNamespace(values=state, next=(), config={"configurable": {"checkpoint_id": "checkpoint"}},
                               metadata={"run_id": parent["run_id"]})
    result = submission_api.report_review_boundary(record, parent, snapshot, [{"status": "completed"}], report_policy_version=2)
    assert result and result["reason"] == "revise_report" and result["report_sha256"] == sha(fixture["report"])
    public = public_versions(state, state["active_research_id"])["report_versions"][0]
    assert len(public["review"]["light_issues"]) == 4 and "report_review_summary" not in public["review"]


@pytest.mark.parametrize("operation,kind", [("report_generation", "model"), ("report_review", "light_review")])
def test_unsettled_physical_request_cannot_authorize_a_new_report_command(setup_report, operation, kind):
    _, state, record, _ = setup_report.make()
    _, attempt = setup_report.command(record, state)
    record = setup_report.journal.get("thread", "turn")
    snapshot = SimpleNamespace(values=state, next=(), config={"configurable": {"checkpoint_id": "checkpoint"}},
                               metadata={"run_id": attempt["run_id"]})
    with usage_scope(state, "final_report_generation", journal=setup_report.journal, thread_id="thread", run_id=attempt["run_id"], managed=True) as current:
        request = current.ledger.start_attempt(current, operation, "same-physical-step", kind, "model-revision")
        current.ledger.meter_attempt(current, request)
        current.ledger.mark_attempt_sent(current, request)
        assert submission_api.report_review_boundary(record, attempt, snapshot, [{"status": "completed"}], report_policy_version=2) is None
        # A definitive failure receipt permits a later explicit attempt. An
        # unknown send alone never supplies that receipt or new authorization.
        current.ledger.finish_attempt(current, request, outcome="failed", reason="known_http_failure")
        boundary = submission_api.report_review_boundary(record, attempt, snapshot, [{"status": "completed"}], report_policy_version=2)
        assert boundary and boundary["reason"] == "revise_report"


@pytest.mark.parametrize("damage", ["source_version", "source_missing", "source_binding", "reference_binding", "authorization", "report_body"])
def test_modern_action_rejects_changed_capture_or_authorization_without_losing_readable_body(setup_report, damage):
    fixture, state, record, parent = setup_report.make("H3", None)
    if damage == "source_version":
        source = state["source_evidence"][5]
        source["text"] = source["text"][:-1] + "z"
        source["text_sha256"] = source["body_sha256"] = sha(source["text"])
    elif damage == "source_missing":
        state["source_evidence"].pop(5)
    elif damage == "source_binding":
        state["report_versions"][0]["source_versions"] = [{"url": fixture["pages"][5]["url"], "body_sha256": "bad"}]
    elif damage == "reference_binding":
        state["report_versions"][0]["source_refs"] = {"1": {"url": fixture["pages"][0]["url"], "body_sha256": "bad"}}
    elif damage == "authorization":
        record["payload"]["text"] = "Changed accepted question"
    else:
        state["report_versions"][0]["text"] = "Unrelated replaced manuscript"
    snapshot = SimpleNamespace(values=state, next=(), config={"configurable": {"checkpoint_id": "checkpoint"}},
                               metadata={"run_id": parent["run_id"]})
    assert submission_api.report_review_boundary(record, parent, snapshot, [{"status": "completed"}], report_policy_version=2) is None
    if damage != "report_body":
        assert public_versions(state, state["active_research_id"])["report_versions"][0]["text"] == fixture["report"]
    assert "source_versions" not in json.dumps(public_versions(state, state["active_research_id"]))


def test_delivery_is_committed_before_review_and_survives_event_expiry(setup_report, monkeypatch):
    fixture, state, record, parent = setup_report.make()
    state.update(report_versions=[], report_selection={}, report_reviews=[], research_phase="writing", research_status="running")
    model = CountedModel(fixture["report"])
    entered, release = None, None

    async def check():
        nonlocal entered, release
        entered, release = asyncio.Event(), asyncio.Event()
        invoke = model.ainvoke
        async def delayed(messages):
            if messages[0].content.startswith("对完整报告"):
                entered.set()
                await release.wait()
            return await invoke(messages)
        monkeypatch.setattr(model, "ainvoke", delayed)
        monkeypatch.setattr(full, "selected_model", lambda *_: model)
        task = asyncio.create_task(full.final_report_generation(state))
        await asyncio.wait_for(entered.wait(), 10)
        assert not task.done()
        saved = setup_report.journal.report_delivery(record)
        assert saved["report_versions"][0]["text"] == fixture["report"]
        assert saved["report_versions"][0]["report_review_summary"]["status"] == "running"
        references = report_version_state(saved)
        monkeypatch.setattr(report_streaming, "load_report_candidate", lambda *_: None)
        assert public_versions(references, state["active_research_id"])["report_versions"][0]["text"] == fixture["report"]
        release.set()
        result = await task
        assert result["report_reviews"][-1]["report_review_summary"]["status"] == "completed"
        assert not result["final_report"]
    asyncio.run(check())
    assert model.calls == ["write", "review"]


@pytest.mark.parametrize("profile", ["quick", "standard", "deep"])
@pytest.mark.parametrize("outcome", ["complete", "writer_timeout", "incomplete", "review_unavailable"])
def test_explicit_revision_caps_actual_sdk_transports_in_each_original_budget(setup_report, monkeypatch, profile, outcome):
    """Exercise the stream writer and buffered reviewer at actual fake HTTP ends."""
    fixture, state, record, _ = setup_report.make(profile=profile)
    parent, attempt = setup_report.command(record, state)
    revised = fixture["report"].replace("图形化 diff 应", "图形化 diff 的适用条件应", 1)
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append({"stream": body.get("stream", False), "retry": request.headers.get("x-stainless-retry-count", "0")})
        if len(calls) == 1:
            assert body["stream"] is True
            if outcome == "writer_timeout":
                raise httpx.ReadTimeout("Controlled writer timeout", request=request)
            frames = [
                {"choices": [{"index": 0, "delta": {"role": "assistant", "content": revised}, "finish_reason": None}]},
                {"choices": [{"index": 0, "delta": {}, "finish_reason": "length" if outcome == "incomplete" else "stop"}]},
                {"choices": [], "usage": {"prompt_tokens": 1000, "completion_tokens": 200, "total_tokens": 1200}},
            ]
            for frame in frames:
                frame.update(id="offline-writing", object="chat.completion.chunk", model="fixture", created=1)
            return httpx.Response(200, headers={"Content-Type": "text/event-stream"},
                text="".join("data: " + json.dumps(frame, ensure_ascii=False) + "\n\n" for frame in frames) + "data: [DONE]\n\n")
        assert len(calls) == 2 and not body.get("stream")
        if outcome == "review_unavailable":
            return httpx.Response(503, json={"error": {"message": "Controlled review failure", "type": "server_error"}})
        return httpx.Response(200, json={"id": "offline-review", "object": "chat.completion", "created": 1, "model": "fixture",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": '{"issues":[]}'}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 250, "completion_tokens": 50, "total_tokens": 300}})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        model = ChatOpenAI(model="fixture", api_key="offline-fixture-key", base_url="https://example.invalid/v1",
                           http_async_client=client, max_retries=2).with_retry(stop_after_attempt=3)
        result = run_action(setup_report, state, parent, attempt, model, monkeypatch)
    finally:
        asyncio.run(client.aclose())
    assert len(calls) == (2 if outcome in {"complete", "review_unavailable"} else 1)
    assert all(call["retry"] == "0" for call in calls)
    usage = receipt_usage(setup_report.journal, "thread", state["active_research_id"], attempt["run_id"])
    assert usage["run_totals"]["model_requests"] == len(calls) and usage["run_totals"]["retries"] == 0
    assert usage["run_totals"]["search_requests"] == 0
    assert state["effective_config"] == record["configuration"] and state["effective_config"]["research_budget"]["profile"] == profile
    if outcome == "complete":
        assert result["report_selection"]["preferred_report_sha256"] == sha(revised)
        assert usage["run_totals"]["total_tokens"] == 1500
    else:
        assert result["report_selection"]["preferred_report_sha256"] == sha(fixture["report"])
        assert len(result["report_versions"]) == (2 if outcome == "review_unavailable" else 1)
