"""Capture actual advisory model inputs and inspect same-version source windows."""

import asyncio
import ast
from copy import deepcopy
import json
import re
import subprocess
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
import httpx
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from deep_research.report_review import light_review_messages_fit, light_review_summary, review_report_light
from deep_research.source_evidence import light_evidence_payload, validate_evidence_record
from deep_research.submission_journal import SubmissionJournal
from deep_research.usage_accounting import receipt_usage, usage_scope
from tests.evidence_control_fixtures import digest
from tests.stabilize_delivery_fixtures import h1, h2, h3, h4, material_state, unfamiliar, unfamiliar_long
from tests.gaps_citation_fixtures import gaps_sample


def _assert_verbatim(payload, archive):
    for row in payload["sources"]:
        originals = [source for source in archive if source["url"] == row["url"] and source["body_sha256"] == row["body_sha256"]
                     and source["start"] <= row["start"] < row["end"] <= source["end"]]
        assert originals
        assert any(validate_evidence_record(row, row["research_id"], archive_record=source) for source in originals)
    assert payload["source_text_characters"] == sum(len(row["text"]) for row in payload["sources"]) <= 48000


def _s_legacy_payload(state, report, *, issues, limit=48000):
    """Run the committed pre-change selector with this public synthetic input."""
    from deep_research import source_evidence
    source = subprocess.run(["git", "show", "39db480:src/deep_research/source_evidence.py"],
                            check=True, capture_output=True, text=True, encoding="utf-8").stdout
    names = {"_light_source_references", "_light_passages", "light_evidence_payload"}
    functions = [node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef) and node.name in names]
    namespace = dict(vars(source_evidence))
    exec(compile(ast.Module(body=functions, type_ignores=[]), "pre-gaps-material-selector", "exec"), namespace)
    return namespace["light_evidence_payload"](state, report, issues=issues, limit=limit)


@pytest.mark.parametrize("theme", ["tools", "venues"])
def test_s_old_selector_reproduces_starvation_and_cross_page_textual_reference(theme):
    fixture = gaps_sample(theme)
    state = material_state(fixture)
    legacy = _s_legacy_payload(state, fixture["revision_report"], issues=fixture["light_issues"])
    text = "\n".join(row["text"] for row in legacy["sources"])
    assert len(fixture["sources"]) == 43 and len(fixture["pages"]) == 44
    assert len(legacy["source_refs"]) == 16
    assert fixture["key_passages"]["table_header"] not in text
    assert not all(row in text for row in fixture["key_passages"]["table_rows"])
    wrong = legacy["issue_material"][2]
    assert wrong["status"] == "located"
    assert {row["url"] for row in wrong["source_versions"]} == {fixture["sources"][17]["url"]}
    assert legacy["source_text_characters"] <= 48000


@pytest.mark.parametrize("theme,reverse,renumber", [("tools", False, False), ("tools", True, True),
                                                   ("venues", True, False), ("venues", False, True)])
def test_e14_e17_s_same_input_keeps_table_six_rows_and_late_conditions(theme, reverse, renumber):
    fixture = gaps_sample(theme, reverse=reverse, renumber=renumber)
    state = material_state(fixture)
    payload = light_evidence_payload(state, fixture["revision_report"], issues=fixture["light_issues"])
    _assert_verbatim(payload, state["source_evidence"])
    text = "\n".join(row["text"] for row in payload["sources"])
    passages = fixture["key_passages"]
    assert passages["table_header"] in text
    assert all(row in text for row in passages["table_rows"])
    assert all(passages[key] in text for key in ("guide", "terminology", "limitation", "exception"))
    assert payload["issue_material"][2] == {"issue_index": 2, "status": "unlocated", "source_versions": []}
    assert {"ref": fixture["ambiguous_ref"], "status": "ambiguous_version"} in payload["reference_material"]
    assert all(len(row["text"]) >= 80 for row in payload["sources"])


def test_e15_s_parent_textual_number_uses_parent_version_after_new_bibliography_reorders():
    fixture = gaps_sample()
    state = material_state(fixture)
    notice = next(row for row in fixture["pages"] if row["source_id"] == 10)
    original_key = {key: notice[key] for key in ("url", "body_sha256")}
    state["report_source_refs"] = {"10": original_key}
    original = light_evidence_payload(state, fixture["report"], issues=[fixture["light_issues"][2]])
    assert original["source_refs"]["10"] == original_key
    assert original["issue_material"][0]["status"] == "located"
    changed = gaps_sample(renumber=True)
    issue = {"category": "citation", "severity": "general", "problem": "The capability notice [10] requires its current native capability edition.",
             "suggestion": "Retain the current trigger exception.", "source_refs": []}
    payload = light_evidence_payload(state, changed["revision_report"], issues=[issue],
                                    issues_report=fixture["report"], issue_source_refs={"10": original_key})
    assert payload["source_refs"][str(changed["ambiguous_ref"])] == original_key
    assert payload["issue_material"][0]["status"] == "located"
    assert {row["url"] for row in payload["issue_material"][0]["source_versions"]} == {notice["url"]}
    assert {row["body_sha256"] for row in payload["issue_material"][0]["source_versions"]} == {notice["body_sha256"]}


