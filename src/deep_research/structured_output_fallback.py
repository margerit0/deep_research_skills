"""面向 OpenAI 兼容端点的结构化输出 (structured output) 回退共享辅助工具。"""

import json
import os
import time
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Sequence, TypeVar, cast

import json_repair
from httpx import URL
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import BaseMessage, HumanMessage
from langchain_core.runnables.base import RunnableBindingBase
from langchain_openai import ChatOpenAI
from langsmith import trace
from openai import APIError, APIStatusError, OpenAI
from pydantic import BaseModel, ValidationError

from deep_research.call_retries import MAX_ATTEMPTS, RETRY_DELAYS, transient_read
from deep_research.review_diagnostics import safe_provider_error
from deep_research.usage_accounting import request_attempt, request_mode, observe_usage
from deep_research.usage_accounting import install_sdk_dispatch_hooks, require_dispatch_metering
from deep_research.model_transport import (
    TRANSIENT_STREAM_ERROR_CODES, IncompleteModelStream, complete_grok_message, invoke_with_stream_retry,
    is_grok_model, is_responses_model, retry_grok_read, retryable_model_read,
)


StructuredResponseT = TypeVar("StructuredResponseT", bound=BaseModel)


def _bound_model_options(model):
    options = {}
    while isinstance(model, RunnableBindingBase):
        options = {**model.kwargs, **options}
        model = model.bound
    return model, options


def structured_output_strategy(model: Any, strategy: str | None = None) -> str:
    """Opt in per model; existing models keep the native-first path.

    An isolated GLM client can set metadata={"structured_output_strategy":
    "json_object"}. Explicit arguments take precedence over model metadata.
    """
    base, _ = _bound_model_options(model)
    metadata = getattr(base, "metadata", None)
    if strategy is None:
        strategy = metadata.get("structured_output_strategy", "native") if isinstance(metadata, dict) else "native"
    if strategy not in {"native", "json_object"}:
        raise ValueError("Unknown structured output strategy")
    return strategy


class StructuredOutputStreamError(ValueError):
    """Incomplete JSON streams never become schema-valid results."""

    def __init__(self, reason, *, finish_reason=None, done=False, provider_error=None):
        self.diagnostics = {
            "reason": reason,
            "finish_reason": finish_reason if isinstance(finish_reason, str) and finish_reason in {"stop", "length", "content_filter", "tool_calls"} else "unknown",
            "done_marker": done,
            "schema_valid": False,
        }
        if provider_error is not None:
            self.diagnostics["provider_error"] = safe_provider_error(provider_error)
        super().__init__("Structured JSON stream was incomplete or invalid")


def _retryable_json_read(exc):
    if not isinstance(exc, StructuredOutputStreamError):
        return retryable_model_read(exc)
    detail = exc.diagnostics
    return (detail["reason"] == "incomplete_response" and detail["finish_reason"] in {"unknown", "stop"}
            or detail.get("provider_error", {}).get("code") in TRANSIENT_STREAM_ERROR_CODES)


def _grok_read_failed(exc):
    return retryable_model_read(exc) or isinstance(exc, APIStatusError) and exc.status_code != 400


_proposal_json_models: ContextVar[set | None] = ContextVar("proposal_json_models", default=None)


@contextmanager
def proposal_output_formats():
    """Share only format hints across the sequential to_thread reads of one proposal."""
    token = _proposal_json_models.set(set())
    try:
        yield
    finally:
        _proposal_json_models.reset(token)


class _DecisionBudget:
    """One counter across native output, fallback transports and corrections."""

    def __init__(self, maximum=MAX_ATTEMPTS):
        self.attempts = 0
        self.maximum = maximum
        models = _proposal_json_models.get()
        self.grok_json_models = models if models is not None else set()
        from deep_research.activity_events import CallStatus
        self.status = CallStatus("model", maximum)
        self.model, self.prompt, self.mode = None, None, "native"

    def read(self, request, *, mode=None):
        while self.attempts < self.maximum:
            self.attempts += 1
            try:
                with self.status.reading(), request_mode(mode or self.mode), request_attempt(self.model, self.prompt) as usage:
                    result = request()
                    usage.observe(result)
                    return result
            except Exception as exc:
                if self.attempts == self.maximum or not (
                    _retryable_json_read(exc) or transient_read(exc)
                ):
                    raise
                from deep_research.activity_events import safe_reason
                self.status.retry(RETRY_DELAYS[self.attempts - 1], safe_reason(exc))
            time.sleep(RETRY_DELAYS[self.attempts - 1])
        raise RuntimeError("Structured request budget exhausted")


