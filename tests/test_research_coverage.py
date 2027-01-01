"""Offline coverage judgments, exact excerpt binding and replay invariants."""

from copy import deepcopy
import pytest


def test_t45_same_decision_material_boundary_binds_a_service_gap():
    from tests.comparison_direction_fixtures import native_gap_state
    from deep_research.agent_tool_calls import ToolBatch
    from deep_research.multi_agent_supervisor import admitted_delegations
    from deep_research.research_admission import admitted_gap
    state, finding, call = native_gap_state()
    row = state["research_coverage"]["directions"][1]
    assert row["status"] == "limited" and len(row["active_gaps"]) == 1
    gap = row["active_gaps"][0]
    assert gap["gap_id"] != "native-check" and gap["object_id"] == "claude"
    assert gap["public_evidence"][0]["role"] == "integration_guide"
    batch, admitted, rejected = admitted_delegations(state, ToolBatch([call]), 2, None)
    assert len(admitted) == 1 and not rejected
    assert admitted[0]["args"]["gap_id"] == gap["gap_id"] and "gap_ref" not in admitted[0]["args"]
    assert admitted_gap(state, admitted[0])["gap_id"] == gap["gap_id"]
    assert batch.plans[call["id"]]["delegation"]["object_ids"] == ["claude"]


@pytest.mark.parametrize("problem", ["forged_id_with_valid_reason", "wrong_task_object"])
def test_t46_exact_gap_identity_and_task_object_are_required(problem):
    from tests.comparison_direction_fixtures import native_gap_state
    from deep_research.research_admission import admitted_gap
    state, _, call = native_gap_state()
    gap = state["research_coverage"]["directions"][1]["active_gaps"][0]
    call["args"].pop("gap_ref")
    call["args"].update(gap_id=gap["gap_id"], evidence_gap=gap["reason"],
                        direction_ids=[state["research_coverage"]["directions"][1]["id"]])
    if problem == "forged_id_with_valid_reason":
        call["args"]["gap_id"] = "forged-gap"
    else:
        call["args"]["object_ids"] = ["orca"]
    assert admitted_gap(state, call) is None


@pytest.mark.parametrize("problem", ["text", "forged", "unshown", "additional", "pending", "wrong_object", "ambiguous", "closed"])
def test_t46_t47_unverified_or_closed_gaps_do_not_authorize_work(problem):
    from tests.comparison_direction_fixtures import native_gap_state
    from deep_research.agent_tool_calls import ToolBatch
    from deep_research.multi_agent_supervisor import admitted_delegations
    from deep_research.research_budget import validate_coverage
    state, finding, call = native_gap_state()
    if problem == "text":
        call["args"].pop("gap_ref")
        call["args"]["evidence_gap"] = finding["gaps"][0]["reason"]
        state["research_coverage"] = validate_coverage({**state, "research_coverage": {}}, [])
    elif problem == "forged":
        call["args"]["gap_ref"] = "other-research"
    elif problem == "ambiguous":
        state["research_coverage"]["gap_bindings"].append({**state["research_coverage"]["gap_bindings"][0], "gap_id": "different"})
    elif problem == "closed":
        state["research_coverage"]["gap_bindings"] = []
    else:
        gap = finding["gaps"][0]
        if problem == "unshown":
            gap["evidence"][0]["material_id"] = "forged-material"
        elif problem == "additional":
            gap["necessity"] = "additional"
        elif problem == "pending":
            gap["category"] = "pending"
        elif problem == "wrong_object":
            gap["object_id"] = "not-selected"
        state["research_coverage"] = validate_coverage({**state, "research_coverage": {}}, [finding])
    _, admitted, rejected = admitted_delegations(state, ToolBatch([call]), 2, None)
    assert not admitted and len(rejected) == 1
import hashlib
import json

import pytest


def test_e22_question_evidence_is_shared_only_with_its_actual_task_questions():
    from tests.question_plan_fixtures import evidence_state
    state, findings = evidence_state()
    result = validate_coverage(state, findings)
    assert [row["status"] for row in result["directions"]] == ["confirmed", "confirmed", "pending"]
    assert not result["complete"] and len(state["sources"]) == 1
    assert not result["directions"][2]["support"] and not result["directions"][2]["active_gaps"]
    refs = [ref for row in result["directions"][:2] for item in row["support"] for ref in item["evidence"]]
    assert {(ref["url"], ref["body_sha256"]) for ref in refs} == {(state["sources"][0]["url"], state["sources"][0]["body_sha256"])}
    replayed = validate_coverage({**state, "research_coverage": result}, findings)
    assert replayed == result


def test_e23_two_tasks_keep_distinct_source_versions_after_reorder_and_replay():
    from tests.question_plan_fixtures import evidence_state
    state, findings = evidence_state()
    page = deepcopy(state["sources"][0])
    page.update(text="Alpha and Beta Desktop support this interface only after the version-specific exception is resolved.")
    page.update(body_sha256=digest(page["text"]), text_sha256=digest(page["text"]), body_characters=len(page["text"]), end=len(page["text"]))
    second = deepcopy(state["task_records"][0])
    q2 = state["research_constraints"]["accepted_scope"]["questions"][1]
    second.update(task_id="exception-task", question_ids=[q2["id"]], direction_ids=[q2["id"]], dimensions=[q2["text"]])
    second["result"].update(sources=[page], source_evidence=[page])
    state["task_records"].append(second)
    state["source_evidence"].append(page)
    other = deepcopy(findings[1])
    other.update(decision_id="version-exception", judgment="该版本有不同适用前提")
    for item in other["support"]:
        item.update(judgment="该版本必须满足已列例外条件", evidence=[{key: page[key] for key in ("url", "body_sha256", "start", "end", "text_sha256")}])
    result = validate_coverage(state, [*findings[:2], other])
    versions = {ref["body_sha256"] for item in result["directions"][1]["support"] for ref in item["evidence"]}
    assert versions == {state["sources"][0]["body_sha256"], page["body_sha256"]}
    state["task_records"].reverse()
    state["source_evidence"].reverse()
    assert validate_coverage({**state, "research_coverage": result}, []) == result

