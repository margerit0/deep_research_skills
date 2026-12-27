"""Independent step receipts, bounded concurrency and whole-document checks."""

import asyncio
import json
import re
from collections import Counter

import httpx
import pytest
from langchain_core.messages import AIMessage

from deep_research import submission_journal
from deep_research.report_review import (
    ReportReviewBudgetError, ReportReviewContext, ReportReviewFormatError, ReportReviewRequestError, review_report,
)
from deep_research.review_batches import plan_batches
from deep_research.source_evidence import capture_source_evidence, record_source_evidence
from tests.test_report_review_budget import selection


def material(count=17):
    with capture_source_evidence() as records:
        for n in range(1, 4):
            record_source_evidence(f"https://example.org/trial{n}", {"raw_content": f"Group {n}\nOnly saline water."})
    state = {"sources": [{"url": r["url"]} for r in records], "source_evidence": records, "active_turn_id": "turn"}
    report = "\n".join(f"Only saline water for sample {i}[{i % 3 + 1}]." for i in range(count))
    report += "\n### 来源\n" + "\n".join(f"[{n}] {r['url']}" for n, r in enumerate(records, 1))
    return state, report


def items(content, tag):
    return json.loads(content.split("<" + tag + ">")[1].split("</" + tag + ">")[0])


class Reviewer:
    def __init__(self, failure=None):
        self.failure = failure
        self.calls = Counter()
        self.active = self.peak = 0

    async def ainvoke(self, messages):
        content = messages[-1].content
        self.active += 1
        self.peak = max(self.active, self.peak)
        try:
            await asyncio.sleep(0.003)
            if "<Verified sources>" in content:
                self.calls["whole"] += 1
                verified = items(content, "Verified sources")
                assert len(verified) == len(items(content, "Claims to check"))
                assert all(len(ids) == 1 for ids in verified.values())
                answer = {"passed": True, "issues": [], "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}]}
                if self.failure == "whole":
                    answer = {"passed": False, "issues": ["Contradictory conclusions"], "issue_claim_ids": [0]}
                if self.failure == "conditions":
                    answer["condition_coverage"] = []
            elif "<Claim source excerpts>" in content:
                group = items(content, "Claim source excerpts")
                batch = group[0]["claim_id"]
                self.calls["excerpt", batch] += 1
                if self.failure == "connection" and batch == 2:
                    raise httpx.ReadTimeout("not for diagnostics")
                answer = {"checks": [{"claim_id": c["claim_id"], "issue": "wrong" if self.failure == "quote"
                                      and c["claim_id"] == 2 else ""} for c in group]}
            elif "<Claims to check>" in content:
                group = items(content, "Claims to check")
                batch = group[0]["claim_id"]
                self.calls["claim", batch] += 1
                visible = re.findall(r'^Source (\d+): ', content, re.M)
                assert len(group) <= 8 and len(visible) == 1
                passage = {"source_id": int(visible[0]), "start_line": 1, "end_line": 2}
                answer = {"passed": True, "issues": [], "support": [
                    {"claim_id": c["claim_id"], "evidence": [passage]} for c in group
                ]}
                if self.failure == "ids" and batch == 2:
                    answer["support"].pop()
                if self.failure == "source" and batch == 2:
                    passage["source_id"] = 1 + int(visible[0]) % 3
            else:
                self.calls["selection"] += 1
                answer = selection()
            return AIMessage(content=json.dumps(answer), response_metadata={"status": "completed"})
        finally:
            self.active -= 1


def test_batches_resume_one_failed_excerpt_using_sqlite(tmp_path, monkeypatch):
    monkeypatch.setattr("deep_research.model_transport.wait_exponential_jitter", lambda **_: lambda _: 0)
    monkeypatch.setattr(submission_journal, "atlas_run_config", lambda: {"configurable": {"thread_id": "thread"}})
    path = tmp_path / "journal.sqlite3"
    submission_journal.SubmissionJournal(path).reserve("thread", "turn", {"research_id": "research"})
    monkeypatch.setattr(submission_journal, "get_submission_journal", lambda: submission_journal.SubmissionJournal(path))
    model = Reviewer("connection")
    state, report = material()

    def run():
        ctx = ReportReviewContext()
        ctx.saved_step = submission_journal.report_review_step_store(state, report)
        return asyncio.run(review_report(model, {**state, "_report_review_context": ctx}, report))

    with pytest.raises(ReportReviewRequestError):
        run()
    assert model.active == 0 and model.peak == 2 and model.calls["excerpt", 2] == 3
    assert model.calls["whole"] == 0
    with submission_journal.SubmissionJournal(path).connection() as db:
        assert db.execute("SELECT count(*) FROM report_review_steps").fetchone()[0] == 6
    before = model.calls.copy()
    model.failure = None
    result = run()
    assert model.calls - before == Counter({("excerpt", 2): 1, "whole": 1})
    assert result["passed"] and result["review_batches"] == 3 and result["review_requests"] == 2
    assert [item["claim_id"] for item in result["source_support"]] == list(range(1, 18))
    assert run()["review_requests"] == 0
    state["effective_config"] = {"model": "different"}
    assert run()["review_requests"] == 8


@pytest.mark.parametrize("failure", ["conditions", "whole", "quote", "ids", "source"])
def test_batch_checks_cannot_bypass_evidence_or_final_coverage(failure):
    state, report = material()
    model = Reviewer(failure)
    if failure in {"conditions", "ids", "source"}:
        with pytest.raises(ReportReviewFormatError):
            asyncio.run(review_report(model, state, report))
    else:
        decision = asyncio.run(review_report(model, state, report))
        assert not decision["passed"] and "source_support" not in decision
        if failure == "quote":
            assert decision["issue_claim_ids"] == [2]
            assert len(decision["verified_claim_support"]) == 16
        else:
            assert decision["issues"] == ["Contradictory conclusions"]
    assert model.calls["whole"] == int(failure in {"whole", "conditions"})


def test_large_report_budget_is_bounded_across_revisions():
    context = ReportReviewContext()
    state, report = material()
    state["_report_review_context"] = context
    model = Reviewer()
    assert asyncio.run(review_report(model, state, report))["passed"]
    assert (context.read_limit, context.request_limit) == (11, 18)
    with pytest.raises(ReportReviewBudgetError):
        asyncio.run(review_report(model, state, report.replace("sample", "group")))
    assert context.reads == 11 and context.requests <= 18
    assert model.active == 0 and model.peak == 2


def test_stable_group_size_and_all_original_ids():
    for size in range(9, 81):
        rows = [{"claim_id": i, "text": f"sample [{i % 3 + 1}]"} for i in range(1, size+1)]
        groups = plan_batches(rows, {}, [], [])
        assert all((4 if size == 9 else 5) <= len(items) <= 8 for items, _ in groups)
        assert sorted(row["claim_id"] for items, _ in groups for row in items) == list(range(1, size+1))
        assert len(groups) <= 10


def test_round_timeout_closes_both_active_batches_and_does_not_start_the_queue(monkeypatch):
    from deep_research import review_stream

    monkeypatch.setattr(review_stream, "ROUND_SECONDS", 0.25)
    state, report = material()
    context = ReportReviewContext()
    state["_report_review_context"] = context
    saved, opened, closed = {}, [], []
    context.saved_step = lambda key, *val: saved.update({key: val[0]}) if val else saved.get(key)

    class Stalled(Reviewer):
        async def ainvoke(self, messages):
            text = messages[-1].content
            if "<Claims to check>" not in text:
                return await super().ainvoke(messages)
            batch = items(text, "Claims to check")[0]["claim_id"]
            opened.append(batch)
            try:
                await asyncio.sleep(5)
            finally:
                closed.append(batch)

    with pytest.raises(ReportReviewBudgetError) as caught:
        asyncio.run(review_report(Stalled(), state, report))
    assert caught.value.diagnostics["budget_kind"] == "review_seconds"
    assert sorted(opened) == sorted(closed) == [1, 2]
    assert len(saved) == 1 and not context.progress.active
    resumed = ReportReviewContext()
    resumed.saved_step = context.saved_step
    model = Reviewer()
    result = asyncio.run(review_report(model, {**state, "_report_review_context": resumed}, report))
    assert result["passed"] and model.calls["selection"] == 0


def test_completed_source_selection_is_saved_for_the_revised_draft_too():
    state, report = material()
    context, model = ReportReviewContext(), Reviewer("whole")
    state["_report_review_context"] = context

    def store(cache):
        return lambda key, *val: cache.update({key: val[0]}) if val else cache.get(key)

    context.saved_step = store({})
    first = asyncio.run(review_report(model, state, report))
    assert not first["passed"]
    revised = report.replace("sample", "group")
    second_cache = {}
    context.saved_step = store(second_cache)
    with pytest.raises(ReportReviewBudgetError):
        asyncio.run(review_report(model, state, revised))
    resumed = ReportReviewContext()
    resumed.saved_step = store(second_cache)
    approved = Reviewer()
    result = asyncio.run(review_report(approved, {**state, "_report_review_context": resumed}, revised))
    assert result["passed"] and approved.calls["selection"] == 0
    assert result["review_requests"] == 4
