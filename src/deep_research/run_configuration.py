"""Server-owned model, Skills and Tavily revisions with per-execution context.

Only public revision IDs cross the HTTP boundary. Archived definitions contain
endpoint and credential *environment names*, never credentials. Retain this
archive with the submission/checkpoint databases when restarting the service.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from functools import wraps
import hashlib
import inspect
import json
import os
from pathlib import Path
import sqlite3
import threading
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ReasoningEffort = Literal["none", "minimal", "low", "medium", "high", "xhigh"]
REASONING_PROVIDERS = {"openai", "openai-responses", "xai"}
BALANCED_EFFORT = {
    "SCOPING": "medium", "SUPERVISOR": "high", "RESEARCHER": "medium",
    "SUMMARIZATION": "low", "COMPRESSION": "medium", "FINAL_REPORT": "high",
}

ROLES = (
    "SCOPING",
    "SUPERVISOR",
    "RESEARCHER",
    "SUMMARIZATION",
    "COMPRESSION",
    "FINAL_REPORT",
)
REPORT_POLICY_VERSION = 2
_definitions = {}
_defaults = {}
_models = {}
_lock = threading.RLock()
_active = ContextVar("atlas_configuration", default=None)


class ConfigurationError(ValueError):
    """Unknown, changed or unsupported configuration."""


def resolve_reasoning_effort(model: str, provider: str, effort: str | None) -> str | None:
    """Apply model defaults only when creating a new configuration."""
    from deep_research.model_transport import is_grok_name

    if effort is None and provider in REASONING_PROVIDERS and is_grok_name(model):
        return "xhigh"
    return effort


class CatalogModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    model: str = Field(min_length=1)
    provider: str = Field(default="openai", min_length=1)
    base_url: str | None = None
    key_env: str = Field(pattern=r"^[A-Z][A-Z0-9_]*$")
    max_tokens: int | None = Field(default=None, gt=0)
    reasoning_effort: ReasoningEffort | None = None

    @model_validator(mode="after")
    def validate_reasoning_provider(self):
        if self.reasoning_effort is not None and self.provider not in REASONING_PROVIDERS:
            raise ValueError("reasoning_effort requires an OpenAI or xAI compatible provider")
        return self


class SkillsSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    mode: str = Field(pattern="^(auto|manual)$")
    allowed: list[str] = Field(max_length=100)


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: int = Field(ge=1, le=1)
    models: dict[str, str]
    skills: SkillsSelection
    tavily_provider: Literal["official", "ivanli"] | None = None
    research_budget_profile: Literal["quick", "standard", "deep"] | None = None


def revision(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def archive_path():
    from deep_research.atlas_runtime import submissions_enabled

    if not submissions_enabled():
        return None
    submission = Path(
        os.getenv("ATLAS_SUBMISSION_DB") or ".langgraph_api/atlas-submissions.sqlite3"
    )
    return Path(
        os.getenv("ATLAS_CONFIG_DB") or submission.with_name("atlas-configs.sqlite3")
    )


def archive(identifier, definition=None):
    with _lock:
        path = archive_path()
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(path, timeout=10) as db:
                db.execute("PRAGMA synchronous=FULL")
                db.execute(
                    "CREATE TABLE IF NOT EXISTS configurations (id TEXT PRIMARY KEY, body TEXT NOT NULL)"
                )
                if definition is not None:
                    db.execute(
                        "INSERT OR IGNORE INTO configurations VALUES (?, ?)",
                        (identifier, json.dumps(definition, ensure_ascii=False)),
                    )
                else:
                    row = db.execute(
                        "SELECT body FROM configurations WHERE id=?", (identifier,)
                    ).fetchone()
                    if row:
                        definition = json.loads(row[0])
        if definition is None:
            definition = _definitions.get(identifier)
        if definition is None or revision(definition) != identifier:
            raise ConfigurationError("configuration_revision_unavailable")
        _definitions[identifier] = deepcopy(definition)
        return deepcopy(definition)


def model_definition(role, public, base_url, *, summary_strategy=None, reasoning_effort=None):
    """Build a private definition without changing the research role catalog."""
    key_env = next(
        (
            name
            for name in (
                f"{role}_API_KEY",
                "LLM_API_KEY",
                "ANTHROPIC_API_KEY"
                if public["provider"] == "anthropic"
                else "OPENAI_API_KEY",
            )
            if os.getenv(name)
        ),
        "LLM_API_KEY",
    )
    definition = {
        "kind": "model",
        **{key: public[key] for key in ("model", "provider", "max_tokens")},
        "base_url": base_url,
        "key_env": key_env,
        "temperature": 0.0,
    }
    if summary_strategy:
        definition["summary_strategy"] = summary_strategy
    reasoning_effort = resolve_reasoning_effort(public["model"], public["provider"], reasoning_effort)
    if reasoning_effort is not None:
        definition["reasoning_effort"] = reasoning_effort
    return definition


def register_model(role, public, base_url, *, summary_strategy=None, reasoning_effort=None):
    """Capture startup defaults; no runtime environment mutation is used."""
    definition = model_definition(
        role, public, base_url, summary_strategy=summary_strategy, reasoning_effort=reasoning_effort
    )
    identifier = revision(definition)
    _definitions[identifier] = definition
    _defaults[role] = identifier


def archived_skills():
    """Read only verified Skill definitions, newest archive entries first."""
    path = archive_path()
    if path is None or not path.is_file():
        return []
    with sqlite3.connect(path, timeout=10) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='configurations'").fetchone():
            return []
        rows = db.execute(
            "SELECT id, body FROM configurations WHERE json_extract(body,'$.kind')='skill' ORDER BY rowid DESC"
        )
        return [(key, item) for key, raw in rows if revision(item := json.loads(raw)) == key]


def tavily_definition(provider):
    """Describe a server-owned endpoint without retaining its credential."""
    if provider == "official":
        base_url = os.getenv("TAVILY_API_URL") or "https://api.tavily.com"
        key_env = "TAVILY_API_KEY"
    elif provider == "ivanli":
        base_url = os.getenv("TAVILY_IVANLI_API_URL") or "https://tavily.ivanli.cc/api/tavily"
        key_env = "TAVILY_IVANLI_API_KEY"
    else:
        raise ConfigurationError("tavily_configuration_unknown")
    return {
        "kind": "tavily", "provider": provider,
        "base_url": base_url.rstrip("/"), "key_env": key_env,
    }


def tavily_catalog():
    return [
        {"id": provider, "label": label,
         "available": bool(os.getenv(tavily_definition(provider)["key_env"]))}
        for provider, label in (("official", "官方"), ("ivanli", "第三方 · Ivanli"))
    ]


def catalog():
    from deep_research.skills_loader import SKILLS_METADATA

    entries = []
    definitions = {
        identifier: _definitions[identifier]
        for identifier in dict.fromkeys(_defaults.values())
    }
    try:
        configured = json.loads(os.getenv("ATLAS_MODEL_CATALOG") or "[]")
        if not isinstance(configured, list):
            raise ValueError("Expected a model list")
        additional = [CatalogModel.model_validate(item) for item in configured]
    except ValueError:
        raise ConfigurationError("model_catalog_invalid") from None
    for item in additional:
        if not os.getenv(item.key_env):
            continue
        definition = {"kind": "model", **item.model_dump(exclude={"reasoning_effort"}), "temperature": 0.0}
        effort = resolve_reasoning_effort(item.model, item.provider, item.reasoning_effort)
        if effort is not None:
            definition["reasoning_effort"] = effort
        definitions[revision(definition)] = definition
    # Offer distinct immutable revisions for all xhigh models.
    # Selecting the preset is a user action; the configured defaults never change.
    profiles = {}
    for identifier, definition in list(definitions.items()):
        if definition.get("reasoning_effort") != "xhigh":
            continue
        balanced = {}
        for role, effort in BALANCED_EFFORT.items():
            variant = {**definition, "reasoning_effort": effort}
            target = revision(variant)
            definitions[target] = variant
            balanced[role] = target
        profiles[identifier] = balanced
    for identifier, definition in definitions.items():
        definition = archive(identifier, definition)
        entries.append(
            {
                "id": identifier,
                **{key: definition[key] for key in ("model", "provider", "max_tokens")},
            }
        )
    from deep_research.research_budget import budget_catalog

    return {
        "models": entries,
        **({"balanced": profiles,
            "efforts": {key: value["reasoning_effort"] for key, value in definitions.items()
                        if value.get("reasoning_effort")}} if profiles else {}),
        "defaults": dict(_defaults),
        "skills": deepcopy(SKILLS_METADATA),
        "tavily_providers": tavily_catalog(),
        **budget_catalog(),
    }


def normalize_selection(value):
    # Do not add a field to legacy payloads: their durable hashes must stay stable.
    value = Selection.model_validate(value).model_dump(exclude_none=True)
    if set(value["models"]) != set(ROLES):
        raise ConfigurationError("configuration_roles_invalid")
    allowed = value["skills"]["allowed"]
    if len(set(allowed)) != len(allowed) or (
        value["skills"]["mode"] == "auto" and allowed
    ):
        raise ConfigurationError("skills_selection_invalid")
    value["skills"]["allowed"] = sorted(allowed)
    return value


def resolve_selection(value=None, *, supports_research_budget=True, report_policy_version=None):
    from deep_research.model_config import public_model_config
    from deep_research.skills_loader import SKILLS_METADATA, SKILLS_BODY

    directory = catalog()
    selection = normalize_selection(
        value
        or {
            "version": 1,
            "models": directory["defaults"],
            "skills": {"mode": "auto", "allowed": []},
        }
    )
    from deep_research.research_budget import budget_enabled, profile_snapshot
    requested_budget = selection.get("research_budget_profile")
    if requested_budget is not None and (not budget_enabled() or not supports_research_budget):
        raise ConfigurationError("research_budget_unsupported")
    if any(
        identifier not in {item["id"] for item in directory["models"]}
        for identifier in selection["models"].values()
    ):
        raise ConfigurationError("model_configuration_unknown")
    names = (
        sorted(SKILLS_BODY)
        if selection["skills"]["mode"] == "auto"
        else selection["skills"]["allowed"]
    )
    if any(name not in SKILLS_BODY for name in names):
        raise ConfigurationError("skill_configuration_unknown")
    provider = selection.get("tavily_provider", "official")
    if not any(item["id"] == provider and item["available"] for item in directory["tavily_providers"]):
        raise ConfigurationError("tavily_configuration_unavailable")
    definition = tavily_definition(provider)
    tavily_id = revision(definition)
    archive(tavily_id, definition)
    skills = {}
    for name in names:
        definition = {
            "kind": "skill",
            "metadata": next(item for item in SKILLS_METADATA if item["name"] == name),
            "body": SKILLS_BODY[name],
        }
        identifier = revision(definition)
        archive(identifier, definition)
        skills[name] = identifier
    snapshot = public_model_config(include_catalog=False)
    if report_policy_version is None:
        # Capability advertisement does not silently upgrade legacy payloads.
        snapshot.pop("report_policy_version", None)
    snapshot.update(
        configuration_version=1, selection=selection, skill_revisions=skills,
        tavily_config_id=tavily_id,
    )
    if report_policy_version is not None:
        if report_policy_version != REPORT_POLICY_VERSION:
            raise ConfigurationError("report_policy_version_unsupported")
        snapshot["report_policy_version"] = REPORT_POLICY_VERSION
    if supports_research_budget and budget_enabled():
        snapshot["research_budget"] = profile_snapshot(requested_budget or "standard")
        from deep_research.usage_accounting import configured_usage_rates
        if rates := configured_usage_rates():
            prices = {"kind": "pricing", "rates": rates}
            identifier = revision(prices)
            archive(identifier, prices)
            snapshot["research_budget"]["pricing_revision"] = identifier
    snapshot["models"] = [
        {
            "role": role,
            "config_id": identifier,
            **{
                key: archive(identifier)[key]
                for key in ("model", "provider", "max_tokens")
            },
        }
        for role, identifier in selection["models"].items()
    ]
    return snapshot


def validate_snapshot(snapshot):
    if snapshot.get("configuration_version") != 1:
        raise ConfigurationError("configuration_version_unsupported")
    if snapshot.get("report_policy_version") not in (None, REPORT_POLICY_VERSION):
        raise ConfigurationError("report_policy_version_unsupported")
    selection = normalize_selection(snapshot["selection"])
    from deep_research.research_budget import profile_snapshot
    budget = snapshot.get("research_budget")
    if budget is not None:
        if not isinstance(budget, dict) or budget.get("version") != 1:
            raise ConfigurationError("research_budget_version_unsupported")
        try:
            expected_budget = profile_snapshot(budget.get("profile"))
        except ValueError:
            raise ConfigurationError("research_budget_snapshot_mismatch") from None
        # A frozen policy remains valid when the entry point is disabled later.
        # Prices are independently archived and may be absent.
        actual_budget = {key: value for key, value in budget.items() if key != "pricing_revision"}
        if actual_budget != expected_budget or (
            selection.get("research_budget_profile") is not None
            and selection["research_budget_profile"] != budget.get("profile")
        ):
            raise ConfigurationError("research_budget_snapshot_mismatch")
        if "pricing_revision" in budget:
            identifier = budget["pricing_revision"]
            if not isinstance(identifier, str) or not identifier:
                raise ConfigurationError("pricing_snapshot_mismatch")
            prices = archive(identifier)
            if prices.get("kind") != "pricing" or not isinstance(prices.get("rates"), list):
                raise ConfigurationError("pricing_snapshot_mismatch")
    elif selection.get("research_budget_profile") is not None:
        raise ConfigurationError("research_budget_snapshot_mismatch")
    expected = [
        {
            "role": role,
            "config_id": identifier,
            **{
                key: archive(identifier)[key]
                for key in ("model", "provider", "max_tokens")
            },
        }
        for role, identifier in selection["models"].items()
    ]
    if sorted(expected, key=lambda item: item["role"]) != sorted(
        snapshot["models"], key=lambda item: item["role"]
    ):
        raise ConfigurationError("configuration_snapshot_mismatch")
    skills = snapshot["skill_revisions"]
    if (
        selection["skills"]["mode"] == "manual"
        and sorted(skills) != selection["skills"]["allowed"]
    ):
        raise ConfigurationError("skills_snapshot_mismatch")
    for name, identifier in skills.items():
        if archive(identifier).get("metadata", {}).get("name") != name:
            raise ConfigurationError("skills_snapshot_mismatch")
    if identifier := snapshot.get("tavily_config_id"):
        definition = archive(identifier)
        if (definition.get("kind") != "tavily"
                or definition.get("provider") != selection.get("tavily_provider", "official")):
            raise ConfigurationError("tavily_snapshot_mismatch")
    elif selection.get("tavily_provider") is not None:
        raise ConfigurationError("tavily_snapshot_mismatch")


@contextmanager
def configuration_scope(snapshot):
    if snapshot and snapshot.get("configuration_version") == 1:
        validate_snapshot(snapshot)
    else:
        snapshot = None
    token = _active.set(snapshot)
    try:
        yield
    finally:
        _active.reset(token)


def configured_node(function):
    from deep_research.activity_events import capture_activity
    from deep_research.usage_accounting import usage_scope
    if inspect.iscoroutinefunction(function):

        @wraps(function)
        async def async_node(state):
            with configuration_scope(state.get("effective_config")), capture_activity(state, function.__name__), usage_scope(state, function.__name__):
                return await function(state)

        return async_node

    @wraps(function)
    def sync_node(state):
        with configuration_scope(state.get("effective_config")), capture_activity(state, function.__name__), usage_scope(state, function.__name__):
            return function(state)

    return sync_node


def active_model_revision(role):
    snapshot = _active.get()
    return (snapshot["selection"]["models"] if snapshot else _defaults).get(role)


def active_tavily_revision():
    snapshot = _active.get()
    return snapshot.get("tavily_config_id") if snapshot else None


def active_research_budget():
    """Return the frozen policy without adding one to historical executions."""
    snapshot = _active.get()
    return deepcopy(snapshot.get("research_budget")) if snapshot else None


def selected_tavily_client(fallback, *, asynchronous=False):
    """Use this run's archived endpoint and its own current backend credential."""
    snapshot = _active.get()
    identifier = snapshot.get("tavily_config_id") if snapshot else None
    if identifier is None:
        return fallback
    definition = archive(identifier)
    credential = os.getenv(definition["key_env"])
    if not credential:
        raise ConfigurationError("tavily_credential_unavailable")
    if (not asynchronous and fallback.base_url == definition["base_url"] and fallback.api_key == credential):
        return fallback
    from tavily import AsyncTavilyClient, TavilyClient

    client_type = AsyncTavilyClient if asynchronous else TavilyClient
    return client_type(api_key=credential, api_base_url=definition["base_url"])


