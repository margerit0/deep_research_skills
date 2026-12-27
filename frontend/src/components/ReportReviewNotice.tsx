import type { LiveResearch } from '../data/liveSchema'
import './reportReviewNotice.css'

export function hasUnpublishedReview(research: LiveResearch) {
  const review = research.reportReviewResult
  return (
    research.status === 'partial' &&
    research.phase === 'writing' &&
    !!review &&
    (review.status === 'unavailable' || !review.passed)
  )
}

export function ReportReviewNotice({ research }: { research: LiveResearch }) {
  const review = research.reportReviewResult
  if (!review || !hasUnpublishedReview(research)) return null
  const unavailable = review.status === 'unavailable'
  const reason =
    review.status === 'completed'
      ? '候选报告仍有事实或证据问题，尚未发布。'
      : review.error_type === 'ReportReviewBudgetError'
        ? '本次审核额度已用尽，尚未获得完整审核结果。'
        : review.error_type === 'ReportReviewFormatError'
          ? '审核结果格式无效，本次未能完成审核。'
          : review.diagnostics?.http_status === 504
            ? '审核请求遇到网关超时（504），本次未能完成审核。'
            : '审核请求暂时失败，本次未能完成审核。'
  return (
    <section
      className="cw-report-review-notice"
      role="status"
      data-testid="report-review-notice"
      data-review-status={review.status}
      aria-label="报告审核结果"
    >
      <h3>{unavailable ? '报告已生成，审核暂未完成' : '报告审核未通过'}</h3>
      <p>{reason}研究材料和草稿已保留。</p>
      {review.status === 'completed' && !review.passed && (
        <ul>
          {review.issues.map((issue, index) => (
            <li key={index}>{issue}</li>
          ))}
        </ul>
      )}
      {unavailable && research.execution?.recovery.allowed && (
        <p>
          {research.execution.recovery.reason === 'retry_report_review'
            ? '可使用“重试审核”继续核验已保存的报告。'
            : '可通过当前恢复入口继续处理。'}
        </p>
      )}
    </section>
  )
}
