"""Use the real tool, selection, evidence capture and researcher state without a network."""

import asyncio
import os
from unittest.mock import AsyncMock, Mock

import pytest
from langchain_core.messages import AIMessage, ToolMessage

for role in ("RESEARCHER", "COMPRESSION", "SUMMARIZATION"):
    os.environ.setdefault(f"{role}_MODEL", "dummy/model")
for name in ("OPENAI_API_KEY", "LLM_API_KEY", "TAVILY_API_KEY"):
    os.environ.setdefault(name, "test-key")


def queries(*names):
    return AIMessage(content="", tool_calls=[
        {"name": "tavily_search", "id": f"tool-{i}", "args": {"query": name}}
        for i, name in enumerate(names)
    ])


def page(url, text="valid evidence"):
    return {"title": url, "url": url, "content": text}


def test_stages_stop_oversized_tool_turns_and_preserve_ids(monkeypatch):
    from deep_research import research_agent_skills as worker, utils

    calls = []

    def search(names, **kwargs):
        calls.append(names[0])
        assert kwargs["max_results"] == 3
        return [{"results": [page(f"https://example.org/{names[0]}/{i}") for i in range(3)]}]

    monkeypatch.setattr(utils, "tavily_search_multiple", search)
    state = {}
    for expected in [15, 22, 25]:
        turn = queries(*(f"q{expected}-{i}" for i in range(9)))
        state = worker.tool_node({**state, "researcher_messages": [turn]})
        assert len(state["sources"]) == len(state["source_evidence"]) == expected
        assert state["search_count"] == len(calls)
        assert [x.tool_call_id for x in state["researcher_messages"]] == [t["id"] for t in turn.tool_calls]
        assert state["researcher_messages"][-1].status == "error"
        assert worker.after_tools(state) == ("llm_call" if expected < 25 else "compress_research")

    turn = queries(calls[0], "excess")
    final = worker.tool_node({**state, "researcher_messages": [turn]})
    assert [m.status for m in final["researcher_messages"]] == ["success", "error"]
    assert len(calls) == 9
    assert worker.prepare_requirements(final).goto == "compress_research"


def test_invalid_empty_and_repeated_pages_never_reach_summary(monkeypatch):
    from deep_research import research_agent_skills as worker, utils

    urls = ["https://example.org/1", "https://example.org/2", "https://docs.example.org/3"]
    old = [{"url": f"https://example.org/{i}", "title": "saved"} for i in range(1, 15)]
    items = [page(urls[0] + "#section"), page("bad"), page("https://a.org", "  "),
             page("https://news.example.org"), page(urls[2]), page("https://preferred.org")]
    monkeypatch.setattr(utils, "tavily_search_multiple", lambda *a, **k: [{"results": items}])
    seen = []
    def process(results):
        seen.extend(results)
        return results

    monkeypatch.setattr(utils, "process_search_results", process)
    result = worker.tool_node({"researcher_messages": [queries("test")], "sources": old,
                               "user_requirements": "Prefer https://preferred.org"})
    assert seen == ["https://preferred.org"]
    assert len(result["sources"]) == 15
    assert worker.tool_node({"researcher_messages": [queries("test")], "sources": old})["sources"][-1]["url"] == urls[2]


def test_empty_search_counts_and_old_receipts_restore(monkeypatch):
    from deep_research import research_agent_skills as worker, utils
    from deep_research.research_budget import query_count

    calls = []
    def search(names, **kwargs):
        calls.extend(names)
        return [{"results": []}]

    monkeypatch.setattr(utils, "tavily_search_multiple", search)
    state = worker.tool_node({"researcher_messages": [queries("one", "two")], "search_count": 14})
    assert calls == ["one"] and state["search_count"] == 15 and not state["sources"]
    assert worker.after_tools(state) == "compress_research"
    assert query_count({"successful_searches": {"key": "receipt"}}) == 1


def test_quoted_source_inside_page_does_not_spend_an_extra_slot(monkeypatch):
    from deep_research import research_agent_skills as worker, utils

    url = "https://example.org/actual"
    hit = {"url": url, "content": "quote\n--- SOURCE 4: unrelated ---\nURL: https://other.org/"}
    monkeypatch.setattr(utils, "tavily_search_multiple", lambda *a, **k: [{"results": [{}, hit]}])
    state = worker.tool_node({"researcher_messages": [queries("one", "two")]})
    assert [s["url"] for s in state["sources"]] == [url]
    assert len(state["source_evidence"]) == 1 and state["source_evidence"][0]["text"] == hit["content"]


