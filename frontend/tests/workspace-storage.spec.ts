import { test, expect } from '@playwright/test'
import LZString from 'lz-string'
import {
  createWorkspacePersistence,
  readWorkspace,
  writeWorkspace,
  WORKSPACE_STORAGE_KEY,
} from '../src/data/workspaceStorage'
import { workspaceSchema } from '../src/data/schema'
import type { Workspace } from '../src/data/schema'
import { fakeConfig, fakeLangGraph } from './langgraph-fixture'

function history(): Workspace {
  const threadId = 'historical-thread'
  const researchId = 'historical-research'
  const turnId = 'historical-turn'
  const runId = '11111111-1111-4111-8111-111111111111'
  return {
    version: 1,
    config: { model: 'qwen', skill: 'auto' },
    theme: 'system',
    graphOpen: true,
    inspectorOpen: true,
    inspectorTab: 'overview',
    selectedNode: 'clarify',
    activeThreadId: 'new-thread',
    threads: [
      {
        id: 'new-thread',
        source: 'live',
        title: '新研究',
        draft: '',
        runs: [],
        selectedRunId: null,
        live: { threadId: 'new-thread', serverUrl: '/api', researches: [] },
      },
      {
        id: threadId,
        source: 'live',
        title: '完整保留的历史研究',
        draft: '草稿：中文、🙂、换行\n与引号"及反斜杠\\',
        runs: [],
        selectedRunId: researchId,
        live: {
          threadId,
          serverUrl: '/api',
          researches: [
            {
              id: researchId,
              prompt: '原研究问题',
              createdAt: '2026-12-26T10:00:00.000Z',
              config: fakeConfig,
              status: 'succeeded',
              phase: 'complete',
              turns: [
                {
                  id: turnId,
                  text: '原研究问题',
                  submittedAt: '2026-12-26T10:00:00.000Z',
                  transport: 'accepted',
                  runId,
                  eventRunId: runId,
                  submissionVersion: 1,
                  expectedTurnId: null,
                  recoveryRequest: {
                    id: '22222222-2222-4222-8222-222222222222',
                    parentRunId: runId,
                    checkpointId: 'fixed-checkpoint',
                    node: 'final_report_generation',
                  },
                },
              ],
              messages: [{ id: turnId, type: 'human', content: '原研究问题' }],
              brief: '原研究简报',
              report: '完整历史报告：中文、🙂、\n引用[1]与反斜杠\\。',
              notes: ['原研究笔记'],
              sources: [{ title: '原始来源', url: 'https://example.com/evidence' }],
              errors: [],
              events: [
                {
                  version: 1,
                  id: '33333333-3333-4333-8333-333333333333',
                  research_id: researchId,
                  turn_id: turnId,
                  sequence: 1,
                  at: '2026-12-26T10:00:00.000Z',
                  task_id: '44444444-4444-4444-8444-444444444444',
                  round: 1,
                  kind: 'completed',
                  elapsed_ms: 1234,
                  output: '真实事件笔记',
                },
              ],
              eventRecovery: {
                serverUrl: '/api',
                threadId,
                researchId,
                turnId,
                runId,
                sequence: 1,
                cursor: '10-0',
                gap: false,
                sealed: true,
                unconfirmedBefore: 0,
              },
              observations: [],
            },
          ],
        },
      },
    ],
  }
}

test('small legacy JSON stays compatible; large Unicode history round-trips without loss', () => {
  const storage = new Map<string, string>()
  const adapter = {
    getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, value: string) => {
      storage.set(key, value)
    },
  }
  const workspace = history()
  writeWorkspace(workspace, adapter)
  expect(JSON.parse(storage.get(WORKSPACE_STORAGE_KEY)!)).toEqual(workspace)
  expect(readWorkspace(adapter)).toEqual(workspace)

  workspace.threads[1].live!.researches[0].notes = ['证据🙂与中文\n"\\'.repeat(20000)]
  const raw = JSON.stringify(workspace)
  writeWorkspace(workspace, adapter)
  expect(JSON.parse(storage.get(WORKSPACE_STORAGE_KEY)!).storageFormat).toBe('lz-utf16-v1')
  expect(storage.get(WORKSPACE_STORAGE_KEY)!.length).toBeLessThan(raw.length / 4)
  expect(readWorkspace(adapter)).toEqual(workspace)
})

