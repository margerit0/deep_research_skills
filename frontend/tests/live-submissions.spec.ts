import { expect, test } from '@playwright/test'
import type { Locator, Page } from '@playwright/test'
import { createHash } from 'node:crypto'
import type {
  GraphValues,
  LiveResearch,
  LiveThread,
  ReportEvent,
  SubmissionReceipt,
} from '../src/data/liveSchema'
import { reportScope } from '../src/data/reportEvents'
import { fakeLangGraph } from './langgraph-fixture'
import type { UsageSummary } from '../src/data/researchUsage'
import { mergeUsageSummary } from '../src/data/researchUsage'

async function managedBackend(page: Page) {
  const fake = await fakeLangGraph(page)
  fake.config.submission_recovery_version = 1
  const control = {
    loseSubmit: false,
    dropSubmit: false,
    conflict: false,
    loseRecovery: false,
    dropRecovery: false,
    interrupted: false,
    revise: false,
    generation: false,
    recoverable: true,
    wrongIdentity: false,
    unavailable: false,
    rejectRecoveryHash: false,
    node: 'final_report_generation' as 'final_report_generation' | 'clarify_with_user',
  }
  type Entry = {
    thread: string
    turn: string
    research: string
    text: string
    expected: string | null
    attempts: SubmissionReceipt['attempts']
    eventRunId: string
    checkpoint?: string
    snapshot?: GraphValues
  }
  const entries = new Map<string, Entry>()
  const tasks = new Map<string, NonNullable<SubmissionReceipt['tasks']>>()
  const posts: { turn: string; body: unknown }[] = []
  const recoveries: { id: string; body: unknown }[] = []
  const publications = new Map<
    string,
    Pick<SubmissionReceipt, 'usage_summary' | 'report_versions' | 'report_selection'>
  >()
  const checkpoint = crypto.randomUUID()
  function receipt(entry: Entry): SubmissionReceipt {
    const last = entry.attempts.at(-1)!
    const run = fake.runs.find((run) => run.run_id === last.run_id)!
    const missing = !fake.threads.has(entry.thread)
    if (run.status === 'success' && !entry.checkpoint) {
      entry.checkpoint = crypto.randomUUID()
      entry.snapshot = structuredClone(fake.states.get(entry.thread))
    }
    return {
      version: 1,
      configuration:
        entry.snapshot?.effective_config ?? fake.states.get(entry.thread)?.effective_config,
      thread_id: entry.thread,
      research_id: entry.research,
      turn_id: control.wrongIdentity ? 'another-turn' : entry.turn,
      attempt_id: last.attempt_id,
      run_id: run.run_id,
      event_run_id: entry.eventRunId,
      checkpoint_id: entry.checkpoint,
      status: missing
        ? 'blocked'
        : control.interrupted
          ? 'interrupted'
          : run.status === 'success'
            ? 'completed'
            : 'accepted',
      reason: missing
        ? 'thread_missing'
        : control.interrupted
          ? control.recoverable
            ? 'model_call_may_repeat'
            : 'research_node_not_resumable'
          : 'accepted',
      retry_allowed: false,
      tasks: tasks.get(entry.turn),
      attempts: entry.attempts,
      recovery:
        (control.interrupted || control.revise || control.generation) &&
        control.recoverable &&
        !missing
          ? {
              allowed: true,
              reason: control.generation
                ? 'retry_report_generation'
                : control.revise
                  ? 'revise_report'
                  : 'model_call_may_repeat',
              node: control.node,
              checkpoint_id: checkpoint,
              ...(publications.get(entry.turn)?.report_selection?.action_report_sha256
                ? {
                    report_sha256: publications.get(entry.turn)!.report_selection!
                      .action_report_sha256!,
                  }
                : {}),
            }
          : { allowed: false, reason: 'unavailable' },
      run,
      ...publications.get(entry.turn),
    }
  }
  await page.route(/\/api\/threads\/[^/]+\/state\/[^/]+$/, async (route) => {
    const path = new URL(route.request().url()).pathname
    const entry = [...entries.values()].find(
      (entry) => path === `/api/threads/${entry.thread}/state/${entry.checkpoint}`,
    )
    await route.fulfill(entry ? { json: { values: entry.snapshot, next: [] } } : { status: 404 })
  })
  await page.route(
    /\/api\/atlas\/threads\/([^/]+)\/submissions\/([^/]+)(?:\/recoveries\/([^/]+))?$/,
    async (route) => {
      const match = new URL(route.request().url()).pathname.match(
        /threads\/([^/]+)\/submissions\/([^/]+)(?:\/recoveries\/([^/]+))?$/,
      )!
      const [, thread, turn, recoveryId] = match
      const key = `${thread}/${turn}`
      const reply = (json: unknown, status = 200) => route.fulfill({ json, status })
      if (control.unavailable) return reply({}, 503)
      let entry = entries.get(key)
      if (route.request().method() === 'GET') {
        return entry
          ? reply(receipt(entry))
          : reply(
              { reason: fake.threads.has(thread) ? 'submission_unknown' : 'thread_missing' },
              404,
            )
      }
      const body = route.request().postDataJSON()
      if (recoveryId) {
        recoveries.push({ id: recoveryId, body })
        if (control.rejectRecoveryHash) return reply({ reason: 'recovery_report_changed' }, 409)
        if (control.dropRecovery) return route.abort()
        if (!entry) return reply({}, 404)
        if (!entry.attempts.some((attempt) => attempt.attempt_id === recoveryId)) {
          if ((!control.interrupted && !control.revise) || !control.recoverable)
            return reply({}, 409)
          const runId = crypto.randomUUID()
          entry.attempts.push({
            attempt_id: recoveryId,
            run_id: runId,
            kind: control.revise ? 'review' : 'resume',
          })
          control.revise = false
          fake.runs.push({
            run_id: runId,
            thread_id: thread,
            status: 'running',
            metadata: { atlas_research_id: entry.research, atlas_turn_id: turn },
          })
          control.interrupted = false
        }
        if (control.loseRecovery) return route.abort()
      } else {
        posts.push({ turn, body })
        if (control.dropSubmit) return route.abort()
        if (control.conflict) return reply({}, 409)
        if (!entry) {
          const runId = crypto.randomUUID()
          entry = {
            thread,
            turn,
            research: body.research_id,
            text: body.text,
            expected: body.expected_turn_id,
            attempts: [{ attempt_id: turn, run_id: runId, kind: 'submit' }],
            eventRunId: runId,
          }
          entries.set(key, entry)
          fake.runs.push({
            run_id: runId,
            thread_id: thread,
            status: 'running',
            metadata: { atlas_research_id: body.research_id, atlas_turn_id: turn },
          })
          fake.states.set(thread, {
            active_research_id: body.research_id,
            active_turn_id: turn,
            research_status: 'running',
            research_phase: 'clarify',
            effective_config: body.selection
              ? {
                  ...structuredClone(fake.config),
                  selection: body.selection,
                  models: Object.entries(body.selection.models as Record<string, string>).map(
                    ([role, id]) => ({
                      role,
                      config_id: id,
                      ...fake.config.catalog!.models.find((model) => model.id === id)!,
                    }),
                  ),
                }
              : structuredClone(fake.config),
            notes: [],
            sources: [],
            research_errors: [],
            final_report: '',
            report_research_id: '',
            messages: [{ id: turn, type: 'human', content: body.text }],
          })
        }
        if (control.loseSubmit) return route.abort()
      }
      return reply(receipt(entry!))
    },
  )
  function interrupt() {
    control.interrupted = true
    fake.change(
      {
        research_status: 'running',
        research_phase: 'writing',
        research_brief: '已确认的研究范围',
        notes: ['已确认的研究笔记'],
        sources: [{ title: '已确认来源', url: 'https://example.com/verified' }],
      },
      'running',
    )
  }
  return { ...fake, control, posts, recoveries, interrupt, tasks, publications }
}

const status = (page: Page) => page.getByTestId('live-status').last()
const note = (page: Page) => page.getByTestId('execution-recovery-note').last()
const refresh = (page: Page) => page.getByRole('button', { name: '刷新状态', exact: true }).click()
const cached = (page: Page): Promise<LiveThread> =>
  page.evaluate(async () => {
    const module = await import(`${location.origin}/src/data/workspaceStorage.ts`)
    const workspace = module.readWorkspace()
    return workspace.threads.find(
      (thread: { id: string }) => thread.id === workspace.activeThreadId,
    ).live
  })
const research = async (page: Page): Promise<LiveResearch> =>
  (await cached(page)).researches.at(-1)!
async function send(page: Page) {
  await page.goto('/')
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('需要提交确认的研究问题')
  await expect(page.getByRole('button', { name: '发送消息' })).toBeEnabled()
  await page.getByRole('button', { name: '发送消息' }).click()
}
async function prepared(page: Page) {
  const fake = await managedBackend(page)
  await send(page)
  await expect.poll(() => fake.runs.length).toBe(1)
  await expect
    .poll(async () => (await research(page)).turns.at(-1)?.runId)
    .toBe(fake.runs[0].run_id)
  fake.interrupt()
  await refresh(page)
  await expect(note(page)).toContainText('已完成的检索不会重跑')
  return fake
}

test('a verified complete local candidate hides a stale generation retry without changing its receipt', async ({
  page,
}) => {
  const fake = await managedBackend(page)
  await send(page)
  await expect.poll(() => fake.runs.length).toBe(1)
  const text = '# 已完整保存的报告\n\n已有材料支持这份完整稿。'
  const writingAttemptId = crypto.randomUUID()
  const sha256 = createHash('sha256').update(text).digest('hex')
  fake.control.generation = true
  fake.change({
    research_status: 'partial',
    research_phase: 'writing',
    notes: ['已有研究材料'],
    report_reviews: [
      {
        status: 'unavailable',
        writing_attempt_id: writingAttemptId,
        report_sha256: sha256,
        error_type: 'ReportReviewBudgetError',
      },
    ],
  })
  await refresh(page)
  await expect(page.getByRole('button', { name: '重试生成报告', exact: true })).toBeEnabled()

  const thread = await cached(page)
  const selected = thread.researches.at(-1)!
  const scope = reportScope(thread, selected)
  const base: ReportEvent = {
    version: 1,
    id: crypto.randomUUID(),
    thread_id: scope.threadId,
    research_id: scope.researchId,
    turn_id: scope.turnId,
    run_id: scope.runId,
    attempt_id: scope.attemptId,
    writing_attempt_id: writingAttemptId,
    sequence: 1,
    at: '2026-12-28T12:00:00Z',
    kind: 'started',
    offset: 0,
  }
  const offset = Buffer.byteLength(text)
  const events: ReportEvent[] = [
    base,
    { ...base, id: crypto.randomUUID(), sequence: 2, kind: 'delta', text },
    { ...base, id: crypto.randomUUID(), sequence: 3, kind: 'finished', offset, sha256 },
    { ...base, id: crypto.randomUUID(), sequence: 4, kind: 'failed', offset },
  ]
  await page.evaluate(
    async (stream) => {
      const storage = await import(`${location.origin}/src/data/workspaceStorage.ts`)
      const workspace = storage.readWorkspace()
      const selected = workspace.threads.find(
        (item: { id: string }) => item.id === workspace.activeThreadId,
      )
      selected.live.researches.at(-1).reportStreams = [stream]
      storage.writeWorkspace(workspace)
    },
    { ...scope, events, sequence: events.length, sealed: true },
  )
  await page.reload()
  await expect(page.getByTestId('live-report')).toContainText('已有材料支持这份完整稿')
  await expect(page.getByRole('button', { name: '重试生成报告', exact: true })).toHaveCount(0)
  await expect(note(page)).toContainText('完整报告已保留')
  const retained = await research(page)
  expect(retained.status).toBe('partial')
  expect(retained.report).toBe('')
  expect(retained.execution?.recovery).toMatchObject({
    allowed: true,
    reason: 'retry_report_generation',
  })
  expect(fake.posts).toHaveLength(1)
  expect(fake.recoveries).toHaveLength(0)
  expect(fake.runs).toHaveLength(1)
})

