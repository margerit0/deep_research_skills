import type { LiveResearch } from './liveSchema'
import type { ConfirmedReport } from './reportDelivery'
import type { NodeDetail } from './schema'
import { reasons, reviewTimeouts } from './activityEvents'
import type { ResearchCoverage } from './researchCoverage'
import { lightReportSummary, lightSeverityLabels, lightReviewLabel } from './lightReportReview'
import type { LightReviewSummary } from './liveSchema'

export type VerificationState =
  'checking' | 'passed' | 'pending' | 'unavailable' | 'unknown' | 'reviewed'
export type ReportPresentation = {
  mainLabel: string
  verificationState: VerificationState
  verificationLabel: string
  scopeIssues: string[]
  researchCoverage?: ResearchCoverage
  researchRestricted: boolean
  riskHint?: string
  verificationReason?: string
  lightReview?: LightReviewSummary
}

const verificationLabels: Record<VerificationState, string> = {
  checking: '核验中',
  passed: '核验通过',
  pending: '有待核实内容',
  unavailable: '核验暂未完成',
  unknown: '暂无核验记录',
  reviewed: '审阅已完成',
}

export function presentReportNode(
  node: Pick<NodeDetail, 'backendId' | 'modelRole'>,
  presentation?: ReportPresentation,
) {
  return node.backendId === 'final_report_generation' || node.modelRole === 'FINAL_REPORT'
    ? presentation
    : undefined
}

// Reading a complete manuscript does not change the run or its recovery boundary.
export function presentReport(research: LiveResearch, report: ConfirmedReport): ReportPresentation {
  const review = report.review
  const observing =
    research.status === 'running' &&
    !['blocked', 'interrupted', 'completed'].includes(research.execution?.status ?? '')
  const verificationState: VerificationState =
    review?.status === 'completed'
      ? review.passed
        ? 'passed'
        : 'pending'
      : review?.status === 'unavailable'
        ? 'unavailable'
        : report.published
          ? 'unknown'
          : observing
            ? 'checking'
            : 'unavailable'
  const scopeIssues = [
    ...new Set(
      research.errors
        .filter(
          (error) =>
            error.node !== 'final_report_generation' &&
            ![
              'report_failed',
              'report_generation_failed',
              'run_error',
              'run_timeout',
              'run_interrupted',
              'incomplete_run',
              'state_mismatch',
            ].includes(error.code),
        )
        .map((error) => error.message),
    ),
  ]
  const verificationLabel = verificationLabels[verificationState]
  const researchCoverage = research.researchCoverage
  const researchRestricted = scopeIssues.length > 0 || researchCoverage?.complete === false
  const detail = review?.status === 'unavailable' ? review.diagnostics : undefined
  const verificationReason =
    review?.status === 'unavailable'
      ? detail?.budget_kind === 'review_seconds'
        ? '本轮核验达到时间上限，已停止核验。完整报告已保留。'
        : detail?.timeout
          ? `${reviewTimeouts[detail.timeout]}，本次核验暂未完成。`
          : detail?.reason
            ? `${reasons[detail.reason]}，本次核验暂未完成。`
            : review.error_type === 'ReportReviewBudgetError'
              ? '本次核验额度已用尽，尚未获得完整核验结果。'
              : review.error_type === 'ReportReviewFormatError'
                ? '核验结果格式无效，本次核验暂未完成。'
                : detail?.http_status
                  ? `核验请求失败（HTTP ${detail.http_status}），本次核验暂未完成。`
                  : '核验请求暂时失败，完整报告已保留。'
      : !observing && ['blocked', 'interrupted'].includes(research.execution?.status ?? '')
        ? '执行已中断或状态待确认，完整报告已保留；后续操作以当前回执为准。'
        : undefined
  const lightReview = lightReportSummary(report)
  if (lightReview) {
    const label = lightReviewLabel(lightReview)
    return {
      mainLabel: '报告已生成',
      verificationState:
        lightReview.status === 'completed'
          ? 'reviewed'
          : ['pending', 'running'].includes(lightReview.status)
            ? 'checking'
            : 'unavailable',
      verificationLabel: label,
      scopeIssues,
      researchCoverage,
      researchRestricted,
      lightReview,
      riskHint: `本报告${label}。审阅意见供参考，关键结论请结合来源与研究局限核对。`,
      verificationReason:
        lightReview.status === 'unavailable'
          ? lightReview.reason === 'review_ownership_unavailable'
            ? '审阅结果归属尚不能确认，完整报告已保留。后续操作以当前回执为准。'
            : lightReview.reason === 'review_result_invalid'
              ? '审阅结果格式不完整，完整报告已保留。后续操作以当前回执为准。'
              : '本次未取得有效的独立审阅结果，完整报告已保留。后续操作以当前回执为准。'
          : undefined,
    }
  }
  return {
    mainLabel: '报告已生成',
    verificationState,
    verificationLabel,
    scopeIssues,
    researchCoverage,
    researchRestricted,
    riskHint:
      verificationState === 'passed'
        ? undefined
        : `本报告${verificationLabel === '暂无核验记录' ? '暂无核验记录' : verificationLabel}。引用关键结论前，请核对标记处及相应来源。`,
    verificationReason,
  }
}

export function exportReport(
  markdown: string,
  presentation?: ReportPresentation,
  findings: ReadonlyArray<{ claimId: number; message: string; text?: string }> = [],
): string {
  if (
    !presentation ||
    (presentation.verificationState === 'passed' && !presentation.researchRestricted)
  )
    return markdown
  const notice = [
    `> ${presentation.lightReview ? '审阅提示' : '核验提示'}　${presentation.riskHint ?? '本稿核验通过，研究范围仍有未解决的限制。'}`,
  ]
  if (presentation.researchRestricted) {
    notice.push('> 研究范围受限：部分任务或来源仍有缺口，请结合工作台中的研究材料阅读。')
  }
  for (const issue of presentation.lightReview?.issues ?? [])
    notice.push(
      `> ${lightSeverityLabels[issue.severity]}：${issue.problem.replace(/\s+/g, ' ')} 建议：${issue.suggestion.replace(/\s+/g, ' ')}`,
    )
  for (const finding of findings) {
    const quote = finding.text?.replace(/\s+/g, ' ').slice(0, 120)
    notice.push(
      `> ${finding.claimId ? `待核实第 ${finding.claimId} 项` : '整稿意见'}：${quote || finding.message}`,
    )
  }
  return `${notice.join('\n')}\n\n${markdown}`
}
