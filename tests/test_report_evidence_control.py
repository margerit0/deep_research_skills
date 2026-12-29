"""Exercise preservation and report operations with public, fixed model inputs.

The reviewer and writer below are offline substitutes. They inspect the actual
messages passed by the existing review and repair code; no graph, live service,
historical report or persistent application database is needed.
"""

import asyncio
from collections import Counter, defaultdict
from copy import deepcopy
import json
import re

import pytest
from langchain_core.messages import AIMessage

from deep_research import report_claims as claim_module
from deep_research import report_repair as repair_module
from deep_research import report_review
from deep_research.report_claims import parse_claims, report_claims, scope_candidates_to_recheck
from deep_research.report_issues import compatible_positions, full_blocking_count
from deep_research.report_repair import plan_claim_revision
from deep_research.report_review import ReportReviewContext, review_record, source_excerpt
from tests.evidence_control_fixtures import (
    PENDING_IDS, RESEARCH_ID, TURN_ID, baseline, capture_fixture, digest, window_fixture,
)


INFERENCE_NOTE = "以下为基于上述定位的条件性推断，不是同负载实测结论。"
EXISTING_INFERENCE_NOTE = "以下为基于上述证据的推断，不是来源直接结论。"
MISSING_NOTE = "缺少网页原文或已受理的用户补答支持。"
LOCAL_IDS = (6, 7, 13, 14, 21, 23, 39)


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    """Keep discovery, optional receipts and version storage in a fresh test DB."""
    for variable, filename in (
        ("ATLAS_SUBMISSION_DB", "submissions.sqlite3"),
        ("ATLAS_CONFIG_DB", "configs.sqlite3"),
        ("ATLAS_EVENT_DB", "events.sqlite3"),
        ("ATLAS_REPORT_EVENT_DB", "reports.sqlite3"),
    ):
        monkeypatch.setenv(variable, str(tmp_path / filename))


def tagged(content, name):
    return json.loads(content.split("<" + name + ">", 1)[1].split("</" + name + ">", 1)[0])


def material(overrides=None, *, records=None, heading=False):
    """Build a real 42-position draft from the shared public report and URLs."""
    fixture = baseline()
    paragraphs = [re.sub(r"描*x+(?=。)", "", re.sub(r"^\d+\.\s*", "", row["text"]))
                  for row in fixture["claims"]]
    for number, text in (overrides or {}).items():
        paragraphs[number - 1] = text
    if heading:
        paragraphs[36] = "## 条件性建议\n\n" + paragraphs[36]
    report = "\n\n".join(paragraphs) + "\n\n### 来源\n" + "\n".join(
        f"[{row['citation_id']}] Public source {row['citation_id']} {row['url']}"
        for row in fixture["citations"]
    )
    assert len(parse_claims(report)) == 42
    source_records = deepcopy(records if records is not None else fixture["pages"])
    return {
        "active_research_id": RESEARCH_ID, "active_turn_id": TURN_ID,
        "user_requirements": fixture["user_requirements"],
        "sources": [{"url": row["url"], "title": row["title"]} for row in source_records],
        "source_evidence": source_records,
    }, report


