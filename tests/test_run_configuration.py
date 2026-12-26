"""Immutable configuration and context isolation; all models are substitutes."""

import asyncio
from copy import deepcopy
import json
import os
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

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

from deep_research import (
    run_configuration as config,
    model_config,
    skills_loader,
    utils,
)
from deep_research import research_agent_full as full
from deep_research.submission_journal import SubmissionJournal, SubmissionConflict
from deep_research.structured_output_fallback import model_connection


@pytest.fixture
def directory(monkeypatch, tmp_path):
    monkeypatch.delenv("ATLAS_MODEL_CATALOG", raising=False)
    monkeypatch.setattr(config, "archive_path", lambda: tmp_path / "configs.sqlite3")
    monkeypatch.setattr(config, "_definitions", {})
    monkeypatch.setattr(config, "_defaults", {})
    monkeypatch.setattr(config, "_models", {})
    for index, role in enumerate(config.ROLES):
        config.register_model(
            role,
            {
                "model": f"fixture/{index % 2}",
                "provider": "openai",
                "max_tokens": 100 + index % 2,
            },
            "https://private-gateway.invalid/v1",
        )
    return config.catalog()


def selection(directory, index=0, allowed=None):
    return {
        "version": 1,
        "models": dict.fromkeys(config.ROLES, directory["models"][index]["id"]),
        "skills": {
            "mode": "auto" if allowed is None else "manual",
            "allowed": allowed or [],
        },
    }


def test_snapshot_archive_survives_defaults_skills_and_process_memory_changes(
    directory, monkeypatch
):
    selected = config.resolve_selection(
        selection(directory, allowed=["academic-research"])
    )
    original = deepcopy(selected)
    body = skills_loader.SKILLS_BODY["academic-research"]
    monkeypatch.setattr(config, "_definitions", {})
    monkeypatch.setattr(config, "_defaults", {})
    monkeypatch.setattr(skills_loader, "SKILLS_BODY", {"academic-research": "changed"})
    config.validate_snapshot(selected)
    with config.configuration_scope(selected):
        assert (
            skills_loader.load_skill.invoke({"skill_name": "academic-research"}) == body
        )
        assert "product-comparison" not in skills_loader.format_skills_index()
        denied = skills_loader.load_skill.invoke({"skill_name": "product-comparison"})
        assert denied.startswith("错误：")
    assert selected == original
    assert "private-gateway" not in json.dumps(selected)
    assert "test-key" not in json.dumps(selected)


@pytest.mark.parametrize(
    "bad",
    [
        "version",
        "missing_role",
        "unknown_model",
        "unknown_skill",
        "duplicate_skill",
        "auto_allowed",
    ],
)
def test_invalid_selection_is_rejected(directory, bad):
    value = selection(directory)
    if bad == "version":
        value["version"] = 2
    if bad == "missing_role":
        value["models"].pop("SCOPING")
    if bad == "unknown_model":
        value["models"]["SCOPING"] = "attacker/model"
    if bad == "unknown_skill":
        value["skills"] = {"mode": "manual", "allowed": ["unknown"]}
    if bad == "duplicate_skill":
        value["skills"] = {"mode": "manual", "allowed": ["academic-research"] * 2}
    if bad == "auto_allowed":
        value["skills"]["allowed"] = ["academic-research"]
    with pytest.raises(ValueError):
        config.resolve_selection(value)


def test_empty_manual_collection_blocks_all_skills(directory):
    with config.configuration_scope(
        config.resolve_selection(selection(directory, allowed=[]))
    ):
        assert skills_loader.format_skills_index() == "(当前没有可用 skill)"
        assert skills_loader.load_skill.invoke(
            {"skill_name": "academic-research"}
        ).startswith("错误：")


