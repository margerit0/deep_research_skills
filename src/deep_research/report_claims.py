"""Locate review units in Markdown without rewriting the candidate."""

import hashlib
import re
from collections import Counter
from dataclasses import dataclass, replace

from markdown_it import MarkdownIt

from deep_research.report_scope import author_scope_candidate, is_scope_note
from deep_research.report_presentation import PRESENTATION_REVIEW_VERSION, author_presentation_candidate

CLAIM_PARSER_VERSION = 2
# We need block maps and unmodified labels. Do not resolve links, remove
# possible reference-like paragraphs or render any untrusted report HTML.
_MARKDOWN = MarkdownIt("commonmark").enable("table").disable(["inline", "reference"])
_REFERENCES = re.compile(r"(?:来源|参考(?:资料|来源|文献)?|sources|references|bibliography)[：:]?", re.I)
_NUMBER = re.compile(r"(?:第[一二三四五六七八九十\d]+(?:章|部分|节)|(?:\d+\.)*\d+[.、)．](?!\d)|[一二三四五六七八九十]+、)\s*")
_MARKER = re.compile(r"(?:>[ \t]*|(?:[-*+]|\d+[.)])[ \t]+)+")
_CITATION = re.compile(r"\[\d{1,3}\](?!\()|https?://", re.I)
# This only determines whether a heading needs its own review. Other
# headings still accompany the next substantive claim in BOTH audits.
_STANDALONE = re.compile(
    r"支持|提供|需要|必须|默认|可用|限制为|适用于|优于|更[快慢强弱高低好省]|降低|提高|增长|发布|允许|禁止|"
    r"不会|不能|不再|没有|已经|已[达于]|属于|依赖|是|(?<!行)为|[。！？%％]|\d+\s*(?:倍|元|次|秒|天)|"
    r"\b(?:is|are|has|have|requires?|supports?|can|cannot|must|outperforms?)\b|[：:].*\bvs\.?\b",
    re.I,
)
_ROW_LABEL = re.compile(
    r"(?:(?:比较|对比)?(?:维度|项目|项|指标|特性|功能|类别|参数|场景|对象|名称|条件|要点)|"
    r"工具|产品|服务|平台|方案|框架|feature|metric|category|item|product|tool|name)", re.I,
)
_STRUCTURE = re.compile(
    r"(?:边界|前言|概览|概述|摘要|结论|背景|建议|说明|研究结果|(?:比较|研究|适用|支持)?范围|默认(?:选项|行为)|可用性)"
)
_TOKEN = re.compile(
    r"(?P<protected>\\.|(?P<ticks>`+)[^\n]*?(?P=ticks)|\[[^\]\n]*\]\([^)\n]+\)|"
    r"https?://[^\s。！？，；]*[^\s。！？，；.!?]|(?:\b[A-Za-z]\.){2,})"
    r"|(?P<citation>\[\d{1,3}\](?!\())(?P<separator>[ \t]*[；;，,](?!\s*\[\d{1,3}\]))?"
    r"|(?:[。！？]+|[.!?]+(?=\s|$|[*_\[”’\"')）]))"
    r"[”’\"'）)]*(?:\*{1,3}|_{1,3})?(?:\s*\[\d{1,3}\](?!\())*"
)


@dataclass(frozen=True)
class Claim:
    """Keep the original editable span separate from its semantic context."""

    claim_id: int
    text: str
    start: int
    end: int
    kind: str
    key: str


def _document(report):
    # MarkdownIt normalizes line endings. Use line numbers, never offsets
    # into the normalized content, to recover original Unicode positions.
    starts = [0, *(m.end() for m in re.finditer(r"\r\n?|\n", report)), len(report)]
    tokens = _MARKDOWN.parse(report)
    for i in range(len(tokens) - 1, -1, -1):
        if tokens[i].type == "heading_open":
            if _REFERENCES.fullmatch(tokens[i + 1].content.strip()):
                return starts, tokens[:i], starts[tokens[i].map[0]]
            break
    return starts, tokens, len(report)


def report_body(report):
    """Exclude the terminal bibliography, not sections like '来源的局限'."""
    return report[:_document(report)[2]]


def _units(text):
    """Separate independently cited clauses without orphaning a qualifier."""
    start = 0
    pending = None
    for token in _TOKEN.finditer(text):
        if token["protected"]:
            continue
        if pending and _CITATION.search(token[0]):
            yield start, pending
            start = pending
            pending = None
        if token["citation"]:
            if token["separator"]:
                pending = token.end()
        else:
            yield start, token.end()
            start = token.end()
            pending = None
    if start < len(text):
        yield start, len(text)


