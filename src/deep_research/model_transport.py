"""Use streamed transport for buffered OpenAI-compatible graph node results.

LangChain still returns one complete message, including parsed tool calls.
Passing the option through invoke keeps RunnableRetry around the whole call;
streaming a RunnableRetry directly would bypass that retry boundary.
"""

import asyncio
import logging

import httpx
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.runnables.base import RunnableBindingBase
from langchain_core.runnables.config import ensure_config, merge_configs
from langchain_openai import ChatOpenAI
from openai import APIConnectionError, APIError, APIStatusError
from tenacity import AsyncRetrying, Retrying, retry_if_exception, stop_after_attempt, wait_exponential_jitter
from deep_research.activity_events import CallStatus, observe_runnable_retry, safe_reason


GROK_MODEL_ATTEMPTS = 4
RESEARCH_READ_ATTEMPTS = 4
TRANSIENT_STREAM_ERROR_CODES = {"timeout", "request_timeout", "overloaded", "server_error", "internal_server_error"}


class IncompleteModelStream(ValueError):
    """The provider closed its stream without completing a model response."""


def is_grok_name(name):
    return isinstance(name, str) and name.rsplit("/", 1)[-1].lower().startswith("grok-")


def is_deepseek_flash_name(name):
    return isinstance(name, str) and name.rsplit("/", 1)[-1].lower() == "deepseek-v4.1-flash-1017"


class CompressionLoopGuard(BaseCallbackHandler):
    """Observe only pre-text summary deltas, with a separate window per attempt."""

    raise_error = True
    WINDOW = 8192
    MAX_PERIOD = WINDOW // 4
    CHECK_INTERVAL = 512

    def __init__(self):
        self.tail = ""
        self.since_check = 0
        self.has_text = False

    def on_llm_new_token(self, token, *, chunk=None, **kwargs):
        if self.has_text or chunk is None:
            return
        blocks = chunk.message.content
        if not isinstance(blocks, list):
            return
        for block in blocks:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and block.get("text"):
                self.has_text = True
                self.tail = ""
                return
            if block.get("type") == "reasoning":
                for part in block.get("summary") or []:
                    if isinstance(part, dict) and isinstance(part.get("text"), str):
                        self._observe(part["text"])

    def _observe(self, text):
        self.tail = (self.tail + text)[-self.WINDOW:]
        self.since_check += len(text)
        if len(self.tail) < self.WINDOW or self.since_check < self.CHECK_INTERVAL:
            return
        self.since_check = 0
        # Find a candidate period, then verify every character in the overlap.
        period = self.tail.find(self.tail[:self.MAX_PERIOD], 1, 2 * self.MAX_PERIOD)
        if period > 0 and self.tail[period:] == self.tail[:-period]:
            raise IncompleteModelStream("Repeated reasoning without compression text")


def is_grok_model(model):
    while isinstance(model, RunnableBindingBase):
        model = model.bound
    return is_grok_name(getattr(model, "model_name", None))


def is_responses_model(model):
    while isinstance(model, RunnableBindingBase):
        model = model.bound
    return getattr(model, "use_responses_api", None) is True


def is_compatible_model(model):
    while isinstance(model, RunnableBindingBase):
        model = model.bound
    return isinstance(model, ChatOpenAI)


def complete_research_message(model, response):
    if not is_compatible_model(model):
        return response
    metadata = response.response_metadata
    if metadata.get("finish_reason") in {"length", "content_filter"} or (
        metadata.get("status") == "incomplete" and
        (metadata.get("incomplete_details") or {}).get("reason") in {"max_output_tokens", "content_filter"}
    ):
        raise ValueError("Research response stopped by an output constraint")
    complete = (metadata.get("status") == "completed" if is_responses_model(model)
                else metadata.get("finish_reason") in {"stop", "tool_calls", "function_call"})
    if not complete or response.invalid_tool_calls:
        raise IncompleteModelStream("Incomplete buffered research response")
    return response


def retryable_model_read(exc):
    if isinstance(exc, (ConnectionError, TimeoutError, APIConnectionError, httpx.NetworkError, httpx.TimeoutException,
                        httpx.RemoteProtocolError, IncompleteModelStream)):
        return True
    # LangChain raises these when an SSE body closes without yielding any chunks.
    if type(exc) is ValueError and str(exc) in {"No generations found in stream.", "No generation chunks were returned"}:
        return True
    code = getattr(exc, "code", None)
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        return status in {408, 409, 429} or 500 <= status < 600
    if isinstance(exc, APIStatusError):
        return code not in {"insufficient_quota", "billing_hard_limit_reached", "quota_exceeded"} and (
            exc.status_code in {408, 409, 429} or 500 <= exc.status_code < 600
        )
    return isinstance(exc, APIError) and isinstance(code, str) and code in TRANSIENT_STREAM_ERROR_CODES