test('a small JSON quota failure falls back to compression; failed replacement retains old data', () => {
  const workspace = history()
  let value = JSON.stringify(workspace)
  const original = value
  const rawLength = value.length
  const adapter = {
    getItem: () => value,
    setItem: (_key: string, next: string) => {
      if (next.length >= rawLength) throw new DOMException('Full', 'QuotaExceededError')
      value = next
    },
  }
  writeWorkspace(workspace, adapter)
  expect(readWorkspace(adapter)).toEqual(workspace)
  expect(value.length).toBeLessThan(rawLength)

  value = original
  adapter.setItem = () => {
    throw new DOMException('Full', 'QuotaExceededError')
  }
  expect(() => writeWorkspace(workspace, adapter)).toThrow()
  expect(value).toBe(original)
})

test('invalid compressed data is rejected before being interpreted as a workspace', () => {
  for (const data of [17, '', LZString.compressToUTF16('{invalid JSON')]) {
    expect(() =>
      readWorkspace({
        getItem: () => JSON.stringify({ storageFormat: 'lz-utf16-v1', data }),
      }),
    ).toThrow()
  }
})

test('actual browser quota: an oversized complete history saves, reloads and permits one explicit submission', async ({
  page,
}) => {
  test.setTimeout(60000)
  const fake = await fakeLangGraph(page)
  await page.goto('/')
  const workspace = history()
  const note = '完整证据：中文🙂、引号"、反斜杠\\和换行\n'.repeat(300000)
  workspace.threads[1].live!.researches[0].notes = [note]
  const raw = JSON.stringify(workspace)
  const result = await page.evaluate(async (json) => {
    const module = await import(`${location.origin}/src/data/workspaceStorage.ts`)
    let originalFailure = ''
    try {
      localStorage.setItem('atlas-workspace:v1', json)
    } catch (error) {
      originalFailure = (error as DOMException).name
    }
    module.writeWorkspace(JSON.parse(json))
    const stored = localStorage.getItem('atlas-workspace:v1')!
    return {
      originalFailure,
      storedLength: stored.length,
      exact: JSON.stringify(module.readWorkspace()) === json,
      format: JSON.parse(stored).storageFormat,
    }
  }, raw)
  expect(result.originalFailure).toBe('QuotaExceededError')
  expect(result.exact).toBe(true)
  expect(result.format).toBe('lz-utf16-v1')
  expect(result.storedLength).toBeLessThan(raw.length / 4)
  await test.info().attach('storage-metrics', {
    body: JSON.stringify({ rawLength: raw.length, ...result }),
    contentType: 'application/json',
  })

  await page.reload()
  await expect(page.getByRole('button', { name: '完整保留的历史研究', exact: true })).toBeVisible()
  await expect(page.getByRole('status').filter({ hasText: '浏览器暂时无法保存' })).toHaveCount(0)
  expect(fake.submissions).toHaveLength(0)
  const retained = await page.evaluate(async () => {
    const module = await import(`${location.origin}/src/data/workspaceStorage.ts`)
    return module.readWorkspace().threads[1].live.researches[0]
  })
  expect(retained.notes).toEqual([note])
  expect(retained.report).toBe(workspace.threads[1].live!.researches[0].report)
  expect(retained.turns).toEqual(workspace.threads[1].live!.researches[0].turns)
  expect(retained.eventRecovery).toEqual(workspace.threads[1].live!.researches[0].eventRecovery)

  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('容量恢复后的新研究')
  await expect(page.getByRole('button', { name: '发送消息' })).toBeEnabled()
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => fake.runs.length).toBe(1)
  await page.reload()
  await expect(page.getByTestId('live-status').last()).toHaveAttribute('data-status', 'running')
  expect(fake.submissions).toHaveLength(1)
})

