import { test, expect, type Page } from '@playwright/test'
import { executionHistory } from '../src/data/executionHistory'
import { liveResearchSchema, type ResearchEvent } from '../src/data/liveSchema'
import { getLiveNodes } from '../src/data/live'
import { getResearcherNodes } from '../src/data/researchEvents'
import { workspaceSchema, type NodeEvent, type Workspace } from '../src/data/schema'
import type { ActivityEvent } from '../src/data/activityEvents'
import { fakeConfig, fakeLangGraph } from './langgraph-fixture'

const taskA = '44444444-4444-4444-8444-444444444444'
const taskB = '55555555-5555-4555-8555-555555555555'
const callId = '66666666-6666-4666-8666-666666666666'
const at = (elapsed: number) => new Date(Date.parse('2026-12-29T08:00:00Z') + elapsed).toISOString()
const popup = (page: Page) => page.getByRole('tooltip', { name: '用时详情' })
const trigger = (page: Page) => page.locator('.cw-timing-stat > dd > button')

function activity(sequence: number, detail: Partial<ActivityEvent> = {}): ActivityEvent {
  return {
    version: 1,
    id: crypto.randomUUID(),
    thread_id: 'timed-thread',
    research_id: 'timed-research',
    turn_id: 'timed-turn',
    run_id: 'timed-run',
    task_id: taskA,
    node_id: 'researcher_agent',
    call_id: callId,
    at: at(sequence * 1000),
    sequence,
    category: 'model',
    operation: 'model_request',
    kind: 'running',
    attempt: 1,
    max_attempts: 6,
    elapsed_ms: 0,
    ...detail,
  }
}

