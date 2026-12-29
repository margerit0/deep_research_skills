"""Deterministic provenance, bounds and isolation; no model quality claims."""
import asyncio
import hashlib
import json
from copy import deepcopy
from unittest.mock import AsyncMock

import httpx
import pytest

from deep_research.source_evidence import (
    SOURCE_LIMIT, WRITER_LIMIT, capture_source_evidence, fetch_report_source, merge_source_evidence,
    record_source_evidence, report_evidence, writer_evidence_context, writer_evidence_payload,
)
from deep_research.submission_journal import state_digest


def capture(url, body, **extra):
    with capture_source_evidence() as records:
        record_source_evidence(url, {"title": "Trial", "raw_content": body, **extra})
    return records


def test_exact_source_binding_hash_offsets_and_versions():
    url = "https://example.com/v1/trial?sample=a"
    body = "The target was 20%. Measured gain was 8% only in saline water."
    records = capture(url, body, retrieval="specified_url")
    item = records[0]
    assert item["body_sha256"] == hashlib.sha256(body.encode()).hexdigest()
    assert item["text"] == body[item["start"]:item["end"]] == body
    assert item["retrieval"] == "specified_url" and not item["truncated"]
    assert not merge_source_evidence(records, sources=[{"url": url.replace("v1", "v2")}])
    assert not merge_source_evidence(records, sources=[{"url": url.replace("sample=a", "sample=b")}])
    second = capture(url, "A revised trial contradicts the first.")
    merged = merge_source_evidence(records, records, second, sources=[{"url": url}])
    assert len(merged) == 2


def test_supplement_fetches_only_the_requested_section_and_never_redirects(monkeypatch):
    monkeypatch.setenv("ATLAS_REPORT_SOURCE_ORIGINS", "https://docs.example.com")
    monkeypatch.delenv("TAVILY_HTTPS_PROXY", raising=False)
    original_client = httpx.AsyncClient
    requested = []

    def handle(request):
        requested.append(str(request.url))
        if request.url.path == "/redirect":
            return httpx.Response(302, headers={"Location": "https://other.example.com/"})
        return httpx.Response(200, headers={"Content-Type": "text/html"}, text=(
            "<title>Release notes</title><p>Unrelated note.</p>"
            '<section id="support"><p>Phase II began.</p>'
            '<section id="detail"><p>The build is optional.</p></section></section>'
            "<p>Other section.</p>"
        ))

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original_client(
        transport=httpx.MockTransport(handle), **kwargs,
    ))
    url = "https://docs.example.com/release#support"
    evidence = asyncio.run(fetch_report_source(url))
    assert evidence["url"] == url
    assert evidence["title"] == "Release notes"
    assert evidence["text"] == "Phase II began.\nThe build is optional."
    assert evidence["retrieval"] == "specified_url" and evidence["body_kind"] == "raw_content"
    assert evidence["section_id"] == "support"
    assert evidence["body_sha256"] == hashlib.sha256(evidence["text"].encode()).hexdigest()
    assert asyncio.run(fetch_report_source("https://docs.example.com/redirect")) is None
    assert asyncio.run(fetch_report_source("https://other.example.com/")) is None
    assert requested == ["https://docs.example.com/release", "https://docs.example.com/redirect"]


def test_report_supplement_succeeds_after_five_transient_failures(monkeypatch):
    monkeypatch.setenv("ATLAS_REPORT_SOURCE_ORIGINS", "https://docs.example.com")
    monkeypatch.delenv("TAVILY_HTTPS_PROXY", raising=False)
    monkeypatch.setattr("deep_research.call_retries.asyncio.sleep", AsyncMock())
    requests = []
    client = httpx.AsyncClient

    def handle(request):
        requests.append(request)
        if len(requests) <= 2:
            raise httpx.RemoteProtocolError("interrupted")
        if len(requests) <= 5:
            return httpx.Response(503)
        return httpx.Response(200, text="verified")

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(handle), **kw))
    result = asyncio.run(fetch_report_source("https://docs.example.com/doc"))
    assert len(requests) == 6
    assert result["text"] == "verified"


def test_supplement_fetches_the_named_sphinx_definition(monkeypatch):
    monkeypatch.setenv("ATLAS_REPORT_SOURCE_ORIGINS", "https://docs.example.com")
    monkeypatch.delenv("TAVILY_HTTPS_PROXY", raising=False)
    original_client = httpx.AsyncClient

    def handle(request):
        assert str(request.url) == "https://docs.example.com/library"
        return httpx.Response(200, headers={"Content-Type": "text/html"}, text=(
            '<dl><dt id="first">first()</dt><dd><p>Unrelated prior definition.</p></dd>'
            '<dt id="target">target()</dt><dd><p>Return the current state.</p>'
            '<dl><dt>True</dt><dd><p>The state is active.</p></dd></dl></dd>'
            '<dt id="next">next()</dt><dd><p>Unrelated next definition.</p></dd></dl>'
        ))

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original_client(
        transport=httpx.MockTransport(handle), **kwargs,
    ))
    url = "https://docs.example.com/library#target"
    evidence = asyncio.run(fetch_report_source(url))
    assert evidence["url"] == url
    assert evidence["text"] == "target()\nReturn the current state.\nTrue\nThe state is active."
    assert evidence["section_id"] == "target"
    full_page = asyncio.run(fetch_report_source("https://docs.example.com/library"))
    assert "section_id" not in full_page
    assert asyncio.run(fetch_report_source("https://docs.example.com/library#absent")) is None