from deep_research.research_budget import confirmed_directions, coverage_prompt, profile_snapshot, validate_coverage


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def capture(url, text, title="Conditions"):
    return {"url": url, "title": title, "research_id": "coverage-research", "retrieval": "search",
            "body_kind": "raw_content", "body_sha256": digest(text), "body_characters": len(text),
            "start": 0, "end": len(text), "text": text, "text_sha256": digest(text), "truncated": False}


def coverage_state():
    pages = [capture("https://example.org/alpha?edition=3", "Alpha supports a standalone workflow, only in version 3."),
             capture("https://example.org/beta?edition=3", "Beta Desktop supports parallel tasks, only for supported agents."),
             capture("https://example.org/required?edition=3", "Alpha and Beta Desktop require the stable version.")]
    scope = {"version": 1, "research_id": "coverage-research",
             "objects": [{"id": "alpha", "name": "Alpha", "urls": [pages[0]["url"]]},
                         {"id": "beta-desktop", "name": "Beta Desktop", "urls": [pages[1]["url"]]}],
             "directions": [{"id": "comparison", "text": "定位与运行形态", "object_ids": ["alpha", "beta-desktop"],
                             "dimensions": ["定位", "运行形态"]}],
             "required_pages": [pages[2]["url"]], "locator_pages": [pages[0]["url"], pages[1]["url"]],
             "excluded": ["展开 Beta Terminal"], "excluded_objects": ["Beta Terminal"]}
    tasks = [{"task_id": f"task-{index}", "research_id": "coverage-research", "round": 1,
              "tool_call_id": f"call-{index}", "status": "completed", "direction_ids": ["comparison"],
              "object_ids": ["alpha", "beta-desktop"], "dimensions": ["定位", "运行形态"],
              "research_topic": "核对 Alpha 与 Beta Desktop 的定位和运行形态",
              "result": {"sources": [page], "source_evidence": [page],
                         "compressed_research": "已取得材料 [1] " + page["url"]}}
             for index, page in enumerate(pages, 1)]
    return {"research_id": "coverage-research", "research_constraints": {"required_skills": [],
            "allowed_source_urls": None, "accepted_scope": scope}, "source_evidence": pages,
            "sources": pages, "task_records": tasks,
            "effective_config": {"research_budget": profile_snapshot("standard")}}


def decision(state, identity="complete"):
    support = []
    for index, object_id in enumerate(("alpha", "beta-desktop")):
        page = state["source_evidence"][index]
        for dimension in ("定位", "运行形态"):
            support.append({"object_id": object_id, "dimension": dimension, "judgment": "已逐项核对对象及必要限定。",
                            "evidence": [{"url": page["url"], "body_sha256": page["body_sha256"],
                                          "start": 0, "end": len(page["text"]), "text_sha256": digest(page["text"])}]})
    return [{"direction_id": "comparison", "decision_id": identity, "judgment": "已明确回答两个对象的所有必要维度。",
             "source_urls": [page["url"] for page in state["source_evidence"][:2]],
             "support": support, "gaps": [], "conflicts": [], "after": [], "resolves": []}]


def test_t24_pending_survives_parent_and_receipt_public_processing():
    from deep_research.research_coverage import public_coverage
    state = coverage_state()
    result = validate_coverage(state, [])
    first = public_coverage(result, research_id=state["research_id"])
    second = public_coverage(first, research_id=state["research_id"])
    assert first == second
    assert first["directions"][0]["status"] == "pending"
    assert first["directions"][0]["gaps"] == []
    assert first["explanation"]["items"][0]["kind"] == "pending"


@pytest.mark.parametrize("topic", ["tools", "venues"])
def test_t20_s_scope_difference_is_retained_and_unrequested_benchmark_is_not_a_gap(topic):
    from tests.research_gaps_scope_fixtures import scope_sample, sample_finding
    from deep_research.research_coverage import public_coverage
    state, terms = scope_sample(topic)
    result = validate_coverage(state, sample_finding(state, terms))
    active = result["directions"][0]["active_gaps"]
    assert [row["gap_id"] for row in active] == ["scope-difference"]
    public = public_coverage(result, research_id=state["research_id"])
    assert public_coverage(public, research_id=state["research_id"]) == public
    item = next(row for row in public["explanation"]["items"] if row["kind"] == "scope_difference")
    assert item["object_id"] == "object-b" and item["object_label"] == terms["names"][1]
    assert item["subject"] == terms["subject"] and item["focus"] == "native_capability"
    assert {row["role"] for row in item["evidence"]} == {"capability_table", "integration_guide"}
    assert len(item["evidence"]) == 2 and result["required_pages_missing"] == []
    extra = validate_coverage(state, sample_finding(state, terms, benchmark_only=True))
    assert extra["directions"][0]["active_gaps"] == []


def test_t20_explicit_benchmark_cannot_be_ignored_by_models_additional_flag():
    from tests.research_gaps_scope_fixtures import scope_sample, sample_finding
    from deep_research.research_coverage import public_coverage
    state, terms = scope_sample(benchmark_required=True)
    result = validate_coverage(state, sample_finding(state, terms, benchmark_only=True))
    assert [row["gap_id"] for row in result["directions"][0]["active_gaps"]] == ["extra-benchmark"]
    item = next(row for row in public_coverage(result)["explanation"]["items"] if row["kind"] == "missing_condition")
    assert item["focus"] == "comparable_benchmark" and item["subject"] == "benchmark"


