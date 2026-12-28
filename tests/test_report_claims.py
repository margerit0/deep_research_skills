"""Reproduce structural review failures without provider calls or private data."""

import hashlib

import pytest

from deep_research.report_claims import (
    CLAIM_PARSER_VERSION,
    claim_context,
    claim_context_signature,
    legacy_report_claims,
    parse_claims,
    report_body,
    report_claims,
    scope_candidates_to_recheck,
)
from deep_research.report_scope import author_scope_candidate, inline_labels, is_scope_note


def slices(report):
    claims = parse_claims(report)
    assert [c.claim_id for c in claims] == list(range(1, len(claims) + 1))
    assert all(0 <= c.start < c.end <= len(report) for c in claims)
    assert all(a.end <= b.start for a, b in zip(claims, claims[1:]))
    return [report[c.start:c.end] for c in claims]


def classification_record(report):
    return {
        "report_sha256": hashlib.sha256(report.encode()).hexdigest(),
        "claim_parser_version": CLAIM_PARSER_VERSION,
        "claim_locations": [
            {"kind": claim.kind, "start": claim.start, "end": claim.end,
             "sha256": hashlib.sha256(report[claim.start:claim.end].encode()).hexdigest()}
            for claim in parse_claims(report)
        ],
    }


@pytest.mark.parametrize("mode,expected", [
    ("known", []), ("paragraph", [3]), ("missing", [3]), ("position", [3]),
    ("raw_hash", [3]), ("index", [2, 3]), ("parser", [2, 3]), ("report", [2, 3]),
])
def test_scope_classification_is_bound_to_its_saved_parser_and_raw_location(mode, expected):
    report = ("第一项有依据 [1]。\n\n本文仅依据所引地形资料作出判断。\n\n"
              "本文的结论范围以所引水文资料为限。")
    review = classification_record(report)
    if mode == "paragraph":
        review["claim_locations"][2]["kind"] = "paragraph"
    elif mode == "missing":
        review["claim_locations"].pop()
    elif mode == "position":
        review["claim_locations"][2]["start"] += 1
    elif mode == "raw_hash":
        review["claim_locations"][2]["sha256"] = "0" * 64
    elif mode == "index":
        review["claim_locations"][1:3] = reversed(review["claim_locations"][1:3])
    elif mode == "parser":
        review["claim_parser_version"] = CLAIM_PARSER_VERSION - 1
    elif mode == "report":
        review["report_sha256"] = "0" * 64
    assert scope_candidates_to_recheck(report, review) == expected


def test_scope_classification_does_not_add_a_recheck_for_an_ordinary_fact():
    assert scope_candidates_to_recheck("第一项有依据 [1]。", {}) == []


def test_numbered_headings_scope_table_and_bibliography_are_separate():
    scope = (
        "本报告只比较 Alpha Studio 与 Beta 在定位、工作流、生态与扩展、适用场景与限制四个维度的差异"
        "；不比较成本与许可，也不对性能作优劣判断。"
    )
    report = (
        "# 工具对比\n\n## 范围与结论概览\n\n" + scope + "\n\n"
        "| 维度 | Alpha Studio | Beta |\n|:--|--:|--|\n"
        "| 默认行为 | 自动隔离 [1] | 共享 [2] |\n"
        "| 扩展 | 插件 [1]；钩子 [3] | 可选扩展 [4] |\n\n"
        "## 4. 适用场景与限制\n\n只支持本地工作区 [1]。\n\n"
        "### 来源\n[1] https://example.com/one"
    )
    old = legacy_report_claims(report)
    assert scope in old[0]["text"] and "## 4." in old[1]["text"]
    assert slices(report) == [
        scope, "自动隔离 [1]", "共享 [2]", "插件 [1]；", "钩子 [3]", "可选扩展 [4]", "只支持本地工作区 [1]。",
    ]
    claims = parse_claims(report)
    assert claims[0].kind == "scope" and is_scope_note(claims[0].text)
    assert [c.kind for c in claims[1:6]] == ["table"] * 5
    assert "Alpha Studio" in claims[1].text and "默认行为" in claims[1].text
    assert "Beta" in claims[2].text and "共享" in claims[2].text and "隔离" not in claims[2].text
    assert "适用场景与限制" in claims[-1].text
    assert "https://" not in report_body(report)


