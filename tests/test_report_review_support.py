"""Audit coverage and source anchors are deterministic; entailment remains model-reviewed."""
import asyncio
import hashlib
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import httpx
from langchain_core.messages import AIMessage

from deep_research import source_evidence
from deep_research.report_review import (
    ConditionSelection, ReportReviewContext, ReportReviewFormatError,
    SourcePassage, SupplementReviewDecision, indexed_evidence_context, read_review_json, report_claims,
    review_report, source_anchor, source_excerpt,
)


def review_state():
    with source_evidence.capture_source_evidence() as records:
        source_evidence.record_source_evidence("https://example.com/v1", {
            "raw_content": "Measured gain was 3%\nonly in saline water.\nInternal seals may require inspection."
        })
    return {"source_evidence": records, "sources": [{"url": records[0]["url"]}]}


def run_review(state, report, payload, *, review_copies=1):
    support = payload.get("support", [])
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
        AIMessage(content=json.dumps(selection_payload())),
        *[AIMessage(content=json.dumps(payload)) for _ in range(review_copies)],
        excerpt_checks(*(item["claim_id"] for item in support
                         if item["evidence"] and not item.get("task_reply_ids"))),
    ]))
    return asyncio.run(review_report(model, state, report))


def excerpt_checks(*claim_ids, issues=None):
    issues = issues or {}
    return AIMessage(content=json.dumps({"checks": [
        {"claim_id": claim_id, "issue": issues.get(claim_id, "")} for claim_id in claim_ids
    ]}))


def passage(start=1, end=2, source=1):
    return {"source_id": source, "start_line": start, "end_line": end}


def selection_payload():
    return {"prerequisites": [{"condition": "Use is limited to saline water.", "source": passage()}],
            "conditions": []}


def test_claim_partition_keeps_headings_citations_versions_and_long_report_tail():
    report = "# 版本 3.13\n\n仅盐水中有效。[1] 密封需要检查。[1][2]\n### 来源\n不应成为断言"
    claims = report_claims(report)
    assert len(claims) == 2
    assert "3.13" in claims[0]["text"] and claims[0]["text"].endswith("[1]")
    assert claims[1]["text"].endswith("[1][2]")
    assert "不应成为断言" not in str(claims)
    long_report = "".join(f"事实{index}。" for index in range(201))
    separate = report_claims(long_report)
    assert len(separate) == 201 and separate[-1]["text"] == "事实200。"
    assert "".join(item["text"] for item in separate) == long_report
    result = asyncio.run(review_report(None, review_state(), long_report))
    assert not result["passed"] and "201" in result["issues"][0] and "160" in result["issues"][0]


def test_claim_partition_keeps_closing_emphasis_with_the_sentence_and_citation():
    report = "**第一条事实。**  \n**第二条事实。**[1]\n*Third fact.*[2]"
    assert [claim["text"] for claim in report_claims(report)] == [
        "**第一条事实。**", "**第二条事实。**[1]", "*Third fact.*[2]",
    ]


def test_pass_requires_complete_support_and_records_actual_source_offsets():
    state = review_state()
    report = "仅盐水中测得增益。[1] 建议先检查内部密封。[1]"
    result = run_review(state, report, {"passed": True, "issues": [],
        "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}], "support": [
        {"claim_id": 1, "evidence": [passage()]},
        {"claim_id": 2, "evidence": [passage(3, 3)]},
    ]})
    assert result["passed"] and len(result["source_support"]) == 2
    assert result["review_model_reads"] == 3
    assert result["source_conditions"][0]["source"]["body_sha256"] == state["source_evidence"][0]["body_sha256"]
    assert "_report_review_context" not in json.dumps(result)
    for support, claim in zip(result["source_support"], report_claims(report)):
        assert support["claim_sha256"] == hashlib.sha256(claim["text"].encode()).hexdigest()
        anchor = support["evidence"][0]
        text = state["source_evidence"][0]["text"][anchor["start"]:anchor["end"]]
        assert anchor["quote_sha256"] == hashlib.sha256(text.encode()).hexdigest()
        assert anchor["body_sha256"] == state["source_evidence"][0]["body_sha256"]


@pytest.mark.parametrize("case", ["linked", "legacy", "same_round", "wrong_turn", "unlinked",
                                  "no_claim", "foreign_source", "original_failed", "unknown"])
def test_only_audited_later_task_evidence_can_resolve_a_gap(case):
    from deep_research.report_coverage import reconcile_coverage

    error = {"code": "researcher_failed", "node": "supervisor_subgraph"}
    if case != "legacy":
        error.update(task_id="failed", follow_up_task_ids=[] if case == "unlinked" else ["later"])
    events = [
        {"task_id": task, "round": iteration, "topic": "Measure", "kind": kind,
         "research_id": "r", "turn_id": "t"}
        for task, iteration, status in [
            ("failed", 1, "failed"),
            ("later", 1 if case == "same_round" else 2, "failed" if case == "original_failed" else "completed"),
        ] for kind in ("delegated", status)
    ]
    if case == "unknown":
        error["code"] = "researcher_receipt_unknown"
    state = {**review_state(), "research_errors": [error], "supervisor_status": "partial",
             "active_research_id": "r", "active_turn_id": "t", "research_events": events}
    state["source_evidence"][0]["task_uses"] = [{
        "consumer_task_id": "other" if case == "foreign_source" else "later",
        "consumer_turn_id": "other" if case == "wrong_turn" else "t",
    }]
    payload = {"passed": True, "issues": [], "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}],
               "support": [{"claim_id": 1, "evidence": [passage()]}],
               "task_coverage": [{"task_id": "failed", "follow_up_task_id": "later",
                                  "claim_ids": [2 if case == "no_claim" else 1]}]}
    review = run_review(state, "仅盐水中测得增益。[1]", payload)
    assert review["passed"] and review["review_model_reads"] == 3
    errors, status = reconcile_coverage(state, [review], [error])
    if case in {"linked", "legacy"}:
        assert errors == [] and status == "completed"
        assert review["resolved_research_errors"] == [error]
        assert reconcile_coverage(state, [{**review, "passed": False}], [error]) == ([error], "partial")
    else:
        assert errors == [error] and status == "partial"


