
"""研究辅助工具 (Research Utilities and Tools)。

本模块为研究智能体提供搜索与内容处理相关的工具函数，
包括网页搜索能力与内容摘要工具。
"""

import os
import logging
import re
from pathlib import Path
from datetime import datetime
from typing_extensions import Annotated, List, Literal

from deep_research.call_retries import retry_read, transient_read
from langchain_core.messages import HumanMessage
from langchain_core.tools import tool, InjectedToolArg
from tavily import TavilyClient
from tavily.errors import TimeoutError as TavilyTimeoutError

from deep_research.model_config import get_chat_model, get_agent_rate_limiter
from deep_research.model_transport import (
    complete_research_message, is_compatible_model, is_grok_model, IncompleteModelStream,
)
from deep_research.run_configuration import selected_model, selected_tavily_client
from deep_research.tavily_transport import synchronous_search_client
from deep_research.structured_output_fallback import (
    invoke_with_structured_output_fallback,
    model_connection,
    should_disable_thinking_for_json_fallback,
    structured_output_strategy,
)
from deep_research.state_research import Summary
from deep_research.page_summaries import process_pages, original
from deep_research.prompts import summarize_webpage_prompt
from deep_research.research_requirements import (
    filter_search_results, has_source_restriction, retrieve_specified_sources, reused_specified_sources,
)
from deep_research.workflow_contract import log_node_failure

# ===== 工具函数 (UTILITY FUNCTIONS) =====

def get_today_str() -> str:
    """以人类可读的格式获取当前日期。"""
    # %-d (去掉前导零) 仅 glibc 支持，在 Windows 上会抛出 ValueError；
    # 这里直接用 int 拼出"日"的部分，以保证格式可跨平台使用。
    now = datetime.now()
    return f"{now:%a %b} {now.day}, {now.year}"

def get_current_dir() -> Path:
    """获取本模块所在的当前目录。

    当 __file__ 不可用时回退到当前工作目录。

    Returns:
        表示当前目录的 Path 对象
    """
    try:
        return Path(__file__).resolve().parent
    except NameError:  # __file__ 未定义
        return Path.cwd()

# ===== 配置 (CONFIGURATION) =====

# 摘要 (Summarization) 与研究员 (researcher) 共用 agent 侧的 RPM 预算 (同一个网关端点)；
# 摘要另有独立的进程级线程池和等待上限。
summarization_model = get_chat_model("SUMMARIZATION", rate_limiter=get_agent_rate_limiter())
# 旧调用和官方选项沿用既有配置；按次选择通过执行作用域使用独立供应商客户端。
tavily_client = TavilyClient(api_base_url=os.getenv("TAVILY_API_URL") or None)

def _tavily_search_with_retry(query: str, **kwargs) -> dict:
    """每个查询独立退避，不重放已完成的搜索或页面摘要。"""
    from deep_research.activity_events import activity_tool
    client = synchronous_search_client(selected_tavily_client(tavily_client))
    with activity_tool("search"):
        from deep_research.research_budget import dispatch_query
        dispatch_query()
        return retry_read(
            lambda: client.search(query, **kwargs),
            retryable=lambda exc: isinstance(exc, TavilyTimeoutError) or transient_read(exc),
        )

def tavily_search_multiple(
    search_queries: List[str], 
    max_results: int = 3, 
    topic: Literal["general", "news", "finance"] = "general", 
    include_raw_content: bool = True, 
) -> List[dict]:
    """使用 Tavily API 对多个查询执行搜索。

    Args:
        search_queries: 待执行的搜索查询列表
        max_results: 每个查询返回结果的最大数量
        topic: 搜索结果的主题过滤器
        include_raw_content: 是否包含网页原始内容

    Returns:
        搜索结果字典组成的列表
    """

    # 顺序执行各个搜索。注意：可以使用 AsyncTavilyClient 将这一步并行化。
    search_docs = []
    for query in search_queries:
        result = _tavily_search_with_retry(
            query,
            max_results=max_results,
            include_raw_content=include_raw_content,
            topic=topic
        )
        search_docs.append(result)

    return search_docs

