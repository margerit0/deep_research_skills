"""Meter outbound calls in the isolated M4 acceptance process."""

import json
import threading
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import requests

CASES = ("standard", "extended", "clarification")
LIMITS = {"model": 32, "search": 6, "source": 8}  # per case, including failures
MAX_REQUEST_BYTES = 120_000
MAX_BATCH_MODEL_BYTES = 3_000_000
MAX_COMPLETION_TOKENS = 4096
MAX_BATCH_COMPLETION_TOKENS = 250_000
USAGE_KEYS = ("prompt_tokens", "completion_tokens", "total_tokens")


def nasa_source(url):
    """Recognize the official domain, not a URL that happens to mention it."""
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        return (
            parsed.scheme == "https"
            and parsed.port in (None, 443)
            and not parsed.username
            and not parsed.password
            and (host == "nasa.gov" or host.endswith(".nasa.gov"))
        )
    except ValueError:
        return False


class BudgetExceeded(RuntimeError):
    """A hard limit rejected the request before it could be sent."""


class Budget:
    """Reserve bounds before forwarding, even for failed or retried requests."""

    def __init__(self, directory: Path, model_urls, search_url, port):
        self.directory = directory
        self.model_urls = set(model_urls)
        self.search_url = search_url
        self.local_origin = f"http://127.0.0.1:{port}/"
        self.lock = threading.Lock()
        self.counts = Counter()
        self.denied = set()
        self.model_bytes = self.completion_tokens = self.last_id = 0

    def log(self, **row):
        with (self.directory / "transport.jsonl").open("a", encoding="utf-8") as file:
            file.write(json.dumps(row) + "\n")

    def reject(self, case, kind, reason):
        with self.lock:
            if (case, kind, reason) not in self.denied:
                self.denied.add((case, kind, reason))
                self.log(case=case, kind=kind, denied=reason)
        raise BudgetExceeded(f"M4 transport rejected {kind}: {reason}")

    def reserve(self, kind, body=b""):
        phase = self.directory / "case"
        case = phase.read_text(encoding="ascii") if phase.is_file() else None
        if kind not in LIMITS or case not in CASES:
            self.reject(case, kind, "not_allowed")
        size = len(body)
        cap = 0
        if kind == "model":
            payload = json.loads(body)
            cap = payload.get("max_completion_tokens", payload.get("max_tokens"))
            if (
                type(cap) is not int
                or not 0 < cap <= MAX_COMPLETION_TOKENS
                or payload.get("n", 1) != 1
                or payload.get("max_tokens", cap) != cap
            ):
                self.reject(case, kind, "completion_cap_required")
        if size > MAX_REQUEST_BYTES:
            self.reject(case, kind, "request_too_large")
        with self.lock:
            if self.counts[case, kind] >= LIMITS[kind]:
                reason = "case_attempt_limit"
            elif kind == "model" and (
                self.model_bytes + size > MAX_BATCH_MODEL_BYTES
                or self.completion_tokens + cap > MAX_BATCH_COMPLETION_TOKENS
            ):
                reason = "batch_model_limit"
            else:
                self.counts[case, kind] += 1
                self.model_bytes += size if kind == "model" else 0
                self.completion_tokens += cap
                self.last_id += 1
                self.log(
                    id=self.last_id,
                    case=case,
                    kind=kind,
                    request_bytes=size,
                    requested_completion_tokens=cap,
                )
                return self.last_id
        self.reject(case, kind, reason)

    def httpx_request(self, request):
        url = str(request.url)
        if url.startswith(self.local_origin):
            return None
        if request.method != "POST" or url not in self.model_urls:
            return self.reserve("unexpected_httpx")
        payload = json.loads(request.content)
        # The shared non-streaming raw JSON fallback does not inherit the
        # ChatOpenAI cap. Apply the smoke-test cap without changing production.
        if {"max_tokens", "max_completion_tokens"}.isdisjoint(payload) and (
            payload.get("response_format") or {}
        ).get("type") == "json_object":
            payload["max_tokens"] = MAX_COMPLETION_TOKENS
            request = httpx.Request(
                request.method,
                request.url,
                json=payload,
                headers={
                    key: val
                    for key, val in request.headers.items()
                    if key != "content-length"
                },
                extensions=request.extensions,
            )
        number = self.reserve("model", request.content)
        request.headers["accept-encoding"] = "identity"
        request.extensions["timeout"] = dict.fromkeys(
            ("connect", "read", "write", "pool"), 45.0
        )
        return number, request

    def install(self):
        """Wrap the SDK and Tavily transports only in the guarded server child."""
        sync_send = httpx.Client.send
        async_send = httpx.AsyncClient.send
        requests_send = requests.sessions.Session.send

        def sync(client, request, **options):
            metered = self.httpx_request(request)
            if metered is None:
                return sync_send(client, request, **options)
            number, request = metered
            try:
                response = sync_send(
                    client, request, **(options | {"follow_redirects": False})
                )
            except Exception as error:
                self.log_error(number, error)
                raise
            return self.observe(number, response)

        async def async_(client, request, **options):
            metered = self.httpx_request(request)
            if metered is None:
                return await async_send(
                    client, request, **(options | {"follow_redirects": False})
                )
            number, request = metered
            try:
                response = await async_send(
                    client, request, **(options | {"follow_redirects": False})
                )
            except Exception as error:
                self.log_error(number, error)
                raise
            return self.observe(number, response)

        def search_or_source(session, request, **options):
            if request.method == "POST" and request.url == self.search_url:
                payload = json.loads(request.body)
                if payload.get("search_depth", "basic") != "basic" or payload.get(
                    "auto_parameters"
                ):
                    self.reject(None, "search", "must_use_basic_search")
                payload.update(search_depth="basic", auto_parameters=False)
                request.prepare_body(data=None, files=None, json=payload)
                number = self.reserve("search", request.body)
            elif request.method == "GET" and nasa_source(request.url):
                number = self.reserve("source")
            else:
                number = self.reserve("unexpected_requests")
            try:
                response = requests_send(
                    session,
                    request,
                    **(options | {"allow_redirects": False, "timeout": 25.0}),
                )
            except Exception as error:
                self.log_error(number, error)
                raise
            with self.lock:
                self.log(id=number, status=response.status_code)
            return response

        httpx.Client.send = sync
        httpx.AsyncClient.send = async_
        requests.sessions.Session.send = search_or_source

    def log_error(self, number, error):
        with self.lock:
            self.log(id=number, transport_error=type(error).__name__)

    def observe(self, number, response):
        with self.lock:
            self.log(id=number, status=response.status_code)
        if not response.is_success:
            return response
        tracker = UsageTracker(self, number)
        if response.is_stream_consumed:
            tracker.parse(response.content)
        elif "text/event-stream" in response.headers.get("content-type", ""):
            stream = response.stream
            if isinstance(stream, httpx.AsyncByteStream):
                response.stream = AsyncUsageStream(stream, tracker)
            elif isinstance(stream, httpx.SyncByteStream):
                response.stream = SyncUsageStream(stream, tracker)
        return response


