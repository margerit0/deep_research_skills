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
            if "<Conditions to check>" in content:
                self.calls["planning"] += 1
                answer = {"omissions": []}
            elif "<Verified sources>" in content:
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
        with pytest.raises(ReportReviewFormatError) as error:
            asyncio.run(review_report(model, state, report))
        if failure in {"ids", "source"}:
            assert model.calls["claim", 2] == 3
            assert error.value.diagnostics["validation_error_types"] == ["invalid_batch_support"]
    else:
        decision = asyncio.run(review_report(model, state, report))
        assert not decision["passed"] and "source_support" not in decision
        if failure == "quote":
            assert decision["issue_claim_ids"] == [2]
            assert len(decision["verified_claim_support"]) == 16
        else:
            assert decision["issues"] == ["Contradictory conclusions"]
    assert model.calls["whole"] == (3 if failure == "conditions" else int(failure == "whole"))


@pytest.mark.parametrize("corrections", [1, 2, None])
def test_batch_blank_source_passage_allows_two_corrections_before_saving(corrections):
    state, report = material()
    for row in state["source_evidence"]:
        row["text"] = row["text"].split("\n", 1)[0] + "\n\nOnly saline water."
        row["end"] = row["body_characters"] = len(row["text"])
        import hashlib
        row["body_sha256"] = hashlib.sha256(row["text"].encode()).hexdigest()
        row["text_sha256"] = row["body_sha256"]
    calls, saved = [], {}
    context = ReportReviewContext()
    context.saved_step = lambda key, *value: saved.update({key: value[0]}) if value else saved.get(key)

    class BlankReader(Reviewer):
        async def ainvoke(self, messages):
            response = await super().ainvoke(messages)
            content = messages[-1].content
            if "<Indexed source evidence>" in content and "<Claims to check>" in content:
                claims = items(content, "Claims to check")
                if claims[0]["claim_id"] == 2:
                    calls.append(messages)
                    data = json.loads(response.content)
                    line = 3 if corrections is not None and self.calls["claim", 2] == corrections + 1 else 2
                    for item in data["support"]:
                        item["evidence"][0].update(start_line=line, end_line=line)
                    response.content = json.dumps(data)
            return response

    model = BlankReader()
    run = review_report(model, {**state, "_report_review_context": context}, report)
    if corrections is not None:
        result = asyncio.run(run)
        assert result["passed"] and len(result["source_support"]) == 17
        assert model.calls["whole"] == 1 and model.calls["excerpt", 2] == 1
        assert (context.reads, context.requests) == (8, 8 + corrections)
    else:
        with pytest.raises(ReportReviewFormatError) as caught:
            asyncio.run(run)
        info = caught.value.diagnostics
        assert info["validation_error_types"] == ["empty_source_passage"]
        assert (info["source_id"], info["start_line"], info["end_line"], info["visible_line_count"]) == (2, 2, 2, 3)
        assert model.calls["whole"] == 0 and model.calls["excerpt", 2] == 0
    assert model.calls["claim", 2] == (corrections + 1 if corrections is not None else 3)
    assert context.format_retries == (corrections if corrections is not None else 2)
    assert model.calls["claim", 1] == model.calls["claim", 3] == 1
    assert all(messages[-1].content == calls[0][-1].content for messages in calls)
    assert "Source 2 的第 2 至 2 行只有空白" in calls[-1][0].content
    assert not any(p["start_line"] == p["end_line"] == 2
                   for value in saved.values() for item in value.get("support", []) for p in item["evidence"])


def test_large_report_budget_is_bounded_across_revisions():
    context = ReportReviewContext()
    state, report = material()
    state["_report_review_context"] = context
    model = Reviewer()
    assert asyncio.run(review_report(model, state, report))["passed"]
    assert (context.read_limit, context.request_limit) == (40, 47)
    for word in ("group", "case"):
        assert asyncio.run(review_report(model, state, report.replace("sample", word)))["passed"]
    with pytest.raises(ReportReviewBudgetError):
        asyncio.run(review_report(model, state, report.replace("sample", "trial")))
    assert context.reads == context.requests == 22
    assert model.active == 0 and model.peak == 2