def _cells(text):
    """Retain the raw address of each cell, including escaped pipe bytes."""
    container = re.match(r"[ \t]*(?:>[ \t]*)*", text)
    edges = [container.end(), *(m.end() for m in re.finditer(r"(?<!\\)\|", text)), len(text) + 1]
    cells = [(left, right - 1) for left, right in zip(edges, edges[1:])]
    if len(cells) > 1 and not text[slice(*cells[0])].strip():
        cells.pop(0)
    if len(cells) > 1 and not text[cells[-1][0]:].strip():
        cells.pop()
    return cells


def _table(report, starts, lines):
    first, stop = lines
    header = report[starts[first]:starts[first + 1]]
    columns = [header[a:b].strip() for a, b in _cells(header)]
    reviewed = set()
    for line in range(first + 2, stop):
        offset = starts[line]
        text = report[offset:starts[line + 1]]
        cells = _cells(text)
        name = text[slice(*cells[0])].strip()
        # A category labels each value, but an independently cited value
        # in column one must have its own check like any other column.
        has_label = (len(cells) > 1 and name and len(name) <= 32
                     and not _CITATION.search(name) and (not columns[0] or _ROW_LABEL.fullmatch(columns[0]))
                     and any(text[a:b].strip() for a, b in cells[1:]))
        for i, (a, b) in enumerate(cells):
            if (has_label and i == 0) or not text[a:b].strip():
                continue
            context = []
            if has_label:
                context.append(f"{columns[0]}：{name}")
                reviewed.add(0)
            if i < len(columns):
                context.append(columns[i])
                reviewed.add(i)
            prefix = " | ".join(context) + " | "
            for left, right in _units(text[a:b]):
                yield offset + a + left, offset + a + right, prefix
    # Even a heading with an empty column can contain a factual assertion.
    for i, (a, b) in enumerate(_cells(header)):
        if i not in reviewed and columns[i]:
            yield starts[first] + a, starts[first] + b, ""


def parse_claims(report):
    """Parse ordered, independently auditable spans. Never truncate the tail."""
    starts, tokens, _ = _document(report)
    claims = []
    counts = Counter()
    headings = [""] * 6
    pending = []

    def add(start, end, kind, prefix=""):
        raw = report[start:end]
        if not raw.strip():
            return
        start += len(raw) - len(raw.lstrip())
        end -= len(raw) - len(raw.rstrip())
        text = prefix + raw.strip()
        if kind == "paragraph":
            marker = _MARKER.match(raw.strip())
            if marker:
                start += marker.end()
                kind = "list"
            if is_scope_note(text):
                kind = "scope"
            elif author_scope_candidate(text):
                kind = "scope_candidate"
            elif author_presentation_candidate(text):
                kind = "presentation_candidate"
        if start >= end:
            return
        if pending and kind not in {"scope", "scope_candidate", "presentation_candidate"}:
            text = "".join(report[a:b] for a, b in pending) + text
            pending.clear()
        identity = "\0".join([str(CLAIM_PARSER_VERSION), *headings, kind, text])
        counts[identity] += 1
        key = hashlib.sha256(f"{identity}\0{counts[identity]}".encode()).hexdigest()
        claims.append(Claim(len(claims) + 1, text, start, end, kind, key))

    for i, token in enumerate(tokens):
        if not token.map:
            continue
        first, stop = token.map
        start, end = starts[first], starts[stop]
        if token.type == "heading_open":
            label = tokens[i + 1].content.strip()
            title = _NUMBER.sub("", label, count=1)
            if not title or re.fullmatch(r"\d{1,3}", title):
                continue
            depth = int(token.tag[1])
            headings[depth - 1:] = [label] + [""] * (6 - depth)
            if _CITATION.search(title) or (_STANDALONE.search(title) and not _STRUCTURE.fullmatch(title)):
                # The heading can compare two subjects while the next
                # sentence only cites one. Give it its own source selection.
                position = report.find(label, start, end)
                if position >= 0:
                    add(position + len(label) - len(title), position + len(label),
                        "heading", report[start:position + len(label) - len(title)])
                else:
                    add(start, end, "heading")
            else:
                if stop < len(starts) - 1 and not report[end:starts[stop + 1]].strip():
                    end = starts[stop + 1]
                pending.append((start, end))
        elif token.type == "table_open":
            for a, b, context in sorted(_table(report, starts, token.map)):
                add(a, b, "table", context)
        elif token.type == "paragraph_open":
            paragraph = report[start:end]
            skip = len(paragraph) - len(paragraph.lstrip())
            if marker := _MARKER.match(paragraph, skip):
                skip = marker.end()
            for a, b in _units(report[start + skip:end]):
                add(start + (skip + a if a else 0), start + skip + b, "paragraph")
        elif token.type in {"fence", "code_block", "html_block"}:
            add(start, end, "code")
    if pending:
        # A dangling title has no following claim to own it. Its position
        # may precede a scope note, which must stay independently attributed.
        orphaned, pending = pending, []
        for start, end in orphaned:
            title = re.sub(r"^#{1,6}\s+", "", report[start:end].strip())
            if not _STRUCTURE.fullmatch(_NUMBER.sub("", title, count=1)):
                add(start, end, "heading")
        claims.sort(key=lambda claim: claim.start)
        claims = [replace(claim, claim_id=i) for i, claim in enumerate(claims, 1)]
    return tuple(claims)