def test_source_and_writer_limits_mark_uncovered_text_without_mutating_evidence():
    body = "测" * (SOURCE_LIMIT + 1)
    records = capture("https://example.com/0", "Legacy record")
    records[0].update(text="", end=0, truncated=True)
    records += capture("https://example.com/1", "Short excerpt")
    for index in range(2, 5):
        records += capture(f"https://example.com/{index}", body)
    # A recorded excerpt can start inside the source body.
    records[3].update(start=1, end=SOURCE_LIMIT + 1, task_uses=[{
        "producer_task_id": "a", "producer_turn_id": "turn",
        "consumer_task_id": "b", "consumer_turn_id": "turn",
    }])
    sources = [{"url": item["url"]} for item in records]
    original = deepcopy(records)
    assert records[2]["truncated"] and records[2]["end"] == SOURCE_LIMIT
    context = writer_evidence_context(records, sources)
    payload = json.loads(context[context.index('{'):context.rindex('}') + 1])
    assert payload == writer_evidence_payload(records, sources)
    visible = payload["sources"]
    assert [item["url"] for item in visible] == [item["url"] for item in records[1:]]
    assert all(item["text"] for item in visible)
    assert sum(len(item["text"]) for item in visible) == WRITER_LIMIT
    assert payload["missing_source_text"] == [records[0]["url"]]
    for item in visible[1:]:
        assert item["body_sha256"] == hashlib.sha256(body.encode()).hexdigest()
        assert item["text"] == body[item["start"]:item["end"]]
        assert item["truncated"]
    assert visible[2]["start"] == 1
    sizes = [len(item["text"]) for item in visible[1:]]
    assert max(sizes) - min(sizes) <= 1
    assert records == original


def test_identical_page_fragment_span_does_not_consume_writer_budget_twice():
    url = "https://example.com/guide"
    body = "Complete manual. " * SOURCE_LIMIT
    records = [
        *capture(url, body),
        *capture(url + "#mentions", body),
        *capture(url + "#target", "Return the current state."),
        *capture("https://other.example.com/guide", body),
    ]
    sources = [{"url": item["url"]} for item in records]
    original = deepcopy(records)
    visible = writer_evidence_payload(records, sources)["sources"]
    assert sorted(item["url"] for item in visible) == sorted(records[i]["url"] for i in (0, 2, 3))
    assert next(item for item in visible if item["url"] == records[2]["url"])["text"] == records[2]["text"]
    assert sum(len(item["text"]) for item in visible) == WRITER_LIMIT
    assert records == original


def test_extracted_section_stays_visible_when_earlier_pages_fill_writer_budget():
    url = "https://example.com/library"
    howto = capture("https://example.com/howto", "A relevant fact.\n")[0]
    pages = [
        *capture(url, "a" * SOURCE_LIMIT),
        *capture(url, "b" * SOURCE_LIMIT),
    ]
    section_url = url + "#target"
    legacy = capture(section_url, "target()\nReturn the current state.")[0]
    legacy["task_uses"] = [{
        "producer_task_id": "original", "producer_turn_id": "turn",
        "consumer_task_id": "review", "consumer_turn_id": "turn",
    }]
    section = {**legacy, "section_id": "target"}
    del section["task_uses"]
    sources = [{"url": item["url"]} for item in [howto, pages[0], legacy]]
    archive = [howto, *pages, legacy]
    assert writer_evidence_payload(archive, sources)["sources"][0]["url"] != section_url

    original = deepcopy([*archive, section])
    merged = merge_source_evidence(archive, [section], sources=sources)
    assert next(item for item in merged if item["url"] == section_url) == {**legacy, "section_id": "target"}
    payload = writer_evidence_payload(merged, sources)
    visible = payload["sources"]
    assert visible[:2] == [section, howto]
    assert all(item["text"] for item in visible)
    assert sum(len(item["text"]) for item in visible) == WRITER_LIMIT
    assert [*archive, section] == original


def test_snippets_and_legacy_missing_sources_are_explicit():
    with capture_source_evidence() as records:
        record_source_evidence("https://example.com/snippet", {"content": "Only a snippet."})
    assert records[0]["body_kind"] == "snippet"
    context = writer_evidence_context([], [{"url": "https://example.com/legacy"}])
    assert '"missing_source_text": ["https://example.com/legacy"]' in context
    assert state_digest({"notes": ["old"]}) != state_digest({"notes": ["old"], "source_evidence": []})
    current = {"source_evidence": records}
    changed = deepcopy(current)
    changed["source_evidence"][0]["text"] = "Changed"
    assert state_digest(current) != state_digest(changed)


