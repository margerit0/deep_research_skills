"""Offline scoping decisions and public tool responses only."""

import asyncio
import json
from unittest.mock import AsyncMock, Mock

import httpx
from langchain_core.messages import HumanMessage
import pytest

from deep_research import scoping_service as service, scoping_reads as reads
from deep_research.scoping_contract import Edit, Start

START = Start(action="start", version=1)


def seed_comparison(monkeypatch, raw):
    """One existing decision with public synthetic pre-research material."""
    from tests.comparison_direction_fixtures import LOCATORS, NAMES
    from deep_research.scoping_contract import Source
    original_init = reads.Reads.__init__
    def init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        for identity, url in zip(NAMES, LOCATORS):
            sid = "source-" + identity
            self.sources[sid] = Source(id=sid, title=NAMES[identity], url=url, via="search")
            self.material[sid] = NAMES[identity] + " 合成开发工具资料"
    monkeypatch.setattr(reads.Reads, "__init__", init)
    seen = []
    def decide(schema, prompt):
        seen.append(prompt)
        return schema.model_validate(raw)
    monkeypatch.setattr(service, "decide", decide)
    search = AsyncMock(side_effect=AssertionError("No extra scoping search or planner"))
    monkeypatch.setattr(reads, "search_once", search)
    return seen, search


def test_l9_c21_open_comparison_recommends_in_one_existing_decision(monkeypatch):
    from tests.comparison_direction_fixtures import ORIGINAL, comparison_input
    raw = comparison_input(origin=True)
    seen, search = seed_comparison(monkeypatch, raw)
    state = {"active_research_id": "r", "active_turn_id": "p", "messages": [HumanMessage(content=ORIGINAL)],
             "effective_config": {"report_policy_version": 2}}
    result = asyncio.run(service.generate(state, START, Mock()))
    assert result.status == "ready" and result._question_map["version"] == 2
    assert len(seen) == 1 and not search.called
    assert len(result.directions) == 6 and sum(d.checked for d in result.directions) == 5
    assert {q["origin"] for q in result._question_map["questions"]} == {"recommended", "optional"}
    assert all(q["user_requirement"] == ORIGINAL for q in result._question_map["questions"])
    assert "开放比较" in seen[0] and "核心建议" in seen[0]


def test_l14_explicit_edits_survive_renaming_reorder_and_new_defaults(monkeypatch):
    from tests.comparison_direction_fixtures import ORIGINAL, comparison_input, comparison_proposal
    previous = comparison_proposal(origin=True)
    selected = [d.id for i, d in enumerate(previous.directions) if i != 3]
    raw = comparison_input(origin=True)
    raw["questions"].reverse()
    raw["questions"][-1]["checked"] = False
    for q in raw["questions"]:
        q["title"] = "问题：" + q["title"]
    seen, search = seed_comparison(monkeypatch, raw)
    op = Edit(version=1, action="revise", base_turn_id=previous.proposal_turn_id,
              selection={"objects": {o.slot: o.selected for o in previous.objects},
                         "direction_ids": selected, "custom_directions": []})
    result = asyncio.run(service.generate({"active_research_id": previous.research_id, "active_turn_id": "revised",
        "scoping": previous.model_dump(), "scoping_question_map": previous._question_map,
        "messages": [HumanMessage(content=ORIGINAL)], "effective_config": {"report_policy_version": 2}}, op, Mock()))
    assert result.status == "ready" and set(result.draft.direction_ids) == set(selected)
    assert {d.id for d in result.directions if d.checked} == set(selected)
    assert len(seen) == 1 and not search.called