def test_two_async_requests_and_summary_threads_keep_separate_contexts(
    directory, monkeypatch
):
    monkeypatch.setattr("deep_research.page_summaries.SHORT_PAGE", 0)
    snapshots = [
        config.resolve_selection(selection(directory, index, [name]))
        for index, name in enumerate(["academic-research", "product-comparison"])
    ]
    monkeypatch.setattr(
        config, "_defaults", {}
    )  # force construction of both archived revisions
    built = []

    def factory(**kwargs):
        built.append(kwargs)
        return SimpleNamespace(
            label=kwargs["model"],
            with_structured_output=lambda *a, **k: SimpleNamespace(
                invoke=lambda messages: SimpleNamespace(
                    summary=kwargs["model"], key_excerpts="fixture"
                )
            ),
        )

    monkeypatch.setattr(model_config, "init_chat_model", factory)

    async def run(snapshot):
        with config.configuration_scope(snapshot):
            await asyncio.sleep(0.01)
            labels = [config.selected_model(role, None).label for role in config.ROLES]
            sources = await asyncio.to_thread(
                utils.process_search_results,
                {
                    "a": {"title": "a", "raw_content": "text"},
                    "b": {"title": "b", "raw_content": "text"},
                },
            )
            return labels, sources, skills_loader.format_skills_index()

    async def both():
        return await asyncio.gather(*(run(snapshot) for snapshot in snapshots))

    results = asyncio.run(both())
    for index, (labels, sources, skills) in enumerate(results):
        assert labels == [f"fixture/{index}"] * 6
        assert all(
            f"fixture/{index}" in source["content"] for source in sources.values()
        )
        assert ("academic-research" in skills) == (index == 0)
        assert ("product-comparison" in skills) == (index == 1)
    assert len(built) == 12
    assert config.active_skills() is None


def test_summary_yields_to_pending_decisions_and_expires(monkeypatch):
    import time
    from langchain_core.rate_limiters import InMemoryRateLimiter
    limiter = model_config.AgentRateLimiter(requests_per_second=1)
    acquire = Mock(return_value=True)
    monkeypatch.setattr(InMemoryRateLimiter, "acquire", acquire)
    token = model_config.summary_deadline.set(time.monotonic() + 10)
    try:
        limiter._waiting = 1
        assert not limiter.acquire(blocking=False)
        acquire.assert_not_called()
        limiter._waiting = 0
        assert limiter.acquire(blocking=False)
        model_config.summary_deadline.set(time.monotonic() - 1)
        with pytest.raises(TimeoutError):
            limiter.acquire()
    finally:
        model_config.summary_deadline.reset(token)
    assert limiter.acquire() and limiter._waiting == 0


def test_model_binding_retry_and_shared_limiter(directory, monkeypatch):
    snapshot = config.resolve_selection(selection(directory))
    monkeypatch.setattr(config, "_defaults", {})
    factory = Mock(return_value=Mock())
    limiter = object()
    monkeypatch.setattr(model_config, "init_chat_model", factory)
    monkeypatch.setattr(model_config, "get_agent_rate_limiter", lambda: limiter)
    with config.configuration_scope(snapshot):
        config.selected_model("RESEARCHER", None, tools=["tool"])
        factory.return_value.bind_tools.assert_called_once_with(["tool"])
        assert factory.call_args.kwargs["rate_limiter"] is limiter
        config.selected_model("COMPRESSION", None, retry=True)
        factory.return_value.with_retry.assert_not_called()
        assert factory.call_args.kwargs["max_retries"] == 0


def test_grok_streaming_is_enabled_for_startup_and_restored_models(directory, monkeypatch):
    monkeypatch.setattr(model_config, "_model_snapshots", {})
    monkeypatch.setenv("SCOPING_PROVIDER", "openai")
    monkeypatch.setenv("SCOPING_MODEL", "grok-4.7-build-fast")
    monkeypatch.setenv("SCOPING_REASONING_EFFORT", "")
    monkeypatch.setenv("LLM_REASONING_EFFORT", "")
    factory = Mock(side_effect=lambda **kwargs: SimpleNamespace(**kwargs))
    monkeypatch.setattr(model_config, "init_chat_model", factory)

    initial = model_config.get_chat_model("SCOPING")
    snapshot = config.resolve_selection()
    identifier = snapshot["selection"]["models"]["SCOPING"]
    assert config.archive(identifier)["reasoning_effort"] == "xhigh"
    monkeypatch.setenv("LLM_REASONING_EFFORT", "low")
    monkeypatch.setattr(config, "_defaults", {})
    monkeypatch.setattr(config, "_definitions", {})

    with config.configuration_scope(snapshot):
        restored = config.selected_model("SCOPING", None)
        assert initial.reasoning_effort == restored.reasoning_effort == "xhigh"
        assert initial.streaming is restored.streaming is True
        assert initial.max_retries == restored.max_retries == 0
        assert initial.timeout.read == restored.timeout.read == 240.0
        assert initial.timeout.connect == restored.timeout.connect == 10.0
        assert initial.timeout.write == restored.timeout.write == 60.0
        assert initial.timeout.pool == restored.timeout.pool == 60.0
        config.selected_model("SUPERVISOR", None)
        assert "streaming" not in factory.call_args.kwargs
        assert "timeout" not in factory.call_args.kwargs


