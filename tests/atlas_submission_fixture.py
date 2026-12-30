"""Models/tools with durable call counts and externally controlled crash windows."""

import asyncio
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from types import SimpleNamespace
import httpx
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from openai import InternalServerError

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.responses import JSONResponse
from starlette.routing import Route

# This import configures substitutes before importing any model/graph module.
from tests import atlas_fixture_graph as fixture
from deep_research import submission_api
from deep_research.atlas_api import app as atlas_app
from deep_research.atlas_runtime import submissions_enabled
from deep_research.event_journal import INSTANCE_ID
from deep_research.source_evidence import capture_source_evidence, record_source_evidence
from deep_research.usage_accounting import require_dispatch_metering, mark_usage_dispatched
from tests.offline_native_app import FixtureWriteBoundary, isolation_identity

directory = Path(os.environ["ATLAS_SUBMISSION_FIXTURE_DIR"])
audit_path = directory / "calls.sqlite3"
with sqlite3.connect(audit_path) as db:
    db.execute("PRAGMA journal_mode=WAL")
    db.execute(
        "CREATE TABLE IF NOT EXISTS calls (name TEXT NOT NULL, at REAL NOT NULL)"
    )


def count(name):
    if name in {"clarify", "brief", "supervisor", "researcher", "compression", "writer",
                "review", "condition-selection", "excerpt-review", "light-review"}:
        mark_usage_dispatched()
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
acceptance = json.loads(
    (Path(__file__).parent / "fixtures" / "super-agent-acceptance.json").read_text(
        encoding="utf-8"
    )
)
sources = acceptance["sources"]
SUPPLEMENT_URL = "https://peps.python.org/pep-0779/#decision"
probe_supplement = (directory / "report-supplement-fixture").exists()
external_worker_port = directory / "external-worker-search-port"
wrong_public_claim = "CPython 3.13 的自由线程构建正式受支持，仍为可选"


def supplement_revision_fixture():
    return (directory / "pause-probe-supplement-revision").exists()


def report_revision_prompt(prompt):
    return prompt.startswith((
        "对以下候选稿仅作一次来源核对后的修订",
        "只处理下面列出的剩余审核问题。",
    ))


async def fetch_report_source(url):
    assert url == SUPPLEMENT_URL
    count("supplement-read")
    if waiting("report-source"):
        return None
    with capture_source_evidence() as records:
        record_source_evidence(url, {
            "title": "PEP 779 decision", "raw_content": sources["B"]["text"], "retrieval": "specified_url",
        }, section_id="decision" if supplement_revision_fixture() else None)
    return records[0]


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
            {"id": topic, "name": "ConductResearch", "args": {
                "research_topic": topic,
                **({"clarification_question": acceptance["question"]}
                   if topic == "B" and not external_worker_port.exists() else {}),
            }}
            for topic in ("A", "B")
        ])
    return await original_plan(messages)


def research(messages):
    count("researcher")
    if (directory / "parallel-fixture").exists():
        topic = messages[1].content
        if topic == "B" and not external_worker_port.exists():
            assert any(isinstance(m, HumanMessage) and m.content == acceptance["answer"] for m in messages)
        if not any(isinstance(m, ToolMessage) and m.name == "tavily_search" for m in messages):
            return AIMessage(content="", tool_calls=[
                {"id": f"search-{topic}", "name": "tavily_search", "args": {"query": topic}}
            ])
        if topic == "A" and waiting("decision-outage"):
            raise InternalServerError(
                "fixture outage", response=httpx.Response(503, request=httpx.Request("POST", "https://fixture.invalid")),
                body={"code": "server_error"},
            )
        if topic == "A" and (directory / "probe-A-question").exists():
            rejection = next((m for m in messages if isinstance(m, ToolMessage)
                              and m.tool_call_id == "unplanned-question-A"), None)
            if rejection is None:
                count("unplanned-question-A")
                return AIMessage(content="", tool_calls=[{
                    "id": "unplanned-question-A", "name": "request_user_input",
                    "args": {"question": acceptance["question"]},
                }])
            assert rejection.status == "error"
            count("rejected-question-A")
        return AIMessage(content="整理固定来源。")
    return original_research(messages)


