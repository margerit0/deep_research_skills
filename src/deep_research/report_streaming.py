"""Final-writer text only, with bounded retries and durable attempt boundaries.

The report journal is a separate namespace from researcher events. A model's
finished event is NOT a committed report: the owning checkpoint decides that.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import logging
import os
from pathlib import Path
import time
from uuid import uuid4

from langgraph.config import get_config, get_stream_writer
from tenacity import (
    AsyncRetrying,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)

from deep_research.event_journal import EventIdentity, EventJournal, journal_path
from deep_research.activity_events import CallStatus
from deep_research.model_transport import (
    GROK_MODEL_ATTEMPTS, IncompleteModelStream, ReasoningLoopGuard,
    is_grok_model, is_responses_model, retryable_model_read,
)
from deep_research.workflow_contract import is_research_note
from deep_research.report_repair import ClaimRevision, InvalidClaimRepair

logger = logging.getLogger(__name__)
CHUNK_SIZE = 2048
FLUSH_SECONDS = 0.15
MAX_REPORT_CHARS = 1_000_000
MAX_WRITING_ATTEMPTS = 3
REPORT_FIRST_TEXT = 240
REPORT_ATTEMPT = 480
REPORT_TOTAL = 720


class ReportGenerationError(ValueError):
    """The writer could not produce a complete draft."""


@dataclass(frozen=True)
class OptionalRevision:
    """The current draft is publishable even if this improvement fails."""

    messages: list


def report_journal_path():
    if configured := os.getenv("ATLAS_REPORT_EVENT_DB"):
        return Path(configured).resolve()
    parent = journal_path()
    return parent.with_name("atlas-report-events.sqlite3") if parent else None


def get_report_journal():
    path = report_journal_path()
    if path is None:
        return None
    days = int(os.getenv("ATLAS_EVENT_RETENTION_DAYS", "30"))
    if not 1 <= days <= 3650:
        raise ValueError("Invalid report retention")
    return EventJournal(path, retention_seconds=days * 86400)


def load_report_candidate(identity, attempt_id, review):
    """Rebuild the exact finished candidate from the server report journal."""
    journal = get_report_journal()
    if journal is None or not review.get("writing_attempt_id") or not review.get("report_sha256"):
        return None
    after, offset = 0, 0
    parts = []
    started = False
    finished = None
    while True:
        page = journal.read(identity, after=after, limit=100)
        if page["status"] != "ready" or page["gap"] or not page["sealed"]:
            return None
        for event in page["events"]:
            if event["writing_attempt_id"] != review["writing_attempt_id"]:
                continue
            if event["attempt_id"] != attempt_id or event["offset"] != offset:
                return None
            if event["kind"] == "started" and not started:
                started = True
            elif event["kind"] == "delta" and started and finished is None:
                parts.append(event["text"])
                offset += len(event["text"].encode())
                if offset > 4 * MAX_REPORT_CHARS:
                    return None
            elif event["kind"] == "finished" and started and finished is None:
                finished = event["sha256"]
            elif event["kind"] != "failed" or finished is None:
                return None
        if not page["has_more"]:
            break
        after = page["next_sequence"]
    candidate = "".join(parts).strip()
    if (
        finished == review["report_sha256"] == hashlib.sha256(candidate.encode()).hexdigest()
        and is_research_note(candidate)
    ):
        return candidate
    return None


def report_text(chunk):
    """Never read reasoning, tool arguments, metadata, or provider payloads."""
    content = getattr(chunk, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            block["text"]
            for block in content
            if isinstance(block, dict)
            and block.get("type") in {"text", "text_delta", "output_text"}
            and isinstance(block.get("text"), str)
        )
    return ""


class PublicText:
    """Hold partial secret prefixes so redaction also spans provider chunks."""

    def __init__(self):
        self.secrets = tuple(
            value
            for name, value in os.environ.items()
            if value
            and value != "*"
            and name.upper().endswith(("_KEY", "_TOKEN", "_BASE_URL", "_PROXY"))
        )
        self.pending = ""

    def feed(self, text, *, final=False):
        self.pending += text
        for secret in self.secrets:
            self.pending = self.pending.replace(secret, "[redacted]")
        hold = 0
        if not final:
            for secret in self.secrets:
                for length in range(1, min(len(secret), len(self.pending) + 1)):
                    if self.pending.endswith(secret[:length]):
                        hold = max(hold, length)
        cut = len(self.pending) - hold
        result, self.pending = self.pending[:cut], self.pending[cut:]
        return result


@dataclass
class ReportRecorder:
    identity: EventIdentity
    attempt_id: str
    writer: object
    journal: EventJournal | None = None
    sequence: int = 0
    gap: bool = False
    writing_attempt_id: str = ""
    offset: int = 0
    events: list[dict] = field(default_factory=list)

    @classmethod
    def create(cls, state):
        try:
            config = get_config()
            writer = get_stream_writer()
        except RuntimeError:
            config, writer = {}, lambda _: None
        configurable = config.get("configurable", {})
        run_id = str(configurable.get("run_id") or uuid4())
        recorder = cls(
            EventIdentity(
                str(configurable.get("thread_id") or uuid4()),
                run_id,
                state.get("active_research_id", ""),
                state.get("active_turn_id", ""),
            ),
            str(config.get("metadata", {}).get("atlas_attempt_id") or run_id),
            writer,
        )
        if configurable.get("run_id") and configurable.get("thread_id"):
            try:
                recorder.journal = get_report_journal()
                if recorder.journal:
                    recorder.sequence = recorder.journal.begin(recorder.identity)
            except Exception as exc:
                recorder.storage_failure(exc)
                recorder.journal = None
        return recorder

    def storage_failure(self, exc):
        if not self.gap:
            logger.warning("Report journal unavailable (%s)", type(exc).__name__)
        self.gap = True

    def emit(self, kind, **fields):
        self.sequence += 1
        event = {
            "version": 1,
            "id": str(uuid4()),
            **self.identity.public(),
            "attempt_id": self.attempt_id,
            "writing_attempt_id": self.writing_attempt_id,
            "sequence": self.sequence,
            "kind": kind,
            "at": datetime.now(timezone.utc).isoformat(),
            "offset": self.offset,
            **fields,
        }
        if self.journal:
            try:
                self.journal.append(self.identity, event)
            except Exception as exc:
                self.storage_failure(exc)
        # Do not publish secrets or storage/provider exception bodies.
        self.events.append(event)
        try:
            self.writer({"type": "atlas.report_event", "event": event})
        except Exception:
            pass

    def start(self):
        self.writing_attempt_id = str(uuid4())
        self.offset = 0
        self.emit("started")

    def delta(self, text):
        for start in range(0, len(text), CHUNK_SIZE):
            chunk = text[start : start + CHUNK_SIZE]
            self.emit("delta", text=chunk)
            self.offset += len(chunk.encode("utf-8"))

    def close(self):
        if self.journal:
            try:
                self.journal.finish(self.identity, self.sequence, gap=self.gap)
            except Exception as exc:
                self.storage_failure(exc)


def retryable_writer_error(exc):
    # Cancellation and process shutdown must never start a new generation.
    if not isinstance(exc, Exception) or isinstance(exc, InvalidClaimRepair):
        return False
    # Authentication and invalid requests do not improve when repeated.
    status = getattr(exc, "status_code", None)
    return not (
        isinstance(status, int)
        and 400 <= status < 500
        and status not in {408, 409, 429}
    )


async def write_report_draft(model, messages, recorder, *, status=None):
    """Write one draft into the current report attempt."""
    start = asyncio.get_running_loop().time()
    end = start + REPORT_ATTEMPT
    phase = None

    def announce(next_phase):
        nonlocal phase
        if status and phase != next_phase:
            status.emit("running", phase=next_phase)
        phase = next_phase

    async with asyncio.timeout_at(min(end, start + REPORT_FIRST_TEXT)) as timer:
        def first_text():
            timer.reschedule(end)
            announce("writing")

        return await read_report_draft(model, messages, recorder, first_text, announce)


async def read_report_draft(model, messages, recorder, first_text, announce):
    repair = messages if isinstance(messages, ClaimRevision) else None
    if repair:
        messages = repair.messages
    public = PublicText()
    guard = ReasoningLoopGuard()
    parts = []
    pending = ""
    length = 0
    has_text = False
    last_flush = time.monotonic()
    finish_key, success = ("status", "completed") if is_responses_model(model) else ("finish_reason", "stop")
    finish_reason = None

    def accept(text):
        nonlocal pending, length, last_flush, has_text
        length += len(text)
        if length > MAX_REPORT_CHARS:
            raise ValueError("Report exceeds bounded output size")
        if not has_text and text.strip():
            has_text = True
            first_text()
        parts.append(text)
        if repair:
            # Buffer private edit instructions. The journal may only contain
            # public Markdown that can be replayed as a complete candidate.
            return
        pending += text
        if pending and (
            len(pending) >= CHUNK_SIZE or time.monotonic() - last_flush >= FLUSH_SECONDS
        ):
            recorder.delta(pending)
            pending = ""
            last_flush = time.monotonic()

    try:
        if callable(getattr(model, "astream", None)):
            iterator = model.astream(messages).__aiter__()
            task = asyncio.create_task(anext(iterator))
            try:
                while True:
                    done, _ = await asyncio.wait({task}, timeout=FLUSH_SECONDS)
                    if not done:
                        if pending:
                            recorder.delta(pending)
                            pending = ""
                            last_flush = time.monotonic()
                        continue
                    try:
                        chunk = task.result()
                    except StopAsyncIteration:
                        break
                    finish_reason = getattr(chunk, "response_metadata", {}).get(finish_key) or finish_reason
                    content = getattr(chunk, "content", None)
                    if not has_text and isinstance(content, list) and any(
                        isinstance(block, dict) and block.get("type") == "reasoning" and block.get("summary")
                        for block in content
                    ):
                        announce("reasoning")
                    guard.observe_content(content)
                    accept(public.feed(report_text(chunk)))
                    task = asyncio.create_task(anext(iterator))
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                if callable(getattr(iterator, "aclose", None)):
                    await iterator.aclose()
        else:
            # Compatibility for standalone non-streaming models; no fake tokens.
            accept(public.feed(report_text(await model.ainvoke(messages))))
        if is_grok_model(model):
            if not finish_reason:
                raise IncompleteModelStream("Report stream ended without a finish reason")
            if finish_reason != success:
                raise ValueError("Report stream did not complete successfully")
        accept(public.feed("", final=True))
        report = "".join(parts).strip()
        if repair:
            report = repair.apply(report)
            if len(report) > MAX_REPORT_CHARS or not is_research_note(report):
                raise InvalidClaimRepair("Invalid repaired report")
            recorder.delta(report)
        if not is_research_note(report):
            if is_grok_model(model) and not report:
                raise IncompleteModelStream("Report stream returned no text")
            raise ValueError("Empty or failed final report")
        return report
    finally:
        if pending:
            recorder.delta(pending)


async def stream_final_report(model, messages, state, *, review=None):
    """Bound application attempts across the initial draft and any revision.

    RunnableRetry deliberately does not retry streams. Each replay of the
    generation therefore gets its own UUID here, including midstream failures.
    """
    recorder = ReportRecorder.create(state)
    generated = 0
    remaining = REPORT_TOTAL
    clock = asyncio.get_running_loop().time
    grok = is_grok_model(model)
    writing_attempts = GROK_MODEL_ATTEMPTS if grok else MAX_WRITING_ATTEMPTS
    previous_revision = None
    approved = None
    try:
        for revision in range(3):
            if remaining <= 0 or generated >= writing_attempts:
                raise ReportGenerationError("Writing budget exhausted before revision")
            attempts = 1 if approved else writing_attempts - generated
            status = CallStatus("model", attempts, "report_generation")
            started = clock()
            try:
                async with asyncio.timeout(remaining):
                    async for attempt in AsyncRetrying(
                        stop=stop_after_attempt(attempts),
                        wait=wait_exponential_jitter(),
                        retry=retry_if_exception(retryable_model_read if grok else retryable_writer_error),
                        reraise=True,
                        before_sleep=status.before_sleep,
                    ):
                        with attempt:
                            generated += 1
                            recorder.start()
                            try:
                                if isinstance(messages, ClaimRevision) and messages.scope_edit:
                                    report = messages.merge([messages.scope_edit])
                                    recorder.delta(report)
                                else:
                                    with status.reading():
                                        report = await write_report_draft(model, messages, recorder, status=status)
                            except BaseException:
                                recorder.emit("failed")
                                raise
                            recorder.emit("finished", sha256=hashlib.sha256(report.encode()).hexdigest())
                        if not attempt.retry_state.outcome.failed:
                            break
            except Exception as exc:
                if isinstance(messages, ClaimRevision):
                    # Keep the prior finished candidate eligible for revision.
                    raise
                raise ReportGenerationError("Report writing attempt failed") from exc
            remaining -= clock() - started
            current = report, {
                "report_run_id": recorder.identity.run_id,
                "report_turn_id": recorder.identity.turn_id,
                "report_attempt_id": recorder.attempt_id,
                "report_writing_attempt_id": recorder.writing_attempt_id,
            }
            try:
                revised_messages = await review(report, recorder.writing_attempt_id) if review else None
                if isinstance(revised_messages, OptionalRevision):
                    if approved or revision == 2 or generated >= writing_attempts or remaining <= 0:
                        return current
                    approved = current
                    messages = revised_messages.messages
                    continue
                if revised_messages is not None and (
                    approved or revision == 2 or generated >= writing_attempts or remaining <= 0
                    or revised_messages == previous_revision
                ):
                    raise ValueError("Report failed review within the available writing budget")
            except BaseException:
                recorder.emit("failed")
                raise
            if revised_messages is None:
                return current
            messages = revised_messages
            previous_revision = revised_messages
    except Exception:
        if approved:
            return approved
        raise
    finally:
        recorder.close()