def grok_retry_options(*, retryable=retryable_model_read):
    return research_retry_options(GROK_MODEL_ATTEMPTS, retryable)


def research_retry_options(attempts, retryable=retryable_model_read):
    return dict(stop=stop_after_attempt(attempts),
                retry=retry_if_exception(retryable),
                wait=wait_exponential_jitter(initial=1, max=8), reraise=True)


def retry_grok_read(model, read, *, retryable=retryable_model_read):
    """Retry one buffered model read without replaying its dependent actions."""
    grok = is_grok_model(model)
    status = CallStatus("model", GROK_MODEL_ATTEMPTS if grok else 1)
    def observed():
        with status.reading():
            return read()
    if not grok:
        return observed()
    return Retrying(**grok_retry_options(retryable=retryable), before_sleep=status.before_sleep)(observed)


def complete_grok_message(model, response):
    if is_responses_model(model):
        return complete_research_message(model, response)
    if not response.response_metadata.get("finish_reason"):
        raise IncompleteModelStream("Model stream ended without a finish reason")
    return response


def streaming_options(model) -> dict:
    """Leave other providers and standalone non-chat callables unchanged."""
    while isinstance(model, RunnableBindingBase):
        model = model.bound
    return {"stream": True} if isinstance(model, ChatOpenAI) else {}


def invoke_with_stream_retry(model, messages, *, compression=False):
    options = streaming_options(model)
    if not is_grok_model(model):
        if observed := observe_runnable_retry(model, messages, options):
            return observed()
        if is_compatible_model(model):
            status = CallStatus("model", RESEARCH_READ_ATTEMPTS)
            guard = compression and is_responses_model(model) and is_deepseek_flash_name(model.model_name)

            def read():
                with status.reading():
                    request = options
                    if guard:
                        config = merge_configs(ensure_config(), {"callbacks": [CompressionLoopGuard()]})
                        request = {**options, "config": config}
                    return complete_research_message(model, model.invoke(messages, **request))
            return Retrying(**research_retry_options(status.maximum), before_sleep=status.before_sleep)(read)
        return retry_grok_read(model, lambda: model.invoke(messages, **options))
    return retry_grok_read(model, lambda: complete_grok_message(model, model.invoke(messages, **options)))


async def ainvoke_with_stream_retry(model, messages, *, before_attempt=None, max_attempts=None):
    """Retry a buffered response before any tools or audit actions are dispatched."""
    if max_attempts is not None:
        if type(max_attempts) is not int or max_attempts < 1:
            raise ValueError("Model request allowance must be a positive integer")
        status = CallStatus("model", max_attempts)
        async def read_bounded():
            if before_attempt is not None:
                before_attempt()
            with status.reading():
                response = await model.ainvoke(messages, **streaming_options(model))
                return complete_grok_message(model, response) if is_grok_model(model) else response

        return await AsyncRetrying(
            **research_retry_options(max_attempts), before_sleep=status.before_sleep,
        )(read_bounded)

    if is_grok_model(model):
        status = CallStatus("model", GROK_MODEL_ATTEMPTS)
        async def read():
            if before_attempt is not None:
                before_attempt()
            with status.reading():
                return complete_grok_message(model, await model.ainvoke(messages, **streaming_options(model)))

        return await AsyncRetrying(**grok_retry_options(), before_sleep=status.before_sleep)(read)

    if before_attempt is None and is_compatible_model(model):
        status = CallStatus("model", RESEARCH_READ_ATTEMPTS)
        async def read_research():
            with status.reading():
                response = await model.ainvoke(messages, **streaming_options(model))
                return complete_research_message(model, response)
        return await AsyncRetrying(
            **research_retry_options(status.maximum),
            sleep=asyncio.sleep, before_sleep=status.before_sleep,
        )(read_research)
    status = CallStatus("model", 2)
    for attempt in range(2):
        if before_attempt is not None:
            before_attempt()
        try:
            with status.reading():
                return await model.ainvoke(messages, **streaming_options(model))
        except (httpx.RemoteProtocolError, httpx.ReadError, httpx.ReadTimeout) as exc:
            if attempt:
                raise
            logging.getLogger(__name__).warning("Buffered model stream interrupted; retrying once")
            status.retry(1, safe_reason(exc))
            await asyncio.sleep(1)