def test_large_report_prioritizes_tasks_and_citations_with_exact_offsets():
    urls = [f"https://a.test/{i}" for i in range(60)]
    urls += ["https://docs.blue.test/guide", "https://docs.red.test/guide"]
    records = [capture(url, "background " * 800 + "exact_setting = 42\n" + "tail " * 400)[0]
               for url in urls]
    state = {"sources": [{"url": url} for url in urls], "source_evidence": records,
             "notes": [f"First task {urls[-1]}", f"Second task {urls[-2]}"],
             "user_requirements": "Compare blue and red"}
    original = deepcopy(records)
    writing = report_evidence(state)
    assert {item["url"] for item in writing["sources"][:2]} == set(urls[-2:])
    assert urls[40] in writing["missing_source_text"]
    cited = urls[16:60]
    # A second version of one URL cannot evict another cited page.
    records.extend(capture(cited[0], "version " * 1300))
    report = "Check exact_setting [25].\n### 来源\n" + "\n".join(
        f"[{i}] {url}" for i, url in enumerate(cited, 1)
    ) + "\n[45] https://unaccepted.test"
    audit = report_evidence(state, report)
    assert {item["url"] for item in audit["sources"]} == set(cited)
    assert sum(len(item["text"]) for item in audit["sources"]) == WRITER_LIMIT
    located = next(item for item in audit["sources"] if item["url"] == urls[40])
    assert located["start"] > 0 and "exact_setting" in located["text"]
    assert located["text"] == records[40]["text"][located["start"]:located["end"]]
    assert located["body_sha256"] == records[40]["body_sha256"] and located["truncated"]
    assert records[:-1] == original


def test_review_completes_table_and_keeps_overlapping_writer_text(monkeypatch):
    from deep_research.report_review import SourcePassage, source_anchor, source_excerpt

    monkeypatch.setattr("deep_research.source_evidence.WRITER_LIMIT", 8000)
    table, cost, direct, other = [f"https://trial.test/{i}" for i in range(4)]
    row = "| Agent | hooks, per-account folders, chat |"
    table_body = "x" * 1979 + "\n" + row + "\n" + "z" * 2100
    cost_body = "intro " + "." * 2390 + " separate_compute fees\n" + "." * 1700
    records = (capture(table, table_body) + capture(cost, cost_body)
               + capture(direct, "d" * 4000, retrieval="specified_url") + capture(other, "y" * 4000))
    state = {"sources": [{"url": x["url"]} for x in records], "source_evidence": records,
             "notes": [f"separate_compute [1]\n[1] {cost}"]}
    original = deepcopy(records)
    writing = report_evidence(state)
    before = {item["url"]: item for item in writing["sources"]}
    assert before[cost]["start"] == 1000 and row not in before[table]["text"]
    draft = f"Agent [1]\nintro [2]\n### 来源\n[1] {table}\n[2] {cost}"
    audit = report_evidence(state, draft)
    selected = {item["url"]: item for item in audit["sources"]}
    assert sum(len(item["text"]) for item in selected.values()) == 8000
    assert selected[direct] == before[direct]
    assert selected[cost]["text"] == cost_body[:3000]
    assert selected[table]["text"].endswith(row)
    number = audit["sources"].index(selected[table]) + 1
    passage = SourcePassage(source_id=number, start_line=2, end_line=2)
    anchor = source_anchor(passage, audit, "", None)
    assert source_excerpt(anchor, audit) == row
    assert anchor["start"] == table_body.index(row)
    assert records == original and report_evidence(state) == writing

    # No background budget remains when every other page is also protected.
    full = report_evidence(state, draft + f"\n[3] {other}")
    assert {item["url"] for item in full["sources"]} == set(before)
    assert all(len(item["text"]) == 2000 for item in full["sources"])


def test_review_bridges_disjoint_writer_passage_only_from_unprotected_budget(monkeypatch):
    monkeypatch.setattr("deep_research.source_evidence.WRITER_LIMIT", 8000)
    url = "https://trial.test/usage"
    body = "polling " + "." * 5400 + " local_price_table"
    records = capture(url, body)
    for i in range(3):
        records.extend(capture(f"https://trial.test/b{i}", "b" * 6000))
    state = {"sources": [{"url": item["url"]} for item in records], "source_evidence": records,
             "notes": [f"local_price_table [1]\n[1] {url}"]}
    before = report_evidence(state)
    assert before["sources"][0]["text"].endswith("local_price_table")
    report = f"polling [1]\n### 来源\n[1] {url}"
    selected = report_evidence(state, report)["sources"]
    assert selected[0]["text"] == body
    assert selected[0]["start"] == 0 and selected[0]["end"] == len(body)
    assert sum(len(item["text"]) for item in selected) == 8000
    assert report_evidence(state) == before
    for item in records[1:]:
        item["retrieval"] = "specified_url"
    constrained = report_evidence(state, report)["sources"]
    assert next(item for item in constrained if item["url"] == url)["text"] == body[:2000]
    assert sum(len(item["text"]) for item in constrained) == 8000


