import { z } from 'zod'
import type { GraphValues, LiveResearch, ReportReviewResult, SubmissionReceipt } from './liveSchema'
import type { ConfirmedReport } from './reportDelivery'
import { lightReportSummary } from './lightReportReview'

const reportActions = new Set([
  'retry_report_review',
  'revise_report',
  'add_report_evidence',
  'retry_report_generation',
])

/** New report actions use the fresh receipt; accepted-command resumes use its checkpoint. */
export function reportRecoveryMatchesReading(
  receipt: SubmissionReceipt,
  readingSha256: string | undefined,
  hasSavedVersions = false,
  displayed?: SubmissionReceipt,
) {
  if (!reportActions.has(receipt.recovery.reason)) return true
  const selection = receipt.report_selection
  if (
    displayed &&
    selection?.action_report_sha256 !== displayed.report_selection?.action_report_sha256
  )
    return false
  if (!selection)
    return (
      !hasSavedVersions &&
      !receipt.report_versions?.length &&
      (!readingSha256 ||
        !receipt.recovery.report_sha256 ||
        readingSha256 === receipt.recovery.report_sha256)
    )
  const authorized = selection.action_report_sha256
  return (
    !!authorized &&
    readingSha256 === authorized &&
    (!receipt.recovery.report_sha256 || receipt.recovery.report_sha256 === authorized)
  )
}

type SavedVersion = NonNullable<LiveResearch['reportVersions']>[number]
type VersionIdentity = Pick<SavedVersion, 'research_id' | 'run_id' | 'turn_id' | 'attempt_id'>
export type ReportVersionOwner = {
  turns: LiveResearch['turns']
  attempts?: SubmissionReceipt['attempts']
  runId: string
  turnId: string
  attemptId: string
}

function identityRank(identity: VersionIdentity, owner: ReportVersionOwner) {
  const turnIndex = owner.turns.findIndex((turn) => turn.id === identity.turn_id)
  if (turnIndex < 0) return undefined
  const attemptIndex = owner.attempts?.findIndex(
    (attempt) => attempt.run_id === identity.run_id && attempt.attempt_id === identity.attempt_id,
  )
  if (turnIndex === owner.turns.length - 1 && attemptIndex !== undefined && attemptIndex >= 0)
    return [turnIndex, attemptIndex] as const
  if (
    identity.turn_id === owner.turnId &&
    identity.run_id === owner.runId &&
    identity.attempt_id === owner.attemptId
  )
    return [turnIndex, owner.attempts?.length ?? 0] as const
  if (
    owner.turns[turnIndex].runId === identity.run_id &&
    (turnIndex < owner.turns.length - 1 || !owner.attempts?.length)
  )
    return [turnIndex, 0] as const
  return undefined
}

function olderIdentity(
  incoming: VersionIdentity,
  current: VersionIdentity,
  owner: ReportVersionOwner,
) {
  const next = identityRank(incoming, owner)
  const previous = identityRank(current, owner)
  return (
    !next ||
    (previous && (next[0] < previous[0] || (next[0] === previous[0] && next[1] < previous[1])))
  )
}

export function reportReviewMatchesOwner(
  review: ReportReviewResult | undefined,
  owner: { research_id: string; run_id?: string; turn_id?: string; attempt_id?: string },
) {
  return (
    !!review &&
    (['research_id', 'run_id', 'turn_id', 'attempt_id'] as const).every(
      (key) => review[key] === undefined || review[key] === owner[key],
    )
  )
}

/** An invalid terminal slot cannot silently select an earlier successful audit. */
export function selectReportReview(
  reviews: GraphValues['report_reviews'],
  fallback: readonly (ReportReviewResult | undefined)[],
  matches: (review: ReportReviewResult) => boolean,
) {
  const latest = reviews?.length ? reviews.at(-1) : fallback[0]
  if (
    (reviews?.length && latest === undefined) ||
    (latest &&
      (['research_id', 'run_id', 'turn_id', 'attempt_id'] as const).some(
        (key) => latest[key] === null,
      ))
  )
    return undefined
  return (
    [...(reviews ?? [])].reverse().find((review) => !!review && matches(review)) ??
    fallback.find((review) => !!review && matches(review))
  )
}

