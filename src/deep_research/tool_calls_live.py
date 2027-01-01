"""Explicit, single-study live acceptance guard. Normal servers do not opt in."""

import hashlib
import json
import os
from pathlib import Path
import threading
import time
import sqlite3

from deep_research.run_configuration import ConfigurationError, ROLES, archive

MODEL = "deepseek-v4.1-flash-1017"
PROTOCOL = "openai-responses"
EFFORT = "medium"
PROMPT = ("请比较 Python 3.13 的实验性自由线程 CPython 构建和默认 GIL 构建，面向准备试用的开发者。"
          "分别说明 GIL 状态、C 扩展兼容性、适用限制。只使用 Python 官方文档或 PEP，引用至少两份可核对的官方来源。"
          "中文报告约 800 字，不确定的条件请明确说明。无需做速度排名或成本测算。")
COMPARISON_PROMPT = "对比 Claude Code 和 Orca的区别"
_audit_lock = threading.Lock()


def selected():
    return os.getenv("ATLAS_DEEPSEEK_TOOL_CALLS_LIVE") == "1" or comparison_selected()


def comparison_selected():
    return os.getenv("ATLAS_DEEPSEEK_COMPARISON_LIVE") == "1"


def require_mode():
    if not selected():
        return
    if comparison_selected() and os.getenv("ATLAS_DEEPSEEK_TOOL_CALLS_LIVE") == "1":
        raise ConfigurationError("tool_calls_live_modes_conflict")
    if os.getenv("ATLAS_LIVE") != "1":
        raise ConfigurationError("tool_calls_live_not_enabled")
    if any(value.lower() not in {"", "0", "false"} for key, value in os.environ.items()
           if key in {"ATLAS_SUBMISSION_API", "ATLAS_OFFLINE_ENABLED"} or
           (key.startswith("ATLAS_") and "FIXTURE" in key)):
        raise ConfigurationError("tool_calls_live_fixture_conflict")


def build_fingerprint():
    root = Path(__file__).resolve().parents[2]
    manifest = (Path(__file__).parent / "tool_calls_live_build.json").read_bytes()
    digest = hashlib.sha256(manifest)
    for name in json.loads(manifest)["files"]:
        digest.update(name.encode() + b"\0")
        digest.update((root / name).read_bytes())
    return digest.hexdigest()


def scene_activity(directory):
    directory = Path(directory).resolve()
    result = {"submissions": 0, "sent_attempts": 0, "acceptances": 0, "audit_records": 0, "browser_posts": 0}
    if comparison_selected():
        result["unsettled_attempts"] = 0
    path = directory / "submissions.sqlite3"
    if path.is_file():
        with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for field, table, where in [("submissions", "submissions", ""),
                                         ("sent_attempts", "research_usage_attempts", " WHERE known_sent=1"),
                                         ("acceptances", "tool_calls_live_acceptance", "")]:
                if table in tables:
                    result[field] = db.execute(f"SELECT count(*) FROM {table}{where}").fetchone()[0]
            if comparison_selected() and "research_usage_attempts" in tables:
                result["unsettled_attempts"] = db.execute("SELECT count(*) FROM research_usage_attempts WHERE status IN ('reserved','sent','unknown')").fetchone()[0]
    audit = directory / "dispatch.jsonl"
    if audit.is_file():
        result["audit_records"] = sum(bool(line.strip()) for line in audit.read_text(encoding="utf-8").splitlines())
    browser = directory / "browser-acceptance.json"
    if browser.is_file():
        result["browser_posts"] = len(json.loads(browser.read_text(encoding="utf-8")).get("posts", []))
    return result


def scene_fingerprint(directory):
    return hashlib.sha256(Path(directory).resolve().as_posix().casefold().encode()).hexdigest()


_LOADED_BUILD = build_fingerprint()


def capability():
    if not selected():
        return None
    require_mode()
    directory = os.getenv("ATLAS_TOOL_CALLS_LIVE_EVIDENCE_DIR")
    from deep_research.comparison_live_scene import public_license, require_directory
    if comparison_selected():
        require_directory(directory or "")
    return {"version": 1, "mode": "real", "enabled": True, "graph": "research_agent_full",
            "study": "comparison_directions" if comparison_selected() else "agent_tool_calls",
            **({"authorization": public_license()} if comparison_selected() else {}),
            "model": MODEL, "provider": PROTOCOL, "effort": EFFORT, "build": _LOADED_BUILD,
            "scene": scene_fingerprint(directory) if directory else None,
            "activity": scene_activity(directory) if directory else None}


