import { expect, test } from '@playwright/test'
import { fakeLangGraph } from './langgraph-fixture'
import {
  activityEventSchema,
  nodeActivity,
  withNodeActivity,
  type ActivityEvent,
} from '../src/data/activityEvents'
import { getLiveNodes } from '../src/data/live'
import { executionHistory, exportDiagnostics, filterEvents } from '../src/data/executionHistory'
import type { LiveResearch } from '../src/data/liveSchema'
import type { ServerRun } from '../src/api/langgraph'

function event(
  run: ServerRun,
  sequence: number,
  detail: Partial<ActivityEvent> = {},
): ActivityEvent {
  return {
    version: 1,
    id: crypto.randomUUID(),
    thread_id: run.thread_id,
    run_id: run.run_id,
    research_id: String(run.metadata.atlas_research_id),
    turn_id: String(run.metadata.atlas_turn_id),
    sequence,
    at: '2026-12-25T08:00:00Z',
    node_id: 'clarify_with_user',
    call_id: '4f9fcc93-d6d9-48a8-9042-d38ff47b8064',
    category: 'model',
    operation: 'model_request',
    kind: 'running',
    attempt: 1,
    max_attempts: 6,
    elapsed_ms: 0,
    ...detail,
  }
}

test('live graph shows actual model retry and retains history after terminal state and refresh', async ({
  page,
}) => {
  const fake = await fakeLangGraph(page)
  fake.config.research_events_version = 1
  fake.config.activity_events_version = 1
  fake.config.activity_event_replay_version = 1
  let events: ActivityEvent[] = []
  const pending: ((body: string) => void)[] = []
  let closed = false
  await page.route(/\/api\/threads\/[^/]+\/runs\/[^/]+\/stream\?/, async (route) => {
    const body = closed ? '' : await new Promise<string>((resolve) => pending.push(resolve))
    await route.fulfill({ contentType: 'text/event-stream', body })
  })
  await page.route(
    /\/api\/atlas\/threads\/[^/]+\/runs\/[^/]+\/activity-events\?/,
    async (route) => {
      const run = fake.runs[0]
      const after = Number(new URL(route.request().url()).searchParams.get('after'))
      await route.fulfill({
        json: {
          version: 1,
          thread_id: run.thread_id,
          run_id: run.run_id,
          research_id: run.metadata.atlas_research_id,
          turn_id: run.metadata.atlas_turn_id,
          status: events.length ? 'ready' : 'missing',
          journal_id: 'f15018c0-718f-42b3-943f-5483f7e82f6c',
          events: events.filter((e) => e.sequence > after),
          next_sequence: events.length,
          last_sequence: events.length,
          has_more: false,
          sealed: closed,
          gap: false,
          reset: false,
          unconfirmed_before_sequence: 0,
        },
      })
    },
  )
  try {
    await page.goto('/')
    await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('提案运行状态测试')
    await page.getByRole('button', { name: '发送消息' }).click()
    await expect.poll(() => fake.runs.length).toBe(1)
    const run = fake.runs[0]
    events = [
      event(run, 1),
      event(run, 2, { kind: 'failed', reason: 'timeout' }),
      event(run, 3, { kind: 'retry_wait', attempt: 2, delay_ms: 1000, reason: 'timeout' }),
    ]
    await expect.poll(() => pending.length).toBeGreaterThan(0)
    const wrong = event({ ...run, run_id: crypto.randomUUID() }, 4)
    pending.shift()!(
      [...events, events[2], wrong]
        .map(
          (e, i) =>
            `id: ${i + 1}-0\nevent: custom\ndata: ${JSON.stringify({ type: 'atlas.activity_event', event: e })}\n\n`,
        )
        .join(''),
    )
    await page.getByRole('button', { name: '查看当前步骤' }).click()
    const node = page.locator('[data-flow-node="clarify"]')
    await expect(node).toContainText('模型等待第 1 轮重试')
    await expect(node).toContainText('1 秒后再次请求')
    await page.getByRole('tab', { name: '执行记录' }).click()
    const retryStep = page.getByRole('button', { name: /等待重试 · 1 次请求/ })
    await expect(retryStep).toHaveAttribute('aria-expanded', 'true')
    await expect(page.locator('.cw-history-details:visible')).toContainText('退避 1 秒')
    await page.getByRole('tab', { name: '概览' }).click()
    events.push(event(run, 4, { attempt: 2 }))
    await expect.poll(() => pending.length).toBeGreaterThan(0)
    pending.shift()!(
      `id: 6-0\nevent: custom\ndata: ${JSON.stringify({ type: 'atlas.activity_event', event: events[3] })}\n\n`,
    )
    await expect(node).toContainText('模型调用中 · 第 2 次请求 · 第 1 轮重试')
    await expect(page.locator('.cw-detail-tool')).toContainText('第 1 轮重试')
    const before = await page.evaluate(() => {
      const saved = JSON.parse(localStorage.getItem('atlas-workspace:v1')!)
      return saved.threads.find((thread: { id: string }) => thread.id === saved.activeThreadId).live
        .researches[0].activityLogs[0].events.length
    })
    expect(before).toBe(4)
    fake.change({ research_status: 'failed', research_phase: 'clarify' }, 'success')
    closed = true
    pending.splice(0).forEach((resolve) => resolve(''))
    await page.getByRole('button', { name: '刷新状态', exact: true }).click()
    await expect(node).not.toContainText('模型调用中')
    await page.getByRole('tab', { name: '执行记录', exact: true }).click()
    await expect(page.locator('#cw-pane-events')).toContainText('请求超时')
    await expect(page.locator('#cw-pane-events')).toContainText('结果未确认')
    await expect(page.locator('#cw-pane-events')).not.toContainText('模型调用中')
    await page.reload()
    await page.getByRole('button', { name: '查看当前步骤' }).click()
    await page.getByRole('tab', { name: '执行记录', exact: true }).click()
    await expect(page.locator('#cw-pane-events')).toContainText('第 1 轮重试')
    expect(fake.runs).toHaveLength(1)
  } finally {
    closed = true
    pending.splice(0).forEach((resolve) => resolve(''))
  }
})