export function reportReviewMatchesVersion(
  review: ReportReviewResult | undefined,
  version: VersionIdentity & Pick<SavedVersion, 'writing_attempt_id' | 'report_sha256'>,
) {
  return (
    !!review &&
    review.report_sha256 === version.report_sha256 &&
    review.writing_attempt_id === version.writing_attempt_id &&
    reportReviewMatchesOwner(review, version)
  )
}

/** Unidentified terminal slots only invalidate the currently accepted owner's manuscript. */
export function selectReportVersionReview(
  version: VersionIdentity &
    Pick<SavedVersion, 'writing_attempt_id' | 'report_sha256' | 'review'> &
    Partial<Pick<SavedVersion, 'review_history'>>,
  reviews: GraphValues['report_reviews'],
  owner: { research_id: string; run_id?: string; turn_id?: string; attempt_id?: string },
) {
  const latest = reviews?.at(-1)
  const keys = ['research_id', 'run_id', 'turn_id', 'attempt_id'] as const
  const related = latest
    ? latest.report_sha256 === version.report_sha256 &&
      latest.writing_attempt_id === version.writing_attempt_id &&
      keys.every((key) => latest[key] == null || latest[key] === version[key])
    : keys.every((key) => owner[key] === version[key])
  if (version.review_history?.length && version.review_history.at(-1) === undefined) return
  const latestSaved = version.review_history?.at(-1) ?? version.review
  return selectReportReview(
    reviews?.length && related ? [latest] : undefined,
    [latestSaved],
    (review) => {
      if (!reportReviewMatchesVersion(review, version)) return false
      if (keys.every((key) => review[key] !== undefined)) return true
      // A legacy decision cannot prove that an old approval is newer than
      // this version's unavailable, rejected or unconfirmed result.
      return !(
        (version.review?.status === 'unavailable' && review.status !== 'unavailable') ||
        (review.status === 'completed' &&
          review.passed &&
          !(version.review?.status === 'completed' && version.review.passed))
      )
    },
  )
}

/** Missing remote archives cannot delete readable local copies or grant execution. */
export function mergeReportVersions(
  current: LiveResearch['reportVersions'],
  incoming: GraphValues['report_versions'],
  researchId: string,
  owner?: ReportVersionOwner,
) {
  if (current === undefined && incoming === undefined) return undefined
  const versions = new Map<string, SavedVersion>()
  for (const version of current ?? []) {
    if (version.research_id === researchId && version.version_id === version.report_sha256)
      versions.set(version.report_sha256, version)
  }
  for (const version of incoming ?? []) {
    if (version.research_id !== researchId || version.version_id !== version.report_sha256) continue
    const saved = versions.get(version.report_sha256)
    if (owner && (!identityRank(version, owner) || (saved && olderIdentity(version, saved, owner))))
      continue
    // A reference can only reuse this manuscript's body. Conflicting remote text
    // cannot replace an already saved copy; reading still independently verifies SHA.
    const text = saved?.text ?? version.text
    if (!text) continue
    const review = reportReviewMatchesVersion(version.review, version) ? version.review : undefined
    const previousHistory = saved?.review_history
    const history =
      version.review_history ??
      (review
        ? appendReviewHistory({ ...version, text, review_history: previousHistory }, review)
        : Object.hasOwn(version, 'review')
          ? [...(previousHistory ?? []), undefined]
          : previousHistory)
    versions.set(version.report_sha256, {
      ...version,
      text,
      review,
      report_review_summary:
        version.report_review_summary ??
        (version.review === undefined && saved?.writing_attempt_id === version.writing_attempt_id
          ? saved.report_review_summary
          : undefined),
      review_history: history,
      revision_progress:
        version.revision_progress ??
        (saved?.writing_attempt_id === version.writing_attempt_id
          ? saved.revision_progress
          : undefined),
    })
  }
  return [...versions.values()]
}

function appendReviewHistory(version: SavedVersion, review: ReportReviewResult) {
  const history = version.review_history ?? (version.review ? [version.review] : [])
  const attempt = (item: ReportReviewResult) =>
    ('report_review_summary' in item ? item.report_review_summary?.review_attempt_id : undefined) ??
    ('review_attempt_id' in item ? item.review_attempt_id : undefined)
  const index = history.findIndex(
    (item) =>
      !!item &&
      item.report_sha256 === review.report_sha256 &&
      item.writing_attempt_id === review.writing_attempt_id &&
      (['research_id', 'run_id', 'turn_id', 'attempt_id'] as const).every(
        (key) => item[key] === review[key],
      ) &&
      attempt(item) === attempt(review),
  )
  if (index < 0) return [...history, review]
  if (JSON.stringify(history[index]) === JSON.stringify(review)) return history
  return history.map((item, current) => (current === index ? review : item))
}

