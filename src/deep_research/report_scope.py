"""Recognize non-factual comparison limits without treating missing evidence as proof."""

import re

SCOPE_REVIEW_VERSION = 1

# Only a standalone, closed-form disclaimer can have no external provenance.
_PREFIX = r"(?:(?:[-*+] )?(?:(?:\*\*)?(?:边界|范围|比较范围|研究局限)(?:\*\*)?[：:]\s*)?)"
_DIMENSION = r"(?:性能|成本|费用|运行速度|速度|价格|效率)"
_DIMENSIONS = rf"{_DIMENSION}(?:(?:、|或|和|与){_DIMENSION}){{0,3}}"
_SCOPE = re.compile(rf"{_PREFIX}(?:本报告|本文|本次研究)不对{_DIMENSIONS}作优劣判断[。.]")

# Accept a closed list of noun phrases, not arbitrary text between “比较”
# and “的差异”. A predicate, a number in a result, or a recommendation in
# that slot is still content for the evidence reader.
_AXIS_WORD = (
    r"(?:产品定位|定位|设计目标|架构|并行工作流|工作流|并行|功能|能力|特性|技术细节|"
    r"生态|扩展(?:性|方式)?|集成|使用方式|适用场景|使用场景|场景|限制|局限|"
    r"条件|前提|适用条件|可用性|成本|许可(?:证)?|价格|性能|效率|费用|速度)"
)
# A scope can name a compound topic such as 生态扩展 or 工作流限制.
# Keep every component in the closed noun vocabulary and bound its length;
# predicates, findings, recommendations and arbitrary phrases remain claims.
_AXIS = rf"(?:{_AXIS_WORD}){{1,3}}"
_AXES = rf"{_AXIS}(?:(?:、|和|与|或|及){_AXIS}){{0,11}}"
_NAME_WORD = (
    r"(?!(?i:is|are|has|have|can|cannot|must|wins?|beats?|better|faster|supports?|outperforms?)\b)"
    r"[A-Z][A-Za-z0-9._+-]{0,40}"
)
_SUBJECT = rf"(?:{_NAME_WORD}(?: {_NAME_WORD}){{0,2}}|[甲乙丙丁](?:产品|方案|系统|平台|工具)?)"
_TOPIC_HEADING = re.compile(
    rf"#{{1,6}}[ \t]+(?:\d+(?:\.\d+)*[.、]?[ \t]+)?(?:"
    rf"{_AXES}|(?:工具|产品|系统|方案)?(?:对比|比较)|"
    rf"(?:研究|报告|比较)?范围(?:与结论概览)?|"
    rf"{_SUBJECT}\s*(?:与|和|及)\s*{_SUBJECT}\s*的(?:区别|差异|比较|对比)"
    rf"(?:[：:][ \t]*{_AXES})?)"
)
_COMPARISON = re.compile(
    rf"{_PREFIX}(?:本报告|本文|本次研究)(?:只|仅|仅限于|不)?(?:比较|对比|讨论|考察)"
    rf"(?:\s*{_SUBJECT}\s*(?:与|和|及)\s*{_SUBJECT}\s*(?:在|的))?"
    rf"{_AXES}(?:[二两三四五六七八九十\d]个(?:维度|方面))?(?:的差异|的区别)?"
    rf"(?:[；，;,]不(?:比较|讨论|涉及){_AXES})?"
    rf"(?:[；，;,]也?不对{_DIMENSIONS}作优劣判断)?[。.]"
)

# Open-ended topics are only candidates for the two independent reviewers.
# Character/phrase limits cannot establish that an unfamiliar Chinese phrase
# is a noun or that a report contains no factual premise.
_OPEN_TOPICS = r"[\u3400-\u9fffA-Za-z 、和与或及]{1,240}"
_WORKLOAD = r"(?:同一|相同|同等|统一|可比|同)(?:工作负载|负载)"
_AUTHOR_CANDIDATE = re.compile(
    rf"{_PREFIX}(?:本报告|本文|本次研究)(?:只|仅|仅限于|不)(?:比较|对比|讨论|考察)"
    rf"(?P<topics>{_OPEN_TOPICS})"
    rf"(?:[；，;,]不(?:比较|讨论|涉及)(?P<excluded>{_OPEN_TOPICS}))?"
    rf"(?:[；，;,]也?不对{_DIMENSIONS}作优劣判断)?"
    rf"(?:[；，;,]也?不(?:做|作|进行|给出)(?:无{_WORKLOAD}实测的)?(?:排名|排序))?[。.]"
)
_TOPIC_PREDICATE = re.compile(
    r"已经|未曾|默认|无需|无须|必须|需要|应当|建议|推荐|选择|支持|提供|允许|禁止|"
    r"能够|可以|不会|不能|没有|存在|不存在|限制为|适用于|优于|领先|胜过|快于|便宜|"
    r"增长|提高|降低|节省|超过|超越|多于|少于|比.+[多快慢好强省高低]|更[快慢好强省高低]|"
    r"因为|因此|所以|如果|假设|可能|若|任意|自定义|词组|等等|[的是了]|"
    r"\b(?:is|are|has|have|can|cannot|must|requires?|supports?|wins?|beats?|better|faster|"
    r"outperforms?|if|unless|because|should)\b",
    re.I,
)

