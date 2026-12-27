import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import type { Workspace } from '../src/data/schema'
import { fakeLangGraph } from './langgraph-fixture'

const history = (page: Page) => page.getByRole('navigation', { name: '研究对话导航', exact: true })
const menu = (page: Page) => page.getByRole('menu', { name: '对话操作', exact: true })
const input = (page: Page) => page.getByRole('textbox', { name: '研究问题或补充要求' })
const titleDialog = (page: Page) => page.getByRole('dialog', { name: '重命名标题', exact: true })

async function editTitle(page: Page, title: string) {
  await history(page)
    .locator('.cw-thread-list')
    .getByRole('button', { name: title, exact: true })
    .click({ button: 'right' })
  await menu(page).getByRole('menuitem', { name: '重命名标题', exact: true }).click()
  await expect(titleDialog(page)).toBeVisible()
  return titleDialog(page).getByRole('textbox', { name: '对话标题', exact: true })
}

async function saved(page: Page): Promise<Workspace> {
  return page.evaluate(async () => {
    const module = await import(`${location.origin}/src/data/workspaceStorage.ts`)
    return module.readWorkspace()
  })
}

async function seed(page: Page, workspace: Workspace) {
  await page.evaluate(async (state) => {
    const module = await import(`${location.origin}/src/data/workspaceStorage.ts`)
    module.writeWorkspace(state)
  }, workspace)
  await page.reload()
}

async function remove(page: Page, title: string) {
  await history(page)
    .locator('.cw-thread-list')
    .getByRole('button', { name: title, exact: true })
    .click({ button: 'right' })
  await menu(page).getByRole('menuitem', { name: '删除', exact: true }).click()
  await expect(menu(page)).toHaveCount(0)
}

test.beforeEach(async ({ page }) => {
  await fakeLangGraph(page)
  await page.goto('/')
})

test('right-click deletes only the target and keeps the active draft across reload', async ({
  page,
}) => {
  const mutations: string[] = []
  page.on('request', (request) => {
    if (new URL(request.url()).pathname.startsWith('/api/') && request.method() !== 'GET')
      mutations.push(`${request.method()} ${request.url()}`)
  })
  await input(page).fill('保留正在编辑的草稿')
  const before = await saved(page)
  const target = history(page).getByRole('button', { name: 'AI 搜索的下一站', exact: true })
  await target.click({ button: 'right' })
  await expect(menu(page)).toBeVisible()
  await expect(menu(page).getByRole('menuitem', { name: '重命名标题' })).toBeFocused()
  await expect(target).toHaveAttribute('aria-expanded', 'true')
  await expect(input(page)).toHaveValue('保留正在编辑的草稿')
  expect((await saved(page)).activeThreadId).toBe(before.activeThreadId)
  await menu(page).getByRole('menuitem', { name: '删除' }).click()
  await expect(target).toHaveCount(0)
  const after = await saved(page)
  expect(after).toEqual({ ...before, threads: before.threads.filter((t) => t.id !== 'example') })
  await page.reload()
  await expect(target).toHaveCount(0)
  await expect(input(page)).toHaveValue('保留正在编辑的草稿')
  expect(mutations).toEqual([])
})

test('deleting the active conversation selects the first remaining research and its step', async ({
  page,
}) => {
  const before = await saved(page)
  const remaining = before.threads[1]
  remaining.runs[0].stage = 'complete'
  remaining.draft = '另一条对话的草稿'
  await seed(page, before)
  await input(page).fill('将被删除的草稿')
  await remove(page, '新研究')
  await expect(page.locator('h1')).toHaveText(remaining.title)
  await expect(history(page).getByRole('button', { name: remaining.title })).toHaveAttribute(
    'aria-current',
    'page',
  )
  await expect(history(page).getByRole('button', { name: remaining.title })).toBeFocused()
  const after = await saved(page)
  expect(after.activeThreadId).toBe(remaining.id)
  expect(after.threads).toEqual([remaining])
  expect(after.selectedNode).toBe('report')
  await expect(input(page)).toHaveValue(remaining.draft)
  expect(after.inspectorTab).toBe('overview')
  await page.reload()
  await expect(page.locator('h1')).toHaveText(remaining.title)
})

