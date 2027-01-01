"""One native synthetic comparison, using the production graph and stores.

Only model and search ends are replaced. Directions are synthetic model output,
not product templates; admission, queries, coverage and report actions are real.
"""

import json
import re
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from starlette.responses import JSONResponse
from starlette.routing import Route
from tests.comparison_direction_fixtures import CHOICES, LOCATORS, comparison_input


PAGES = {
    "integration": ("https://orca.example.org/integration", "Orca integration",
        "Orca runs Claude Code as an integrated coding tool. This integration guide does not document Claude Code native capabilities."),
    "orca": ("https://orca.example.org/docs/orchestration", "Orca official guide",
        "Orca orchestrates Claude Code and other supported coding agents. Orca assigns parallel work and offers separate workspaces only for supported agents. Orca controls command and file permissions. Orca is suitable for team orchestration."),
    "comparison": ("https://comparison.example.org/guide", "Comparison guide",
        "Claude Code is a coding agent; Orca is an orchestration workbench. Claude Code can be used directly while Orca coordinates agents. Parallel collaboration does not always automatically isolate the workspace. Personal development and team coordination require different choices. Both tools require explicit file and command permissions."),
    "native": ("https://claude.example.org/docs/native", "Claude Code official guide",
        "Claude Code provides native coding, file editing and command execution. Claude Code supports parallel collaboration but this mode does not automatically isolate the workspace; explicit separate worktrees are required. Claude Code controls tool permissions."),
}
EXCEPTION = "does not automatically isolate the workspace"


