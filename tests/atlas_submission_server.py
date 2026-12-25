"""Launch the 1B native fault fixture in an isolated, persistent case directory."""

import argparse
import asyncio
import importlib
import os
from pathlib import Path
import socket
import sys
import tempfile
from uuid import UUID, uuid4


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=2027)
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--fixture-id", default=str(uuid4()))
    parser.add_argument("--worker", type=UUID)
    args = parser.parse_args()
    if not args.worker:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", args.port))
    root = Path(__file__).resolve().parents[1]
    source = Path(os.environ.get("ATLAS_SUBMISSION_BACKEND_ROOT", root)).resolve()
    if not (source / "src/deep_research/submission_api.py").is_file():
        parser.error("ATLAS_SUBMISSION_BACKEND_ROOT must contain the backend source")
    parent = root / ".local" / "atlas-submission-api"
    parent.mkdir(parents=True, exist_ok=True)
    directory = (
        args.directory.resolve()
        if args.directory
        else Path(tempfile.mkdtemp(prefix="case-", dir=parent))
    )
    if not directory.is_relative_to(parent.resolve()) or directory == parent.resolve():
        parser.error(
            "directory must be a case directory under .local/atlas-submission-api"
        )
    directory.mkdir(parents=True, exist_ok=True)
    if (directory / "configuration-fixture").exists():
        os.environ["ATLAS_CONFIG_FIXTURE"] = "1"
        revision_file = directory / "configuration-revision"
        os.environ["ATLAS_CONFIG_FIXTURE_REVISION"] = (
            revision_file.read_text().strip() if revision_file.exists() else "v1"
        )
    environment = {
        "LANGGRAPH_DISABLE_FILE_PERSISTENCE": "false",
        "LANGSMITH_TRACING": "false",
        "NO_PROXY": "*",
        "ATLAS_SUBMISSIONS_ENABLED": "true",
        "ATLAS_SCOPING_PROPOSAL_ENABLED": "true" if (directory / "scope-fixture").exists() else "false",
        "ATLAS_EVENT_DB": str(directory / "events.sqlite3"),
        "ATLAS_SUBMISSION_DB": str(directory / "submissions.sqlite3"),
        "ATLAS_SUBMISSION_FIXTURE_DIR": str(directory),
        "ATLAS_SUBMISSION_FIXTURE_ID": args.fixture_id,
    }
    if (directory / "external-worker-search-port").exists():
        environment.update(
            ATLAS_RESEARCH_WORKERS="external",
            ATLAS_RESEARCH_WORKER_CONCURRENCY="1",
            ATLAS_RESEARCH_MANAGER="0",
        )
    os.environ.update(environment)
    sys.path[:0] = [str(root), str(source / "src")]
    os.chdir(directory)
    if args.worker:
        importlib.import_module("tests.atlas_submission_fixture")
        from deep_research import research_worker, research_worker_queue

        research_worker_queue.LEASE_SECONDS = research_worker.LEASE_SECONDS = 6
        journal = research_worker.get_submission_journal()
        (directory / f"worker-{args.worker}-ready").write_text(str(os.getpid()), encoding="utf-8")
        asyncio.run(research_worker.run(journal))
        return
    from langgraph_api.cli import run_server

    fixture = (root / "tests/atlas_submission_fixture.py").as_posix()
    graphs = {"research_agent_full": f"{fixture}:agent"}
    if (directory / "parallel-fixture").exists():
        graphs["research_workflow"] = "deep_research.workflow_runtime:graph"
    print(f"Atlas submission fixture: {directory}", flush=True)
    run_server(
        host="127.0.0.1",
        port=args.port,
        reload=False,
        open_browser=False,
        allow_blocking=True,
        disable_persistence=False,
        graphs=graphs,
        http={"app": f"{fixture}:app"},
        env=environment,
    )


if __name__ == "__main__":
    main()