function fixture(previousMs = 0, pageCalls = 1): Workspace {
  const events = (
    [
      ['delegated', 0],
      ['model_started', 1000],
      ['model_finished', 18_000],
      ['tool_started', 20_000],
      ['tool_finished', 400_000],
      ['compression_started', 400_000],
      ['compression_finished', 504_500],
      ['completed', 504_500],
    ] as const
  ).map(([kind, elapsed_ms], index): ResearchEvent => ({
    version: 1,
    id: crypto.randomUUID(),
    research_id: 'timed-research',
    turn_id: 'timed-turn',
    task_id: taskA,
    sequence: index + 1,
    round: 1,
    at: at(elapsed_ms),
    kind,
    elapsed_ms,
    ...(kind === 'delegated' ? { topic: '核对用时来源' } : {}),
    ...(kind.startsWith('tool_') ? { tool: 'tavily_search' } : {}),
  }))
  events.push({
    ...events[7],
    id: crypto.randomUUID(),
    sequence: 9,
    task_id: taskB,
    elapsed_ms: 7500,
  })
  const activities = [
    activity(1),
    activity(2, { kind: 'failed', elapsed_ms: 3000, reason: 'timeout' }),
    activity(3, {
      kind: 'retry_wait',
      elapsed_ms: 3000,
      attempt: 2,
      delay_ms: 1000,
      reason: 'timeout',
    }),
    activity(4, { attempt: 2, elapsed_ms: 4000 }),
    activity(5, { kind: 'finished', attempt: 2, elapsed_ms: 18_000 }),
    activity(6, { category: 'tool', operation: 'search', call_id: crypto.randomUUID() }),
  ]
  activities.push({
    ...activities[5],
    id: crypto.randomUUID(),
    sequence: 7,
    kind: 'finished',
    elapsed_ms: 3400,
  })
  for (let index = 0; index < pageCalls; index++) {
    activities.push(
      activity(activities.length + 1, {
        call_id: crypto.randomUUID(),
        operation: 'page_summary',
        kind: 'finished',
        outcome: 'summarized',
        elapsed_ms: 2200 + index,
      }),
    )
  }
  const run = {
    thread_id: 'timed-thread',
    run_id: 'timed-run',
    status: 'success',
    metadata: { atlas_research_id: 'timed-research', atlas_turn_id: 'timed-turn' },
  }
  const research = liveResearchSchema.parse({
    id: 'timed-research',
    prompt: '用时详情测试',
    createdAt: at(0),
    config: fakeConfig,
    turns: [
      {
        id: 'timed-turn',
        text: '用时详情测试',
        submittedAt: at(0),
        transport: 'accepted',
        runId: 'timed-run',
      },
    ],
    status: 'succeeded',
    phase: 'complete',
    brief: '用时来源',
    report: '',
    messages: [],
    notes: [],
    sources: [],
    errors: [],
    observations: [],
    events,
    activityLogs: [
      {
        runId: 'timed-run',
        events: activities,
        sequence: activities.length,
        gap: false,
        sealed: true,
        unconfirmedBefore: 0,
      },
    ],
    execution: {
      version: 1,
      ...run,
      research_id: 'timed-research',
      turn_id: 'timed-turn',
      attempt_id: 'timed-attempt',
      event_run_id: 'timed-run',
      status: 'completed',
      reason: 'checkpoint_completed',
      retry_allowed: false,
      recovery: { allowed: false, reason: 'already_completed' },
      run,
      attempts: [{ attempt_id: 'timed-attempt', run_id: 'timed-run', kind: 'submit' }],
      tasks: [taskA, taskB].map((id) => ({
        id,
        topic: '核对用时来源',
        status: 'completed',
        question: null,
        note: null,
        sources: [],
        source_evidence: [],
      })),
      task_work: {
        [taskA]: {
          previous: { elapsed_ms: previousMs, search_count: 3 },
          current: { elapsed_ms: 490_000, search_count: 1 },
        },
      },
    },
  })
  expect(research.execution).toBeDefined()
  return workspaceSchema.parse({
    version: 1,
    config: { model: 'qwen', skill: 'auto' },
    theme: 'system',
    graphOpen: true,
    inspectorOpen: true,
    inspectorTab: 'overview',
    selectedNode: `researcher-${taskA}`,
    activeThreadId: 'timed-thread',
    threads: [
      {
        id: 'timed-thread',
        title: '用时详情测试',
        draft: '',
        source: 'live',
        runs: [],
        selectedRunId: research.id,
        live: { threadId: 'timed-thread', serverUrl: '/api', researches: [research] },
      },
    ],
  })
}

async function setup(page: Page, workspace = fixture()) {
  const fake = await fakeLangGraph(page)
  await page.addInitScript((state) => {
    localStorage.setItem('atlas-workspace:v1', JSON.stringify(state))
  }, workspace)
  await page.goto('/')
  await expect(trigger(page)).toBeVisible()
  return fake
}

test('researcher timing retains prior work and deduplicates replay against receipt totals', () => {
  const research = fixture(25_000).threads[0].live!.researches[0]
  research.events.push(...research.events)
  const [node] = getResearcherNodes(research)
  expect(node).toMatchObject({ duration: '529.5 s', elapsedMs: 529_500, previousElapsedMs: 25_000 })
  expect(node.events).toHaveLength(8)
  expect(
    executionHistory(getLiveNodes(research).find((entry) => entry.id === node.id)!).calls,
  ).toHaveLength(3)
})

