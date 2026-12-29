"""Bound a single review stream, and observe only safe counters and terminal signals."""

import asyncio
import time
from contextlib import aclosing
from datetime import UTC, datetime
from uuid import uuid4

import httpx
from langchain_core.runnables.base import RunnableBindingBase
from openai import AsyncOpenAI
from tenacity import AsyncRetrying

from deep_research.activity_events import CallStatus, http_status, safe_reason
from deep_research.model_transport import (
    IncompleteModelStream, ReasoningLoopGuard, RepeatedModelReasoning, is_grok_model,
    is_responses_model, research_retry_options, retryable_model_read, streaming_options,
)

CONNECT_SECONDS = 15
IDLE_SECONDS = 60
NO_TEXT_SECONDS = 180
ATTEMPT_SECONDS = 300
ROUND_SECONDS = 480


class ReviewTimeout(TimeoutError):
    def __init__(self, kind):
        self.kind = kind
        super().__init__(kind)


class ReviewProgress:
    """One candidate audit. Concurrent calls report the same set of checked IDs."""

    def __init__(self, total=0, *, started=None):
        self.id = str(uuid4())
        self.started = time.monotonic() if started is None else started
        self.total = total
        self.checked = set()
        self.active = set()

    def close(self, reason):
        for call in list(self.active):
            call.emit("failed", reason=reason)


class ReviewCall(CallStatus):
    def __init__(self, progress, step, batch=1, batches=1):
        super().__init__("model", 1, "report_review")
        self.progress, self.step = progress, step
        self.batch, self.batches = batch, batches
        self.pending = None
        self.cache_key = None
        self.cached = False
        self.reset()

    def reset(self):
        self.characters = 0
        self.last_data_at = self.phase = self.timeout_kind = None
        self.last_sent = 0

    def emit(self, kind, **details):
        if kind in {"running", "retry_wait"}:
            self.progress.active.add(self)
        else:
            self.progress.active.discard(self)
        super().emit(kind, phase=self.phase, **details)

    def snapshot(self):
        # This allowlist is the entire public payload. Never attach a chunk or exception.
        data = dict(id=self.progress.id, step=self.step, batch=self.batch, batches=self.batches,
                    checked=len(self.progress.checked), total=self.progress.total,
                    elapsed_ms=max(0, int((time.monotonic() - self.progress.started) * 1000)),
                    characters=self.characters)
        if self.last_data_at:
            data["last_data_at"] = self.last_data_at
        if self.timeout_kind:
            data["timeout"] = self.timeout_kind
        return data

    def received(self, text):
        self.last_data_at = datetime.now(UTC).isoformat()
        self.characters += len(text)
        phase = "writing" if self.characters else "reasoning"
        now = time.monotonic()
        if self.phase != phase or now - self.last_sent >= 2:
            self.phase, self.last_sent = phase, now
            self.emit("running")


def _single_request(model):
    """Share the HTTP pool without also retrying inside the writer's SDK."""
    if isinstance(model, RunnableBindingBase):
        return model.model_copy(update={"bound": _single_request(model.bound)})
    root = getattr(model, "root_async_client", None)
    if isinstance(root, AsyncOpenAI) and root.max_retries:
        client = root.with_options(max_retries=0)
        return model.model_copy(update={"root_async_client": client, "async_client": client.chat.completions})
    return model


def review_model(model):
    if not streaming_options(model):
        return model
    base = model
    while isinstance(base, RunnableBindingBase):
        base = base.bound
    existing = getattr(base, "request_timeout", None)
    timeout = httpx.Timeout(existing if existing is not None else ATTEMPT_SECONDS)
    timeout.connect = min(timeout.connect if timeout.connect is not None else CONNECT_SECONDS, CONNECT_SECONDS)
    return _single_request(model).bind(response_format={"type": "json_object"}, timeout=timeout)


def _visible(chunk):
    if isinstance(chunk.content, str):
        return chunk.content
    return "".join(
        part["text"] for part in chunk.content if isinstance(part, dict)
        and part.get("type") in {"text", "text_delta", "output_text"}
        and isinstance(part.get("text"), str)
    )


