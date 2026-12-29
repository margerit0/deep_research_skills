import { expect, test } from '@playwright/test'
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import type { Page } from '@playwright/test'
import type { LiveResearch, ReportEvent } from '../src/data/liveSchema'
import type { ServerRun } from '../src/api/langgraph'
import { fakeLangGraph } from './langgraph-fixture'

const draft = (page: Page) => page.getByTestId('live-report-draft').last()
const refresh = (page: Page) => page.getByRole('button', { name: '刷新状态', exact: true }).click()
const saved = (page: Page): Promise<LiveResearch> =>
  page.evaluate(() => {
    const workspace = JSON.parse(localStorage.getItem('atlas-workspace:v1')!)
    return workspace.threads
      .find((item: { id: string }) => item.id === workspace.activeThreadId)
      .live.researches.at(-1)
  })

function event(
  run: ServerRun,
  writing: string,
  sequence: number,
  kind: ReportEvent['kind'],
  offset = 0,
  text?: string,
): ReportEvent {
  return {
    version: 1,
    id: crypto.randomUUID(),
    thread_id: run.thread_id,
    run_id: run.run_id,
    research_id: String(run.metadata.atlas_research_id),
    turn_id: String(run.metadata.atlas_turn_id),
    attempt_id: run.run_id,
    writing_attempt_id: writing,
    sequence,
    kind,
    offset,
    text,
    at: '2026-10-14T04:00:00+00:00',
    ...(kind === 'finished' ? { sha256: 'a'.repeat(64) } : {}),
  }
}

function start(run: ServerRun, text: string, sequence = 1) {
  const writing = crypto.randomUUID()
  return [
    event(run, writing, sequence, 'started'),
    event(run, writing, sequence + 1, 'delta', 0, text),
  ]
}

async function setup(page: Page, phase: 'research' | 'writing' = 'writing') {
  await page.addInitScript(() => {
    const target = window as typeof window & { reportDiagnostics: unknown[] }
    target.reportDiagnostics = []
    window.addEventListener('atlas:report-replay', (event) => {
      target.reportDiagnostics.push((event as CustomEvent).detail)
    })
  })
  const fake = await fakeLangGraph(page)
  Object.assign(fake.config, {
    research_events_version: 1,
    report_events_version: 1,
    report_event_replay_version: 1,
  })
  const control = {
    events: [] as ReportEvent[],
    sse: [] as ReportEvent[],
    journalId: crypto.randomUUID(),
    sealed: false,
    unavailable: false,
    missing: false,
    gap: false,
    unconfirmedBefore: 0,
    invalidBody: {} as Record<string, unknown>,
    networkFailure: false,
    invalidJson: false,
  }
  const positions: number[] = []
  await page.route(/\/api\/atlas\/threads\/[^/]+\/runs\/[^/]+\/report-events\?/, async (route) => {
    if (control.networkFailure) return route.abort('failed')
    if (control.invalidJson)
      return route.fulfill({ contentType: 'application/json', body: 'PRIVATE INVALID BODY' })
    if (control.unavailable) return route.fulfill({ status: 503 })
    const url = new URL(route.request().url())
    const run = fake.runs.find((item) => url.pathname.includes(item.run_id))!
    const after = Number(url.searchParams.get('after'))
    positions.push(after)
    const eventsForRun = control.events.filter((item) => item.run_id === run.run_id)
    const last = eventsForRun.at(-1)?.sequence ?? 0
    const reset =
      after > last ||
      (!!url.searchParams.get('journal_id') &&
        url.searchParams.get('journal_id') !== control.journalId)
    const remaining = control.missing
      ? []
      : eventsForRun.filter((item) => item.sequence > (reset ? 0 : after))
    const events = remaining.slice(0, 2)
    return route.fulfill({
      json: {
        version: 1,
        thread_id: run.thread_id,
        run_id: run.run_id,
        research_id: run.metadata.atlas_research_id,
        turn_id: run.metadata.atlas_turn_id,
        status: control.missing ? 'missing' : 'ready',
        journal_id: control.missing ? null : control.journalId,
        events,
        next_sequence: remaining.length > 2 ? events.at(-1)!.sequence : last,
        last_sequence: last,
        has_more: remaining.length > 2,
        sealed: control.sealed,
        gap: control.gap || control.missing,
        reset,
        unconfirmed_before_sequence: control.unconfirmedBefore,
        ...control.invalidBody,
      },
    })
  })
  await page.route(/\/api\/threads\/[^/]+\/runs\/[^/]+\/stream\?/, async (route) => {
    if (!control.sse.length) return route.fulfill({ status: 503 })
    return route.fulfill({
      contentType: 'text/event-stream',
      body: control.sse
        .map(
          (item, index) =>
            `id: ${index + 1}-0\nevent: custom\ndata: ${JSON.stringify({ type: 'atlas.report_event', event: item })}\n\n`,
        )
        .join(''),
    })
  })
  await page.goto('/')
  await page
    .getByRole('textbox', { name: '研究问题或补充要求' })
    .fill('验证真实正文事件协议（测试替身）')
  await expect(page.getByRole('button', { name: '发送消息' })).toBeEnabled()
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => fake.runs.length).toBe(1)
  const run = fake.runs[0]
  fake.change(
    {
      research_phase: phase,
      notes: ['保留的真实接口测试笔记'],
      sources: [{ title: '测试来源', url: 'https://example.com/a' }],
    },
    'running',
  )
  return { fake, run, control, positions }
}

