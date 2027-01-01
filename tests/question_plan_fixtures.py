"""Public synthetic proposals and evidence; never read an existing task archive."""

from copy import deepcopy

from langchain_core.messages import HumanMessage

from deep_research.research_budget import profile_snapshot
from deep_research.research_requirements import resolve_constraints
from deep_research.scoping_contract import Edit, Proposal, Source, Start
from deep_research.scoping_reads import Reads
from deep_research.scoping_service import checked_schema, confirmed_requirements, proposal_from


QUESTION_TEXTS = ["运行状态", "接口兼容性", "适用限制"]
ORIGINAL = "比较 Alpha 与 Beta Desktop，分别核对运行状态、接口兼容性和适用限制。仅使用所选对象的官方资料。"


def proposal_input(layout="merged"):
    titles = (["比较 Alpha 与 Beta Desktop 的运行状态、接口兼容性和适用限制"]
              if layout == "merged" else QUESTION_TEXTS)
    return {
        "action": "ready", "queries": [], "read_ids": [], "notice": None, "excluded": [],
        "objects": [{"slot": slot, "name": name, "selected": identity, "status": "identified",
                     "candidates": [{"id": identity, "name": name, "description": "公开文档中的对象",
                                     "source_ids": [source]}]}
                    for slot, identity, name, source in [
                        ("left", "alpha", "Alpha", "source-a"),
                        ("right", "beta", "Beta Desktop", "source-b")]],
        "directions": [{"id": f"d-{i}", "title": title, "checked": True} for i, title in enumerate(titles)],
    }


def checked_proposal(layout="merged", *, raw=None, research="synthetic-question-plan", turn="proposal"):
    reads = Reads(resolve_constraints([]), lambda *a, **kw: None)
    for identity, name, url in [("source-a", "Alpha", "https://alpha.example.org/docs"),
                                ("source-b", "Beta Desktop", "https://beta.example.org/docs")]:
        reads.sources[identity] = Source(id=identity, title=name, url=url, via="search")
        reads.material[identity] = name + " 官方资料"
    schema = checked_schema(reads, True, None, Start(version=1, action="start"), requirements=[ORIGINAL])
    value = schema.model_validate(raw or proposal_input(layout))
    return proposal_from(value, reads, research, turn, requirements=[ORIGINAL])


def question_input(layout="one-group"):
    value = proposal_input()
    value["questions"] = [{"id": f"model-{i}", "text": text, "user_requirement": text,
                           "requirement_index": 0, "object_ids": ["alpha", "beta"], "conditions": [],
                           "group": "比较" if layout == "one-group" else f"组 {i}", "title": text, "checked": True}
                          for i, text in enumerate(QUESTION_TEXTS)]
    if layout == "reordered":
        value["questions"].reverse()
        for row in value["questions"]:
            row.update(group="改后的展示组", title="问题：" + row["text"], id="new-" + row["id"])
    elif layout == "missing":
        value["directions"] = [{"id": f"heading-{i}", "title": title, "checked": True}
                               for i, title in enumerate(QUESTION_TEXTS)]
        value["questions"] = value["questions"][:2]
    return value


def question_proposal(layout="one-group", **kwargs):
    return checked_proposal(raw=question_input(layout), **kwargs)


def confirm(proposal, *, direction_ids=None, custom=(), turn="confirmed", extra=None):
    selection = {"objects": {obj.slot: obj.selected for obj in proposal.objects if obj.selected},
                 "direction_ids": direction_ids if direction_ids is not None else [d.id for d in proposal.directions],
                 "custom_directions": list(custom)}
    op = Edit(version=1, action="confirm", base_turn_id=proposal.proposal_turn_id, selection=selection)
    proposal.check(op)
    fixed = proposal.model_copy(update={"status": "confirmed", "confirmed_scope": proposal.snapshot(op.selection, turn),
                                       **({"draft": op.selection} if (proposal._question_map or {}).get("version") == 2 else {})})
    # Exercise the same strict checkpoint reader used by submission recovery.
    fixed = Proposal.model_validate(fixed.model_dump())
    state = {"messages": [HumanMessage(content=text) for text in
                          ((proposal._question_map or {}).get("requirements") or [ORIGINAL])], "scoping": fixed.model_dump(),
             "research_id": proposal.research_id, "active_research_id": proposal.research_id,
             "turn_id": turn, "active_turn_id": turn,
             "effective_config": {"report_policy_version": 2, "research_budget": profile_snapshot("standard")},
             "scoping_question_map": deepcopy(proposal._question_map), **(extra or {})}
    effective, brief, constraints = confirmed_requirements(state)
    state.update(user_requirements=effective, research_brief=brief, research_constraints=constraints,
                 coverage_requirements=constraints["accepted_scope"]["directions"], research_iterations=1)
    return state, op