def report_claims(report):
    """Project semantic inputs only, keeping offsets out of model responses."""
    return [{"claim_id": claim.claim_id, "text": claim.text} for claim in parse_claims(report)]


def scope_candidates_to_recheck(report, review):
    """Find author candidates whose saved classification does not match this draft."""
    candidates = [claim for claim in parse_claims(report)
                  if claim.kind in {"scope_candidate", "presentation_candidate"}]
    if (review.get("report_sha256") != hashlib.sha256(report.encode()).hexdigest()
            or review.get("claim_parser_version") != CLAIM_PARSER_VERSION):
        return [claim.claim_id for claim in candidates]
    locations = review.get("claim_locations")
    if not isinstance(locations, list):
        return [claim.claim_id for claim in candidates]
    changed = []
    candidate_ids = {claim.claim_id for claim in candidates}
    for claim in parse_claims(report):
        index = claim.claim_id - 1
        old = locations[index] if index < len(locations) else None
        candidate_changed = (claim.claim_id in candidate_ids and (
                not isinstance(old, dict) or old.get("kind") != claim.kind
                or claim.kind == "presentation_candidate" and review.get("presentation_review_version") != PRESENTATION_REVIEW_VERSION
                or type(old.get("start")) is not int or old["start"] != claim.start
                or type(old.get("end")) is not int or old["end"] != claim.end
                or old.get("sha256") != hashlib.sha256(report[claim.start:claim.end].encode()).hexdigest()))
        semantic_changed = (isinstance(old, dict) and "semantic_sha256" in old
                            and old["semantic_sha256"] != hashlib.sha256(claim.text.encode()).hexdigest())
        if candidate_changed or semantic_changed:
            changed.append(claim.claim_id)
    return changed


def claim_context(report, ids):
    """Return read-only neighbors from the same Markdown paragraph or table row."""
    claims = parse_claims(report)
    starts, tokens, _ = _document(report)
    blocks = []
    for token in tokens:
        if token.type == "paragraph_open" and token.map:
            blocks.append((starts[token.map[0]], starts[token.map[1]]))
        elif token.type == "table_open" and token.map:
            first, stop = token.map
            blocks.extend((starts[line], starts[line + 1]) for line in range(first, stop) if line != first + 1)
    members = {}
    for left, right in blocks:
        rows = [claim for claim in claims if left <= claim.start < claim.end <= right]
        for claim in rows:
            members[claim.claim_id] = rows
    context = {}
    for number in ids:
        context[number] = [{
            "claim_id": claim.claim_id, "text": claim.text,
            "original": report[claim.start:claim.end], "start": claim.start, "end": claim.end,
            "sha256": hashlib.sha256(report[claim.start:claim.end].encode()).hexdigest(),
        } for claim in members.get(number, []) if claim.claim_id != number]
    return context


def claim_context_signature(report, claim_id):
    """Bind semantic neighbors without invalidating an unrelated earlier offset change."""
    context = claim_context(report, [claim_id])[claim_id]
    parts = ["\0".join((str(row["claim_id"]), row["text"], row["original"])) for row in context]
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()


def legacy_report_claims(report):
    """Reconstruct v1 numbering only to detect unsafe legacy repairs."""
    body = re.split(r"\n#+\s*(?:来源|Sources|参考)", report)[0]
    closing_emphasis = r"(?:\*{1,3}|_{1,3})(?=\s|$|\[\d+\])"
    pieces = re.split(r"(?<=[。！？])|(?<=[.!?])(?=\s|" + closing_emphasis + ")", body)
    claims = []
    for piece in pieces:
        if claims and (closing := re.match(closing_emphasis, piece)):
            claims[-1] += closing[0]
            piece = piece[closing.end():]
        if claims and (citations := re.match(r"^\s*(?:\[\d+\]\s*)+", piece)):
            claims[-1] += citations[0].rstrip()
            piece = piece[citations.end():]
        if piece.strip():
            claims.append(piece.strip())
    size = max(1, (len(claims) + 79) // 80)
    return [{"claim_id": index + 1, "text": "\n".join(claims[start:start + size])}
            for index, start in enumerate(range(0, len(claims), size))]