const diagnostics = (page: Page) =>
  page.evaluate(
    () =>
      (
        window as typeof window & {
          reportDiagnostics: {
            outcome: string
            category?: string
            httpStatus?: number
            pageStatus?: string
          }[]
        }
      ).reportDiagnostics,
  )

test('report: an expired request deadline is classified without exposing an error payload', async ({
  page,
}) => {
  await setup(page)
  const category = await page.evaluate(async () => {
    const modulePath = '/src/api/reportReplay.ts'
    const { readReportPage } = await import(modulePath)
    const data = JSON.parse(localStorage.getItem('atlas-workspace:v1')!)
    const live = data.threads.find(
      (thread: { id: string }) => thread.id === data.activeThreadId,
    ).live
    const original = AbortSignal.timeout
    AbortSignal.timeout = () =>
      AbortSignal.abort(new DOMException('PRIVATE timeout detail', 'TimeoutError'))
    try {
      await readReportPage(live, live.researches.at(-1), 0, undefined, new AbortController().signal)
      return 'unexpected success'
    } catch (error) {
      return (error as { category: string }).category
    } finally {
      AbortSignal.timeout = original
    }
  })
  expect(category).toBe('timeout')
})

test('report: a research-only SSE cursor never polls a not-yet-started writing journal', async ({
  page,
}) => {
  const { run, fake, control, positions } = await setup(page, 'research')
  const researchEvent = {
    version: 1,
    id: crypto.randomUUID(),
    research_id: run.metadata.atlas_research_id,
    turn_id: run.metadata.atlas_turn_id,
    sequence: 1,
    at: '2026-10-15T00:00:00Z',
    task_id: crypto.randomUUID(),
    round: 1,
    kind: 'delegated',
    elapsed_ms: 0,
    topic: '实际研究事件替身',
  }
  control.missing = true
  await page.route(/\/api\/threads\/[^/]+\/runs\/[^/]+\/stream\?/, (route) =>
    route.fulfill({
      contentType: 'text/event-stream',
      body: `id: 1-0\nevent: custom\ndata: ${JSON.stringify({ type: 'atlas.research_event', event: researchEvent })}\n\n`,
    }),
  )
  await refresh(page)
  await page.evaluate(() => window.dispatchEvent(new Event('focus')))
  await expect.poll(async () => (await saved(page)).reportStreams?.[0]?.cursor).toBe('1-0')
  expect((await saved(page)).reportStreams?.[0]?.events).toEqual([])
  for (let index = 0; index < 3; index++) await refresh(page)
  expect(positions).toEqual([])
  await expect(page.getByTestId('report-recovery-note')).toHaveCount(0)
  control.missing = false
  control.events = start(run, '实际进入写作后立即回读')
  fake.change({ research_phase: 'writing' }, 'running')
  await refresh(page)
  await expect(draft(page)).toContainText('实际进入写作后立即回读')
  expect(positions).toContain(0)
  expect(fake.runs).toHaveLength(1)
  expect(fake.submissions).toHaveLength(1)
})

