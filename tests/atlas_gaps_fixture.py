"""Counted local ends for S: the actual graph produces coverage and receipts.

The workbench starts a fresh confirmed research.  No coverage, report permission
or final explanation is seeded into a browser or a historical checkpoint.
"""

from copy import deepcopy
import hashlib
import json
import re

from langchain_core.messages import AIMessage, ToolMessage

from tests.gaps_citation_fixtures import gaps_sample


def install(fixture, directory, count, apause):
    from deep_research import model_config, scoping_service, scoping_reads
    from deep_research.accepted_research_scope import direction_id
    from deep_research.source_evidence import record_source_evidence
    from deep_research.usage_accounting import mark_usage_dispatched, require_dispatch_metering

    theme = (directory / "gaps-fixture").read_text().strip()
    data = gaps_sample(theme)
    left, right = ("Orion", "Meridian") if theme == "tools" else ("North Gallery", "River Museum")
    dimension = "代理编排" if theme == "tools" else "预约规则"
    subject = "subagent" if theme == "tools" else "group_booking"
    owner_pages = data["pages"]
    inputs = directory / "gaps-inputs.jsonl"

    def capture(kind, messages, **details):
        mark_usage_dispatched()
        count(kind)
        text = "\n".join(str(message.content) for message in messages)
        with inputs.open("a", encoding="utf-8") as output:
            output.write(json.dumps({"kind": kind, "input_sha256": hashlib.sha256(text.encode()).hexdigest(),
                                     "input_characters": len(text), **details}, ensure_ascii=False) + "\n")

    def key_checks(material):
        text = "\n".join(row["text"] for row in material)
        keys = data["key_passages"]
        checks = {key: value in text for key, value in keys.items() if isinstance(value, str)}
        checks["table_rows"] = [row in text for row in keys["table_rows"]]
        return checks

    def current_view(messages):
        decoder = json.JSONDecoder()
        for message in messages:
            content = str(message.content)
            for match in re.finditer(r'\{"version":1,"details_version":1,', content):
                try:
                    value, _ = decoder.raw_decode(content[match.start():])
                except ValueError:
                    continue
                if isinstance(value.get("materials"), list):
                    return value
        raise AssertionError("The supervisor must receive the actual serialized material snapshot")

    def current_group():
        from deep_research.research_events import current_research_task_id
        from deep_research.research_tasks import current_tasks
        tasks, task_id = current_tasks(), current_research_task_id()
        assert tasks is not None and task_id, "The native worker must own a real accepted task"
        return next(index for index in range(1, 5)
                    if tasks.task_id(1 if index < 4 else 2, f"s-task-{index}") == task_id)

    class Model:
        def __init__(self, model="fixture/model", role=None, **kwargs):
            self.model_name, self.role, self.tool_schema = model, role, []

        def bind_tools(self, tools, **kwargs):
            from langchain_core.utils.function_calling import convert_to_openai_tool
            self.tool_schema = [convert_to_openai_tool(tool) for tool in tools]
            names = [item["function"]["name"] for item in self.tool_schema]
            self.role = "SUPERVISOR" if "ConductResearch" in names else "RESEARCHER"
            return self

        def with_retry(self, **kwargs):
            return self

        def invoke(self, messages):
            if self.role != "RESEARCHER":
                content = "\n".join(str(message.content) for message in messages)
                shown = [page for page in owner_pages if page["url"] in content]
                note = f"已保存 {left} 与 {right} 的同版材料，限定按原文保留。\n" + "\n".join(
                    f"[{index + 1}] {page['title']}: {page['url']}" for index, page in enumerate(shown)
                )
                capture("compression", messages, source_urls=sorted({page["url"] for page in shown}))
                return AIMessage(content=note)
            capture("researcher", messages)
            if any(isinstance(message, ToolMessage) and message.name == "tavily_search" for message in messages):
                return AIMessage(content="已取得本任务正文，整理适用条件和同版来源。")
            content = "\n".join(str(message.content) for message in messages)
            assert left in content and right in content and dimension in content
            # Accepted scope intentionally replaces planner-only task prose.
            # The substitute uses the real task identity for its data partition.
            task = current_group()
            return AIMessage(content="", tool_calls=[{"name": "tavily_search", "id": f"s-search-{task}",
                "args": {"query": f"{left} {right} {dimension} S material group {task}"}}])

        async def ainvoke(self, messages):
            if self.role == "SUPERVISOR":
                view = current_view(messages)
                accepted_direction = next(row["id"] for row in view["directions"] if dimension in row.get("dimensions", []))
                completed = len([message for message in messages
                                 if isinstance(message, ToolMessage) and message.name == "ConductResearch"])
                capture("supervisor", messages, tool_schema=self.tool_schema, material_snapshot=view,
                        completed_tasks=completed)
                if completed < 3:
                    calls = [{"name": "ConductResearch", "id": f"s-task-{index}", "args": {
                        "research_topic": f"比较 {left} 与 {right} 的{dimension}，S 工作项 {index}，核对已确认对象及条件。",
                        "object_ids": ["object-a", "object-b"], "direction_ids": [accepted_direction]}}
                        for index in range(1, 4)]
                elif completed == 3:
                    calls = [{"name": "ConductResearch", "id": "s-task-4", "args": {
                        "research_topic": f"比较 {left} 与 {right} 的{dimension}，S 工作项 4，核对已有条件和例外。",
                        "object_ids": ["object-a", "object-b"], "direction_ids": [accepted_direction],
                        "gap_id": "s-needed-condition", "evidence_gap": f"{right} 缺少已确认范围内的必要适用条件。",
                        "coverage": [{"direction_id": accepted_direction, "decision_id": "s-second-gap",
                            "judgment": "现有材料仍缺少必要限定，针对性核对。", "support": [],
                            "gaps": [{"id": "s-needed-condition", "kind": "condition", "object_id": "object-b",
                                "dimension": dimension, "reason": f"{right} 缺少已确认范围内的必要适用条件。", "necessity": "necessary"}]}]}}]
                else:
                    materials = view["materials"]
                    table_url, guide_url = data["sources"][11]["url"], data["sources"][13]["url"]
                    table = next((row for row in materials if row["url"] == table_url
                                  and data["key_passages"]["table_header"] in row["text"]), None)
                    guide = next((row for row in materials if row["url"] == guide_url
                                  and ("Inspecting records" in row["text"] or "inspecting subagent" in row["text"])), None)
                    assert table and guide, "Both decisive original passages must actually reach the supervisor"
                    assert left in table["text"] and right in table["text"]
                    finding = {"direction_id": accepted_direction, "decision_id": "s-third-round-close",
                        "after": ["s-second-gap"], "resolves": ["s-needed-condition"],
                        "judgment": "现有材料足够交付可确认的比较，但双方原生能力与集成范围尚未对齐。",
                        "support": [
                            {"object_id": "object-a", "dimension": dimension, "judgment": "能力表已核对本对象的可用范围。", "evidence": [table["id"]]},
                            {"object_id": "object-b", "dimension": dimension, "judgment": "集成指南已核对可查看的记录及执行边界。", "evidence": [guide["id"]]},
                        ],
                        "gaps": [{"id": "s-extra-benchmark", "kind": "condition", "category": "missing_condition",
                            "reason": "没有同工作负载速度和成本基准。", "dimension": dimension,
                            "focus": "comparable_benchmark", "subject": "benchmark", "necessity": "additional"}],
                        "conflicts": [{"id": "s-capability-scope", "kind": "conflict", "category": "scope_difference",
                            "reason": "能力表与集成指南分别讨论自身能力和接入功能。",
                            "object_id": "object-b", "dimension": dimension, "focus": "native_capability", "subject": subject,
                            "evidence": [{"material_id": table["id"], "role": "capability_table"},
                                         {"material_id": guide["id"], "role": "integration_guide"}]}]}
                    calls = [{"name": "ResearchComplete", "id": "s-complete", "args": {"coverage": [finding]}}]
                with inputs.open("a", encoding="utf-8") as output:
                    output.write(json.dumps({"kind": "supervisor-result", "completed_tasks": completed,
                                             "returned_tool_calls": calls}, ensure_ascii=False) + "\n")
                return AIMessage(content="", tool_calls=calls)

            require_dispatch_metering()
            review = str(messages[0].content).startswith("对完整报告")
            if review:
                payload = json.loads(messages[-1].content)
                revised = payload["report"] != data["report"]
                material = payload["same_version_material"]
                checks = key_checks(material)
                capture("light-review", messages, report_sha256=hashlib.sha256(payload["report"].encode()).hexdigest(),
                        revised=revised, source_characters=sum(len(row["text"]) for row in material), key_checks=checks,
                        source_refs=payload["source_refs"], material_limitations=payload["material_limitations"],
                        material_ranges=[{key: row[key] for key in ("url", "body_sha256", "start", "end")} for row in material])
                await apause("gaps-recheck" if revised else "gaps-first-review")
                assert all(value if isinstance(value, bool) else all(value) for value in checks.values()), checks
                if not revised:
                    issues = data["light_issues"]
                elif (directory / "gaps-clean-recheck").exists():
                    issues = []
                else:
                    issues = [{"category": "fact", "severity": "important",
                        "problem": "保留的能力表尚不能证明目标对象自身提供全部功能。",
                        "suggestion": "继续保留同版条件与口径边界，不依据本次材料提示自动通过。",
                        "location": "能力比较", "source_refs": [data["ref_numbers"][12]]}]
                return AIMessage(content=json.dumps({"issues": issues}, ensure_ascii=False),
                                 response_metadata={"finish_reason": "stop"},
                                 usage_metadata={"input_tokens": 900, "output_tokens": 100, "total_tokens": 1000})

            revision = str(messages[0].content).startswith("依据用户原始需求")
            details = {"revision": revision}
            if revision:
                payload = json.loads(str(messages[-1].content).split("\n\n同版材料：\n", 1)[1])
                checks = key_checks(payload["sources"])
                details.update(source_characters=payload["source_text_characters"], key_checks=checks,
                               source_refs=payload["source_refs"], reference_material=payload["reference_material"],
                               issue_material=payload["issue_material"],
                               material_ranges=[{key: row[key] for key in ("url", "body_sha256", "start", "end")}
                                                for row in payload["sources"]])
            capture("writer", messages, **details)
            await apause("gaps-write" if revision else "gaps-initial-write")
            if revision:
                assert all(value if isinstance(value, bool) else all(value) for value in checks.values()), checks
            report = data["report"] if not revision or (directory / "gaps-same-report").exists() else data["revision_report"]
            return AIMessage(content=report, response_metadata={"finish_reason": "stop"},
                             usage_metadata={"input_tokens": 1000, "output_tokens": 200, "total_tokens": 1200})

    def search(args):
        mark_usage_dispatched()
        count("search")
        task = int(args["query"].rsplit(" ", 1)[-1])
        group = [page for index, page in enumerate(owner_pages) if index % 4 == task - 1]
        results = {}
        for page in group:
            record_source_evidence(page["url"], {"title": page["title"], "raw_content": page["text"]})
            # Raw bodies above are independently archived. The real tool reply
            # uses short original excerpts, avoiding any summary-provider call.
            keys = data["key_passages"]
            selected = [value for value in keys.values() if isinstance(value, str) and value in page["text"]]
            results[page["url"]] = {"title": page["title"], "content": "\n".join(selected) or page["text"][:160]}
        return fixture.format_search_output(results)

    async def proposal_search(query, timeout):
        count("scope-search")
        return [{"title": label, "content": label + " identity and accepted comparison scope", "url": page["url"]}
                for label, page in [(left, data["pages"][0]), (right, data["pages"][13])]]

    def proposal_decision(schema, prompt):
        count("scope-model")
        context = fixture.proposal_context(prompt)
        if not context["查询已使用"]:
            return schema(action="lookup", queries=[left + " " + right + " identity"], read_ids=[],
                          objects=[], directions=[], excluded=[], notice=None)
        objects = [{"slot": slot, "name": label, "selected": key, "status": "identified", "candidates": [
                {"id": key, "name": label, "description": "已选对象的离线资料身份", "source_ids": [source]}]}
                for slot, label, key, source in [("left", left, "object-a", "s1"), ("right", right, "object-b", "s2")]]
        directions = [{"id": "comparison", "title": dimension, "checked": True}]
        return schema(action="ready", queries=[], read_ids=[], notice=None, excluded=[], objects=objects,
                      directions=directions, **fixture.proposal_question_fields(prompt, context, directions, objects))

    model_config.init_chat_model = Model
    fixture.supervisor.supervisor_model_with_tools = Model(role="SUPERVISOR")
    fixture.researcher.model_with_tools = Model(role="RESEARCHER")
    fixture.researcher.compress_model = Model(role="COMPRESSION")
    fixture.researcher.tools_by_name["tavily_search"].invoke = search
    fixture.full.writer_model = Model(role="FINAL_REPORT")
    scoping_reads.search_once = proposal_search
    scoping_service.decide = proposal_decision
    return []
