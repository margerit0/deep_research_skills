"""Cross-field scope checks at the Atlas acceptance boundary."""

from types import SimpleNamespace
import pytest

from deep_research.scoping_contract import Proposal, verify_progress
from deep_research.submission_api import Submission, check_scope, check_scope_workflow
from deep_research.submission_journal import SubmissionConflict
from deep_research.workflow_registry import standard_document


def test_l13_same_count_replacement_freezes_exact_question_ids_and_custom_side():
    from tests.comparison_direction_fixtures import comparison_proposal
    from tests.question_plan_fixtures import confirm
    p = comparison_proposal(origin=True)
    defaults = [d.id for d in p.directions if d.checked]
    selected = [key for key in defaults if key != p.directions[3].id] + [p.directions[5].id]
    state, op = confirm(p, direction_ids=selected, custom=["仅 Claude Code 的离线使用条件"])
    scope = state["research_constraints"]["accepted_scope"]
    assert len(defaults) == len(selected) and set(defaults) != set(selected)
    assert {q["id"] for q in scope["questions"] if not q.get("custom")} == set(op.selection.direction_ids)
    assert scope["questions"][-1]["object_ids"] == ["claude"]
    assert scope["excluded"] == []
    assert [q["id"] for q in scope["unselected_questions"]] == [p.directions[3].id]
    assert "API 用量" not in state["research_brief"]


def test_l13_custom_only_empty_and_tampered_selection():
    from copy import deepcopy
    from deep_research.research_questions import confirmed_questions
    from tests.comparison_direction_fixtures import comparison_proposal
    from tests.question_plan_fixtures import confirm
    p = comparison_proposal(origin=True)
    state, _ = confirm(p, direction_ids=[], custom=["Claude Code 的插件接口"])
    assert len(state["research_constraints"]["accepted_scope"]["questions"]) == 1
    assert state["research_constraints"]["accepted_scope"]["questions"][0]["object_ids"] == ["claude"]
    with pytest.raises(ValueError):
        confirm(p, direction_ids=[])
    changed = deepcopy(state["scoping"])
    changed["draft"]["direction_ids"] = [p.directions[0].id]
    with pytest.raises(ValueError):
        confirmed_questions(Proposal.model_validate(changed), state["scoping_question_map"])


def test_l14_question_display_is_bound_and_reordering_does_not_change_meaning():
    from copy import deepcopy
    from deep_research.research_questions import question_display, scope_digest
    from tests.comparison_direction_fixtures import comparison_input, comparison_proposal
    from tests.question_plan_fixtures import confirm
    p = comparison_proposal(origin=True)
    raw = comparison_input(origin=True)
    raw["questions"].reverse()
    for q in raw["questions"]:
        q["title"] = "问题：" + q["title"]
    revised = comparison_proposal(raw=raw)
    selected = [p.directions[0].id, p.directions[5].id]
    first, _ = confirm(p, direction_ids=selected)
    second, _ = confirm(revised, direction_ids=selected)
    assert scope_digest(first["research_constraints"]["accepted_scope"]) == scope_digest(second["research_constraints"]["accepted_scope"])
    display = question_display(p._question_map, p)
    assert display["proposal_turn_id"] == p.proposal_turn_id and display["questions"][0]["text"] != display["questions"][0]["title"]
    invalid = deepcopy(p._question_map)
    invalid["questions"][0]["object_ids"] = ["orca"]
    with pytest.raises(ValueError):
        question_display(invalid, p)