@pytest.mark.parametrize("reason", ["能力表与集成指南分别讨论自身能力和接入功能。",
                                    "两份说明分别讨论自身功能和接入功能。", "已核对两类资料的层次。"])
def test_t23_verified_scope_difference_does_not_depend_on_private_reason_keywords(reason):
    from tests.research_gaps_scope_fixtures import scope_sample, sample_finding
    from deep_research.research_coverage import public_coverage
    state, terms = scope_sample()
    finding = sample_finding(state, terms)
    finding[0]["conflicts"][0]["reason"] = reason
    result = validate_coverage(state, finding)
    assert [row["gap_id"] for row in result["directions"][0]["active_gaps"]] == ["scope-difference"]
    item = next(row for row in public_coverage(result)["explanation"]["items"] if row["kind"] == "scope_difference")
    assert item["object_id"] == "object-b" and item["subject"] == "subagent"
    assert len(item["evidence"]) == 2
    finding[0]["conflicts"][0]["evidence"] = []
    finding[0]["conflicts"][0]["category"] = "pending"
    finding[0]["conflicts"][0]["reason"] = "待判断"
    pending = validate_coverage(state, finding)
    assert pending["directions"][0]["active_gaps"] == []


@pytest.mark.parametrize("public_old_snapshot", [False, True])
def test_t24_later_resolution_survives_old_snapshot_and_preserves_monotonic_settlement(public_old_snapshot):
    from tests.research_gaps_scope_fixtures import scope_sample, sample_finding
    from deep_research.research_coverage import public_coverage
    state, terms = scope_sample()
    finding = sample_finding(state, terms)
    first = validate_coverage(state, finding)
    closure = deepcopy(finding)
    closure[0].update(decision_id="fourth-round-resolved", after=["third-round-close"], resolves=["scope-difference"],
                      gaps=[], conflicts=[])
    state.update(research_coverage=first, research_iterations=4)
    later = validate_coverage(state, closure)
    assert later["complete"] and later["directions"][0]["active_gaps"] == []
    assert "scope-difference" in {row["gap_id"] for row in later["directions"][0]["resolved_gaps"]}
    old = public_coverage(first) if public_old_snapshot else first
    state["task_records"][0]["result"]["budget_context"] = {"research_coverage": old}
    replayed = validate_coverage({**state, "research_coverage": later}, [])
    assert replayed == later and public_coverage(replayed)["explanation"]["items"] == []
    assert public_coverage(replayed)["settled_round"] == 4
    assert public_coverage(replayed)["observation_count"] > public_coverage(first)["observation_count"]


@pytest.mark.parametrize("partial", [False, True])
def test_t21_only_accepted_required_page_creates_a_missing_or_partial_reason(partial):
    from tests.research_gaps_scope_fixtures import scope_sample, sample_finding, capture as sample_capture
    from deep_research.research_coverage import public_coverage
    state, terms = scope_sample("venues")
    scope = state["research_constraints"]["accepted_scope"]
    required = "https://research.example.invalid/venues/required-terms"
    scope["required_pages"] = [required]
    if partial:
        record = sample_capture(required, "场馆乙开放时间已取得，团体预约条件尚在未取得的后半页。", "指定条款页")
        record.update(truncated=True, body_characters=record["end"] + 400)
        state["sources"].append(record)
        state["source_evidence"].append(record)
    finding = sample_finding(state, terms, benchmark_only=True)
    finding[0]["gaps"].append({"id": "fake-locator-required", "kind": "required_page", "object_id": "object-a",
                               "dimension": terms["dimension"], "required_url": scope["locator_pages"][0],
                               "reason": "定位页未取得必要正文。"})
    result = validate_coverage(state, finding)
    assert result["required_pages_missing"] == [required]
    assert len(result["directions"][0]["active_gaps"]) == 1
    item = public_coverage(result)["explanation"]["items"][0]
    assert item["kind"] == ("required_page_partial" if partial else "required_page_missing")
    assert item["evidence"] == [{"role": "required_page", "url": required}]


@pytest.mark.parametrize("variant", ["failure", "budget", "rejected", "recovered", "unknown"])
def test_t23_real_task_limit_is_scoped_and_recovery_or_rejection_does_not_create_a_gap(variant):
    from tests.research_gaps_scope_fixtures import scope_sample
    from deep_research.research_coverage import public_coverage
    state, terms = scope_sample()
    task = state["task_records"][-1]
    task.update(status="receipt_unknown" if variant == "unknown" else "failed", object_ids=["object-b"],
                dimensions=[terms["dimension"]], result={})
    if variant == "budget":
        task["result"]["failure_reason"] = "query_limit"
    elif variant == "rejected":
        task["result"]["dispatch_status"] = "not_dispatched"
    elif variant == "recovered":
        task["status"] = "completed"
    result = validate_coverage(state, [])
    items = public_coverage(result)["explanation"]["items"]
    limited = [row for row in items if row["kind"] != "pending"]
    if variant in {"rejected", "recovered"}:
        assert limited == [] and result["directions"][0]["status"] == "pending"
    else:
        assert len(limited) == 1 and limited[0]["object_id"] == "object-b"
        assert limited[0]["kind"] == ("budget_limited" if variant == "budget" else "task_incomplete")
        if variant == "budget":
            assert limited[0]["budget"] == "query"
        assert result["directions"][0]["status"] == "limited"