test('explicit revision reuses the accepted turn without a new submission', async ({ page }) => {
  const fake = await managedBackend(page)
  await send(page)
  await expect.poll(() => fake.runs.length).toBe(1)
  fake.control.revise = true
  fake.change({
    research_status: 'partial',
    research_phase: 'writing',
    notes: ['已保存的笔记'],
    report_reviews: [
      {
        status: 'completed',
        passed: false,
        writing_attempt_id: 'old',
        report_sha256: 'a'.repeat(64),
        issues: ['有一项日期缺少依据。'],
      },
    ],
  })
  await refresh(page)
  await expect(note(page)).toContainText('无需重新检索')
  await expect(page.getByTestId('report-review-notice')).toContainText('日期缺少依据')
  await page.reload()
  const revise = page.getByRole('button', { name: '修订报告', exact: true })
  await expect(revise).toBeEnabled()
  expect(fake.recoveries).toHaveLength(0)
  await revise.click()
  await expect.poll(() => fake.recoveries.length).toBe(1)
  expect(fake.recoveries[0].body).toMatchObject({ parent_run_id: fake.runs[0].run_id })
  expect(fake.recoveries[0].body).not.toHaveProperty('report_source_url')
  expect(fake.posts).toHaveLength(1)
  await expect.poll(() => fake.runs.length).toBe(2)
  fake.interrupt()
  await refresh(page)
  await expect(note(page)).toContainText('报告审核已中断')
  await expect(page.getByRole('button', { name: '继续审核报告', exact: true })).toBeEnabled()
  await page.reload()
  await expect(page.getByRole('button', { name: '继续审核报告', exact: true })).toBeEnabled()
  expect(fake.recoveries).toHaveLength(1)
})

test('scoping outbox reuses the saved start across a lost response and reload', async ({
  page,
}) => {
  const f = await managedBackend(page)
  f.config.scoping_proposal_version = 1
  f.control.loseSubmit = true
  await send(page)
  await expect.poll(async () => (await research(page))?.turns[0]?.runId).toBeTruthy()
  await page.reload()
  await expect(status(page)).toHaveAttribute('data-status', 'running')
  expect(f.posts).toHaveLength(1)
  expect(f.posts[0].body).toMatchObject({ scope: { action: 'start', version: 1 } })
})

for (const width of [1280, 360]) {
  test(`comparison directions: exact selection, readable origins and reload at ${width}px`, async ({ page }, info) => {
    const f = await managedBackend(page)
    f.config.scoping_proposal_version = 1
    f.config.scoping_display_version = 1
    await page.setViewportSize({ width, height: 962 })
    await send(page)
    await expect.poll(() => f.posts.length).toBe(1)
    const initial = await research(page)
    const turn = initial.turns[0].id
    const titles = ['产品定位与关系', '原生能力与使用方式', '并行协作与隔离', '使用成本与授权', '适用场景', '安全与权限']
    const proposal = { version: 1 as const, research_id: initial.id, proposal_turn_id: turn,
      status: 'ready' as const, objects: [], sources: [],
      directions: titles.map((title, i) => ({ id: `q-${i}`, title, checked: i < 5 })) }
    const display = { version: 1 as const, research_id: initial.id, proposal_turn_id: turn,
      questions: titles.map((title, i) => ({ id: `q-${i}`, title, text: `独立核对${title}涉及的条件和证据。`,
        origin: i < 5 ? 'recommended' as const : 'optional' as const, default_checked: i < 5,
        object_ids: [], conditions: [] })) }
    f.change({ research_status: 'awaiting_input', research_phase: 'clarify', scoping: proposal, scoping_display: display }, 'success')
    await refresh(page)
    let card = page.getByRole('region', { name: '研究范围提案' })
    await expect(card.getByText('已选 5 项')).toBeVisible()
    await expect(card.getByText('核心建议')).toHaveCount(5)
    await expect(card.getByText('可选扩展')).toHaveCount(1)
    const core = card.getByRole('checkbox', { name: titles[3], exact: true })
    await expect(core).toHaveAccessibleDescription(`独立核对${titles[3]}涉及的条件和证据。`)
    await core.uncheck()
    await card.getByRole('checkbox', { name: titles[5], exact: true }).check()
    await expect(card.getByText('已选 5 项')).toBeVisible()
    await page.reload()
    card = page.getByRole('region', { name: '研究范围提案' })
    await expect(card.getByRole('checkbox', { name: titles[3], exact: true })).not.toBeChecked()
    await expect(card.getByRole('checkbox', { name: titles[5], exact: true })).toBeChecked()
    await expect(card.getByText('核心建议')).toHaveCount(5)
    expect(f.posts).toHaveLength(1)
    expect(f.tasks.size).toBe(0)
    await card.screenshot({ path: info.outputPath(`comparison-directions-${width}.png`) })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await card.getByRole('button', { name: '确认并开始研究', exact: true }).click()
    await expect.poll(() => f.posts.length).toBe(2)
    expect(f.posts[1].body).toMatchObject({ scope: { version: 1, action: 'confirm', base_turn_id: turn,
      selection: { objects: {}, direction_ids: ['q-0', 'q-1', 'q-2', 'q-4', 'q-5'], custom_directions: [] } } })
    expect(f.recoveries).toHaveLength(0)
    await page.reload()
    expect(f.posts).toHaveLength(2)
  })
}

test('long research tasks show compact titles and load only the selected material', async ({
  page,
}) => {
  const fake = await managedBackend(page)
  await send(page)
  await expect.poll(() => fake.posts.length).toBe(1)
  const url = 'https://example.com/' + 'evidence'.repeat(35)
  const tasks = ['Claude Code', 'Orca'].map((name, index) => ({
    id: crypto.randomUUID(),
    topic: `研究对象：${name}（编程工具）。任务：${'核对定位、功能与价格。'.repeat(50)}\n${url}`,
    status: 'completed' as const,
    question: null,
    note: `**${name} 的研究结论**`,
    sources: Array.from({ length: 30 - index * 6 }, (_, i) => ({
      title: `来源 ${i}`,
      url: `${url}/${i}`,
    })),
    source_evidence: [{ url: `${url}/0`, text: `${name} 的原文` }],
  }))
  fake.tasks.set(fake.posts[0].turn, tasks)
  fake.change({ research_status: 'partial', research_phase: 'writing' })
  await refresh(page)
  const list = page.getByRole('list', { name: '研究任务' })
  const rows = list.getByTestId('research-task')
  await expect(rows).toHaveCount(2)
  await expect(list.getByRole('heading')).toHaveText(['Claude Code · 已完成', 'Orca · 已完成'])
  await expect(rows.first()).toContainText('已保存 30 个来源')
  await expect(list).not.toContainText('核对定位')
  await expect(list).not.toContainText('Claude Code 的研究结论')
  await expect(list).not.toContainText('Claude Code 的原文')
  const first = rows.first()
  const description = first.getByRole('button', { name: '任务说明' })
  await description.press('Enter')
  await expect(description).toHaveAttribute('aria-expanded', 'true')
  await expect(first).toContainText(tasks[0].topic)
  await expect(rows.last()).not.toContainText('核对定位')
  await rows.last().getByRole('button', { name: '任务说明' }).click()
  await first.getByRole('button', { name: '研究结论' }).click()
  await expect(first.getByText('Claude Code 的研究结论')).toBeVisible()
  await expect(first).not.toContainText('核对定位')
  await expect(rows.last()).toContainText(tasks[1].topic)
  await page.setViewportSize({ width: 320, height: 800 })
  const evidence = first.getByRole('button', { name: '来源原文' })
  await evidence.click()
  await expect(first.getByText('Claude Code 的原文')).toBeVisible()
  await expect(first.getByRole('link', { name: url })).toHaveAttribute('href', `${url}/0`)
  await expect(first).not.toContainText('Claude Code 的研究结论')
  expect(await list.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)
  await evidence.click()
  await expect(first).not.toContainText('Claude Code 的原文')
  expect(fake.posts).toHaveLength(1)
})

test('task inbox restores both researches and answers only the selected task', async ({ page }) => {
  const fake = await managedBackend(page)
  const taskA = crypto.randomUUID()
  const taskB = crypto.randomUUID()
  await page.goto('/')
  const composer = page.getByRole('textbox', { name: '研究问题或补充要求' })
  for (const [index, task] of [taskA, taskB].entries()) {
    await composer.fill(`研究 ${index + 1}`)
    await page.getByRole('button', { name: '发送消息' }).click()
    await expect.poll(() => fake.posts.length).toBe(index + 1)
    fake.tasks.set(fake.posts[index].turn, [
      {
        id: task,
        topic: `任务 ${index + 1}`,
        status: 'awaiting_input',
        question: `问题 ${index + 1}`,
        note: null,
        sources: [],
        source_evidence: [],
      },
    ])
    fake.clarify()
    await refresh(page)
    await expect(page.getByTestId('research-task')).toHaveText(new RegExp(`问题 ${index + 1}`))
    if (index === 0) await page.getByRole('button', { name: '新研究', exact: true }).click()
  }
  await page.getByRole('button', { name: '研究 1', exact: true }).click()

  await page.reload()
  await page.getByRole('button', { name: /收件箱/ }).click()
  const inbox = page.getByRole('dialog', { name: '任务收件箱' })
  await expect(inbox.getByRole('link', { name: /任务 1.*研究 1/ })).toBeVisible()
  await inbox.getByRole('link', { name: /任务 2.*研究 2/ }).click()
  const detail = page.getByRole('dialog', { name: '任务详情' })
  await expect(detail.getByText('问题 2')).toBeVisible()
  await detail.getByRole('textbox', { name: '给此任务的补答' }).fill('只回答第二项')
  await detail.getByRole('button', { name: '提交补答' }).click()
  await expect.poll(() => fake.posts.length).toBe(3)
  expect(fake.posts[2].body).toMatchObject({
    research_id: (fake.posts[1].body as { research_id: string }).research_id,
    expected_turn_id: fake.posts[1].turn,
    task_id: taskB,
    text: '只回答第二项',
  })
  expect(fake.runs.map((run) => run.thread_id)).toEqual([
    fake.runs[0].thread_id,
    fake.runs[1].thread_id,
    fake.runs[1].thread_id,
  ])
  const url = 'https://example.com/task-b'
  fake.tasks.set(fake.posts[2].turn, [
    {
      id: taskB,
      topic: '任务 2',
      status: 'completed',
      question: null,
      note: '第二项的独立结论',
      sources: [{ title: '第二项来源', url }],
      source_evidence: [{ url, text: '第二项的来源原文' }],
    },
  ])
  fake.succeed()
  await expect(detail.getByText('第二项的独立结论')).toBeVisible()
  await expect(detail.getByRole('link', { name: '第二项来源' })).toHaveAttribute('href', url)
  await detail.getByText('查看原文').click()
  await expect(detail.getByText('第二项的来源原文')).toBeVisible()
  await page.reload()
  await expect(detail.getByText('第二项的独立结论')).toBeVisible()
  await detail.getByRole('link', { name: '返回收件箱' }).click()
  await expect(inbox.getByRole('link', { name: /任务 1.*等你回答/ })).toBeVisible()
})

async function configurable(page: Page) {
  const fake = await managedBackend(page)
  fake.config.configuration_version = 1
  fake.config.catalog = {
    defaults: Object.fromEntries(fake.config.models.map((model) => [model.role, 'model-a'])),
    models: ['a', 'b'].map((id) => ({
      id: `model-${id}`,
      model: `fixture-${id}`,
      provider: 'openai',
      max_tokens: null,
    })),
    skills: ['academic-research', 'product-comparison'].map((name) => ({
      name,
      description: `方法论 ${name}`,
    })),
  }
  return fake
}

