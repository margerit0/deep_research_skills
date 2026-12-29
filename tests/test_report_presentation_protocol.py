"""Report presentation is checked against the current report by two readers."""

import asyncio
import copy
import hashlib
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from deep_research.report_claims import parse_claims, scope_candidates_to_recheck
from deep_research.report_presentation import MAX_PRESENTATION_REPORT_CHARS, author_presentation_candidate
from deep_research.report_review import (
    AuthorGroundedReviewDecision, AuthorExcerptReview, GroundedReviewDecision, ExcerptReview,
    ReportReviewBudgetError, ReportReviewContext, review_record, review_report, review_source_excerpts,
    ReportReviewFormatError,
)
from tests.test_report_scope_protocol import answer, store
from tests.test_report_review_support import passage, review_state, selection_payload
from tests.test_report_scope import FACT, REF


NOTE = "本报告在标注为引文处保留英文原句，并给出中文释义，未直接引用原文的中文判断属于概括。"
INFERENCE_NOTE = "以下为基于上述证据的推断，不是来源直接结论。"


def sha(value):
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(value.encode()).hexdigest()


def material(note=NOTE):
    return note + "\n\n" + FACT + REF


def decisions():
    first = {"passed": True, "issues": [],
             "condition_coverage": [{"condition_id": 1, "claim_ids": [2]}],
             "support": [{"claim_id": 1, "support_kind": "report_presentation", "evidence": []},
                         {"claim_id": 2, "evidence": [passage()]}]}
    second = {"checks": [{"claim_id": 1, "support_kind": "report_presentation", "issue": ""},
                          {"claim_id": 2, "issue": ""}]}
    return first, second


def run(first=None, second=None, *, report=None, context=None):
    first_default, second_default = decisions()
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[answer(selection_payload()),
        answer(first if first is not None else first_default), answer(second if second is not None else second_default)]))
    state = review_state()
    if context:
        state["_report_review_context"] = context
    result = asyncio.run(review_report(model, state, report or material()))
    return result, model


def test_presentation_has_two_current_report_receipts_and_no_scope_or_web_proof():
    saved, context = {}, ReportReviewContext()
    context.saved_step = store(saved)
    result, model = run(context=context)
    assert result["passed"] and model.ainvoke.await_count == 3
    assert result["presentation_review_version"] == 1
    note, fact = result["source_support"]
    assert note["presentation_note"] and not note["evidence"] and fact["evidence"]
    assert not any(key in note for key in ("scope_note", "scope_candidate", "scope_verification", "presentation_candidate"))
    proof = note["presentation_verification"]
    assert proof["kind"] == "report_presentation" and proof["report_sha256"] == sha(material())
    assert proof["presentation_report_characters"] == len(material())
    claim = AuthorGroundedReviewDecision.model_validate(saved[proof["claim_receipt_key"]])
    excerpt = AuthorExcerptReview.model_validate(saved[proof["excerpt_receipt_key"]])
    assert claim.support[0].support_kind == excerpt.checks[0].support_kind == "report_presentation"
    assert proof["claim_decision_sha256"] == sha(claim.model_dump(mode="json"))
    assert proof["excerpt_decision_sha256"] == sha(excerpt.model_dump(mode="json"))
    for invocation in model.ainvoke.call_args_list[1:]:
        assert "<Candidate report>\n" + material() + "\n</Candidate report>" in invocation.args[0][-1].content