def test_t23_same_scope_opposing_lists_have_distinct_classification_and_no_invented_subtopic():
    from tests.research_gaps_scope_fixtures import scope_sample, sample_finding, capture as sample_capture
    from deep_research.research_coverage import public_coverage
    state, terms = scope_sample()
    for index, polarity in [(1, "支持"), (2, "不支持")]:
        original = state["sources"][index]
        record = sample_capture(original["url"], f"工具乙版本3原生功能清单：{polarity}子代理。", "工具乙原生功能清单")
        state["sources"][index] = state["source_evidence"][index] = record
        for task in state["task_records"]:
            for key in ("sources", "source_evidence"):
                task["result"][key] = [record if row["url"] == record["url"] else row for row in task["result"][key]]
    finding = sample_finding(state, terms)
    gap = finding[0]["conflicts"][0]
    gap.update(category="conflicting_evidence", reason="同一对象版本3原生子代理功能清单存在相反说明。")
    for evidence in gap["evidence"]:
        evidence["role"] = "native_feature_list"
    result = public_coverage(validate_coverage(state, finding))
    item = next(row for row in result["explanation"]["items"] if row["kind"] != "pending")
    assert item["kind"] == "conflicting_evidence" and item["subject"] == "subagent"
    assert len(item["evidence"]) == 2 and {row["role"] for row in item["evidence"]} == {"native_feature_list"}
    gap.pop("subject")
    result = public_coverage(validate_coverage(state, finding))
    assert "subject" not in next(row for row in result["explanation"]["items"] if row["kind"] != "pending")


@pytest.mark.parametrize("variant", ["external_service", "other_object", "unseen_material", "missing_subject"])
def test_t23_venue_external_service_role_requires_actual_visible_object_and_subject(variant):
    from tests.research_gaps_scope_fixtures import scope_sample, sample_finding, capture as sample_capture
    from deep_research.research_coverage import public_coverage
    state, terms = scope_sample("venues")
    objects = state["research_constraints"]["accepted_scope"]["objects"]
    objects[0]["name"], objects[1]["name"] = "North Gallery", "River Museum"
    for index in range(2):
        prior = state["sources"][index]
        record = sample_capture(prior["url"], prior["text"].replace("场馆甲", "North Gallery").replace("场馆乙", "River Museum"),
                                prior["title"].replace("场馆甲", "North Gallery").replace("场馆乙", "River Museum"))
        state["sources"][index] = state["source_evidence"][index] = record
        for task in state["task_records"]:
            for key in ("sources", "source_evidence"):
                task["result"][key] = [record if row["url"] == record["url"] else row for row in task["result"][key]]
    prior = state["sources"][2]
    text = ("River Museum visitor service guide describes an external booking desk and inspection of group reservation records. "
            "Inspecting records does not prove the museum directly confirms group reservations.")
    if variant == "other_object":
        text = text.replace("River Museum", "North Gallery")
    elif variant == "missing_subject":
        text = "River Museum visitor service guide describes an external desk for general visitor inquiries."
    record = sample_capture(prior["url"], text, "Visitor service guide")
    state["sources"][2] = state["source_evidence"][2] = record
    for task in state["task_records"]:
        for key in ("sources", "source_evidence"):
            task["result"][key] = [record if row["url"] == record["url"] else row for row in task["result"][key]]
    finding = sample_finding(state, terms)
    gap = finding[0]["conflicts"][0]
    gap["reason"] = "自身服务与外部服务说明分别讨论预约流程。"
    if variant == "unseen_material":
        next(row for row in gap["evidence"] if row["role"] == "integration_guide")["material_id"] = "material-unseen"
    result = public_coverage(validate_coverage(state, finding))
    if variant in {"other_object", "unseen_material"}:
        assert all(row["kind"] != "scope_difference" for row in result["explanation"]["items"])
    else:
        item = next(row for row in result["explanation"]["items"] if row["kind"] == "scope_difference")
        assert item["object_id"] == "object-b" and item["object_label"] == "River Museum"
        assert {row["role"] for row in item["evidence"]} == {"capability_table", "integration_guide"}
        assert len(item["evidence"]) == 2
        if variant == "missing_subject":
            assert "subject" not in item
        else:
            assert item["subject"] == "group_booking"


@pytest.mark.parametrize("variant", ["one_object", "missing_dimension", "no_judgment", "unknown_judgment",
    "no_support_judgment", "wrong_version", "wrong_excerpt", "out_of_range", "foreign_research",
    "wrong_body_hash", "snippet", "truncated", "directory", "same_name_project", "same_name_without_locator", "unrelated_page"])