@pytest.mark.parametrize("layout", ["one-group", "three-groups", "reordered"])
def test_l5_question_identity_is_independent_of_display_groups(layout):
    from deep_research.research_questions import scope_digest, validate_question_map
    from tests.question_plan_fixtures import QUESTION_TEXTS, confirm, question_proposal
    proposal = question_proposal(layout)
    assert "questions" not in proposal.model_dump() and "_question_map" not in proposal.model_dump()
    validate_question_map(proposal._question_map, proposal)
    state, _ = confirm(proposal)
    scope = state["research_constraints"]["accepted_scope"]
    reference, _ = confirm(question_proposal())
    expected = reference["research_constraints"]["accepted_scope"]
    assert scope["schema_revision"] == 3 and scope_digest(scope) == scope_digest(expected)
    assert {row["text"] for row in scope["questions"]} == set(QUESTION_TEXTS)
    assert {row["id"] for row in scope["questions"]} == {row["id"] for row in expected["questions"]}
    assert all(row["object_ids"] == ["alpha", "beta"] for row in scope["questions"])
    other = question_proposal(layout, research="another-public-research")
    assert {row["id"] for row in other._question_map["questions"]}.isdisjoint(row["id"] for row in scope["questions"])


def test_l6_three_headings_cannot_replace_a_missing_question_and_legacy_is_literal():
    from tests.question_plan_fixtures import QUESTION_TEXTS, checked_proposal, confirm, question_proposal
    missing = question_proposal("missing")
    state, _ = confirm(missing)
    assert {row["text"] for row in state["research_constraints"]["accepted_scope"]["questions"]} == set(QUESTION_TEXTS[:2])
    assert QUESTION_TEXTS[2] not in {row["title"] for row in missing.model_dump()["directions"]}
    old = checked_proposal()
    state, _ = confirm(old)
    scope = state["research_constraints"]["accepted_scope"]
    assert scope["schema_revision"] == 2 and "questions" not in scope
    assert scope["directions"][0]["text"] == old.directions[0].title


def test_l7_cancel_custom_stale_mapping_and_unknown_version_are_not_reintroduced():
    from copy import deepcopy
    from deep_research.research_questions import validate_question_map
    from tests.question_plan_fixtures import confirm, question_proposal
    proposal = question_proposal()
    state, _ = confirm(proposal, direction_ids=[proposal.directions[0].id, proposal.directions[2].id],
                       custom=["Beta Desktop 的私有环境试用条件"])
    scope = state["research_constraints"]["accepted_scope"]
    assert {row["text"] for row in scope["questions"]} == {"运行状态", "适用限制", "Beta Desktop 的私有环境试用条件"}
    assert "接口兼容性" in scope["excluded"]
    assert scope["questions"][-1]["object_ids"] == ["beta"]
    for field, value in [("version", 99), ("proposal_turn_id", "old-tab"), ("research_id", "foreign")]:
        changed = deepcopy(proposal._question_map)
        changed[field] = value
        with pytest.raises(ValueError):
            validate_question_map(changed, proposal)
    with pytest.raises(ValueError):
        confirm(proposal, custom=[f"额外项{i}" for i in range(33)])


def test_l6_enumeration_and_object_specific_condition_are_not_split_into_a_matrix():
    from tests.question_plan_fixtures import checked_proposal, confirm, question_input
    raw = question_input()
    raw["questions"] = [raw["questions"][0]]
    raw["questions"][0].update(text="Alpha、Beta Desktop 的共享运行前提",
                               conditions=[{"text": "Beta Desktop 的单独试用条件", "object_ids": ["beta"]}])
    state, _ = confirm(checked_proposal(raw=raw))
    scope = state["research_constraints"]["accepted_scope"]
    assert [row["text"] for row in scope["questions"]] == ["Alpha、Beta Desktop 的共享运行前提"]
    relation = scope["directions"][0]["object_dimensions"]
    assert relation["alpha"] == ["Alpha、Beta Desktop 的共享运行前提"]
    assert relation["beta"] == ["Alpha、Beta Desktop 的共享运行前提", "Beta Desktop 的单独试用条件"]