test('deleting the last conversation creates one usable live conversation and does not restore examples', async ({
  page,
}) => {
  const before = await saved(page)
  before.threads = [before.threads[0]]
  await seed(page, before)
  await remove(page, '新研究')
  const after = await saved(page)
  expect(after.threads).toHaveLength(1)
  expect(after.activeThreadId).not.toBe(before.activeThreadId)
  expect(after.threads[0]).toMatchObject({
    id: after.activeThreadId,
    source: 'live',
    title: '新研究',
    draft: '',
    selectedRunId: null,
    runs: [],
    live: { threadId: after.activeThreadId, researches: [] },
  })
  expect(after.selectedNode).toBe('clarify')
  await page.reload()
  await expect(history(page).locator('.cw-thread')).toHaveCount(1)
  await input(page).fill('删除最后一条后仍可编辑')
  expect((await saved(page)).threads[0].draft).toBe('删除最后一条后仍可编辑')
})

test('Escape, outside click, scroll and resize close the menu without deletion or switching', async ({
  page,
}) => {
  const before = await saved(page)
  const target = history(page).getByRole('button', { name: 'AI 搜索的下一站', exact: true })
  await target.click({ button: 'right' })
  await page.keyboard.press('Escape')
  await expect(menu(page)).toHaveCount(0)
  await expect(target).toBeFocused()
  await target.click({ button: 'right' })
  await page.locator('h1').click()
  await expect(menu(page)).toHaveCount(0)
  await target.click({ button: 'right' })
  await history(page).dispatchEvent('scroll')
  await expect(menu(page)).toHaveCount(0)
  await target.click({ button: 'right' })
  await page.setViewportSize({ width: 1100, height: 900 })
  await expect(menu(page)).toHaveCount(0)
  expect(await saved(page)).toEqual(before)
})

test('keyboard context menu supports cancellation, navigation and deletion', async ({ page }) => {
  const target = history(page).getByRole('button', { name: 'AI 搜索的下一站', exact: true })
  await target.focus()
  await page.keyboard.press('Shift+F10')
  await expect(menu(page).getByRole('menuitem', { name: '重命名标题' })).toBeFocused()
  await page.keyboard.press('Tab')
  await expect(menu(page)).toHaveCount(0)
  await expect(target).toBeFocused()
  await target.dispatchEvent('keydown', { key: 'ContextMenu' })
  await expect(menu(page)).toBeVisible()
  await page.keyboard.press('End')
  await page.keyboard.press('Enter')
  await expect(target).toHaveCount(0)
  expect((await saved(page)).threads.map((t) => t.id)).not.toContain('example')
})

test('failed persistence retains the conversation and permits deletion after storage recovers', async ({
  page,
}) => {
  await input(page).fill('存储失败仍保留的草稿')
  const before = await saved(page)
  await page.evaluate(() => {
    const write = Storage.prototype.setItem
    Object.assign(window, { restoreTestStorage: () => (Storage.prototype.setItem = write) })
    Storage.prototype.setItem = () => {
      throw new DOMException('Storage blocked', 'SecurityError')
    }
  })
  await remove(page, '新研究')
  await expect(page.locator('.cw-storage-alert')).toContainText('本地存储不可用')
  await expect(input(page)).toHaveValue('存储失败仍保留的草稿')
  expect(await saved(page)).toEqual(before)
  await page.evaluate(() => {
    ;(window as unknown as { restoreTestStorage: () => void }).restoreTestStorage()
  })
  await remove(page, '新研究')
  await expect(page.locator('.cw-storage-alert')).toHaveCount(0)
  await expect(page.locator('h1')).toHaveText('AI 搜索的下一站')
  expect((await saved(page)).threads.map((t) => t.id)).not.toContain(before.activeThreadId)
})

test('deletion replaces compressed history without losing the remaining conversation', async ({
  page,
}) => {
  const before = await saved(page)
  before.threads[1].draft = '完整历史缓存中文🙂。'.repeat(100000)
  await seed(page, before)
  expect(
    await page.evaluate(
      () => JSON.parse(localStorage.getItem('atlas-workspace:v1')!).storageFormat,
    ),
  ).toBe('thread-chunks-v1')
  await remove(page, 'AI 搜索的下一站')
  expect((await saved(page)).threads).toEqual([before.threads[0]])
  await page.reload()
  await expect(history(page).locator('.cw-thread')).toHaveCount(1)
})