@pytest.mark.parametrize("valid_retry", [True, False])
def test_invalid_gap_corrected_before_receipt_and_shared_defect_preserves_siblings(valid_retry):
    class GapReader(Reviewer):
        async def ainvoke(self, messages):
            response = await super().ainvoke(messages)
            content = messages[-1].content
            if "<Indexed source evidence>" in content and "<Claims to check>" in content:
                claims = items(content, "Claims to check")
                if claims[0]["claim_id"] == 2:
                    first = self.calls["claim", 2] == 1
                    data = json.loads(response.content)
                    gaps = [{"claim_id": 2, "source_id": 999}] if first or not valid_retry else []
                    data.update(passed=False, issues=["Both overstate applicability"], issue_claim_ids=[2, 5],
                                evidence_gaps=gaps)
                    response.content = json.dumps(data)
            return response

    state, report = material()
    context, model, cache = ReportReviewContext(), GapReader(), {}
    context.saved_step = lambda key, *val: cache.update({key: val[0]}) if val else cache.get(key)
    review = review_report(model, {**state, "_report_review_context": context}, report)
    if valid_retry:
        result = asyncio.run(review)
        assert not result["passed"] and result["issue_claim_ids"] == [2, 5]
        assert {p["claim_id"] for p in result["verified_claim_support"]} == set(range(1, 18)) - {2, 5}
    else:
        with pytest.raises(ReportReviewFormatError) as error:
            asyncio.run(review)
        assert error.value.diagnostics["validation_error_types"] == ["invalid_evidence_gap"]
    assert not any(row.get("evidence_gaps") for row in cache.values())
    assert model.calls["claim", 2] == (2 if valid_retry else 3) and model.calls["whole"] == 0
    assert context.format_retries == (1 if valid_retry else 2)


def test_oversized_report_is_never_silently_truncated():
    state, report = material(161)
    model = Reviewer()
    decision = asyncio.run(review_report(model, state, report))
    assert not decision["passed"] and "160" in decision["issues"][0]
    assert not model.calls and not decision.get("source_support")


@pytest.mark.parametrize("corrected", [True, False])
def test_consistency_cannot_replace_verified_evidence(corrected):
    class FinalReader(Reviewer):
        async def ainvoke(self, messages):
            response = await super().ainvoke(messages)
            if "<Verified sources>" in messages[-1].content:
                data = json.loads(response.content)
                if self.calls["whole"] == 1 or not corrected:
                    data["evidence_gaps"] = [{"claim_id": 1, "source_id": 999}]
                else:
                    data = {"passed": False, "issues": ["Missing exception"], "issue_claim_ids": [1]}
                response.content = json.dumps(data)
            return response

    state, report = material()
    context = ReportReviewContext()
    model = FinalReader()
    run = review_report(model, {**state, "_report_review_context": context}, report)
    if corrected:
        result = asyncio.run(run)
        assert not result["passed"] and result["rejection_step"] == "consistency_review"
        assert result["issue_claim_ids"] == [1] and len(result["verified_claim_support"]) == 17
    else:
        with pytest.raises(ReportReviewFormatError) as error:
            asyncio.run(run)
        assert error.value.diagnostics["validation_error_types"] == ["extra_forbidden"]
    assert model.calls["whole"] == (2 if corrected else 3)
    assert context.format_retries == (1 if corrected else 2)
    assert (context.reads, context.requests) == (8, 9 if corrected else 10)


def archive_material(monkeypatch):
    """Three batches, with a longer version of the second batch's cited page in storage."""
    from deep_research import source_evidence

    monkeypatch.setattr(source_evidence, "WRITER_LIMIT", 8000)
    # Reading the entire cited page will displace the last background page.
    short = "Group 1\nOnly saline water.\n"
    padding = source_evidence.WRITER_LIMIT - 3 * len(short)
    with capture_source_evidence() as records:
        for n in range(1, 5):
            body = f"Group {n}\nOnly saline water.\n" + ("x" * padding if n in (2, 4) else "")
            record_source_evidence(f"https://example.org/trial{n}", {"raw_content": body})
    state = {"sources": [{"url": r["url"]} for r in records], "source_evidence": records}
    _, report = material()
    return state, report


