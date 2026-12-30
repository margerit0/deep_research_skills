"""A0 controls run without application requests or any real network access."""

import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile

import pytest

from tests.offline_isolation import OfflineNetworkError, counters


@pytest.mark.offline_blocked_probe
def test_default_boundary_refuses_external_dns_and_normal_local_services():
    before = counters()["blocked_connections"]
    with pytest.raises(OfflineNetworkError):
        socket.getaddrinfo("api.openai.com", 443)
    with socket.socket() as connection, pytest.raises(OfflineNetworkError):
        connection.connect(("127.0.0.1", 2024))
    assert counters()["blocked_connections"] == before + 2
    assert counters()["real_external_requests"] == 0


def test_only_this_process_owned_listener_is_reachable():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        with socket.create_connection(listener.getsockname()) as connection:
            accepted, _ = listener.accept()
            with accepted:
                connection.sendall(b"isolated")
                assert accepted.recv(8) == b"isolated"


def test_storage_and_credentials_are_process_local():
    root = Path(os.environ["ATLAS_OFFLINE_ROOT"])
    for key in ("ATLAS_SUBMISSION_DB", "ATLAS_CONFIG_DB", "ATLAS_EVENT_DB", "ATLAS_REPORT_EVENT_DB"):
        assert Path(os.environ[key]).is_relative_to(root)
    assert os.environ["OPENAI_API_KEY"] == "offline-not-a-real-key"
    assert os.environ["LANGSMITH_TRACING"] == "false"
    assert os.environ["PYTHON_DOTENV_DISABLED"] == "1"
    assert os.environ["LANGGRAPH_NO_VERSION_CHECK"] == "true"
    assert not any(key.upper() in {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"} for key in os.environ)


def test_child_process_inherits_connection_guard():
    child = subprocess.run([sys.executable, "-c", (
        "import socket\n"
        "from tests.offline_isolation import OfflineNetworkError\n"
        "try: socket.getaddrinfo('api.tavily.com', 443)\n"
        "except OfflineNetworkError: print('blocked-before-dns')\n"
        "else: raise AssertionError('guard missing')\n"
    )], capture_output=True, text=True, check=True)
    assert child.stdout.strip() == "blocked-before-dns"


@pytest.mark.offline_blocked_probe
def test_normal_database_and_environment_access_rejected_before_open(tmp_path):
    before = counters()["blocked_storage_attempts"]
    normal = tmp_path.parent.parent.parent / "normal-library.sqlite3"
    with pytest.raises(OfflineNetworkError, match="storage_blocked"):
        sqlite3.connect(normal)
    assert not normal.exists()
    with pytest.raises(OfflineNetworkError, match="environment_blocked"):
        open(Path(__file__).resolve().parents[1] / ".env")
    with pytest.raises(OfflineNetworkError, match="storage_blocked"):
        open(Path(__file__).resolve().parents[1] / ".langgraph_api" / "storage.pckl", "rb")
    assert counters()["blocked_storage_attempts"] == before + 3


def test_hostile_inherited_environment_is_removed_before_child_imports(tmp_path):
    import json
    directory = str(tmp_path / "child")
    code = (
        "import os, socket\n"
        "from pathlib import Path\n"
        "from tests.offline_isolation import configure_environment, OfflineNetworkError\n"
        f"root = configure_environment(Path({json.dumps(directory)}))\n"
        "assert os.environ['OPENAI_API_KEY'] == 'offline-not-a-real-key'\n"
        "assert 'HTTP_PROXY' not in os.environ\n"
        "assert os.environ['LANGSMITH_TRACING'] == 'false'\n"
        "assert Path(os.environ['ATLAS_SUBMISSION_DB']).is_relative_to(root)\n"
        "try: socket.create_connection(('127.0.0.1', 2024))\n"
        "except OfflineNetworkError: print('isolated-and-blocked')\n"
        "else: raise AssertionError('normal service reachable')\n"
    )
    inherited = {**os.environ, "OPENAI_API_KEY": "synthetic-private-key", "HTTP_PROXY": "http://127.0.0.1:2024",
                 "LANGSMITH_TRACING": "true", "ATLAS_SUBMISSION_DB": str(tmp_path.parent.parent.parent / "normal.sqlite3")}
    child = subprocess.run([sys.executable, "-c", code], env=inherited, capture_output=True, text=True, check=True)
    assert child.stdout.strip() == "isolated-and-blocked"


def test_native_write_boundary_rejects_unknown_and_stale_instance_before_business(monkeypatch):
    from starlette.applications import Starlette
    from starlette.middleware import Middleware
    from starlette.responses import JSONResponse
    from starlette.routing import Route
    from starlette.testclient import TestClient
    from deep_research.event_journal import INSTANCE_ID
    from tests.offline_native_app import FixtureWriteBoundary, storage_identity

    writes = []
    async def submit(request):
        writes.append(request.url.path)
        return JSONResponse({"accepted": True})

    monkeypatch.setenv("ATLAS_SUBMISSION_FIXTURE_ID", "this-case")
    app = Starlette(routes=[Route("/threads", submit, methods=["POST"])],
                    middleware=[Middleware(FixtureWriteBoundary)])
    headers = {"x-atlas-fixture-id": "this-case", "x-atlas-instance-id": INSTANCE_ID,
               "x-atlas-storage-id": storage_identity()}
    with TestClient(app) as client:
        for invalid in ({}, {**headers, "x-atlas-instance-id": "old-instance"},
                        {**headers, "x-atlas-fixture-id": "other-case"},
                        {**headers, "x-atlas-storage-id": "normal-storage"}):
            assert client.post("/threads", headers=invalid).status_code == 409
        assert writes == []
        assert client.post("/threads", headers=headers).status_code == 200
        assert writes == ["/threads"]


def test_native_launcher_rejects_unowned_directory_before_storage_or_api(tmp_path):
    directory = tmp_path / "normal-library"
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    launcher = Path(__file__).with_name("atlas_submission_server.py")
    child = subprocess.run([sys.executable, str(launcher), "--directory", str(directory),
                            "--port", str(port)], capture_output=True, text=True)
    assert child.returncode == 2
    assert "independently created atlas-submission-*" in child.stderr
    assert not directory.exists()


def test_native_launcher_rejects_another_cases_directory_before_database_read():
    directory = Path(tempfile.mkdtemp(prefix="atlas-submission-"))
    (directory / "fixture-owner").write_text("another-case", encoding="utf-8")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    launcher = Path(__file__).with_name("atlas_submission_server.py")
    child = subprocess.run([sys.executable, str(launcher), "--directory", str(directory),
                            "--fixture-id", "this-case", "--port", str(port)],
                           capture_output=True, text=True)
    assert child.returncode == 2
    assert "another or unconfirmed acceptance case" in child.stderr
    assert not (directory / "submissions.sqlite3").exists()
