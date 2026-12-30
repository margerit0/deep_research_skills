import type { ConfirmedReport } from './reportDelivery'
import { lightReviewSummarySchema, type LightReviewSummary } from './liveSchema'

type AdvisoryReport = Pick<ConfirmedReport, 'review' | 'reportSha256'> &
  Partial<Pick<ConfirmedReport, 'writingAttemptId' | 'reportReviewSummary' | 'reportPolicyVersion'>>

/** Same-body advisory feedback cannot supply strict publication proof. */
export function lightReportSummary(report: AdvisoryReport): LightReviewSummary | undefined {
  const review = report.review
  const nested =
    review && 'report_review_summary' in review ? review.report_review_summary : undefined
  const legacyLight = !!review && 'review_strategy' in review && review.review_strategy === 'light'
  if (!legacyLight && !nested && !report.reportReviewSummary && report.reportPolicyVersion !== 2)
    return
  const writer = report.writingAttemptId ?? review?.writing_attempt_id ?? ''
  const identity = {
    version: 2 as const,
    report_sha256: report.reportSha256,
    writing_attempt_id: writer,
    review_attempt_id:
      nested?.review_attempt_id ??
      report.reportReviewSummary?.review_attempt_id ??
      (review && 'review_attempt_id' in review ? review.review_attempt_id : undefined) ??
      '',
  }
  const unavailable = (reason: LightReviewSummary['reason']): LightReviewSummary => ({
    ...identity,
    status: 'unavailable',
    reason,
  })
  const independent = nested ?? report.reportReviewSummary
  if (independent) {
    const parsed = lightReviewSummarySchema.safeParse(independent)
    if (!parsed.success) return unavailable('review_result_invalid')
    const summary = parsed.data
    if (summary.report_sha256 !== report.reportSha256 || summary.writing_attempt_id !== writer)
      return unavailable('review_ownership_unavailable')
    if (
      (nested && summary.status === 'completed' && review?.status !== 'completed') ||
      (!nested && legacyLight && review?.status === 'unavailable' && summary.status === 'completed')
    )
      return unavailable('review_result_invalid')
    return summary.status === 'completed' ? summary : { ...summary, issues: undefined }
  }
  if (
    !legacyLight ||
    review.report_sha256 !== report.reportSha256 ||
    review.writing_attempt_id !== writer
  )
    return unavailable('review_ownership_unavailable')
  if (
    review.status === 'completed' &&
    'light_issues' in review &&
    review.light_issues !== undefined
  )
    return { ...identity, status: 'completed', issues: review.light_issues }
  return unavailable('review_unavailable')
}

export const lightSeverityLabels = {
  important: '重要问题',
  general: '一般问题',
  suggestion: '优化建议',
} as const
export const lightCategoryLabels = {
  coverage: '需求覆盖',
  fact: '事实准确性',
  logic: '逻辑一致性',
  citation: '引用合理性',
  quality: '内容质量',
} as const
export function lightReviewLabel(summary: LightReviewSummary) {
  if (summary.status === 'pending') return '等待独立审阅'
  if (summary.status === 'running') return '正在独立审阅'
  if (summary.status === 'unavailable') return '独立审阅暂不可用'
  const issues = summary.issues ?? []
  const important = issues.filter((issue) => issue.severity === 'important').length
  return important
    ? `有 ${important} 条重要审阅意见`
    : issues.length
      ? '审阅已完成'
      : '本次审阅未发现明显问题'
}
