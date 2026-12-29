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


@pytest.fixture
def tavily_directory(directory, monkeypatch):
    monkeypatch.setenv("TAVILY_API_URL", "https://official-search.invalid")
    monkeypatch.setenv("TAVILY_API_KEY", "official-test-key")
    monkeypatch.setenv("TAVILY_IVANLI_API_URL", "https://ivanli-search.invalid/api/tavily")
    monkeypatch.setenv("TAVILY_IVANLI_API_KEY", "ivanli-test-key")
    return directory


def test_tavily_default_preserves_legacy_payload_and_hides_private_configuration(tavily_directory):
    from deep_research.submission_api import Submission

    chosen = selection(tavily_directory)
    body = {"research_id": "research", "text": "Question", "expected_turn_id": None,
            "selection": chosen}
    assert Submission.model_validate(body).payload() == body
    assert config.normalize_selection(chosen) == chosen
    snapshot = config.resolve_selection(chosen)
    assert snapshot["selection"] == chosen
    definition = config.archive(snapshot["tavily_config_id"])
    assert definition == {"kind": "tavily", "provider": "official",
                          "base_url": "https://official-search.invalid", "key_env": "TAVILY_API_KEY"}
    directory = config.catalog()
    assert directory["tavily_providers"] == [
        {"id": "official", "label": "官方", "available": True},
        {"id": "ivanli", "label": "第三方 · Ivanli", "available": True},
    ]
    public = json.dumps([directory, snapshot])
    for private in ("official-search.invalid", "ivanli-search.invalid", "test-key", "TAVILY_API_KEY", "TAVILY_IVANLI_API_KEY"):
        assert private not in public


@pytest.mark.parametrize("profile,limits", [("quick", (12, 10, 3, 20)), ("standard", (24, 24, 4, 45)), ("deep", (40, 50, 6, 80))])
def test_research_budget_profiles_freeze_without_changing_legacy_intent(tavily_directory, profile, limits):
    chosen = selection(tavily_directory)
    assert config.normalize_selection(chosen) == chosen
    default = config.resolve_selection(chosen)
    assert default["selection"] == chosen and default["research_budget"]["profile"] == "standard"
    selected = config.resolve_selection({**chosen, "research_budget_profile": profile})
    policy = selected["research_budget"]
    assert tuple(policy[key] for key in ("query_limit", "summary_limit", "supervisor_limit", "source_target")) == limits
    assert sum(policy["stage_query_limits"]) == policy["query_limit"]
    config.validate_snapshot(selected)
    old = deepcopy(default)
    del old["research_budget"]
    config.validate_snapshot(old)
    with config.configuration_scope(old):
        assert config.active_research_budget() is None
    directory = config.catalog()
    assert directory["default_research_budget_profile"] == "standard"
    assert directory["research_budget_policy_version"] == 1
    assert [item["id"] for item in directory["research_budget_profiles"]] == ["quick", "standard", "deep"]


@pytest.mark.parametrize("bad", [{"research_budget_profile": "unlimited"}, {"research_budget": {"query_limit": 999}}, {"query_limit": 999}])
def test_research_budget_rejects_client_quota_overrides(tavily_directory, bad):
    with pytest.raises(ValueError):
        config.resolve_selection({**selection(tavily_directory), **bad})


def test_budget_disable_and_workflow_boundary_preserve_frozen_history(tavily_directory, monkeypatch):
    chosen = selection(tavily_directory)
    frozen = config.resolve_selection({**chosen, "research_budget_profile": "quick"})
    assert "research_budget" not in config.resolve_selection(chosen, supports_research_budget=False)
    with pytest.raises(config.ConfigurationError, match="research_budget_unsupported"):
        config.resolve_selection({**chosen, "research_budget_profile": "quick"}, supports_research_budget=False)
    monkeypatch.setenv("ATLAS_RESEARCH_BUDGET", "0")
    assert "research_budget_profiles" not in config.catalog()
    assert "research_budget" not in config.resolve_selection(chosen)
    config.validate_snapshot(frozen)
    with pytest.raises(config.ConfigurationError):
        config.resolve_selection({**chosen, "research_budget_profile": "deep"})
    for change in ({"version": 2}, {"query_limit": 999}, {"profile": "deep"}):
        damaged = deepcopy(frozen)
        damaged["research_budget"].update(change)
        with pytest.raises(config.ConfigurationError):
            config.validate_snapshot(damaged)