@pytest.mark.parametrize("kind", ["narrow", "explicit-many", "single", "backup"])
def test_l10_l11_direction_content_follows_request_not_product_template(monkeypatch, kind):
    from tests.comparison_direction_fixtures import comparison_input
    raw = comparison_input(origin=True)
    raw["objects"] = []
    cases = {
        "narrow": ("只比较两者在 Windows 上的安装方式，不讨论价格。禁止联网。", ["Windows 上的安装方式"], ["价格"]),
        "explicit-many": ("分别比较定位、并行方式，另外只查甲的权限控制。禁止联网。", ["定位", "并行方式", "甲的权限控制"], []),
        "single": ("核对这一方案的首次发布日期。禁止联网。", ["首次发布日期"], []),
        "backup": ("比较小团队的两套备份方案。禁止联网。", ["恢复所需时间如何比较？", "异地保存有什么限制？", "日常维护需要哪些投入？", "故障演练是否值得单独核对？"], []),
    }
    original, questions, excluded = cases[kind]
    raw["questions"] = [{"id": f"m-{i}", "text": text, "title": text, "requirement_index": 0,
                          "user_requirement": original if kind == "backup" else text, "object_ids": [],
                          "origin": "optional" if kind == "backup" and i == 3 else "recommended" if kind == "backup" else "explicit",
                          "checked": not (kind == "backup" and i == 3), "conditions": []}
                         for i, text in enumerate(questions)]
    raw["excluded"] = excluded
    seen, search = seed_comparison(monkeypatch, raw)
    result = asyncio.run(service.generate({"active_research_id": "r", "active_turn_id": "p",
        "messages": [HumanMessage(content=original)], "effective_config": {"report_policy_version": 2}}, START, Mock()))
    assert result.status == "ready" and [q["text"] for q in result._question_map["questions"]] == questions
    assert result.excluded == excluded and len(seen) == 1 and not search.called


@pytest.mark.parametrize("problem", ["broad", "duplicate", "provenance", "object", "condition"])
def test_l12_unreliable_recommendation_does_not_invent_authority_or_calls(monkeypatch, problem):
    from tests.comparison_direction_fixtures import ORIGINAL, comparison_input
    raw = comparison_input(origin=True, broad=problem == "broad")
    if problem == "duplicate":
        raw["questions"][1]["text"] = raw["questions"][0]["text"]
    elif problem == "provenance":
        raw["questions"][0]["user_requirement"] = "用户从未说过的原话"
    elif problem == "object":
        raw["questions"][0]["object_ids"] = ["unselected"]
    elif problem == "condition":
        raw["questions"][0]["conditions"] = [{"text": "必须在某个未表达的系统上运行", "object_ids": []}]
    seen, search = seed_comparison(monkeypatch, raw)
    result = asyncio.run(service.generate({"active_research_id": "r", "active_turn_id": "p",
        "messages": [HumanMessage(content=ORIGINAL)], "effective_config": {"report_policy_version": 2}}, START, Mock()))
    assert len(seen) == 1 and not search.called
    assert result.status == ("ready" if problem == "broad" else "needs_input")
    if problem == "broad":
        assert len(result.directions) == 1 and "尚未细分" in result.notice


@pytest.mark.parametrize("language", ["zh", "en", "narrow"])
def test_l12_total_question_among_suggestions_is_visible_without_rewriting_model_output(monkeypatch, language):
    from tests.comparison_direction_fixtures import ORIGINAL, comparison_input
    raw = comparison_input(origin=True)
    original = ORIGINAL if language == "zh" else "Compare Claude Code and Orca"
    total = "Claude Code 与 Orca 的核心区别是什么？" if language == "zh" else "What are the core differences between Claude Code and Orca?"
    if language == "narrow":
        original = "只比较 Claude Code 和 Orca 在 Windows 上的安装方式。"
        raw["questions"] = raw["questions"][:1]
        raw["questions"][0].update(text=original, title="Windows 安装方式", origin="explicit")
    else:
        raw["questions"].insert(0, {**raw["questions"][0], "id": "total", "title": "核心区别",
                                    "text": total, "origin": "explicit"})
        raw["notice"] = "对象已核对，可确认。"
    for row in raw["questions"]:
        row["user_requirement"] = original
    seen, search = seed_comparison(monkeypatch, raw)
    result = asyncio.run(service.generate({"active_research_id": "r", "active_turn_id": "p",
        "messages": [HumanMessage(content=original)], "effective_config": {"report_policy_version": 2}}, START, Mock()))
    assert result.status == "ready" and len(seen) == 1 and not search.called
    assert [row["text"] for row in result._question_map["model_questions"]] == [row["text"] for row in raw["questions"]]
    assert result._question_map["model_questions"][0]["origin"] == "explicit"
    assert len(result.directions) == len(raw["questions"])
    if language == "narrow":
        assert result.notice is None and len(result.directions) == 1
    else:
        assert "尚未细分的总题" in result.notice


