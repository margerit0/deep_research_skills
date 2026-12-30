import { lazy, memo, Suspense, useEffect, useId, useRef, useState, type ReactNode } from 'react'
import type { LiveResearch, LiveThread, SubmissionReceipt } from '../data/liveSchema'
import { activityCaption } from '../data/activityEvents'
import type { WorkspaceController } from '../state/useWorkspace'
import {
  currentLiveNode,
  runningCaption,
  livePhaseText,
  liveStatusText,
  safeHttpUrl,
  roleLabels,
} from '../data/live'
import { executionMessage, interruptedReview } from '../data/executionRecovery'
import { taskStatusCaption } from '../data/researchEvents'
import { proposalGenerationFailed } from '../data/scoping'
import { Composer } from './Composer'
import { ScopeCard, ScopeClues } from './ScopeCard'
import { Icon } from './Icon'
import { ReportReviewNotice, hasUnpublishedReview } from './ReportReviewNotice'
import { LiveReport } from './LiveReport'
import { useReportDelivery } from '../state/useReportDelivery'
import { ResearchUsage } from './ResearchUsage'
import { reportRecoveryMatchesReading } from '../data/reportVersions'
import './researchTasks.css'
import { openResearchScope } from './ResearchCoverage'

const MarkdownReport = lazy(() => import('./ReportText'))

// A new live thread object is created for every delta. Older reports only
// consume the thread's scope and their own immutable research and replay state.
const StableReport = memo(
  LiveReport,
  (prev, next) =>
    prev.research === next.research &&
    prev.replayState === next.replayState &&
    prev.thread.threadId === next.thread.threadId &&
    prev.thread.serverUrl === next.thread.serverUrl,
)

function ResearchStatus({ research: run, thread }: { research: LiveResearch; thread: LiveThread }) {
  const delivery = useReportDelivery(run, thread)
  const label =
    delivery?.presentation.mainLabel ??
    (run.execution?.status === 'interrupted'
      ? '执行已中断'
      : run.execution?.status === 'blocked'
        ? '执行状态待核实'
        : run.status === 'awaiting_input' && run.turns.at(-1)?.proposal
          ? proposalGenerationFailed(run.turns.at(-1))
            ? '等待重试'
            : run.turns.at(-1)?.proposal?.status === 'ready'
              ? '等待确认'
              : '等待补充'
          : liveStatusText[run.status])
  return (
    <span>
      {label}
      {delivery && (
        <>
          <span
            className="cw-verification-state"
            data-state={delivery.presentation.verificationState}
          >
            {delivery.presentation.verificationLabel}
          </span>
          {delivery.presentation.researchRestricted && (
            <button
              type="button"
              className="cw-quiet cw-verification-state"
              aria-label="查看研究范围原因"
              onClick={(event) => openResearchScope(run.id, event.currentTarget)}
            >
              {delivery.presentation.scopeLabel ?? '研究范围受限'} · 查看原因
            </button>
          )}
        </>
      )}
    </span>
  )
}

function ResearchErrors({ research, thread }: { research: LiveResearch; thread: LiveThread }) {
  const delivery = useReportDelivery(research, thread)
  const errors = research.errors.filter(
    (error) => error.code !== 'report_failed' || (!delivery && !hasUnpublishedReview(research)),
  )
  return errors.length > 0 ? (
    <div className="cw-research-errors" role="status">
      {errors.map((error, index) => (
        <p key={`${error.code}-${index}`}>{error.message}</p>
      ))}
    </div>
  ) : null
}

function ExecutionRecoveryNote({
  research,
  thread,
  children,
}: {
  research: LiveResearch
  thread: LiveThread
  children: (
    hasCompleteReport: boolean,
    receipt: SubmissionReceipt,
    canOperateReport: boolean,
  ) => ReactNode
}) {
  const delivery = useReportDelivery(research, thread)
  const receipt = research.execution
  if (!receipt) return null
  const canOperateReport = reportRecoveryMatchesReading(
    receipt,
    delivery?.report.reportSha256,
    !!research.reportVersions?.length || !!research.reportSelection,
  )
  const message =
    delivery && receipt.recovery.reason === 'retry_report_generation'
      ? '完整报告已保留。请回读当前核验与恢复状态，引用前核对待核实内容。'
      : executionMessage(receipt)
  if (!message) return null
  return (
    <div className="cw-connection-alert" role="status" data-testid="execution-recovery-note">
      <p>{message}</p>
      {!canOperateReport && <p>当前阅读版本只读，请先切换到当前受理允许的可操作版本。</p>}
      {children(!!delivery, receipt, canOperateReport)}
    </div>
  )
}

