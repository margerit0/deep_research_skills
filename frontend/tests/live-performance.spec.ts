import { expect, test, type Page } from '@playwright/test'
import type { ReportEvent } from '../src/data/liveSchema'
import type { Workspace } from '../src/data/schema'
import { readWorkspace, WORKSPACE_STORAGE_KEY } from '../src/data/workspaceStorage'
import { writingDrafts } from '../src/data/reportEvents'
import { fakeLangGraph } from './langgraph-fixture'

declare global {
  interface Window {
    feed: ReadableStreamDefaultController<Uint8Array>
    cursor: string
    writes: number
    blockWrites: boolean
  }
}

async function writing(page: Page, recovered = false) {
  const fake = await fakeLangGraph(page)
  const config = {
    ...fake.config,
    research_events_version: 1 as const,
    report_events_version: 1 as const,
  }
  Object.assign(fake.config, config)
  const threadId = crypto.randomUUID()
  const researchId = crypto.randomUUID()
  const turnId = crypto.randomUUID()
  const runId = crypto.randomUUID()
  const eventRunId = recovered ? crypto.randomUUID() : runId
  const writingId = crypto.randomUUID()
  const at = '2026-12-20T00:00:00Z'
  fake.threads.add(threadId)
  fake.runs.push({
    thread_id: threadId,
    run_id: runId,
    status: 'running',
    metadata: { atlas_research_id: researchId, atlas_turn_id: turnId },
  })
  fake.change(
    {
      active_research_id: researchId,
      active_turn_id: turnId,
      research_status: 'running',
      research_phase: 'writing',
      effective_config: config,
    },
    'running',
  )
  const events: ReportEvent[] = []
  let offset = 0
  function append(text?: string) {
    const event: ReportEvent = {
      version: 1,
      id: crypto.randomUUID(),
      thread_id: threadId,
      research_id: researchId,
      turn_id: turnId,
      run_id: runId,
      attempt_id: runId,
      writing_attempt_id: writingId,
      at,
      sequence: events.length + 1,
      kind: text ? 'delta' : 'started',
      text,
      offset,
    }
    events.push(event)
    offset += Buffer.byteLength(text ?? '')
    return event
  }
  append()
  for (let i = 0; i < 700; i++) {
    append(
      (i % 40 === 0 ? `\n\n## 核对记录 ${i}\n\n` : '') +
        (i % 6 === 0 ? `\n\n**观察 ${i}** [1] ` : '') +
        '本次研究对公开资料中的指标进行了逐项核对，保留来源。',
    )
  }
  const scope = {
    serverUrl: '/api',
    threadId,
    researchId,
    turnId,
    gap: false,
    sealed: false,
    unconfirmedBefore: 0,
  }
  const workspace: Workspace = {
    version: 1,
    config: { model: 'qwen', skill: 'auto' },
    theme: 'light',
    graphOpen: false,
    inspectorOpen: false,
    inspectorTab: 'overview',
    selectedNode: 'report',
    activeThreadId: threadId,
    threads: [
      {
        id: threadId,
        source: 'live',
        title: '写作测试',
        runs: [],
        selectedRunId: researchId,
        draft: '',
        live: {
          serverUrl: '/api',
          threadId,
          researches: [
            {
              id: researchId,
              prompt: '研究问题',
              createdAt: at,
              config,
              status: 'running',
              phase: 'writing',
              messages: [],
              events: [],
              brief: '',
              notes: [],
              report: '',
              sources: [],
              errors: [],
              observations: [],
              turns: [
                {
                  id: turnId,
                  runId,
                  eventRunId,
                  text: '研究问题',
                  submittedAt: at,
                  transport: 'accepted',
                },
              ],
              eventRecovery: { ...scope, runId: eventRunId, cursor: '30-0', sequence: 7 },
              reportStreams: [
                {
                  ...scope,
                  runId,
                  attemptId: runId,
                  events,
                  sequence: events.length,
                  conflicts: [],
                  cursor: '700-0',
                },
              ],
            },
          ],
        },
      },
    ],
  }
  await page.addInitScript(
    ({ workspace, key }) => {
      if (!localStorage.getItem(key)) localStorage.setItem(key, JSON.stringify(workspace))
      window.writes = 0
      const set = Storage.prototype.setItem
      Storage.prototype.setItem = function (name, value) {
        if (name === key) {
          if (window.blockWrites) throw new DOMException('Full', 'QuotaExceededError')
          window.writes++
        }
        set.call(this, name, value)
      }
      const fetch = window.fetch
      window.fetch = (url, init) => {
        if (!String(url).includes('/stream?')) return fetch(url, init)
        window.cursor = new Headers(init?.headers).get('Last-Event-ID')!
        return Promise.resolve(
          new Response(
            new ReadableStream({
              start(c) {
                window.feed = c
              },
            }),
          ),
        )
      }
    },
    { workspace, key: WORKSPACE_STORAGE_KEY },
  )
  await page.goto('/')
  const draft = page.getByTestId('live-report-draft')
  await expect(draft).toContainText('核对记录 680')
  await page.waitForFunction(() => !!window.feed)
  const saved = async () => {
    const raw = await page.evaluate((key) => localStorage.getItem(key), WORKSPACE_STORAGE_KEY)
    const data = readWorkspace({ getItem: () => raw }) as Workspace
    return data.threads[0].live!.researches[0]
  }
  function frame(text: string, cursor: string) {
    const data = JSON.stringify({ type: 'atlas.report_event', event: append(text) })
    return `id: ${cursor}\nevent: custom\ndata: ${data}\n\n`
  }
  return { fake, draft, frame, saved, events }
}

