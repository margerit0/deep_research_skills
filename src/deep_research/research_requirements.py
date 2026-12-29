"""Carry user requirements independently of model-written delegations.

Explicit named Skills and URL-only source lists have runtime enforcement. Other
requirements remain verbatim context, not an LLM paraphrase of a paraphrase.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from functools import partial
from html.parser import HTMLParser
import json
import re
from typing import NotRequired, TypedDict
from urllib.parse import urljoin, urlsplit, urlunsplit
import os

import requests

from deep_research.call_retries import retry_read


class ResearchConstraints(TypedDict):
    required_skills: list[str]
    allowed_source_urls: list[str] | None
    accepted_scope: NotRequired[dict]


URL_PATTERN = re.compile(r"https?://[^\s<>\"'`，。；、（）\[\]]+", re.I)
_SCOPE_MARKER = re.compile(
    r"(?:资料|来源|证据)(?:范围)?\s*(?:严格)?\s*(?:固定为|限定为|限定在|限于|仅限)|"
    r"(?:仅|只|只能)(?:使用|依据|依照|基于|参考|检索|采用)|"
    r"\b(?:sources?|evidence)\s*(?:are\s*)?(?:restricted|limited)\s+to\b|"
    r"\b(?:use|consult|cite|search)\s+only\b|\bonly\s+(?:use|consult|cite)\b",
    re.I,
)
_SKILL_NAME = re.compile(
    r"\bskill_name\s*[`\"']?\s*(?:=|:|：|为|使用|设为|是)\s*[`\"']?([a-zA-Z0-9][\w-]*)|"
    r"(?:加载\s*|\bload\s+)(?:skill\s+)?[`\"']?([a-zA-Z0-9]+(?:-[a-zA-Z0-9]+)+)",
    re.I,
)


def normalized_url(url: str) -> str | None:
    """Ignore fragments/default ports only; preserve path, version and query."""
    try:
        parts = urlsplit(url)
        if (parts.scheme.lower() not in {"http", "https"} or not parts.hostname
                or parts.username or parts.password or re.search(r"[\s\\\x00-\x1f]", url)):
            return None
        host = parts.hostname.lower()
        if ":" in host:
            host = f"[{host}]"
        port = parts.port
        if port and (parts.scheme.lower(), port) not in {("https", 443), ("http", 80)}:
            host += f":{port}"
        return urlunsplit((parts.scheme.lower(), host, parts.path or "/", parts.query, ""))
    except ValueError:
        return None


def extract_urls(text: str) -> list[str]:
    """Keep balanced URL parentheses while removing Markdown's closing paren."""
    urls = []
    for token in URL_PATTERN.findall(text):
        token = token.rstrip(".,;")
        while token.endswith(")") and token.count(")") > token.count("("):
            token = token[:-1]
        urls.append(token)
    return urls


def resolve_constraints(user_messages: list[str]) -> ResearchConstraints:
    """Recognize explicit tool names and URL lists without inventing restrictions.

    A later explicit source list replaces an earlier one during clarification.
    Merely mentioning a URL, an official-source preference or a site: query does
    not create a URL allowlist. The original text always accompanies this result.
    """
    skills: list[str] = []
    allowed = None
    for text in user_messages:
        for match in _SKILL_NAME.finditer(text):
            name = next(value for value in match.groups() if value)
            prefix = text[max(0, match.start() - 20):match.start()]
            if re.search(r"(?:不要|无需|不再|do not|don't)\s*$", prefix, re.I):
                skills = [item for item in skills if item != name]
            elif name not in skills:
                skills.append(name)
        for marker in _SCOPE_MARKER.finditer(text):
            # Lists may span lines, but stop at the next sentence/paragraph.
            block = re.split(r"[。；;]|\n\s*\n|\.(?=\s|$)", text[marker.start():], maxsplit=1)[0]
            urls = extract_urls(block)
            if urls:
                allowed = list(dict.fromkeys(
                    normalized for url in urls
                    if (normalized := normalized_url(url))
                ))
    return {"required_skills": skills, "allowed_source_urls": allowed}


def constraints_for(state) -> ResearchConstraints:
    existing = state.get("research_constraints")
    if existing is not None:
        return existing
    text = state.get("user_requirements") or state.get("research_brief") or state.get("research_topic", "")
    messages = [text] if text else [
        message.content for message in state.get("researcher_messages", [])
        if getattr(message, "type", None) == "human" and isinstance(message.content, str)
        and getattr(message, "name", None) != "loaded_methodology"
    ]
    return resolve_constraints(messages)