for (const theme of ['light', 'dark'] as const) {
  test(`drawer menu stays inside the viewport and supports deletion in ${theme} theme`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: 320, height: 600 })
    const before = await saved(page)
    before.theme = theme
    await seed(page, before)
    await page.getByRole('button', { name: '打开最近对话' }).click()
    const drawer = page.getByRole('dialog', { name: '最近对话', exact: true })
    const target = drawer.getByRole('button', { name: 'AI 搜索的下一站', exact: true })
    await target.dispatchEvent('contextmenu', { clientX: 318, clientY: 598 })
    await expect(menu(page)).toBeVisible()
    const box = (await menu(page).boundingBox())!
    expect(box.x).toBeGreaterThanOrEqual(8)
    expect(box.y).toBeGreaterThanOrEqual(8)
    expect(box.x + box.width).toBeLessThanOrEqual(312)
    expect(box.y + box.height).toBeLessThanOrEqual(592)
    await page.keyboard.press('Escape')
    await expect(menu(page)).toHaveCount(0)
    await expect(drawer).toBeVisible()
    await expect(target).toBeFocused()
    await target.click({ button: 'right' })
    await drawer.getByRole('button', { name: '关闭最近对话' }).click()
    await expect(menu(page)).toHaveCount(0)
    await expect(drawer).not.toBeVisible()
    await page.getByRole('button', { name: '打开最近对话' }).click()
    await target.click({ button: 'right' })
    await menu(page).getByRole('menuitem', { name: '删除' }).click()
    await expect(target).toHaveCount(0)
    await page.reload()
    expect((await saved(page)).threads.map((t) => t.id)).not.toContain('example')
  })
}

test('deleting during playback persists local history and leaves the temporary recording uneditable', async ({
  page,
}) => {
  const before = await saved(page)
  await page.getByRole('button', { name: '全流程演示', exact: true }).click()
  await expect(page.getByLabel('演示数据来源')).toBeVisible()
  await page.getByRole('button', { name: '暂停演示', exact: true }).click()
  const recording = history(page).locator('.cw-thread[aria-current="page"]')
  await expect(recording).not.toHaveAttribute('aria-haspopup', 'menu')
  await recording.click({ button: 'right' })
  await expect(menu(page)).toHaveCount(0)
  await remove(page, 'AI 搜索的下一站')
  await expect(page.getByLabel('演示数据来源')).toHaveCount(0)
  const after = await saved(page)
  expect(after.threads).toEqual(before.threads.filter((t) => t.id !== 'example'))
  expect(after.threads.map((t) => t.id)).not.toContain('tour')
  await page.reload()
  await expect(history(page).getByRole('button', { name: 'AI 搜索的下一站' })).toHaveCount(0)
})

test('a late submission response cannot restore a deleted live conversation', async ({ page }) => {
  let release!: () => void
  const ready = new Promise<void>((resolve) => {
    release = resolve
  })
  let responseHeld = false
  await page.route('**/api/threads/*/runs', async (route) => {
    if (route.request().method() !== 'POST') return route.fallback()
    responseHeld = true
    await ready
    return route.fulfill({ json: { run_id: 'late-run', status: 'pending' } })
  })
  const before = await saved(page)
  await input(page).fill('响应返回前删除这条研究')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => responseHeld).toBe(true)
  await remove(page, '响应返回前删除这条研究')
  const response = page.waitForResponse(
    (r) => r.request().method() === 'POST' && r.url().endsWith('/runs'),
  )
  release()
  await response
  await expect(page.locator('h1')).toHaveText('AI 搜索的下一站')
  expect((await saved(page)).threads.map((t) => t.id)).not.toContain(before.activeThreadId)
  await page.reload()
  await expect(history(page).locator('.cw-thread')).toHaveCount(1)
  expect((await saved(page)).threads.map((t) => t.id)).not.toContain(before.activeThreadId)
})