def test_inference_attribution_uses_two_report_reviews_and_keeps_inference_evidence():
    inference = "基于盐水中的实测结果，本报告将增益结论限定在盐水条件下。[1]"
    report = INFERENCE_NOTE + "\n\n" + inference + REF
    saved, context = {}, ReportReviewContext()
    context.saved_step = store(saved)
    result, model = run(report=report, context=context)
    assert result["passed"] and model.ainvoke.await_count == 3
    note, fact = result["source_support"]
    proof = note["presentation_verification"]
    assert note["presentation_note"] and not note["evidence"]
    assert fact["claim_id"] == 2 and fact["evidence"] and not fact.get("presentation_note")
    assert proof["report_sha256"] == sha(report)
    assert proof["claim_receipt_key"] in saved and proof["excerpt_receipt_key"] in saved
    for invocation in model.ainvoke.call_args_list[1:]:
        prompt, content = (message.content for message in invocation.args[0])
        assert "<Candidate report>\n" + report + "\n</Candidate report>" in content
        assert "所指" in prompt and "推断标签" in prompt
    parsed = parse_claims(report)
    assert parsed[0].kind == "presentation_candidate" and parsed[0].text == INFERENCE_NOTE
    assert parsed[1].kind == "paragraph" and parsed[1].text == inference
    assert report[parsed[0].start:parsed[0].end] == INFERENCE_NOTE


def test_inference_attribution_cannot_replace_missing_fact_evidence():
    first, _ = decisions()
    first["support"][1]["evidence"] = []
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[answer(selection_payload()), answer(first)]))
    result = asyncio.run(review_report(model, review_state(), material(INFERENCE_NOTE)))
    assert result["passed"] is False and result["issue_claim_ids"] == [2]
    assert "缺少网页原文" in result["issues"][0]
    assert not result.get("source_support") and model.ainvoke.await_count == 2


def test_inference_attribution_must_be_confirmed_by_the_independent_reader():
    first, second = decisions()
    second["checks"][0]["issue"] = "所指判断未与来源原话区分，推断标注不实。"
    result, model = run(first, second, report=material(INFERENCE_NOTE))
    assert result["passed"] is False and result["issue_claim_ids"] == [1]
    assert "作者展示核验未通过" in result["issues"][0]
    assert [item["claim_id"] for item in result["verified_claim_support"]] == [2]
    assert model.ainvoke.await_count == 3 and not result.get("source_support")


def test_legacy_inference_paragraph_is_rechecked_without_mutating_the_old_review():
    report = material(INFERENCE_NOTE)
    result, _ = run(report=report)
    current = review_record(report, "attempt", {"status": "completed", **result})
    old = copy.deepcopy(current)
    old["claim_locations"][0]["kind"] = "paragraph"
    before = copy.deepcopy(old)
    assert scope_candidates_to_recheck(report, current) == []
    assert scope_candidates_to_recheck(report, old) == [1]
    assert old == before


def test_saved_presentation_replays_only_the_identical_full_report():
    saved, context = {}, ReportReviewContext()
    context.saved_step = store(saved)
    original, _ = run(context=context)
    again = ReportReviewContext()
    again.saved_step = store(saved)
    forbidden = SimpleNamespace(ainvoke=AsyncMock(side_effect=AssertionError("Fresh model forbidden")))
    result = asyncio.run(review_report(forbidden, {**review_state(), "_report_review_context": again}, material()))
    assert result["source_support"][0] == original["source_support"][0]
    changed = material() + "\n"
    newer = ReportReviewContext()
    newer.saved_step = store(saved)
    first, second = decisions()
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[answer(first), answer(second)]))
    result = asyncio.run(review_report(model, {**review_state(), "_report_review_context": newer}, changed))
    assert model.ainvoke.await_count == 2
    proof = result["source_support"][0]["presentation_verification"]
    assert proof["report_sha256"] == sha(changed)
    assert proof["claim_step_sha256"] != original["source_support"][0]["presentation_verification"]["claim_step_sha256"]
    assert proof["excerpt_step_sha256"] != original["source_support"][0]["presentation_verification"]["excerpt_step_sha256"]


def test_false_presentation_is_rejected_by_the_independent_reader():
    first, second = decisions()
    second["checks"][0]["issue"] = "正文没有为全部英文引文提供中文释义，作者承诺不实。"
    result, _ = run(first, second)
    assert result["passed"] is False and result["issue_claim_ids"] == [1]
    assert "作者展示核验未通过" in result["issues"][0]
    assert not result.get("source_support")
    assert [item["claim_id"] for item in result["verified_claim_support"]] == [2]