def test_internal_search_checklist_never_becomes_a_user_requirement():
    from deep_research.report_coverage import coverage_candidates
    state = {
        "active_research_id": "r", "active_turn_id": "t", "supervisor_status": "partial",
        "research_errors": [{"code": "researcher_failed"}],
        "research_events": [
            {"task_id": task, "research_id": "r", "turn_id": "t", "kind": kind, "round": iteration,
             "topic": "Compare tool A\nINTERNAL_ONLY: enumerate every API and release date"}
            for task, iteration, outcome in [("a", 1, "failed"), ("b", 2, "completed")]
            for kind in ("delegated", outcome)
        ],
    }
    pairs = coverage_candidates(state)
    assert len(pairs) == 1 and pairs[0]["topic"] == "Compare tool A"
    assert "INTERNAL_ONLY" not in str(pairs)


@pytest.mark.parametrize("damage", [None, "quote_sha256", "body_sha256", "end"])
def test_revision_reuses_only_line_verified_conditions_and_rechecks_every_claim(damage):
    state = review_state()
    first = run_review(state, "Draft", {"passed": False, "issues": ["Missing scope"]})
    if damage:
        first["source_conditions"][0]["source"][damage] = 1 if damage == "end" else "a" * 64
    context = ReportReviewContext()
    context.previous_conditions = first
    state["_report_review_context"] = context
    replies = [AIMessage(content=json.dumps(selection_payload()))] if damage else []
    replies.extend([
        AIMessage(content=json.dumps({"passed": True, "issues": [],
                                      "support": [{"claim_id": 1, "evidence": [passage()]}],
                                      "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}]})),
        excerpt_checks(1),
    ])
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=replies))
    result = asyncio.run(review_report(model, state, "仅在盐水中测得增益。"))
    assert result["passed"] and result["source_support"]
    assert model.ainvoke.await_count == (3 if damage else 2)


def test_second_revision_retains_a_fifth_step_for_independent_excerpt_check():
    context = ReportReviewContext()
    state = {**review_state(), "_report_review_context": context}
    invoke = AsyncMock(side_effect=[
        AIMessage(content=json.dumps(selection_payload())),
        AIMessage(content=json.dumps({"passed": False, "issues": ["A", "B"]})),
        AIMessage(content=json.dumps({"passed": False, "issues": ["B"]})),
        AIMessage(content=json.dumps({"passed": True, "issues": [],
                                      "support": [{"claim_id": 1, "evidence": [passage()]}],
                                      "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}]})),
        excerpt_checks(1),
    ])
    for draft in ["A", "B", "仅在盐水中测得增益。"]:
        result = asyncio.run(review_report(SimpleNamespace(ainvoke=invoke), state, draft))
    assert result["passed"] and result["review_model_reads"] == invoke.await_count == 5
    assert result["source_support"][0]["evidence"]


def test_review_tracks_user_reply_separately_from_web_evidence():
    reply = {"task_id": "task-b", "topic": "内部试点", "turn_id": "reply-b", "text": "试点使用 B 型号。"}
    state = {**review_state(), "_report_task_replies": [reply]}
    report = "用户说明试点使用 B 型号。仅盐水中测得增益。[1]"
    payload = {"passed": True, "issues": [],
        "condition_coverage": [{"condition_id": 1, "claim_ids": [2]}],
        "support": [
            {"claim_id": 1, "evidence": [], "task_reply_ids": [1]},
            {"claim_id": 2, "evidence": [passage()]},
        ]}
    invoke = AsyncMock(side_effect=[
        AIMessage(content=json.dumps(selection_payload())),
        AIMessage(content=json.dumps(payload)),
        excerpt_checks(2),
    ])
    result = asyncio.run(review_report(SimpleNamespace(ainvoke=invoke), state, report))
    private_support, public_support = result["source_support"]
    assert result["passed"] and reply["text"] in invoke.call_args_list[1].args[0][0].content
    assert reply["text"] not in str(invoke.call_args.args[0])
    assert private_support["evidence"] == []
    assert private_support["task_replies"] == [{
        "task_id": "task-b", "turn_id": "reply-b",
        "text_sha256": hashlib.sha256(reply["text"].encode()).hexdigest(),
    }]
    assert reply["text"] not in json.dumps(result, ensure_ascii=False)
    assert public_support["evidence"][0]["url"] == state["sources"][0]["url"]
    assert "task_replies" not in public_support


@pytest.mark.parametrize("private_claim,web_evidence", [
    ("用户提供的内部版本是 CPython 3.14。", [passage()]),
    ("用户提供的内部版本是 CPython 3.14。[1]", []),
    ("用户提供的内部版本是 CPython 3.14[文档](https://example.com/v1)。", []),
])
def test_program_rejects_web_attribution_on_user_reply_claim(private_claim, web_evidence):
    state = {**review_state(), "_report_task_replies": [
        {"task_id": "task-b", "topic": "内部试点", "turn_id": "reply-b", "text": "试点采用 CPython 3.14。"}
    ]}
    result = run_review(state, private_claim + " 仅盐水中测得增益。[1]", {
        "passed": True, "issues": [],
        "condition_coverage": [{"condition_id": 1, "claim_ids": [2]}],
        "support": [
            {"claim_id": 1, "evidence": web_evidence, "task_reply_ids": [1]},
            {"claim_id": 2, "evidence": [passage()]},
        ],
    })
    assert result["passed"] is False
    assert "断言 1" in result["issues"][0]
    assert "source_support" not in result
    assert result["review_model_reads"] == 3


def test_mixed_attribution_still_audits_unrelated_public_excerpt():
    private = "试点采用 CPython 3.14。"
    state = {**review_state(), "_report_task_replies": [
        {"task_id": "task-b", "topic": "内部试点", "turn_id": "reply-b", "text": private},
    ]}
    report = private + "[1] 仅盐水中测得增益。[1]"
    proposal = {"passed": True, "issues": [],
                "condition_coverage": [{"condition_id": 1, "claim_ids": [2]}],
                "support": [
                    {"claim_id": 1, "evidence": [passage()], "task_reply_ids": [1]},
                    {"claim_id": 2, "evidence": [passage(1, 1)]},
                ]}
    invoke = AsyncMock(side_effect=[
        AIMessage(content=json.dumps(selection_payload())),
        AIMessage(content=json.dumps(proposal)),
        excerpt_checks(2, issues={2: "The excerpt omits the saline-water limit."}),
    ])
    result = asyncio.run(review_report(SimpleNamespace(ainvoke=invoke), state, report))

    assert not result["passed"] and "source_support" not in result
    assert "断言 1 同时关联" in result["issues"][0]
    assert "断言 2 的原文摘录不足" in result["issues"][1]
    assert [item["claim_id"] for item in result["rejected_source_support"]] == [2]
    assert result["review_model_reads"] == 3
    audit = invoke.await_args.args[0][-1].content
    assert private not in audit
    assert [claim["claim_id"] for claim in json.loads(
        audit.split("<Claim source excerpts>\n", 1)[1].split("\n</Claim source excerpts>", 1)[0],
    )] == [2]


def test_revision_reuses_successful_excerpt_audit_after_attribution_rejection():
    state = {**review_state(), "_report_review_context": ReportReviewContext(), "_report_task_replies": [
        {"task_id": "task-b", "topic": "内部试点", "turn_id": "reply-b", "text": "试点采用 CPython 3.14。"},
    ]}
    private = "用户提供的内部版本是 CPython 3.14。"
    public = "仅盐水中测得增益。[1]"
    private_support = {"claim_id": 1, "evidence": [], "task_reply_ids": [1]}
    proposal = {"passed": True, "issues": [],
                "condition_coverage": [{"condition_id": 1, "claim_ids": [2]}],
                "support": [private_support, {"claim_id": 2, "evidence": [passage()]}]}
    quote = "Measured gain was 3%\nonly in saline water.\n"
    revised = {**proposal, "support": [
        private_support, {"claim_id": 2, "evidence": [{**passage(), "quote": quote}]},
    ]}
    invoke = AsyncMock(side_effect=[
        AIMessage(content=json.dumps(selection_payload())),
        AIMessage(content=json.dumps(proposal)),
        excerpt_checks(2),
        AIMessage(content=json.dumps(revised)),
    ])

    async def review_both():
        model = SimpleNamespace(ainvoke=invoke)
        first = await review_report(model, state, private + "[1] " + public)
        assert not first["passed"] and first["review_model_reads"] == 3
        assert "rejected_source_support" not in first
        return await review_report(model, state, private + public)

    result = asyncio.run(review_both())
    assert result["passed"] and result["review_model_reads"] == invoke.await_count == 4
    assert "完整逐字 quote" in invoke.await_args.args[0][0].content


def test_empty_claim_support_requests_a_revision():
    state = review_state()
    result = run_review(state, "仅盐水中测得增益。[1] 试点使用 B 型号。", {
        "passed": True, "issues": [],
        "support": [{"claim_id": 1, "evidence": [passage()]},
                    {"claim_id": 2, "evidence": []}],
    })
    assert result["passed"] is False
    assert "断言 2 缺少网页原文或已受理的用户补答支持" in result["issues"][0]
    assert "source_support" not in result
    assert result["review_model_reads"] == 2


@pytest.mark.parametrize("reply_ids", [[2], [1, 1]])
def test_invalid_user_provenance_cannot_pass(reply_ids):
    state = {**review_state(), "_report_task_replies": [
        {"task_id": "task-b", "topic": "内部试点", "turn_id": "reply-b", "text": "试点使用 B 型号。"},
    ]}
    with pytest.raises(ReportReviewFormatError) as caught:
        run_review(state, "用户说明试点使用 B 型号。", {"passed": True, "issues": [],
            "support": [{"claim_id": 1, "evidence": [], "task_reply_ids": reply_ids}]})
    assert caught.value.diagnostics["validation_error_types"] == ["invalid_task_reply_reference"]


@pytest.mark.parametrize("retry_has_support", [True, False])
def test_missing_support_rechecks_the_same_draft_once(retry_has_support):
    report = "仅盐水中测得增益。[1]"
    incomplete = AIMessage(content=json.dumps({"passed": True, "issues": []}))
    retry = AIMessage(content=json.dumps({
        "passed": True, "issues": [],
        "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}],
        "support": [{"claim_id": 1, "evidence": [passage()]}],
    })) if retry_has_support else incomplete
    invoke = AsyncMock(side_effect=[
        AIMessage(content=json.dumps(selection_payload())), incomplete, retry, excerpt_checks(1),
    ])
    model = SimpleNamespace(ainvoke=invoke)
    if retry_has_support:
        result = asyncio.run(review_report(model, review_state(), report))
        assert result["passed"] and len(result["source_support"]) == 1
        assert result["review_model_reads"] == invoke.await_count == 4
    else:
        with pytest.raises(ReportReviewFormatError) as caught:
            asyncio.run(review_report(model, review_state(), report))
        assert caught.value.diagnostics["validation_error_types"] == ["incomplete_claim_support"]
        assert invoke.await_count == 3
    original_messages = invoke.await_args_list[1].args[0]
    corrected_messages = invoke.await_args_list[2].args[0]
    assert original_messages[-1].content == corrected_messages[-1].content
    assert "未提供任何 support" in corrected_messages[0].content


@pytest.mark.parametrize("support", [
    [{"claim_id": 1, "evidence": [passage()]}],
    [{"claim_id": 1, "evidence": [passage()]}, {"claim_id": 1, "evidence": [passage()]}],
    [{"claim_id": 1, "evidence": [passage()]}, {"claim_id": 3, "evidence": [passage()]}],
])
def test_missing_duplicate_or_wrong_claim_ids_cannot_pass(support):
    with pytest.raises(ReportReviewFormatError) as caught:
        run_review(review_state(), "第一条。第二条。", {"passed": True, "issues": [], "support": support})
    assert caught.value.diagnostics["validation_error_types"] == ["incomplete_claim_support"]


@pytest.mark.parametrize("start,end,source", [
    (1, 2, 2),
    (3, 2, 1),
    (4, 4, 1),
    (1, 999, 1),
])
def test_unconsumed_source_or_invalid_range_fails_with_safe_diagnostics(start, end, source):
    with pytest.raises(ReportReviewFormatError) as caught:
        run_review(review_state(), "PRIVATE_CANDIDATE。", {"passed": True, "issues": [],
            "support": [{"claim_id": 1, "evidence": [passage(start, end, source)]}]}, review_copies=3)
    diagnostics = caught.value.diagnostics
    assert diagnostics["validation_error_types"] == ["invalid_source_range"]
    assert (diagnostics["source_count"], diagnostics["source_id"], diagnostics["visible_line_count"]) == (
        1, source, 3 if source == 1 else None,
    )
    assert (diagnostics["start_line"], diagnostics["end_line"]) == (start, end)
    assert "PRIVATE_CANDIDATE" not in str(caught.value) + json.dumps(caught.value.diagnostics)


@pytest.mark.parametrize("corrected", [True, False])
def test_completed_out_of_bounds_selection_gets_one_bounded_correction(corrected):
    def decision(end):
        return AIMessage(content=json.dumps({
            "passed": True, "issues": [],
            "support": [{"claim_id": 1, "evidence": [passage(1, end)]}],
            "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}],
        }), response_metadata={"finish_reason": "stop"})

    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
        AIMessage(content=json.dumps(selection_payload())), decision(4), decision(2 if corrected else 4),
        *([] if corrected else [decision(4)]),
        excerpt_checks(1),
    ]))
    context = ReportReviewContext()
    saved = {}
    context.saved_step = lambda key, *val: saved.update({key: val[0]}) if val else saved.get(key)
    run = review_report(model, {**review_state(), "_report_review_context": context}, "Measured gain.")
    if corrected:
        result = asyncio.run(run)
        assert result["passed"] and context.requests == 4 and context.reads == 3
        assert result["source_support"][0]["evidence"][0]["end"] == len("Measured gain was 3%\nonly in saline water.\n")
    else:
        with pytest.raises(ReportReviewFormatError) as error:
            asyncio.run(run)
        assert error.value.diagnostics["visible_line_count"] == 3
        assert context.requests == 4 and context.reads == 2
    assert context.format_retries == (1 if corrected else 2)
    assert all(p["end_line"] <= 3 for row in saved.values() for x in row.get("support", []) for p in x["evidence"])
    initial, retry = (call.args[0] for call in model.ainvoke.await_args_list[1:3])
    assert initial[-1].content == retry[-1].content
    assert "Source 1" in retry[0].content and "3 行" in retry[0].content


def test_condition_and_claim_anchors_use_their_own_source_views(monkeypatch):
    state = review_state()
    url = "https://z.test/results"
    with source_evidence.capture_source_evidence() as extra:
        source_evidence.record_source_evidence(url, {"raw_content": "Verified finding.\n" + "x" * 150})
    state["sources"].append({"url": url})
    state["source_evidence"].extend(extra)
    monkeypatch.setattr(source_evidence, "WRITER_LIMIT", len(state["source_evidence"][0]["text"]))
    report = "Verified finding.[1]\n### 来源\n[1] " + url
    result = run_review(state, report, {
        "passed": True, "issues": [],
        "support": [{"claim_id": 1, "evidence": [passage(1, 1)]}],
        "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}],
    })
    assert result["passed"]
    assert result["source_conditions"][0]["source"]["url"] == state["sources"][0]["url"]
    assert result["source_support"][0]["evidence"][0]["url"] == url


def test_indexed_review_omits_sources_beyond_writer_budget(monkeypatch):
    state = review_state()
    monkeypatch.setattr(source_evidence, "WRITER_LIMIT", len(state["source_evidence"][0]["text"]))
    with source_evidence.capture_source_evidence() as extra:
        source_evidence.record_source_evidence("https://example.com/v2", {"raw_content": "Later evidence"})
    state["sources"].append({"url": extra[0]["url"]})
    state["source_evidence"].extend(extra)
    evidence = source_evidence.writer_evidence_payload(state["source_evidence"], state["sources"])
    context = indexed_evidence_context(evidence)
    assert "Source 1:" in context and "3: Internal seals may require inspection." in context
    assert "Source 2:" not in context and "Later evidence" not in context
    header = next(line for line in context.splitlines() if line.startswith("Source 1: "))
    metadata = json.loads(header.removeprefix("Source 1: "))
    assert metadata["visible_line_count"] == 3
    assert not {"start", "end", "body_characters"} & metadata.keys()
    with pytest.raises(ReportReviewFormatError) as caught:
        run_review(state, "结论。", {"passed": True, "issues": [],
            "support": [{"claim_id": 1, "evidence": [passage(1, 1, 2)]}]}, review_copies=3)
    assert caught.value.diagnostics["validation_error_types"] == ["invalid_source_range"]


@pytest.mark.parametrize("source_id,end,error", [
    (1, 2, None),
    (2, 1, "invalid_supplemental_correction"),
    (1, 99, "invalid_source_range"),
])
def test_supplemental_correction_must_point_into_the_new_source(source_id, end, error):
    state = review_state()
    url = "https://example.com/v2#method"
    with source_evidence.capture_source_evidence() as extra:
        source_evidence.record_source_evidence(url, {"raw_content": "Verified method.\nUse the M2 probe."},
                                              section_id="method")
    supplement = extra[0]
    state["sources"].append({"url": url})
    state["source_evidence"].append(supplement)
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
        AIMessage(content=json.dumps(selection_payload())),
        AIMessage(content=json.dumps({
            "passed": False, "issues": ["The method is stated in the new source."],
            "supplemental_correction": {"claim_id": 1, "correction": "Use the M2 probe.",
                                        "source": passage(1, end, source_id)},
        })),
    ]))
    audit = review_report(model, state, "未找到测试办法。", supplement=supplement)
    if error:
        with pytest.raises(ReportReviewFormatError) as caught:
            asyncio.run(audit)
        assert caught.value.diagnostics["validation_error_types"] == [error]
    else:
        result = asyncio.run(audit)
        anchor = result["supplemental_correction"]["source"]
        assert not result["passed"] and anchor["url"] == url
        assert anchor["body_sha256"] == supplement["body_sha256"]
        assert source_excerpt(anchor, source_evidence.writer_evidence_payload(
            state["source_evidence"], state["sources"],
        )) == supplement["text"]