def test_grok_catalog_defaults_and_legacy_restoration(directory, monkeypatch):
    entry = {"model": "x-ai/Grok-4.7", "provider": "openai-responses", "key_env": "FIXTURE_KEY"}
    monkeypatch.setenv("FIXTURE_KEY", "test")
    monkeypatch.setenv("LLM_REASONING_EFFORT", "medium")
    monkeypatch.setenv("ATLAS_MODEL_CATALOG", json.dumps([entry]))
    monkeypatch.setattr(model_config, "init_chat_model", lambda **kwargs: SimpleNamespace(**kwargs))
    legacy = {"kind": "model", **entry, "base_url": None, "max_tokens": None, "temperature": 0.0}
    old_id = config.revision(legacy)
    config.archive(old_id, legacy)
    current = config.catalog()
    new_id = config.revision({**legacy, "reasoning_effort": "xhigh"})
    assert current["efforts"][new_id] == "xhigh"
    assert old_id not in {item["id"] for item in current["models"]}
    chosen = selection(directory)
    chosen["models"]["SCOPING"] = new_id
    chosen["models"]["SUMMARIZATION"] = current["balanced"][new_id]["SUMMARIZATION"]
    snapshot = config.resolve_selection(chosen)
    monkeypatch.setenv("ATLAS_MODEL_CATALOG", json.dumps([{**entry, "reasoning_effort": "none"}]))
    assert any(item["id"] == config.revision({**legacy, "reasoning_effort": "none"})
               for item in config.catalog()["models"])
    monkeypatch.setattr(config, "_definitions", {})
    with config.configuration_scope(snapshot):
        assert config.selected_model("SCOPING", None).reasoning_effort == "xhigh"
        assert config.selected_model("SUMMARIZATION", None).reasoning_effort == "low"
    snapshot["selection"]["models"]["SCOPING"] = old_id
    next(item for item in snapshot["models"] if item["role"] == "SCOPING")["config_id"] = old_id
    with config.configuration_scope(snapshot):
        assert not hasattr(config.selected_model("SCOPING", None), "reasoning_effort")


@pytest.mark.parametrize("provider, global_effort, role_effort, expected", [
    ("xai", "", "", "xhigh"),
    ("openai", "high", "", "high"),
    ("openai-responses", "high", "none", "none"),
    ("anthropic", "", "", None),
])
def test_grok_judge_reasoning_priority(monkeypatch, provider, global_effort, role_effort, expected):
    monkeypatch.setattr(model_config, "_model_snapshots", {})
    monkeypatch.setattr(model_config, "init_chat_model", lambda **kwargs: SimpleNamespace(**kwargs))
    monkeypatch.setenv("JUDGE_MODEL", "x-ai/GROK-4")
    monkeypatch.setenv("JUDGE_PROVIDER", provider)
    monkeypatch.setenv("LLM_REASONING_EFFORT", global_effort)
    monkeypatch.setenv("JUDGE_REASONING_EFFORT", role_effort)
    judge = model_config.get_chat_model("JUDGE")
    assert getattr(judge, "reasoning_effort", None) == expected


def test_summary_output_strategy_is_pinned_and_only_used_for_summaries(directory, monkeypatch):
    monkeypatch.setattr(model_config, "_model_snapshots", {})
    monkeypatch.setattr(model_config, "init_chat_model", lambda **kwargs: SimpleNamespace(**kwargs))
    monkeypatch.setenv("SUMMARIZATION_STRUCTURED_OUTPUT_STRATEGY", "json_object")
    default_model = model_config.get_chat_model("SUMMARIZATION")
    assert default_model.metadata == {"structured_output_strategy": "json_object"}
    original_id = config.catalog()["defaults"]["SUMMARIZATION"]
    chosen = selection(directory)
    chosen["models"]["SUMMARIZATION"] = original_id
    chosen["models"]["SCOPING"] = original_id
    saved = config.resolve_selection(chosen)

    monkeypatch.delenv("SUMMARIZATION_STRUCTURED_OUTPUT_STRATEGY")
    replacement = model_config.get_chat_model("SUMMARIZATION")
    assert config.catalog()["defaults"]["SUMMARIZATION"] != original_id
    monkeypatch.setattr(config, "_definitions", {})
    with config.configuration_scope(saved):
        assert config.selected_model("SUMMARIZATION", replacement).metadata == default_model.metadata
        assert not hasattr(config.selected_model("SCOPING", None), "metadata")


