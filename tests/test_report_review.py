import asyncio
import hashlib
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import httpx
from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI

from deep_research.report_review import (
    ReportReviewContext,
    ReportReviewFormatError,
    release_decision_excerpt_issues,
    review_record,
    review_report,
    revision_messages,
    source_span,
)
from deep_research.source_evidence import capture_source_evidence, record_source_evidence


@pytest.mark.parametrize("payload", [
    '{"passed": true, "issues": ["Lost exception"]}',
    '{"passed": false, "issues": []}',
    '{"passed": "true", "issues": []}',
    'Not JSON',
])
def test_invalid_review_never_means_pass(payload):
    model = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content=payload)))
    with pytest.raises(ValueError):
        asyncio.run(review_report(model, {}, "Candidate"))


def test_revision_keeps_comparison_basis_and_purpose_of_recommendations():
    decision = {"issues": ["计量周期有误", "建议扩大适用范围"]}
    prompt = revision_messages([], "待修订段落", decision, {})[-1].content
    for term in ("统计周期", "比较基线", "触发条件", "原本要做的选择", *decision["issues"]):
        assert term in prompt


def test_reviewer_receives_original_source_independent_of_notes():
    with capture_source_evidence() as evidence:
        record_source_evidence("https://example.com/v1", {"raw_content": "In 2020, 10% was a future target. Measured improvement was 3% only in saline water."})
    state = {"source_evidence": evidence, "sources": [{"url": evidence[0]["url"]}],
             "notes": ["UNSUPPORTED_INTERNAL"], "user_requirements": "约 500 字"}
    invoke = AsyncMock(side_effect=[
        AIMessage(content=json.dumps({"prerequisites": [],
            "prerequisites_absent_reason": "This passage gives only measurements and a historical target.",
            "conditions": [{"condition": "The measured gain applies only in saline water.",
            "source": {"source_id": 1, "start_line": 1, "end_line": 1}}]})),
        AIMessage(content='{"passed": false, "issues": ["Target presented as measured."]}'),
    ])
    result = asyncio.run(review_report(SimpleNamespace(ainvoke=invoke), state, "Gain is 10%."))
    prompt = str(invoke.call_args.args[0])
    assert evidence[0]["text"] in prompt and "Gain is 10%." in prompt
    assert "UNSUPPORTED_INTERNAL" not in prompt
    assert result["passed"] is False
    assert review_record("candidate", "attempt", result)["writing_attempt_id"] == "attempt"


@pytest.mark.parametrize("count,accepted", [(399, False), (500, True), (651, False)])
def test_program_counts_han_before_sources_even_when_model_says_pass(count, accepted):
    model = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content='{"passed": true, "issues": []}')))
    result = asyncio.run(review_report(model, {"user_requirements": "约 500 字中文报告"},
                                      "文" * count + "\n### 来源\n" + "源" * 200))
    assert result["body_han_count"] == count
    assert result["body_han_bounds"] == [400, 650]
    assert result["passed"] == accepted


@pytest.mark.parametrize("payload,finish,expected", [
    ('{"passed":true,"issues":[]}', 'length', 'incomplete_response'),
    ('{"passed":true,"issues":[],"private":"SECRET"}', 'stop', 'extra_forbidden'),
    ('{"passed":"SECRET","issues":[]}', 'stop', 'bool_type'),
    ('{"passed":true,"issues":', 'stop', 'json_invalid'),
])
def test_failed_review_diagnostics_exclude_response_and_validation_inputs(payload, finish, expected):
    model = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(
        content=payload, response_metadata={"finish_reason": finish})))
    with pytest.raises(ReportReviewFormatError) as caught:
        asyncio.run(review_report(model, {}, "Candidate"))
    diagnostics = caught.value.diagnostics
    assert diagnostics["response_sha256"] == hashlib.sha256(payload.encode()).hexdigest()
    assert diagnostics["response_characters"] == len(payload)
    assert diagnostics["validation_error_types"] == [expected]
    assert 'SECRET' not in json.dumps(diagnostics) + str(caught.value)
    assert model.ainvoke.await_count == (3 if expected == "json_invalid" else 1)


