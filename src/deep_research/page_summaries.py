"""Bounded per-process summary work. Only the caller publishes final outcomes."""

from collections import OrderedDict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextvars import copy_context
from hashlib import sha256
import os
import random
import threading
import time

from deep_research.activity_events import CallStatus, safe_reason, PageActivity, http_status
from deep_research.model_transport import retryable_model_read
from deep_research.model_config import summary_deadline
from deep_research.run_configuration import active_model_revision
from deep_research.source_evidence import SOURCE_LIMIT, record_source_evidence

SHORT_PAGE = 1200
ORDINARY_PAGES_PER_BATCH = 2
MAX_QUEUE_WAIT = 5
TIMEOUT = max(1, min(300, int(os.getenv("ATLAS_SUMMARY_TIMEOUT_SECONDS", "60"))))
WORKERS = max(1, min(12, int(os.getenv("ATLAS_SUMMARY_CONCURRENCY", "3"))))
_pool = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="page-summary")
_slots = threading.BoundedSemaphore(WORKERS * 2)
_cache = OrderedDict()
_lock = threading.Lock()


def original(body, failure=False):
    notice = "网页摘要调用失败，以下为实际来源原文。" if failure else "以下为实际来源原文。"
    if len(body) > SOURCE_LIMIT:
        notice += "原文超过长度上限，以下仅为前段；未覆盖部分不能据此推断。"
    return notice + "\n" + body[:SOURCE_LIMIT]


def _read(summarize, body, deadline, call, delay, activity):
    if delay:
        time.sleep(delay)
    if time.monotonic() >= deadline:
        raise TimeoutError()
    if delay:
        call.attempt += 1
        call.emit("running")
    token = summary_deadline.set(deadline)
    try:
        with activity.capture():
            return summarize(body), time.monotonic()
    finally:
        summary_deadline.reset(token)


def _submit(summarize, body, deadline, call, activity, delay=0, failure=None, *, queue_until=0):
    slots = _slots
    if not slots.acquire(timeout=max(0, queue_until - time.monotonic())):
        return None
    try:
        if failure is not None:
            call.emit("failed", reason=safe_reason(failure), http_status=http_status(failure))
            call.retry(delay, safe_reason(failure))
        else:
            call.emit("running")
        job = _pool.submit(copy_context().run, _read, summarize, body, deadline, call, delay, activity)
    except BaseException:
        slots.release()
        raise
    job.add_done_callback(lambda _: slots.release())
    return job


def process_pages(results, summarize, *, attempts=1):
    revision = active_model_revision("SUMMARIZATION")
    started = time.monotonic()
    deadline = started + TIMEOUT
    # One short grace period for the entire batch. Retries never wait for slots.
    queue_until = started + min(MAX_QUEUE_WAIT, TIMEOUT / 10)
    pages, pending = {}, {}
    candidates = []
    for url, result in results.items():
        record_source_evidence(url, result)
        page = pages[url] = {"title": result["title"]}
        if result.get("retrieval"):
            page["retrieval"] = result["retrieval"]
        body = result.get("raw_content")
        if not body:
            page["content"] = result["content"]
            continue
        call = CallStatus("model", attempts, "page_summary")
        call.attempt = 1
        score = result.get("score")
        if len(body) <= SHORT_PAGE or (
            result.get("retrieval") != "specified_url" and isinstance(score, (float, int)) and score < 0.25
        ):
            page["content"] = original(body)
            call.emit("finished", outcome="original")
            continue
        key = (revision, url, sha256(body.encode()).digest())
        with _lock:
            cached = _cache.get(key) if revision else None
            if cached:
                _cache.move_to_end(key)
        if cached:
            page["content"] = cached
            call.emit("finished", outcome="cached")
            continue
        specified = result.get("retrieval") == "specified_url"
        relevance = score if isinstance(score, (float, int)) else 0
        candidates.append((specified, relevance, page, body, key, call))

    # Keep result and evidence ordering unchanged. Cache hits do not consume slots.
    remaining = ORDINARY_PAGES_PER_BATCH
    for specified, _, page, body, key, call in sorted(candidates, key=lambda row: row[:2], reverse=True):
        if not specified:
            if not remaining:
                page["content"] = original(body)
                call.emit("finished", outcome="original")
                continue
            remaining -= 1
        activity = PageActivity()
        job = _submit(summarize, body, deadline, call, activity, queue_until=queue_until)
        if job is None:
            page["content"] = original(body, True)
            call.emit("failed", reason="capacity", outcome="fallback")
            continue
        pending[job] = (page, body, key, call, activity)

    while pending:
        done, _ = wait(pending, timeout=max(0, deadline - time.monotonic()), return_when=FIRST_COMPLETED)
        for job in done or list(pending):
            page, body, key, call, activity = pending.pop(job)
            activity.close()
            try:
                if job not in done:
                    job.cancel()
                    raise TimeoutError()
                text, finished = job.result()
                if finished > deadline:
                    raise TimeoutError()
            except Exception as exc:
                delay = random.uniform(1, 2)
                if (call.attempt < call.maximum and retryable_model_read(exc)
                        and time.monotonic() + delay < deadline):
                    activity = PageActivity()
                    retry = _submit(summarize, body, deadline, call, activity, delay, exc)
                    if retry is not None:
                        pending[retry] = (page, body, key, call, activity)
                        continue
                page["content"] = original(body, True)
                call.emit("failed", outcome="fallback", reason=safe_reason(exc),
                          http_status=http_status(exc))
                continue
            page["content"] = text
            call.emit("finished", outcome="summarized")
            if revision and len(text) <= SOURCE_LIMIT:
                with _lock:
                    _cache[key] = text
                    _cache.move_to_end(key)
                    if len(_cache) > 256:
                        _cache.popitem(last=False)
    return pages
