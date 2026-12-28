"""Correct failed evidence selections without replaying successful steps."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage

from deep_research import source_evidence
from deep_research.report_review import ReportReviewContext, ReportReviewFormatError, review_report
from tests.test_report_review_support import passage


def answer(payload):
    return AIMessage(content=json.dumps(payload), response_metadata={"finish_reason": "stop"})


def material():
    with source_evidence.capture_source_evidence() as records:
        source_evidence.record_source_evidence("https://example.com/measured", {
            "raw_content": "\n\nMeasured gain was 3% only in saline water.\n",
        })
    return {"sources": [{"url": records[0]["url"]}], "source_evidence": records}


def selection():
    return {"prerequisites": [], "prerequisites_absent_reason": "Only a limited measurement is given.",
            "conditions": [{"condition": "The measurement applies only in saline water.",
                            "source": passage(3, 3)}]}


def supported(line):
    return {"passed": True, "issues": [],
            "support": [{"claim_id": 1, "evidence": [passage(line, line)]}],
            "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}]}


@pytest.mark.parametrize("first_error", ["blank", "json"])
def test_two_corrections_use_the_latest_position_and_replay_only_valid_receipts(first_error):
    first = answer(supported(1)) if first_error == "blank" else AIMessage(
        content="PRIVATE_INVALID_RESPONSE", response_metadata={"finish_reason": "stop"})
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
        answer(selection()), first, answer(supported(2)), answer(supported(3)),
        answer({"checks": [{"claim_id": 1, "issue": ""}]}),
    ]))
    state, report, cache = material(), "仅盐水中测得 3% 增益。", {}
    context = ReportReviewContext()
    context.saved_step = lambda key, *value: cache.update({key: value[0]}) if value else cache.get(key)
    result = asyncio.run(review_report(model, {**state, "_report_review_context": context}, report))
    assert result["passed"] and len(result["source_support"]) == 1
    assert (context.reads, context.requests, context.format_retries) == (3, 5, 2)
    assert max(context.step_attempts.values()) == 3
    attempts = [call.args[0] for call in model.ainvoke.await_args_list[1:4]]
    assert all(messages[-1].content == attempts[0][-1].content for messages in attempts)
    assert "Source 1 的第 2 至 2 行只有空白" in attempts[-1][0].content
    assert "PRIVATE_INVALID_RESPONSE" not in str(attempts[-1])
    assert all(p["start_line"] == 3 for item in cache.values() for support in item.get("support", [])
               for p in support["evidence"])
    assert result["source_support"][0]["evidence"][0]["start"] == 2

    resumed = ReportReviewContext()
    resumed.saved_step = context.saved_step
    replay = SimpleNamespace(ainvoke=AsyncMock(side_effect=AssertionError("Validated steps must replay")))
    again = asyncio.run(review_report(replay, {**state, "_report_review_context": resumed}, report))
    assert again["source_support"] == result["source_support"]
    assert resumed.requests == replay.ainvoke.await_count == 0


def test_second_correction_failure_keeps_last_diagnostic_and_never_saves_blank_support():
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
        answer(selection()), answer(supported(1)), answer(supported(2)), answer(supported(1)),
    ]))
    context, cache = ReportReviewContext(), {}
    context.saved_step = lambda key, *value: cache.update({key: value[0]}) if value else cache.get(key)
    with pytest.raises(ReportReviewFormatError) as caught:
        asyncio.run(review_report(model, {**material(), "_report_review_context": context},
                                   "仅盐水中测得 3% 增益。"))
    assert caught.value.diagnostics["validation_error_types"] == ["empty_source_passage"]
    assert caught.value.diagnostics["start_line"] == caught.value.diagnostics["end_line"] == 1
    assert (context.reads, context.requests, context.format_retries) == (2, 4, 2)
    assert model.ainvoke.await_count == 4
    assert all("support" not in value for value in cache.values())