test('balanced preset changes only eligible revisions before submission', async ({ page }) => {
  const fake = await configurable(page)
  fake.config.catalog!.balanced = { 'model-a': { RESEARCHER: 'model-b' } }
  fake.config.catalog!.efforts = { 'model-a': 'xhigh', 'model-b': 'medium' }
  await page.goto('/')
  await page.getByRole('button', { name: '查看后端模型' }).click()
  await page.getByRole('button', { name: /分角色平衡/ }).click()
  await expect(page.getByRole('combobox', { name: '研究员模型', exact: true })).toHaveValue(
    'model-b',
  )
  await expect(page.getByRole('combobox', { name: '最终报告模型' })).toHaveValue('model-a')
  expect(fake.posts).toHaveLength(0)
})

for (const action of ['恢复此任务', '用已有材料继续']) {
  test(`paused task requires an explicit action · ${action}`, async ({ page }) => {
    const fake = await managedBackend(page)
    await send(page)
    await expect.poll(() => fake.posts.length).toBe(1)
    const id = crypto.randomUUID()
    fake.tasks.set(fake.posts[0].turn, [
      {
        id,
        topic: '核对各版本的使用限制和成本。' + '核查官方定价与限制的范围。'.repeat(20),
        status: 'awaiting_input',
        recovery: 'decision',
        question: '模型暂时不可用',
        note: null,
        sources: [],
        source_evidence: [],
      },
    ])
    fake.clarify()
    await refresh(page)
    const row = page.getByTestId('research-task')
    await expect(row.getByRole('heading')).toContainText('核对各版本的使用限制和成本。')
    await expect(row).toContainText('覆盖缺口 · 等待恢复')
    await expect(row.getByText('模型暂时不可用')).toBeVisible()
    await expect(row.getByRole('button', { name: '任务说明' })).toHaveAttribute(
      'aria-expanded',
      'false',
    )
    await row.getByRole('link', { name: '打开任务' }).click()
    const detail = page.getByRole('dialog', { name: '任务详情' })
    await expect(detail.getByRole('textbox')).toHaveCount(0)
    await detail.getByRole('button', { name: action }).click()
    await expect.poll(() => fake.posts.length).toBe(2)
    expect(fake.posts[1].body).toMatchObject({
      task_id: id,
      text: action,
      expected_turn_id: fake.posts[0].turn,
    })
  })
}

async function choose(page: Page) {
  await page.getByRole('button', { name: '查看后端模型' }).click()
  await page.getByRole('combobox', { name: '研究员模型', exact: true }).selectOption('model-b')
  await page.getByRole('combobox', { name: '最终报告模型' }).selectOption('model-b')
  await page.getByRole('combobox', { name: '最终报告模型' }).press('Escape')
  await expect(page.getByRole('button', { name: '查看后端模型' })).toBeFocused()
  await page.getByRole('button', { name: '配置 Skills 允许集合' }).click()
  await page.getByRole('checkbox', { name: '自动 · 全部可用' }).uncheck()
  await page.getByRole('checkbox', { name: 'academic-research' }).check()
  await page.getByRole('checkbox', { name: 'academic-research' }).press('Escape')
}

async function tavilyBackend(page: Page, available = true) {
  const fake = await configurable(page)
  fake.config.catalog!.tavily_providers = [
    { id: 'official', label: '官方', available: true },
    { id: 'ivanli', label: '第三方 · Ivanli', available },
  ]
  return fake
}
const tavilyButton = (page: Page) => page.getByRole('button', { name: '选择Tavily 供应商' })

async function budgetBackend(page: Page) {
  const fake = await configurable(page)
  fake.config.catalog!.research_budget_policy_version = 1
  fake.config.catalog!.default_research_budget_profile = 'standard'
  fake.config.catalog!.research_budget_profiles = [
    {
      id: 'quick',
      label: '快速',
      query_limit: 12,
      summary_limit: 10,
      supervisor_limit: 3,
      source_target: 20,
    },
    {
      id: 'standard',
      label: '标准',
      query_limit: 24,
      summary_limit: 24,
      supervisor_limit: 4,
      source_target: 45,
    },
    {
      id: 'deep',
      label: '深度',
      query_limit: 40,
      summary_limit: 50,
      supervisor_limit: 6,
      source_target: 80,
    },
  ].map((profile) => ({ ...profile, version: 1 })) as NonNullable<
    NonNullable<typeof fake.config.catalog>['research_budget_profiles']
  >
  return fake
}

test('budget: standard is negotiated and displays hard limits at 320px', async ({ page }) => {
  const fake = await budgetBackend(page)
  await page.setViewportSize({ width: 320, height: 900 })
  await page.goto('/')
  await page.getByRole('button', { name: '查看后端模型' }).click()
  await expect(page.getByRole('combobox', { name: '研究预算档位' })).toHaveValue('standard')
  await expect(page.getByTestId('budget-profile-limits')).toContainText(
    '24 次新查询、24 次摘要请求、4 轮',
  )
  await expect(page.getByTestId('budget-profile-limits')).toContainText('目标 45 个')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(
    true,
  )
  await page.getByRole('combobox', { name: '研究预算档位' }).press('Escape')
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('预算默认测试')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => fake.posts.length).toBe(1)
  expect(fake.posts[0].body).toMatchObject({ selection: { research_budget_profile: 'standard' } })
  expect((fake.posts[0].body as { selection: object }).selection).not.toHaveProperty('query_limit')
})

test('budget: an accepted profile survives clarification, changed defaults and reload', async ({
  page,
}) => {
  const fake = await budgetBackend(page)
  await page.goto('/')
  await page.getByRole('button', { name: '查看后端模型' }).click()
  await page.getByRole('combobox', { name: '研究预算档位' }).selectOption('deep')
  await page.getByRole('combobox', { name: '研究预算档位' }).press('Escape')
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('按深度研究')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => fake.runs.length).toBe(1)
  fake.clarify()
  await refresh(page)
  await expect(status(page)).toHaveAttribute('data-status', 'awaiting_input')
  fake.config.catalog!.default_research_budget_profile = 'quick'
  await page.reload()
  await page.getByRole('button', { name: '查看后端模型' }).click()
  await expect(page.getByRole('combobox', { name: '研究预算档位' })).toHaveValue('deep')
  await expect(page.getByRole('combobox', { name: '研究预算档位' })).toBeDisabled()
  await page.getByRole('combobox', { name: '研究预算档位' }).press('Escape')
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('继续原研究范围')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => fake.posts.length).toBe(2)
  expect(fake.posts[1].body).toMatchObject({ selection: { research_budget_profile: 'deep' } })
})

test('budget: an older service receives no budget field', async ({ page }) => {
  const fake = await configurable(page)
  await send(page)
  await expect.poll(() => fake.posts.length).toBe(1)
  expect((fake.posts[0].body as { selection: object }).selection).not.toHaveProperty(
    'research_budget_profile',
  )
  await page.getByRole('button', { name: '查看后端模型' }).click()
  await expect(page.getByRole('combobox', { name: '研究预算档位' })).toHaveCount(0)
})

test('budget: an unsupported policy version keeps existing controls without promising a profile', async ({
  page,
}) => {
  const fake = await budgetBackend(page)
  fake.config.catalog!.research_budget_policy_version = 2
  await send(page)
  await expect.poll(() => fake.posts.length).toBe(1)
  expect((fake.posts[0].body as { selection: object }).selection).not.toHaveProperty(
    'research_budget_profile',
  )
  await page.getByRole('button', { name: '查看后端模型' }).click()
  await expect(page.getByRole('combobox', { name: '研究员模型', exact: true })).toBeVisible()
  await expect(page.getByRole('combobox', { name: '研究预算档位' })).toHaveCount(0)
})

test('budget: a historical submission without a policy never acquires the upgraded default', async ({
  page,
}) => {
  const fake = await configurable(page)
  await send(page)
  await expect.poll(() => fake.runs.length).toBe(1)
  fake.clarify()
  await refresh(page)
  await expect(status(page)).toHaveAttribute('data-status', 'awaiting_input')
  fake.config.catalog!.research_budget_policy_version = 1
  fake.config.catalog!.default_research_budget_profile = 'standard'
  fake.config.catalog!.research_budget_profiles = [
    {
      version: 1,
      id: 'standard',
      label: '标准',
      query_limit: 24,
      summary_limit: 24,
      supervisor_limit: 4,
      source_target: 45,
    },
  ]
  await page.reload()
  await page.getByRole('button', { name: '查看后端模型' }).click()
  await expect(page.getByRole('combobox', { name: '研究员模型', exact: true })).toBeDisabled()
  await expect(page.getByRole('combobox', { name: '研究预算档位' })).toHaveCount(0)
  expect((await research(page)).config.research_budget).toBeUndefined()
  expect((await research(page)).config.selection?.research_budget_profile).toBeUndefined()
  expect(fake.posts).toHaveLength(1)
})

function usageFixture(researchId: string, runId: string, reviews = 20): UsageSummary {
  const totals = {
    model_requests: reviews + 1,
    search_requests: 0,
    new_queries: 0,
    retries: 1,
    corrections: 0,
    fallbacks: 0,
    local_reuse: 5,
    original_reads: 0,
    failed_requests: 1,
    unknown_requests: 0,
    input_tokens: 1000,
    output_tokens: 200,
    total_tokens: 1200,
    cache_read_tokens: 400,
    reasoning_tokens: 50,
  }
  const costs = {
    actual: [],
    estimated: [{ currency: 'TEST', amount: '2.4', requests: 1, rate_versions: ['fictional-v1'] }],
    unknown_requests: reviews,
  }
  return {
    version: 1,
    as_of: 10,
    research_id: researchId,
    run_id: runId,
    budget: {
      version: 1,
      profile: 'standard',
      stage: 'cross_check',
      query_limit: 24,
      summary_limit: 24,
      supervisor_limit: 4,
      source_target: 45,
      queries: { used: 24, reserved: 0, remaining: 0 },
      summaries: { used: 20, reserved: 1, remaining: 3 },
      supervisor: { used: 4, reserved: 0, remaining: 0 },
      reason: 'query_limit',
    },
    run_totals: totals,
    research_totals: {
      ...totals,
      model_requests: 196 + reviews + 1,
      search_requests: 36,
      new_queries: 36,
    },
    by_stage: [
      { phase: 'revision', operation: 'review', totals: { ...totals, model_requests: reviews } },
      { phase: 'revision', operation: 'writing', totals: { ...totals, model_requests: 1 } },
    ],
    coverage: {
      complete: false,
      requests_observed: reviews + 1,
      token_complete_requests: 1,
      token_incomplete_requests: reviews,
      unknown_dispatches: 0,
      hidden_retry_requests: 0,
    },
    costs: { run: structuredClone(costs), research: structuredClone(costs) },
  }
}

for (const reviews of [20, 42])
  test(`usage: revision ${reviews} counts stay separate from research totals and late actual cost`, async ({
    page,
  }) => {
    const fake = await managedBackend(page)
    await send(page)
    await expect.poll(() => fake.runs.length).toBe(1)
    const run = fake.runs[0]
    const turn = String(run.metadata.atlas_turn_id)
    const summary = usageFixture(String(run.metadata.atlas_research_id), run.run_id, reviews)
    fake.publications.set(turn, { usage_summary: summary })
    fake.change(
      { research_status: 'partial', notes: ['保存的研究材料'], usage_summary: summary },
      'success',
    )
    await refresh(page)
    const panel = page.getByTestId('research-usage')
    await panel.locator('summary').first().click()
    await expect(
      panel.locator('.cw-usage-totals').getByText(String(reviews + 1), { exact: true }),
    ).toBeVisible()
    await expect(panel).toContainText('TEST 2.4')
    await expect(panel).toContainText('记录不全')
    await expect(panel).toContainText('已知总 Token')
    await expect(panel).toContainText('1,200')
    await panel.getByRole('button', { name: '整项研究' }).click()
    await expect(
      panel.locator('.cw-usage-totals').getByText(String(196 + reviews + 1), { exact: true }),
    ).toBeVisible()
    const late = structuredClone(summary)
    late.as_of = 11
    late.costs.run.actual = [{ currency: 'TEST', amount: '2.1', requests: 1 }]
    late.costs.run.estimated = []
    fake.publications.set(turn, { usage_summary: late })
    await refresh(page)
    await panel.getByRole('button', { name: '本次运行' }).click()
    await expect(panel).toContainText('TEST 2.1')
    await expect(panel).not.toContainText('TEST 2.4')
    await refresh(page)
    await expect(
      panel.locator('.cw-usage-totals').getByText(String(reviews + 1), { exact: true }),
    ).toBeVisible()
    expect(fake.runs).toHaveLength(1)
    expect(fake.posts).toHaveLength(1)
  })

