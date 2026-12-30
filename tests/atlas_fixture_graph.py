"""Opt-in native API fixture: real graphs, deterministic model/search substitutes.

Use tests/atlas_fixture_server.py with tests/atlas-langgraph.json, or the isolated
recovery fixture. No production .env is loaded and no model or search request is
made by this graph.
"""

import json
import os
from types import SimpleNamespace

# Set the test environment BEFORE importing any module that constructs models.
for role in (
    "SCOPING",
    "SUPERVISOR",
    "RESEARCHER",
    "SUMMARIZATION",
    "COMPRESSION",
    "FINAL_REPORT",
):
    os.environ[f"{role}_MODEL"] = (
        f"fixture/{os.environ.get('ATLAS_CONFIG_FIXTURE_REVISION', 'v1')}/{role.lower()}"
        if os.getenv("ATLAS_CONFIG_FIXTURE") == "1" else "fixture/model"
    )
    os.environ[f"{role}_PROVIDER"] = "openai"
    os.environ[f"{role}_API_KEY"] = "fixture-not-a-real-key"
os.environ["LLM_API_KEY"] = "fixture-not-a-real-key"
os.environ["TAVILY_API_KEY"] = "fixture-not-a-real-key"
os.environ["LANGSMITH_TRACING"] = "false"

from langchain_core.messages import AIMessage, ToolMessage
from deep_research import research_agent_full as full
from deep_research import research_agent_scope as scope
from deep_research import multi_agent_supervisor as supervisor
from deep_research import research_agent_skills as researcher
from deep_research.utils import format_search_output
from deep_research import scoping_service, scoping_reads


async def proposal_search(query, timeout):
    return [dict(title=name, content=name + " 文档", url=f"https://example.org/{i}")
            for i, name in enumerate(("Claude Code", "Orca Editor", "Orca Assistant"))]


def proposal_context(prompt):
    return json.loads(prompt.removeprefix(scoping_service.INSTRUCTIONS).removeprefix(scoping_service.QUESTION_INSTRUCTIONS))


def proposal_question_fields(prompt, context, directions, objects):
    if scoping_service.QUESTION_INSTRUCTIONS not in prompt:
        return {}
    return {"questions": [{"id": row["id"], "text": row["title"], "title": row["title"],
                            "checked": row["checked"], "requirement_index": 0,
                            "user_requirement": context["用户原话与自填方向"][0][:500],
                            "object_ids": [obj["selected"] for obj in objects if obj.get("selected")], "conditions": []}
                           for row in directions]}


def proposal_decision(schema, prompt):
    context = proposal_context(prompt)
    operation = context["操作"]
    chosen = operation.get("selection", {}).get("objects", {}).get("right", "a")
    if "模拟提案生成失败" in context["用户原话与自填方向"]:
        raise ValueError("Fixture generation failure")
    ambiguous = context["用户原话与自填方向"][0] == "对比 Claude Code 和 Orca 的区别"
    if (ambiguous or operation["action"] in ("start", "switch")) and not context["查询已使用"]:
        return schema(action="lookup", queries=["Claude Code Orca " + chosen], read_ids=[],
                      objects=[], directions=[], excluded=[], notice=None)
    def candidate(key, name, source):
        return dict(id=key, name=name, description="离线测试候选", source_ids=[source])
    left = dict(slot="left", name="Claude Code", selected="cc", status="identified",
                candidates=[candidate("cc", "Claude Code", "s1")])
    if ambiguous and len(context["用户原话与自填方向"]) == 1:
        return schema(action="needs_input", queries=[], read_ids=[], objects=[
            left, dict(slot="right", name="Orca", selected=None, status="missing", candidates=[]),
        ], directions=[], excluded=[], notice="请提供 Orca 的全名或链接。")
    revised = operation["action"] == "revise"
    directions = [dict(id="architecture", title="底层架构", checked=True)]
    if not revised:
        directions.append(dict(id="price", title="价格", checked=True))
    objects = [
        left,
        dict(slot="right", name="Orca", selected=chosen, status="recommended",
             candidates=[candidate("a", "Orca Editor", "s2"), candidate("b", "Orca Assistant", "s3")]),
    ]
    return schema(action="ready", queries=[], read_ids=[], objects=objects, directions=directions,
                  excluded=["价格"] if revised else [], notice=None,
                  **proposal_question_fields(prompt, context, directions, objects))


