"""Expose Skill management only to the local Atlas workspace."""

import json
import os
import sqlite3
from urllib.parse import urlsplit

from pydantic import TypeAdapter
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.routing import Route

from deep_research import skill_evolution_workspace as workspace
from deep_research.skill_evolution_runner import report
from deep_research.skill_evolution_workspace import (
    Account,
    Confirm,
    Create,
    Stage,
    WorkspaceError,
)

_BASE = "/atlas/skill-evolution"
_ITEM = _BASE + "/experiments/{experiment_id:uuid}"
_ACTION = TypeAdapter(Stage | Confirm | Account)
_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
_LOCAL = {"127.0.0.1", "localhost", "::1"}


def enabled(request):
    """Restrict privileged endpoints to local clients and local browser origins."""
    if request is None or os.getenv("ATLAS_SKILL_EVOLUTION_ENABLED", "true").lower() == "false":
        return False
    origin = request.headers.get("origin")
    try:
        return bool(request.client and request.client.host in _LOCAL and request.url.hostname in _LOCAL
                    and (origin is None or (urlsplit(origin).scheme in ("http", "https")
                                            and urlsplit(origin).hostname in _LOCAL)))
    except ValueError:
        return False


async def _payload(request):
    if request.headers.get("content-type", "").partition(";")[0].strip() != "application/json":
        raise WorkspaceError("invalid_request", 400)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 8 * 1024 * 1024:
            raise WorkspaceError("too_large", 413)
        data.extend(chunk)
    try:
        value = json.loads(data.decode("utf-8"))
        if not isinstance(value, dict):
            raise ValueError
        if "experiment_id" not in request.path_params:
            return Create.model_validate(value)
        if value.get("action") in workspace.EXTERNAL and value.get("allow_external") is not True:
            raise WorkspaceError("external_confirmation_required", 403)
        return _ACTION.validate_python(value)
    except (ValueError, RecursionError, TypeError):
        raise WorkspaceError("invalid_request", 400) from None


def _dispatch(identifier, operation, payload):
    if identifier is None:
        if payload:
            return JSONResponse(workspace.create(payload), status_code=201, headers=_HEADERS)
        return JSONResponse(workspace.library(), headers=_HEADERS)
    store = workspace.open_experiment(identifier)
    if operation == "report":
        return PlainTextResponse(report(store, include_paths=False), media_type="text/markdown", headers={
            **_HEADERS, "Content-Disposition": f'attachment; filename="experiment-{identifier}.md"',
        })
    if payload:
        workspace.act(store, payload)
        return JSONResponse({"accepted": True}, status_code=202 if isinstance(payload, Stage) else 200,
                            headers=_HEADERS)
    return JSONResponse(workspace.detail(store), headers=_HEADERS)


async def endpoint(request):
    """Run ledger reads and local commands off the event loop."""
    try:
        if not enabled(request):
            raise WorkspaceError("unavailable", 403)
        payload = await _payload(request) if request.method == "POST" else None
        return await run_in_threadpool(_dispatch, request.path_params.get("experiment_id"),
                                       request.url.path.rsplit("/", 1)[-1], payload)
    except WorkspaceError as exc:
        code, status = exc.code, exc.status
    except sqlite3.IntegrityError:
        code, status = "stage_closed", 409
    except Exception:
        code, status = "storage_unavailable", 503
    return JSONResponse({"reason": code}, status_code=status, headers=_HEADERS)


routes = [
    Route(_BASE, endpoint, methods=["GET"]),
    Route(_BASE + "/experiments", endpoint, methods=["POST"]),
    Route(_ITEM, endpoint, methods=["GET"]),
    Route(_ITEM + "/actions", endpoint, methods=["POST"]),
    Route(_ITEM + "/report", endpoint, methods=["GET"]),
]