def test_a_revised_citation_uses_the_actual_writing_range_not_the_independent_selection(monkeypatch):
    monkeypatch.setattr("deep_research.source_evidence.WRITER_LIMIT", 8000)
    url = "https://trial.test/usage"
    body = "polling " + "." * 5400 + " local_price_table"
    records = capture(url, body)
    for i in range(3):
        records.extend(capture(f"https://trial.test/b{i}", "b" * 6000))
    sources = [{"url": item["url"]} for item in records]
    state = {"sources": sources, "source_evidence": records}
    independent = report_evidence(state)
    ranges = []
    writer_evidence_context(records, sources, state=state,
                            report=f"local_price_table [1]\n[1] {url}", capture_ranges=ranges)
    state["_writer_ranges"] = ranges
    selected = report_evidence(state, f"polling [1]\n[1] {url}")["sources"]
    assert selected[0]["text"] == body
    assert sum(len(item["text"]) for item in selected) == 8000
    assert report_evidence(state) == independent


def test_review_prioritizes_smallest_missing_page_tail(monkeypatch):
    monkeypatch.setattr("deep_research.source_evidence.WRITER_LIMIT", 6000)
    urls = [f"https://trial.test/{i}" for i in range(3)]
    records = [capture(url, "x" * size)[0] for url, size in zip(urls, (3700, 2500, 4000))]
    state = {"sources": [{"url": url} for url in urls], "source_evidence": records}
    draft = f"Claim [1][2]\n### 来源\n[1] {urls[0]}\n[2] {urls[1]}"
    audit = report_evidence(state, draft)
    selected = {item["url"]: item for item in audit["sources"]}
    assert selected[urls[1]]["text"] == records[1]["text"]
    assert not selected[urls[1]]["truncated"]
    assert len(selected[urls[0]]["text"]) == 2000
    assert len(selected[urls[2]]["text"]) == 1500


def test_concurrent_and_nested_captures_do_not_leak():
    async def one(index):
        with capture_source_evidence() as records:
            await asyncio.to_thread(record_source_evidence, f"https://example.com/{index}",
                                    {"raw_content": f"condition {index}"})
            with capture_source_evidence() as nested:
                record_source_evidence("https://example.com/nested", {"raw_content": "nested"})
            assert len(nested) == 1
        record_source_evidence("https://example.com/outside", {"raw_content": "outside"})
        return records

    async def both():
        return await asyncio.gather(one(1), one(2))

    first, second = asyncio.run(both())
    assert [item["text"] for item in first] == ["condition 1"]
    assert [item["text"] for item in second] == ["condition 2"]


def test_e1_task_local_references_bind_all_seven_notes_before_selection():
    from deep_research.source_evidence import bind_task_references
    from tests.evidence_control_fixtures import baseline

    fixture = baseline()
    original = deepcopy(fixture)
    bindings = bind_task_references(fixture["tasks"], research_id=fixture["research_id"])
    assert len(bindings) == 71 and all(row["status"] == "bound" for row in bindings)
    expected = {(row["task_id"], row["local_id"]): row for row in fixture["references"]}
    for row in bindings:
        reference = expected[row["task_id"], row["local_id"]]
        assert all(row[key] == reference[key] for key in ("url", "body_sha256", "start", "end"))
        assert row["citation_token"] == f"[{row['task_id']}:{row['local_id']}]"
        task = next(task for task in fixture["tasks"] if task["task_id"] == row["task_id"])
        assert row["note_sha256"] == hashlib.sha256(task["notes"].encode()).hexdigest()
    firsts = [row for row in bindings if row["local_id"] == 1]
    assert len(firsts) == 7 and len({row["url"] for row in firsts}) == 7
    projects = [row for row in bindings if row["task_id"] == "task-7" and row["local_id"] in (3, 6)]
    assert len(projects) == 2 and projects[0]["url"] != projects[1]["url"]
    assert fixture == original


def test_e1_e5_ambiguous_labels_wrong_versions_and_cross_research_never_bind():
    from deep_research.source_evidence import bind_task_references
    from tests.evidence_control_fixtures import baseline, digest

    fixture = baseline()
    task = deepcopy(fixture["tasks"][6])
    first = task["references"][0]
    revised = deepcopy(task["source_evidence"][0])
    revised.update(text="A different captured version.", body_characters=29, end=29,
                   body_sha256=digest("A different captured version."))
    revised.update(body_characters=len(revised["text"]), end=len(revised["text"]))
    task["source_evidence"].append(revised)
    # Explicit task-local capture metadata resolves the two versions.
    resolved = bind_task_references([task], research_id=fixture["research_id"])
    assert next(row for row in resolved if row["local_id"] == 1)["body_sha256"] == first["body_sha256"]
    del task["references"]
    unresolved = bind_task_references([task], research_id=fixture["research_id"])
    assert next(row for row in unresolved if row["local_id"] == 1)["status"] == "ambiguous"
    duplicate = deepcopy(fixture["tasks"][6])
    duplicate["notes"] += f"\n[1] A conflicting page: {duplicate['references'][1]['url']}\n"
    assert next(row for row in bind_task_references([duplicate], research_id=fixture["research_id"])
                if row["local_id"] == 1)["status"] == "ambiguous"
    wrong = deepcopy(fixture["tasks"][6])
    wrong["references"][0]["body_sha256"] = "0" * 64
    assert next(row for row in bind_task_references([wrong], research_id=fixture["research_id"])
                if row["local_id"] == 1)["status"] == "invalid"
    alien = deepcopy(fixture["tasks"][6])
    for record in alien["source_evidence"]:
        record["research_id"] = "another-research"
    assert all(row["status"] != "bound"
               for row in bind_task_references([alien], research_id=fixture["research_id"]))


