"""Choose contiguous excerpts without changing the source archive or trusting note text."""
from collections import defaultdict
import re
from urllib.parse import urlsplit

from deep_research.research_requirements import extract_urls, normalized_url


def _terms(text):
    # Keep identifiers (flags, API names) intact and match overlapping Chinese pairs.
    words = re.findall(r"[a-z0-9_][a-z0-9_.-]{2,}", text.lower())
    return {word.rstrip(".") for word in words} | set(re.findall(r"(?=([\u4e00-\u9fff]{2}))", text))


def _references(text):
    """Use numbered citations for relevance only. Every URL still needs an accepted record."""
    labels = {}
    hints = defaultdict(set)
    for line in text.splitlines():
        urls = extract_urls(line)
        for url in urls:
            hints[normalized_url(url)].update(_terms(line.replace(url, "")))
        if urls and (label := re.match(r"\s*\[(\d+)\]", line)):
            labels[label[1]] = normalized_url(urls[0])
    for match in re.finditer(r"\[(\d+)\]", text):
        if url := labels.get(match[1]):
            start = match.start()
            hints[url].update(_terms(text[max(0, start - 240):start].split("\n")[-1]))
    return hints


def _rank(records, state, cited):
    notes = [_references(note) for note in state.get("notes", []) if isinstance(note, str)]
    topic = re.sub(r"https?://\S+", "", state.get("user_requirements") or state.get("research_brief", ""))
    terms = _terms(topic)
    groups = defaultdict(list)
    preferred = set()
    for item in records:
        url = normalized_url(item["url"])
        parts = urlsplit(url)
        matches = [i for i, note in enumerate(notes) if url in note]
        hints = set(cited.get(url, ()))
        if not hints:
            for i in matches:
                hints.update(notes[i][url])
        # Documentation paths and product-name matches are ranking signals, never proof.
        host = parts.hostname or ""
        document = host.startswith(("docs.", "developer.", "api.")) or "/docs/" in parts.path
        relevance = len(terms & _terms((item.get("title") or "") + " " + parts.path))
        score = (bool(terms & set(host.split("."))), document, len(matches), relevance,
                 item["body_kind"] == "raw_content")
        priority = (bool(item.get("section_id")), item.get("retrieval") == "specified_url",
                    url in cited, bool(matches))
        if any(priority[:3]):
            preferred.add(url)
        group = matches[0] if matches else host
        groups[priority, group].append((score, item, hints or terms))

    # Interleave independent tasks (or sites without task notes) inside each priority.
    ranked = []
    for (priority, _), group in groups.items():
        group.sort(key=lambda row: row[0], reverse=True)
        for position, (score, item, hints) in enumerate(group):
            ranked.append(((priority, -position, score), item, hints))
    ranked.sort(key=lambda row: row[0], reverse=True)
    # Distinct versions of one cited page must not displace another citation.
    seen, primary, versions = set(), [], []
    for _, item, hints in ranked:
        url = normalized_url(item["url"])
        (versions if url in seen else primary).append((item, hints))
        seen.add(url)
    return primary + versions, len(preferred)


