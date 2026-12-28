import { lazy, Suspense } from 'react'
import { reportDetails } from '../data/live'
import type { LiveResearch, LiveThread } from '../data/liveSchema'
import { reportHasGap, savedReportStream, writingDrafts } from '../data/reportEvents'
import { LazyReportCard } from './LazyReportCard'
import { DeferredDetails } from './DeferredDetails'
import { Icon } from './Icon'
import { RetrievedSources } from './RetrievedSources'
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
}: {
  thread: LiveThread
  research: LiveResearch
  replayState?: 'ready' | 'pending' | 'retrying' | 'incomplete'
}) {
  const stream = savedReportStream(thread, research)
  const attempts = stream ? writingDrafts(stream) : []
  const active = attempts.at(-1)
  const history = (research.reportStreams ?? [])
    .flatMap((item) => (item === stream ? attempts : writingDrafts(item)))
    .filter(
      (draft) => draft.id !== active?.id && draft.id !== research.reportIdentity?.writingAttemptId,
    )
  const state =
    active?.state === 'writing' && research.status !== 'running' ? 'unconfirmed' : active?.state
  const notes = research.status === 'partial' && !research.report ? research.notes : []
  return (
    <>
      {active && state && !research.report && (
        <LazyReportCard
          key={active.id}
          testId="live-report-draft"
          markdown={active.text}
          status={state === 'writing' ? 'writing' : 'unconfirmed'}
          draft={{ id: active.id, label: labels[state] }}
        />
      )}
      {!research.report &&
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
      {research.report && (
        <LazyReportCard
          {...reportDetails(research)}
          markdown={research.report}
          testId="live-report"
          disclaimer="报告由模型自动生成，事实与引用请以来源原文为准。"
        />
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