def test_oversized_page_keeps_url_and_all_content():
    from deep_research.compression import INPUT_TARGET, batches, cost

    text = "深度研究" * 50_000
    header = "--- SOURCE 1: Title ---\nURL: https://example.org/page\n\nSUMMARY:\n"
    parts = list(batches("instructions", "topic", ["Search results: \n\n" + header + text]))
    assert len(parts) > 1
    contents = []
    for batch in parts:
        assert sum(cost(m.content) for m in batch) <= INPUT_TARGET
        for msg in batch[3:-1]:
            assert msg.content.startswith(header)
            contents.append(msg.content.removeprefix(header))
    assert "".join(contents) == text


def test_batch_resume_keeps_confirmed_note_and_does_not_repeat_search(monkeypatch):
    from deep_research import research_agent_skills as worker
    from deep_research.research_tasks import PausedRead, capture_progress

    state = {"search_count": 14, "researcher_messages": [
        ToolMessage(content=letter * 105_000, name="tavily_search", tool_call_id=letter)
        for letter in ("A", "B")
    ]}
    model = AsyncMock(side_effect=[AIMessage(content="one"), TimeoutError(), AIMessage(content="two")])
    monkeypatch.setattr(worker, "is_compatible_model", lambda _: True)
    monkeypatch.setattr(worker, "ainvoke_compression", model)
    with capture_progress(Mock(), "id", None, {}), pytest.raises(PausedRead) as paused:
        worker.compress_research(state)
    saved = paused.value.payload
    assert saved["search_count"] == 14 and list(saved["compression_batches"].values()) == ["one"]
    result = worker.compress_research({**state, **saved})
    assert result["compressed_research"] == "one\n\ntwo"
    assert model.await_count == 3
    assert model.await_args_list[1].args[1] == model.await_args_list[2].args[1]


def test_total_budget_cancels_pending_batch_without_publishing_partial_note(monkeypatch):
    from deep_research import research_agent_skills as worker

    calls = []
    async def read(model, messages):
        calls.append("start")
        try:
            await asyncio.sleep(10)
        finally:
            calls.append("close")

    monkeypatch.setattr(worker, "is_compatible_model", lambda _: True)
    monkeypatch.setattr(worker, "ainvoke_compression", read)
    monkeypatch.setattr(worker, "COMPRESSION_TOTAL", 0.05)
    state = {"researcher_messages": [ToolMessage(content="original", name="tavily_search", tool_call_id="a")]}
    result = worker.compress_research(state)
    assert calls == ["start", "close"] and result["raw_notes"] == ["original"]
    assert result["research_errors"][0]["code"] == "compression_failed"


def test_repeated_compression_splits_once_and_resumes_only_failed_part(monkeypatch):
    from deep_research import research_agent_skills as worker
    from deep_research.model_transport import CompressionRepeatedReasoning
    from deep_research.research_tasks import PausedRead, capture_progress

    urls = ["https://example.org/a", "https://example.org/b"]
    state = {"search_count": 1, "researcher_messages": [
        ToolMessage(content="\n".join(
            f"--- SOURCE {index}: Page ---\nURL: {url}\n\nSUMMARY:\n" + "Evidence " * 200
            for index, url in enumerate(urls, 1)
        ), name="tavily_search", tool_call_id="search"),
    ]}
    model = AsyncMock(side_effect=[
        CompressionRepeatedReasoning(), AIMessage(content="first"), TimeoutError(), AIMessage(content="second"),
    ])
    monkeypatch.setattr(worker, "is_compatible_model", lambda _: True)
    monkeypatch.setattr(worker, "ainvoke_compression", model)
    monkeypatch.setattr(worker, "get_today_str", lambda: "2026-12-27")
    with capture_progress(Mock(), "id", None, {}), pytest.raises(PausedRead) as paused:
        worker.compress_research(state)
    saved = paused.value.payload
    assert len(saved["compression_splits"]) == 1
    assert list(saved["compression_batches"].values()) == ["first"]
    monkeypatch.setattr(worker, "get_today_str", lambda: "2026-12-28")
    result = worker.compress_research({**state, **saved})
    assert result["compressed_research"] == "first\n\nsecond"
    assert [source["url"] for source in result["sources"]] == urls
    assert model.await_count == 4
    assert model.await_args_list[2].args[1] == model.await_args_list[3].args[1]