def test_untyped_empty_presentation_is_still_a_real_gap():
    first, _ = decisions()
    first["support"][0].pop("support_kind")
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[answer(selection_payload()), answer(first)]))
    result = asyncio.run(review_report(model, review_state(), material()))
    assert result["passed"] is False and not result.get("source_support")
    assert "缺少网页原文" in result["issues"][0]


def test_legacy_paragraph_classification_requires_a_presentation_recheck():
    result, _ = run()
    review = review_record(material(), "attempt", {"status": "completed", **result})
    assert scope_candidates_to_recheck(material(), review) == []
    for mutation in ("kind", "version", "span"):
        old = copy.deepcopy(review)
        if mutation == "kind":
            old["claim_locations"][0]["kind"] = "paragraph"
        elif mutation == "version":
            old.pop("presentation_review_version")
        else:
            old["claim_locations"][0]["end"] -= 1
        assert scope_candidates_to_recheck(material(), old) == [1]


def test_presentation_cannot_prove_a_source_condition():
    first, _ = decisions()
    first["condition_coverage"][0]["claim_ids"] = [1]
    correction = copy.deepcopy(first)
    correction["condition_coverage"][0]["claim_ids"] = [2]
    _, second = decisions()
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[answer(selection_payload()), answer(first),
        answer(correction), answer(second)]))
    result = asyncio.run(review_report(model, review_state(), material()))
    assert result["passed"] and result["condition_coverage"][0]["claim_ids"] == [2]
    assert result["review_format_retries"] == 1


def test_only_author_presentation_never_publishes():
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=AssertionError("Do not classify an empty report")))
    result = asyncio.run(review_report(model, review_state(), NOTE + REF))
    assert result["passed"] is False and not result.get("source_support")


def test_complete_report_input_is_bounded_and_never_truncated():
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=AssertionError("No truncated classification")))
    with pytest.raises(ReportReviewBudgetError) as error:
        asyncio.run(review_report(model, review_state(), material() + " " * MAX_PRESENTATION_REPORT_CHARS))
    assert error.value.diagnostics["budget_kind"] == "presentation_characters"


@pytest.mark.parametrize("schema", [GroundedReviewDecision, ExcerptReview])
def test_ordinary_schemas_do_not_advertise_author_types(schema):
    document = json.dumps(schema.model_json_schema())
    assert "report_presentation" not in document and "support_kind" not in document


def test_presentation_classification_keeps_the_same_claim_and_span():
    parsed = parse_claims(material())
    assert author_presentation_candidate(NOTE)
    assert parsed[0].text == NOTE and parsed[0].kind == "presentation_candidate"
    assert material()[parsed[0].start:parsed[0].end] == NOTE


def test_ordinary_fact_cannot_be_retyped_as_report_presentation():
    bad = {"passed": True, "issues": [], "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}],
           "support": [{"claim_id": 1, "support_kind": "report_presentation", "evidence": []}]}
    valid = copy.deepcopy(bad)
    valid["support"][0] = {"claim_id": 1, "evidence": [passage()]}
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[answer(selection_payload()), answer(bad),
        answer(valid), answer({"checks": [{"claim_id": 1, "issue": ""}]})]))
    result = asyncio.run(review_report(model, review_state(), FACT + REF))
    assert result["passed"] and result["review_format_retries"] == 1
    assert result["source_support"][0]["evidence"] and not result["source_support"][0].get("presentation_note")
    assert "report_presentation" not in model.ainvoke.call_args_list[1].args[0][0].content