def test_e5_integrity_checks_full_bodies_and_same_archive_slices():
    from deep_research.source_evidence import validate_evidence_record
    from tests.evidence_control_fixtures import baseline

    fixture = baseline()
    page = deepcopy(fixture["pages"][19])
    original = deepcopy(page)
    assert validate_evidence_record(page, fixture["research_id"])
    assert not validate_evidence_record(page, "another-research")
    for change in ({"body_sha256": "0" * 64}, {"end": page["end"] + 1},
                   {"start": -1}, {"text": "changed"}, {"truncated": "false"}):
        assert not validate_evidence_record({**page, **change}, fixture["research_id"])
    visible = {**page, "text": page["text"][20:180], "start": 20, "end": 180, "truncated": True}
    assert not validate_evidence_record(visible, fixture["research_id"])
    assert validate_evidence_record(visible, fixture["research_id"], archive_record=page)
    assert visible["body_sha256"] != hashlib.sha256(visible["text"].encode()).hexdigest()
    for change in ({"text": "x" * 160}, {"body_sha256": "0" * 64},
                   {"research_id": "another-research"}, {"end": 181}):
        assert not validate_evidence_record({**visible, **change}, fixture["research_id"], archive_record=page)
    assert page == original


def test_e4_e6_inventory_keeps_captured_body_distinct_from_misses_visibility_and_versions():
    from deep_research.source_evidence import research_evidence_inventory
    from tests.evidence_control_fixtures import capture_fixture

    fixture = capture_fixture()
    original = deepcopy(fixture)
    snapshots = []
    for receipts, tasks in zip(fixture["receipt_orders"], fixture["task_record_orders"]):
        state = {"active_research_id": fixture["page"]["research_id"],
                 "task_records": tasks, "tool_receipts": receipts,
                 "sources": [{"url": fixture["page"]["url"]}],
                 "source_evidence": [fixture["page"]]}
        inventory = research_evidence_inventory(state, writing_sources=fixture["writing_source_evidence"])
        rows = [row for row in inventory["sources"] if row["url"] == fixture["page"]["url"]]
        assert {row["body_sha256"] for row in rows} == {
            fixture["page"]["body_sha256"], fixture["counterexample"]["body_sha256"]}
        captured = next(row for row in rows if row["body_sha256"] == fixture["page"]["body_sha256"])
        assert captured["stored"] and captured["complete"] and captured["adopted"]
        assert captured["used_by_tasks"] == ["task-2"] and not captured["writer_visible"]
        assert {row["task_id"] for row in captured["task_outcomes"] if row["status"] == "not_found"} == {"task-5", "task-6"}
        assert {row["url"] for row in inventory["unread"]} >= set(fixture["unknown_urls"])
        assert any(row["url"] == captured["url"] for row in inventory["conflicts"])
        snapshots.append(inventory)
    assert all(snapshot == snapshots[0] for snapshot in snapshots[1:])
    assert fixture == original


def test_e5_visibility_requires_exact_research_version_and_verbatim_span():
    from deep_research.source_evidence import research_evidence_inventory
    from tests.evidence_control_fixtures import capture_fixture

    fixture = capture_fixture()
    page = fixture["page"]
    state = {"active_research_id": page["research_id"], "sources": [{"url": page["url"]}],
             "source_evidence": [page], "task_records": fixture["task_records"]}
    visible = {**page, "text": page["text"][20:180], "start": 20, "end": 180, "truncated": True}
    inventory = research_evidence_inventory(state, writing_sources=[visible])
    captured = next(row for row in inventory["sources"] if row["url"] == page["url"]
                    and row["body_sha256"] == page["body_sha256"])
    assert captured["writer_visible"] and captured["writer_ranges"] == [{"start": 20, "end": 180}]
    for change in ({"body_sha256": "0" * 64}, {"research_id": "other"}, {"text": "x" * 160}):
        wrong = research_evidence_inventory(state, writing_sources=[{**visible, **change}])
        assert not next(row for row in wrong["sources"] if row["url"] == page["url"]
                        and row["body_sha256"] == page["body_sha256"])["writer_visible"]


