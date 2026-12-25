"""Use streamed transport for buffered OpenAI-compatible graph node results.

LangChain still returns one complete message, including parsed tool calls.
Passing the option through invoke keeps RunnableRetry around the whole call;
streaming a RunnableRetry directly would bypass that retry boundary.
"""

import asyncio
import logging

import httpx
from langchain_core.runnables.base import RunnableBindingBase
from langchain_openai import ChatOpenAI
from openai import APIConnectionError, APIError, APIStatusError
from tenacity import AsyncRetrying, Retrying, retry_if_exception, stop_after_attempt, wait_exponential_jitter
from deep_research.activity_events import CallStatus, observe_runnable_retry, safe_reason


GROK_MODEL_ATTEMPTS = 4
TRANSIENT_STREAM_ERROR_CODES = {"timeout", "request_timeout", "overloaded", "server_error", "internal_server_error"}


class IncompleteModelStream(ValueError):
    """The provider closed its stream without completing a model response."""


def is_grok_name(name):
    return isinstance(name, str) and name.rsplit("/", 1)[-1].lower().startswith("grok-")


def is_grok_model(model):
    while isinstance(model, RunnableBindingBase):
        model = model.bound
    return is_grok_name(getattr(model, "model_name", None))


def is_responses_model(model):
    while isinstance(model, RunnableBindingBase):
        model = model.bound
    return getattr(model, "use_responses_api", None) is True


def retryable_model_read(exc):
    if isinstance(exc, (APIConnectionError, httpx.NetworkError, httpx.TimeoutException,
                        httpx.RemoteProtocolError, IncompleteModelStream)):
        return True
    # LangChain raises these when an SSE body closes without yielding any chunks.
    if type(exc) is ValueError and str(exc) in {"No generations found in stream.", "No generation chunks were returned"}:
        return True
    code = getattr(exc, "code", None)
    if isinstance(exc, APIStatusError):
        return code != "insufficient_quota" and (exc.status_code in {408, 409, 429} or 500 <= exc.status_code < 600)
    return isinstance(exc, APIError) and isinstance(code, str) and code in TRANSIENT_STREAM_ERROR_CODES


def grok_retry_options(*, retryable=retryable_model_read):
    return dict(stop=stop_after_attempt(GROK_MODEL_ATTEMPTS),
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


def complete_grok_message(response):
    if not response.response_metadata.get("finish_reason"):
        raise IncompleteModelStream("Model stream ended without a finish reason")
    return response


def streaming_options(model) -> dict:
    """Leave other providers and standalone non-chat callables unchanged."""
    while isinstance(model, RunnableBindingBase):
        model = model.bound
    return {"stream": True} if isinstance(model, ChatOpenAI) else {}


def invoke_with_stream_retry(model, messages):
    options = streaming_options(model)
    if not is_grok_model(model):
        if observed := observe_runnable_retry(model, messages, options):
            return observed()
        return retry_grok_read(model, lambda: model.invoke(messages, **options))
    return retry_grok_read(model, lambda: complete_grok_message(model.invoke(messages, **options)))


async def ainvoke_with_stream_retry(model, messages, *, before_attempt=None):
    """Retry a buffered response before any tools or audit actions are dispatched."""
    if is_grok_model(model):
        status = CallStatus("model", GROK_MODEL_ATTEMPTS)
        async def read():
            if before_attempt is not None:
                before_attempt()
            with status.reading():
                return complete_grok_message(await model.ainvoke(messages, **streaming_options(model)))

        return await AsyncRetrying(**grok_retry_options(), before_sleep=status.before_sleep)(read)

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