class UsageTracker:
    """Copy only numeric usage; never persist provider content or headers."""

    def __init__(self, budget, number):
        self.budget = budget
        self.number = number
        self.buffer = bytearray()

    def parse(self, raw):
        try:
            body = json.loads(raw)
        except ValueError:
            return
        usage = body.get("usage") if isinstance(body, dict) else None
        if isinstance(usage, dict):
            values = {
                key: usage[key]
                for key in USAGE_KEYS
                if type(usage.get(key)) is int and usage[key] >= 0
            }
            if values:
                with self.budget.lock:
                    self.budget.log(id=self.number, usage=values)

    def feed(self, data):
        if len(self.buffer) > 256_000:
            self.buffer.clear()
        self.buffer.extend(data)
        while (end := self.buffer.find(b"\n")) != -1:
            if self.buffer.startswith(b"data:"):
                self.parse(bytes(self.buffer[5:end]).strip())
            del self.buffer[: end + 1]


class SyncUsageStream(httpx.SyncByteStream):
    def __init__(self, source, tracker):
        self.source, self.tracker = source, tracker

    def __iter__(self):
        for chunk in self.source:
            self.tracker.feed(chunk)
            yield chunk

    def close(self):
        self.source.close()


class AsyncUsageStream(httpx.AsyncByteStream):
    def __init__(self, source, tracker):
        self.source, self.tracker = source, tracker

    async def __aiter__(self):
        async for chunk in self.source:
            self.tracker.feed(chunk)
            yield chunk

    async def aclose(self):
        await self.source.aclose()
