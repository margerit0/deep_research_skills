"""C16: no external probes, default fallback or second paid study."""

from copy import deepcopy
import json
from types import SimpleNamespace

import pytest


def test_c20_scene_activity_detects_accepted_work_even_when_dispatch_is_empty(tmp_path, monkeypatch):
    import sqlite3
    original = sqlite3.connect
    def read_only(target, **kwargs):
        assert target == (tmp_path / "submissions.sqlite3").as_uri() + "?mode=ro" and kwargs == {"uri": True}
        db = original(tmp_path / "submissions.sqlite3")
        db.execute("PRAGMA query_only=ON")
        return db
    journal = SubmissionJournal(tmp_path / "submissions.sqlite3")
    journal.reserve("thread", "proposal", {"research_id": "synthetic", "text": "public synthetic study"})
    # The offline audit deliberately rejects SQLite URI spellings. Adapt this
    # one local read while preserving read-only SQL and its exact target.
    monkeypatch.setattr(live, "sqlite3", SimpleNamespace(connect=read_only))
    (tmp_path / "dispatch.jsonl").write_text("", encoding="utf-8")
    assert live.scene_activity(tmp_path)["submissions"] == 1
    (tmp_path / "browser-acceptance.json").write_text(json.dumps({"posts": [{"action": "start"}]}), encoding="utf-8")
    assert live.scene_activity(tmp_path)["browser_posts"] == 1


def test_c20_audit_checks_counts_and_full_identity_instead_of_id_sets():
    from scripts.export_tool_calls_acceptance import reconcile_audit
    attempt = {"id": "one", "known_sent": 1, "thread_id": "thread", "research_id": "research", "turn_id": "turn",
               "run_id": "run", "node_id": "supervisor", "task_id": None, "phase": "supervisor",
               "kind": "model", "model_revision": "model-revision", "provider": "openai-responses"}
    wire = {**attempt, "request_id": "one"}
    assert reconcile_audit([attempt], [wire])["matches"]
    assert reconcile_audit([attempt], [wire, wire])["duplicates"] == {"one": 2}
    assert reconcile_audit([attempt], [])["missing"] == ["one"]
    changed = {**wire, "turn_id": "foreign-turn"}
    assert reconcile_audit([attempt], [changed])["identity_mismatches"][0]["fields"] == ["turn_id"]


def test_c20_shared_build_manifest_covers_the_execution_architecture():
    from pathlib import Path
    manifest = json.loads((Path(live.__file__).parent / "tool_calls_live_build.json").read_text(encoding="utf-8"))
    assert {"src/deep_research/scoping_service.py", "src/deep_research/research_questions.py",
            "src/deep_research/research_plan.py", "src/deep_research/research_worker_queue.py",
            "src/deep_research/research_coverage.py", "src/deep_research/scoping_reads.py",
            "src/deep_research/tavily_transport.py"} <= set(manifest["files"])
    assert len(manifest["files"]) == len(set(manifest["files"])) and len(live.build_fingerprint()) == 64


@pytest.mark.parametrize("phase", ["investigation", "writing"])
def test_c20_actual_researcher_input_is_retained_without_other_message_roles(tmp_path, enabled, monkeypatch, phase):
    import httpx
    monkeypatch.setenv("ATLAS_TOOL_CALLS_LIVE_EVIDENCE_DIR", str(tmp_path))
    scope = SimpleNamespace(phase=phase, node_id="researcher", task_id="admitted-task",
        thread_id="thread", research_id="research", turn_id="turn", run_id="run")
    observation = SimpleNamespace(scope=scope, kind="model", id="actual-request",
        revision="target-revision", provider=live.PROTOCOL)
    body = {"model": live.MODEL, "reasoning": {"effort": live.EFFORT}, "input": [
        {"role": "developer", "content": [{"type": "input_text", "text": "private system material"}]},
        {"role": "user", "content": [{"type": "input_text", "text": "Original admitted evidence objective"}]},
        {"role": "assistant", "content": [{"type": "output_text", "text": "private reasoning material"}]},
        {"type": "function_call_output", "call_id": "search", "output": "private tool material"},
    ]}
    request = httpx.Request("POST", "https://provider.example.invalid/v1/responses", json=body)
    live.audit_dispatch(observation, request)
    retained = (tmp_path / "dispatch.jsonl").read_text(encoding="utf-8")
    record = json.loads(retained)
    assert record["request_id"] == "actual-request" and record["task_id"] == "admitted-task"
    if phase == "investigation":
        assert record["user_input_texts"] == ["Original admitted evidence objective"]
        assert len(record["user_input_sha256"]) == 64
    else:
        assert "user_input_texts" not in record
    assert "private" not in retained

