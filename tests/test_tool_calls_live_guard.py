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


def test_c24_read_only_export_recovers_original_identity_without_browser_receipt(comparison_enabled, monkeypatch):
    from scripts import export_tool_calls_acceptance as export
    config, directory = comparison_enabled
    journal = SubmissionJournal(directory / "submissions.sqlite3")
    accepted = comparison_start(journal, config)
    import sqlite3
    original = sqlite3.connect
    def read_only(target, **kwargs):
        assert target == (directory / "submissions.sqlite3").as_uri() + "?mode=ro" and kwargs == {"uri": True}
        db = original(directory / "submissions.sqlite3")
        db.execute("PRAGMA query_only=ON")
        return db
    monkeypatch.setattr(export, "sqlite3", SimpleNamespace(connect=read_only, Row=sqlite3.Row))
    receipt = export.scene_receipt(directory, {"posts": [{"action": "start"}]})
    assert receipt["thread_id"] == accepted["thread_id"] and receipt["research_id"] == accepted["research_id"]
    assert receipt["run_id"] == accepted["attempts"][-1]["run_id"]
    assert receipt["status"] == "stored_identity_only"
    with pytest.raises(ValueError, match="identities differ"):
        export.scene_receipt(directory, {"latestReceipt": {"thread_id": "foreign", "research_id": "foreign"}})
    with journal.connection() as db:
        assert db.execute("SELECT COUNT(*) FROM submissions").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM research_usage_attempts").fetchone()[0] == 0


def test_c23_physical_review_retries_require_one_logical_operation_and_all_persisted_hashes():
    from scripts.export_tool_calls_acceptance import review_chronology
    versions = [{"complete": True, "report_sha256": "same"}]
    finished = [{"report_sha256": "same", "at": "2026-12-30T00:00:00+00:00"}]
    reviews = [{"id": "first", "operation_id": "one", "dispatched_at": 1798675201},
               {"id": "retry", "operation_id": "one", "dispatched_at": 1798675202}]
    audit = [{"request_id": row["id"], "persisted_report_hashes": ["same"]} for row in reviews]
    assert review_chronology(finished, reviews, versions, audit) == {
        "logical_reviews": 1, "finished_before_dispatch": True, "persisted_before_dispatch": True}
    assert not review_chronology(finished, reviews, versions, audit[:1])["persisted_before_dispatch"]
    reviews[1]["operation_id"] = "second"
    assert review_chronology(finished, reviews, versions, audit)["logical_reviews"] == 2
    assert review_chronology(finished, reviews, versions, audit)["finished_before_dispatch"] is None


def test_c25_readonly_export_uses_actual_report_event_sha256_and_keeps_missing_time_unknown(tmp_path, monkeypatch):
    from datetime import datetime, UTC
    import hashlib
    import sqlite3
    from scripts import export_tool_calls_acceptance as export
    from deep_research.event_journal import EventIdentity, EventJournal
    from deep_research.report_streaming import ReportRecorder
    path = tmp_path / "reports.sqlite3"
    journal = EventJournal(path)
    identity = EventIdentity("thread", "run", "research", "turn")
    recorder = ReportRecorder(identity, "attempt", lambda _: None, journal=journal)
    recorder.sequence = journal.begin(identity)
    text = "# Complete report\n\nPublic saved body."
    digest = hashlib.sha256(text.encode()).hexdigest()
    recorder.start()
    recorder.delta(text)
    recorder.emit("finished", sha256=digest)
    recorder.close()
    original = sqlite3.connect
    def read_only(target, **kwargs):
        assert target == path.as_uri() + "?mode=ro" and kwargs == {"uri": True}
        db = original(path)
        db.execute("PRAGMA query_only=ON")
        return db
    monkeypatch.setattr(export, "sqlite3", SimpleNamespace(connect=read_only, Row=sqlite3.Row))
    events = export.read_report_events(tmp_path, "thread", "research")
    finished = [row for row in events if row["kind"] == "finished"]
    assert len(finished) == 1 and finished[0]["report_sha256"] == digest
    review = [{"id": "review", "operation_id": "logical-review", "dispatched_at": datetime.now(UTC).timestamp()}]
    versions = [{"complete": True, "report_sha256": digest}]
    audit = [{"request_id": "review", "persisted_report_hashes": [digest]}]
    assert export.review_chronology(finished, review, versions, audit)["finished_before_dispatch"] is True
    assert export.read_report_events(tmp_path, "thread", "foreign-research") == []
    assert export.read_report_events(tmp_path / "absent", "thread", "research") == []
    assert export.review_chronology([], review, versions, audit)["finished_before_dispatch"] is None


