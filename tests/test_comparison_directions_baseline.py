"""Before-change observations, subsequently retained as explicit regression pairs."""

import json

import pytest

from deep_research.research_plan import build_plan
from deep_research.research_admission import admitted_gap
from tests.comparison_direction_fixtures import LOCATORS, comparison_proposal, material_state, side_call


@pytest.mark.parametrize("wording", [0, 1])
def test_two_public_same_topic_counterexamples(wording):
    from deep_research import research_agent_full as full
    from deep_research.research_budget import validate_coverage
    from deep_research.research_requirements import resolve_constraints
    proposal = comparison_proposal(broad=True, wording=wording)
    state = material_state(broad=True, wording=wording)
    urls = [LOCATORS, LOCATORS[:1], LOCATORS[1:], []]
    admitted = [build_plan(state, side_call(state, urls=value))[0] is not None for value in urls]
    relation = build_plan(state, side_call(state, relation=True))[0] is not None
    generated = side_call(state)
    generated["args"]["research_topic"] += "；仅使用以下已确认来源：" + " ".join(LOCATORS)
    inherited = resolve_constraints([generated["args"]["research_topic"]])["allowed_source_urls"]
    gap = side_call(state)
    gap["args"]["evidence_gap"] = "集成材料不能证明 Claude Code 的原生能力，需要一手资料"
    coverage = validate_coverage(state, [])
    state.update(research_coverage=coverage, supervisor_status="completed")
    terminal = {reason: full.complete_report({**state, "research_stop_reason": reason},
                 "# 合成完整报告\n集成方式有公开材料，原生能力尚待判断。", {}, [], [])["research_status"]
                for reason in ["no_effective_next_step", "tool_decision_unavailable"]}
    observed = {"wording": wording, "directions": len(proposal.directions), "model_reads": 0,
                "url_admission": admitted, "relation_admission": relation,
                "generated_allowlist": inherited, "text_gap_authorized": admitted_gap(state, gap) is not None,
                "terminal_by_stop": terminal, "real_external_requests": 0}
    print("BASELINE " + json.dumps(observed, ensure_ascii=False))
    assert len(proposal.directions) == 1
    assert admitted == [False, False, False, True]
    assert not relation and inherited == LOCATORS
    assert admitted_gap(state, gap) is None
    # The before-change observation is retained in acceptance-record.md.
    # Current active lightweight settlement must no longer depend on this label.
    assert terminal == {"no_effective_next_step": "succeeded", "tool_decision_unavailable": "succeeded"}