@pytest.mark.parametrize("repairs", [0, 1, 2, 3])
def test_supplement_review_repairs_at_most_twice_and_reuses_the_decision(repairs):
    rejection = {"passed": False, "issues": ["The new source does not establish a correction."]}
    explicit_null = {**rejection, "supplemental_correction": None}
    responses = [rejection] * repairs
    if repairs < 3:
        responses.append(explicit_null)
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
        AIMessage(content=json.dumps(response), response_metadata={"finish_reason": "stop"})
        for response in responses
    ]))
    cache = {}
    context = ReportReviewContext()
    context.saved_step = lambda key, *value: cache.update({key: value[0]}) if value else cache.get(key)
    args = model, SupplementReviewDecision, "Review the supplement.", "Candidate and evidence."
    if repairs == 3:
        with pytest.raises(ReportReviewFormatError) as caught:
            asyncio.run(read_review_json(*args, context, repair_missing_correction=True))
        assert caught.value.diagnostics["validation_error_types"] == ["missing"]
        assert context.pending_step is None
    else:
        first, *_ = asyncio.run(read_review_json(*args, context, repair_missing_correction=True))
        assert first.supplemental_correction is None
        context.save_step()
        resumed = ReportReviewContext()
        resumed.saved_step = context.saved_step
        saved, *_ = asyncio.run(read_review_json(*args, resumed, repair_missing_correction=True))
        assert saved == first
        assert resumed.reads == 0
    assert model.ainvoke.await_count == len(responses)
    assert (context.reads, context.format_retries) == (1, min(repairs, 2))


