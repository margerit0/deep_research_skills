"""Public synthetic comparison inputs; no private archive or provider access."""

from copy import deepcopy

from langchain_core.messages import HumanMessage

from deep_research.research_requirements import resolve_constraints
from deep_research.scoping_contract import Source, Start
from deep_research.scoping_reads import Reads
from deep_research.scoping_service import checked_schema, proposal_from
from tests.question_plan_fixtures import confirm


ORIGINAL = "对比 Claude Code 和 Orca的区别"
NAMES = {"claude": "Claude Code", "orca": "Orca"}
LOCATORS = ["https://orca.example.org/integrations", "https://catalog.example.org/orca/claude"]
CHOICES = [
    ("产品定位与关系", "两者分别解决什么问题，在哪些环节配合或替代？", True),
    ("原生能力与使用方式", "两者自身提供哪些编码能力，哪些依赖集成？", True),
    ("并行协作与隔离", "两者怎样分派并行工作，哪些模式隔离工作区？", True),
    ("使用成本与授权", "两者需要哪些账户，订阅和 API 用量怎样分别结算？", True),
    ("适用场景", "个人开发和团队协作分别适合采用哪一种？", True),
    ("安全与权限", "两者怎样控制文件、命令和远程操作权限？", False),
]


def comparison_input(*, broad=False, wording=0, origin=False):
    value = {"action": "ready", "queries": [], "read_ids": [], "notice": None, "excluded": [],
             "directions": [], "objects": [
                 {"slot": side, "name": NAMES[identity], "selected": identity, "status": "identified",
                  "candidates": [{"id": identity, "name": NAMES[identity], "description": "合成开发工具资料",
                                  "source_ids": ["source-" + identity]}]}
                 for side, identity in [("left", "claude"), ("right", "orca")]]}
    choices = [("Claude Code 和 Orca 有什么区别？" if wording == 0 else "Claude Code vs Orca", ORIGINAL, True)] if broad else CHOICES
    value["questions"] = [{"id": f"model-{i}", "title": title, "text": text,
                           "requirement_index": 0, "user_requirement": ORIGINAL,
                           "object_ids": ["claude", "orca"], "conditions": [], "checked": checked,
                           **({"origin": "recommended" if checked else "optional"} if origin else {})}
                          for i, (title, text, checked) in enumerate(choices)]
    return value


def comparison_proposal(*, broad=False, wording=0, origin=False, raw=None, research="synthetic-comparison", turn="proposal"):
    reads = Reads(resolve_constraints([]), lambda *a, **kw: None)
    for identity, url in zip(NAMES, LOCATORS):
        sid = "source-" + identity
        reads.sources[sid] = Source(id=sid, title=NAMES[identity], url=url, via="search")
        reads.material[sid] = NAMES[identity] + " 合成开发工具资料"
    schema = checked_schema(reads, True, None, Start(version=1, action="start"), requirements=[ORIGINAL])
    decision = schema.model_validate(raw or comparison_input(broad=broad, wording=wording, origin=origin))
    return proposal_from(decision, reads, research, turn, requirements=[ORIGINAL])


def comparison_state(*, confirmation_turn="confirmed", **kwargs):
    proposal = comparison_proposal(**kwargs)
    state, _ = confirm(proposal, turn=confirmation_turn)
    state["messages"] = [HumanMessage(content=ORIGINAL)]
    state["research_iterations"] = 1
    return state


def side_call(state, side="claude", *, urls=(), relation=False):
    question = state["research_constraints"]["accepted_scope"]["questions"][0]
    topic = "核对 " + NAMES[side] + " 的原生编码能力"
    if relation:
        topic += "及其在 " + NAMES["orca" if side == "claude" else "claude"] + " 中的使用方式"
    if urls:
        topic += "；定位线索：" + " ".join(urls)
    return {"name": "ConductResearch", "id": "side-" + side,
            "args": {"research_topic": topic, "question_ids": [question["id"]],
                     "object_ids": [side]}}


def material_state(**kwargs):
    from tests.test_research_coverage import capture
    state = comparison_state(**kwargs)
    page = capture("https://orca.example.org/integration", "Orca runs Claude Code as an integrated tool. This page does not document its native capabilities.", "Orca integration")
    page["research_id"] = state["research_id"]
    ids = [row["id"] for row in state["research_constraints"]["accepted_scope"]["questions"]]
    state.update(sources=[page], source_evidence=[page], notes=["已取得集成说明 [1] " + page["url"]],
                 task_records=[{"task_id": "integrated", "status": "completed", "round": 1,
                                "research_id": state["research_id"], "question_ids": ids, "direction_ids": ids,
                                "object_ids": ["claude", "orca"], "research_topic": "核对集成方式",
                                "result": {"sources": [page], "source_evidence": [page],
                                           "compressed_research": "已取得集成说明 [1] " + page["url"]}}])
    return deepcopy(state)


def native_gap_state():
    from deep_research.research_budget import validate_coverage
    from deep_research.research_coverage import visible_materials
    state = material_state(origin=True)
    question = state["research_constraints"]["accepted_scope"]["questions"][1]
    material = visible_materials(state)[0]
    finding = {"direction_id": question["id"], "decision_id": "native-boundary", "judgment": "集成材料只能说明另一方如何运行本工具。",
               "support": [], "gaps": [{"id": "native-check", "kind": "condition", "object_id": "claude", "dimension": question["text"],
                 "reason": "集成材料不能证明本工具的原生编码能力，需要核对一手资料", "category": "missing_condition",
                 "focus": "native_capability", "necessity": "necessary", "evidence": [{"material_id": material["id"], "role": "integration_guide"}]}]}
    state.update(research_coverage=validate_coverage(state, [finding]), research_iterations=2,
                 _current_coverage_decision_ids=[finding["decision_id"]])
    call = {"id": "native-followup", "name": "ConductResearch", "args": {
        "research_topic": "核对 Claude Code 的原生编码能力，查询相应一手资料", "question_ids": [question["id"]],
        "object_ids": ["claude"], "gap_ref": "native-check"}}
    return state, finding, call


def persisted_comparison_task(tmp_path):
    from deep_research import research_agent_full
    from langchain_core.messages import AIMessage
    from deep_research.agent_tool_calls import ToolBatch
    from deep_research.multi_agent_supervisor import admitted_delegations
    from deep_research.research_tasks import ResearchTasks
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.run_configuration import catalog, resolve_selection
    state = comparison_state(origin=True)
    state["effective_config"] = resolve_selection({"version": 1, "models": catalog()["defaults"],
        "skills": {"mode": "manual", "allowed": []}, "research_budget_profile": "standard", "tavily_provider": "official"}, report_policy_version=2)
    journal = SubmissionJournal(tmp_path / "comparison.sqlite3")
    record = journal.reserve("thread", state["turn_id"], {"research_id": state["research_id"], "text": "公开合成比较确认"}, state["effective_config"])
    tasks = ResearchTasks(journal, "thread", record, state)
    batch, admitted, rejected = admitted_delegations(state, ToolBatch([side_call(state, relation=True, urls=LOCATORS)]), 1, tasks)
    assert not rejected and len(admitted) == 1
    response = AIMessage(content="", tool_calls=batch.calls, response_metadata={"atlas_task_plans": batch.plans})
    tasks.save_decision(1, response, admitted)
    return state, journal, record, tasks, admitted[0], batch.plans[admitted[0]["id"]]