from langchain_core.messages import HumanMessage

from deep_research import tool_calls_live as live
from deep_research.research_budget import profile_snapshot
from deep_research.run_configuration import ConfigurationError, ROLES
from deep_research.submission_journal import SubmissionJournal


def configuration():
    return {"configuration_version": 1, "report_policy_version": 2,
            "selection": {"version": 1, "models": {role: "target-revision" for role in ROLES},
                          "skills": {"mode": "auto", "allowed": []},
                          "research_budget_profile": "standard", "tavily_provider": "official"},
            "research_budget": profile_snapshot("standard"), "tavily_config_id": "official-revision",
            "models": [{"role": role, "model": live.MODEL, "provider": live.PROTOCOL, "config_id": "target-revision"}
                       for role in ROLES]}


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setenv("ATLAS_LIVE", "1")
    monkeypatch.setenv("ATLAS_DEEPSEEK_TOOL_CALLS_LIVE", "1")
    monkeypatch.delenv("ATLAS_OFFLINE_ENABLED", raising=False)
    definitions = {"target-revision": {"kind": "model", "model": live.MODEL,
        "provider": live.PROTOCOL, "reasoning_effort": live.EFFORT},
        "wrong-revision": {"kind": "model", "model": "wrong", "provider": live.PROTOCOL, "reasoning_effort": live.EFFORT},
        "official-revision": {"kind": "tavily", "provider": "official"}}
    monkeypatch.setattr(live, "archive", lambda identity: definitions[identity])
    return configuration()


@pytest.mark.parametrize("mistake", ["not_enabled", "fixture", "offline", "missing_selection", "wrong_role", "wrong_effective", "wrong_budget", "wrong_tavily"])
def test_c16_backend_rejects_wrong_mode_or_selection_before_acceptance(tmp_path, monkeypatch, enabled, mistake):
    config = deepcopy(enabled)
    if mistake == "not_enabled":
        monkeypatch.delenv("ATLAS_LIVE")
    elif mistake == "fixture":
        monkeypatch.setenv("ATLAS_API_FIXTURE", "1")
    elif mistake == "offline":
        monkeypatch.setenv("ATLAS_OFFLINE_ENABLED", "1")
    elif mistake == "missing_selection":
        config.pop("selection")
    elif mistake == "wrong_role":
        config["selection"]["models"]["RESEARCHER"] = "wrong-revision"
    elif mistake == "wrong_effective":
        config["models"][0]["config_id"] = "wrong-revision"
    elif mistake == "wrong_budget":
        config["selection"]["research_budget_profile"] = "quick"
    else:
        config["selection"]["tavily_provider"] = "ivanli"
    journal = SubmissionJournal(tmp_path / "guard.sqlite3")
    with pytest.raises(ConfigurationError):
        journal.reserve("thread", "proposal", {"research_id": "single", "text": live.PROMPT, "expected_turn_id": None,
            "scope": {"version": 1, "action": "start"}, "report_policy_version": 2,
            "selection": config.get("selection")}, config)
    with journal.connection() as db:
        assert db.execute("SELECT count(*) FROM submissions").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM research_usage_attempts").fetchone()[0] == 0


@pytest.mark.parametrize("field,bad", [("model_name", "default-model"), ("use_responses_api", False),
                                      ("reasoning_effort", "high")])
def test_c16_actual_model_mismatch_is_refused_before_any_attempt(tmp_path, enabled, field, bad):
    from deep_research import run_configuration
    from deep_research.usage_accounting import usage_scope
    token = run_configuration._active.set(enabled)
    journal = SubmissionJournal(tmp_path / "actual-model.sqlite3")
    model = SimpleNamespace(model_name=live.MODEL, use_responses_api=True, reasoning_effort=live.EFFORT)
    setattr(model, field, bad)
    try:
        with usage_scope({"research_id": "single", "turn_id": "turn", "effective_config": enabled},
                         "supervisor", journal=journal, thread_id="thread", run_id="run") as scope:
            with pytest.raises(ConfigurationError, match="actual_model_mismatch"):
                live.require_model(model, scope, "model", "target-revision")
        with journal.connection() as db:
            assert db.execute("SELECT count(*) FROM research_usage_attempts").fetchone()[0] == 0
    finally:
        run_configuration._active.reset(token)