@pytest.mark.parametrize("layout", ["one-group", "three-groups", "reordered"])
def test_l5_c18_question_extraction_reuses_one_existing_scoping_decision(monkeypatch, layout):
    from tests.question_plan_fixtures import question_input
    original = "分析运行状态、接口兼容性和适用限制。禁止联网。"
    raw = question_input(layout)
    raw["objects"] = []
    for question in raw["questions"]:
        question["object_ids"] = []
    seen = []
    def decide(schema, prompt):
        seen.append(prompt)
        return schema.model_validate(raw)
    search = AsyncMock(side_effect=AssertionError("group changes must not send a search"))
    monkeypatch.setattr(service, "decide", decide)
    monkeypatch.setattr(reads, "search_once", search)
    state = {"active_research_id": "r-question", "active_turn_id": "proposal",
             "messages": [HumanMessage(content=original)], "effective_config": {"report_policy_version": 2}}
    result = asyncio.run(service.generate(state, START, Mock()))
    assert result.status == "ready" and len(seen) == 1 and search.await_count == 0
    assert {row["text"] for row in result._question_map["questions"]} == {"运行状态", "接口兼容性", "适用限制"}
    assert "原始需求" in seen[0] and "独立问题" in seen[0]
STATE = dict(
    active_research_id="r",
    active_turn_id="t",
    messages=[HumanMessage(content="对比 Claude Code 和 Orca")],
)
LOOKUP = dict(
    action="lookup",
    queries=["Orca coding"],
    read_ids=[],
    objects=[],
    directions=[],
    excluded=[],
    notice=None,
)
READY = dict(
    action="ready",
    queries=[],
    read_ids=[],
    objects=[
        dict(
            slot="right",
            name="Orca",
            status="recommended",
            selected="a",
            candidates=[
                dict(id="a", name="Orca", description="编程工具", source_ids=["s1"]),
                dict(id="b", name="Orca Systems", description="另一项目", source_ids=["s2"]),
            ],
        )
    ],
    directions=[dict(id="d", title="架构", checked=True)],
    excluded=[],
    notice=None,
)
HITS = [
    dict(title=name, content=name + " 文档", url=f"https://example.org/{i}")
    for i, name in enumerate(["Orca", "Orca Systems"])
]


def simulate(monkeypatch, decisions, state=STATE, op=START, hits=HITS):
    search = AsyncMock(return_value=hits)
    monkeypatch.setattr(reads, "search_once", search)
    queue = iter(decisions)
    monkeypatch.setattr(service, "decide", lambda schema, prompt: schema.model_validate(next(queue)))
    result = asyncio.run(service.generate(state, op, Mock()))
    return result, search


def test_lookup_revision_failure_and_no_formal_sources(monkeypatch):
    result, search = simulate(monkeypatch, [LOOKUP, READY])
    assert search.await_count == 1 and result.status == "ready"
    assert result.sources[0].via == "search" and "content" not in result.sources[0].model_dump()
    state = {
        **STATE,
        "scoping": result.model_dump(),
        "active_turn_id": "t2",
        "messages": [*STATE["messages"], HumanMessage(content="只关注架构")],
    }
    op = Edit(
        version=1,
        action="revise",
        base_turn_id="t",
        selection=dict(objects={"right": "a"}, direction_ids=["d"], custom_directions=["工具调度"]),
    )
    failed, search = simulate(monkeypatch, [], state, op)
    assert failed.status == "needs_input" and failed.draft == op.selection
    assert failed.objects == result.objects and failed.proposal_turn_id == "t2"
    assert search.await_count == 0
    retry = op.model_copy(update={"base_turn_id": "t2"})
    done, search = simulate(monkeypatch, [READY], {**state, "scoping": failed.model_dump()}, retry)
    assert done.status == "ready" and done.draft.custom_directions == ["工具调度"]