def _allow_compatibility_fallback(exc, budget):
    if budget.attempts >= budget.maximum:
        return False
    if isinstance(exc, APIStatusError):
        return exc.status_code == 400 and exc.code != "insufficient_quota"
    return not isinstance(exc, (
        APIError, ValidationError, OutputParserException, StructuredOutputStreamError,
        json.JSONDecodeError,
    ))


_SCOPING_CORRECTION_RULES = {
    "Close proposal": ("action", "lookup 必须包含新查询或正文请求；必须收束时改为 ready 或 needs_input"),
    "Search not permitted": ("queries", "遵守指定页面限制及累计四个查询上限；无需搜索时返回空数组"),
    "Repeated query": ("queries", "只使用尚未执行的新查询，不重复已成功的搜索"),
    "Comparison needs context": ("action", "比较对象尚未明确，改用 lookup，结合另一对象或领域生成新的公开关键词，不重复孤立名称查询；已有充分依据时直接 ready 并提供对象和来源"),
    "Missing comparison objects": ("objects", "分别列出比较双方，保留有来源的对象，无法核实的对象使用 needs_input、missing、selected=null 和空 candidates，不得虚构候选"),
    "Missing independent questions": ("questions", "在本次原决策中列出可独立选择的问题，保留原始需求、适用对象与限定；不能可靠拆分时保留完整问题并说明可编辑范围"),
    "Invalid question requirement": ("questions.user_requirement", "逐字引用原始需求中对应的短语，并填写其有效 requirement_index，不得引用模型补充内容"),
    "Invalid question objects": ("questions.object_ids", "只引用本提案已经选择的候选 ID；必要条件只绑定明确适用的对象"),
    "Missing question objects": ("questions.object_ids", "命名对象的问题须给出明确适用的已选择候选 ID，不可从展示分组猜测对象"),
    "Question selection limit": ("questions", "提案和自填项分别最多 32 项，保留完整原意，不得静默截断"),
    "Unsafe query": ("queries", "查询须为不超过 120 字符的公开关键词，不含私密信息、链接或地址"),
    "Invalid read request": ("read_ids", "只引用材料中存在且尚未读取的来源 ID，累计正文请求不得超过两份"),
    "Unexpected tool request": ("queries/read_ids", "ready 和 needs_input 的 queries 与 read_ids 必须为空数组"),
    "Switch ignored": ("objects.selected", "按操作中的 selection.objects 更新选中的候选"),
    "Unsupported candidate": ("objects.candidates", "候选名称须得到对应来源材料支持，删除无依据候选或继续有界预研"),
    "Unknown source": ("objects.candidates.source_ids", "只引用当前材料中列出的来源 ID，删除不存在的来源引用"),
    "Unknown recommended candidate": ("objects.selected", "selected 必须是该对象 candidates 中存在的候选 ID"),
    "Candidate links must come from the source table": ("objects.candidates", "名称及简介不含 URL，通过 source_ids 引用来源表"),
    "Unresolved object": ("objects", "missing 对象的 selected 必须为 null，action 必须为 needs_input"),
    "No directions": ("directions", "ready 必须提供至少一个具体研究方向"),
    "Excluded direction": ("directions/excluded", "研究方向不能同时列在 excluded 中，删除冲突的方向"),
    "Duplicate scope values": ("JSON", "对象槽位、候选 ID、方向 ID、方向标题及查询等各自不得重复（忽略大小写）"),
}


def _schema_error_field(document, loc):
    """Resolve only schema-owned names and array positions, never arbitrary keys."""
    def expand(node):
        if "$ref" in node:
            node = document["$defs"][node["$ref"].rsplit("/", 1)[-1]]
        if "anyOf" in node or "oneOf" in node:
            return [part for branch in node.get("anyOf", node.get("oneOf", [])) for part in expand(branch)]
        return [node]

    nodes, path = expand(document), []
    for part in loc:
        if isinstance(part, str):
            found = [node["properties"][part] for node in nodes if part in node.get("properties", {})]
        elif type(part) is int and part >= 0:
            found = [node["items"] for node in nodes if isinstance(node.get("items"), dict)]
        else:
            found = []
        if not found:
            break
        path.append(str(part))
        nodes = [branch for node in found for branch in expand(node)]
    return ".".join(path) or "JSON", nodes[0]


