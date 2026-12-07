"""Run the three fixed M4 research cases on the production native graph."""

import argparse
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from scripts.workflow_m4_budget import (
    CASES,
    LIMITS,
    MAX_BATCH_COMPLETION_TOKENS,
    MAX_BATCH_MODEL_BYTES,
    MAX_COMPLETION_TOKENS,
    MAX_REQUEST_BYTES,
    Budget,
    nasa_source,
)

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / ".local" / "graph-canvas-m4"
CASE_SECONDS = 240
BATCH_SECONDS = 600
NASA = "用中文简洁回答；只引用 NASA 官方网页（nasa.gov 及其子域），并在报告中附可访问的来源链接。"
PROMPTS = {
    "standard": "阿波罗 11 号是哪一天发射、哪一天在月球着陆的？两项都写明年月日，并区分发射与着陆。"
    + NASA,
    "extended": "用两行表格对照哈勃与詹姆斯·韦布太空望远镜的主镜：哈勃口径（米）、韦布主镜的六边形镜段数量。不要把镜段数量当口径。"
    + NASA,
    "clarification": "我想要一份关于‘水星’的简短中文调研，但没有说明是太阳系行星还是同名品牌。调研前必须先问我指哪一个，不要猜。",
}
ANSWER = (
    "指太阳系行星水星。只研究它公转一周与自转一周各约多少地球日（整数即可），要明确区分两者。"
    + NASA
)


def save(directory, name, result):
    """Store the local acceptance evidence without credentials or model diagnostics."""
    (directory / name).write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def provider_endpoint(base, action):
    """Accept only explicit HTTPS provider endpoints without embedded secrets."""
    url = httpx.URL(base)
    if (
        url.scheme != "https"
        or not url.host
        or url.userinfo
        or url.query
        or url.fragment
    ):
        raise ValueError(
            "M4 requires HTTPS provider base URLs without credentials or query"
        )
    return str(url).rstrip("/") + action


def serve(directory, port):
    """Start only the real Atlas app/graphs, with isolated state and guarded transport."""
    from dotenv import load_dotenv
    from starlette.responses import JSONResponse

    if not directory.is_relative_to(
        EVIDENCE.resolve()
    ) or not directory.name.startswith("live-"):
        raise ValueError("M4 server requires a fresh run directory")
    load_dotenv(ROOT / ".env", override=True)
    os.environ.update(
        {
            "LANGSMITH_TRACING": "false",
            "LANGSMITH_TRACING_V2": "false",
            "LANGCHAIN_TRACING": "false",
            "LANGCHAIN_TRACING_V2": "false",
            "LANGGRAPH_NO_VERSION_CHECK": "1",
            "LANGGRAPH_DISABLE_FILE_PERSISTENCE": "false",
            "ATLAS_SUBMISSIONS_ENABLED": "true",
            "ATLAS_WORKFLOW_EDITOR_ENABLED": "true",
            "ATLAS_WORKFLOW_EXECUTION_ENABLED": "true",
            **{
                f"ATLAS_{role}_DB": str(directory / filename)
                for role, filename in (
                    ("EVENT", "events.sqlite3"),
                    ("REPORT_EVENT", "reports.sqlite3"),
                    ("SUBMISSION", "submissions.sqlite3"),
                    ("CONFIG", "configs.sqlite3"),
                )
            },
        }
    )
    from deep_research.workflow_definition import MODEL_ROLES

    endpoints = []
    for role in MODEL_ROLES:
        provider = (
            os.getenv(f"{role}_PROVIDER") or os.getenv("LLM_PROVIDER") or "openai"
        )
        if provider != "openai":
            raise ValueError(
                "M4 transport budget only supports OpenAI-compatible chat completions"
            )
        base = (
            os.getenv(f"{role}_BASE_URL")
            or os.getenv("LLM_BASE_URL")
            or os.getenv("OPENAI_API_BASE")
        )
        endpoints.append(
            provider_endpoint(base or "https://api.openai.com/v1", "/chat/completions")
        )
        configured = os.getenv(f"{role}_MAX_TOKENS") or str(MAX_COMPLETION_TOKENS)
        os.environ[f"{role}_MAX_TOKENS"] = str(
            min(int(configured), MAX_COMPLETION_TOKENS)
        )
    Budget(
        directory,
        endpoints,
        provider_endpoint(
            os.getenv("TAVILY_API_URL") or "https://api.tavily.com", "/search"
        ),
        port,
    ).install()
    os.chdir(directory)
    sys.path[:0] = [str(ROOT), str(ROOT / "src")]

    from langgraph_api.cli import run_server

    from deep_research.atlas_api import app

    async def identity(_request):
        return JSONResponse({"run_directory": directory.name})

    app.add_route("/m4/identity", identity)
    config = json.loads((ROOT / "langgraph.json").read_text(encoding="utf-8"))
    run_server(
        host="127.0.0.1",
        port=port,
        reload=False,
        open_browser=False,
        allow_blocking=True,
        disable_persistence=False,
        graphs={
            "research_workflow": config["graphs"]["research_workflow"],
            "research_agent_full": "deep_research.research_agent_full:agent",
        },
        http={"app": "deep_research.atlas_api:app"},
    )