def test_e15_actual_writer_capture_is_more_specific_than_saved_all_archive_inventory():
    fixture = gaps_sample()
    state = material_state(fixture)
    notice = next(row for row in fixture["pages"] if row["source_id"] == 10)
    state["_writer_ranges"] = [{key: notice[key] for key in ("url", "body_sha256", "start", "end")}]
    state["writing_source_evidence"] = [{key: row[key] for key in ("url", "body_sha256")} for row in fixture["pages"]]
    payload = light_evidence_payload(state, fixture["report"], issues=[fixture["light_issues"][2]])
    assert payload["source_refs"]["10"]["body_sha256"] == notice["body_sha256"]
    assert payload["issue_material"][0]["status"] == "located"
    assert all(row["body_sha256"] == notice["body_sha256"] for row in payload["issue_material"][0]["source_versions"])


def test_e15_new_writer_capture_cannot_retroactively_disambiguate_parent_textual_citation():
    fixture = gaps_sample()
    state = material_state(fixture)
    parent_refs = light_evidence_payload(state, fixture["report"])["source_refs"]
    assert "10" not in parent_refs
    notice = next(row for row in fixture["pages"] if row["source_id"] == 10)
    state["_writer_ranges"] = [{key: notice[key] for key in ("url", "body_sha256", "start", "end")}]
    state["writing_source_evidence"] = [{key: row[key] for key in ("url", "body_sha256")} for row in fixture["pages"]]
    payload = light_evidence_payload(state, fixture["revision_report"], issues=[fixture["light_issues"][2]],
                                    issues_report=fixture["report"], issue_source_refs=parent_refs)
    assert payload["issue_material"] == [{"issue_index": 0, "status": "unlocated", "source_versions": []}]


@pytest.mark.parametrize("text", ["The capability notice [999] needs its trigger exception.",
                                 "来源 999 的触发条件尚不能确定。", "Reference 10 needs its native capability edition."])
def test_e15_invalid_or_ambiguous_textual_reference_never_falls_back_to_similar_pages(text):
    fixture = gaps_sample()
    issue = {"category": "citation", "severity": "important", "problem": text,
             "suggestion": "Keep the original version and do not replace it with independent commentary.", "source_refs": []}
    payload = light_evidence_payload(material_state(fixture), fixture["report"], issues=[issue])
    assert payload["issue_material"] == [{"issue_index": 0, "status": "unlocated", "source_versions": []}]


@pytest.mark.parametrize("theme", ["tools", "venues"])
def test_e14_e16_s_actual_one_review_request_has_conditions_and_draft_bound_material_limits(theme):
    fixture = gaps_sample(theme)
    state = material_state(fixture)
    state.update(report_writing_attempt_id="synthetic-s-writer", _light_revision_issues=fixture["light_issues"],
                 _light_revision_issue_report=fixture["report"])
    model = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content=json.dumps({"issues": fixture["light_issues"]}))))
    decision = asyncio.run(review_report_light(model, state, fixture["revision_report"]))
    prompt = json.loads(model.ainvoke.call_args.args[0][1].content)
    text = "\n".join(row["text"] for row in prompt["same_version_material"])
    assert fixture["key_passages"]["table_header"] in text
    assert all(row in text for row in fixture["key_passages"]["table_rows"])
    assert all(fixture["key_passages"][key] in text for key in ("guide", "terminology", "limitation", "exception"))
    assert model.ainvoke.await_count == 1 and decision["status"] == "completed"
    assert prompt["report"] == fixture["revision_report"] and sum(len(row["text"]) for row in prompt["same_version_material"]) <= 48000
    summary = decision["report_review_summary"]
    assert summary["writing_attempt_id"] == "synthetic-s-writer"
    assert summary["report_sha256"] == digest(fixture["revision_report"])
    assert {"ref": fixture["ambiguous_ref"], "kind": "ambiguous_version"} in summary["material_limits"]["items"]
    assert "_light_material" not in json.dumps(summary)


def test_e16_s_tiny_window_discloses_archived_but_not_shown_and_no_body_separately():
    fixture = gaps_sample()
    state = material_state(fixture)
    last = fixture["ref_numbers"][17]
    state["source_evidence"] = [row for row in state["source_evidence"] if row["source_id"] != 17]
    payload = light_evidence_payload(state, fixture["report"], issues=fixture["light_issues"], limit=90)
    assert payload["source_text_characters"] <= 90
    assert {"ref": last, "status": "no_body"} in payload["reference_material"]
    assert any(row["status"] == "not_shown" for row in payload["reference_material"])
    assert not any(row["status"] == "visible" for row in payload["reference_material"])