test('renaming another conversation preserves the current draft and full history across reload', async ({
  page,
}) => {
  const initial = await saved(page)
  const originalTitle = '对比 Claude Code 与其他研究助手的功能、价格和实际使用体验'
  initial.threads[1].title = originalTitle
  await seed(page, initial)
  await input(page).fill('当前会话尚未发送的草稿')
  const before = await saved(page)
  const mutations: string[] = []
  page.on('request', (request) => {
    if (new URL(request.url()).pathname.startsWith('/api/') && request.method() !== 'GET')
      mutations.push(request.url())
  })
  const target = history(page).getByRole('button', { name: originalTitle, exact: true })
  await target.click({ button: 'right' })
  await expect(menu(page).getByRole('menuitem')).toHaveText(['重命名标题', '删除'])
  await expect(menu(page).getByRole('menuitem', { name: '重命名标题' })).toBeFocused()
  expect(await saved(page)).toEqual(before)
  await menu(page).getByRole('menuitem', { name: '重命名标题' }).click()
  const titleInput = titleDialog(page).getByRole('textbox', { name: '对话标题' })
  await expect(titleInput).toHaveValue(originalTitle)
  await expect(titleInput).toBeFocused()
  expect(await titleInput.evaluate((element: HTMLInputElement) => element.selectionStart)).toBe(0)
  expect(await titleInput.evaluate((element: HTMLInputElement) => element.selectionEnd)).toBe(
    originalTitle.length,
  )
  const newTitle = 'Claude Code 对比：功能与价格 🙂'
  await titleInput.fill(`  ${newTitle}  `)
  await titleDialog(page).getByRole('button', { name: '保存', exact: true }).click()
  await expect(titleDialog(page)).toHaveCount(0)
  await expect(history(page).getByRole('button', { name: newTitle, exact: true })).toBeFocused()
  expect(await saved(page)).toEqual({
    ...before,
    threads: [before.threads[0], { ...before.threads[1], title: newTitle, titleEdited: true }],
  })
  await page.reload()
  await expect(history(page).getByRole('button', { name: newTitle, exact: true })).toBeVisible()
  await expect(input(page)).toHaveValue('当前会话尚未发送的草稿')
  await expect(page.locator('h1')).toHaveText(before.threads[0].title)
  expect(mutations).toEqual([])
})

test('keyboard renaming supports menu navigation, blank input and every cancellation path', async ({
  page,
}) => {
  const before = await saved(page)
  const target = history(page)
    .locator('.cw-thread-list')
    .getByRole('button', { name: '新研究', exact: true })
  await target.focus()
  await page.keyboard.press('Shift+F10')
  await page.keyboard.press('ArrowUp')
  await expect(menu(page).getByRole('menuitem', { name: '删除' })).toBeFocused()
  await page.keyboard.press('ArrowDown')
  await expect(menu(page).getByRole('menuitem', { name: '重命名标题' })).toBeFocused()
  await page.keyboard.press('End')
  await expect(menu(page).getByRole('menuitem', { name: '删除' })).toBeFocused()
  await page.keyboard.press('Home')
  await page.keyboard.press('Enter')
  const titleInput = titleDialog(page).getByRole('textbox', { name: '对话标题' })
  await titleInput.fill('   ')
  await expect(titleDialog(page).getByRole('button', { name: '保存' })).toBeDisabled()
  await page.keyboard.press('Enter')
  await expect(titleDialog(page)).toBeVisible()
  expect(await saved(page)).toEqual(before)
  await page.keyboard.press('Escape')
  await expect(titleDialog(page)).toHaveCount(0)
  await expect(target).toBeFocused()
  await editTitle(page, '新研究')
  await titleInput.fill('取消后不应保存')
  await titleDialog(page).getByRole('button', { name: '取消' }).click()
  await expect(target).toBeFocused()
  await editTitle(page, '新研究')
  await titleInput.fill('点击外部不应保存')
  await page.mouse.click(4, 4)
  await expect(titleDialog(page)).toHaveCount(0)
  await expect(target).toBeFocused()
  expect(await saved(page)).toEqual(before)
  await target.dispatchEvent('keydown', { key: 'ContextMenu' })
  await page.keyboard.press('Enter')
  await titleInput.fill('我的研究标题')
  await page.keyboard.press('Enter')
  await expect(titleDialog(page)).toHaveCount(0)
  await expect(page.locator('h1')).toHaveText('我的研究标题')
  await expect(history(page).getByRole('button', { name: '我的研究标题' })).toBeFocused()
})