def test_c25_actual_worker_input_and_question_identity_are_required_in_readonly_trace():
    from scripts.export_tool_calls_acceptance import task_execution_trace
    tasks = [{"id": "task", "topic": "original objective", "plan": {"version": 2, "objective": "original objective",
        "question_ids": ["selected"], "delegation": {"object_ids": ["left"]}, "context_object_ids": ["right"]}}]
    audit = [{"request_id": "model", "task_id": "task", "kind": "model", "phase": "investigation", "at": 1,
              "user_input_texts": ["original objective"]},
             {"request_id": "query", "task_id": "task", "kind": "search", "phase": "search", "query": "actual query"}]
    result = task_execution_trace(tasks, audit, ["selected"])[0]
    assert result["plan_input_matches"] and result["questions_authorized"] and len(result["queries"]) == 1
    audit[0]["user_input_texts"] = ["different objective"]
    assert not task_execution_trace(tasks, audit, ["selected"])[0]["plan_input_matches"]
    assert not task_execution_trace(tasks, audit, ["cancelled"])[0]["questions_authorized"]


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


@pytest.fixture
def comparison_enabled(tmp_path, enabled, monkeypatch):
    from deep_research import comparison_live_scene as scene
    monkeypatch.setenv("ATLAS_DEEPSEEK_TOOL_CALLS_LIVE", "0")
    monkeypatch.setenv("ATLAS_DEEPSEEK_COMPARISON_LIVE", "1")
    monkeypatch.setattr(scene, "workspace_root", lambda: tmp_path)
    directory, _ = scene.paths()
    directory.mkdir(parents=True)
    monkeypatch.setenv("ATLAS_TOOL_CALLS_LIVE_EVIDENCE_DIR", str(directory))
    lease = scene.prepare_scene(directory, live._LOADED_BUILD, live.scene_activity)
    try:
        yield deepcopy(enabled), directory
    finally:
        lease.close()


def comparison_start(journal, config):
    return journal.reserve("thread", "proposal", {"research_id": "single", "text": live.COMPARISON_PROMPT,
        "scope": {"version": 1, "action": "start"}, "report_policy_version": 2, "selection": config["selection"]}, config)


def test_c24_fixed_qualification_cannot_reset_by_directory_process_or_database(comparison_enabled):
    from deep_research import comparison_live_scene as scene
    config, directory = comparison_enabled
    with pytest.raises(ConfigurationError, match="fixed_scene"):
        scene.prepare_scene(directory.parent / "another-output", live._LOADED_BUILD, lambda _: {})
    with pytest.raises(ConfigurationError, match="in_use"):
        scene.prepare_scene(directory, live._LOADED_BUILD, lambda _: {})
    journal = SubmissionJournal(directory / "submissions.sqlite3")
    comparison_start(journal, config)
    assert scene.public_license()["consumed"] is True
    # A different database still shares the same workspace qualification.
    second = SubmissionJournal(directory / "different.sqlite3")
    with pytest.raises(ConfigurationError, match="second_proposal"):
        comparison_start(second, config)
    with second.connection() as db:
        assert db.execute("SELECT count(*) FROM submissions").fetchone()[0] == 0


@pytest.mark.parametrize("mistake", ["old_question", "old_switch", "wrong_build", "custom", "empty", "missing_configuration"])
def test_c24_comparison_misconfiguration_has_zero_submissions_and_transfers(comparison_enabled, monkeypatch, mistake):
    from deep_research import comparison_live_scene as scene
    config, directory = comparison_enabled
    journal = SubmissionJournal(directory / "submissions.sqlite3")
    payload = {"research_id": "single", "text": live.COMPARISON_PROMPT,
        "scope": {"version": 1, "action": "start"}, "report_policy_version": 2, "selection": config["selection"]}
    if mistake == "old_question":
        payload["text"] = live.PROMPT
    elif mistake == "old_switch":
        monkeypatch.setenv("ATLAS_DEEPSEEK_TOOL_CALLS_LIVE", "1")
    elif mistake == "wrong_build":
        monkeypatch.setattr(live, "_LOADED_BUILD", "wrong-build")
    elif mistake in {"custom", "empty"}:
        payload.update(text="确认并开始研究", scope={"version": 1, "action": "confirm", "base_turn_id": "proposal", "selection": {
            "objects": {}, "direction_ids": [] if mistake == "empty" else ["q"], "custom_directions": ["help"] if mistake == "custom" else []}})
    else:
        config.pop("configuration_version")
    with pytest.raises(ConfigurationError):
        journal.reserve("thread", "proposal", payload, config)
    with journal.connection() as db:
        assert db.execute("SELECT count(*) FROM submissions").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM research_usage_attempts").fetchone()[0] == 0
    assert scene.read_license()["state"] == "preflight"