def install(fixture, directory, count, apause):
    from deep_research import model_config, scoping_service, scoping_reads
    from deep_research.research_budget import dispatch_query
    from deep_research.source_evidence import record_source_evidence
    from deep_research.usage_accounting import require_dispatch_metering
    from deep_research.submission_journal import get_submission_journal
    path = directory / "comparison-inputs.jsonl"

    def capture(kind, **details):
        with path.open("a", encoding="utf-8") as output:
            output.write(json.dumps({"kind": kind, **details}, ensure_ascii=False) + "\n")

    def snapshot(messages):
        questions = {}
        marker = "已确认问题与适用关系："
        for message in messages:
            text = str(message.content)
            if marker in text:
                values = json.JSONDecoder().raw_decode(text.split(marker, 1)[1])[0]
                questions.update({row["id"]: row for row in values})
        for message in messages:
            text = str(message.content)
            match = re.search(r'\{"version":1,"details_version":1,', text)
            if match:
                value = json.JSONDecoder().raw_decode(text[match.start():])[0]
                visible_ids = {row["id"] for row in value["directions"]}
                for identity, question in questions.items():
                    if identity not in visible_ids:
                        value["directions"].append({"id": identity, "dimensions": [question["text"]],
                            "object_ids": question["object_ids"], "status": "pending", "active_gaps": []})
                for row in value["directions"]:
                    if "dimensions" not in row:
                        # The material view may compact its repeated scope
                        # fields. Use only the accepted questions also present
                        # in the actual model messages; never hidden DB facts.
                        question = questions[row["id"]]
                        row["dimensions"] = [question["text"]]
                        row["object_ids"] = question["object_ids"]
                        row.setdefault("active_gaps", [])
                    row["text"] = row["dimensions"][0]
                return value
        raise AssertionError("Actual bounded coverage snapshot is required")

    def page_key(topic):
        if topic.startswith("补查"):
            return "native"
        if topic.startswith("核对 Claude Code"):
            return "integration"
        if topic.startswith("核对 Orca"):
            return "orca"
        return "comparison"

    class Model:
        def __init__(self, model="fixture/model", role=None, **kwargs):
            self.model_name, self.role = model, role

        def bind_tools(self, tools, **kwargs):
            names = [getattr(tool, "name", getattr(tool, "__name__", "")) for tool in tools]
            self.role = "SUPERVISOR" if "ConductResearch" in names else "RESEARCHER"
            return self

        def with_retry(self, **kwargs):
            return self

        def invoke(self, messages):
            count("researcher" if self.role == "RESEARCHER" else "compression")
            topic = next(message.content for message in messages if isinstance(message, HumanMessage))
            from deep_research.research_events import current_research_task_id
            task_id = current_research_task_id()
            if self.role == "RESEARCHER":
                if any(isinstance(message, ToolMessage) and message.name == "tavily_search" for message in messages):
                    return AIMessage(content="本任务原文与条件已保存，结束检索。")
                capture("researcher", task_id=task_id, objective=topic,
                        messages=[{"type": message.type, "content": message.content} for message in messages])
                return AIMessage(content="", tool_calls=[{"id": "actual-query", "name": "tavily_search", "args": {"query": topic}}])
            with get_submission_journal().connection() as db:
                task = db.execute("SELECT topic FROM research_tasks WHERE id=?", (task_id,)).fetchone()
            topic = task["topic"] if task else topic
            key = page_key(topic)
            url, _, body = PAGES[key]
            capture("compression", task_id=task_id, objective=topic, retained_exception=EXCEPTION in body)
            return AIMessage(content=topic + "\n" + body + "\n[1] " + url)

        async def ainvoke(self, messages):
            if self.role == "SUPERVISOR":
                count("supervisor")
                view = snapshot(messages)
                rows = view["directions"]
                by_text = {row["text"]: row for row in rows}
                selected = [row["id"] for row in rows]
                completed = sum(isinstance(m, ToolMessage) and m.name == "ConductResearch" and m.status != "error" for m in messages)
                capture("supervisor", completed_tasks=completed, snapshot=view)
                if not completed:
                    focused = [by_text[CHOICES[i][1]]["id"] for i in (0, 1, 2)]
                    calls = [{"id": "claude-side", "name": "ConductResearch", "args": {
                        "research_topic": "核对 Claude Code 在 Orca 中使用时的产品定位、原生编码能力及并行隔离；定位线索：" + " ".join(LOCATORS),
                        "question_ids": focused, "object_ids": ["claude"]}},
                        {"id": "orca-side", "name": "ConductResearch", "args": {
                            "research_topic": "核对 Orca 如何调度 Claude Code，说明其产品定位、原生能力、并行协作、适用场景和安全权限；仅使用以下已确认来源：" + " ".join(LOCATORS),
                            "question_ids": selected, "object_ids": ["orca"]}},
                        {"id": "joint", "name": "ConductResearch", "args": {
                            "research_topic": "比较 Claude Code 与 Orca 的产品定位、原生编码能力、并行隔离、适用场景和安全权限",
                            "question_ids": selected, "object_ids": ["claude", "orca"]}},
                        {"id": "cancelled-cost", "name": "ConductResearch", "args": {
                            "research_topic": "独立研究使用成本与授权", "question_ids": selected, "object_ids": ["claude", "orca"]}},
                        {"id": "independent-peer", "name": "ConductResearch", "args": {
                            "research_topic": "独立研究 Orca 的其他功能", "question_ids": focused, "object_ids": ["claude"]}}]
                elif not any(item["url"] == PAGES["native"][0] for item in view["materials"]):
                    row = by_text[CHOICES[1][1]]
                    material = next(item for item in view["materials"] if item["url"] == PAGES["integration"][0])
                    finding = {"direction_id": row["id"], "decision_id": "native-boundary", "judgment": "集成方材料只说明调用关系，不能证明原生能力。",
                        "support": [], "gaps": [{"id": "native-check", "kind": "condition", "object_id": "claude", "dimension": row["text"],
                            "reason": "集成材料不能证明 Claude Code 的原生编码能力，需要核对一手资料", "category": "missing_condition",
                            "focus": "native_capability", "necessity": "necessary", "evidence": [{"material_id": material["id"], "role": "integration_guide"}]}]}
                    args = {"research_topic": "补查 Claude Code 的原生编码能力和相应一手原文", "question_ids": [row["id"]],
                            "object_ids": ["claude"], "gap_ref": "native-check", "coverage": [finding]}
                    calls = [{"id": "native-followup", "name": "ConductResearch", "args": args},
                        {"id": "equivalent-followup", "name": "ConductResearch", "args": {**args, "research_topic": "补查 Claude Code 自身的编码能力"}}]
                else:
                    findings = []
                    for row in rows:
                        support = []
                        for obj in row["object_ids"]:
                            key = "native" if obj == "claude" and row["text"] == CHOICES[1][1] else "comparison" if obj == "claude" else "orca"
                            material = next(item for item in view["materials"] if item["url"] == PAGES[key][0] and row["id"] in item.get("question_ids", []))
                            support.append({"object_id": obj, "dimension": row["text"], "judgment": "已按同版原文核对该对象的必要条件及例外。", "evidence": [material["id"]]})
                        findings.append({"direction_id": row["id"], "decision_id": "final-" + row["id"],
                            "judgment": "所选问题已取得双方实际材料，保留模式条件。", "support": support,
                            "after": ["native-boundary"], "resolves": [gap["gap_id"] for gap in row.get("active_gaps", [])]})
                    calls = [{"id": "finish", "name": "ResearchComplete", "args": {"coverage": findings}}]
                return AIMessage(content="", tool_calls=calls)
            require_dispatch_metering()
            review = str(messages[0].content).startswith("对完整报告")
            revision = str(messages[0].content).startswith("依据用户原始需求")
            count("light-review" if review else "writer")
            capture("review" if review else "writing", revision=revision,
                    messages=[str(message.content) for message in messages])
            if review:
                payload = json.loads(messages[-1].content)
                revised = "修订保留例外" in payload["report"]
                assert EXCEPTION in "\n".join(item["text"] for item in payload["same_version_material"])
                await apause("comparison-revised-review" if revised else "comparison-review")
                issues = [{"category": "quality", "severity": "suggestion", "problem": f"可精简第 {i} 处背景", "suggestion": "保留所选问题及真实例外。"} for i in range(6)] if revised else [
                    {"category": "fact", "severity": "important", "problem": "并行协作被写成自动隔离所有工作区", "suggestion": "保留并行协作不自动隔离工作区的原文例外。"},
                    *[{"category": "citation", "severity": "general", "problem": f"第 {i} 处引用可更具体", "suggestion": "保持同版材料对应。"} for i in range(3)]]
                return AIMessage(content=json.dumps({"issues": issues}, ensure_ascii=False), response_metadata={"finish_reason": "stop"},
                                 usage_metadata={"input_tokens": 300, "output_tokens": 60, "total_tokens": 360})
            report = "# 合成比较方向验收报告\n\n" + "\n\n".join(
                question + "\nClaude Code 提供编码与工具执行，Orca 编排代理；个人开发与团队协作按实际权限选择。[1][2]"
                for i, (_, question, _) in enumerate(CHOICES) if i != 3)
            report += "\n\n" + ("修订保留例外：并行协作不自动隔离工作区，应显式使用独立 worktree。[1]" if revision else "所有并行协作都自动隔离工作区。[1]")
            report += "\n\n## 来源\n[1] Claude Code 原生文档 " + PAGES["native"][0] + "\n[2] Orca 官方指南 " + PAGES["orca"][0]
            return AIMessage(content=report, response_metadata={"finish_reason": "stop"}, usage_metadata={"input_tokens": 500, "output_tokens": 150, "total_tokens": 650})

    def search(args):
        dispatch_query()
        count("search")
        from deep_research.research_events import current_research_task_id
        key = page_key(args["query"])
        url, title, body = PAGES[key]
        record_source_evidence(url, {"title": title, "raw_content": body})
        capture("query", task_id=current_research_task_id(), query=args["query"], sources=[url], body=body)
        return fixture.format_search_output({url: {"title": title, "content": body}})

    def proposal(schema, prompt):
        count("scope-model")
        context = fixture.proposal_context(prompt)
        if not context["查询已使用"]:
            return schema(action="lookup", queries=["Claude Code Orca coding identity"], read_ids=[], objects=[], directions=[], excluded=[], notice=None)
        raw = comparison_input(origin=True)
        for index, obj in enumerate(raw["objects"], 1):
            obj["candidates"][0]["source_ids"] = ["s" + str(index)]
        capture("proposal", original=context["用户原话与自填方向"], raw=raw)
        return schema.model_validate(raw)

    async def proposal_search(query, timeout):
        count("scope-search")
        return [{"title": title, "content": title + " 合成开发工具身份资料", "url": url}
                for title, url in zip(("Claude Code", "Orca"), LOCATORS)]

    model_config.init_chat_model = Model
    fixture.supervisor.supervisor_model_with_tools = Model(role="SUPERVISOR")
    fixture.researcher.model_with_tools = Model(role="RESEARCHER")
    fixture.researcher.compress_model = Model(role="COMPRESSION")
    fixture.researcher.tools_by_name["tavily_search"].invoke = search
    fixture.full.writer_model = Model(role="FINAL_REPORT")
    scoping_service.decide, scoping_reads.search_once = proposal, proposal_search

    async def inspection(request):
        journal = get_submission_journal()
        thread, research = request.query_params["thread_id"], request.query_params["research_id"]
        with journal.connection() as db:
            rounds = [{"iteration": row["iteration"], "decision": json.loads(row["decision"])} for row in db.execute(
                "SELECT iteration,decision FROM research_rounds WHERE thread_id=? AND research_id=? ORDER BY iteration", (thread, research))]
            tasks = [{"id": row["id"], "topic": row["topic"], "status": row["status"], "plan": json.loads(row["plan"]), "result": json.loads(row["result"] or "{}")}
                     for row in db.execute("SELECT t.*,p.plan FROM research_tasks t JOIN research_task_plans p ON p.task_id=t.id WHERE t.thread_id=? AND t.research_id=? ORDER BY t.rowid", (thread, research))]
            deliveries = [json.loads(row["snapshot"]) for row in db.execute("SELECT snapshot FROM report_delivery_states WHERE thread_id=? ORDER BY rowid", (thread,))]
        return JSONResponse({"inputs": [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()], "rounds": rounds, "tasks": tasks,
                             "deliveries": deliveries})
    return [Route("/atlas-comparison/inspection", inspection)]