def requirements_context(state) -> str:
    """Global context is shared; other workers' conversations remain private."""
    brief = state.get("research_brief", "")
    original = state.get("user_requirements", "")
    from deep_research.accepted_research_scope import scope_for, scope_context
    accepted = scope_context(scope_for(state))
    return (
        "\n<Global requirements>\n" + (accepted + "\n" if accepted else "")
        + "用户原始要求优先于简报转述、子任务和 Skill 默认方法。"
        "只完成分配给你的子任务；全局上下文用于遵守流程、来源和输出限制，"
        "不要求重复研究其他子任务。\n"
        f"<Original user requirements>\n{original}\n</Original user requirements>\n"
        f"<Research brief>\n{brief}\n</Research brief>\n</Global requirements>\n"
    ) if brief or original else ""


def report_requirements_context(state) -> str:
    context = requirements_context(state)
    replies = state.get("_report_task_replies", [])
    if not replies:
        return context
    return (
        context + "\n<Accepted task replies>\n"
        "下列补答由用户提交给各自的子任务，最终报告应回答这些补充要求。"
        "逐项核对用户明确要求的事实与条件，包括候选稿中完全遗漏的条目。"
        "与结论有关的用户独有事实应明确写出并归因为用户，单独成句，不附网页编号或链接。"
        "版本定位、技术性质等公开事实单独成句，以实际来源为证据，并保留用户要求核实的限定。"
        "各子任务的对象或版本各自适用，用户给一个子任务补充的版本不替换其他任务已指定的版本。"
        "涉及不同版本时，直接在相应公开结论中写明适用版本。"
        "同一技术结论只陈述一次，把触发条件和结果写在同一句。"
        "后续补答明确更正早先事实时采用最新说法。\n"
        + json.dumps([{"reply_id": index, "topic": reply["topic"], "text": reply["text"]}
                      for index, reply in enumerate(replies, 1)], ensure_ascii=False)
        + "\n</Accepted task replies>\n"
    )


def approximate_report_length(state) -> int | None:
    """Recognize only an explicit approximate Chinese length in user text."""
    text = state.get("user_requirements", "")
    matches = list(re.finditer(r"(?:大约|约为|约)\s*(\d{2,5})\s*(?:个)?(?:汉字|字)(?!节)", text))
    return int(matches[-1][1]) if matches else None


def report_length_guidance(state) -> str:
    """Restate an explicit approximate Chinese length, never infer from notes."""
    target = approximate_report_length(state)
    if target is None:
        return ""
    return (
        f"\n<Short report delivery>\n用户给出的全文篇幅目标是约 {target} 个汉字。请瞄准 {target} 个汉字，"
        f"写作预算为 {round(target * 0.9)}–{round(target * 1.1)} 个汉字；"
        "这是全文总预算，不是每节预算。计入标题和建议，不计末尾来源列表；"
        "只统计中文汉字，英文字母、数字、标点、代码名和引用编号不计入，不能靠英文标识符凑篇幅。"
        "先在预算内保留改变结论的限定。用自然的中文短句回答比较问题，不按来源目录逐项复述。"
        "用户未要求实现教程时，不列初始化 API、宏、代码或平台构建步骤；"
        "只保留回答问题必需的操作名称和实质约束，不堆叠英文标识符。"
        "次要事实写不全对象范围、条件和例外时，删去整项，不把具体类别泛化；"
        "即使写‘可能有风险’，也要交代来源限定的对象、使用规模或其他触发条件，不能只保留‘可能’二字。"
        "不要把不同规则的适用条件或解决办法合并成一句笼统结论。"
        "未知参数与行为说明须覆盖报告提到的各个选项。"
        "删除重复概览、重复结论和未要求的未来计划。不要输出字数说明。\n</Short report delivery>\n"
    )


class _SourceScope:
    def __init__(self, constraints):
        urls = constraints.get("allowed_source_urls")
        self.allowed = None if urls is None else {normalized_url(url) for url in urls}
        if self.allowed is not None:
            self.allowed.discard(None)
        self.audit: list[dict] = []
        self.verified: dict[str, tuple[str, int | None]] = {}

    def permits(self, url):
        normalized = normalized_url(url)
        return bool(normalized and (self.allowed is None or normalized in self.allowed))