class ArchiveReviewer(Reviewer):
    async def ainvoke(self, messages):
        response = await super().ainvoke(messages)
        content = messages[-1].content
        if "<Indexed source evidence>" in content and "原文复查" in content:
            assert [row["claim_id"] for row in items(content, "Claims to check")] == [2]
            # A fresh model read can select a different passage even on the same page.
            data = json.loads(response.content)
            for item in data["support"]:
                item["evidence"][0]["start_line"] = 2
            response.content = json.dumps(data)
        if "<Claim source excerpts>" in content and self.failure == "quote":
            rows = items(content, "Claim source excerpts")
            if rows[0]["claim_id"] == 2 and "Group 2" not in rows[0]["excerpts"][0]["text"]:
                data = json.loads(response.content)
                data["checks"][0]["issue"] = ""
                response.content = json.dumps(data)
        return response


def test_archive_budget_preserves_completed_batch_findings(monkeypatch):
    state, report = archive_material(monkeypatch)
    context = ReportReviewContext()
    context.reads = 31
    state["_report_review_context"] = context
    model = ArchiveReviewer("quote")
    result = asyncio.run(review_report(model, state, report))
    assert not result["passed"] and result["issue_claim_ids"] == [2]
    assert len(result["verified_claim_support"]) == 16
    # The entire page now fits on the first read, but its excerpt was too narrow.
    assert result["archive_check"]["ranges"] == []
    assert result["archive_check"]["status"] == "budget_exhausted"
    assert result["review_model_reads"] == 38 and result["review_requests"] == 7
    assert model.calls["whole"] == 0


@pytest.mark.parametrize(("reads", "requests", "enough"), [(31, 31, False), (0, 38, False),
                                                          (30, 37, True), (0, 0, True)])
def test_archive_reuses_unchanged_batches_and_reserves_consistency(monkeypatch, reads, requests, enough):
    state, report = archive_material(monkeypatch)
    receipts = {}
    model = ArchiveReviewer("quote")

    def run(used_reads=0, used_requests=0):
        context = ReportReviewContext()
        context.reads, context.requests = used_reads, used_requests
        context.saved_step = lambda key, *val: receipts.update({key: val[0]}) if val else receipts.get(key)
        return asyncio.run(review_report(model, {**state, "_report_review_context": context}, report))

    result = run(reads, requests)
    if not enough:
        assert not result["passed"] and result["archive_check"]["status"] == "budget_exhausted"
        assert result["issue_claim_ids"] == [2] and model.calls["whole"] == 0
        assert sum(model.calls.values()) == 7
    else:
        assert result["passed"] and result["archive_check"]["status"] == "rechecked"
        assert len(result["source_support"]) == 17
        assert model.calls["whole"] == 1 and sum(model.calls.values()) == 10
        assert result["review_model_reads"] == reads + 10
        assert result["review_requests"] == requests + 10
        assert run()["review_requests"] == 0
    for step in ("claim", "excerpt"):
        assert model.calls[step, 1] == model.calls[step, 3] == 1
        assert model.calls[step, 2] == (2 if enough else 1)


