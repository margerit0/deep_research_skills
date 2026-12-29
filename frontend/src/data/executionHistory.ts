import { activityReason, activityTitle, reasons, type ActivityEvent } from './activityEvents'
import type { ResearchEvent } from './liveSchema'
import type { NodeDetail, NodeEvent } from './schema'

export type StepState =
  'done' | 'active' | 'retry' | 'recovered' | 'warning' | 'failed' | 'unknown' | 'info'
export interface HistoryStep {
  id: string
  at: number
  title: string
  summary: string
  state: StepState
  duration?: number
  details: string[]
  topic?: string
}
export type EventFilter = 'all' | 'attention' | 'model' | 'tool'

export function durationText(ms: number) {
  if (ms < 1000) return '< 1 秒'
  if (ms < 60000) return `${Number((ms / 1000).toFixed(1))} 秒`
  const seconds = Math.round(ms / 1000)
  return `${Math.floor(seconds / 60)} 分 ${seconds % 60} 秒`
}

export function preciseDurationText(ms: number) {
  const hours = Math.floor(ms / 3_600_000)
  const minutes = Math.floor((ms % 3_600_000) / 60_000)
  const seconds = Number(((ms % 60_000) / 1000).toFixed(3))
  return [hours ? `${hours} 小时` : '', hours || minutes ? `${minutes} 分` : '', `${seconds} 秒`]
    .filter(Boolean)
    .join(' ')
}

const join = (...parts: (string | undefined | false)[]) => parts.filter(Boolean).join(' · ')
const maybeDuration = (ms: number) => (ms > 0 ? ms : undefined)

// Only these diagnostic fields can leave the inspector. Exclude all free text and identifiers.
function diagnostic([time, , , context]: NodeEvent) {
  const base = { time, source: context?.source ?? 'simulation' }
  switch (context?.source) {
    case 'activity': {
      const e = context.event
      return {
        ...base,
        category: e.category,
        operation: e.operation,
        kind: e.kind,
        attempt: e.attempt,
        max_attempts: e.max_attempts,
        elapsed_ms: e.elapsed_ms,
        delay_ms: e.delay_ms,
        http_status: e.http_status,
        reason: e.reason,
        outcome: e.outcome,
        source_count: e.source_count,
      }
    }
    case 'research': {
      const { kind, round, tool, elapsed_ms, source_count } = context.event
      return { ...base, kind, round, tool, elapsed_ms, source_count }
    }
    case 'scope':
      return { ...base, kind: context.event.kind, turn: context.turn, reason: context.event.reason }
    case 'workflow':
      return { ...base, kind: context.event.kind, elapsed_ms: context.event.elapsed_ms }
    case 'observation':
      return { ...base, kind: context.event.status, phase: context.event.phase }
    case 'http':
      return { ...base, http_status: context.event.status, interrupted: context.event.interrupted }
    default:
      return base
  }
}

function describe(row: NodeEvent, index: number) {
  const [time, title, detail, ctx] = row
  const event = ctx && 'event' in ctx ? ctx.event : undefined
  const id =
    ctx && event && 'id' in event
      ? [ctx.source, 'run_id' in event ? event.run_id : '', event.id].join(':')
      : 'row-' + index
  const at = event ? Date.parse(event.at) : index
  let category: 'model' | 'tool' | undefined
  let state: StepState = 'info'
  switch (ctx?.source) {
    case 'activity': {
      const e = ctx.event
      if (
        e.operation !== 'task_progress' &&
        e.reason !== 'capacity' &&
        !['cached', 'original'].includes(e.outcome ?? '')
      )
        category = e.category
      if (e.outcome === 'paused' || e.outcome === 'fallback') state = 'warning'
      else if (e.kind === 'failed') state = 'failed'
      else if (e.kind === 'retry_wait') state = 'retry'
      else if (e.kind === 'finished') state = 'done'
      else if (ctx.current) state = 'active'
      break
    }
    case 'research': {
      const { kind } = ctx.event
      if (kind.startsWith('tool_')) category = 'tool'
      if (kind.startsWith('model_') || kind.startsWith('compression_')) category = 'model'
      if (kind.endsWith('failed')) state = 'failed'
      else if (kind.endsWith('finished') || kind === 'completed') state = 'done'
      break
    }
    case 'scope':
      if (['hit', 'query', 'read'].includes(ctx.event.kind)) category = 'tool'
      if (ctx.event.kind === 'limited') state = 'warning'
      break
    case 'gap':
      state = 'unknown'
      break
    case 'http':
      category = 'model'
      state = ctx.event.interrupted
        ? 'unknown'
        : !ctx.event.status || ctx.event.status >= 400
          ? 'failed'
          : 'done'
      break
    case 'observation':
    case 'workflow': {
      const status = ctx.source === 'workflow' ? ctx.event.kind : ctx.event.status
      if (status === 'failed') state = 'failed'
      if (status === 'partial') state = 'warning'
      if (status === 'completed' || status === 'succeeded') state = 'done'
      break
    }
  }
  return { id, at, time, title, detail, category, state, ctx, row }
}

