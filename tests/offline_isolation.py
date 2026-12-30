"""Process-local offline boundary shared by pytest and native fixtures.

This module is deliberately independent of the application: it runs before any
graph/model imports and never reads a developer .env or research database.
"""

from __future__ import annotations

import ipaddress
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import traceback
import weakref

ROLES = ("SCOPING", "SUPERVISOR", "RESEARCHER", "SUMMARIZATION", "COMPRESSION", "FINAL_REPORT", "JUDGE")
_installed = False
_listeners: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
_allowed_ports: set[int] = set()
_blocked = 0
_blocked_storage = 0
_connections = 0
_storage_root: Path | None = None
_blocked_paths: list[dict] = []


class OfflineNetworkError(OSError):
    """An unregistered connection was refused before DNS or transmission."""


def _loopback(host) -> bool:
    if host in ("localhost", b"localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except (ValueError, TypeError):
        return False


def counters() -> dict[str, int]:
    return {"blocked_connections": _blocked, "blocked_storage_attempts": _blocked_storage,
            "local_connections": _connections, "real_external_requests": 0}


def blocked_paths() -> list[dict]:
    return list(_blocked_paths)


def allow_local_port(port: int) -> None:
    """Register a port owned by this test launcher, never a normal service."""
    if not 0 < port < 65536:
        raise ValueError("Invalid offline fixture port")
    _allowed_ports.add(port)


def _refuse(event: str = "socket.connect") -> None:
    global _blocked
    _blocked += 1
    # Function names identify the missing adapter without logging hosts,
    # credentials, request bodies or private source/trace text.
    _blocked_paths.append({"event": event, "callers": [frame.name for frame in traceback.extract_stack(limit=14)[:-1]]})
    raise OfflineNetworkError("offline_network_blocked: use a transport substitute or a registered local fixture")


def _refuse_storage(event: str, reason: str) -> None:
    global _blocked_storage
    _blocked_storage += 1
    _blocked_paths.append({"event": event, "callers": [frame.name for frame in traceback.extract_stack(limit=14)[:-1]]})
    raise OfflineNetworkError(reason)


def install_network_guard() -> None:
    global _installed, _storage_root
    if os.environ.get("ATLAS_OFFLINE_ROOT"):
        _storage_root = Path(os.environ["ATLAS_OFFLINE_ROOT"]).resolve()
    if _installed:
        return
    _installed = True
    original_bind = socket.socket.bind

    def bind(sock, address):
        result = original_bind(sock, address)
        if isinstance(address, tuple) and _loopback(address[0]):
            _listeners[sock] = sock.getsockname()[1]
        return result

    socket.socket.bind = bind

    def audit(event, args):
        global _connections
        if event == "socket.getaddrinfo":
            host = args[0]
            if host is not None and not _loopback(host):
                _refuse(event)
        elif event == "socket.connect":
            sock, address = args
            if sock.family not in (socket.AF_INET, socket.AF_INET6):
                return
            if not isinstance(address, tuple) or not _loopback(address[0]):
                _refuse(event)
            own_ports = {port for listener, port in list(_listeners.items()) if listener.fileno() >= 0}
            if address[1] not in _allowed_ports | own_ports:
                _refuse(event)
            _connections += 1
        elif event == "sqlite3.connect" and _storage_root is not None:
            database = str(args[0])
            if database == ":memory:":
                return
            if database.startswith("file:"):
                database = database[5:].split("?", 1)[0]
            if not Path(database).resolve().is_relative_to(_storage_root):
                _refuse_storage(event, "offline_storage_blocked: database must belong to this test run")
        elif event == "open" and isinstance(args[0], (str, bytes)):
            path = Path(os.fsdecode(args[0]))
            if path.name == ".env":
                _refuse_storage("open.environment", "offline_environment_blocked: normal .env must not be read")
            if (_storage_root is not None and any(part in {".local", ".langgraph_api"} for part in path.resolve().parts)
                    and not path.resolve().is_relative_to(_storage_root)):
                _refuse_storage("open.storage", "offline_storage_blocked: normal research storage must not be read or written")

    sys.addaudithook(audit)
    for port in os.environ.get("ATLAS_OFFLINE_ALLOWED_PORTS", "").split(","):
        if port:
            allow_local_port(int(port))


def configure_environment(directory: Path | None = None, *, native: bool = False) -> Path:
    """Replace inherited settings; all persistent output belongs to this run."""
    if directory is None and os.environ.get("ATLAS_OFFLINE_ENABLED") == "1":
        root = Path(os.environ["ATLAS_OFFLINE_ROOT"])
        install_network_guard()
        return root
    root = directory.resolve() if directory else Path(tempfile.mkdtemp(prefix="atlas-offline-"))
    root.mkdir(parents=True, exist_ok=True)
    prefixes = ("ATLAS_", "LANGSMITH_", "LANGCHAIN_", "LANGGRAPH_", "LLM_", "OPENAI_", "ANTHROPIC_", "TAVILY_", *[role + "_" for role in ROLES])
    for key in list(os.environ):
        upper = key.upper()
        if upper.startswith(prefixes) or upper.endswith(("_API_KEY", "_ACCESS_TOKEN")) or upper in {
            "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "AGENT_RPM",
        }:
            os.environ.pop(key, None)
    environment = {
        "ATLAS_OFFLINE_ENABLED": "1",
        "ATLAS_OFFLINE_ROOT": str(root),
        "PYTHON_DOTENV_DISABLED": "1",
        "LANGSMITH_TRACING": "false",
        "LANGCHAIN_TRACING_V2": "false",
        "LANGGRAPH_NO_VERSION_CHECK": "true",
        "LANGGRAPH_DISABLE_FILE_PERSISTENCE": "false" if native else "true",
        "LLM_API_KEY": "offline-not-a-real-key",
        "OPENAI_API_KEY": "offline-not-a-real-key",
        "TAVILY_API_KEY": "offline-not-a-real-key",
        "LLM_PROVIDER": "openai",
        "LLM_BASE_URL": "https://offline.invalid/v1",
        "TAVILY_API_URL": "https://offline.invalid",
        "ATLAS_SUBMISSION_DB": str(root / "submissions.sqlite3"),
        "ATLAS_CONFIG_DB": str(root / "configs.sqlite3"),
        "ATLAS_EVENT_DB": str(root / "events.sqlite3"),
        "ATLAS_REPORT_EVENT_DB": str(root / "reports.sqlite3"),
        "ATLAS_SKILL_EVOLUTION_DIR": str(root / "skills"),
    }
    for role in ROLES:
        environment[f"{role}_MODEL"] = "dummy/model"
        environment[f"{role}_PROVIDER"] = "openai"
    os.environ.update(environment)
    source = Path(__file__).resolve().parents[1]
    bootstrap = root / "python-bootstrap"
    bootstrap.mkdir(exist_ok=True)
    (bootstrap / "sitecustomize.py").write_text(
        "from tests.offline_isolation import install_network_guard\ninstall_network_guard()\n", encoding="utf-8"
    )
    os.environ["PYTHONPATH"] = os.pathsep.join((str(bootstrap), str(source), str(source / "src")))
    install_network_guard()
    (root / "isolation.json").write_text(json.dumps({
        "storage_isolated": True, "credentials_replaced": True, "tracing_disabled": True,
        "network_guard": True, "normal_storage_access": 0, "real_external_requests": 0,
    }, indent=2), encoding="utf-8")
    return root