def test_t5_exact_support_rejects_incomplete_or_wrong_identity(variant):
    state = coverage_state()
    if variant in {"foreign_research", "wrong_body_hash", "snippet", "truncated", "directory", "same_name_project", "same_name_without_locator", "unrelated_page"}:
        page = state["source_evidence"][1]
        if variant == "foreign_research":
            page["research_id"] = "other-research"
        elif variant == "wrong_body_hash":
            page["body_sha256"] = "0" * 64
        elif variant == "snippet":
            page["body_kind"] = "snippet"
        elif variant == "truncated":
            page.update(text=page["text"][:20], end=20, truncated=True)
            page["text_sha256"] = digest(page["text"])
        elif variant == "directory":
            page.update(capture(page["url"], "# Beta Desktop\n- [定位](https://example.org/topic)\n", "目录"))
        elif variant != "unrelated_page":
            page.update(capture("https://example.org/terminal-readme", "Beta Terminal documents its installation and commands.", "README"))
            if variant == "same_name_project":
                state["scoping"] = {"sources": [{"id": "terminal", "url": page["url"]}],
                                    "objects": [{"candidates": [{"id": "beta-terminal", "source_ids": ["terminal"]}]}]}
        else:
            page.update(capture("https://example.org/unrelated", "Gamma documents an unrelated terminal workflow.", "README"))
    findings = decision(state)
    if variant == "one_object":
        findings[0]["support"] = [row for row in findings[0]["support"] if row["object_id"] == "alpha"]
    elif variant == "missing_dimension":
        findings[0]["support"].pop()
    elif variant == "no_judgment":
        findings[0].pop("judgment")
    elif variant == "unknown_judgment":
        findings[0]["judgment"] = "尚未判断全部方向。"
    elif variant == "no_support_judgment":
        findings[0]["support"][0]["judgment"] = ""
    elif variant in {"wrong_version", "wrong_excerpt", "out_of_range"}:
        ref = findings[0]["support"][0]["evidence"][0]
        if variant == "wrong_version":
            ref["body_sha256"] = "0" * 64
        elif variant == "wrong_excerpt":
            ref["text_sha256"] = "0" * 64
        else:
            ref["end"] += 1
    original = deepcopy(state)
    result = validate_coverage(state, findings)
    assert not result["complete"] and not result["directions"][0]["confirmed"]
    assert state == original
    assert validate_coverage({**state, "research_coverage": result}, []) == result


def test_t5_real_full_positive_and_material_pending_are_distinct():
    state = coverage_state()
    pending = validate_coverage(state, [])
    assert pending["version"] == pending["details_version"] == 1
    assert pending["source_count"] == 3 and pending["directions"][0]["source_urls"]
    assert pending["directions"][0]["status"] == "pending"
    assert not pending["directions"][0]["active_gaps"] and not pending["complete"]
    full = validate_coverage(state, decision(state))
    assert full["complete"] and full["directions"][0]["status"] == "confirmed"
    assert len(full["directions"][0]["support"]) == 4
    assert not full["directions"][0]["pending"]
    assert all(page["text"] not in json.dumps(full) for page in state["source_evidence"])


def test_a_required_directory_can_be_read_without_becoming_comparison_support():
    state = coverage_state()
    page = state["source_evidence"][2]
    page.update(capture(page["url"], "# Documentation\n- [Alpha](https://example.org/alpha)\n", "目录"))
    full = validate_coverage(state, decision(state))
    assert full["complete"] and not full["required_pages_missing"]
    assert all(ref["url"] != page["url"] for row in full["directions"][0]["support"] for ref in row["evidence"])


def test_missing_required_body_needs_a_capture_and_keeps_its_resolution_history():
    state = coverage_state()
    page = deepcopy(state["source_evidence"][2])
    state.update(sources=state["sources"][:2], source_evidence=state["source_evidence"][:2],
                 task_records=state["task_records"][:2])
    missing = validate_coverage(state, [])
    gap_id = missing["directions"][0]["active_gaps"][0]["gap_id"]
    finding = decision(state)
    finding[0]["resolves"] = [gap_id]
    still_missing = validate_coverage({**state, "research_coverage": missing}, finding)
    assert not still_missing["complete"]
    assert gap_id in {row["gap_id"] for row in still_missing["directions"][0]["active_gaps"]}
    state.update(sources=[*state["sources"], page], source_evidence=[*state["source_evidence"], page],
                 research_coverage=still_missing)
    obtained = validate_coverage(state, [])
    assert obtained["complete"] and not obtained["directions"][0]["active_gaps"]
    assert gap_id in {row["gap_id"] for row in obtained["directions"][0]["resolved_gaps"]}
    assert validate_coverage({**state, "research_coverage": obtained}, []) == obtained


def conflict_decision(state):
    finding = decision(state, "conflicting")
    finding[0]["conflicts"] = [{"id": "beta-shape-conflict", "kind": "conflict", "object_id": "beta-desktop",
        "dimension": "运行形态", "reason": "Beta Desktop 的运行形态版本条件仍冲突。"}]
    finding[0]["gaps"] = [{"id": "alpha-position-gap", "kind": "condition", "object_id": "alpha",
        "dimension": "定位", "reason": "Alpha 的定位仍缺少版本限定。"}]
    return finding


def resolution(state, target="beta-shape-conflict", identity="resolved"):
    finding = decision(state, identity)
    wanted = ("beta-desktop", "运行形态") if target == "beta-shape-conflict" else ("alpha", "定位")
    finding[0]["support"] = [row for row in finding[0]["support"] if (row["object_id"], row["dimension"]) == wanted]
    finding[0].update(after=["complete", "conflicting"], resolves=[target])
    return finding


def test_t6_specific_resolution_closes_only_its_object_dimension_and_keeps_history():
    state = coverage_state()
    completed, conflicting = decision(state), conflict_decision(state)
    combined = validate_coverage(state, [*completed, *conflicting])
    assert combined == validate_coverage(state, [*conflicting, *completed, *completed])
    split = validate_coverage({**state, "research_coverage": validate_coverage(state, conflicting)}, completed)
    assert split == combined == validate_coverage({**state, "research_coverage": combined}, [])
    first = validate_coverage({**state, "research_coverage": combined}, resolution(state))
    direction = first["directions"][0]
    assert not first["complete"] and not direction["conflicts"]
    assert [row["gap_id"] for row in direction["active_gaps"]] == ["alpha-position-gap"]
    assert [row["gap_id"] for row in direction["resolved_gaps"]] == ["beta-shape-conflict"]
    assert {row["status"] for row in direction["history"]} == {"open", "resolved"}
    second = resolution(state, "alpha-position-gap", "fully-resolved")
    second[0]["after"].append("resolved")
    final = validate_coverage({**state, "research_coverage": first}, second)
    assert final["complete"] and not final["directions"][0]["active_gaps"]
    all_at_once = validate_coverage(state, [*second, *conflicting, *resolution(state), *completed])
    assert final == all_at_once == validate_coverage({**state, "research_coverage": final}, [])