def test_e16_public_material_limits_isolates_bad_items_and_same_body_ownership():
    from deep_research.report_review import public_light_material_limits
    fixture = gaps_sample()
    value = {"version": 1, "items": [{"ref": 12, "kind": "not_shown", "private_quote": "SECRET"},
                                      {"ref": 12, "kind": "partial"}, {"ref": 999, "kind": "not_shown"},
                                      {"ref": 10, "kind": "ambiguous_version"}, {"ref": True, "kind": "no_body"},
                                      {"ref": 14, "kind": "unknown"}, "bad"]}
    result = public_light_material_limits(fixture["report"], value)
    assert result == {"version": 1, "items": [{"ref": 10, "kind": "ambiguous_version"}, {"ref": 12, "kind": "not_shown"}]}
    assert public_light_material_limits(fixture["report"], {**value, "version": 2}) is None
    raw = {"review_strategy": "light", "status": "completed", "report_sha256": digest(fixture["report"]),
           "writing_attempt_id": "writer", "review_attempt_id": "review", "light_issues": fixture["light_issues"],
           "material_limits": value}
    assert light_review_summary(fixture["report"], "writer", raw)["material_limits"] == result
    assert "material_limits" not in light_review_summary(fixture["revision_report"], "writer", raw)


def test_e10_e11_h4_important_opinions_get_late_originals_at_the_same_total_budget():
    fixture = h4()
    state = material_state(fixture)
    original = deepcopy(state)
    payload = light_evidence_payload(state, fixture["report"], issues=fixture["light_issues"])
    _assert_verbatim(payload, state["source_evidence"])
    assert payload["omitted_source_ranges"]
    texts = "\n".join(row["text"] for row in payload["sources"])
    for quote in [*fixture["official_quotes"], *fixture["mobile_quotes"]]:
        assert quote in texts
    assert [row["status"] for row in payload["issue_material"][:2]] == ["located", "located"]
    third_party = next(row for row in payload["sources"] if fixture["mobile_quotes"][1] in row["text"])
    assert third_party["source_trust"] == "third_party"
    assert payload["source_refs"]["3"]["url"] == fixture["pages"][2]["url"]
    assert state == original
    reordered = {**state, "sources": list(reversed(state["sources"])), "source_evidence": list(reversed(state["source_evidence"]))}
    repeated = light_evidence_payload(reordered, fixture["report"], issues=fixture["light_issues"])
    assert repeated == payload


def test_e13_report_numbers_are_independent_of_catalog_order_and_local_labels():
    fixture = h4()
    state = material_state(fixture)
    state["source_evidence"] = state["source_evidence"][15:] + state["source_evidence"][:15]
    state["sources"] = state["sources"][7:] + state["sources"][:7]
    payload = light_evidence_payload(state, fixture["report"], issues=[fixture["light_issues"][0]])
    assert payload["source_refs"]["3"] == {"url": fixture["pages"][2]["url"], "body_sha256": fixture["pages"][2]["body_sha256"]}
    assert all(row["url"] == fixture["pages"][2]["url"] for row in payload["issue_material"][0]["source_versions"])
    _assert_verbatim(payload, state["source_evidence"])


def test_e12_wrong_version_and_ambiguous_text_do_not_create_precise_opinion_bindings():
    fixture = h4()
    state = material_state(fixture)
    original = deepcopy(state["source_evidence"][2])
    changed = {**original, "text": original["text"][:-1] + "z"}
    changed["body_sha256"] = changed["text_sha256"] = digest(changed["text"])
    state["source_evidence"].append(changed)
    state["_writer_ranges"] = []
    issue = fixture["light_issues"][0]
    payload = light_evidence_payload(state, fixture["report"], issues=[issue])
    assert "3" not in payload["source_refs"] and payload["issue_material"][0]["status"] == "unlocated"
    # The same text in a second adopted page cannot make an unnumbered clue unique.
    duplicate = deepcopy(state["source_evidence"][1])
    duplicate["url"] = "https://public.example.invalid/another-mobile-page"
    state["source_evidence"].append(duplicate)
    state["sources"].append({"url": duplicate["url"]})
    payload = light_evidence_payload(state, fixture["report"], issues=[fixture["light_issues"][1]])
    assert payload["issue_material"][0]["status"] == "unlocated"


def test_e12_small_material_budget_preserves_an_independent_locatable_issue():
    fixture = h4()
    state = material_state(fixture)
    payload = light_evidence_payload(state, fixture["report"], issues=fixture["light_issues"], limit=2400)
    assert payload["source_text_characters"] <= 2400
    assert any(row["status"] == "located" for row in payload["issue_material"])
    assert payload["omitted_source_ranges"]
    _assert_verbatim(payload, state["source_evidence"])


