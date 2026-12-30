import type { VerificationFinding } from '../data/reportDelivery'
import type { ReportPresentation } from '../data/reportPresentation'
import type { ReportVerification as Verification } from '../state/useReportDelivery'
import { ResearchCoverage } from './ResearchCoverage'
import {
  lightCategoryLabels,
  lightSeverityLabels,
  materialLimitText,
} from '../data/lightReportReview'
import './reportVerification.css'

export function ReportVerification({
  verification,
  presentation,
  open,
  selectedClaim,
  locatable,
  onOpen,
  onLocate,
}: {
  verification: Verification
  presentation: ReportPresentation
  open: boolean
  selectedClaim?: number
  locatable: ReadonlySet<number>
  onOpen: (open: boolean) => void
  onLocate: (finding: VerificationFinding) => void
}) {
  const local = verification.findings.filter((finding) => finding.claimId > 0)
  const global = verification.findings.filter((finding) => !finding.claimId)
  const light = presentation.lightReview
  const counts =
    ['passed', 'pending'].includes(presentation.verificationState) &&
    verification.verifiedIds &&
    verification.pendingIds
  const findings = (items: VerificationFinding[]) => (
    <ul className="cw-verification-findings">
      {items.map((finding, index) => (
        <li
          key={`${finding.claimId}-${index}`}
          data-verification-finding={finding.claimId}
          data-highlight={selectedClaim === finding.claimId}
          tabIndex={-1}
        >
          {finding.claimId > 0 && <b>第 {finding.claimId} 项</b>}
          {finding.text && <blockquote>{finding.text}</blockquote>}
          <p>{finding.message}</p>
          {locatable.has(finding.claimId) ? (
            <button type="button" className="cw-quiet" onClick={() => onLocate(finding)}>
              定位原文
            </button>
          ) : finding.claimId > 0 ? (
            <small>无法可靠定位，请结合全文核对。</small>
          ) : null}
        </li>
      ))}
    </ul>
  )
  return (
    <>
      <div
        className="cw-verification"
        data-testid="report-verification"
        data-verification-state={presentation.verificationState}
        data-review-status={light?.status}
      >
        <details open={open} onToggle={(event) => onOpen(event.currentTarget.open)}>
          <summary>
            <span>{light ? '独立审阅' : '证据核验'}</span>
            <span className="cw-verification-state" data-state={presentation.verificationState}>
              {presentation.verificationLabel}
            </span>
            {counts && (
              <span className="cw-verification-counts">
                已核验 {verification.verifiedIds!.length} 项 · 待核实{' '}
                {verification.pendingIds!.length} 项
              </span>
            )}
            <span className="cw-verification-toggle">{open ? '收起详情' : '查看详情'}</span>
          </summary>
          {open && (
            <div className="cw-verification-details">
              {!!light?.material_limits?.items.length && (
                <div data-testid="review-material-limits" role="note" aria-label="本稿复查材料限制">
                  <h4>本稿复查材料限制</h4>
                  <ul>
                    {light.material_limits.items.map((item) => (
                      <li
                        key={`${item.ref}-${item.kind}`}
                        data-material-ref={item.ref}
                        data-kind={item.kind}
                      >
                        {materialLimitText(item)}
                      </li>
                    ))}
                  </ul>
                  <p>这里只说明本次复查看到的材料范围；研究限制和已有审阅意见分别保留。</p>
                </div>
              )}
              {light &&
                (light.status === 'completed' ? (
                  light.issues?.length ? (
                    <ul className="cw-verification-findings" aria-label="本稿审阅意见">
                      {light.issues.map((issue, index) => (
                        <li
                          key={index}
                          data-light-review-issue={issue.category}
                          data-severity={issue.severity}
                        >
                          <b>{lightSeverityLabels[issue.severity]}</b>
                          {' · '}
                          <span>{lightCategoryLabels[issue.category]}</span>
                          <p>{issue.problem}</p>
                          <p>建议：{issue.suggestion}</p>
                          <small>
                            {issue.location
                              ? `位置：${issue.location}`
                              : '整稿提示，未提供可靠的具体位置。'}
                          </small>
                          {!!issue.source_refs?.length && (
                            <p>来源线索：{issue.source_refs.join('、')}，请结合正文来源表核对。</p>
                          )}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p>本次审阅未发现明显问题，关键结论仍请结合来源核对。</p>
                  )
                ) : (
                  <p>
                    {light.status === 'pending'
                      ? '完整报告已保存，等待本次独立审阅。'
                      : light.status === 'running'
                        ? '正在独立审阅当前完整稿，已有正文可以阅读和导出。'
                        : '本次尚无有效的独立审阅意见，完整报告和研究材料已保留。'}
                  </p>
                ))}
              {!light && local.length > 0 && (
                <>
                  <h4>待核实内容</h4>
                  {findings(local)}
                </>
              )}
              {!light && global.length > 0 && (
                <>
                  <h4>整稿意见</h4>
                  {findings(global)}
                </>
              )}
              {!light &&
                !verification.findings.length &&
                presentation.verificationState !== 'passed' && (
                  <p>
                    {presentation.verificationState === 'checking'
                      ? '原运行正在核验这份报告，处理进度不代表核验通过。'
                      : '暂无可确认的逐项核验结果，请以来源原文为准。'}
                  </p>
                )}
              {!light && !!verification.warnings?.length && (
                <>
                  <h4>一般提示</h4>
                  <ul>
                    {verification.warnings.map((message, index) => (
                      <li key={index}>{message}</li>
                    ))}
                  </ul>
                </>
              )}
              {!light && !!verification.suggestions?.length && (
                <>
                  <h4>优化建议</h4>
                  <ul>
                    {verification.suggestions.map((message, index) => (
                      <li key={index}>{message}</li>
                    ))}
                  </ul>
                </>
              )}
            </div>
          )}
        </details>
        {presentation.riskHint && <p className="cw-verification-risk">{presentation.riskHint}</p>}
        {presentation.verificationReason && (
          <p className="cw-verification-risk">{presentation.verificationReason}</p>
        )}
      </div>
      <ResearchCoverage
        coverage={presentation.researchCoverage}
        issues={presentation.scopeIssues}
        reasons={presentation.scopeReasons}
        researchId={presentation.researchId}
      />
    </>
  )
}