def _validation_rule(item, node):
    code = item["type"]
    rules = {
        "missing": "缺少必填字段",
        "json_invalid": "JSON 格式无效：返回完整 JSON 对象，检查引号、逗号及括号",
        "extra_forbidden": "包含未声明的字段：删除 schema 未声明的属性",
        "empty_scope_text": "当前操作对应的文本不能为空",
        "string_type": "请核对字段类型：必须为字符串",
        "bool_type": "请核对字段类型：必须为 JSON 布尔值 true 或 false",
        "bool_parsing": "请核对字段类型：使用 JSON 布尔值 true 或 false",
        "list_type": "请核对字段类型：必须为 JSON 数组",
        "dict_type": "请核对字段类型：必须为 JSON 对象",
        "model_type": "请核对字段类型：必须为符合 schema 的 JSON 对象",
        "int_type": "请核对字段类型：必须为整数",
        "int_parsing": "请核对字段类型：必须为整数",
        "float_type": "请核对字段类型：必须为数值",
    }
    for error_type, constraint, wording in (
        ("string_too_long", "maxLength", "文本不得超过 {limit} 字符，请压缩概括，避免复制整段网页"),
        ("string_too_short", "minLength", "文本至少需要 {limit} 字符"),
        ("too_long", "maxItems", "数组最多包含 {limit} 项，请删减"),
        ("too_short", "minItems", "数组至少包含 {limit} 项"),
    ):
        if code == error_type and constraint in node:
            return wording.format(limit=node[constraint])
    if code == "literal_error" and "enum" in node:
        return "取值必须为以下之一：" + json.dumps(node["enum"], ensure_ascii=False)
    if code == "literal_error" and "const" in node:
        return "取值必须为：" + json.dumps(node["const"], ensure_ascii=False)
    if code == "string_pattern_mismatch" and "pattern" in node:
        return "字符串必须符合格式：" + node["pattern"]
    return rules.get(code, "请核对字段类型及取值约束")


def _correction_feedback(schema, error):
    """Give actionable diagnostics without echoing untrusted output or messages."""
    seen = set()
    while isinstance(error, OutputParserException) and id(error) not in seen:
        seen.add(id(error))
        cause = error.__cause__ or error.__context__
        if cause is None:
            break
        error = cause
    issues = []
    if isinstance(error, ValidationError):
        document = schema.model_json_schema()
        for item in error.errors(include_input=False, include_url=False)[:64]:
            field, node = _schema_error_field(document, item["loc"])
            reason = item.get("ctx", {}).get("error")
            business = _SCOPING_CORRECTION_RULES.get(str(reason)) if type(reason) is ValueError else None
            if item["type"] == "value_error" and business:
                field, rule = business
                issues.append(f"{field}：{rule} [value_error]")
            else:
                rule = _validation_rule(item, node)
                # Custom validator codes are untrusted unless explicitly known.
                code = item["type"] if rule != "请核对字段类型及取值约束" else "validation"
                issues.append(f"{field}：{rule} [{code}]")
    elif isinstance(error, json.JSONDecodeError):
        issues.append(f"JSON：格式无效（第 {error.lineno} 行，第 {error.colno} 列）；检查引号、逗号及括号 [json_invalid]")
    detail = "\n".join(dict.fromkeys(issues)) or "JSON：无法解析结构化结果，请返回完整 JSON 对象并核对必填字段"
    return f"上次结果未通过校验，具体报错与修正要求：\n{detail}\n请依据原始要求和已有材料更正上述问题，重新生成完整且符合结构的结果。"


def invoke_with_validated_output(model, schema: type[StructuredResponseT], prompt: str,
                                 **options) -> StructuredResponseT:
    """Opt into two feedback rounds within one transport budget per decision."""
    budget = _DecisionBudget()
    budget.model = model
    initial = prompt + (
        "\n\n输出必须严格使用下列 JSON Schema 的字段、嵌套结构与取值。"
        "返回完整 JSON 对象，所有必填字段都须存在；没有内容的数组返回 []。"
        "仅返回 JSON，不添加未声明的字段。\n"
    ) + json.dumps(schema.model_json_schema(), ensure_ascii=False)
    feedback = []
    current = initial
    for correction in range(3):
        budget.prompt, budget.mode = current, "correction" if correction else "native"
        try:
            result = invoke_with_structured_output_fallback(
                model, schema, current, _budget=budget, **options
            )
            return schema.model_validate(result)
        except (ValidationError, OutputParserException, json.JSONDecodeError) as exc:
            if correction == 2 or budget.attempts >= MAX_ATTEMPTS:
                raise ValueError("Structured response failed validation") from None
            budget.status.retry(reason="validation")
            feedback.append(_correction_feedback(schema, exc))
            current = initial + "\n\n" + "\n\n".join(feedback)
    raise AssertionError("Unreachable: validation exhausted")


