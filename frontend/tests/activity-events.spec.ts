import { expect, test } from '@playwright/test'
import { fakeLangGraph } from './langgraph-fixture'
import {
  activityEventSchema,
  nodeActivity,
  withNodeActivity,
  type ActivityEvent,
} from '../src/data/activityEvents'
import { getLiveNodes } from '../src/data/live'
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
  const output = nodeActivity(run, nodeA).timeline.flat().join(' ')
  expect(output).toContain('HTTP 503')
  expect(output).toContain('回退原文 1')
  expect(output).toContain('已保存 11 个来源')
  expect(nodeActivity(run, nodeB).timeline.flat().join(' ')).not.toContain('HTTP 503')
})
