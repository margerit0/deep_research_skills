"""Verify bounded visibility and literal offsets independently of model judgments."""

import hashlib
from copy import deepcopy

from deep_research import source_evidence
from deep_research.evidence_selection import source_key
from deep_research.report_review import SourcePassage, source_anchor, source_excerpt
from deep_research.review_batches import plan_batches, related_sources
from deep_research.source_evidence import (
    batch_evidence,
    capture_source_evidence,
    record_source_evidence,
    report_evidence,
    review_archive,
    revision_evidence,
)


def materials(bodies):
    with capture_source_evidence() as rows:
        for i, body in enumerate(bodies, 1):
            record_source_evidence(f"https://guide.test/{i:02}", {"raw_content": body})
    report = "\n### 来源\n" + "\n".join(f"[{i}] {r['url']}" for i, r in enumerate(rows, 1))
    return {"sources": [{"url": r["url"]} for r in rows], "source_evidence": rows}, report


def visible_rows(view, ids):
    rows = [r for i, r in enumerate(view["sources"], 1) if i in ids]
    assert all(not r["text"] for i, r in enumerate(view["sources"], 1) if i not in ids)
    assert all(r["text"] and "task_uses" not in r for r in rows)
    assert sum(len(r["text"]) for r in rows) <= source_evidence.WRITER_LIMIT
    return rows


def test_saturated_bibliography_does_not_evict_the_passages_used_by_the_writer():
    bodies = ["Introduction\n" + "." * 8300 + f"\n条件 {i} 仅适用于室内。\n" for i in range(24)]
    state, bibliography = materials(bodies)
    claims = [{"claim_id": i, "text": f"Introduction 第{i}项只适用于室内 [{i}]。"} for i in range(1, 25)]
    report = "\n".join(c["text"] for c in claims) + bibliography
    state["_writer_ranges"] = [
        {"url": row["url"], "body_sha256": row["body_sha256"], "start": row["end"] - 2000, "end": row["end"]}
        for row in state["source_evidence"]
    ]
    original = deepcopy(state)
    whole = report_evidence(state, report)["sources"]
    assert len(whole) == 24 and sum(len(r["text"]) for r in whole) == 48000
    assert all("仅适用于室内" not in r["text"] for r in whole)
    archive = review_archive(state, report)
    groups = plan_batches(claims, archive["labels"], archive["sources"], [])
    for batch, selected in groups:
        view, ids = batch_evidence(state, archive, batch, selected)
        assert not view["omitted_writer_ranges"]
        rows = visible_rows(view, ids)
        for claim in batch:
            i = claim["claim_id"] - 1
            assert any(r["text"].endswith(f"条件 {i} 仅适用于室内。\n") for r in rows)
        assert revision_evidence(state, report, batch) == rows
    assert state == original


def test_recheck_rotates_unseen_text_even_with_no_background_and_preserves_real_anchor(monkeypatch):
    monkeypatch.setattr(source_evidence, "WRITER_LIMIT", 6000)
    late = "late_setting is available only in the paid edition."
    body = "Start\n" + " " * 9200 + "\n" + late + "\n" + " " * 2500
    state, bibliography = materials([body, "b" * 8000, "c" * 8000])
    first = state["source_evidence"][0]
    # Offsets are relative to the retrieved document, even for an archive
    # that does not start at the beginning of that document.
    prefix = "A preceding paragraph.\n"
    first.update(start=len(prefix), end=len(prefix + body), body_characters=len(prefix + body),
                 body_sha256=hashlib.sha256((prefix + body).encode()).hexdigest(), truncated=True)
    for item in state["source_evidence"]:
        item["retrieval"] = "specified_url"
    claims = [{"claim_id": 1, "text": "开关只对特定版本开放。[1][2][3]"}]
    archive = review_archive(state, claims[0]["text"] + bibliography)
    selected = {1, 2, 3}
    before, ids = batch_evidence(state, archive, claims, selected)
    assert not any(late in row["text"] for row in visible_rows(before, ids))
    after, ids = batch_evidence(state, archive, claims, selected, queries={source_key(first): "late_setting"})
    assert after["omitted_writer_ranges"] and selected <= ids
    visible_rows(after, ids)
    n = next(i for i in ids if late in after["sources"][i - 1]["text"])
    row = after["sources"][n - 1]
    line = row["text"].splitlines().index(late) + 1
    anchor = source_anchor(SourcePassage(source_id=n, start_line=line, end_line=line), after, "", "stop")
    assert anchor["start"] == (prefix + body).index(late)
    assert source_excerpt(anchor, archive) == late + "\n"
    assert anchor["body_sha256"] == first["body_sha256"]
    assert all(row["truncated"] for row in after["sources"])


