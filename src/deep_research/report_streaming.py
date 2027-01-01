"""Final-writer text only, with bounded retries and durable attempt boundaries.

The report journal is a separate namespace from researcher events. A model's
finished event is NOT a committed report: the owning checkpoint decides that.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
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
from deep_research.submission_journal import SubmissionConflict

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


def settle_interrupted_legacy_writer(journal, record, parent, native, state):
    """Reconcile a received, incomplete old stream after authorized recovery.

    An orphaned native run alone says nothing about a provider response. This
    compatibility path additionally requires the exact durable text stream,
    a terminated native run and no finished manuscript. Advisory commands and
    requests with no received text retain their unknown dispatch state.
    """
    from deep_research.event_journal import INSTANCE_ID
    from deep_research.submission_journal import digest, state_digest

    attempt = record["attempts"][-1]
    if (
        (record.get("configuration") or {}).get("report_policy_version") == 2
        or attempt.get("report_policy_version") == 2
        or parent.get("report_policy_version") == 2
        or attempt.get("kind") != "resume"
        or attempt.get("checkpoint_node") != "final_report_generation"
        or attempt.get("parent_run_id") != parent.get("run_id")
        or parent.get("last_node") != "final_report_generation"
        or parent.get("state_hash") != state_digest(state)
        or parent.get("owner_id") in (None, INSTANCE_ID)
        or state.get("active_research_id") != record["research_id"]
        or state.get("active_turn_id") != record["turn_id"]
        or state.get("effective_config") != record.get("configuration")
        or state.get("final_report") or state.get("report_reviews") or state.get("report_versions")
        or not native or native.get("status") != "interrupted"
        or native.get("metadata", {}).get("atlas_report_policy_version") == 2
        or native.get("metadata", {}).get("atlas_report_action") not in (None, "retry_report_generation")
        or str(native.get("thread_id")) != record["thread_id"]
        or str(native.get("run_id")) != parent["run_id"]
        or any(native.get("metadata", {}).get(key) != value for key, value in {
            "atlas_research_id": record["research_id"], "atlas_turn_id": record["turn_id"],
            "atlas_attempt_id": parent["attempt_id"],
        }.items())
    ):
        return False
    # A complete writer receipt owns a manuscript even if its checkpoint has
    # not yet returned. It must be replayed, never converted into a failed send.
    writer_scope = ["writer", parent["run_id"], parent["state_hash"]]
    if journal.report_review_step(record["thread_id"], record["turn_id"], digest([writer_scope, 0])):
        return False
    reports = get_report_journal()
    if reports is None:
        return False
    identity = EventIdentity(record["thread_id"], parent["run_id"], record["research_id"], record["turn_id"])
    with reports.connection() as db:
        row = db.execute("SELECT * FROM event_runs WHERE thread_id=? AND run_id=?", identity.key).fetchone()
        if (row is None or row["owner_id"] != parent["owner_id"] or row["gap"]
                or row["expired"] or row["sealed"] or row["research_id"] != identity.research_id
                or row["turn_id"] != identity.turn_id
                or row["updated"] <= time.time() - reports.retention_seconds):
            return False
        try:
            events = [json.loads(item[0]) for item in db.execute(
                "SELECT payload FROM research_events WHERE thread_id=? AND run_id=? ORDER BY sequence", identity.key,
            )]
        except (TypeError, ValueError):
            return False
        if not events or len(events) != row["last_sequence"]:
            return False
    writing_id, offset, received = None, 0, False
    for sequence, event in enumerate(events, 1):
        if (not isinstance(event, dict) or event.get("sequence") != sequence or event.get("attempt_id") != parent["attempt_id"]
                or any(event.get(key) != value for key, value in identity.public().items())):
            return False
        if event.get("kind") == "started":
            if event.get("offset") != 0 or not event.get("writing_attempt_id"):
                return False
            writing_id, offset, received = event["writing_attempt_id"], 0, False
        elif (not writing_id or event.get("writing_attempt_id") != writing_id
              or event.get("offset") != offset):
            return False
        elif event.get("kind") == "delta" and isinstance(event.get("text"), str):
            offset += len(event["text"].encode())
            received = received or bool(event["text"].strip())
            if offset > 4 * MAX_REPORT_CHARS:
                return False
        elif event.get("kind") == "failed":
            writing_id, received = None, False
        else:
            # A finished stream, malformed delta or unknown event cannot prove
            # that generation is incomplete.
            return False
    if not received:
        return False
    with journal.connection() as db:
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        latest = journal.get_in_connection(db, record["thread_id"], record["turn_id"])
        if (not latest or latest["attempts"][-1]["run_id"] != attempt["run_id"]
                or latest["attempts"][-1]["rejected"]):
            return False
        rows = db.execute("""SELECT a.id,a.operation_id FROM research_usage_attempts a
            JOIN research_usage_operations o ON o.id=a.operation_id
            WHERE o.thread_id=? AND o.research_id=? AND o.turn_id=? AND o.node_id='final_report_generation'
              AND o.operation='report_generation' AND o.phase='writing' AND a.kind='model'
              AND a.run_id=? AND a.accepted_attempt_id=? AND a.dispatch_metered=1
              AND a.status IN ('sent','unknown') AND a.settled_order IS NULL""",
            (record["thread_id"], record["research_id"], record["turn_id"], parent["run_id"], parent["attempt_id"]),
        ).fetchall()
        if len(rows) != 1:
            return False
        sequence = db.execute("SELECT sequence FROM research_usage_budgets WHERE thread_id=? AND research_id=?",
                              (record["thread_id"], record["research_id"])).fetchone()[0]
        db.execute("""UPDATE research_usage_attempts SET status='failed',known_sent=1,
            reason='interrupted_report_stream',settled_order=? WHERE id=?""", (sequence + 1, rows[0]["id"]))
        db.execute("UPDATE research_usage_operations SET status='failed',reason='interrupted_report_stream' WHERE id=?",
                   (rows[0]["operation_id"],))
        db.execute("UPDATE research_usage_budgets SET sequence=sequence+1 WHERE thread_id=? AND research_id=?",
                   (record["thread_id"], record["research_id"]))
    return True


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
        except RuntimeError:
            config = {}
        try:
            writer = get_stream_writer()
        except RuntimeError:
            writer = lambda _: None
        configurable = config.get("configurable", {})
        from deep_research.usage_accounting import current_usage_identity
        usage = current_usage_identity()
        if usage and not (usage.get("research_id") == state.get("active_research_id")
                          and usage.get("turn_id") == state.get("active_turn_id")
                          and usage.get("thread_id") and usage.get("run_id")):
            usage = None
        run_id = str((usage or {}).get("run_id") or configurable.get("run_id") or uuid4())
        thread_id = str((usage or {}).get("thread_id") or configurable.get("thread_id") or uuid4())
        recorder = cls(
            EventIdentity(
                thread_id,
                run_id,
                state.get("active_research_id", ""),
                state.get("active_turn_id", ""),
            ),
            str((usage or {}).get("attempt_id") or config.get("metadata", {}).get("atlas_attempt_id") or run_id),
            writer,
        )
        if usage or configurable.get("run_id") and configurable.get("thread_id"):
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

    from deep_research.model_transport import single_request_model
    from deep_research.usage_accounting import request_attempt
    model = single_request_model(model)
    source = messages.messages if isinstance(messages, ClaimRevision) else messages
    with request_attempt(model, source, operation="report_generation"):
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
                    from deep_research.usage_accounting import observe_usage
                    observe_usage(chunk)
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
            chunk = await model.ainvoke(messages)
            from deep_research.usage_accounting import observe_usage
            observe_usage(chunk)
            accept(public.feed(report_text(chunk)))
        if is_grok_model(model):
            if not finish_reason:
                raise IncompleteModelStream("Report stream ended without a finish reason")
        if finish_reason and finish_reason != success:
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


def restore_writer_ranges(state, saved):
    """Keep the original writer's offsets, including when window selection changes."""
    archive = {(item["url"], item["body_sha256"]): item for item in state.get("source_evidence", [])}
    ranges = saved["writer_ranges"]
    for row in ranges:
        source = archive.get((row["url"], row["body_sha256"]))
        if (not source or type(row["start"]) is not int or type(row["end"]) is not int
                or not source["start"] <= row["start"] < row["end"] <= source["end"]):
            raise SubmissionConflict("report_revision_changed")
    state["_writer_ranges"] = ranges