def test_confirmed_scope_rebuilds_conflicting_brief_and_distinguishes_pages():
    """L1/L2: the final executable brief cannot retain excluded instructions."""
    from tests.evidence_control_fixtures import baseline, confirmed_state
    state = confirmed_state()
    fixture = baseline()
    state["messages"] = [HumanMessage(content=state["user_requirements"])]
    effective, fixed, constraints = service.confirmed_requirements(state)
    brief = service.fixed_brief(fixture["model_brief"], fixed, constraints["accepted_scope"])
    assert "独立深入研究 Beta Terminal" not in brief["research_brief"]
    assert "Beta Desktop" in brief["research_brief"]
    assert "核对受支持代理的聊天界面限制" in effective
    assert constraints["accepted_scope"]["required_pages"] == [fixture["pages"][1]["url"]]
    assert fixture["pages"][0]["url"] in constraints["accepted_scope"]["locator_pages"]
    assert fixture["pages"][0]["url"] not in constraints["accepted_scope"]["required_pages"]
    assert brief["supervisor_messages"][0].content == brief["research_brief"]


def test_no_lookup_and_no_candidates(monkeypatch):
    ready = {**READY, "objects": []}
    result, search = simulate(
        monkeypatch, [ready], {**STATE, "messages": [HumanMessage(content="禁止联网，分析抽象概念")]}
    )
    assert result.status == "ready" and not search.called
    incomplete = {**ready, "action": "needs_input", "notice": "请补充链接"}
    result, search = simulate(
        monkeypatch, [LOOKUP, {**LOOKUP, "queries": ["Orca project"]}, incomplete], hits=[]
    )
    assert result.status == "needs_input" and search.await_count == 2 and not result.sources


@pytest.mark.parametrize("resolved", [True, False])
def test_comparison_replans_isolated_names_and_keeps_verified_object(monkeypatch, resolved):
    from tests.test_structured_output_stream import model_for, stream

    left = dict(
        slot="left", name="Claude Code", status="identified", selected="cc",
        candidates=[dict(id="cc", name="Claude Code", description="编程工具", source_ids=["s1"])],
    )
    missing = dict(slot="right", name="Orca", status="missing", selected=None, candidates=[])
    incomplete = {**LOOKUP, "action": "needs_input", "queries": [], "notice": "请提供 Orca 的全名或链接"}
    right = dict(
        slot="right", name="Orca", status="identified", selected="editor",
        candidates=[dict(id="editor", name="Orca Editor", description="编辑器", source_ids=["s3"])],
    )
    replies = iter([
        {**LOOKUP, "queries": ["Claude Code", "Orca"]},
        {**incomplete, "notice": "PRIVATE"},
        {**LOOKUP, "queries": ["Orca coding agent", "Orca Claude Code"], "objects": [left]},
        {**READY, "objects": [left, right]} if resolved else {**incomplete, "objects": [missing]},
    ])
    prompts = []

    def handle(request):
        prompts.append(json.loads(request.content)["messages"][0]["content"])
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, text=stream(json.dumps(next(replies)))
        )

    model = model_for(handle)
    search = AsyncMock(side_effect=[
        [dict(title="Claude Code", content="编程工具", url="https://example.org/code")],
        [dict(title="Orca", content="虎鲸百科", url="https://example.org/whale")],
        [dict(title="Orca Editor", content="编辑器", url="https://example.org/editor")] if resolved else [],
        [],
    ])
    monkeypatch.setattr(reads, "search_once", search)
    monkeypatch.setattr(service, "decide", lambda schema, prompt: service.invoke_with_validated_output(model, schema, prompt))
    result = asyncio.run(service.generate(STATE, START, Mock()))
    assert [call.args[0] for call in search.await_args_list] == [
        "Claude Code", "Orca", "Orca coding agent", "Orca Claude Code",
    ]
    assert len(prompts) == 4
    assert "结合另一对象或领域" in prompts[2] and "虎鲸百科" in prompts[2] and "PRIVATE" not in prompts[2]
    assert "已核对对象" in prompts[3] and "编程工具" in prompts[3]
    assert result.status == ("ready" if resolved else "needs_input")
    assert {o.slot: o.selected for o in result.objects} == {"left": "cc", "right": "editor" if resolved else None}
    assert {s.id for s in result.sources} == ({"s1", "s3"} if resolved else {"s1"})
    if not resolved:
        assert result.notice == incomplete["notice"]