def require_configuration(configuration):
    if not selected():
        return
    require_mode()
    if (not isinstance(configuration, dict) or configuration.get("configuration_version") != 1
            or configuration.get("report_policy_version") != 2):
        raise ConfigurationError("tool_calls_live_configuration_missing")
    selection = configuration.get("selection", {})
    if comparison_selected() and selection.get("skills") != {"mode": "auto", "allowed": []}:
        raise ConfigurationError("comparison_live_skill_selection_invalid")
    if (selection.get("version") != 1 or set(selection.get("models", {})) != set(ROLES)
            or selection.get("research_budget_profile") != "standard"
            or selection.get("tavily_provider") != "official"
            or configuration.get("research_budget", {}).get("profile") != "standard"):
        raise ConfigurationError("tool_calls_live_selection_invalid")
    if comparison_selected():
        from deep_research.research_budget import profile_snapshot
        expected_budget = profile_snapshot("standard")
        if any(configuration["research_budget"].get(key) != value for key, value in expected_budget.items()):
            raise ConfigurationError("comparison_live_standard_budget_changed")
    for role in ROLES:
        definition = archive(selection["models"][role])
        if (definition.get("kind") != "model" or definition.get("model") != MODEL
                or definition.get("provider") != PROTOCOL or definition.get("reasoning_effort") != EFFORT):
            raise ConfigurationError("tool_calls_live_role_mismatch")
    tavily = archive(configuration.get("tavily_config_id"))
    if tavily.get("kind") != "tavily" or tavily.get("provider") != "official":
        raise ConfigurationError("tool_calls_live_search_mismatch")
    actual = {row["role"]: row for row in configuration.get("models", [])}
    if set(actual) != set(ROLES) or any(actual[role].get("model") != MODEL or actual[role].get("provider") != PROTOCOL
                                       or actual[role].get("config_id") != selection["models"][role]
                                       for role in ROLES):
        raise ConfigurationError("tool_calls_live_effective_role_mismatch")


def accept_in_connection(db, thread_id, turn_id, payload, configuration):
    """Enforce the authorized study identity in the acceptance transaction."""
    if not selected():
        return
    require_configuration(configuration)
    if payload.get("selection") != configuration["selection"] or payload.get("report_policy_version") != 2 or payload.get("workflow_ref"):
        raise ConfigurationError("tool_calls_live_payload_mismatch")
    action = (payload.get("scope") or {}).get("action")
    expected_prompt = COMPARISON_PROMPT if comparison_selected() else PROMPT
    if action not in {"start", "confirm"} or (action == "start" and payload.get("text") != expected_prompt):
        raise ConfigurationError("tool_calls_live_public_input_required")
    if comparison_selected():
        selected_scope = payload.get("scope", {}).get("selection", {})
        if action == "confirm" and (not selected_scope.get("direction_ids") or selected_scope.get("custom_directions")):
            raise ConfigurationError("comparison_live_selection_required")
        from deep_research.comparison_live_scene import claim_submission
        claim_submission(thread_id, turn_id, payload, _LOADED_BUILD)
    db.execute("""CREATE TABLE IF NOT EXISTS tool_calls_live_acceptance (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1), thread_id TEXT NOT NULL,
        research_id TEXT NOT NULL, proposal_turn TEXT NOT NULL, confirmation_turn TEXT)""")
    row = db.execute("SELECT * FROM tool_calls_live_acceptance WHERE singleton=1").fetchone()
    if row is None:
        if action != "start":
            raise ConfigurationError("tool_calls_live_proposal_required")
        db.execute("INSERT INTO tool_calls_live_acceptance VALUES(1,?,?,?,NULL)", (thread_id, payload["research_id"], turn_id))
    elif row["thread_id"] != thread_id or row["research_id"] != payload["research_id"]:
        raise ConfigurationError("tool_calls_live_second_study_forbidden")
    elif action == "start" and turn_id != row["proposal_turn"]:
        raise ConfigurationError("tool_calls_live_second_proposal_forbidden")
    elif action == "confirm":
        if row["confirmation_turn"] not in {None, turn_id} or payload["scope"].get("base_turn_id") != row["proposal_turn"]:
            raise ConfigurationError("tool_calls_live_second_confirmation_forbidden")
        db.execute("UPDATE tool_calls_live_acceptance SET confirmation_turn=? WHERE singleton=1", (turn_id,))


def request_role(scope):
    return {"scoping": "SCOPING", "brief": "SCOPING", "supervisor": "SUPERVISOR",
            "investigation": "RESEARCHER", "compression": "COMPRESSION", "writing": "FINAL_REPORT",
            "verification": "FINAL_REPORT", "page_summary": "SUMMARIZATION"}.get(scope.phase)