test('call timing keeps executions separate, merges retries once and retains confirmed zero', () => {
  const row = (event: ActivityEvent, execution = '当前执行'): NodeEvent => [
    '',
    '',
    '',
    { source: 'activity', event, current: true, execution },
  ]
  const finished = activity(5, { kind: 'finished', attempt: 2, elapsed_ms: 18_000 })
  const rows = [
    row(finished),
    row(activity(3, { kind: 'retry_wait', attempt: 2, elapsed_ms: 3000, delay_ms: 1000 })),
    row(activity(1)),
    row(activity(2, { kind: 'failed', elapsed_ms: 3000, reason: 'timeout' })),
    row(finished),
    row(
      activity(1, { run_id: 'previous-run', at: at(-5000), kind: 'finished', elapsed_ms: 5000 }),
      '此前执行',
    ),
    row(
      activity(6, {
        kind: 'finished',
        category: 'tool',
        operation: 'think_tool',
        call_id: crypto.randomUUID(),
        elapsed_ms: 0,
      }),
    ),
    row(
      activity(7, {
        kind: 'finished',
        operation: 'page_summary',
        call_id: crypto.randomUUID(),
        outcome: 'cached',
      }),
    ),
  ]
  const history = executionHistory({ events: rows, status: 'completed', researcher: true })
  expect(history.calls.map((call) => call.duration)).toEqual([5000, 18_000, 0])
  expect(history.calls[1]).toMatchObject({
    state: 'recovered',
    summary: '当前执行 · 重试后已恢复 · 2 次请求 · 第 1 轮重试',
  })
  expect(history.calls[1].details.filter((detail) => detail.includes('退避 1 秒'))).toHaveLength(1)
})

test('incomplete or interrupted records cannot show an active call', () => {
  const rows: NodeEvent[] = [
    ['', '', '', { source: 'activity', event: activity(1, { elapsed_ms: 1200 }), current: true }],
  ]
  for (const [notice, interrupted] of [
    ['研究记录不完整', false],
    [undefined, true],
  ] as const) {
    const history = executionHistory(
      { events: rows, notice, status: 'running', researcher: true },
      interrupted,
    )
    expect(history.calls[0]).toMatchObject({ state: 'unknown', duration: 1200 })
  }
})

test('hovering label or value opens detail, allows reading inside and closes after leaving', async ({
  page,
}) => {
  const fake = await setup(page)
  await expect(popup(page)).toBeHidden()
  await page.locator('.cw-timing-stat > dt').hover()
  await expect(popup(page)).toContainText('504.5 s')
  await expect(popup(page)).toContainText('8 分 24.5 秒')
  await expect(popup(page).getByRole('list', { name: '步骤用时' })).toContainText('生成研究笔记')
  await expect(
    popup(page).getByRole('list', { name: '步骤用时' }).getByRole('listitem'),
  ).toHaveCount(2)
  await expect(popup(page).getByRole('list', { name: '步骤用时' })).not.toContainText('2 次请求')
  await expect(
    popup(page).getByRole('list', { name: '调用用时' }).getByRole('listitem'),
  ).toHaveCount(3)
  await expect(popup(page)).toContainText('退避 1 秒')
  await popup(page).hover()
  await page.locator('.cw-messages').dispatchEvent('scroll')
  await page.waitForTimeout(200)
  await expect(popup(page)).toBeVisible()
  await page.mouse.move(0, 0)
  await expect(popup(page)).toBeHidden()
  await trigger(page).hover()
  await expect(popup(page)).toBeVisible()
  await page.locator('.cw-graph-panel').dispatchEvent('scroll')
  await expect(popup(page)).toBeHidden()
  expect(fake.submissions).toHaveLength(0)
})

test('focus, click and Escape preserve the inspector; tab and node switches discard old detail', async ({
  page,
}) => {
  await setup(page)
  await trigger(page).focus()
  await expect(popup(page)).toBeVisible()
  await expect(trigger(page)).toHaveAttribute(
    'aria-describedby',
    (await popup(page).getAttribute('id')) as string,
  )
  await page.keyboard.press('Escape')
  await expect(popup(page)).toBeHidden()
  await expect(trigger(page)).toBeFocused()
  await expect(page.getByRole('region', { name: '节点检查器', exact: true })).toBeVisible()
  await trigger(page).click()
  await expect(popup(page)).toBeVisible()
  await page.getByRole('tab', { name: '输入 / 输出' }).click()
  await expect(popup(page)).toBeHidden()
  await page.getByRole('tab', { name: '概览', exact: true }).click()
  await expect(popup(page)).toBeHidden()
  await page.locator(`[data-flow-node="researcher-${taskB}"]`).click()
  await trigger(page).hover()
  await expect(popup(page)).toContainText('7.5 s')
  await expect(popup(page)).not.toContainText('504.5 s')
  await page.getByRole('tab', { name: '概览', exact: true }).focus()
  await page.mouse.move(0, 0)
  await expect(popup(page)).toBeHidden()
  await page.locator('.cw-timing-stat > dt').hover()
  await page.keyboard.press('Escape')
  await expect(popup(page)).toBeHidden()
  await expect(page.getByRole('region', { name: '节点检查器', exact: true })).toBeVisible()
})