def test_selection_and_snapshot_commit_with_intent_and_remain_immutable(
    directory, tmp_path
):
    journal = SubmissionJournal(tmp_path / "submissions.sqlite3")
    snapshot = config.resolve_selection(selection(directory))
    body = {
        "research_id": "research",
        "text": "Question",
        "expected_turn_id": None,
        "selection": snapshot["selection"],
    }
    first = journal.reserve("thread", "turn", body, snapshot)
    repeat = journal.reserve(
        "thread", "turn", body, config.resolve_selection(selection(directory, 1))
    )
    assert first["configuration"] == repeat["configuration"] == snapshot
    assert first["attempts"] == repeat["attempts"]
    with pytest.raises(SubmissionConflict):
        journal.reserve(
            "thread", "turn", {**body, "selection": selection(directory, 1)}, snapshot
        )
    changed = deepcopy(snapshot)
    changed["models"][0]["model"] = "other"
    with pytest.raises(SubmissionConflict):
        journal.enter_node(
            first["attempts"][0]["run_id"],
            "thread",
            "clarify_with_user",
            {"effective_config": changed},
        )


def test_qwen_fallback_uses_selected_model_transport(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "https://wrong.invalid")
    monkeypatch.setenv("LLM_API_KEY", "wrong")
    model = SimpleNamespace(
        openai_api_base="https://selected.invalid",
        openai_api_key=SimpleNamespace(get_secret_value=lambda: "selected-key"),
    )
    assert model_connection(model) == ("https://selected.invalid", "selected-key")


def test_qwen_summary_uses_shared_no_think_path(monkeypatch):
    model = SimpleNamespace(
        model_name="Qwen/test",
        openai_api_base="https://selected.invalid",
        openai_api_key=SimpleNamespace(get_secret_value=lambda: "selected-key"),
    )
    helper = Mock(
        return_value=SimpleNamespace(summary="summary", key_excerpts="excerpt")
    )
    monkeypatch.setattr(utils, "selected_model", lambda *args: model)
    monkeypatch.setattr(utils, "invoke_with_structured_output_fallback", helper)
    assert "summary" in utils.summarize_webpage_content("test")
    assert helper.call_args.args[0] is model
    assert helper.call_args.kwargs == {
        "base_url": "https://selected.invalid",
        "api_key": "selected-key",
    }


def test_direct_model_does_not_inherit_new_global_gateway(monkeypatch):
    from httpx import URL

    monkeypatch.setenv("LLM_BASE_URL", "https://new-global.invalid")
    model = SimpleNamespace(
        openai_api_base=None,
        root_client=SimpleNamespace(base_url=URL("https://api.openai.com/v1/")),
    )
    assert model_connection(model)[0] == "https://api.openai.com/v1/"


def test_additional_responses_model_is_selectable_and_restored(directory, monkeypatch):
    entry = {"model": "deepseek-v4.1-flash-1017", "provider": "openai-responses",
             "base_url": "https://responses.invalid/v1", "key_env": "FIXTURE_RESPONSES_KEY"}
    monkeypatch.setenv("FIXTURE_RESPONSES_KEY", "separate-credential")
    monkeypatch.setenv("ATLAS_MODEL_CATALOG", json.dumps([entry]))
    expanded = config.catalog()
    assert expanded["defaults"] == directory["defaults"]
    added = next(item for item in expanded["models"] if item["model"] == entry["model"])
    assert set(added) == {"id", "model", "provider", "max_tokens"}
    chosen = selection(directory)
    chosen["models"]["SCOPING"] = added["id"]
    snapshot = config.resolve_selection(chosen)
    assert "separate-credential" not in json.dumps(snapshot)
    assert "responses.invalid" not in json.dumps(snapshot)
    assert "FIXTURE_RESPONSES_KEY" not in json.dumps(snapshot)
    monkeypatch.setenv("ATLAS_MODEL_CATALOG", "[]")
    monkeypatch.setattr(config, "_definitions", {})
    factory = Mock(side_effect=lambda **kwargs: SimpleNamespace(**kwargs))
    monkeypatch.setattr(model_config, "init_chat_model", factory)
    with config.configuration_scope(snapshot):
        restored = config.selected_model("SCOPING", None)
    assert restored.model_provider == "openai"
    assert restored.use_responses_api is True and restored.output_version == "responses/v1"
    assert restored.base_url == entry["base_url"] and restored.api_key == "separate-credential"
    assert restored.max_retries == 0
    monkeypatch.setattr(config, "_models", {})
    monkeypatch.delenv("FIXTURE_RESPONSES_KEY")
    with config.configuration_scope(snapshot), pytest.raises(config.ConfigurationError, match="credential"):
        config.selected_model("SCOPING", None)
    assert factory.call_count == 1