def test_comparison_scope_guard_respects_search_limits_and_context(monkeypatch):
    from pydantic import ValidationError

    ask = {**LOOKUP, "action": "needs_input", "queries": [], "notice": "请补充名称"}
    question = service.comparison_question(["Compare Atlas vs Mercury"])
    budget = reads.Reads({}, Mock())
    budget.queries.update(["atlas", "mercury"])
    with pytest.raises(ValidationError, match="Comparison needs context"):
        service.checked_schema(budget, False, None, START, question=question).model_validate(ask)
    for attr, value in (("remaining", 0), ("limited", True), ("queries", {"mercury editor"}),
                        ("queries", {"a", "t", "l", "s"})):
        with monkeypatch.context() as patch:
            patch.setattr(budget, attr, value)
            assert not service.needs_context_search(question, budget, False)
    assert not service.needs_context_search(question, budget, True)
    assert not service.needs_context_search("", budget, False)
    restricted = reads.Reads({"allowed_source_urls": [HITS[0]["url"]]}, Mock())
    assert not service.needs_context_search(question, restricted, False)
    offline = {**STATE, "messages": [HumanMessage(content="不要联网，对比 Atlas 和 Mercury")]}
    result, search = simulate(monkeypatch, [ask], offline)
    assert "遵照要求未联网" in result.notice and not search.called
    result, search = simulate(monkeypatch, [LOOKUP, READY])
    assert result.status == "ready" and search.await_count == 1


def test_lookup_cannot_preserve_unverified_candidates(monkeypatch):
    result, search = simulate(monkeypatch, [{**LOOKUP, "objects": READY["objects"]}])
    assert result.status == "needs_input" and not result.objects and not search.called


def test_failed_final_decision_keeps_only_verified_lookup_objects(monkeypatch):
    follow_up = {**LOOKUP, "queries": ["Orca editor"], "objects": READY["objects"]}
    result, search = simulate(monkeypatch, [LOOKUP, follow_up])
    assert search.await_count == 2 and result.status == "needs_input"
    assert "失败" in result.notice and result.objects[0].selected == "a"
    assert [s.id for s in result.sources] == ["s1", "s2"]


def test_comparison_cannot_skip_an_object_after_separate_searches():
    from pydantic import ValidationError

    budget = reads.Reads({}, Mock())
    budget.queries.update(["claude code", "orca", "orca editor"])
    for hit in HITS:
        budget.add(hit, "search")
    schema = service.checked_schema(budget, True, None, START, question="比较 claude code 和 orca")
    for action in ("needs_input", "ready"):
        with pytest.raises(ValidationError, match="Missing comparison objects"):
            schema.model_validate({**READY, "action": action})


@pytest.mark.parametrize(
    "decision", [READY, {**LOOKUP, "queries": ["sk-private"]}, {**LOOKUP, "read_ids": ["unknown"]}]
)
def test_untrusted_tools_or_fabricated_sources(monkeypatch, decision):
    result, search = simulate(monkeypatch, [decision])
    assert result.status == "needs_input" and not search.called


def test_attempts_deadline_and_late_results(monkeypatch):
    now = [0]
    budget = reads.Reads({}, Mock(), lambda: now[0])

    async def consume(left):
        assert left() == 300
        now[0] += 298
        return True

    assert asyncio.run(budget.perform(consume))
    now[0] += 500

    async def late(left):
        assert left() == 2
        now[0] += 3
        return "late"

    assert asyncio.run(budget.perform(late)) is None and budget.remaining == 0
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    for errors, count in [
        ([TimeoutError()] * 5 + ["ok"], 6),
        ([TimeoutError()] * 6, 6),
        ([ValueError()], 1),
    ]:
        read = AsyncMock(side_effect=errors)
        result = asyncio.run(reads.Reads({}, Mock()).perform(read))
        assert read.await_count == count
        assert result == ("ok" if errors[-1] == "ok" else None)


def test_cutoff_cancels_pending_io():
    budget = reads.Reads({}, Mock())
    budget.remaining = 0.02
    cancelled = []

    async def hang(left):
        try:
            await asyncio.sleep(10)
        finally:
            cancelled.append(True)

    assert asyncio.run(budget.perform(hang)) is None and cancelled == [True]