test('usage: snapshots reject lower watermarks and another research without filling unknown tokens', () => {
  const current = usageFixture('study-a', 'run-a')
  current.run_totals.input_tokens = null
  const stale = { ...current, as_of: 9 }
  const foreign = { ...current, as_of: 100, research_id: 'study-b' }
  expect(mergeUsageSummary(current, stale, 'study-a', 'run-a')).toBe(current)
  expect(mergeUsageSummary(current, foreign, 'study-a', 'run-a')).toBe(current)
  expect(mergeUsageSummary(undefined, foreign, 'study-a', 'run-a')).toBeUndefined()
  expect(mergeUsageSummary(current, stale, 'study-a', 'run-a')?.run_totals.input_tokens).toBeNull()
})

async function versionBackend(page: Page, single = false) {
  const fake = await managedBackend(page)
  await send(page)
  await expect.poll(() => fake.runs.length).toBe(1)
  const run = fake.runs[0]
  const turn = String(run.metadata.atlas_turn_id)
  const researchId = String(run.metadata.atlas_research_id)
  const source = { title: '离线版本证据', url: 'https://example.com/version-evidence' }
  const hash = (text: string) => createHash('sha256').update(text).digest('hex')
  const make = (changed: boolean) => {
    const title = changed ? '最新尝试' : '默认保留稿'
    const lines = Array.from(
      { length: 86 },
      (_, index) =>
        `第 ${index + 1} 项保留用户方向和适用限定${changed && index < 10 ? '，已局部修改' : ''} [1]。`,
    )
    const text = `# ${title}\n\n${lines.join('\n\n')}\n\n## 来源\n\n[1] ${source.url}`
    const pending = Array.from(
      { length: changed ? 18 : 20 },
      (_, index) => index + (changed ? 69 : 67),
    )
    const verified = Array.from({ length: changed ? 68 : 66 }, (_, index) => index + 1)
    const globals = Array.from({ length: changed ? 3 : 2 }, (_, index) => ({
      claim_id: 0,
      message: `整稿条件 ${index + 1} 仍需核对`,
    }))
    const writing = crypto.randomUUID()
    const review = {
      status: 'completed' as const,
      passed: false as const,
      writing_attempt_id: writing,
      report_sha256: hash(text),
      claim_parser_version: 2,
      claim_context_version: 1,
      claim_locations: lines.map((line) => {
        const start = text.indexOf(line)
        return {
          start: [...text.slice(0, start)].length,
          end: [...text.slice(0, start + line.length)].length,
          sha256: hash(line),
        }
      }),
      issues: pending.slice(0, 12).map((id) => `第 ${id} 项条件尚待核实`),
      issue_claim_ids: pending.slice(0, 12),
      verification_summary: {
        version: 1 as const,
        eligible_ids: Array.from({ length: 86 }, (_, index) => index + 1),
        verified_ids: verified,
        pending_ids: pending,
        findings: [
          ...pending.map((id) => ({ claim_id: id, message: `第 ${id} 项条件尚待核实` })),
          ...globals,
        ],
      },
    }
    return {
      version_id: hash(text),
      report_sha256: hash(text),
      parent_report_sha256: null as string | null,
      research_id: researchId,
      run_id: run.run_id,
      turn_id: turn,
      attempt_id: turn,
      writing_attempt_id: writing,
      complete: true as const,
      text,
      review,
    }
  }
  const previous = make(false),
    latest = make(true)
  latest.parent_report_sha256 = previous.report_sha256
  const progress = {
    version: 1 as const,
    comparable: false,
    modified_ids: Array.from({ length: 10 }, (_, index) => index + 1),
    reused_ids: Array.from({ length: 50 }, (_, index) => index + 11),
    pending_ids: Array.from({ length: 18 }, (_, index) => index + 69),
    deferred_ids: [18, 68, 80],
    resolved_issue_ids: [],
    new_issue_ids: [],
    unmatched_issue_ids: ['unmatched-condition'],
    blocking_before: 22,
    blocking_after: 21,
  }
  const versions: NonNullable<SubmissionReceipt['report_versions']> = [
    ...(single ? [] : [previous]),
    { ...latest, revision_progress: progress },
  ]
  const selection = {
    version: 1 as const,
    preferred_report_sha256: single ? latest.report_sha256 : previous.report_sha256,
    latest_report_sha256: latest.report_sha256,
    action_report_sha256: latest.report_sha256,
    reason: single ? 'first_complete_report' : 'comparison_unavailable',
    stop_reason: single ? null : 'needs_evidence',
  }
  fake.publications.set(turn, { report_versions: versions, report_selection: selection })
  fake.control.revise = true
  fake.change(
    {
      research_status: 'partial',
      research_phase: 'writing',
      notes: ['保留两个版本的研究笔记'],
      sources: [source],
      report_versions: versions,
      report_selection: selection,
      report_reviews: single ? [latest.review] : [previous.review, latest.review],
    },
    'success',
  )
  await refresh(page)
  await expect(page.getByTestId('live-report')).toContainText(single ? '最新尝试' : '默认保留稿')
  return { fake, previous, latest, versions, selection, run, turn }
}

async function saveVersionScreenshot(panel: Locator, filename: string) {
  const directory = process.env.ATLAS_UI_SCREENSHOT_DIR
  if (!directory) return
  // Saving the reading choice can remount the card during screenshot capture.
  await expect(async () => {
    await panel.screenshot({ path: `${directory}/${filename}`, animations: 'disabled' })
  }).toPass({ timeout: 5000 })
}

for (const { width, theme } of [
  { width: 1440, theme: 'light' },
  { width: 320, theme: 'light' },
  { width: 320, theme: 'dark' },
] as const)
  test(`versions: reading and exporting preserve the selected body's review at ${width}px in ${theme}`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.emulateMedia({ colorScheme: theme })
    const { fake, previous, latest } = await versionBackend(page)
    const card = page.getByTestId('live-report')
    const panel = card.getByTestId('report-versions')
    await expect(panel.getByRole('heading', { name: '报告版本', exact: true })).toBeVisible()
    await expect(panel.locator('.cw-version-tag[data-tone="preferred"]')).toHaveText('默认保留')
    await expect(panel.locator('.cw-version-tag[data-tone="readonly"]')).toBeVisible()
    await expect(panel.locator('.cw-version-metrics')).toHaveCount(0)
    await saveVersionScreenshot(panel, `report-version-card-${theme}-${width}-retained.png`)
    await expect(page.getByRole('button', { name: '修订报告', exact: true })).toHaveCount(0)
    await page.getByRole('combobox', { name: '阅读报告版本' }).selectOption(latest.report_sha256)
    await expect(card).toContainText('最新尝试')
    await expect(card).toContainText('已核验 68 项 · 待核实 18 项')
    await expect(panel.locator('.cw-version-tag[data-tone="preferred"]')).toHaveCount(0)
    await expect(panel.locator('.cw-version-tag[data-tone="readonly"]')).toHaveCount(0)
    await expect(panel.locator('.cw-version-tags')).toHaveText('最新尝试')
    for (const [metric, value] of [
      ['modified', '10 处'],
      ['reused', '50 项'],
      ['pending', '18 项'],
      ['deferred', '3 处'],
    ]) {
      const item = panel.locator(`[data-metric="${metric}"] dd`)
      await expect(item).toBeVisible()
      await expect(item).toHaveText(value)
    }
    const details = card.getByTestId('revision-progress')
    await expect(details).not.toHaveAttribute('open', '')
    await expect(panel.getByText(/^修改位置：/)).toBeHidden()
    await expect(card).toContainText('跨稿问题尚不可可靠比较')
    await saveVersionScreenshot(panel, `report-version-card-${theme}-${width}-latest.png`)
    await details.locator('summary').focus()
    await expect(details.locator('summary')).toBeFocused()
    await details.locator('summary').press('Enter')
    await expect(details).toHaveAttribute('open', '')
    await expect(panel.getByText(/^修改位置：/)).toBeVisible()
    await expect(card).not.toContainText('确认解决 2')
    await expect(card).toContainText('完整阻断：22 → 21')
    await details.locator('summary').press('Space')
    await expect(details).not.toHaveAttribute('open', '')
    await expect(panel.getByText(/^修改位置：/)).toBeHidden()
    await expect(panel.locator('[data-metric="pending"] dd')).toBeVisible()
    await expect(page.getByRole('button', { name: '修订报告', exact: true })).toBeVisible()
    const downloadPromise = page.waitForEvent('download')
    await card.getByRole('button', { name: '下载 Markdown' }).click()
    const download = await downloadPromise
    const stream = await download.createReadStream()
    let exported = ''
    for await (const part of stream!) exported += part.toString()
    expect(exported).toContain(latest.text)
    expect(exported).toContain('核验提示')
    expect(exported).not.toContain(previous.text)
    await refresh(page)
    await expect(card).toContainText('最新尝试')
    await page.reload()
    await expect(page.getByRole('combobox', { name: '阅读报告版本' })).toHaveValue(
      latest.report_sha256,
    )
    await page.getByRole('combobox', { name: '阅读报告版本' }).selectOption(previous.report_sha256)
    await expect(card).toContainText('默认保留稿')
    await expect(card).toContainText('已核验 66 项 · 待核实 20 项')
    await expect(panel.locator('.cw-version-metrics')).toHaveCount(0)
    await expect(panel.locator('.cw-version-tag[data-tone="preferred"]')).toBeVisible()
    await expect(panel.locator('.cw-version-tag[data-tone="readonly"]')).toBeVisible()
    await expect(page.getByRole('button', { name: '修订报告', exact: true })).toHaveCount(0)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(
      true,
    )
    expect(fake.runs).toHaveLength(1)
    expect(fake.posts).toHaveLength(1)
    expect(fake.recoveries).toHaveLength(0)
  })

test('versions: a single complete manuscript keeps its revision summary without a selector', async ({
  page,
}) => {
  const { fake } = await versionBackend(page, true)
  const panel = page.getByTestId('report-versions')
  await expect(panel.getByRole('heading', { name: '报告版本', exact: true })).toBeVisible()
  await expect(panel.getByText('共 1 版', { exact: true })).toBeVisible()
  await expect(panel.getByText('第 1 版', { exact: true })).toBeVisible()
  await expect(panel.getByRole('combobox', { name: '阅读报告版本' })).toHaveCount(0)
  await expect(panel.locator('.cw-version-tag[data-tone="preferred"]')).toHaveText('默认保留')
  await expect(panel.locator('[data-metric="pending"] dd')).toHaveText('18 项')
  await expect(panel.getByTestId('revision-progress')).not.toHaveAttribute('open', '')
  expect(fake.runs).toHaveLength(1)
  expect(fake.posts).toHaveLength(1)
  expect(fake.recoveries).toHaveLength(0)
})

