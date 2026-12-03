"""Models/tools with durable call counts and externally controlled crash windows."""

import asyncio
import json
import os
from pathlib import Path
import sqlite3
import time
from types import SimpleNamespace
from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage

from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

# This import configures substitutes before importing any model/graph module.
from tests import atlas_fixture_graph as fixture
from deep_research import submission_api
from deep_research.atlas_api import app as atlas_app
from deep_research.atlas_runtime import submissions_enabled
from deep_research.event_journal import INSTANCE_ID
from deep_research.source_evidence import record_source_evidence

directory = Path(os.environ["ATLAS_SUBMISSION_FIXTURE_DIR"])
audit_path = directory / "calls.sqlite3"
with sqlite3.connect(audit_path) as db:
    db.execute("PRAGMA journal_mode=WAL")
    db.execute(
        "CREATE TABLE IF NOT EXISTS calls (name TEXT NOT NULL, at REAL NOT NULL)"
    )


def count(name):
    with sqlite3.connect(audit_path, timeout=10) as db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("INSERT INTO calls VALUES (?, ?)", (name, time.time()))


def waiting(point):
    if (directory / f"pause-{point}").exists() and not (
        directory / f"release-{point}"
    ).exists():
        (directory / f"entered-{point}").write_text(INSTANCE_ID, encoding="utf-8")
        return True
    return False


def pause(point):
    deadline = time.monotonic() + 180
    while waiting(point):
        if time.monotonic() > deadline:
            raise TimeoutError("Submission fixture pause expired")
        time.sleep(0.03)


async def apause(point):
    deadline = time.monotonic() + 180
    while waiting(point):
        if time.monotonic() > deadline:
            raise TimeoutError("Submission fixture pause expired")
        await asyncio.sleep(0.03)


original_structured = fixture.scope.invoke_with_structured_output_fallback
original_plan = fixture.supervisor.supervisor_model_with_tools.ainvoke
original_research = fixture.researcher.model_with_tools.invoke
original_search = fixture.researcher.tools_by_name["tavily_search"].invoke
original_compress = fixture.researcher.compress_model.invoke
original_write = fixture.full.writer_model.ainvoke
original_create = submission_api.create_native
original_worker = fixture.supervisor.researcher_agent
facts = {"A": "仅适用于室温 20°C，测量值为 42。", "B": "样品蓝色。"}


def structured(model, schema, prompt):
    point = "brief" if schema is fixture.scope.ResearchQuestion else "clarify"
    count(point)
    pause(point)
    return original_structured(model, schema, prompt)


async def plan(messages):
    count("supervisor")
    if (directory / "parallel-fixture").exists() and not any(
        isinstance(message, ToolMessage) and message.name == "ConductResearch"
        for message in messages
    ):
        return AIMessage(content="", tool_calls=[
            {"id": topic, "name": "ConductResearch", "args": {"research_topic": topic}}
            for topic in ("A", "B")
        ])
    return await original_plan(messages)


def research(messages):
    count("researcher")
    if (directory / "parallel-fixture").exists():
        topic = messages[1].content
        if not any(isinstance(m, ToolMessage) and m.name == "tavily_search" for m in messages):
            return AIMessage(content="", tool_calls=[
                {"id": f"search-{topic}", "name": "tavily_search", "args": {"query": topic}}
            ])
        if topic == "B" and not any(
            isinstance(m, ToolMessage) and m.name == "request_user_input" and m.content == "蓝色"
            for m in messages
        ):
            return AIMessage(content="", tool_calls=[
                {"id": "question-B", "name": "request_user_input", "args": {"question": "B 需要确认样品的颜色是什么？"}}
            ])
        return AIMessage(content="整理固定来源。")
    return original_research(messages)


def search(args):
    count("search")
    pause("search")
    if (directory / "parallel-fixture").exists():
        topic = args["query"]
        url = f"https://example.test/{topic.lower()}"
        count(f"search-{topic}")
        record_source_evidence(url, {"title": topic, "raw_content": facts[topic]})
        return fixture.format_search_output({url: {"title": topic, "content": facts[topic]}})
    return original_search(args)


def compress(messages):
    count("compression")
    if (directory / "parallel-fixture").exists():
        topic = messages[1].content[-1]
        url = f"https://example.test/{topic.lower()}"
        return AIMessage(content=f"{topic} 受控结论：{facts[topic]} [来源]({url})")
    return original_compress(messages)


async def write(messages):
    if (directory / "parallel-fixture").exists():
        return fixed_report(messages)
    count("writer")
    await apause("writer")
    return await original_write(messages)


