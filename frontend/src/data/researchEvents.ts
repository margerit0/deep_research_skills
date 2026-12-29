import type { LiveResearch, ResearchEvent, SubmissionReceipt } from './liveSchema'
import type { NodeDetail, NodeEvent, NodeStatus } from './schema'

const labels: Record<ResearchEvent['kind'], string> = {
  delegated: '收到研究任务',
  model_started: '研究模型调用中',
  model_finished: '研究模型已返回',
  model_failed: '研究模型调用失败',
  tool_started: '工具执行中',
  tool_finished: '工具已返回',
  tool_failed: '工具执行失败',
  compression_started: '正在压缩笔记',
  compression_finished: '笔记压缩已返回',
  compression_failed: '笔记压缩失败',
  completed: '研究任务完成',
  failed: '研究任务失败',
}
const tools: Record<string, string> = {
  tavily_search: 'Tavily 检索与摘要',
  load_skill: '加载 Skills',
  think_tool: '检查研究进度',
  unknown: '研究工具',
}
export const researchTaskPresentation = {
  pending: { status: 'pending', caption: '待执行' },
  running: { status: 'running', caption: '进行中' },
  awaiting_input: { status: 'waiting', caption: '等你回答' },
  completed: { status: 'completed', caption: '已完成' },
  failed: { status: 'failed', caption: '未完成' },
  receipt_unknown: { status: 'partial', caption: '回执未知' },
} as const satisfies Record<string, { status: NodeStatus; caption: string }>

export function taskStatusCaption(task: NonNullable<SubmissionReceipt['tasks']>[number]) {
  if (task.recovery) return '覆盖缺口 · 等待恢复'
  if (task.queue_status === 'waiting_for_quota') return '已排队，等待 Worker 配额'
  if (task.queue_status === 'queued') return '已排队，等待 Worker 领取'
  return researchTaskPresentation[task.status].caption
}

export function mergeResearchEvents(run: LiveResearch, incoming: ResearchEvent[]): ResearchEvent[] {
  const turnId = run.turns.at(-1)!.id
  const events = new Map<string, ResearchEvent>()
  for (const event of [...run.events, ...incoming]) {
    if (event.research_id === run.id && event.turn_id === turnId && !events.has(event.id))
      events.set(event.id, event)
  }
  return [...events.values()].sort((a, b) => a.sequence - b.sequence)
}

export function eventTimeline(events: ResearchEvent[]): NodeEvent[] {
  return events.map((event) => [
    new Date(event.at).toLocaleTimeString('zh-CN', { hour12: false }),
    labels[event.kind],
    [
      `第 ${event.round} 轮`,
      event.tool ? tools[event.tool] : '',
      event.query ?? event.topic ?? '',
      event.source_count === undefined ? '' : `${event.source_count} 个检索来源`,
    ]
      .filter(Boolean)
      .join(' · '),
    { source: 'research', event },
  ])
}

function currentTaskWork(events: ResearchEvent[]) {
  let elapsed = 0
  let previous = 0
  let searchesStarted = 0
  let searchesEnded = 0
  for (const event of events) {
    elapsed += event.kind === 'delegated' ? event.elapsed_ms : Math.max(0, event.elapsed_ms - previous)
    previous = event.elapsed_ms
    if (event.tool === 'tavily_search') {
      if (event.kind === 'tool_started') searchesStarted++
      if (event.kind === 'tool_finished' || event.kind === 'tool_failed') searchesEnded++
    }
  }
  return { elapsed_ms: elapsed, search_count: Math.max(searchesStarted, searchesEnded) }
}