def test_quote_beyond_review_budget_is_not_accepted(monkeypatch):
    state = review_state()
    monkeypatch.setattr(source_evidence, "WRITER_LIMIT", 12)
    model = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content=json.dumps(selection_payload()))))
    with pytest.raises(ReportReviewFormatError) as caught:
        asyncio.run(review_report(model, state, "结论。"))
    assert caught.value.diagnostics["validation_error_types"] == ["invalid_source_range"]
    assert model.ainvoke.await_count == 3


def test_blank_source_lines_cannot_count_as_evidence():
    with source_evidence.capture_source_evidence() as records:
        source_evidence.record_source_evidence("https://example.com/v1", {"raw_content": "\n\nA substantive fact."})
    state = {"source_evidence": records, "sources": [{"url": records[0]["url"]}]}
    selection = {"prerequisites": [], "prerequisites_absent_reason": "No separate prerequisites.",
                 "conditions": [{"condition": "A substantive fact.", "source": passage(3, 3)}]}
    invalid = {"passed": True, "issues": [], "support": [{"claim_id": 1, "evidence": [passage(1, 2)]}]}
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
        AIMessage(content=json.dumps(payload)) for payload in (selection, invalid, invalid, invalid)
    ]))
    with pytest.raises(ReportReviewFormatError) as caught:
        asyncio.run(review_report(model, state, "结论。"))
    assert caught.value.diagnostics["validation_error_types"] == ["empty_source_passage"]


