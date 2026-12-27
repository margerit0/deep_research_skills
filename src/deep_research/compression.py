"""Pack complete search receipts first, splitting oversized pages with their URL."""

import re
from hashlib import sha256
from itertools import accumulate

from langchain_core.messages import HumanMessage, SystemMessage

from deep_research.prompts import compress_research_human_message

INPUT_TARGET = 60_000
_PAGE = re.compile(r"(?m)(?=^--- SOURCE \d+: .*? ---\r?\nURL: https?://)")
_BATCH = "当前只整理这一批材料。保留各项事实对应的完整 URL、条件和例外，不推断其他批次的内容。"


def cost(text):
    # Local estimate for mixed prose, CJK and URLs. Include message framing.
    return 8 + (len(text.encode("utf-8")) + 2) // 3


def split_receipt(body, limit):
    if cost(body) <= limit:
        yield body
        return
    sections = _PAGE.split(body)
    for section in sections:
        if not section.strip() or section.strip() == "Search results:":
            continue
        if cost(section) <= limit:
            yield section
            continue
        header, marker, rest = section.partition("SUMMARY:\n")
        if not marker:
            header, rest = "", section
        header += marker
        remaining = limit - cost(header)
        if remaining < 4:
            raise ValueError("Source header exceeds compression budget")
        while rest:
            length = min(len(rest), 3 * remaining)
            while cost(header + rest[:length]) > limit:
                length //= 2
            yield header + rest[:length]
            rest = rest[length:]


def batches(system, topic, receipts):
    prefix = [SystemMessage(content=system), HumanMessage(content="研究子任务：" + topic)]
    suffix = [HumanMessage(content=compress_research_human_message)]
    limit = INPUT_TARGET - sum(cost(m.content) for m in prefix + suffix)
    if sum(cost(body) for body in receipts) <= limit:
        yield [*prefix, *(HumanMessage(content=body) for body in receipts), *suffix]
        return
    prefix.append(HumanMessage(content=_BATCH))
    limit -= cost(_BATCH)
    if limit < 16:
        raise ValueError("Task instructions exceed compression budget")
    current = []
    used = 0
    for body in receipts:
        for part in split_receipt(body, limit):
            size = cost(part)
            if current and used + size > limit:
                yield [*prefix, *current, *suffix]
                current, used = [], 0
            current.append(HumanMessage(content=part))
            used += size
    if current:
        yield [*prefix, *current, *suffix]


def split_batch(messages):
    """Split a repeatedly failing batch into two smaller inputs with source headers."""
    prefix_size = 3 if messages[2].content == _BATCH else 2
    prefix = messages[:prefix_size]
    if prefix_size == 2:
        prefix = [*prefix, HumanMessage(content=_BATCH)]
    bodies = [message.content for message in messages[prefix_size:-1]]
    limit = max(64, sum(map(cost, bodies)) // 2)
    try:
        parts = [part for body in bodies for part in split_receipt(body, limit)]
    except ValueError:
        return []
    if len(parts) < 2:
        return []
    sizes = [cost(part) for part in parts]
    midpoint = sum(sizes) / 2
    boundary = min(
        enumerate(accumulate(sizes[:-1]), start=1),
        key=lambda item: abs(item[1] - midpoint),
    )[0]
    return [
        [*prefix, *(HumanMessage(content=part) for part in group), messages[-1]]
        for group in (parts[:boundary], parts[boundary:])
    ]


def batch_id(messages):
    digest = sha256()
    for message in messages:
        data = message.content.encode("utf-8")
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)
    return digest.hexdigest()
