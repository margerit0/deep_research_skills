import type { VerificationFinding } from '../data/reportDelivery'
import type { ReportPresentation } from '../data/reportPresentation'
import type { ReportVerification as Verification } from '../state/useReportDelivery'
import { ResearchCoverage } from './ResearchCoverage'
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
      >
        <details open={open} onToggle={(event) => onOpen(event.currentTarget.open)}>
          <summary>
            <span>证据核验</span>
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
              {local.length > 0 && (
                <>
                  <h4>待核实内容</h4>
                  {findings(local)}
                </>
              )}
              {global.length > 0 && (
                <>
                  <h4>整稿意见</h4>
                  {findings(global)}
                </>
              )}
              {!verification.findings.length && presentation.verificationState !== 'passed' && (
                <p>
                  {presentation.verificationState === 'checking'
                    ? '原运行正在核验这份报告，处理进度不代表核验通过。'
                    : '暂无可确认的逐项核验结果，请以来源原文为准。'}
                </p>
              )}
              {!!verification.warnings?.length && (
                <>
                  <h4>一般提示</h4>
                  <ul>
                    {verification.warnings.map((message, index) => (
                      <li key={index}>{message}</li>
                    ))}
                  </ul>
                </>
              )}
              {!!verification.suggestions?.length && (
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
      />
    </>
  )
}
