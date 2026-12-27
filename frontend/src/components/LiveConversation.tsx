import { lazy, memo, Suspense, useEffect, useRef, useState } from 'react'
import type { LiveResearch } from '../data/liveSchema'
import { activityCaption } from '../data/activityEvents'
import type { WorkspaceController } from '../state/useWorkspace'
import {
  currentLiveNode,
  runningCaption,
  livePhaseText,
  liveStatusText,
  reportDetails,
  safeHttpUrl,
  roleLabels,
} from '../data/live'
import { executionMessage, interruptedReview } from '../data/executionRecovery'
import { taskStatusCaption } from '../data/researchEvents'
import { Composer } from './Composer'
import { ScopeCard } from './ScopeCard'
import { Icon } from './Icon'
import { ReportReviewNotice, hasUnpublishedReview } from './ReportReviewNotice'
import { LazyReportCard } from './LazyReportCard'
import { LiveReportDraft } from './LiveReportDraft'

const MarkdownReport = lazy(() => import('./ReportText'))

// A new live thread object is created for every delta. Older reports only
// consume the thread's scope and their own immutable research and replay state.
const StableReport = memo(
  LiveReportDraft,
  (prev, next) =>
    prev.research === next.research &&
    prev.replayState === next.replayState &&
    prev.thread.threadId === next.thread.threadId &&
    prev.thread.serverUrl === next.thread.serverUrl,
)

function ResearchProgress({ run }: { run: LiveResearch }) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [])
  const turn = run.turns.at(-1)
  const log = run.activityLogs?.find(
    (item) => item.runId === (run.execution?.run_id ?? turn?.runId),
  )
  if (
    !log ||
    log.sealed ||
    log.gap ||
    ['blocked', 'completed', 'interrupted'].includes(run.execution?.status ?? '')
  )
    return null
  const entries = log.events.filter(
    (e) => e.sequence > log.unconfirmedBefore && e.research_id === run.id && e.turn_id === turn?.id,
  )
  const last = entries.at(-1)
  if (!last || !log.events.every((e, i) => e.sequence === i + 1)) return null
  const latest = [...new Map(entries.map((e) => [e.call_id, e])).values()]
  const active = latest
    .filter((e) => e.kind === 'running')
    .sort((a, b) => a.sequence - b.sequence)[0]
  const pages = latest.filter((e) => e.operation === 'page_summary')
  const paused = latest.filter((e) => e.outcome === 'paused')
  const elapsed = active
    ? Math.max(0, Math.floor((now - Date.parse(active.at) + active.elapsed_ms) / 1000))
    : 0
  return (
    <>
      <p className="cw-muted">
        最近进度 {new Date(last.at).toLocaleTimeString('zh-CN', { hour12: false })}
        {active && elapsed >= 10 ? ` · ${activityCaption(active)} · 已用 ${elapsed} 秒` : ''}
        {pages.length
          ? ` · 网页处理 ${pages.filter((e) => e.outcome).length}/${pages.length} · 回退原文 ${pages.filter((e) => e.outcome === 'fallback').length}`
          : ''}
      </p>
      {paused.map((e) => (
        <p role="status" key={e.id}>
          {run.execution?.tasks?.find((t) => t.id === e.task_id)?.topic ??
            run.events.find((t) => t.task_id === e.task_id && t.topic)?.topic ??
            '研究任务'}
          {' · '}
          {activityCaption(e)}。同批任务结束后可在收件箱处理。
        </p>
      ))}
    </>
  )
}

export function ReportText({ children }: { children: string }) {
  return (
    <Suspense fallback={<p className="cw-muted">正在排版报告…</p>}>
      <MarkdownReport>{children}</MarkdownReport>
    </Suspense>
  )
}