def _read_json_stream(response, *, assistant_text=False):
    """Buffer SSE content only, require the terminal event, and reject errors.

    Read raw SDK lines because its parsed Stream API hides [DONE]. This also
    handles choices=null without taking a separate LangChain invoke path.
    """
    parts, data = [], []
    finish, done, choices_seen, event = None, False, False, ""
    last, usage = {}, None

    def consume():
        nonlocal finish, done, choices_seen, last, usage
        text = "\n".join(data)
        if event == "error":
            try:
                payload = json.loads(text)
            except ValueError:
                payload = {}
            raise StructuredOutputStreamError("provider_error", finish_reason=finish,
                provider_error=payload.get("error", payload) if isinstance(payload, dict) else {})
        if text.strip() == "[DONE]":
            done = True
            return
        if not text:
            return
        try:
            payload = json.loads(text)
        except ValueError:
            raise StructuredOutputStreamError("invalid_event", finish_reason=finish) from None
        if not isinstance(payload, dict):
            raise StructuredOutputStreamError("invalid_event", finish_reason=finish)
        if "error" in payload:
            raise StructuredOutputStreamError("provider_error", finish_reason=finish, provider_error=payload["error"])
        last = payload
        if payload.get("usage") is not None:
            usage = payload["usage"]
            observe_usage(payload)
        choices = payload.get("choices")
        if choices is not None and not isinstance(choices, list):
            raise StructuredOutputStreamError("invalid_choices", finish_reason=finish)
        if assistant_text and (choices is None or len(choices) > 1):
            raise StructuredOutputStreamError("invalid_choices", finish_reason=finish)
        for choice in choices or []:
            if not isinstance(choice, dict) or choice.get("index", 0) != 0:
                raise StructuredOutputStreamError("invalid_choices", finish_reason=finish)
            choices_seen = True
            delta = choice.get("delta")
            if not assistant_text:
                delta = delta or {}
            if not isinstance(delta, dict) or delta.get("tool_calls"):
                raise StructuredOutputStreamError("invalid_delta", finish_reason=finish)
            if assistant_text and (
                finish is not None or delta.get("role") not in (None, "assistant")
                or delta.get("refusal") or delta.get("function_call") or "message" in choice
            ):
                raise StructuredOutputStreamError("invalid_delta", finish_reason=finish)
            content = delta.get("content")
            if content is not None:
                if not isinstance(content, str) or finish is not None:
                    raise StructuredOutputStreamError("invalid_delta", finish_reason=finish)
                parts.append(content)
            if choice.get("finish_reason") is not None:
                finish = choice["finish_reason"]

    for line in response.iter_lines():
        if not line:
            consume()
            data, event = [], ""
            if done:
                break
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].removeprefix(" "))
    if data and not done:
        consume()
    if assistant_text and finish in (None, "stop") and (
        not done or finish is None or not any(part.strip() for part in parts)
    ):
        raise IncompleteModelStream("Incomplete structured assistant text")
    if not done or (choices_seen and finish != "stop"):
        raise StructuredOutputStreamError("incomplete_response", finish_reason=finish, done=done)
    return {
        "model": last.get("model"), "object": "chat.completion", "usage": usage,
        "choices": [{"message": {"content": "".join(parts)}, "finish_reason": finish}]
        if choices_seen else last.get("choices"),
    }


def _read_grok_decision(base, bound, schema, prompt, budget):
    """Validate the original text before any chat-message conversion can lose it."""
    # Use the same strict schema conversion as the SDK's native streaming parser.
    from openai.lib._parsing import type_to_response_format_param

    params = {**base._default_params, **bound}
    if params.get("tools") or params.get("n", 1) != 1:
        raise ValueError("Structured text requires one response without tools")
    params.update(messages=[{"role": "user", "content": prompt}], stream=True)
    params.setdefault("stream_options", {"include_usage": True})
    client = base.root_client.with_options(max_retries=0)
    install_sdk_dispatch_hooks(client)
    native_format = type_to_response_format_param(schema)
    key = (base.model_name, base.root_client)

    def read():
        require_dispatch_metering()
        fmt = {"type": "json_object"} if key in budget.grok_json_models else native_format
        if base.rate_limiter is not None:
            base.rate_limiter.acquire(blocking=True)
        with trace("Grok Scoping", run_type="llm", inputs={"messages": params["messages"]},
                   metadata={"ls_model_name": base.model_name, "response_format": fmt["type"]},
                   exceptions_to_handle=(Exception,)) as run:
            try:
                with client.chat.completions.with_streaming_response.create(
                    **{**params, "response_format": fmt},
                ) as response:
                    result = _read_json_stream(response, assistant_text=True)
                value = schema.model_validate_json(result["choices"][0]["message"]["content"])
            except Exception as exc:
                if isinstance(exc, APIStatusError) and exc.status_code == 504:
                    budget.grok_json_models.add(key)
                # Do not attach HTML error pages or invalid model output to the trace.
                detail = type(exc).__name__
                if isinstance(exc, APIStatusError):
                    detail += f" HTTP {exc.status_code}"
                elif isinstance(exc, StructuredOutputStreamError):
                    detail += f" {exc.diagnostics['reason']}"
                run.end(error=detail)
                raise
            run.end(outputs=result)
            return value

    return budget.read(read)


