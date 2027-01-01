import type { GraphValues, LiveResearch, SubmissionReceipt } from './liveSchema'
import { scopeTimeline } from './scoping'
import { nodeActivity, withNodeActivity } from './activityEvents'
import { reportReviewSchema, sameSelection } from './liveSchema'
import type { NodeDetail, NodeStatus } from './schema'
import type { ServerRun } from '../api/langgraph'
import { eventTimeline, getResearcherNodes, mergeResearchEvents } from './researchEvents'
import { matchesWorkflowBinding, currentWorkflowNode, getWorkflowNodes } from './workflowRuntime'
import { mergeUsageSummary } from './researchUsage'
import { mergeResearchCoverage } from './researchCoverage'
import {
  mergeReportVersions,
  overlayReportReviews,
  reportReviewMatchesOwner,
  selectReportReview,
} from './reportVersions'

export const liveStatusText = {
  running: '运行中',
  awaiting_input: '等待补充',
  succeeded: '研究完成',
  failed: '研究失败',
  partial: '部分完成',
}
export const livePhaseText = {
  clarify: '确认研究范围',
  brief: '生成研究简报',
  research: '研究与资料检索',
  writing: '撰写最终报告',
  complete: '本轮研究已结束',
}
export const roleLabels: Record<string, string> = {
  SCOPING: '范围与简报',
  SUPERVISOR: '研究协调',
  RESEARCHER: '研究员',
  SUMMARIZATION: '网页摘要',
  COMPRESSION: '笔记压缩',
  FINAL_REPORT: '最终报告',
}
export const currentLiveNode = (run?: LiveResearch) =>
  run?.workflow
    ? currentWorkflowNode(run)
    : !run
      ? 'clarify'
      : {
          clarify: 'clarify',
          brief: 'brief',
          research: 'supervisor',
          writing: 'report',
          complete: 'report',
        }[run.phase]

export function safeHttpUrl(url: string): string | undefined {
  try {
    const parsed = new URL(url)
    if (['http:', 'https:'].includes(parsed.protocol) && !parsed.username && !parsed.password)
      return parsed.href
  } catch {
    /* Not a navigable source. */
  }
  return undefined
}

export type ReportStatus = 'done' | 'partial' | 'demo' | 'writing' | 'unconfirmed'

export function reportDetails(run: LiveResearch) {
  const delegated = run.events.filter((event) => event.kind === 'delegated')
  // Research time: from the first delegation, so waiting on the user's answers is not counted.
  const started = Math.min(...run.events.map((event) => Date.parse(event.at)))
  const finished = Date.parse(run.observations.at(-1)?.at ?? '')
  const seconds = Math.round((finished - started) / 1000)
  const status: ReportStatus =
    run.status === 'succeeded' ? 'done' : run.status === 'partial' ? 'partial' : 'unconfirmed'
  return {
    status,
    topic: run.turns[0].scope
      ? run.prompt
      : ([...run.turns].reverse().find((turn) => !turn.taskId)?.text ?? run.prompt),
    lanes: run.execution?.tasks?.length ?? new Set(delegated.map((event) => event.task_id)).size,
    retrievedCount: run.sources.length,
    reportReview: run.reportReview,
    reviewedSources: run.sources,
    duration:
      seconds > 0
        ? seconds < 60
          ? `${seconds} 秒`
          : `${Math.floor(seconds / 60)} 分 ${seconds % 60} 秒`
        : undefined,
    model: run.config.models?.find((item) => item.role === 'FINAL_REPORT')?.model,
  }
}

function textContent(content: unknown): string {
  if (typeof content === 'string') return content
  if (Array.isArray(content))
    return content
      .map((block) => (typeof block?.text === 'string' ? block.text : ''))
      .filter(Boolean)
      .join('\n')
  return ''
}

export function snapshotMatchesResearch(run: LiveResearch, values: GraphValues, threadId: string) {
  const turn = run.turns.at(-1)!
  return (
    values.active_research_id === run.id &&
    values.active_turn_id === turn.id &&
    matchesWorkflowBinding(run.workflow, values.workflow_binding, threadId) &&
    (!turn.selection || sameSelection(turn.selection, values.effective_config?.selection))
  )
}