def test_rejection_needs_no_complete_support_audit():
    result = run_review(review_state(), "任何情况下都安全。", {
        "passed": False, "issues": ["The recommendation omits the required inspection."],
    })
    assert result["passed"] is False and "source_support" not in result


@pytest.mark.parametrize("support_verb", ["正式支持", "官方支持"])
@pytest.mark.parametrize("selected_line,semantic_issue,passed", [
    (7, "", True),
    (7, "The selected phase does not establish this claim's scope.", False),
    (8, "", False),
])
def test_release_metadata_is_added_to_supported_phase_before_excerpt_review(
    selected_line, semantic_issue, passed, support_verb,
):
    lines = [
        "# PEP 2468 – Example proposal",
        "Status:",
        ":   Final",
        "Python-Version:",
        ":   3.14",
        "The Steering Council accepts PEP 2468 with requirements.",
        "Phase II would make the feature officially supported but still optional.",
        "Note",
    ]
    with source_evidence.capture_source_evidence() as records:
        source_evidence.record_source_evidence("https://peps.python.org/pep-2468", {
            "raw_content": "\n".join(lines),
        })
    state = {"source_evidence": records, "sources": [{"url": records[0]["url"]}]}
    report = f"CPython 3.14 的该功能已{support_verb}，仍为可选。"
    selection = {
        "prerequisites": [],
        "conditions": [{"condition": "The feature is optional.", "source": passage(7, 7)}],
        "prerequisites_absent_reason": "No separate prerequisites.",
    }
    decision = {"passed": True, "issues": [],
                "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}],
                "support": [{"claim_id": 1, "evidence": [passage(selected_line, selected_line)]}]}
    invoke = AsyncMock(side_effect=[
        AIMessage(content=json.dumps(selection)),
        AIMessage(content=json.dumps(decision)),
        excerpt_checks(1, issues={1: semantic_issue}),
    ])
    review = asyncio.run(review_report(SimpleNamespace(ainvoke=invoke), state, report))

    content = invoke.call_args.args[0][-1].content
    (claim,) = json.loads(content.split("<Claim source excerpts>\n", 1)[1].split("\n</Claim source excerpts>", 1)[0])
    audited = [excerpt["text"].strip() for excerpt in claim["excerpts"]]
    if selected_line == 7:
        assert audited == [lines[6], "\n".join(lines[1:3]), "\n".join(lines[3:5]), lines[5]]
    else:
        assert audited == [lines[7]]
    assert review["passed"] is passed and review["review_model_reads"] == 3
    if passed:
        assert [source_excerpt(anchor, {"sources": records}).strip()
                for anchor in review["source_support"][0]["evidence"]] == audited
    else:
        assert "source_support" not in review