def search(args):
    count("search")
    pause("search")
    if (directory / "parallel-fixture").exists():
        topic = args["query"]
        source = sources[topic]
        count(f"search-{topic}")
        if topic == "B" and external_worker_port.exists():
            port = int(external_worker_port.read_text(encoding="utf-8"))
            response = httpx.get(
                f"http://127.0.0.1:{port}/search", params={"pid": os.getpid()}, timeout=45, trust_env=False,
            )
            response.raise_for_status()
        record_source_evidence(source["url"], {"title": topic, "raw_content": source["text"]})
        return fixture.format_search_output({source["url"]: {"title": topic, "content": source["text"]}})
    return original_search(args)


def compress(messages):
    count("compression")
    if (directory / "parallel-fixture").exists():
        if (directory / "fail-compression").exists():
            raise TimeoutError("Fixture compression timed out after retrieval")
        topic = messages[1].content[-1]
        source = sources[topic]
        return AIMessage(content=f"{topic} 受控结论：{source['text']} [来源]({source['url']})")
    return original_compress(messages)


async def write(messages):
    require_dispatch_metering()
    with (directory / "base-model-inputs.jsonl").open("a", encoding="utf-8") as output:
        output.write(json.dumps({"messages": [str(message.content) for message in messages]}, ensure_ascii=False) + "\n")
    if messages[0].content.startswith("对完整报告做一次整体审阅"):
        count("light-review")
        return AIMessage(content='{"issues":[]}', response_metadata={"finish_reason": "stop"},
                         usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15})
    if (directory / "parallel-fixture").exists():
        if supplement_revision_fixture():
            prompt = messages[-1].content
            if report_revision_prompt(prompt) and '"supplemental_correction"' in prompt:
                count("supplement-revision")
                await apause("supplement-revision")
            elif "<Claims to check>" in prompt and SUPPLEMENT_URL in prompt and wrong_public_claim not in prompt:
                await apause("revised-report-audit")
        return fixed_report(messages)
    prompt = messages[-1].content
    if "当前没有候选稿" in messages[0].content:
        count("condition-selection")
        return await original_write(messages)
    if "<Candidate report>" in prompt or "<Verified sources>" in prompt or prompt.startswith("<Claim source excerpts>\n"):
        count("excerpt-review" if prompt.startswith("<Claim source excerpts>\n") else "review")
        return await original_write(messages)
    count("writer")
    await apause("writer")
    return await original_write(messages)