def test_h1_one_read_gets_the_complete_long_manuscript_without_old_numbers():
    fixture = h1()
    model = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content='{"issues":[]}')))
    decision = asyncio.run(review_report_light(model, {"user_requirements": "Read the entire manuscript.",
                                                       "report_writing_attempt_id": "synthetic-long-v1"}, fixture["report"]))
    prompt = json.loads(model.ainvoke.call_args.args[0][1].content)
    assert prompt["report"] == fixture["report"]
    assert "verification_summary" not in prompt
    assert decision["status"] == "completed" and decision["light_issues"] == []
    assert decision["report_review_summary"]["status"] == "completed"
    assert "passed" not in decision and model.ainvoke.await_count == 1


def test_h4_actual_review_request_has_all_five_late_conditions_and_one_transport():
    fixture = h4()
    state = material_state(fixture)
    model = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content=json.dumps({"issues": fixture["light_issues"]}))))
    decision = asyncio.run(review_report_light(model, state, fixture["report"]))
    assert model.ainvoke.await_count == 1 and decision["status"] == "completed"
    prompt = json.loads(model.ainvoke.call_args.args[0][1].content)
    assert prompt["report"] == fixture["report"]
    assert sum(len(row["text"]) for row in prompt["same_version_material"]) <= 48000
    text = "\n".join(row["text"] for row in prompt["same_version_material"])
    assert all(quote in text for quote in [*fixture["official_quotes"], *fixture["mobile_quotes"]])
    assert len(decision["report_review_summary"]["issues"]) == 4 and "passed" not in decision


def test_h4_fresh_first_read_locates_cited_conditions_without_historical_feedback():
    fixture = h4()
    state = material_state(fixture)
    state["report_reviews"] = []
    state["_writer_ranges"] = []
    model = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content=json.dumps({"issues": fixture["light_issues"]}))))
    decision = asyncio.run(review_report_light(model, state, fixture["report"]))
    assert model.ainvoke.await_count == 1 and decision["status"] == "completed"
    prompt = json.loads(model.ainvoke.call_args.args[0][1].content)
    text = "\n".join(row["text"] for row in prompt["same_version_material"])
    assert all(quote in text for quote in [*fixture["official_quotes"], *fixture["mobile_quotes"]]), str(
        [quote for quote in [*fixture["official_quotes"], *fixture["mobile_quotes"]] if quote not in text]) + " mobile_ranges=" + str(
        [(row["start"], row["end"]) for row in prompt["same_version_material"] if row["url"] == fixture["pages"][1]["url"]])
    assert sum(len(row["text"]) for row in prompt["same_version_material"]) <= 48000
    assert prompt["report"] == fixture["report"] and "passed" not in decision


def test_h4_same_input_reproduces_baseline_material_overflow_and_fake_pass_before_the_fix():
    fixture = h4()
    state = material_state(fixture)
    # Execute only the committed advisory entry point, after the common offline
    # bootstrap. This neither loads a historical graph nor modifies live files.
    baseline_source = subprocess.run(["git", "show", "7d87f2a:src/deep_research/report_review.py"],
                                     check=True, capture_output=True, text=True, encoding="utf-8").stdout
    function = next(node for node in ast.parse(baseline_source).body
                    if isinstance(node, ast.AsyncFunctionDef) and node.name == "review_report_light")
    namespace = {"json": json, "re": re, "SystemMessage": SystemMessage, "HumanMessage": HumanMessage}
    exec(compile(ast.Module(body=[function], type_ignores=[]), "public-delivery-baseline", "exec"), namespace)
    response = AIMessage(content=json.dumps({"issues": fixture["light_issues"]}))
    old_model = SimpleNamespace(ainvoke=AsyncMock(return_value=response))
    old = asyncio.run(namespace["review_report_light"](old_model, state, fixture["report"]))
    old_prompt = json.loads(old_model.ainvoke.call_args.args[0][1].content)
    assert sum(len(row["text"]) for row in old_prompt["same_version_material"]) == 277225
    assert old["passed"] is True and len(old["light_issues"]) == 4
    current_model = SimpleNamespace(ainvoke=AsyncMock(return_value=response))
    current = asyncio.run(review_report_light(current_model, state, fixture["report"]))
    current_prompt = json.loads(current_model.ainvoke.call_args.args[0][1].content)
    assert sum(len(row["text"]) for row in current_prompt["same_version_material"]) <= 48000
    assert "passed" not in current and len(current["report_review_summary"]["issues"]) == 4
    assert old_prompt["report"] == current_prompt["report"] == fixture["report"]
    assert old_model.ainvoke.await_count == current_model.ainvoke.await_count == 1


