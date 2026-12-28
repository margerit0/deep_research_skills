import { test, expect } from '@playwright/test'
import type { Page } from '@playwright/test'
import type { Workspace } from '../src/data/schema'
import { fakeConfig, fakeLangGraph } from './langgraph-fixture'

function history(characters: number): Workspace {
  const paragraphs = Array.from(
    { length: 1000 },
    (_, i) => `证据段落 ${i}：技术路线、业务范围、研究结论和可核对的来源。\n`,
  ).join('')
  const note = paragraphs.repeat(Math.ceil(characters / paragraphs.length)).slice(0, characters)
  return {
    version: 1,
    config: { model: 'qwen', skill: 'auto' },
    theme: 'light',
    graphOpen: false,
    inspectorOpen: false,
    inspectorTab: 'overview',
    selectedNode: 'clarify',
    activeThreadId: 'history-0',
    threads: Array.from({ length: 12 }, (_, i) => ({
      id: `history-${i}`,
      title: `历史会话 ${i}`,
      source: 'live',
      draft: '',
      runs: [],
      selectedRunId: `research-${i}`,
      live: {
        threadId: `history-${i}`,
        serverUrl: '/api',
        researches: [
          {
            id: `research-${i}`,
            prompt: `历史问题 ${i}`,
            createdAt: '2026-12-26T10:00:00.000Z',
            config: fakeConfig,
            turns: [
              {
                id: `turn-${i}`,
                text: `历史问题 ${i}`,
                submittedAt: '2026-12-26T10:00:00.000Z',
                transport: 'accepted',
              },
            ],
            status: 'partial',
            phase: 'clarify',
            messages: [],
            brief: '',
            report: '',
            notes: [note],
            sources: [],
            errors: [],
            events: [],
            observations: [],
          },
        ],
      },
    })),
  }
}

async function seed(page: Page, workspace: Workspace) {
  await fakeLangGraph(page)
  await page.goto('/')
  await page.evaluate(async (state) => {
    const module = await import(`${location.origin}/src/data/workspaceStorage.ts`)
    module.writeWorkspace(state)
  }, workspace)
  await page.reload()
  await expect(page.locator('h1')).toHaveText('历史会话 0')
  await expect
    .poll(() =>
      page.evaluate(() => JSON.parse(localStorage.getItem('atlas-workspace:v1')!).storageFormat),
    )
    .toBe('thread-chunks-v1')
}

async function saved(page: Page): Promise<Workspace> {
  return page.evaluate(async () => {
    const module = await import(`${location.origin}/src/data/workspaceStorage.ts`)
    return module.readWorkspace()
  })
}

const list = (page: Page) =>
  page.getByRole('navigation', { name: '研究对话导航', exact: true }).locator('.cw-thread-list')
async function remove(page: Page) {
  await list(page)
    .getByRole('button', { name: '历史会话 10', exact: true })
    .click({ button: 'right' })
  await page.getByRole('menuitem', { name: '删除', exact: true }).click()
  await expect(list(page).getByRole('button', { name: '历史会话 10', exact: true })).toHaveCount(0)
}

test('long notes mount on demand and history survives switching, deletion and reload', async ({
  page,
}) => {
  const workspace = history(12000)
  await seed(page, workspace)
  const notes = page.locator('details.cw-report-message')
  await expect(notes).not.toHaveAttribute('open')
  await expect(notes.locator('.cw-report-markdown')).toHaveCount(0)
  await notes.locator('summary').click()
  await expect(notes).toHaveAttribute('open')
  await expect(notes.locator('.cw-report-markdown')).toContainText('证据段落 350')
  await list(page).getByRole('button', { name: '历史会话 1', exact: true }).click()
  await expect(page.locator('h1')).toHaveText('历史会话 1')
  await expect(notes).not.toHaveAttribute('open')
  await expect(notes.locator('.cw-report-markdown')).toHaveCount(0)
  await remove(page)
  const retained = await saved(page)
  expect(retained.activeThreadId).toBe('history-1')
  expect(retained.threads).toEqual(workspace.threads.filter((thread) => thread.id !== 'history-10'))
  await page.reload()
  await expect(page.locator('h1')).toHaveText('历史会话 1')
  expect((await saved(page)).threads).toEqual(retained.threads)
})

test('desktop timing: five million characters do not block history navigation', async ({
  page,
}, info) => {
  test.skip(process.env.ATLAS_HISTORY_PERF !== '1', 'opt in to desktop timing thresholds')
  test.setTimeout(60000)
  const workspace = history(400000)
  await seed(page, workspace)
  await page.evaluate(() => {
    const metrics: {
      action: string
      beforeStorageMs: number
      setItemMs: number
      nextFrameMs: number
    }[] = []
    Object.assign(window, { historyPerformance: metrics })
    let current: { action: string; start: number } | undefined
    document.addEventListener(
      'click',
      (event) => {
        current = {
          action: (event.target as HTMLElement).closest('button')?.textContent?.trim() ?? '',
          start: performance.now(),
        }
      },
      true,
    )
    const original = Storage.prototype.setItem
    Storage.prototype.setItem = function (key, value) {
      const before = performance.now()
      original.call(this, key, value)
      if (key !== 'atlas-workspace:v1' || !current) return
      const captured = current
      const metric = {
        action: captured.action,
        beforeStorageMs: before - captured.start,
        setItemMs: performance.now() - before,
        nextFrameMs: 0,
      }
      metrics.push(metric)
      requestAnimationFrame(() => {
        metric.nextFrameMs = performance.now() - captured.start
      })
    }
  })
  for (const i of [1, 2, 3]) {
    await list(page)
      .getByRole('button', { name: `历史会话 ${i}`, exact: true })
      .click()
    await expect(page.locator('h1')).toHaveText(`历史会话 ${i}`)
  }
  await remove(page)
  await page.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => resolve())))
  const metrics = await page.evaluate(
    () =>
      (
        window as unknown as {
          historyPerformance: { beforeStorageMs: number; nextFrameMs: number }[]
        }
      ).historyPerformance,
  )
  const result = { rawCharacters: JSON.stringify(workspace).length, metrics }
  await info.attach('history-performance', {
    body: JSON.stringify(result, null, 2),
    contentType: 'application/json',
  })
  console.log(JSON.stringify(result))
  expect(metrics).toHaveLength(4)
  for (const metric of metrics) {
    expect(metric.beforeStorageMs).toBeLessThan(50)
    expect(metric.nextFrameMs).toBeLessThan(100)
  }
  expect((await saved(page)).threads).toEqual(
    workspace.threads.filter((thread) => thread.id !== 'history-10'),
  )
})