test('report review shows independent live steps and restores the same counters on refresh', async ({
  page,
}) => {
  const fake = await fakeLangGraph(page)
  fake.config.research_events_version = 1
  fake.config.activity_events_version = 1
  fake.config.activity_event_replay_version = 1
  let events: ActivityEvent[] = []
  let sealed = false
  await page.route(
    /\/api\/atlas\/threads\/[^/]+\/runs\/[^/]+\/activity-events\?/,
    async (route) => {
      const run = fake.runs[0]
      const after = Number(new URL(route.request().url()).searchParams.get('after'))
      await route.fulfill({
        json: {
          version: 1,
          thread_id: run.thread_id,
          run_id: run.run_id,
          research_id: run.metadata.atlas_research_id,
          turn_id: run.metadata.atlas_turn_id,
          status: events.length ? 'ready' : 'missing',
          journal_id: 'e15018c0-718f-42b3-943f-5483f7e82f6c',
          events: events.filter((e) => e.sequence > after),
          next_sequence: events.length,
          last_sequence: events.length,
          has_more: false,
          sealed,
          gap: false,
          reset: false,
          unconfirmed_before_sequence: 0,
        },
      })
    },
  )
  await page.goto('/')
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('报告审核进度')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => fake.runs.length).toBe(1)
  const run = fake.runs[0]
  const at = new Date().toISOString()
  const common = { at, node_id: 'final_report_generation', operation: 'report_review' as const }
  const review = {
    id: crypto.randomUUID(),
    step: 'excerpt_review' as const,
    batch: 2,
    batches: 3,
    checked: 6,
    total: 17,
    elapsed_ms: 97000,
    characters: 0,
  }
  events = [
    event(run, 1, {
      ...common,
      kind: 'finished',
      outcome: 'cached',
      review: { ...review, step: 'source_conditions', batch: 1, batches: 1, checked: 0 },
    }),
    event(run, 2, {
      ...common,
      call_id: crypto.randomUUID(),
      phase: 'writing',
      elapsed_ms: 8123,
      review: { ...review, characters: 3246, last_data_at: at },
    }),
    event(run, 3, {
      ...common,
      call_id: crypto.randomUUID(),
      phase: 'reasoning',
      review: { ...review, step: 'claim_review', batch: 3, last_data_at: at },
    }),
  ]
  expect(
    activityEventSchema.safeParse({ ...events[1], review: { ...review, checked: 18 } }).success,
  ).toBe(false)
  expect(
    activityEventSchema.safeParse({ ...events[1], review: { ...review, reasoning: 'secret' } })
      .success,
  ).toBe(false)
  fake.change({ research_status: 'running', research_phase: 'writing' }, 'running')
  const refresh = page.getByRole('button', { name: '刷新状态', exact: true })
  await refresh.click()
  const progress = page.getByTestId('review-progress')
  await expect(progress).toContainText('已处理断言 6/17')
  await expect(progress).toContainText('处理进度包含待核实断言')
  await expect(progress).toContainText('来源条件提取 · 已复用')
  await expect(progress).toContainText('引用证据复核 · 第 2/3 批')
  await expect(progress).toContainText('报告断言核验 · 第 3/3 批')
  await expect(progress).toContainText('已收到数据，等待正文')
  await expect(progress).toContainText('有效输出 3,246 字符')
  await expect(progress).toContainText('最近数据')
  await page.reload()
  await expect(progress).toContainText('已处理断言 6/17')
  await expect(progress.getByRole('listitem')).toHaveCount(3)
  sealed = true
  fake.change({ research_status: 'partial', research_phase: 'writing' }, 'success')
  await refresh.click()
  await expect(progress).toHaveCount(0)
  expect(fake.runs).toHaveLength(1)
})

