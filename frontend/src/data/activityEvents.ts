import { z } from 'zod'
import type { LiveResearch } from './liveSchema'
import type { NodeDetail } from './schema'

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
    ]),
    kind: z.enum(['running', 'retry_wait', 'finished', 'failed']),
    attempt: z.number().int().positive().max(6),
    max_attempts: z.number().int().positive().max(6),
    elapsed_ms: z.number().int().nonnegative(),
    delay_ms: z.number().int().nonnegative().optional(),
    reason: z.enum(['timeout', 'connection', 'validation', 'unavailable', 'cancelled']).optional(),
  })
  .refine((e) => e.attempt <= e.max_attempts && (e.kind !== 'retry_wait' || e.attempt > 1))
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

const operations: Record<ActivityEvent['operation'], string> = {
  model_request: '模型',
  search: '检索工具',
  read_page: '网页读取工具',
  load_skill: 'Skills 工具',
  think_tool: '进度检查工具',
  tool_call: '工具',
  report_generation: '报告模型',
}
const reasons = {
  timeout: '请求超时',
  connection: '连接中断',
  validation: '结果校验未通过',
  unavailable: '请求未成功',
  cancelled: '调用已中断',
}

export function activityCaption(event: ActivityEvent) {
  const operation = operations[event.operation]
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
) {
  const turn = run?.turns.at(-1)
  const currentRun = run?.execution?.run_id ?? turn?.runId
  const logs = run?.activityLogs ?? []
  const belongs = (event: ActivityEvent) =>
    event.research_id === run?.id &&
    event.turn_id === turn?.id &&
    (node.researcher
      ? event.task_id === node.id.replace(/^researcher-/, '')
      : !event.task_id && event.node_id === node.backendId)
  const timeline: [string, string, string][] = logs
    .flatMap((log) => log.events.filter(belongs))
    .sort((a, b) => Date.parse(a.at) - Date.parse(b.at) || a.sequence - b.sequence)
    .map((e) => [
      new Date(e.at).toLocaleTimeString('zh-CN', { hour12: false }),
      activityCaption(e),
      [
        `已用 ${(e.elapsed_ms / 1000).toFixed(1)} 秒`,
        `最多 ${e.max_attempts} 次应用层请求`,
        e.reason ? reasons[e.reason] : '',
      ]
        .filter(Boolean)
        .join(' · '),
    ])
  const log = logs.find((l) => l.runId === currentRun)
  if (
    !log ||
    run?.status !== 'running' ||
    ['blocked', 'interrupted', 'completed'].includes(run.execution?.status ?? '')
  )
    return { timeline }
  if (log.gap)
    return { timeline, notice: timeline.length ? '调用记录不完整 · 当前状态未确认' : undefined }
  const latest = new Map<string, ActivityEvent>()
  for (const event of log.events) {
    if (event.sequence <= log.unconfirmedBefore) continue
    if (belongs(event)) latest.set(event.call_id, event)
  }
  // A missing predecessor must not make a later start look confirmed.
  const contiguous = log.events.every((e, i) => e.sequence === i + 1)
  if (!contiguous)
    return { timeline, notice: timeline.length ? '调用记录不完整 · 当前状态未确认' : undefined }
  const lastObserved = log.events.filter(belongs).at(-1)
  if (
    lastObserved &&
    ['running', 'retry_wait'].includes(lastObserved.kind) &&
    (log.sealed || lastObserved.sequence <= log.unconfirmedBefore)
  )
    return { timeline, notice: '调用状态未确认' }
  const pending = [...latest.values()]
    .filter((e) => !log.sealed && ['running', 'retry_wait'].includes(e.kind))
    .sort((a, b) => b.sequence - a.sequence)
  const last = pending[0]
  return {
    timeline,
    caption: last
      ? `${activityCaption(last)}${pending.length > 1 ? ` · ${pending.length} 项调用并行` : ''}`
      : undefined,
  }
}

export function withNodeActivity(run: LiveResearch | undefined, node: NodeDetail): NodeDetail {
  const activity = nodeActivity(run, node)
  return {
    ...node,
    caption:
      node.status === 'running'
        ? (activity.caption ?? activity.notice ?? node.caption)
        : node.caption,
    tool:
      node.status === 'running' ? (activity.caption ?? activity.notice ?? node.tool) : node.tool,
    events: [...node.events, ...activity.timeline],
  }
}
