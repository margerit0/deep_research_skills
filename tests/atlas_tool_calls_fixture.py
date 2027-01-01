"""T26/T32/S13 through normal native acceptance, graph and private ledger.

All model and search ends are local substitutes inside the existing offline
boundary. Forty sources and three notes are built by the actual Worker graph.
"""

import json
import re

from langchain_core.messages import AIMessage, ToolMessage, HumanMessage
from langgraph.graph import StateGraph, START


def install(fixture, directory, count, apause):
    if (directory / "tool-calls-fixture").read_text().strip() == "comparison-directions":
        from tests.atlas_comparison_fixture import install as comparison
        return comparison(fixture, directory, count, apause)
    from deep_research import model_config, scoping_service
    from deep_research.research_budget import dispatch_query
    from deep_research.source_evidence import record_source_evidence
    from deep_research.usage_accounting import (
        require_dispatch_metering, reserve_operation, mark_dispatched, settle_operation, operation_scope, request_attempt,
    )
    case = (directory / "tool-calls-fixture").read_text().strip()
    modern = case in {"questions-one-group", "questions-three-groups"}
    labels = ("运行状态", "接口兼容性", "适用限制") if modern else ("定位", "隔离", "支持范围")
    intervals = ((0, 14), (14, 27), (27, 40))
    inputs = directory / "tool-calls-inputs.jsonl"

    def view(messages):
        for message in messages:
            text = str(message.content)
            match = re.search(r'\{"version":1,"details_version":1,', text)
            if match:
                return json.JSONDecoder().raw_decode(text[match.start():])[0]
        raise AssertionError("The actual bounded material snapshot is required")

    def group(topic):
        return next(i for i, label in enumerate(labels) if label in topic)

    def capture(kind, **details):
        with inputs.open("a", encoding="utf-8") as output:
            output.write(json.dumps({"kind": kind, **details}, ensure_ascii=False) + "\n")

    class Model:
        def __init__(self, model="fixture/model", role=None, **kwargs):
            self.model_name, self.role = model, role

        def bind_tools(self, tools, **kwargs):
            self.role = "SUPERVISOR" if any(tool.name == "ConductResearch" for tool in tools) else "RESEARCHER"
            return self

        def with_retry(self, **kwargs):
            return self

        def invoke(self, messages):
            count("researcher" if self.role == "RESEARCHER" else "compression")
            topic = next(message.content for message in messages if isinstance(message, HumanMessage))
            if self.role == "RESEARCHER":
                if any(isinstance(message, ToolMessage) and message.name == "tavily_search" for message in messages):
                    return AIMessage(content="本任务材料已保存，结束检索。")
                index = group(topic)
                from deep_research.research_events import current_research_task_id
                capture("researcher", task_id=current_research_task_id(), objective=topic,
                        messages=[{"type": message.type, "content": message.content} for message in messages])
                return AIMessage(content="", tool_calls=[{"id": f"query-{index}-{i}", "name": "tavily_search",
                    "args": {"query": f"{labels[index]} evidence group {i}"}} for i in range(5)])
            from deep_research.research_events import current_research_task_id
            from deep_research.submission_journal import get_submission_journal
            task_id = current_research_task_id()
            with get_submission_journal().connection() as db:
                task = db.execute("SELECT topic FROM research_tasks WHERE id=?", (task_id,)).fetchone()
            topic = task["topic"] if task else topic
            capture("compression", task_id=task_id, objective=topic)
            index = group(topic)
            start, end = intervals[index]
            note = labels[index] + "的已确认合成研究结果，限定保持原样。\n" + "\n".join(
                f"[{i - start + 1}] https://docs.example.org/tool-call/{i}" for i in range(start, end))
            return AIMessage(content=note)

        async def ainvoke(self, messages):
            if self.role == "SUPERVISOR":
                count("supervisor")
                snapshot = view(messages)
                completed = sum(isinstance(message, ToolMessage) and message.name == "ConductResearch" for message in messages)
                correction = any("本轮工具决定尚未通过校验" in str(message.content) for message in messages)
                if correction:
                    count("supervisor-correction")
                capture("supervisor", completed_tasks=completed, correction=correction, source_count=snapshot["source_count"])
                if completed == 0:
                    calls = [{"id": f"task-{i}", "name": "ConductResearch", "args": {
                        "research_topic": label, "dimensions": [label]}} for i, label in enumerate(labels)]
                elif (not correction or case == "T32") and not modern:
                    calls = [{"id": "broken", "name": "ConductResearch", "args": {"coverage": []}}]
                else:
                    findings = []
                    for row in snapshot["directions"]:
                        material = next(item for item in snapshot["materials"] if row["dimensions"][0] in item["text"]
                                        and (not item.get("question_ids") or row["id"] in item["question_ids"]))
                        findings.append({"direction_id": row["id"], "decision_id": "corrected-close",
                            "judgment": "本方向的已确认材料足够回答。", "support": [{"dimension": row["dimensions"][0],
                            **({"object_id": obj} if obj else {}),
                            "judgment": "已核对该方向的实际材料。", "evidence": [material["id"]]}
                            for obj in row.get("object_ids", []) or [None]]})
                    calls = [{"id": "repair_1", "name": "ResearchComplete", "args": {"coverage": findings}}]
                return AIMessage(content="", tool_calls=calls)
            require_dispatch_metering()
            review = str(messages[0].content).startswith("对完整报告")
            capture("review" if review else "writing", messages=[str(message.content) for message in messages])
            count("light-review" if review else "writer")
            if review:
                await apause("tool-call-review")
                return AIMessage(content='{"issues":[]}', response_metadata={"finish_reason": "stop"},
                                 usage_metadata={"input_tokens": 30, "output_tokens": 10, "total_tokens": 40})
            report = "# 合成工具调用验收报告\n\n" + "\n\n".join(
                f"{label}：已取得该方向的研究材料，真实条件与可回读来源保持一致。[{i + 1}]"
                for i, label in enumerate(labels))
            if case != "T26" and not modern:
                report += "\n\n研究汇总未得到有效下一步，已保留完成的研究结果。部分方向尚未作覆盖判断，不能据此补造结论。"
            report += "\n\n## 来源\n" + "\n".join(f"[{i + 1}] 合成官方资料 https://docs.example.org/tool-call/{start}"
                                                  for i, (start, _) in enumerate(intervals))
            return AIMessage(content=report, response_metadata={"finish_reason": "stop"},
                             usage_metadata={"input_tokens": 50, "output_tokens": 20, "total_tokens": 70})

    def search(args):
        dispatch_query()
        count("search")
        label, _, _, position = args["query"].split()
        index = labels.index(label)
        start, end = intervals[index]
        selected = range(start + int(position) * 3, min(end, start + (int(position) + 1) * 3))
        results = {}
        for source in selected:
            url = f"https://docs.example.org/tool-call/{source}"
            text = (f"Alpha and Beta Desktop：{label}的已确认合成材料；" + "；".join(labels)
                    + "均仅适用于已确认版本。")
            record_source_evidence(url, {"title": label, "raw_content": text})
            results[url] = {"title": label, "content": text}
        from deep_research.research_events import current_research_task_id
        capture("query", task_id=current_research_task_id(), query=args["query"], sources=list(results))
        return fixture.format_search_output(results)

    def proposal(schema, prompt):
        count("scope-model")
        context = json.loads(prompt[prompt.index('{"用户原话与自填方向"'):])
        original = context["用户原话与自填方向"][0]
        objects = []
        if modern:
            if not context["查询已使用"]:
                return schema(action="lookup", queries=["Alpha Beta Desktop identity"], read_ids=[],
                              objects=[], directions=[], excluded=[], notice=None)
            objects = [{"slot": slot, "name": name, "selected": identity, "status": "identified", "candidates": [
                {"id": identity, "name": name, "description": "公开合成对象", "source_ids": [source]}]}
                for slot, name, identity, source in [("left", "Alpha", "alpha", "s1"), ("right", "Beta Desktop", "beta", "s2")]]
        return schema(action="ready", queries=[], read_ids=[], notice=None, objects=objects, excluded=[],
                      directions=[{"id": f"d-{i}", "title": label, "checked": True} for i, label in enumerate(labels)],
                      questions=[{"id": f"question-{i}", "text": label, "requirement_index": 0,
                                  "user_requirement": label if label in original else original[:500],
                                  "object_ids": ["alpha", "beta"] if modern else [],
                                  "group": "比较" if case != "questions-three-groups" else f"组{i}", "conditions": [], "checked": True}
                                 for i, label in enumerate(labels)])

    async def proposal_search(query, timeout):
        count("scope-search")
        return [{"title": name, "content": name + " 公开合成对象", "url": url} for name, url in (
            ("Alpha", "https://alpha.example.org/docs"), ("Beta Desktop", "https://beta.example.org/docs"))]

    async def old_second_round(state):
        if case == "S13" and state.get("research_iterations") == 1 and not (directory / "old-decision-seeded").exists():
            reservation = reserve_operation("supervisor_decision", "supervisor:2", dimension="supervisor")
            mark_dispatched(reservation)
            with operation_scope("supervisor_decision", "supervisor:2"), request_attempt(messages="synthetic historical decision") as usage:
                count("supervisor")
                usage.observe(AIMessage(content="", usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}))
            settle_operation(reservation, result={"safe": "historical summary only"})
            (directory / "old-decision-seeded").write_text("synthetic", encoding="utf-8")
            raise RuntimeError("Synthetic historical interruption before saving a decision")
        return await fixture.supervisor.supervisor(state)

    model_config.init_chat_model = Model
    fixture.supervisor.supervisor_model_with_tools = Model(role="SUPERVISOR")
    fixture.researcher.model_with_tools = Model(role="RESEARCHER")
    fixture.researcher.compress_model = Model(role="COMPRESSION")
    fixture.researcher.tools_by_name["tavily_search"].invoke = search
    fixture.full.writer_model = Model(role="FINAL_REPORT")
    scoping_service.decide = proposal
    if modern:
        from deep_research import scoping_reads
        scoping_reads.search_once = proposal_search
    if case == "S13":
        graph = StateGraph(fixture.supervisor.SupervisorState)
        graph.add_node("supervisor", old_second_round)
        graph.add_node("supervisor_tools", fixture.supervisor.supervisor_tools)
        graph.add_edge(START, "supervisor")
        fixture.full.supervisor_agent = graph.compile()
    from starlette.responses import JSONResponse
    from starlette.routing import Route
    from deep_research.submission_journal import get_submission_journal
    async def inspection(request):
        journal = get_submission_journal()
        thread, research = request.query_params["thread_id"], request.query_params["research_id"]
        with journal.connection() as db:
            rounds = [{"iteration": row["iteration"], "decision": json.loads(row["decision"])} for row in db.execute(
                "SELECT iteration,decision FROM research_rounds WHERE thread_id=? AND research_id=? ORDER BY iteration", (thread, research))]
            tasks = [{"id": row["id"], "topic": row["topic"], "status": row["status"], "plan": json.loads(row["plan"]),
                      "result": json.loads(row["result"] or "{}")} for row in db.execute(
                "SELECT t.*,p.plan FROM research_tasks t JOIN research_task_plans p ON p.task_id=t.id WHERE t.thread_id=? AND t.research_id=? ORDER BY t.rowid",
                (thread, research))]
        return JSONResponse({"inputs": [json.loads(line) for line in inputs.read_text(encoding="utf-8").splitlines()],
                             "rounds": rounds, "tasks": tasks})
    return [Route("/atlas-tool-call/inspection", inspection)]