def test_e4_capture_denial_blocks_only_the_located_process_claim_without_search():
    from deep_research.source_evidence import capture_claim_conflicts, inventory_context
    from tests.evidence_control_fixtures import baseline, capture_fixture

    fixture = capture_fixture()
    state = {"active_research_id": fixture["page"]["research_id"],
             "task_records": fixture["task_records"], "tool_receipts": fixture["receipts"],
             "sources": [{"url": fixture["page"]["url"]}], "source_evidence": [fixture["page"]]}
    original = deepcopy(state)
    conflicts = capture_claim_conflicts(state, baseline()["report"])
    assert len(conflicts) == 1 and conflicts[0]["claim_id"] == 35
    assert conflicts[0]["code"] == "capture_status_contradiction"
    assert set(conflicts[0]["unknown_urls"]) == set(fixture["unknown_urls"])
    context = inventory_context(state, writing_sources=fixture["writing_source_evidence"], limit=900)
    assert len(context) <= 900 and fixture["page"]["url"] in context
    assert '"captured":"full_text"' in context and '"writer_visible":false' in context
    assert not capture_claim_conflicts(state, "外部从未有任何安装或命令文档。")
    assert not capture_claim_conflicts(state, "本次研究不比较另一对象的安装与命令。")
    assert state == original


def test_e6_merge_keeps_disjoint_spans_and_note_bindings_independent_of_order():
    from tests.evidence_control_fixtures import baseline, digest

    page = deepcopy(baseline()["pages"][19])
    first = {**page, "start": 0, "end": 100, "text": page["text"][:100], "truncated": True,
             "text_sha256": digest(page["text"][:100]),
             "note_bindings": [{"task_id": "a", "local_id": 1, "note_sha256": "a" * 64}]}
    second = {**page, "start": 200, "end": 300, "text": page["text"][200:300], "truncated": True,
              "text_sha256": digest(page["text"][200:300]),
              "note_bindings": [{"task_id": "b", "local_id": 1, "note_sha256": "b" * 64}]}
    sources = [{"url": page["url"]}]
    forward = merge_source_evidence([first, second, first], sources=sources)
    reverse = merge_source_evidence([second, first], sources=sources)
    assert len(forward) == 2 and forward == reverse
    assert {row["start"] for row in forward} == {0, 200}
    assert all(row["text"] == page["text"][row["start"]:row["end"]] for row in forward)


def _revision_window_inputs():
    """Use real claim parsing, old writer intervals and located same-version quotes."""
    from collections import defaultdict
    from deep_research.report_claims import report_claims
    from tests.evidence_control_fixtures import digest, window_fixture

    fixture = window_fixture()
    by_id = {row["source_id"]: row for row in fixture["records"]}
    cited = {row["claim_id"]: row["source_id"] for row in fixture["required_spans"]}
    report = "\n\n".join(f"Original claim {number} omits its condition [{cited.get(number, 1)}]."
                           for number in range(1, 43))
    report += "\n\n### 来源\n" + "\n".join(f"[{number}] {row['url']}" for number, row in sorted(by_id.items()))
    claims = {row["claim_id"]: row["text"] for row in report_claims(report)}
    anchors = defaultdict(list)
    for span in fixture["required_spans"]:
        anchors[span["claim_id"]].append({key: span[key] for key in ("url", "body_sha256", "start", "end")}
                                        | {"quote_sha256": digest(span["text"])})
    targets = [{"claim_id": number, "original": claims[number], "text": claims[number],
                "references": {str(cited[number]): by_id[cited[number]]["url"]},
                "evidence": anchors[number], "group_claim_ids": [number], "allocation_rank": number}
               for number in sorted(anchors)]
    state = {"active_research_id": fixture["records"][0]["research_id"],
             "sources": [{"url": row["url"], "title": row["title"]} for row in fixture["records"]],
             "source_evidence": deepcopy(fixture["records"]),
             "_writer_ranges": [{"url": by_id[row["source_id"]]["url"],
                                 "body_sha256": by_id[row["source_id"]]["body_sha256"],
                                 "start": row["start"], "end": row["end"]}
                                for row in fixture["original_writing_windows"]]}
    review = {"report_sha256": digest(report), "batch_ranges": [[
        {"source_id": number, "url": by_id[number]["url"], "body_sha256": by_id[number]["body_sha256"],
         "start": 0, "end": len(by_id[number]["text"])} for number in (6, 11, 12)
    ], [{"source_id": 9, "url": by_id[9]["url"], "body_sha256": by_id[9]["body_sha256"],
         "start": 3000, "end": 5000}]]}
    return fixture, state, report, targets, review


def test_r5_revision_payload_contains_thirteen_required_spans_and_all_original_writer_intervals():
    from deep_research.source_evidence import revision_evidence_payload
    from deep_research.report_review import source_excerpt
    from tests.evidence_control_fixtures import digest

    fixture, state, report, targets, review = _revision_window_inputs()
    original = deepcopy((state, targets, review))
    payload = revision_evidence_payload(state, report, targets, review=review)
    visible = payload["sources"]
    assert len(payload["required_spans"]) == 13 and not payload["deferred_groups"]
    assert sum(len(row["text"]) for row in visible) == 48000
    expected = {(row["url"], row["body_sha256"]) for row in fixture["records"]}
    assert {(row["url"], row["body_sha256"]) for row in visible} == expected
    records = {(row["url"], row["body_sha256"]): row for row in fixture["records"]}
    for row in visible:
        assert row["text"] == records[row["url"], row["body_sha256"]]["text"][row["start"]:row["end"]]
    for span in fixture["required_spans"]:
        anchor = {key: span[key] for key in ("url", "body_sha256", "start", "end")}
        assert source_excerpt(anchor | {"quote_sha256": digest(span["text"])}, payload) == span["text"]
    for old in state["_writer_ranges"]:
        assert any(row["url"] == old["url"] and row["body_sha256"] == old["body_sha256"]
                   and row["start"] <= old["start"] < old["end"] <= row["end"] for row in visible)
    assert not payload["omitted_writer_ranges"] and (state, targets, review) == original