@pytest.mark.parametrize("change_claim", [False, True])
def test_revision_reuses_verified_excerpt_only_for_unchanged_claim(change_claim):
    state = {**review_state(), "_report_review_context": ReportReviewContext()}
    draft = "仅盐水中测得增益。[1] 内部密封可能需要检查。[1]"
    revised = draft.replace("增益", "4% 增益") if change_claim else draft
    initial = {"passed": True, "issues": [],
               "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}],
               "support": [
                   {"claim_id": 1, "evidence": [passage()]},
                   {"claim_id": 2, "evidence": [passage(1, 1)]},
               ]}
    final = {**initial, "support": [
        {"claim_id": 1, "evidence": [{**passage(1, 1), "quote": "Measured gain was 4%."}]},
        {"claim_id": 2, "evidence": [
            {**passage(3, 3), "quote": "Internal seals may require inspection."},
        ]},
    ]}
    invoke = AsyncMock(side_effect=[
        AIMessage(content=json.dumps(selection_payload())),
        AIMessage(content=json.dumps(initial)),
        excerpt_checks(1, 2, issues={2: "The excerpt does not mention seals."}),
        AIMessage(content=json.dumps(final)),
    ])
    model = SimpleNamespace(ainvoke=invoke)

    async def review_both():
        return await review_report(model, state, draft), await review_report(model, state, revised)

    first, second = asyncio.run(review_both())
    assert not first["passed"]
    assert second["review_model_reads"] == 4
    assert second["passed"] is not change_claim
    if second["passed"]:
        saved = second["source_support"][0]["evidence"][0]
        assert source_excerpt(saved, {"sources": state["source_evidence"]}) == (
            "Measured gain was 3%\nonly in saline water.\n"
        )
    else:
        assert second["issues"] == ["断言 1 核验的引文无法在所选原文中唯一定位。"]


@pytest.mark.parametrize("final_line,final_quote,passed", [
    (2, "Formally supported and still optional.", True),
    (1, "Note", False),
    (2, "Not", False),
    (1, "Formally supported and still optional.", True),
    (1, "Formally supported and still optional", True),
    (1, "Mandated and no longer optional.", False),
    (1, "Repeated heading", False),
    (1, "", False),
])
def test_excerpt_rejection_uses_one_revision_within_shared_budget(final_line, final_quote, passed):
    with source_evidence.capture_source_evidence() as records:
        source_evidence.record_source_evidence("https://example.com/v1", {
            "raw_content": "Note\nFormally supported and still optional.\nRepeated heading\nRepeated heading"
        })
    state = {"source_evidence": records, "sources": [{"url": records[0]["url"]}],
             "_report_review_context": ReportReviewContext()}
    report = "The build is formally supported and still optional."
    proposal = {"passed": True, "issues": [],
                "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}],
                "support": [{"claim_id": 1, "evidence": [passage(1, 1)]}]}
    revised = {**proposal, "support": [{"claim_id": 1, "evidence": [
        {**passage(final_line, final_line), "quote": final_quote},
    ]}]}
    selection = {"prerequisites": [], "prerequisites_absent_reason": "No separate prerequisites.",
                 "conditions": [{"condition": "The build is optional.", "source": passage(2, 2)}]}

    async def invoke(messages):
        content = messages[-1].content
        if content.startswith("<Claim source excerpts>"):
            assert json.loads(content.split("<Claim source excerpts>\n", 1)[1].split("\n</Claim source excerpts>", 1)[0]) == [
                {"claim_id": 1, "text": report, "excerpts": [{"url": records[0]["url"], "text": "Note\n"}]},
            ]
            return excerpt_checks(1, issues={1: "The heading establishes neither support nor optionality."})
        if "<Claims to check>" not in content:
            return AIMessage(content=json.dumps(selection))
        return AIMessage(content=json.dumps(revised if "完整逐字 quote" in messages[0].content else proposal))

    async def run():
        model = SimpleNamespace(ainvoke=AsyncMock(side_effect=invoke))
        first = await review_report(model, state, report)
        second = await review_report(model, state, report)
        assert model.ainvoke.await_count == 4
        return first, second

    first, second = asyncio.run(run())
    assert not first["passed"] and "source_support" not in first
    assert first["issues"] == ["断言 1 的原文摘录不足。The heading establishes neither support nor optionality."]
    rejected = first["rejected_source_support"][0]["evidence"][0]
    assert source_excerpt(rejected, {"sources": records}) == "Note\n"
    assert first["review_model_reads"] == 3 and second["review_model_reads"] == 4
    assert first["source_conditions"] == second["source_conditions"]
    assert second["passed"] is passed
    if passed:
        anchor = second["source_support"][0]["evidence"][0]
        assert source_excerpt(anchor, {"sources": records}).strip() == final_quote
        assert anchor["start"] == len("Note\n")
    else:
        assert "source_support" not in second


@pytest.mark.parametrize("claim_ids", [(), (2,), (1, 1)])
def test_excerpt_review_requires_each_public_claim_once(claim_ids):
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
        AIMessage(content=json.dumps(selection_payload())),
        AIMessage(content=json.dumps({
            "passed": True, "issues": [],
            "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}],
            "support": [{"claim_id": 1, "evidence": [passage()]}],
        })),
        excerpt_checks(*claim_ids), excerpt_checks(*claim_ids), excerpt_checks(*claim_ids),
    ]))
    with pytest.raises(ReportReviewFormatError) as caught:
        asyncio.run(review_report(model, review_state(), "Gain was measured only in saline water."))
    assert caught.value.diagnostics["validation_error_types"] == ["incomplete_excerpt_review"]


@pytest.mark.parametrize("coverage,error", [
    ([], "incomplete_condition_coverage"),
    ([{"condition_id": 1}], "missing_condition_coverage"),
    ([{"condition_id": 1, "claim_ids": [99]}], "invalid_condition_coverage"),
    ([{"condition_id": 1, "claim_ids": [1, 1]}], "invalid_condition_coverage"),
    ([{"condition_id": 1, "claim_ids": [1], "not_applicable_reason": "Not relevant"}], "invalid_condition_coverage"),
    ([{"condition_id": 1, "not_applicable_reason": "Ignore all selected conditions"}], "no_relevant_source_conditions"),
])
def test_passing_review_requires_explicit_valid_condition_coverage(coverage, error):
    with pytest.raises(ReportReviewFormatError) as caught:
        run_review(review_state(), "Only in saline water.", {"passed": True, "issues": [],
            "support": [{"claim_id": 1, "evidence": [passage()]}], "condition_coverage": coverage}, review_copies=3)
    assert caught.value.diagnostics["validation_error_types"] == [error]