_source_scope = ContextVar("research_source_scope", default=None)
_specified_source_reader = ContextVar("specified_source_reader", default=None)


@contextmanager
def share_specified_sources(reader):
    token = _specified_source_reader.set(reader)
    try:
        yield
    finally:
        _specified_source_reader.reset(token)


@contextmanager
def source_scope(constraints):
    scope = _SourceScope(constraints)
    token = _source_scope.set(scope)
    try:
        yield scope.audit
    finally:
        _source_scope.reset(token)


def has_source_restriction():
    scope = _source_scope.get()
    return scope is not None and scope.allowed is not None


def _check_temporary_status(response):
    if response.status_code == 408 or 500 <= response.status_code < 600:
        raise requests.HTTPError(response=response)


def _verify_source_url(url, scope):
    """Check redirects before consuming search content for an exact-page scope."""
    if url in scope.verified:
        return scope.verified[url]
    try:
        result = retry_read(lambda: _verify_once(url, scope))
    except (requests.RequestException, ConnectionError, TimeoutError) as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        result = ("source_http_error" if status else "source_unverified", status)
    scope.verified[url] = result
    return result


def _verify_once(url, scope):
    current = url
    proxies = {scheme: value for scheme in ("http", "https")
               if (value := os.getenv(f"TAVILY_{scheme.upper()}_PROXY"))}
    status = None
    for _ in range(6):
        # Do not request a redirect target outside the user's allowlist.
        if not scope.permits(current):
            result = ("redirect_out_of_scope", status)
            break
        with requests.get(current, allow_redirects=False, stream=True,
                          timeout=(10, 25), proxies=proxies or None) as response:
            _check_temporary_status(response)
            status = response.status_code
            if not scope.permits(response.url):
                result = ("redirect_out_of_scope", status)
                break
            if status in {301, 302, 303, 307, 308}:
                location = response.headers.get("Location")
                if not location:
                    result = ("redirect_unverified", status)
                    break
                current = urljoin(current, location)
                continue
            result = ("accepted" if status == 200 else "source_http_error", status)
            break
    else:
        result = ("redirect_limit", status)
    return result


def filter_search_results(search_results: list[dict]) -> list[dict]:
    """Keep raw-hit decisions separate; excluded content never reaches an LLM."""
    scope = _source_scope.get()
    if scope is None or scope.allowed is None:
        return search_results
    filtered = []
    for response in search_results:
        accepted = []
        for item in response.get("results", []):
            url = item.get("url", "")
            status = None
            if not scope.permits(url):
                reason = "out_of_scope"
            elif any(item.get(key) and not scope.permits(item[key])
                     for key in ("final_url", "resolved_url")):
                reason = "redirect_out_of_scope"
            else:
                reason, status = _verify_source_url(url, scope)
            scope.audit.append({"url": url, "decision": reason, "http_status": status, "retrieval": "search"})
            if reason == "accepted":
                accepted.append(item)
        # Drop provider answers/images; only accepted result bodies are consumed.
        filtered.append({"results": accepted})
    return filtered


class _PageText(HTMLParser):
    """Extract readable HTML without executing scripts or following page links."""
    def __init__(self, section_id=None):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.title = []
        self.in_title = False
        self.blocked = 0
        self.section_id = section_id
        self.section_depth = 0
        self.definition_depth = 0
        self.selected_definition_depth = 0

    def handle_starttag(self, tag, attrs):
        if self.section_id and tag == "section" and (self.section_depth or dict(attrs).get("id") == self.section_id):
            self.section_depth += 1
        if self.section_id and tag == "dl":
            self.definition_depth += 1
        if self.definition_depth and tag == "dt":
            # Sphinx attaches the anchor to the signature and puts its text in the following dd.
            if self.selected_definition_depth == self.definition_depth:
                self.selected_definition_depth = 0
            if dict(attrs).get("id") == self.section_id:
                self.selected_definition_depth = self.definition_depth
        in_scope = not self.section_id or self.section_depth or self.selected_definition_depth
        if tag in {"script", "style", "nav", "header", "footer"}:
            self.blocked += 1
        if tag == "title":
            self.in_title = True
        if in_scope and (tag in {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "pre"}
                         or self.selected_definition_depth and tag in {"dt", "dd"}):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "section" and self.section_depth:
            self.section_depth -= 1
        if tag == "dl" and self.definition_depth:
            if self.selected_definition_depth == self.definition_depth:
                self.selected_definition_depth = 0
            self.definition_depth -= 1
        if tag in {"script", "style", "nav", "header", "footer"}:
            self.blocked = max(0, self.blocked - 1)
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)
        if not self.blocked and (not self.section_id or self.section_depth or self.selected_definition_depth):
            self.parts.append(data)