def test_old_expanded_batch_rejection_survives_recovery(monkeypatch):
    state, report = archive_material(monkeypatch)
    receipts = {}

    def run(model, inputs):
        context = ReportReviewContext()
        context.saved_step = lambda key, *val: receipts.update({key: val[0]}) if val else receipts.get(key)
        return asyncio.run(review_report(model, {**inputs, "_report_review_context": context}, report))

    # Simulate an older execution that also rechecked unrelated batches.
    page = state["source_evidence"][1]
    query = {(page["url"], page["body_sha256"]): "saline water"}
    assert run(ArchiveReviewer(), {**state, "_archive_queries": query})["passed"]
    for key, decision in list(receipts.items()):
        if checks := decision.get("checks"):
            if checks[0]["claim_id"] == 1:
                checks[0]["issue"] = "Earlier recheck rejected this passage"
            if checks[0]["claim_id"] == 3:
                del receipts[key]

    model = ArchiveReviewer("quote")
    decision = run(model, state)
    assert decision["issue_claim_ids"] == [1] and not decision["passed"]
    assert "Earlier recheck rejected" in decision["issues"][0]
    assert model.calls["whole"] == 0
    assert model.calls["excerpt", 3] == 1
    assert model.calls == Counter({("excerpt", 3): 1, "planning": 1})
    assert run(model, state)["review_requests"] == 0


@pytest.mark.parametrize("eligible", [True, False])
def test_rejected_draft_plans_condition_edits_without_overriding_rejection(eligible):
    class Planner(Reviewer):
        async def ainvoke(self, messages):
            response = await super().ainvoke(messages)
            content = messages[-1].content
            if "<Conditions to check>" in content:
                row = items(content, "Conditions to check")[0]
                assert row["source_excerpt"] and row["editable"][0]["claim_id"] == 1
                response.content = json.dumps({"omissions": [
                    {"condition_id": 1, "claim_id": 1 if eligible else 2, "issue": "Missing prerequisite"}
                ]})
            return response

    state, report = material()
    model = Planner("quote")
    result = asyncio.run(review_report(model, state, report))
    assert not result["passed"] and "source_support" not in result
    assert model.calls["whole"] == 0 and model.calls["planning"] == (1 if eligible else 3)
    assert result["issue_claim_ids"] == ([2, 1] if eligible else [2])
    assert ("omission_scan_error" in result) != eligible


@pytest.mark.parametrize("case", ["error", "correct_neighbor", "wrong_quote", "different_paragraph", "unknown_target"])
def test_rejected_draft_closes_only_semantically_identified_same_block_premises(case):
    import hashlib
    from deep_research.report_review import source_excerpt

    state, report = material()
    original = "Only saline water for sample 0[1]."
    premise = "乙的 skills 是编排层配置 [1]。"
    report = report.replace(original, premise)
    if case == "different_paragraph":
        report = report.replace(premise + "\n", premise + "\n\n")
    calls, excerpt_context = [], []

    class PremiseReader(Reviewer):
        async def ainvoke(self, messages):
            response = await super().ainvoke(messages)
            content = messages[-1].content
            if "<Claim source excerpts>" in content:
                group = items(content, "Claim source excerpts")
                if any(row["claim_id"] == 2 for row in group):
                    data = json.loads(response.content)
                    next(row for row in data["checks"] if row["claim_id"] == 2)["issue"] = "比较判断的前提有实质问题。"
                    response.content = json.dumps(data)
                    excerpt_context.append(items(content, "Read-only paragraph context"))
            if "<Conditions to check>" in content:
                calls.append(messages)
                answer = {"omissions": [], "premise_issues": []}
                if case != "correct_neighbor":
                    assert "<Indexed source evidence>" in content
                    source = int(next(n for n, url in re.findall(
                        r'^Source (\d+): .*?"url": "([^"]+)"', content, re.M,
                    ) if url == state["source_evidence"][0]["url"]))
                    answer["premise_issues"] = [{
                        "rejected_claim_id": 17 if case == "unknown_target" else 2, "claim_id": 1,
                        "quote": premise + "错字" if case == "wrong_quote" else premise,
                        "issue": "该前提把安装到 agent 的 skills 描述为外部编排层，改变了类型比较结论。",
                        "source": {"source_id": source, "start_line": 1, "end_line": 2},
                    }]
                response.content = json.dumps(answer)
            return response

    model = PremiseReader()
    result = asyncio.run(review_report(model, state, report))
    assert not result["passed"] and "source_support" not in result and model.calls["whole"] == 0
    assert model.calls["claim", 1] == model.calls["claim", 2] == 1  # Separate source batches.
    if case == "error":
        assert result["issue_claim_ids"] == [2, 1] and result["issues"][1].startswith("断言 1 ")
        assert {row["claim_id"] for row in result["verified_claim_support"]} == set(range(1, 18)) - {1, 2}
        retained = next(row for row in result["rejected_source_support"] if row["claim_id"] == 1)
        assert retained["evidence"]
        record = result["premise_issues"][0]
        assert record["rejected_claim_id"] == 2 and record["claim_id"] == 1
        assert report[record["start"]:record["end"]] == premise
        assert record["claim_sha256"] == hashlib.sha256(premise.encode()).hexdigest()
        assert source_excerpt(record["source"], {"sources": state["source_evidence"]})
        assert len(calls) == 1 and not result.get("omission_scan_error")
    else:
        assert result["issue_claim_ids"] == [2] and not result.get("premise_issues")
        assert 1 in {row["claim_id"] for row in result["verified_claim_support"]}
        assert len(calls) == (1 if case == "correct_neighbor" else 3)
        assert bool(result.get("omission_scan_error")) == (case != "correct_neighbor")
    neighbors = excerpt_context[0]["2"]
    assert (1 in {row["claim_id"] for row in neighbors}) == (case != "different_paragraph")
    assert all(not {"evidence", "source", "passed"} & row.keys() for row in neighbors)
    assert result["claim_context_version"] == 1


