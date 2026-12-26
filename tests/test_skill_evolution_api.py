"""Local workbench contracts with isolated storage and no live model calls."""

import threading
import time
from types import SimpleNamespace
from uuid import UUID

import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient

from deep_research import model_config, run_configuration, structured_output_fallback
from deep_research import skill_evolution_runner as runner
from deep_research import skill_evolution_workspace as workspace
from deep_research.skill_evolution import (
    EVOLUTION_SKILLS,
    POLICY,
    SKILL,
    Diagnosis,
    revision,
    skill_definition,
    validate_diagnosis,
)
from deep_research.skill_evolution_api import routes

BASE = "/atlas/skill-evolution"
EXPERIMENTS = BASE + "/experiments"


@pytest.fixture
def client(tmp_path, monkeypatch):
    for name in EVOLUTION_SKILLS:
        (tmp_path / f"{name}.md").write_bytes(workspace.production_file(name).read_bytes())
    monkeypatch.setattr(workspace, "SKILLS_DIR", tmp_path)
    monkeypatch.setenv("ATLAS_SKILL_EVOLUTION_DIR", str(tmp_path / "web"))
    monkeypatch.setenv("ATLAS_SKILL_EVOLUTION_ENABLED", "true")
    monkeypatch.setenv("TAVILY_API_KEY", "unit-test-only-credential")
    monkeypatch.setenv("ATLAS_MODEL_CATALOG", "[]")
    monkeypatch.setattr(run_configuration, "archive_path", lambda: tmp_path / "archive.sqlite3")
    monkeypatch.setattr(run_configuration, "_defaults", {})
    monkeypatch.setattr(run_configuration, "_definitions", {})
    for role in run_configuration.ROLES:
        run_configuration.register_model(role, {"model": "unit", "provider": "openai", "max_tokens": 90},
                                         "https://unit.invalid")
    monkeypatch.setattr(model_config, "get_chat_model", lambda role: SimpleNamespace(model_name=role, max_tokens=50))
    with TestClient(Starlette(routes=routes), base_url="http://127.0.0.1", client=("127.0.0.1", 5000)) as http:
        yield http


def payload(skill=SKILL):
    return {
        "name": "方法测试", "skill": skill, "parent_revision": workspace.production_revision(skill),
        "datasets": {s: {"dataset_id": s, "version": "v1", "examples": [
            {"id": s, "inputs": {"research_topic": "private-" + s}, "reference_outputs": {"criteria": ["unit"]}}
        ]} for s in workspace.SPLITS},
        "budget": {"max_skill_chars": 12000, "max_output_chars": 5000, "max_tokens": 10000,
                   "max_searches": 3, "max_seconds": 100, "max_failures": 0, "recursion_limit": 20},
        "gates": {"coverage_gain": 0.1, "support_floor": 0.8, "max_regression": 0.05},
    }


def create(client, skill=SKILL):
    response = client.post(EXPERIMENTS, json=payload(skill))
    assert response.status_code == 201, response.text
    return EXPERIMENTS + "/" + response.json()["id"]


def test_catalog_and_isolation(client, monkeypatch):
    for _ in range(2):
        path = create(client)
        assert set(run_configuration.catalog()["defaults"]) == set(run_configuration.ROLES)
        assert "private-final" not in client.get(path).text
    index = client.get(BASE)
    assert index.headers["cache-control"] == "no-store"
    assert len(index.json()["experiments"]) == 2
    assert "https://unit.invalid" not in index.text and "unit-test-only-credential" not in index.text
    assert {s["name"] for s in index.json()["skills"] if s["evolvable"]} == {
        "product-comparison", "academic-research", "news-timeline", "people-research",
    }
    assert client.post(EXPERIMENTS, json={**payload(), "skill": "../other"}).status_code == 400
    assert client.post(EXPERIMENTS, json={**payload(), "skill": "people-research"}).status_code == 409
    assert client.get(BASE, headers={"origin": "https://unit.invalid"}).status_code == 403
    assert client.post(EXPERIMENTS, json={**payload(), "path": "../test"}).status_code == 400
    data = payload()
    data["datasets"]["final"] = data["datasets"]["selection"]
    assert client.post(EXPERIMENTS, json=data).json()["reason"] == "overlap"
    data = payload()
    data["datasets"]["selection"]["examples"][0]["reference_outputs"] = {}
    assert client.post(EXPERIMENTS, json=data).json()["reason"] == "invalid_selection"
    monkeypatch.setenv("ATLAS_SKILL_EVOLUTION_ENABLED", "false")
    assert client.get(BASE).status_code == 403