def fixed_report(messages):
    prompt = messages[-1].content
    has_b = sources["B"]["url"] in prompt
    claims_expected = acceptance["claims"]
    anchor_a = {"source_id": 1, "start_line": 1, "end_line": 1}
    anchor_b = {"source_id": 2, "start_line": 1, "end_line": len(sources["B"]["text"].splitlines())}
    if supplement_revision_fixture():
        indexed = {json.loads(metadata)["url"]: int(source_id) for source_id, metadata in re.findall(
            r"^Source (\d+): (\{[^\r\n]+\})$", prompt, re.M,
        )}
        anchor_a["source_id"] = indexed.get(sources["A"]["url"], 1)
        anchor_b["source_id"] = indexed.get(SUPPLEMENT_URL, 2)
    b_lines = sources["B"]["text"].splitlines()
    b_status_line = b_lines.index("Status:") + 1
    incomplete_b = "\n".join(b_lines[b_status_line - 1:b_status_line + 1]) + "\n"
    excerpt_rejected = directory / "incomplete-excerpt-reviewed"
    if messages[0].content.startswith("仅局部修复所列严重错误。"):
        if probe_supplement:
            count("unavailable-revision")
            return AIMessage(content="")
        data = json.loads(messages[1].content)
        targets = data["targets"]
        assert targets and data["sources"]
        if (directory / "probe-incomplete-excerpt").exists():
            assert any("缺少适用版本" in issue for target in targets for issue in target["issues"])
            excerpt_rejected.touch()
        count("writer")
        return AIMessage(content=json.dumps({"edits": [
            {"claim_id": target["claim_id"], "replacement": (
                "根据用户补答，" if "用户补答" in target["original"] else "根据来源原文，"
            ) + target["original"]}
            for target in targets
        ]}, ensure_ascii=False), response_metadata={"finish_reason": "stop"})
    if prompt.startswith("<Claim source excerpts>\n"):
        count("excerpt-review")
        if waiting("fail-review-budget"):
            from deep_research.report_review import ReportReviewBudgetError
            raise ReportReviewBudgetError("total_requests", limit=12, used=12,
                                          review_step="excerpt_review", requests=12)
        if waiting("invalid-review-json"):
            return AIMessage(content='{"checks":', response_metadata={"finish_reason": "stop"})
        if waiting("fail-excerpt-review"):
            response = httpx.Response(504, request=httpx.Request("POST", "http://127.0.0.1/fixture"))
            raise InternalServerError("Fixture gateway timeout", response=response, body=None)
        claims = json.loads(prompt.split("<Claim source excerpts>\n", 1)[1]
                            .split("\n</Claim source excerpts>", 1)[0])
        assert all(claim["excerpts"] and "用户补答" not in claim["text"] for claim in claims)
        checks = []
        for claim in claims:
            if claim["excerpts"] == [{"url": sources["B"]["url"], "text": incomplete_b}]:
                excerpt_rejected.touch()
            checks.append({"claim_id": claim["claim_id"], "issue": ""})
        return AIMessage(content=json.dumps({"checks": checks}), response_metadata={"finish_reason": "stop"})
    if "<Claims to check>" in prompt:
        count("review")
        supplement_review = "本次补充证据的 Source 编号" in messages[0].content
        no_correction = {"supplemental_correction": None} if supplement_review else {}
        if waiting("omit-claim-support"):
            return AIMessage(content=json.dumps({"passed": True, "issues": [], **no_correction}),
                             response_metadata={"finish_reason": "stop"})
        claims = json.loads(prompt.split("<Claims to check>\n", 1)[1].split("\n</Claims to check>")[0])
        if supplement_revision_fixture() and SUPPLEMENT_URL in prompt:
            if wrong := next((claim for claim in claims if wrong_public_claim in claim["text"]), None):
                omitted = directory / "omitted-supplemental-correction"
                if not omitted.exists():
                    omitted.touch()
                    count("omit-supplemental-correction")
                    return AIMessage(content=json.dumps({
                        "passed": False, "issues": ["补充原文确认适用版本为 3.14。"],
                    }), response_metadata={"finish_reason": "stop"})
                assert "上一次遗漏了必填的 supplemental_correction" in messages[0].content
                return AIMessage(content=json.dumps({
                    "passed": False, "issues": ["补充原文确认适用版本为 3.14。"],
                    "supplemental_correction": {"claim_id": wrong["claim_id"],
                                                "correction": claims_expected["publicB"], "source": anchor_b},
                }), response_metadata={"finish_reason": "stop"})
            if waiting("reject-revised-report"):
                return AIMessage(content=json.dumps({
                    "passed": False, "issues": ["修订稿审核未通过。"], **no_correction,
                }), response_metadata={"finish_reason": "stop"})
        support = []
        for claim in claims:
            claim_text = claim["text"]
            if "用户补答" in claim_text:
                first_review = directory / "mixed-review-sent"
                mixed = (directory / "probe-mixed-review").exists() and not first_review.exists()
                if mixed:
                    first_review.touch()
                    count("mixed-review")
                support.append({"claim_id": claim["claim_id"], "evidence": [anchor_b] if mixed else [],
                                "task_reply_ids": [1]})
            else:
                topic = "A" if "GIL" in claim_text else "B"
                anchor = anchor_a if topic == "A" else anchor_b
                if topic == "B":
                    if probe_supplement and SUPPLEMENT_URL in prompt:
                        anchor = {**anchor, "source_id": indexed.get(SUPPLEMENT_URL, 3)
                                  if supplement_revision_fixture() else 3}
                    elif probe_supplement or ((directory / "probe-incomplete-excerpt").exists() and not excerpt_rejected.exists()):
                        anchor = {**anchor, "start_line": b_status_line, "end_line": b_status_line + 1}
                if excerpt_rejected.exists():
                    anchor = {**anchor, "quote": sources[topic]["text"]}
                support.append({"claim_id": claim["claim_id"], "evidence": [anchor]})
        return AIMessage(content=json.dumps({
            "passed": True, "issues": [], "support": support,
            "condition_coverage": [{"condition_id": 1, "claim_ids": [claims[0]["claim_id"]]}],
            **no_correction,
        }), response_metadata={"finish_reason": "stop"})
    if report_revision_prompt(prompt):
        if supplement_revision_fixture() and '"supplemental_correction"' in prompt:
            assert sources["B"]["text"].splitlines()[-1] in messages[-2].content
            assert "所有来源仅在正文末尾的一个 ### 来源 小节列出" in prompt
            count("writer")
            return AIMessage(content=(
                f"CPython 3.13 自由线程构建中，{claims_expected['condition']}。[1]\n"
                f"{claims_expected['publicB']}。[2]\n"
                f"{claims_expected['userB']}。\n\n"
                f"### 来源\n[1] [A]({sources['A']['url']})\n[2] [B]({SUPPLEMENT_URL})"
            ))
        if probe_supplement:
            count("unavailable-revision")
            return AIMessage(content="")
        if excerpt_rejected.exists():
            assert "断言 2 的原文摘录缺少适用版本、对 PEP 779 本身的批准决定" in prompt
        if (directory / "mixed-review-sent").exists():
            assert "断言 3 同时关联用户补答和网页" in prompt
        prompt = messages[-2].content
    elif "<Retrieved source evidence>" not in prompt:
        count("condition-selection")
        return AIMessage(content=json.dumps({
            "prerequisites": [{"condition": claims_expected["condition"], "source": anchor_a}],
            "prerequisites_absent_reason": "",
            "conditions": [],
        }), response_metadata={"finish_reason": "stop"})
    count("writer")
    assert sources["A"]["text"] in prompt and sources["A"]["url"] in prompt
    result = f"# 固定来源报告\n\nCPython 3.13 自由线程构建中，{claims_expected['condition']}[1]。"
    citations = f"\n\n## Sources\n[1] [A]({sources['A']['url']})"
    if has_b:
        assert sources["B"]["text"].splitlines()[-1] in prompt
        public_claim = wrong_public_claim if supplement_revision_fixture() else claims_expected["publicB"]
        result += f"\n\n{public_claim}[2]。"
        if "<Accepted task replies>" in messages[0].content:
            result += f"{claims_expected['userB']}。"
        citations += f"\n[2] [B]({sources['B']['url']})"
    return AIMessage(content=result + citations)