test('report: repeated missing journal before writing is pending and clears on readiness', async ({
  page,
}) => {
  const { fake, run, control } = await setup(page)
  control.missing = true
  for (let index = 0; index < 3; index++) {
    await refresh(page)
    await expect(page.getByTestId('report-recovery-note')).toContainText('尚未就绪')
  }
  await expect(page.getByTestId('report-recovery-note')).not.toContainText('暂时无法回读')
  expect(
    (await diagnostics(page))
      .filter((entry) => entry.pageStatus === 'missing')
      .every((entry) => entry.outcome === 'pending'),
  ).toBe(true)
  control.missing = false
  control.events = start(run, '日志创建后的连续正文')
  await refresh(page)
  await expect(draft(page)).toContainText('日志创建后的连续正文')
  await expect(page.getByTestId('report-recovery-note')).toHaveCount(0)
  await page.reload()
  await expect(draft(page)).toContainText('日志创建后的连续正文')
  expect(fake.runs).toHaveLength(1)
  expect(fake.submissions).toHaveLength(1)
})

for (const category of [
  'http',
  'json',
  'schema',
  'ownership',
  'cursor',
  'sequence',
  'network',
] as const) {
  test(`report: ${category} diagnostics are safe, retain draft and clear after recovery`, async ({
    page,
  }) => {
    const { fake, run, control } = await setup(page)
    control.events = start(run, '故障前草稿必须保留')
    await refresh(page)
    await expect(draft(page)).toContainText('故障前草稿必须保留')
    if (category === 'http') control.unavailable = true
    if (category === 'json') control.invalidJson = true
    if (category === 'network') control.networkFailure = true
    if (category === 'schema') control.invalidBody = { version: 99, detail: 'PRIVATE BODY' }
    if (category === 'ownership')
      control.invalidBody = { thread_id: 'other-thread', detail: 'PRIVATE BODY' }
    if (category === 'cursor') control.invalidBody = { next_sequence: 4, last_sequence: 2 }
    if (category === 'sequence') control.invalidBody = { events: [control.events[1]] }
    await refresh(page)
    await expect(page.getByTestId('report-recovery-note')).toContainText('暂时无法回读')
    await expect(draft(page)).toContainText('故障前草稿必须保留')
    await expect
      .poll(async () => (await diagnostics(page)).some((entry) => entry.category === category))
      .toBe(true)
    const log = await diagnostics(page)
    expect(JSON.stringify(log)).not.toMatch(/PRIVATE|故障前草稿|serverUrl|https?:\/\//)
    if (category === 'http')
      expect(log.find((entry) => entry.category === 'http')?.httpStatus).toBe(503)
    expect((await saved(page)).reportStreams?.[0].sequence).toBe(2)
    control.unavailable = control.invalidJson = control.networkFailure = false
    control.invalidBody = {}
    await refresh(page)
    await expect(page.getByTestId('report-recovery-note')).toHaveCount(0)
    await expect(draft(page)).toContainText('故障前草稿必须保留')
    expect(fake.submissions).toHaveLength(1)
    expect(fake.runs).toHaveLength(1)
  })
}

test('report: known journal disappearing is a gap, not initial readiness', async ({ page }) => {
  const { run, control } = await setup(page)
  control.events = start(run, '已读正文')
  await refresh(page)
  await expect(draft(page)).toContainText('已读正文')
  control.missing = true
  await refresh(page)
  await expect(page.getByTestId('report-recovery-note')).toContainText('部分写作记录无法确认')
  expect((await diagnostics(page)).at(-1)?.outcome).toBe('incomplete')
  await expect(draft(page)).toContainText('已读正文')
})

test('report: paragraph is visible before completion; only owned checkpoint confirms report', async ({
  page,
}) => {
  const { fake, run, control } = await setup(page)
  control.events = start(run, '# 草稿\n\n首段 🌌')
  await refresh(page)
  await expect(draft(page)).toContainText('首段 🌌')
  await expect(page.getByTestId('live-report')).toHaveCount(0)
  const writing = control.events[0].writing_attempt_id
  control.events.push(
    event(run, writing, 3, 'finished', new TextEncoder().encode('# 草稿\n\n首段 🌌').length),
  )
  control.sealed = true
  await refresh(page)
  await expect(draft(page)).toContainText('等待确认')
  await expect(page.getByTestId('live-status')).toHaveAttribute('data-status', 'running')
  const final = '# 最终确认\n\n逐字采用检查点正文 [1]。'
  fake.change({
    research_status: 'partial',
    research_phase: 'complete',
    final_report: final,
    report_research_id: String(run.metadata.atlas_research_id),
    report_run_id: 'wrong-run',
    report_turn_id: String(run.metadata.atlas_turn_id),
    report_attempt_id: run.run_id,
    report_writing_attempt_id: writing,
  })
  await refresh(page)
  await expect(page.getByTestId('live-report')).toHaveCount(0)
  fake.change({ report_run_id: run.run_id })
  await refresh(page)
  await expect(page.getByTestId('live-report')).toContainText('逐字采用检查点正文')
  expect((await saved(page)).report).toBe(final)
  await expect(draft(page)).toHaveCount(0)
  await page.reload()
  expect((await saved(page)).report).toBe(final)
  expect(fake.submissions).toHaveLength(1)
})

test('report: same-run retry replaces active draft and retains failed attempt', async ({
  page,
}) => {
  const { run, control, fake } = await setup(page)
  control.events = start(run, '失败尝试的正文')
  await refresh(page)
  await expect(draft(page)).toContainText('失败尝试的正文')
  control.events.push(
    event(
      run,
      control.events[0].writing_attempt_id,
      3,
      'failed',
      new TextEncoder().encode('失败尝试的正文').length,
    ),
    ...start(run, '新写作正文', 4),
  )
  await refresh(page)
  await expect(draft(page)).toContainText('新写作正文')
  await expect(draft(page)).not.toContainText('失败尝试的正文')
  const history = page.getByTestId('report-attempt-history')
  await expect(history).not.toContainText('失败尝试的正文')
  await history.locator('summary').first().click()
  await expect(history).not.toContainText('失败尝试的正文')
  await page.getByText('第 1 次写作 · 写作失败', { exact: true }).click()
  await expect(history).toContainText('失败尝试的正文')
  await history.locator('summary').first().click()
  await expect(history.locator('.cw-report-markdown')).toHaveCount(0)
  expect(fake.runs).toHaveLength(1)
})

test('report: browse and filter all saved sources without changing the research', async ({
  page,
}) => {
  const { fake } = await setup(page)
  const sources = Array.from({ length: 84 }, (_, i) => ({
    title: `来源 ${i + 1}`,
    url: `https://example.com/page/${i + 1}`,
  }))
  sources[1].title = 'An unusually long title'.repeat(10)
  const raw = 'https://docs.example.com/en/docs/overview.md'
  sources[3] = { title: raw, url: raw }
  sources[83] = { title: '最后的记录', url: 'https://end.example.com/' + 'long-path'.repeat(40) }
  fake.change({
    research_status: 'partial',
    notes: ['第一份笔记。'.repeat(1100), '第二份笔记。'],
    sources,
  })
  await refresh(page)
  const materials = page.getByRole('region', { name: '研究材料' })
  const list = materials.getByRole('region', { name: '检索来源' })
  const toggle = list.getByRole('button', { name: /检索来源/ })
  const links = list.getByRole('link')
  const search = list.getByRole('searchbox')
  await expect(links).toHaveCount(5)
  await expect(toggle).toContainText('84')
  await expect(links.nth(3)).toHaveAttribute('href', raw)
  await expect(links.nth(3)).toHaveText('en/docs/overview.md')
  await expect(materials.locator('.cw-report-markdown')).toHaveCount(0)
  await list.getByRole('button', { name: '下一页来源' }).click()
  await expect(links.first()).toHaveText('来源 6')
  await list.getByRole('button', { name: '上一页来源' }).click()
  await expect(links.first()).toHaveText(sources[0].title)
  await list.getByRole('button', { name: '下一页来源' }).click()
  await search.fill('最后')
  await expect(links).toHaveCount(1)
  await expect(links.first()).toHaveAttribute('href', sources[83].url)
  await search.fill('END.EXAMPLE')
  await expect(links).toHaveText('最后的记录')
  await search.fill('没有的标题')
  await list.getByRole('button', { name: '清空搜索' }).click()
  await expect(links.first()).toHaveText(sources[0].title)
  await page.setViewportSize({ width: 320, height: 800 })
  expect(await materials.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)
  await toggle.click()
  await expect(links).toHaveCount(0)
  await toggle.press('Enter')
  await expect(links).toHaveCount(5)
  expect(fake.submissions).toHaveLength(1)
  expect((await saved(page)).sources).toEqual(sources)
})

test('report: duplicate and out-of-order SSE waits for missing text and filters other owners', async ({
  page,
}) => {
  const { run, control } = await setup(page)
  control.unavailable = true
  const events = start(run, '甲')
  const next = event(run, events[0].writing_attempt_id, 3, 'delta', 3, '乙')
  control.sse = [events[0], next, next, { ...events[1], id: crypto.randomUUID(), run_id: 'wrong' }]
  await refresh(page)
  await page.evaluate(() => window.dispatchEvent(new Event('focus')))
  await expect(draft(page)).toBeVisible()
  await expect(draft(page)).not.toContainText('乙')
  control.sse = [next, events[0], events[1], events[1], next]
  await page.evaluate(() => window.dispatchEvent(new Event('focus')))
  await expect(draft(page)).toContainText('甲乙')
  expect((await saved(page)).reportStreams?.[0].events).toHaveLength(3)
})

test('report: interrupted draft previews the opening summary and preserves partial sources', async ({
  page,
}) => {
  const { run, control, fake } = await setup(page)
  const text = [
    '# 测试对象之间的定位、工作方式和适用条件比较',
    '## 结论摘要',
    '关键发现 [2][20]。',
    '先核对条件，再比较结果。'.repeat(65),
    '## 使用方式',
    '| 维度 | 第一种方案的适用条件 | 第二种方案的适用条件 |\n| --- | --- | --- |\n| 成本 | 低 | 高 |',
    '## 来源',
    '[2] 文档 https://example.com/doc\n[20] 尚未写完的条目',
  ].join('\n\n')
  control.events = start(run, text)
  await refresh(page)
  const card = draft(page)
  await expect(card).toContainText('正在生成')
  await expect(card).toContainText('尚未写完的条目')
  await expect(card.getByRole('button', { name: /展开草稿/ })).toHaveCount(0)
  control.unconfirmedBefore = 2
  control.gap = true
  await refresh(page)
  await expect(card.getByRole('status')).toContainText('写作已中断')
  await expect(card.getByRole('complementary', { name: '结论摘要' })).toContainText(
    '关键发现 [2][20]',
  )
  await expect(card).not.toContainText('尚未写完的条目')
  await expect(card.locator('[data-cite]')).toHaveCount(0)
  await expect(card.getByRole('button', { name: /Markdown/ })).toHaveCount(0)
  await page.setViewportSize({ width: 320, height: 800 })
  await card.getByRole('button', { name: /展开草稿/ }).press('Enter')
  await expect(card).toContainText('尚未写完的条目')
  expect(
    await card.locator('.cw-table-scroll').evaluate((el) => el.scrollWidth > el.clientWidth),
  ).toBe(true)
  expect(await card.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)
  await card.getByRole('button', { name: /收起草稿/ }).click()
  await expect(card).not.toContainText('尚未写完的条目')
  await expect(page.getByTestId('live-report')).toHaveCount(0)
  expect(fake.submissions).toHaveLength(1)
})

test('report: reload paginates durable draft and interrupted journal does not look active', async ({
  page,
}) => {
  const { run, control, fake, positions } = await setup(page)
  control.events = start(run, '刷新前正文')
  await refresh(page)
  await expect(draft(page)).toContainText('刷新前正文')
  await page.reload()
  await expect(draft(page)).toContainText('刷新前正文')
  control.unconfirmedBefore = 2
  control.gap = true
  await refresh(page)
  await expect(draft(page)).toContainText('写作已中断')
  await expect(page.getByTestId('report-recovery-note')).toBeVisible()
  expect(positions).toContain(2)
  expect(fake.runs).toHaveLength(1)
  expect(fake.submissions).toHaveLength(1)
})

test('report: journal replacement keeps old attempt separate from the new draft', async ({
  page,
}) => {
  const { run, control } = await setup(page)
  control.events = start(run, '旧日志中的正文')
  await refresh(page)
  await expect(draft(page)).toContainText('旧日志中的正文')
  control.journalId = crypto.randomUUID()
  control.events = start(run, '替换日志中的新正文')
  await refresh(page)
  await expect(draft(page)).toContainText('替换日志中的新正文')
  await expect(draft(page)).not.toContainText('旧日志中的正文')
  const records = (await saved(page)).reportStreams!
  expect(records).toHaveLength(2)
  expect(records[0].archived).toBe(true)
  await page.reload()
  await expect(draft(page)).toContainText('替换日志中的新正文')
})

test('report: two ongoing studies and subsequent completion keep their own drafts', async ({
  page,
}) => {
  const { run, control, fake } = await setup(page)
  control.events = start(run, '第一项研究草稿')
  await refresh(page)
  await expect(draft(page)).toContainText('第一项研究草稿')
  await page.getByRole('button', { name: '新研究', exact: true }).click()
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('第二项并行研究')
  await expect(page.getByRole('button', { name: '发送消息' })).toBeEnabled()
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => fake.runs.length).toBe(2)
  const second = fake.runs[1]
  fake.change({ research_phase: 'writing' }, 'running', second)
  control.events.push(...start(second, '第二项研究草稿'))
  await refresh(page)
  await expect(draft(page)).toContainText('第二项研究草稿')
  await expect(draft(page)).not.toContainText('第一项研究草稿')
  fake.succeed(run)
  await page.evaluate(() => window.dispatchEvent(new Event('focus')))
  await expect(draft(page)).toContainText('第二项研究草稿')
  await expect(page.getByTestId('live-report')).toHaveCount(0)
  const studies = await page.evaluate(() =>
    JSON.parse(localStorage.getItem('atlas-workspace:v1')!).threads.flatMap(
      (item: { live?: { researches: LiveResearch[] } }) => item.live?.researches ?? [],
    ),
  )
  expect(studies.filter((item: LiveResearch) => item.reportStreams?.length)).toHaveLength(2)
  expect(fake.submissions).toHaveLength(2)
})