def test_c16_async_scoping_search_is_audited_once_without_an_external_probe(tmp_path, enabled, monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock
    from deep_research import run_configuration, scoping_reads
    from deep_research.usage_accounting import receipt_usage, usage_scope
    monkeypatch.setenv("ATLAS_TOOL_CALLS_LIVE_EVIDENCE_DIR", str(tmp_path))
    monkeypatch.setattr(run_configuration, "archive", live.archive)
    client = SimpleNamespace(search=AsyncMock(return_value={"results": []}))
    monkeypatch.setattr(scoping_reads, "AsyncTavilyClient", lambda **kwargs: client)
    monkeypatch.setattr(scoping_reads, "selected_tavily_client", lambda fallback, **kwargs: fallback)
    token = run_configuration._active.set(enabled)
    journal = SubmissionJournal(tmp_path / "async-search.sqlite3")
    try:
        with usage_scope({"research_id": "single", "turn_id": "turn", "effective_config": enabled},
                         "clarify_with_user", journal=journal, thread_id="thread", run_id="run"):
            assert asyncio.run(scoping_reads.search_once("Python GIL", 5)) == []
        client.search.assert_awaited_once()
        audit = [json.loads(line) for line in (tmp_path / "dispatch.jsonl").read_text(encoding="utf-8").splitlines()]
        assert len(audit) == 1 and audit[0]["kind"] == "search" and audit[0]["provider"] == "official"
        assert audit[0]["role"] == "SCOPING" and audit[0]["model_revision"] == "official-revision"
        totals = receipt_usage(journal, "thread", "single", "run")["run_totals"]
        assert totals["search_requests"] == 1 and totals["model_requests"] == 0
    finally:
        run_configuration._active.reset(token)


@pytest.mark.parametrize("entry", ["native", "json_object", "initial_plan"])
def test_c16_supplied_budget_keeps_selected_model_for_schema_and_plan_reads(tmp_path, enabled, monkeypatch, entry):
    import asyncio
    import httpx
    from langchain_core.messages import AIMessage
    from pydantic import BaseModel
    from deep_research import multi_agent_supervisor as supervisor, run_configuration
    from deep_research.agent_tool_calls import validate_tool_calls
    from deep_research.model_config import init_configured_chat_model
    from deep_research.responses_compat import ResponsesClient
    from deep_research.structured_output_fallback import _DecisionBudget, invoke_with_structured_output_fallback
    from deep_research.tool_decision import ToolDecision
    from deep_research.usage_accounting import usage_scope
    from tests.test_model_responses import response

    class Answer(BaseModel):
        answer: str

    topics = ["Verify Alpha runtime conditions", "Verify Beta integration conditions"]
    plan = {"delegations": [{"research_topic": topic} for topic in topics]}
    sent = []

    def handle(request):
        assert request.url.path == "/v1/responses"
        payload = json.loads(request.content)
        assert payload["model"] == live.MODEL and payload["reasoning"] == {"effort": live.EFFORT}
        assert "UNTRUSTED_BAD_PAYLOAD" not in request.content.decode()
        sent.append(payload)
        text = json.dumps(plan if entry == "initial_plan" else {"answer": "verified"})
        body = response(text)
        if not payload.get("stream"):
            return httpx.Response(200, json=body)
        events = [
            {"type": "response.output_item.added", "output_index": 0,
             "item": {**body["output"][0], "content": []}},
            {"type": "response.output_text.delta", "item_id": "msg_fixture", "output_index": 0,
             "content_index": 0, "delta": text, "logprobs": []},
            {"type": "response.output_item.done", "output_index": 0, "item": body["output"][0]},
            {"type": "response.completed", "response": body},
        ]
        stream = "".join("data: " + json.dumps({**event, "sequence_number": index}) + "\n\n"
                         for index, event in enumerate(events))
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=stream)

    monkeypatch.setenv("ATLAS_TOOL_CALLS_LIVE_EVIDENCE_DIR", str(tmp_path))
    monkeypatch.setattr(run_configuration, "archive", live.archive)
    journal = SubmissionJournal(tmp_path / "selected-budget.sqlite3")
    state = {"research_id": "single", "turn_id": "turn", "effective_config": enabled,
             "research_iterations": 0, "research_constraints": {"required_skills": [], "allowed_source_urls": None}}
    messages = [HumanMessage(content="Compare the two public synthetic interfaces within the confirmed scope")]
    token = run_configuration._active.set(enabled)
    try:
        with ResponsesClient(transport=httpx.MockTransport(handle)) as client:
            model = init_configured_chat_model(model=live.MODEL, model_provider=live.PROTOCOL,
                api_key="synthetic-key", base_url="https://responses.invalid/v1", http_client=client,
                max_retries=0, reasoning_effort=live.EFFORT, from_archive=True)
            monkeypatch.setattr(supervisor, "selected_model", lambda *args, **kwargs: model)
            with usage_scope(state, "supervisor", journal=journal, thread_id="thread", run_id="run"):
                if entry == "initial_plan":
                    # Inject a complete bad response; only its authorized JSON
                    # correction uses the real local HTTP and metering path.
                    bad = AIMessage(content="", tool_calls=[{"name": "ConductResearch", "id": "bad-call",
                        "args": {"research_topic": topics[0], "unknown": "UNTRUSTED_BAD_PAYLOAD"}}])
                    batch = validate_tool_calls(bad, supervisor.light_supervisor_tool_definitions)
                    decision = ToolDecision("SUPERVISOR", "supervisor_decision", "supervisor:1", messages)
                    with decision:
                        decision.save_batch(batch)
                        assert decision.claim_correction()
                        result = asyncio.run(supervisor.initial_delegation_fallback(
                            state, decision=decision, messages=messages, batch=batch))
                        assert [call["args"]["research_topic"] for call in result.tool_calls] == topics
                        assert not decision.claim_correction()
                    assert sent[0]["text"]["format"]["type"] == "json_object"
                else:
                    budget = _DecisionBudget(1)
                    result = invoke_with_structured_output_fallback(model, Answer, messages[0].content,
                        strategy=None if entry == "native" else "json_object", _budget=budget)
                    assert result.answer == "verified" and budget.attempts == 1
        assert len(sent) == 1
        audit = [json.loads(line) for line in (tmp_path / "dispatch.jsonl").read_text(encoding="utf-8").splitlines()]
        assert len(audit) == 1 and audit[0]["model_revision"] == "target-revision"
        assert audit[0]["role"] == "SUPERVISOR" and audit[0]["protocol"] == live.PROTOCOL
        with journal.connection() as db:
            attempts = list(db.execute("SELECT * FROM research_usage_attempts"))
            assert len(attempts) == 1 and attempts[0]["known_sent"] == 1
            assert attempts[0]["mode"] == ("correction" if entry == "initial_plan" else "native" if entry == "native" else "fallback")
    finally:
        run_configuration._active.reset(token)