test('legacy JSON near browser capacity migrates before a new draft or submission is saved', async ({
  page,
}) => {
  test.setTimeout(60000)
  const fake = await fakeLangGraph(page)
  await page.goto('/')
  const workspace = history()
  workspace.threads[1].live!.researches[0].notes = ['保留全部历史证据。'.repeat(240000)]
  await page.evaluate(
    (json) => localStorage.setItem('atlas-workspace:v1', json),
    JSON.stringify(workspace),
  )
  await page.reload()
  await expect(page.getByRole('button', { name: '完整保留的历史研究', exact: true })).toBeVisible()
  await expect
    .poll(() =>
      page.evaluate(() => JSON.parse(localStorage.getItem('atlas-workspace:v1')!).storageFormat),
    )
    .toBe('thread-chunks-v1')
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('已恢复保存的草稿')
  await expect(page.getByRole('button', { name: '发送消息' })).toBeEnabled()
  await page.reload()
  await expect(page.getByRole('textbox', { name: '研究问题或补充要求' })).toHaveValue(
    '已恢复保存的草稿',
  )
  expect(fake.submissions).toHaveLength(0)
})

test('immutable history reuses research encoding for navigation, drafts and deletion', () => {
  let value: string | null = null
  const adapter = {
    getItem: () => value,
    setItem: (_key: string, next: string) => {
      value = next
    },
  }
  const persistence = createWorkspacePersistence(adapter)
  let workspace = history()
  workspace.threads[1].live!.researches[0].notes = ['完整证据中文🙂。'.repeat(30000)]
  workspace.threads.push({ ...workspace.threads[1], id: 'other-history' })
  const original = LZString.compressToUTF16
  const compressed: string[] = []
  LZString.compressToUTF16 = (text) => {
    compressed.push(text)
    return original(text)
  }
  try {
    persistence.write(workspace)
    expect(JSON.parse(value!).storageFormat).toBe('thread-chunks-v1')
    expect(compressed).toHaveLength(2)
    compressed.length = 0
    workspace = { ...workspace, activeThreadId: workspace.threads[1].id }
    persistence.write(workspace)
    workspace = {
      ...workspace,
      threads: workspace.threads.map((t, i) =>
        i === 1 ? { ...t, draft: '新草稿', selectedRunId: null } : t,
      ),
    }
    persistence.write(workspace)
    expect(compressed).toEqual([])
    workspace = {
      ...workspace,
      threads: workspace.threads.map((t, i) =>
        i === 1
          ? {
              ...t,
              live: {
                ...t.live!,
                researches: t.live!.researches.map((r) => ({
                  ...r,
                  notes: [...r.notes, '新增完整成果'],
                })),
              },
            }
          : t,
      ),
    }
    persistence.write(workspace)
    expect(compressed).toHaveLength(1)
    compressed.length = 0
    workspace = { ...workspace, threads: workspace.threads.filter((t) => t.id !== 'other-history') }
    persistence.write(workspace)
    expect(compressed).toEqual([])
    expect(readWorkspace(adapter)).toEqual(workspace)
  } finally {
    LZString.compressToUTF16 = original
  }
})

test('active bodies stay plain until completion and retry both compression formats on quota', () => {
  let stored = ''
  let quota = 0
  const attempts: string[] = []
  const storage = {
    getItem: () => stored,
    setItem: (_key: string, value: string) => {
      const data = JSON.parse(value)
      attempts.push(data.workspace?.threads[1].body.encoding ?? data.storageFormat)
      if (quota-- > 0) throw new DOMException('Full', 'QuotaExceededError')
      stored = value
    },
  }
  const persistence = createWorkspacePersistence(storage)
  const workspace = history()
  const thread = workspace.threads[1]
  const run = thread.live!.researches[0]
  const write = (status: 'running' | 'succeeded', blocked = 0) => {
    attempts.length = 0
    quota = blocked
    const notes = ['完整笔记🙂'.repeat(30000)]
    workspace.threads[1] = {
      ...thread,
      live: { ...thread.live!, researches: [{ ...run, status, notes }] },
    }
    persistence.write(workspace)
    expect(readWorkspace(storage)).toEqual(workspace)
    return attempts
  }
  expect(write('running')).toEqual(['json'])
  expect(write('succeeded')).toEqual(['lz-utf16'])
  expect(write('running', 1)).toEqual(['json', 'lz-utf16'])
  expect(write('running', 2)).toEqual(['json', 'lz-utf16', 'lz-utf16-v1'])
  const previous = stored
  expect(() => write('running', 3)).toThrow()
  expect(stored).toBe(previous)
})