/** A latest review can outlive its archive; only accepted owners can update its manuscript. */
export function overlayReportReviews(
  versions: LiveResearch['reportVersions'],
  reviews: GraphValues['report_reviews'],
  researchId: string,
  owner: ReportVersionOwner,
) {
  if (!versions?.length || !reviews?.length) return versions
  return versions.map((saved) => {
    let version = saved
    for (const review of reviews) {
      if (!review || review.report_sha256 !== version.report_sha256) continue
      if (review.research_id != null && review.research_id !== researchId) continue
      if (review.research_id && review.run_id && review.turn_id && review.attempt_id) {
        const identity = {
          research_id: review.research_id,
          run_id: review.run_id,
          turn_id: review.turn_id,
          attempt_id: review.attempt_id,
        }
        if (olderIdentity(identity, version, owner)) continue
        version = {
          ...version,
          ...identity,
          writing_attempt_id: review.writing_attempt_id,
          review,
          review_history: appendReviewHistory(version, review),
          report_review_summary:
            'report_review_summary' in review ? review.report_review_summary : undefined,
          report_policy_version:
            'review_strategy' in review && review.review_strategy === 'light'
              ? 2
              : version.report_policy_version,
          revision_progress:
            review.revision_progress ??
            (version.writing_attempt_id === review.writing_attempt_id
              ? version.revision_progress
              : undefined),
          retention_reason: 'latest_same_report_review',
        }
        continue
      }
      // Legacy decisions may reuse an identity already proven by this version.
      if (reportReviewMatchesVersion(review, version)) {
        // A missing owner does not prove that an old positive decision is newer
        // than an unavailable, rejected or unconfirmed decision for this writer.
        if (
          (version.review?.status === 'unavailable' && review.status !== 'unavailable') ||
          (review.status === 'completed' &&
            review.passed &&
            !(version.review?.status === 'completed' && version.review.passed))
        )
          continue
        version = {
          ...version,
          review,
          review_history: appendReviewHistory(version, review),
          report_review_summary:
            'report_review_summary' in review ? review.report_review_summary : undefined,
          revision_progress: review.revision_progress ?? version.revision_progress,
        }
        continue
      }
      const turnIndex = review.turn_id
        ? owner.turns.findIndex((turn) => turn.id === review.turn_id)
        : undefined
      const attemptIndex = review.run_id
        ? owner.attempts?.findIndex(
            (attempt) =>
              attempt.run_id === review.run_id &&
              (review.attempt_id === undefined || attempt.attempt_id === review.attempt_id),
          )
        : undefined
      const previous = identityRank(version, owner)
      if (
        turnIndex === -1 ||
        (review.run_id && attemptIndex === -1 && review.run_id !== owner.runId) ||
        (review.attempt_id &&
          !owner.attempts?.some((attempt) => attempt.attempt_id === review.attempt_id) &&
          review.attempt_id !== owner.attemptId) ||
        (previous && turnIndex !== undefined && turnIndex < previous[0]) ||
        (previous && attemptIndex !== undefined && attemptIndex >= 0 && attemptIndex < previous[1])
      )
        continue
      // Keep the body without inventing the new writer's ownership or borrowing old approval.
      version = {
        ...version,
        review: undefined,
        report_review_summary: undefined,
        revision_progress: undefined,
      }
    }
    const review = selectReportVersionReview(version, reviews, {
      research_id: researchId,
      run_id: owner.runId,
      turn_id: owner.turnId,
      attempt_id: owner.attemptId,
    })
    return review === version.review
      ? version
      : {
          ...version,
          review,
          report_review_summary:
            review && 'report_review_summary' in review ? review.report_review_summary : undefined,
          revision_progress: review
            ? (review.revision_progress ?? version.revision_progress)
            : undefined,
        }
  })
}

