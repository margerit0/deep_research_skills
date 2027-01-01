"""Start the normal graph in a new local store for the explicitly authorized study."""

import argparse
import os
from pathlib import Path
import socket
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=2024)
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    directory = args.directory.resolve()
    if not directory.is_relative_to(root / ".local") or directory == root / ".local":
        parser.error("Use a dedicated directory inside this checkout's .local")
    sys.path[:0] = [str(root), str(root / "src")]
    # Environment must precede imports that construct role models.
    from dotenv import load_dotenv
    load_dotenv(root / ".env", override=False)
    from deep_research.tool_calls_live import require_mode, selected, scene_activity, comparison_selected, _LOADED_BUILD
    if not selected():
        parser.error("ATLAS_LIVE=1 and ATLAS_DEEPSEEK_TOOL_CALLS_LIVE=1 are required")
    require_mode()
    lease = None
    if comparison_selected():
        from deep_research.comparison_live_scene import prepare_scene
        lease = prepare_scene(directory, _LOADED_BUILD, scene_activity)
    if any(scene_activity(directory).values()):
        parser.error("This scene already contains a submission or sent request; use read-only reconciliation")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", args.port))
    directory.mkdir(parents=True, exist_ok=True)
    environment = {
        "ATLAS_TOOL_CALLS_LIVE_EVIDENCE_DIR": str(directory),
        "ATLAS_SUBMISSION_DB": str(directory / "submissions.sqlite3"),
        "ATLAS_CONFIG_DB": str(directory / "configs.sqlite3"),
        "ATLAS_EVENT_DB": str(directory / "events.sqlite3"),
        "ATLAS_REPORT_EVENT_DB": str(directory / "reports.sqlite3"),
        # Activity and scoping journals derive their paths from ATLAS_EVENT_DB.
        "ATLAS_SUBMISSIONS_ENABLED": "true", "ATLAS_SCOPING_PROPOSAL_ENABLED": "true",
        "ATLAS_RESEARCH_BUDGET": "1", "LANGSMITH_TRACING": "false",
        "ATLAS_RESEARCH_WORKERS": "inline", "LANGCHAIN_TRACING_V2": "false",
        "LANGGRAPH_NO_VERSION_CHECK": "true", "PYTHONUTF8": "1",
        "LANGGRAPH_DISABLE_FILE_PERSISTENCE": "false",
    }
    os.environ.update(environment)
    os.chdir(directory)
    from langgraph_api.cli import run_server
    try:
        run_server(host="127.0.0.1", port=args.port, reload=False, open_browser=False,
                   allow_blocking=True, disable_persistence=False,
                   graphs={"research_agent_full": f"{(root / 'src/deep_research/research_agent_full.py').as_posix()}:agent"},
                   http={"app": f"{(root / 'src/deep_research/atlas_api.py').as_posix()}:app"}, env=environment)
    finally:
        if lease:
            lease.close()


if __name__ == "__main__":
    main()