def test_h3_repeated_unpositioned_quotes_and_markdown_escapes_locate_originals_without_resending_feedback():
    fixture = h3()
    state = material_state(fixture)
    quotes = fixture["quotes_without_coordinates"]
    state["_light_revision_issues"] = [{"category": "fact", "severity": "important", "problem": quote,
                                        "suggestion": "Retain the applicable condition.", "source_refs": []}
                                       for quote in [*quotes, quotes[1].replace("-", r"\-")]]
    original = deepcopy(state)
    model = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content='{"issues":[]}')))
    decision = asyncio.run(review_report_light(model, state, fixture["report"]))
    prompt = json.loads(model.ainvoke.call_args.args[0][1].content)
    texts = "\n".join(row["text"] for row in prompt["same_version_material"])
    assert all(quote in texts for quote in quotes)
    assert prompt["report"] == fixture["report"] and "issues" not in prompt
    assert sum(len(row["text"]) for row in prompt["same_version_material"]) <= 48000
    assert decision["status"] == "completed" and model.ainvoke.await_count == 1
    assert all(row["status"] == "located" for row in decision["_light_material"]["issue_material"])
    assert state == original


@pytest.mark.parametrize("payload", ['{}', '{"issues":null}', '{"issues":[{}]}', '{"issues":[{"category":"fact"}]}', '{"issues":[]'])
def test_r23_empty_issues_are_valid_only_when_the_whole_list_is_legal(payload):
    model = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content=payload)))
    decision = asyncio.run(review_report_light(model, {"report_writing_attempt_id": "writer"}, "Complete manuscript."))
    assert decision["status"] == ("completed" if payload == '{"issues":[]}' else "unavailable")
    if decision["status"] == "unavailable":
        assert "issues" not in decision["report_review_summary"]
    else:
        assert decision["report_review_summary"]["status"] == "completed" and decision["report_review_summary"]["issues"] == []
    assert model.ainvoke.await_count == 1 and "passed" not in decision


def test_r23_optional_location_downgrades_to_whole_report_and_wrong_manuscript_is_unavailable():
    fixture = h4()
    summary = light_review_summary(fixture["report"], "synthetic-new-v1", fixture["legacy_review"], review_attempt_id="legacy-review")
    assert summary["status"] == "completed" and len(summary["issues"]) == 4
    assert summary["issues"][1]["location"] == "整稿" and "passed" not in summary
    damaged = {**fixture["legacy_review"], "report_sha256": "0" * 64}
    assert light_review_summary(fixture["report"], "synthetic-new-v1", damaged)["status"] == "unavailable"
    assert fixture["legacy_review"]["passed"] is True


def test_context_capacity_declines_before_transport_and_preserves_complete_report():
    fixture = h1()
    model = SimpleNamespace(metadata={"max_input_characters": 1000}, ainvoke=AsyncMock())
    assert not light_review_messages_fit(model, [HumanMessage(content=fixture["report"])])
    decision = asyncio.run(review_report_light(model, {}, fixture["report"]))
    assert decision["status"] == "unavailable" and decision["error_type"] == "ReportReviewBudgetError"
    model.ainvoke.assert_not_awaited()
    assert fixture["report"]


@pytest.mark.parametrize("tokens", [{"input_tokens": 42, "output_tokens": 7, "total_tokens": 49},
                                    {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}, None])
def test_a7_light_response_usage_is_observed_before_the_attempt_closes(tmp_path, tokens):
    journal = SubmissionJournal(tmp_path / "usage.sqlite3")
    state = {"active_research_id": "usage-research", "active_turn_id": "turn", "report_writing_attempt_id": "writer"}
    model = SimpleNamespace(model_name="fixture-review", ainvoke=AsyncMock(return_value=AIMessage(content='{"issues":[]}', usage_metadata=tokens)))
    with usage_scope(state, "final_report_generation", journal=journal, thread_id="thread", run_id="run"):
        assert asyncio.run(review_report_light(model, state, "Complete report."))["status"] == "completed"
    snapshot = receipt_usage(journal, "thread", "usage-research", "run")
    assert snapshot["run_totals"]["model_requests"] == 1
    assert snapshot["run_totals"]["total_tokens"] == (tokens["total_tokens"] if tokens is not None else None)


@pytest.mark.parametrize("names,reverse", [(("甲馆", "乙馆"), False), (("North Gallery", "River Museum"), True)])
def test_n_same_url_versions_and_name_order_keep_actual_cited_capture(names, reverse):
    fixture = unfamiliar(names=names, reverse=reverse)
    state = material_state(fixture)
    payload = light_evidence_payload(state, fixture["report"], issues=fixture["light_issues"])
    assert payload["source_refs"]["1"]["body_sha256"] == fixture["writer_ranges"][0]["body_sha256"]
    assert all(row["body_sha256"] == fixture["writer_ranges"][0]["body_sha256"] for row in payload["issue_material"][0]["source_versions"])
    _assert_verbatim(payload, state["source_evidence"])