def test_premise_planning_without_real_sources_cannot_invent_an_edit():
    from deep_research.report_review import _plan_omissions

    model = Reviewer()
    claims = [{"claim_id": 1, "text": "第一条。"}, {"claim_id": 2, "text": "依赖前述结论。"}]
    scan, _ = asyncio.run(_plan_omissions(
        model, ReportReviewContext(), "第一条。依赖前述结论。", [], claims, [], {}, {},
        findings=[{"claim_id": 2, "issue": "A specific rejection"}],
    ))
    assert not scan.premise_issues and not scan.omissions and not model.calls


def test_excerpt_receipts_are_isolated_when_only_read_only_context_changes():
    from deep_research.report_review import review_source_excerpts, source_anchor, SourcePassage

    state, _ = material()
    evidence = {"sources": state["source_evidence"]}
    claim = {"claim_id": 2, "text": "对比结论 [1]。"}
    support = [{"claim_id": 2, "evidence": [source_anchor(
        SourcePassage(source_id=1, start_line=1, end_line=2), evidence, "", "stop",
    )]}]
    report = "前提原句 [1]。对比结论 [1]。"
    cache, requests = {}, []

    class ContextReader:
        async def ainvoke(self, messages):
            requests.append(messages)
            return AIMessage(content=json.dumps({"checks": [{"claim_id": 2, "issue": ""}]}),
                             response_metadata={"finish_reason": "stop"})

    def run(text):
        context = ReportReviewContext()
        context.saved_step = lambda key, *value: cache.update({key: value[0]}) if value else cache.get(key)
        return asyncio.run(review_source_excerpts(
            ContextReader(), [claim], support, evidence, context, {"warnings": [], "suggestions": []}, report=text,
        ))

    assert not run(report) and not run(report) and len(requests) == 1
    assert not run(report.replace("前提原句", "已改变前提")) and len(requests) == 2
    assert items(requests[0][-1].content, "Claim source excerpts") == items(requests[1][-1].content, "Claim source excerpts")
    assert items(requests[0][-1].content, "Read-only paragraph context") != items(requests[1][-1].content, "Read-only paragraph context")