def test_c24_async_search_uses_final_http_boundary_and_never_records_credentials(comparison_enabled, monkeypatch):
    import asyncio
    import httpx
    from tavily import AsyncTavilyClient
    from deep_research import run_configuration, scoping_reads
    from deep_research.usage_accounting import usage_scope, receipt_usage
    config, directory = comparison_enabled
    journal = SubmissionJournal(directory / "submissions.sqlite3")
    record = comparison_start(journal, config)
    wire = []
    def response(request):
        wire.append(request.url.path)
        return httpx.Response(200, json={"results": []})
    client = AsyncTavilyClient(api_key="private-fixture-credential", api_base_url="https://api.tavily.com")
    client._client_creator = lambda: httpx.AsyncClient(transport=httpx.MockTransport(response), base_url="https://api.tavily.com")
    monkeypatch.setattr(scoping_reads, "selected_tavily_client", lambda *_args, **_kwargs: client)
    monkeypatch.setattr(run_configuration, "archive", live.archive)
    token = run_configuration._active.set(config)
    run = record["attempts"][-1]["run_id"]
    try:
        with usage_scope({"research_id": "single", "turn_id": "proposal", "effective_config": config},
                         "clarify_with_user", journal=journal, thread_id="thread", run_id=run):
            assert asyncio.run(scoping_reads.search_once("Claude Code Orca coding", 5)) == []
        audit = [json.loads(line) for line in (directory / "dispatch.jsonl").read_text(encoding="utf-8").splitlines()]
        assert wire == ["/search"] and len(audit) == 1
        assert audit[0]["query"] == "Claude Code Orca coding" and audit[0]["operation"] == "search"
        assert "credential" not in json.dumps(audit)
        assert receipt_usage(journal, "thread", "single", run)["run_totals"]["search_requests"] == 1
    finally:
        run_configuration._active.reset(token)


@pytest.mark.parametrize("endpoint", ["https://other.example.invalid", "http://api.tavily.com", "https://api.tavily.com:444"])
def test_c24_wrong_async_search_endpoint_stops_before_the_transport(comparison_enabled, monkeypatch, endpoint):
    import asyncio
    import httpx
    from tavily import AsyncTavilyClient
    from deep_research import run_configuration, scoping_reads
    from deep_research.usage_accounting import usage_scope
    config, directory = comparison_enabled
    journal = SubmissionJournal(directory / "submissions.sqlite3")
    record = comparison_start(journal, config)
    wire = []
    client = AsyncTavilyClient(api_key="private-fixture-key", api_base_url=endpoint)
    client._client_creator = lambda: httpx.AsyncClient(transport=httpx.MockTransport(
        lambda request: wire.append(request.url.path) or httpx.Response(200, json={"results": []})), base_url=endpoint)
    monkeypatch.setattr(scoping_reads, "selected_tavily_client", lambda *_args, **_kwargs: client)
    monkeypatch.setattr(run_configuration, "archive", live.archive)
    token = run_configuration._active.set(config)
    try:
        with usage_scope({"research_id": "single", "turn_id": "proposal", "effective_config": config},
                         "clarify_with_user", journal=journal, thread_id="thread", run_id=record["attempts"][-1]["run_id"]):
            with pytest.raises(ConfigurationError, match="wire_search_mismatch"):
                asyncio.run(scoping_reads.search_once("Claude Code Orca", 5))
        assert wire == [] and not (directory / "dispatch.jsonl").exists()
        with journal.connection() as db:
            assert db.execute("SELECT count(*) FROM research_usage_attempts WHERE known_sent=1").fetchone()[0] == 0
    finally:
        run_configuration._active.reset(token)


def test_c24_restart_cannot_recreate_consumed_qualification(tmp_path, enabled, monkeypatch):
    from deep_research import comparison_live_scene as scene
    monkeypatch.setenv("ATLAS_DEEPSEEK_TOOL_CALLS_LIVE", "0")
    monkeypatch.setenv("ATLAS_DEEPSEEK_COMPARISON_LIVE", "1")
    monkeypatch.setattr(scene, "workspace_root", lambda: tmp_path)
    directory, _ = scene.paths()
    directory.mkdir(parents=True)
    monkeypatch.setenv("ATLAS_TOOL_CALLS_LIVE_EVIDENCE_DIR", str(directory))
    lease = scene.prepare_scene(directory, live._LOADED_BUILD, lambda _: {})
    try:
        comparison_start(SubmissionJournal(directory / "submissions.sqlite3"), enabled)
    finally:
        lease.close()
    with pytest.raises(ConfigurationError, match="consumed_read_only"):
        scene.prepare_scene(directory, live._LOADED_BUILD, lambda _: {})
    assert scene.read_license()["state"] == "proposal_submitted"


