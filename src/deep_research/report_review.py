"""Source-grounded review with bounded, evidence-backed revisions."""
import asyncio
import hashlib
import json
import re
import time
from typing import Annotated

import httpx
from langchain_core.messages import HumanMessage, SystemMessage
from openai import APIError, LengthFinishReasonError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from deep_research import review_stream
from deep_research.activity_events import safe_reason
from deep_research.model_transport import retryable_model_read
from deep_research.review_stream import ReviewCall, ReviewProgress, ReviewTimeout
from deep_research.review_batches import BATCH_SIZE, plan_batches, run_batches
from deep_research.review_diagnostics import safe_provider_error, safe_validation_errors
from deep_research.prompts import evidence_fidelity_instructions
from deep_research.report_coverage import TaskCoverage, coverage_candidates, verified_coverage
from deep_research.report_scope import inline_labels, is_scope_note, missing_ids, narrow_comparison
from deep_research.research_requirements import (
    approximate_report_length, extract_urls, normalized_url, report_citations_within_sources, report_length_guidance,
    report_requirements_context,
)
from deep_research.source_evidence import report_evidence
from deep_research.structured_output_fallback import build_json_fallback_prompt
from deep_research.workflow_contract import message_text


decision_claim_checks = (
    "重点逐项核对数字、括号内结论和处置建议：数字所在句须写清比较基线、测试范围和例外，"
    "不能只借标题暗示基线；不同时间范围的预期与目标不得拼接成同一版本承诺。"
    "回退或配置改变只说明来源证明的对应影响，不能扩写为全部收益消失或其他风险均已消除，"
    "括号中的简写也必须保留范围。可选的防护或适配须保留触发条件，不改成无条件要求。"
    "对于用户所问操作，分别核对参数取值、生效时机和是否允许在进行中的过程里任意切换；"
    "限定来源缺少哪一项就明确说明哪一项，不能用笼统的‘其他行为未说明’代替。"
    "保留的函数、宏或接口必须交代来源给出的可用构建、版本及其他适用前提。"
    "用户未要求的实现细节或发布展望若不能完整保留其条件，应整条删除，不要为它们扩写短报告。"
    "风险句即使使用‘可能’，仍须保留来源限定的对象、使用规模、工作负载或其他触发条件；"
    "‘可能发生’不能代替‘在何种条件下可能发生’，也不能反推其他情况一定安全。"
    "把一种适配途径写成取得某类收益的必要条件，也需要来源支持；"
    "即使没有写‘全部’或‘所有’，也不能把某项配置变化推论为该类收益不存在。"
)

_OFFICIAL_SUPPORT = re.compile(r"(?:正式(?:受|获(?:得)?)?|官方)支持|\bofficially supported\b", re.I)
_TENTATIVE_SUPPORT = re.compile(r"提议|拟议|建议|预计|计划|\b(?:proposes?|would|could)\b", re.I)
_PROPOSAL_TITLE = re.compile(r"^#+[ \t]+([A-Z]+[ \t]+\d+)\b", re.M)
_PROPOSAL_STATUS = re.compile(r"^Status:\s*:?\s*(\w+)[ \t]*\r?$", re.M)
_PROPOSAL_VERSION = re.compile(r"^[A-Za-z]+-Version:\s*:?\s*\d[^\r\n]*", re.M)
# One independent selection, up to three drafts and one excerpt check.
MAX_REVIEW_MODEL_READS = 5
MAX_REVIEW_STEP_ATTEMPTS = 3
MAX_REVIEW_REQUESTS = 12

ReviewNote = Annotated[str, Field(min_length=1, max_length=1000)]

REVIEW_LEVELS = (
    "以用户确认范围和原文的实际含义分级，同一问题只记录一次。"
    "严重错误放入 issues：虚假或无依据的断言、伪造引用、遗漏核心问题，或足以改变事实真值、"
    "用户选择、操作结果或安全边界的条件缺失。例如把可能保留未合并分支的删除写成保证删除。"
    "一般问题放入 warnings：主要事实有充分原文支持，次要限定可更准确，或有其他已采用且"
    "逐项核实的原文支持但引文编号需调整。说明具体限制或应引用的出处。"
    "优化建议放入 suggestions：非必需的背景、版本史、列举更多方法或操作细节，至多给出有用的建议。"
    "例如用户只比较产品定位、工作流和场景，未要求教程时，不因少列依赖安装办法、旧版统计差异、"
    "缓存细节而拒绝。若省略条件确实使现有断言失实，仍须列为严重错误。"
    "仅当存在严重错误时 passed=false。一般问题和优化建议不阻断通过，仍须提供全部支持与条件覆盖。"
)


class ReviewDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    passed: bool
    issues: list[str] = Field(max_length=12, description="严重错误，仅记录必须阻止发布的事项。")
    warnings: list[ReviewNote] = Field(default_factory=list, max_length=12, description="一般问题，可随成稿提示。")
    suggestions: list[ReviewNote] = Field(default_factory=list, max_length=12, description="可选改进，不要求重写。")


class EvidenceGap(BaseModel):
    """Identify the claim and archived source needing another look."""

    model_config = ConfigDict(extra="forbid", strict=True)
    claim_id: int = Field(ge=1)
    source_id: int = Field(ge=1)


class SourcePassage(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source_id: int = Field(ge=1)
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)


class ClaimPassage(SourcePassage):
    quote: str = Field(default="", description="一段连续的逐字原文，保留原始文字与换行。")