def model_connection(model, base_url=None, api_key=None):
    """Respect the selected model's transport, including role-specific gateways."""
    model, _ = _bound_model_options(model)
    if base_url is None:
        value = getattr(model, "openai_api_base", None)
        if not value:
            client_url = getattr(getattr(model, "root_client", None), "base_url", None)
            if isinstance(client_url, (str, URL)):
                value = str(client_url)
        base_url = value if isinstance(value, str) and value else os.getenv("LLM_BASE_URL")
    if api_key is None:
        value = getattr(model, "openai_api_key", None)
        if hasattr(value, "get_secret_value"):
            value = value.get_secret_value()
        api_key = value if isinstance(value, str) and value else os.getenv("LLM_API_KEY")
    return base_url, api_key


def extract_message_text(message: BaseMessage) -> str:
    """将模型消息规范化为纯文本，以便进行 JSON 解析。"""
    content = message.content
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        chunks: list[str] = []
        for item in content:
            if isinstance(item, str):
                chunks.append(item)
            elif isinstance(item, dict) and item.get("type") == "text":
                chunks.append(str(item.get("text", "")))
        return "\n".join(chunk for chunk in chunks if chunk)
    return str(content)


def extract_json_object(text: str) -> str:
    """从文本响应中提取第一个可解码的 JSON 对象。

    首先尝试使用严格的 ``json.JSONDecoder`` 扫描。如果失败（常见原因：
    LLM 在字符串值内输出了未转义的 ``"``），则回退到 ``json_repair``
    来恢复出一个有效对象。
    """
    decoder = json.JSONDecoder()
    for start, char in enumerate(text):
        if char != "{":
            continue
        try:
            parsed_object, _ = decoder.raw_decode(text[start:])
        except json.JSONDecodeError:
            continue
        if isinstance(parsed_object, dict):
            return json.dumps(parsed_object, ensure_ascii=False)

    repaired = json_repair.loads(text)
    if isinstance(repaired, dict) and repaired:
        return json.dumps(repaired, ensure_ascii=False)
    raise ValueError(f"No JSON object found in model response: {text!r}")


def get_model_name(model: Any, model_name: str | None = None) -> str:
    """返回已配置的模型名称，用于针对特定提供商 (provider) 的回退逻辑。"""
    if model_name:
        return model_name
    model, _ = _bound_model_options(model)
    resolved_model_name = getattr(model, "model_name", None)
    if resolved_model_name:
        return str(resolved_model_name)
    return ""


def should_disable_thinking_for_json_fallback(
    model: Any,
    *,
    base_url: str | None = None,
    model_name: str | None = None,
) -> bool:
    """检测在 JSON 回退时需要禁用思考模式 (thinking) 的 Qwen 兼容端点。"""
    resolved_base_url = os.getenv("LLM_BASE_URL") if base_url is None else base_url
    return bool(resolved_base_url) and "qwen" in get_model_name(
        model, model_name
    ).lower()


def get_json_fallback_model(
    model: Any,
    *,
    base_url: str | None = None,
    model_name: str | None = None,
) -> Any:
    """返回针对 OpenAI 兼容 Qwen 端点调优的纯文本回退模型。"""
    if should_disable_thinking_for_json_fallback(
        model,
        base_url=base_url,
        model_name=model_name,
    ):
        return model.bind(extra_body={"enable_thinking": False})
    return model


def should_retry_invalid_qwen_payload(
    response_dict: dict[str, Any],
    *,
    model: Any,
    base_url: str | None = None,
    model_name: str | None = None,
) -> bool:
    """返回无效负载 (payload) 是否值得进行一次针对特定提供商的重试。"""
    if not should_disable_thinking_for_json_fallback(
        model,
        base_url=base_url,
        model_name=model_name,
    ):
        return False

    choices = response_dict.get("choices")
    usage = response_dict.get("usage")
    total_tokens = None
    if isinstance(usage, dict):
        total_tokens = usage.get("total_tokens")

    return choices is None or (
        isinstance(choices, list) and not choices and total_tokens in (None, 0)
    )