export function applySnapshot(
  run: LiveResearch,
  server: ServerRun,
  values: GraphValues,
  expectedAttemptId?: string,
  acceptedAttempts?: SubmissionReceipt['attempts'],
): LiveResearch {
  const turn = run.turns.at(-1)!
  const matches = snapshotMatchesResearch(run, values, server.thread_id)
  const apiFailed = ['error', 'timeout', 'interrupted'].includes(server.status)
  const apiRunning = ['pending', 'running'].includes(server.status)
  const previousReportOwned =
    !!run.report &&
    !!run.reportIdentity &&
    run.reportIdentity.turnId === turn.id &&
    (!!run.execution?.attempts.some(
      (attempt) =>
        attempt.run_id === run.reportIdentity?.runId &&
        attempt.attempt_id === run.reportIdentity?.attemptId,
    ) ||
      (run.reportIdentity.runId === server.run_id &&
        run.reportIdentity.attemptId ===
          (expectedAttemptId ?? run.execution?.attempt_id ?? server.run_id)))
  const next = {
    ...run,
    turns: run.turns.map((t) =>
      t.id === turn.id ? { ...t, runId: server.run_id, transport: 'accepted' as const } : t,
    ),
  }
  if (matches) {
    const owner = {
      turns: next.turns,
      attempts: acceptedAttempts ?? run.execution?.attempts,
      runId: server.run_id,
      turnId: turn.id,
      attemptId:
        expectedAttemptId ??
        run.execution?.attempts.find((attempt) => attempt.run_id === server.run_id)?.attempt_id ??
        run.execution?.attempt_id ??
        server.run_id,
    }
    next.reportVersions = overlayReportReviews(
      mergeReportVersions(run.reportVersions, values.report_versions, run.id, owner),
      values.report_reviews,
      run.id,
      owner,
    )
    if (values.report_selection !== undefined) next.reportSelection = values.report_selection
    if ('research_coverage' in values)
      next.researchCoverage = mergeResearchCoverage(
        run.researchCoverage,
        values.research_coverage,
        run.id,
      )
    next.usageSummary = mergeUsageSummary(
      run.usageSummary,
      values.usage_summary,
      run.id,
      server.run_id,
    )
    next.config = values.effective_config ?? run.config
    next.phase = values.research_phase ?? run.phase
    const proposal = values.scoping
    if (
      proposal &&
      proposal.research_id === run.id &&
      turn.scope &&
      proposal.proposal_turn_id === turn.id &&
      !apiRunning &&
      values.research_status === 'awaiting_input'
    ) {
      next.turns = next.turns.map((t) => (t.id === turn.id ? { ...t, proposal,
        ...(values.scoping_display
          ? { proposalDisplay: values.scoping_display } : {}) } : t))
    }
    next.brief = values.research_brief ?? ''
    if (run.workflow) next.organizedNotes = values.organized_notes
    next.notes = (values.notes ?? []).filter(
      (note) => note.trim() && !note.trimStart().startsWith('## 研究未完成'),
    )
    next.sources = (values.sources ?? []).filter((source) => safeHttpUrl(source.url))
    next.errors = values.research_errors ?? []
    next.events = mergeResearchEvents(run, values.research_events ?? [])
    const hasReportIdentity = !!(
      values.report_run_id ||
      values.report_turn_id ||
      values.report_attempt_id ||
      values.report_writing_attempt_id
    )
    const reportOwned =
      !hasReportIdentity ||
      (values.report_run_id === server.run_id &&
        values.report_turn_id === turn.id &&
        values.report_attempt_id ===
          (expectedAttemptId ?? run.execution?.attempt_id ?? server.run_id) &&
        !!values.report_writing_attempt_id)
    const readableVersion = (values.report_versions ?? []).find(
      (version) =>
        version.complete === true &&
        typeof version.text === 'string' &&
        version.text.trim() &&
        version.research_id === run.id,
    )
    next.report =
      values.report_research_id === run.id &&
      reportOwned &&
      !apiRunning &&
      ['succeeded', 'partial'].includes(values.research_status ?? '')
        ? (values.final_report ?? readableVersion?.text ?? '')
        : ''
    next.reportIdentity =
      next.report && hasReportIdentity
        ? {
            runId: values.report_run_id!,
            turnId: values.report_turn_id!,
            attemptId: values.report_attempt_id!,
            writingAttemptId: values.report_writing_attempt_id!,
          }
        : undefined
    // A user-requested revision can start a new run on the same accepted turn.
    // Keep the already published version readable while that attempt writes;
    // this is local history only and never fills the server's final_report.
    if (previousReportOwned && (apiRunning || apiFailed || !next.report)) {
      next.report = run.report
      next.reportIdentity = run.reportIdentity
    }
    const messages = (values.messages ?? []).flatMap((message, i) =>
      ['human', 'ai'].includes(message.type) && message.name !== 'final_report'
        ? [
            {
              id: message.id || `${run.id}-${i}`,
              type: message.type as 'human' | 'ai',
              content: textContent(message.content),
              name: message.name ?? undefined,
            },
          ]
        : [],
    )
    // The server owns assistant messages. Retain only a locally submitted human
    // message that has not reached the visible checkpoint yet.
    next.messages = [
      ...messages,
      ...run.messages.filter(
        (m) => m.type === 'human' && !messages.some((serverMessage) => serverMessage.id === m.id),
      ),
    ]
    next.status = apiRunning ? 'running' : (values.research_status ?? 'failed')
    if (next.status === 'succeeded' && !next.report.trim() && !next.reportVersions?.length) {
      next.status = next.notes.length ? 'partial' : 'failed'
      next.errors = [
        ...next.errors,
        {
          code: 'missing_report',
          message: '运行结束但未返回本轮报告。',
          node: 'final_report_generation',
        },
      ]
    }
    if (!apiRunning && next.status === 'running') {
      next.status = next.notes.length ? 'partial' : 'failed'
      next.errors = [
        ...next.errors,
        {
          code: 'incomplete_run',
          message: '运行已结束，但研究流程未完成。',
          node: currentLiveNode(next),
        },
      ]
    }
  }
  if (apiFailed) {
    next.status = matches && next.notes.length ? 'partial' : 'failed'
    next.report = matches && previousReportOwned ? run.report : ''
    next.reportIdentity = next.report ? run.reportIdentity : undefined
    next.errors = [
      ...next.errors,
      {
        code: `run_${server.status}`,
        message:
          server.status === 'timeout'
            ? '服务端运行超时。'
            : server.status === 'interrupted'
              ? '服务端运行已中断。'
              : '服务端运行失败，请检查后端日志。',
        node: currentLiveNode(next),
      },
    ]
  }
  if (!matches && !apiRunning && !apiFailed) {
    next.reportVersions = undefined
    next.reportSelection = undefined
    next.researchCoverage = undefined
    next.usageSummary = undefined
    next.status = 'failed'
    next.report = ''
    next.errors = [
      {
        code: 'state_mismatch',
        message: '未读到本次提交对应的状态；旧研究结果不会用于本轮。请重新读取状态。',
        node: 'clarify_with_user',
      },
    ]
  }
  if (matches || !next.report) {
    const reportOwner = {
      research_id: run.id,
      run_id: next.reportIdentity?.runId ?? server.run_id,
      turn_id: next.reportIdentity?.turnId ?? turn.id,
      attempt_id: next.reportIdentity?.attemptId ?? expectedAttemptId ?? run.execution?.attempt_id,
    }
    const review =
      next.report && next.reportIdentity
        ? selectReportReview(
            values.report_reviews,
            [
              undefined,
              next.report === run.report && previousReportOwned ? run.reportReview : undefined,
            ],
            (review) =>
              review.writing_attempt_id === next.reportIdentity?.writingAttemptId &&
              reportReviewMatchesOwner(review, reportOwner),
          )
        : undefined
    const parsed = reportReviewSchema.safeParse(review)
    next.reportReview = parsed.success ? parsed.data : undefined
  }
  next.reportReviewResult =
    matches && !apiRunning && !apiFailed ? values.report_reviews?.at(-1) : undefined
  next.reportReviews = matches ? values.report_reviews : undefined
  next.errors = next.errors.filter(
    (error, index, errors) =>
      errors.findIndex(
        (other) =>
          other.code === error.code && other.node === error.node && other.message === error.message,
      ) === index,
  )
  const observation = { at: new Date().toISOString(), phase: next.phase, status: next.status }
  if (
    run.observations.at(-1)?.phase !== next.phase ||
    run.observations.at(-1)?.status !== next.status
  )
    next.observations = [...run.observations, observation]
  return next
}