@pytest.mark.parametrize("prefix", [
    "claim 2/5", "断言 2、5", "Claims 2 and 5", "断言2和断言5", "断言 2 与 5", "断言 2 以及 5",
    "断言 2 与断言 5", "Claims 2 and claim #5", "断言2及断言5", "claim 2 & claim 5",
])
def test_grouped_issue_preserves_sibling_proof_and_local_repair(prefix):
    from deep_research.report_repair import plan_claim_revision
    from deep_research.report_review import review_record

    class GroupedReader(Reviewer):
        async def ainvoke(self, messages):
            response = await super().ainvoke(messages)
            content = messages[-1].content
            if "<Indexed source evidence>" in content and "<Claims to check>" in content:
                if items(content, "Claims to check")[0]["claim_id"] == 2:
                    data = json.loads(response.content)
                    data.update(passed=False, issues=[prefix + " 缺少条件"], issue_claim_ids=[2, 5])
                    response.content = json.dumps(data)
            return response

    state, report = material()
    result = asyncio.run(review_report(GroupedReader(), state, report))
    assert not result["passed"] and result["issue_claim_ids"] == [2, 5]
    assert result["issues"] == ["断言 2 缺少条件", "断言 5 缺少条件"]
    assert {row["claim_id"] for row in result["verified_claim_support"]} == set(range(1, 18)) - {2, 5}
    saved = review_record(report, "draft", {**result, "status": "completed"})
    assert list(plan_claim_revision(state, report, saved).spans) == [2, 5]


@pytest.mark.parametrize("prefix,ids", [
    ("claim 2/6", [2, 5]), ("claim 2/5/6", [2, 5]), ("claim 2/5", [2, 99]),
    ("claim 2/5", [2, 2]), ("claim 2/5 and claim 6", [2, 5]),
    ("断言2与6", [2, 5]), ("断言2以及5及6", [2, 5]), ("claim 2 or 5", [2, 5]),
    ("断言2至5", [2, 5]), ("Claim 2–5", [2, 5]), ("Claims 2 and 5 or 6", [2, 5]),
])
def test_ambiguous_grouped_issue_keeps_a_global_blocker(prefix, ids):
    from deep_research.report_review import BatchDecision, _located_issues

    claims = [{"claim_id": n, "text": "Claim text."} for n in (2, 5, 6)]
    decision = BatchDecision(passed=False, issues=[prefix + " 缺少条件"], issue_claim_ids=ids)
    assert 0 in _located_issues(decision, claims)


@pytest.mark.parametrize("connector", ["与", "以及", "和", "及", "、", ",", "/", "&", "and"])
def test_explicit_target_list_has_one_normalized_issue_per_exact_target(connector):
    from deep_research.report_review import BatchDecision, _located_issues
    from deep_research.report_repair import _target_ids

    for targets in ([3, 11], [7, 12, 20]):
        prefix = "断言 " + f" {connector} 断言 ".join(map(str, targets))
        claim_rows = [{"claim_id": number, "text": "Reviewed original."} for number in [*targets, 30]]
        decision = BatchDecision(passed=False, issues=[prefix + " 均遗漏实际例外。"], issue_claim_ids=list(targets))
        assert _located_issues(decision, claim_rows) == list(targets)
        assert decision.issues == [f"断言 {number} 均遗漏实际例外。" for number in targets]
        assert _target_ids(decision.model_dump(), claim_rows) == list(targets)


@pytest.mark.parametrize("reference", [
    "（见 claims 4、13、43）", "(see Claims 4, 13 and 43)", "涉及断言4以及断言13及断言43，",
])
def test_shared_issue_locates_an_explicit_list_inside_the_complete_finding(reference):
    from deep_research.report_review import BatchDecision, _located_issues
    from deep_research.report_repair import _target_ids

    claims = [{"claim_id": n, "text": "Reviewed original."} for n in (4, 13, 14, 23, 25, 27, 33, 43)]
    before, after = "候选稿把独立实例描述为同一会话内的成员", "，但来源说明每个实例有自己的上下文；应保留独立实例这个限定。"
    decision = BatchDecision(passed=False, issues=[before + reference + after], issue_claim_ids=[4, 13, 43])

    assert _located_issues(decision, claims) == [4, 13, 43]
    assert _target_ids(decision.model_dump(), claims) == [4, 13, 43]
    assert all(before in issue and after in issue for issue in decision.issues)
    assert all(issue.startswith(f"断言 {n} ") for n, issue in zip((4, 13, 43), decision.issues))


