"""Cross-field scope checks at the Atlas acceptance boundary."""

from types import SimpleNamespace
import pytest

from deep_research.scoping_contract import Proposal, verify_progress
from deep_research.submission_api import Submission, check_scope, check_scope_workflow
from deep_research.submission_journal import SubmissionConflict
from deep_research.workflow_registry import standard_document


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