function taskTitle(topic: string) {
  const text = topic.trim() || '研究任务'
  const prefix = text.match(/^.{1,40}/u)![0]
  if (prefix === text) return text
  const subject = text.match(/^研究对象\s*[:：]\s*([^（(。；;\r\n]{1,40})(?=[（(。；;\r\n])/u)
  return subject?.[1].trim() || prefix.match(/^.{8,}?[。；]/u)?.[0] || `${prefix.trimEnd()}…`
}

type Task = NonNullable<SubmissionReceipt['tasks']>[number]

function ResearchTask({ task, href }: { task: Task; href: string }) {
  const topic = task.topic.trim()
  const title = taskTitle(topic)
  const panelId = useId()
  const [expanded, setExpanded] = useState<string>()
  const materials = [
    {
      label: '任务说明',
      available: !!topic && title !== topic,
      render: () => <p className="cw-task-description">{task.topic}</p>,
    },
    {
      label: '研究结论',
      available: !!task.note,
      render: () => task.note && <ReportText>{task.note}</ReportText>,
    },
    {
      label: '来源原文',
      available: task.source_evidence.length > 0,
      render: () =>
        task.source_evidence.map(({ url, text }, index) => (
          <div className="cw-task-evidence" key={`${url}-${index}`}>
            {safeHttpUrl(url) && (
              <a href={url} target="_blank" rel="noreferrer">
                {url}
              </a>
            )}
            <blockquote>{text}</blockquote>
          </div>
        )),
    },
  ].filter((item) => item.available)
  const selected = materials.find((item) => item.label === expanded)
  return (
    <li className="cw-task" data-testid="research-task" data-status={task.status}>
      <div className="cw-task-header">
        <h3>
          {title}{' '}
          <span className="cw-task-status">
            <span aria-hidden="true">·</span> {taskStatusCaption(task)}
          </span>
        </h3>
        {task.sources.length > 0 && (
          <span className="cw-task-count">
            <Icon name="link" />
            已保存 {task.sources.length} 个来源
          </span>
        )}
        {(task.status === 'awaiting_input' || task.status === 'completed') && (
          <a href={href}>
            打开任务 <Icon name="external" />
          </a>
        )}
      </div>
      {task.question && <p className="cw-task-question">{task.question}</p>}
      {materials.length > 0 && (
        <>
          <div className="cw-task-actions">
            {materials.map(({ label }) => (
              <button
                type="button"
                key={label}
                aria-expanded={expanded === label}
                aria-controls={panelId}
                onClick={() => setExpanded(expanded === label ? undefined : label)}
              >
                <span className="cw-sr-only">查看</span>
                {label}
                <Icon name="chevron" />
              </button>
            ))}
          </div>
          <div className="cw-task-material" id={panelId} hidden={!selected}>
            {selected?.render()}
          </div>
        </>
      )}
    </li>
  )
}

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
          {taskTitle(
            run.execution?.tasks?.find((t) => t.id === e.task_id)?.topic ??
              run.events.find((t) => t.task_id === e.task_id && t.topic)?.topic ??
              '研究任务',
          )}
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
  const latest = researches.at(-1)
  const pending = latest?.turns.at(-1)
  const base = latest?.turns.at(-2)
  const draftingClues =
    !controller.demo.active &&
    thread.source === 'live' &&
    latest?.status === 'running' &&
    latest.phase === 'clarify' &&
    pending?.scope?.action === 'revise' &&
    !pending.proposal &&
    base?.proposal?.status === 'needs_input' &&
    base.proposal.research_id === latest.id &&
    base.proposal.proposal_turn_id === base.id &&
    pending.scope.base_turn_id === base.id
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
            <ResearchUsage research={run} />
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
                {(run.config.tavily_config_id || run.config.selection.tavily_provider) && (
                  <p>
                    Tavily 供应商：
                    {run.config.selection.tavily_provider === 'ivanli' ? '第三方 · Ivanli' : '官方'}
                  </p>
                )}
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
            {run === latest && draftingClues && (
              <section className="scope-card" aria-label="补充线索草稿">
                <ScopeClues controller={controller} />
              </section>
            )}
            <div className="cw-agent-message">
              <span className="cw-agent-icon">
                <Icon name="asterisk" />
              </span>
              <div className="cw-agent-content">
                <div className="cw-activity" data-testid="live-status" data-status={run.status}>
                  <div className="cw-activity-title" role="status">
                    <Icon name="activity" />
                    <ResearchStatus research={run} thread={thread.live!} />
                  </div>
                  <p className="cw-muted">
                    {run.status === 'awaiting_input' &&
                    run.turns.at(-1)?.proposal?.status === 'needs_input'
                      ? '提案更新后即可核对研究范围。'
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
                <StableReport
                  thread={thread.live!}
                  research={run}
                  onSelectVersion={(sha256, automatic) =>
                    controller.dispatch({
                      type: 'report-select',
                      researchId: run.id,
                      reportSha256: sha256,
                      automatic,
                      expectedRunId: run.turns.at(-1)?.runId,
                      expectedPreferredReportSha256: run.reportSelection?.preferred_report_sha256,
                    })
                  }
                  replayState={
                    live.reportReplayStates[thread.id]?.runId === run.turns.at(-1)?.runId
                      ? live.reportReplayStates[thread.id]?.state
                      : undefined
                  }
                />
                {!!run.execution?.tasks?.length && (
                  <ul className="cw-task-list" aria-label="研究任务">
                    {run.execution.tasks.map((task) => (
                      <ResearchTask
                        key={task.id}
                        task={task}
                        href={`#tasks/${thread.id}/${run.id}/${task.id}`}
                      />
                    ))}
                  </ul>
                )}
                {run.execution && executionMessage(run.execution) && (
                  <ExecutionRecoveryNote research={run} thread={thread.live!}>
                    {(hasCompleteReport, receipt, canOperateReport) =>
                      run.id === researches.at(-1)?.id ? (
                        <>
                          {receipt.retry_allowed && (
                            <button
                              type="button"
                              className="cw-quiet"
                              disabled={recoveryDisabled}
                              onClick={() => void live.retrySubmission(thread.id)}
                            >
                              重试同一提交
                            </button>
                          )}
                          {receipt.recovery.allowed &&
                            canOperateReport &&
                            receipt.recovery.reason === 'add_report_evidence' &&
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
                                <p>
                                  {receipt.recovery.report_policy_version === 2
                                    ? '将读取你指定的合规页面，并对同稿执行一次独立审阅。页面读取及审阅模型调用按本轮配置计费。'
                                    : '将读取补充来源，必要时据此修订报告并核验。此操作会调用模型及检索服务，按本轮配置计费。'}
                                </p>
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
                                  {receipt.recovery.report_policy_version === 2
                                    ? '补充证据并审阅'
                                    : '补充证据并核验'}
                                </button>
                              </form>
                            )}
                          {receipt.recovery.allowed &&
                            canOperateReport &&
                            !(
                              hasCompleteReport &&
                              receipt.recovery.reason === 'retry_report_generation'
                            ) &&
                            (receipt.recovery.reason !== 'add_report_evidence' ||
                              run.turns.at(-1)?.recoveryRequest) && (
                              <button
                                type="button"
                                className="cw-quiet"
                                disabled={recoveryDisabled}
                                onClick={() => void live.recoverExecution(thread.id)}
                              >
                                {run.turns.at(-1)?.recoveryRequest
                                  ? '重试恢复请求'
                                  : receipt.recovery.reason === 'retry_report_review'
                                    ? receipt.recovery.report_policy_version === 2
                                      ? '重新审阅'
                                      : '重新核验'
                                    : receipt.recovery.reason === 'revise_report'
                                      ? '修订报告'
                                      : receipt.recovery.reason === 'retry_report_generation'
                                        ? '重试生成报告'
                                        : receipt.recovery.node === 'final_report_generation'
                                          ? interruptedReview(receipt)
                                            ? '继续审核报告'
                                            : '继续生成报告'
                                          : receipt.recovery.reason ===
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
                      ) : null
                    }
                  </ExecutionRecoveryNote>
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
                <ReportReviewNotice research={run} thread={thread.live!} />
                <ResearchErrors research={run} thread={thread.live!} />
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
