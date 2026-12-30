"""Public synthetic tool decisions; never read a user's failed research."""

from langchain_core.messages import AIMessage, HumanMessage

from deep_research.research_budget import profile_snapshot


def delegation(identity, topic=None, **args):
    return {"id": identity, "name": "ConductResearch", "args": {
        **({"research_topic": topic} if topic is not None else {}), **args,
    }}


def completion(identity="done", **args):
    return AIMessage(content="", tool_calls=[{"id": identity, "name": "ResearchComplete", "args": args}])


def t26_state():
    return {
        "active_research_id": "synthetic-tool-study", "active_turn_id": "confirmed",
        "research_id": "synthetic-tool-study", "turn_id": "confirmed",
        "research_phase": "research", "research_status": "running",
        "research_brief": "分别核对定位、隔离和支持范围。",
        "user_requirements": "分别核对定位、隔离和支持范围，保留已有成果。",
        "supervisor_messages": [HumanMessage(content="分别核对定位、隔离和支持范围。", id="brief")],
        "effective_config": {"report_policy_version": 2, "research_budget": profile_snapshot("standard")},
        "coverage_requirements": [{"id": f"direction-{i}", "text": text,
                                   "dimensions": [text], "object_ids": []}
                                  for i, text in enumerate(("定位", "隔离", "支持范围"))],
    }


def t26_plan():
    return AIMessage(content="", tool_calls=[delegation(f"task-{i}", text)
                                             for i, text in enumerate(("定位", "隔离", "支持范围"))])


def t26_result(topic):
    index = ("定位", "隔离", "支持范围").index(topic)
    start, end = ((0, 14), (14, 27), (27, 40))[index]
    return {"compressed_research": f"{topic}的已确认研究结果 [1]。",
            "raw_notes": [f"{topic}的合成原文"],
            "sources": [{"title": f"Synthetic source {i}", "url": f"https://docs.example.org/source/{i}"}
                        for i in range(start, end)]}