@pytest.mark.parametrize("initial_prices", [True, False])
def test_research_pricing_is_frozen_at_acceptance_across_replay_and_clarification(tavily_directory, monkeypatch, tmp_path, initial_prices):
    from deep_research.usage_accounting import receipt_usage, usage_scope

    prices = [{"version": "fictional-v1", "model_revision": "fixture-model", "currency": "TEST",
               "unit": "1000", "input": "2", "cache_read": "1", "output": "4"}]
    monkeypatch.setenv("ATLAS_USAGE_RATES", json.dumps(prices if initial_prices else []))
    frozen = config.resolve_selection(selection(tavily_directory))
    config.validate_snapshot(frozen)
    if initial_prices:
        assert config.archive(frozen["research_budget"]["pricing_revision"]) == {"kind": "pricing", "rates": prices}
    else:
        assert "pricing_revision" not in frozen["research_budget"]
    journal = SubmissionJournal(tmp_path / "frozen-submissions.sqlite3")
    payload = {"research_id": "research", "text": "Question", "expected_turn_id": None}
    accepted = journal.reserve("thread", "turn", payload, frozen)
    changed = [{**prices[0], "version": "fictional-v2", "input": "200"}]
    monkeypatch.setenv("ATLAS_USAGE_RATES", json.dumps(changed))
    latest = config.resolve_selection(selection(tavily_directory))
    assert journal.reserve("thread", "turn", payload, latest)["configuration"] == frozen
    reopened = SubmissionJournal(journal.path)
    followup = reopened.reserve("thread", "clarification", {**payload, "text": "Confirmed directions", "expected_turn_id": "turn"}, frozen)
    assert followup["configuration"] == frozen
    run_id = accepted["attempts"][0]["run_id"]
    saved = {"active_turn_id": "turn", "active_research_id": "research", "effective_config": frozen}
    with usage_scope(saved, "supervisor", journal=reopened, thread_id="thread", run_id=run_id) as current:
        attempt = current.ledger.start_attempt(current, "model_request", "frozen-rate", "model", "fixture-model")
        current.ledger.finish_attempt(current, attempt, usage={"input_tokens": 1000, "output_tokens": 200, "cache_read_tokens": 400})
    costs = receipt_usage(reopened, "thread", "research", run_id)["costs"]["run"]
    assert [item["amount"] for item in costs["estimated"]] == (["2.4"] if initial_prices else [])
    assert costs["unknown_requests"] == int(not initial_prices)


@pytest.mark.parametrize("role,node,operation", [("SUPERVISOR", "supervisor", "supervisor_decision"),
                                                  ("SUMMARIZATION", "tool_node", "page_summary")])
def test_model_rates_use_archived_provider_and_role_revision(tavily_directory, monkeypatch, tmp_path, role, node, operation):
    from langchain_core.messages import AIMessage
    from deep_research.usage_accounting import operation_scope, receipt_usage, request_attempt, usage_scope

    chosen = selection(tavily_directory)
    identifier = chosen["models"][role]
    price = {"version": "fictional-v1", "provider": "openai", "model_revision": identifier,
             "currency": "TEST", "unit": "1000", "input": "2", "cache_read": "1", "output": "4"}
    monkeypatch.setenv("ATLAS_USAGE_RATES", json.dumps([price]))
    frozen = config.resolve_selection(chosen)
    journal = SubmissionJournal(tmp_path / "provider-prices.sqlite3")
    record = journal.reserve("thread", "turn", {"research_id": "research", "text": "Question", "expected_turn_id": None}, frozen)
    run = record["attempts"][0]["run_id"]
    saved = {"active_turn_id": "turn", "active_research_id": "research", "effective_config": frozen}
    with config.configuration_scope(frozen), usage_scope(saved, node, journal=journal, thread_id="thread", run_id=run):
        with operation_scope(operation, "fixed-step"), request_attempt(SimpleNamespace(model_name="fixture")) as observation:
            observation.observe(AIMessage(content="Complete fixture output", usage_metadata={
                "input_tokens": 1000, "output_tokens": 200, "total_tokens": 1200,
                "input_token_details": {"cache_read": 400},
            }))
    assert receipt_usage(journal, "thread", "research", run)["costs"]["run"]["estimated"][0]["amount"] == "2.4"
    with journal.connection() as db:
        row = db.execute("SELECT provider,model_revision FROM research_usage_attempts").fetchone()
        assert (row["provider"], row["model_revision"]) == ("openai", identifier)


