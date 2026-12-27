"""Recognize non-factual comparison limits without treating missing evidence as proof."""

import re

# Only a standalone, closed-form disclaimer can have no external provenance.
_PREFIX = r"(?:(?:[-*+] )?(?:(?:\*\*)?(?:边界|范围|比较范围|研究局限)(?:\*\*)?[：:]\s*)?)"
_DIMENSION = r"(?:性能|成本|费用|运行速度|速度|价格|效率)"
_DIMENSIONS = rf"{_DIMENSION}(?:(?:、|或|和|与){_DIMENSION}){{0,3}}"
_SCOPE = re.compile(rf"{_PREFIX}(?:本报告|本文|本次研究)不对{_DIMENSIONS}作优劣判断[。.]")

# Narrow only statements that already decline a comparison. Never carry a
# claim about the existence of external tests into the replacement.
_CONDITION = (
    r"(?:同一|相同|同等|统一|可比|同)\s*(?:[A-Za-z][A-Za-z _-]{0,48}\s+)?"
    r"(?:仓库|项目|版本|任务集|任务|工作负载|负载|配置|环境|基准|条件|测试集|数据集)"
)
_LIMIT = re.compile(
    rf"(?P<prefix>{_PREFIX})(?:缺少|缺乏|未找到|未见|没有)"
    rf"(?:(?:{_CONDITION})(?:[、和与]{_CONDITION}){{0,5}}(?:下)?的?)?"
    r"(?:对照测试|对比测试|基准测试|实测数据)[，,](?:因此|所以|故)?(?:不能|无法|不足以)"
    r"(?:判断|确定|断定)(?:谁|哪方|哪一方)更(?P<first>快|省钱|省|便宜)"
    r"(?:(?:或|和|、)更(?P<second>快|省钱|省|便宜))?"
    rf"(?:[；;](?:上述选择|以上建议|上述建议|本次选型)(?:只|仅)基于(?:产品)?定位(?:与|和)工作流[，,]"
    rf"不构成{_DIMENSIONS}优劣结论)?[。.]"
)
_MISSING = re.compile(
    r"断言 (\d{1,2}(?:、\d{1,2})*) 缺少网页原文或已受理的用户补答支持。"
    r"请使用可核对的依据改写，或删去无依据的断言并明确仍缺少的信息。"
)


def is_scope_note(text):
    return bool(_SCOPE.fullmatch(text))


def narrow_comparison(text):
    match = _LIMIT.fullmatch(text)
    if not match:
        return None
    dimensions = []
    for metric in (match["first"], match["second"]):
        if metric:
            label = "性能" if metric == "快" else "成本"
            if label not in dimensions:
                dimensions.append(label)
    return match["prefix"] + "本报告不对" + "或".join(dimensions) + "作优劣判断。"


def missing_ids(review):
    """Only recognize diagnostics emitted by the empty-evidence check."""
    issues = review.get("issues", [])
    if len(issues) != 1 or review.get("passed") is not False:
        return []
    match = _MISSING.fullmatch(issues[0])
    return [int(n) for n in match[1].split("、")] if match else []


def scope_edit_id(review, claims):
    """Recover a legacy zero ID only from an exact program diagnostic and matching sentence."""
    ids = missing_ids(review)
    if len(ids) != 1:
        return None
    number = ids[0]
    if (not 1 <= number <= len(claims) or review.get("issue_claim_ids") not in (None, [], [0], [number])
            or not narrow_comparison(claims[number - 1]["text"])):
        return None
    return number


_INLINE_LABEL = re.compile(r"(?:#{1,6}[ \t]+[^\n]+\n+)*(?:\*\*[^*\n]{1,50}[。！？.]\*\*|__[^_\n]{1,50}[。！？.]__)")


def inline_labels(report, claims):
    """Link a bold paragraph lead-in to its same-line text without renumbering claims."""
    links = {}
    cursor = 0
    for row, following in zip(claims, claims[1:]):
        start = report.find(row["text"], cursor)
        if start < 0 or report[cursor:start].strip():
            break
        cursor = start + len(row["text"])
        if (not _INLINE_LABEL.fullmatch(row["text"]) or following["text"].startswith(("**", "__", "#"))
                or report[report.rfind("\n", 0, start) + 1:start].strip()):
            continue
        gap = re.match(r"[ \t]+", report[cursor:cursor + 100])
        if gap and report.startswith(following["text"], cursor + gap.end()):
            links[row["claim_id"]] = following["claim_id"]
    return links