@pytest.mark.parametrize("variant", ["unrelated_dimension", "unrelated_target", "wrong_version", "no_judgment", "unknown_predecessor", "cyclic_predecessor"])
def test_t6_untrusted_resolution_cannot_close_the_conflict(variant):
    state = coverage_state()
    original = validate_coverage(state, [*decision(state), *conflict_decision(state)])
    fixing = resolution(state)
    if variant == "unrelated_dimension":
        fixing[0]["support"] = decision(state)[0]["support"][:1]
    elif variant == "unrelated_target":
        fixing[0]["resolves"] = ["unrelated-conflict"]
    elif variant == "wrong_version":
        fixing[0]["support"][0]["evidence"][0]["body_sha256"] = "0" * 64
    elif variant == "no_judgment":
        fixing[0].pop("judgment")
    elif variant == "unknown_predecessor":
        fixing[0]["after"] = ["never-observed"]
    else:
        fixing[0]["after"].append("resolved")
    result = validate_coverage({**state, "research_coverage": original}, fixing)
    assert not result["complete"]
    assert {row["gap_id"] for row in result["directions"][0]["active_gaps"]} == {"alpha-position-gap", "beta-shape-conflict"}
    assert validate_coverage({**state, "research_coverage": result}, []) == result


def test_t6_explicit_opposite_judgments_on_one_version_remain_conflicting():
    state = coverage_state()
    positive, negative = decision(state, "positive"), decision(state, "negative")
    positive[0]["support"][3]["judgment"] = "支持此运行形态。"
    negative[0]["support"][3]["judgment"] = "不支持此运行形态。"
    first = validate_coverage(state, [*positive, *negative])
    assert first == validate_coverage(state, [*negative, *positive, *positive])
    assert not first["complete"] and first["directions"][0]["conflicts"]


def test_t6_explicit_updated_judgment_resolves_the_stable_same_version_conflict():
    state = coverage_state()
    positive, negative = decision(state, "positive"), decision(state, "negative")
    positive[0]["support"][3]["judgment"] = "支持此运行形态。"
    negative[0]["support"][3]["judgment"] = "不支持此运行形态。"
    original = validate_coverage(state, [*positive, *negative])
    conflict_id = original["directions"][0]["active_gaps"][0]["gap_id"]
    fixed = decision(state, "updated")
    fixed[0]["support"][3]["judgment"] = "支持此运行形态。"
    fixed[0].update(after=["positive", "negative"], resolves=[conflict_id])
    final = validate_coverage({**state, "research_coverage": original}, fixed)
    assert final["complete"] and not final["directions"][0]["conflicts"]
    assert conflict_id in {row["gap_id"] for row in final["directions"][0]["resolved_gaps"]}
    assert final == validate_coverage(state, [*fixed, *negative, *positive])
    assert final == validate_coverage({**state, "research_coverage": final}, [])


def test_t7_empty_rounds_preserve_47_47_59_67_materials_without_backdating_review():
    from tests.evidence_control_fixtures import baseline
    fixture = baseline()
    original = deepcopy(fixture)
    state = coverage_state()
    state.update(research_id=fixture["research_id"])
    state["research_constraints"]["accepted_scope"].update(research_id=fixture["research_id"], required_pages=[])
    previous = None
    for last_task, count in ((3, 47), (3, 47), (5, 59), (7, 67)):
        tasks = fixture["tasks"][:last_task]
        sources = [source for task in tasks for source in task["sources"]]
        state.update(task_records=tasks, sources=sources,
                     source_evidence=[record for task in tasks for record in task["source_evidence"]])
        if previous:
            state["research_coverage"] = previous
        previous = validate_coverage(state, [])
        assert previous["source_count"] == count and not previous["complete"]
        assert previous["directions"][0]["status"] == "pending"
        assert previous["directions"][0]["source_urls"] and not previous["observations"]
    state.update(research_coverage=previous, verified_report_positions=[1, 3, 4, 10, 15, 16, 18, 19, 24],
                 report_source_proofs=[proof for rows in fixture["independent_proofs"].values() for proof in rows][:16])
    assert validate_coverage(state, []) == previous
    assert fixture == original


def test_t7_future_capture_cannot_validate_an_earlier_unobserved_judgment():
    full_state = coverage_state()
    state = deepcopy(full_state)
    state.update(sources=[state["sources"][0], state["sources"][2]],
                 source_evidence=[state["source_evidence"][0], state["source_evidence"][2]],
                 task_records=[state["task_records"][0], state["task_records"][2]])
    premature = decision(full_state, "before-beta-delivery")
    previous = validate_coverage(state, premature)
    assert not previous["complete"]
    arrived = validate_coverage({**full_state, "research_coverage": previous}, [])
    assert arrived["source_count"] == 3 and not arrived["complete"]
    assert not validate_coverage({**full_state, "research_coverage": arrived}, premature)["complete"]
    assert validate_coverage({**full_state, "research_coverage": arrived}, []) == arrived
    current = validate_coverage({**full_state, "research_coverage": arrived}, decision(full_state, "after-beta-delivery"))
    assert current["complete"]