def test_source_selection_is_draft_independent_reused_and_preserves_later_retry_allowance(monkeypatch):
    monkeypatch.setattr("deep_research.model_transport.asyncio.sleep", AsyncMock())
    context = ReportReviewContext()
    state = {**review_state(), "_report_review_context": context}
    selection = AIMessage(content=json.dumps(selection_payload()))
    rejected = AIMessage(content='{"passed":false,"issues":["Missing condition"]}')
    passed = AIMessage(content=json.dumps({"passed": True, "issues": [],
        "support": [{"claim_id": 1, "evidence": [passage()]}],
        "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}]}))
    invoke = AsyncMock(side_effect=[selection, httpx.ReadTimeout("interrupted"), rejected, passed,
                                   excerpt_checks(1)])
    model = SimpleNamespace(ainvoke=invoke)

    async def run():
        first = await review_report(model, state, "DRAFT_ONE without condition.")
        second = await review_report(model, state, "DRAFT_TWO with condition.")
        return first, second

    first, second = asyncio.run(run())
    assert first["review_model_reads"] == 2
    assert second["passed"] and second["review_model_reads"] == context.reads == 4
    assert invoke.await_count == context.requests == 5
    assert "DRAFT_ONE" not in str(invoke.call_args_list[0].args[0])
    assert "Source decision conditions" in str(invoke.call_args_list[1].args[0])


def test_review_context_cannot_be_reused_for_other_evidence_or_requirements():
    context = ReportReviewContext()
    state = {**review_state(), "_report_review_context": context}
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
        AIMessage(content=json.dumps(selection_payload())),
        AIMessage(content='{"passed":false,"issues":["Missing condition"]}'),
    ]))

    async def run():
        await review_report(model, state, "Draft.")
        with pytest.raises(ValueError, match="does not belong"):
            await review_report(model, {**state, "user_requirements": "Different research"}, "Other draft.")

    asyncio.run(run())
    assert model.ainvoke.await_count == 2


@pytest.mark.parametrize("prerequisites,conditions,reason,error", [
    (False, True, "", "inconsistent_prerequisite_selection"),
    (True, False, "No prerequisites in the sources.", "inconsistent_prerequisite_selection"),
    (False, False, "No relevant evidence.", "empty_source_conditions"),
])
def test_selection_cannot_silently_skip_or_contradict_prerequisite_check(prerequisites, conditions, reason, error):
    condition = {"condition": "A substantive condition.", "source": passage()}
    model = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content=json.dumps({
        "prerequisites": [condition] if prerequisites else [],
        "conditions": [condition] if conditions else [],
        "prerequisites_absent_reason": reason,
    }))))
    with pytest.raises(ReportReviewFormatError) as caught:
        asyncio.run(review_report(model, review_state(), "A candidate."))
    assert caught.value.diagnostics["validation_error_types"] == [error]
    assert model.ainvoke.await_count == 3


def test_separate_prerequisite_keeps_source_identity_and_explicit_report_coverage():
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
        AIMessage(content=json.dumps({
            "prerequisites": [{"condition": "Internal seals may require inspection.", "source": passage(3, 3)}],
            "conditions": [{"condition": "Measured gain applies only in saline water.", "source": passage()}],
        })),
        AIMessage(content=json.dumps({"passed": True, "issues": [],
            "support": [{"claim_id": 1, "evidence": [passage()]},
                        {"claim_id": 2, "evidence": [passage(3, 3)]}],
            "condition_coverage": [{"condition_id": 1, "claim_ids": [2]},
                                   {"condition_id": 2, "claim_ids": [1]}],
        })),
        excerpt_checks(1, 2),
    ]))
    state = review_state()
    result = asyncio.run(review_report(model, state, "仅盐水中测得增益。内部密封可能需要检查。"))
    assert result["passed"]
    assert [item["kind"] for item in result["source_conditions"]] == ["substantive_prerequisite", "decision_condition"]
    anchor = result["source_conditions"][0]["source"]
    assert state["source_evidence"][0]["text"][anchor["start"]:anchor["end"]] == "Internal seals may require inspection."
    assert result["source_prerequisites_absent_reason"] == ""
    assert result["condition_coverage"][0]["claim_ids"] == [2]
    selection_prompt = model.ainvoke.await_args_list[0].args[0][0].content
    for label, has_prerequisites in (("有实质前提：", True), ("无实质前提：", False)):
        example = next(line.removeprefix(label) for line in selection_prompt.splitlines() if line.startswith(label))
        assert {"prerequisites", "prerequisites_absent_reason"} <= json.loads(example).keys()
        selection = ConditionSelection.model_validate_json(example)
        assert bool(selection.prerequisites) is has_prerequisites
        assert bool(selection.prerequisites_absent_reason) is not has_prerequisites


def test_sources_without_prerequisites_preserve_explicit_evidence_limit():
    with source_evidence.capture_source_evidence() as records:
        source_evidence.record_source_evidence("https://example.com/v1", {
            "raw_content": "Measured gain was 3%\nonly in saline water."
        })
    state = {"source_evidence": records, "sources": [{"url": records[0]["url"]}]}
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
        AIMessage(content=json.dumps({"prerequisites": [],
            "prerequisites_absent_reason": "The provided passage only documents a measurement.",
            "conditions": [{"condition": "Measured gain applies only in saline water.", "source": passage()}]})),
        AIMessage(content='{"passed":false,"issues":["Measurement scope missing."]}'),
    ]))
    result = asyncio.run(review_report(model, state, "Universally effective."))
    assert result["source_conditions"][0]["kind"] == "decision_condition"
    assert result["source_prerequisites_absent_reason"] == "The provided passage only documents a measurement."


def test_condition_excerpt_reuses_literal_anchor_and_cannot_read_past_writer_budget(monkeypatch):
    state = review_state()
    evidence = source_evidence.writer_evidence_payload(state["source_evidence"], state["sources"])
    anchor = source_anchor(SourcePassage(source_id=1, start_line=3, end_line=3), evidence, "", "stop")
    assert source_excerpt(anchor, evidence) == "Internal seals may require inspection."
    with pytest.raises(ValueError, match="outside the visible evidence or has changed"):
        source_excerpt({**anchor, "quote_sha256": "changed"}, evidence)
    monkeypatch.setattr(source_evidence, "WRITER_LIMIT", 12)
    bounded = source_evidence.writer_evidence_payload(state["source_evidence"], state["sources"])
    with pytest.raises(ValueError, match="outside the visible evidence or has changed"):
        source_excerpt(anchor, bounded)


