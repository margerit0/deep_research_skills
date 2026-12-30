"""Use streamed transport for buffered OpenAI-compatible graph node results.

LangChain still returns one complete message, including parsed tool calls.
Passing the option through invoke keeps RunnableRetry around the whole call;
streaming a RunnableRetry directly would bypass that retry boundary.
"""

import asyncio
import logging
from contextlib import aclosing

import httpx
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage
from langchain_core.runnables.base import RunnableBindingBase
from langchain_core.runnables.config import ensure_config, merge_configs
from langchain_openai import ChatOpenAI
from openai import APIConnectionError, APIError, APIStatusError
from tenacity import AsyncRetrying, Retrying, retry_if_exception, stop_after_attempt, wait_exponential_jitter
from deep_research.activity_events import CallStatus, observe_runnable_retry, safe_reason
from deep_research.workflow_contract import message_text
from deep_research.usage_accounting import request_attempt, observe_usage, usage_enabled


GROK_MODEL_ATTEMPTS = 4
RESEARCH_READ_ATTEMPTS = 4
COMPRESSION_FIRST_TEXT = 300
COMPRESSION_ATTEMPT = 480
COMPRESSION_TOTAL = 720
TRANSIENT_STREAM_ERROR_CODES = {"timeout", "request_timeout", "overloaded", "server_error", "internal_server_error"}


class IncompleteModelStream(ValueError):
    """The provider closed its stream without completing a model response."""


class StoppedModelResponse(ValueError):
    """A complete provider response explicitly stopped without a usable result."""


class RepeatedModelReasoning(IncompleteModelStream):
    """A reasoning summary is repeating before the model emits text."""


class CompressionRepeatedReasoning(RepeatedModelReasoning):
    """The same compression batch has reached its reasoning loop retry limit."""


def is_grok_name(name):
    return isinstance(name, str) and name.rsplit("/", 1)[-1].lower().startswith("grok-")


def is_deepseek_flash_name(name):
    return isinstance(name, str) and name.rsplit("/", 1)[-1].lower() == "deepseek-v4.1-flash-1017"