def test_legacy_legal_entry_requires_a_real_judgment_and_never_reuses_old_true():
    page = capture("https://example.org/direct", "The directly requested condition has an explicit exception.")
    state = {"research_id": "coverage-research", "sources": [page], "source_evidence": [page],
             "user_requirements": "核对必要条件", "effective_config": {"research_budget": profile_snapshot("standard")}}
    requirement = confirmed_directions(state)[0]
    legacy = {"direction_id": requirement["id"], "source_urls": [page["url"]], "gaps": [], "conflicts": []}
    result = validate_coverage(state, [legacy])
    assert not result["complete"] and result["directions"][0]["status"] == "pending"
    old = {"version": 1, "complete": True, "directions": [{"id": requirement["id"], "confirmed": True,
            "source_urls": [page["url"]], "gaps": [], "conflicts": []}], "required_pages_missing": []}
    assert not validate_coverage({**state, "research_coverage": old}, [])["complete"]
    ref = {key: page[key] for key in ("url", "body_sha256", "start", "end", "text_sha256")}
    finding = {**legacy, "decision_id": "direct-judgment", "judgment": "已核对完整条件。",
               "support": [{"dimension": requirement["text"], "judgment": "已核对必要条件和例外。", "evidence": [ref]}]}
    assert validate_coverage(state, [finding])["complete"]


@pytest.mark.parametrize("variant", ["string", "list", "unknown_version", "foreign_research", "invalid_direction", "invalid_gap"])
def test_untrusted_saved_coverage_never_grants_a_judgment_or_gap_permission(variant):
    state = coverage_state()
    saved = {"version": 1, "details_version": 1, "research_id": state["research_id"],
             "complete": True, "observations": [], "directions": []}
    if variant == "string":
        saved = "unrecognized coverage"
    elif variant == "list":
        saved = ["unrecognized coverage"]
    elif variant == "unknown_version":
        saved.update(details_version=99, observations=decision(state))
    elif variant == "foreign_research":
        saved.update(research_id="other-research", observations=decision(state))
    elif variant == "invalid_direction":
        saved["observations"] = [{"direction_id": ["comparison"], "judgment": "已完成。"}]
    else:
        saved["observations"] = [{"direction_id": "comparison", "gaps": [{"id": "broken-gap",
            "kind": ["condition"], "reason": "Alpha 版本条件缺失。", "object_id": ["alpha"]}]}]
    state["research_coverage"] = saved
    result = validate_coverage(state, [])
    assert not result["complete"] and not result["directions"][0]["active_gaps"]
    assert result["source_count"] == 3 and result["directions"][0]["source_urls"]


def test_coverage_prompt_bounds_whole_identity_units_and_keeps_unknown_explicit():
    state = coverage_state()
    scope = state["research_constraints"]["accepted_scope"]
    scope["required_pages"].append("https://example.org/very-long/" + "x" * 6000 + "?item=1024&edition=3")
    scope["directions"] = [{**row, "id": f"{row['id']}-{index}"}
                           for index in range(80) for row in scope["directions"]]
    original = deepcopy(state)
    text = coverage_prompt(state)
    assert len(text) <= 4000
    payload = json.loads(text.rsplit("\n", 1)[1])
    assert payload["omitted"] and not payload["complete"]
    assert all(url in scope["required_pages"] for url in payload["required_pages_missing"])
    assert all(url in {page["url"] for page in state["sources"]}
               for row in payload["directions"] for url in row.get("source_urls", []))
    assert "pending 只表示待判断" in text and state == original


@pytest.mark.parametrize("title", ["Beta Terminal README", "Reference notes",
                                    "Beta Terminal README: comparison with Beta Desktop"])
def test_selected_object_mentioned_elsewhere_cannot_authorize_another_projects_excerpt(title):
    """T5: bind the submitted span, not an unrelated name elsewhere on a page."""
    state = coverage_state()
    quote = "Beta Terminal provides an independent terminal workflow."
    page = capture("https://example.org/another-project?edition=3", quote + "\n\n"
                   + "Beta Desktop is a different product and is not documented on this page.", title)
    state["source_evidence"][1] = state["sources"][1] = page
    state["task_records"][1]["result"].update(sources=[page], source_evidence=[page])
    findings = decision(state)
    for support in findings[0]["support"]:
        if support["object_id"] == "beta-desktop":
            support["evidence"] = [{"url": page["url"], "body_sha256": page["body_sha256"],
                                    "start": 0, "end": len(quote), "text_sha256": digest(quote)}]
    result = validate_coverage(state, findings)
    assert result["complete"] is False
    assert not any(row["object_id"] == "beta-desktop" for row in result["directions"][0]["support"])


def _frozen_before_beta(state):
    findings = decision(state, "historical-before-beta")
    before = deepcopy(state)
    beta = state["source_evidence"][1]["url"]
    before["sources"] = [row for row in before["sources"] if row["url"] != beta]
    before["source_evidence"] = [row for row in before["source_evidence"] if row["url"] != beta]
    for task in before["task_records"]:
        if any(row["url"] == beta for row in task["result"]["sources"]):
            task["result"].update(sources=[], source_evidence=[])
    frozen = validate_coverage(before, findings)
    assert frozen["complete"] is False and frozen["observations"][0]["evidence_observed"] is False
    return findings, frozen