test('versions: explicit recovery submits and preserves the manually selected action hash', async ({ page }) => {
  const { fake, latest } = await versionBackend(page)
  await page.getByRole('button', { name: '切换到可操作版本' }).click()
  await page.getByRole('button', { name: '修订报告', exact: true }).click()
  await expect.poll(() => fake.recoveries.length).toBe(1)
  expect(fake.recoveries[0].body).toMatchObject({ report_sha256: latest.report_sha256 })
  expect(fake.runs).toHaveLength(2)
  await expect.poll(async () => (await research(page)).selectedReportSha256).toBe(latest.report_sha256)
  expect((await research(page)).selectedReportSource).toBe('user')
  await refresh(page)
  expect((await research(page)).selectedReportSha256).toBe(latest.report_sha256)
  await page.reload()
  expect((await research(page)).selectedReportSha256).toBe(latest.report_sha256)
  expect(fake.recoveries).toHaveLength(1)
})

test('versions: a backend preferred-version update keeps the manuscript already being read', async ({
  page,
}) => {
  const { fake, previous, latest, versions, selection, turn } = await versionBackend(page)
  await expect
    .poll(async () => (await research(page)).selectedReportSha256)
    .toBe(previous.report_sha256)
  fake.publications.set(turn, {
    report_versions: versions,
    report_selection: {
      ...selection,
      preferred_report_sha256: latest.report_sha256,
      reason: 'verified_improvement',
    },
  })
  await refresh(page)
  await expect(page.getByTestId('live-report')).toContainText('默认保留稿')
  await expect(page.getByRole('combobox', { name: '阅读报告版本' })).toHaveValue(
    previous.report_sha256,
  )
  expect(fake.recoveries).toHaveLength(0)
})

test('versions: unavailable verification never becomes zero unresolved issues', async ({
  page,
}) => {
  const { fake, latest, versions, selection, turn } = await versionBackend(page)
  const incomplete = versions.map((version) =>
    version.report_sha256 !== latest.report_sha256
      ? version
      : {
          ...version,
          review: {
            status: 'unavailable' as const,
            writing_attempt_id: version.writing_attempt_id,
            report_sha256: version.report_sha256,
            error_type: 'ReportReviewBudgetError' as const,
          },
          revision_progress: {
            ...version.revision_progress!,
            pending_ids: [],
            blocking_after: null,
          },
        },
  )
  fake.publications.set(turn, { report_versions: incomplete, report_selection: selection })
  await refresh(page)
  await page.getByRole('combobox', { name: '阅读报告版本' }).selectOption(latest.report_sha256)
  const card = page.getByTestId('live-report')
  await expect(card).toContainText('核验暂未完成')
  const pending = card.getByTestId('report-versions').locator('[data-metric="pending"]')
  await expect(pending).toBeVisible()
  await expect(pending.locator('dd')).toHaveText('数量未确认')
  await expect(pending.locator('strong')).toHaveCount(0)
  await expect(card.getByTestId('revision-progress')).not.toHaveAttribute('open', '')
  expect(fake.recoveries).toHaveLength(0)
})

test('versions: a server-side parent race rejects the request without leaving a retrying write', async ({
  page,
}) => {
  const { fake, latest } = await versionBackend(page)
  await page.getByRole('combobox', { name: '阅读报告版本' }).selectOption(latest.report_sha256)
  fake.control.rejectRecoveryHash = true
  await page.getByRole('button', { name: '修订报告', exact: true }).click()
  await expect.poll(() => fake.recoveries.length).toBe(1)
  await expect
    .poll(async () => (await research(page)).turns.at(-1)?.recoveryRequest)
    .toBeUndefined()
  expect(fake.runs).toHaveLength(1)
})

test('versions: a second page changing the action parent only reconciles the stale click', async ({
  page,
}) => {
  const { fake, latest, previous, turn, versions, selection } = await versionBackend(page)
  await page.getByRole('combobox', { name: '阅读报告版本' }).selectOption(latest.report_sha256)
  await expect(page.getByRole('button', { name: '修订报告', exact: true })).toBeVisible()
  fake.publications.set(turn, {
    report_versions: versions,
    report_selection: { ...selection, action_report_sha256: previous.report_sha256 },
  })
  await page.getByRole('button', { name: '修订报告', exact: true }).click()
  await expect(page.getByRole('button', { name: '修订报告', exact: true })).toHaveCount(0)
  expect(fake.recoveries).toHaveLength(0)
  expect(fake.runs).toHaveLength(1)
})

test('versions repair: an accepted report command resumes its current checkpoint while reading the retained parent', async ({
  page,
}) => {
  const { fake, previous, latest, versions, selection, turn } = await versionBackend(page)
  await page.getByRole('button', { name: '切换到可操作版本' }).click()
  await page.getByRole('button', { name: '修订报告', exact: true }).click()
  await expect.poll(() => fake.runs.length).toBe(2)
  fake.interrupt()
  fake.change({}, 'error')
  fake.publications.set(turn, {
    report_versions: versions,
    report_selection: { ...selection, action_report_sha256: null },
  })
  await refresh(page)
  await expect(page.getByRole('button', { name: '继续审核报告', exact: true })).toBeEnabled()
  await page.getByRole('combobox', { name: '阅读报告版本' }).selectOption(previous.report_sha256)
  await page.reload()
  const resume = page.getByRole('button', { name: '继续审核报告', exact: true })
  await expect(resume).toBeEnabled()
  await expect(page.getByTestId('live-report')).toContainText('默认保留稿')
  expect(fake.runs).toHaveLength(2)
  expect(fake.recoveries).toHaveLength(1)
  const before = await research(page)
  await resume.click()
  await expect.poll(() => fake.recoveries.length).toBe(2)
  expect(fake.recoveries[1].body).toMatchObject({
    parent_run_id: fake.runs[1].run_id,
    checkpoint_id: before.execution!.recovery.checkpoint_id,
  })
  expect(before.execution!.recovery.node).toBe('final_report_generation')
  expect(fake.recoveries[1].body).not.toHaveProperty('report_sha256')
  expect(fake.recoveries[0].body).toMatchObject({ report_sha256: latest.report_sha256 })
  expect(fake.posts).toHaveLength(1)
  expect(fake.runs).toHaveLength(3)
  expect((await research(page)).turns.at(-1)!.id).toBe(turn)
})

for (const selectionState of ['null', 'missing'] as const)
  test(`versions repair: a fresh ${selectionState} action SHA rejects a new explicit revision`, async ({
    page,
  }) => {
    const { fake, latest, versions, selection, turn } = await versionBackend(page)
    await page.getByRole('combobox', { name: '阅读报告版本' }).selectOption(latest.report_sha256)
    await expect(page.getByRole('button', { name: '修订报告', exact: true })).toBeVisible()
    fake.publications.set(turn, {
      report_versions: versions,
      ...(selectionState === 'null'
        ? { report_selection: { ...selection, action_report_sha256: null } }
        : {}),
    })
    await page.getByRole('button', { name: '修订报告', exact: true }).click()
    await expect(page.getByRole('button', { name: '修订报告', exact: true })).toHaveCount(0)
    await expect(page.getByTestId('live-report')).toContainText('最新尝试')
    expect(fake.recoveries).toHaveLength(0)
    expect(fake.runs).toHaveLength(1)
  })

for (const references of [false, true])
  test(`versions repair: an empty archive preserves reading and warned export, native references=${references}`, async ({
    page,
  }) => {
    const { fake, previous, latest, versions, turn, run } = await versionBackend(page)
    fake.publications.set(turn, {
      report_versions: [],
      // Model the backend's raw empty selection rather than a valid authorization.
      report_selection: {} as NonNullable<SubmissionReceipt['report_selection']>,
    })
    await page.route(/\/api\/threads\/[^/]+\/state\/[^/]+$/, async (route) =>
      route.fulfill({
        json: {
          values: {
            ...fake.states.get(run.thread_id),
            report_selection: {},
            report_versions: references
              ? versions.map(({ text: _text, ...reference }) => reference)
              : [],
          },
          next: [],
        },
      }),
    )
    await refresh(page)
    await expect(page.getByTestId('live-report')).toContainText('默认保留稿')
    await page.getByRole('combobox', { name: '阅读报告版本' }).selectOption(latest.report_sha256)
    await page.reload()
    const card = page.getByTestId('live-report')
    await expect(card).toContainText('最新尝试')
    await expect(page.getByRole('combobox', { name: '阅读报告版本' })).toHaveValue(
      latest.report_sha256,
    )
    await expect(page.getByRole('button', { name: '修订报告', exact: true })).toHaveCount(0)
    const downloadPromise = page.waitForEvent('download')
    await card.getByRole('button', { name: '下载 Markdown' }).click()
    const stream = await (await downloadPromise).createReadStream()
    let exported = ''
    for await (const part of stream!) exported += part.toString()
    expect(exported).toContain(latest.text)
    expect(exported).toContain('核验提示')
    expect(exported).not.toContain(previous.text)
    await page.getByRole('combobox', { name: '阅读报告版本' }).selectOption(previous.report_sha256)
    await expect(card).toContainText('默认保留稿')
    expect((await research(page)).reportVersions).toHaveLength(2)
    expect(fake.runs).toHaveLength(1)
    expect(fake.posts).toHaveLength(1)
    expect(fake.recoveries).toHaveLength(0)
  })

test('versions repair: a conflicting remote body preserves the complete local manuscript and newest review', async ({
  page,
}) => {
  const { fake, latest, versions, selection, turn } = await versionBackend(page)
  await page.getByRole('combobox', { name: '阅读报告版本' }).selectOption(latest.report_sha256)
  fake.publications.set(turn, {
    report_selection: selection,
    report_versions: versions.map((version) =>
      version.report_sha256 !== latest.report_sha256
        ? version
        : {
            ...version,
            text: '错误的残稿',
            review: {
              status: 'unavailable',
              writing_attempt_id: version.writing_attempt_id,
              report_sha256: version.report_sha256,
              error_type: 'ReportReviewBudgetError',
            },
          },
    ),
  })
  await refresh(page)
  const card = page.getByTestId('live-report')
  await expect(card).toContainText('最新尝试')
  await expect(card).toContainText('核验暂未完成')
  await expect(card).not.toContainText('错误的残稿')
  expect(
    (await research(page)).reportVersions?.find(
      (version) => version.report_sha256 === latest.report_sha256,
    )?.text,
  ).toBe(latest.text)
  expect(fake.runs).toHaveLength(1)
  expect(fake.recoveries).toHaveLength(0)
})

