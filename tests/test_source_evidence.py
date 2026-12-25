"""Deterministic provenance, bounds and isolation; no model quality claims."""
import asyncio
import hashlib
import json
from copy import deepcopy
from unittest.mock import AsyncMock

import httpx

from deep_research.source_evidence import (
    SOURCE_LIMIT, WRITER_LIMIT, capture_source_evidence, fetch_report_source, merge_source_evidence,
    record_source_evidence, writer_evidence_context, writer_evidence_payload,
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
    assert [item["url"] for item in visible] == [item["url"] for item in records[1:4]]
    assert all(item["text"] for item in visible)
    assert sum(len(item["text"]) for item in visible) == WRITER_LIMIT
    assert payload["missing_source_text"] == [records[0]["url"], records[4]["url"]]
    for item in visible[1:]:
        assert item["body_sha256"] == hashlib.sha256(body.encode()).hexdigest()
        assert item["text"] == body[item["start"]:item["end"]]
        assert item["truncated"]
    assert visible[-1]["start"] == 1
    assert visible[-1]["end"] == 1 + WRITER_LIMIT - SOURCE_LIMIT - len("Short excerpt")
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
    assert [item["url"] for item in visible] == [records[i]["url"] for i in (0, 2, 3)]
    assert visible[1]["text"] == records[2]["text"]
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
    assert section_url in writer_evidence_payload(archive, sources)["missing_source_text"]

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