def test_scope_and_material_limits():
    budget = reads.Reads({"allowed_source_urls": [HITS[0]["url"]]}, Mock())
    with pytest.raises(ValueError):
        budget.add(HITS[1], "search")
    budget = reads.Reads({}, Mock())
    for n in range(8):
        budget.add(dict(title="heading", url=f"https://example.org/{n}", content="x" * 8000), "search")
    assert sum(len(row["content"]) for row in budget.evidence()) == 16000
    assert all(row["content"] for row in budget.evidence())


@pytest.mark.parametrize("redirect", [True, False])
def test_only_read_pinned_permitted_pages(monkeypatch, redirect):
    allowed = "https://example.org/page"
    hits = []
    now = [0]

    def handle(request):
        hits.append(request.url.path)
        assert request.headers["host"] == "example.org"
        assert request.extensions["timeout"]["read"] <= 3
        now[0] += 1
        if redirect:
            return httpx.Response(302, headers={"location": "https://elsewhere.org/"})
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text="<title>Orca</title><script>SECRET</script><p>Orca</p>",
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    monkeypatch.setattr(reads.httpx, "AsyncClient", lambda **kwargs: client)
    monkeypatch.setattr(
        reads, "pinned", AsyncMock(return_value=(httpx.URL("https://8.8.8.8/page"), httpx.URL(allowed)))
    )
    search = AsyncMock()
    monkeypatch.setattr(reads, "search_once", search)
    budget = reads.Reads({"allowed_source_urls": [allowed]}, Mock(), lambda: now[0])
    budget.remaining = 3
    key = budget.add(dict(url=allowed, title="Orca", content=allowed), "user")
    asyncio.run(budget.collect(["Orca"], [key]))
    assert hits == ["/page"] and not search.called and budget.remaining == 2
    assert budget.sources[key].via == ("user" if redirect else "read")
    assert "SECRET" not in str(budget.evidence())


def test_model_correction_preserves_validated_tool_work(monkeypatch):
    from tests.test_structured_output_stream import model_for, stream

    sent = []
    fake = {
        **READY,
        "objects": [
            {
                **READY["objects"][0],
                "candidates": [
                    dict(id="a", name="Orca", description="untrusted", source_ids=["nonexistent"])
                ],
            }
        ],
    }
    replies = iter([LOOKUP, fake, READY])

    def handle(request):
        sent.append(request.content)
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, text=stream(json.dumps(next(replies)))
        )

    model = model_for(handle)
    search = AsyncMock(return_value=HITS)
    monkeypatch.setattr(reads, "search_once", search)
    monkeypatch.setattr(
        service,
        "decide",
        lambda schema, prompt: service.invoke_with_validated_output(model, schema, prompt),
    )
    result = asyncio.run(service.generate(STATE, START, Mock()))
    assert result.status == "ready" and search.await_count == 1 and len(sent) == 3
    assert b"untrusted" not in sent[-1] and b"nonexistent" not in sent[-1]
    feedback = json.loads(sent[-1])["messages"][0]["content"]
    assert "objects.candidates.source_ids：只引用当前材料中列出的来源 ID" in feedback


@pytest.mark.parametrize("recovers", [True, False])
def test_long_candidate_feedback_drives_correction_without_repeating_search(monkeypatch, recovers):
    from tests.test_structured_output_stream import model_for, stream

    long_candidate = {**READY["objects"][0]["candidates"][1], "description": "PRIVATE" * 100}
    invalid = {
        **READY,
        "objects": [{**READY["objects"][0], "candidates": [READY["objects"][0]["candidates"][0], long_candidate]}],
    }
    sent = []

    def handle(request):
        prompt = json.loads(request.content)["messages"][0]["content"]
        sent.append(prompt)
        if len(sent) == 1:
            reply = LOOKUP
        elif len(sent) == 2:
            reply = invalid
        else:
            assert "objects.0.candidates.1.description：文本不得超过 500 字符" in prompt
            assert "[string_too_long]" in prompt and "压缩概括" in prompt
            assert "对比 Claude Code 和 Orca" in prompt and "Orca Systems 文档" in prompt
            assert "PRIVATE" not in prompt
            reply = READY if recovers else invalid
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=stream(json.dumps(reply)))

    model = model_for(handle)
    search = AsyncMock(return_value=HITS)
    monkeypatch.setattr(reads, "search_once", search)
    monkeypatch.setattr(service, "decide", lambda schema, prompt: service.invoke_with_validated_output(model, schema, prompt))
    result = asyncio.run(service.generate(STATE, START, Mock()))
    assert result.status == ("ready" if recovers else "needs_input")
    assert search.await_count == 1 and len(sent) == (3 if recovers else 4)