def test_json_repair_uses_the_shared_round_allowance_across_drafts():
    context = ReportReviewContext()
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
        AIMessage(content='{"SECRET":'),
        AIMessage(content='{"passed":false,"issues":["Missing evidence"]}'),
        AIMessage(content="not JSON"),
        AIMessage(content="still not JSON"),
    ]))
    state = {"_report_review_context": context}
    result = asyncio.run(review_report(model, state, "Candidate"))
    assert not result["passed"] and result["issues"] == ["Missing evidence"]
    first, repair = (call.args[0] for call in model.ainvoke.await_args_list)
    assert first[1].content == repair[1].content
    assert "无法解析" in repair[0].content and "SECRET" not in str(repair)
    with pytest.raises(ReportReviewFormatError) as caught:
        asyncio.run(review_report(model, state, "Revised"))
    assert caught.value.diagnostics["validation_error_types"] == ["json_invalid"]
    assert context.format_retries == 2 and model.ainvoke.await_count == 4


@pytest.mark.parametrize("finish", ["stop", "length"])
def test_json_review_preserves_thinking_and_uses_only_visible_stream_content(monkeypatch, finish):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        chunks = [
            {"role": "assistant", "reasoning_content": "PRIVATE_THINKING"},
            {"content": '{"passed":true,"issues":[]}'},
            {},
        ]
        events = ''.join('data: ' + json.dumps({
            "id": "review", "object": "chat.completion.chunk", "created": 1, "model": "test/model",
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish if index == 2 else None}],
        }) + '\n\n' for index, delta in enumerate(chunks))
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, text=events + 'data: [DONE]\n\n')

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            model = ChatOpenAI(model="test/model", api_key="test-key", base_url="https://test.invalid/v1",
                               http_async_client=client, max_retries=0).bind(
                extra_body={"thinking": {"type": "enabled"}}, reasoning_effort="high")
            return await review_report(model, {}, "Candidate")

    if finish == 'stop':
        result = asyncio.run(run())
        assert result["passed"] is True and "PRIVATE_THINKING" not in json.dumps(result)
    else:
        with pytest.raises(ReportReviewFormatError) as caught:
            asyncio.run(run())
        assert caught.value.diagnostics['finish_reason'] == 'length'
        assert caught.value.diagnostics['validation_error_types'] == ['incomplete_response']
        assert 'PRIVATE_THINKING' not in json.dumps(caught.value.diagnostics)
    assert len(requests) == 1
    assert requests[0]["thinking"] == {"type": "enabled"}
    assert requests[0]["reasoning_effort"] == "high"
    assert requests[0]["response_format"] == {"type": "json_object"}
    assert requests[0]["stream"] is True and "tools" not in requests[0]


def test_release_status_needs_acceptance_of_the_cited_proposal():
    heading = "# PEP 2468 – Example proposal"
    status_and_version = "Status:\n:   Final\n\nPython-Version:\n:   3.14"
    approval = "The Steering Council accepts PEP 2468."
    abstract = "The Council accepts PEP 1234. Phase II would make the feature officially supported."
    body = "\n\n".join((heading, status_and_version, approval, abstract))
    source = {"url": "https://peps.python.org/pep-2468", "body_sha256": "body", "start": 10, "text": body}
    evidence = {"sources": [source]}
    claims = [{"claim_id": 1, "text": "CPython 3.14 的该功能已正式支持。"}]

    quote_abstract = source_span(source, body.index(abstract), abstract)
    record = {"evidence": [quote_abstract]}
    issue = release_decision_excerpt_issues(claims, [record], evidence)[1]
    assert "适用版本" in issue
    assert "对 PEP 2468 本身的批准决定" in issue

    record["evidence"].extend([
        source_span(source, body.index(status_and_version), status_and_version),
        source_span(source, body.index(approval), approval),
    ])
    assert not release_decision_excerpt_issues(claims, [record], evidence)