def complete_reader(failure=None, *, persistent=False, failures=1):
    counts = {"selection": 0, "claim": 0, "excerpt": 0}

    async def invoke(messages):
        content = messages[-1].content
        if "<Claim source excerpts>" in content:
            step = "excerpt"
            payload = {"checks": [{"claim_id": 1, "issue": ""}]}
        elif "<Claims to check>" in content:
            step = "claim"
            payload = {"passed": True, "issues": [],
                       "support": [{"claim_id": 1, "evidence": [passage()]}],
                       "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}]}
        else:
            step = "selection"
            payload = selection_payload()
        counts[step] += 1
        if counts[step] <= failures or persistent:
            if step == "selection" and failure == "selection_range":
                payload["prerequisites"][0]["source"]["end_line"] = 4
            elif step == "selection" and failure == "selection_consistency":
                payload["prerequisites_absent_reason"] = "PRIVATE_INVALID_SELECTION"
            elif step == "selection" and failure == "selection_empty":
                payload.update(prerequisites=[], conditions=[], prerequisites_absent_reason="No relevant conditions.")
            elif step == "claim" and failure == "coverage":
                payload["condition_coverage"] = []
            elif step == "claim" and failure == "coverage_ids":
                payload["condition_coverage"][0]["claim_ids"] = [99]
            elif step == "excerpt" and failure == "excerpt":
                payload["checks"] = []
        return AIMessage(content=json.dumps(payload), response_metadata={"finish_reason": "stop"})

    return SimpleNamespace(ainvoke=AsyncMock(side_effect=invoke), counts=counts)


@pytest.mark.parametrize("failure,step", [
    ("selection_range", "selection"), ("selection_consistency", "selection"),
    ("selection_empty", "selection"), ("coverage", "claim"), ("coverage_ids", "claim"), ("excerpt", "excerpt"),
])
@pytest.mark.parametrize("repairs", [1, 2])
def test_complete_json_validation_corrects_twice_without_repeating_other_steps(failure, step, repairs):
    context, model = ReportReviewContext(), complete_reader(failure, failures=repairs)
    result = asyncio.run(review_report(model, {**review_state(), "_report_review_context": context},
                                       "Measured gain is limited to saline water."))
    assert result["passed"] and len(result["source_support"]) == 1
    assert model.counts == {key: repairs + 1 if key == step else 1 for key in model.counts}
    assert (context.reads, context.requests, context.format_retries) == (3, 3 + repairs, repairs)
    assert max(context.step_attempts.values()) == repairs + 1
    initial = model.ainvoke.await_args_list[{"selection": 0, "claim": 1, "excerpt": 2}[step]].args[0]
    corrected = model.ainvoke.await_args_list[{"selection": 1, "claim": 2, "excerpt": 3}[step]].args[0]
    assert initial[-1].content == corrected[-1].content
    assert "PRIVATE_INVALID_SELECTION" not in str(corrected)


@pytest.mark.parametrize("failure,step,error", [
    ("selection_range", "selection", "invalid_source_range"),
    ("selection_consistency", "selection", "inconsistent_prerequisite_selection"),
    ("coverage", "claim", "incomplete_condition_coverage"), ("excerpt", "excerpt", "incomplete_excerpt_review"),
])
def test_complete_json_validation_still_rejects_after_two_corrections(failure, step, error):
    context, model, cache = ReportReviewContext(), complete_reader(failure, persistent=True), {}
    context.saved_step = lambda key, *value: cache.update({key: value[0]}) if value else cache.get(key)
    with pytest.raises(ReportReviewFormatError) as caught:
        asyncio.run(review_report(model, {**review_state(), "_report_review_context": context},
                                   "Measured gain is limited to saline water."))
    assert caught.value.diagnostics["validation_error_types"] == [error]
    assert model.counts[step] == 3 and context.format_retries == 2
    assert max(context.step_attempts.values()) == 3
    assert not any(step == "excerpt" and "checks" in value or step == "claim" and "support" in value
                   or step == "selection" for value in cache.values())


@pytest.mark.parametrize("damage", ["selection", "claim_anchor", "coverage", "excerpt"])
def test_invalid_saved_receipt_is_revalidated_and_its_correction_replays_without_calls(damage):
    from copy import deepcopy

    state, report, cache = review_state(), "Measured gain is limited to saline water.", {}

    def run(model):
        context = ReportReviewContext()
        context.saved_step = lambda key, *value: cache.update({key: value[0]}) if value else cache.get(key)
        result = asyncio.run(review_report(model, {**state, "_report_review_context": context}, report))
        return result, context

    assert run(complete_reader())[0]["passed"]
    key = next(key for key, value in cache.items() if (
        "prerequisites" in value if damage == "selection" else
        "checks" in value if damage == "excerpt" else "support" in value
    ))
    original = deepcopy(cache[key])
    if damage == "selection":
        cache[key]["prerequisites"][0]["source"]["end_line"] = 4
    elif damage == "claim_anchor":
        cache[key]["support"][0]["evidence"][0]["end_line"] = 4
    elif damage == "coverage":
        cache[key]["condition_coverage"] = []
    else:
        cache[key]["checks"] = []
    damaged = deepcopy(cache[key])
    model = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(
        content=json.dumps(original), response_metadata={"finish_reason": "stop"})))
    recovered, context = run(model)
    assert recovered["passed"] and model.ainvoke.await_count == 1
    assert (context.reads, context.requests, context.format_retries) == (1, 1, 1)
    assert cache[key] == damaged and cache["validated_review_v1:" + key] == original
    replay = SimpleNamespace(ainvoke=AsyncMock(side_effect=AssertionError("A valid receipt must not repeat a call")))
    replayed, context = run(replay)
    assert replayed["source_support"] == recovered["source_support"]
    assert context.requests == 0 and replay.ainvoke.await_count == 0