def require_model(model, scope, kind, revision):
    if not selected():
        return
    require_mode()
    if comparison_selected():
        from deep_research.comparison_live_scene import require_execution
        require_execution(scope, _LOADED_BUILD)
    from deep_research.run_configuration import _active
    require_configuration(_active.get())
    if kind == "search":
        if archive(revision).get("provider") != "official":
            raise ConfigurationError("tool_calls_live_search_mismatch")
        return
    from langchain_core.runnables.base import RunnableBindingBase
    while isinstance(model, RunnableBindingBase):
        model = model.bound
    if (getattr(model, "model_name", None) != MODEL or getattr(model, "use_responses_api", None) is not True
            or getattr(model, "reasoning_effort", None) != EFFORT):
        raise ConfigurationError("tool_calls_live_actual_model_mismatch")


def audit_dispatch(observation, request=None):
    if not selected():
        return
    require_mode()
    body = json.loads(request.content) if request is not None else None
    if comparison_selected() and observation.kind == "search" and (request is None
            or request.url.scheme != "https" or request.url.host != "api.tavily.com"
            or request.url.port not in {None, 443} or request.url.path != "/search"
            or not isinstance(body.get("query"), str) or not body["query"].strip()):
        raise ConfigurationError("comparison_live_wire_search_mismatch")
    if comparison_selected() and observation.kind != "search" and request is not None:
        from urllib.parse import urlsplit
        configured_url = archive(observation.revision).get("base_url")
        if configured_url:
            expected = urlsplit(configured_url)
            if (request.url.scheme != expected.scheme or request.url.host != expected.hostname
                    or (request.url.port or (443 if request.url.scheme == "https" else 80))
                        != (expected.port or (443 if expected.scheme == "https" else 80))
                    or request.url.path != expected.path.rstrip("/") + "/responses"):
                raise ConfigurationError("comparison_live_wire_endpoint_mismatch")
    if observation.kind != "search" and (body is None or body.get("model") != MODEL
            or body.get("reasoning", {}).get("effort") != EFFORT or not request.url.path.endswith("/responses")):
        raise ConfigurationError("tool_calls_live_wire_model_mismatch")
    scope = observation.scope
    if comparison_selected():
        from deep_research.comparison_live_scene import require_execution
        require_execution(scope, _LOADED_BUILD)
    from deep_research.usage_accounting import _mode
    record = {"version": 1, "kind": observation.kind, "role": request_role(scope),
              "phase": scope.phase, "node_id": scope.node_id, "task_id": scope.task_id,
              "mode": _mode.get(), "at": time.time(),
              "request_id": observation.id, "model_revision": observation.revision,
              "provider": observation.provider, "model": MODEL if observation.kind != "search" else None,
              "protocol": PROTOCOL if observation.kind != "search" else "tavily",
              "effort": EFFORT if observation.kind != "search" else None,
              **{key: getattr(scope, key) for key in ("thread_id", "research_id", "turn_id", "run_id")}}
    operation = None
    if getattr(scope, "ledger", None) is not None:
        with scope.ledger.connection() as db:
            found = db.execute("SELECT operation_id FROM research_usage_attempts WHERE id=?", (observation.id,)).fetchone()
            if found:
                operation = db.execute("SELECT operation FROM research_usage_operations WHERE id=?", (found[0],)).fetchone()[0]
                record["operation_id"] = found[0]
    record["operation"] = operation
    if observation.kind == "search" and body is not None:
        record["query"] = body.get("query")
    if scope.phase == "investigation" and body is not None:
        wire_input = body.get("input", [])
        contents = [wire_input] if isinstance(wire_input, str) else [
            row.get("content") for row in wire_input
            if isinstance(row, dict) and row.get("role") == "user"
        ] if isinstance(wire_input, list) else []
        # Keep the public task text actually sent to the provider. Do not
        # retain system instructions, assistant reasoning or tool outputs.
        user_inputs = []
        for content in contents:
            if isinstance(content, str):
                user_inputs.append(content)
            elif isinstance(content, list):
                user_inputs.append("".join(block["text"] for block in content if isinstance(block, dict)
                    and block.get("type") == "input_text" and isinstance(block.get("text"), str)))
        record["user_input_texts"] = user_inputs
        record["user_input_sha256"] = hashlib.sha256(json.dumps(
            user_inputs, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    if scope.phase == "verification" or operation == "report_review":
        with observation.scope.ledger.connection() as db:
            saved = db.execute("SELECT snapshot FROM report_delivery_states WHERE thread_id=? AND turn_id=?",
                               (scope.thread_id, scope.turn_id)).fetchone()
        versions = json.loads(saved[0]).get("report_versions", []) if saved else []
        record["persisted_report_hashes"] = [row["report_sha256"] for row in versions
                                            if row.get("complete") is True and row.get("research_id") == scope.research_id]
    directory = os.getenv("ATLAS_TOOL_CALLS_LIVE_EVIDENCE_DIR")
    if not directory:
        raise ConfigurationError("tool_calls_live_evidence_directory_missing")
    with _audit_lock:
        with (Path(directory) / "dispatch.jsonl").open("a", encoding="utf-8") as output:
            output.write(json.dumps(record, ensure_ascii=False) + "\n")