export function LiveConversation({ controller }: { controller: WorkspaceController }) {
  const { thread, live, inspectNode } = controller
  const researches = thread.live?.researches ?? []
  const sync = live.sync[thread.id]
  const recoveryDisabled =
    controller.storageError || sync?.state === 'loading' || live.refreshing.has(thread.id)
  const { connection } = live
  const end = useRef<HTMLDivElement>(null)
  const messageCount = researches.reduce((total, run) => total + run.messages.length, 0)
  const previousCount = useRef(messageCount)
  useEffect(() => {
    if (messageCount > previousCount.current) end.current?.scrollIntoView({ block: 'nearest' })
    previousCount.current = messageCount
  }, [messageCount])
  return (
    <section className="cw-conversation" aria-label="研究对话">
      <div className="cw-messages">
        <div className="cw-date">
          真实研究<span>·</span>
          <span>LangGraph</span>
          {connection.config && !connection.config.scoping_proposal_version && (
            <span>旧版澄清模式</span>
          )}
        </div>
        {researches.length > 0 && (!sync || sync.state === 'loading') && (
          <p className="cw-sync-note" role="status">
            正在回读服务端状态…
          </p>
        )}
        {(connection.error || sync?.message) && (
          <div className="cw-connection-alert" role="status">
            <p>{sync?.message || connection.error}</p>
            <button
              type="button"
              className="cw-quiet"
              onClick={() => {
                void live.connect()
                void live.refresh(thread.id)
              }}
            >
              <Icon name="reset" />
              重新读取状态
            </button>
            {sync?.retrySubmission && researches.at(-1)?.turns.at(-1)?.transport !== 'rejected' && (
              <button
                type="button"
                className="cw-quiet"
                disabled={recoveryDisabled}
                onClick={() => void live.retrySubmission(thread.id)}
              >
                重试同一提交
              </button>
            )}
            {researches.length > 0 && (
              <button
                type="button"
                className="cw-quiet"
                onClick={() => controller.dispatch({ type: 'new', source: 'live' })}
              >
                新建研究并保留记录
              </button>
            )}
          </div>
        )}
        {!researches.length && (
          <div className="cw-empty">
            <span className="cw-empty-mark">
              <Icon name="sparkles" />
            </span>
            <h2>
              今天，想深入
              <br />
              了解什么？
            </h2>
            <p>输入问题，由研究助手确认范围、检索资料并生成报告。</p>
          </div>
        )}
        {researches.map((run) => (
          <article className="cw-message-pair" key={run.id} data-run-id={run.id} data-source="live">
            {run.config.selection && (
              <details className="cw-config-history">
                <summary>本轮配置</summary>
                {run.config.models.map((item) => (
                  <p key={item.role}>
                    {roleLabels[item.role] ?? item.role}：{item.model} · {item.provider}
                    {item.max_tokens ? ` · ${item.max_tokens} tokens` : ''}
                  </p>
                ))}
                <p>
                  Skills 允许集合：
                  {run.config.selection.skills.mode === 'auto'
                    ? '自动'
                    : run.config.selection.skills.allowed.join('、') || '无'}
                </p>
                <p>
                  实际已加载：
                  {[
                    ...new Set(
                      run.events
                        .filter(
                          (event) =>
                            event.tool === 'load_skill' &&
                            event.kind === 'tool_finished' &&
                            event.query,
                        )
                        .map((event) => event.query),
                    ),
                  ].join('、') || '暂无成功加载记录'}
                </p>
              </details>
            )}
            {run.messages.map((message) =>
              message.type === 'human' ? (
                <div className="cw-user-message" key={message.id}>
                  <div className="cw-user-bubble">{message.content}</div>
                  <div className="cw-message-meta">
                    {run.config.models.find((model) => model.role === 'RESEARCHER')?.model} ·{' '}
                    {run.config.selection?.skills.mode === 'manual'
                      ? `允许 ${run.config.selection.skills.allowed.length} 项 Skills`
                      : '自动 Skills'}
                  </div>
                </div>
              ) : (
                <div className="cw-agent-message" key={message.id}>
                  <span className="cw-agent-icon">
                    <Icon name="asterisk" />
                  </span>
                  <div className="cw-agent-content">
                    <div className="cw-agent-name">Deep Research</div>
                    <p className="cw-agent-text cw-live-text">{message.content}</p>
                  </div>
                </div>
              ),
            )}
            {run.turns.map(
              (turn, i) =>
                turn.proposal && (
                  <ScopeCard
                    key={turn.id}
                    controller={controller}
                    turn={turn}
                    index={i + 1}
                    active={
                      !controller.demo.active &&
                      thread.source === 'live' &&
                      run === researches.at(-1) &&
                      run.status === 'awaiting_input' &&
                      run.phase === 'clarify' &&
                      turn === run.turns.at(-1) &&
                      turn.proposal.research_id === run.id &&
                      turn.proposal.proposal_turn_id === turn.id &&
                      run.execution?.status === 'completed'
                    }
                  />
                ),
            )}
            <div className="cw-agent-message">
              <span className="cw-agent-icon">
                <Icon name="asterisk" />
              </span>
              <div className="cw-agent-content">
                <div className="cw-activity" data-testid="live-status" data-status={run.status}>
                  <div className="cw-activity-title" role="status">
                    <Icon name="activity" />
                    <span>
                      {run.execution?.status === 'interrupted'
                        ? '执行已中断'
                        : run.execution?.status === 'blocked'
                          ? '执行状态待核实'
                          : run.status === 'awaiting_input' && run.turns.at(-1)?.proposal
                            ? '等待确认'
                            : liveStatusText[run.status]}
                    </span>
                  </div>
                  <p className="cw-muted">
                    {run.status === 'awaiting_input' &&
                    run.turns.at(-1)?.proposal?.status === 'needs_input'
                      ? '请查看提案中的补充提示。'
                      : run.status === 'awaiting_input'
                        ? run.execution?.tasks?.some((task) => task.recovery)
                          ? '研究出现覆盖缺口，请打开任务选择恢复方式。'
                          : run.execution?.tasks?.some((task) => task.status === 'awaiting_input')
                            ? '请在下方回答待答子任务。'
                            : run.turns.at(-1)?.proposal
                              ? '等待你确认研究范围。'
                              : '请在下方回答澄清问题，继续本轮研究。'
                        : run.turns.at(-1)?.transport === 'sending'
                          ? '正在提交研究问题…'
                          : run.status === 'running'
                            ? runningCaption(
                                run,
                                run === controller.liveRun ? controller.nodes : undefined,
                              )
                            : livePhaseText[run.phase]}
                  </p>
                  {run.status === 'running' && run.phase === 'research' && (
                    <ResearchProgress run={run} />
                  )}
                  <button
                    type="button"
                    className="cw-open-graph"
                    onClick={() => inspectNode(currentLiveNode(run), run.id)}
                  >
                    查看当前步骤
                    <Icon name="external" />
                  </button>
                </div>
                {run.execution?.tasks?.map((task) => (
                  <section
                    key={task.id}
                    className="cw-sync-note"
                    data-testid="research-task"
                    data-status={task.status}
                  >
                    <strong>
                      {task.topic} · {taskStatusCaption(task)}
                    </strong>
                    {(task.status === 'awaiting_input' || task.status === 'completed') && (
                      <a className="cw-quiet" href={`#tasks/${thread.id}/${run.id}/${task.id}`}>
                        打开任务
                      </a>
                    )}
                    {task.question && <p>{task.question}</p>}
                    {task.sources.length > 0 && <p>已保存 {task.sources.length} 个来源</p>}
                    {task.note && (
                      <details>
                        <summary>查看研究结论</summary>
                        <ReportText>{task.note}</ReportText>
                      </details>
                    )}
                    {task.source_evidence.length > 0 && (
                      <details>
                        <summary>查看来源原文</summary>
                        {task.source_evidence.map((evidence, index) => (
                          <div key={`${evidence.url}-${index}`}>
                            {safeHttpUrl(evidence.url) && (
                              <a href={evidence.url} target="_blank" rel="noreferrer">
                                {evidence.url}
                              </a>
                            )}
                            <blockquote>{evidence.text}</blockquote>
                          </div>
                        ))}
                      </details>
                    )}
                  </section>
                ))}
                {run.execution && executionMessage(run.execution) && (
                  <div
                    className="cw-connection-alert"
                    role="status"
                    data-testid="execution-recovery-note"
                  >
                    <p>{executionMessage(run.execution)}</p>
                    {run.id === researches.at(-1)?.id && (
                      <>
                        {run.execution.retry_allowed && (
                          <button
                            type="button"
                            className="cw-quiet"
                            disabled={recoveryDisabled}
                            onClick={() => void live.retrySubmission(thread.id)}
                          >
                            重试同一提交
                          </button>
                        )}
                        {run.execution.recovery.allowed &&
                          run.execution.recovery.reason === 'add_report_evidence' &&
                          !run.turns.at(-1)?.recoveryRequest && (
                            <form
                              className="cw-report-evidence-form"
                              onSubmit={(event) => {
                                event.preventDefault()
                                const url = new FormData(event.currentTarget).get('source-url')
                                if (typeof url === 'string')
                                  void live.recoverExecution(thread.id, url.trim())
                              }}
                            >
                              <label>
                                补充证据链接
                                <input
                                  name="source-url"
                                  type="url"
                                  pattern="https://.+"
                                  required
                                  maxLength={2048}
                                />
                              </label>
                              <button
                                type="submit"
                                className="cw-quiet"
                                disabled={recoveryDisabled}
                              >
                                添加证据并重审
                              </button>
                            </form>
                          )}
                        {run.execution.recovery.allowed &&
                          (run.execution.recovery.reason !== 'add_report_evidence' ||
                            run.turns.at(-1)?.recoveryRequest) && (
                            <button
                              type="button"
                              className="cw-quiet"
                              disabled={recoveryDisabled}
                              onClick={() => void live.recoverExecution(thread.id)}
                            >
                              {run.turns.at(-1)?.recoveryRequest
                                ? '重试恢复请求'
                                : run.execution.recovery.reason === 'retry_report_review'
                                  ? '重试审核'
                                  : run.execution.recovery.reason === 'revise_report'
                                    ? '继续修订报告'
                                    : run.execution.recovery.reason === 'retry_report_generation'
                                      ? '重试生成报告'
                                      : run.execution.recovery.node === 'final_report_generation'
                                        ? interruptedReview(run.execution)
                                          ? '继续审核报告'
                                          : '继续生成报告'
                                        : run.execution.recovery.reason ===
                                            'continue_without_unknown_tasks'
                                          ? '跳过回执未知的任务并继续'
                                          : '从检查点继续'}
                            </button>
                          )}
                        <button
                          type="button"
                          className="cw-quiet"
                          onClick={() => controller.dispatch({ type: 'new', source: 'live' })}
                        >
                          新建研究并保留记录
                        </button>
                      </>
                    )}
                  </div>
                )}
                {(run.eventRecovery?.gap ||
                  (live.replayStates[thread.id] &&
                    live.replayStates[thread.id].runId === run.turns.at(-1)?.runId &&
                    live.replayStates[thread.id]?.state !== 'ready')) && (
                  <p className="cw-sync-note" role="status" data-testid="event-recovery-note">
                    {run.eventRecovery?.unconfirmedBefore
                      ? '部分进度记录无法确认，此前任务是否继续尚未确认；已保留可读取的任务与结果。'
                      : run.eventRecovery?.gap ||
                          live.replayStates[thread.id]?.state === 'incomplete'
                        ? '部分进度记录无法确认，已保留可读取的任务与结果。研究状态以服务端回读为准。'
                        : '进度记录暂时无法回读，正在重试；已显示的任务与结果会保留。'}
                  </p>
                )}
                {run.brief && (
                  <button
                    type="button"
                    className="cw-brief cw-row"
                    onClick={() => inspectNode('brief', run.id)}
                  >
                    <span className="cw-brief-icon">
                      <Icon name="file-text" />
                    </span>
                    <span>
                      <span className="cw-small cw-strong">研究简报</span>
                      <span className="cw-brief-foot">研究范围已确认 · 查看实际简报</span>
                    </span>
                    <span className="cw-spacer" />
                    <Icon name="next" />
                  </button>
                )}
                <ReportReviewNotice research={run} />
                {run.errors.some(
                  (error) => error.code !== 'report_failed' || !hasUnpublishedReview(run),
                ) && (
                  <div className="cw-research-errors" role="status">
                    {run.errors
                      .filter(
                        (error) => error.code !== 'report_failed' || !hasUnpublishedReview(run),
                      )
                      .map((error, index) => (
                        <p key={`${error.code}-${index}`}>{error.message}</p>
                      ))}
                  </div>
                )}
                <StableReport
                  thread={thread.live!}
                  research={run}
                  replayState={
                    live.reportReplayStates[thread.id]?.runId === run.turns.at(-1)?.runId
                      ? live.reportReplayStates[thread.id]?.state
                      : undefined
                  }
                />
                {run.report && (
                  <LazyReportCard
                    {...reportDetails(run)}
                    markdown={run.report}
                    testId="live-report"
                    disclaimer="报告由模型自动生成，事实与引用请以来源原文为准。"
                  />
                )}
                {run.status === 'partial' && !run.report && run.notes.length > 0 && (
                  <details className="cw-report-message" open>
                    <summary>已保留的研究笔记</summary>
                    <ReportText>{run.notes.join('\n\n---\n\n')}</ReportText>
                  </details>
                )}
                {run.sources.length > 0 && (
                  <section className="cw-sources" aria-label="检索来源">
                    <h3>检索来源 · {run.sources.length}</h3>
                    <p className="cw-muted">本轮搜索返回的来源；报告中的引用编号以报告正文为准。</p>
                    <ul>
                      {run.sources.map((source) => (
                        <li key={source.url}>
                          <a
                            href={safeHttpUrl(source.url)}
                            target="_blank"
                            rel="noopener noreferrer"
                          >
                            {source.title}
                          </a>
                          <span>{source.url}</span>
                        </li>
                      ))}
                    </ul>
                  </section>
                )}
              </div>
            </div>
          </article>
        ))}
        <div ref={end} />
      </div>
      <Composer controller={controller} />
    </section>
  )
}
