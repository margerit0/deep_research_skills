"""Synthetic archive restoration and counted outbound ends for native H3/H4.

The archive initializer writes original historical facts into the real stores;
it never manufactures a recovery or an allowed receipt. The workbench obtains
all permissions from the unmodified submission API and clicks the real action.
"""

import asyncio
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from starlette.responses import JSONResponse
from starlette.routing import Route

from tests.stabilize_delivery_fixtures import sample, material_state


def install(fixture, directory, count, apause):
    from deep_research import model_config, scoping_service, scoping_reads, submission_api
    from deep_research.source_evidence import record_source_evidence
    from deep_research.usage_accounting import mark_usage_dispatched, require_dispatch_metering
    name = (directory / "stabilize-fixture").read_text().strip()
    data = sample(name)

    def capture(kind, messages, **details):
        mark_usage_dispatched()
        count(kind)
        record = {"kind": kind, "input_sha256": hashlib.sha256("\n".join(str(m.content) for m in messages).encode()).hexdigest(), **details}
        target = directory / "stabilize-inputs.jsonl"
        with target.open("a", encoding="utf-8") as output:
            output.write(json.dumps(record, ensure_ascii=False) + "\n")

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
            capture("compression" if self.role == "COMPRESSION" else "researcher", messages)
            if self.role == "COMPRESSION":
                return AIMessage(content="已保留 Alpha 与 Beta Desktop 的定位、功能及来源限定。")
            if any(isinstance(m, ToolMessage) and m.name == "tavily_search" for m in messages):
                return AIMessage(content="材料已经取得，保留同版限定后整理。")
            return AIMessage(content="", tool_calls=[{"name": "tavily_search", "id": "material-search", "args": {"query": "Alpha Beta Desktop positioning functionality"}}])
        async def ainvoke(self, messages):
            if self.role == "SUPERVISOR":
                capture("supervisor", messages)
                if any(isinstance(m, ToolMessage) and m.name == "ConductResearch" for m in messages):
                    return AIMessage(content="现有材料足够写作，保留尚待判断条件。", tool_calls=[{"name": "ResearchComplete", "id": "finish", "args": {}}])
                from deep_research.accepted_research_scope import direction_id
                import re
                match = next(re.finditer(r'\{"version":1,"details_version":1,', str(messages[0].content)), None)
                view = json.JSONDecoder().raw_decode(messages[0].content[match.start():])[0] if match else {}
                ids = [row["id"] for row in view.get("directions", [])
                       if set(row.get("dimensions", [])) & {"比较定位", "比较功能"}]
                return AIMessage(content="", tool_calls=[{"name": "ConductResearch", "id": "accepted-comparison", "args": {
                    "research_topic": "比较 Alpha 与 Beta Desktop 的定位和功能。", "object_ids": ["alpha", "beta-desktop"],
                    "direction_ids": ids or [direction_id("比较定位"), direction_id("比较功能")],
                }}])
            require_dispatch_metering()
            is_review = messages[0].content.startswith("对完整报告")
            if is_review:
                payload = json.loads(messages[-1].content)
                revised = "修订后保留条件" in payload["report"]
                await apause("stabilize-recheck" if revised else "stabilize-review")
                material = payload["same_version_material"]
                text = "\n".join(row["text"] for row in material)
                quotes = [*data.get("official_quotes", []), *data.get("mobile_quotes", [])]
                capture("light-review", messages, source_characters=sum(len(row["text"]) for row in material),
                        key_passages=[quote for quote in quotes if quote in text], report_sha256=hashlib.sha256(payload["report"].encode()).hexdigest())
                if revised and (directory / "stabilize-unknown-review").exists():
                    await apause("stabilize-unknown-review")
                    return AIMessage(content="")
                if name == "H4":
                    assert all(quote in text for quote in quotes), "Review must actually receive the later original passages"
                return AIMessage(content=json.dumps({"issues": [] if revised or name == "H3" else data["light_issues"]}, ensure_ascii=False),
                                 response_metadata={"finish_reason": "stop"}, usage_metadata={"input_tokens": 900, "output_tokens": 100, "total_tokens": 1000})
            revision = messages[0].content.startswith("依据用户原始需求")
            await apause("stabilize-write" if revision else "stabilize-initial-write")
            details = {}
            if revision:
                content = messages[-1].content
                material = json.loads(content.split("\n\n同版材料：\n", 1)[1])
                text = "\n".join(row["text"] for row in material["sources"])
                quotes = [*data.get("official_quotes", []), *data.get("mobile_quotes", [])]
                missing = [quote for quote in [*quotes, *data.get("quotes_without_coordinates", [])]
                           if quote not in text]
                if missing:
                    capture("writer-material-rejected", messages,
                            source_characters=material["source_text_characters"], missing_passages=missing,
                            source_ranges=[{key: row.get(key) for key in ("url", "start", "end")}
                                           for row in material["sources"]])
                assert all(quote in text for quote in quotes)
                if name == "H3":
                    assert all(quote in text for quote in data["quotes_without_coordinates"])
                details = {"source_characters": material["source_text_characters"], "key_passages": quotes,
                           "parent_sha256": data["report_complete"]["sha256"], "optional_coordinates_required": False}
                if (directory / "stabilize-unknown-write").exists():
                    capture("writer", messages, **details)
                    await apause("stabilize-unknown-write")
                    return AIMessage(content="", response_metadata={"finish_reason": "length"})
            report = data["report"]
            if revision:
                report = report.replace("\n\n", "\n\n修订后保留条件：按已采用原文收窄结论，保留账户、浏览器登录与例外。\n\n", 1)
            capture("writer", messages, **details)
            return AIMessage(content=report, response_metadata={"finish_reason": "stop"},
                             usage_metadata={"input_tokens": 1000, "output_tokens": 200, "total_tokens": 1200})

    def search(args):
        mark_usage_dispatched()
        count("search")
        assert "Terminal" not in args["query"] and "cost" not in args["query"]
        results = {}
        for page in data["pages"]:
            record_source_evidence(page["url"], {"title": page["title"], "raw_content": page["text"]})
            results[page["url"]] = {"title": page["title"], "content": page["text"]}
        return fixture.format_search_output(results)

    async def proposal_search(query, timeout):
        count("scope-search")
        return [{"title": title, "content": title + " identity and documentation", "url": url}
                for title, url in (("Alpha", data["pages"][0]["url"]), ("Beta Desktop", data["pages"][2]["url"]),
                                   ("Beta Terminal", "https://public.example.invalid/unselected-terminal"))]

    def proposal_decision(schema, prompt):
        count("scope-model")
        context = fixture.proposal_context(prompt)
        if not context["查询已使用"]:
            return schema(action="lookup", queries=["Alpha Beta Desktop identity"], read_ids=[], objects=[], directions=[], excluded=[], notice=None)
        objects = [{"slot": "left", "name": "Alpha", "selected": "alpha", "status": "identified", "candidates": [
                {"id": "alpha", "name": "Alpha", "description": "所选编程代理", "source_ids": ["s1"]}]},
                {"slot": "right", "name": "Beta ADE", "selected": "beta-desktop", "status": "identified", "candidates": [
                    {"id": "beta-desktop", "name": "Beta Desktop", "description": "所选桌面工作台", "source_ids": ["s2"]},
                    {"id": "beta-terminal", "name": "Beta Terminal", "description": "未选择的同名终端", "source_ids": ["s3"]}]}]
        directions = [{"id": "position", "title": "比较定位", "checked": True}, {"id": "features", "title": "比较功能", "checked": True}]
        return schema(action="ready", queries=[], read_ids=[], notice=None, excluded=["成本"], objects=objects,
                      directions=directions, **fixture.proposal_question_fields(prompt, context, directions, objects))

    model_config.init_chat_model = Model
    fixture.supervisor.supervisor_model_with_tools = Model(role="SUPERVISOR")
    fixture.researcher.model_with_tools = Model(role="RESEARCHER")
    fixture.researcher.compress_model = Model(role="COMPRESSION")
    fixture.researcher.tools_by_name["tavily_search"].invoke = search
    fixture.full.writer_model = Model(role="FINAL_REPORT")
    scoping_reads.search_once = proposal_search
    scoping_service.decide = proposal_decision

    async def seed_legacy(request):
        """Restore H3 original facts; the response contains identities only."""
        if name != "H3":
            return JSONResponse({"reason": "history_fixture_unavailable"}, status_code=404)
        from deep_research.atlas_runtime import native_modules, flush_native
        from deep_research.submission_journal import get_submission_journal
        from deep_research.run_configuration import resolve_selection
        from deep_research.research_tasks import ResearchTasks
        from deep_research.event_journal import EventIdentity
        from deep_research.report_streaming import ReportRecorder, get_report_journal
        from deep_research.report_versions import keep_report_version, report_version_state
        thread_id, turn_id = str(uuid4()), str(uuid4())
        journal = get_submission_journal()
        configuration = resolve_selection()
        body = {"research_id": data["research_id"], "text": data["first_inputs"][0], "expected_turn_id": None}
        record = journal.reserve(thread_id, turn_id, body, configuration)
        parent = record["attempts"][-1]
        connect, lock, runs, threads, _ = native_modules()
        async with connect() as conn, lock:
            async for _ in await threads.put(conn, UUID(thread_id), metadata={"graph_id": "research_agent_full"}, if_exists="raise"):
                pass
            assistant = next(a for a in conn.store["assistants"] if a["graph_id"] == "research_agent_full")
            metadata = {"atlas_research_id": data["research_id"], "atlas_turn_id": turn_id, "atlas_attempt_id": parent["attempt_id"]}
            async for _ in await runs.put(conn, assistant["assistant_id"], {"config": {"configurable": {"graph_id": "research_agent_full"}}},
                                         thread_id=UUID(thread_id), run_id=UUID(parent["run_id"]), status="success", metadata=metadata,
                                         prevent_insert_if_inflight=True):
                pass
            state = material_state(data, policy_version=None)
            state.update(active_turn_id=turn_id, research_phase="writing", supervisor_status="partial", research_iterations=4,
                         effective_config=configuration, research_status="partial", research_brief=body["text"],
                         notes=["已保存的三项旧任务成果与完整原文。"], messages=[HumanMessage(content=body["text"], id=turn_id)],
                         final_report="", report_research_id="", research_errors=[])
            tasks = ResearchTasks(journal, thread_id, record, state)
            calls = [{"name": "ConductResearch", "id": f"legacy-plan-{i}", "args": {"research_topic": "已受理历史比较任务"}} for i in range(9)]
            tasks.save_decision(1, AIMessage(content="", tool_calls=calls), calls)
            for i in range(9):
                task_id = tasks.task_id(1, f"legacy-plan-{i}")
                if i < 6:
                    tasks.reject_pending(task_id, {"failure_reason": "scope_not_authorized", "dispatch_status": "not_dispatched"})
                else:
                    tasks.claim(task_id)
                    tasks.finish(task_id, "completed", {"compressed_research": "已保存历史成果。", "sources": data["sources"], "source_evidence": data["pages"]})
            tasks.snapshot()
            identity = EventIdentity(thread_id, parent["run_id"], data["research_id"], turn_id)
            reports = get_report_journal()
            recorder = ReportRecorder(identity, parent["attempt_id"], lambda _: None, journal=reports, sequence=reports.begin(identity))
            recorder.start()
            for i in range(33):
                recorder.delta(data["report"][len(data["report"]) * i // 33:len(data["report"]) * (i + 1) // 33])
            recorder.emit("finished", sha256=data["report_complete"]["sha256"])
            recorder.close()
            review = {**deepcopy(data["legacy_review"]), "writing_attempt_id": recorder.writing_attempt_id,
                      "research_id": data["research_id"], "run_id": parent["run_id"], "turn_id": turn_id, "attempt_id": parent["attempt_id"]}
            state["report_reviews"] = [review]
            state["report_writing_attempt_id"] = recorder.writing_attempt_id
            state.update(report_version_state(keep_report_version(state, data["report"], review, {
                "thread_id": thread_id, "report_run_id": parent["run_id"], "report_turn_id": turn_id, "report_attempt_id": parent["attempt_id"]})))
            await threads.State.post(conn, {"configurable": {"thread_id": thread_id, "run_id": parent["run_id"]},
                                           "metadata": {"run_id": parent["run_id"]}}, state, as_node="final_report_generation")
            journal.enter_node(parent["run_id"], thread_id, "final_report_generation", state)
            flush_native(checkpoints=True)
        return JSONResponse({"thread_id": thread_id, "turn_id": turn_id, "research_id": data["research_id"], "run_id": parent["run_id"],
                             "attempt_id": parent["attempt_id"], "prompt": body["text"], "report_sha256": data["report_complete"]["sha256"]})

    return [Route("/atlas-fixture/seed-legacy", seed_legacy, methods=["POST"])]