export function runningCaption(run: LiveResearch, visibleNodes?: NodeDetail[]) {
  const fallback = livePhaseText[run.phase]
  if (!run.activityLogs?.length) return fallback
  if (
    !visibleNodes?.length &&
    run.phase === 'writing' &&
    !run.workflow &&
    !run.execution?.tasks?.some((task) => task.status === 'running')
  ) {
    const { caption } = nodeActivity(
      run,
      {
        id: 'report',
        backendId: 'final_report_generation',
        researcher: false,
      },
      false,
    )
    return caption?.includes('请求') ? caption : fallback
  }
  const nodes = visibleNodes?.length ? visibleNodes : getLiveNodes(run)
  return (
    nodes.find((node) => node.status === 'running' && node.caption.includes('请求'))?.caption ??
    fallback
  )
}

export function getLiveNodes(run?: LiveResearch): NodeDetail[] {
  if (run?.workflow) return getWorkflowNodes(run)
  const ids = ['clarify', 'brief', 'supervisor', 'report']
  const active = ids.indexOf(currentLiveNode(run))
  const scope = run ? scopeTimeline(run) : []
  const titles = ['澄清需求', '研究简报', '研究协调器', '最终报告']
  const backendIds = [
    'clarify_with_user',
    'write_research_brief',
    'supervisor_subgraph',
    'final_report_generation',
  ]
  const mainNodes: NodeDetail[] = ids.map((id, index) => {
    let status: NodeStatus =
      !run || index > active ? 'pending' : index < active ? 'completed' : 'running'
    if (run?.status === 'awaiting_input' && index === active) status = 'waiting'
    if (run?.status === 'succeeded') status = 'completed'
    if (run && ['failed', 'partial'].includes(run.status)) {
      if (index === active) status = run.status === 'failed' ? 'failed' : 'partial'
      if (run.errors.some((error) => [id, backendIds[index]].includes(error.node)))
        status = run.status === 'failed' ? 'failed' : 'partial'
    }
    const output =
      !run || status === 'pending'
        ? '尚未执行，暂无输出。'
        : id === 'clarify'
          ? run.messages
              .filter((m) => m.type === 'ai')
              .map((m) => m.content)
              .join('\n\n')
          : id === 'brief'
            ? run.brief
            : id === 'supervisor'
              ? run.notes.join('\n\n')
              : run.report
    return {
      id,
      title: titles[index],
      shortTitle: titles[index],
      icon: ['messages-square', 'file-text', 'network', 'file-check-2'][index],
      path: `research_agent_full / ${backendIds[index]}`,
      backendId: backendIds[index],
      status,
      caption: {
        pending: '待执行',
        waiting: '等待补充',
        running: '执行中',
        completed: '已完成',
        failed: '失败',
        partial: '部分完成',
      }[status],
      description: [
        '根据本轮对话确认研究范围，必要时等待补充回答。',
        '后端根据确认后的要求生成的实际研究简报。',
        '由后端协调研究员、自动加载 Skills 并检索资料。',
        '根据有效研究笔记撰写报告；结果归属于本轮研究。',
      ][index],
      duration: '—',
      countLabel: id === 'supervisor' || id === 'report' ? '检索来源' : '对话消息',
      count:
        run && status !== 'pending'
          ? String(
              id === 'supervisor' || id === 'report' ? run.sources.length : run.messages.length,
            )
          : '—',
      tool: status === 'pending' ? '等待开始' : titles[index],
      query:
        run?.errors
          .filter((error) => [id, backendIds[index]].includes(error.node))
          .map((error) => error.message)
          .join('\n') || '阶段状态来自服务端检查点。',
      input:
        !run || status === 'pending'
          ? '等待输入。'
          : id === 'clarify'
            ? run.turns.map((t) => t.text).join('\n\n')
            : id === 'brief'
              ? run.messages.map((m) => m.content).join('\n\n')
              : run.brief,
      output:
        output ||
        (status === 'failed' || status === 'partial'
          ? '本阶段未返回完整结果。'
          : '等待节点返回结果。'),
      events:
        id === 'clarify' && scope.length
          ? scope
          : id === 'supervisor' && run?.events.length
            ? eventTimeline(
                mergeResearchEvents(run, []).filter((event) =>
                  ['delegated', 'completed', 'failed'].includes(event.kind),
                ),
              )
            : (run?.observations ?? [])
                .filter((event) => currentLiveNode({ ...run!, phase: event.phase }) === id)
                .map((event) => [
                  new Date(event.at).toLocaleTimeString('zh-CN', { hour12: false }),
                  `回读：${liveStatusText[event.status]}`,
                  livePhaseText[event.phase],
                  { source: 'observation', event },
                ]),
      notice: id === 'supervisor' && run?.eventRecovery?.gap ? '研究记录不完整' : undefined,
      researcher: false,
    }
  })
  return [...mainNodes.slice(0, 3), ...getResearcherNodes(run), mainNodes[3]].map((node) =>
    withNodeActivity(run, node),
  )
}