test('schema and graph reject impossible counts and unconfirmed activity while preserving history', () => {
  const server: ServerRun = {
    thread_id: 'thread',
    run_id: 'run',
    status: 'running',
    metadata: { atlas_research_id: 'r', atlas_turn_id: 't' },
  }
  const start = event(server, 1)
  expect(activityEventSchema.safeParse({ ...start, attempt: 7 }).success).toBe(false)
  expect(activityEventSchema.safeParse({ ...start, kind: 'retry_wait', delay_ms: 1 }).success).toBe(
    false,
  )
  const run = {
    id: 'r',
    turns: [{ id: 't', runId: 'run', text: 'question' }],
    status: 'running',
    phase: 'clarify',
    messages: [],
    notes: [],
    sources: [],
    errors: [],
    events: [],
    observations: [],
    brief: '',
    report: '',
    activityLogs: [
      {
        runId: 'run',
        events: [start],
        sequence: 1,
        gap: false,
        sealed: false,
        unconfirmedBefore: 0,
      },
    ],
  } as unknown as LiveResearch
  const node = getLiveNodes(run)[0]
  expect(node.caption).toContain('模型调用中')
  for (const change of [{ gap: true }, { unconfirmedBefore: 1 }, { events: [event(server, 2)] }]) {
    const interrupted = { ...run, activityLogs: [{ ...run.activityLogs![0], ...change }] }
    expect(nodeActivity(interrupted, node).caption).toBeUndefined()
    expect(nodeActivity(interrupted, node).timeline).toHaveLength(1)
  }
  expect(
    withNodeActivity(
      { ...run, status: 'failed' },
      { ...node, status: 'failed', caption: '失败', tool: '失败' },
    ).caption,
  ).toBe('失败')
})