def test_type_correction_cannot_erase_a_critical_finding():
    bad, _ = decisions()
    bad.update(passed=False, issues=["原句存在未证实的实质条件。"], issue_claim_ids=[2])
    bad["support"][1]["support_kind"] = "report_presentation"
    fixed, _ = decisions()
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[answer(selection_payload()), answer(bad), answer(fixed)]))
    result = asyncio.run(review_report(model, review_state(), material()))
    assert result["passed"] is False and result["issue_claim_ids"] == [2]
    assert result["issues"] == bad["issues"] and not result.get("source_support")


@pytest.mark.parametrize("change", ["report", "receipt", "characters", "semantic"])
def test_independent_presentation_rejects_invalid_first_receipt_without_a_model(change):
    claims = [{"claim_id": 1, "text": NOTE}]
    support = [{"claim_id": 1, "claim_sha256": sha(NOTE), "evidence": [],
                "scope_candidate": True, "presentation_candidate": True,
                "scope_verification": {"version": 1, "report_sha256": sha(material()),
                    "presentation_report_characters": len(material()), "claim_step_sha256": "a" * 64,
                    "claim_decision_sha256": "b" * 64, "claim_receipt_key": "a" * 64}}]
    proof = support[0]["scope_verification"]
    if change == "report":
        proof["report_sha256"] = "c" * 64
    elif change == "receipt":
        proof["claim_receipt_key"] = "c" * 64
    elif change == "characters":
        proof["presentation_report_characters"] -= 1
    else:
        support[0]["claim_sha256"] = "c" * 64
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=AssertionError("No invalid receipt read")))
    with pytest.raises(ReportReviewFormatError):
        asyncio.run(review_source_excerpts(model, claims, support, {"sources": []},
                                          ReportReviewContext(), {"warnings": [], "suggestions": []}, report=material()))


@pytest.mark.parametrize("position", [0, 18])
@pytest.mark.parametrize("note", [NOTE, INFERENCE_NOTE])
def test_presentation_only_exposes_its_type_to_the_current_batch(position, note):
    from tests.test_report_scope_protocol import BatchReader

    class PresentationReader(BatchReader):
        async def ainvoke(self, messages):
            content = messages[-1].content
            if "<Report presentation candidates>" in content and "<Verified sources>" not in content:
                self.messages.append(messages)
                self.calls["claim"] += 1
                group = json.loads(content.split("<Claims to check>")[1].split("</Claims to check>")[0])
                candidates = json.loads(content.split("<Report presentation candidates>")[1]
                                        .split("</Report presentation candidates>")[0])
                return answer({"passed": True, "issues": [], "support": [
                    {"claim_id": claim["claim_id"],
                     **({"support_kind": "report_presentation"} if str(claim["claim_id"]) in candidates else {}),
                     "evidence": [] if str(claim["claim_id"]) in candidates else [passage()]}
                    for claim in group]})
            return await super().ainvoke(messages)

    paragraphs = [FACT] * 22
    paragraphs.insert(position, note)
    report = "\n\n".join(paragraphs) + REF
    model = PresentationReader()
    result = asyncio.run(review_report(model, review_state(), report))
    assert result["passed"] and result["review_batches"] == 3
    assert result["review_requests"] == result["review_model_reads"] == 8
    assert [item["claim_id"] for item in result["source_support"] if item.get("presentation_note")] == [position + 1]
    for messages in model.messages:
        prompt, content = (message.content for message in messages)
        if "<Verified sources>" in content:
            coverage = json.loads(content.split("<Claims to check>")[1].split("</Claims to check>")[0])
            assert position + 1 not in {claim["claim_id"] for claim in coverage}
        for tag in ("Claims to check", "Claim source excerpts"):
            if f"<{tag}>" in content and "<Verified sources>" not in content:
                group = json.loads(content.split(f"<{tag}>")[1].split(f"</{tag}>")[0])
                present = any(claim["claim_id"] == position + 1 for claim in group)
                assert ("report_presentation" in prompt) == present
                if present:
                    assert "<Candidate report>\n" + report + "\n</Candidate report>" in content