def test_responses_protocol_is_pinned_for_startup(directory, monkeypatch):
    monkeypatch.setenv("SCOPING_MODEL", "fixture/responses")
    monkeypatch.setenv("SCOPING_PROVIDER", "openai-responses")
    monkeypatch.setattr(model_config, "init_chat_model", lambda **kwargs: SimpleNamespace(**kwargs))
    constructed = model_config.get_chat_model("SCOPING")
    assert constructed.model_provider == "openai" and constructed.use_responses_api is True
    original = config.catalog()["defaults"]["SCOPING"]
    monkeypatch.setenv("SCOPING_PROVIDER", "openai")
    model_config.get_chat_model("SCOPING")
    assert config.catalog()["defaults"]["SCOPING"] != original


@pytest.mark.parametrize("role_effort, expected", [("xhigh", "xhigh"), (None, "high"), ("", "high")])
def test_startup_reasoning_priority_and_restoration(directory, monkeypatch, role_effort, expected):
    monkeypatch.setenv("SCOPING_PROVIDER", "openai-responses")
    monkeypatch.setenv("LLM_REASONING_EFFORT", "high")
    if role_effort is None:
        monkeypatch.delenv("SCOPING_REASONING_EFFORT", raising=False)
    else:
        monkeypatch.setenv("SCOPING_REASONING_EFFORT", role_effort)
    monkeypatch.setattr(model_config, "init_chat_model", lambda **kwargs: SimpleNamespace(**kwargs))
    original = model_config.get_chat_model("SCOPING")
    assert original.reasoning_effort == expected
    identifier = config.catalog()["defaults"]["SCOPING"]
    chosen = selection(directory)
    chosen["models"]["SCOPING"] = identifier
    saved = config.resolve_selection(chosen)
    assert config.archive(identifier)["reasoning_effort"] == expected
    monkeypatch.setenv("SCOPING_REASONING_EFFORT", "low")
    replacement = model_config.get_chat_model("SCOPING")
    assert config.catalog()["defaults"]["SCOPING"] != identifier
    monkeypatch.setattr(config, "_definitions", {})
    with config.configuration_scope(saved):
        assert config.selected_model("SCOPING", replacement).reasoning_effort == expected