export type HistoryEntry = ReturnType<typeof describe>
export const needsAttention = (state: StepState) =>
  ['failed', 'warning', 'unknown', 'retry'].includes(state)
export function filterEvents(entries: HistoryEntry[], filter: EventFilter, search: string) {
  const query = search.trim().toLowerCase()
  return entries.filter(
    (e) =>
      (filter === 'all' ||
        (filter === 'attention' ? needsAttention(e.state) : e.category === filter)) &&
      (!query || [e.title, e.detail, e.time].some((text) => text.toLowerCase().includes(query))),
  )
}
export function exportDiagnostics(entries: HistoryEntry[]) {
  return JSON.stringify(
    entries.map((e) => diagnostic(e.row)),
    null,
    2,
  )
}

type Phase = 'prepare' | 'research' | 'notes'
function phaseOf(e: ResearchEvent, previous?: Phase): Phase {
  if (e.kind === 'delegated' || e.tool === 'load_skill') return 'prepare'
  if (e.kind.startsWith('compression_')) return 'notes'
  if (e.kind === 'failed' || e.kind === 'completed') return previous ?? 'research'
  return 'research'
}

function researcherSteps(rows: ResearchEvent[], running: boolean): HistoryStep[] {
  const groups: { phase: Phase; events: ResearchEvent[] }[] = []
  for (const e of rows) {
    const group = groups.at(-1)
    const phase = phaseOf(e, group?.phase)
    if (group && phase === group.phase) group.events.push(e)
    else groups.push({ phase, events: [e] })
  }
  return groups.map(({ phase, events }, index) => {
    const first = events[0],
      last = events.at(-1)!
    const final = index === groups.length - 1
    const error = events.find((e) => e.kind.endsWith('failed'))
    const skills = [
      ...new Set(
        events
          .filter((e) => e.tool === 'load_skill' && e.kind === 'tool_finished')
          .map((e) => e.query)
          .filter(Boolean),
      ),
    ]
    const sources = new Set(events.flatMap((e) => e.sources?.map((s) => s.url) ?? []))
    const searches = events.filter(
      (e) => e.tool === 'tavily_search' && e.kind === 'tool_finished',
    ).length
    const models = events.filter((e) => e.kind === 'model_finished').length
    const checks = events.filter(
      (e) => e.tool === 'think_tool' && e.kind === 'tool_finished',
    ).length
    const details = events.flatMap((e) =>
      e.query && e.kind === 'tool_started'
        ? [(e.tool === 'load_skill' ? '方法' : '查询') + ' · ' + e.query]
        : [],
    )
    const topic = events.find((e) => e.topic)?.topic
    if (models || checks)
      details.push(
        join(models ? `研究模型返回 ${models} 次` : '', checks ? `检查进度 ${checks} 次` : ''),
      )
    if (phase === 'research') details.push(...sources)
    if (error)
      details.push(
        '失败环节 · ' +
          (error.kind === 'tool_failed'
            ? '工具执行'
            : error.kind === 'model_failed'
              ? '研究模型'
              : error.kind === 'compression_failed'
                ? '笔记压缩'
                : '研究任务'),
      )
    const title = { prepare: '准备研究', research: '检索与核对', notes: '生成研究笔记' }[phase]
    let summary: string
    if (phase === 'prepare') {
      summary = skills.length ? '已加载 ' + skills.join('、') : '收到研究任务'
    } else if (phase === 'notes') {
      summary = events.some((e) => e.kind === 'compression_finished')
        ? '笔记压缩已返回'
        : '笔记压缩'
    } else {
      summary =
        join(
          searches ? `检索 ${searches} 次` : '',
          sources.size ? `去重后 ${sources.size} 个来源` : '',
        ) || (models ? `模型返回 ${models} 次` : '研究任务')
    }
    let state: StepState = 'done'
    if (error) {
      state = last.kind === 'completed' ? 'recovered' : 'failed'
      summary =
        state === 'recovered'
          ? '出现失败后任务已完成'
          : error.kind === 'tool_failed'
            ? '工具执行失败'
            : '任务未完成'
    } else if (last.kind === 'completed') {
      summary = join(summary, '研究任务完成')
    } else if (final) {
      state = running ? 'active' : 'unknown'
      summary = join(summary, state === 'active' ? '进行中' : '完成状态未确认')
    }
    if (!details.length && !topic) {
      const times = first === last ? [first] : [first, last]
      details.push(
        times.map((e) => new Date(e.at).toLocaleTimeString('zh-CN', { hour12: false })).join(' – '),
      )
    }
    return {
      id: first.id,
      at: Date.parse(first.at),
      title,
      summary,
      state,
      details,
      topic,
      duration: maybeDuration(last.elapsed_ms - first.elapsed_ms),
    }
  })
}