def summarize_webpage_content(webpage_content: str, *, propagate=False) -> str:
    """使用配置好的摘要模型对网页内容进行摘要。

    Args:
        webpage_content: 待摘要的网页原始内容

    Returns:
        包含关键摘录的格式化摘要
    """
    try:
        from deep_research.usage_accounting import request_attempt
        # 为摘要任务设置结构化输出模型。
        # method="function_calling" 是必需的: langchain-openai 1.x 默认的
        # method="json_schema" 会把请求走成 OpenAI Responses API 的
        # text.format 路径, 当前网关/模型 (gpt-5.4 @ cafecode) 对其报
        # `Missing required parameter: 'text.format.name'` (确定性 400),
        # 导致每次摘要都失败并回落到原文截断。改走 Chat Completions 的
        # tool-calling 路径后稳定成功 (2026-06-13 实测三 method 仅此可用)。
        selected = selected_model("SUMMARIZATION", summarization_model)
        prompt = summarize_webpage_prompt.format(webpage_content=webpage_content, date=get_today_str())
        base_url, api_key = model_connection(selected)
        grok = is_grok_model(selected)
        if (grok or structured_output_strategy(selected) == "json_object"
                or should_disable_thinking_for_json_fallback(selected, base_url=base_url)):
            native_options = {"native_method": "function_calling"} if grok else {}
            summary = invoke_with_structured_output_fallback(
                selected, Summary, prompt, base_url=base_url, api_key=api_key, **native_options,
            )
        elif is_compatible_model(selected):
            # A streaming parser can yield a seemingly valid partial object.
            # Require the final message and exactly one complete tool call.
            bound = selected.bind_tools([Summary], tool_choice=Summary.__name__)
            messages = [HumanMessage(content=prompt)]
            with request_attempt(selected, messages, operation="page_summary") as request:
                response = complete_research_message(selected, bound.invoke(messages, stream=True))
                request.observe(response)
                if len(response.tool_calls) != 1 or response.tool_calls[0]["name"] != Summary.__name__:
                    raise IncompleteModelStream("Incomplete summary")
                summary = Summary.model_validate(response.tool_calls[0]["args"])
        else:
            structured_model = selected.with_structured_output(Summary, method="function_calling")
            messages = [HumanMessage(content=prompt)]
            if callable(getattr(structured_model, "stream", None)):
                # Consume structured chunks locally. This avoids waiting for the
                # complete summary before the gateway can send response headers.
                summary = None
                with request_attempt(selected, messages, operation="page_summary") as request:
                    chunks = structured_model.stream(messages)
                    try:
                        for value in chunks:
                            request.observe(value)
                            if value is not None:
                                summary = value
                    finally:
                        if callable(getattr(chunks, "close", None)):
                            chunks.close()
                    if summary is None:
                        raise IncompleteModelStream("Empty webpage summary stream")
            else:
                with request_attempt(selected, messages, operation="page_summary") as request:
                    summary = structured_model.invoke(messages)
                    request.observe(summary)

        # 以清晰的结构格式化摘要
        formatted_summary = (
            f"<summary>\n{summary.summary}\n</summary>\n\n"
            f"<key_excerpts>\n{summary.key_excerpts}\n</key_excerpts>"
        )

        return formatted_summary

    except Exception as e:
        log_node_failure(logging.getLogger(__name__), "summarize_webpage_content", e)
        # A provider outage must not silently erase a short source's conditions
        # and limitations (often near its end). Keep bounded actual evidence.
        if propagate:
            raise
        return original(webpage_content, True)

def deduplicate_search_results(search_results: List[dict]) -> dict:
    """按 URL 对搜索结果去重，避免重复处理相同内容。

    Args:
        search_results: 搜索结果字典组成的列表

    Returns:
        URL 到去重后唯一结果的映射字典
    """
    unique_results = {}

    for response in search_results:
        for result in response['results']:
            url = result.get("url")
            if not isinstance(url, str) or not url:
                continue
            if url not in unique_results:
                unique_results[url] = result

    return unique_results

def process_search_results(unique_results: dict) -> dict:
    """处理搜索结果，对带有原始内容的条目进行摘要。

    Args:
        unique_results: 去重后的搜索结果字典

    Returns:
        带摘要的处理后结果字典
    """
    if not unique_results:
        return {}
    selected = selected_model("SUMMARIZATION", summarization_model)
    # Compatibility paths own their own request budgets (including Qwen's two null choices).
    native = (is_compatible_model(selected) and not is_grok_model(selected)
              and structured_output_strategy(selected) == "native"
              and not should_disable_thinking_for_json_fallback(selected, base_url=model_connection(selected)[0]))
    return process_pages(unique_results, lambda body: summarize_webpage_content(body, propagate=True),
                         attempts=2 if native else 1)

def format_search_output(summarized_results: dict) -> str:
    """将搜索结果格式化为结构清晰的字符串输出。

    Args:
        summarized_results: 处理后的搜索结果字典

    Returns:
        来源之间分隔清晰的搜索结果格式化字符串
    """
    if not summarized_results:
        return "No valid search results found. Please try different search queries or use a different search API."

    formatted_output = "Search results: \n\n"

    for i, (url, result) in enumerate(summarized_results.items(), 1):
        formatted_output += f"\n\n--- SOURCE {i}: {result['title']} ---\n"
        formatted_output += f"URL: {url}\n"
        if result.get("retrieval") == "specified_url":
            formatted_output += "RETRIEVAL: specified_url\n"
        formatted_output += "\n"
        # A quoted search receipt inside a page must not create another source.
        content = re.sub(r"(?m)^--- SOURCE (?=\d+: )", " --- SOURCE ", result["content"])
        formatted_output += f"SUMMARY:\n{content}\n\n"
        formatted_output += "-" * 80 + "\n"

    return formatted_output