async function sameShaReviewBackend(
  page: Page,
  outcome: 'unavailable' | 'malformed' = 'unavailable',
) {
  const prepared = await versionBackend(page)
  const { fake, latest, versions, selection, turn, run } = prepared
  await page.getByRole('combobox', { name: '阅读报告版本' }).selectOption(latest.report_sha256)
  const passed = {
    ...latest.review,
    research_id: latest.research_id,
    run_id: latest.run_id,
    turn_id: latest.turn_id,
    attempt_id: latest.attempt_id,
    passed: true as const,
    source_support: latest.review.claim_locations.map((location, index) => ({
      claim_id: index + 1,
      claim_sha256: location.sha256,
      evidence: [{ url: 'https://example.com/version-evidence', start: 0, end: 10 }],
    })),
    verification_summary: {
      ...latest.review.verification_summary,
      verified_ids: latest.review.verification_summary.eligible_ids,
      pending_ids: [],
      findings: [],
    },
  }
  const approved = versions.map((version) =>
    version.report_sha256 === latest.report_sha256 ? { ...version, review: passed } : version,
  )
  const approvedSelection = {
    ...selection,
    preferred_report_sha256: latest.report_sha256,
    reason: 'verification_passed',
    stop_reason: null,
  }
  fake.publications.set(turn, { report_versions: approved, report_selection: approvedSelection })
  const native = {
    values: {
      ...fake.states.get(run.thread_id),
      report_versions: approved,
      report_reviews: [passed],
      report_selection: approvedSelection,
      research_status: 'succeeded',
      research_phase: 'complete',
      final_report: latest.text,
      report_research_id: latest.research_id,
      report_run_id: latest.run_id,
      report_turn_id: latest.turn_id,
      report_attempt_id: latest.attempt_id,
      report_writing_attempt_id: latest.writing_attempt_id,
    } as Record<string, unknown>,
  }
  await page.route(/\/api\/threads\/[^/]+\/state\/[^/]+$/, async (route) =>
    route.fulfill({
      json: { values: native.values, next: [] },
    }),
  )
  await refresh(page)
  await expect(page.getByTestId('live-report')).toContainText('核验通过')
  await page.getByRole('button', { name: '修订报告', exact: true }).click()
  await expect.poll(() => fake.runs.length).toBe(2)
  await expect.poll(async () => (await research(page)).execution?.run_id).toBe(fake.runs[1].run_id)
  const receipt = (await research(page)).execution!
  const unavailable = {
    status: 'unavailable' as const,
    research_id: latest.research_id,
    run_id: receipt.run_id,
    turn_id: turn,
    attempt_id: receipt.attempt_id,
    writing_attempt_id: latest.writing_attempt_id,
    report_sha256: latest.report_sha256,
    error_type: 'ReportReviewBudgetError' as const,
  }
  const { text: _text, ...reference } = latest
  fake.interrupt()
  fake.change({}, 'error')
  fake.publications.set(turn, {
    report_versions: [],
    report_selection: {} as NonNullable<SubmissionReceipt['report_selection']>,
  })
  const review =
    outcome === 'malformed'
      ? { ...unavailable, status: 'completed', passed: false, issues: [] }
      : unavailable
  native.values = {
    ...native.values,
    research_status: 'partial',
    research_phase: 'writing',
    final_report: '',
    report_versions:
      outcome === 'malformed' ? [] : [{ ...reference, ...unavailable, review: unavailable }],
    report_reviews: [review],
    report_selection: {},
  }
  await refresh(page)
  await expect(page.getByTestId('live-report')).toContainText('核验暂未完成')
  await expect(page.getByTestId('live-report')).not.toContainText('核验通过')
  return { ...prepared, passed, unavailable, native }
}

test('versions repair: newest same-SHA review survives an unreadable archive without borrowing the earlier publication', async ({
  page,
}) => {
  const { fake, latest } = await sameShaReviewBackend(page)
  await page.reload()
  const card = page.getByTestId('live-report')
  await expect(card).toContainText('最新尝试')
  await expect(card).toContainText('核验暂未完成')
  await expect(card).not.toContainText('核验通过')
  const downloadPromise = page.waitForEvent('download')
  await card.getByRole('button', { name: '下载 Markdown' }).click()
  const stream = await (await downloadPromise).createReadStream()
  let exported = ''
  for await (const part of stream!) exported += part.toString()
  expect(exported).toContain(latest.text)
  expect(exported).toContain('核验提示')
  expect(fake.posts).toHaveLength(1)
  expect(fake.runs).toHaveLength(2)
  expect(fake.recoveries).toHaveLength(1)
})

for (const foreign of ['older-run', 'other-research'] as const)
  test(`versions repair: a late ${foreign} same-SHA review cannot restore the old approval`, async ({
    page,
  }) => {
    const { fake, latest, versions, passed, unavailable, native } = await sameShaReviewBackend(page)
    const late =
      foreign === 'older-run'
        ? passed
        : {
            ...passed,
            ...unavailable,
            status: 'completed',
            passed: true,
            research_id: 'other-research',
          }
    native.values = {
      ...native.values,
      report_versions: versions,
      report_reviews: [unavailable, late],
    }
    await refresh(page)
    const card = page.getByTestId('live-report')
    await expect(card).toContainText('最新尝试')
    await expect(card).toContainText('核验暂未完成')
    await expect(card).not.toContainText('核验通过')
    const saved = (await research(page)).reportVersions?.find(
      (version) => version.report_sha256 === latest.report_sha256,
    )
    expect(saved?.run_id).toBe(fake.runs[1].run_id)
    expect(saved?.review?.status).toBe('unavailable')
    expect(fake.runs).toHaveLength(2)
    expect(fake.recoveries).toHaveLength(1)
  })

test('version review boundary browser: a malformed latest audit stays unavailable after reload', async ({
  page,
}) => {
  const { fake, latest } = await sameShaReviewBackend(page, 'malformed')
  await page.reload()
  const card = page.getByTestId('live-report')
  await expect(card).toContainText('最新尝试')
  await expect(card).toContainText('核验暂未完成')
  await expect(card).toContainText('核验结果格式无效')
  const saved = (await research(page)).reportVersions?.find(
    (version) => version.report_sha256 === latest.report_sha256,
  )
  expect(saved?.review?.status).toBe('unavailable')
  expect(saved?.run_id).toBe(fake.runs[1].run_id)
  expect(fake.runs).toHaveLength(2)
  expect(fake.recoveries).toHaveLength(1)
})

test('version review boundary browser: an explicitly invalid owner cannot replace the saved unavailable audit', async ({
  page,
}) => {
  const { fake, latest, passed, unavailable, native } = await sameShaReviewBackend(page)
  native.values = {
    ...native.values,
    report_versions: [],
    report_reviews: [
      { ...passed, ...unavailable, status: 'completed', passed: true, attempt_id: null },
    ],
  }
  await refresh(page)
  await page.reload()
  const card = page.getByTestId('live-report')
  await expect(card).toContainText('最新尝试')
  await expect(card).toContainText('核验暂未完成')
  await expect(card).not.toContainText('核验通过')
  const saved = (await research(page)).reportVersions?.find(
    (version) => version.report_sha256 === latest.report_sha256,
  )
  expect(saved?.review).toBeUndefined()
  expect(saved?.run_id).toBe(fake.runs[1].run_id)
  expect(fake.runs).toHaveLength(2)
  expect(fake.recoveries).toHaveLength(1)
})

test('version review boundary browser: the latest same-owner audit overrides an older archived approval', async ({
  page,
}) => {
  const { fake, latest, versions, selection, turn, passed, unavailable } =
    await sameShaReviewBackend(page)
  fake.publications.set(turn, {
    report_versions: versions.map((version) =>
      version.report_sha256 !== latest.report_sha256
        ? version
        : {
            ...version,
            run_id: unavailable.run_id,
            attempt_id: unavailable.attempt_id,
            review: { ...passed, ...unavailable, status: 'completed', passed: true },
          },
    ),
    report_selection: { ...selection, action_report_sha256: null },
  })
  await refresh(page)
  await page.reload()
  const card = page.getByTestId('live-report')
  await expect(card).toContainText('核验暂未完成')
  await expect(card).not.toContainText('核验通过')
  const saved = (await research(page)).reportVersions?.find(
    (version) => version.report_sha256 === latest.report_sha256,
  )
  expect(saved?.review?.status).toBe('unavailable')
  expect(saved?.run_id).toBe(fake.runs[1].run_id)
  expect(fake.runs).toHaveLength(2)
  expect(fake.recoveries).toHaveLength(1)
})

for (const ledger of [false, true])
  for (const ownership of ['foreign', 'legacy', 'invalid-digest', 'unknown-status'] as const)
    test(`version review boundary browser: a formal ${ownership} audit ${ledger ? 'with' : 'without'} a ledger keeps its actual ownership after reload`, async ({
      page,
    }) => {
      const fake = await managedBackend(page)
      await send(page)
      await expect.poll(() => fake.runs.length).toBe(1)
      const run = fake.runs[0]
      const turn = String(run.metadata.atlas_turn_id)
      const sentence = '正式稿保留已采用来源的实际限定 [1]。'
      const text =
        '# 正式审核归属\n\n' + sentence + '\n\n## 来源\n\n[1] https://example.com/formal-source'
      const hash = (body: string) => createHash('sha256').update(body).digest('hex')
      const review = {
        status: 'completed' as const,
        passed: true as const,
        writing_attempt_id: 'formal-writer',
        report_sha256: hash(text),
        source_support: [
          {
            claim_id: 1,
            claim_sha256: hash(sentence),
            evidence: [{ url: 'https://example.com/formal-source', start: 0, end: 10 }],
          },
        ],
        ...(ownership !== 'legacy'
          ? {
              research_id:
                ownership === 'foreign'
                  ? 'another-research'
                  : String(run.metadata.atlas_research_id),
              run_id: run.run_id,
              turn_id: turn,
              attempt_id: turn,
            }
          : {}),
      }
      const reviews =
        ownership === 'invalid-digest'
          ? [review, { ...review, report_sha256: 'invalid' }]
          : ownership === 'unknown-status'
            ? [review, { ...review, status: 'unknown' }]
            : [review]
      const versions = ledger
        ? [
            {
              research_id: String(run.metadata.atlas_research_id),
              run_id: run.run_id,
              turn_id: turn,
              attempt_id: turn,
              writing_attempt_id: 'formal-writer',
              version_id: hash(text),
              report_sha256: hash(text),
              parent_report_sha256: null,
              complete: true as const,
              text,
              review,
            },
          ]
        : []
      const selection = ledger
        ? {
            version: 1 as const,
            preferred_report_sha256: hash(text),
            latest_report_sha256: hash(text),
            action_report_sha256: null,
            reason: 'verification_passed',
            stop_reason: null,
          }
        : undefined
      if (ledger) {
        fake.publications.set(turn, { report_versions: versions, report_selection: selection })
        // Explicitly supply the updated native audit after the fixture's first fixed checkpoint.
        await page.route(/\/api\/threads\/[^/]+\/state\/[^/]+$/, async (route) =>
          route.fulfill({ json: { values: fake.states.get(run.thread_id), next: [] } }),
        )
      }
      const finalValues: Partial<GraphValues> = {
        research_status: 'succeeded',
        research_phase: 'complete',
        report_research_id: String(run.metadata.atlas_research_id),
        report_run_id: run.run_id,
        report_turn_id: turn,
        report_attempt_id: turn,
        report_writing_attempt_id: 'formal-writer',
        final_report: text,
        report_versions: versions,
        report_selection: selection,
        sources: [{ title: '正式来源', url: 'https://example.com/formal-source' }],
      }
      if (ledger && ['invalid-digest', 'unknown-status'].includes(ownership)) {
        fake.change({ ...finalValues, report_reviews: [review] }, 'success')
        await refresh(page)
        await expect(page.getByTestId('live-report')).toContainText('核验通过')
      }
      fake.change(
        {
          ...finalValues,
          // Send raw native slots so frontend parsing must keep the invalid last decision.
          report_reviews: reviews as GraphValues['report_reviews'],
        },
        'success',
      )
      await refresh(page)
      if (ownership !== 'legacy')
        await expect(page.getByTestId('live-report')).not.toContainText('核验通过')
      await page.reload()
      const card = page.getByTestId('live-report')
      await expect(card).toContainText('正式审核归属')
      if (ownership !== 'legacy') {
        await expect(card).toContainText(
          ownership === 'unknown-status' ? '核验暂未完成' : '暂无核验记录',
        )
        await expect(card).not.toContainText('核验通过')
        expect((await research(page)).reportReview).toBeUndefined()
      } else {
        await expect(card).toContainText('核验通过')
        expect((await research(page)).reportReview?.passed).toBe(true)
      }
      expect(fake.runs).toHaveLength(1)
      expect(fake.posts).toHaveLength(1)
      expect(fake.recoveries).toHaveLength(0)
      if (ledger) {
        const saved = (await research(page)).reportVersions?.find(
          (version) => version.report_sha256 === hash(text),
        )
        expect(saved?.text).toBe(text)
        if (ownership === 'legacy')
          expect(saved?.review).toMatchObject({ status: 'completed', passed: true })
        else if (ownership === 'unknown-status') expect(saved?.review?.status).toBe('unavailable')
        else expect(saved?.review).toBeUndefined()
      }
    })

async function chooseTavily(page: Page, provider: 'official' | 'ivanli') {
  await tavilyButton(page).click()
  await page
    .getByRole('menuitemradio', {
      name: provider === 'official' ? '官方' : '第三方 · Ivanli',
      exact: true,
    })
    .click()
}