def test_lookup_does_not_substitute_a_new_version_or_an_unaccepted_page(monkeypatch):
    monkeypatch.setattr(source_evidence, "WRITER_LIMIT", 4000)
    state, bibliography = materials(["a" * 10000])
    page = state["source_evidence"][0]
    with capture_source_evidence() as other:
        record_source_evidence(page["url"], {"raw_content": "Only in a later version."})
        record_source_evidence("https://outside.test/", {"raw_content": "Never accepted."})
    state["source_evidence"].extend(other)
    claims = [{"claim_id": 1, "text": "Later version [1]"}]
    archive = review_archive(state, claims[0]["text"] + bibliography)
    assert len(archive["sources"]) == 2
    selected = {1, 2}
    view, ids = batch_evidence(state, archive, claims, selected, queries={source_key(page): "only later"})
    rows = visible_rows(view, ids)
    assert {source_key(r) for r in rows} == {source_key(page)}
    assert not any("later" in r["text"] for r in rows)
    assert batch_evidence(state, archive, claims, selected, queries={(page["url"], "stale"): "later"}) == (
        batch_evidence(state, archive, claims, selected)
    )


def test_late_citation_is_addressable_even_when_neither_global_window_includes_it():
    state, bibliography = materials(["a" * 3000 for _ in range(70)])
    claims = [{"claim_id": 1, "text": "见第七十页 [70]。"}]
    report = claims[0]["text"] + bibliography
    url = state["sources"][-1]["url"]
    assert url in report_evidence(state, report)["missing_source_text"]
    assert url in report_evidence(state)["missing_source_text"]
    archive = review_archive(state, report)
    batch, selected = plan_batches(claims, archive["labels"], archive["sources"], [])[0]
    view, ids = batch_evidence(state, archive, batch, selected)
    assert [r["url"] for r in visible_rows(view, ids)] == [url]


def test_uncited_comparison_heading_selects_both_sides_of_the_section():
    state, bibliography = materials(["Data set " + str(i) for i in range(5)])
    archive = review_archive(state, bibliography)
    claims = [{"claim_id": 1, "text": "## 1. 独立运行或服务器编排"}]
    claims += [{"claim_id": n + 1, "text": f"材料说明 [{n}]。"} for n in range(1, 6)]
    related = related_sources(claims, archive["labels"], archive["sources"])
    assert related[1] >= {1, 5}
    assert related[2] == {1}


def test_comparison_heading_reads_nested_subsections_until_next_peer():
    state, bibliography = materials(["Data set " + str(i) for i in range(5)])
    archive = review_archive(state, bibliography)
    claims = [{"claim_id": 1, "text": "## 1. 独立运行或服务器编排"},
              {"claim_id": 2, "text": "### 甲\n\n工作流 [1]。"},
              {"claim_id": 3, "text": "### 乙\n\n并发编排 [2]。"},
              {"claim_id": 4, "text": "## 2. 性能 [3]。"},
              {"claim_id": 5, "text": "无关正文 [4]。"}]
    related = related_sources(claims, archive["labels"], archive["sources"])
    assert related[1] == {1, 2}
