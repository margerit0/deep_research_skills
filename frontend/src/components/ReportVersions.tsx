import type { LiveResearch } from '../data/liveSchema'
import type { ConfirmedReport } from '../data/reportDelivery'
import { revisionReason, type RevisionAdvice, type RevisionProgress } from '../data/reportVersions'
import { lightReportSummary, lightReviewLabel } from '../data/lightReportReview'
import { Icon } from './Icon'
import './reportVersions.css'

export function ReportVersions({
  reports,
  reportSha256,
  selection,
  progress: recordedProgress,
  advice: recordedAdvice,
  pendingIds,
  onSelectVersion,
}: {
  reports: ConfirmedReport[]
  reportSha256: string
  selection?: NonNullable<LiveResearch['reportSelection']>
  progress?: RevisionProgress
  advice?: RevisionAdvice
  pendingIds?: number[]
  onSelectVersion?: (sha256: string) => void
}) {
  const selectedIndex = reports.findIndex((report) => report.reportSha256 === reportSha256)
  const report = reports[selectedIndex]
  const lightReview = report && lightReportSummary(report)
  const progress = lightReview ? undefined : recordedProgress
  const advice = lightReview ? undefined : recordedAdvice
  if (reports.length <= 1 && !selection && !progress && !advice) return null
  const parentIndex = reports.findIndex((item) => item.reportSha256 === report?.parentReportSha256)
  const defaultReport = reports.find(
    (item) => item.reportSha256 === selection?.preferred_report_sha256,
  )
  const latestReport = reports.find((item) => item.reportSha256 === selection?.latest_report_sha256)
  const lightDefault = !!defaultReport && !!lightReportSummary(defaultReport)
  const lightLatest = !!latestReport && !!lightReportSummary(latestReport)
  const preferred = reportSha256 === selection?.preferred_report_sha256
  const latest = reportSha256 === selection?.latest_report_sha256
  const actionSha256 = selection?.action_report_sha256
  const readOnly = !!actionSha256 && reportSha256 !== actionSha256
  return (
    <section className="cw-report-versions" data-testid="report-versions" aria-label="报告版本">
      <header className="cw-version-head">
        <div className="cw-version-title">
          <span className="cw-version-icon">
            <Icon name="layers" />
          </span>
          <h4>报告版本</h4>
          <span className="cw-version-count">共 {reports.length} 版</span>
        </div>
        {reports.length > 1 ? (
          <label className="cw-version-control">
            <span>阅读版本</span>
            <span className="cw-version-select">
              <select
                aria-label="阅读报告版本"
                value={reportSha256}
                onChange={(event) => onSelectVersion?.(event.target.value)}
              >
                {reports.map((report, index) => (
                  <option
                    key={`${report.reportSha256}-${report.writingAttemptId}`}
                    value={report.reportSha256}
                  >
                    第 {reports.length - index} 版
                    {report.reportSha256 === selection?.preferred_report_sha256
                      ? ' · 默认保留'
                      : ''}
                    {report.reportSha256 === selection?.latest_report_sha256 ? ' · 最新尝试' : ''}
                  </option>
                ))}
              </select>
              <Icon name="chevron" />
            </span>
          </label>
        ) : (
          selectedIndex >= 0 && <span className="cw-version-current">第 1 版</span>
        )}
      </header>
      {(selection || readOnly) && (
        <div className="cw-version-context">
          {(preferred || latest || readOnly) && (
            <div className="cw-version-tags" aria-label="当前阅读版本状态">
              {preferred && (
                <span className="cw-version-tag" data-tone="preferred">
                  <Icon name="locate" />
                  默认保留
                </span>
              )}
              {latest && (
                <span className="cw-version-tag">
                  <Icon name="history" />
                  最新尝试
                </span>
              )}
              {readOnly && (
                <span className="cw-version-tag" data-tone="readonly">
                  <Icon name="book" />
                  只读版本
                </span>
              )}
            </div>
          )}
          {selection && (
            <p className="cw-version-reason">
              <Icon name="info" />
              <span>默认保留原因：{revisionReason(selection.reason, lightDefault)}。</span>
            </p>
          )}
          {selection?.stop_reason && (
            <p className="cw-version-stop">
              <Icon name="pause" />
              <span>本次停止原因：{revisionReason(selection.stop_reason, lightLatest)}。</span>
            </p>
          )}
          {readOnly && (
            <aside className="cw-version-readonly">
              <p>
                当前阅读版本只读。继续修订或{lightReview ? '审阅' : '核验'}
                须选择当前受理允许的版本。
              </p>
              {reports.some((report) => report.reportSha256 === actionSha256) && (
                <button type="button" onClick={() => onSelectVersion?.(actionSha256)}>
                  切换到可操作版本
                  <Icon name="right" />
                </button>
              )}
            </aside>
          )}
          {lightReview && parentIndex >= 0 && (
            <p className="cw-version-reason" data-testid="light-revision-summary">
              <Icon name="edit" />
              <span>
                本稿基于第 {reports.length - parentIndex} 版修订，{lightReviewLabel(lightReview)}。
              </span>
            </p>
          )}
        </div>
      )}
      {advice && (
        <section
          className="cw-version-advice"
          data-testid="revision-advice"
          data-action={advice.action}
          data-report-sha256={advice.report_sha256}
          aria-label="本稿处理建议"
        >
          <h5>本稿处理建议</h5>
          <p>
            {advice.action === 'revise_report'
              ? advice.selected_claim_ids.length
                ? '可按已有依据修订并重新核验。'
                : '建议按当前完整问题核对整稿修订。'
              : advice.action === 'supplement'
                ? '需要先补充证据再核验。'
                : advice.action === 'review_report'
                  ? '需要核验当前稿件。'
                  : advice.deferred_claim_ids.length || advice.deferred_reasons.length
                    ? '暂未确认可继续处理的范围。'
                    : '当前没有需要继续处理的建议。'}
          </p>
          {advice.selected_claim_ids.length > 0 && (
            <p>可处理位置：{advice.selected_claim_ids.join('、')}</p>
          )}
          {advice.deferred_claim_ids.length > 0 && (
            <p>暂缓位置：{advice.deferred_claim_ids.join('、')}</p>
          )}
          {advice.deferred_reasons.length > 0 && (
            <ul>
              {advice.deferred_reasons.map((reason, index) => (
                <li key={`${reason.claim_id}-${index}`}>
                  {reason.claim_id ? `第 ${reason.claim_id} 项` : '整稿'}：
                  {revisionReason(reason.code)}
                </li>
              ))}
            </ul>
          )}
          <p className="cw-version-advice-note">
            这是本稿处理建议。后续操作以当前可用入口及其费用提示为准，实际修改另记于修订进展。
          </p>
        </section>
      )}
      {progress && (
        <div className="cw-version-progress">
          <div className="cw-version-progress-title">
            <Icon name="edit" />
            <h5>本次修订进展</h5>
            <span>当前阅读版本</span>
          </div>
          <dl className="cw-version-metrics" aria-label="修订摘要">
            <div data-metric="modified">
              <dt>实际修改</dt>
              <dd>
                <strong>{progress.modified_ids.length}</strong> 处
              </dd>
            </div>
            <div data-metric="reused">
              <dt>复用证明</dt>
              <dd>
                <strong>{progress.reused_ids.length}</strong> 项
              </dd>
            </div>
            <div data-metric="pending" data-tone={pendingIds?.length ? 'warn' : undefined}>
              <dt>未解决</dt>
              <dd>
                {pendingIds ? (
                  <>
                    <strong>{pendingIds.length}</strong> 项
                  </>
                ) : (
                  <span className="cw-version-unknown">数量未确认</span>
                )}
              </dd>
            </div>
            <div data-metric="deferred">
              <dt>暂缓处理</dt>
              <dd>
                <strong>{progress.deferred_ids.length}</strong> 处
              </dd>
            </div>
          </dl>
          <p className="cw-version-comparison">
            <Icon name="info" />
            <span>
              {progress.comparable
                ? '修改与复用数量不代表已解决问题。'
                : '跨稿问题尚不可可靠比较，修改数量不代表解决数量。'}
            </span>
          </p>
          <details className="cw-version-details" data-testid="revision-progress">
            <summary>
              <span className="cw-version-expand">查看修订详情</span>
              <span className="cw-version-collapse">收起修订详情</span>
              <Icon name="chevron" />
            </summary>
            <div className="cw-version-detail-content">
              {progress.modified_ids.length > 0 && (
                <p>修改位置：{progress.modified_ids.join('、')}</p>
              )}
              {progress.deferred_ids.length > 0 && (
                <p>暂缓位置：{progress.deferred_ids.join('、')}</p>
              )}
              {progress.comparable && (
                <p>
                  确认解决 {progress.resolved_issue_ids.length} 个问题 · 新增{' '}
                  {progress.new_issue_ids.length} 个问题 · 未匹配{' '}
                  {progress.unmatched_issue_ids.length} 个问题
                </p>
              )}
              {progress.blocking_before !== null && progress.blocking_after !== null && (
                <p>
                  完整阻断：{progress.blocking_before} → {progress.blocking_after}
                  。是否继续写作与默认保留稿分别判断。
                </p>
              )}
            </div>
          </details>
        </div>
      )}
    </section>
  )
}
