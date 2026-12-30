import { z } from 'zod'
import type { LiveResearch } from './liveSchema'
import type { NodeDetail, NodeEvent } from './schema'

const reviewProgressSchema = z
  .strictObject({
    id: z.uuid(),
    step: z.enum([
      'source_conditions',
      'claim_review',
      'excerpt_review',
      'consistency_review',
      'light_review',
    ]),
    batch: z.number().int().min(1).max(20),
    batches: z.number().int().min(1).max(20),
    checked: z.number().int().nonnegative().max(160),
    total: z.number().int().nonnegative().max(160),
    elapsed_ms: z.number().int().nonnegative(),
    characters: z.number().int().nonnegative(),
    last_data_at: z.iso.datetime({ offset: true }).optional(),
    timeout: z.enum(['idle', 'no_text', 'attempt', 'round']).optional(),
  })
  .refine((r) => r.checked <= r.total && r.batch <= r.batches)

export const activityEventSchema = z
  .strictObject({
    version: z.literal(1),
    id: z.uuid(),
    thread_id: z.string().min(1),
    run_id: z.string().min(1),
    research_id: z.string().min(1),
    turn_id: z.string().min(1),
    sequence: z.number().int().positive(),
    at: z.iso.datetime({ offset: true }),
    node_id: z.string().min(1).max(128),
    task_id: z.uuid().optional(),
    call_id: z.uuid(),
    category: z.enum(['model', 'tool']),
    operation: z.enum([
      'model_request',
      'search',
      'read_page',
      'load_skill',
      'think_tool',
      'tool_call',
      'report_generation',
      'report_review',
      'page_summary',
      'task_progress',
    ]),
    kind: z.enum(['running', 'retry_wait', 'finished', 'failed']),
    attempt: z.number().int().positive().max(6),
    max_attempts: z.number().int().positive().max(6),
    elapsed_ms: z.number().int().nonnegative(),
    delay_ms: z.number().int().nonnegative().optional(),
    http_status: z.number().int().min(400).max(599).optional(),
    source_count: z.number().int().nonnegative().optional(),
    phase: z.enum(['reasoning', 'writing']).optional(),
    review: reviewProgressSchema.optional(),
    outcome: z.enum(['original', 'cached', 'fallback', 'summarized', 'saved', 'paused']).optional(),
    reason: z
      .enum([
        'timeout',
        'connection',
        'validation',
        'unavailable',
        'cancelled',
        'auth',
        'quota',
        'rate_limit',
        'server',
        'invalid_request',
        'incomplete',
        'reasoning_loop',
        'capacity',
      ])
      .optional(),
  })
  .refine((e) => e.attempt <= e.max_attempts && (e.kind !== 'retry_wait' || e.attempt > 1))
  .refine((e) => !e.review || (e.operation === 'report_review' && e.category === 'model'))
export type ActivityEvent = z.infer<typeof activityEventSchema>
export const activityLogSchema = z.object({
  runId: z.string().min(1),
  events: z.array(activityEventSchema),
  sequence: z.number().int().nonnegative(),
  journalId: z.uuid().optional(),
  gap: z.boolean(),
  sealed: z.boolean(),
  unconfirmedBefore: z.number().int().nonnegative(),
  conflict: z.boolean().optional(),
})
export type ActivityLog = z.infer<typeof activityLogSchema>

export const operations: Record<ActivityEvent['operation'], string> = {
  model_request: '模型',
  search: '检索工具',
  read_page: '网页读取工具',
  load_skill: 'Skills 工具',
  think_tool: '进度检查工具',
  tool_call: '工具',
  report_generation: '报告模型',
  report_review: '报告审核',
  page_summary: '网页摘要',
  task_progress: '任务进度',
}
export const reasons = {
  timeout: '请求超时',
  connection: '连接中断',
  validation: '结果校验未通过',
  unavailable: '请求未成功',
  cancelled: '调用已中断',
  server: '服务端异常',
  auth: '鉴权失败',
  quota: '配额耗尽',
  rate_limit: '请求限流',
  invalid_request: '请求被拒绝',
  incomplete: '输出不完整',
  reasoning_loop: '检测到重复推理 · 已关闭响应流',
  capacity: '摘要队列已满',
}

const reviewLabels = {
  light_review: '独立整体审阅',
  source_conditions: '来源条件提取',
  claim_review: '报告断言核验',
  excerpt_review: '引用证据复核',
  consistency_review: '全文一致性与任务覆盖',
}

export const reviewTimeouts = {
  idle: '连续 60 秒未收到有效数据',
  no_text: '连续 180 秒没有有效正文',
  attempt: '单次审核达到 5 分钟上限',
  round: '本轮审核达到累计时限',
}

export function activityTitle(event: ActivityEvent) {
  const r = event.review
  if (!r) return operations[event.operation]
  return reviewLabels[r.step] + (r.batches > 1 ? ` · 第 ${r.batch}/${r.batches} 批` : '')
}

export function activityReason(event: ActivityEvent) {
  return event.review?.timeout
    ? reviewTimeouts[event.review.timeout]
    : event.reason && reasons[event.reason]
}