def test_catalog_reasoning_is_pinned_and_old_revisions_keep_their_ids(directory, monkeypatch):
    entry = {"model": "fixture/reasoning", "provider": "openai-responses", "key_env": "FIXTURE_KEY"}
    monkeypatch.setenv("FIXTURE_KEY", "fixture-secret")
    monkeypatch.setenv("LLM_REASONING_EFFORT", "medium")
    monkeypatch.setenv("ATLAS_MODEL_CATALOG", json.dumps([entry]))
    old = next(item for item in config.catalog()["models"] if item["model"] == entry["model"])
    legacy_definition = {"kind": "model", **entry, "base_url": None, "max_tokens": None, "temperature": 0.0}
    assert old["id"] == config.revision(legacy_definition)
    monkeypatch.setenv("ATLAS_MODEL_CATALOG", json.dumps([{**entry, "reasoning_effort": "xhigh"}]))
    added = next(item for item in config.catalog()["models"] if item["model"] == entry["model"])
    assert added["id"] != old["id"] and set(added) == set(old)
    balanced = config.catalog()["balanced"][added["id"]]
    profile = config.resolve_selection({**selection(directory), "models": balanced})
    assert {role: config.archive(key)["reasoning_effort"] for role, key in balanced.items()} == config.BALANCED_EFFORT
    assert config.catalog()["defaults"] == directory["defaults"]
    chosen = selection(directory)
    chosen["models"]["SCOPING"] = added["id"]
    saved = config.resolve_selection(chosen)
    chosen["models"]["SCOPING"] = old["id"]
    # The old revision is available for restoration, but no longer selectable.
    monkeypatch.setenv("ATLAS_MODEL_CATALOG", json.dumps([entry]))
    legacy = config.resolve_selection(chosen)
    monkeypatch.setenv("ATLAS_MODEL_CATALOG", "[]")
    monkeypatch.setenv("LLM_REASONING_EFFORT", "low")
    monkeypatch.setattr(config, "_definitions", {})
    monkeypatch.setattr(model_config, "init_chat_model", lambda **kwargs: SimpleNamespace(**kwargs))
    with config.configuration_scope(saved):
        assert config.selected_model("SCOPING", None).reasoning_effort == "xhigh"
    with config.configuration_scope(profile):
        assert config.selected_model("SUMMARIZATION", None).reasoning_effort == "low"
        assert config.selected_model("FINAL_REPORT", None).reasoning_effort == "high"
    with config.configuration_scope(legacy):
        assert not hasattr(config.selected_model("SCOPING", None), "reasoning_effort")


@pytest.mark.parametrize("effort, provider", [("ultra", "openai"), (7, "openai"), ("xhigh", "anthropic")])
def test_invalid_reasoning_catalog_fails_without_exposing_configuration(directory, monkeypatch, effort, provider):
    entry = {"model": "fixture", "provider": provider, "key_env": "FIXTURE_KEY", "reasoning_effort": effort}
    monkeypatch.setenv("ATLAS_MODEL_CATALOG", json.dumps([entry]))
    with pytest.raises(config.ConfigurationError, match="model_catalog_invalid"):
        config.catalog()


@pytest.mark.parametrize("effort, provider", [("ultra", "openai"), ("xhigh", "anthropic")])
def test_invalid_startup_reasoning_fails_before_model_construction(monkeypatch, effort, provider):
    factory = Mock()
    monkeypatch.setattr(model_config, "init_chat_model", factory)
    monkeypatch.setenv("SCOPING_REASONING_EFFORT", effort)
    monkeypatch.setenv("SCOPING_PROVIDER", provider)
    with pytest.raises(ValueError, match="reasoning_effort"):
        model_config.get_chat_model("SCOPING")
    factory.assert_not_called()


def test_empty_reasoning_configuration_omits_the_parameter(monkeypatch):
    monkeypatch.setenv("LLM_REASONING_EFFORT", "")
    monkeypatch.delenv("SCOPING_REASONING_EFFORT", raising=False)
    monkeypatch.setattr(model_config, "init_chat_model", lambda **kwargs: SimpleNamespace(**kwargs))
    assert not hasattr(model_config.get_chat_model("SCOPING"), "reasoning_effort")


def test_additional_model_requires_credential_and_rejects_raw_keys(directory, monkeypatch):
    entry = {"model": "fixture/new", "provider": "openai-responses", "key_env": "MISSING_FIXTURE_KEY"}
    monkeypatch.delenv("MISSING_FIXTURE_KEY", raising=False)
    monkeypatch.setenv("ATLAS_MODEL_CATALOG", json.dumps([entry]))
    assert config.catalog()["models"] == directory["models"]
    monkeypatch.setenv("ATLAS_MODEL_CATALOG", json.dumps([{**entry, "api_key": "PRIVATE"}]))
    with pytest.raises(config.ConfigurationError, match="model_catalog_invalid") as caught:
        config.catalog()
    assert "PRIVATE" not in str(caught.value)


def test_clarification_preserves_snapshot_without_refreshing_defaults(
    directory, monkeypatch
):
    from langchain_core.messages import HumanMessage

    snapshot = config.resolve_selection(selection(directory))
    monkeypatch.setattr(full, "accepted_configuration", lambda: None)
    command = full.prepare_research(
        {
            "messages": [HumanMessage(content="answer", id="next")],
            "research_id": "r",
            "active_research_id": "r",
            "turn_id": "next",
            "active_turn_id": "previous",
            "research_status": "awaiting_input",
            "effective_config": snapshot,
        }
    )
    assert command.update["effective_config"] == snapshot