async def _generate_draft(model, messages, recorder, attempts, remaining):
    status = CallStatus("model", attempts, "report_generation")
    async with asyncio.timeout(remaining):
        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(attempts),
            wait=wait_exponential_jitter(),
            retry=retry_if_exception(retryable_model_read if is_grok_model(model) else retryable_writer_error),
            reraise=True,
            before_sleep=status.before_sleep,
        ):
            with attempt:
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
                return report, attempt.retry_state.attempt_number


def completed_writer_receipt(step, state, targets, writing_attempts):
    """Read an immutable completed chain without generating another version.

    Older runs may have saved semantic revisions before the policy changed.
    Their accepted input digest and contiguous receipt chain still own those
    completed drafts; resuming must not regress to the first version or write
    the same revision again.
    """
    receipts = [step(index) for index in range(3)]
    parent_sha, generated, remaining, latest = None, 0, REPORT_TOTAL, None
    missing = False
    for index, saved in enumerate(receipts):
        if saved is None:
            missing = True
            continue
        if missing or not isinstance(saved, dict):
            raise SubmissionConflict("report_revision_changed")
        report = saved.get("report")
        repaired = saved.get("repaired_claim_ids")
        if (not isinstance(report, str) or len(report) > MAX_REPORT_CHARS
                or not is_research_note(report)
                or saved.get("parent_sha256") != parent_sha
                or hashlib.sha256(report.encode()).hexdigest() != saved.get("sha256")
                or not isinstance(repaired, list)
                or any(type(item) is not int or not 1 <= item <= 160 for item in repaired)
                or len(set(repaired)) != len(repaired)
                or (index == 0 and repaired != targets)
                or type(saved.get("generated")) is not int
                or not generated < saved["generated"] <= writing_attempts
                or type(saved.get("remaining")) not in {int, float}
                or not 0 <= saved["remaining"] <= remaining):
            raise SubmissionConflict("report_revision_changed")
        restore_writer_ranges(state, saved)
        parent_sha, generated, remaining, latest = (
            saved["sha256"], saved["generated"], saved["remaining"], saved,
        )
    return latest