def test_n_long_plain_document_keeps_complete_exceptions_and_does_not_treat_scope_as_fact():
    fixture = unfamiliar_long()
    model = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content=json.dumps({"issues": fixture["light_issues"]}))))
    state = {**material_state(fixture), "report_writing_attempt_id": "synthetic-plain-writing"}
    decision = asyncio.run(review_report_light(model, state, fixture["report"]))
    prompt = json.loads(model.ainvoke.call_args.args[0][1].content)
    assert prompt["report"] == fixture["report"]
    assert all(condition in "\n".join(row["text"] for row in prompt["same_version_material"]) for condition in fixture["conditions"])
    assert len(decision["light_issues"]) == 1 and decision["light_issues"][0]["category"] == "fact"
    assert "This manuscript describes only" in prompt["report"]


@pytest.mark.parametrize("outcome", ["complete", "timeout", "server_failure", "malformed"])
def test_a7_http_transport_cannot_multiply_sdk_or_runnable_retries(tmp_path, monkeypatch, outcome):
    from deep_research import activity_events as activity
    from deep_research.event_journal import EventIdentity

    fixture = h4()
    journal = SubmissionJournal(tmp_path / "review-http.sqlite3")
    state = material_state(fixture)
    state["_light_command_id"] = "synthetic-http-command"
    calls = []
    events = []
    identity = EventIdentity("thread", "run", fixture["research_id"], state["active_turn_id"])
    monkeypatch.setenv("ATLAS_EVENT_DB", str(tmp_path / "activity.sqlite3"))
    monkeypatch.setattr(activity, "get_config", lambda: {"configurable": identity.public()})
    monkeypatch.setattr(activity, "get_stream_writer", lambda: lambda payload: events.append(payload["event"]))

    async def handler(request):
        calls.append(json.loads(request.content))
        if outcome == "timeout":
            raise httpx.ReadTimeout("Controlled local review timeout", request=request)
        if outcome == "server_failure":
            return httpx.Response(503, json={"error": {"message": "Controlled unavailable substitute", "type": "server_error"}})
        content = "{}" if outcome == "malformed" else json.dumps({"issues": fixture["light_issues"]})
        return httpx.Response(200, json={"id": "offline-review", "object": "chat.completion", "created": 1,
                                       "model": "fixture", "choices": [{"index": 0, "finish_reason": "stop",
                                           "message": {"role": "assistant", "content": content}}],
                                       "usage": {"prompt_tokens": 500, "completion_tokens": 100, "total_tokens": 600}})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            model = ChatOpenAI(model="fixture", api_key="offline-fixture-key", base_url="https://example.invalid/v1",
                               http_async_client=client, max_retries=4).with_retry(stop_after_attempt=3)
            with activity.capture_activity(state, "final_report_generation"), \
                    usage_scope(state, "final_report_generation", journal=journal, thread_id="thread", run_id="run"):
                return await review_report_light(model, state, fixture["report"])

    decision = asyncio.run(run())
    assert len(calls) == 1
    prompt = json.loads(calls[0]["messages"][1]["content"])
    assert prompt["report"] == fixture["report"]
    assert sum(len(row["text"]) for row in prompt["same_version_material"]) <= 48000
    assert decision["status"] == ("completed" if outcome == "complete" else "unavailable")
    assert decision["report_review_summary"]["status"] == decision["status"]
    assert decision["report_review_summary"]["writing_attempt_id"] == state["report_writing_attempt_id"]
    totals = receipt_usage(journal, "thread", fixture["research_id"], "run")["run_totals"]
    assert totals["model_requests"] == 1 and totals["retries"] == 0
    assert totals["total_tokens"] == (600 if outcome in {"complete", "malformed"} else None)
    assert [event["kind"] for event in events] == ["running", "finished" if outcome == "complete" else "failed"]
    assert len({event["call_id"] for event in events}) == 1
    assert all(event["operation"] == "report_review" and event["attempt"] == event["max_attempts"] == 1
               and event["review"]["step"] == "light_review"
               and event["review"]["id"] == decision["review_attempt_id"] for event in events)
    assert str(UUID(decision["review_attempt_id"])) == decision["review_attempt_id"]
    assert activity.get_activity_journal().read(identity)["events"] == events
    assert "same_version_material" not in json.dumps(events)


