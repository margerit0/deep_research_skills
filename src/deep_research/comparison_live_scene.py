"""One workspace-owned qualification, independent of database and test output."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
from uuid import uuid4

from deep_research.run_configuration import ConfigurationError

CHANGE = "recommend-selectable-research-directions"
SCENE_NAME = "comparison-directions-deepseek-live"


def workspace_root():
    return Path(__file__).resolve().parents[2]


def paths():
    local = workspace_root() / ".local"
    return local / SCENE_NAME, local / (SCENE_NAME + "-authorization.json")


class SceneLock:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.file = path.open("a+b")
        self.file.seek(0, 2)
        if self.file.tell() == 0:
            self.file.write(b"0")
            self.file.flush()
        self.file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.file.close()
            raise ConfigurationError("comparison_live_scene_in_use") from None

    def close(self):
        if self.file.closed:
            return
        self.file.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(self.file.fileno(), fcntl.LOCK_UN)
        self.file.close()


@contextmanager
def writing_license():
    _, license_path = paths()
    lock = SceneLock(license_path.with_suffix(".write.lock"))
    try:
        yield license_path
    finally:
        lock.close()


def read_license():
    _, path = paths()
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ConfigurationError("comparison_live_authorization_unavailable") from None
    if value.get("version") != 1 or value.get("change") != CHANGE:
        raise ConfigurationError("comparison_live_authorization_unavailable")
    return value


def _write(path, value):
    temporary = path.with_name(path.name + "." + uuid4().hex + ".tmp")
    try:
        with temporary.open("x", encoding="utf-8") as output:
            json.dump(value, output, ensure_ascii=False, sort_keys=True)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def require_directory(directory):
    expected, _ = paths()
    if Path(directory).resolve() != expected.resolve():
        raise ConfigurationError("comparison_live_fixed_scene_required")
    return expected.resolve()


def prepare_scene(directory, build, activity):
    directory = require_directory(directory)
    _, license_path = paths()
    lease = SceneLock(license_path.with_suffix(".server.lock"))
    try:
        with writing_license() as path:
            previous = read_license()
            if previous and previous.get("state") != "preflight" or any(activity(directory).values()):
                raise ConfigurationError("comparison_live_consumed_read_only")
            value = {"version": 1, "change": CHANGE, "state": "preflight", "build": build,
                     "scene": str(directory), "server_id": uuid4().hex}
            _write(path, value)
        return lease
    except BaseException:
        lease.close()
        raise


def claim_submission(thread_id, turn_id, payload, build):
    directory = require_directory(os.getenv("ATLAS_TOOL_CALLS_LIVE_EVIDENCE_DIR") or "")
    with writing_license() as path:
        value = read_license()
        if not value or value.get("build") != build or Path(value.get("scene", "")).resolve() != directory:
            raise ConfigurationError("comparison_live_authorization_unavailable")
        action = payload["scope"]["action"]
        if action == "start":
            if value["state"] != "preflight":
                raise ConfigurationError("comparison_live_second_proposal_forbidden")
            value.update(state="proposal_submitted", thread_id=thread_id, research_id=payload["research_id"], proposal_turn=turn_id)
        elif action == "confirm":
            if (value["state"] != "proposal_submitted" or value.get("thread_id") != thread_id
                    or value.get("research_id") != payload["research_id"]
                    or value.get("proposal_turn") != payload["scope"].get("base_turn_id")):
                raise ConfigurationError("comparison_live_confirmation_forbidden")
            value.update(state="confirmation_submitted", confirmation_turn=turn_id)
        else:
            raise ConfigurationError("comparison_live_action_forbidden")
        # Consume before the database commit. An ambiguous/rolled-back
        # acceptance is reconciled read-only rather than given a second slot.
        _write(path, value)


def require_execution(scope, build):
    directory = require_directory(os.getenv("ATLAS_TOOL_CALLS_LIVE_EVIDENCE_DIR") or "")
    value = read_license()
    if (not value or value.get("build") != build or Path(value.get("scene", "")).resolve() != directory
            or value.get("thread_id") != scope.thread_id or value.get("research_id") != scope.research_id
            or scope.turn_id not in {value.get("proposal_turn"), value.get("confirmation_turn")}
            or scope.phase in {"revision", "supplement"}):
        raise ConfigurationError("comparison_live_execution_not_authorized")
    if scope.turn_id == value.get("proposal_turn") and scope.phase != "scoping":
        raise ConfigurationError("comparison_live_confirmation_required")
    ledger = getattr(scope, "ledger", None)
    if ledger is None:
        raise ConfigurationError("comparison_live_execution_identity_unavailable")
    with ledger.connection() as db:
        attempt = db.execute("SELECT 1 FROM attempts WHERE thread_id=? AND turn_id=? AND run_id=? AND rejected=0",
                             (scope.thread_id, scope.turn_id, scope.run_id)).fetchone()
    if attempt is None:
        raise ConfigurationError("comparison_live_execution_identity_unavailable")


def public_license():
    value = read_license()
    return {"version": 1, "state": value.get("state"), "consumed": value.get("state") != "preflight"} if value else None