# These are author predicates about the report's reasoning boundary. Material
# syntax admits a candidate, never proof of a source's authority or contents.
_MATERIAL_BINDING = r"(?:所引(?:用)?(?:的)?|已引用(?:的)?)"
_MATERIAL_WORDS = r"[\u3400-\u9fffA-Za-z 、和与或及]{1,160}"
_BOUNDARY_EXCLUSION = (
    r"(?:[，,；;](?:未引用|未列出|未涉及|未讨论|未覆盖)的(?:维度|方面|内容|部分)"
    r"(?:不纳入(?:结论|判断)|不据此(?:推断|判断)|不作(?:推断|判断)))?"
)
_AUTHOR_EVIDENCE_BOUNDARY = re.compile(
    rf"{_PREFIX}(?:本报告|本文|本次研究)(?:"
    rf"(?:只|仅)(?:依据|基于|根据)(?P<basis>{_MATERIAL_BINDING}{_MATERIAL_WORDS})"
    rf"(?:作出判断|给出判断|形成结论|得出结论)|"
    rf"的(?:结论|判断)(?:范围|边界)(?:只|仅)?以"
    rf"(?P<boundary>{_MATERIAL_BINDING}{_MATERIAL_WORDS})为限)"
    rf"{_BOUNDARY_EXCLUSION}[。.]"
)
_MATERIAL_NOUN = re.compile(
    r"[\u3400-\u9fffA-Za-z ]{0,34}(?:条文|条款|文档|资料|材料|原文|证据|摘录|记录|数据|论文|页面|章节|档案)"
)
_MATERIAL_ASSERTION = re.compile(
    r"权威|可靠|完整(?!性)|真实|准确|确凿|唯一|只有|全部|所有|完全|绝对|充分|"
    r"认证|验证|证实|证明|表明|显示|揭示|保证|无误|均|都"
)


def _author_evidence_boundary(text):
    match = _AUTHOR_EVIDENCE_BOUNDARY.fullmatch(text)
    if not match:
        return False
    materials = re.sub(rf"^{_MATERIAL_BINDING}", "", match["basis"] or match["boundary"])
    parts = re.split(r"[、和与或及]", materials.strip())
    return (1 <= len(parts) <= 6
            and all(_MATERIAL_NOUN.fullmatch(part.strip()) for part in parts)
            and not _TOPIC_PREDICATE.search(materials)
            and not _MATERIAL_ASSERTION.search(materials))


def author_scope_candidate(text):
    """Admit bounded author topic or reasoning syntax for review, never as proof."""
    match = _AUTHOR_CANDIDATE.fullmatch(text)
    if not match:
        return _author_evidence_boundary(text)
    for topics in (match["topics"], match["excluded"]):
        if topics is None:
            continue
        parts = re.split(r"[、和与或及]", topics.strip())
        if (not 1 <= len(parts) <= 12 or any(not part.strip() or len(part.strip()) > 40 for part in parts)
                or _TOPIC_PREDICATE.search(topics)):
            return False
    return True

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
    r"断言 (\d{1,3}(?:、\d{1,3})*) 缺少网页原文或已受理的用户补答支持。"
    r"(?:请使用可核对的依据改写，或删去无依据的断言并明确仍缺少的信息。)?"
)


def is_scope_note(text):
    """Recognize standalone declarations of this report's own boundaries."""
    # Structural parsing can carry a topic heading into the semantic text.
    # Strip only closed topic labels; a factual or hypothetical heading still
    # requires evidence even when its following sentence is a disclaimer.
    for _ in range(6):
        if not text.startswith("#"):
            break
        heading, newline, remainder = text.partition("\n")
        if not newline or not _TOPIC_HEADING.fullmatch(heading.rstrip("\r")):
            return False
        text = remainder.lstrip("\r\n")
    return bool(_SCOPE.fullmatch(text) or _COMPARISON.fullmatch(text))


def narrow_comparison(text):
    """Rewrite only an explicit refusal to judge relative performance or cost."""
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
    from deep_research.report_claims import parse_claims

    links = {}
    if not any(_INLINE_LABEL.fullmatch(row["text"]) for row in claims):
        return links
    for span, row, following in zip(parse_claims(report), claims, claims[1:]):
        start, cursor = span.start, span.end
        if (not _INLINE_LABEL.fullmatch(row["text"]) or following["text"].startswith(("**", "__", "#"))
                or report[report.rfind("\n", 0, start) + 1:start].strip()):
            continue
        gap = re.match(r"[ \t]+", report[cursor:cursor + 100])
        if gap and report.startswith(following["text"], cursor + gap.end()):
            links[row["claim_id"]] = following["claim_id"]
    return links