@pytest.mark.parametrize("invalid,expected", [
    ({**LOOKUP, "action": "PRIVATE"}, 'action：取值必须为以下之一：["lookup", "ready", "needs_input"]'),
    ({**LOOKUP, "queries": ["a"] * 5}, "queries：数组最多包含 4 项"),
    ({**READY, "objects": [], "directions": [READY["directions"][0], READY["directions"][0]]}, "各自不得重复"),
    (LOOKUP, "action：lookup 必须包含新查询或正文请求；必须收束时改为 ready 或 needs_input"),
    ({**READY, "objects": [], "queries": ["PRIVATE"]}, "queries/read_ids：ready 和 needs_input"),
    ({**READY, "objects": [], "directions": []}, "directions：ready 必须提供至少一个具体研究方向"),
])
def test_scoping_error_feedback_corrects_invalid_decisions(invalid, expected):
    from tests.test_structured_output_stream import model_for, stream

    schema = service.checked_schema(reads.Reads({}, Mock()), True, None, START)
    sent = []

    def handle(request):
        prompt = json.loads(request.content)["messages"][0]["content"]
        sent.append(prompt)
        if len(sent) == 2:
            assert expected in prompt and "PRIVATE" not in prompt
        reply = invalid if len(sent) == 1 else {**READY, "objects": []}
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=stream(json.dumps(reply)))

    result = service.invoke_with_validated_output(model_for(handle), schema, "生成提案")
    assert result.action == "ready" and len(sent) == 2


def test_unknown_selected_candidate_gets_business_correction():
    from pydantic import ValidationError
    from deep_research.structured_output_fallback import _correction_feedback

    material = reads.Reads({}, Mock())
    for hit in HITS:
        material.add(hit, "search")
    schema = service.checked_schema(material, False, None, START)
    invalid = {**READY, "objects": [{**READY["objects"][0], "selected": "PRIVATE"}]}
    with pytest.raises(ValidationError) as caught:
        schema.model_validate(invalid)
    feedback = _correction_feedback(schema, caught.value)
    assert "objects.selected：selected 必须是该对象 candidates 中存在的候选 ID" in feedback
    assert "PRIVATE" not in feedback


def test_backoff_is_charged_and_cut_off(monkeypatch):
    budget = reads.Reads({}, Mock())
    budget.remaining = 0.03
    operation = AsyncMock(side_effect=TimeoutError())
    assert asyncio.run(budget.perform(operation)) is None
    assert budget.remaining == 0 and operation.await_count == 1


def test_failed_switch_retries_with_new_choice(monkeypatch):
    p, _ = simulate(monkeypatch, [LOOKUP, READY])
    op = Edit(
        version=1,
        action="switch",
        base_turn_id="t",
        selection=dict(objects={"right": "b"}, direction_ids=["d"], custom_directions=[]),
    )
    result, _ = simulate(
        monkeypatch, [], {**STATE, "active_turn_id": "t2", "scoping": p.model_dump()}, op
    )
    assert result.status == "needs_input" and result.objects[0].selected == "b"
    result.check(Edit(version=1, action="revise", base_turn_id="t2", selection=result.draft))


def test_method_failure_blocks_all_network_and_model_calls(monkeypatch):
    load = Mock(side_effect=ValueError("not allowed"))
    monkeypatch.setattr(service, "load_methods", load)
    state = {**STATE, "messages": [HumanMessage(content="加载 missing-skill")]}
    result, search = simulate(monkeypatch, [LOOKUP], state)
    assert load.call_args.args[0]["required_skills"] == ["missing-skill"]
    assert not search.called and "Skill" in result.notice
    assert result.status == "needs_input"


def test_search_error_payload_does_not_become_a_source(monkeypatch):
    result, search = simulate(
        monkeypatch,
        [LOOKUP, READY],
        hits=[{**HITS[0], "content": "403 Forbidden"}, {**HITS[1], "error": "invalid"}],
    )
    assert result.status == "needs_input" and not result.sources
    assert search.await_count == 1