test('restored execution shows prior and current time while missing and pending records stay explicit', async ({
  page,
}) => {
  const workspace = fixture(25_000)
  const research = workspace.threads[0].live!.researches[0]
  research.events = research.events.filter((event) => event.task_id === taskB)
  research.activityLogs = []
  await setup(page, workspace)
  await trigger(page).hover()
  await expect(popup(page)).toContainText('515.0 s')
  await expect(popup(page)).toContainText('此前执行')
  await expect(popup(page)).toContainText('25 秒')
  await expect(popup(page)).toContainText('当前执行')
  await expect(popup(page)).toContainText('8 分 10 秒')
  await expect(popup(page)).toContainText('暂无可核对的分项用时记录')
  await expect(popup(page).getByRole('list')).toHaveCount(0)
})

test('pending nodes explain the absence of timing rather than displaying zero', async ({
  page,
}) => {
  const workspace = fixture()
  const research = workspace.threads[0].live!.researches[0]
  research.events = []
  research.activityLogs = []
  delete research.execution!.task_work
  research.execution!.tasks![0].status = 'pending'
  await setup(page, workspace)
  await trigger(page).hover()
  await expect(trigger(page)).toHaveText('—')
  await expect(popup(page)).toContainText('未记录')
  await expect(popup(page)).toContainText('尚未执行，暂无用时记录')
})

test('record gaps remain visible in timing detail', async ({ page }) => {
  const workspace = fixture()
  workspace.threads[0].live!.researches[0].activityLogs![0].gap = true
  await setup(page, workspace)
  await trigger(page).hover()
  await expect(popup(page)).toContainText('历史调用记录不完整')
  await expect(popup(page)).toContainText('504.5 s')
})

for (const width of [1440, 390, 320]) {
  test(`timing popup fits ${width}px and scrolls without losing the hover detail`, async ({
    page,
  }, testInfo) => {
    await page.setViewportSize({ width, height: 962 })
    await page.emulateMedia({
      colorScheme: width === 390 ? 'dark' : 'light',
      reducedMotion: 'reduce',
    })
    const errors: string[] = []
    page.on('pageerror', (error) => errors.push(error.message))
    await setup(page, fixture(25_000, 18))
    await trigger(page).hover()
    await expect(
      popup(page).getByRole('list', { name: '调用用时' }).getByRole('listitem'),
    ).toHaveCount(20)
    const box = await popup(page).boundingBox()
    expect(box!.x).toBeGreaterThanOrEqual(0)
    expect(box!.y).toBeGreaterThanOrEqual(0)
    expect(box!.x + box!.width).toBeLessThanOrEqual(width)
    expect(box!.y + box!.height).toBeLessThanOrEqual(962)
    expect(
      await popup(page).evaluate((element) => element.scrollHeight > element.clientHeight),
    ).toBe(true)
    await popup(page).hover()
    await page.mouse.wheel(0, 200)
    await expect.poll(() => popup(page).evaluate((element) => element.scrollTop)).toBeGreaterThan(0)
    await expect(popup(page)).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await popup(page).evaluate((element) => {
      element.scrollTop = 0
    })
    await page.screenshot({ path: testInfo.outputPath(`node-timing-${width}.png`) })
    await expect(popup(page)).toBeVisible()
    expect(errors).toEqual([])
  })
}