def test_search_rates_use_archived_search_provider_and_request_unit(tavily_directory, monkeypatch, tmp_path):
    from deep_research.usage_accounting import receipt_usage, request_attempt, usage_scope

    frozen = config.resolve_selection(selection(tavily_directory))
    price = {"version": "fictional-search-v1", "provider": "official", "model_revision": frozen["tavily_config_id"],
             "currency": "TEST", "unit": "10", "search_request": "1"}
    monkeypatch.setenv("ATLAS_USAGE_RATES", json.dumps([price]))
    frozen = config.resolve_selection(selection(tavily_directory))
    journal = SubmissionJournal(tmp_path / "search-prices.sqlite3")
    record = journal.reserve("thread", "turn", {"research_id": "research", "text": "Question", "expected_turn_id": None}, frozen)
    run = record["attempts"][0]["run_id"]
    saved = {"active_turn_id": "turn", "active_research_id": "research", "effective_config": frozen}
    with config.configuration_scope(frozen), usage_scope(saved, "tool_node", journal=journal, thread_id="thread", run_id=run):
        with request_attempt(operation="search", step_key="search-with-no-token-usage"):
            pass
    usage = receipt_usage(journal, "thread", "research", run)
    assert usage["run_totals"]["search_requests"] == 1
    assert usage["run_totals"]["total_tokens"] is None
    assert usage["costs"]["run"]["estimated"][0]["amount"] == "0.1"


@pytest.mark.parametrize("reference", [None, "", "model", "missing"])
def test_research_pricing_rejects_unavailable_or_wrong_kind_archive(tavily_directory, reference):
    chosen = selection(tavily_directory)
    frozen = config.resolve_selection(chosen)
    frozen["research_budget"]["pricing_revision"] = chosen["models"]["SCOPING"] if reference == "model" else reference
    with pytest.raises(config.ConfigurationError):
        config.validate_snapshot(frozen)


@pytest.mark.parametrize("bad", [{"tavily_provider": "unknown"}, {"tavily_base_url": "https://arbitrary.invalid"}])
def test_tavily_rejects_unknown_provider_and_client_endpoint(tavily_directory, bad):
    with pytest.raises(ValueError):
        config.resolve_selection({**selection(tavily_directory), **bad})


def test_unconfigured_tavily_provider_is_disabled_and_rejected(tavily_directory, monkeypatch):
    monkeypatch.delenv("TAVILY_IVANLI_API_KEY")
    assert config.catalog()["tavily_providers"][1]["available"] is False
    with pytest.raises(config.ConfigurationError, match="tavily_configuration_unavailable"):
        config.resolve_selection({**selection(tavily_directory), "tavily_provider": "ivanli"})


@pytest.mark.parametrize("provider", ["official", "ivanli"])
def test_tavily_routes_http_request_with_own_bearer_and_original_parameters(tavily_directory, monkeypatch, provider):
    snapshot = config.resolve_selection({**selection(tavily_directory), "tavily_provider": provider})
    response = {"results": [{"url": "https://source.invalid", "title": "Source", "content": "Evidence"}]}
    post = Mock(return_value=SimpleNamespace(status_code=200, json=lambda: response))
    monkeypatch.setattr("requests.post", post)
    with config.configuration_scope(snapshot):
        assert utils.tavily_search_multiple(["a specific fact"], max_results=5, topic="news", include_raw_content=True) == [response]
    expected = config.archive(snapshot["tavily_config_id"])
    assert post.call_args.args == (expected["base_url"] + "/search",)
    assert post.call_args.kwargs["headers"]["Authorization"] == f"Bearer {provider}-test-key"
    assert json.loads(post.call_args.kwargs["data"]) == {
        "query": "a specific fact", "max_results": 5, "topic": "news", "include_raw_content": True,
    }