def test_r4_same_name_quote_cannot_change_the_reference_of_a_revision_target():
    from deep_research.source_evidence import revision_evidence_payload

    fixture, state, report, targets, review = _revision_window_inputs()
    targets = [target for target in targets if target["claim_id"] in (23, 39)]
    target = next(target for target in targets if target["claim_id"] == 23)
    wrong = fixture["records"][8]
    assert wrong["title"] == fixture["records"][11]["title"] == "Projects"
    target["evidence"][-1].update(url=wrong["url"], body_sha256=wrong["body_sha256"])
    payload = revision_evidence_payload(state, report, targets, review=review)
    assert payload["deferred_claim_ids"] == [23]
    assert any(group["claim_ids"] == [23] and group["code"] for group in payload["deferred_groups"])
    assert any(span["claim_id"] == 39 for span in payload["required_spans"])


@pytest.mark.parametrize("damage", ["wrong_version", "wrong_quote", "wrong_range", "wrong_research", "wrong_batch", "wrong_source_number"])
def test_r6_bad_required_span_defers_its_whole_dependency_group(damage):
    from deep_research.source_evidence import revision_evidence_payload

    _, state, report, targets, review = _revision_window_inputs()
    targets = [target for target in targets if target["claim_id"] in (13, 23, 39)]
    for target in targets:
        target["group_claim_ids"] = [13, 23] if target["claim_id"] != 39 else [39]
    extra = next(target for target in targets if target["claim_id"] == 23)["evidence"][-1]
    if damage == "wrong_version":
        extra["body_sha256"] = "0" * 64
    elif damage == "wrong_quote":
        extra["quote_sha256"] = "0" * 64
    elif damage == "wrong_range":
        extra.update(start=10239, end=10415)
    elif damage == "wrong_research":
        extra["research_id"] = "another-research"
    else:
        extra.update(batch_id=2 if damage == "wrong_batch" else 1,
                     source_id=12 if damage == "wrong_batch" else 9)
    original = deepcopy((state, targets, review))
    payload = revision_evidence_payload(state, report, targets, review=review)
    assert payload["deferred_claim_ids"] == [13, 23]
    assert any(group["claim_ids"] == [13, 23] and group["code"] for group in payload["deferred_groups"])
    assert any(span["claim_id"] == 39 for span in payload["required_spans"])
    assert sum(len(row["text"]) for row in payload["sources"]) <= 48000
    assert (state, targets, review) == original


def test_r6_same_url_new_capture_cannot_replace_original_writer_version():
    from deep_research.source_evidence import revision_evidence_payload, validate_evidence_record
    from tests.evidence_control_fixtures import digest

    _, state, report, targets, review = _revision_window_inputs()
    targets = [target for target in targets if target["claim_id"] in (13, 23, 39)]
    for target in targets:
        target["group_claim_ids"] = [13, 23] if target["claim_id"] != 39 else [39]
    original_capture = state["source_evidence"][11]
    new_capture = deepcopy(original_capture)
    new_capture["text"] = new_capture["text"][:-1] + "z"
    new_capture["body_sha256"] = digest(new_capture["text"])
    assert new_capture["body_sha256"] != original_capture["body_sha256"]
    assert validate_evidence_record(new_capture, state["active_research_id"])
    state["source_evidence"].append(new_capture)
    target23 = next(target for target in targets if target["claim_id"] == 23)
    for anchor in target23["evidence"]:
        assert new_capture["text"][anchor["start"]:anchor["end"]] == original_capture["text"][anchor["start"]:anchor["end"]]
        anchor["body_sha256"] = new_capture["body_sha256"]
    original = deepcopy((state, targets, review))
    payload = revision_evidence_payload(state, report, targets, review=review)
    assert payload["deferred_groups"] == [{"claim_ids": [13, 23], "code": "required_writer_version_mismatch"}]
    assert payload["selected_claim_ids"] == [39]
    assert any(span["claim_id"] == 39 for span in payload["required_spans"])
    assert (state, targets, review) == original