def summarize_invalid_payload(
    response_dict: dict[str, Any],
    *,
    model: Any,
    base_url: str | None = None,
    model_name: str | None = None,
) -> str:
    """为无效的提供商负载构建一份精简且信息量高的摘要。"""
    choices = response_dict.get("choices")
    choices_len = len(choices) if isinstance(choices, list) else "n/a"
    usage = response_dict.get("usage")
    resolved_model = response_dict.get("model") or get_model_name(model, model_name)
    return ", ".join(
        [
            f"model={resolved_model}",
            f"object={response_dict.get('object')!r}",
            f"choices_type={type(choices).__name__}",
            f"choices_len={choices_len}",
            f"usage={usage!r}",
            f"keys={sorted(response_dict.keys())!r}",
            f"base_url={base_url!r}",
        ]
    )


def build_json_fallback_prompt(
    schema: type[StructuredResponseT],
    prompt: str,
    *,
    disable_thinking: bool,
) -> str:
    """为不支持结构化输出的提供商构建仅返回 JSON 的回退提示词 (prompt)。"""
    no_think_prefix = "/no_think\n" if disable_thinking else ""
    return (
        f"{no_think_prefix}{prompt}\n\n"
        "Return ONE JSON object that conforms to the schema below.\n"
        "IMPORTANT:\n"
        " - Return an INSTANCE with concrete values for the task, NOT the schema itself.\n"
        '   (Do not return things like {"type": "object", "properties": {...}}.)\n'
        " - No markdown fences, no commentary, only the JSON object.\n"
        ' - Inside any string field, escape inner double-quotes as \\" '
        "(never emit a bare \" that would break the JSON).\n"
        f"Schema (reference only):\n{json.dumps(schema.model_json_schema(), ensure_ascii=False)}"
    )


def invoke_with_responses_json_fallback(model, schema, prompt, *, _budget=None):
    """Keep JSON compatibility reads on the selected Responses client."""
    fallback = model.bind(response_format={"type": "json_object"})
    messages = [HumanMessage(content=build_json_fallback_prompt(
        schema, prompt, disable_thinking=False,
    ))]
    if _budget is not None:
        _budget.model, _budget.prompt = fallback, messages
    def read():
        response = fallback.invoke(messages)
        observe_usage(response)
        return response
    with request_mode("fallback"):
        response = _budget.read(read, mode="fallback") if _budget else retry_grok_read(fallback, read, messages=messages)
    return schema.model_validate_json(extract_message_text(response))