class ReasoningLoopGuard(BaseCallbackHandler):
    """Observe only pre-text summary deltas, with a separate window per attempt."""

    raise_error = True
    run_inline = True
    WINDOWS = (8192, 16384, 32768, 65536, 131072, 262144)
    CHECK_INTERVAL = 512

    def __init__(self, *, detect_loops=True, on_text=None):
        self.detect_loops = detect_loops
        self.on_text = on_text
        self.tail = ""
        self.pending = []
        self.pending_size = 0
        self.total = 0
        self.has_text = False

    def _started(self):
        self.has_text = True
        self.tail = ""
        self.pending.clear()
        if self.on_text:
            self.on_text()

    def on_llm_new_token(self, token, *, chunk=None, **kwargs):
        if self.has_text or chunk is None:
            return
        self.observe_content(chunk.message.content)

    def observe_content(self, blocks):
        if self.has_text:
            return
        if isinstance(blocks, str) and blocks.strip():
            self._started()
        if not isinstance(blocks, list):
            return
        for block in blocks:
            if not isinstance(block, dict):
                continue
            if block.get("type") in {"text", "text_delta", "output_text"} and (block.get("text") or "").strip():
                self._started()
                return
            if self.detect_loops and block.get("type") == "reasoning":
                for part in block.get("summary") or []:
                    if isinstance(part, dict) and isinstance(part.get("text"), str):
                        self._observe(part["text"])

    def _observe(self, text):
        # Batch small deltas, and never skip an entire window in a large delta.
        offset = 0
        while offset < len(text):
            size = min(len(text) - offset, self.CHECK_INTERVAL - self.pending_size)
            self.pending.append(text[offset:offset + size])
            self.pending_size += size
            offset += size
            if self.pending_size < self.CHECK_INTERVAL:
                return
            self.total += self.pending_size
            self.tail = (self.tail + "".join(self.pending))[-self.WINDOWS[-1]:]
            self.pending.clear()
            self.pending_size = 0
            for width in self.WINDOWS:
                if width > len(self.tail):
                    break
                if self.total % (width // 16):
                    continue
                window = self.tail[-width:]
                limit = width // 4
                period = window.find(window[:limit], 1, 2 * limit)
                if period > 0 and window[period:] == window[:-period]:
                    raise RepeatedModelReasoning("Repeated reasoning before text")


# Existing compression replay tools use the original name.
CompressionLoopGuard = ReasoningLoopGuard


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


def complete_research_message(model, response, *, tool_decision=False):
    if not is_compatible_model(model):
        return response
    metadata = response.response_metadata
    if metadata.get("finish_reason") in {"length", "content_filter"} or (
        metadata.get("status") == "incomplete" and
        (metadata.get("incomplete_details") or {}).get("reason") in {"max_output_tokens", "content_filter"}
    ):
        raise StoppedModelResponse("Research response stopped by an output constraint")
    complete = (metadata.get("status") == "completed" if is_responses_model(model)
                else metadata.get("finish_reason") in {"stop", "tool_calls", "function_call"})
    if metadata.get("status") in {"failed", "cancelled"} or response.additional_kwargs.get("refusal"):
        raise StoppedModelResponse("Research response was refused or cancelled")
    if not complete or (response.invalid_tool_calls and not tool_decision):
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


def tool_correction_failure(exc):
    """Only known read failures can end a correction with retained actions."""
    from deep_research.structured_output_fallback import StructuredOutputStreamError
    from deep_research.usage_accounting import UsageBudgetExceeded
    if isinstance(exc, UsageBudgetExceeded):
        return exc.reason in {"model_request_budget_exhausted", "correction_already_sent"}
    return (isinstance(exc, (StoppedModelResponse, StructuredOutputStreamError, APIError))
            or retryable_model_read(exc))


def grok_retry_options(*, retryable=retryable_model_read):
    return research_retry_options(GROK_MODEL_ATTEMPTS, retryable)


def research_retry_options(attempts, retryable=retryable_model_read):
    return dict(stop=stop_after_attempt(attempts),
                retry=retry_if_exception(retryable),
                wait=wait_exponential_jitter(initial=1, max=8), reraise=True)


def retry_grok_read(model, read, *, retryable=retryable_model_read, messages=None):
    """Retry one buffered model read without replaying its dependent actions."""
    grok = is_grok_model(model)
    status = CallStatus("model", GROK_MODEL_ATTEMPTS if grok else 1)
    def observed():
        with status.reading(), request_attempt(model, messages) as usage:
            result = read()
            usage.observe(result)
            return result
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


def single_request_model(model, *, application_retries=True):
    """Disable SDK retries while preserving endpoint, pools and model bindings."""
    if not application_retries:
        from langchain_core.runnables.retry import RunnableRetry
        if isinstance(model, RunnableRetry):
            return single_request_model(model.bound, application_retries=False)
    if isinstance(model, RunnableBindingBase):
        return model.model_copy(update={"bound": single_request_model(model.bound, application_retries=application_retries)})
    changes = {}
    for attribute, client_attribute in (("root_client", "client"), ("root_async_client", "async_client")):
        root = getattr(model, attribute, None)
        maximum = getattr(root, "max_retries", 0)
        if root is not None and type(maximum) is int and maximum > 0 and hasattr(root, "with_options"):
            client = root.with_options(max_retries=0)
            changes[attribute] = client
            changes[client_attribute] = client.chat.completions
    if changes:
        changes["max_retries"] = 0
        return model.model_copy(update=changes)
    return model


def tool_read_attempts(model):
    """Keep non-compatible providers' original application retry allowance."""
    from langchain_core.runnables.retry import RunnableRetry
    while isinstance(model, RunnableBindingBase):
        if isinstance(model, RunnableRetry):
            return min(RESEARCH_READ_ATTEMPTS, model.max_attempt_number)
        model = model.bound
    return RESEARCH_READ_ATTEMPTS if is_compatible_model(model) else 1


def can_limit_tool_correction(model):
    """Do not buy a correction through an SDK whose retries cannot be fenced."""
    while isinstance(model, RunnableBindingBase):
        model = model.bound
    if is_compatible_model(model):
        return True
    retries = getattr(model, "max_retries", 0)
    return type(retries) is int and retries == 0


def invoke_measured(model, messages, **options):
    model = single_request_model(model)
    with request_attempt(model, messages) as usage:
        if hasattr(model, "with_config") and usage.id is not None:
            from deep_research.usage_accounting import UsageStreamObserver
            options = {**options, "config": merge_configs(options.get("config") or ensure_config(),
                                                          {"callbacks": [UsageStreamObserver(usage)]})}
        result = model.invoke(messages, **options)
        usage.observe(result)
        return result


async def ainvoke_measured(model, messages, **options):
    model = single_request_model(model)
    with request_attempt(model, messages) as usage:
        if hasattr(model, "with_config") and usage.id is not None:
            from deep_research.usage_accounting import UsageStreamObserver
            options = {**options, "config": merge_configs(options.get("config") or ensure_config(),
                                                          {"callbacks": [UsageStreamObserver(usage)]})}
        result = await model.ainvoke(messages, **options)
        usage.observe(result)
        return result


def invoke_with_stream_retry(model, messages, *, compression=False):
    from deep_research.usage_accounting import _tool_decision, _mode
    decision = _tool_decision.get()
    if decision is not None:
        original_allowance = tool_read_attempts(model)
        model = single_request_model(model, application_retries=False)
        maximum = 1 if _mode.get() == "correction" else min(decision.remaining, original_allowance)
        if maximum < 1:
            from deep_research.usage_accounting import UsageBudgetExceeded
            raise UsageBudgetExceeded("model_request_budget_exhausted")
        status = CallStatus("model", maximum)
        def read_decision():
            decision.before_attempt()
            with status.reading():
                return complete_research_message(model, invoke_measured(model, messages, **streaming_options(model)), tool_decision=True)
        return Retrying(**research_retry_options(maximum), before_sleep=status.before_sleep)(read_decision)
    from langchain_core.runnables.retry import RunnableRetry
    if isinstance(model, RunnableRetry) and usage_enabled():
        status = CallStatus("model", model.max_attempt_number)
        def read_wrapped():
            with status.reading():
                return invoke_measured(model.bound, messages, **streaming_options(model.bound))
        return Retrying(**research_retry_options(model.max_attempt_number,
            retryable=lambda exc: isinstance(exc, model.retry_exception_types)),
            before_sleep=status.before_sleep)(read_wrapped)
    model = single_request_model(model)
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
                        config = merge_configs(ensure_config(), {"callbacks": [ReasoningLoopGuard()]})
                        request = {**options, "config": config}
                    response = complete_research_message(model, invoke_measured(model, messages, **request))
                    if compression and not message_text(response.content):
                        raise IncompleteModelStream("Missing compression text")
                    return response
            return Retrying(**research_retry_options(status.maximum), before_sleep=status.before_sleep)(read)
        return retry_grok_read(model, lambda: invoke_measured(model, messages, **options), messages=messages)
    return retry_grok_read(model, lambda: complete_grok_message(model, invoke_measured(model, messages, **options)), messages=messages)


async def ainvoke_compression(model, messages):
    """Time the actual streamed request, including quiet or heartbeat-only streams."""
    status = CallStatus("model", RESEARCH_READ_ATTEMPTS)
    model = single_request_model(model)
    detect = is_responses_model(model) and is_deepseek_flash_name(model.model_name)
    loop = asyncio.get_running_loop()
    loops = 0

    def retryable(exc):
        nonlocal loops
        if isinstance(exc, RepeatedModelReasoning):
            loops += 1
            return loops < 2
        return retryable_model_read(exc)

    async def read():
        with status.reading(), request_attempt(model, messages):
            start = loop.time()
            end = start + COMPRESSION_ATTEMPT
            async with asyncio.timeout_at(min(end, start + COMPRESSION_FIRST_TEXT)) as timer:
                guard = ReasoningLoopGuard(detect_loops=detect, on_text=lambda: timer.reschedule(end))
                parts, metadata = [], {}
                async with aclosing(model.astream(messages)) as stream:
                    async for chunk in stream:
                        observe_usage(chunk)
                        guard.observe_content(chunk.content)
                        metadata.update(chunk.response_metadata)
                        if chunk.invalid_tool_calls or chunk.tool_call_chunks:
                            raise IncompleteModelStream("Unexpected compression tool call")
                        if chunk.text:
                            parts.append(chunk.text)
                response = AIMessage(content="".join(parts), response_metadata=metadata)
                complete_research_message(model, response)
                if not message_text(response.content):
                    raise IncompleteModelStream("Missing compression text")
                return response

    try:
        return await AsyncRetrying(
            **research_retry_options(status.maximum, retryable=retryable), before_sleep=status.before_sleep,
        )(read)
    except RepeatedModelReasoning as exc:
        if loops >= 2:
            raise CompressionRepeatedReasoning("Compression batch repeated twice before text") from exc
        raise


async def ainvoke_with_stream_retry(model, messages, *, before_attempt=None, max_attempts=None, operation=None):
    """Retry a buffered response before any tools or audit actions are dispatched."""
    from deep_research.usage_accounting import _tool_decision, _mode
    decision = _tool_decision.get()
    if decision is not None:
        original_allowance = tool_read_attempts(model)
        model = single_request_model(model, application_retries=False)
        maximum = 1 if _mode.get() == "correction" else min(decision.remaining, original_allowance)
        if maximum < 1:
            from deep_research.usage_accounting import UsageBudgetExceeded
            raise UsageBudgetExceeded("model_request_budget_exhausted")
        status = CallStatus("model", maximum)
        async def read_decision():
            decision.before_attempt()
            with status.reading():
                return complete_research_message(model, await ainvoke_measured(model, messages, **streaming_options(model)), tool_decision=True)
        return await AsyncRetrying(**research_retry_options(maximum), before_sleep=status.before_sleep)(read_decision)
    from langchain_core.runnables.retry import RunnableRetry
    if isinstance(model, RunnableRetry) and usage_enabled():
        max_attempts = min(max_attempts, model.max_attempt_number) if max_attempts is not None else model.max_attempt_number
        model = model.bound
    model = single_request_model(model)
    if max_attempts is not None:
        if type(max_attempts) is not int or max_attempts < 1:
            raise ValueError("Model request allowance must be a positive integer")
        status = CallStatus("model", max_attempts, operation)
        async def read_bounded():
            if before_attempt is not None:
                before_attempt()
            with status.reading():
                response = await ainvoke_measured(model, messages, **streaming_options(model))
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
                return complete_grok_message(model, await ainvoke_measured(model, messages, **streaming_options(model)))

        return await AsyncRetrying(**grok_retry_options(), before_sleep=status.before_sleep)(read)

    if before_attempt is None and is_compatible_model(model):
        status = CallStatus("model", RESEARCH_READ_ATTEMPTS)
        async def read_research():
            with status.reading():
                response = await ainvoke_measured(model, messages, **streaming_options(model))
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
                return await ainvoke_measured(model, messages, **streaming_options(model))
        except (httpx.RemoteProtocolError, httpx.ReadError, httpx.ReadTimeout) as exc:
            if attempt:
                raise
            logging.getLogger(__name__).warning("Buffered model stream interrupted; retrying once")
            status.retry(1, safe_reason(exc))
            await asyncio.sleep(1)
