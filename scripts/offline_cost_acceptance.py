"""Compare the production search/page path with fixed public, fictional inputs.

This is an offline component comparison, not a replay of a paid research or a
measurement of report quality. Unknown query/body inputs fail explicitly.
"""

from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
import os
import re
from pathlib import Path
import tempfile
from unittest.mock import patch


def dataset():
    """Three directions, late counterexamples and a repeatable summary outage."""
    queries, bodies, required = {}, {}, []
    for task in range(3):
        for index in range(6):
            query = f"fictional-object-{task} evidence-{index}"
            bad_url = f"https://example.org/shared-outage-{index}"
            bad = (f"Long document {index}: background data without a useful short passage. " * 180)
            critical_url = f"https://example.org/object-{task}/condition-{index}"
            critical = (f"Object {task}, condition {index}: supported only in the documented version. " * 30)
            if index == 2:
                critical += "\nLate counterexample: this support excludes unrestricted CLI integration."
                required.append(critical_url)
            background_url = f"https://example.org/object-{task}/background-{index}"
            background = f"Short background for object {task}, page {index}."
            rows = [
                {"url": bad_url, "title": "Long page", "raw_content": bad, "content": bad, "score": .99},
                {"url": critical_url, "title": "Version condition", "raw_content": critical, "content": critical, "score": .9},
                {"url": background_url, "title": "Background", "raw_content": background, "content": background, "score": .5},
            ]
            queries[query] = rows
            for row in rows:
                bodies[sha256(row["raw_content"].encode()).hexdigest()] = (
                    "incomplete" if row["url"] == bad_url else "succeeded")
    return {"queries": queries, "bodies": bodies, "required": required}