def delegations(state, expression="id"):
    scope = state["research_constraints"]["accepted_scope"]
    result = []
    for i, text in enumerate(QUESTION_TEXTS):
        args = {"research_topic": "核对" + text}
        if expression in ("id", "both"):
            args["direction_ids"] = [scope["directions"][min(i, len(scope["directions"]) - 1)]["id"]]
        if expression in ("dimensions", "both"):
            args["dimensions"] = [text]
        result.append({"id": f"task-{i}", "name": "ConductResearch", "args": args})
    return deepcopy(result)


def persisted_tasks(tmp_path, *, layout="one-group", calls=None):
    # Register all standard roles after the offline environment is installed.
    from deep_research import research_agent_full
    from langchain_core.messages import AIMessage
    from deep_research.agent_tool_calls import ToolBatch
    from deep_research.run_configuration import catalog, resolve_selection
    from deep_research.multi_agent_supervisor import admitted_delegations
    from deep_research.research_tasks import ResearchTasks
    from deep_research.submission_journal import SubmissionJournal
    state, _ = confirm(question_proposal(layout))
    state["effective_config"] = resolve_selection({"version": 1, "models": catalog()["defaults"],
        "skills": {"mode": "manual", "allowed": []}, "research_budget_profile": "standard",
        "tavily_provider": "official"}, report_policy_version=2)
    journal = SubmissionJournal(tmp_path / "submissions.sqlite3")
    record = journal.reserve("thread", "confirmed", {"research_id": state["research_id"],
        "text": "公开合成确认", "expected_turn_id": None}, state["effective_config"])
    tasks = ResearchTasks(journal, "thread", record, state)
    batch, admitted, rejected = admitted_delegations(state, ToolBatch(calls or delegations(state)), 1, tasks)
    assert not rejected
    response = AIMessage(content="", tool_calls=batch.calls, response_metadata={"atlas_task_plans": batch.plans})
    tasks.save_decision(1, response, admitted)
    return state, journal, record, tasks, response, admitted


def evidence_state(*, research="synthetic-question-plan", turn="confirmed"):
    from tests.test_research_coverage import capture
    state, _ = confirm(question_proposal(research=research), turn=turn)
    scope = state["research_constraints"]["accepted_scope"]
    q1, q2, q3 = scope["questions"]
    page = capture("https://alpha.example.org/conditions", "Alpha and Beta Desktop support the documented runtime and interface, only in the supported version.", "Official conditions")
    page["research_id"] = state["research_id"]
    state.update(sources=[page], source_evidence=[page], task_records=[{
        "task_id": "shared-task", "research_id": state["research_id"], "status": "completed", "round": 1,
        "question_ids": [q1["id"], q2["id"]], "direction_ids": [q1["id"], q2["id"]],
        "object_ids": ["alpha", "beta"], "dimensions": [q1["text"], q2["text"]],
        "research_topic": "核对运行状态和接口兼容性", "result": {
            "sources": [page], "source_evidence": [page], "compressed_research": "条件已核对 [1] " + page["url"]}}])
    ref = {key: page[key] for key in ("url", "body_sha256", "start", "end", "text_sha256")}
    findings = [{"direction_id": question["id"], "decision_id": "decision-" + question["id"],
                 "judgment": "已核对本问题的必要条件", "source_urls": [page["url"]],
                 "support": [{"object_id": identity, "dimension": question["text"], "judgment": "已确认适用条件", "evidence": [ref]}
                             for identity in ("alpha", "beta")]}
                for question in (q1, q2, q3)]
    return state, findings