def test_external_stage_once_and_failure(client, monkeypatch):
    started, release = threading.Event(), threading.Event()

    def batch(store, split, path):
        assert split == "development" and path == store.root / "development.json"
        started.set()
        release.wait(5)
        raise ValueError("provider-private-error")

    monkeypatch.setattr(runner, "evaluate", batch)
    path = create(client)
    action = path + "/actions"
    request = {"action": "development", "allow_external": True}
    assert client.post(action, json={"action": "development"}).status_code == 403
    assert client.post(action, json={**request, "action": "final"}).status_code == 409
    assert not started.is_set()
    assert client.post(action, json=request).status_code == 202
    assert started.wait(3)
    assert client.get(path).json()["state"] == "running"
    assert client.post(action, json=request).status_code == 409

    assert "provider-private-error" not in client.get(path + "/report").text
    release.set()
    for _ in range(100):
        if client.get(path).json()["state"] == "failed":
            break
        time.sleep(0.02)
    result = client.get(path)
    assert result.json()["state"] == "failed" and "provider-private-error" not in result.text
    assert "failed/development" in client.get(path + "/report").text
    assert client.post(action, json=request).status_code == 409


def test_interrupted_attempt_never_resubmitted(client):
    path = create(client)
    store = workspace.open_experiment(UUID(path.split("/")[-1]))
    store.put("started/development", True)
    assert client.get(path).json()["state"] == "interrupted"
    assert client.post(path + "/actions", json={"action": "development", "allow_external": True}).status_code == 409


def register_results(store, candidate, split):
    manifest = store.manifest
    for arm in ("baseline", "1"):
        doc = store.get("parent") if arm == "baseline" else candidate["document"]
        body = skill_definition(doc)["body"]
        key = revision(skill_definition(doc))
        run = split + arm
        evidence = {"experiment_id": manifest.experiment_id, "run_id": run, "example_id": split,
                    "split": split, "dataset_id": split, "dataset_version": "v1",
                    "example_digest": manifest.datasets[split].examples[split], "task": "unit",
                    "user_requirements": "", "constraints": {}, "skill_body": body, "skill_revision": key,
                    "loaded_skills": [manifest.skill], "source_evidence": [], "compressed_research": "unit",
                    "versions": runner.versions(manifest), "trace_complete": True,
                    "tools": [{"name": "load_skill", "input": {"skill_name": manifest.skill}, "output": body, "status": "complete"}]}
        row = {"run_id": run, "example_id": split, "split": split, "arm": arm, "status": "complete",
               "skill_revision": key, "violations": [], "output_chars": 4, "evidence": evidence,
               "statistics": {"tokens": None if run == "selection1" else 100, "searches": 0, "seconds": 1, "failures": 0},
               "feedback": [{"key": "criteria_coverage_score", "score": 0 if arm == "baseline" else 0.7},
                            {"key": "citation_grounding_score", "score": 1}, {"key": "source_support_score", "score": 1}]}
        store.put("attempt/" + run, row)
        store.put("result/" + run, row)
    store.put("done/" + split, True)