test('reloading validated chunks reuses encoding and preserves execution identities', () => {
  let value: string | null = null
  const adapter = {
    getItem: () => value,
    setItem: (_key: string, next: string) => {
      value = next
    },
  }
  const workspace = history()
  workspace.threads[1].live!.researches[0].notes = ['完整历史中文🙂。'.repeat(30000)]
  const validated = workspaceSchema.parse(workspace)
  createWorkspacePersistence(adapter).write(validated)
  const next = createWorkspacePersistence(adapter)
  const restored = workspaceSchema.parse(next.read())
  next.adopt(restored)
  const original = LZString.compressToUTF16
  let compressed = 0
  LZString.compressToUTF16 = (text) => {
    compressed++
    return original(text)
  }
  try {
    next.write({ ...restored, activeThreadId: restored.threads[1].id })
    expect(compressed).toBe(0)
    const saved = readWorkspace(adapter) as Workspace
    expect(saved.threads).toEqual(validated.threads)
  } finally {
    LZString.compressToUTF16 = original
  }
})

test('chunk quota failure falls back to full compression and a failed replacement retains history', () => {
  let value: string | null = null
  let blocked = false
  const adapter = {
    getItem: () => value,
    setItem: (_key: string, next: string) => {
      if (blocked || JSON.parse(next).storageFormat === 'thread-chunks-v1')
        throw new DOMException('Full', 'QuotaExceededError')
      value = next
    },
  }
  const workspace = history()
  workspace.threads[1].live!.researches[0].notes = ['无损历史中文🙂。'.repeat(30000)]
  const persistence = createWorkspacePersistence(adapter)
  persistence.write(workspace)
  expect(JSON.parse(value!).storageFormat).toBe('lz-utf16-v1')
  expect(readWorkspace(adapter)).toEqual(workspace)
  const previous = value
  blocked = true
  expect(() => persistence.write({ ...workspace, threads: workspace.threads.slice(1) })).toThrow()
  expect(value).toBe(previous)
})

test('malformed per-thread chunks are rejected', () => {
  for (const body of [
    { encoding: 'unknown', data: '{}' },
    { encoding: 'lz-utf16', data: 17 },
    { encoding: 'json', data: '{broken' },
  ]) {
    expect(() =>
      readWorkspace({
        getItem: () =>
          JSON.stringify({
            storageFormat: 'thread-chunks-v1',
            workspace: {
              threads: [
                {
                  id: 'bad',
                  draft: { encoding: 'json', data: '' },
                  body,
                },
              ],
            },
          }),
      }),
    ).toThrow()
  }
})

test('retrying unavailable storage retains the draft and never sends until an explicit submission', async ({
  page,
}) => {
  const fake = await fakeLangGraph(page)
  await page.addInitScript(() => {
    Object.defineProperty(window, 'workspaceStorageWritable', { value: false, writable: true })
    const original = Storage.prototype.setItem
    Storage.prototype.setItem = function (key, value) {
      if (!(window as unknown as { workspaceStorageWritable: boolean }).workspaceStorageWritable)
        throw new DOMException('Blocked', 'SecurityError')
      original.call(this, key, value)
    }
  })
  await page.goto('/')
  const input = page.getByRole('textbox', { name: '研究问题或补充要求' })
  await input.fill('必须保留的草稿🙂')
  await expect(page.getByRole('status').filter({ hasText: '本地存储不可用' })).toBeVisible()
  await page.getByRole('button', { name: '重新保存', exact: true }).click()
  await input.press('Enter')
  await expect(page.getByRole('button', { name: '发送消息' })).toBeDisabled()
  await expect(input).toHaveValue('必须保留的草稿🙂')
  expect(fake.submissions).toHaveLength(0)
  expect(fake.threads.size).toBe(0)

  await page.evaluate(() => {
    ;(window as unknown as { workspaceStorageWritable: boolean }).workspaceStorageWritable = true
  })
  await page.getByRole('button', { name: '重新保存', exact: true }).click()
  await expect(page.getByRole('button', { name: '发送消息' })).toBeEnabled()
  await expect(page.getByRole('button', { name: '重新保存', exact: true })).toHaveCount(0)
  expect(fake.submissions).toHaveLength(0)
  expect(fake.threads.size).toBe(0)
  const savedDraft = await page.evaluate(
    () => JSON.parse(localStorage.getItem('atlas-workspace:v1')!).threads[0].draft,
  )
  expect(savedDraft).toBe('必须保留的草稿🙂')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => fake.runs.length).toBe(1)
})