def test_a7_light_deadline_cancels_one_request_and_keeps_usage_observed_before_timeout(tmp_path, monkeypatch):
    from deep_research import activity_events as activity, review_stream
    from deep_research.event_journal import EventIdentity
    from deep_research.usage_accounting import observe_usage

    journal = SubmissionJournal(tmp_path / "deadline.sqlite3")
    state = {"active_research_id": "deadline-research", "active_turn_id": "turn", "report_writing_attempt_id": "writer"}
    identity = EventIdentity("thread", "run", state["active_research_id"], state["active_turn_id"])
    events, cancelled = [], []
    monkeypatch.setenv("ATLAS_EVENT_DB", str(tmp_path / "activity.sqlite3"))
    monkeypatch.setattr(activity, "get_config", lambda: {"configurable": identity.public()})
    monkeypatch.setattr(activity, "get_stream_writer", lambda: lambda payload: events.append(payload["event"]))
    assert review_stream.ATTEMPT_SECONDS == 300
    monkeypatch.setattr(review_stream, "ATTEMPT_SECONDS", 0.01)

    async def slow_response(_messages):
        observe_usage(AIMessage(content="", usage_metadata={"input_tokens": 42, "output_tokens": 7, "total_tokens": 49}))
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.append(True)

    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=slow_response))
    with activity.capture_activity(state, "final_report_generation"), \
            usage_scope(state, "final_report_generation", journal=journal, thread_id="thread", run_id="run"):
        decision = asyncio.run(review_report_light(model, state, "A complete manuscript."))
    assert decision["status"] == "unavailable" and decision["error_type"] == "ReportReviewRequestError"
    assert decision["diagnostics"]["reason"] == "TimeoutError"
    assert model.ainvoke.await_count == 1 and cancelled == [True]
    assert [event["kind"] for event in events] == ["running", "failed"] and events[-1]["reason"] == "timeout"
    assert events[-1]["review"]["step"] == "light_review"
    assert events[-1]["review"]["id"] == decision["review_attempt_id"] and events[-1]["review"]["timeout"] == "attempt"
    totals = receipt_usage(journal, "thread", state["active_research_id"], "run")["run_totals"]
    assert totals["model_requests"] == 1 and totals["retries"] == 0 and totals["total_tokens"] == 49


def test_r24_new_command_retries_once_without_reusing_an_old_failed_review(monkeypatch):
    from deep_research import submission_journal

    saved = {}

    def store(key, value=None):
        if value is not None:
            saved[key] = deepcopy(value)
        return deepcopy(saved.get(key))

    monkeypatch.setattr(submission_journal, "report_review_step_store", lambda *_: store)
    model = SimpleNamespace(ainvoke=AsyncMock(side_effect=[TimeoutError("Controlled first failure"), AIMessage(content='{"issues":[]}')]))
    original = {"_light_command_id": "initial-command", "_light_review_attempt_id": "review-first", "report_writing_attempt_id": "writer"}
    first = asyncio.run(review_report_light(model, original, "Same complete manuscript."))
    assert first["status"] == "unavailable"
    repeated = asyncio.run(review_report_light(model, original, "Same complete manuscript."))
    assert repeated == first and model.ainvoke.await_count == 1
    new = {"_light_command_id": "authorized-new-command", "_light_review_attempt_id": "review-second", "report_writing_attempt_id": "writer"}
    second = asyncio.run(review_report_light(model, new, "Same complete manuscript."))
    assert second["status"] == "completed" and second["review_attempt_id"] != first["review_attempt_id"]
    assert second["report_review_summary"]["status"] == "completed"
    assert model.ainvoke.await_count == 2 and len(saved) == 2
    assert asyncio.run(review_report_light(model, new, "Same complete manuscript.")) == second
    assert model.ainvoke.await_count == 2


@pytest.mark.parametrize("metadata", [{"finish_reason": "length"}, {"status": "incomplete"}, {"finish_reason": "content_filter"}])
def test_r23_truncated_transport_cannot_make_a_valid_looking_empty_result(metadata):
    model = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content='{"issues":[]}', response_metadata=metadata)))
    decision = asyncio.run(review_report_light(model, {}, "Same complete manuscript."))
    assert decision["status"] == "unavailable" and "issues" not in decision["report_review_summary"]
    assert model.ainvoke.await_count == 1


def test_r23_untyped_old_passed_flag_and_pending_state_never_claim_zero_issues():
    assert light_review_summary("A complete manuscript.", "writer", {"status": "completed", "passed": True})["status"] == "unavailable"
    pending = light_review_summary("A complete manuscript.", "writer", {"status": "running", "review_strategy": "light"})
    assert pending["status"] == "running" and "issues" not in pending


@pytest.mark.parametrize("missing", ["version", "report_sha256", "writing_attempt_id", "review_attempt_id", "issues"])
def test_r23_independent_summary_must_keep_its_required_ownership_fields(missing):
    report = "A complete manuscript."
    summary = {"version": 2, "status": "completed", "report_sha256": digest(report),
               "writing_attempt_id": "writer", "review_attempt_id": "review", "issues": []}
    summary.pop(missing)
    result = light_review_summary(report, "writer", {"report_review_summary": summary})
    assert result["status"] == "unavailable" and "issues" not in result


@pytest.mark.parametrize("field,value", [("writing_attempt_id", ""), ("writing_attempt_id", " "),
                                         ("writing_attempt_id", "different-writer"), ("review_attempt_id", ""),
                                         ("review_attempt_id", " ")])
def test_r23_independent_summary_cannot_fill_empty_or_conflicting_attempt_identity(field, value):
    report = "A complete manuscript."
    summary = {"version": 2, "status": "completed", "report_sha256": digest(report),
               "writing_attempt_id": "writer", "review_attempt_id": "review", "issues": []}
    summary[field] = value
    result = light_review_summary(report, "writer", {"report_review_summary": summary})
    assert result["status"] == "unavailable" and "issues" not in result