test('parallel researchers keep tool retries separate from nested model calls', () => {
  const server: ServerRun = {
    thread_id: 'thread',
    run_id: 'run',
    status: 'running',
    metadata: { atlas_research_id: 'r', atlas_turn_id: 't' },
  }
  const taskA = crypto.randomUUID(),
    taskB = crypto.randomUUID()
  const searchId = crypto.randomUUID(),
    modelId = crypto.randomUUID(),
    otherId = crypto.randomUUID()
  const events = [
    event(server, 1, { task_id: taskA, call_id: searchId, category: 'tool', operation: 'search' }),
    event(server, 2, { task_id: taskA, call_id: modelId }),
    event(server, 3, {
      task_id: taskB,
      call_id: otherId,
      category: 'tool',
      operation: 'read_page',
    }),
    event(server, 4, {
      task_id: taskB,
      call_id: otherId,
      category: 'tool',
      operation: 'read_page',
      kind: 'failed',
    }),
    event(server, 5, {
      task_id: taskB,
      call_id: otherId,
      category: 'tool',
      operation: 'read_page',
      kind: 'retry_wait',
      attempt: 2,
      delay_ms: 2000,
    }),
  ]
  const run = {
    id: 'r',
    turns: [{ id: 't', runId: 'run' }],
    status: 'running',
    activityLogs: [
      { runId: 'run', events, sequence: 0, gap: false, sealed: false, unconfirmedBefore: 0 },
    ],
  } as unknown as LiveResearch
  const nodeA = { id: `researcher-${taskA}`, backendId: 'research_agent_skills', researcher: true }
  const nodeB = { ...nodeA, id: `researcher-${taskB}` }
  expect(nodeActivity(run, nodeA).caption).toContain('模型调用中')
  expect(nodeActivity(run, nodeA).caption).toContain('2 项调用并行')
  expect(nodeActivity(run, nodeB).caption).toContain('网页读取工具等待第 1 轮重试')
  events.push(event(server, 6, { task_id: taskA, call_id: modelId, kind: 'finished' }))
  expect(nodeActivity(run, nodeA).caption).toContain('检索工具调用中')
  expect(nodeActivity(run, nodeA).caption).not.toContain('重试')
  events.push(
    activityEventSchema.parse(
      event(server, 7, {
        task_id: taskA,
        call_id: crypto.randomUUID(),
        operation: 'page_summary',
        kind: 'failed',
        outcome: 'fallback',
        reason: 'server',
        http_status: 503,
      }),
    ),
  )
  events.push(
    activityEventSchema.parse(
      event(server, 8, {
        task_id: taskA,
        call_id: crypto.randomUUID(),
        operation: 'task_progress',
        kind: 'finished',
        outcome: 'paused',
        source_count: 11,
      }),
    ),
  )
  const history = executionHistory({
    events: nodeActivity(run, nodeA).timeline,
    researcher: true,
    status: 'running',
  })
  const output = history.steps.flatMap((s) => [s.summary, ...s.details]).join(' ')
  expect(history.entries).toHaveLength(5)
  expect(output).toContain('HTTP 503')
  expect(output).toContain('回退原文 1')
  expect(output).toContain('已保存 11 个来源')
  expect(nodeActivity(run, nodeB).timeline.flat().join(' ')).not.toContain('HTTP 503')
  const retry = executionHistory({
    events: nodeActivity(run, nodeB).timeline,
    researcher: true,
    status: 'running',
  })
  expect(retry.steps).toHaveLength(1)
  expect(retry.steps[0]).toMatchObject({
    state: 'retry',
    summary: '等待重试 · 1 次请求 · 第 1 轮重试',
  })
  expect(retry.steps[0].details.join(' ')).toContain('退避 2 秒')
  const warnings = filterEvents(history.entries, 'attention', 'http 503')
  expect(warnings).toHaveLength(1)
  expect(exportDiagnostics(warnings)).not.toContain(taskA)
  expect(JSON.parse(exportDiagnostics(warnings))[0].http_status).toBe(503)
  for (const outcome of ['summarized', 'cached', 'original'] as const) {
    events.push(
      event(server, events.length + 1, {
        task_id: taskA,
        call_id: crypto.randomUUID(),
        operation: 'page_summary',
        kind: 'finished',
        outcome,
      }),
    )
  }
  const mixed = executionHistory({
    events: nodeActivity(run, nodeA).timeline,
    researcher: true,
    status: 'running',
  })
  const pages = mixed.steps.find((s) => s.title === '网页处理')!
  expect(pages.summary).toBe('摘要完成 1 · 复用 1 · 直接取原文 1 · 回退原文 1')
  expect(pages.details).toHaveLength(1)
  expect(pages.details[0]).toContain('HTTP 503')
  expect(mixed.entries).toHaveLength(8)
  expect(filterEvents(mixed.entries, 'model', '网页摘要')).toHaveLength(1)
})