@pytest.mark.parametrize("heading", [
    "## 1. 甲支持本地运行 [1]",
    "## 2. 角色：执行工具 vs 任务编排器",
    "### 2.3. 甲比乙节省 30%",
    "## Alpha requires additional permissions",
])
def test_substantive_heading_has_its_own_sources_even_before_a_disclaimer(heading):
    scope = "本文仅讨论工作流。"
    report = f"{heading}\n\n{scope}\n\n乙的功能见文档 [2]。"
    first, limitation, fact = parse_claims(report)
    assert first.kind == "heading" and first.text == heading
    assert not report[first.start:first.end].startswith("#")
    assert limitation.kind == "scope" and limitation.text == scope
    assert fact.text == "乙的功能见文档 [2]。"


def test_blank_numbered_headers_and_ordered_list_markers_are_never_claims():
    report = "## 4.\r\n\r\n  1. 🪶 支持 3.14。[1]\r\n  2. 下一项 [2]。\r\n\r\n> 3. 需要批准。\r\n## 5"
    assert slices(report) == ["🪶 支持 3.14。[1]", "下一项 [2]。", "需要批准。"]
    assert all(c.kind == "list" for c in parse_claims(report))


def test_citations_clauses_code_links_and_source_like_subtitles():
    report = (
        "## 来源的限制\n\n"
        "须授权 [1]，单独运行 [2]；无守护进程 [3]。"
        "`echo a。[1]；b` 和 [文档。](https://example.com/v3.14) 均可用 [4]。\n\n"
        "```text\n### Sources\n$ command --flag\n```\n\n"
        "附加要求。[5]\n\n## References\n[1] https://example.com/last"
    )
    assert slices(report) == [
        "须授权 [1]，", "单独运行 [2]；", "无守护进程 [3]。",
        "`echo a。[1]；b` 和 [文档。](https://example.com/v3.14) 均可用 [4]。",
        "```text\n### Sources\n$ command --flag\n```", "附加要求。[5]",
    ]
    assert report_body(report) == report[:report.index("## References")]


def test_independent_first_column_escaped_pipes_and_inline_labels_beyond_table():
    report = (
        "工具 A | 工具 B\n--- | ---\n"
        "格式 `a\\|b` [1] | 格式 c [2]。另需批准 [3]。\n\n"
        "**支持范围。** 仅限本地 [4]。"
    )
    assert slices(report) == ["格式 `a\\|b` [1]", "格式 c [2]。", "另需批准 [3]。", "**支持范围。**", "仅限本地 [4]。"]
    assert inline_labels(report, report_claims(report)) == {4: 5}
    assert "工具 B" in parse_claims(report)[2].text


def test_quoted_table_preserves_the_cell_addresses_and_subjects():
    report = "> | 维度 | 甲 | 乙 |\n> |---|---|---|\n> | 支持 | 是 [1] | 否 [2] |"
    assert slices(report) == ["是 [1]", "否 [2]"]
    first, second = parse_claims(report)
    assert "支持" in first.text and "甲" in first.text
    assert "支持" in second.text and "乙" in second.text


def test_two_value_columns_and_comma_separated_citations_are_not_row_labels_or_facts():
    report = "| 甲 | 乙 |\n|---|---|\n| 5 GB | 10 GB |\n\n两组数据见 [1], [2]， [3]。"
    assert slices(report) == ["5 GB", "10 GB", "两组数据见 [1], [2]， [3]。"]
    first, second, _ = parse_claims(report)
    assert "甲" in first.text and "乙" not in first.text
    assert "乙" in second.text and "甲" not in second.text


