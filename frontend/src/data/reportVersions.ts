import { z } from 'zod'

const digest = z.string().regex(/^[a-f0-9]{64}$/)
const ids = z.array(z.number().int().min(1).max(160)).max(160)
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
  no_safe_targets: '没有可安全修订的位置',
  ambiguous_location: '问题位置尚不能确认',
  needs_citation_change: '需要先修正引用关系',
  needs_evidence: '仍缺少实际证据',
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
export function revisionReason(reason?: string | null) {
  return reason
    ? (revisionReasons[reason] ?? '保留当前可验证的完整稿，详情以核验记录为准')
    : undefined
}