def test_c16_single_study_guard_allows_only_original_proposal_and_confirmation(tmp_path, enabled):
    journal = SubmissionJournal(tmp_path / "one.sqlite3")
    initial = {"research_id": "single", "text": live.PROMPT, "expected_turn_id": None,
               "scope": {"version": 1, "action": "start"}, "report_policy_version": 2, "selection": enabled["selection"]}
    journal.reserve("thread", "proposal", initial, enabled)
    journal.reserve("thread", "proposal", initial, enabled)
    with pytest.raises(ConfigurationError, match="second_study"):
        journal.reserve("another", "proposal", {**initial, "research_id": "second"}, enabled)
    confirm = {**initial, "text": "确认并开始研究", "expected_turn_id": "proposal",
               "scope": {"version": 1, "action": "confirm", "base_turn_id": "proposal"}}
    record = journal.reserve("thread", "confirmed", confirm, enabled)
    with pytest.raises(ConfigurationError, match="second_confirmation"):
        journal.reserve("thread", "again", confirm, enabled)
    with pytest.raises(ValueError, match="recovery_forbidden"):
        journal.reserve_recovery(record, "resume", record["attempts"][0]["run_id"], "cp", "supervisor_subgraph")
    with journal.connection() as db:
        assert db.execute("SELECT count(*) FROM submissions").fetchone()[0] == 2
        assert db.execute("SELECT count(*) FROM research_usage_attempts").fetchone()[0] == 0