export function getResearcherNodes(run?: LiveResearch): NodeDetail[] {
  if (!run) return []
  const tasks = new Map<string, ResearchEvent[]>()
  for (const event of mergeResearchEvents(run, [])) {
    const task = tasks.get(event.task_id) ?? []
    task.push(event)
    tasks.set(event.task_id, task)
  }
  const receipts = new Map(run.execution?.tasks?.map((task) => [task.id, task]))
  const ids = new Set([...receipts.keys(), ...tasks.keys()])
  return [...ids].map((id, index) => {
    const receipt = receipts.get(id)
    const events = tasks.get(id) ?? []
    const last = events.at(-1)
    const work = run.execution?.task_work?.[id]
    const currentWork = currentTaskWork(events)
    const elapsed = (work?.previous?.elapsed_ms ?? 0) +
      Math.max(work?.current?.elapsed_ms ?? 0, currentWork.elapsed_ms)
    const searchCount = (work?.previous?.search_count ?? 0) +
      Math.max(work?.current?.search_count ?? 0, currentWork.search_count)
    const topic = receipt?.topic ?? events.find((event) => event.topic)?.topic ?? '等待回读任务说明'
    const failed = last?.kind === 'failed' || last?.kind.endsWith('_failed')
    const completed = last?.kind === 'completed'
    const stillResearching =
      run.status === 'running' &&
      !['writing', 'complete'].includes(run.phase) &&
      !!last &&
      last.sequence > (run.eventRecovery?.unconfirmedBefore ?? 0)
    const recorded = receipt && researchTaskPresentation[receipt.status]
    const status: NodeStatus =
      recorded?.status ??
      (completed ? 'completed' : failed ? 'failed' : stillResearching ? 'running' : 'partial')
    const caption = receipt
      ? taskStatusCaption(receipt)
      : status === 'partial' || !last
        ? '完成状态未确认'
        : labels[last.kind]
    const sourceEvents = events.filter((event) => event.sources?.length)
    const sources = new Map(
      sourceEvents.flatMap((event) =>
        event.sources!.map((source) => [source.url, source] as const),
      ),
    )
    for (const source of receipt?.sources ?? []) sources.set(source.url, source)
    const recent = [...events].reverse()
    const output =
      receipt?.note ?? receipt?.question ?? recent.find((event) => event.output)?.output
    const query = recent.find((event) => event.query)?.query
    const modelEvent = recent.find(
      (event) => event.kind.startsWith('model_') || event.kind.startsWith('compression_'),
    )
    return {
      id: `researcher-${id}`,
      title: `研究员 ${String(index + 1).padStart(2, '0')}`,
      shortTitle: topic.length > 18 ? `${topic.slice(0, 18)}…` : topic,
      icon: 'user',
      path: last
        ? `research_agent_full / supervisor / 第 ${last.round} 轮`
        : 'research_agent_full / supervisor',
      backendId: `research_agent_skills / ${id}`,
      modelRole: modelEvent?.kind.startsWith('compression_') ? 'COMPRESSION' : 'RESEARCHER',
      status,
      caption: last ? `第 ${last.round} 轮 · ${caption}` : caption,
      description:
        last && !receipt
          ? `第 ${last.round} 轮实际委派的研究任务。进度与时间来自后端执行事件。`
          : '任务状态和结果来自服务端回执。',
      duration: last || work ? `${(elapsed / 1000).toFixed(1)} s` : '—',
      elapsedMs: last || work ? elapsed : undefined,
      previousElapsedMs: work?.previous?.elapsed_ms,
      countLabel: '检索次数',
      count: last || work ? String(searchCount) : '—',
      tool: last?.tool
        ? `${tools[last.tool]} · ${labels[last.kind]}`
        : last
          ? labels[last.kind]
          : caption,
      query: status === 'failed' ? '本任务未完成；其他任务的有效结果仍会保留。' : (query ?? topic),
      input: topic,
      output:
        output ??
        (sources.size
          ? `已返回的检索来源：\n${[...sources.values()].map((source) => `${source.title}\n${source.url}`).join('\n\n')}`
          : status === 'failed'
            ? '任务未返回有效笔记。'
            : '等待研究任务返回笔记。'),
      events: eventTimeline(events),
      notice: run.eventRecovery?.gap ? '研究记录不完整' : undefined,
      researcher: true,
    }
  })
}

export function currentResearcherNode(run?: LiveResearch): string | undefined {
  if (run?.phase !== 'research' || run.status !== 'running') return undefined
  return getResearcherNodes(run).find((node) => node.status === 'running')?.id
}