def _reasoning(chunk):
    for part in chunk.content if isinstance(chunk.content, list) else []:
        if isinstance(part, dict) and part.get("type") == "reasoning":
            for entry in part.get("summary") or []:
                if isinstance(entry, dict) and isinstance(entry.get("text"), str):
                    yield entry["text"]
    extra = getattr(chunk, "additional_kwargs", {}) or {}
    if isinstance(extra.get("reasoning_content"), str):
        yield extra["reasoning_content"]


async def _chunks(model, messages):
    from deep_research.model_transport import single_request_model
    from deep_research.usage_accounting import request_attempt
    model = single_request_model(model)
    with request_attempt(model, messages, operation="report_review") as usage:
        if not hasattr(model, "astream"):
            chunk = await model.ainvoke(messages)
            usage.observe(chunk)
            yield chunk
            return
        async with aclosing(model.astream(messages)) as stream:
            async for chunk in stream:
                usage.observe(chunk)
                yield chunk


async def _read_stream(model, messages, call):
    clock = asyncio.get_running_loop().time
    start = clock()
    deadlines = {"idle": start + IDLE_SECONDS, "no_text": start + NO_TEXT_SECONDS,
                 "attempt": start + ATTEMPT_SECONDS}
    guard = ReasoningLoopGuard()
    parts, metadata = [], {}
    timer = asyncio.timeout_at(min(deadlines.values()))
    try:
        async with timer, aclosing(_chunks(model, messages)) as stream:
            async for chunk in stream:
                now = clock()
                if now >= min(deadlines.values()):
                    raise ReviewTimeout(min(deadlines, key=deadlines.get))
                metadata.update(chunk.response_metadata)
                if (getattr(chunk, "invalid_tool_calls", None) or getattr(chunk, "tool_calls", None)
                        or getattr(chunk, "tool_call_chunks", None)):
                    raise IncompleteModelStream("Unexpected review tool call")
                text = _visible(chunk)
                if text:
                    parts.append(text)
                summaries = [{"text": s} for s in _reasoning(chunk) if s.strip()]
                if summaries:
                    guard.observe_content([{"type": "reasoning", "summary": summaries}])
                if text.strip():
                    guard.observe_content(text)
                    deadlines["no_text"] = now + NO_TEXT_SECONDS
                if text.strip() or summaries:
                    deadlines["idle"] = now + IDLE_SECONDS
                    timer.reschedule(min(deadlines.values()))
                    call.received(text if text.strip() else "")
    except TimeoutError:
        if timer.expired():
            raise ReviewTimeout(min(deadlines, key=deadlines.get)) from None
        raise

    finish, status = metadata.get("finish_reason"), metadata.get("status")
    if status == "incomplete" and (metadata.get("incomplete_details") or {}).get("reason") == "max_output_tokens":
        finish = "length"
    if not finish or finish == "stop":
        if status and status != "completed":
            raise IncompleteModelStream("Review response did not complete")
        if is_responses_model(model) and status != "completed":
            raise IncompleteModelStream("Missing Responses completion")
        if status == "completed":
            finish = "stop"
        if not finish and (hasattr(model, "astream") or is_grok_model(model)):
            raise IncompleteModelStream("Missing review completion")
    return "".join(parts).strip(), finish


async def read_with_retry(model, messages, call, allowance, count_attempt):
    call.maximum = call.attempt + allowance
    loops = 0

    def retryable(exc):
        nonlocal loops
        if isinstance(exc, RepeatedModelReasoning):
            loops += 1
            return loops < 2
        return retryable_model_read(exc)

    async def read():
        count_attempt()
        call.attempt += 1
        call.reset()
        call.emit("running")
        try:
            if loops and messages and isinstance(messages[0].content, str):
                # Break the repetition without changing the source material,
                # schema, or evidence checks on the second and final loop attempt.
                instruction = "此前推理未收敛。逐项简短核对，无法确定时明确给出缺口，直接返回所需 JSON。\n"
                system = messages[0].model_copy(update={"content": instruction + messages[0].content})
                return await _read_stream(model, [system, *messages[1:]], call)
            return await _read_stream(model, messages, call)
        except asyncio.CancelledError:
            # The owner distinguishes round expiry from external cancellation.
            raise
        except BaseException as exc:
            if isinstance(exc, ReviewTimeout):
                call.timeout_kind = exc.kind
            call.emit("failed", reason=safe_reason(exc), http_status=http_status(exc))
            raise

    return await AsyncRetrying(
        **research_retry_options(allowance, retryable), before_sleep=call.before_sleep,
    )(read)