test('Tavily browser: default official is beside Skills and selection preserves models and Skills', async ({
  page,
}) => {
  const fake = await tavilyBackend(page)
  await page.goto('/')
  await expect(tavilyButton(page)).toHaveText('Tavily · 官方')
  expect(
    await page
      .locator('#cw-live-skills')
      .evaluate(
        (button) => !!button.closest('.cw-picker')?.nextElementSibling?.querySelector('#cw-tavily'),
      ),
  ).toBe(true)
  await choose(page)
  await tavilyButton(page).click()
  await expect(page.getByRole('menuitemradio', { name: '官方', exact: true })).toHaveAttribute(
    'aria-checked',
    'true',
  )
  await page.getByRole('menuitemradio', { name: '第三方 · Ivanli', exact: true }).click()
  await expect(tavilyButton(page)).toHaveText('Tavily · Ivanli')
  await expect(tavilyButton(page)).toBeFocused()
  expect(fake.posts).toHaveLength(0)
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('第三方检索研究')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => fake.posts.length).toBe(1)
  expect(fake.posts[0].body).toMatchObject({
    selection: {
      tavily_provider: 'ivanli',
      models: { RESEARCHER: 'model-b', FINAL_REPORT: 'model-b' },
      skills: { mode: 'manual', allowed: ['academic-research'] },
    },
  })
  expect(JSON.stringify(fake.posts)).not.toMatch(/api_key|Bearer|https:\/\/tavily/)
})

test('Tavily browser: untouched default submits official', async ({ page }) => {
  const fake = await tavilyBackend(page)
  await send(page)
  await expect.poll(() => fake.posts.length).toBe(1)
  expect(fake.posts[0].body).toMatchObject({ selection: { tavily_provider: 'official' } })
})

test('Tavily browser: older backend keeps controls and receives no provider field', async ({
  page,
}) => {
  const fake = await configurable(page)
  await send(page)
  await expect(tavilyButton(page)).toHaveCount(0)
  await expect.poll(() => fake.posts.length).toBe(1)
  const body = fake.posts[0].body as { selection: Record<string, unknown> }
  expect(body.selection).not.toHaveProperty('tavily_provider')
})

test('Tavily browser: clarification locks provider, reload preserves it and next study can change it', async ({
  page,
}) => {
  const fake = await tavilyBackend(page)
  await page.goto('/')
  await chooseTavily(page, 'ivanli')
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('首问')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => fake.runs.length).toBe(1)
  fake.clarify()
  await refresh(page)
  await expect(status(page)).toHaveAttribute('data-status', 'awaiting_input')
  await page.reload()
  await expect(tavilyButton(page)).toHaveText('Tavily · Ivanli')
  await tavilyButton(page).click()
  await expect(page.getByRole('menuitemradio', { name: '官方', exact: true })).toBeDisabled()
  await expect(
    page.getByRole('menuitemradio', { name: '第三方 · Ivanli', exact: true }),
  ).toBeDisabled()
  await expect(page.getByRole('menu', { name: 'Tavily 供应商列表' })).toContainText('已锁定')
  await page.keyboard.press('Escape')
  await expect(tavilyButton(page)).toBeFocused()
  fake.config.catalog!.tavily_providers![1].available = false
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('明确研究范围')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => fake.runs.length).toBe(2)
  expect(fake.posts[1].body).toMatchObject({ selection: { tavily_provider: 'ivanli' } })
  fake.succeed()
  await refresh(page)
  await expect(status(page)).toHaveAttribute('data-status', 'succeeded')
  await chooseTavily(page, 'official')
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('下一轮研究')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => fake.runs.length).toBe(3)
  const history = (await cached(page)).researches
  expect(history[0].config.selection?.tavily_provider).toBe('ivanli')
  expect(history[1].config.selection?.tavily_provider).toBe('official')
  await page.locator('.cw-config-history').first().locator('summary').click()
  await expect(page.locator('.cw-config-history').first()).toContainText(
    'Tavily 供应商：第三方 · Ivanli',
  )
})

test('Tavily browser: retry after reload retains the original provider and submission identity', async ({
  page,
}) => {
  const fake = await tavilyBackend(page)
  fake.control.dropSubmit = true
  await page.goto('/')
  await chooseTavily(page, 'ivanli')
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('重试配置研究')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect(page.getByRole('button', { name: '重试同一提交' })).toBeVisible()
  const original = (await research(page)).turns[0].selection!
  expect(original.tavily_provider).toBe('ivanli')
  fake.config.catalog!.tavily_providers![1].available = false
  fake.control.dropSubmit = false
  await page.reload()
  await page.getByRole('button', { name: '重试同一提交' }).click()
  await expect.poll(() => fake.runs.length).toBe(1)
  expect(fake.posts[0]).toEqual(fake.posts[1])
  expect((await research(page)).turns[0].selection).toEqual(original)
})

test('Tavily browser: unconfigured provider is disabled and stale availability prevents a new POST', async ({
  page,
}) => {
  const fake = await tavilyBackend(page, false)
  await page.goto('/')
  await tavilyButton(page).click()
  await expect(
    page.getByRole('menuitemradio', { name: '第三方 · Ivanli · 未配置', exact: true }),
  ).toBeDisabled()
  await page.keyboard.press('ArrowDown')
  await expect(page.getByRole('menuitemradio', { name: '官方', exact: true })).toBeFocused()
  await page.keyboard.press('Escape')
  fake.config.catalog!.tavily_providers![1].available = true
  await page.reload()
  await chooseTavily(page, 'ivanli')
  fake.config.catalog!.tavily_providers![1].available = false
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('保留供应商草稿')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect(page.getByText('所选配置已不在后端目录中，请重新选择后发送。')).toBeVisible()
  expect(fake.posts).toHaveLength(0)
  await expect(page.getByRole('textbox', { name: '研究问题或补充要求' })).toHaveValue(
    '保留供应商草稿',
  )
})

for (const width of [1440, 390, 320]) {
  test(`Tavily browser: toolbar and menu fit ${width}px`, async ({ page }, info) => {
    await tavilyBackend(page)
    await page.setViewportSize({ width, height: 962 })
    await page.emulateMedia({ reducedMotion: 'reduce' })
    if (width === 390) await page.emulateMedia({ colorScheme: 'dark' })
    await page.goto('/')
    await tavilyButton(page).click()
    const menu = await page.getByRole('menu', { name: 'Tavily 供应商列表' }).boundingBox()
    expect(menu!.x).toBeGreaterThanOrEqual(0)
    expect(menu!.x + menu!.width).toBeLessThanOrEqual(width)
    expect(menu!.y).toBeGreaterThanOrEqual(0)
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
      width,
    )
    await page.screenshot({ path: info.outputPath(`tavily-provider-${width}.png`), fullPage: true })
  })
}

test('configuration browser: immutable selection survives lost submission, reload and retry', async ({
  page,
}) => {
  const fake = await configurable(page)
  fake.control.dropSubmit = true
  await page.goto('/')
  await choose(page)
  await page.reload()
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('配置测试问题')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect(page.getByRole('button', { name: '重试同一提交' })).toBeVisible()
  const original = (await research(page)).turns[0].selection!
  expect(original.models.RESEARCHER).toBe('model-b')
  expect(original.skills).toEqual({ mode: 'manual', allowed: ['academic-research'] })
  fake.config.catalog!.defaults.RESEARCHER = 'model-a'
  fake.control.dropSubmit = false
  await page.reload()
  await page.getByRole('button', { name: '重试同一提交' }).click()
  await expect.poll(() => fake.runs.length).toBe(1)
  expect(fake.posts[0]).toEqual(fake.posts[1])
  expect((await research(page)).turns[0].selection).toEqual(original)
})

test('configuration browser: clarification locks selection and history survives a new study', async ({
  page,
}) => {
  const fake = await configurable(page)
  await page.goto('/')
  await choose(page)
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('首问')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => fake.runs.length).toBe(1)
  fake.change({ research_status: 'awaiting_input' }, 'success')
  await refresh(page)
  await expect(status(page)).toHaveAttribute('data-status', 'awaiting_input')
  const selected = (await research(page)).config.selection
  await page.getByRole('button', { name: '查看后端模型' }).click()
  await expect(page.getByRole('combobox', { name: '研究员模型', exact: true })).toBeDisabled()
  await page.getByRole('button', { name: '查看后端模型' }).click()
  fake.config.catalog!.defaults.RESEARCHER = 'model-a'
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('明确的范围')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => fake.runs.length).toBe(2)
  expect((await research(page)).turns[1].selection).toEqual(selected)
  fake.succeed()
  await refresh(page)
  await expect(status(page)).toHaveAttribute('data-status', 'succeeded')
  await page.getByRole('button', { name: '查看后端模型' }).click()
  await page.getByRole('combobox', { name: '研究员模型', exact: true }).selectOption('model-a')
  await page.getByRole('combobox', { name: '研究员模型', exact: true }).press('Escape')
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('下一轮研究')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => fake.runs.length).toBe(3)
  const history = (await cached(page)).researches
  expect(history[0].config.selection).toEqual(selected)
  expect(history[1].config.selection?.models.RESEARCHER).toBe('model-a')
  await page.reload()
  expect((await cached(page)).researches[0].config.selection).toEqual(selected)
})

test('configuration browser: stale directory rejects new selection before a POST', async ({
  page,
}) => {
  const fake = await configurable(page)
  await page.goto('/')
  await choose(page)
  fake.config.catalog!.models = fake.config.catalog!.models.filter(
    (model) => model.id !== 'model-b',
  )
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('保留草稿')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect(page.getByText('所选配置已不在后端目录中，请重新选择后发送。')).toBeVisible()
  expect(fake.posts).toHaveLength(0)
  await expect(page.getByRole('textbox', { name: '研究问题或补充要求' })).toHaveValue('保留草稿')
})

for (const width of [1440, 390, 320]) {
  test(`configuration browser: model and Skills menus fit ${width}px`, async ({ page }, info) => {
    await configurable(page)
    await page.setViewportSize({ width, height: 962 })
    await page.emulateMedia({ reducedMotion: 'reduce' })
    if (width === 390) await page.emulateMedia({ colorScheme: 'dark' })
    await page.goto('/')
    await page.getByRole('button', { name: '查看后端模型' }).click()
    await expect(page.getByRole('combobox')).toHaveCount(6)
    const model = await page.getByRole('region', { name: '后端实际配置' }).boundingBox()
    expect(model!.x).toBeGreaterThanOrEqual(0)
    expect(model!.x + model!.width).toBeLessThanOrEqual(width)
    await page.screenshot({
      path: info.outputPath(`configuration-models-${width}.png`),
      fullPage: true,
    })
    await page.getByRole('button', { name: '配置 Skills 允许集合' }).click()
    await expect(page.getByRole('region', { name: '后端实际配置' })).toHaveCount(0)
    await page.getByRole('checkbox', { name: '自动 · 全部可用' }).uncheck()
    const skills = await page.getByRole('region', { name: 'Skills 允许集合' }).boundingBox()
    expect(skills!.x).toBeGreaterThanOrEqual(0)
    expect(skills!.x + skills!.width).toBeLessThanOrEqual(width)
    await page.screenshot({
      path: info.outputPath(`configuration-skills-${width}.png`),
      fullPage: true,
    })
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
      width,
    )
  })
}

test('managed submission reconciles a lost response through its durable receipt', async ({
  page,
}) => {
  const fake = await managedBackend(page)
  fake.control.loseSubmit = true
  await send(page)
  await expect.poll(async () => (await research(page)).turns.at(-1)?.transport).toBe('accepted')
  expect(fake.posts).toHaveLength(1)
  fake.succeed()
  await refresh(page)
  await expect(status(page)).toHaveAttribute('data-status', 'succeeded')
  await page.reload()
  await expect(page.getByTestId('live-report')).toContainText('可核验的研究结论')
  expect(fake.runs).toHaveLength(1)
  expect(fake.posts).toHaveLength(1)
})