@pytest.mark.parametrize("mixed", [
    "本文只比较甲与乙的定位，甲支持离线。", "本文只比较甲更快与乙的工作流。",
    "本报告不比较成本，因为没有实测。", "本报告仅讨论限制 [2]。", "本报告只比较成本；建议优先评估甲。",
    "用户补答称无需联网。", "本次来源未提供同负载的测试。", "若需内网部署，可评估乙。",
    "本报告只比较 Alpha Is Better 与 Beta 的性能。", "本报告比较 Alpha Beats Beta 与 Gamma 的成本。",
])
def test_limits_never_exempt_mixed_or_private_claims(mixed):
    assert not is_scope_note(mixed)
    assert not any(c.kind == "scope" for c in parse_claims(mixed))


def test_claim_keys_do_not_depend_on_prefix_length_and_bind_section_and_repetition():
    report = "# 工具\n\n介绍。重复。重复。"
    original = parse_claims(report)
    changed = parse_claims(report.replace("介绍。", "更长的介绍。多一条。"))
    assert original[1].key == changed[2].key != changed[3].key == original[2].key
    assert original[1].key != parse_claims(report.replace("工具", "指令"))[1].key


def test_read_only_context_stays_in_its_markdown_paragraph_and_table_row():
    report = (
        "甲是 agent 扩展 [1]；乙属于编排层 [2]。不能等同两者。\n\n"
        "另一个独立段落。[3]\n\n"
        "| 维度 | 甲 | 乙 |\n|---|---|---|\n"
        "| 类型 | agent [1] | manager [2] |\n| 成本 | 未知 [1] | 未知 [2] |"
    )
    context = claim_context(report, [3, 4, 5, 7])
    assert [row["claim_id"] for row in context[3]] == [1, 2]
    assert not context[4]
    assert [row["claim_id"] for row in context[5]] == [6]
    assert [row["claim_id"] for row in context[7]] == [8]
    for rows in context.values():
        for row in rows:
            assert report[row["start"]:row["end"]] == row["original"]
            import hashlib
            assert row["sha256"] == hashlib.sha256(row["original"].encode()).hexdigest()
            assert not {"evidence", "source", "passed"} & row.keys()


def test_context_signature_invalidates_changed_premises_without_binding_unrelated_offsets():
    report = "前言。\n\n甲支持本地 [1]。乙与之相同 [2]。\n\n独立结论 [3]。"
    signature = claim_context_signature(report, 3)
    assert signature == claim_context_signature(report.replace("前言", "更长的前言"), 3)
    assert signature != claim_context_signature(report.replace("支持本地", "仅支持服务器"), 3)
    assert claim_context_signature(report, 4) == claim_context_signature(report.replace("支持本地", "仅支持服务器"), 4)


def test_unknown_author_topics_are_candidates_without_changing_any_editable_span(monkeypatch):
    scope = ("本报告只比较部署与连接、并发写入与事务、备份恢复、适用工作负载及限制；"
             "不对性能或成本作优劣判断，也不做无同负载实测的排名。")
    headings = "# 小型团队选型报告\n\n## 范围与判断边界\n"
    report = headings + scope + "甲的说明见文档 [1]。乙的说明见文档 [2]。"
    with monkeypatch.context() as old:
        old.setattr("deep_research.report_claims.author_scope_candidate", lambda _: False)
        before = parse_claims(report)
    after = parse_claims(report)
    assert [report[c.start:c.end] for c in after] == [scope, "甲的说明见文档 [1]。", "乙的说明见文档 [2]。"]
    assert [(c.claim_id, c.start, c.end) for c in before] == [(c.claim_id, c.start, c.end) for c in after]
    assert before[0].kind == "paragraph" and after[0].kind == "scope_candidate"
    assert author_scope_candidate(after[0].text) and not is_scope_note(after[0].text)
    assert before[0].text == headings + scope and after[1].text == headings + before[1].text
    assert before[0].key != after[0].key and before[1].key != after[1].key
    assert before[2].key == after[2].key