def invoke_with_raw_http_json_fallback(
    model: Any,
    schema: type[StructuredResponseT],
    prompt: str,
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    model_name: str | None = None,
    stream: bool | None = None,
    _budget: _DecisionBudget | None = None,
) -> StructuredResponseT:
    """调用 OpenAI 兼容的 chat completions 端点并解析纯 JSON 文本。"""
    if is_responses_model(model):
        return invoke_with_responses_json_fallback(model, schema, prompt, _budget=_budget)
    resolved_base_url, api_key = model_connection(model, base_url, api_key)
    if not resolved_base_url:
        raise ValueError("LLM_BASE_URL must be set for raw HTTP fallback.")

    disable_thinking = should_disable_thinking_for_json_fallback(
        model,
        base_url=resolved_base_url,
        model_name=model_name,
    )
    fallback_model_name = get_model_name(model, model_name)
    request_messages = [
        {
            "role": "user",
            "content": build_json_fallback_prompt(
                schema,
                prompt,
                disable_thinking=disable_thinking,
            ),
        }
    ]
    if _budget is not None:
        _budget.model, _budget.prompt = model, request_messages
    extra_body: dict[str, object] | None = (
        {"enable_thinking": False} if disable_thinking else None
    )

    resolved_api_key = os.getenv("LLM_API_KEY") if api_key is None else api_key
    base, bound_options = _bound_model_options(model)
    streaming = stream if stream is not None else getattr(base, "streaming", False) is True
    # A configured ChatOpenAI already owns transport, SDK retry limits, timeout,
    # and headers. Reuse it for streaming rather than dropping those settings.
    client = base.root_client.with_options(max_retries=0) if streaming and isinstance(base, ChatOpenAI) else OpenAI(
        base_url=resolved_base_url, api_key=resolved_api_key or "EMPTY", max_retries=0,
    )
    if streaming and isinstance(base, ChatOpenAI) and (
        str(client.base_url).rstrip("/") != resolved_base_url.rstrip("/")
        or client.api_key != (resolved_api_key or "EMPTY")
    ):
        client = client.with_options(base_url=resolved_base_url, api_key=resolved_api_key or "EMPTY")
    install_sdk_dispatch_hooks(client)

    max_attempts = 2 if disable_thinking else 1

    for attempt in range(1, max_attempts + 1):
        request_options = dict(
            model=fallback_model_name,
            messages=request_messages,
            temperature=0.0,
            extra_body=extra_body,
            response_format={"type": "json_object"},
            timeout=(base.request_timeout if is_grok_model(model) and isinstance(base, ChatOpenAI)
                     and base.request_timeout is not None else 300),
        )
        if streaming:
            if isinstance(base, ChatOpenAI):
                params = {**base._default_params, **bound_options}
                if params.get("tools") or params.get("n", 1) != 1:
                    raise ValueError("JSON object reading requires one response without tools")
                request_options = {**params, **request_options}
                request_options["temperature"] = params.get("temperature", 0.0)
                request_options["extra_body"] = {**(params.get("extra_body") or {}), **(extra_body or {})} or None
                request_options["timeout"] = base.request_timeout if base.request_timeout is not None else client.timeout
            def read_json():
                require_dispatch_metering()
                if isinstance(base, ChatOpenAI) and base.rate_limiter is not None:
                    base.rate_limiter.acquire(blocking=True)
                with client.chat.completions.with_streaming_response.create(
                    **{**request_options, "stream": True, "stream_options": {"include_usage": True}},
                ) as response:
                    return _read_json_stream(response)

            with request_mode("fallback"):
                response_dict = (_budget.read(read_json, mode="fallback") if _budget else
                                 retry_grok_read(model, read_json, retryable=_retryable_json_read, messages=request_messages))
        else:
            if isinstance(base, ChatOpenAI):
                params = {**base._default_params, **bound_options}
                if params.get("reasoning_effort") is not None:
                    request_options["reasoning_effort"] = params["reasoning_effort"]
            def read_raw():
                require_dispatch_metering()
                response = client.chat.completions.with_raw_response.create(**request_options)
                observe_usage(json.loads(response.content.decode("utf-8")))
                return response
            with request_mode("fallback"):
                raw_response = _budget.read(read_raw, mode="fallback") if _budget else retry_grok_read(model, read_raw, retryable=lambda _: False, messages=request_messages)
            response_dict = json.loads(raw_response.content.decode("utf-8"))

        choices = response_dict.get("choices")
        if isinstance(choices, list) and choices:
            message = choices[0].get("message", {})
            raw_content = message.get("content", "")
            if isinstance(raw_content, str):
                raw_text = raw_content
            elif isinstance(raw_content, list):
                raw_text = "\n".join(
                    str(item.get("text", ""))
                    for item in raw_content
                    if isinstance(item, dict) and item.get("type") == "text"
                )
            else:
                raw_text = str(raw_content)
            if _budget:
                if message.get("refusal") or choices[0].get("finish_reason") in {"length", "content_filter"}:
                    raise StructuredOutputStreamError("incomplete_response",
                                                      finish_reason=choices[0].get("finish_reason"))
                return schema.model_validate_json(raw_text)
            if streaming:
                # Never repair truncated or malformed streamed JSON into success.
                try:
                    return schema.model_validate_json(raw_text)
                except ValidationError:
                    raise StructuredOutputStreamError("schema_validation", finish_reason="stop", done=True) from None
            return schema.model_validate_json(extract_json_object(raw_text))

        if (
            attempt < max_attempts
            and should_retry_invalid_qwen_payload(
                response_dict,
                model=model,
                base_url=resolved_base_url,
                model_name=model_name,
            )
        ):
            continue

        raise ValueError(
            "Raw HTTP fallback received invalid choices payload "
            f"(attempt {attempt}/{max_attempts}): "
            + summarize_invalid_payload(
                response_dict,
                model=model,
                base_url=resolved_base_url,
                model_name=model_name,
            )
        )

    raise AssertionError("Unreachable: raw HTTP fallback exhausted attempts.")


