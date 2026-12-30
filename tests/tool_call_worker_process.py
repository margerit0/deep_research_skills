"""Deterministic decisions through the actual independent Worker entry point."""

import asyncio
import json
from pathlib import Path
import sys
from types import SimpleNamespace

from tests.offline_isolation import configure_environment, counters

configure_environment()

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from deep_research import research_agent_full, research_agent_skills as worker, utils
from deep_research.model_transport import StoppedModelResponse
from deep_research.research_budget import dispatch_query
from deep_research import research_worker
from deep_research.submission_journal import SubmissionJournal


def call(identity, name, args):
    return {"id": identity, "name": name, "args": args}


def message(*calls):
    return AIMessage(content="", tool_calls=list(calls))


def main():
    directory, scenario = Path(sys.argv[1]), sys.argv[2]
    old = call("old", "tavily_search", {"query": "documented original condition"})
    bad = call("bad", "tavily_search", {})
    good = call("repair_1", "tavily_search", {"query": "documented version condition"})
    broken_think = call("bad-think", "think_tool", {"reflection": 42})
    new = call("new", "tavily_search", {"query": "documented new condition"})
    reuse = call("reuse", "tavily_search", {"query": " documented original condition ", "max_results": 3})
    sequences = {
        "corrected": [message(bad), message(good), AIMessage(content="材料已足够。")],
        "mixed": [message(old), message(reuse, new, broken_think),
                  message(reuse, new, call("repair_3", "think_tool", {"reflection": 42}))],
        "raw": [message(old), message(bad), message(call("repair_1", "tavily_search", {}))],
        "empty": [message(bad), message(call("repair_1", "tavily_search", {}))],
    }
    responses = iter(sequences.get(scenario, []))
    observations = {"model_reads": 0, "compression_reads": 0, "queries": []}

    def diagnose(logger, node, exc):
        def detail(error):
            return {"type": type(error).__name__, "message": str(error),
                    "children": [detail(child) for child in getattr(error, "exceptions", [])]}
        observations.setdefault("errors", []).append(detail(exc))

    research_worker.log_node_failure = diagnose

    def decide(messages):
        observations["model_reads"] += 1
        if scenario == "question-plan":
            if any(isinstance(message, ToolMessage) and message.name == "tavily_search" for message in messages):
                return AIMessage(content="已取得原计划的材料，停止。")
            topic = next(message.content for message in messages if isinstance(message, HumanMessage))
            observations.setdefault("objectives", []).append(topic)
            return message(call("query", "tavily_search", {"query": topic}))
        if "本轮工具决定尚未通过校验" in messages[-1].content:
            assert "ConductResearch" not in messages[-1].content
        return next(responses)

    def search(queries, **kwargs):
        dispatch_query()
        observations["queries"].extend(queries)
        return [{"results": [{"title": "Documented conditions", "url": "https://docs.example.org/conditions/" + str(index),
            "content": "Alpha and Beta Desktop require a documented supported version.",
            "raw_content": "Alpha and Beta Desktop require a documented supported version."}]} for index, _ in enumerate(queries)]

    def compress(messages):
        observations["compression_reads"] += 1
        assert all("bad-think" not in str(message.content) and "args.query" not in str(message.content) for message in messages)
        if scenario == "raw":
            raise StoppedModelResponse("A complete compression response was refused")
        return AIMessage(content="已确认版本条件，保留原条件及新增条件 [1]。")

    worker.model_with_tools = SimpleNamespace(invoke=decide)
    worker.compress_model = SimpleNamespace(invoke=compress)
    utils.tavily_search_multiple = search
    asyncio.run(research_worker.run(SubmissionJournal(directory / "submissions.sqlite3"), once=True))
    (directory / "worker-observations.json").write_text(json.dumps({**observations, "isolation": counters()}), encoding="utf-8")


if __name__ == "__main__":
    main()