@pytest.mark.parametrize("located", [False, True], ids=["ambiguous-quote", "located-quote"])
def test_r6_repeated_quote_needs_a_unique_location_in_the_identical_capture(located):
    from deep_research.source_evidence import revision_evidence_payload
    from tests.evidence_control_fixtures import digest

    fixture, state, report, targets, review = _revision_window_inputs()
    targets = [target for target in targets if target["claim_id"] in (23, 39)]
    target = next(target for target in targets if target["claim_id"] == 23)
    span = next(span for span in fixture["required_spans"] if span["start"] == 5226)
    source = state["source_evidence"][11]
    source["text"] = source["text"][:1000] + span["text"] + source["text"][1176:]
    source["body_sha256"] = digest(source["text"])
    assert source["text"].count(span["text"]) == 2
    for old in state["_writer_ranges"]:
        if old["url"] == source["url"]:
            old["body_sha256"] = source["body_sha256"]
    for batch in review["batch_ranges"]:
        for old in batch:
            if old["url"] == source["url"]:
                old["body_sha256"] = source["body_sha256"]
    for anchor in target["evidence"]:
        anchor["body_sha256"] = source["body_sha256"]
    anchor = target["evidence"][-1]
    if not located:
        anchor.pop("start")
        anchor.pop("end")
    anchor["quote"] = span["text"]
    original = deepcopy((state, targets, review))
    payload = revision_evidence_payload(state, report, targets, review=review)
    assert payload["deferred_claim_ids"] == ([] if located else [23])
    if located:
        assert any(row["url"] == source["url"] and row["body_sha256"] == source["body_sha256"]
                   and row["start"] <= 5226 < 5402 <= row["end"] for row in payload["sources"])
    assert (state, targets, review) == original


def test_r6_saturated_required_group_cannot_remove_an_independent_targets_old_window():
    from deep_research.source_evidence import revision_evidence_payload
    from deep_research.report_claims import report_claims
    from tests.evidence_control_fixtures import digest

    fixture, state, report, targets, review = _revision_window_inputs()
    target23 = next(target for target in targets if target["claim_id"] == 23)
    report = report.replace(target23["original"], target23["original"].replace("[12]", "[12][11]"))
    target23["original"] = target23["text"] = report_claims(report)[22]["text"]
    target23["references"]["11"] = fixture["records"][10]["url"]
    review["report_sha256"] = digest(report)
    by_id = {row["source_id"]: row for row in fixture["records"]}
    state["_writer_ranges"] = [{"url": by_id[row["source_id"]]["url"],
                                "body_sha256": by_id[row["source_id"]]["body_sha256"],
                                "start": row["start"], "end": row["end"]}
                               for row in fixture["old_windows"]]
    assert sum(row["end"] - row["start"] for row in state["_writer_ranges"]) == 48000
    joint = sorted(target["claim_id"] for target in targets if target["claim_id"] != 39)
    for target in targets:
        target["group_claim_ids"] = joint if target["claim_id"] != 39 else [39]
        target["allocation_rank"] = 0 if target["claim_id"] != 39 else 1
    original = deepcopy((state, targets, review))
    payload = revision_evidence_payload(state, report, targets, review=review)
    assert payload["deferred_claim_ids"] == joint
    assert any(group["claim_ids"] == joint and group["code"] for group in payload["deferred_groups"])
    assert any(span["claim_id"] == 39 for span in payload["required_spans"])
    old = state["_writer_ranges"][10]
    assert any(row["url"] == old["url"] and row["body_sha256"] == old["body_sha256"]
               and row["start"] <= old["start"] < old["end"] <= row["end"] for row in payload["sources"])
    assert sum(len(row["text"]) for row in payload["sources"]) <= 48000
    assert (state, targets, review) == original


@pytest.mark.parametrize("extra_target", [False, True], ids=["duplicate-background", "unanchored-additional-source"])
def test_r6_duplicate_archive_background_cannot_displace_a_complete_required_window(extra_target):
    from deep_research.source_evidence import revision_evidence_payload, validate_evidence_record
    from tests.evidence_control_fixtures import digest

    _, state, report, targets, review = _revision_window_inputs()
    target = next(target for target in targets if target["claim_id"] == 1)
    source = state["source_evidence"][0]
    source["text"] += "b" * 50000
    source["end"] = source["body_characters"] = len(source["text"])
    source["body_sha256"] = digest(source["text"])
    target["evidence"][0]["body_sha256"] = source["body_sha256"]
    state["_writer_ranges"] = [{"url": source["url"], "body_sha256": source["body_sha256"],
                                "start": 0, "end": 48000}]
    background = {**source, "start": 50000, "end": 51000,
                  "text": source["text"][50000:51000], "truncated": True}
    assert validate_evidence_record(background, state["active_research_id"], archive_record=source)
    state["source_evidence"].append(background)
    selected = [target]
    if extra_target:
        other = next(target for target in targets if target["claim_id"] == 39)
        other["evidence"] = []
        selected.append(other)
    original = deepcopy((state, selected, review))
    payload = revision_evidence_payload(state, report, selected, review=review)
    assert payload["deferred_groups"] == ([{"claim_ids": [39], "code": "revision_sources_unavailable"}] if extra_target else [])
    assert payload["selected_claim_ids"] == [1]
    assert [(row["start"], row["end"]) for row in payload["sources"]] == [(0, 48000)]
    assert payload["sources"][0]["text"] == source["text"][:48000]
    assert not payload["omitted_writer_ranges"]
    assert (state, selected, review) == original
