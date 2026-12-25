"""Call-local limits for replayable research reads. Never retry a whole graph."""

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import TypeVar

import httpx
import requests
from deep_research.activity_events import CallStatus, safe_reason

T = TypeVar("T")
RETRY_DELAYS = (1, 2, 4, 8, 16)
MAX_ATTEMPTS = 1 + len(RETRY_DELAYS)


def transient_read(exc: Exception) -> bool:
    if isinstance(exc, requests.exceptions.SSLError):
        return False
    if isinstance(exc, (requests.HTTPError, httpx.HTTPStatusError)):
        status = getattr(exc.response, "status_code", None)
        return status == 408 or (status is not None and 500 <= status < 600)
    return isinstance(exc, (
        ConnectionError, TimeoutError, requests.ConnectionError, requests.Timeout,
        requests.exceptions.ChunkedEncodingError, httpx.NetworkError,
        httpx.TimeoutException, httpx.RemoteProtocolError,
    ))


def retry_read(read: Callable[[], T], *, retryable=transient_read) -> T:
    """Only the leaf read owns retries. Do not wrap composite tools or dispatch."""
    status = CallStatus("tool", MAX_ATTEMPTS)
    for delay in RETRY_DELAYS:
        try:
            with status.reading():
                return read()
        except Exception as exc:
            if not retryable(exc):
                raise
            status.retry(delay, safe_reason(exc))
        time.sleep(delay)
    with status.reading():
        return read()


async def retry_async_read(read: Callable[[], Awaitable[T]]) -> T:
    status = CallStatus("tool", MAX_ATTEMPTS)
    for delay in RETRY_DELAYS:
        try:
            with status.reading():
                return await read()
        except Exception as exc:
            if not transient_read(exc):
                raise
            status.retry(delay, safe_reason(exc))
        await asyncio.sleep(delay)
    with status.reading():
        return await read()