export function activityCaption(event: ActivityEvent) {
  if (event.operation === 'task_progress')
    return `${event.outcome === 'paused' ? '覆盖缺口 · 等待恢复' : '检索进度'} · 已保存 ${event.source_count ?? 0} 个来源`
  if (event.outcome === 'original') return '直接采用网页原文'
  if (event.outcome === 'cached')
    return event.review ? `${activityTitle(event)} · 已复用` : '复用网页摘要'
  if (event.outcome === 'fallback') return '摘要未完成 · 已回退原文'
  const operation = activityTitle(event)
  if (event.review && event.kind === 'running') {
    const state = !event.phase
      ? '等待数据'
      : event.phase === 'reasoning'
        ? '已收到数据，等待正文'
        : event.review.step === 'light_review'
          ? '正在接收审阅结果'
          : '正在接收审核结果'
    return `${operation} · ${state} · 第 ${event.attempt} 次请求`
  }
  if (event.kind === 'running' && event.phase)
    return `${event.phase === 'reasoning' ? '正在接收模型流，等待正文' : '正在输出报告正文'} · 第 ${event.attempt} 次请求`
  const retry = event.attempt > 1 ? ` · 第 ${event.attempt - 1} 轮重试` : ''
  if (event.kind === 'retry_wait')
    return `${operation}等待第 ${event.attempt - 1} 轮重试${event.delay_ms === undefined ? '' : ` · ${(event.delay_ms / 1000).toFixed(0)} 秒后再次请求`}`
  const state =
    event.kind === 'running' ? '调用中' : event.kind === 'finished' ? '已返回' : '调用失败'
  return `${operation}${state} · 第 ${event.attempt} 次请求${retry}`
}

export function nodeActivity(
  run: LiveResearch | undefined,
  node: Pick<NodeDetail, 'id' | 'backendId' | 'researcher'>,
  includeTimeline = true,
) {
  const turn = run?.turns.at(-1)
  const currentRun = run?.execution?.run_id ?? turn?.runId
  const knownRuns = new Set([
    currentRun,
    turn?.runId,
    turn?.eventRunId,
    ...(run?.execution?.attempts ?? []).map((a) => a.run_id),
  ])
  const logs = (run?.activityLogs ?? []).filter((log) => knownRuns.has(log.runId))
  const timeline: NodeEvent[] = []
  let notice: string | undefined
  let caption: string | undefined
  for (const log of logs) {
    const events = log.events.filter(
      (event) =>
        event.run_id === log.runId &&
        event.research_id === run?.id &&
        event.turn_id === turn?.id &&
        (node.researcher
          ? event.task_id === node.id.replace(/^researcher-/, '')
          : !event.task_id && event.node_id === node.backendId),
    )
    if (!events.length) continue
    const attempt = run?.execution?.attempts?.findIndex((a) => a.run_id === log.runId) ?? -1
    const execution =
      logs.length < 2
        ? undefined
        : attempt >= 0
          ? `第 ${attempt + 1} 次执行`
          : log.runId === currentRun
            ? '本次执行'
            : '历史执行'
    // Continuity belongs to the whole stream, including parallel tasks.
    const gap = log.gap || log.conflict || log.events.some((e, i) => e.sequence !== i + 1)
    const live =
      log.runId === currentRun &&
      run?.status === 'running' &&
      (!run.execution || run.execution.status === 'accepted')
    const latest = new Map(events.map((e) => [e.call_id, e]))
    const pending = [...latest.values()].filter((e) => ['running', 'retry_wait'].includes(e.kind))
    const active = new Set(
      pending.filter((e) => live && !gap && !log.sealed && e.sequence > log.unconfirmedBefore),
    )
    if (gap) notice = live ? '调用记录不完整 · 当前状态未确认' : '历史调用记录不完整'
    else if (live && pending.length && !active.size) notice ??= '调用状态未确认'
    if (active.size) {
      const last = [...active].sort((a, b) => b.sequence - a.sequence)[0]
      caption = activityCaption(last) + (active.size > 1 ? ` · ${active.size} 项调用并行` : '')
    }
    if (!includeTimeline) continue
    for (const e of events) {
      timeline.push([
        new Date(e.at).toLocaleTimeString('zh-CN', { hour12: false }),
        e.kind === 'running' && !e.phase && !e.review
          ? `${operations[e.operation]}开始调用 · 第 ${e.attempt} 次请求`
          : activityCaption(e),
        [
          execution,
          `已用 ${(e.elapsed_ms / 1000).toFixed(1)} 秒`,
          e.operation === 'task_progress' ||
          e.reason === 'capacity' ||
          ['cached', 'original'].includes(e.outcome ?? '')
            ? ''
            : `最多 ${e.max_attempts} 次应用层请求`,
          e.http_status ? `HTTP ${e.http_status}` : '',
          activityReason(e),
          e.review && e.review.total ? `已处理 ${e.review.checked}/${e.review.total} 条断言` : '',
          e.review?.characters ? `有效输出 ${e.review.characters} 字符` : '',
        ]
          .filter(Boolean)
          .join(' · '),
        { source: 'activity', event: e, current: active.has(e), execution },
      ])
    }
  }
  return { timeline, notice, caption }
}

export function withNodeActivity(run: LiveResearch | undefined, node: NodeDetail): NodeDetail {
  const activity = nodeActivity(run, node)
  const status = node.status === 'running' ? (activity.caption ?? activity.notice) : undefined
  return {
    ...node,
    caption: status ?? node.caption,
    tool: status ?? node.tool,
    notice: [node.notice, activity.notice].filter(Boolean).join(' · ') || undefined,
    events: [...node.events, ...activity.timeline],
  }
}