@pytest.mark.parametrize("writing_id", [None, "", " "])
def test_r23_legacy_adaptation_requires_a_known_writing_attempt(writing_id):
    report = "A complete manuscript."
    legacy = {"status": "completed", "report_sha256": digest(report), "review_strategy": "light", "light_issues": []}
    result = light_review_summary(report, writing_id, legacy, review_attempt_id="review")
    assert result["status"] == "unavailable" and "issues" not in result


def test_r23_independent_summary_must_match_the_requested_review_attempt():
    report = "A complete manuscript."
    summary = {"version": 2, "status": "completed", "report_sha256": digest(report),
               "writing_attempt_id": "writer", "review_attempt_id": "previous-review", "issues": []}
    result = light_review_summary(report, "writer", {"report_review_summary": summary}, review_attempt_id="new-review")
    assert result["status"] == "unavailable" and "issues" not in result


@pytest.mark.parametrize("valid", [True, False])
def test_r23_independent_summary_takes_priority_over_conflicting_legacy_light_issues(valid):
    from deep_research.report_versions import keep_report_version, public_versions

    fixture = h4()
    decision = deepcopy(fixture["legacy_review"])
    summary = {"version": 2, "status": "completed", "report_sha256": digest(fixture["report"]),
               "writing_attempt_id": decision["writing_attempt_id"], "review_attempt_id": "independent-review", "issues": []}
    if not valid:
        summary.pop("issues")
    decision["report_review_summary"] = summary
    original = deepcopy(decision)
    result = light_review_summary(fixture["report"], decision["writing_attempt_id"], decision)
    assert result["status"] == ("completed" if valid else "unavailable")
    assert (result.get("issues") == []) if valid else ("issues" not in result)
    assert "passed" not in result and decision == original
    state = material_state(fixture)
    owner = {"report_run_id": "synthetic-historical-run", "report_turn_id": state["active_turn_id"],
             "report_attempt_id": "synthetic-historical-stream"}
    owned = {**decision, "research_id": state["active_research_id"],
             "run_id": owner["report_run_id"], "turn_id": owner["report_turn_id"]}
    public = public_versions(keep_report_version(state, fixture["report"], owned, owner), state["active_research_id"])
    public_review = public["report_versions"][0]["review"]
    assert public_review["status"] == ("completed" if valid else "unavailable")
    assert public_review["report_review_summary"]["status"] == public_review["status"]
    assert (public_review.get("light_issues") == []) if valid else ("light_issues" not in public_review)
    assert "passed" not in public_review and decision == original


@pytest.mark.parametrize("factory,counts", [(h1, (107, 94, 13)), (h2, (42, 31, 11)), (h3, (53, 44, 9))])
def test_historical_read_preserves_statistics_without_recomputing_from_detail_count(factory, counts):
    from deep_research.report_versions import keep_report_version, public_versions

    fixture = factory()
    raw = deepcopy(fixture["legacy_review"])
    state = material_state(fixture, policy_version=None)
    owner = {"report_run_id": "synthetic-historical-run", "report_turn_id": state["active_turn_id"],
             "report_attempt_id": "synthetic-historical-stream"}
    raw.update(research_id=state["active_research_id"], run_id=owner["report_run_id"], turn_id=owner["report_turn_id"])
    kept = keep_report_version(state, fixture["report"], raw, owner)
    public = public_versions(kept, state["active_research_id"])
    review = public["report_versions"][0]["review"]
    summary = review["verification_summary"]
    assert tuple(len(summary[key]) for key in ("eligible_ids", "verified_ids", "pending_ids")) == counts
    assert len(review["issues"]) == len(raw["issues"])
    assert public["report_versions"][0]["text"] == fixture["report"]
    assert fixture["legacy_review"]["report_sha256"] == digest(fixture["report"])


def test_h4_actual_history_read_corrects_fake_strict_pass_without_mutating_raw_storage():
    from deep_research.report_versions import keep_report_version, public_versions

    fixture = h4()
    original = deepcopy(fixture)
    state = material_state(fixture)
    owner = {"report_run_id": "synthetic-historical-run", "report_turn_id": state["active_turn_id"],
             "report_attempt_id": "synthetic-historical-stream"}
    raw = {**fixture["legacy_review"], "research_id": state["active_research_id"],
           "run_id": owner["report_run_id"], "turn_id": owner["report_turn_id"]}
    public = public_versions(keep_report_version(state, fixture["report"], raw, owner), state["active_research_id"])
    review = public["report_versions"][0]["review"]
    assert review["status"] == "completed" and len(review["light_issues"]) == 4
    assert "report_review_summary" not in review and "report_review_summary" not in public["report_versions"][0]
    assert "passed" not in review and "revision_advice" not in review
    assert "verification_summary" not in review
    assert fixture == original