const digest = z.string().regex(/^[a-f0-9]{64}$/)
const ids = z.array(z.number().int().min(1).max(160)).max(160)
export const revisionAdviceSchema = z
  .object({
    version: z.literal(1),
    report_sha256: digest,
    action: z.enum(['revise_report', 'supplement', 'review_report', 'none']),
    selected_claim_ids: ids,
    deferred_claim_ids: ids,
    deferred_reasons: z
      .array(
        z.object({
          claim_id: z.number().int().min(0).max(160),
          code: z.string().regex(/^[a-z][a-z0-9_]{0,79}$/),
        }),
      )
      .max(320),
  })
  .superRefine((advice, ctx) => {
    const selected = new Set(advice.selected_claim_ids)
    const deferred = new Set(advice.deferred_claim_ids)
    if (
      selected.size !== advice.selected_claim_ids.length ||
      deferred.size !== advice.deferred_claim_ids.length ||
      [...selected].some((id) => deferred.has(id)) ||
      (advice.action !== 'revise_report' && selected.size > 0) ||
      advice.deferred_reasons.some(
        (reason) => reason.claim_id > 0 && !deferred.has(reason.claim_id),
      )
    )
      ctx.addIssue({ code: 'custom', message: '建议位置不一致' })
  })
export type RevisionAdvice = z.infer<typeof revisionAdviceSchema>