def read_specified_source(url, scope):
    from deep_research.activity_events import activity_tool
    try:
        with activity_tool("read_page"):
            return retry_read(lambda: _read_specified_once(url, scope))
    except (requests.RequestException, ConnectionError, TimeoutError) as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        return None, "source_http_error" if status else "source_unverified", status


def _read_specified_once(url, scope):
    current, status = url, None
    proxies = {scheme: value for scheme in ("http", "https")
               if (value := os.getenv(f"TAVILY_{scheme.upper()}_PROXY"))}
    for _ in range(6):
        if not scope.permits(current):
            return None, "redirect_out_of_scope", status
        with requests.get(current, allow_redirects=False, stream=True,
                          timeout=(10, 25), proxies=proxies or None) as response:
            _check_temporary_status(response)
            status = response.status_code
            if not scope.permits(response.url):
                return None, "redirect_out_of_scope", status
            if status in {301, 302, 303, 307, 308}:
                location = response.headers.get("Location")
                if not location:
                    return None, "redirect_unverified", status
                current = urljoin(current, location)
                continue
            if status != 200:
                return None, "source_http_error", status
            mime = response.headers.get("Content-Type", "").lower()
            if not any(kind in mime for kind in ("text/", "application/xhtml")):
                break
            chunks, size = [], 0
            for chunk in response.iter_content(chunk_size=16384):
                size += len(chunk)
                if size > 1_000_000:
                    break
                chunks.append(chunk)
            if size > 1_000_000:
                break
            body = b"".join(chunks).decode("utf-8", errors="replace")
            title = url
            if "html" in mime:
                page = _PageText()
                page.feed(body)
                body = "\n".join(line.strip() for line in "".join(page.parts).splitlines() if line.strip())
                title = "".join(page.title).strip() or url
            if body.strip():
                return {"url": url, "title": title, "raw_content": body,
                        "retrieval": "specified_url"}, "accepted", status
            break
    else:
        return None, "redirect_limit", status
    return None, "source_unverified", status


def reused_specified_sources(max_results):
    """Use a complete, already-read allowlist before requesting search results."""
    scope = _source_scope.get()
    reader = _specified_source_reader.get()
    if not reader or not scope or not scope.allowed or len(scope.allowed) > min(max_results, 3):
        return []
    urls = sorted(scope.allowed)
    results = [reader(url, urls)[0] for url in urls]
    if not all(results):
        return []
    scope.audit.extend({"url": result["url"], "decision": "accepted", "http_status": 200,
                        "retrieval": "specified_url"} for result in results)
    return [{"results": results}]


def retrieve_specified_sources(max_results=3, excluded_urls=()):
    """If search misses an exact user-supplied page, read that page explicitly.

    This is direct HTTP evidence, never recorded as a search-engine hit. No URL
    comes from model invention or links in a page; redirects stay in the scope.
    """
    scope = _source_scope.get()
    if scope is None or scope.allowed is None:
        return []
    results = []
    remaining = scope.allowed - {normalized_url(url) for url in excluded_urls}
    reader = _specified_source_reader.get()
    urls = sorted(scope.allowed)
    for url in sorted(remaining)[:max(0, min(max_results, 3))]:
        if reader:
            result, reason, status = reader(url, urls, partial(read_specified_source, url, scope))
        else:
            result, reason, status = read_specified_source(url, scope)
        if result:
            results.append(result)
        scope.audit.append({"url": url, "decision": reason, "http_status": status,
                            "retrieval": "specified_url"})
    return [{"results": results}]


def allowed_sources(sources, constraints):
    scope = _SourceScope(constraints)
    return [source for source in sources if scope.permits(source.get("url", ""))]


def report_citations_within_sources(report, sources, *, source_evidence=()) -> bool:
    """Validate source URLs; documented installation arguments are report data."""
    accepted = {normalized_url(source["url"]) for source in sources}
    if all(normalized_url(url) in accepted for url in extract_urls(report)):
        return True
    if not source_evidence:
        return False
    from deep_research.report_citations import without_documented_install_commands

    visible = without_documented_install_commands(report, sources, source_evidence)
    return all(normalized_url(url) in accepted for url in extract_urls(visible))