test('inspector merges attempts only within their execution and orders streams across midnight', () => {
  const server: ServerRun = {
    thread_id: 'thread',
    run_id: 'new',
    status: 'running',
    metadata: { atlas_research_id: 'r', atlas_turn_id: 't' },
  }
  const events = [
    event(server, 1, { at: '2026-12-25T23:59:59Z' }),
    event(server, 2, { kind: 'failed', reason: 'timeout', at: '2026-12-26T00:00:01Z' }),
    event(server, 3, {
      kind: 'retry_wait',
      attempt: 2,
      delay_ms: 1500,
      at: '2026-12-26T00:00:01Z',
    }),
    event(server, 4, { attempt: 2, at: '2026-12-26T00:00:03Z' }),
    event(server, 5, {
      kind: 'finished',
      attempt: 2,
      elapsed_ms: 5000,
      at: '2026-12-26T00:00:04Z',
    }),
  ]
  const log = { runId: 'new', events, sequence: 5, gap: false, sealed: false, unconfirmedBefore: 0 }
  const run = {
    id: 'r',
    turns: [{ id: 't', runId: 'new', eventRunId: 'old', text: 'question' }],
    status: 'running',
    phase: 'clarify',
    messages: [],
    notes: [],
    sources: [],
    errors: [],
    events: [],
    brief: '',
    report: '',
    observations: [{ phase: 'clarify', status: 'running', at: '2026-12-26T00:00:00Z' }],
    activityLogs: [
      { ...log, runId: 'old', events: [event(server, 1, { run_id: 'old' })] },
      { ...log, runId: 'foreign', events: [event(server, 1, { run_id: 'foreign' })] },
      log,
    ],
  } as unknown as LiveResearch
  const history = executionHistory(getLiveNodes(run)[0])
  expect(history.entries.map((e) => e.ctx?.source)).toEqual([
    'activity',
    'activity',
    'observation',
    'activity',
    'activity',
    'activity',
    'activity',
  ])
  expect(history.entries[3].title).toContain('失败')
  expect(history.entries[4].title).toContain('等待')
  const calls = history.steps.filter((step) => step.title === '模型')
  expect(calls).toHaveLength(2)
  expect(calls[0].state).toBe('unknown')
  expect(calls[0].summary).toContain('历史执行')
  expect(calls[1].summary).toContain('本次执行')
  expect(calls[1]).toMatchObject({ state: 'recovered', duration: 5000 })
  expect(calls[1].details.join(' ')).toContain('请求超时')
  expect(calls[1].details.join(' ')).toContain('退避 1.5 秒')
  for (const changes of [{ gap: true }, { sealed: true }, { unconfirmedBefore: 1 }]) {
    const stopped = executionHistory(
      getLiveNodes({
        ...run,
        activityLogs: [{ ...log, events: events.slice(0, 1), ...changes }],
      })[0],
    )
    expect(stopped.steps[0].state).toBe('unknown')
    expect(stopped.notices.join(' ')).toContain('未确认')
  }
})