def _run_coverage_rounds(monkeypatch, tmp_path, findings, *, frozen=None, new_decision=False):
    """Rebuild real saved rounds, with completed receipts and all transports replaced."""
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock
    from langchain_core.messages import AIMessage
    from tests.test_full_workflow import supervisor
    from deep_research.research_coverage import public_coverage
    from deep_research.research_tasks import ResearchTasks
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import usage_scope

    state = coverage_state()
    journal = SubmissionJournal(tmp_path / "coverage-rounds.sqlite3")
    record = journal.reserve("coverage-thread", "coverage-turn", {
        "research_id": state["research_id"], "text": "Compare Alpha and Beta Desktop"})
    tasks = ResearchTasks(journal, "coverage-thread", record, state)
    call = {"id": "cached-read", "name": "ConductResearch", "args": {
        "research_topic": "Alpha and Beta Desktop comparison", "direction_ids": ["comparison"],
        "object_ids": ["alpha", "beta-desktop"], "dimensions": ["定位", "运行形态"]}}
    tasks.save_decision(1, AIMessage(content="", tool_calls=[call]), [call])
    completion = AIMessage(content="", tool_calls=[{
        "id": "complete", "name": "ResearchComplete", "args": {"coverage": findings}}])
    if not new_decision:
        tasks.save_decision(2, completion, [])
    task_id = tasks.task_id(1, call["id"])
    assert tasks.claim(task_id)[0] == "running"
    receipt = {"compressed_research": "Known facts from accepted original sources.",
               "sources": deepcopy(state["sources"]), "source_evidence": deepcopy(state["source_evidence"])}
    if frozen is not None:
        receipt["budget_context"] = {"research_coverage": deepcopy(frozen)}
    tasks.finish(task_id, "completed", receipt)
    inputs = {key: deepcopy(state[key]) for key in ("research_id", "research_constraints", "effective_config")}
    inputs.update(turn_id="coverage-turn", user_requirements="Compare Alpha and Beta Desktop",
                  research_brief="Compare accepted objects", supervisor_messages=[], sources=[], source_evidence=[],
                  task_records=[], notes=[], raw_notes=[], research_errors=[], research_iterations=0, supervisor_status="")
    if frozen is not None:
        inputs["research_coverage"] = public_coverage(frozen, research_id=state["research_id"])
        assert "observations" not in inputs["research_coverage"]
    model_read = AsyncMock(return_value=completion)
    researcher = AsyncMock(side_effect=AssertionError("A completed task must not send a new request"))
    fallback = AsyncMock(side_effect=AssertionError("A saved first round must not request a new plan"))
    monkeypatch.setattr(supervisor, "current_tasks", lambda: tasks)
    monkeypatch.setattr(supervisor, "manager_enabled", lambda: False)
    monkeypatch.setattr(supervisor, "selected_model", Mock(return_value=object()))
    monkeypatch.setattr(supervisor, "ainvoke_with_stream_retry", model_read)
    monkeypatch.setattr(supervisor, "initial_delegation_fallback", fallback)
    monkeypatch.setattr(supervisor, "researcher_agent", SimpleNamespace(ainvoke=researcher))
    with usage_scope(state, "supervisor", journal=journal, thread_id="coverage-thread", run_id="coverage-run"):
        result = asyncio.run(supervisor.supervisor_agent.ainvoke(deepcopy(inputs)))
        replay = asyncio.run(supervisor.supervisor_agent.ainvoke(deepcopy(inputs))) if new_decision else None
    researcher.assert_not_awaited()
    fallback.assert_not_awaited()
    return state, tasks, result, replay, model_read


def test_t7_saved_round_replay_keeps_a_durable_false_observation_after_public_projection(monkeypatch, tmp_path):
    from deep_research.research_coverage import public_coverage

    state = coverage_state()
    findings, frozen = _frozen_before_beta(state)
    _, tasks, result, _, model_read = _run_coverage_rounds(monkeypatch, tmp_path, findings, frozen=frozen)
    coverage = result["research_coverage"]
    assert result["supervisor_status"] == "partial" and coverage["complete"] is False
    assert coverage["source_count"] == 3
    assert next(row for row in coverage["observations"]
                if row["decision_id"] == "historical-before-beta")["evidence_observed"] is False
    assert tasks.records()[0]["result"]["budget_context"]["research_coverage"] == frozen
    restored = validate_coverage({**state, "task_records": tasks.records(),
                                  "research_coverage": public_coverage(frozen)}, findings)
    assert restored["complete"] is False and restored["observations"][0]["evidence_observed"] is False
    model_read.assert_not_awaited()


def test_t7_cached_finding_without_its_original_snapshot_cannot_gain_a_new_judgment(monkeypatch, tmp_path):
    state = coverage_state()
    findings = decision(state, "old-finding-without-snapshot")
    _, tasks, result, _, model_read = _run_coverage_rounds(monkeypatch, tmp_path, findings)
    assert result["supervisor_status"] == "partial" and result["research_coverage"]["complete"] is False
    assert result["research_coverage"]["source_count"] == 3
    assert next(row for row in result["research_coverage"]["observations"]
                if row["decision_id"] == "old-finding-without-snapshot")["evidence_observed"] is False
    assert "atlas_coverage_snapshot" not in tasks.decision(2).response_metadata
    model_read.assert_not_awaited()


def test_t7_a_fresh_decision_can_assess_late_text_and_restore_its_saved_snapshot(monkeypatch, tmp_path):
    state = coverage_state()
    _, frozen = _frozen_before_beta(state)
    findings = decision(state, "fresh-after-beta-arrived")
    _, tasks, result, replay, model_read = _run_coverage_rounds(
        monkeypatch, tmp_path, findings, frozen=frozen, new_decision=True)
    for run in (result, replay):
        coverage = run["research_coverage"]
        assert run["supervisor_status"] == "completed" and coverage["complete"] is True
        by_id = {row["decision_id"]: row for row in coverage["observations"]}
        assert by_id["historical-before-beta"]["evidence_observed"] is False
        assert by_id["fresh-after-beta-arrived"]["evidence_observed"] is True
    snapshot = tasks.decision(2).response_metadata["atlas_coverage_snapshot"]
    assert snapshot["complete"] is True
    assert next(row for row in snapshot["observations"]
                if row["decision_id"] == "fresh-after-beta-arrived")["evidence_observed"] is True
    model_read.assert_awaited_once()
