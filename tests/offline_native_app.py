"""Native fixture identity and write barrier; never imported by normal servers."""

import hashlib
import os
from pathlib import Path
import sqlite3

from starlette.responses import JSONResponse

from tests.offline_isolation import blocked_paths, counters


def storage_identity() -> str:
    return hashlib.sha256(os.environ["ATLAS_OFFLINE_ROOT"].encode()).hexdigest()


def isolation_identity() -> dict:
    return {
        "storage_id": storage_identity(),
        "storage_isolated": True,
        "network_guard": True,
        "tracing_disabled": os.getenv("LANGSMITH_TRACING") == "false",
        **counters(),
        "blocked_paths": blocked_paths(),
    }


class FixtureWriteBoundary:
    """Native middleware also protects /threads and native /runs writes."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] in {"GET", "HEAD", "OPTIONS"}:
            return await self.app(scope, receive, send)
        from deep_research.event_journal import INSTANCE_ID

        headers = dict(scope.get("headers", []))
        expected = {
            b"x-atlas-fixture-id": os.environ["ATLAS_SUBMISSION_FIXTURE_ID"],
            b"x-atlas-instance-id": INSTANCE_ID,
            b"x-atlas-storage-id": storage_identity(),
        }
        allowed = all(headers.get(name, b"").decode() == value for name, value in expected.items())
        with sqlite3.connect(Path(os.environ["ATLAS_OFFLINE_ROOT"]) / "http-boundary.sqlite3") as db:
            db.execute("CREATE TABLE IF NOT EXISTS boundary (allowed INTEGER NOT NULL)")
            db.execute("INSERT INTO boundary VALUES (?)", (int(allowed),))
        if not allowed:
            return await JSONResponse({"error": "offline_fixture_identity_mismatch"}, status_code=409)(scope, receive, send)
        return await self.app(scope, receive, send)
