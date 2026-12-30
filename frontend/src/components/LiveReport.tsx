import { lazy, Suspense, useEffect } from 'react'
import { reportDetails } from '../data/live'
import type { LiveResearch, LiveThread } from '../data/liveSchema'
import { reportHasGap, savedReportStream, writingDrafts } from '../data/reportEvents'
import { LazyReportCard } from './LazyReportCard'
import { DeferredDetails } from './DeferredDetails'
import { Icon } from './Icon'
import { RetrievedSources } from './RetrievedSources'
import { useReportDelivery } from '../state/useReportDelivery'
import { ReportVersions } from './ReportVersions'
import { reportReadingSelection, reportRevisionAdvice } from '../data/reportVersions'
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
  onSelectVersion?: (sha256: string, automatic?: boolean) => void
}) {
  const delivery = useReportDelivery(research, thread)
  const reportKey =
    delivery?.report.reportSha256 ||
    (research.report
      ? research.reportIdentity?.writingAttemptId || `published-${research.id}`
      : undefined)
  const reports = delivery?.reports ?? (delivery ? [delivery.report] : [])
  const readingSelection = reportReadingSelection(research.reportSelection, reports)
  const selection = readingSelection
    ? {
        ...readingSelection,
        action_report_sha256: research.execution?.report_selection?.action_report_sha256 ?? null,
      }
    : undefined
  const selectedVersion = reports.findIndex(
    (report) => report.reportSha256 === delivery?.report.reportSha256,
  )
  const progress = delivery?.report.revisionProgress ?? delivery?.report.review?.revision_progress
  const advice = delivery
    ? reportRevisionAdvice(delivery.report, delivery.verification.positionIds)
    : undefined
  // Keep the manuscript already being read stable when a later review changes
  // the server's preferred version. This stores a reading choice only.
  useEffect(() => {
    if (
      delivery &&
      onSelectVersion &&
      research.status !== 'running' &&
      (!research.execution || research.execution.status === 'completed') &&
      !research.selectedReportSha256 &&
      (!readingSelection ||
        delivery.report.reportSha256 === readingSelection.preferred_report_sha256) &&
      (research.reportSelection || research.reportVersions?.length)
    )
      onSelectVersion(delivery.report.reportSha256, true)
  }, [
    delivery?.report.reportSha256,
    readingSelection?.preferred_report_sha256,
    research.selectedReportSha256,
    research.status,
    research.execution?.status,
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
            delivery?.report.review?.status === 'completed' &&
            delivery.report.review.passed &&
            !('review_strategy' in delivery.report.review)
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
          <ReportVersions
            reports={reports}
            reportSha256={delivery.report.reportSha256}
            selection={selection}
            progress={progress}
            advice={advice}
            pendingIds={delivery.verification.pendingIds}
            onSelectVersion={onSelectVersion}
          />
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