class FixedReviewer:
    """Return fixed semantic judgments using only the submitted source layout."""

    def __init__(self, rows=(), *, relations=None, globals_=(), missing=(), quotes=None,
                 presentation_issues=None, presentation_kinds=None):
        self.rows = list(rows)
        self.relations = relations or {}
        self.globals = list(globals_)
        self.missing = set(missing)
        self.quotes = quotes or {}
        self.presentation_issues = presentation_issues or {}
        self.presentation_kinds = presentation_kinds or {}
        self.calls = Counter()
        self.inputs = []

    @property
    def claim_inputs(self):
        return [content for _, content in self.inputs
                if "<Claims to check>" in content and "<Verified sources>" not in content]

    async def ainvoke(self, messages):
        prompt, content = messages[0].content, messages[-1].content
        self.inputs.append((prompt, content))
        if "<Conditions to check>" in content:
            self.calls["omission_scan"] += 1
            result = {"omissions": [], "premise_issues": []}
        elif "<Claim source excerpts>" in content:
            self.calls["excerpt_review"] += 1
            result = {"checks": [{
                "claim_id": row["claim_id"],
                "issue": self.presentation_issues.get(row["claim_id"], ""),
                **({"support_kind": self.presentation_kinds.get(row["claim_id"], row["support_kind"])}
                   if "support_kind" in row else {}),
            } for row in tagged(content, "Claim source excerpts")]}
        elif "<Verified sources>" in content:
            self.calls["consistency_review"] += 1
            result = {"passed": not self.globals, "issues": self.globals,
                      "issue_claim_ids": [0] * len(self.globals),
                      "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}]}
        elif "<Claims to check>" in content:
            self.calls["claim_review"] += 1
            claims = tagged(content, "Claims to check")
            ids = {row["claim_id"] for row in claims}
            issues, positions, relationships = [], [], []
            for number, text in self.rows:
                if number in ids:
                    index = len(issues)
                    issues.append(text)
                    positions.append(number)
                    if number in self.relations:
                        relationships.append({"issue_index": index, **self.relations[number]})
            if 1 in ids:
                issues.extend(self.globals)
                positions.extend([0] * len(self.globals))
            metadata = [(int(number), json.loads(value)) for number, value in
                        re.findall(r"^Source (\d+): (.+)$", content, re.M)]
            assert metadata, "A factual review must receive its bounded source input"
            labels = {match[1]: match[2] for match in re.finditer(
                r"(?m)^\s*\[(\d+)\][^\r\n]*?(https://\S+)",
                content.split("<Candidate report>", 1)[1].split("</Candidate report>", 1)[0],
            )}
            presentations = (tagged(content, "Report presentation candidates")
                             if "<Report presentation candidates>" in content else {})
            support, gaps = [], []
            for row in claims:
                cid = row["claim_id"]
                if cid in self.missing:
                    support.append({"claim_id": cid, "evidence": []})
                    continue
                if str(cid) in presentations:
                    support.append({"claim_id": cid, "support_kind": "report_presentation", "evidence": []})
                    continue
                wanted = {labels[label] for label in re.findall(r"\[(\d+)\]", row["text"])
                          if label in labels}
                source_id, source = next(((number, source) for number, source in metadata
                                          if source["url"] in wanted), metadata[0])
                passages = []
                for quote in self.quotes.get(cid, [None]):
                    if quote is not None:
                        source_id, source = next((number, source) for number, source in metadata
                                                 if source["url"] == quote["url"]
                                                 and source["body_sha256"] == quote["body_sha256"])
                        # An absent quote is a real archive request, never an
                        # invented quote that the model did not actually see.
                        if quote["text"] not in content:
                            gaps.append({"claim_id": cid, "source_id": source_id})
                            continue
                    passages.append({"source_id": source_id, "start_line": 1,
                                     "end_line": source["visible_line_count"],
                                     **({"quote": quote["text"]} if quote is not None else {})})
                support.append({"claim_id": cid, "evidence": passages})
            result = {"passed": not issues and not gaps, "issues": issues,
                      "issue_claim_ids": positions, "support": support,
                      "evidence_gaps": gaps}
            if relationships:
                result["issue_relations"] = relationships
            if "本次只核验本批" not in prompt:
                result["condition_coverage"] = [{"condition_id": 1, "claim_ids": [min(ids)]}]
        else:
            self.calls["source_selection"] += 1
            assert "<Indexed source evidence>" in content and "<Candidate report>" not in content
            source_id = int(re.search(r"^Source (\d+): ", content, re.M)[1])
            result = {"prerequisites": [], "prerequisites_absent_reason": "合成材料没有额外实质前提。",
                      "conditions": [{"condition": "结论须保留该版本和原文的适用限定。",
                                      "source": {"source_id": source_id, "start_line": 1, "end_line": 1}}]}
        return AIMessage(content=json.dumps(result, ensure_ascii=False),
                         response_metadata={"finish_reason": "stop"})


class FixedWriter:
    """Capture actual outgoing targets and return citation-preserving edits."""

    def __init__(self, replacements=None):
        self.replacements = replacements or {}
        self.inputs = []

    async def ainvoke(self, messages):
        data = json.loads(messages[-1].content)
        self.inputs.append(data)
        return AIMessage(content=json.dumps({"edits": [{
            "claim_id": row["claim_id"],
            "replacement": self.replacements.get(row["claim_id"],
                row["original"].replace("。", "，且保留原限定。", 1)),
        } for row in data["targets"]]}, ensure_ascii=False))


def audit(state, report, model, *, cache=None):
    context = ReportReviewContext()
    if cache is not None:
        context.saved_step = lambda key, *value: cache.update({key: value[0]}) if value else cache.get(key)
    result = asyncio.run(report_review.review_report(model, {**state, "_report_review_context": context}, report))
    return review_record(report, "synthetic-fixed-writer", {"status": "completed", **result})


def write(plan, replacements=None):
    writer = FixedWriter(replacements)
    if plan is None:
        return writer, None
    result = asyncio.run(writer.ainvoke(plan.messages))
    return writer, plan.apply(result.content)


def projection(review, *, order=None, count=12):
    current = deepcopy(review)
    reasons, positions = compatible_positions(current["issue_set"]["issues"], current, [])
    pairs = list(zip(positions, reasons))
    if order is not None:
        pairs.sort(key=lambda pair: order(pair[0]))
    current["issue_claim_ids"] = [number for number, _ in pairs[:count]]
    current["issues"] = [reason for _, reason in pairs[:count]]
    return current


@pytest.fixture
def mixed_review():
    state, report = material()
    rows = [(number, f"断言 {number} 漏掉对应原文的适用限定。") for number in LOCAL_IDS]
    model = FixedReviewer(rows, globals_=["有一项全局对照尚未确认。", "另一个全局对照尚未确认。"],
                          missing=(27, 35, 36, 37))
    review = audit(state, report, model)
    assert len(review["issue_set"]["issues"]) == 13
    assert review["verification_summary"]["pending_ids"] == list(PENDING_IDS)
    return state, report, review, model


def test_r1_complete_thirteen_findings_control_all_actual_writer_projections(mixed_review):
    state, report, review, model = mixed_review
    original = deepcopy(review)
    versions = [projection(review, order=lambda number: number != 37),
                projection(review, order=lambda number: number == 37),
                projection(review, count=3)]
    observations = []
    for current in versions:
        plan = plan_claim_revision(state, report, current)
        writer, revised = write(plan)
        actual = [row["claim_id"] for row in writer.inputs[0]["targets"]] if writer.inputs else []
        assert 37 not in actual
        assert revised is not None and 39 in actual
        observations.append((actual, plan.deferred_claim_ids, full_blocking_count(current)))
    assert observations[0] == observations[1] == observations[2]
    assert review == original
    assert model.calls["claim_review"] and model.calls["excerpt_review"]


@pytest.mark.parametrize("corruption", ["wrong_report", "unknown_version", "wrong_position", "wrong_strategy"])
def test_r1_corrupt_records_do_not_gain_the_projection_invariance_exception(mixed_review, corruption):
    state, report, review, _ = mixed_review
    current = projection(review)
    if corruption == "wrong_report":
        current["report_sha256"] = "0" * 64
    elif corruption == "unknown_version":
        current["issue_set"]["version"] = 999
    elif corruption == "wrong_position":
        current["issue_claim_ids"][0] = 161
    else:
        current["issue_set"]["issues"][0]["strategy"] = "future_untrusted_action"
    writer, _ = write(plan_claim_revision(state, report, current))
    assert writer.inputs == []


def test_r1_public_readonly_advice_matches_actual_targets_for_every_legal_projection(mixed_review):
    state, report, review, model = mixed_review
    context = ReportReviewContext()
    context.reads, context.requests, context.batches, context.drafts = 7, 9, 6, 1
    state = {**state, "_report_review_context": context}
    before_budget = (context.reads, context.requests, context.batches, context.drafts, context.revision_allocation)
    before_calls = deepcopy(model.calls)
    original = deepcopy(review)
    observations = []
    for current in (projection(review, order=lambda number: number != 37),
                    projection(review, order=lambda number: number == 37), projection(review, count=3)):
        advice = repair_module.revision_advice(state, report, current)
        writer, revised = write(plan_claim_revision(state, report, current))
        actual = [row["claim_id"] for row in writer.inputs[0]["targets"]] if writer.inputs else []
        assert revised is not None and advice["action"] == "revise_report"
        assert advice["version"] == 1 and advice["report_sha256"] == digest(report)
        assert advice["selected_claim_ids"] == actual and 37 not in actual
        assert 37 in advice["deferred_claim_ids"]
        assert set(advice) <= {"version", "report_sha256", "action", "selected_claim_ids",
                               "deferred_claim_ids", "deferred_reasons", "groups"}
        assert all(set(row) == {"claim_id", "code"} for row in advice["deferred_reasons"])
        assert all(record["text"] not in json.dumps(advice, ensure_ascii=False)
                   for record in state["source_evidence"])
        observations.append(advice)
    assert observations[0] == observations[1] == observations[2]
    assert review["revision_advice"] == observations[0] and review == original
    assert model.calls == before_calls
    assert before_budget == (context.reads, context.requests, context.batches, context.drafts,
                             context.revision_allocation)


@pytest.mark.parametrize("damage", ["unknown_version", "wrong_report", "wrong_strategy"])
def test_r1_untrusted_new_findings_get_a_controlled_none_advice(mixed_review, damage):
    state, report, review, _ = mixed_review
    current = projection(review)
    if damage == "unknown_version":
        current["issue_set"]["version"] = 999
    elif damage == "wrong_report":
        current["issue_set"]["report_sha256"] = "0" * 64
    else:
        current["issue_set"]["issues"][0]["strategy"] = "future_untrusted_action"
    advice = repair_module.revision_advice(state, report, current)
    assert advice["action"] == "none" and advice["selected_claim_ids"] == []
    assert any(row["code"] == "untrusted_issue_set" for row in advice["deferred_reasons"])
    writer, _ = write(plan_claim_revision(state, report, current))
    assert writer.inputs == []


def test_r2_supplement_only_target_does_not_enter_the_actual_local_write():
    state, report = material()
    rows = [(13, "断言 13 缺少可用于补正限定的同版原文，必须先补充证据。"),
            (39, "断言 39 将跟进和回复扩大为接管，须收窄适用范围。")]
    relations = {13: {"target_ids": [13], "context_ids": [], "location": "single", "type": "evidence_missing"}}
    review = audit(state, report, FixedReviewer(rows, relations=relations))
    plan = plan_claim_revision(state, report, review)
    writer, revised = write(plan)
    assert revised is not None
    assert [row["claim_id"] for row in writer.inputs[0]["targets"]] == [39]
    assert plan.deferred_claim_ids == (13,)
    assert parse_claims(revised)[12].text == parse_claims(report)[12].text


@pytest.mark.parametrize("strategy", ["local_revision", "citation_revision", "global_revision"])
def test_r2_inconsistent_missing_evidence_strategy_never_authorizes_a_write(strategy):
    state, report = material()
    model = FixedReviewer([(13, "断言 13 只能先补充缺失的同版原文。"),
                           (39, "断言 39 可以独立收窄移动端的范围。")],
                          relations={13: {"target_ids": [13], "context_ids": [],
                                          "location": "single", "type": "evidence_missing"}})
    review = audit(state, report, model)
    missing = next(row for row in review["issue_set"]["issues"] if row["target_ids"] == [13])
    assert missing["strategy"] == "supplement"
    missing["strategy"] = strategy
    before_calls = deepcopy(model.calls)
    writer, _ = write(plan_claim_revision(state, report, review))
    assert not writer.inputs or 13 not in {row["claim_id"] for row in writer.inputs[0]["targets"]}
    assert model.calls == before_calls


def test_r2_only_supplement_findings_offer_supplement_without_a_writer_call():
    state, report = material()
    model = FixedReviewer([(13, "断言 13 缺少限定所需的同版原文，只能先补证。")],
                          relations={13: {"target_ids": [13], "context_ids": [],
                                          "location": "single", "type": "evidence_missing"}})
    review = audit(state, report, model)
    before_calls = deepcopy(model.calls)
    advice = repair_module.revision_advice(state, report, review)
    assert advice["action"] == "supplement" and advice["selected_claim_ids"] == []
    assert advice["deferred_claim_ids"] == [13]
    assert {"claim_id": 13, "code": "needs_evidence"} in advice["deferred_reasons"]
    writer, revised = write(plan_claim_revision(state, report, review))
    assert writer.inputs == [] and revised is None and model.calls == before_calls


@pytest.mark.parametrize("wording", ["short", "long", "neutral"])
def test_r3_program_diagnostic_wording_cannot_change_uncited_fact_permissions(mixed_review, wording):
    state, report, review, _ = mixed_review
    current = deepcopy(review)
    for row in current["issue_set"]["issues"]:
        if set(row["target_ids"]) & {27, 35, 36, 37}:
            number = row["target_ids"][0]
            row["reason"] = (f"断言 {number} {MISSING_NOTE}" if wording == "short" else
                             f"断言 {number} {MISSING_NOTE}请使用可核对的依据改写，或删去无依据的断言并明确仍缺少的信息。"
                             if wording == "long" else f"位置 {number} 暂待核对，详细原因保留在完整诊断中。")
    current = projection(current)
    plan = plan_claim_revision(state, report, current)
    writer, _ = write(plan)
    actual = {row["claim_id"] for row in writer.inputs[0]["targets"]}
    assert actual and 39 in actual
    assert not actual & {27, 35, 36, 37}


def window_material():
    fixture = window_fixture()
    replacements = {span["claim_id"]: f"第 {span['claim_id']} 项错误扩大了能力范围 [{span['source_id']}]。"
                    for span in fixture["required_spans"]}
    replacements[13] = "聊天界面适用于所有代理 [6]。"
    replacements[23] = "Beta Desktop 的 Projects 可以分组监督任务 [12]。"
    replacements[39] = "移动端可以接管桌面代理 [11]。"
    state, report = material(replacements, records=fixture["records"])
    by_id = {row["source_id"]: row for row in fixture["records"]}
    state["_writer_ranges"] = [{"url": by_id[row["source_id"]]["url"],
                                "body_sha256": by_id[row["source_id"]]["body_sha256"],
                                "start": row["start"], "end": row["end"]}
                               for row in fixture["original_writing_windows"]]
    quotes = defaultdict(list)
    for span in fixture["required_spans"]:
        quotes[span["claim_id"]].append(span)
    rows = [(number, f"断言 {number} 漏掉所指原文的必要限定。") for number in sorted(quotes)]
    return fixture, state, report, FixedReviewer(rows, quotes=quotes)


def checked_anchor(span):
    return {"url": span["url"], "body_sha256": span["body_sha256"],
            "start": span["start"], "end": span["end"], "quote_sha256": digest(span["text"])}


def retained_anchor(value, anchor):
    if isinstance(value, dict):
        if all(value.get(key) == item for key, item in anchor.items()):
            return True
        return any(retained_anchor(item, anchor) for item in value.values())
    return isinstance(value, list) and any(retained_anchor(item, anchor) for item in value)


def input_json_values(content):
    """Find structured input without prescribing an internal context tag."""
    decoder = json.JSONDecoder()
    for match in re.finditer(r"[\[{]", content):
        try:
            value, _ = decoder.raw_decode(content, match.start())
        except json.JSONDecodeError:
            continue
        yield value


def retained_capture_receipt(value, source, *, captured=False):
    if isinstance(value, dict):
        captured = captured or value.get("captured") in {True, "full_text"} or (
            value.get("stored") is True and value.get("complete") is True
        ) or value.get("status") in {"success", "captured"}
        if captured and all(value.get(key) == source[key] for key in ("url", "body_sha256")):
            return True
        return any(retained_capture_receipt(item, source, captured=captured) for item in value.values())
    return isinstance(value, list) and any(
        retained_capture_receipt(item, source, captured=captured) for item in value
    )


def test_r4_same_name_page_cannot_supply_a_stronger_claim_under_the_original_citation():
    fixture, state, report, model = window_material()
    review = audit(state, report, model)
    # Supply an independently checked old archive anchor as well as exercising
    # the raw-review retention path in R5. It is a location, never a pass.
    span = next(row for row in fixture["required_spans"] if row["start"] == 5226)
    review["rejected_source_support"] = [{"claim_id": 23,
        "claim_sha256": digest(report_claims(report)[22]["text"]), "evidence": [checked_anchor(span)]}]
    plan = plan_claim_revision(state, report, review)
    writer, revised = write(plan, {23: "Beta Desktop 可以管理多个并行桌面任务 [12]。"})
    assert revised is not None and 23 in plan.spans
    target = next(row for row in writer.inputs[0]["targets"] if row["claim_id"] == 23)
    assert target["references"] == {"12": fixture["records"][11]["url"]}
    own = [row for row in writer.inputs[0]["sources"] if row["url"] == target["references"]["12"]]
    assert any(span["text"] in row["text"] for row in own)
    assert "[12]" in parse_claims(revised)[22].text and "Projects" not in parse_claims(revised)[22].text
    with pytest.raises(ValueError):
        plan.apply(json.dumps({"edits": [{"claim_id": number,
            "replacement": report[start:end].replace("[12]", "[9]") if number == 23 else
                           report[start:end].replace("。", "，保留限定。", 1)}
            for number, (start, end) in plan.spans.items()]}, ensure_ascii=False))


def test_r5_rejected_reader_quote_reaches_all_thirteen_actual_writer_windows():
    fixture, state, report, model = window_material()
    original = deepcopy(state["source_evidence"])
    review = audit(state, report, model)
    extra = next(row for row in fixture["required_spans"] if row["start"] == 5226)
    assert any(extra["text"] in content for content in model.claim_inputs)
    assert retained_anchor(review, checked_anchor(extra)), "The rejected reader's located quote was lost"
    plan = plan_claim_revision(state, report, review)
    writer, revised = write(plan)
    assert revised is not None and len(plan.spans) == 12
    visible = writer.inputs[0]["sources"]
    assert sum(len(row["text"]) for row in visible) <= fixture["limit"]
    assert {(row["url"], row["body_sha256"]) for row in visible} == {
        (row["url"], row["body_sha256"]) for row in fixture["records"]}
    for span in fixture["required_spans"]:
        assert source_excerpt(checked_anchor(span), {"sources": visible}) == span["text"]
    for old in state["_writer_ranges"]:
        assert any(row["url"] == old["url"] and row["body_sha256"] == old["body_sha256"]
                   and row["start"] <= old["start"] < old["end"] <= row["end"] for row in visible)
    assert state["source_evidence"] == original


@pytest.mark.parametrize("damage", ["wrong_version", "wrong_quote", "wrong_range", "wrong_same_name_page"])
def test_r6_unreliable_quote_defers_its_whole_group_but_keeps_an_independent_write(damage):
    fixture, state, report, _ = window_material()
    rows = [(23, "断言 23 应保留原引用并收窄功能。"), (39, "断言 39 漏掉移动端回复的操作限制。")]
    review = audit(state, report, FixedReviewer(rows))
    extra = next(row for row in fixture["required_spans"] if row["start"] == 5226)
    anchor = checked_anchor(extra)
    if damage == "wrong_version":
        anchor["body_sha256"] = "0" * 64
    elif damage == "wrong_quote":
        anchor["quote_sha256"] = "0" * 64
    elif damage == "wrong_range":
        anchor.update(start=10239, end=10415)
    else:
        anchor.update(url=fixture["records"][8]["url"], body_sha256=fixture["records"][8]["body_sha256"])
    review["rejected_source_support"] = [{"claim_id": 23,
        "claim_sha256": digest(report_claims(report)[22]["text"]), "evidence": [anchor]}]
    plan = plan_claim_revision(state, report, review)
    writer, revised = write(plan)
    assert revised is not None
    assert [row["claim_id"] for row in writer.inputs[0]["targets"]] == [39]
    assert 23 in plan.deferred_claim_ids
    assert parse_claims(revised)[22].text == parse_claims(report)[22].text


@pytest.mark.parametrize("located", [False, True], ids=["ambiguous-text", "verified-location"])
def test_r6_duplicate_text_needs_a_real_position_and_never_guesses_a_source(located):
    fixture, state, report, _ = window_material()
    extra = next(row for row in fixture["required_spans"] if row["start"] == 5226)
    source = state["source_evidence"][11]
    source["text"] = source["text"][:1000] + extra["text"] + source["text"][1176:]
    source["body_sha256"] = digest(source["text"])
    for old in state["_writer_ranges"]:
        if old["url"] == source["url"]:
            old["body_sha256"] = source["body_sha256"]
    assert source["text"].count(extra["text"]) == 2
    original = deepcopy(state)
    model = FixedReviewer([(23, "断言 23 须保留原引用并收窄桌面任务功能。"),
                           (39, "断言 39 须保留移动端回复的限定。")])
    review = audit(state, report, model)
    anchor = {**checked_anchor(extra), "body_sha256": source["body_sha256"]}
    if not located:
        anchor = {key: value for key, value in anchor.items() if key not in {"start", "end"}}
        anchor["quote"] = extra["text"]
    review["rejected_source_support"] = [{"claim_id": 23,
        "claim_sha256": digest(report_claims(report)[22]["text"]), "evidence": [anchor]}]
    before_calls = deepcopy(model.calls)
    plan = plan_claim_revision(state, report, review)
    writer, revised = write(plan)
    assert revised is not None and 39 in plan.spans
    actual = {row["claim_id"] for row in writer.inputs[0]["targets"]}
    if located:
        assert actual == {23, 39}
        assert source_excerpt(anchor, {"sources": writer.inputs[0]["sources"]}) == extra["text"]
    else:
        assert actual == {39} and 23 in plan.deferred_claim_ids
        assert parse_claims(revised)[22].text == parse_claims(report)[22].text
    assert model.calls == before_calls and state == original


def test_r6_full_group_that_exceeds_the_existing_window_cannot_evict_another_required_span():
    fixture, state, report, _ = window_material()
    # Eleven jointly incorrect positions still require all twelve versions:
    # the last position compares the mobile and desktop clauses explicitly.
    replacements = {span["claim_id"]: f"第 {span['claim_id']} 项扩大了该来源的适用范围 [{span['source_id']}]。"
                    for span in fixture["required_spans"]}
    replacements[23] = "桌面端与移动端都能分组监督和接管任务 [12][11]。"
    state, report = material(replacements, records=fixture["records"])
    records = {row["source_id"]: row for row in fixture["records"]}
    state["_writer_ranges"] = [{"url": records[row["source_id"]]["url"],
                                "body_sha256": records[row["source_id"]]["body_sha256"],
                                "start": row["start"], "end": row["end"]}
                               for row in fixture["old_windows"]]
    quotes = defaultdict(list)
    for span in fixture["required_spans"]:
        quotes[span["claim_id"]].append(span)
    joint = sorted(set(quotes) - {39})
    rows = [(number, f"断言 {number} 与同组位置共同遗漏原文限定。") for number in sorted(quotes)]
    relations = {joint[0]: {"target_ids": joint, "context_ids": [],
                            "location": "joint", "type": "contradiction"}}
    model = FixedReviewer(rows, relations=relations, quotes=quotes)
    review = audit(state, report, model)
    # Keep the reader's actual locations explicit even before the retention
    # implementation lands, so this tests allocation rather than R5 twice.
    review["rejected_source_support"] = [{"claim_id": number,
        "claim_sha256": digest(report_claims(report)[number - 1]["text"]),
        "evidence": [checked_anchor(span) for span in spans]}
        for number, spans in quotes.items()]
    review = projection(review)
    original, before_calls = deepcopy(state), deepcopy(model.calls)
    plan = plan_claim_revision(state, report, review)
    writer, revised = write(plan)
    assert revised is not None
    assert [row["claim_id"] for row in writer.inputs[0]["targets"]] == [39]
    assert set(joint) <= set(plan.deferred_claim_ids)
    assert sum(len(row["text"]) for row in writer.inputs[0]["sources"]) <= fixture["limit"]
    for number in joint:
        assert parse_claims(revised)[number - 1].text == parse_claims(report)[number - 1].text
    assert state == original and model.calls == before_calls


def test_r6_no_safe_group_makes_zero_writer_calls():
    fixture, state, report, _ = window_material()
    model = FixedReviewer([(23, "断言 23 的原文位置尚不可靠。")])
    review = audit(state, report, model)
    extra = next(row for row in fixture["required_spans"] if row["start"] == 5226)
    review["rejected_source_support"] = [{"claim_id": 23,
        "claim_sha256": digest(report_claims(report)[22]["text"]),
        "evidence": [{**checked_anchor(extra), "body_sha256": "0" * 64}]}]
    before_calls = deepcopy(model.calls)
    writer, revised = write(plan_claim_revision(state, report, review))
    assert writer.inputs == [] and revised is None
    assert model.calls == before_calls


def test_r7_cross_paragraph_negation_group_cannot_split_around_a_supplement_only_member():
    state, report = material()
    rows = [(6, "断言 6 与断言 36 对同一取证记录的否定相互依赖。"),
            (36, "断言 36 缺少可用于核对共同否定的原文，必须先补充证据。"),
            (39, "断言 39 独立扩大了移动端的操作范围。")]
    relations = {
        6: {"target_ids": [6, 36], "context_ids": [], "location": "joint", "type": "contradiction"},
        36: {"target_ids": [36], "context_ids": [], "location": "single", "type": "evidence_missing"},
    }
    review = audit(state, report, FixedReviewer(rows, relations=relations))
    plan = plan_claim_revision(state, report, review)
    writer, revised = write(plan)
    assert revised is not None
    assert [row["claim_id"] for row in writer.inputs[0]["targets"]] == [39]
    assert {6, 36} <= set(plan.deferred_claim_ids)
    assert "Beta Terminal" not in writer.inputs[0]["targets"][0]["original"]


def test_r7_current_research_capture_is_given_to_the_existing_reader_without_auto_verification():
    fixture = capture_fixture()
    page = fixture["page"]
    observations = []
    for tasks, receipts in zip(fixture["task_record_orders"], fixture["receipt_orders"]):
        state, report = material(records=fixture["writing_source_evidence"])
        state.update(task_records=deepcopy(tasks), tool_receipts=deepcopy(receipts),
                     requested_source_urls=fixture["requested_urls"])
        original = deepcopy(state)
        model = FixedReviewer(missing=(35,))
        review = audit(state, report, model)
        actual = [content for content in model.claim_inputs
                  if 35 in {row["claim_id"] for row in tagged(content, "Claims to check")}]
        assert actual and all("<Candidate report>\n" + report + "\n</Candidate report>" in text
                              for text in actual)
        assert all(any(retained_capture_receipt(value, page) for value in input_json_values(text))
                   for text in actual), "The reader was asked to infer an application action from web content"
        assert all(url in text for text in actual for url in fixture["unknown_urls"])
        assert review["passed"] is False and 35 in review["verification_summary"]["pending_ids"]
        assert review["capture_status_diagnostics"] == [{"claim_id": 35,
                                                        "code": "capture_status_contradiction"}]
        assert not any(row.get("research_capture") or row.get("capture_verification")
                       for row in review.get("verified_claim_support", []) if row["claim_id"] == 35)
        assert page["url"] not in {row["url"] for row in state["source_evidence"]}
        assert state == original
        observations.append((review["capture_status_diagnostics"],
                             review["verification_summary"]["pending_ids"], dict(model.calls)))
    assert observations[1:] == observations[:1] * (len(observations) - 1)


def test_r8_absolute_cost_or_performance_claim_cannot_hide_the_remaining_core_conditions(mixed_review):
    state, report, review, _ = mixed_review
    review = projection(review)
    plan = plan_claim_revision(state, report, review)
    writer, revised = write(plan)
    actual = {row["claim_id"] for row in writer.inputs[0]["targets"]}
    assert {7, 13, 14, 21, 39} <= actual and 27 not in actual
    newer = audit(state, revised, FixedReviewer([(number, f"断言 {number} 的核心条件仍有遗漏。")
                                                for number in (7, 13, 14, 21, 39)],
                                               missing=(27, 35, 36, 37)))
    assert newer["passed"] is False
    assert {7, 13, 14, 21, 27, 39} <= set(newer["verification_summary"]["pending_ids"])


def test_r9_conditional_inference_note_uses_two_current_full_report_receipts():
    state, report = material({37: INFERENCE_NOTE,
                              38: "基于上文所列材料，本报告建议只在已支持的代理范围内试用聊天界面 [6]。"},
                             heading=True)
    model, saved = FixedReviewer(), {}
    review = audit(state, report, model, cache=saved)
    note = next((row for row in review.get("source_support", []) if row["claim_id"] == 37), None)
    assert note is not None and note.get("presentation_note")
    proof = note["presentation_verification"]
    assert proof["report_sha256"] == digest(report)
    assert proof["claim_receipt_key"] in saved and proof["excerpt_receipt_key"] in saved
    assert proof["claim_receipt_key"] != proof["excerpt_receipt_key"]
    assert proof["kind"] == "report_presentation" and note["evidence"] == []
    inference = next(row for row in review["verified_claim_support"] if row["claim_id"] == 38)
    assert inference["evidence"] and not inference.get("presentation_note")
    inputs = [content for _, content in model.inputs if
              "\"37\"" in content and "<Report presentation candidates>" in content or
              "<Claim source excerpts>" in content and any(
                  row["claim_id"] == 37 for row in tagged(content, "Claim source excerpts"))]
    assert len(inputs) == 2
    assert all("<Candidate report>\n" + report + "\n</Candidate report>" in content for content in inputs)
    assert parse_claims(report)[36].kind == "presentation_candidate"
    assert "条件性建议" in parse_claims(report)[37].text


@pytest.mark.parametrize("note", [
    "以下为基于上述定位的条件性推断，外界没有同负载测试。",
    "以下为基于上述定位的条件性推断，Alpha 比 Beta 更快。",
    "以下为基于上述定位的条件性推断，保证所有事实已经核验。",
])
def test_r9_inference_label_with_external_fact_does_not_get_a_presentation_proof(note):
    state, report = material({37: note})
    review = audit(state, report, FixedReviewer(missing=(37,)))
    assert review["passed"] is False and 37 in review["verification_summary"]["pending_ids"]
    assert not any(row.get("presentation_note") for row in review.get("verified_claim_support", [])
                   if row["claim_id"] == 37)


def test_r9_independent_note_refusal_preserves_its_real_fact_siblings():
    state, report = material({37: EXISTING_INFERENCE_NOTE}, heading=True)
    model = FixedReviewer(presentation_issues={37: "所指推断段落与报告实际标注不一致。"})
    review = audit(state, report, model)
    assert review["passed"] is False and 37 in review["verification_summary"]["pending_ids"]
    assert 38 in review["verification_summary"]["verified_ids"]
    assert not any(row.get("presentation_note") for row in review.get("verified_claim_support", [])
                   if row["claim_id"] == 37)
    assert model.calls["claim_review"] and model.calls["excerpt_review"]


def test_r9_an_exact_note_without_the_referred_inference_keeps_its_semantic_refusal():
    state, report = material({37: INFERENCE_NOTE,
                              **{number: f"第 {number} 项仅复述所列事实，不提出后续推断 [1]。"
                                 for number in range(38, 43)}}, heading=True)
    model = FixedReviewer(presentation_issues={37: "报告没有说明所指的后续条件性推断段落。"})
    review = audit(state, report, model)
    assert review["passed"] is False and 37 in review["verification_summary"]["pending_ids"]
    assert set(range(38, 43)) <= set(review["verification_summary"]["verified_ids"])
    assert not any(row.get("presentation_note") for row in review.get("verified_claim_support", [])
                   if row["claim_id"] == 37)
    assert model.calls["claim_review"] and model.calls["excerpt_review"]
    assert any("报告没有说明所指" in row["reason"] for row in review["issue_set"]["issues"])


def test_r9_the_two_existing_readers_must_agree_on_the_note_kind():
    state, report = material({37: EXISTING_INFERENCE_NOTE}, heading=True)
    model = FixedReviewer(presentation_kinds={37: "web"})
    try:
        review = audit(state, report, model)
    except report_review.ReportReviewFormatError:
        # An unavailable review grants no successful presentation receipt.
        pass
    else:
        assert review["passed"] is False and 37 in review["verification_summary"]["pending_ids"]
        assert not any(row.get("presentation_note") for row in review.get("verified_claim_support", [])
                       if row["claim_id"] == 37)
    assert model.calls["claim_review"] and model.calls["excerpt_review"]


def test_r10_same_count_repartition_rechecks_the_note_and_moved_heading_without_unrelated_requests(monkeypatch):
    state, report = material({37: EXISTING_INFERENCE_NOTE}, heading=True)
    old_cache = {}
    with monkeypatch.context() as older:
        older.setattr(claim_module, "author_presentation_candidate", lambda _: False)
        before = parse_claims(report)
        previous = audit(state, report, FixedReviewer([(40, "断言 40 漏掉独立限定。")]), cache=old_cache)
    after = parse_claims(report)
    assert len(before) == len(after) == 42
    assert before[36].text != after[36].text and before[37].text != after[37].text
    assert scope_candidates_to_recheck(report, previous) == [37, 38]
    plan = plan_claim_revision(state, report, previous)
    writer, revised = write(plan)
    assert [row["claim_id"] for row in writer.inputs[0]["targets"]] == [40]
    model = FixedReviewer()
    current = audit({**state, "_claim_repair": plan}, revised, model, cache=old_cache)
    assert set(current["reused_claim_ids"]) == set(range(1, 43)) - {37, 38, 40}
    fresh = {row["claim_id"] for content in model.claim_inputs for row in tagged(content, "Claims to check")}
    assert fresh == {37, 38, 40}
    assert model.calls["source_selection"] == 0
    assert previous["report_sha256"] == digest(report)


class CaptureReviewer(FixedReviewer):
    """Use the existing response fields to classify an internal capture claim."""

    async def ainvoke(self, messages):
        response = await super().ainvoke(messages)
        content = messages[-1].content
        if "<Research capture candidates>" in content:
            candidates = tagged(content, "Research capture candidates")
            result = json.loads(response.content)
            for row in result.get("support", []):
                if str(row["claim_id"]) in candidates:
                    row.update(support_kind="research_capture", evidence=[], task_reply_ids=[])
            response.content = json.dumps(result, ensure_ascii=False)
        return response


def capture_review_material():
    fixture = capture_fixture()
    state, report = material({35: "本次取证中指定页面已有一页取得正文，其余页面仍待分别核对。"},
                             records=fixture["writing_source_evidence"])
    state.update(task_records=deepcopy(fixture["task_records"]), tool_receipts=deepcopy(fixture["receipts"]),
                 requested_source_urls=fixture["requested_urls"])
    return state, report


def test_r7_capture_proof_requires_the_two_existing_complete_readers_and_no_new_request():
    state, report = capture_review_material()
    model, cache = CaptureReviewer(), {}
    original = deepcopy(state)
    review = audit(state, report, model, cache=cache)
    assert review["passed"] is True and 35 in review["verification_summary"]["verified_ids"]
    support = next(row for row in review["source_support"] if row["claim_id"] == 35)
    proof = support["capture_verification"]
    assert support["evidence"] == [] and not support.get("presentation_note")
    assert proof["version"] == 1 and proof["kind"] == "research_capture" and proof["complete"] is True
    assert proof["report_sha256"] == digest(report)
    assert proof["inventory_sha256"] == support["research_capture"]["inventory_sha256"]
    assert proof["claim_receipt_key"] in cache and proof["excerpt_receipt_key"] in cache
    assert proof["claim_receipt_key"] != proof["excerpt_receipt_key"]
    inputs = [content for _, content in model.inputs if "<Research capture candidates>" in content or
              "<Claim source excerpts>" in content and any(
                  row["claim_id"] == 35 for row in tagged(content, "Claim source excerpts"))]
    assert len(inputs) == 2 and all("<Candidate report>\n" + report + "\n</Candidate report>" in text
                                    for text in inputs)
    assert model.calls == {"source_selection": 1, "claim_review": 6, "excerpt_review": 6,
                           "consistency_review": 1}
    assert state == original


def test_r7_web_support_cannot_replace_an_internal_capture_receipt():
    state, report = capture_review_material()
    model = FixedReviewer()
    review = audit(state, report, model)
    assert review["passed"] is False and 35 in review["verification_summary"]["pending_ids"]
    assert not any(row["claim_id"] == 35 for row in review.get("verified_claim_support", []))


def test_r7_second_reader_refusal_keeps_the_internal_capture_unverified():
    state, report = capture_review_material()
    model = CaptureReviewer(presentation_issues={35: "所列回执尚不能确认该句关于其他页面的描述。"})
    review = audit(state, report, model)
    assert review["passed"] is False and 35 in review["verification_summary"]["pending_ids"]
    assert not any(row["claim_id"] == 35 for row in review.get("verified_claim_support", []))
    assert model.calls["claim_review"] and model.calls["excerpt_review"]


@pytest.mark.parametrize("text", [
    "本次取证中指定页面已有一页取得正文，Alpha 比 Beta 更快。",
    "本次取证中指定页面已有一页取得正文，因此所有产品事实已完全核验。",
    "本次取证中指定页面未返回正文，因此该产品不支持任何代理。",
])
def test_r7_internal_capture_label_cannot_remove_an_external_facts_evidence_requirement(text):
    state, _ = capture_review_material()
    _, report = material({35: text}, records=state["source_evidence"])
    model = CaptureReviewer()
    try:
        review = audit(state, report, model)
    except report_review.ReportReviewFormatError:
        pass
    else:
        assert review["passed"] is False and 35 in review["verification_summary"]["pending_ids"]
        assert not any(row["claim_id"] == 35 for row in review.get("verified_claim_support", []))
    assert model.calls["claim_review"]


@pytest.mark.parametrize("damage", ["unknown_version", "wrong_report", "wrong_action", "wrong_permission", "wrong_owner"])
def test_r1_corrupt_independent_diagnostics_never_grant_a_local_write(mixed_review, damage):
    state, report, review, _ = mixed_review
    damaged = deepcopy(review)
    diagnostics = damaged["issue_diagnostics"]
    if damage == "unknown_version":
        diagnostics["version"] = 999
    elif damage == "wrong_report":
        diagnostics["report_sha256"] = "0" * 64
    elif damage == "wrong_action":
        diagnostics["items"][0]["allowed_actions"] = ["full_revision"]
    elif damage == "wrong_permission":
        diagnostics["items"][0]["required_permission"] = "unrequested_research"
    else:
        diagnostics["items"][0]["issue_id"] = "foreign-issue"
    plan = repair_module.plan_report_revision(state, report, projection(damaged, count=0))
    writer, _ = write(plan.repair)
    assert writer.inputs == [] and plan.advice["action"] == "none"
    assert {"claim_id": 0, "code": "untrusted_issue_set"} in plan.advice["deferred_reasons"]


def test_r1_readonly_budget_preview_keeps_a_feasible_plan_without_mutating_the_allowance(mixed_review):
    state, report, review, _ = mixed_review
    context = ReportReviewContext()
    context.drafts = 3
    context.reads, context.requests = 7, 9
    state = {**state, "_report_review_context": context}
    before = context.drafts, context.reads, context.requests, context.batches, context.revision_allocation
    original = deepcopy(review)
    result = repair_module.plan_report_revision(state, report, projection(review, count=0))
    assert result.repair is not None and 39 in result.repair.spans
    assert result.advice["action"] == "none" and result.advice["selected_claim_ids"] == []
    assert {"claim_id": 39, "code": "review_budget"} in result.advice["deferred_reasons"]
    assert before == (context.drafts, context.reads, context.requests, context.batches, context.revision_allocation)
    assert review == original


def test_r1_global_structure_advice_and_execution_use_the_existing_full_revision_rule():
    state, report = material()
    model = FixedReviewer(globals_=["全文结构需要重新组织，以合并重复的比较段落。"])
    review = audit(state, report, model)
    result = repair_module.plan_report_revision(state, report, projection(review, count=0))
    assert result.repair is None and result.advice["action"] == "revise_report"
    assert result.advice["selected_claim_ids"] == []
    assert repair_module.necessary_full_revision(state, report, projection(review, count=0))
    context = ReportReviewContext()
    context.drafts = 3
    blocked = repair_module.plan_report_revision({**state, "_report_review_context": context}, report, review)
    assert blocked.advice["action"] == "none"
    assert {"claim_id": 0, "code": "review_budget"} in blocked.advice["deferred_reasons"]


def test_r7_review_source_metadata_keeps_server_ownership_and_note_mapping_out_of_model_input():
    state, report = material()
    state["source_evidence"][0]["note_bindings"] = [{"private": "PRIVATE_MAPPING_ONLY"}]
    state["source_evidence"][0]["producer_context"] = "PRIVATE_SERVER_CONTEXT"
    original = deepcopy(state)
    model = FixedReviewer()
    review = audit(state, report, model)
    assert review["passed"] is True
    for _, content in model.inputs:
        assert "PRIVATE_MAPPING_ONLY" not in content and "PRIVATE_SERVER_CONTEXT" not in content
        for metadata in re.findall(r"^Source \d+: (.+)$", content, re.M):
            assert not {"research_id", "note_bindings", "task_uses", "producer_context"} & json.loads(metadata).keys()
    assert state == original


def test_r1_missing_new_operation_constraints_cannot_fall_back_to_full_writing():
    state, report = material()
    review = audit(state, report, FixedReviewer(globals_=["全文结构需要重新组织，以合并重复的比较段落。"]))
    review["issue_diagnostics"]["items"] = []
    result = repair_module.plan_report_revision(state, report, projection(review, count=0))
    assert result.repair is None and result.advice["action"] == "none"
    assert not repair_module.necessary_full_revision(state, report, review)


def test_r1_missing_new_constraint_defers_its_target_without_changing_an_independent_group(mixed_review):
    state, report, review, _ = mixed_review
    damaged = deepcopy(review)
    identity = next(row["issue_id"] for row in damaged["issue_set"]["issues"] if row["target_ids"] == [13])
    damaged["issue_diagnostics"]["items"] = [row for row in damaged["issue_diagnostics"]["items"]
                                              if row["issue_id"] != identity]
    result = repair_module.plan_report_revision(state, report, projection(damaged, count=0))
    writer, revised = write(result.repair)
    assert revised is not None and result.advice["action"] == "revise_report"
    assert 39 in result.repair.spans and 13 not in result.repair.spans and 13 in result.repair.deferred_claim_ids
    assert 13 not in {row["claim_id"] for row in writer.inputs[0]["targets"]}