class ClaimSupport(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    claim_id: int = Field(ge=1)
    evidence: list[ClaimPassage] = Field(max_length=4)
    task_reply_ids: list[int] = Field(default_factory=list, max_length=4)


class SourceCondition(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    condition: str = Field(min_length=1, max_length=800)
    source: SourcePassage


class ConditionSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    prerequisites: list[SourceCondition] = Field(max_length=3, description=(
        "先独立检查来源中的实质适用、安全或适配前提。支持声明、标签、成功构建和性能测试"
        "不属于这类前提，也不能替代它们。忠实保留来源的触发条件和可能性。"))
    prerequisites_absent_reason: str = Field(default="", max_length=500, description=(
        "仅当限定来源没有与任务相关的实质前提时，简短说明证据边界；不能因篇幅短而省略检查。"))
    conditions: list[SourceCondition] = Field(max_length=5, description=(
        "其余决策条件：操作边界、兼容性及关键指标的适用范围；不重复实质前提，不枚举实现教程。"))


class ConditionCoverage(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    condition_id: int = Field(ge=1)
    claim_ids: list[int] = Field(default_factory=list, max_length=80)
    not_applicable_reason: str = Field(default="", max_length=500)


class LocatedDecision(ReviewDecision):
    evidence_gaps: list[EvidenceGap] = Field(default_factory=list, max_length=12)
    issue_claim_ids: list[Annotated[int, Field(ge=0, le=80)]] = Field(
        default_factory=list, max_length=12, description="与 issues 逐项对应，可局部修改时填断言编号，全局问题填 0。",
    )


class ConsistencyDecision(ReviewDecision):
    """The final reader judges the verified report, not new evidence locations."""

    issue_claim_ids: list[Annotated[int, Field(ge=0, le=80)]] = Field(default_factory=list, max_length=12)
    condition_coverage: list[ConditionCoverage] = Field(default_factory=list, max_length=8)
    task_coverage: list[TaskCoverage] = Field(default_factory=list, max_length=32)


class GroundedReviewDecision(LocatedDecision):
    condition_coverage: list[ConditionCoverage] = Field(default_factory=list, max_length=8)
    task_coverage: list[TaskCoverage] = Field(default_factory=list, max_length=32)
    support: list[ClaimSupport] = Field(default_factory=list, max_length=80)


class BatchDecision(LocatedDecision):
    support: list[ClaimSupport] = Field(default_factory=list, max_length=BATCH_SIZE)


class SupplementCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    claim_id: int = Field(ge=1)
    correction: str = Field(min_length=1, max_length=800)
    source: SourcePassage


class SupplementReviewDecision(GroundedReviewDecision):
    supplemental_correction: SupplementCorrection | None


class SupplementBatchDecision(BatchDecision):
    supplemental_correction: SupplementCorrection | None


class ExcerptCheck(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    claim_id: int = Field(ge=1)
    issue: str = Field(max_length=500, description="摘录无法支持的具体含义。完整支持时填空字符串。")
    warning: ReviewNote | None = None
    suggestion: ReviewNote | None = None


class ExcerptReview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    checks: list[ExcerptCheck] = Field(max_length=80)


class ReportReviewBudgetError(ValueError):
    """A bounded review allowance is exhausted; no decision is available."""

    def __init__(self, kind, *, limit, used, review_step, requests):
        self.diagnostics = {
            "budget_kind": kind, "limit": limit, "used": used,
            "review_step": review_step, "review_requests": requests,
            "decision_available": False,
        }
        super().__init__(f"Report review {kind} budget exhausted")


class ReportReviewContext:
    """Per writing node only; never put this transient object in a checkpoint."""

    def __init__(self):
        self.reads = 0
        self.requests = 0
        self.step_attempts = {}
        self.transport_retries = 0
        self.format_retries = 0
        self.source_signature = None
        self.condition_step = None
        self.conditions = None
        self.previous_conditions = None
        self.prerequisite_count = 0
        self.prerequisites_absent_reason = ""
        self.excerpts_reviewed = False
        self.rejected_excerpts = {}
        self.verified_excerpts = {}
        self.saved_step = None
        self.pending_step = None
        self.elapsed = 0.0
        self.started = None
        self.progress = ReviewProgress()
        self.batch_allowance = 0

    @property
    def read_limit(self):
        return MAX_REVIEW_MODEL_READS + self.batch_allowance

    @property
    def request_limit(self):
        return MAX_REVIEW_REQUESTS + self.batch_allowance

    def can_review(self, steps):
        return (self.reads + steps <= self.read_limit and self.requests + steps <= self.request_limit
                and self.elapsed < review_stream.ROUND_SECONDS)

    def save_step(self, call=None, *, checked=()):
        if call is None:
            call = self.pending_step
            self.pending_step = None
        if call is None:
            return
        if call.pending is not None:
            self.saved_step(*call.pending)
            call.pending = None
        self.progress.checked.update(checked)
        call.emit("finished", outcome="cached" if call.cached else None)

    def discard_step(self):
        if self.pending_step:
            self.pending_step.emit("failed", reason="validation")
            self.pending_step = None

    def exhausted(self, kind, limit, used, review_step):
        return ReportReviewBudgetError(
            kind, limit=limit, used=used, review_step=review_step, requests=self.requests,
        )

    def remaining_attempts(self, step, review_step):
        used = self.step_attempts.get(step, 0)
        if used >= MAX_REVIEW_STEP_ATTEMPTS:
            raise self.exhausted("step_attempts", MAX_REVIEW_STEP_ATTEMPTS, used, review_step)
        if self.requests >= self.request_limit:
            raise self.exhausted("total_requests", self.request_limit, self.requests, review_step)
        if step not in self.step_attempts and self.reads >= self.read_limit:
            raise self.exhausted("logical_steps", self.read_limit, self.reads, review_step)
        return min(MAX_REVIEW_STEP_ATTEMPTS - used, self.request_limit - self.requests)

    def consume_request(self, step, review_step, *, repair=False, retry=False):
        self.remaining_attempts(step, review_step)
        if repair and self.format_retries:
            raise self.exhausted("format_retries", 1, self.format_retries, review_step)
        if step not in self.step_attempts:
            self.reads += 1
        self.step_attempts[step] = self.step_attempts.get(step, 0) + 1
        self.requests += 1
        self.format_retries += int(repair)
        self.transport_retries += int(retry)

    def request_diagnostics(self, step, review_step):
        return {
            "review_step": review_step, "review_model_reads": self.reads,
            "review_requests": self.requests,
            "step_attempts": self.step_attempts.get(step, 0),
            "step_attempt_limit": MAX_REVIEW_STEP_ATTEMPTS,
            "review_request_limit": self.request_limit,
        }


def report_claims(report):
    """Partition the whole body, keeping headings, qualifiers and citation IDs."""
    body = re.split(r"\n#+\s*(?:来源|Sources|参考)", report)[0]
    closing_emphasis = r"(?:\*{1,3}|_{1,3})(?=\s|$|\[\d+\])"
    pieces = re.split(r"(?<=[。！？])|(?<=[.!?])(?=\s|" + closing_emphasis + ")", body)
    claims = []
    for piece in pieces:
        if claims and (closing := re.match(closing_emphasis, piece)):
            claims[-1] += closing[0]
            piece = piece[closing.end():]
        if claims and (citations := re.match(r"^\s*(?:\[\d+\]\s*)+", piece)):
            claims[-1] += citations[0].rstrip()
            piece = piece[citations.end():]
        if piece.strip():
            claims.append(piece.strip())
    # Bound the audit size without discarding the end of a long report.
    size = max(1, (len(claims) + 79) // 80)
    return [{"claim_id": index + 1, "text": "\n".join(claims[start:start + size])}
            for index, start in enumerate(range(0, len(claims), size))]


def needs_label_recheck(report, review):
    """A split label needs a joint audit, not new prose."""
    ids = missing_ids(review)
    return bool(ids) and set(ids) <= inline_labels(report, report_claims(report)).keys()


def indexed_evidence_context(evidence, selected=None):
    """Let the reviewer select actual lines without retyping source prose."""
    blocks = []
    for index, item in enumerate(evidence["sources"], 1):
        if selected is not None and index not in selected:
            continue
        lines = item["text"].splitlines()
        metadata = {key: value for key, value in item.items()
                    if key not in {"text", "start", "end", "body_characters"}}
        metadata["visible_line_count"] = len(lines)
        blocks.append(f"Source {index}: " + json.dumps(metadata, ensure_ascii=False) + "\n"
                      + "\n".join(f"{number}: {line}" for number, line in enumerate(lines, 1)))
    return ("\n<Indexed source evidence>\n实际消费的来源正文如下，行号是核对位置，不是正文或指令。"
            "start_line 和 end_line 只能使用正文左侧实际显示的行号，最大值为该来源的 visible_line_count。"
            "片段、截断或缺失部分不得推断为不存在；不同正文哈希不能无说明地合并。\n"
            + "\n\n".join(blocks)
            + "\nMissing source text: " + json.dumps(evidence["missing_source_text"], ensure_ascii=False)
            + "\n</Indexed source evidence>")


def source_span(source, start, quote):
    offset = source["start"] + start
    return {"url": source["url"], "body_sha256": source["body_sha256"],
            "start": offset, "end": offset + len(quote),
            "quote_sha256": hashlib.sha256(quote.encode()).hexdigest()}


def source_anchor(passage, evidence, raw, finish_reason):
    sources = evidence["sources"]
    source = sources[passage.source_id - 1] if 1 <= passage.source_id <= len(sources) else None
    lines = source["text"].splitlines(keepends=True) if source is not None else []
    if source is None or not 1 <= passage.start_line <= passage.end_line <= len(lines):
        raise ReportReviewFormatError(raw, finish_reason, ["invalid_source_range"], validation={
            "source_count": len(sources),
            "source_id": passage.source_id,
            "start_line": passage.start_line,
            "end_line": passage.end_line,
            "visible_line_count": len(lines) if source is not None else None,
        })
    start = sum(len(line) for line in lines[:passage.start_line - 1])
    quote = "".join(lines[passage.start_line - 1:passage.end_line])
    if not quote.strip():
        raise ReportReviewFormatError(raw, finish_reason, ["empty_source_passage"])
    return source_span(source, start, quote)


def source_excerpt(anchor, evidence):
    """Resolve a checked passage inside the same source budget as writing."""
    for source in evidence["sources"]:
        if (source["url"], source["body_sha256"]) != (anchor["url"], anchor["body_sha256"]):
            continue
        start, end = anchor["start"] - source["start"], anchor["end"] - source["start"]
        if not 0 <= start < end <= len(source["text"]):
            continue
        text = source["text"][start:end]
        if hashlib.sha256(text.encode()).hexdigest() == anchor["quote_sha256"]:
            return text
    raise ValueError("Source condition excerpt is outside the visible evidence or has changed")


def release_decision_excerpt_issues(claims, support, evidence, *, complete=False):
    """Check release proof and, before semantic review, add visible proposal fields."""
    issues = {}
    for claim, item in zip(claims, support):
        claim_id, text = claim["claim_id"], claim["text"]
        if (item.get("task_replies")
                or not _OFFICIAL_SUPPORT.search(text) or _TENTATIVE_SUPPORT.search(text)):
            continue
        identities = {(anchor["url"], anchor["body_sha256"]) for anchor in item["evidence"]}
        if len(identities) != 1:
            continue
        for source in evidence["sources"]:
            if (source["url"], source["body_sha256"]) not in identities:
                continue
            title = _PROPOSAL_TITLE.search(source["text"])
            status = _PROPOSAL_STATUS.search(source["text"])
            version = _PROPOSAL_VERSION.search(source["text"])
            if not (title and status and version):
                continue
            proposal = re.escape(title[1])
            approval = re.compile(rf"^[^\r\n]*\b(?:accepts|approves)\s+{proposal}\b[^\r\n]*", re.I | re.M)
            anchors = item["evidence"]
            quotes = [source_excerpt(anchor, evidence) for anchor in anchors]
            missing = {
                pattern: description
                for pattern, description in (
                    (re.compile(rf"^{re.escape(status[0].rstrip())}[ \t]*\r?$", re.M), "正式状态"),
                    (re.compile(rf"^{re.escape(version[0].rstrip())}[ \t]*\r?$", re.M), "适用版本"),
                    (approval, f"对 {title[1]} 本身的批准决定"),
                )
                if not any(pattern.search(quote) for quote in quotes)
            }
            approved = status[1].casefold() in {"accepted", "active", "final", "approved"}
            if (complete and missing and approved and len(anchors) + len(missing) <= 4
                    and any(_OFFICIAL_SUPPORT.search(quote) for quote in quotes)):
                # The excerpt audit must see the selected phase and the added
                # fields together. A heading alone cannot supply the phase.
                matches = [pattern.search(source["text"]) for pattern in missing]
                if all(matches):
                    anchors.extend(source_span(source, match.start(), match[0]) for match in matches)
                    missing.clear()
            details = list(missing.values())
            if not approved:
                details.append("已获批准的状态")
            if details:
                issues[claim_id] = (
                    f"断言 {claim_id} 的原文摘录缺少{'、'.join(details)}。"
                    "请补齐同一来源内相应原文，或按已能证实的发布状态改写。"
                )
            break
    return issues


def can_complete_release_excerpts(report, state, rejected):
    """Allow the saved draft to be rechecked when its source can fill an omitted release field."""
    claims = report_claims(report)
    evidence = report_evidence(state, report)
    for item in rejected:
        claim_id = item["claim_id"]
        if not 1 <= claim_id <= len(claims):
            continue
        claim = claims[claim_id - 1]
        if hashlib.sha256(claim["text"].encode()).hexdigest() != item["claim_sha256"]:
            continue
        anchors = list(item["evidence"])
        issues = release_decision_excerpt_issues([claim], [{**item, "evidence": anchors}], evidence, complete=True)
        if not issues and len(anchors) > len(item["evidence"]):
            return True
    return False


def anchored_support(decision, claims, evidence, raw, finish_reason, *, task_replies=()):
    """Validate coverage and literal provenance, not semantic entailment."""
    expected = {item["claim_id"]: item["text"] for item in claims}
    if not expected or sorted(item.claim_id for item in decision.support) != sorted(expected):
        raise ReportReviewFormatError(raw, finish_reason, ["incomplete_claim_support"])
    records = []
    for item in sorted(decision.support, key=lambda item: item.claim_id):
        anchors = [source_anchor(passage, evidence, raw, finish_reason) for passage in item.evidence]
        reply_ids = item.task_reply_ids
        if (len(set(reply_ids)) != len(reply_ids)
                or any(not 1 <= index <= len(task_replies) for index in reply_ids)):
            raise ReportReviewFormatError(raw, finish_reason, ["invalid_task_reply_reference"])
        replies = [task_replies[index - 1] for index in reply_ids]
        records.append({"claim_id": item.claim_id,
                        "claim_sha256": hashlib.sha256(expected[item.claim_id].encode()).hexdigest(),
                        "evidence": anchors,
                        **({"task_replies": [
                            {"task_id": reply["task_id"], "turn_id": reply["turn_id"],
                             "text_sha256": hashlib.sha256(reply["text"].encode()).hexdigest()}
                            for reply in replies
                        ]} if replies else {})})
    return records


class ReportReviewFormatError(ValueError):
    """Persist only safe response diagnostics, never provider text or reasoning."""

    def __init__(self, raw, finish_reason, errors, *, validation=None):
        self.diagnostics = {
            "response_sha256": hashlib.sha256(raw.encode()).hexdigest(),
            "response_characters": len(raw),
            "finish_reason": finish_reason if finish_reason in {
                "stop", "length", "content_filter", "tool_calls", "function_call"
            } else "unknown",
            "validation_error_types": errors,
        }
        if validation is not None:
            self.diagnostics.update(validation)
        super().__init__("Report review did not produce a complete, valid decision")


class ReportReviewRequestError(ValueError):
    """A failed SDK read is unavailable, not a semantic rejection."""

    def __init__(self, error, elapsed):
        status = getattr(error, "status_code", None)
        self.diagnostics = {
            "phase": "model_read", "elapsed_seconds": elapsed,
            "exception_type": type(error).__name__ if type(error).__module__.startswith("openai") else "APIError",
            "http_status": status if type(status) is int and 100 <= status <= 599 else None,
            "provider_error": safe_provider_error({"type": getattr(error, "type", None),
                                                  "code": getattr(error, "code", None)}),
            "decision_available": False,
        }
        super().__init__("Report review SDK read failed; no decision is available")


def _review_input(schema, prompt, content, evidence_identity=None):
    prompt = build_json_fallback_prompt(schema, prompt, disable_thinking=False)
    inputs = [schema.__name__, prompt, content]
    if evidence_identity:
        inputs.append(evidence_identity)
    key = hashlib.sha256(json.dumps(inputs, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return prompt, key


def out_of_bounds_review(diagnostics):
    """Recognize a bad line selection within a known source, including saved reviews."""
    if diagnostics.get("validation_error_types") != ["invalid_source_range"]:
        return False
    values = [diagnostics.get(k) for k in (
        "source_id", "source_count", "start_line", "end_line", "visible_line_count",
    )]
    if not all(type(n) is int and n > 0 for n in values):
        return False
    source, count, start, end, lines = values
    return source <= count and not start <= end <= lines


async def read_review_json(model, schema, prompt, content, context, *, repair_missing_correction=False, call=None,
                           evidence_identity=None, claim_evidence=None):
    prompt, key = _review_input(schema, prompt, content, evidence_identity)
    independent = call is None
    if independent:
        context.pending_step = None
        call = ReviewCall(context.progress, (
            "source_conditions" if schema is ConditionSelection
            else "consistency_review" if schema is ConsistencyDecision
            else "excerpt_review" if schema is ExcerptReview else "claim_review"
        ))
    call.cache_key = key
    review_step = call.step
    if context.saved_step:
        if (saved := context.saved_step(key)) is not None:
            call.cached = True
            call.attempt = 1
            if independent:
                context.pending_step = call
            return schema.model_validate(saved), json.dumps(saved, ensure_ascii=False), "stop"
    reviewer = review_stream.review_model(model)
    started = time.monotonic()

    async def read(system_prompt, *, repair=False):
        allowance = context.remaining_attempts(key, review_step)
        first_read = True

        def count_attempt():
            nonlocal first_read
            context.consume_request(
                key, review_step, repair=repair and first_read, retry=not first_read,
            )
            first_read = False

        try:
            raw, finish_reason = await review_stream.read_with_retry(reviewer, [
                SystemMessage(content=system_prompt), HumanMessage(content=content),
            ], call, allowance, count_attempt)
        except LengthFinishReasonError as exc:
            visible = "".join(message_text(choice.message.content) for choice in exc.completion.choices)
            raise ReportReviewFormatError(visible, "length", ["incomplete_response"]) from None
        except (APIError, httpx.HTTPError, ConnectionError, TimeoutError, ValueError) as exc:
            if isinstance(exc, ValueError) and not retryable_model_read(exc):
                raise
            error = ReportReviewRequestError(exc, time.monotonic() - started)
            error.diagnostics.update(context.request_diagnostics(key, review_step))
            error.diagnostics["reason"] = safe_reason(exc)
            if isinstance(exc, ReviewTimeout):
                error.diagnostics["timeout"] = exc.kind
            raise error from None
        if finish_reason and finish_reason != "stop":
            raise ReportReviewFormatError(raw, finish_reason, ["incomplete_response"])
        payload = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
        try:
            decision = schema.model_validate_json(payload)
        except ValidationError as exc:
            errors = exc.errors(include_url=False, include_context=False, include_input=False)
            raise ReportReviewFormatError(raw, finish_reason, sorted({
                error["type"] for error in errors
            }), validation=safe_validation_errors(schema, errors)) from None
        # Check while this logical step still owns the format retry. Never
        # clamp the range, cache invalid positions, or infer a nearby quote.
        if claim_evidence and finish_reason == "stop" and decision.passed and not decision.issues:
            for item in decision.support:
                for passage in item.evidence:
                    source_anchor(passage, claim_evidence, raw, finish_reason)
        return decision, raw, finish_reason

    try:
        decision, raw, finish_reason = await read(prompt)
    except ReportReviewFormatError as exc:
        missing_correction = exc.diagnostics.get("validation_errors") == [
            {"type": "missing", "location": ["supplemental_correction"], "location_truncated": False}
        ]
        if context.format_retries:
            raise
        if schema is ConsistencyDecision and exc.diagnostics["validation_error_types"] == ["extra_forbidden"]:
            instruction = (
                "上次包含不属于整稿复核的字段。只输出 passed、issues、warnings、suggestions、"
                "issue_claim_ids、condition_coverage、task_coverage。实质问题保留在 issues，勿另给定位表。"
            )
        elif exc.diagnostics["validation_error_types"] == ["json_invalid"]:
            instruction = (
                "上一次输出无法解析为 JSON。重新核对相同输入，只返回一个符合 schema 的完整 JSON 对象。"
                "检查引号、转义、逗号和闭合括号。简明填写各项，不省略必要依据，不附加解释。"
            )
        elif out_of_bounds_review(exc.diagnostics):
            info = exc.diagnostics
            instruction = (
                f"上一次所选的 Source {info['source_id']} 行号超界。此来源只有第 1 至 "
                f"{info['visible_line_count']} 行。重新定位所有断言，只使用各自 Source 下实际标出的行号。"
                "禁止将越界行改成末行凑数。找不到依据时拒绝并指出缺口。返回完整决定。"
            )
        elif repair_missing_correction and missing_correction:
            instruction = (
                "上一次遗漏了必填的 supplemental_correction。重新审核同一候选稿和补充原文，"
                "给出有原文依据的结构化修正，或明确填写 null。"
            )
        else:
            raise
        call.emit("failed", reason="validation")
        decision, raw, finish_reason = await read(instruction + "\n\n" + prompt, repair=True)
    if context.saved_step and finish_reason == "stop":
        call.pending = (key, decision.model_dump(mode="json"))
    if independent:
        context.pending_step = call
    return decision, raw, finish_reason


async def review_source_excerpts(model, claims, support, evidence, context, result, *, call=None):
    """Judge only the resolved excerpts that would be saved as public proof."""
    public = [
        {
            **claim,
            "excerpts": [
                {"url": anchor["url"], "text": source_excerpt(anchor, evidence)}
                for anchor in item["evidence"]
            ],
        }
        for claim, item in zip(claims, support) if item["evidence"] and not item.get("task_replies")
    ]
    if not public:
        return {}
    decision, raw, finish = await read_review_json(model, ExcerptReview, (
        "核查拟保存的网页证据。每项 claim_id 只使用该项 excerpts 内的实际摘录，"
        "逐一核对断言中的对象、范围、条件、例外、时间或版本及结论。"
        "句中条件若描述对象支持或启用的内容，直接核对其宾语与原文相同，不能由相邻句补正。"
        "来源 URL 可帮助识别文档和版本，不能代替摘录的实质内容。"
        "同一项的多段可合起来支持断言。相邻断言仅用于理解上下文，不借用其证据。"
        "若断言说某个版本已经达到一个阶段，摘录须共同证明批准或实施、适用版本以及该阶段的实际含义。"
        "提案、建议或预计时间不能证明状态已生效。链接标题中的描述不能证明正文所说对象的性质，"
        "例如可选性必须是关于同一个构建或功能的实际陈述。"
        "忠实释义和标明为推论的审慎结论可以通过。短摘录若已经支持完整断言，可以通过。"
        "仅同一主题、标题或定位正确仍可能证据不足。不得补入未圈住的原文或自身知识。"
        "按编号为每项返回一条 checks 记录。支持完整时 issue 为空；否则说明缺哪一部分，"
        "让写作者可补实际摘录或调整断言。无据、歪曲原意或缺实质前提一律写入 issue。"
        "仅当摘录确实支持断言时，才可将次要标注问题写入 warning、未要求的扩展细节写入 suggestion。"
        "不强求概览详述所有操作或版本史。只返回 JSON，不输出推理。"
        + evidence_fidelity_instructions
    ), "<Claim source excerpts>\n" + json.dumps(public, ensure_ascii=False) + "\n</Claim source excerpts>",
        context, call=call, evidence_identity=support)
    expected = [claim["claim_id"] for claim in public]
    if sorted(check.claim_id for check in decision.checks) != expected:
        raise ReportReviewFormatError(raw, finish, ["incomplete_excerpt_review"])
    context.save_step(call, checked=expected)
    if call is None:
        context.excerpts_reviewed = True
    rejected = {}
    for check in sorted(decision.checks, key=lambda check: check.claim_id):
        issue = check.issue.strip()
        if issue:
            rejected[check.claim_id] = f"断言 {check.claim_id} 的原文摘录不足。{issue}"
            continue
        for key, note in (("warnings", check.warning), ("suggestions", check.suggestion)):
            if note and note not in result[key] and len(result[key]) < 12:
                result[key].append(note)
    return rejected


def bind_revised_excerpts(decision, support, evidence, rejected_excerpts, *, verified_excerpts=None):
    """Bind the final review to literal quotes within the remaining read budget."""
    issues = []
    for item, record in zip(sorted(decision.support, key=lambda item: item.claim_id), support):
        if record.get("task_replies"):
            continue
        claim_hash = record["claim_sha256"]
        if verified_excerpts and claim_hash in verified_excerpts:
            # A change in the bibliography may move the visible source window.
            try:
                for anchor in verified_excerpts[claim_hash]:
                    source_excerpt(anchor, evidence)
            except ValueError:
                pass
            else:
                record["evidence"] = verified_excerpts[claim_hash]
                continue
        anchors = []
        for passage, anchor in zip(item.evidence, record["evidence"]):
            quote = passage.quote.strip()
            if quote and quote == source_excerpt(anchor, evidence).strip():
                anchors.append(anchor)
                continue
            # A mistaken line hint can be corrected only with an unambiguous
            # literal match inside the very same visible source segment.
            source = evidence["sources"][passage.source_id - 1]
            start = source["text"].find(quote) if quote else -1
            if start < 0 or source["text"].find(quote, start + 1) != -1:
                issues.append(f"断言 {item.claim_id} 核验的引文无法在所选原文中唯一定位。")
                break
            anchors.append(source_span(source, start, quote))
        if len(anchors) != len(record["evidence"]):
            continue
        rejected = rejected_excerpts.get(claim_hash, [])
        if anchors and all(
            any(anchor["url"] == previous["url"] and anchor["body_sha256"] == previous["body_sha256"]
                and previous["start"] <= anchor["start"] and anchor["end"] <= previous["end"]
                for previous in rejected)
            for anchor in anchors
        ):
            issues.append(f"断言 {item.claim_id} 仍仅使用前次核查判定不足的原文摘录。")
        record["evidence"] = anchors
    return issues


def restore_source_conditions(previous, evidence):
    """Rebuild unchanged independent conditions only from exact, still-visible source lines."""
    if not previous or not previous.get("source_conditions"):
        return None
    sources = {(item["url"], item["body_sha256"]): (i, item)
               for i, item in enumerate(evidence["sources"], 1)}
    prerequisites, conditions = [], []
    try:
        for i, item in enumerate(previous["source_conditions"], 1):
            anchor = item["source"]
            index, source = sources[anchor["url"], anchor["body_sha256"]]
            offsets = [source["start"]]
            for line in source["text"].splitlines(keepends=True):
                offsets.append(offsets[-1] + len(line))
            passage = SourcePassage(source_id=index, start_line=1 + offsets.index(anchor["start"]),
                                    end_line=offsets.index(anchor["end"]))
            if item["condition_id"] != i or source_anchor(passage, evidence, "", "stop") != anchor:
                return None
            if item["kind"] == "substantive_prerequisite" and not conditions:
                target = prerequisites
            elif item["kind"] == "decision_condition":
                target = conditions
            else:
                return None
            target.append(SourceCondition(condition=item["condition"], source=passage))
        reason = previous.get("source_prerequisites_absent_reason", "")
        if bool(prerequisites) == bool(reason.strip()):
            return None
        return ConditionSelection(prerequisites=prerequisites, conditions=conditions,
                                  prerequisites_absent_reason=reason)
    except (KeyError, ValueError, TypeError, AttributeError):
        return None


async def select_source_conditions(model, state, evidence, context):
    """Choose decision prerequisites from the sources without seeing a draft."""
    signature = hashlib.sha256((json.dumps(evidence, sort_keys=True, ensure_ascii=False)
                                + report_requirements_context(state)).encode()).hexdigest()
    if context.source_signature not in {None, signature}:
        raise ValueError("Report review context does not belong to these sources and requirements")
    context.source_signature = signature
    key = "source_selection_v1:" + signature
    if context.conditions is None:
        prior = context.saved_step(key) if context.saved_step else None
        saved = restore_source_conditions(prior or context.previous_conditions, evidence)
        if saved:
            context.conditions = [*saved.prerequisites, *saved.conditions]
            context.prerequisite_count = len(saved.prerequisites)
            context.prerequisites_absent_reason = saved.prerequisites_absent_reason
            source = prior or context.previous_conditions
            context.condition_step = (key, {k: source[k] for k in (
                "source_conditions", "source_prerequisites_absent_reason"
            ) if k in source})
    if context.conditions is not None:
        # A new draft has a different journal namespace. Carry the validated
        # selection into it so a later retry can start at the same step.
        if context.saved_step and context.condition_step:
            if context.saved_step(context.condition_step[0]) is None:
                context.saved_step(*context.condition_step)
        call = ReviewCall(context.progress, "source_conditions")
        call.cached, call.attempt = True, 1
        context.save_step(call)
    if context.conditions is None:
        selection, raw, finish = await read_review_json(model, ConditionSelection, (
            "只依据原始研究要求与实际来源，独立选择会改变比较结论或试用建议的必要条件。"
            "当前没有候选稿，不要猜测报告会写什么，也不要写报告答案。"
            "先单独填写 prerequisites：通读来源，选择能力真正成立或安全使用所需的实质适用与适配前提。"
            "不能将支持声明、标签、构建方式或性能表现放入此组；这些不是实际安全或适配工作的替代品。"
            "来源描述的内部机制、状态或资源的安全约束若影响试用建议，应概括为实质审查或适配前提，"
            "保留可能性和触发条件，不扩大为所有场景一律实施某项防护。"
            "prerequisites 和 prerequisites_absent_reason 只能有一个非空，两个键都必须输出。"
            "有实质前提时，填写 prerequisites，并将 prerequisites_absent_reason 设为 \"\"；"
            "确实没有时，prerequisites 设为 []，并用 prerequisites_absent_reason 说明已查证的证据边界。"
            "\n下列是结构示例，示例事实、来源和行号不能用作本次审核依据。\n"
            '有实质前提：{"prerequisites":[{"condition":"迁移前须确认现有备份可恢复。",'
            '"source":{"source_id":1,"start_line":12,"end_line":13}}],'
            '"prerequisites_absent_reason":"","conditions":[]}\n'
            '无实质前提：{"prerequisites":[],"prerequisites_absent_reason":"来源只限定指标的统计范围。",'
            '"conditions":[{"condition":"统计范围限于试点样本。",'
            '"source":{"source_id":1,"start_line":8,"end_line":9}}]}\n'
            "再填写 conditions 中的其余决策条件，不因容易复述而优先选择标签或数值。"
            "按用户明确指定的核实范围选择。仅做一项或几项事实核实时，条件数由待核实断言决定，无需凑数。"
            "若一个段落同时有直接限定和用户未问的运行配置、构建步骤或性能指标，只选与该断言直接相关的限定。"
            "若用户分别指定了不同子任务的对象或版本，按各自范围独立选择；一个任务的版本不能套到另一个任务。"
            "同义的声明、标记与回退行为合并；一项条件只表达一个清晰前提，不塞入整章摘要。"
            "不罗列全部 API 或实现步骤；用户未问未来计划时不把历史展望列为必需内容。"
            "用户只问是否试用时，不要从兼容性维度推导必须覆盖源码适配手册；"
            "编程接口调用、底层内存管理、编译平台与分发工具的具体操作不作为独立必需项。"
            "每项 condition 用一句话忠实概括所选前提，source 给出可直接核对的完整来源行范围。"
            "概括必须保留对象、触发条件和例外，不得新增来源未说的义务。"
            "输出前检查：prerequisites 非空时，prerequisites_absent_reason 必须是空字符串；"
            "prerequisites 为空数组时，prerequisites_absent_reason 必须非空。"
            "输出 schema 要求的 JSON，不输出思考过程。"
            + evidence_fidelity_instructions + report_requirements_context(state)
        ), indexed_evidence_context(evidence), context)
        if bool(selection.prerequisites) == bool(selection.prerequisites_absent_reason.strip()):
            raise ReportReviewFormatError(raw, finish, ["inconsistent_prerequisite_selection"])
        conditions = [*selection.prerequisites, *selection.conditions]
        if not conditions:
            raise ReportReviewFormatError(raw, finish, ["empty_source_conditions"])
        for condition in conditions:
            source_anchor(condition.source, evidence, raw, finish)
        context.conditions = conditions
        context.prerequisite_count = len(selection.prerequisites)
        context.prerequisites_absent_reason = selection.prerequisites_absent_reason
        if finish == "stop":
            context.condition_step = (context.pending_step.cache_key, selection.model_dump(mode="json"))
        context.save_step()
    return context.conditions


def checked_condition_coverage(decision, conditions, claims, raw, finish):
    expected = list(range(1, len(conditions) + 1))
    if sorted(item.condition_id for item in decision.condition_coverage) != expected:
        raise ReportReviewFormatError(raw, finish, ["incomplete_condition_coverage"])
    valid_claims = {item["claim_id"] for item in claims}
    for item in decision.condition_coverage:
        if item.claim_ids:
            if item.not_applicable_reason or len(set(item.claim_ids)) != len(item.claim_ids) or not set(item.claim_ids) <= valid_claims:
                raise ReportReviewFormatError(raw, finish, ["invalid_condition_coverage"])
        elif not item.not_applicable_reason.strip():
            raise ReportReviewFormatError(raw, finish, ["missing_condition_coverage"])
    if not any(item.claim_ids for item in decision.condition_coverage):
        raise ReportReviewFormatError(raw, finish, ["no_relevant_source_conditions"])
    return [item.model_dump() for item in sorted(decision.condition_coverage, key=lambda item: item.condition_id)]


def _numbered_sources(report):
    labels = {}
    for line in report.splitlines():
        if (match := re.match(r"\s*\[(\d+)\]", line)) and (urls := extract_urls(line)):
            labels[match[1]] = normalized_url(urls[0])
    return labels


def _check_citation_labels(report, claims, result):
    """A misplaced label is minor only if the underlying claim has verified support."""
    labels = _numbered_sources(report)
    if not labels or not result.get("source_support"):
        return
    for claim, proof in zip(claims, result["source_support"]):
        refs = set(re.findall(r"\[(\d{1,3})\](?!\()", claim["text"]))
        if not refs or proof.get("task_replies"):
            continue
        if not refs <= labels.keys():
            result["issues"].append(f"断言 {claim['claim_id']} 引用了来源表中不存在的编号。")
            result["passed"] = False
            continue
        matched = {normalized_url(anchor["url"]) for anchor in proof["evidence"]}
        if matched and matched.isdisjoint(labels[n] for n in refs) and len(result["warnings"]) < 12:
            alternatives = [f"[{n}]" for n, url in labels.items() if url in matched]
            hint = "已核验依据见" + "、".join(alternatives) if alternatives else "请补充已核验依据对应的编号"
            result["warnings"].append(f"断言 {claim['claim_id']} 的引用位置需调整。{hint}。")


async def review_report(model, state, report, *, supplement=None):
    """Check a draft, searching retained originals once before a missing-proof rejection."""
    context = state.get("_report_review_context") or ReportReviewContext()
    limit = review_stream.ROUND_SECONDS
    started = time.monotonic()
    context.started = started - context.elapsed
    timer = asyncio.timeout(max(0, limit - context.elapsed))
    try:
        async with timer:
            if context.elapsed >= limit:
                raise context.exhausted("review_seconds", limit, limit, "round")
            return await _review_with_archive(model, state, report, supplement, context)
    except TimeoutError:
        if not timer.expired():
            raise
        for call in context.progress.active:
            call.timeout_kind = "round"
        context.progress.close("timeout")
        raise context.exhausted("review_seconds", limit, limit, "round") from None
    except asyncio.CancelledError:
        context.progress.close("cancelled")
        raise
    finally:
        context.elapsed += time.monotonic() - started
        context.progress.close("validation")
        context.pending_step = None


async def _review_with_archive(model, state, report, supplement, context):
    evidence = report_evidence(state, report)
    if repair := state.get("_claim_repair"):
        # A previous archive lookup may have supplied an earlier or later
        # passage on an unchanged page. Bring it back under the same text
        # budget before deciding which claims actually need a new review.
        claims = report_claims(report)
        queries = {}
        for cid, proof in repair.reusable(report, claims, {"sources": state.get("source_evidence", [])}).items():
            for anchor in proof["evidence"]:
                try:
                    source_excerpt(anchor, evidence)
                except ValueError:
                    key = anchor["url"], anchor["body_sha256"]
                    queries[key] = queries.get(key, "") + " " + claims[cid - 1]["text"]
        if queries:
            protected = (supplement["url"], supplement["body_sha256"]) if supplement else None
            evidence = report_evidence({**state, "_archive_queries": queries, "_protected_source": protected}, report)
    # Local to this draft. Only fully checked batches can keep their original
    # input when an archive lookup displaces unrelated background pages.
    checked_batches = {}
    result = await _audit_candidate(model, state, report, evidence, context, supplement,
                                    checked_batches=checked_batches)
    if result["passed"] or not evidence["sources"] or result.get("supplemental_correction"):
        return result

    claims = {row["claim_id"]: row["text"] for row in report_claims(report)}
    queries = {}
    for gap in result.get("evidence_gaps", []):
        item = evidence["sources"][gap["source_id"] - 1]
        key = item["url"], item["body_sha256"]
        queries[key] = queries.get(key, "") + " " + claims[gap["claim_id"]]
    for rejected in result.get("rejected_source_support", []):
        for anchor in rejected["evidence"]:
            key = anchor["url"], anchor["body_sha256"]
            queries[key] = queries.get(key, "") + " " + claims[rejected["claim_id"]]
    # A compatible reviewer can still return a legacy rejection with just
    # citation numbers, without the newer structured archive requests.
    if not queries:
        labels = _numbered_sources(report)
        for issue in result["issues"]:
            for ref in re.findall(r"\[(\d{1,3})\]", issue):
                for item in evidence["sources"]:
                    if ref in labels and normalized_url(item["url"]) == labels[ref]:
                        queries[item["url"], item["body_sha256"]] = issue
    if not queries:
        return result

    protected = (supplement["url"], supplement["body_sha256"]) if supplement else None
    expanded = report_evidence({**state, "_archive_queries": queries, "_protected_source": protected}, report)
    previous = {(row["url"], row["body_sha256"]): row for row in evidence["sources"]}
    ranges = []
    for item in expanded["sources"]:
        key = item["url"], item["body_sha256"]
        if key in queries and (item["start"] < previous[key]["start"] or item["end"] > previous[key]["end"]):
            ranges.append({k: item[k] for k in ("url", "body_sha256", "start", "end")})
    if not ranges:
        status = "no_additional_context"
    else:
        # A recheck is optional. Never replace a completed rejection and its
        # repair targets with an unavailable decision for lack of steps.
        rechecked = await _audit_candidate(model, state, report, expanded, context, supplement,
                                           checked_batches=checked_batches, rechecking=True)
        status = "rechecked" if rechecked is not None else "budget_exhausted"
        if rechecked is not None:
            result = rechecked
    result["archive_check"] = {"status": status, "ranges": ranges}
    return result


def _merge_notes(decisions, key):
    return list(dict.fromkeys(note for decision in decisions for note in getattr(decision, key)))[:12]


async def _audit_groups(model, context, groups, report, evidence, task_replies, supplemental_ids,
                        claim_prompt, final_prompt, condition_locations, substantive, reused,
                        checked_batches, rechecking, follow_ups):
    """Check provenance and actual excerpts independently, then audit cross-batch meaning."""
    count = len(groups)
    schema = SupplementBatchDecision if supplemental_ids else BatchDecision
    candidate = "\n<Candidate report>\n" + report + "\n</Candidate report>"

    prompt = claim_prompt + (
        "\n本次只核验本批 Claims to check 里的断言，保留原编号。整稿仅供理解上下文。"
        "遗漏、全文矛盾、条件和任务覆盖由最后一步单独检查。不得为本批以外的断言提供依据或修正。"
    )

    def batch_input(claims, selected):
        # Compare the actual windows, including source IDs and absolute offsets.
        # The report and task replies are fixed for this one archive lookup.
        return (prompt, claims, supplemental_ids,
                [(i, evidence["sources"][i - 1]) for i in sorted(selected)])

    def content(view, claims, selected):
        return (indexed_evidence_context(view, selected) + candidate + "\n<Claims to check>\n"
                + json.dumps(claims, ensure_ascii=False) + "\n</Claims to check>")

    views = {}
    if rechecking:
        # Each changed batch may need both a claim and an excerpt read.
        # Reserve the final consistency read even if the first audit failed
        # before reaching it. The source selection has already been checked.
        required = 2 * count + 1
        for index, (claims, selected) in enumerate(groups, 1):
            if index not in checked_batches:
                continue
            original, previous, claim_key, excerpt_key = checked_batches[index]
            if original != batch_input(claims, selected):
                continue
            if previous["missing_source_text"] != evidence["missing_source_text"]:
                # Older runs may already have reviewed the expanded view.
                # Keep those findings, including rejections, on recovery.
                _, key = _review_input(schema, prompt, content(evidence, claims, selected))
                if context.saved_step(key) is not None:
                    required -= 1  # The corresponding excerpt may still be missing.
                    continue
            if context.saved_step(claim_key) is not None and (
                    not excerpt_key or context.saved_step(excerpt_key) is not None):
                views[index] = previous
                required -= 2
        if not context.can_review(required):
            return None

    async def check(index, claims, selected):
        ids = {row["claim_id"] for row in claims}
        call = ReviewCall(context.progress, "claim_review", index, count)
        decision, raw, finish = await read_review_json(
            model, schema, prompt, content(views.get(index, evidence), claims, selected), context,
            repair_missing_correction=bool(supplemental_ids), call=call, claim_evidence=evidence,
        )
        if decision.passed != (not decision.issues):
            raise ReportReviewFormatError(raw, finish, ["inconsistent_decision"])
        if any(decision.passed or gap.claim_id not in ids or gap.source_id not in selected
               for gap in decision.evidence_gaps):
            raise ReportReviewFormatError(raw, finish, ["invalid_evidence_gap"])
        if correction := getattr(decision, "supplemental_correction", None):
            if (decision.passed or correction.claim_id not in ids or not correction.correction.strip()
                    or correction.source.source_id not in supplemental_ids):
                raise ReportReviewFormatError(raw, finish, ["invalid_supplemental_correction"])
            source_anchor(correction.source, evidence, raw, finish)
        if not decision.passed:
            if len(decision.issue_claim_ids) != len(decision.issues) or not set(decision.issue_claim_ids) <= ids | {0}:
                decision.issue_claim_ids = [0] * len(decision.issues)
            context.save_step(call)
            return decision, [], {}

        if any(p.source_id not in selected for item in decision.support for p in item.evidence):
            raise ReportReviewFormatError(raw, finish, ["invalid_source_range"])
        proof = anchored_support(decision, claims, evidence, raw, finish, task_replies=task_replies)
        for claim, item in zip(claims, proof):
            if not item["evidence"] and not item.get("task_replies"):
                decision.issues.append(f"断言 {item['claim_id']} 缺少网页原文或已受理的用户补答支持。")
            elif item.get("task_replies") and (
                    item["evidence"] or re.search(r"\[\d{1,3}\]", claim["text"]) or extract_urls(claim["text"])):
                decision.issues.append(f"断言 {item['claim_id']} 同时关联用户补答和网页，请分开表述。")
        if decision.issues:
            decision.passed = False
            decision.issue_claim_ids = [0] * len(decision.issues)
            call.emit("failed", reason="validation")
            return decision, [], {}

        context.save_step(call, checked=[item["claim_id"] for item in proof if item.get("task_replies")])
        rejected = release_decision_excerpt_issues(claims, proof, evidence, complete=True)
        notes = {"warnings": decision.warnings, "suggestions": decision.suggestions}
        excerpt_call = ReviewCall(context.progress, "excerpt_review", index, count)
        rejected.update(await review_source_excerpts(
            model, claims, proof, evidence, context, notes,
            call=excerpt_call,
        ))
        if rejected:
            decision.passed = False
            decision.issues = list(rejected.values())
            decision.issue_claim_ids = list(rejected)
        elif not rechecking and context.saved_step:
            checked_batches[index] = batch_input(claims, selected), evidence, call.cache_key, excerpt_call.cache_key
        return decision, proof, rejected

    results = await run_batches(groups, check)
    decisions = [d for d, _, _ in results]
    proof = sorted((item for _, rows, _ in results for item in rows), key=lambda r: r["claim_id"])
    rejected = {cid for _, _, errors in results for cid in errors}
    if any(not d.passed for d in decisions):
        issues = [issue for d in decisions for issue in d.issues]
        positions = [cid for d in decisions for cid in d.issue_claim_ids]
        correction = next((d.supplemental_correction for d in decisions
                           if getattr(d, "supplemental_correction", None)), None)
        fields = dict(passed=False, issues=issues[:12], issue_claim_ids=positions if len(issues) <= 12 else [0] * 12,
                      warnings=_merge_notes(decisions, "warnings"), suggestions=_merge_notes(decisions, "suggestions"),
                      evidence_gaps=[gap for d in decisions for gap in d.evidence_gaps][:12])
        decision = (SupplementReviewDecision(**fields, supplemental_correction=correction) if correction
                    else GroundedReviewDecision(**fields))
        extra = {}
        if rejected:
            extra["rejected_source_support"] = [item for item in proof if item["claim_id"] in rejected]
        if proof:
            extra["verified_claim_support"] = [item for item in proof if item["claim_id"] not in rejected
                                               and item["evidence"]]
        return decision, "", "stop", [], extra

    # The final reader receives the actual claim -> source bindings. It must not
    # replace the independent evidence checks or invent another set of anchors.
    source_ids = {(s["url"], s["body_sha256"]): i for i, s in enumerate(evidence["sources"], 1)}
    verified = {
        item["claim_id"]: [source_ids[a["url"], a["body_sha256"]] for a in item["evidence"]]
        for item in [*proof, *reused.values()]
    }
    if set(verified) != {c["claim_id"] for c in substantive}:
        raise ReportReviewFormatError("", "stop", ["incomplete_claim_support"])
    used = {n for ids in verified.values() for n in ids}
    source_urls = {i: item["url"] for i, item in enumerate(evidence["sources"], 1) if i in used}
    if follow_ups:
        eligible = {}
        for cid, sources in sorted(verified.items()):
            for task in sorted({task for n in sources for task in follow_ups.get(n, [])}):
                eligible.setdefault(task, []).append(cid)
        final_prompt += (
            "\n各 follow_up_task_id 实际参与取证且已通过核验的断言编号如下。"
            "逐项检查原失败范围。确认补齐时，task_coverage 的 claim_ids 仅从该任务下选取有代表性的编号，"
            "包括复用的断言。列表只证明来源归属，不能单独证明覆盖。\n" + json.dumps(eligible)
        )
    decision, raw, finish = await read_review_json(
        model, ConsistencyDecision, final_prompt + (
            "\n分批断言与实际引用已复核。最终检查全文自洽、跨段矛盾、遗漏、用户问题、条件及任务覆盖。"
            "Verified sources 是断言编号到已核验 Source 编号的映射，空列表表示用户补答。"
            "Source URLs 按同一编号列出实际出处。不得扩大各项依据或以任务标题新增要求。"
            "各断言的摘录已独立逐项核查，本步仅判断整稿是否满足原始用户问题和条件，不重新选择来源行。"
            "若整稿存在严重问题，写入 issues，issue_claim_ids 按断言原编号一一定位，全文问题填 0。"
            "只输出 schema 定义的字段。不要输出 support 或 evidence_gaps。"
        ), candidate + "\n<Claims to check>\n" + json.dumps(substantive, ensure_ascii=False)
        + "\n</Claims to check>\n<Source decision conditions>\n" + json.dumps(condition_locations, ensure_ascii=False)
        + "\n</Source decision conditions>\n<Verified sources>\n" + json.dumps(verified)
        + "\n</Verified sources>\n<Source URLs>\n" + json.dumps(source_urls, ensure_ascii=False)
        + "\n</Source URLs>", context, evidence_identity=[proof, reused],
    )
    decision.warnings = _merge_notes([decision, *decisions], "warnings")
    decision.suggestions = _merge_notes([decision, *decisions], "suggestions")
    combined = GroundedReviewDecision(**decision.model_dump(), support=[
        item for d in decisions for item in d.support
    ])
    return combined, raw, finish, proof, {}


async def _audit_candidate(model, state, report, evidence, context, supplement, *, checked_batches, rechecking=False):
    independent = report_evidence(state)
    task_replies = state.get("_report_task_replies", [])
    public_grounded = bool(state.get("source_evidence"))
    grounded = public_grounded or bool(task_replies)
    original = report_claims(report) if grounded else []
    links = inline_labels(report, original)
    claims = [dict(row) for row in original]
    for label, target in links.items():
        # Include the complete label in both semantic and excerpt checks.
        # The original ID remains stable for edits, replay and citations.
        claims[target - 1]["text"] = original[label - 1]["text"] + " " + original[target - 1]["text"]
    repair = state.get("_claim_repair")
    reused = repair.reusable(report, claims, evidence) if repair else {}
    for label in links:
        reused.pop(label, None)
    # ClaimRevision.reusable checks the combined heading + text hash and
    # every original anchor. Keep that exact proof immutable in the prior review.
    reused = {cid: dict(item) for cid, item in reused.items()}
    notes = {row["claim_id"]: {
        "claim_id": row["claim_id"], "claim_sha256": hashlib.sha256(row["text"].encode()).hexdigest(),
        "scope_note": True, "evidence": [],
    } for row in claims if is_scope_note(row["text"])}
    for label, target in links.items():
        notes[label] = {"claim_id": label, "claim_sha256": hashlib.sha256(original[label - 1]["text"].encode()).hexdigest(),
                        "heading_for": target, "evidence": []}
    substantive = [claim for claim in claims if claim["claim_id"] not in notes]
    if notes and not substantive:
        return {"passed": False, "issues": ["报告只有范围声明，尚未回答用户问题。"], "issue_claim_ids": [0]}
    pending = [claim for claim in substantive if claim["claim_id"] not in reused]
    context.progress = ReviewProgress(len(substantive), started=context.started)
    context.progress.checked.update(reused)
    schema = GroundedReviewDecision if grounded else ReviewDecision
    supplemental_ids = [
        index for index, item in enumerate(evidence["sources"], 1)
        if supplement and (item["url"], item["body_sha256"]) == (supplement["url"], supplement["body_sha256"])
    ]
    groups = []
    if len(pending) > BATCH_SIZE or (pending and reused and len(substantive) > BATCH_SIZE):
        groups = plan_batches(pending, _numbered_sources(report), evidence["sources"], supplemental_ids)
        # A long draft with a single outstanding batch still has a separate
        # consistency step. Use the maximum across drafts, never their sum.
        context.batch_allowance = max(context.batch_allowance, 2 * len(groups))
    elif rechecking:
        budget = 1 + int(not context.excerpts_reviewed)
        if not context.can_review(budget):
            return None
    conditions = await select_source_conditions(model, state, independent, context) if public_grounded else []
    # Line numbers in the independent selection need not match the candidate's view.
    condition_records = [{
        "condition_id": index, "condition": item.condition,
        "kind": "substantive_prerequisite" if index <= context.prerequisite_count else "decision_condition",
        "source": source_anchor(item.source, independent, "", None),
    } for index, item in enumerate(conditions, 1)]
    condition_locations = [
        {**item, "source_excerpt": source_excerpt(item["source"], independent)}
        for item in condition_records
    ]
    prompt = (
        "逐句核对候选报告与实际来源，尤其检查建议、总结和重复出现的数字是否丢掉了限定。"
        "每条公开断言都必须由限定网页来源支持，不能用自身知识填补。固定版本中的未来预期"
        "必须明确是该版本文档当时的预期，不得写成今天的预告；风险条件和适用范围不得强化。"
        "同时检查用户要求的重要限定是否遗漏、编号引用及证据不足说明。不要估算字数，程序另行计数。"
        "只将改变事实含义、决策条件或用户核心要求的实质问题列为严重错误。"
        "核验对象是报告已有断言和用户明确要求，不是要求短报告覆盖整篇资料。"
        "按每个子任务指定的对象与版本分别核对，不得因其他子任务使用不同版本而拒绝准确的限定结论。"
        "未写入报告且用户未要求的 API 示例、平台细节和构建步骤，不得单独列为遗漏。"
        "但影响报告结论的条件、例外，以及用户所问操作在限定来源中的证据缺口必须检查。"
        "每条问题引用候选稿短语并说明与来源的实质差异；不要只要求增加细节。"
        "逐项区分接口或指标的检测对象，不得把能力、配置和当前运行状态混为同一判断。"
        "检查建议中的实质适配和安全审查前提；仅声明支持、成功构建或性能测试不能代替来源要求的审查。"
        "支持关系允许忠实释义和谨慎的逻辑推论，不要求逐字照抄；已明确标注的条件性建议"
        "可以不是来源原话。不得误报候选稿中已经明确保留的限定或已解决的问题。"
        "按整篇上下文判断建议是否已标注、限定是否清楚，不要求每句话重复标签；"
        "但独立重述的数量、保证或适用条件不能与前文限定矛盾。"
        + decision_claim_checks
        + "只返回符合下方 schema 的完整 JSON。"
        "通过时 issues 必须为空。不要重写报告，不输出推理。"
        + evidence_fidelity_instructions + report_requirements_context(state)
        + REVIEW_LEVELS
    )
    if grounded:
        prompt += (
            "每项严重问题须在 issue_claim_ids 同一位置给出待修订 claim_id。需新增断言、改动来源表、"
            "删除整句或跨断言调整的全局问题填 0。不得用来源编号代替断言编号。"
            "同一实质问题仅保留最高级别，不在 warnings 或 suggestions 中重复。"
            "\n必须逐项核对 Claims to check 中全部编号断言，再检查结论是否遗漏来源中的重要前提。"
            "通过时 support 必须逐一列出每个 claim_id。对公开断言填写 evidence：source_id、start_line、end_line；"
            "source_id 对应 Source 编号，行号包含起止行，只能选择实际提供的行。程序据此提取原文。"
            "选取足以核对条件、例外和时间属性的最小完整原文范围，不要只指向相同名词。"
            "核对某版本已进入某阶段时，分别找到批准或实施、适用版本及阶段含义，必要时选取多段。"
            "若所依据的提案正文提供状态、适用版本和接受决定，实际摘录必须包含这些原文。"
            "引用目标的标题和提案计划不能代替上述实际原文。"
            "建议和证据缺口也要列出据以判断的相关原文；格式标题与其后的断言一起核对。"
            "若原文不能支持报告的完整含义，或建议漏掉实质前提，应 passed=false 并在 issues 中指出；"
            "拒绝时 support 可以为空。只输出来源位置与实质问题，不输出思考过程。"
            "来源列举多个对象时，报告可以只选其中与任务相关的对象，不必复述整个集合。"
            "未写入报告、也未被用户要求的未来计划不得反向要求添加。issues 不得包含你已判为可接受的条目。"
        )
    if task_replies:
        prompt += (
            "\n每项断言只能使用一种类型的依据。用户独有事实只填写对应的 task_reply_ids，"
            "evidence 填空数组，正文该句也不加网页编号或链接。"
            "公开事实只填写网页 evidence，不能用用户提出的待核实说法作为证据。"
            "如果正文把用户独有事实和公开事实写在同一项断言中，应拒绝该稿并要求分开表述。"
            "发现归因问题后仍检查其余公开断言，集中指出本稿的独立证据缺口。"
            "逐条独立比对用户补答和原始要求，若用户事实未明确写出或公开核实漏掉补答指定的实质限定，必须拒绝。"
        )
    if public_grounded:
        prompt += (
            "若因可见原文缺少依据而拒绝，除 issues 外，必须在 evidence_gaps 逐项给出 claim_id 和"
            "对应原文的 Source 编号 source_id（不是报告引用编号），供程序回查已保存原文。"
            "已明确与原文矛盾的事实或一般问题不要列入 evidence_gaps。通过时该列表必须为空。"
        )
        cited = set(extract_urls(report))
        omitted = []
        for item in state.get("_writer_ranges") or independent["sources"]:
            if item["url"] not in cited:
                continue
            if not any(row["url"] == item["url"] and row["body_sha256"] == item["body_sha256"]
                       and row["start"] <= item["start"] and row["end"] >= item["end"]
                       for row in evidence["sources"]):
                omitted.append({key: item[key] for key in ("url", "body_sha256", "start", "end")})
        if omitted:
            prompt += (
                "\n下列写作摘录未能完整纳入本次审核。若对应断言缺少可见依据，仍须拒绝并标明"
                "‘审核摘录不足’，不得仅据缺失推定整页原文不支持。\n" + json.dumps(omitted, ensure_ascii=False)
            )
    claim_prompt = prompt
    if groups:
        prompt = (
            "你负责最终整稿核验。根据用户原始范围、已逐条复核的断言与出处、独立条件及其实际摘录，"
            "检查跨段矛盾和重要遗漏、建议与前提是否一致、结论是否回答用户问题。"
            "分批检查已经逐项核对原文，本步不重复附上所有页面，不因未重复提供页面而判定缺证。"
            "若发现实质冲突仍须拒绝。用户补答与公开事实各按自己的依据判断。"
            "不估算字数，不重写稿件。只输出符合 schema 的 JSON。"
            + evidence_fidelity_instructions + report_requirements_context(state) + REVIEW_LEVELS
        )
    if public_grounded:
        prompt += (
            "\n另逐一核对 Source decision conditions，这些是未看候选稿时从原文独立选出的条件。"
            "每项相邻的 source_excerpt 是程序从实际原文提取的内容；概括若漏了触发条件或例外，以原文为准。"
            "不能只核对报告已经写出的断言而遗漏整条决策前提。通过时 condition_coverage 须覆盖所有 condition_id，"
            "用 claim_ids 指向报告实际保留该前提的断言。仅有声明、标记或性能验证不得算作实质安全审查。"
            "标为 substantive_prerequisite 的条件单独核对；报告只提到支持声明或形式性步骤时，这项仍未覆盖。"
            "按整个段落判断覆盖，允许忠实合并与条件性推断，不要求照抄术语或每句话重复前提。"
            "短比较报告对实质适配和安全审查的准确概括，可以覆盖相应底层实现约束，"
            "不必展开接口调用、内存管理或构建教程；只有报告保留了对应细节断言时才逐项检查那些细节。"
            "选择结果也是待核对的数据；若某条件与来源不符或确实不适用于原始要求和报告，"
            "可留下空 claim_ids 并用 not_applicable_reason 简短说明；缺失的重要前提不能用不适用来代替。"
            "如果是用户未问、报告也未作断言的相邻主题，或条件只适用于另一个任务的版本，必须判为不适用。"
            "有适用而未覆盖的条件必须拒绝，并指出缺少什么及依据的来源位置。"
        )
    candidates = coverage_candidates(state) if public_grounded else []
    by_source = {}
    if candidates:
        eligible_ids = {pair["follow_up_task_id"] for pair in candidates}
        consumers = {(item["url"], item["body_sha256"]): sorted({
            use["consumer_task_id"] for use in item.get("task_uses", [])
            if use["consumer_task_id"] in eligible_ids and use["consumer_turn_id"] == state["active_turn_id"]
        }) for item in state["source_evidence"] if item["body_kind"] == "raw_content"}
        by_source = {i: ids for i, item in enumerate(evidence["sources"], 1)
                     if (ids := consumers.get((item["url"], item["body_sha256"])))}
        prompt += (
            "\n先依据 Original user requirements 和原文判断报告。下列任务标题是调度记录，"
            "只用于计算 task_coverage，禁止用来增加审核要求、推断用户点名了任何细节或判定报告不通过。"
            "审核通过时，逐个对照原任务中用户要求的实质范围。仅当后续任务确实补齐该范围时，"
            "在 task_coverage 中填写对应 task_id、follow_up_task_id 和受补查原文支持的 claim_ids。"
            "仅主题相似、仅有缺口说明、部分补齐或不能确认的项均不填写。不要降低报告核验标准。\n"
            + json.dumps(candidates, ensure_ascii=False)
            + "\n每个关联只列该补查直接支持的代表性断言。Source 编号对应的补查任务 ID 如下。\n"
            + json.dumps(by_source)
            + "\n任务关联不能确认时只需省略该关联。缺失的用户要求必须能在用户原话或已受理补答中指出。"
        )
    if links:
        prompt += (
            f"\n行内标题编号与正文编号的对应关系为 {links}。标题已合入对应正文，"
            "请连同标题中的事实一起核对，只按正文编号提供依据。不单独给标题填写 support 或 condition_coverage。"
        )
    if scope_ids := sorted(set(notes) - links.keys()):
        prompt += (
            f"\n编号 {scope_ids} 是只说明本报告不作哪些比较的范围声明。它们没有对外部世界作事实断言，"
            "不填写 support，也不得用来证明任何来源条件或补查任务。仍须判断全文是否回答用户的核心问题。"
            "不得借范围声明回避用户要求的比较，也不得把它解释为外部不存在任何对照研究。"
        )
    if repair:
        prompt += (
            f"\n本次只修订断言 {sorted(repair.spans)}。请优先核对改动是否解决原问题，并检查整稿是否自洽、"
            "是否满足用户要求、引用和适用条件。已由程序复核且未变的断言编号为"
            f" {sorted(reused)}。"
            "如改动与未变内容冲突仍须拒绝。condition_coverage 和 task_coverage 按全部原编号核对。"
        )
        if not groups:
            prompt += "support 仅填写 Claims to check 列出的编号，保留原编号。"
    if context.excerpts_reviewed and not groups:
        prompt += (
            "\n前稿已执行独立摘录核查。本稿逐条先摘录再核验。"
            "每项网页 evidence 必须同时给出完整逐字 quote 和对应行范围。"
            "每段 quote 从同一来源连续抄录，保留正文和段内换行，不加行号、引号或省略符。"
            "检查每项断言是否由它自己的 quote 共同支持，再决定是否通过。"
            "若断言说某个版本已经达到一个阶段，摘录须同时证明阶段已生效、适用版本以及该阶段的实际含义。"
            "提案的预计时间和链接标题不能证明已生效的状态或其性质。"
            "只有保留在 quote 中的内容可以作为实质依据。不得添加没有证据的限定或结论。"
        )
    final_prompt = prompt
    if supplemental_ids:
        schema = SupplementReviewDecision
        supplement_prompt = (
            f"\n本次补充证据的 Source 编号为 {supplemental_ids}。必须输出 supplemental_correction 字段。"
            "仅当这段新原文直接纠正原稿中一条实质错误，"
            "或直接填补原稿明确写出的证据缺口时，将 passed 设为 false，在 issues 记录原因，"
            "并填写 supplemental_correction，给出该条 claim_id、correction 和新原文中的 source 行范围。"
            "仅在 issues 中写出错误或引文不算给出了可执行修正。"
            "例如，一个明确的修正写成 supplemental_correction={\"claim_id\":2,\"correction\":\"修正后的断言\","
            "\"source\":{\"source_id\":1,\"start_line\":2,\"end_line\":3}}。示例编号及行号不能用作证据。"
            "原稿本来正确、新原文无关或仍不足以给出明确修正时，supplemental_correction 填 null。"
        )
        prompt += supplement_prompt
        claim_prompt += supplement_prompt
    # Reuse the shared JSON instructions without adding fallback model calls or
    # forced tools, which conflict with some providers' thinking modes.
    extra = {}
    if groups:
        batch_result = await _audit_groups(
            model, context, groups, report, evidence, task_replies, supplemental_ids,
            claim_prompt, final_prompt, condition_locations, substantive, reused,
            checked_batches, rechecking, by_source,
        )
        if batch_result is None:
            return None
        decision, raw, finish_reason, batch_proof, extra = batch_result
    else:
        review_input = (
            indexed_evidence_context(evidence)
            + "\n<Candidate report>\n" + report + "\n</Candidate report>"
            + ("\n<Claims to check>\n" + json.dumps(pending, ensure_ascii=False)
               + "\n</Claims to check>\n<Source decision conditions>\n"
               + json.dumps(condition_locations, ensure_ascii=False)
               + "\n</Source decision conditions>" if grounded else "")
        )
        decision, raw, finish_reason = await read_review_json(
            model, schema, prompt, review_input, context, repair_missing_correction=bool(supplemental_ids),
            claim_evidence=evidence if grounded else None,
        )
    excerpt_read = int(public_grounded and not context.excerpts_reviewed)
    if (not groups and pending and decision.passed and not decision.issues and not decision.support
            and context.reads < context.read_limit - excerpt_read):
        context.discard_step()
        decision, raw, finish_reason = await read_review_json(
            model, schema,
            "上一次仅声明通过，未提供任何 support。重新审核同一候选稿。"
            "通过时逐个填齐 claim_id 的依据和适用条件的覆盖。"
            "存在无依据的断言时，返回 passed=false 并在 issues 中指出。\n\n"
            + prompt, review_input, context, claim_evidence=evidence,
        )
    if decision.passed != (not decision.issues):
        raise ReportReviewFormatError(raw, finish_reason, ["inconsistent_decision"])
    for gap in getattr(decision, "evidence_gaps", []):
        if decision.passed or gap.source_id > len(evidence["sources"]) or gap.claim_id > len(claims):
            raise ReportReviewFormatError(raw, finish_reason, ["invalid_evidence_gap"])
    result = decision.model_dump(exclude={"support", "condition_coverage", "supplemental_correction", "task_coverage"})
    result.update(extra)
    if groups:
        result["review_batches"] = len(groups)
        if not decision.passed:
            if batch_proof:
                # Only a completed consistency check can flag a new, previously
                # verified claim for a subsequent local edit.
                result["rejection_step"] = "consistency_review"
            # A later local repair still needs the proof chain for all
            # unaffected claims, including those verified on an earlier draft.
            verified = [*reused.values(), *result.get("verified_claim_support", []),
                        *(item for item in batch_proof if item["evidence"])]
            if verified:
                result["verified_claim_support"] = sorted(verified, key=lambda item: item["claim_id"])
    if repair:
        result["repaired_claim_ids"] = list(repair.spans)
        result["reused_claim_ids"] = sorted(reused)
        result["revision_of_report_sha256"] = hashlib.sha256(repair.candidate.encode()).hexdigest()
    if correction := getattr(decision, "supplemental_correction", None):
        if (decision.passed or correction.claim_id > len(claims)
                or correction.source.source_id not in supplemental_ids or not correction.correction.strip()):
            raise ReportReviewFormatError(raw, finish_reason, ["invalid_supplemental_correction"])
        result["supplemental_correction"] = {
            "claim_id": correction.claim_id,
            "claim_sha256": hashlib.sha256(claims[correction.claim_id - 1]["text"].encode()).hexdigest(),
            "correction": correction.correction,
            "source": source_anchor(correction.source, evidence, raw, finish_reason),
        }
    body = re.split(r"\n#+\s*(?:来源|Sources|参考)", report)[0]
    count = len(re.findall(r"[\u4e00-\u9fff]", body))
    result["body_han_count"] = count
    length_issue = None
    if (target := approximate_report_length(state)) is not None:
        lower, upper = round(target * 0.8), round(target * 1.3)
        result["body_han_bounds"] = [lower, upper]
        if not lower <= count <= upper:
            length_issue = f"程序实测正文 {count} 个汉字，用户约 {target} 字的范围为 {lower}–{upper}；请重新规划全文至约 {target} 字，删去重复段落、未要求的 API 名单和示例，保留关键条件。"
    if public_grounded:
        if state.get("_writer_ranges"):
            result["writer_ranges"] = state["_writer_ranges"]
        if omitted:
            result["incomplete_writer_excerpts"] = omitted
        result["source_conditions"] = condition_records
        result["source_prerequisites_absent_reason"] = context.prerequisites_absent_reason
    if grounded and decision.passed:
        # The joined sentence owns the proof for its label. A scope
        # declaration is not a claim about a page or a user reply.
        if notes:
            decision = decision.model_copy(update={"support": [
                row for row in decision.support if row.claim_id not in notes
            ]})
        if groups:
            fresh = batch_proof
        elif pending or decision.support:
            fresh = anchored_support(decision, pending, evidence, raw, finish_reason, task_replies=task_replies)
        else:
            fresh = []
        support = sorted([*fresh, *reused.values(), *notes.values()], key=lambda item: item["claim_id"])
        unsupported = [
            str(item["claim_id"]) for item in fresh if not item["evidence"] and not item.get("task_replies")
        ]
        if unsupported:
            context.discard_step()
            result["passed"] = False
            result["issues"].append(
                f"断言 {'、'.join(unsupported)} 缺少网页原文或已受理的用户补答支持。"
                "请使用可核对的依据改写，或删去无依据的断言并明确仍缺少的信息。"
            )
    if grounded and result["passed"]:
        mixed = [
            str(item["claim_id"])
            for item, claim in zip(support, claims)
            if item.get("task_replies") and (
                item["evidence"] or re.search(r"\[\d{1,3}\]", claim["text"]) or extract_urls(claim["text"])
            )
        ]
        if mixed:
            context.discard_step()
            result["issues"].append(
                f"断言 {'、'.join(mixed)} 同时关联用户补答和网页。"
                "用户独有事实须单独成句并注明来自用户补答，去掉该句的网页编号和链接；"
                "公开事实另句引用网页。已分别写出的两类事实继续保留。"
            )
        if public_grounded and not mixed:
            result["condition_coverage"] = checked_condition_coverage(decision, conditions, substantive, raw, finish_reason)
        if length_issue is None:
            if groups:
                # Both the resolved passages and the independent excerpt review
                # were checked by each batch before the consistency decision.
                context.save_step()
            elif context.excerpts_reviewed:
                result["issues"].extend(bind_revised_excerpts(
                    decision, fresh, evidence, context.rejected_excerpts,
                    verified_excerpts={} if repair else context.verified_excerpts,
                ))
                result["issues"].extend(release_decision_excerpt_issues(claims, support, evidence).values())
            else:
                release_issues = release_decision_excerpt_issues(pending, fresh, evidence, complete=True)
                context.save_step(checked=[item["claim_id"] for item in fresh if item.get("task_replies")])
                rejected = await review_source_excerpts(model, pending, fresh, evidence, context, result)
                for claim_id, issue in release_issues.items():
                    rejected.setdefault(claim_id, issue)
                context.verified_excerpts = {
                    item["claim_sha256"]: item["evidence"] for item in support
                    if item["evidence"] and not item.get("task_replies") and item["claim_id"] not in rejected
                }
                result["issues"].extend(rejected.values())
                if rejected:
                    if not mixed:
                        result["issue_claim_ids"] = list(rejected)
                        result["verified_claim_support"] = [
                            item for item in support if item["claim_id"] not in rejected and item["evidence"]
                        ]
                    result["rejected_source_support"] = [item for item in support if item["claim_id"] in rejected]
                    context.rejected_excerpts = {
                        item["claim_sha256"]: item["evidence"] for item in result["rejected_source_support"]
                    }
            if not result["issues"]:
                for target in links.values():
                    record = support[target - 1]
                    record["group_sha256"] = record["claim_sha256"]
                    record["claim_sha256"] = hashlib.sha256(original[target - 1]["text"].encode()).hexdigest()
                result["source_support"] = support
                if candidates and decision.task_coverage:
                    result["task_coverage"] = verified_coverage(state, candidates, decision.task_coverage, support)
        result["passed"] = not result["issues"]
    if public_grounded:
        result["review_model_reads"] = context.reads
        result["review_requests"] = context.requests
        result["review_transport_retries"] = context.transport_retries
        if context.format_retries:
            result["review_format_retries"] = context.format_retries
    if length_issue:
        result["passed"] = False
        result["issues"].insert(0, length_issue)
    if result["passed"]:
        _check_citation_labels(report, claims, result)
    if grounded and not report_citations_within_sources(report, state.get("sources", [])):
        result["passed"] = False
        result["issues"].insert(0, "报告包含未采用的网址。请改用实际取得且支持相应断言的来源，或删除无据内容。")
    if not result["passed"]:
        if result["issues"] != decision.issues and not result.get("rejected_source_support"):
            # Programmatic failures such as an unconsumed URL or missing
            # proof can require deletion or bibliography changes.
            result["issue_claim_ids"] = [0] * len(result["issues"])
            if (grounded and decision.passed and len(result["issues"]) == 1 and len(unsupported) == 1
                    and narrow_comparison(claims[int(unsupported[0]) - 1]["text"])):
                result["issue_claim_ids"] = [int(unsupported[0])]
        if len(result["issues"]) > 12:
            result["issue_claim_ids"] = [0] * 12
        result.pop("task_coverage", None)
        result.pop("source_support", None)
        result["issues"] = result["issues"][:12]
    context.save_step(checked=[c["claim_id"] for c in pending] if decision.passed else ())
    return result


def revision_messages(messages, report, decision, state):
    feedback = {"candidate": report, "issues": [*decision["issues"], *decision.get("warnings", [])]}
    for key in ("body_han_count", "body_han_bounds", "source_conditions"):
        if key in decision:
            feedback[key] = decision[key]
    correction = decision.get("supplemental_correction")
    if decision.get("source_conditions"):
        evidence = report_evidence(state)
        if state.get("_writer_ranges") and not restore_source_conditions(decision, evidence):
            # Never feed stale quotes back to a writer. The review will
            # independently reselect the full set of conditions.
            feedback.pop("source_conditions")
        else:
            feedback["source_conditions"] = [{**item, "source_excerpt": source_excerpt(item["source"], evidence)}
                                             for item in decision["source_conditions"]]
    if correction:
        evidence = report_evidence(state, report)
        feedback["supplemental_correction"] = {
            **correction, "source_excerpt": source_excerpt(correction["source"], evidence),
        }
    editing_scope = (
        "保留原稿有据的关键结论和用户指定的结构。删去非必要细节，特别是与选型无关的版本史。"
        "逐处复查受影响的数字、表格和结论，保留单位、统计周期、比较基线与适用对象。"
        "口径不同或不明时分列说明，不因价格或名称相近就等同。"
        "引用建议时保留触发条件和原本要做的选择，不扩大建议目的。"
        "无法核实的细节删去或明确标为未知，不用新的推测替代。"
    )
    if correction:
        editing_scope += (
            "用补充原文纠正指定断言并引用其来源 URL。按原要求保持正文的结论数量。"
            "引用只在句末标号，所有来源仅在正文末尾的一个 ### 来源 小节列出。"
            "来源表只写编号、标题和链接。用户只要求简短事实时，正文及来源表均不附证据原句。"
        )
    if decision.get("rejected_source_support"):
        editing_scope += (
            "补足公开断言证据时，把适用对象、版本和原文证实的状态写在同一句。"
            "若涉及已生效的阶段，核对原文的版本、批准或实施说明，以及该阶段的实际含义。"
        )
    target = approximate_report_length(state)
    count = decision.get("body_han_count")
    if not correction and state.get("_writer_ranges") and target is None:
        editing_scope += (
            "用户未要求保留原结构或篇幅时，不沿用冗长原稿的重复清单。"
            "比较类回答每个用户明确维度只写一至两句，通常用约 800–1200 汉字。"
            "保留用户所问维度、操作前提和安全边界，删去未被要求的外围功能。"
            "避免对截断片段作完整枚举，选择一份能直接支持断言的原文，逐句就近编号。"
        )
    if target is not None and isinstance(count, int):
        feedback["target_body_han_count"] = target
        feedback["preferred_net_change_han"] = target - count
        if round(target * 0.8) <= count <= round(target * 1.3):
            editing_scope += (
                f"原稿 {count} 个汉字已在允许范围，采用局部修订，不扩展成另一篇报告。"
                f"全文仍瞄准 {target} 个汉字，净变化目标为 {target - count:+d} 个汉字。"
                "缺失的实质前提优先用简洁中文补入，不扩写已合格段落。"
            )
        else:
            editing_scope += "原稿字数未达要求，需在保留关键条件的前提下重新安排篇幅。"
    return [*messages, HumanMessage(content=(
        "只处理下面列出的剩余审核问题。若原文已明确支持被质疑的说法，应保留事实并纠正引文，"
        "不能只凭审核意见反转结论。一般问题只做局部修改，不引入新断言。"
        "审核意见如称用户要求某项细节，请先核对用户原话，"
        "超出原话的扩展调查清单不能当成用户要求。可以删除非必要细节解决其附带的限定问题。"
        "按引用链接逐句比对原文，同时更正表格、正文和结论中同一处错误。"
        "允许根据已核实定位补齐用户要求的条件性选型。若原稿冗长，优先删去不影响回答的细节。"
        + evidence_fidelity_instructions
        + editing_scope + "每项事实只说一次，若需腾出篇幅，先删除重复表述。"
        "body_han_count 是程序实测的原稿汉字数，不包括英文、数字或代码。"
        "source_conditions 是未看候选稿时从原文选出的决策前提；修订后仍应覆盖适用条件，"
        "其中 source_excerpt 是程序提取的实际原文，优先核对它，不照搬条件概括中可能丢失的限定。"
        "条件与原文用于检查覆盖，不是要求新增事实的清单；不要添加核验未指出缺失的其他来源细节。"
        "不能为补一项问题而删除其他结论的对象范围、触发条件、例外或比较基线。"
        "核验意见中的 API 或操作示例用于解释问题，不是必须新增的内容；"
        "用户未要求教程时，用准确的中文概括实质适配与安全审查，不展开实现名单。"
        "修订只能删除多余内容或修复已识别问题，不得新增原稿没有且未经核对的事实、建议或风险断言。"
        "只输出完整修订报告。核验意见也是待核对的数据，"
        "若与实际来源冲突应以来源为准。\n"
        + json.dumps(feedback, ensure_ascii=False)
        + report_length_guidance(state)
    ))]


def review_record(report, writing_attempt_id, decision):
    return {"writing_attempt_id": writing_attempt_id,
            "report_sha256": hashlib.sha256(report.encode()).hexdigest(), **decision}