@pytest.mark.parametrize("reference", [
    "（见 claims 4、13、44）", "（见 claims 4、13、43、43）", "（见 claims 4、13、43 or 14）",
    "（见 claims 4、13、43 至 44）", "（见 claims 4、13、43），另有 claim 14",
    "（见 claims 4、13），再见 claims 13、43", "（见 claims 4–43）", "（见 claim 4）",
])
def test_shared_issue_with_ambiguous_embedded_targets_stays_blocked(reference):
    from deep_research.report_review import BatchDecision, _located_issues

    claims = [{"claim_id": n, "text": "Reviewed original."} for n in (4, 13, 14, 43, 44)]
    decision = BatchDecision(passed=False, issues=["候选稿缺少限定" + reference], issue_claim_ids=[4, 13, 43])
    assert 0 in _located_issues(decision, claims)


def test_shared_omission_uses_only_explicit_same_version_target():
    from deep_research.report_repair import plan_claim_revision
    from deep_research.report_review import review_record

    state, report = material()
    approved = asyncio.run(review_report(Reviewer(), state, report))
    decision = review_record(report, "draft", {
        "status": "completed", "passed": False, "rejection_step": "consistency_review",
        "issues": ["Missing prerequisite https://example.org/trial1"], "issue_claim_ids": [2, 4, 6],
        "verified_claim_support": approved["source_support"], "source_conditions": approved["source_conditions"],
    })
    assert list(plan_claim_revision(state, report, decision).spans) == [4]
    decision["source_conditions"][0]["source"]["body_sha256"] = "0" * 64
    assert plan_claim_revision(state, report, decision) is None


def test_stable_group_size_and_all_original_ids():
    for size in range(9, 161):
        rows = [{"claim_id": i, "text": f"sample [{i % 3 + 1}]"} for i in range(1, size+1)]
        groups = plan_batches(rows, {}, [], [])
        assert all((4 if size == 9 else 5) <= len(items) <= 8 for items, _ in groups)
        assert sorted(row["claim_id"] for items, _ in groups for row in items) == list(range(1, size+1))
        assert len(groups) <= 20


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
    context.reads = context.read_limit - 3
    with pytest.raises(ReportReviewBudgetError):
        asyncio.run(review_report(model, state, revised))
    resumed = ReportReviewContext()
    resumed.saved_step = store(second_cache)
    approved = Reviewer()
    result = asyncio.run(review_report(approved, {**state, "_report_review_context": resumed}, revised))
    assert result["passed"] and approved.calls["selection"] == 0
    assert result["review_requests"] == 4


@pytest.mark.parametrize("count,pending,excerpt_only", [
    (107, {20, 40, 51, 52, 61, 65, 70, 74, 77, 82, 85, 90, 106}, 77),
    (23, {3, 8, 19, 22}, 8),
])
def test_verification_summary_keeps_all_pending_claims_before_compatibility_truncation(count, pending, excerpt_only):
    class SummaryReader(Reviewer):
        async def ainvoke(self, messages):
            content = messages[-1].content
            if "<Indexed source evidence>" in content and "<Claims to check>" in content:
                group = items(content, "Claims to check")
                self.calls["claim", group[0]["claim_id"]] += 1
                visible = re.findall(r'^Source (\d+): ', content, re.M)
                assert len(group) <= 8 and visible
                passage = {"source_id": int(visible[0]), "start_line": 1, "end_line": 2}
                data = {"passed": True, "issues": [], "support": [
                    {"claim_id": claim["claim_id"], "evidence": [passage]} for claim in group
                ]}
                ids = [claim["claim_id"] for claim in group
                       if claim["claim_id"] in pending - {excerpt_only}]
                if ids:
                    data.update(passed=False, issues=[f"断言 {cid} 的计费周期缺少依据。" for cid in ids],
                                issue_claim_ids=ids)
            elif "<Claim source excerpts>" in content:
                group = items(content, "Claim source excerpts")
                self.calls["excerpt", group[0]["claim_id"]] += 1
                data = {"checks": [{"claim_id": item["claim_id"], "issue":
                                   "该摘录尚未给出完整的适用条件。" if item["claim_id"] == excerpt_only else ""}
                                  for item in group]}
            else:
                return await super().ainvoke(messages)
            return AIMessage(content=json.dumps(data), response_metadata={"status": "completed"})

    state, report = material(count)
    model = SummaryReader()
    result = asyncio.run(review_report(model, state, report))
    summary = result["verification_summary"]
    assert not result["passed"] and "source_support" not in result
    assert len(result["issues"]) == len(result["issue_claim_ids"]) == min(12, len(pending))
    assert summary["eligible_ids"] == list(range(1, count + 1))
    assert summary["verified_ids"] == sorted(set(range(1, count + 1)) - pending)
    assert summary["pending_ids"] == sorted(pending)
    assert {item["claim_id"] for item in summary["findings"]} == pending
    assert any(item["claim_id"] == excerpt_only for item in summary["findings"])
    assert all(0 < len(item["message"]) <= 1000 for item in summary["findings"])
    assert "_verification_findings" not in result and model.calls["whole"] == 0
    from deep_research.report_review import review_record
    serialized = json.loads(json.dumps(review_record(report, "saved-writing-attempt", {
        "status": "completed", **result,
    })))
    assert serialized["verification_summary"] == summary and not serialized["passed"]