def test_parallel_tavily_searches_keep_provider_context_in_tool_threads(tavily_directory, monkeypatch):
    snapshots = {provider: config.resolve_selection({**selection(tavily_directory), "tavily_provider": provider})
                 for provider in ("official", "ivanli")}
    initial = (utils.tavily_client.base_url, utils.tavily_client.api_key)
    calls = {}

    def post(url, **kwargs):
        provider = json.loads(kwargs["data"])["query"]
        calls[provider] = (url, kwargs["headers"]["Authorization"])
        return SimpleNamespace(status_code=200, json=lambda: {"results": []})

    monkeypatch.setattr("requests.post", post)

    async def run(provider):
        with config.configuration_scope(snapshots[provider]):
            await asyncio.sleep(0.01)
            return await asyncio.to_thread(utils.tavily_search_multiple, [provider], 1)

    async def both():
        return await asyncio.gather(run("official"), run("ivanli"))

    assert asyncio.run(both()) == [[{"results": []}], [{"results": []}]]
    assert calls == {
        "official": ("https://official-search.invalid/search", "Bearer official-test-key"),
        "ivanli": ("https://ivanli-search.invalid/api/tavily/search", "Bearer ivanli-test-key"),
    }
    assert (utils.tavily_client.base_url, utils.tavily_client.api_key) == initial


@pytest.mark.parametrize("provider", ["official", "ivanli"])
def test_scoping_tavily_uses_archived_provider_async_endpoint_and_bearer(tavily_directory, monkeypatch, provider):
    import httpx
    from deep_research import scoping_reads

    snapshot = config.resolve_selection({**selection(tavily_directory), "tavily_provider": provider})
    definition = config.archive(snapshot["tavily_config_id"])
    monkeypatch.setenv("TAVILY_IVANLI_API_URL", "https://changed-search.invalid")
    calls = []
    hits = [{"url": "https://source.invalid", "title": "Source", "content": "Evidence"}]

    def reply(request):
        calls.append(request)
        return httpx.Response(200, json={"results": hits})

    original_client = httpx.AsyncClient

    def client(*args, **kwargs):
        kwargs.update(transport=httpx.MockTransport(reply), trust_env=False)
        kwargs.pop("mounts", None)
        return original_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", client)
    with config.configuration_scope(snapshot):
        assert asyncio.run(scoping_reads.search_once("a specific fact", 10)) == hits
    assert len(calls) == 1
    assert str(calls[0].url) == definition["base_url"] + "/search"
    assert calls[0].headers["Authorization"] == f"Bearer {provider}-test-key"
    assert json.loads(calls[0].content) == {"query": "a specific fact", "max_results": 3, "include_raw_content": False}


def test_tavily_archive_restores_original_endpoint_and_reads_current_own_credential(tavily_directory, monkeypatch, tmp_path):
    chosen = {**selection(tavily_directory), "tavily_provider": "ivanli"}
    snapshot = config.resolve_selection(chosen)
    body = {"research_id": "research", "text": "Question", "expected_turn_id": None, "selection": chosen}
    path = tmp_path / "submissions.sqlite3"
    SubmissionJournal(path).reserve("thread", "turn", body, snapshot)
    monkeypatch.setattr(config, "_definitions", {})
    monkeypatch.setattr(config, "_defaults", {})
    monkeypatch.setenv("TAVILY_IVANLI_API_URL", "https://new-search.invalid")
    monkeypatch.setenv("TAVILY_IVANLI_API_KEY", "rotated-ivanli-test-key")
    restored = SubmissionJournal(path).get("thread", "turn")["configuration"]
    assert restored == snapshot
    post = Mock(return_value=SimpleNamespace(status_code=200, json=lambda: {"results": []}))
    monkeypatch.setattr("requests.post", post)
    with config.configuration_scope(restored):
        utils.tavily_search_multiple(["resumed query"])
    assert post.call_args.args == ("https://ivanli-search.invalid/api/tavily/search",)
    assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer rotated-ivanli-test-key"
    assert "test-key" not in json.dumps(config.archive(restored["tavily_config_id"]))


