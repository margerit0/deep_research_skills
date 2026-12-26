"""Manage local, single-round Skill experiments without exposing server paths."""

import json
import os
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import UUID, uuid4

from pydantic import Field, ValidationError

from deep_research import skill_evolution_runner as runner
from deep_research.run_configuration import archived_skills, revision
from deep_research.skill_evolution import (
    EVOLUTION_SKILLS,
    Budget,
    Contract,
    Dataset,
    Digest,
    Gates,
    Manifest,
    SkillName,
    Split,
    skill_definition,
)
from deep_research.skill_evolution_accounting import Accounting, import_accounting
from deep_research.skill_evolution_store import (
    Store,
    promote,
    rollback,
    safe_error,
    secret_check,
)

SKILLS_DIR = Path(__file__).parent / "skills"
SPLITS = ("development", "selection", "final")
EXTERNAL = ("development", "diagnose", "generate", "selection", "final")
_lock = threading.RLock()
_running: set[tuple[str, str]] = set()


class WorkspaceError(Exception):
    """Return a stable public error code without exception text."""

    def __init__(self, code, status=409):
        """Bind a public reason and HTTP status."""
        self.code, self.status = code, status


class Create(Contract):
    """Accept only public inputs. Capture all private configuration locally."""

    name: str = Field(min_length=1, max_length=80)
    skill: SkillName
    parent_revision: Digest
    datasets: dict[Split, dict]
    budget: Budget
    gates: Gates


class Stage(Contract):
    """Require individual opt-in for each external stage."""

    action: Literal["development", "diagnose", "generate", "selection", "final"]
    allow_external: Literal[True]


class Confirm(Contract):
    """Bind operator confirmation to the reviewed candidate."""

    action: Literal["freeze", "promote", "rollback"]
    candidate: Literal["1", "2"]
    confirm_revision: Digest


class Account(Contract):
    """Attach one attested result-specific supplement."""

    action: Literal["account"]
    accounting: Accounting


def root():
    """Keep all web experiments separate from arbitrary CLI directories."""
    return Path(os.getenv("ATLAS_SKILL_EVOLUTION_DIR") or runner.ROOT / ".local/skill-evolution")


def production_file(skill: SkillName) -> Path:
    """Resolve a fixed built-in target, never an operator-supplied path."""
    if skill not in EVOLUTION_SKILLS:
        raise WorkspaceError("invalid_request", 400)
    return SKILLS_DIR / f"{skill}.md"


def production_revision(skill: SkillName):
    """Return no revision if the file no longer has valid Skill content."""
    try:
        return revision(skill_definition(production_file(skill).read_text(encoding="utf-8"), skill=skill))
    except (OSError, ValueError):
        return None


def library():
    """Keep the effective process version distinct from disk and archived revisions."""
    from deep_research.skills_loader import SKILLS_BODY, SKILLS_METADATA

    history = archived_skills()
    skills = []
    for meta in SKILLS_METADATA:
        name = meta["name"]
        current = {"kind": "skill", "metadata": meta, "body": SKILLS_BODY[name]}
        active = revision(current)
        versions = {active: current["body"]}
        disk = active
        if name in EVOLUTION_SKILLS:
            disk = production_revision(name)
            if disk and disk != active:
                versions[disk] = skill_definition(production_file(name).read_text(encoding="utf-8"), skill=name)["body"]
        for key, item in history:
            if item["metadata"]["name"] == name:
                versions[key] = item["body"]
        skills.append({**meta, "active": active, "disk": disk, "evolvable": name in EVOLUTION_SKILLS,
                       "versions": [{"revision": key, "body": body} for key, body in versions.items()]})
    experiments, unreadable = [], 0
    for path in root().glob("*/evolution.sqlite3"):
        try:
            store = open_experiment(UUID(path.parent.name))
            experiments.append(summary(store))
        except (ValueError, WorkspaceError, OSError, sqlite3.Error, KeyError):
            unreadable += 1
    return {"skills": skills, "experiments": sorted(experiments, key=lambda e: e["created"], reverse=True),
            "unreadable": unreadable}