# ===== 研究工具 (RESEARCH TOOLS) =====

class InvalidTavilyQuery(ValueError):
    """The Worker can revise a search rejected by local query validation."""


def validate_tavily_query(query):
    """Reject malformed queries before a query reservation becomes dispatch."""
    keywords = re.sub(r'(?i)(?<!\w)-?site:(?:"[^"]*"|[^\s()]+)', " ", query)
    keywords = re.sub(r"https?://[^\s()]+", " ", keywords, flags=re.I)
    keywords = re.sub(r"\b(?:AND|OR|NOT)\b", " ", keywords)
    if not any(char.isalnum() for char in keywords):
        raise InvalidTavilyQuery("请在查询中加入待核实事实的关键词，并保留原有 site: 限定。")


@tool(parse_docstring=True)
def tavily_search(
    query: str,
    max_results: Annotated[int, InjectedToolArg] = 3,
    topic: Annotated[Literal["general", "news", "finance"], InjectedToolArg] = "general",
) -> str:
    """调用 Tavily 搜索 API 获取结果并进行内容摘要。

    Args:
        query: 单条搜索查询，必须包含主题关键词。可加 site: 限定范围，不能只有 site:。
        max_results: 返回结果的最大数量
        topic: 用于过滤结果的主题 ('general', 'news', 'finance')

    Returns:
        带摘要的搜索结果格式化字符串
    """
    validate_tavily_query(query)
    from deep_research.research_budget import remaining_pages, reuse_query_locally, seen_pages, select_pages

    if reused := reused_specified_sources(max_results):
        reuse_query_locally()
        pages = select_pages(deduplicate_search_results(reused), query, max_results)
        return format_search_output(process_search_results(pages))

    # 对单条查询执行搜索
    search_results = tavily_search_multiple(
        [query],  # 将单条查询转为列表以适配内部函数
        max_results=max_results,
        topic=topic,
        include_raw_content=True,
    )

    # 按 URL 对结果去重，避免重复处理相同内容
    unique_results = select_pages(
        deduplicate_search_results(filter_search_results(search_results)), query, max_results,
    )
    if has_source_restriction():
        unique_results.update(deduplicate_search_results(retrieve_specified_sources(
            remaining_pages(max_results) - len(unique_results), excluded_urls=set(unique_results) | seen_pages(),
        )))
        unique_results = select_pages(unique_results, query, max_results)

    # 对结果进行摘要处理
    summarized_results = process_search_results(unique_results)
    if not summarized_results and has_source_restriction():
        return ("No valid search results found within the user's allowed sources. "
                "证据不足；只能在允许范围内调整查询，不得补入其他来源或自行构造链接。")

    # 格式化输出以供消费使用
    return format_search_output(summarized_results)

    
"""
  llm_call ──► (LLM 决定调用 tavily_search) ──► tool_node 执行搜索
     ▲                                              │
     │                                              ▼
     └── (LLM 决定调用 think_tool 反思) ◄── 把搜索结果喂回模型
                    │
                    ▼
     think_tool 把 reflection 回显成 ToolMessage
                    │
                    ▼
     下一轮 llm_call：基于反思决定 "再搜一次" 还是 "停下来回答"
     (无 tool_calls 时 should_continue → compress_research → END)
"""
@tool(parse_docstring=True)
def think_tool(reflection: str) -> str:
    """用于对研究进度和决策进行策略性反思的工具。

    在每次搜索后使用此工具系统地分析结果并规划后续步骤。
    这在研究流程中创造了一个有意的停顿，以确保决策质量。

    适用场景：
    - 收到搜索结果后：我发现了哪些关键信息？
    - 决定下一步行动前：我掌握的信息是否足以进行全面回答？
    - 评估研究空白时：我还缺少哪些具体信息？
    - 结束研究工作前：我现在能提供一个完整的回答吗？

    反思应涵盖以下内容：
    1. 当前发现分析——我收集到了哪些具体信息？
    2. 空白评估——还缺少哪些关键信息？
    3. 质量评估——我是否有足够的证据/案例来提供合理的回答？
    4. 策略决策——我应该继续搜索还是直接提供回答？

    Args:
        reflection: 你对研究进度、发现、信息空白及后续步骤的详细反思。

    Returns:
        确认反思已被记录以供决策参考。
    """
    return f"Reflection 记录: {reflection}"