scoping_reads.search_once = proposal_search
scoping_service.decide = proposal_decision


REPORT = """# Python 对比报告（API 测试替身）

本报告验证接口和状态传递，内容来自固定测试替身，不是实际研究结论。
默认构建与 free-threaded 构建需要分别核对运行方式、C 扩展支持和当前限制。[1]
真实产品使用时应以官方文档为依据。本例验证澄清问题、同会话补充回答、研究简报、
协调器委派、研究工具结果、笔记压缩、最终报告及刷新回读的完整流程。

## Sources
[1] [Python 文档](https://docs.python.org/3.13/howto/free-threading-python.html)
"""


def structured(_model, schema, prompt):
    if schema is scope.ResearchQuestion:
        return schema(
            research_brief="Python 3.13 free-threaded 与默认构建的比较（测试替身）"
        )
    ready = "Python 3.13" in prompt
    return schema(
        need_clarification=not ready,
        question="请补充比较对象和范围。" if not ready else "",
        verification="范围已明确，开始研究。" if ready else "",
    )


async def plan(messages):
    done = any(
        isinstance(message, ToolMessage) and message.name == "ConductResearch"
        for message in messages
    )
    import re
    view = {}
    for message in messages:
        match = re.search(r'\{"version":1,"details_version":1,', str(message.content))
        if match:
            view = json.JSONDecoder().raw_decode(message.content[match.start():])[0]
            break
    args = {"research_topic": "Python 3.13 free-threading 官方资料"}
    if not done:
        rows = [row for row in view.get("directions", []) if row.get("dimensions")]
        if rows:
            from deep_research.accepted_research_scope import scope_for
            tasks = supervisor.current_tasks()
            accepted = scope_for(tasks.state) if tasks else None
            names = [obj["name"] for obj in (accepted or {}).get("objects", [])]
            args = {"research_topic": "核对" + "、".join(dimension for row in rows for dimension in row["dimensions"]),
                    "direction_ids": [row["id"] for row in rows],
                    "object_ids": list(dict.fromkeys(identity for row in rows for identity in row.get("object_ids", [])))}
            if names:
                args["research_topic"] = "核对 " + " 与 ".join(names) + " 的" + "、".join(
                    dimension for row in rows for dimension in row["dimensions"])
            if all(row["id"].startswith("question-") for row in rows):
                args["question_ids"] = [row["id"] for row in rows]
    else:
        findings = []
        tasks = supervisor.current_tasks()
        archives = [record for task in tasks.records() for record in task["result"].get("source_evidence", [])] if tasks else []
        for row in view.get("directions", []):
            support = []
            for dimension in row.get("dimensions", []):
                material = next((item for item in view.get("materials", []) if dimension in item["text"]
                                 and (not item.get("question_ids") or row["id"] in item["question_ids"])), None)
                if material is not None:
                    support.extend({"dimension": dimension, "object_id": obj,
                                    "judgment": "已核对合成原文中的" + dimension + "。",
                                    "evidence": [material["id"]]} for obj in row.get("object_ids", []) or [None])
                elif "materials" not in view:
                    record = next((record for record in archives if dimension in record["text"]), None)
                    if record is not None:
                        ref = {key: record[key] for key in ("url", "body_sha256", "start", "end", "text_sha256")}
                        support.extend({"dimension": dimension, "object_id": obj,
                                        "judgment": "已核对合成原文中的" + dimension + "。", "evidence": [ref]}
                                       for obj in row.get("object_ids", []) or [None])
            if support:
                findings.append({"direction_id": row["id"], "decision_id": "fixture-materials-checked",
                                 "judgment": "合成原文已说明本项的确认范围。", "support": support})
        args = {"coverage": findings} if findings else {}
    return AIMessage(
        content="",
        tool_calls=[
            {
                "id": "finished" if done else "delegate",
                "name": "ResearchComplete" if done else "ConductResearch",
                "args": args,
            }
        ],
    )