def test_missing_tavily_credential_on_restore_never_uses_official(tavily_directory, monkeypatch):
    snapshot = config.resolve_selection({**selection(tavily_directory), "tavily_provider": "ivanli"})
    monkeypatch.delenv("TAVILY_IVANLI_API_KEY")
    post = Mock()
    monkeypatch.setattr("requests.post", post)
    with config.configuration_scope(snapshot), pytest.raises(config.ConfigurationError, match="tavily_credential_unavailable"):
        utils.tavily_search_multiple(["resumed query"])
    post.assert_not_called()


def test_legacy_tavily_snapshot_uses_original_client_and_forged_provider_is_rejected(tavily_directory):
    snapshot = config.resolve_selection(selection(tavily_directory))
    snapshot.pop("tavily_config_id")
    with config.configuration_scope(snapshot):
        assert config.selected_tavily_client(utils.tavily_client) is utils.tavily_client
    snapshot["selection"]["tavily_provider"] = "ivanli"
    with pytest.raises(config.ConfigurationError, match="tavily_snapshot_mismatch"):
        config.validate_snapshot(snapshot)
    official = config.resolve_selection(selection(tavily_directory))
    snapshot["tavily_config_id"] = official["tavily_config_id"]
    with pytest.raises(config.ConfigurationError, match="tavily_snapshot_mismatch"):
        config.validate_snapshot(snapshot)


def test_ivanli_retries_only_current_query_with_original_provider(tavily_directory, monkeypatch):
    import requests
    from deep_research import call_retries

    def response(status):
        value = requests.Response()
        value.status_code = status
        value._content = b'{"results": []}'
        return value

    snapshot = config.resolve_selection({**selection(tavily_directory), "tavily_provider": "ivanli"})
    post = Mock(side_effect=[response(200), *[response(503) for _ in range(5)], response(200)])
    monkeypatch.setattr("requests.post", post)
    sleep = Mock()
    monkeypatch.setattr(call_retries.time, "sleep", sleep)
    with config.configuration_scope(snapshot):
        assert utils.tavily_search_multiple(["first fact", "second fact"]) == [{"results": []}, {"results": []}]
    queries = [json.loads(call.kwargs["data"])["query"] for call in post.call_args_list]
    assert queries == ["first fact", *["second fact"] * 6]
    assert all(call.args == ("https://ivanli-search.invalid/api/tavily/search",) for call in post.call_args_list)
    assert sleep.call_count == 5


@pytest.mark.parametrize("status", [401, 429])
def test_ivanli_permanent_errors_do_not_retry_or_switch(tavily_directory, monkeypatch, status):
    import requests
    from tavily.errors import InvalidAPIKeyError, UsageLimitExceededError
    from deep_research import call_retries

    snapshot = config.resolve_selection({**selection(tavily_directory), "tavily_provider": "ivanli"})
    response = requests.Response()
    response.status_code = status
    response._content = b'{"detail": {"error": "rejected"}}'
    post = Mock(return_value=response)
    monkeypatch.setattr("requests.post", post)
    sleep = Mock()
    monkeypatch.setattr(call_retries.time, "sleep", sleep)
    with config.configuration_scope(snapshot), pytest.raises(InvalidAPIKeyError if status == 401 else UsageLimitExceededError):
        utils.tavily_search_multiple(["a fact"])
    post.assert_called_once()
    assert post.call_args.args == ("https://ivanli-search.invalid/api/tavily/search",)
    sleep.assert_not_called()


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