test('report: permanent gap never appends later text; empty failure preserves notes and sources', async ({
  page,
}) => {
  const { run, fake, control } = await setup(page)
  const events = start(run, '连续片段')
  control.events = [
    ...events,
    event(run, events[0].writing_attempt_id, 4, 'delta', 99, '禁止跨缺口拼接'),
  ]
  control.gap = true
  await refresh(page)
  await expect(draft(page)).toContainText('连续片段')
  await expect(draft(page)).not.toContainText('禁止跨缺口拼接')
  fake.change({
    research_status: 'partial',
    final_report: '',
    research_errors: [
      { code: 'report_failed', message: '写作失败；笔记仍保留。', node: 'final_report_generation' },
    ],
  })
  await refresh(page)
  await expect(page.getByTestId('live-report')).toHaveCount(0)
  await expect(page.getByText('已保留的研究笔记')).toBeVisible()
  await expect(page.getByRole('heading', { name: '检索来源 · 1' })).toBeVisible()
})

test('report: durable save failure keeps draft in memory without advancing replay position', async ({
  page,
}) => {
  const { run, control, positions } = await setup(page)
  await page.evaluate(() => {
    const original = Storage.prototype.setItem
    Storage.prototype.setItem = function (key, value) {
      if (
        key === 'atlas-workspace:v1' &&
        JSON.parse(value).threads.some((item: { live?: { researches: LiveResearch[] } }) =>
          item.live?.researches.some((research) =>
            research.reportStreams?.some((stream) => stream.events.length > 0),
          ),
        )
      )
        throw new DOMException('Full', 'QuotaExceededError')
      return original.call(this, key, value)
    }
  })
  control.events = start(run, '内存中仍能看到')
  await refresh(page)
  await expect(draft(page)).toContainText('内存中仍能看到')
  await expect
    .poll(async () => (await diagnostics(page)).some((entry) => entry.category === 'storage'))
    .toBe(true)
  await refresh(page)
  await expect.poll(() => positions.filter((position) => position === 0).length).toBeGreaterThan(1)
  expect((await saved(page)).reportStreams?.some((stream) => stream.sequence > 0) ?? false).toBe(
    false,
  )
})