def research(messages):
    if any(
        isinstance(message, ToolMessage) and message.name == "tavily_search"
        for message in messages
    ):
        return AIMessage(content="已取得资料，开始汇总。（测试替身）")
    from langchain_core.messages import HumanMessage
    topic = next((message.content for message in messages if isinstance(message, HumanMessage)), "Python free-threading")
    return AIMessage(
        content="",
        tool_calls=[
            {
                "id": "search",
                "name": "tavily_search",
                "args": {"query": topic},
            }
        ],
    )


async def write(messages):
    import re
    prompt = messages[-1].content
    if "当前没有候选稿" in messages[0].content:
        assert "<Indexed source evidence>" in prompt
        first = re.search(r'^Source (\d+):[^\n]+\n1: ([^\n]+)', prompt, re.M)
        assert first
        return AIMessage(content=json.dumps({"prerequisites": [], "conditions": [{
            "condition": first[2], "source": {"source_id": int(first[1]), "start_line": 1, "end_line": 1}}],
            "prerequisites_absent_reason": "合成原文只验证接口与确认范围，没有实际迁移或试用前提。"}, ensure_ascii=False),
            response_metadata={"finish_reason": "stop"})
    if prompt.startswith("<Claim source excerpts>\n"):
        claims = json.loads(prompt.split("<Claim source excerpts>\n", 1)[1].split("\n</Claim source excerpts>", 1)[0])
        return AIMessage(content=json.dumps({"checks": [{"claim_id": row["claim_id"], "issue": "",
                                                         **({"support_kind": row["support_kind"]} if "support_kind" in row else {})}
                                                        for row in claims]}),
                         response_metadata={"finish_reason": "stop"})
    if "<Verified sources>" in prompt:
        return AIMessage(content='{"passed":true,"issues":[],"condition_coverage":[]}',
                         response_metadata={"finish_reason": "stop"})
    if "<Claims to check>" in prompt:
        claims = json.loads(prompt.split("<Claims to check>\n", 1)[1].split("\n</Claims to check>", 1)[0])
        indexed = re.findall(r"^Source (\d+):", prompt, re.M)
        assert indexed and claims
        conditions = json.loads(prompt.split("<Source decision conditions>\n", 1)[1].split(
            "\n</Source decision conditions>", 1)[0]) if "<Source decision conditions>\n" in prompt else []
        return AIMessage(content=json.dumps({"passed": True, "issues": [], "support": [
            {"claim_id": row["claim_id"], "evidence": [{"source_id": int(indexed[0]), "start_line": 1,
                                                        "end_line": len(REPORT.splitlines()) + 1}]}
            for row in claims], "condition_coverage": [{"condition_id": row["condition_id"],
                                                        "claim_ids": [claims[0]["claim_id"]]} for row in conditions]}),
            response_metadata={"finish_reason": "stop"})
    if "<Candidate report>\n" in prompt:
        candidate = prompt.split("<Candidate report>\n", 1)[1].split("\n</Candidate report>", 1)[0]
        assert candidate.strip() == REPORT.strip()
        return AIMessage(content='{"passed":true,"issues":[]}', response_metadata={"finish_reason": "stop"})
    return AIMessage(content=REPORT)


def search(args):
    from deep_research.source_evidence import record_source_evidence
    url = "https://docs.python.org/3.13/howto/free-threading-python.html"
    text = "公开合成资料，仅用于接口验收。本项已确认取证范围：" + args["query"] + "。保持已确认对象和限定。\n" + REPORT
    record_source_evidence(url, {"title": "Synthetic confirmed research", "raw_content": text})
    return format_search_output({url: {"title": "Synthetic confirmed research", "content": text}})


scope.invoke_with_structured_output_fallback = structured
supervisor.supervisor_model_with_tools = SimpleNamespace(ainvoke=plan)
researcher.model_with_tools = SimpleNamespace(invoke=research)
researcher.compress_model = SimpleNamespace(
    invoke=lambda messages: AIMessage(content=REPORT)
)
researcher.tools_by_name["tavily_search"] = SimpleNamespace(invoke=search)
full.writer_model = SimpleNamespace(ainvoke=write)
agent = full.agent
