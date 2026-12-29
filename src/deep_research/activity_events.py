"""Safe observations of application reads; never change execution or retry policy."""

import os
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from uuid import uuid4

from langgraph.config import get_config, get_stream_writer

from deep_research.event_journal import EventIdentity, EventJournal, journal_path

OPERATIONS = {
    "model_request", "search", "read_page", "load_skill", "think_tool",
    "tool_call", "report_generation", "report_review",
}
_recorder = ContextVar("atlas_activity_recorder", default=None)
_tool = ContextVar("atlas_activity_tool", default="tool_call")


def get_activity_journal():
    path = journal_path()
    if path is None:
        return None
    days = int(os.getenv("ATLAS_EVENT_RETENTION_DAYS", "30"))
    if not 1 <= days <= 3650:
        raise ValueError("Invalid activity retention")
    return EventJournal(path.with_name("atlas-activity-events.sqlite3"), retention_seconds=days * 86400)


class ActivityRecorder:
    def __init__(self, identity, node_id, writer):
        self.identity, self.node_id, self.writer = identity, node_id, writer
        self.sequence, self.gap, self.journal = 0, False, None
        self.lock = threading.Lock()
        try:
            self.journal = get_activity_journal()
            if self.journal:
                self.sequence = self.journal.begin(identity)
        except Exception:
            self.journal, self.gap = None, True

    def emit(self, call, kind, *, delay=0, reason=None, http_status=None, outcome=None, source_count=None, phase=None):
        with self.lock:
            self.sequence += 1
            event = dict(version=1, id=str(uuid4()), **self.identity.public(),
                         sequence=self.sequence, at=datetime.now(UTC).isoformat(),
                         node_id=self.node_id, call_id=call.id, kind=kind,
                         operation=call.operation, category=call.category,
                         attempt=call.attempt + (kind == "retry_wait"),
                         max_attempts=call.maximum,
                         elapsed_ms=max(0, int((time.monotonic() - call.started) * 1000)))
            if call.task_id:
                event["task_id"] = call.task_id
            if kind == "retry_wait" and delay is not None:
                event["delay_ms"] = max(0, int(delay * 1000))
            if type(http_status) is int and 400 <= http_status <= 599:
                event["http_status"] = http_status
            if outcome in {"original", "cached", "fallback", "summarized", "saved", "paused"}:
                event["outcome"] = outcome
            if type(source_count) is int and source_count >= 0:
                event["source_count"] = source_count
            if call.operation in {"report_generation", "report_review"} and phase in {"reasoning", "writing"}:
                event["phase"] = phase
            if call.operation == "report_review" and hasattr(call, "snapshot"):
                event["review"] = call.snapshot()
            if reason in {"timeout", "connection", "validation", "unavailable", "cancelled",
                          "auth", "quota", "rate_limit", "server", "incomplete", "invalid_request", "capacity",
                          "reasoning_loop"}:
                event["reason"] = reason
            if self.journal:
                try:
                    self.journal.append(self.identity, event)
                except Exception:
                    self.gap = True
            try:
                self.writer({"type": "atlas.activity_event", "event": event})
            except Exception:
                pass

    def close(self):
        if self.journal:
            try:
                self.journal.finish(self.identity, self.sequence, gap=self.gap)
            except Exception:
                pass


@contextmanager
def capture_activity(state, node_id):
    if _recorder.get() is not None:
        yield
        return
    try:
        ids = get_config().get("configurable", {})
        identity = EventIdentity(str(ids["thread_id"]), str(ids["run_id"]),
                                 state["active_research_id"], state["active_turn_id"])
        writer = get_stream_writer()
    except (RuntimeError, KeyError):
        yield
        return
    recorder = ActivityRecorder(identity, node_id, writer)
    token = _recorder.set(recorder)
    try:
        yield
    finally:
        recorder.close()
        _recorder.reset(token)


