"""Choose contiguous excerpts without changing the source archive or trusting note text."""
from collections import defaultdict
import re
from urllib.parse import urlsplit

from deep_research.research_requirements import extract_urls, normalized_url
from deep_research.review_batches import citation_urls


def source_key(item):
    """Offsets are meaningful only within one exact capture."""
    return item["url"], item["body_sha256"]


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


def _merge_ranges(ranges):
    merged = []
    for left, right in sorted(ranges):
        if merged and left <= merged[-1][1]:
            merged[-1] = merged[-1][0], max(merged[-1][1], right)
        else:
            merged.append((left, right))
    return merged


def _range_size(ranges):
    return sum(right - left for left, right in ranges)


def _shares(capacities, limit):
    """Max-min fair shares, redistributing what short pages do not consume."""
    sizes = {}
    for key in sorted(capacities, key=capacities.get):
        sizes[key] = min(capacities[key], limit // (len(capacities) - len(sizes)))
        limit -= sizes[key]
    return sizes


def _new_passage(text, seen, size, terms):
    """Score only unseen text. A cross-language query can have no literal hits."""
    options = []
    start = 0
    for left, right in [*seen, (len(text), len(text))]:
        if left > start:
            count = min(left - start, size)
            lo = start + _window(text[start:left], count, terms)
            hi = lo + count
            matches = terms & _terms(text[lo:hi])
            options.append((sum(min(len(t), 24) for t in matches), count, -lo, lo, hi))
        start = right
    return max(options)[-2:]


def _page_windows(text, size, hints, pinned, previous, query):
    """Preserve writing ranges, with a separate bounded lookup beyond the first view."""
    if not size:
        return []
    if size >= len(text):
        return [(0, len(text))]
    result = []
    remaining = size
    if query is not None:
        # A saturated batch must still be able to rotate in unseen text.
        # Prefer to retain the complete writer passage alongside the lookup.
        count = max(size - _range_size(pinned), (size + 2) // 3)
        span = _new_passage(text, previous, count, _terms(query))
        result.append(span)
        remaining -= span[1] - span[0]
    for left, right in pinned:
        if not remaining:
            break
        count = min(remaining, right - left)
        start = left + _window(text[left:right], count, hints)
        result.append((start, start + count))
        remaining -= count
    # Score the claim's own terms, not all other claims citing this page.
    # Never join disjoint passages under a single Source ID.
    while remaining:
        seen = _merge_ranges(result)
        span = _new_passage(text, seen, remaining, hints)
        result.append(span)
        remaining -= span[1] - span[0]
    return _merge_ranges(result)


def batch_windows(records, limit, claims, labels, writer_ranges, queries):
    """Allocate against the full selected archives, independently for each request."""
    cited = defaultdict(set)
    all_terms = set()
    for claim in claims:
        terms = _terms(claim["text"])
        all_terms.update(terms)
        for url in citation_urls(claim["text"], labels):
            cited[url].update(terms)
    pinned = defaultdict(list)
    for row in writer_ranges:
        key = source_key(row)
        if (item := records.get(key)) and item["start"] <= row["start"] < row["end"] <= item["end"]:
            pinned[key].append((row["start"] - item["start"], row["end"] - item["start"]))
    pinned = {key: _merge_ranges(pinned[key]) for key in records}
    lengths = {key: len(item["text"]) for key, item in records.items()}

    def allocate(targets):
        # Preserve the actual writer selections and leave a minimum share to
        # every other citation. On a lookup, pool the rest for queried pages.
        floors = {key: min(n, max(_range_size(pinned[key]), 800)) for key, n in lengths.items()}
        sizes = _shares(floors, limit)
        for group in (targets, lengths):
            free = limit - sum(sizes.values())
            if free <= 0:
                break
            extra = _shares({k: lengths[k] - sizes[k] for k in group}, free)
            for key, size in extra.items():
                sizes[key] += size
        return sizes

    sizes = allocate([])
    hints = {key: cited.get(normalized_url(key[0]), all_terms) for key in records}
    initial = {key: _page_windows(item["text"], sizes[key], hints[key], pinned[key], [], None)
               for key, item in records.items()}
    targets = {key: queries[key] for key, item in records.items()
               if key in queries and item["body_kind"] == "raw_content" and sizes[key] < lengths[key]}
    if not targets:
        return initial
    sizes = allocate(targets)
    return {key: _page_windows(item["text"], sizes[key], hints[key], pinned[key], initial[key], targets.get(key))
            for key, item in records.items()}


def allocate_required_excerpts(records, limit, required_spans, protected_ranges=(), *, hints=None):
    """Reserve complete necessary ranges before allocating any background.

    Callers validate provenance and dependency groups. This allocator never
    cuts a pinned range to fit a fair share, and it never joins distant text as
    a single passage. Offsets returned here are relative to each stored record.
    """
    records = sorted(records, key=lambda item: (
        item["url"], item["body_sha256"], item["start"], item["end"]))
    pins = defaultdict(list)
    for span in [*protected_ranges, *required_spans]:
        start, end = span.get("start"), span.get("end")
        candidates = [index for index, item in enumerate(records)
                      if source_key(item) == source_key(span) and type(start) is int and type(end) is int
                      and item["start"] <= start < end <= item["end"]]
        if not candidates:
            raise ValueError("required_range_unavailable")
        # Prefer an existing larger capture; overlapping archive copies do not
        # manufacture a new continuous capture or consume a second pin budget.
        index = max(candidates, key=lambda value: (len(records[value]["text"]), -records[value]["start"]))
        item = records[index]
        pins[index].append((start - item["start"], end - item["start"]))
    for index in range(len(records)):
        pins[index] = _merge_ranges(pins[index])
    floors = {index: _range_size(pins[index]) for index in range(len(records))}
    if sum(floors.values()) > limit:
        raise ValueError("required_evidence_budget")
    capacities = {index: len(item["text"]) - floors[index] for index, item in enumerate(records)}
    extras = _shares(capacities, max(0, limit - sum(floors.values())))
    windows = []
    for index, item in enumerate(records):
        size = floors[index] + extras[index]
        terms = _terms((hints or {}).get(source_key(item), ""))
        for start, end in _page_windows(item["text"], size, terms, pins[index], [], None):
            windows.append((item, start, end - start))
    return windows


def _archive_context(text, start, end, terms, available):
    """Search the entire stored page, including hits far outside the visible range."""
    if len(text) - end + start <= available:
        return 0, len(text)
    width = min(available, 1200)
    if width < 80:
        return start, end
    choices = []
    for left, right in ((0, start), (end, len(text))):
        for position in range(left, right, width // 2):
            stop = min(position + width, right)
            hits = terms & _terms(text[position:stop])
            if hits:
                lo, hi = _line_bounds(text, position, stop)
                lo, hi = max(left, lo), min(right, hi)
                if hi - lo > available:
                    lo, hi = position, stop
                choices.append((sum(len(term) for term in hits), hi - lo, -position, lo, hi))
    return max(choices)[-2:] if choices else (start, end)


def revisit_excerpts(windows, report, queries, protected=None):
    """Fund a new view from ordinary background only. Never join distant text."""
    cited = _references(report)
    background, targets = [], []
    for i, (item, _, _) in enumerate(windows):
        key = item["url"], item["body_sha256"]
        if key in queries:
            if item["body_kind"] == "raw_content":
                targets.append(i)
        elif (key != protected and normalized_url(item["url"]) not in cited
              and not item.get("section_id") and item.get("retrieval") != "specified_url"):
            background.append(i)
    remaining = sum(windows[i][2] for i in background)
    for i in targets:
        item, start, size = windows[i]
        end = start + size
        terms = _terms(queries[item["url"], item["body_sha256"]])
        lo, hi = _archive_context(item["text"], start, end, terms, remaining)
        union_size = max(end, hi) - min(start, lo)
        if union_size - size <= remaining:
            windows[i] = item, min(start, lo), union_size
            remaining -= union_size - size
        else:
            # Separate Source ID and line numbering preserve the true offset.
            windows.append((item, lo, hi - lo))
            remaining -= hi - lo
    for i in background:
        item, start, size = windows[i]
        kept = min(remaining, size)
        windows[i] = item, start, kept
        remaining -= kept
    return [row for row in windows if row[2]]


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

    # A command can occur in the selected passage only as a reference. Its
    # definition often lives near the first use on the same archived page.
    commands = set(re.findall(r"(?<![\w-])--[a-zA-Z][\w-]{2,}", report))
    for index in claims:
        item, start, size = windows[index]
        if not available or item["body_kind"] != "raw_content":
            continue
        body = item["text"]
        hints = cited[normalized_url(item["url"])]
        for command in sorted(commands):
            if not (_terms(command) & hints):
                continue
            position = body.find(command)
            if position < 0 or start <= position < start + size:
                continue
            lo = min(start, max(0, position - 160))
            hi = max(start + size, min(len(body), position + len(command) + 240))
            extend(index, lo, hi)
            _, start, size = windows[index]

    for index in background:
        item, start, size = windows[index]
        kept = min(available, size)
        windows[index] = item, start, kept
        available -= kept
    return [window for window in windows if window[2]]