for (const failure of ['SecurityError', 'QuotaExceededError']) {
  test(`renaming retains the original and editable title when storage fails with ${failure}`, async ({
    page,
  }) => {
    await input(page).fill('存储失败时保留的草稿')
    const before = await saved(page)
    const titleInput = await editTitle(page, '新研究')
    await titleInput.fill('存储恢复后使用的标题')
    await page.evaluate((name) => {
      const write = Storage.prototype.setItem
      Object.assign(window, { restoreRenameStorage: () => (Storage.prototype.setItem = write) })
      Storage.prototype.setItem = () => {
        throw new DOMException('Storage unavailable', name)
      }
    }, failure)
    await titleDialog(page).getByRole('button', { name: '保存' }).click()
    await expect(titleDialog(page).getByRole('alert')).toContainText('标题未保存')
    await expect(titleInput).toHaveValue('存储恢复后使用的标题')
    await expect(page.locator('h1')).toHaveText('新研究')
    expect(await saved(page)).toEqual(before)
    await page.evaluate(() => {
      ;(window as unknown as { restoreRenameStorage: () => void }).restoreRenameStorage()
    })
    await titleDialog(page).getByRole('button', { name: '保存' }).click()
    await expect(titleDialog(page)).toHaveCount(0)
    await expect(page.locator('.cw-storage-alert')).toHaveCount(0)
    await expect(page.locator('h1')).toHaveText('存储恢复后使用的标题')
    await expect(input(page)).toHaveValue('存储失败时保留的草稿')
    await page.reload()
    await expect(page.locator('h1')).toHaveText('存储恢复后使用的标题')
  })
}

test('a custom title survives first submission, background updates and subsequent research', async ({
  page,
}) => {
  const backend = await fakeLangGraph(page)
  await (await editTitle(page, '新研究')).fill('我的 Claude 对比')
  await titleDialog(page).getByRole('button', { name: '保存' }).click()
  await page.reload()
  await input(page).fill('首轮问题不能覆盖我的标题')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => backend.submissions.length).toBe(1)
  await expect(page.locator('h1')).toHaveText('我的 Claude 对比')
  await (await editTitle(page, '我的 Claude 对比')).fill('运行期间修改的标题')
  await titleDialog(page).getByRole('button', { name: '保存' }).click()
  backend.succeed()
  await expect
    .poll(async () => (await saved(page)).threads[0].live?.researches[0].status)
    .toBe('succeeded')
  await expect(page.locator('h1')).toHaveText('运行期间修改的标题')
  await page.reload()
  await expect(page.locator('h1')).toHaveText('运行期间修改的标题')
  expect(backend.submissions).toHaveLength(1)
  await input(page).fill('下一轮研究仍使用自定义标题')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => backend.submissions.length).toBe(2)
  await expect(page.locator('h1')).toHaveText('运行期间修改的标题')
})

test('explicitly saving the existing title also protects a mock conversation from automatic naming', async ({
  page,
}) => {
  const before = await saved(page)
  before.threads[0].source = 'mock'
  delete before.threads[0].live
  await seed(page, before)
  await editTitle(page, '新研究')
  await titleDialog(page).getByRole('button', { name: '保存' }).click()
  await page.reload()
  await input(page).fill('首次模拟问题不能覆盖明确保存的原标题')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect(page.locator('h1')).toHaveText('新研究')
  const after = await saved(page)
  expect(after.threads[0].titleEdited).toBe(true)
  expect(after.threads[0].runs.at(-1)?.prompt).toBe('首次模拟问题不能覆盖明确保存的原标题')
})

test('renaming preserves complete compressed history and its custom title marker across reload', async ({
  page,
}) => {
  const before = await saved(page)
  before.threads[1].draft = '完整大历史草稿：中文与🙂。'.repeat(30000)
  await seed(page, before)
  await (await editTitle(page, '新研究')).fill('大历史中的自定义标题')
  await titleDialog(page).getByRole('button', { name: '保存' }).click()
  expect(
    await page.evaluate(
      () => JSON.parse(localStorage.getItem('atlas-workspace:v1')!).storageFormat,
    ),
  ).toBe('thread-chunks-v1')
  await page.reload()
  expect(await saved(page)).toEqual({
    ...before,
    threads: [
      { ...before.threads[0], title: '大历史中的自定义标题', titleEdited: true },
      before.threads[1],
    ],
  })
  await input(page).fill('保存大历史之后的首次问题')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect(page.locator('h1')).toHaveText('大历史中的自定义标题')
})