class PageActivity:
    """Close nested compatibility reads with their parent, even on timeout."""

    def __init__(self):
        self.parent = _recorder.get()
        self.lock = threading.Lock()
        self.active = {}
        self.closed = False

    def emit(self, call, kind, **details):
        with self.lock:
            if self.closed or not self.parent:
                return
            if kind in {"running", "retry_wait"}:
                self.active[call.id] = call
            else:
                self.active.pop(call.id, None)
            self.parent.emit(call, kind, **details)

    @contextmanager
    def capture(self):
        token = _recorder.set(self)
        try:
            yield
        finally:
            _recorder.reset(token)

    def close(self):
        with self.lock:
            self.closed = True
            for call in self.active.values():
                self.parent.emit(call, "failed", reason="timeout")
            self.active.clear()


@contextmanager
def activity_tool(name):
    operation = {"tavily_search": "search"}.get(name, name)
    token = _tool.set(operation if operation in OPERATIONS else "tool_call")
    try:
        yield
    finally:
        _tool.reset(token)


def http_status(exc):
    status = getattr(exc, "status_code", None)
    if type(status) is not int:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    return status if type(status) is int and 400 <= status <= 599 else None


def safe_reason(exc):
    name = type(exc).__name__.lower()
    if not isinstance(exc, Exception):
        return "cancelled"
    code = http_status(exc)
    if type(code) is int:
        if getattr(exc, "code", None) in {"insufficient_quota", "billing_hard_limit_reached", "quota_exceeded"}:
            return "quota"
        if code in {401, 403}:
            return "auth"
        if code == 429:
            return "rate_limit"
        if code == 408:
            return "timeout"
        return "server" if code >= 500 else "invalid_request"
    if name == "incompletemodelstream":
        return "incomplete"
    if name == "structuredoutputstreamerror" and (getattr(exc, "diagnostics", {}) or {}).get("reason") in {
        "incomplete_response", "incomplete_assistant_text", "missing_completion", "empty_stream",
    }:
        return "incomplete"
    if name in {"repeatedmodelreasoning", "compressionrepeatedreasoning"}:
        return "reasoning_loop"
    if name in {"validationerror", "outputparserexception", "jsondecodeerror"}:
        return "validation"
    if "timeout" in name:
        return "timeout"
    if any(part in name for part in ("connection", "network", "protocol", "readerror")):
        return "connection"
    return "unavailable"


class CallStatus:
    def __init__(self, category, maximum, operation=None):
        self.recorder = _recorder.get()
        self.category, self.maximum = category, maximum
        self.operation = operation or ("model_request" if category == "model" else _tool.get())
        self.id, self.attempt, self.started = str(uuid4()), 0, time.monotonic()
        from deep_research.research_events import current_research_task_id
        self.task_id = current_research_task_id()

    def emit(self, kind, **details):
        if self.recorder:
            self.recorder.emit(self, kind, **details)

    @contextmanager
    def reading(self):
        self.attempt += 1
        self.emit("running")
        try:
            yield
        except BaseException as exc:
            self.emit("failed", reason=safe_reason(exc), http_status=http_status(exc))
            raise
        else:
            self.emit("finished")

    def retry(self, delay=0, reason="unavailable"):
        self.emit("retry_wait", delay=delay, reason=reason)

    def before_sleep(self, retry_state):
        self.retry(retry_state.next_action.sleep, safe_reason(retry_state.outcome.exception()))


def task_progress(outcome, source_count):
    call = CallStatus("tool", 1, "task_progress")
    call.attempt = 1
    call.emit("finished", outcome=outcome, source_count=source_count)


def observe_runnable_retry(model, messages, options):
    """Keep LangChain's existing retry wrapper, observing each bound invocation."""
    if _recorder.get() is None:
        return None
    from langchain_core.runnables.retry import RunnableRetry
    if not isinstance(model, RunnableRetry):
        return None
    status = CallStatus("model", model.max_attempt_number)

    def started(_run):
        status.attempt += 1
        status.emit("running")

    def failed(_run):
        status.emit("failed", reason="unavailable")
        # The project's compression wrappers retry all Exceptions. Other
        # predicates cannot be inferred from a listener's safe run metadata.
        if model.retry_exception_types == (Exception,) and status.attempt < status.maximum:
            status.retry(None)

    observed = model.model_copy(update={"bound": model.bound.with_listeners(
        on_start=started, on_end=lambda _: status.emit("finished"), on_error=failed,
    )})
    return lambda: observed.invoke(messages, **options)
