"""Synthetic S research input: 43 URLs, 44 bodies, four completed tasks.

This is an equivalent reproducible input, not a copy of private historical runs.
"""

from copy import deepcopy
import hashlib

from deep_research.research_budget import profile_snapshot

def capture(url, text, title):
    digest = hashlib.sha256(text.encode()).hexdigest()
    return {"url": url, "title": title, "research_id": "coverage-research", "retrieval": "search",
            "body_kind": "raw_content", "body_sha256": digest, "body_characters": len(text),
            "start": 0, "end": len(text), "text": text, "text_sha256": digest, "truncated": False}


def scope_sample(topic="tools", *, benchmark_required=False):
    software = topic == "tools"
    names = ("工具甲", "工具乙") if software else ("场馆甲", "场馆乙")
    dimension = "代理编排" if software else "预约规则"
    subject = "subagent" if software else "group_booking"
    term = "子代理" if software else "团体预约"
    texts = [
        f"{names[0]}的{dimension}说明：{term}由本机构直接提供，仅适用当前稳定版本。",
        f"| 核对项目 | {names[1]}自身的{dimension} |\n| {term} | 尚不能确认 |\n"
        f"限定：此能力表仅列出{names[1]}自身提供的{term}，不包括外部接入。",
        f"{names[1]}的集成指南：可查看接入方的{term}记录，实际执行由外部接入方完成。"
        f"仅能查看记录，不能据此认定{names[1]}自身提供{term}。",
    ]
    pages = [capture(f"https://research.example.invalid/{topic}/{index}", text,
                     [f"{names[0]}正式说明", f"{names[1]}能力表", f"{names[1]}集成指南"][index])
             for index, text in enumerate(texts)]
    for index in range(3, 43):
        pages.append(capture(f"https://research.example.invalid/{topic}/{index}",
                             (f"{names[index % 2]}背景介绍，没有本次条件。\n" * 100),
                             f"{names[index % 2]}背景文章 {index}"))
    extra = deepcopy(pages[10])
    extra.update(text=extra["text"] + "另一份背景版本。")
    extra = capture(extra["url"], extra["text"], extra["title"])
    dimensions = [dimension] + (["同工作负载速度与成本基准"] if benchmark_required else [])
    requirement = {"id": "comparison", "text": "比较" + "与".join(names) + "的" + "、".join(dimensions),
                   "object_ids": ["object-a", "object-b"], "dimensions": dimensions}
    scope = {"version": 1, "research_id": "coverage-research", "objects": [
        {"id": "object-a", "name": names[0], "urls": [pages[1]["url"]]},
        {"id": "object-b", "name": names[1], "urls": [pages[2]["url"]]}],
        "directions": [requirement], "required_pages": [],
        "locator_pages": [pages[1]["url"], pages[41]["url"]],
        "excluded": [], "excluded_objects": []}
    tasks = []
    for index in range(4):
        owned = pages[index::4]
        if index == 2:
            owned = [*owned, extra]
        tasks.append({"task_id": f"scope-task-{index}", "research_id": "coverage-research",
                      "round": 1 if index < 3 else 2, "status": "completed",
                      "tool_call_id": f"scope-call-{index}", "direction_ids": ["comparison"],
                      "object_ids": ["object-a", "object-b"], "dimensions": dimensions,
                      "research_topic": requirement["text"], "result": {
                          "sources": owned, "source_evidence": owned,
                          "compressed_research": "已保存正文。\n" + "\n".join(
                              f"[{i + 1}] {page['url']}" for i, page in enumerate(owned))}})
    state = {"research_id": "coverage-research", "research_iterations": 3,
             "research_constraints": {"required_skills": [], "allowed_source_urls": None,
                                      "accepted_scope": scope},
             "sources": pages, "source_evidence": [*pages, extra], "task_records": tasks,
             "effective_config": {"report_policy_version": 2, "research_budget": profile_snapshot("standard")},
             "user_requirements": requirement["text"]}
    return state, {"dimension": dimension, "subject": subject, "term": term, "names": names}


def sample_finding(state, terms, *, benchmark_only=False):
    from deep_research.research_coverage import visible_materials
    visible = visible_materials(state)
    by_url = {row["url"]: row for row in visible}
    dimension = terms["dimension"]
    support = [{"object_id": object_id, "dimension": dimension, "judgment": "已核对本项可确认范围。",
                "evidence": [by_url[state["sources"][index]["url"]]["id"]]}
               for object_id, index in [("object-a", 0), ("object-b", 2)]
               if state["sources"][index]["url"] in by_url]
    evidence = [{"material_id": by_url[state["sources"][index]["url"]]["id"], "role": role}
                for index, role in [(1, "capability_table"), (2, "integration_guide")]
                if state["sources"][index]["url"] in by_url]
    difference = {"id": "scope-difference", "kind": "conflict", "category": "scope_difference",
                  "object_id": "object-b", "dimension": dimension,
                  "reason": "自身能力与外部集成的适用范围不一致，无法确认必要功能。",
                  "focus": "native_capability", "subject": terms["subject"], "evidence": evidence}
    benchmark = {"id": "extra-benchmark", "kind": "condition", "category": "missing_condition",
                 "object_id": "object-b", "dimension": dimension,
                 "reason": "缺少同工作负载速度与成本基准。", "focus": "comparable_benchmark",
                 "subject": "benchmark", "necessity": "additional"}
    return [{"direction_id": "comparison", "decision_id": "third-round-close", "judgment": "已回答有依据的比较部分。",
             "support": support, "gaps": [benchmark], "conflicts": [] if benchmark_only else [difference]}]