def fixed_report(messages):
    prompt = messages[-1].content
    has_b = "https://example.test/b" in prompt
    anchor_a = {"source_id": 1, "start_line": 1, "end_line": 1}
    if "<Claims to check>" in prompt:
        count("review")
        claims = json.loads(prompt.split("<Claims to check>\n", 1)[1].split("\n</Claims to check>")[0])
        support = []
        for claim in claims:
            claim_text = claim["text"]
            if "用户补答" in claim_text:
                support.append({"claim_id": claim["claim_id"], "evidence": [], "task_reply_ids": [1]})
            else:
                anchor = anchor_a if "42" in claim_text else {**anchor_a, "source_id": 2}
                support.append({"claim_id": claim["claim_id"], "evidence": [anchor]})
        return AIMessage(content=json.dumps({
            "passed": True, "issues": [], "support": support,
            "condition_coverage": [{"condition_id": 1, "claim_ids": [claims[0]["claim_id"]]}],
        }))
    if "<Retrieved source evidence>" not in prompt:
        count("condition-selection")
        return AIMessage(content=json.dumps({
            "prerequisites": [{"condition": "测量值仅适用于室温 20°C", "source": anchor_a}],
            "prerequisites_absent_reason": "",
            "conditions": [],
        }))
    count("writer")
    assert facts["A"] in prompt and "https://example.test/a" in prompt
    result = "# 固定来源报告\n\n仅适用于室温 20°C 时，A 的测量值为 42[1]。"
    sources = "\n\n## Sources\n[1] [A](https://example.test/a)"
    if has_b:
        assert facts["B"] in prompt
        result += "\n\nB 记录的样品蓝色[2]。"
        if "<Accepted task replies>" in messages[0].content:
            result += "用户补答中提供的颜色是蓝色。"
        sources += "\n[2] [B](https://example.test/b)"
    return AIMessage(content=result + sources)


async def parallel_worker(state):
    topic = state["research_topic"]
    count(f"worker-{topic}")
    await apause(f"worker-{topic}")
    return await original_worker.ainvoke(state)


async def stream_write(messages):
    count("writer")
    response = await original_write(messages)
    text = response.content
    middle = max(1, len(text) // 2)
    yield AIMessageChunk(content=text[:middle])
    await apause("writer-stream")
    yield AIMessageChunk(content=text[middle:])


async def create_native(*args):
    await apause("before-create")
    result = await original_create(*args)
    count("native-created")
    # The durable intent exists, but dispatch acknowledgement and the HTTP
    # response do not. Kill here immediately, without waiting for native flush.
    await apause("after-create")
    return result


async def identity(request):
    with sqlite3.connect(audit_path) as db:
        counts = dict(db.execute("SELECT name, COUNT(*) FROM calls GROUP BY name"))
    return JSONResponse(
        {
            "fixture_id": os.environ["ATLAS_SUBMISSION_FIXTURE_ID"],
            "instance_id": INSTANCE_ID,
            "submission_contract": submissions_enabled(),
            "substitutes": True,
            "calls": counts,
        }
    )


if not getattr(fixture, "_atlas_submission_instrumented", False):
    # The native loader imports the same file separately for graph and HTTP app.
    # Instrument the shared graph objects once so the audit counts actual calls.
    fixture._atlas_submission_instrumented = True
    fixture.scope.invoke_with_structured_output_fallback = structured
    fixture.supervisor.supervisor_model_with_tools = SimpleNamespace(ainvoke=plan)
    fixture.researcher.model_with_tools = SimpleNamespace(invoke=research)
    fixture.researcher.model_with_task_tools = fixture.researcher.model_with_tools
    fixture.researcher.tools_by_name["tavily_search"].invoke = search
    fixture.researcher.compress_model = SimpleNamespace(invoke=compress)
    fixture.full.writer_model = SimpleNamespace(ainvoke=write)
    if (directory / "report-streaming-fixture").exists():
        fixture.full.writer_model = SimpleNamespace(astream=stream_write, ainvoke=write)
    if (directory / "parallel-fixture").exists():
        fixture.supervisor.researcher_agent = SimpleNamespace(ainvoke=parallel_worker)
    submission_api.create_native = create_native
    if os.getenv("ATLAS_CONFIG_FIXTURE") == "1":
        from tests.atlas_configuration_fixture import install

        install(fixture, count, structured, plan, research, search, compress, write)
        fixture.researcher.model_with_task_tools = fixture.researcher.model_with_tools
agent = fixture.agent
app = Starlette(routes=[*atlas_app.routes, Route("/atlas-fixture/identity", identity)])