@pytest.mark.parametrize("mutation", ["provenance", "foreign_object", "condition_object"])
def test_l6_l7_question_references_fail_before_any_formal_work(mutation):
    from tests.question_plan_fixtures import checked_proposal, question_input
    raw = question_input()
    question = raw["questions"][0]
    if mutation == "provenance":
        question["user_requirement"] = "model-invented requirement"
    elif mutation == "foreign_object":
        question["object_ids"] = ["unselected"]
    else:
        question["conditions"] = [{"text": "错误对象条件", "object_ids": ["unselected"]}]
    with pytest.raises(ValueError):
        checked_proposal(raw=raw)


@pytest.fixture
def state():
    return dict(
        active_research_id="r",
        active_turn_id="p",
        research_phase="clarify",
        research_status="awaiting_input",
        scoping=dict(
            version=1,
            research_id="r",
            proposal_turn_id="p",
            status="ready",
            objects=[
                dict(
                    slot=k,
                    name=k,
                    selected=v,
                    status="recommended",
                    candidates=[dict(id=v, name=v, description="简介", source_ids=["s"])],
                )
                for k, v in [("left", "a"), ("right", "b")]
            ],
            sources=[dict(id="s", title="文档", url="https://example.org", via="read")],
            directions=[
                dict(id="d", title="架构", checked=True),
                dict(id="e", title="价格", checked=True),
            ],
        ),
    )


def confirmation(**changes):
    selection = dict(
        objects={"left": "a", "right": "b"}, direction_ids=["d"], custom_directions=["调度"]
    )
    return Submission(
        research_id="r",
        expected_turn_id="p",
        text="确认并开始研究",
        scope=dict(version=1, action="confirm", base_turn_id="p", selection={**selection, **changes}),
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"objects": {"left": "b", "right": "a"}},
        {"objects": {}},
        {"direction_ids": ["invalid"]},
        {"direction_ids": ["d", "d"]},
        {"direction_ids": [""]},
        {"custom_directions": [" 架构 "]},
        {"custom_directions": ["x", " x"]},
        {"custom_directions": [], "direction_ids": []},
    ],
)
def test_bad_selections(state, changes):
    with pytest.raises(ValueError):
        check_scope(confirmation(**changes), state)


def test_confirmation_and_stale_tabs(state):
    request = confirmation()
    check_scope(request, state)
    p = Proposal.model_validate(state["scoping"])
    snapshot = p.snapshot(request.scope.selection, "t")
    assert snapshot.excluded == ["价格"]
    with pytest.raises(SubmissionConflict):
        check_scope(request, {**state, "active_turn_id": "other"})
    state["scoping"].update(status="confirmed", confirmed_scope=snapshot.model_dump())
    record = dict(research_id="r", turn_id="t", payload=request.payload())
    state["active_turn_id"] = "t"
    verify_progress(record, state, "write_research_brief")
    state["scoping"]["confirmed_scope"]["directions"] = ["价格"]
    with pytest.raises(ValueError):
        verify_progress(record, state, "write_research_brief")


def test_legacy_and_invalid_modes(state):
    old = dict(research_id="r", text="回答", expected_turn_id="p")
    assert Submission(**old).payload() == old
    with pytest.raises(SubmissionConflict):
        check_scope(Submission(**old), state)
    for extra in [{"text": "确认并改方向"}, {"task_id": "task"}]:
        with pytest.raises(ValueError):
            Submission.model_validate({**confirmation().payload(), **extra})
    state["scoping"]["objects"][0].update(selected=None, status="missing")
    with pytest.raises(ValueError):
        check_scope(confirmation(), state)
    state["scoping"]["status"] = "needs_input"
    with pytest.raises(ValueError):
        check_scope(confirmation(objects={"right": "b"}), state)


def test_revision_compatibility():
    revision = SimpleNamespace(document=standard_document())
    check_scope_workflow(confirmation().scope, revision)
    skipped = SimpleNamespace(document=SimpleNamespace(definition=SimpleNamespace(nodes=[])))
    check_scope_workflow(None, skipped)
    with pytest.raises(SubmissionConflict, match="workflow_scoping_required"):
        check_scope_workflow(confirmation().scope, skipped)