def open_experiment(identifier: UUID):
    """Only open existing web ledgers with a canonical UUID and matching identity."""
    path = root() / str(identifier)
    if path.resolve().parent != root().resolve() or not (path / "evolution.sqlite3").is_file():
        raise WorkspaceError("not_found", 404)
    store = Store(path)
    if store.manifest.experiment_id != str(identifier) or "workspace" not in store.names():
        raise WorkspaceError("not_found", 404)
    return store


def create(data: Create):
    """Validate independent inputs before publishing a complete local directory."""
    if not data.name.strip() or set(data.datasets) != set(SPLITS):
        raise WorkspaceError("invalid_request", 400)
    registered = {}
    for split in SPLITS:
        try:
            registered[split] = Dataset.model_validate(runner.dataset_registry(data.datasets[split]))
        except (TypeError, ValueError, KeyError, RecursionError):
            raise WorkspaceError(f"invalid_{split}", 400) from None
    if production_revision(data.skill) != data.parent_revision:
        raise WorkspaceError("version_changed")
    try:
        config = runner.capture_configuration(running_server=True)
    except Exception:
        raise WorkspaceError("configuration_unavailable", 503) from None
    if config["configuration"]["skill_revisions"].get(data.skill) != data.parent_revision:
        raise WorkspaceError("version_changed")
    identifier = str(uuid4())
    try:
        manifest = Manifest(experiment_id=identifier, skill=data.skill, datasets=registered, budget=data.budget,
                            gates=data.gates, parent_revision=data.parent_revision, **config)
    except ValidationError:
        raise WorkspaceError("overlap", 400) from None
    base = root()
    base.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=base) as temp:
        folder = Path(temp) / identifier
        store = Store(folder)
        store.initialize(manifest, production_file(data.skill).read_text(encoding="utf-8"))
        for split, payload in data.datasets.items():
            (folder / f"{split}.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        store.put("workspace", {"name": data.name.strip(), "created": datetime.now(UTC).isoformat()})
        folder.rename(base / identifier)
    return {"id": identifier}


def summary(store):
    """Derive the next possible operation from durable records, never from a client cursor."""
    manifest = store.manifest
    identifier = manifest.experiment_id
    with _lock:
        names = set(store.names())
        running = _running.copy()
    state = "ready"
    for stage in ("development", "diagnose", "generate", "selection", "freeze", "final", "promote", "rollback"):
        if stage == "freeze":
            if "frozen" not in names:
                break
        elif stage in ("promote", "rollback"):
            key = "promotion" if stage == "promote" else stage
            if key + "_completed" not in names:
                if key in names:
                    state = "interrupted"
                elif stage == "rollback":
                    state = "promoted"
                break
            if stage == "rollback":
                state = "rolled_back"
        elif f"done/{stage}" not in names:
            if f"failed/{stage}" in names:
                state = "failed"
            elif f"started/{stage}" in names:
                state = "running" if (identifier, stage) in running else "interrupted"
            break
        elif stage == "generate" and not any(n.startswith("candidate/") for n in names):
            state = "no_candidate"
            break
    return {**store.get("workspace"), "id": identifier, "skill": manifest.skill, "state": state, "stage": stage}


def detail(store):
    """Project public results, validated pairs and accounting bindings for the UI."""
    manifest = store.manifest
    info = summary(store)
    names = set(store.names())
    frozen = store.get("frozen")["candidate_id"] if "frozen" in names else None
    candidates = []
    for name in store.names("candidate/"):
        key = name.split("/")[1]
        decisions = {}
        for split in ("selection", "final"):
            if f"done/{split}" in names and (split != "final" or key == frozen):
                decisions[split] = runner.compare(store, key, split).model_dump()
        candidates.append({**store.get(name), "id": key, "decisions": decisions})
    results = []
    for row in runner.attempts(store):
        name = f"result/{row.run_id}"
        digest = revision(store.get(name)) if name in names else None
        results.append({**row.model_dump(exclude={"evidence", "feedback"}),
                        "feedback": [item.model_dump(exclude={"value"}) for item in row.feedback],
                        "result_digest": digest, "accounted": f"accounting/{row.run_id}" in names})
    return {
        **info, "parent_revision": manifest.parent_revision, "disk": production_revision(manifest.skill),
        "budget": manifest.budget.model_dump(), "gates": manifest.gates.model_dump(),
        "datasets": {k: {"dataset_id": v.dataset_id, "version": v.version, "count": len(v.examples)}
                     for k, v in manifest.datasets.items()},
        "hypotheses": store.get("diagnosis")["hypotheses"] if "diagnosis" in names else [],
        "rejected": [store.get(n) for n in sorted(names) if n.startswith("candidate_rejected/")],
        "failure": store.get("failed/" + info["stage"]) if info["state"] == "failed" else None,
        "candidates": candidates, "frozen": frozen, "attempts": results,
    }


def _perform(store, stage, identifier):
    try:
        if stage == "diagnose":
            runner.analysis(store)
        elif stage == "generate":
            runner.candidates(store)
        else:
            runner.evaluate(store, stage, store.root / f"{stage}.json")
        store.put(f"done/{stage}", True)
    except Exception as exc:
        store.put(f"failed/{stage}", safe_error(exc))
    finally:
        with _lock:
            _running.discard((identifier, stage))


def _launch(store, stage, identifier):
    try:
        runner.verify_implementation(store.manifest)
    except ValueError:
        raise WorkspaceError("implementation_changed") from None
    store.put(f"started/{stage}", True)
    _running.add((identifier, stage))
    try:
        threading.Thread(target=_perform, args=(store, stage, identifier), daemon=True).start()
    except Exception:
        _running.discard((identifier, stage))
        store.put(f"failed/{stage}", {"category": "worker_unavailable"})
        raise


def act(store, command: Stage | Confirm | Account):
    """Serialize state checks and file changes across local workbench requests."""
    with _lock:
        info = summary(store)
        stage = info["stage"]
        if info["state"] not in ("ready", "promoted"):
            raise WorkspaceError("stage_closed")
        if isinstance(command, Account):
            if stage not in ("freeze", "promote"):
                raise WorkspaceError("stage_closed")
            try:
                payload = command.accounting.model_dump()
                secret_check(payload)
                import_accounting(store, payload)
            except (ValueError, sqlite3.IntegrityError):
                raise WorkspaceError("invalid_accounting", 400) from None
            return
        if command.action != stage:
            raise WorkspaceError("stage_closed")
        if isinstance(command, Stage):
            _launch(store, stage, info["id"])
            return
        if f"candidate/{command.candidate}" not in store.names():
            raise WorkspaceError("version_changed")
        candidate = store.get(f"candidate/{command.candidate}")
        if candidate["revision"] != command.confirm_revision:
            raise WorkspaceError("version_changed")
        if stage == "freeze":
            if runner.compare(store, command.candidate).status != "pass":
                raise WorkspaceError("gates_failed")
            runner.freeze(store, command.candidate)
            return
        if store.get("frozen")["candidate_id"] != command.candidate:
            raise WorkspaceError("version_changed")
        expected = candidate["parent_revision"] if stage == "promote" else candidate["revision"]
        if production_revision(info["skill"]) != expected:
            raise WorkspaceError("version_changed")
        target = production_file(info["skill"])
        if stage == "promote":
            decision = runner.compare(store, command.candidate, "final")
            if decision.status != "pass":
                raise WorkspaceError("gates_failed")
            promote(store, target, candidate, decision.model_dump())
        else:
            rollback(store, target)