async def parallel_worker(state):
    topic = state["research_topic"]
    count(f"worker-{topic}")
    await apause(f"worker-{topic}")
    return await original_worker.ainvoke(state)


async def stream_write(messages):
    require_dispatch_metering()
    count("writer")
    response = await original_write(messages)
    text = response.content
    middle = max(1, len(text) // 2)
    yield AIMessageChunk(content=text[:middle])
    if waiting("fail-writer-stream"):
        raise ConnectionError("Fixture writer stream dropped")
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
            **isolation_identity(),
        }
    )


if not getattr(fixture, "_atlas_submission_instrumented", False):
    # The native loader imports the same file separately for graph and HTTP app.
    # Instrument the shared graph objects once so the audit counts actual calls.
    fixture._atlas_submission_instrumented = True
    fixture.scope.invoke_with_structured_output_fallback = structured
    fixture.supervisor.supervisor_model_with_tools = SimpleNamespace(ainvoke=plan)
    fixture.researcher.model_with_tools = SimpleNamespace(invoke=research)
    fixture.researcher.tools_by_name["tavily_search"].invoke = search
    fixture.researcher.compress_model = SimpleNamespace(invoke=compress)
    fixture.full.writer_model = SimpleNamespace(ainvoke=write)
    if (directory / "report-streaming-fixture").exists():
        fixture.full.writer_model = SimpleNamespace(astream=stream_write, ainvoke=write)
    if (directory / "parallel-fixture").exists():
        fixture.supervisor.researcher_agent = SimpleNamespace(ainvoke=parallel_worker)
    submission_api.create_native = create_native
    if probe_supplement:
        os.environ["ATLAS_REPORT_SOURCE_ORIGINS"] = "https://peps.python.org"
        submission_api.fetch_report_source = fetch_report_source
    if os.getenv("ATLAS_CONFIG_FIXTURE") == "1":
        from tests.atlas_configuration_fixture import install

        install(fixture, count, structured, plan, research, search, compress, write)
    if (directory / "stabilize-fixture").exists():
        from tests.atlas_stabilize_fixture import install
        fixture._atlas_stabilize_routes = install(fixture, directory, count, apause)
    if (directory / "gaps-fixture").exists():
        from tests.atlas_gaps_fixture import install
        fixture._atlas_stabilize_routes = install(fixture, directory, count, apause)
    if (directory / "tool-calls-fixture").exists():
        from tests.atlas_tool_calls_fixture import install
        fixture._atlas_stabilize_routes = install(fixture, directory, count, apause)
agent = fixture.agent
app = Starlette(
    routes=[*atlas_app.routes, Route("/atlas-fixture/identity", identity), *getattr(fixture, "_atlas_stabilize_routes", [])],
    middleware=[Middleware(FixtureWriteBoundary)],
)