def selected_model(role, fallback, *, tools=None, retry=False):
    snapshot = _active.get()
    if snapshot is None:
        return fallback
    identifier = snapshot["selection"]["models"][role]
    if identifier == _defaults.get(role) and fallback is not None:
        return fallback
    definition = archive(identifier)
    tool_names = tuple(getattr(tool, "name", None) or str(tool) for tool in tools or ())
    key = (role, identifier, retry, tool_names)
    with _lock:
        if key not in _models:
            from deep_research.model_config import (
                get_agent_rate_limiter,
                init_configured_chat_model,
            )
            from deep_research.model_transport import is_grok_model

            kwargs = {
                "model": definition["model"],
                "model_provider": definition["provider"],
                "temperature": definition["temperature"],
            }
            if role == "SCOPING" or (
                role in {"SUPERVISOR", "RESEARCHER", "COMPRESSION", "SUMMARIZATION"}
                and definition["provider"] in REASONING_PROVIDERS
            ):
                kwargs["max_retries"] = 0
            if definition["base_url"]:
                kwargs["base_url"] = definition["base_url"]
            if credential := os.getenv(definition["key_env"]):
                kwargs["api_key"] = credential
            elif definition["provider"] == "openai-responses":
                raise ConfigurationError("model_credential_unavailable")
            if definition["max_tokens"] is not None:
                kwargs["max_tokens"] = definition["max_tokens"]
            if (effort := definition.get("reasoning_effort")) is not None:
                kwargs["reasoning_effort"] = effort
            if role in ("RESEARCHER", "SUMMARIZATION", "COMPRESSION"):
                kwargs["rate_limiter"] = get_agent_rate_limiter()
            if role == "SUMMARIZATION" and (strategy := definition.get("summary_strategy")):
                kwargs["metadata"] = {"structured_output_strategy": strategy}
            # An absent effort in a legacy revision must stay absent.
            model = init_configured_chat_model(**kwargs, from_archive=True)
            if tools is not None:
                model = model.bind_tools(tools)
            if retry and definition["provider"] not in REASONING_PROVIDERS and not is_grok_model(model):
                model = model.with_retry(
                    stop_after_attempt=3, wait_exponential_jitter=True
                )
            _models[key] = model
        return _models[key]


def active_skills():
    snapshot = _active.get()
    if snapshot is None:
        return None
    return {
        name: archive(identifier)
        for name, identifier in snapshot["skill_revisions"].items()
    }


def with_skill_revision(snapshot, name, definition):
    """Return an isolated snapshot without changing defaults or saved runs."""
    validate_snapshot(snapshot)
    if name not in snapshot["skill_revisions"] or definition.get("metadata", {}).get("name") != name:
        raise ConfigurationError("skill_override_not_allowed")
    identifier = revision(definition)
    archive(identifier, definition)
    isolated = deepcopy(snapshot)
    isolated["skill_revisions"][name] = identifier
    validate_snapshot(isolated)
    return isolated