async def stream_final_report(model, messages, state, *, review=None, writing_step=None, allow_revision=False,
                              single_write=False):
    """Bound transport attempts and review the first completed draft.

    RunnableRetry deliberately does not retry streams. Each replay of the
    generation therefore gets its own UUID here, including midstream failures.
    The legacy revision engine is reserved for explicitly authorized callers;
    ordinary generation and retry-generation never enable it.
    """
    recorder = ReportRecorder.create(state)
    generated = 0
    remaining = REPORT_TOTAL
    clock = asyncio.get_running_loop().time
    grok = is_grok_model(model)
    writing_attempts = GROK_MODEL_ATTEMPTS if grok else MAX_WRITING_ATTEMPTS
    previous_revision = None
    approved = None
    parent_sha = None
    try:
        for revision in range(3 if allow_revision else 1):
            if remaining <= 0 or generated >= writing_attempts:
                raise ReportGenerationError("Writing budget exhausted before revision")
            attempts = 1 if (approved or single_write) else writing_attempts - generated
            try:
                repair = messages if isinstance(messages, ClaimRevision) else None
                targets = list(repair.spans) if repair else []
                saved = (writing_step(revision) if allow_revision else
                         completed_writer_receipt(writing_step, state, targets, writing_attempts)) if writing_step else None
                if saved is not None:
                    report = saved["report"]
                    if allow_revision and (saved["parent_sha256"] != parent_sha or saved["repaired_claim_ids"] != targets
                            or len(report) > MAX_REPORT_CHARS or not is_research_note(report)
                            or hashlib.sha256(report.encode()).hexdigest() != saved["sha256"]
                            or not generated < saved["generated"] <= generated + attempts
                            or not 0 <= saved["remaining"] <= remaining):
                        raise SubmissionConflict("report_revision_changed")
                    if repair:
                        repair.validate(report)
                    restore_writer_ranges(state, saved)
                    generated, remaining = saved["generated"], saved["remaining"]
                    recorder.start()
                    recorder.delta(report)
                else:
                    started = clock()
                    report, used = await _generate_draft(model, messages, recorder, attempts, remaining)
                    generated += used
                    remaining = max(0, remaining - (clock() - started))
                    if writing_step and not writing_step(revision, {
                        "report": report, "sha256": hashlib.sha256(report.encode()).hexdigest(),
                        "parent_sha256": parent_sha, "repaired_claim_ids": targets,
                        "generated": generated, "remaining": remaining,
                        "writer_ranges": state.get("_writer_ranges", []),
                        "writing_attempt_id": recorder.writing_attempt_id,
                    }):
                        raise SubmissionConflict("report_revision_changed")
                parent_sha = hashlib.sha256(report.encode()).hexdigest()
                recorder.emit("finished", sha256=parent_sha)
            except Exception as exc:
                if isinstance(messages, ClaimRevision):
                    # Keep the prior finished candidate eligible for revision.
                    raise
                raise ReportGenerationError("Report writing attempt failed") from exc
            current = report, {
                "report_run_id": recorder.identity.run_id,
                "report_turn_id": recorder.identity.turn_id,
                "report_attempt_id": recorder.attempt_id,
                "report_writing_attempt_id": recorder.writing_attempt_id,
            }
            try:
                revised_messages = await review(report, recorder.writing_attempt_id) if review else None
                if not allow_revision and revised_messages is not None:
                    raise ValueError("Completed report requires explicit revision before publication")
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
                # The finished Markdown remains complete if its verification
                # fails, times out or is cancelled. Only generation failures
                # above emit a writer-failed event.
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
