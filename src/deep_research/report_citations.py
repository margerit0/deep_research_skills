"""Keep source links distinct from verbatim installation commands in Markdown."""

import re

from markdown_it import MarkdownIt

from deep_research.research_requirements import extract_urls, normalized_url

_MARKDOWN = MarkdownIt("commonmark").enable("table")
_BIBLIOGRAPHY = re.compile(r"(?:来源|参考(?:资料|来源|文献)?|sources|references|bibliography)[：:]?", re.I)
_INSTALL = re.compile(r"^\s*(?:curl|wget|irm|iwr|Invoke-RestMethod|Invoke-WebRequest)(?=\s)", re.I)
_CODE = re.compile(r"(?<!`)(?P<ticks>`+)(?!`)(?P<code>.*?)(?<!`)(?P=ticks)(?!`)", re.S)


def _inline_content(text, *, table=False):
    text = re.sub(r"\r\n?|\n", " ", text)
    if table:
        text = text.replace(r"\|", "|")
    if text.startswith(" ") and text.endswith(" ") and text.strip(" "):
        text = text[1:-1]
    return text


def _escaped(text, position):
    start = position
    while start and text[start - 1] == "\\":
        start -= 1
    return (position - start) % 2 == 1


def without_documented_install_commands(report, sources, records):
    """Mask only code occurrences reproduced in actually adopted raw documents.

    This classifies command arguments, never verifies their semantics or adds
    the script to the source list. Repeated URLs outside the code stay visible.
    """
    accepted = {normalized_url(row["url"]) for row in sources}
    documents = [row["text"].replace("\r\n", "\n").replace("\r", "\n") for row in records
                 if row.get("body_kind") == "raw_content" and isinstance(row.get("text"), str)
                 and normalized_url(row.get("url", "")) in accepted]
    if not documents:
        return report

    def documented(code):
        code = code.strip()
        return bool(_INSTALL.match(code) and extract_urls(code) and any(code in text for text in documents))

    starts = [0, *(match.end() for match in re.finditer(r"\r\n?|\n", report)), len(report)]
    tokens = _MARKDOWN.parse(report)
    end = len(report)
    for index, token in enumerate(tokens[:-1]):
        if token.type == "heading_open" and _BIBLIOGRAPHY.fullmatch(tokens[index + 1].content.strip()):
            end = min(end, starts[token.map[0]])

    masked = set()
    stack = []
    for token in tokens:
        if token.nesting == -1:
            stack.pop()
            continue
        if token.type in {"fence", "code_block"} and token.map and documented(token.content):
            first = token.map[0] + int(token.type == "fence")
            left, right = starts[first], starts[token.map[1]]
            if right <= end:
                masked.add((left, right))
        elif token.type == "inline":
            codes = {(child.markup, child.content) for child in token.children or [] if child.type == "code_inline"}
            lines = token.map or next((parent.map for parent in reversed(stack) if parent.map), None)
            if codes and lines:
                left, right = starts[lines[0]], min(starts[lines[1]], end)
                table = any(parent.type == "tr_open" for parent in stack)
                for match in _CODE.finditer(report[left:right]):
                    code = _inline_content(match["code"], table=table)
                    if (not _escaped(report, left + match.start())
                            and (match["ticks"], code) in codes and documented(code)):
                        masked.add((left + match.start(), left + match.end()))
        if token.nesting == 1:
            stack.append(token)

    if not masked:
        return report
    visible = list(report)
    for left, right in masked:
        visible[left:right] = " " * (right - left)
    return "".join(visible)