type Call = Extract<NodeEvent[3], { source: 'activity' }>
function callStep(calls: Call[], running: boolean): HistoryStep {
  const first = calls[0].event,
    { event: last, current } = calls.at(-1)!
  const waiting = last.kind === 'retry_wait'
  let state: StepState
  if (last.outcome === 'paused' || last.outcome === 'fallback') state = 'warning'
  else if (last.kind === 'failed') state = 'failed'
  else if (last.kind === 'finished') state = last.attempt > 1 ? 'recovered' : 'done'
  else if (!current || !running) state = 'unknown'
  else state = waiting ? 'retry' : 'active'
  const attempts = waiting ? last.attempt - 1 : last.attempt
  const details = calls.flatMap(({ event: e }) => {
    if (e.reason === 'capacity') return [reasons.capacity]
    if (e.review && e.outcome === 'cached') return ['复用已校验结果，未再次调用模型']
    if (e.kind === 'running' && e !== last) return []
    const action =
      e.kind === 'retry_wait'
        ? join(
            `第 ${e.attempt - 1} 轮重试`,
            e.delay_ms !== undefined && `退避 ${e.delay_ms / 1000} 秒`,
          )
        : `第 ${e.attempt} 次请求` +
          (e.kind === 'failed' ? '失败' : e.kind === 'finished' ? '已返回' : '已发起')
    return [
      join(
        action,
        e.http_status !== undefined && 'HTTP ' + e.http_status,
        activityReason(e),
        e.review?.characters ? `有效输出 ${e.review.characters} 字符` : '',
        e.review?.total ? `已处理 ${e.review.checked}/${e.review.total} 条断言` : '',
      ),
    ]
  })
  const title = activityTitle(last)
  const result = {
    unknown: '结果未确认',
    failed: '调用失败',
    warning: '已降级',
    done: '已返回',
    active: '调用中',
    retry: '等待重试',
    recovered: '重试后已恢复',
  }[state]
  return {
    id: first.run_id + ':' + first.call_id,
    at: Date.parse(first.at),
    title,
    state,
    details,
    summary: join(
      last.review && last.outcome === 'cached' ? '已复用' : result,
      `${last.review && last.outcome === 'cached' ? 0 : attempts} 次请求`,
      last.attempt > 1 && `第 ${last.attempt - 1} 轮重试`,
    ),
    duration: maybeDuration(last.elapsed_ms),
  }
}