for (const width of [1440, 320]) {
  test(`report: safe incomplete Markdown, demo isolation and layout ${width}`, async ({
    page,
  }, info) => {
    await page.setViewportSize({ width, height: 960 })
    const { run, control, fake } = await setup(page)
    control.events = start(
      run,
      '# 实际草稿\n\n| 项目 | 内容 |\n| --- | --- |\n| A | 尚未结束\n\n[未闭合链接](https://example.com\n\n<script>alert(1)</script>\n\n![外部图片](https://example.com/image.png)',
    )
    await refresh(page)
    await expect(draft(page)).toContainText('实际草稿')
    await expect(draft(page).locator('img, script')).toHaveCount(0)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(
      true,
    )
    if (width === 1440) {
      await page.getByRole('button', { name: '全流程演示', exact: true }).click()
      await expect(page.getByTestId('live-report-draft')).toHaveCount(0)
      await page.getByRole('button', { name: '退出', exact: true }).click()
      await expect(draft(page)).toContainText('实际草稿')
    }
    await page.screenshot({ path: info.outputPath(`report-draft-${width}.png`), fullPage: true })
    expect(fake.runs).toHaveLength(1)
  })
}

test('report: a paused review leaves the complete manuscript readable and exportable in the original run', async ({
  page,
  context,
}) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  const { fake, run, control } = await setup(page)
  const markdown =
    '# 提前交付的完整报告 🐳\n\n原始结论与来源已写完 [1]。\n\n## 来源\n[1] 测试来源 https://example.com/a'
  const hash = createHash('sha256').update(markdown).digest('hex')
  control.events = start(run, markdown)
  const writing = control.events[0].writing_attempt_id
  control.events.push({
    ...event(run, writing, 3, 'finished', new TextEncoder().encode(markdown).length),
    sha256: hash,
  })
  let releaseReview!: () => void
  const reviewGate = new Promise<void>((resolve) => {
    releaseReview = resolve
  })
  const reviewed = reviewGate.then(() => {
    control.sealed = true
    fake.change(
      {
        research_status: 'succeeded',
        research_phase: 'complete',
        final_report: markdown,
        report_research_id: String(run.metadata.atlas_research_id),
        report_run_id: run.run_id,
        report_turn_id: String(run.metadata.atlas_turn_id),
        report_attempt_id: run.run_id,
        report_writing_attempt_id: writing,
        report_reviews: [
          {
            status: 'completed',
            passed: true,
            writing_attempt_id: writing,
            report_sha256: hash,
            warnings: ['引用限定供参考。'],
            source_support: [
              {
                claim_id: 1,
                claim_sha256: createHash('sha256')
                  .update(markdown.split('\n\n## 来源')[0])
                  .digest('hex'),
                evidence: [{ url: 'https://example.com/a' }],
              },
            ],
          },
        ],
      },
      'success',
    )
  })
  await refresh(page)
  const card = page.getByTestId('live-report')
  await expect(card).toContainText('报告已生成')
  await expect(card).toContainText('核验中')
  await expect(card).toContainText('原始结论与来源已写完')
  const reportNode = page.locator('[data-flow-node="report"]')
  await expect(reportNode).toHaveAttribute('data-status', 'running')
  await expect(reportNode.locator('.cw-node-state')).toHaveText('报告已生成')
  await expect(reportNode.locator('.cw-node-verification')).toHaveText('核验中')
  await expect(draft(page)).toHaveCount(0)
  await expect(page.getByTestId('live-status')).toHaveAttribute('data-status', 'running')
  await expect(page.getByRole('button', { name: '发送消息' })).toBeDisabled()
  expect((await saved(page)).report).toBe('')
  expect(control.sealed).toBe(false)
  await card.getByRole('button', { name: '复制 Markdown' }).click()
  const exported = (await page.evaluate(() => navigator.clipboard.readText())).replace(
    /\r\n/g,
    '\n',
  )
  expect(exported).toContain('核验提示')
  expect(exported).toContain('核验中')
  expect(exported.endsWith(markdown)).toBe(true)
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    card.getByRole('button', { name: '下载 Markdown' }).click(),
  ])
  expect(readFileSync(await download.path(), 'utf8')).toBe(exported)
  releaseReview()
  await reviewed
  await refresh(page)
  await expect(card).toContainText('核验通过')
  await expect(reportNode).toHaveAttribute('data-status', 'completed')
  await expect(reportNode.locator('.cw-node-state')).toHaveText('报告已生成')
  await expect(reportNode.locator('.cw-node-verification')).toHaveText('核验通过')
  await expect(card).not.toContainText('核验提示')
  await expect(page.getByTestId('live-status')).toHaveAttribute('data-status', 'succeeded')
  expect(control.events.filter((event) => event.kind === 'started')).toHaveLength(1)
  expect(fake.submissions).toHaveLength(1)
  expect(fake.runs).toHaveLength(1)
})
