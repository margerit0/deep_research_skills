"""Per-researcher limits. Search discovery and page consumption are distinct."""

import re
from contextlib import contextmanager
from contextvars import ContextVar
from urllib.parse import urlsplit

from deep_research.research_requirements import extract_urls, normalized_url

MAX_QUERIES = 15
STAGES = ((15, "初查"), (22, "深入研究"), (25, "查漏核验"))
MAX_SOURCES = STAGES[-1][0]
_selection = ContextVar("research_page_selection", default=None)


def query_count(state):
    return max(state.get("search_count", 0), len(state.get("successful_searches", {})))


def stage(count):
    return next((entry for entry in STAGES if count < entry[0]), STAGES[-1])


def budget_prompt(state):
    count = len(state.get("sources", []))
    limit, label = stage(count)
    return (
        f"\n当前阶段为{label}，已有 {count}/{MAX_SOURCES} 个来源，本阶段还能采用 {limit-count} 个，"
        f"剩余 {MAX_QUERIES-query_count(state)} 次新查询。优先查询用户指定页面、官方文档和一手资料。"
        "初查覆盖主要维度，深入研究补关键细节，最后核验争议与例外。无需用完额度。"
    )


def after_tools(state):
    if len(state.get("sources", [])) >= MAX_SOURCES or query_count(state) >= MAX_QUERIES:
        return "compress_research"
    return "llm_call"


@contextmanager
def page_selection(sources, slots, requirements):
    seen = {normalized_url(s["url"]) for s in sources}
    preferred = {normalized_url(url) for url in extract_urls(requirements)}
    token = _selection.set((seen, slots, preferred))
    try:
        yield
    finally:
        _selection.reset(token)


def remaining_pages(maximum):
    current = _selection.get()
    return min(maximum, current[1], 3) if current else maximum


def seen_pages():
    current = _selection.get()
    return current[0] if current else set()


def select_pages(results, query, maximum):
    """Filter before any summarization or evidence writes, only for workers."""
    current = _selection.get()
    if current is None:
        return results
    seen, _, preferred = current
    sites = re.findall(r"(?i)(?<!\S)site:(?:https?://)?([^/\s]+)", query.lower())

    def rank(candidate):
        url, item = candidate
        host = urlsplit(url).hostname
        specified = item.get("retrieval") == "specified_url" or normalized_url(url) in preferred
        targeted = any(host == site or host.endswith("." + site) for site in sites)
        primary = host.startswith(("docs.", "developer.", "support.")) or host.endswith((".gov", ".edu"))
        score = item.get("score")
        return specified, targeted, primary, score if isinstance(score, (int, float)) else 0

    candidates = []
    for url, item in results.items():
        key = normalized_url(url) if isinstance(url, str) else None
        if not key or key in seen:
            continue
        raw = item.get("raw_content")
        snippet = item.get("content")
        if not isinstance(raw, str) or not raw.strip():
            if not isinstance(snippet, str) or not snippet.strip():
                continue
            item = {**item, "raw_content": None}
        title = " ".join(str(item.get("title") or url).splitlines())
        candidates.append((url, {**item, "title": title}))
    selected = {}
    taken = set()
    for url, item in sorted(candidates, key=rank, reverse=True):
        if len(selected) >= remaining_pages(maximum):
            break
        key = normalized_url(url)
        if key not in taken:
            selected[url] = item
            taken.add(key)
    return selected