for (const theme of ['light', 'dark'] as const) {
  test(`drawer renaming stays visible and returns focus in ${theme} theme`, async ({
    page,
  }, testInfo) => {
    await page.setViewportSize({ width: 320, height: 600 })
    const before = await saved(page)
    before.theme = theme
    await seed(page, before)
    await page.getByRole('button', { name: '打开最近对话' }).click()
    const drawer = page.getByRole('dialog', { name: '最近对话', exact: true })
    const target = drawer.getByRole('button', { name: 'AI 搜索的下一站', exact: true })
    await target.click({ button: 'right' })
    await menu(page).getByRole('menuitem', { name: '重命名标题' }).click()
    const titleInput = titleDialog(page).getByRole('textbox', { name: '对话标题' })
    await expect(titleInput).toBeFocused()
    const box = (await titleDialog(page).boundingBox())!
    expect(box.x).toBeGreaterThanOrEqual(8)
    expect(box.y).toBeGreaterThanOrEqual(8)
    expect(box.x + box.width).toBeLessThanOrEqual(312)
    expect(box.y + box.height).toBeLessThanOrEqual(592)
    await page.screenshot({ path: testInfo.outputPath('rename-title.png') })
    await page.keyboard.press('Escape')
    await expect(titleDialog(page)).toHaveCount(0)
    await expect(drawer).toBeVisible()
    await expect(target).toBeFocused()
    await target.click({ button: 'right' })
    await menu(page).getByRole('menuitem', { name: '重命名标题' }).click()
    await titleInput.fill('抽屉中修改的标题')
    await page.keyboard.press('Enter')
    await expect(drawer).toBeVisible()
    await expect(drawer.getByRole('button', { name: '抽屉中修改的标题' })).toBeFocused()
    await drawer.getByRole('button', { name: '关闭最近对话' }).click()
    await page.reload()
    expect((await saved(page)).threads[1].title).toBe('抽屉中修改的标题')
  })
}

test('renaming during playback persists only local history and keeps the recording read-only', async ({
  page,
}) => {
  const before = await saved(page)
  await page.getByRole('button', { name: '全流程演示', exact: true }).click()
  await page.getByRole('button', { name: '暂停演示', exact: true }).click()
  const recording = history(page).locator('.cw-thread[aria-current="page"]')
  await recording.click({ button: 'right' })
  await expect(menu(page)).toHaveCount(0)
  await (await editTitle(page, 'AI 搜索的下一站')).fill('我的本地示例')
  await page.evaluate(() => {
    const write = Storage.prototype.setItem
    Object.assign(window, { restorePlaybackStorage: () => (Storage.prototype.setItem = write) })
    Storage.prototype.setItem = () => {
      throw new DOMException('Storage blocked during playback', 'SecurityError')
    }
  })
  await titleDialog(page).getByRole('button', { name: '保存' }).click()
  await expect(titleDialog(page).getByRole('alert')).toContainText('标题未保存')
  await expect(titleDialog(page).getByRole('textbox', { name: '对话标题' })).toHaveValue(
    '我的本地示例',
  )
  await expect(page.getByLabel('演示数据来源')).toBeVisible()
  expect(await saved(page)).toEqual(before)
  await page.evaluate(() => {
    ;(window as unknown as { restorePlaybackStorage: () => void }).restorePlaybackStorage()
  })
  await titleDialog(page).getByRole('button', { name: '保存' }).click()
  await expect(page.getByLabel('演示数据来源')).toHaveCount(0)
  expect(await saved(page)).toEqual({
    ...before,
    threads: [
      before.threads[0],
      { ...before.threads[1], title: '我的本地示例', titleEdited: true },
    ],
  })
  await page.reload()
  await expect(history(page).getByRole('button', { name: '我的本地示例' })).toBeVisible()
})
