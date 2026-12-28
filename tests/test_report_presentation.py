"""Presentation syntax is a candidate; correctness requires two full-report reviews."""

import pytest

from deep_research.report_presentation import (
    MAX_PRESENTATION_REPORT_CHARS, PRESENTATION_REVIEW_VERSION, author_presentation_candidate,
)


@pytest.mark.parametrize("text", [
    "本文对直接引用的英文原句给出中文释义。",
    "本报告在标注为引文处保留英文原句，并给出中文释义，未直接引用原文的中文判断属于概括。",
    "本报告仅在标注为引文处保留英文原句并在相关比较中给出中文释义，未直接引用原文的中文判断属于概括，不宣称对全部英文引文逐条释义。",
    "本次研究将直接引文与中文概括分开标注。",
    "本报告在首次出现时给出缩写的英文全称。",
    "本文仅把逐字摘录标注为引文，中文总结标为概括。",
    "本报告对所有英文引文逐条给出中文翻译。",
    "本报告用引号标注直接引文。",
    "本文未对全部英文引文逐条翻译。",
    "本报告把原文引句与报告推论分别标注。",
    "本报告在相关比较中说明英文原句的中文含义。",
    "本文的英文原句均以引号标注。",
    "本报告的引文保留原文，释义使用中文。",
    "本报告把缩写与英文全称一并展示。",
    "本报告仅在引用处展示英文原句，相关判断以中文概括呈现。",
    "本文不保证所有英文引文都有中文翻译。",
    "本报告保证全部英文引文均有中文释义。",
    "本次研究承诺对全部英文缩写给出英文全称。",
    "- **引文说明**：本文对原文摘录分别给出中文翻译。",
])
def test_only_author_presentation_actions_are_candidates(text):
    assert author_presentation_candidate(text)


@pytest.mark.parametrize("text", [
    "本报告所有来源均已核验。",
    "本文仅采用真实可靠的官方引文。",
    "本报告保证引文完整准确。",
    "本报告保证全部来源真实。",
    "本文保证报告事实已经完整核验。",
    "本报告的引文均由官方认证。",
    "本文保留真实可靠的英文原句。",
    "本报告仅依据所引权威文档给出中文释义。",
    "本文在已核验来源中保留英文原句。",
    "本报告保留英文原句，甲支持离线。",
    "本文给出中文释义，建议选择甲。",
    "本次研究对原文引句给出中文翻译，外界没有实测。",
    "本报告用引号标注甲更快。",
    "本文保留英文原句，因此产品更可靠。",
    "本报告保证对英文引文给出中文释义，来源完整。",
    "本报告仅在标注为引文处保留英文原句并说明甲比乙便宜。",
    "本文不宣称对全部英文引文逐条释义，只有甲满足要求。",
    "本报告不比较成本与性能。",
    "本文仅依据所引资料作出判断。",
    "本文给出中文释义。[1]",
    "本文给出中文释义，https://docs.example.test/guide 是依据。",
    "# 甲支持离线\n本文给出中文释义。",
    "本文给出中文释义。甲更快。",
    "假设本文给出中文释义。",
    "用户要求本文给出中文释义。",
    "本文给出中文释义",
    "本文给出中文释义，",
    "本文给出中文释义，，引文保留原文。",
])
def test_factual_or_source_guarantees_never_enter_presentation_typing(text):
    assert not author_presentation_candidate(text)


def test_false_full_name_guarantee_is_only_a_candidate():
    # The helper receives no report and cannot establish that this promise is
    # true. Both reviewers must inspect the full report and may reject it.
    assert author_presentation_candidate("本报告保证对所有缩写给出英文全称。")
    assert PRESENTATION_REVIEW_VERSION == 1 and MAX_PRESENTATION_REPORT_CHARS == 48000