def invoke_with_structured_output_fallback(
    model: Any,
    schema: type[StructuredResponseT],
    prompt: str,
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    model_name: str | None = None,
    strategy: str | None = None,
    native_method: str | None = None,
    _budget: _DecisionBudget | None = None,
) -> StructuredResponseT:
    """优先使用原生结构化输出，不可用时则从文本中解析 JSON。"""
    from deep_research.model_transport import single_request_model, is_compatible_model
    from deep_research.usage_accounting import UsageBudgetExceeded
    model = single_request_model(model)
    if _budget is not None:
        # The caller owns the remaining allowance; this reader binds the
        # actual selected transport and input without resetting that counter.
        _budget.model, _budget.prompt = model, [HumanMessage(content=prompt)]
    resolved_base_url, api_key = model_connection(model, base_url, api_key)
    disable_thinking = should_disable_thinking_for_json_fallback(
        model,
        base_url=resolved_base_url,
        model_name=model_name,
    )

    if structured_output_strategy(model, strategy) == "json_object":
        return invoke_with_raw_http_json_fallback(
            model, schema, prompt, base_url=resolved_base_url,
            api_key=api_key, model_name=model_name, stream=True, _budget=_budget,
        )

    if disable_thinking:
        return invoke_with_raw_http_json_fallback(
            model,
            schema,
            prompt,
            _budget=_budget,
            base_url=resolved_base_url,
            api_key=api_key,
            model_name=model_name,
        )

    grok = is_grok_model(model)
    base, bound = _bound_model_options(model)
    grok_scoping = (
        grok and _budget is not None and native_method in (None, "json_schema")
        and isinstance(base, ChatOpenAI) and base.streaming and not is_responses_model(model)
    )
    if not grok_scoping:
        native_options = {"method": native_method} if native_method else {}
        if grok or is_compatible_model(model):
            native_options["include_raw"] = True
        structured_output_model = model.with_structured_output(schema, **native_options)

    def read_native():
        from deep_research.model_transport import invoke_measured
        result = invoke_measured(structured_output_model, [HumanMessage(content=prompt)])
        if not (grok or is_compatible_model(model)):
            return result
        observe_usage(result["raw"])
        if grok:
            complete_grok_message(model, result["raw"])
        if result["parsing_error"]:
            raise result["parsing_error"]
        if result["parsed"] is None:
            raise ValueError("Structured response is missing")
        return result["parsed"]

    try:
        if grok_scoping:
            return _read_grok_decision(base, bound, schema, prompt, _budget)
        return cast(
            StructuredResponseT,
            _budget.read(read_native) if _budget else retry_grok_read(model, read_native, messages=prompt),
        )
    except Exception as exc:
        if isinstance(exc, UsageBudgetExceeded):
            raise
        if (_budget and not _allow_compatibility_fallback(exc, _budget)) or (grok and _grok_read_failed(exc)):
            raise
        if is_responses_model(model):
            return invoke_with_responses_json_fallback(model, schema, prompt, _budget=_budget)
        try:
            fallback_prompt = build_json_fallback_prompt(
                schema,
                prompt,
                disable_thinking=False,
            )
            fallback_model = get_json_fallback_model(
                model,
                base_url=resolved_base_url,
                model_name=model_name,
            )
            messages = [HumanMessage(content=fallback_prompt)]
            if _budget:
                def read_text():
                    message = fallback_model.invoke(messages)
                    observe_usage(message)
                    return complete_grok_message(fallback_model, message) if grok else message

                return schema.model_validate_json(extract_message_text(_budget.read(read_text, mode="fallback")))
            with request_mode("fallback"):
                raw_response = invoke_with_stream_retry(fallback_model, messages) if grok else retry_grok_read(fallback_model, lambda: fallback_model.invoke(messages), messages=messages)
            raw_text = extract_message_text(raw_response)
            return schema.model_validate_json(extract_json_object(raw_text))
        except Exception as exc:
            if (not resolved_base_url or (grok and _grok_read_failed(exc))
                    or (_budget and not _allow_compatibility_fallback(exc, _budget))):
                raise
            return invoke_with_raw_http_json_fallback(
                model,
                schema,
                prompt,
                _budget=_budget,
                base_url=resolved_base_url,
                api_key=api_key,
                model_name=model_name,
            )


def batch_invoke_with_structured_output_fallback(
    model: Any,
    schema: type[StructuredResponseT],
    prompts: Sequence[str],
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    model_name: str | None = None,
    strategy: str | None = None,
) -> list[StructuredResponseT]:
    """对一组提示词序列逐一应用结构化输出回退逻辑。"""
    return [
        invoke_with_structured_output_fallback(
            model,
            schema,
            prompt,
            base_url=base_url,
            api_key=api_key,
            model_name=model_name,
            strategy=strategy,
        )
        for prompt in prompts
    ]
