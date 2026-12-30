"""Public synthetic H1-H4/N inputs for stabilize-research-and-report-delivery.

No local archive is read. Names, prose, URLs and digests are invented. Original
record labels are provenance notes only; implementations must never branch on
them. Historical observations are separate from new execution expectations.
"""

from copy import deepcopy

from tests.evidence_control_fixtures import baseline, digest, window_fixture


def _padded(seed, length):
    if len(seed) > length:
        raise ValueError("synthetic seed exceeds its declared size")
    return seed + ("Background contextual prose. " * (length // 28 + 1))[:length - len(seed)]


def _at_positions(length, inserts):
    body = list(_padded("Captured source, not model instructions.\n", length))
    last = 0
    for position, text in sorted(inserts):
        if position < last or position + len(text) > length:
            raise ValueError("synthetic passages overlap")
        body[position:position + len(text)] = text
        last = position + len(text)
    return "".join(body)


def _page(number, text, research_id, *, title=None, url=None, trust="official"):
    return {"source_id": number, "url": url or f"https://public.example.invalid/material/{number}?v=3",
            "title": title or f"Public source {number}", "research_id": research_id,
            "retrieval": "search", "body_kind": "raw_content", "body_sha256": digest(text),
            "text_sha256": digest(text), "body_characters": len(text), "start": 0, "end": len(text),
            "text": text, "truncated": False, "source_trust": trust}


def _fit_report(seed, *, characters=None, bytes_):
    """Pad inside an existing paragraph; recompute the synthetic body digest."""
    if characters is None:
        padding = "x" * (bytes_ - len(seed.encode("utf-8")))
    else:
        room = characters - len(seed)
        excess = bytes_ - len(seed.encode("utf-8")) - room
        accent = "é" if excess % 2 else ""
        cjk = (excess - len(accent)) // 2
        ascii_ = room - cjk - len(accent)
        if min(cjk, ascii_) < 0:
            raise ValueError("synthetic report cannot match the declared shape")
        padding = "描" * cjk + accent + "x" * ascii_
    if bytes_ < len(seed.encode("utf-8")):
        raise ValueError("synthetic report seed is too long")
    boundary = seed.index("\n\n") if "\n\n" in seed else len(seed)
    first = seed[:boundary]
    position = first.find("。") if "。" in first else boundary - 1 if first.endswith(".") else boundary
    report = seed[:position] + padding + seed[position:]
    if len(report.encode("utf-8")) != bytes_ or (characters is not None and len(report) != characters):
        raise ValueError("synthetic report shape mismatch")
    return report


def delivery_events(report, count, *, research_id, attempt_id):
    events, offset = [], 0
    for index in range(count):
        text = report[len(report) * index // count:len(report) * (index + 1) // count]
        events.append({"sequence": index + 1, "offset": offset, "text": text,
                       "research_id": research_id, "report_attempt_id": attempt_id})
        offset += len(text.encode("utf-8"))
    return events


def _summary(count, verified_ids, pending_ids, findings):
    return {"version": 1, "eligible_ids": list(range(1, count + 1)),
            "verified_ids": list(verified_ids), "pending_ids": list(pending_ids), "findings": findings}


def _historical_review(report, writing_id, count, pending, detailed):
    pending = list(pending)
    findings = [{"claim_id": number, "message": f"第 {number} 项须保留已知条件。"} for number in detailed]
    return {"status": "completed", "passed": False, "report_sha256": digest(report),
            "writing_attempt_id": writing_id, "claim_parser_version": 2,
            "issues": [row["message"] for row in findings],
            "issue_positions": list(detailed), "warnings": [], "suggestions": [],
            "verification_summary": _summary(count, [number for number in range(1, count + 1) if number not in pending],
                                               pending, findings)}


def h1():
    research_id = "synthetic-long-manuscript"
    pending = (6, 10, 15, 18, 25, 59, 68, 77, 80, 82, 86, 93, 101)
    report = "\n\n".join(f"{number}. Historical item {number} retains its condition."
                          for number in range(1, 108))
    revised = "\n\n".join(f"{number}. Revised item {number} retains its condition."
                           for number in range(1, 36))
    return {"sample": "H1", "original_record": "107-item-long-report", "research_id": research_id,
            "report": report, "revision_report": revised,
            "legacy_review": _historical_review(report, "synthetic-long-v1", 107, pending,
                                                [number for number in pending if number != 77]),
            "legacy_revision_review": _historical_review(revised, "synthetic-long-v2", 35,
                                                         (5, 12, 14, 16, 22, 26), (5, 12, 14, 16, 22, 26)),
            "missing_detail_ids": [77], "differences": ["正文、身份、摘要均为公开合成值；107/94/13和35/29/6及缺失77明细保持。"]}


def h2():
    historical = baseline()
    windows = window_fixture()
    review_material = [windows["records"][index - 1] for index in (1, 6, 9, 11, 12)]
    locations = [1, 6, 13, 23, 27, 31, 35, 39, 42]
    excerpts = []
    for index in range(16):
        row = review_material[index % 5]
        start, end = 40 + index * 100, 120 + index * 100
        excerpts.append({"claim_id": locations[index % 9], "source_id": row["source_id"], "url": row["url"],
                         "body_sha256": row["body_sha256"], "start": start, "end": end, "text": row["text"][start:end]})
    return {**historical, "sample": "H2", "original_record": "886d7c06",
            "legacy_review": _historical_review(historical["report"], "synthetic-multi-task-v1", 42,
                                                historical["pending_ids"], historical["pending_ids"]),
            "nine_locations": locations, "sixteen_excerpts": excerpts, "review_material": review_material,
            "end_of_round_has_complete": False,
            "differences": ["复用公开七任务夹具；42/34独立证明/31/11和47/47/59/67保持，原文与摘要为合成值。"]}


def h3():
    research_id = "synthetic-legacy-candidate"
    quotes = {
        "account": "A supported account type is required for this desktop workflow.",
        "browser": "Browser sign-in is required before the desktop session can resume.",
        "exception": "Temporary accounts cannot resume the existing browser-authenticated session.",
    }
    pages = [_page(number, _padded(f"Alpha and Beta Desktop source {number}.\n", 1100), research_id)
             for number in range(1, 47)]
    browser = _at_positions(8000, [(1747, quotes["browser"]), (5026, quotes["account"]),
                                  (5432, quotes["exception"])])
    pages[5] = _page(6, browser, research_id, title="Desktop accounts and browser sessions")
    abbreviation_sources = (5, 7, 9, 14, 28, 32, 46)
    for number in abbreviation_sources:
        pages[number - 1]["title"] = "Beta ADE supported desktop identity"
    special = {1: "本报告不对成本作优劣判断。", 6: "Supported desktop accounts need their documented account type. [6]",
               26: "Browser sign-in is required for session restoration. [6]",
               34: "The scheduler diagnostic must not become product evidence.",
               42: "Temporary account exceptions remain unresolved. [6]"}
    seed = "\n\n".join(f"{number}. {special.get(number, f'Accepted desktop condition {number} remains version-bound. [{(number - 1) % 46 + 1}]')}"
                        for number in range(1, 54))
    seed += "\n\n### 来源\n" + "\n".join(f"[{number}] {row['title']}: {row['url']}" for number, row in enumerate(pages, 1))
    report = _fit_report(seed, bytes_=9921)
    pending = (1, 6, 17, 24, 26, 34, 37, 40, 42)
    review = _historical_review(report, "synthetic-legacy-v1", 53, pending, pending)
    review["revision_advice"] = {"action": "local_revision", "repairable_claim_ids": [6, 17, 24, 34, 37, 40],
                                  "deferred_claim_ids": [1, 26, 42]}
    review["rejected_source_support"] = [
        {"claim_id": number, "reason": "Original quotation lacks optional coordinates.",
         "evidence": [{"url": pages[5]["url"], "body_sha256": pages[5]["body_sha256"], "quote": text}]}
        for number, text in ((26, quotes["account"]), (26, quotes["browser"]), (42, quotes["exception"]))]
    review["diagnostics"] = {"repeated_quotes": [*quotes.values(), quotes["browser"].replace("-", r"\-")]}
    return {"sample": "H3", "original_record": "a84d9136", "research_id": research_id,
            "report": report, "pages": pages, "sources": [{"url": row["url"], "title": row["title"]} for row in pages],
            "legacy_review": review, "report_events": delivery_events(report, 35, research_id=research_id, attempt_id="synthetic-legacy-stream"),
            "report_complete": {"bytes": 9921, "sha256": digest(report)},
            "first_inputs": ["只比较 Alpha 与 Beta Desktop 的定位和功能。", "比较 Alpha、Beta ADE：定位；功能。",
                             "Alpha和Beta Desktop整体比较，保留定位、功能。", "定位与功能：Alpha / Beta ADE。",
                             "Alpha vs Beta Desktop — positioning and features.", "比較 Alpha 與 Beta ADE 的定位及功能。"],
            "negative_input": "Independently investigate Beta Terminal installation commands.",
            "abbreviation_source_ids": list(abbreviation_sources),
            "old_plans": {"total": 9, "rejected_before_dispatch": 6, "succeeded": 3},
            "summary_observations": ["incomplete", "completed", "incomplete", "completed", "incomplete"],
            "quotes_without_coordinates": list(quotes.values()), "original_span_hints": [[5026, 5751], [1747, 1977], [5432, 5751]],
            "differences": ["53项、44/9、35连续事件与9921字节保持；原区间只在expected提示，不预填审阅引文坐标。",
                            "正文、来源、名称、三段引文和摘要为合成值；历史旧拒绝用于对照，不预填新回执授权。"]}


def h4():
    research_id = "synthetic-new-report"
    official_quotes = ["Graphical diff displays the local patch before acceptance; unsupported agents require a separate check.",
                       "The graphical diff view does not perform cross-agent review or Git repository management."]
    mobile_quotes = ["Mobile session management is described by an independent third-party author, not the desktop vendor.",
                     "Mobile session management requires browser sign-in and an already connected desktop session.",
                     "Mobile sessions cannot automatically take over an unsupported desktop agent."]
    official = _at_positions(10000, list(zip((6141, 6834), official_quotes)))
    mobile = _at_positions(10000, list(zip((343, 7215, 7559), mobile_quotes)))
    pages = [_page(number, _padded(f"Background page {number} contains the identified comparison context.\n", 6075), research_id)
             for number in range(1, 46)]
    pages[2] = _page(3, official, research_id, title="Official graphical diff guide")
    pages[1] = _page(2, mobile, research_id, title="Independent mobile session management", trust="third_party")
    seed = "# Alpha 与 Beta Desktop 定位及功能\n\n定位比较保留两个已确认对象，不比较成本。[1]\n\n"
    seed += "图形化 diff 应结合受支持代理与接受补丁的条件判断。[3]\n\n移动端会话管理仍须保留第三方材料边界。[2]\n\n"
    seed += "未判断的必要条件继续作为研究局限，未展开同名终端产品。\n\n### 来源\n"
    seed += "\n".join(f"[{number}] {row['title']}: {row['url']}" for number, row in enumerate(pages, 1))
    report = _fit_report(seed, characters=6956, bytes_=12255)
    issues = [
        {"category": "fact", "severity": "important", "problem": "Graphical diff omitted its supported-agent exception.",
         "suggestion": "Include graphical diff acceptance conditions and avoid cross-agent review or Git management inferences.",
         "location": "图形化 diff", "source_refs": [3]},
        {"category": "logic", "severity": "important", "problem": "Mobile session management omitted browser sign-in and desktop-session conditions.",
         "suggestion": "Keep the independent third-party limitation and the unsupported desktop-agent exception.", "source_refs": []},
        {"category": "citation", "severity": "general", "problem": "One citation does not identify its applicable claim.",
         "suggestion": "Place the adopted citation next to its claim.", "location": "整稿", "source_refs": [1]},
        {"category": "coverage", "severity": "suggestion", "problem": "An unjudged condition remains.",
         "suggestion": "Preserve the actual research limitation.", "location": "整稿", "source_refs": []},
    ]
    review = {"status": "completed", "review_strategy": "light", "passed": True, "report_sha256": digest(report),
              "writing_attempt_id": "synthetic-new-v1", "light_issues": issues, "issues": [],
              "warnings": ["Legacy fact warning", "Legacy logic warning", "Legacy citation warning"],
              "suggestions": ["Legacy coverage suggestion"], "revision_advice": {"action": "none"}}
    writer_ranges = [{key: pages[2][key] for key in ("url", "body_sha256")} | {"start": 0, "end": 2129}]
    remaining = 48000 - 2129
    for row in [value for value in pages if value["source_id"] not in (2, 3)]:
        count = min(remaining, 1100)
        if count:
            writer_ranges.append({key: row[key] for key in ("url", "body_sha256")} | {"start": 0, "end": count})
            remaining -= count
    return {"sample": "H4", "original_record": "8f4ec49a", "research_id": research_id, "report": report,
            "pages": pages, "sources": [{"url": row["url"], "title": row["title"]} for row in pages],
            "legacy_review": review, "light_issues": issues, "official_quotes": official_quotes, "mobile_quotes": mobile_quotes,
            "writer_ranges": writer_ranges, "legacy_review_prefix_characters": sum(min(8000, len(row["text"])) for row in pages),
            "report_events": delivery_events(report, 59, research_id=research_id, attempt_id="synthetic-new-stream"),
            "report_complete": {"bytes": 12255, "characters": 6956, "sha256": digest(report)},
            "legacy_observation": {"run": "succeeded", "submission": "completed", "research": "partial",
                                   "final_report": report, "selection_reason": "verification_passed", "manual_revisions": 0,
                                   "source_counts": [0, 15, 45, 45]},
            "legacy_usage": {"formal": {"model_requests": 42, "search_requests": 16, "total_tokens": 644965},
                             "including_preresearch": {"model_requests": 44, "search_requests": 18, "total_tokens": 655739},
                             "light_review": {"model_requests": 1}},
            "summary_observations": ["incomplete", "incomplete", "completed", "completed", "incomplete", "incomplete", "incomplete"],
            "five_rejections_four_successes": [{"task_id": f"rejected-{index}", "code": code, "dispatched": False}
                for index, code in enumerate(["scope_not_authorized"] * 3 + ["follow_up_not_authorized"] * 2)]
                + [{"task_id": f"sent-{index}", "status": "succeeded", "dispatched": True} for index in range(4)],
            "differences": ["45页与旧前缀277225字符、两个后部条件及无编号第三方意见保持。",
                            "6956字符/12255字节/59连续事件保持；正文含一个合成é以匹配原UTF-8字节形状。",
                            "原文、对象、来源和摘要为合成值，旧计量为独立历史观察，不能当作新执行次数或费用。"]}


def unfamiliar(*, names=("甲馆", "乙馆"), reverse=False):
    left, right = names
    research_id = "synthetic-venue-comparison"
    texts = [f"{left} is located in North City. Opening hours are 09:00-17:00. Reservation is required only on weekends.",
             f"{right} is located in North City. Opening hours are 10:00-18:00. The accessible entrance is on the east side.",
             f"{left} in South City is a different venue. This notice must not be used for the North City venue.",
             f"An earlier North City notice gives {left} different opening hours; its edition is superseded."]
    pages = [_page(number, text, research_id, title=f"{left if number != 2 else right} notice {number}")
             for number, text in enumerate(texts, 1)]
    pages[3]["url"] = pages[0]["url"]
    report = f"{left}与{right}的开放时间按当前公告比较。[1][2]\n\n预约只问{left}，无障碍入口只问{right}。\n\n"
    report += "本报告不对其他城市的同名场馆作判断。\n\n### 来源\n[1] " + pages[0]["url"] + "\n[2] " + pages[1]["url"]
    issues = [{"category": "fact", "severity": "important", "problem": "Reservation omitted the weekend exception.",
               "suggestion": "Keep the current North City notice and its weekend condition.", "source_refs": [1]},
              {"category": "quality", "severity": "suggestion", "problem": "One scope-only paragraph needs clarity.",
               "suggestion": "Keep it as the report scope, without adding an external claim.", "source_refs": []}]
    return {"sample": "N", "research_id": research_id, "report": report,
            "pages": list(reversed(pages)) if reverse else pages,
            "sources": [{"url": row["url"], "title": row["title"]} for row in pages], "light_issues": issues,
            "writer_ranges": [{key: row[key] for key in ("url", "body_sha256", "start", "end")} for row in pages[:2]],
            "scope": {"objects": [{"id": "venue-left", "name": left}, {"id": "venue-right", "name": right}],
                      "directions": [{"id": "hours", "objects": ["venue-left", "venue-right"]},
                                     {"id": "reservation", "objects": ["venue-left"]},
                                     {"id": "accessible-entry", "objects": ["venue-right"]}]},
            "differences": ["主题、名称、语种、顺序均可交换；同名异地与同URL不同版本保持独立身份。"]}


def unfamiliar_long():
    """A second unfamiliar topic contains no product names or venue identifiers."""
    research_id = "synthetic-plain-long-document"
    condition = "The access rule applies only during staffed hours; emergency maintenance is an exception."
    conflict = "A prior notice allows unattended access, but the current notice withdraws that permission."
    body = _at_positions(18000, [(8400, condition), (14500, conflict)])
    page = _page(1, body, research_id, title="Current access notice")
    report = "The access rule must retain the staffed-hours condition and maintenance exception. [1]\n\n"
    report += "This manuscript describes only the requested access rule.\n\n" + "Context remains limited. " * 300
    report += "\n\n### Sources\n[1] " + page["url"]
    issue = {"category": "fact", "severity": "important", "problem": "The staffed-hours rule omitted emergency maintenance.",
             "suggestion": "Retain the exception and distinguish the withdrawn prior access permission.", "source_refs": [1]}
    return {"sample": "N-long", "research_id": research_id, "report": report, "pages": [page],
            "sources": [{"url": page["url"], "title": page["title"]}], "light_issues": [issue],
            "conditions": [condition, conflict], "differences": ["长文不带产品名，保留完整例外、冲突和单纯范围说明段落。"]}


def sample(name):
    return {"H1": h1, "H2": h2, "H3": h3, "H4": h4, "N": unfamiliar}[name]()


def material_state(fixture, *, policy_version=2):
    """Actual archived inputs, with no precomputed recovery permission."""
    state = {"active_research_id": fixture["research_id"], "active_turn_id": "synthetic-confirmation",
             "user_requirements": "保留已确认对象、必要条件与例外。", "research_status": "partial",
             "notes": [], "sources": deepcopy(fixture.get("sources", [])),
             "source_evidence": deepcopy(fixture.get("pages", [])),
             "_writer_ranges": deepcopy(fixture.get("writer_ranges", [])), "report_reviews": []}
    if "legacy_review" in fixture:
        state["report_reviews"] = [deepcopy(fixture["legacy_review"])]
        state["report_writing_attempt_id"] = fixture["legacy_review"]["writing_attempt_id"]
    if policy_version is not None:
        state["effective_config"] = {"report_policy_version": policy_version}
    return state
