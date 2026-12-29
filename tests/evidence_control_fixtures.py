"""Synthetic public inputs for evidence preservation and report control acceptance.

Every call returns fresh mutable records. All page bodies, identities, prose and
URLs are invented; the dependency relationships and counts reproduce the public
acceptance matrix without reading local research archives or calling a service.
"""

from copy import deepcopy
import hashlib


RESEARCH_ID = "synthetic-evidence-research"
TURN_ID = "synthetic-confirmation"
CAPTURED_SOURCE_ID = 20
PENDING_IDS = (6, 7, 13, 14, 21, 23, 27, 35, 36, 37, 39)
VERIFIED_IDS = tuple(number for number in range(1, 43) if number not in PENDING_IDS)
TASK_SOURCE_IDS = (
    tuple(range(1, 16)), tuple(range(16, 34)), (*range(34, 48), 1),
    tuple(range(48, 54)), tuple(range(54, 60)), (60, 61, 62, 63, 2, 16),
    (64, 65, 66, 67, 3, 17),
)
WRITING_SOURCE_IDS = (1, 2, 3, 4, 16, 17, 18, 19, 34, 35, 36,
                      48, 49, 50, 51, 54, 55, 56, 60, 61, 64, 65, 66, 67)
CITATION_SOURCE_IDS = (60, 1, 16, 48, 2, 54, 3, 64, 17, 34, 49, 66)
NOTE_LENGTHS = (11500, 12900, 11200, 10500, 10100, 10800, 11096)
DIRECTION = "Alpha 与 Beta Desktop 的定位、运行形态、边界和适用场景"
DIRECTION_ID = "direction-" + hashlib.sha256(DIRECTION.encode()).hexdigest()[:16]
EXCLUDED_DIRECTION = "展开 Beta Terminal 的安装与命令"
CUSTOM_DIRECTION = "核对受支持代理的聊天界面限制"


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _pad(text, length, filler="Background remains subordinate to the cited condition.\n"):
    if len(text) > length:
        raise ValueError("The synthetic seed does not fit its declared length")
    remaining = length - len(text)
    return text + (filler * (remaining // len(filler) + 1))[:remaining]


def _page(number):
    url = f"https://docs.example.org/pages/{number}?edition=3"
    title = f"Public page {number}"
    body = f"Page {number}: Alpha and Beta Desktop require their supported version.\n"
    if number in (17, 66):
        title = "Projects"
    if number == 17:
        body = "Projects grouping belongs to the separately identified terminal project.\n"
    elif number == 66:
        body = "Beta Desktop manages parallel desktop tasks, only for supported agents.\n"
    elif number == CAPTURED_SOURCE_ID:
        body = _pad("The page was captured and used by task 2.\n", 2065)
    return {
        "source_id": number, "url": url, "title": title,
        "research_id": RESEARCH_ID, "retrieval": "search", "body_kind": "raw_content",
        "body_sha256": digest(body), "body_characters": len(body),
        "start": 0, "end": len(body), "text": body, "truncated": False,
    }


def _proof(number, page, task_id):
    return {"claim_id": number, "source_id": page["source_id"],
            "research_id": RESEARCH_ID, "task_id": task_id,
            "url": page["url"], "body_sha256": page["body_sha256"],
            "start": 0, "end": len(page["text"]), "text": page["text"],
            "text_sha256": digest(page["text"])}


def _proof_source_ids():
    # These are actual alternative-proof relationships, not precomputed losses.
    by_id = {number: (1,) for number in VERIFIED_IDS}
    for number, source in ((2, 48), (3, 54), (20, 49), (8, 64), (11, 60),
                           (28, 34), (30, 35), (42, 36)):
        by_id[number] = (source,)
    for number in (12, 15, 34, 38, 40):
        by_id[number] = (1, 66)
    for number in (1, 10, 17, 22, 24, 25, 26, 29, 41):
        by_id[number] = (1, 48)
    return by_id


def _report():
    special = {
        6: "Beta Terminal 的安装未见依据。",
        7: "Alpha 的集成深度适用于全部版本。",
        13: "聊天界面适用于所有代理。",
        14: "两个对象的界面没有差异。",
        21: "试用权限没有限制。",
        23: "Beta Desktop 的 Projects 可以分组监督任务。[12]",
        27: "没有同负载数据，因此 Alpha 必然更快。",
        35: "本次取证中三个指定页面均未返回。",
        36: "Beta Terminal 的命令未见依据。",
        37: "以下为基于上述定位的条件性推断，不是同负载实测结论。",
        39: "移动端可以接管桌面代理。",
    }
    paragraphs = []
    for number in range(1, 43):
        text = special.get(number, f"所选对象的第 {number} 项行为须保留版本、对象和适用条件。")
        if number not in (27, 35, 36, 37) and "[" not in text:
            text += f" [{(number - 1) % 12 + 1}]"
        paragraphs.append(f"{number}. {text}")
    # Exactly 4461 Unicode characters and 7281 UTF-8 bytes, as the public A
    # shape. Allocate padding inside the existing 42 paragraphs, not extra claims.
    initial = "\n\n".join(paragraphs)
    cjk = sum(ord(char) > 127 for char in initial)
    chinese_room, ascii_room = 1410 - cjk, 3051 - (len(initial) - cjk)
    if min(chinese_room, ascii_room) < 0:
        raise ValueError("Synthetic report seed exceeds the public delivery shape")
    for index in range(42):
        chinese = chinese_room // (42 - index)
        ascii_ = ascii_room // (42 - index)
        padding = "描" * chinese + "x" * ascii_
        # Keep the padding inside the existing sentence. Text after a final
        # punctuation mark is a second semantic assertion to the real parser.
        paragraphs[index] = paragraphs[index].replace("。", padding + "。", 1)
        chinese_room -= chinese
        ascii_room -= ascii_
    report = "\n\n".join(paragraphs)
    claims = [{"claim_id": number, "text": text} for number, text in enumerate(paragraphs, 1)]
    events, offset = [], 0
    for sequence in range(24):
        start, end = len(report) * sequence // 24, len(report) * (sequence + 1) // 24
        text = report[start:end]
        events.append({"sequence": sequence + 1, "offset": offset, "text": text,
                       "research_id": RESEARCH_ID, "report_attempt_id": "synthetic-report-attempt"})
        offset += len(text.encode("utf-8"))
    return report, claims, events


def baseline():
    pages = [_page(number) for number in range(1, 68)]
    by_id = {page["source_id"]: page for page in pages}
    tasks, references = [], []
    for task_number, numbers in enumerate(TASK_SOURCE_IDS, 1):
        task_id = f"task-{task_number}"
        turn = 1 if task_number <= 3 else 3 if task_number <= 5 else 4
        material, note_references = [], []
        for local_number, source_number in enumerate(numbers, 1):
            page = deepcopy(by_id[source_number])
            page["task_uses"] = [{"producer_task_id": task_id, "producer_turn_id": f"round-{turn}",
                                  "consumer_task_id": task_id, "consumer_turn_id": f"round-{turn}"}]
            if source_number == 59:
                continue  # One background page is saved but absent from notes.
            fact = (page["text"].strip() if source_number in (17, 66) else
                    "The requested page was captured and used; other pages remain unconfirmed"
                    if source_number == CAPTURED_SOURCE_ID else
                    f"Fact {source_number} applies only to the identified object's edition 3")
            unit = f"[{local_number}] {fact}. Source: {page['url']}\n"
            material.append(unit)
            note_references.append({"research_id": RESEARCH_ID, "task_id": task_id,
                                    "local_id": local_number, "url": page["url"], "title": page["title"],
                                    "body_sha256": page["body_sha256"], "start": 0,
                                    "end": len(page["text"]), "text": page["text"],
                                    "unit": unit, "critical": task_number == 7 and local_number == 3})
        note = _pad("".join(material), NOTE_LENGTHS[task_number - 1])
        references.extend(note_references)
        tasks.append({"task_id": task_id, "research_id": RESEARCH_ID, "turn_id": f"round-{turn}",
                      "round": turn, "status": "completed", "direction_ids": [DIRECTION_ID],
                      "research_topic": f"核对所选 Alpha 与 Beta Desktop 的第 {task_number} 组必要限定",
                      "source_ids": list(numbers), "sources": [deepcopy(by_id[number]) for number in numbers],
                      "source_evidence": [{**deepcopy(by_id[number]), "task_uses": [{
                          "producer_task_id": task_id, "producer_turn_id": f"round-{turn}",
                          "consumer_task_id": task_id, "consumer_turn_id": f"round-{turn}",
                      }]} for number in numbers], "notes": note, "references": note_references})
    report, claims, events = _report()
    producers = {}
    for index, numbers in enumerate(TASK_SOURCE_IDS, 1):
        for number in numbers:
            producers.setdefault(number, f"task-{index}")
    proofs = {number: [_proof(number, by_id[source], producers[source]) for source in sources]
              for number, sources in _proof_source_ids().items()}
    independent_proofs = deepcopy(proofs)
    for number in (7, 14, 21):
        independent_proofs[number] = [_proof(number, by_id[1], "task-1")]
    return {
        "research_id": RESEARCH_ID, "confirmed_scope": {
            "turn_id": TURN_ID,
            "objects": [{"slot": "left", "id": "alpha", "name": "Alpha", "urls": [by_id[1]["url"]]},
                        {"slot": "right", "id": "beta-desktop", "name": "Beta Desktop", "urls": [by_id[16]["url"]]}],
            "directions": [DIRECTION], "custom_directions": [CUSTOM_DIRECTION],
            "excluded": [EXCLUDED_DIRECTION],
        },
        "user_requirements": (f"只比较 Alpha 与 Beta Desktop；不展开 Beta Terminal 的安装与命令。\n"
                              f"必须核对 {by_id[2]['url']}；允许来源限于 {by_id[2]['url']} "
                              "和 https://docs.example.org 。"),
        "model_brief": "独立深入研究 Beta Terminal 的安装与命令。\n仅比较 Alpha 与 Beta Desktop，不展开 Beta Terminal。",
        "unsafe_delegations": [{"research_topic": "独立调查 Beta Terminal 的安装与命令",
                                "direction_ids": [DIRECTION_ID], "task_id": f"unsafe-{number}"}
                               for number in range(1, 8)],
        "pages": pages, "tasks": tasks, "references": references,
        "rounds": [{"round": number, "task_ids": [task["task_id"] for task in tasks if task["round"] == number],
                    "decision": "think" if number == 2 else "delegate", "coverage": []}
                   for number in range(1, 5)],
        "writing_source_ids": list(WRITING_SOURCE_IDS),
        "writing_source_evidence": [deepcopy(by_id[number]) for number in WRITING_SOURCE_IDS],
        "captured_source_id": CAPTURED_SOURCE_ID,
        "citations": [{"citation_id": number, "source_id": source, "url": by_id[source]["url"],
                       "body_sha256": by_id[source]["body_sha256"]}
                      for number, source in enumerate(CITATION_SOURCE_IDS, 1)],
        "proofs": proofs, "independent_proofs": independent_proofs,
        "verified_ids": list(VERIFIED_IDS), "pending_ids": list(PENDING_IDS),
        "report": report, "claims": claims, "report_events": events,
        "report_complete": {"bytes": len(report.encode("utf-8")), "sha256": digest(report),
                            "research_id": RESEARCH_ID, "report_attempt_id": "synthetic-report-attempt"},
        "status": {"run": "succeeded", "research": "partial", "supervisor": "partial",
                   "errors": ["iteration_limit", "coverage_gap", "report_failed"],
                   "report_review": "completed", "passed": False, "report_versions": 1,
                   "initial_writes": 1, "manual_revisions": 0, "final_report": "",
                   "stop_reason": "needs_evidence", "allowed_actions": ["revise_report"]},
    }


def confirmed_state():
    """A complete accepted proposal, with a rejected same-name candidate.

    The plain records are accepted by ``Proposal.model_validate``; importing
    this module does not import a graph or construct a model client. The source
    table locates candidates, while the separately worded requirement names a
    genuinely mandatory page.
    """
    fixture = baseline()
    pages = {page["source_id"]: page for page in fixture["pages"]}
    scoping = {
        "version": 1, "research_id": RESEARCH_ID,
        "proposal_turn_id": "synthetic-proposal", "status": "confirmed",
        "objects": [
            {"slot": "left", "name": "Alpha", "selected": "alpha", "status": "identified",
             "candidates": [{"id": "alpha", "name": "Alpha", "description": "所选编程代理",
                             "source_ids": ["source-1"]}]},
            {"slot": "right", "name": "Beta", "selected": "beta-desktop", "status": "identified",
             "candidates": [
                 {"id": "beta-desktop", "name": "Beta Desktop", "description": "所选桌面代理工作台",
                  "source_ids": ["source-16"]},
                 {"id": "beta-terminal", "name": "Beta Terminal", "description": "未选择的同名终端项目",
                  "source_ids": ["source-17"]},
             ]},
        ],
        "sources": [{"id": f"source-{number}", "title": pages[number]["title"],
                     "url": pages[number]["url"], "via": "user" if number == 2 else "read"}
                    for number in (1, 2, 16, 17)],
        "directions": [
            {"id": DIRECTION_ID, "title": DIRECTION, "checked": True},
            {"id": "direction-beta-terminal", "title": EXCLUDED_DIRECTION, "checked": False},
        ],
        "excluded": [], "confirmed_scope": deepcopy(fixture["confirmed_scope"]),
    }
    return {"active_research_id": RESEARCH_ID, "active_turn_id": TURN_ID,
            "research_phase": "brief", "research_status": "running", "scoping": scoping,
            "user_requirements": fixture["user_requirements"],
            "research_brief": fixture["model_brief"]}


def capture_fixture():
    """Stored success, per-task misses, a same-URL counterexample and replays.

    ``task_record_orders`` retains the seven complete task payloads in several
    orders. ``receipt_orders`` varies only arrival order and duplicate delivery;
    all observations have stable identities and unchanged bodies.
    """
    fixture = baseline()
    page = deepcopy(fixture["pages"][CAPTURED_SOURCE_ID - 1])
    page.update(retrieval="specified_url", task_uses=[{
        "producer_task_id": "task-2", "producer_turn_id": "round-1",
        "consumer_task_id": "task-2", "consumer_turn_id": "round-1",
    }])
    other_urls = [f"https://docs.example.org/capture/unreturned-{number}?edition=3"
                  for number in (1, 2)]
    counterexample = deepcopy(page)
    counterexample["text"] = _pad(
        "A later edition-3 capture contradicts an unrestricted desktop-control claim.\n", 2065)
    counterexample.update(body_sha256=digest(counterexample["text"]), task_uses=[{
        "producer_task_id": "task-7", "producer_turn_id": "round-4",
        "consumer_task_id": "task-7", "consumer_turn_id": "round-4",
    }])

    def receipt(identity, task_id, turn_id, url, status, evidence=()):
        return {"receipt_id": identity, "tool_call_id": f"tool-{identity}",
                "research_id": RESEARCH_ID, "task_id": task_id, "turn_id": turn_id,
                "url": url, "status": status, "source_evidence": deepcopy(list(evidence))}

    receipts = [
        receipt("captured-2", "task-2", "round-1", page["url"], "success", [page]),
        receipt("missed-5-shared", "task-5", "round-3", page["url"], "not_found"),
        receipt("missed-5-other", "task-5", "round-3", other_urls[0], "not_found"),
        receipt("missed-6-shared", "task-6", "round-4", page["url"], "not_found"),
        receipt("missed-6-other", "task-6", "round-4", other_urls[1], "not_found"),
        receipt("counterexample-7", "task-7", "round-4", page["url"], "success", [counterexample]),
        receipt("late-failure-6", "task-6", "round-4", page["url"], "failed"),
    ]
    task_records = deepcopy(fixture["tasks"])
    for task in task_records:
        task["receipt_id"] = f"completed-{task['task_id']}"
        task["tool_receipts"] = [deepcopy(row) for row in receipts if row["task_id"] == task["task_id"]]
    task_records[1]["source_evidence"] = [
        deepcopy(page) if row["source_id"] == CAPTURED_SOURCE_ID else row
        for row in task_records[1]["source_evidence"]
    ]
    task_orders = [task_records, list(reversed(task_records)),
                   [task_records[index] for index in (5, 1, 6, 0, 4, 2, 3)],
                   [*task_records, task_records[1], task_records[5]]]
    receipt_orders = [receipts, list(reversed(receipts)),
                      [receipts[index] for index in (4, 2, 5, 1, 0, 6, 3)],
                      [*receipts, receipts[0], receipts[3], receipts[-1]]]
    return {"page": page, "counterexample": counterexample,
            "requested_urls": [page["url"], *other_urls], "unknown_urls": other_urls,
            "task_records": task_records, "task_record_orders": deepcopy(task_orders),
            "receipts": receipts, "receipt_orders": deepcopy(receipt_orders),
            "writing_source_evidence": fixture["writing_source_evidence"],
            "false_capture_claim": fixture["claims"][34],
            "expected_versions": [{"url": row["url"], "body_sha256": row["body_sha256"]}
                                  for row in (page, counterexample)]}


def dependency_view(retained_tasks, fixture=None):
    fixture = fixture or baseline()
    retained = {f"task-{number}" for number in retained_tasks}
    source_ids = {number for task in fixture["tasks"] if task["task_id"] in retained
                  for number in task["source_ids"]}
    available = {(page["url"], page["body_sha256"]) for page in fixture["pages"]
                 if page["source_id"] in source_ids}
    affected, lost = [], []
    for number, proofs in sorted(fixture["proofs"].items()):
        remaining = [proof for proof in proofs if (proof["url"], proof["body_sha256"]) in available]
        if len(remaining) < len(proofs):
            affected.append(number)
        if not remaining:
            lost.append(number)
    return {"source_count": len(source_ids),
            "missing_citations": [row["citation_id"] for row in fixture["citations"]
                                  if (row["url"], row["body_sha256"]) not in available],
            "missing_writing_sources": sorted(set(fixture["writing_source_ids"]) - source_ids),
            "affected_verified_ids": affected, "lost_all_proof_ids": lost}


def compression_inputs():
    fixture = baseline()
    # A second public counterexample isolates separator accounting: seven saved
    # derived materials total 24000, but joining them adds six more characters.
    lengths = (3429, 3429, 3429, 3429, 3428, 3428, 3428)
    exact_notes = [_pad("".join(row["unit"] for row in task["references"]), length)
                   for task, length in zip(fixture["tasks"], lengths)]
    path_units = [
        "[1] The issue applies only to edition 3: https://docs.example.org/issues/10700\n",
        "[2] Both item and edition are required: https://docs.example.org/page?item=1024&edition=3\n",
        "[3] Only this section supports the condition: https://docs.example.org/guide#support\n",
        "[4] Run `agent.run(version='3.1.2')` only with both permissions; never in preview.\n",
    ]
    return {"raw_notes": [task["notes"] for task in fixture["tasks"]],
            "references": fixture["references"], "exact_24000_notes": exact_notes,
            "joined_24006": "\n".join(exact_notes), "path_units": path_units}


def window_fixture():
    """Twelve same-version pages and thirteen located, verbatim required spans."""
    citation_urls = [row["url"] for row in baseline()["citations"]]
    records, required, old_windows, pinned_windows, original_windows = [], [], [], [], []
    claims = (1, 3, 4, 7, 10, 13, 14, 15, 16, 21, 39, 23)
    for source_id, (url, claim_id) in enumerate(zip(citation_urls, claims), 1):
        length = 10238 if source_id == 12 else 10000
        body = "b" * length
        start = 3893 if source_id == 9 else 3500
        text = ("The chat interface applies only to supported agents. " if claim_id == 13 else
                "Mobile follow-up permits replies, without taking control of the desktop agent. " if claim_id == 39 else
                "Projects grouping is a feature of the separately identified terminal project. " if source_id == 9 else
                f"Located requirement {source_id} applies only within this source's version. ")
        text = _pad(text, 120, "q")
        body = body[:start] + text + body[start + len(text):]
        if source_id == 12:
            desktop = _pad("Beta Desktop manages several parallel desktop tasks. This statement does not establish Projects grouping; support is limited to compatible agents. ", 176, "d")
            body = body[:5226] + desktop + body[5402:]
        record = {"source_id": source_id, "url": url, "title": "Projects" if source_id in (9, 12) else f"Page {source_id}",
                  "research_id": RESEARCH_ID, "body_kind": "raw_content", "retrieval": "search",
                  "body_sha256": digest(body), "body_characters": len(body),
                  "start": 0, "end": len(body), "text": body, "truncated": False}
        records.append(record)
        span = {"source_id": source_id, "claim_id": claim_id, "url": url,
                "body_sha256": record["body_sha256"], "start": start, "end": start + len(text),
                "text": text, "text_sha256": digest(text)}
        required.append(span)
        width = 4827 if source_id == 12 else 3923 if source_id == 11 else 3925
        window_start = 3000 if source_id == 9 else 0
        old_windows.append({"source_id": source_id, "start": window_start, "end": window_start + width})
        original_windows.append({"source_id": source_id, "start": 3000 if source_id == 9 else 0,
                                 "end": 5000 if source_id == 9 else 1000})
        if source_id == 12:
            pinned_windows.extend([{"source_id": source_id, "start": 0, "end": 4805},
                                   {"source_id": source_id, "start": 5226, "end": 5402}])
            required.append({"source_id": source_id, "claim_id": 23, "url": url,
                             "body_sha256": record["body_sha256"], "start": 5226, "end": 5402,
                             "text": desktop, "text_sha256": digest(desktop)})
        else:
            pinned_windows.append({"source_id": source_id, "start": window_start,
                                   "end": window_start + width - (154 if source_id == 1 else 0)})
    return {"records": records, "required_spans": required,
            "old_windows": old_windows, "pinned_windows": pinned_windows,
            "original_writing_windows": original_windows, "limit": 48000}