def run_offline_comparison(root):
    """Exercise actual worker tools, evidence capture, pages and durable receipts."""
    for role in ("SCOPING", "SUPERVISOR", "RESEARCHER", "SUMMARIZATION", "COMPRESSION", "FINAL_REPORT"):
        os.environ.setdefault(f"{role}_MODEL", "offline-fixture/model")
    for key in ("OPENAI_API_KEY", "LLM_API_KEY", "TAVILY_API_KEY"):
        os.environ.setdefault(key, "offline-fixture-key")

    from langchain_core.messages import AIMessage, ToolMessage
    from deep_research import research_agent_skills as worker, utils, page_summaries
    from deep_research.model_transport import IncompleteModelStream
    from deep_research.research_budget import (
        bounded_supervisor_messages, bounded_writing_notes, confirmed_directions, dispatch_query, profile_snapshot, validate_coverage,
    )
    from deep_research.submission_journal import SubmissionJournal
    from deep_research.usage_accounting import (
        advance_budget_stage, receipt_usage, request_attempt, usage_scope,
    )

    fixed = dataset()
    results = {}
    for strategy in ("legacy", "standard"):
        journal = SubmissionJournal(Path(root) / f"{strategy}.sqlite3")
        base = {"research_id": strategy, "turn_id": "comparison-turn",
                "effective_config": {"research_budget": profile_snapshot("standard")} if strategy == "standard" else {},
                "scoping": {"confirmed_scope": {"directions": [f"Object {i} version conditions and exceptions" for i in range(3)]}},
                "user_requirements": "Compare documented conditions and exceptions.\n必须阅读 " + " ".join(fixed["required"])}
        states = [{**deepcopy(base), "budget_task_id": f"task-{task}", "research_topic": f"Object {task}"}
                  for task in range(3)]
        summary_sends, search_sends = [], []

        def search(queries, **kwargs):
            answers = []
            for query in queries:
                if query not in fixed["queries"]:
                    raise AssertionError(f"Undefined offline query: {query}")
                dispatch_query()
                with request_attempt(operation="search"):
                    search_sends.append(query)
                    answers.append({"results": deepcopy(fixed["queries"][query])})
            return answers

        def summarize(body):
            digest = sha256(body.encode()).hexdigest()
            if digest not in fixed["bodies"]:
                raise AssertionError("Undefined offline model input")
            with request_attempt(operation="page_summary"):
                summary_sends.append(digest)
                if fixed["bodies"][digest] == "incomplete":
                    raise IncompleteModelStream("Controlled offline incomplete output")
                return "<summary>" + body + "</summary>"

        def process(rows):
            return page_summaries.process_pages(rows, summarize, attempts=2)

        with patch.object(utils, "tavily_search_multiple", search), \
             patch.object(utils, "process_search_results", process), \
             patch.object(page_summaries.random, "uniform", return_value=0), \
             patch.dict(page_summaries._cache, {}, clear=True):
            for phase in range(2):
                for index in range(phase * 3, phase * 3 + 3):
                    for task in range(3):
                        turn = AIMessage(content="", tool_calls=[{
                            "id": f"query-{task}-{index}", "name": "tavily_search",
                            "args": {"query": f"fictional-object-{task} evidence-{index}"},
                        }])
                        state = {**states[task], "researcher_messages": [turn]}
                        with usage_scope(state, "tool_node", journal=journal, thread_id="comparison-thread", run_id="comparison-run"):
                            output = worker.tool_node(state)
                        states[task] = {**states[task], **output,
                                        "history": [*states[task].get("history", []), *output["researcher_messages"]]}
                all_sources = list({item["url"]: item for state in states for item in state.get("sources", [])}.values())
                all_evidence = [item for state in states for item in state.get("source_evidence", [])]
                combined = {**base, "sources": all_sources, "source_evidence": all_evidence}
                directions = confirmed_directions(combined)
                findings = []
                for direction, url in zip(directions, fixed["required"]):
                    capture = next(item for item in all_evidence if item["url"] == url and item["body_kind"] == "raw_content")
                    findings.append({"direction_id": direction["id"], "decision_id": f"phase-{phase}:{direction['id']}",
                        "judgment": "已核对该对象的版本条件与明确反例", "source_urls": [url],
                        "support": [{"object_id": None, "dimension": direction["text"],
                            "judgment": "本页的完整同版正文支持所指条件与限定",
                            "evidence": [{"url": url, "body_sha256": capture["body_sha256"],
                                          "start": capture["start"], "end": capture["end"],
                                          "text_sha256": sha256(capture["text"].encode()).hexdigest()}]}],
                        "gaps": [], "conflicts": []})
                coverage = validate_coverage(combined, findings)
                if strategy == "standard" and coverage["complete"]:
                    break
                if strategy == "standard":
                    with usage_scope(base, "supervisor_tools", journal=journal, thread_id="comparison-thread", run_id="comparison-run"):
                        advance_budget_stage(phase + 1)

        # These windows derive from the same preserved notes in each strategy.
        notes = []
        for i, size in enumerate((31160, 31160, 31159, 31159)):
            tail = f"Only Object {i} documented version supports this; counterexample must remain."
            notes.append(("Background data. " * 2000)[:size - len(tail)] + tail)
        windows = {**base, "notes": notes, "supervisor_messages": [
            ToolMessage(content=note, name="ConductResearch", tool_call_id=f"note-{i}")
            for i, note in enumerate(notes)]}
        usage = receipt_usage(journal, "comparison-thread", strategy, "comparison-run")
        source_text = "\n".join(item["text"] for item in all_evidence)
        returned_pages = "\n".join(message.content for state in states for message in state["history"])
        results[strategy] = {
            "new_queries": len(search_sends), "search_attempts": usage["run_totals"]["search_requests"],
            "summary_attempts": len(summary_sends), "model_requests": usage["run_totals"]["model_requests"],
            "summary_success_attempts": sum(fixed["bodies"][key] == "succeeded" for key in summary_sends),
            "summary_failed_attempts": sum(fixed["bodies"][key] == "incomplete" for key in summary_sends),
            "summary_fallback_pages": returned_pages.count("网页摘要调用失败"),
            "original_pages": len(re.findall(r"实际来源(?:完整)?原文", returned_pages)),
            "local_reuse": usage["run_totals"]["local_reuse"], "original_reads": usage["run_totals"]["original_reads"],
            "source_count": len(all_sources), "required_source_count": len(fixed["required"]),
            "required_sources_preserved": all(url in {item["url"] for item in all_sources} for url in fixed["required"]),
            "late_counterexamples_preserved": source_text.count("Late counterexample:") >= 3,
            "direction_coverage_complete": coverage["complete"],
            "supervisor_derived_chars": sum(len(msg.content) for msg in bounded_supervisor_messages(windows)),
            "writing_derived_chars": sum(len(note) for note in bounded_writing_notes(windows)),
            "stored_note_chars": sum(len(note) for note in notes),
            "known_input_tokens": usage["run_totals"]["input_tokens"],
            "known_output_tokens": usage["run_totals"]["output_tokens"],
            "costs": usage["costs"]["run"], "published": False,
            "stop_reason": "evidence_coverage_complete" if strategy == "standard" else "fixed_legacy_query_sequence_complete",
        }
    return {"scope": "offline_search_and_page_processing", "report_quality": "not_evaluated",
            "prices": "not_supplied", "results": results}


def main():
    base = Path.cwd() / ".local"
    base.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="offline-cost-", dir=base) as directory:
        print(json.dumps(run_offline_comparison(directory), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
