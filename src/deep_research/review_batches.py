"""Stable groups of related claims without renumbering their source evidence."""

import asyncio
import re

from deep_research.research_requirements import extract_urls, normalized_url

BATCH_SIZE = 8
CONCURRENCY = 2


def _tokens(text):
    return set(re.findall(r"[a-z0-9_./-]{3,}", text.lower())) | set(re.findall(r"(?=([\u4e00-\u9fff]{2}))", text))


def citation_urls(text, labels):
    direct = {labels[n] for n in re.findall(r"\[(\d{1,3})\](?!\()", text) if n in labels}
    return direct.union(normalized_url(url) for url in extract_urls(text))


def related_sources(claims, labels, sources):
    """Find source candidates only. Their relevance never establishes support."""
    by_url = {}
    for index, item in enumerate(sources, 1):
        by_url.setdefault(normalized_url(item["url"]), set()).add(index)
    related = {}
    for claim in claims:
        urls = citation_urls(claim["text"], labels)
        related[claim["claim_id"]] = set().union(*(by_url.get(url, ()) for url in urls))

    # When a sentence inherits the surrounding paragraph's references, use
    # the adjacent cited sentences as well as matching archived text.
    tokens, direct = {}, related.copy()
    for i, claim in enumerate(claims):
        if related[claim["claim_id"]] or not sources:
            continue
        nearby = set().union(*(direct[c["claim_id"]] for c in claims[max(0, i-1):i+2]))
        # A comparison heading may cover several nested subheadings, each
        # merged with a first factual sentence. Stop only at a peer or parent.
        if heading := re.match(r"\s*(#{1,6})\s+", claim["text"]):
            nearby = set()
            remaining = BATCH_SIZE
            for row in claims[i + 1:]:
                if child := re.match(r"\s*(#{1,6})\s+", row["text"]):
                    if len(child[1]) <= len(heading[1]):
                        break
                    remaining = 3
                if remaining and (cited := direct[row["claim_id"]]):
                    nearby.update(cited)
                    remaining -= 1
        if not tokens:
            tokens = {n: _tokens(s["url"] + " " + s["text"]) for n, s in enumerate(sources, 1)}
        words = _tokens(claim["text"])
        matches = sorted(tokens, key=lambda n: -len(words & tokens[n]))
        nearby.update(n for n in matches[:3] if words & tokens[n])
        related[claim["claim_id"]] = nearby or set().union(
            *(by_url.get(url, ()) for url in labels.values())) or set(tokens)
    return related


def plan_batches(claims, labels, sources, supplemental_ids, *, context_claims=None):
    if not claims:
        return []
    related = related_sources(context_claims or claims, labels, sources)

    remaining = {row["claim_id"]: row for row in claims}
    count = (len(claims) + BATCH_SIZE - 1) // BATCH_SIZE
    width, extra = divmod(len(claims), count)
    groups = []
    for index in range(count):
        selected, source_ids = [], set()
        for _ in range(width + int(index < extra)):
            # Stable ties preserve the original order and therefore the cache key.
            cid = max(remaining, key=lambda n: len(related[n] & source_ids) / max(1, len(related[n])))
            selected.append(remaining.pop(cid))
            source_ids.update(related[cid])
        selected.sort(key=lambda item: item["claim_id"])
        groups.append((selected, source_ids.union(supplemental_ids)))
    return groups


async def run_batches(groups, check):
    """Let siblings finish and persist independently. Cancellation closes all readers."""
    semaphore = asyncio.Semaphore(CONCURRENCY)

    async def run(index, group):
        async with semaphore:
            return await check(index, *group)

    results = await asyncio.gather(*(run(i, group) for i, group in enumerate(groups, 1)),
                                   return_exceptions=True)
    for result in results:
        if isinstance(result, BaseException):
            raise result
    return results
