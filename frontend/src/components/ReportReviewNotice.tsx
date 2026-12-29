import { useEffect, useState } from 'react'
import type { LiveResearch, LiveThread, ReportReviewResult } from '../data/liveSchema'
import { reportDigest } from '../data/reportDigest'
import { reasons, reviewTimeouts } from '../data/activityEvents'
import { ReviewProgress } from './ReviewProgress'
import { useReportDelivery } from '../state/useReportDelivery'
import './reportReviewNotice.css'

const repairFailureReasons: Partial<Record<string, string>> = {
  invalid_claim_edit_format: '修改结果格式无效。',
  claim_edit_targets_changed: '修改没有完整覆盖指定位置。',
  claim_edit_structure_changed: '修改改变了原有结构或引用。',
  claim_boundaries_changed: '修改拆分或合并了原断言。',
  scope_correction_changed: '修改超出了已确认的报告范围。',
  unverified_local_changes: '修改影响了指定位置以外的正文。',
  unverified_changes_after_final_target: '修改影响了指定位置以外的正文。',
  invalid_repaired_report: '修改结果未形成有效报告。',
}

export function hasUnpublishedReview(research: LiveResearch) {
  const review = research.reportReviewResult
  return (
    research.status === 'partial' &&
    research.phase === 'writing' &&
    !!review &&
    (review.status === 'unavailable' || !review.passed)
  )
}

type CompletedReview = Extract<ReportReviewResult, { status: 'completed'; passed: true }>

function Feedback({
  warnings,
  suggestions,
  repaired_claim_ids: repaired,
  reused_claim_ids: reused,
}: Pick<CompletedReview, 'warnings' | 'suggestions' | 'repaired_claim_ids' | 'reused_claim_ids'>) {
  return (
    <>
      {!!repaired?.length && (
        <p>
          已局部修订第 {repaired.join('、')} 条断言，其他正文与来源表保持不变。
          {!!reused?.length && <>已复用 {reused.length} 条断言的核验依据。</>}
        </p>
      )}
      {!!warnings?.length && (
        <>
          <h4>一般问题</h4>
          <ul>
            {warnings.map((text, i) => (
              <li key={i}>{text}</li>
            ))}
          </ul>
        </>
      )}
      {!!suggestions?.length && (
        <details>
          <summary>优化建议（{suggestions.length}）</summary>
          <ul>
            {suggestions.map((text, i) => (
              <li key={i}>{text}</li>
            ))}
          </ul>
        </details>
      )}
    </>
  )
}

function PublishedFeedback({ report, review }: { report: string; review: CompletedReview }) {
  const [verified, setVerified] = useState<string>()
  useEffect(() => {
    let current = true
    void reportDigest(report)
      .then((hash) => {
        if (current && hash === review.report_sha256) setVerified(report)
      })
      .catch(() => undefined)
    return () => {
      current = false
    }
  }, [report, review.report_sha256])
  if (verified !== report) return null
  return (
    <section
      className="cw-report-review-notice"
      data-testid="report-review-feedback"
      aria-label="报告审核提示"
    >
      <h3>
        {'review_strategy' in review && review.review_strategy === 'light'
          ? '报告已生成，以下为独立审阅提示'
          : review.repaired_claim_ids?.length
            ? '报告已局部修订并发布'
            : '报告已发布，以下提示供参考'}
      </h3>
      <Feedback {...review} />
    </section>
  )
}

export function ReportReviewNotice({
  research,
  thread,
}: {
  research: LiveResearch
  thread?: LiveThread
}) {
  const delivery = useReportDelivery(research, thread)
  if (research.status === 'running') return <ReviewProgress research={research} />
  const result = research.reportReviewResult
  const lightReview = result && 'review_strategy' in result && result.review_strategy === 'light' ? result : undefined
  if (delivery && !lightReview) return null
  const published =
    research.reportReview ??
    (result && result.status === 'completed' && result.passed === true ? result : undefined)
  if (
    delivery &&
    lightReview &&
    delivery.report.review?.writing_attempt_id === delivery.report.writingAttemptId
  ) {
    if (lightReview.status === 'completed' && lightReview.passed) {
      return <PublishedFeedback key={lightReview.report_sha256} report={delivery.report.text} review={lightReview} />
    }
    if (lightReview.status === 'unavailable') {
      return (
        <section
          className="cw-report-review-notice"
          role="status"
          data-testid="report-review-notice"
          data-review-status="unavailable"
          aria-label="独立审阅结果"
        >
          <h3>报告已生成，独立审阅暂不可用</h3>
          <p>完整报告和研究范围限制仍可查看。可以按回执重新审阅同一稿。</p>
        </section>
      )
    }
  }
  if (
    research.report &&
    published &&
    published.status === 'completed' &&
    published.passed === true &&
    research.phase === 'complete' &&
    (research.status === 'succeeded' || research.status === 'partial') &&
    published.writing_attempt_id === research.reportIdentity?.writingAttemptId &&
    (published.warnings?.length ||
      published.suggestions?.length ||
      published.repaired_claim_ids?.length)
  ) {
    return (
      <PublishedFeedback
        key={published.report_sha256}
        report={research.report}
        review={published}
      />
    )
  }
  const review = research.reportReviewResult
  if (!review || !hasUnpublishedReview(research)) return null
  const unavailable = review.status === 'unavailable'
  const detail = review.status === 'unavailable' ? review.diagnostics : undefined
  const repairCode =
    review.status === 'completed' && !review.passed
      ? review.revision_failure?.diagnostics?.repair_error_code
      : undefined
  const repairReason = repairCode ? repairFailureReasons[repairCode] : undefined
  const reason =
    review.status === 'completed'
      ? '候选报告仍有事实或证据问题，尚未发布。'
      : detail?.budget_kind === 'review_seconds'
        ? `本轮审核达到 ${((detail.limit ?? 480) / 60).toFixed(1).replace(/\.0$/, '')} 分钟上限，已停止审核。`
        : detail?.timeout
          ? `${reviewTimeouts[detail.timeout]}，本次未能完成审核。`
          : detail?.reason && detail.reason !== 'timeout'
            ? `${reasons[detail.reason]}，本次未能完成审核。`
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
      <h3>{unavailable ? '核验暂未完成' : '报告审核未通过'}</h3>
      <p>{reason}研究材料和草稿已保留。</p>
      {review.status === 'completed' && !review.passed && (
        <>
          <h4>{review.warnings || review.suggestions ? '需修正的严重问题' : '审核意见'}</h4>
          <ul>
            {review.issues.map((issue, index) => (
              <li key={index}>{issue}</li>
            ))}
          </ul>
          {review.revision_failure ? (
            <>
              <p>本次修改未能合入，已保留上一版草稿和审核意见。</p>
              {repairReason && <p>{repairReason}</p>}
            </>
          ) : (
            <Feedback {...review} />
          )}
        </>
      )}
      {unavailable && research.execution?.recovery.allowed && (
        <p>
          {research.execution.recovery.reason === 'retry_report_review'
            ? '可使用“重新核验”继续核验已保存的报告，已保存且输入一致的步骤会自动复用。'
            : '可通过当前恢复入口继续处理。'}
        </p>
      )}
    </section>
  )
}
