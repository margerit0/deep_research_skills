import { lazy, Suspense, useEffect } from 'react'
import { reportDetails } from '../data/live'
import type { LiveResearch, LiveThread } from '../data/liveSchema'
import { reportHasGap, savedReportStream, writingDrafts } from '../data/reportEvents'
import { LazyReportCard } from './LazyReportCard'
import { DeferredDetails } from './DeferredDetails'
import { Icon } from './Icon'
import { RetrievedSources } from './RetrievedSources'
import { useReportDelivery } from '../state/useReportDelivery'
import { revisionReason } from '../data/reportVersions'
import './researchMaterials.css'

const MarkdownReport = lazy(() => import('./ReportText'))
const labels = {
  writing: '正在生成',
  finished: '正文已收到，等待确认',
  failed: '写作失败',
  unconfirmed: '写作已中断，完成状态未确认',
}

export function LiveReport({
  thread,
  research,
  replayState,
  onSelectVersion,
}: {
  thread: LiveThread
  research: LiveResearch
  replayState?: 'ready' | 'pending' | 'retrying' | 'incomplete'
  onSelectVersion?: (sha256: string) => void
}) {
  const delivery = useReportDelivery(research, thread)
  const reportKey =
    delivery?.report.writingAttemptId ??
    (research.report
      ? research.reportIdentity?.writingAttemptId || `published-${research.id}`
      : undefined)
  const reports = delivery?.reports ?? (delivery ? [delivery.report] : [])
  const selection = research.reportSelection
    ? {
        ...research.reportSelection,
        action_report_sha256: research.execution?.report_selection?.action_report_sha256 ?? null,
      }
    : undefined
  const selectedVersion = reports.findIndex(
    (report) => report.reportSha256 === delivery?.report.reportSha256,
  )
  const progress = delivery?.report.revisionProgress ?? delivery?.report.review?.revision_progress
  // Keep the manuscript already being read stable when a later review changes
  // the server's preferred version. This stores a reading choice only.
  useEffect(() => {
    if (
      delivery &&
      onSelectVersion &&
      !research.selectedReportSha256 &&
      (research.reportSelection || research.reportVersions?.length)
    )
      onSelectVersion(delivery.report.reportSha256)
  }, [
    delivery?.report.reportSha256,
    research.selectedReportSha256,
    research.reportSelection,
    research.reportVersions,
    onSelectVersion,
  ])
  const stream = savedReportStream(thread, research)
  const attempts = stream ? writingDrafts(stream) : []
  const active = attempts.at(-1)
  const history = (research.reportStreams ?? [])
    .flatMap((item) => (item === stream ? attempts : writingDrafts(item)))
    .filter(
      (draft) => draft.id !== active?.id && draft.id !== research.reportIdentity?.writingAttemptId,
    )
    .filter(
      (draft, index, drafts) =>
        drafts.findIndex((item) => item.id === draft.id && item.text === draft.text) === index,
    )
  const state =
    active?.state === 'writing' && research.status !== 'running' ? 'unconfirmed' : active?.state
  const notes = research.notes
  return (
    <>
      {active && state && !delivery && (
        <LazyReportCard
          key={active.id}
          testId="live-report-draft"
          markdown={active.text}
          status={state === 'writing' ? 'writing' : 'unconfirmed'}
          draft={{ id: active.id, label: labels[state] }}
        />
      )}
      {!delivery &&
        (['pending', 'retrying', 'incomplete'].includes(replayState ?? '') ||
          (stream && reportHasGap(stream))) && (
          <p className="cw-sync-note" role="status" data-testid="report-recovery-note">
            {replayState === 'incomplete' || (stream && reportHasGap(stream))
              ? '部分写作记录无法确认，已保留连续正文，等待回读或最终报告。'
              : replayState === 'pending'
                ? '写作记录尚未就绪，正在等待；已收到的草稿会保留。'
                : '写作记录暂时无法回读，正在重试；已收到的草稿会保留。'}
          </p>
        )}
      {delivery && (
        <LazyReportCard
          {...reportDetails(research)}
          key={reportKey}
          markdown={delivery?.report.text ?? research.report}
          status={delivery ? 'done' : reportDetails(research).status}
          completedTasks={
            research.execution?.tasks?.filter((task) => task.status === 'completed').length
          }
          reportReview={
            delivery?.report.review?.status === 'completed' && delivery.report.review.passed
              ? delivery.report.review
              : undefined
          }
          presentation={delivery.presentation}
          verification={delivery.verification}
          versionLabel={
            selection
              ? `第 ${reports.length - selectedVersion} 版${delivery.report.reportSha256 === selection.preferred_report_sha256 ? ' · 默认保留' : ''}${delivery.report.reportSha256 === selection.latest_report_sha256 ? ' · 最新尝试' : ''}`
              : (active && active.id !== delivery.report.writingAttemptId) ||
                  (research.status === 'running' &&
                    delivery.report.runId !== research.turns.at(-1)?.runId)
                ? '上一版完整报告'
                : undefined
          }
          testId="live-report"
          disclaimer="报告由模型自动生成，事实与引用请以来源原文为准。"
        >
          {(reports.length > 1 || selection || progress) && (
            <div className="cw-report-versions" data-testid="report-versions">
              {reports.length > 1 && (
                <label>
                  阅读版本
                  <select
                    aria-label="阅读报告版本"
                    value={delivery.report.reportSha256}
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
                        {report.reportSha256 === selection?.latest_report_sha256
                          ? ' · 最新尝试'
                          : ''}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {selection && (
                <>
                  <p>默认保留原因：{revisionReason(selection.reason)}。</p>
                  {selection.stop_reason && (
                    <p>本次停止原因：{revisionReason(selection.stop_reason)}。</p>
                  )}
                  {selection.action_report_sha256 &&
                    delivery.report.reportSha256 !== selection.action_report_sha256 && (
                      <p>
                        当前阅读版本只读。继续修订或核验须选择当前受理允许的版本。
                        {reports.some(
                          (report) => report.reportSha256 === selection.action_report_sha256,
                        ) && (
                          <button
                            type="button"
                            className="cw-quiet"
                            onClick={() => onSelectVersion?.(selection.action_report_sha256!)}
                          >
                            切换到可操作版本
                          </button>
                        )}
                      </p>
                    )}
                </>
              )}
              {progress && (
                <details data-testid="revision-progress">
                  <summary>本次修订进展</summary>
                  <p>
                    实际修改 {progress.modified_ids.length} 处 · 复用 {progress.reused_ids.length}{' '}
                    项证明 · 未解决
                    {delivery.verification.pendingIds
                      ? ` ${delivery.verification.pendingIds.length} 项`
                      : '数量未确认'}{' '}
                    · 暂缓 {progress.deferred_ids.length} 处
                  </p>
                  {progress.modified_ids.length > 0 && (
                    <p>修改位置：{progress.modified_ids.join('、')}</p>
                  )}
                  {progress.deferred_ids.length > 0 && (
                    <p>暂缓位置：{progress.deferred_ids.join('、')}</p>
                  )}
                  {progress.comparable ? (
                    <p>
                      确认解决 {progress.resolved_issue_ids.length} 个问题 · 新增{' '}
                      {progress.new_issue_ids.length} 个问题 · 未匹配{' '}
                      {progress.unmatched_issue_ids.length} 个问题
                    </p>
                  ) : (
                    <p>跨稿问题尚不可可靠比较，修改数量不代表解决数量。</p>
                  )}
                  {progress.blocking_before !== null && progress.blocking_after !== null && (
                    <p>
                      完整阻断：{progress.blocking_before} → {progress.blocking_after}
                      。是否继续写作与默认保留稿分别判断。
                    </p>
                  )}
                </details>
              )}
            </div>
          )}
        </LazyReportCard>
      )}
      {(history.length > 0 || notes.length > 0 || research.sources.length > 0) && (
        <section className="cw-materials" aria-label="研究材料">
          {history.length > 0 && (
            <DeferredDetails
              data-testid="report-attempt-history"
              summary={
                <>
                  <Icon name="history" />
                  <span>先前写作尝试</span>
                  <span className="cw-material-count">{history.length}</span>
                  <Icon name="chevron" />
                </>
              }
            >
              {() =>
                history.map((draft, index) => (
                  <DeferredDetails
                    key={`${draft.runId}-${draft.id}`}
                    data-writing-attempt={draft.id}
                    summary={
                      <>
                        <span>
                          第 {index + 1} 次写作 ·{' '}
                          {labels[draft.state === 'writing' ? 'unconfirmed' : draft.state]}
                        </span>
                        <Icon name="chevron" />
                      </>
                    }
                  >
                    {() => (
                      <div className="cw-material-text">
                        <p className="cw-muted">此尝试的草稿未作为最终报告交付。</p>
                        <Suspense fallback={<p className="cw-muted">正在排版草稿…</p>}>
                          <MarkdownReport>{draft.text}</MarkdownReport>
                        </Suspense>
                      </div>
                    )}
                  </DeferredDetails>
                ))
              }
            </DeferredDetails>
          )}
          {notes.length > 0 && (
            <DeferredDetails
              className="cw-report-message"
              defaultOpen={notes.length === 1 && notes[0].length <= 600}
              summary={
                <>
                  <Icon name="book" />
                  <span>已保留的研究笔记</span>
                  <span className="cw-material-count">{notes.length}</span>
                  <Icon name="chevron" />
                </>
              }
            >
              {() => (
                <div className="cw-material-text">
                  <Suspense fallback={<p className="cw-muted">正在排版笔记…</p>}>
                    <MarkdownReport>{notes.join('\n\n---\n\n')}</MarkdownReport>
                  </Suspense>
                </div>
              )}
            </DeferredDetails>
          )}
          {research.sources.length > 0 && <RetrievedSources sources={research.sources} />}
        </section>
      )}
    </>
  )
}