@pytest.mark.parametrize("target", EVOLUTION_SKILLS)
def test_real_gates_accounting_promotion_and_rollback(client, target):
    path = create(client, target)
    production = workspace.production_file(target)
    others = {workspace.production_file(k): workspace.production_file(k).read_bytes()
              for k in EVOLUTION_SKILLS if k != target}
    store = workspace.open_experiment(UUID(path.split("/")[-1]))
    assert store.manifest.skill == target
    assert client.get(BASE).json()["experiments"][0]["skill"] == target
    for stage in ("development", "diagnose", "generate"):
        store.put("done/" + stage, True)
    parent = store.get("parent")
    document = parent + "\n" + POLICY
    key = revision(skill_definition(document))
    candidate = {"hypothesis_id": "h", "document": document, "rationale": "unit", "expected_improvements": ["unit"],
                 "impact_scope": ["unit"], "parent_revision": store.manifest.parent_revision, "revision": key,
                 "diff": "+" + POLICY, "diagnosis_digest": "a" * 64}
    store.put("candidate/1", candidate)
    register_results(store, candidate, "selection")
    action = path + "/actions"
    freeze = {"action": "freeze", "candidate": "1", "confirm_revision": key}
    detail = client.get(path).json()
    assert detail["skill"] == target
    assert detail["candidates"][0]["decisions"]["selection"]["status"] == "insufficient_evidence"
    assert client.post(action, json=freeze).json()["reason"] == "gates_failed"
    record = next(r for r in detail["attempts"] if r["run_id"] == "selection1")
    account = {"action": "account", "accounting": {
        "run_id": "selection1", "result_digest": record["result_digest"], "source_artifact_sha256": "a" * 64,
        "source_description": "unit", "attested_by": "operator", "includes_all_retries_and_judges": True,
        "requests": [{"request_id": "one", "kind": "model", "failed": False, "tokens": 50}]}}
    assert client.post(action, json=account).is_success
    assert client.post(action, json=account).status_code == 400
    assert client.post(action, json=freeze).is_success
    assert client.post(action, json=freeze).status_code == 409
    register_results(store, candidate, "final")
    assert client.get(path + "/report").text.startswith("# Skill evolution")
    promote = {**freeze, "action": "promote"}
    assert client.post(action, json={**promote, "confirm_revision": "b" * 64}).status_code == 409
    assert client.post(action, json=promote).is_success
    assert workspace.production_revision(target) == key
    assert all(file.read_bytes() == original for file, original in others.items())
    assert '"path":' not in client.get(path + "/report").text
    skill = next(s for s in client.get(BASE).json()["skills"] if s["name"] == target)
    assert skill["active"] != key and skill["disk"] == key
    revert = {**freeze, "action": "rollback"}
    production.write_text(document + "edit", encoding="utf-8")
    assert client.post(action, json=revert).status_code == 409
    production.write_text(document, encoding="utf-8")
    assert client.post(action, json=revert).is_success
    assert production.read_text(encoding="utf-8") == parent
    assert all(file.read_bytes() == original for file, original in others.items())
    assert client.post(action, json=revert).status_code == 409
    assert client.get(path).json()["state"] == "rolled_back"


@pytest.mark.parametrize("skill", EVOLUTION_SKILLS)
def test_diagnosis_and_generation_use_only_target_evidence(client, monkeypatch, skill):
    store = workspace.open_experiment(UUID(create(client, skill).split("/")[-1]))
    manifest = store.manifest
    other = next(k for k in EVOLUTION_SKILLS if k != skill)
    parent = store.get("parent")
    body = skill_definition(parent)["body"]
    evidence = runner.Evidence(
        experiment_id=manifest.experiment_id, run_id="run", example_id="development",
        split="development", dataset_id="development", dataset_version="v1",
        example_digest=manifest.datasets["development"].examples["development"],
        task="unit", user_requirements="", constraints={}, skill_revision=manifest.parent_revision,
        skill_body=body, loaded_skills=[skill], versions=runner.versions(manifest),
        tools=[{"name": "load_skill", "input": {"skill_name": skill}, "status": "complete", "output": body}],
        source_evidence=[], compressed_research="unit", trace_complete=True,
        feedback=[{"key": "criteria_coverage_score", "score": 0.5,
                   "value": {"individual_evaluations": [{"criteria": "unit", "captured": False}]}}],
    )
    runner.collect(store, [evidence.model_dump()])
    diagnosis = Diagnosis(evidence_digest=revision([evidence.model_dump()]), hypotheses=[{
        "id": "h", "cause": "skill_content", "hypothesis": "unit", "evidence_refs": ["run/skill_body", "run/feedback"],
        "counterevidence": ["unit"], "validation": ["unit"],
    }])
    with pytest.raises(ValueError, match="loaded body"):
        validate_diagnosis(diagnosis, [evidence], other)

    def substitute(_model, schema, prompt):
        assert skill in prompt and other not in prompt
        if schema is Diagnosis:
            return diagnosis
        draft = {"document": parent + "\n" + POLICY, "hypothesis_id": "h", "rationale": "unit",
                 "expected_improvements": ["test"], "impact_scope": ["test"]}
        invalid = draft["document"].replace("name: " + skill, "name: " + other)
        if skill == "people-research":
            invalid = "\n".join(line for line in draft["document"].splitlines() if "隐私边界" not in line)
        return schema(candidates=[draft, {**draft, "document": invalid}])

    monkeypatch.setattr(runner, "load_environment", lambda: None)
    monkeypatch.setattr(runner, "judge_model", lambda _: object())
    monkeypatch.setattr(structured_output_fallback, "invoke_with_structured_output_fallback", substitute)
    runner.analysis(store)
    runner.candidates(store)
    assert store.names("candidate/") == ["candidate/1"]
    assert "candidate_rejected/2" in store.names()
    candidate = skill_definition(store.get("candidate/1")["document"], skill=skill)
    snapshot = run_configuration.with_skill_revision(manifest.configuration, skill, candidate)
    assert snapshot["skill_revisions"] == {**manifest.configuration["skill_revisions"], skill: revision(candidate)}