def test_c24_unmetered_and_duplicate_http_sends_are_blocked_at_the_final_boundary(comparison_enabled, monkeypatch):
    import httpx
    from deep_research import run_configuration
    from deep_research.usage_accounting import usage_scope, request_attempt, _http_dispatch
    config, directory = comparison_enabled
    journal = SubmissionJournal(directory / "submissions.sqlite3")
    record = comparison_start(journal, config)
    body = {"model": live.MODEL, "reasoning": {"effort": "medium"}, "input": "public synthetic input"}
    request = httpx.Request("POST", "https://provider.example.invalid/v1/responses", json=body)
    with pytest.raises(ConfigurationError, match="unmetered_dispatch"):
        _http_dispatch(request)
    token = run_configuration._active.set(config)
    model = SimpleNamespace(model_name=live.MODEL, use_responses_api=True, reasoning_effort=live.EFFORT)
    sent = []
    try:
        with httpx.Client(event_hooks={"request": [_http_dispatch]}, transport=httpx.MockTransport(
                lambda request: sent.append(request.url.path) or httpx.Response(200, json={}))) as client:
            with usage_scope({"research_id": "single", "turn_id": "proposal", "effective_config": config},
                             "clarify_with_user", journal=journal, thread_id="thread", run_id=record["attempts"][-1]["run_id"]):
                with request_attempt(model, "public input"):
                    client.send(request)
                    with pytest.raises(ConfigurationError, match="unmetered_retry"):
                        client.send(request)
        assert sent == ["/v1/responses"]
        assert len((directory / "dispatch.jsonl").read_text().splitlines()) == 1
        with journal.connection() as db:
            assert db.execute("SELECT count(*) FROM research_usage_attempts WHERE known_sent=1").fetchone()[0] == 1
    finally:
        run_configuration._active.reset(token)


def test_c23_c24_light_review_in_writing_has_one_wire_audit_and_persisted_hash(comparison_enabled, monkeypatch):
    import httpx
    from langchain_openai import ChatOpenAI
    from deep_research import run_configuration
    from deep_research.usage_accounting import usage_scope, operation_scope, request_attempt, receipt_usage
    config, directory = comparison_enabled
    journal = SubmissionJournal(directory / "submissions.sqlite3")
    comparison_start(journal, config)
    record = journal.reserve("thread", "confirm", {"research_id": "single", "text": "确认并开始研究", "report_policy_version": 2,
        "selection": config["selection"], "scope": {"version": 1, "action": "confirm", "base_turn_id": "proposal", "selection": {
            "objects": {}, "direction_ids": ["q"], "custom_directions": []}}}, config)
    with journal.connection() as db:
        from deep_research.submission_journal import digest
        db.execute("INSERT INTO report_delivery_states VALUES(?,?,?,?,?)", (
            "thread", "confirm", record["payload_hash"], digest(config), json.dumps({"report_versions": [{
            "complete": True, "research_id": "single", "report_sha256": "a" * 64}]})))
    sent = []
    def response(request):
        sent.append(request.url.path)
        return httpx.Response(200, json={"id": "response", "object": "response", "created_at": 1, "status": "completed", "model": live.MODEL,
            "output": [{"type": "message", "id": "message", "role": "assistant", "status": "completed", "content": [{
                "type": "output_text", "text": "Synthetic review", "annotations": []}]}],
            "usage": {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150}})
    monkeypatch.setattr(run_configuration, "archive", live.archive)
    token = run_configuration._active.set(config)
    run = record["attempts"][-1]["run_id"]
    try:
        with httpx.Client(transport=httpx.MockTransport(response)) as client:
            model = ChatOpenAI(model=live.MODEL, reasoning_effort="medium", use_responses_api=True, max_retries=0,
                               api_key="private-fixture-key", base_url="https://provider.example.invalid/v1", http_client=client)
            with usage_scope({"research_id": "single", "turn_id": "confirm", "effective_config": config},
                             "final_report_generation", journal=journal, thread_id="thread", run_id=run):
                with operation_scope("report_review", "same-report"):
                    with request_attempt(model, [HumanMessage(content="Review public synthetic report")]) as attempt:
                        attempt.observe(model.invoke([HumanMessage(content="Review public synthetic report")]))
        rows = [json.loads(line) for line in (directory / "dispatch.jsonl").read_text(encoding="utf-8").splitlines()]
        assert sent == ["/v1/responses"] and len(rows) == 1
        assert rows[0]["phase"] == "writing" and rows[0]["operation"] == "report_review"
        assert rows[0]["persisted_report_hashes"] == ["a" * 64]
        totals = receipt_usage(journal, "thread", "single", run)
        assert totals["run_totals"]["model_requests"] == 1 and totals["run_totals"]["total_tokens"] == 150
        assert totals["costs"]["run"]["unknown_requests"] == 1
    finally:
        run_configuration._active.reset(token)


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
