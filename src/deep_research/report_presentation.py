"""Admit author presentation syntax for review without proving its truth."""

import re

PRESENTATION_REVIEW_VERSION = 1
# Reviewers need the full current report. This bound must not be implemented
# by truncating the report or using an excerpt as its presentation evidence.
MAX_PRESENTATION_REPORT_CHARS = 48000

_PREFIX = (
    r"(?:(?:[-*+] )?(?:(?:\*\*)?(?:展示说明|呈现说明|引文说明|引用说明|释义说明|推断说明|推论说明|分析说明)"
    r"(?:\*\*)?[：:]\s*)?)"
)
_AUTHOR_NOTE = re.compile(
    rf"{_PREFIX}(?:本报告|本文|本次研究)(?P<body>[^\r\n。.!！？]{{1,480}})[。.]"
)
_QUANTITY = r"(?:全部|所有|每条|各条|每处)?"
_QUOTE = (
    r"(?:(?:直接引用|直接摘录|逐字引用|逐字摘录|标注为引文)的)?"
    r"(?:(?:中文|英文|中英文)?(?:原句|引文|引句)|引用原句|"
    r"(?:直接|原文|逐字)?(?:引文|引句|摘录)|原文)"
)
_PROSE = (
    r"(?:(?:未直接引用原文|未直接摘录原文|未逐字引用原文)的)?"
    r"(?:中文判断|中文概括|中文总结|中文表述|报告推论|相关判断|相关比较)"
)
_GLOSS = r"(?:中文释义|中文翻译|中文含义|中文概括|释义|翻译|概括|总结)"
_ABBREVIATION = r"(?:英文缩写|中文缩写|缩写|简称)"
_FULL_NAME = r"(?:英文|中文)?全称"
_TEXT = rf"(?:{_QUOTE}|{_PROSE}|{_GLOSS}|{_ABBREVIATION}|{_FULL_NAME})"
_LABEL = r"(?:引文|概括|总结|释义|翻译|报告推论)"
_CONTEXT = (
    r"(?:标注为引文处|引文处|引用处|直接引用处|原文引用处|"
    r"相关比较中|对应比较中|对应段落中|相关章节中|正文中|"
    r"首次出现时|首次提及时|缩写首次出现时)"
)
_ADVERB = rf"(?:只|仅)?(?:在{_CONTEXT})?(?:只|仅)?(?:逐条|逐一|分别|统一)?"
_ACTIONS = (
    rf"(?:保留|展示|列出|呈现){_QUOTE}",
    rf"(?:给出|提供|附上){_GLOSS}",
    rf"(?:对|为){_QUANTITY}{_QUOTE}(?:逐条|逐一|分别)?(?:给出|提供|附上){_GLOSS}",
    rf"(?:说明|给出){_QUOTE}的{_GLOSS}",
    rf"(?:把|将){_TEXT}(?:与|和|及){_TEXT}(?:分开|分别|一并)(?:标注|展示|呈现)",
    rf"(?:把|将){_TEXT}(?:标注为|标为|记为|注明为){_LABEL}",
    rf"(?:用|以|使用)(?:引号|引用标记|引用编号|出处编号|编号|脚注)(?:标注|标记|注明){_QUOTE}",
    rf"{_PROSE}(?:属于|标为|注明为){_LABEL}",
    rf"{_PROSE}(?:以中文概括呈现|以中文表述|使用中文)",
    rf"{_QUANTITY}{_QUOTE}(?:均|都)?(?:以|用)(?:引号|引用标记|引用编号)(?:标注|展示|呈现)",
    rf"{_QUANTITY}{_QUOTE}(?:都有|均有|附有){_GLOSS}",
    rf"{_QUOTE}(?:保留原文|使用英文|使用中文)",
    rf"{_GLOSS}(?:使用|采用)(?:中文|英文)",
    rf"(?:给出|列出|标注|注明|写出|展示|展开){_QUANTITY}{_ABBREVIATION}的{_FULL_NAME}",
    rf"(?:对|为){_QUANTITY}{_ABBREVIATION}(?:逐一|分别)?(?:给出|注明|写出|补充|标注){_FULL_NAME}",
    rf"(?:把|将){_QUANTITY}{_ABBREVIATION}(?:与|和){_FULL_NAME}(?:一并|分别)(?:展示|标注|呈现)",
    rf"{_QUANTITY}{_ABBREVIATION}(?:均|都)?(?:附有|注明){_FULL_NAME}",
    rf"(?:不|未|不再|不宣称|不保证|不承诺)(?:对|为){_QUANTITY}{_QUOTE}(?:逐条|逐一)?(?:释义|翻译)",
    rf"(?:不宣称|不保证|不承诺){_QUANTITY}{_QUOTE}(?:都有|均有|附有){_GLOSS}",
)
_ACTION = rf"(?:的)?(?:保证|承诺|声明)?{_ADVERB}(?:{'|'.join(_ACTIONS)})"
_CLAUSE = re.compile(rf"(?:并且|并|且)?{_ACTION}(?:(?:并且|并|且){_ACTION}){{0,2}}")

# A report-internal attribution is a presentation candidate, not evidence for
# the inference it labels. Every component is bounded so a product fact,
# source guarantee or claim that external evidence is absent cannot enter it.
_REPORT_PASSAGE = (
    r"(?:(?:以下|下述|上述|上文|下文|本节|本段)(?:的)?(?:内容|分析|判断|结论|推断|推论)?|"
    r"(?:本报告|本文|本次研究)的(?:分析|判断|结论|推断|推论))"
)
_MATERIAL_REFERENCE = (
    r"(?:上述|前述|前文|上文|已列|所引(?:用)?|已引用)(?:的)?"
    r"(?:证据|材料|资料|原文|摘录|来源|文档|记录|定位)"
)
_INFERENCE_BASIS = rf"(?:(?:基于|依据|根据){_MATERIAL_REFERENCE}(?:形成|作出|得出)?的)?"
_SOURCE_ATTRIBUTION = (
    r"(?:[，,；;](?:不是|并非|不属于|不代表|而非)(?:"
    r"(?:所引(?:用)?(?:的)?)?(?:来源|原文)(?:的)?(?:直接(?:给出|作出)的)?"
    r"(?:直接)?(?:结论|原话|陈述|判断)|同负载实测结论))?"
)
_INFERENCE_NOTE = re.compile(
    rf"{_PREFIX}{_REPORT_PASSAGE}(?:只|仅)?(?:为|是|属于|标注为|标为|注明为|记为)"
    rf"{_INFERENCE_BASIS}(?:作者|报告)?(?:条件性)?(?:推断|推论|分析|判断|概括){_SOURCE_ATTRIBUTION}[。.]"
)


def author_presentation_candidate(text):
    """Require bounded presentation actions in every clause, never automatic proof."""
    if not isinstance(text, str):
        return False
    if _INFERENCE_NOTE.fullmatch(text):
        return True
    if not (match := _AUTHOR_NOTE.fullmatch(text)):
        return False
    clauses = re.split(r"[，,；;]", match["body"])
    if not 1 <= len(clauses) <= 6:
        return False
    for clause in clauses:
        if not _CLAUSE.fullmatch(clause.strip()):
            return False
    return True