function activitySteps(calls: Map<string, Call[]>, running: boolean): HistoryStep[] {
  const steps: HistoryStep[] = []
  const pages: Call[][] = []
  const successful: HistoryStep[] = []
  let models = 0
  let progress: ActivityEvent | undefined
  for (const attempts of calls.values()) {
    const last = attempts.at(-1)!.event
    if (last.operation === 'task_progress') {
      if (!progress || last.sequence > progress.sequence) progress = last
    } else if (last.operation === 'page_summary' && last.outcome) pages.push(attempts)
    else {
      const step = callStep(attempts, running)
      if (step.state === 'done') {
        successful.push(step)
        if (last.category === 'model') models++
      } else steps.push(step)
    }
  }
  if (successful.length > 1) {
    steps.push({
      id: 'calls-' + successful[0].id,
      at: successful[0].at,
      title: '模型与工具调用',
      state: 'done',
      summary: join(
        models ? `模型 ${models} 次` : '',
        successful.length > models ? `工具 ${successful.length - models} 次` : '',
      ),
      details: successful.map((s) =>
        join(s.title, s.summary, s.duration !== undefined && durationText(s.duration)),
      ),
    })
  } else steps.push(...successful)
  if (pages.length) {
    const counts = (value: ActivityEvent['outcome']) =>
      pages.filter((p) => p.at(-1)!.event.outcome === value).length
    const first = pages[0][0].event
    const fallbacks = counts('fallback')
    const details = pages.flatMap((p, i) => {
      const e = p.at(-1)!.event
      if (e.outcome === 'cached' || e.outcome === 'original') return []
      // A single fallback should not expand every successful page in a long task.
      if (fallbacks && e.outcome === 'summarized' && e.attempt === 1) return []
      const call = callStep(p, running)
      return [
        join(
          `网页 ${i + 1}`,
          e.outcome === 'fallback' ? '回退原文' : '摘要完成',
          call.duration !== undefined && durationText(call.duration),
          ...call.details,
        ),
      ]
    })
    steps.push({
      id: 'pages-' + first.run_id,
      at: Date.parse(first.at),
      title: '网页处理',
      state: fallbacks ? 'warning' : 'done',
      summary: `摘要完成 ${counts('summarized')} · 复用 ${counts('cached')} · 直接取原文 ${counts('original')} · 回退原文 ${fallbacks}`,
      details: details.length ? details : ['复用摘要或直接采用原文，未发起摘要请求'],
    })
  }
  if (progress) {
    const paused = progress.outcome === 'paused'
    steps.push({
      id: 'progress-' + progress.run_id,
      at: Date.parse(progress.at),
      title: paused ? '覆盖缺口' : '检索进度',
      state: paused ? 'warning' : 'info',
      summary: join(
        paused && '等待恢复',
        progress.source_count !== undefined && `已保存 ${progress.source_count} 个来源`,
      ),
      details: [
        '最近进度 · ' + new Date(progress.at).toLocaleTimeString('zh-CN', { hour12: false }),
      ],
    })
  }
  return steps
}