def request(client, method, path, body=None, *, params=None):
    """Never retry a submission POST or print its response body."""
    response = client.request(method, path, json=body, params=params)
    response.raise_for_status()
    return response.json()


def ref(revision):
    """Return the immutable identity pinned by the submission API."""
    return {key: revision[key] for key in ("workflow_id", "revision_id")}


def revisions(client):
    """Publish and read back standard v1 and a v2 with both real extensions."""
    draft = request(
        client,
        "POST",
        "/atlas/workflows",
        {
            "name": "M4 NASA acceptance",
            "request_id": str(uuid4()),
            "source": {"kind": "template", "template_id": "standard_research"},
        },
    )
    base = f"/atlas/workflows/{draft['workflow_id']}"

    def publish(value):
        published = request(
            client,
            "POST",
            f"{base}/publish",
            {
                "request_id": str(uuid4()),
                "expected_edit_version": value["edit_version"],
            },
        )
        readback = request(
            client, "GET", f"{base}/revisions/{published['revision_id']}"
        )
        if readback != published:
            raise RuntimeError("Published revision did not round-trip")
        return readback

    standard = publish(draft)
    draft = request(client, "GET", base)
    document = draft["document"]
    definition = document["definition"]
    for before, after, kind, instructions in (
        (
            "write_research_brief",
            "supervisor_subgraph",
            "optimize_plan",
            "逐项保留用户原要求，明确要核对的主镜指标与来源范围。",
        ),
        (
            "supervisor_subgraph",
            "final_report_generation",
            "organize_notes",
            "按两台望远镜分别整理指标与出处；保留原始数值、单位与来源。",
        ),
    ):
        index = next(
            i for i, node in enumerate(definition["nodes"]) if node["id"] == after
        )
        node_id = f"m4_{kind}"
        definition["nodes"].insert(
            index,
            {
                "id": node_id,
                "type": kind,
                "type_version": 1,
                "parameters": {"instructions": instructions},
            },
        )
        edge = next(edge for edge in definition["edges"] if edge["source"] == before)
        edge["target"] = node_id
        definition["edges"].append(
            {"id": f"from_{kind}", "source": node_id, "target": after}
        )
    saved = request(
        client,
        "PUT",
        f"{base}/draft",
        {
            "document": document,
            "expected_edit_version": draft["edit_version"],
        },
    )
    return standard, publish(saved)