def _window(text, size, hints):
    if not hints or size >= len(text):
        return 0
    # Prefer the earliest window on ties. Do not join spans or invent offsets.
    def score(start):
        hits = hints & _terms(text[start:start + size])
        return sum(1 + min(24, len(word)) + 12 * bool(re.search(r"[._-]", word)) for word in hits)

    last = len(text) - size
    starts = range(0, last, max(1, size // 2))
    return max([*starts, last], key=score)


def _base_windows(records, limit, state, cited):
    ranked, preferred_count = _rank(records, state, cited)
    # Aim for 2,000 characters per page, down to 800 for long bibliographies.
    count = max(1, min(limit // 800, max(limit // 2000, preferred_count)))
    available = sum(len(item["text"]) for item, _ in ranked[:count])
    while available < limit and count < len(ranked):
        available += len(ranked[count][0]["text"])
        count += 1
    selected = ranked[:count]
    sizes = {}
    remaining = limit
    for index in sorted(range(len(selected)), key=lambda i: len(selected[i][0]["text"])):
        size = min(len(selected[index][0]["text"]), remaining // (len(selected) - len(sizes)))
        sizes[index] = size
        remaining -= size
    result = []
    for index, (item, hints) in enumerate(selected):
        size = sizes[index]
        start = _window(item["text"], size, hints)
        result.append((item, start, size))
    return result


def _line_bounds(text, start, end):
    """Include nearby line boundaries without absorbing an entire minified page."""
    margin = 320
    left = text.rfind("\n", max(0, start - margin - 1), start)
    if left >= 0 or start <= margin:
        start = left + 1
    if end and text[end - 1] != "\n":
        right = text.find("\n", end, end + margin + 1)
        if right >= 0:
            end = right
        elif len(text) - end <= margin:
            end = len(text)
    return start, end


def allocate_excerpts(records, limit, state, report):
    """Keep the original claim windows, spending background space on cited context."""
    if limit <= 0:
        return []
    if sum(len(item["text"]) for item in records) <= limit:
        return [(item, 0, len(item["text"])) for item in records]
    cited = _references(report)
    windows = _base_windows(records, limit, state, cited)
    if not cited:
        return windows

    claims, background = [], []
    for index, (item, _, _) in enumerate(windows):
        if normalized_url(item["url"]) in cited:
            claims.append(index)
        elif not item.get("section_id") and item.get("retrieval") != "specified_url":
            background.append(index)
    if not claims or not background:
        return windows

    available = sum(windows[i][2] for i in background)

    def extend(index, start, end):
        nonlocal available
        item, _, size = windows[index]
        extra = end - start - size
        if extra <= available:
            windows[index] = item, start, end - start
            available -= extra

    # Reserve short boundary repairs before spending on larger overlaps.
    for index in claims:
        item, start, size = windows[index]
        extend(index, *_line_bounds(item["text"], start, start + size))

    # Both rankings reference the same records. Distinct captures of one URL
    # (including sections of the same document) must never share offsets.
    if state.get("_writer_ranges"):
        # Targeted revisions see the previous draft's citation windows, which
        # may differ substantially from the independent condition selection.
        seen = {(row["url"], row["body_sha256"]): row for row in state["_writer_ranges"]}
        writing = {}
        for item in records:
            row = seen.get((item["url"], item["body_sha256"]))
            if row and item["start"] <= row["start"] < row["end"] <= item["end"]:
                writing[id(item)] = (row["start"] - item["start"], row["end"] - item["start"])
    else:
        writing = {id(item): (start, start + size)
                   for item, start, size in _base_windows(records, limit, state, {})}
    for index in claims:
        item, start, size = windows[index]
        if id(item) not in writing:
            continue
        left, right = writing[id(item)]
        end = start + size
        if left < end and start < right:
            lo, hi = min(start, left), max(end, right)
            extend(index, lo, hi)
            extend(index, *_line_bounds(item["text"], lo, hi))

    # Finish nearly complete citations before keeping uncited background.
    # Prefer the smallest gaps, spending at most one base window per page.
    gaps = []
    for index in claims:
        item, _, size = windows[index]
        gap = len(item["text"]) - size
        if 0 < gap <= min(size, 2000):
            gaps.append((gap, index))
    for gap, index in sorted(gaps):
        if gap > available:
            break
        extend(index, 0, len(windows[index][0]["text"]))

    # The citation can move the best match away from the passage used by the
    # writer. Buy the entire intervening span, never stitch two excerpts.
    bridges = []
    for index in claims:
        item, start, size = windows[index]
        if id(item) in writing:
            left, right = writing[id(item)]
            if right <= start or start + size <= left:
                lo, hi = min(start, left), max(start + size, right)
                bridges.append((hi - lo - size, index, lo, hi))
    for cost, index, lo, hi in sorted(bridges):
        if cost > available:
            break
        extend(index, lo, hi)

    for index in background:
        item, start, size = windows[index]
        kept = min(available, size)
        windows[index] = item, start, kept
        available -= kept
    return [window for window in windows if window[2]]