test('an unaccepted managed submission can retry the same saved envelope after reload', async ({
  page,
}) => {
  const fake = await managedBackend(page)
  fake.control.dropSubmit = true
  await send(page)
  await expect(page.getByRole('button', { name: '重试同一提交' })).toBeVisible()
  const before = (await research(page)).turns.at(-1)!
  await page.reload()
  await expect(page.getByRole('button', { name: '重试同一提交' })).toBeVisible()
  expect(fake.posts).toHaveLength(1)
  fake.control.dropSubmit = false
  await page.getByRole('button', { name: '重试同一提交' }).click()
  await expect.poll(() => fake.runs.length).toBe(1)
  expect(fake.posts[1]).toEqual(fake.posts[0])
  expect((await research(page)).turns.at(-1)?.id).toBe(before.id)
})

test('a managed conflict is a definite rejection with no automatic resubmission', async ({
  page,
}) => {
  const fake = await managedBackend(page)
  fake.control.conflict = true
  await send(page)
  await expect(status(page)).toHaveAttribute('data-status', 'failed')
  await expect(page.getByRole('button', { name: '重试同一提交' })).toHaveCount(0)
  await page.reload()
  await expect(
    page.getByText('此次提交发生冲突或被拒绝。已保留输入和成果，可新建研究。'),
  ).toBeVisible()
  expect(fake.posts).toHaveLength(1)
  expect(fake.runs).toHaveLength(0)
})

test('writing recovery waits for the reload check before enabling a single click', async ({
  page,
}) => {
  const fake = await prepared(page)
  const resume = page.getByRole('button', { name: '继续生成报告', exact: true })
  let release!: () => void
  const held = new Promise<void>((resolve) => {
    release = resolve
  })
  const checking = page.waitForRequest('**/atlas/threads/*/submissions/*')
  await page.route(
    '**/atlas/threads/*/submissions/*',
    async (route) => {
      await held
      await route.fallback()
    },
    { times: 1 },
  )
  try {
    await page.reload()
    await checking
    await expect(resume).toBeVisible()
    await expect(resume).toBeDisabled()
    expect(fake.recoveries).toHaveLength(0)
  } finally {
    release()
  }
  await expect(resume).toBeEnabled()
  await resume.click()
  await expect.poll(() => fake.recoveries.length).toBe(1)
  await expect(status(page)).toHaveAttribute('data-status', 'running')
  expect(fake.posts).toHaveLength(1)
})

test('verified writing recovery keeps the turn, notes and original event run', async ({ page }) => {
  const fake = await prepared(page)
  const before = (await research(page)).turns.at(-1)!
  await expect(page.getByText('已保留的研究笔记', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: '发送消息' })).toBeDisabled()
  await page.getByRole('button', { name: '继续生成报告', exact: true }).click()
  await expect.poll(() => fake.runs.length).toBe(2)
  await expect(status(page)).toHaveAttribute('data-status', 'running')
  const after = (await research(page)).turns.at(-1)!
  expect(after.id).toBe(before.id)
  expect(after.runId).not.toBe(before.runId)
  expect(after.eventRunId).toBe(before.runId)
  fake.succeed()
  await refresh(page)
  await expect(status(page)).toHaveAttribute('data-status', 'succeeded')
  expect(fake.posts).toHaveLength(1)
  expect(fake.recoveries).toHaveLength(1)
})

test('lost recovery response reconciles its accepted attempt across refresh', async ({ page }) => {
  const fake = await prepared(page)
  fake.control.loseRecovery = true
  await page.getByRole('button', { name: '继续生成报告', exact: true }).click()
  await expect.poll(async () => (await research(page)).execution?.attempts.length).toBe(2)
  await page.reload()
  await expect
    .poll(async () => (await research(page)).turns.at(-1)?.runId)
    .toBe(fake.runs[1].run_id)
  expect((await research(page)).turns.at(-1)?.recoveryRequest).toBeUndefined()
  expect(fake.recoveries).toHaveLength(1)
  expect(fake.runs).toHaveLength(2)
})

test('a recovery request that never arrived retries its persisted attempt ID', async ({ page }) => {
  const fake = await prepared(page)
  fake.control.dropRecovery = true
  await page.getByRole('button', { name: '继续生成报告', exact: true }).click()
  await expect(page.getByRole('button', { name: '重试恢复请求', exact: true })).toBeEnabled()
  const pending = (await research(page)).turns.at(-1)?.recoveryRequest
  expect(pending?.id).toBeTruthy()
  await page.reload()
  await expect(page.getByRole('button', { name: '重试恢复请求', exact: true })).toBeEnabled()
  fake.control.dropRecovery = false
  await page.getByRole('button', { name: '重试恢复请求', exact: true }).click()
  await expect.poll(() => fake.runs.length).toBe(2)
  expect(fake.recoveries[0]).toEqual(fake.recoveries[1])
  expect(fake.recoveries[1].id).toBe(pending!.id)
})

test('recovery is blocked before POST when its new attempt cannot be persisted', async ({
  page,
}) => {
  const fake = await prepared(page)
  await page.evaluate(() => {
    Storage.prototype.setItem = () => {
      throw new DOMException('quota', 'QuotaExceededError')
    }
  })
  await page.getByRole('button', { name: '继续生成报告', exact: true }).click()
  await expect(page.getByRole('button', { name: '继续生成报告', exact: true })).toBeDisabled()
  expect(fake.recoveries).toHaveLength(0)
  expect(fake.runs).toHaveLength(1)
})

test('an unverified research interruption preserves results and offers a new conversation', async ({
  page,
}) => {
  const fake = await prepared(page)
  fake.control.recoverable = false
  fake.change({ research_phase: 'research' }, 'running')
  await refresh(page)
  await expect(note(page)).toContainText('当前研究子流程尚不能安全续跑')
  await expect(page.getByRole('button', { name: '继续生成报告' })).toHaveCount(0)
  await expect(page.getByText('已保留的研究笔记', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '新建研究并保留记录', exact: true }).click()
  await expect(page.getByTestId('live-status')).toHaveCount(0)
  expect(fake.posts).toHaveLength(1)
  expect(fake.runs).toHaveLength(1)
})

test('a missing server thread keeps a previously confirmed report without recreating execution', async ({
  page,
}) => {
  const fake = await managedBackend(page)
  await send(page)
  await expect.poll(() => fake.runs.length).toBe(1)
  fake.succeed()
  await refresh(page)
  await expect(page.getByTestId('live-report')).toContainText('可核验的研究结论')
  fake.threads.clear()
  await page.reload()
  await expect(note(page)).toContainText('服务端会话已不存在')
  await expect(page.getByTestId('live-report')).toContainText('可核验的研究结论')
  await expect(page.getByRole('button', { name: '发送消息' })).toBeDisabled()
  expect(fake.posts).toHaveLength(1)
})

test('wrong receipt ownership cannot replace the confirmed run or unlock recovery', async ({
  page,
}) => {
  const fake = await prepared(page)
  const before = (await research(page)).turns.at(-1)?.runId
  fake.control.wrongIdentity = true
  await refresh(page)
  await expect(page.getByText(/暂时无法回读研究状态/)).toBeVisible()
  expect((await research(page)).turns.at(-1)?.runId).toBe(before)
  await page.getByRole('button', { name: '继续生成报告', exact: true }).click()
  await expect.poll(() => fake.recoveries.length).toBe(0)
  expect(fake.runs).toHaveLength(1)
})

test('recovery rereads eligibility before creating an attempt', async ({ page }) => {
  const fake = await prepared(page)
  fake.control.recoverable = false
  await page.getByRole('button', { name: '继续生成报告', exact: true }).click()
  await expect(note(page)).toContainText('当前研究子流程尚不能安全续跑')
  expect(fake.recoveries).toHaveLength(0)
  expect(fake.runs).toHaveLength(1)
})

for (const pending of [false, true]) {
  test(`stale recovery click never authorizes a different action, pending=${pending}`, async ({
    page,
  }) => {
    const fake = await prepared(page)
    if (pending) {
      fake.control.dropRecovery = true
      await page.getByRole('button', { name: '继续生成报告', exact: true }).click()
      await expect(page.getByRole('button', { name: '重试恢复请求', exact: true })).toBeEnabled()
      fake.control.dropRecovery = false
    }
    // A terminal decision arrived between rendering and the preflight GET.
    fake.control.interrupted = false
    fake.control.revise = true
    fake.change({ research_status: 'partial', research_phase: 'writing' })
    await page
      .getByRole('button', { name: pending ? '重试恢复请求' : '继续生成报告', exact: true })
      .click()
    await expect(page.getByRole('button', { name: '修订报告', exact: true })).toBeEnabled()
    expect(fake.recoveries).toHaveLength(pending ? 1 : 0)
    expect(fake.runs).toHaveLength(1)
    expect((await research(page)).turns.at(-1)?.recoveryRequest).toBeUndefined()
  })
}

test('a completed receipt reads its own checkpoint after another tab advances the server thread', async ({
  page,
}) => {
  const fake = await managedBackend(page)
  await send(page)
  await expect.poll(() => fake.runs.length).toBe(1)
  fake.succeed()
  await refresh(page)
  await expect(status(page)).toHaveAttribute('data-status', 'succeeded')
  const before = await research(page)
  fake.states.set((await cached(page)).threadId, {
    active_research_id: 'another-study',
    active_turn_id: 'another-turn',
    research_status: 'running',
    research_phase: 'clarify',
    messages: [],
  })
  await page.reload()
  await expect(status(page)).toHaveAttribute('data-status', 'succeeded')
  await expect(page.getByTestId('live-report')).toContainText('可核验的研究结论')
  expect((await research(page)).report).toBe(before.report)
  expect(fake.posts).toHaveLength(1)
})

test('late journal replay immediately preserves confirmed findings after an unsafe interruption', async ({
  page,
}) => {
  const fake = await managedBackend(page)
  fake.config.research_events_version = 1
  fake.config.research_event_replay_version = 1
  const journal = crypto.randomUUID(),
    event = crypto.randomUUID(),
    task = crypto.randomUUID()
  await page.route(/\/api\/atlas\/threads\/[^/]+\/runs\/[^/]+\/events\?/, async (route) => {
    const run = fake.runs[0]
    const after = Number(new URL(route.request().url()).searchParams.get('after'))
    await route.fulfill({
      json: {
        version: 1,
        thread_id: run.thread_id,
        run_id: run.run_id,
        research_id: run.metadata.atlas_research_id,
        turn_id: run.metadata.atlas_turn_id,
        status: 'ready',
        journal_id: journal,
        next_sequence: 1,
        last_sequence: 1,
        has_more: false,
        sealed: false,
        gap: false,
        reset: false,
        unconfirmed_before_sequence: 1,
        events: after
          ? []
          : [
              {
                version: 1,
                id: event,
                task_id: task,
                research_id: run.metadata.atlas_research_id,
                turn_id: run.metadata.atlas_turn_id,
                sequence: 1,
                at: '2026-10-11T00:00:00Z',
                round: 1,
                kind: 'completed',
                elapsed_ms: 10,
                output: '从日志补回的确认笔记',
                sources: [{ title: '从日志补回的来源', url: 'https://example.com/journal-source' }],
              },
            ],
      },
    })
  })
  await send(page)
  await expect.poll(() => fake.runs.length).toBe(1)
  fake.control.interrupted = true
  fake.control.recoverable = false
  fake.change({ research_phase: 'research', notes: [], sources: [] }, 'running')
  await refresh(page)
  await expect(note(page)).toContainText('当前研究子流程尚不能安全续跑')
  await expect(page.getByText('已保留的研究笔记', { exact: true })).toBeVisible()
  await expect(page.getByRole('region', { name: '检索来源' }).getByRole('link')).toHaveText(
    '从日志补回的来源',
  )
  expect((await research(page)).notes).toContain('从日志补回的确认笔记')
  expect(fake.runs).toHaveLength(1)
})