def turn(client, revision, thread, research, prompt, deadline, previous=None):
    """Read one turn's receipt, checkpoint, run list and sealed parent events."""
    turn_id = str(uuid4())
    path = f"/atlas/threads/{thread}/submissions/{turn_id}"
    body = {"research_id": research, "text": prompt, "expected_turn_id": previous}
    if previous is None:
        body["workflow_ref"] = ref(revision)
    receipt = request(client, "POST", path, body)
    while receipt["status"] not in {"completed", "blocked", "rejected", "interrupted"}:
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Unfinished M4 native turn {turn_id}")
        time.sleep(0.8)
        receipt = request(client, "GET", path)
    values = request(client, "GET", f"/threads/{thread}/state")["values"]
    runs = request(client, "GET", f"/threads/{thread}/runs?limit=10")
    run = receipt.get("run_id")
    page = (
        request(
            client,
            "GET",
            f"/atlas/threads/{thread}/runs/{run}/workflow-events",
            params={
                "research_id": research,
                "turn_id": turn_id,
                "attempt_id": receipt["attempt_id"],
                "limit": 100,
            },
        )
        if run
        else {}
    )
    binding = values.get("workflow_binding") or {}
    events = page.get("events", [])
    identity = {
        "thread_id": thread,
        "research_id": research,
        "turn_id": turn_id,
        "run_id": run,
        "attempt_id": receipt.get("attempt_id"),
    }
    return values, {
        "identity": identity,
        "previous_turn_id": previous,
        "run_status": next(
            (row["status"] for row in runs if row["run_id"] == run), None
        ),
        "run_count": len(runs),
        "receipt_status": receipt["status"],
        "research_status": values.get("research_status"),
        "phase": values.get("research_phase"),
        "error_codes": [error["code"] for error in values.get("research_errors", [])],
        "binding_matches": all(receipt.get(key) == val for key, val in identity.items())
        and values.get("active_research_id") == research
        and values.get("active_turn_id") == turn_id
        and binding == receipt.get("workflow_binding")
        and binding.get("workflow_ref") == ref(revision)
        and binding.get("semantic_hash") == revision["semantic_hash"],
        "report_matches": all(
            values.get(f"report_{key}") == identity[key]
            for key in (
                "research_id",
                "turn_id",
                "run_id",
                "attempt_id",
            )
        ),
        "events_confirmed": bool(
            events
            and page.get("sealed")
            and not page.get("gap")
            and not page.get("has_more")
        )
        and all(
            event["sequence"] == index
            and event["workflow_ref"] == ref(revision)
            and event["semantic_hash"] == revision["semantic_hash"]
            and all(event.get(key) == val for key, val in identity.items())
            for index, event in enumerate(events, 1)
        ),
        "events": [
            {key: event[key] for key in ("node_id", "kind", "elapsed_ms")}
            for event in events
        ],
    }


def inspect_report(case, revision, values, summary):
    """Separate machine-checkable delivery and provenance from manual fact review."""
    report = (values.get("final_report") or "").strip()
    evidence = values.get("source_evidence") or []
    sources = values.get("sources") or []

    def canonical(url):
        return urlsplit(url).geturl().split("#", 1)[0].rstrip("/")

    urls = {canonical(source["url"]) for source in sources}
    cited = {
        canonical(url.rstrip(".,;。；"))
        for url in re.findall(r'https?://[^\s<>()\[\]"`]+', report)
    }
    retrieved = {
        canonical(item["url"])
        for item in evidence
        if item.get("text") and item.get("body_sha256")
    }
    complete_nodes = [
        event["node_id"] for event in summary["events"] if event["kind"] == "completed"
    ]
    expected_nodes = [
        node["id"] for node in revision["document"]["definition"]["nodes"][1:-1]
    ]
    checks = {
        "terminal_succeeded": summary["research_status"] == "succeeded"
        and summary["run_status"] == "success",
        "bound_report_owned": summary["binding_matches"] and summary["report_matches"],
        "exact_parent_path": summary["events_confirmed"]
        and complete_nodes == expected_nodes,
        "single_run_per_turn": summary["run_count"]
        == (2 if case == "clarification" else 1),
        "body_and_notes": bool(
            report and values.get("notes") and not report.startswith("## 研究未完成")
        ),
        "official_retrieved_citations": bool(cited)
        and cited <= (urls & retrieved)
        and all(map(nasa_source, urls)),
        "extension_output": case != "extended" or bool(values.get("organized_notes")),
    }
    return (
        report,
        checks,
        sources,
        [
            {
                key: item[key]
                for key in (
                    "url",
                    "retrieval",
                    "body_kind",
                    "body_sha256",
                    "body_characters",
                )
            }
            for item in evidence
        ],
    )