export function executionHistory(
  node: Pick<NodeDetail, 'events' | 'status' | 'notice' | 'researcher'>,
  interrupted = false,
) {
  const entries = node.events.map(describe)
  const steps: HistoryStep[] = []
  const callDetails: HistoryStep[] = []
  const notices = node.notice ? [node.notice] : []
  const byRun = new Map<string, { execution?: string; calls: Map<string, Call[]> }>()
  const scopes = new Map<string, HistoryEntry[]>()
  const delegates = new Map<string, ResearchEvent[]>()
  const research: ResearchEvent[] = []
  const running = !interrupted && node.status === 'running'
  for (const entry of entries) {
    const { id, at, ctx, title, detail, state, time } = entry
    if (ctx?.source === 'gap') {
      notices.push(join(title, detail))
    } else if (ctx?.source === 'activity') {
      const e = ctx.event
      const run = byRun.get(e.run_id) ?? {
        execution: ctx.execution,
        calls: new Map<string, Call[]>(),
      }
      const group = run.calls.get(e.call_id) ?? []
      group.push(ctx)
      run.calls.set(e.call_id, group)
      byRun.set(e.run_id, run)
    } else if (ctx?.source === 'research') {
      if (node.researcher) research.push(ctx.event)
      else {
        const group = delegates.get(ctx.event.task_id) ?? []
        group.push(ctx.event)
        delegates.set(ctx.event.task_id, group)
      }
    } else if (ctx?.source === 'scope') {
      const key = ctx.turn + ':' + ctx.event.run_id
      const group = scopes.get(key) ?? []
      group.push(entry)
      scopes.set(key, group)
    } else {
      const long = detail.length > 86
      const current = running && entry === entries.at(-1) && state === 'info' && !notices.length
      steps.push({
        id,
        at,
        title,
        state: current ? 'active' : state,
        summary: long ? detail.slice(0, 55) + '…' : detail,
        details: [long ? detail : '记录时间 · ' + time],
      })
    }
  }
  if (research.length) steps.push(...researcherSteps(research, running && !notices.length))
  for (const [index, events] of [...delegates.values()].entries()) {
    const first = events[0],
      last = events.at(-1)!
    const state =
      last.kind === 'completed'
        ? 'done'
        : last.kind === 'failed'
          ? 'failed'
          : running && !notices.length
            ? 'active'
            : 'unknown'
    steps.push({
      id: first.id,
      at: Date.parse(first.at),
      title: `第 ${first.round} 轮 · 委派任务 ${index + 1}`,
      state,
      summary: join(
        { done: '任务已完成', failed: '任务失败', active: '已委派', unknown: '结果未确认' }[state],
        last.source_count !== undefined && `${last.source_count} 个来源`,
      ),
      duration: maybeDuration(last.elapsed_ms),
      topic: first.topic,
      details: ['记录时间 · ' + new Date(last.at).toLocaleTimeString('zh-CN', { hour12: false })],
    })
  }
  for (const { execution, calls } of byRun.values()) {
    for (const group of calls.values()) {
      const unique = [...new Map(group.map((call) => [call.event.id, call])).values()].sort(
        (a, b) => a.event.sequence - b.event.sequence,
      )
      const last = unique.at(-1)!.event
      if (
        last.operation === 'task_progress' ||
        last.reason === 'capacity' ||
        ['cached', 'original'].includes(last.outcome ?? '')
      )
        continue
      const step = callStep(unique, running && !notices.length)
      callDetails.push({
        ...step,
        duration: last.elapsed_ms,
        summary: execution ? join(execution, step.summary) : step.summary,
      })
    }
    for (const step of activitySteps(calls, running)) {
      if (execution) step.summary = join(execution, step.summary)
      steps.push(step)
    }
  }
  for (const [key, items] of scopes) {
    const last = items.at(-1)!.ctx
    if (last?.source !== 'scope') continue
    const count = (kind: string) =>
      items.filter((item) => item.ctx?.source === 'scope' && item.ctx.event.kind === kind).length
    const limited = count('limited') > 0
    const done = last.event.kind === 'ready'
    const current = running && last.current
    steps.push({
      id: 'scope-' + key,
      at: items[0].at,
      title: `第 ${last.turn} 次提交 · 预研`,
      summary: join(
        done && '提案就绪',
        limited && '预研受限',
        `搜索命中 ${count('hit')}`,
        `已读正文 ${count('read')}`,
      ),
      state: limited ? 'warning' : done ? 'done' : current ? 'active' : 'info',
      details: items.map((e) => join(e.title, e.detail)),
    })
  }
  return {
    elapsed: research.at(-1)?.elapsed_ms,
    entries: entries.filter((e) => e.ctx?.source !== 'gap').sort((a, b) => a.at - b.at),
    steps: steps.sort((a, b) => a.at - b.at),
    calls: callDetails.sort((a, b) => a.at - b.at),
    notices,
  }
}
