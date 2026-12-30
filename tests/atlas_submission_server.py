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
    source = root
    if not (source / "src/deep_research/submission_api.py").is_file():
        parser.error("the current checkout must contain the backend source")
    directory = (
        args.directory.resolve()
        if args.directory
        else Path(tempfile.mkdtemp(prefix="atlas-submission-"))
    )
    temporary = Path(tempfile.gettempdir()).resolve()
    if not directory.is_relative_to(temporary) or not directory.name.startswith("atlas-submission-"):
        parser.error(
            "directory must be an independently created atlas-submission-* system temporary directory"
        )
    owner_file = directory / "fixture-owner"
    if args.directory:
        if not owner_file.is_file() or owner_file.read_text(encoding="utf-8").strip() != args.fixture_id:
            parser.error("fixture directory belongs to another or unconfirmed acceptance case")
    else:
        owner_file.write_text(args.fixture_id, encoding="utf-8")
    sys.path[:0] = [str(root), str(source / "src")]
    from tests.offline_isolation import configure_environment, allow_local_port

    configure_environment(directory, native=True)
    if (directory / "external-worker-search-port").exists():
        allow_local_port(int((directory / "external-worker-search-port").read_text()))
    if (directory / "configuration-fixture").exists():
        os.environ["ATLAS_CONFIG_FIXTURE"] = "1"
        revision_file = directory / "configuration-revision"
        os.environ["ATLAS_CONFIG_FIXTURE_REVISION"] = (
            revision_file.read_text().strip() if revision_file.exists() else "v1"
        )
    environment = {
        "LANGGRAPH_DISABLE_FILE_PERSISTENCE": "false",
        "LANGSMITH_TRACING": "false",
        "ATLAS_SUBMISSIONS_ENABLED": "true",
        "ATLAS_SCOPING_PROPOSAL_ENABLED": "true" if (directory / "scope-fixture").exists() else "false",
        "ATLAS_EVENT_DB": str(directory / "events.sqlite3"),
        "ATLAS_SUBMISSION_DB": str(directory / "submissions.sqlite3"),
        "ATLAS_SUBMISSION_FIXTURE_DIR": str(directory),
        "ATLAS_SUBMISSION_FIXTURE_ID": args.fixture_id,
        # Original native assertions exercise the pre-budget strict protocol.
        # New report-policy tests use their own unmarked fixture and budget.
        "ATLAS_RESEARCH_BUDGET": "0" if (directory / "legacy-report-policy").exists() else "1",
    }
    if (directory / "external-worker-search-port").exists():
        environment.update(
            ATLAS_RESEARCH_WORKERS="external",
            ATLAS_RESEARCH_WORKER_CONCURRENCY="1",
            ATLAS_RESEARCH_MANAGER="0",
        )
    os.environ.update(environment)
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