for (const recovered of [false, true]) {
  test(`one write per report frame keeps owned cursors on reload (recovered=${recovered})`, async ({
    page,
  }) => {
    const { fake, draft, frame, saved, events } = await writing(page, recovered)
    const reading = await page.evaluate(() => {
      const messages = document.querySelector('.cw-messages')!
      messages.scrollTop = 400
      return messages.scrollTop
    })
    expect(reading).toBeGreaterThan(0)
    const count = await page.evaluate(
      async (data) => {
        const before = window.writes
        window.feed.enqueue(new TextEncoder().encode(data))
        await new Promise<void>((resolve) => setTimeout(resolve, 0))
        return window.writes - before
      },
      frame('追加🙂', '701-0'),
    )
    expect(count).toBe(1)
    await expect(draft).toContainText('追加🙂')
    expect(await page.locator('.cw-messages').evaluate((el) => el.scrollTop)).toBe(reading)
    const current = await saved()
    expect(current.eventRecovery).toMatchObject({
      sequence: 7,
      cursor: recovered ? '30-0' : '701-0',
    })
    expect(current.reportStreams![0]).toMatchObject({ sequence: 701, cursor: '701-0' })
    expect(current.reportStreams![0].events).toEqual(events)
    await page.reload()
    await expect(draft).toContainText('追加🙂')
    await page.waitForFunction(() => window.cursor === '701-0')
    expect(fake.submissions).toHaveLength(0)
  })
}

test('unchanged checkpoints do not rewrite the draft and new checkpoints still update the graph', async ({
  page,
}) => {
  const { fake, draft, frame } = await writing(page)
  await page.locator('#graph-toggle').click()
  const refresh = page.getByRole('button', { name: '刷新状态', exact: true })
  const poll = async () => {
    const response = page.waitForResponse(/\/threads\/[^/]+\/state$/)
    await refresh.click()
    await (await response).finished()
    await page.evaluate(
      () => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))),
    )
  }
  await poll()
  const before = await page.evaluate(() => window.writes)
  await poll()
  expect(await page.evaluate(() => window.writes)).toBe(before)
  const first = await draft.locator('.cw-report-markdown').first().elementHandle()
  await page.evaluate(
    (data) => window.feed.enqueue(new TextEncoder().encode(data)),
    frame('更新末章', '701-0'),
  )
  await expect(draft).toContainText('更新末章')
  expect(await first!.evaluate((el) => el.isConnected)).toBeTruthy()
  fake.change({ research_brief: '更新后的简报' }, 'running')
  await poll()
  await page.locator('[data-flow-node="brief"]').click()
  await page.getByRole('tab', { name: '输入 / 输出' }).click()
  await expect(page.getByTestId('node-output')).toHaveText('更新后的简报')
  await expect(draft).toContainText('更新末章')
})

test('a failed frame retains the draft and retries from the saved SSE cursor', async ({ page }) => {
  const { draft, frame, saved } = await writing(page)
  await page.evaluate(
    (data) => {
      window.blockWrites = true
      window.feed.enqueue(new TextEncoder().encode(data))
    },
    frame('待保存正文', '701-0'),
  )
  await expect(draft).toContainText('待保存正文')
  const retry = page.getByRole('button', { name: '重新保存' })
  await expect(retry).toBeVisible()
  expect((await saved()).reportStreams![0].events).toHaveLength(701)
  await page.evaluate(() => {
    window.blockWrites = false
  })
  await retry.click()
  const current = await saved()
  expect(current.reportStreams![0].events).toHaveLength(702)
  expect(current.reportStreams![0].cursor).toBe('700-0')
  expect(current.eventRecovery?.cursor).toBe('30-0')
  await page.reload()
  await expect(draft).toContainText('待保存正文')
  await page.waitForFunction(() => window.cursor === '700-0')
})

test('desktop timing: continuous long report updates', async ({ page }, info) => {
  test.skip(process.env.ATLAS_LIVE_PERF !== '1', 'opt in to desktop timing thresholds')
  const { saved, events, frame } = await writing(page)
  const frames = Array.from({ length: 12 }, (_, i) => frame(`增量第${i}段`, `${701 + i}-0`))
  const samples = await page.evaluate(async (frames) => {
    const draft = document.querySelector('[data-testid="live-report-draft"]')!
    const samples = []
    for (const [i, data] of frames.entries()) {
      // Schedule exactly the next frame after the DOM has the expected text.
      // Polling with rAF here would add an extra display interval to the timing.
      const displayed = new Promise<number>((resolve) => {
        const observer = new MutationObserver(() => {
          if (!draft.textContent?.includes(`增量第${i}段`)) return
          observer.disconnect()
          requestAnimationFrame(() => resolve(performance.now()))
        })
        observer.observe(draft, { subtree: true, childList: true, characterData: true })
      })
      const start = performance.now()
      window.feed.enqueue(new TextEncoder().encode(data))
      samples.push((await displayed) - start)
      await new Promise((resolve) =>
        setTimeout(resolve, Math.max(0, 150 - performance.now() + start)),
      )
    }
    return samples
  }, frames)
  const expected = events.map((event) => event.text).join('')
  expect(writingDrafts((await saved()).reportStreams![0])[0].text).toBe(expected)
  const sorted = [...samples].sort((a, b) => a - b)
  const middle = sorted.length / 2
  const median = (sorted[middle - 1] + sorted[middle]) / 2
  const body = JSON.stringify({ characters: expected.length, samples, median })
  console.log(body)
  await info.attach('live-performance', { body, contentType: 'application/json' })
  expect(median).toBeLessThan(30)
})