def test_whole_report_refusal_does_not_become_pass_when_all_individual_claims_are_verified():
    state, report = material(17)
    result = asyncio.run(review_report(Reviewer("whole"), state, report))
    summary = result["verification_summary"]
    assert not result["passed"] and result["rejection_step"] == "consistency_review"
    assert summary["verified_ids"] == list(range(1, 18)) and summary["pending_ids"] == []
    assert summary["findings"] == [{"claim_id": 0, "message": "Contradictory conclusions"}]


def test_r5_rejected_batch_retains_its_located_quote_without_promoting_a_pass():
    from copy import deepcopy
    from hashlib import sha256
    from deep_research.report_review import review_record, source_excerpt

    class LocatedRejectedReader(Reviewer):
        async def ainvoke(self, messages):
            response = await super().ainvoke(messages)
            content = messages[-1].content
            if "<Indexed source evidence>" in content and "<Claims to check>" in content:
                data = json.loads(response.content)
                if any(row["claim_id"] == 2 for row in data["support"]):
                    support = next(row for row in data["support"] if row["claim_id"] == 2)
                    support["evidence"][0]["quote"] = "Only saline water."
                    data.update(passed=False, issues=["断言 2 漏掉原文中的必要限定。"], issue_claim_ids=[2])
                    response.content = json.dumps(data)
            return response

    state, report = material()
    original = deepcopy(state)
    model = LocatedRejectedReader()
    result = asyncio.run(review_report(model, state, report))
    assert not result["passed"] and model.calls["whole"] == 0
    assert 2 not in {row["claim_id"] for row in result["verified_claim_support"]}
    rejected = next(row for row in result["rejected_source_support"] if row["claim_id"] == 2)
    assert rejected["location_only"] is True
    anchor = next(anchor for anchor in rejected["evidence"]
                  if anchor["quote_sha256"] == sha256(b"Only saline water.").hexdigest())
    assert anchor["location_only"] is True
    assert any(row["source_id"] == anchor["source_id"] and row["url"] == anchor["url"]
               and row["body_sha256"] == anchor["body_sha256"]
               and row["start"] <= anchor["start"] < anchor["end"] <= row["end"]
               for row in result["batch_ranges"][anchor["batch_id"] - 1])
    assert source_excerpt(anchor, {"sources": state["source_evidence"]}) == "Only saline water."
    saved = review_record(report, "synthetic-rejected-quote", {"status": "completed", **result})
    restored = json.loads(json.dumps(saved))
    assert next(row for row in restored["rejected_source_support"] if row["claim_id"] == 2)["evidence"] == rejected["evidence"]
    assert state == original