def run_cases(client, directory):
    """Attempt each fixed sample once; abort the batch rather than retry a live turn."""
    standard, extended = revisions(client)
    save(directory, "revisions.json", [standard, extended])
    batch_deadline = time.monotonic() + BATCH_SECONDS
    results = {}
    for case in CASES:
        (directory / "case").write_text(case, encoding="ascii")
        deadline = min(batch_deadline, time.monotonic() + CASE_SECONDS)
        thread, research = str(uuid4()), str(uuid4())
        request(client, "POST", "/threads", {"thread_id": thread})
        revision = extended if case == "extended" else standard
        values, summary = turn(
            client, revision, thread, research, PROMPTS[case], deadline
        )
        result = {"revision": ref(revision), "turns": [summary]}
        results[case] = result
        if case == "clarification":
            message = (values.get("messages") or [{}])[-1]
            result["real_question"] = (
                message.get("content") if message.get("type") == "ai" else None
            )
            result["clarification_gate"] = bool(
                summary["research_status"] == "awaiting_input"
                and summary["binding_matches"]
                and summary["events_confirmed"]
                and summary["run_count"] == 1
                and not values.get("final_report")
                and result["real_question"]
            )
            if result["clarification_gate"]:
                save(directory, "results.json", results)
                values, summary = turn(
                    client,
                    revision,
                    thread,
                    research,
                    ANSWER,
                    deadline,
                    summary["identity"]["turn_id"],
                )
                result["turns"].append(summary)
        report, checks, sources, evidence = inspect_report(
            case, revision, values, summary
        )
        if report:
            (directory / f"{case}.md").write_text(report + "\n", encoding="utf-8")
        result.update(checks=checks, sources=sources, source_evidence=evidence)
        save(directory, "results.json", results)
        sys.stdout.write(
            f"{case}: {summary['research_status']}; {sum(checks.values())}/{len(checks)} automatic checks\n"
        )
        sys.stdout.flush()
    return all(
        all(result["checks"].values()) and result.get("clarification_gate", True)
        for result in results.values()
    )


def run():
    """Launch one short-lived native server and stop only that process tree."""
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="live-", dir=EVIDENCE))
    save(
        directory,
        "manifest.json",
        {
            "prompts": PROMPTS,
            "clarification_answer": ANSWER,
            "turns": "one per sample plus one conditional reply",
            "per_case_attempts": LIMITS,
            "max_request_bytes": MAX_REQUEST_BYTES,
            "batch_model_request_bytes": MAX_BATCH_MODEL_BYTES,
            "max_request_completion_tokens": MAX_COMPLETION_TOKENS,
            "batch_requested_completion_tokens": MAX_BATCH_COMPLETION_TOKENS,
            "case_seconds": CASE_SECONDS,
            "batch_seconds": BATCH_SECONDS,
            "currency_cost": None,
            "search": "basic only",
            "manual_fact_review_required": True,
        },
    )
    sys.stdout.write(f"M4 evidence: {directory}\n")
    sys.stdout.flush()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with (
        (directory / "server.log").open("wb") as log,
        httpx.Client(
            base_url=f"http://127.0.0.1:{port}",
            trust_env=False,
            timeout=12,
        ) as client,
    ):
        child = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "scripts.workflow_m4_live",
                "--allow-external",
                "--serve",
                str(directory),
                str(port),
            ],
            cwd=ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        try:
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline and child.poll() is None:
                try:
                    if (
                        request(client, "GET", "/m4/identity").get("run_directory")
                        == directory.name
                    ):
                        config = request(client, "GET", "/atlas/config")
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.2)
            else:
                raise RuntimeError(
                    "Isolated native server did not start; see its local log"
                )
            if not all(
                config.get(f"workflow_{kind}_version") == 1
                for kind in ("editor", "execution", "events")
            ):
                raise RuntimeError(
                    "Isolated server does not advertise production workflow capabilities"
                )
            save(directory, "models.json", config["models"])
            return run_cases(client, directory)
        except Exception as error:
            save(
                directory,
                "failure.json",
                {
                    "exception": type(error).__name__,
                    "message": str(error)
                    if isinstance(error, TimeoutError | RuntimeError)
                    else None,
                },
            )
            raise
        finally:
            if child.poll() is None:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/PID", str(child.pid), "/T", "/F"],
                        capture_output=True,
                        check=False,
                    )
                else:
                    child.terminate()
                try:
                    child.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=10)


def main():
    """Require explicit permission before starting the real-model server."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--allow-external",
        action="store_true",
        help="use configured live model and Tavily endpoints",
    )
    parser.add_argument("--serve", nargs=2, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not args.allow_external:
        parser.error(
            "real paid/limited calls require --allow-external; see the M4 record for caps"
        )
    if args.serve:
        serve(Path(args.serve[0]).resolve(), int(args.serve[1]))
    else:
        sys.exit(0 if run() else 1)


if __name__ == "__main__":
    main()