/** Preview targets must belong to this manuscript's independently checked partition. */
export function reportRevisionAdvice(
  report: Pick<ConfirmedReport, 'reportSha256' | 'review'> &
    Partial<
      Pick<ConfirmedReport, 'writingAttemptId' | 'reportReviewSummary' | 'reportPolicyVersion'>
    >,
  positionIds?: readonly number[],
) {
  if (lightReportSummary(report)) return
  const parsed = revisionAdviceSchema.safeParse(report.review?.revision_advice)
  if (!parsed.success || parsed.data.report_sha256 !== report.reportSha256) return undefined
  const advice = parsed.data
  const targets = [...advice.selected_claim_ids, ...advice.deferred_claim_ids]
  if (targets.length && (!positionIds || targets.some((id) => !positionIds.includes(id))))
    return undefined
  return advice
}
export const revisionProgressSchema = z.object({
  version: z.literal(1),
  comparable: z.boolean(),
  modified_ids: ids,
  reused_ids: ids,
  pending_ids: ids,
  deferred_ids: ids,
  resolved_issue_ids: z.array(z.string()),
  new_issue_ids: z.array(z.string()),
  unmatched_issue_ids: z.array(z.string()),
  blocking_before: z.number().int().nonnegative().nullable(),
  blocking_after: z.number().int().nonnegative().nullable(),
})
export const issueSetSchema = z.object({
  version: z.literal(1),
  complete: z.boolean(),
  report_sha256: digest,
  issues: z
    .array(
      z.object({
        issue_id: z.string().min(1),
        type: z.string(),
        severity: z.string(),
        location: z.enum(['single', 'joint', 'global', 'uncertain']),
        target_ids: ids,
        context_ids: ids,
        potential_ids: ids.optional(),
        strategy: z.string(),
        status: z.string(),
        reason: z.string().max(2000),
      }),
    )
    .max(1000),
  mapping: z
    .object({
      comparable: z.boolean(),
      resolved_ids: z.array(z.string()),
      new_ids: z.array(z.string()),
      unmatched_ids: z.array(z.string()),
    })
    .optional(),
})
export const reportSelectionSchema = z.object({
  version: z.literal(1),
  preferred_report_sha256: digest,
  latest_report_sha256: digest,
  action_report_sha256: digest.nullable(),
  reason: z.string(),
  stop_reason: z.string().nullable(),
})
export type RevisionProgress = z.infer<typeof revisionProgressSchema>
export const revisionReasons: Record<string, string> = {
  important_review_issues: '新稿仍有重要审阅意见，保留此前默认稿',
  source_attribution_risk: '新稿出现来源归属风险，保留此前默认稿',
  review_completed_without_important_issues: '复查已完成且无重要意见，保留新稿',
  revision_context_unavailable: '完整稿与必要材料超出本次容量，保留已有稿',
  unchanged_report: '本次正文未改变，保留原稿及审阅',
  no_safe_targets: '没有可安全修订的位置',
  ambiguous_location: '问题位置尚不能确认',
  needs_citation_change: '需要先修正引用关系',
  needs_evidence: '仍缺少实际证据',
  needs_review: '需要先核验当前稿件',
  no_safe_edit: '尚无可安全处理的修改',
  claim_limit: '本次可处理位置已达上限',
  unsafe_dependency_group: '关联问题尚不能同时安全修正',
  unlocatable_claim: '问题位置尚不能可靠定位',
  unverified_reference: '引用关系尚未确认',
  invalid_revision_evidence: '所需同版证据尚不能确认',
  cited_source_unavailable: '所引来源的必要原文尚不可用',
  required_excerpt_unavailable: '必要原文区间尚不可用',
  untrusted_issue_set: '完整问题记录尚不能可靠确认',
  no_progress: '完整核验未确认进一步改善',
  write_limit: '已达到两次写作请求上限',
  review_budget: '完整核验额度不足',
  review_unavailable: '本次核验暂未完成',
  writing_failed: '本次写作未完成，保留此前完整稿',
  writing_limit_reached: '已达到两次写作请求上限',
  review_budget_exhausted: '完整核验额度不足',
  no_safe_edit_targets: '没有可安全修订的位置',
  no_authorized_remaining_group: '没有可继续修订的已授权问题组',
  unresolved_findings: '当前核验仍有待核实内容，已保留完整稿',
  revision_stopped: '本次修订已停止，保留当前可验证的完整稿',
  regression: '新稿存在质量退化',
  incomparable: '两稿缺少可靠的比较依据',
  improved: '完整核验确认改善，保留此稿',
  passed: '此稿已通过完整核验',
  initial: '保留第一份完整稿',
  unchanged: '保留此前可验证的完整稿',
  verification_unavailable: '新稿核验暂未完成，保留此前完整稿',
  verification_passed: '此稿已通过完整核验',
  completed_verification_available: '此稿已有完整核验结果',
  requirements_changed: '两稿的用户要求或配置不同，保留此前完整稿',
  comparison_unavailable: '两稿缺少可靠的比较依据',
  new_blocking_issues: '新稿出现新的严重问题，保留此前完整稿',
  verified_content_regressed: '此前有依据的内容退化，保留此前完整稿',
  no_mapped_issue_resolved: '尚未确认旧问题得到解决，保留此前完整稿',
  requirement_coverage_unconfirmed: '用户核心方向的覆盖尚未确认',
  requirement_coverage_regressed: '新稿减少了用户核心方向的覆盖',
  no_verified_improvement: '完整核验未确认改善，保留此前完整稿',
  verified_improvement: '完整核验确认改善，保留此稿',
  first_complete_report: '保留第一份完整稿',
  latest_same_report_review: '同一正文采用本次最新核验结果',
  restored_complete_report: '恢复已有可验证的完整稿',
}
const lightRevisionReasons: Record<string, string> = {
  passed: '保留当前可回读的完整稿',
  verification_passed: '保留当前可回读的完整稿',
  completed_verification_available: '此稿已有独立审阅记录',
  improved: '保留当前可回读的完整稿',
  verified_improvement: '保留当前可回读的完整稿',
  no_verified_improvement: '尚未确认新稿满足默认保留条件',
  verification_unavailable: '新稿复查暂不可用，保留此前完整稿',
  review_unavailable: '新稿复查暂不可用，保留此前完整稿',
  latest_same_report_review: '同一正文采用本次最新审阅结果',
}
export function revisionReason(reason?: string | null, light = false) {
  return reason
    ? ((light ? lightRevisionReasons[reason] : undefined) ??
        revisionReasons[reason] ??
        (light
          ? '保留当前可回读的完整稿，详情以审阅记录为准'
          : '保留当前可验证的完整稿，详情以核验记录为准'))
    : undefined
}

/** Protect a readable default from obsolete light-success flags, without changing authorization. */
export function reportReadingSelection(
  selection: LiveResearch['reportSelection'],
  reports: readonly ConfirmedReport[],
) {
  if (!selection) return
  const chosen = reports.find((report) => report.reportSha256 === selection.preferred_report_sha256)
  const summary = chosen && lightReportSummary(chosen)
  if (!chosen || !summary) return selection
  const important = summary.issues?.some((issue) => issue.severity === 'important')
  const risky = summary.status !== 'completed' || important || chosen.sourceRisk
  const parent =
    risky && reports.find((report) => report.reportSha256 === chosen.parentReportSha256)
  if (parent)
    return {
      ...selection,
      preferred_report_sha256: parent.reportSha256,
      reason: chosen.sourceRisk
        ? 'source_attribution_risk'
        : summary.status !== 'completed'
          ? 'review_unavailable'
          : 'important_review_issues',
    }
  return {
    ...selection,
    reason: lightRevisionReasons[selection.reason] ? 'restored_complete_report' : selection.reason,
  }
}
