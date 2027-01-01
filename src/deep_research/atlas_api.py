"""Atlas acceptance, execution recovery and read APIs alongside LangGraph.

LangGraph loads the root .env before importing apps/graphs. Standalone scripts
must do the same before importing graph modules.
"""

import os
import sys
from contextlib import asynccontextmanager

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.routing import Route

from deep_research.atlas_runtime import (
    initialize_native_runtime,
    workflow_graph_registered,
)
from deep_research.event_journal import EventIdentity, get_event_journal
from deep_research.model_config import MODEL_ROLES, public_model_config
from deep_research.report_streaming import get_report_journal
from deep_research.scoping_events import get_scoping_journal
from deep_research.skill_evolution_api import enabled as evolution_enabled
from deep_research.skill_evolution_api import routes as evolution_routes
from deep_research.activity_events import get_activity_journal
from deep_research.submission_api import get_receipt, recover, submit
from deep_research.workflow_api import routes as workflow_routes
from deep_research.workflow_events import events as workflow_events
from deep_research.workflow_runtime import check_ready as workflow_runtime_ready
from deep_research.workflow_store import get_workflow_store


async def config(request):
    """Expose the running process's model identities and supported controls."""
    payload = public_model_config()
    from deep_research.tool_calls_live import capability
    try:
        live = capability()
        if live:
            payload["tool_calls_live_acceptance"] = live
    except ValueError as exc:
        return JSONResponse({"reason": str(exc)}, status_code=503)
    if evolution_enabled(request):
        payload["skill_evolution_version"] = 1
    payload["activity_events_version"] = 1
    if payload.get("research_event_replay_version") == 1:
        payload["activity_event_replay_version"] = 1
    if len(payload["models"]) != len(MODEL_ROLES):
        return JSONResponse(
            {"detail": "Research models are not ready."}, status_code=503
        )
    try:
        store = get_workflow_store()
        if store is not None:
            await run_in_threadpool(store.check_ready)
            payload["workflow_editor_version"] = 1
            if workflow_graph_registered():
                await run_in_threadpool(workflow_runtime_ready)
                payload["workflow_execution_version"] = 1
                payload["workflow_events_version"] = 1
    except Exception:
        # A storage failure must not remove existing research capabilities.
        pass
    if (payload.get("submission_recovery_version") == 1
            and os.getenv("ATLAS_SCOPING_PROPOSAL_ENABLED", "true").lower() != "false"):
        payload.update(scoping_proposal_version=1, scoping_events_version=1, scoping_display_version=1)
        if payload.get("research_event_replay_version") == 1:
            payload["scoping_event_replay_version"] = 1
    return JSONResponse(payload, headers={"Cache-Control": "no-store"})


async def events(request):
    """Read a bounded page without touching the native run or its execution."""
    try:
        research_id = request.query_params["research_id"]
        turn_id = request.query_params["turn_id"]
        after = int(request.query_params.get("after", "0"))
        limit = int(request.query_params.get("limit", "50"))
        if not all(0 < len(value) <= 128 for value in (research_id, turn_id)):
            raise ValueError("Invalid identity")
        if not 0 <= after <= 2**53 - 1 or not 1 <= limit <= 100:
            raise ValueError("Invalid page")
    except (KeyError, ValueError):
        return JSONResponse(
            {"detail": "Invalid event replay request."}, status_code=400
        )
    identity = EventIdentity(
        str(request.path_params["thread_id"]),
        str(request.path_params["run_id"]),
        research_id,
        turn_id,
    )
    try:
        journal = {
            "report-events": get_report_journal,
            "scoping-events": get_scoping_journal,
            "activity-events": get_activity_journal,
        }.get(request.url.path.rsplit("/", 1)[-1], get_event_journal)()
        if journal is None:
            return JSONResponse(
                {"detail": "Event replay is disabled."}, status_code=404
            )
        payload = await run_in_threadpool(
            journal.read, identity, after, limit, request.query_params.get("journal_id")
        )
    except ValueError:
        return JSONResponse(
            {"detail": "Event replay is unavailable for this submission."},
            status_code=409,
        )
    except Exception:
        return JSONResponse(
            {"detail": "Event replay is temporarily unavailable."}, status_code=503
        )
    return JSONResponse(payload, headers={"Cache-Control": "no-store"})


@asynccontextmanager
async def lifespan(_app):
    """Configure the already loaded native server, not standalone Atlas clients."""
    if "langgraph_runtime_inmem.ops" in sys.modules:
        initialize_native_runtime()
    yield


app = Starlette(
    lifespan=lifespan,
    routes=[
        *workflow_routes,
        *evolution_routes,
        Route("/atlas/config", config, methods=["GET"]),
        Route("/atlas/threads/{thread_id}/runs/{run_id}/activity-events", events, methods=["GET"]),
        Route(
            "/atlas/threads/{thread_id:uuid}/submissions/{turn_id:uuid}",
            submit,
            methods=["POST"],
        ),
        Route(
            "/atlas/threads/{thread_id:uuid}/submissions/{turn_id:uuid}",
            get_receipt,
            methods=["GET"],
        ),
        Route(
            "/atlas/threads/{thread_id:uuid}/submissions/{turn_id:uuid}/recoveries/{attempt_id:uuid}",
            recover,
            methods=["POST"],
        ),
        Route(
            "/atlas/threads/{thread_id:uuid}/runs/{run_id:uuid}/events",
            events,
            methods=["GET"],
        ),
        Route(
            "/atlas/threads/{thread_id:uuid}/runs/{run_id:uuid}/workflow-events",
            workflow_events,
            methods=["GET"],
        ),
        Route(
            "/atlas/threads/{thread_id:uuid}/runs/{run_id:uuid}/scoping-events",
            events,
            methods=["GET"],
        ),
        Route(
            "/atlas/threads/{thread_id:uuid}/runs/{run_id:uuid}/report-events",
            events,
            methods=["GET"],
        ),
    ],
)
