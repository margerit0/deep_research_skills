import { expect, test, type Page } from '@playwright/test'
import { createHash, randomUUID } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { fakeConfig, fakeLangGraph } from './langgraph-fixture'
import {
  liveResearchSchema,
  reportReviewSchema,
  submissionReceiptSchema,
  type GraphValues,
  type LightReviewSummary,
  type LiveResearch,
  type ReportStream,
  type SubmissionReceipt,
} from '../src/data/liveSchema'
import { confirmResearchReports, reportVerification } from '../src/data/reportDelivery'
import { applyReceipt, executionMessage } from '../src/data/executionRecovery'
import { writingDrafts } from '../src/data/reportEvents'
import { getResearcherNodes } from '../src/data/researchEvents'
import { exportReport, presentReport } from '../src/data/reportPresentation'
import { reportReadingSelection, reportRevisionAdvice } from '../src/data/reportVersions'
import { activityCaption, activityEventSchema, activityTitle } from '../src/data/activityEvents'
import { gapCoverage, gapPrivateText } from './research-gap-fixture'
import { scopeLabel, scopeReasons } from '../src/data/researchExplanations'

// Synthetic manuscripts and mock HTTP responses only. Native H3/H4 acceptance
// is deliberately separate and uses the actual backend permission boundary.
const digest = (text: string) => createHash('sha256').update(text).digest('hex')
const text =
  '# 场馆阅读报告 🐳\n\n甲馆开放时间按公告执行；乙馆入口条件仍须核对 [1]。\n\n## 来源\n\n[1] 公告 https://example.invalid/notice'
const source = { title: '合成场馆公告', url: 'https://example.invalid/notice' }
const identity = {
  research_id: 'synthetic-review-research',
  run_id: 'synthetic-original-run',
  turn_id: 'synthetic-turn',
  attempt_id: 'synthetic-original-run',
  writing_attempt_id: 'synthetic-writing',
  report_sha256: digest(text),
}
const issues = [
  {
    category: 'fact',
    severity: 'important',
    problem: '账户条件被写成所有读者必需。',
    suggestion: '补充适用账户与例外。',
    location: '入口条件',
  },
  {
    category: 'logic',
    severity: 'important',
    problem: '两处预约说明互相矛盾。',
    suggestion: '按各馆公告分别限定。',
  },
  {
    category: 'citation',
    severity: 'general',
    problem: '来源标注范围不清晰。',
    suggestion: '保留准确的来源编号。',
    source_refs: [1],
  },
  {
    category: 'coverage',
    severity: 'suggestion',
    problem: '可补充已选维度的小结。',
    suggestion: '对照确认的开放时间要求。',
  },
] as const

function summary(
  status: LightReviewSummary['status'] = 'completed',
  feedback: readonly object[] = issues,
) {
  return {
    version: 2 as const,
    status,
    report_sha256: identity.report_sha256,
    writing_attempt_id: identity.writing_attempt_id,
    review_attempt_id: 'synthetic-review-1',
    ...(status === 'completed' ? { issues: feedback } : {}),
  }
}

function legacyReview(feedback: readonly object[] = issues) {
  return {
    ...identity,
    status: 'completed',
    passed: true,
    review_strategy: 'light',
    light_issues: feedback,
    issues: [],
    warnings: ['重复的兼容意见不应二次计数。'],
    suggestions: ['重复的兼容建议不应二次计数。'],
    revision_advice: {
      version: 1,
      report_sha256: identity.report_sha256,
      action: 'none',
      selected_claim_ids: [],
      deferred_claim_ids: [],
      deferred_reasons: [],
    },
  }
}

function version(review: unknown = legacyReview(), overrides: Record<string, unknown> = {}) {
  return {
    ...identity,
    version_id: identity.report_sha256,
    parent_report_sha256: null,
    complete: true,
    text,
    review,
    ...overrides,
  }
}

function researchFixture(overrides: Record<string, unknown> = {}) {
  return liveResearchSchema.parse({
    id: identity.research_id,
    prompt: '比较两馆开放时间与入口条件',
    createdAt: '2026-12-30T12:00:00Z',
    config: { ...fakeConfig, report_policy_version: 2 },
    turns: [
      {
        id: identity.turn_id,
        text: '比较两馆',
        submittedAt: 'now',
        transport: 'accepted',
        runId: identity.run_id,
      },
    ],
    status: 'partial',
    phase: 'complete',
    brief: '',
    messages: [],
    observations: [],
    report: text,
    reportIdentity: {
      runId: identity.run_id,
      turnId: identity.turn_id,
      attemptId: identity.attempt_id,
      writingAttemptId: identity.writing_attempt_id,
    },
    reportVersions: [version()],
    reportSelection: {
      version: 1,
      preferred_report_sha256: identity.report_sha256,
      latest_report_sha256: identity.report_sha256,
      action_report_sha256: identity.report_sha256,
      reason: 'verification_passed',
      stop_reason: null,
    },
    notes: ['合成研究笔记'],
    sources: [source],
    errors: [
      { code: 'researcher_failed', node: 'supervisor_subgraph', message: '乙馆公告仍缺必要限定。' },
    ],
    ...overrides,
  })
}

function receiptFixture(
  status: SubmissionReceipt['status'] = 'accepted',
  overrides: Record<string, unknown> = {},
) {
  return submissionReceiptSchema.parse({
    version: 1,
    configuration: fakeConfig,
    thread_id: 'synthetic-thread',
    ...identity,
    event_run_id: identity.run_id,
    status,
    reason: '',
    retry_allowed: false,
    attempts: [{ attempt_id: identity.attempt_id, run_id: identity.run_id, kind: 'submit' }],
    recovery: { allowed: false, reason: 'not_available' },
    ...(status === 'completed' ? { checkpoint_id: 'synthetic-completed-checkpoint' } : {}),
    run: {
      run_id: identity.run_id,
      thread_id: 'synthetic-thread',
      status: status === 'completed' ? 'success' : 'running',
      metadata: { atlas_research_id: identity.research_id, atlas_turn_id: identity.turn_id },
    },
    ...overrides,
  })
}

for (const condition of ['valid', 'foreign', 'empty'] as const) {
  test(`receipt: ${condition} complete body is merged before a reference-only checkpoint is assessed`, async () => {
    const research = researchFixture({ status: 'running', report: '', reportIdentity: undefined,
      reportVersions: undefined, reportSelection: undefined, errors: [] })
    const complete = version(undefined, { review: undefined, report_review_summary: summary('completed', []),
      ...(condition === 'foreign' ? { research_id: 'another-research' } : {}),
      ...(condition === 'empty' ? { text: '' } : {}) })
    const receipt = receiptFixture('completed', { configuration: research.config, report_versions: [complete] })
    const checkpoint: GraphValues = { active_research_id: research.id, active_turn_id: identity.turn_id,
      research_status: 'succeeded', research_phase: 'complete', final_report: '',
      report_research_id: '', effective_config: research.config, notes: ['retained research'],
      sources: [source], research_errors: [],
      report_versions: receipt.report_versions?.map(row => ({ ...row, text: undefined })) }
    const restored = applyReceipt(research, receipt, checkpoint)
    if (condition === 'valid') {
      expect(restored.status).toBe('succeeded')
      expect(restored.reportVersions?.[0].text).toBe(text)
      expect(restored.errors.some(error => error.code === 'missing_report')).toBe(false)
    } else expect(restored.status).not.toBe('succeeded')
  })
}

function finishedStream(
  body = text,
  writer = randomUUID(),
  runId = identity.run_id,
  attemptId = runId,
): ReportStream {
  const offset = new TextEncoder().encode(body).length
  const owner = {
    version: 1 as const,
    thread_id: 'synthetic-thread',
    run_id: runId,
    research_id: identity.research_id,
    turn_id: identity.turn_id,
    attempt_id: attemptId,
    writing_attempt_id: writer,
    at: '2026-12-30T12:00:00Z',
  }
  return {
    serverUrl: 'http://127.0.0.1:1',
    threadId: owner.thread_id,
    runId,
    researchId: owner.research_id,
    turnId: owner.turn_id,
    attemptId,
    events: [
      { ...owner, id: randomUUID(), sequence: 1, kind: 'started', offset: 0 },
      { ...owner, id: randomUUID(), sequence: 2, kind: 'delta', offset: 0, text: body },
      { ...owner, id: randomUUID(), sequence: 3, kind: 'finished', offset, sha256: digest(body) },
    ],
    sequence: 3,
    gap: false,
    sealed: false,
    unconfirmedBefore: 0,
    conflicts: [],
  }
}

function managedResearch(overrides: Record<string, unknown> = {}): LiveResearch {
  return researchFixture({
    config: fakeConfig,
    status: 'running',
    phase: 'writing',
    errors: [],
    report: '',
    reportVersions: [],
    execution: receiptFixture(),
    turns: [
      {
        id: identity.turn_id,
        text: '比较两馆',
        submittedAt: 'now',
        transport: 'accepted',
        runId: identity.run_id,
        submissionVersion: 1,
      },
    ],
    ...overrides,
  })
}

for (const entry of ['ledger', 'final field', 'finished event'] as const) {
  test(`stabilize data: managed strict ${entry} waits for the completed checkpoint`, async () => {
    const stream = finishedStream()
    const research = managedResearch({
      ...(entry === 'ledger'
        ? { reportVersions: [version(undefined, { review: undefined })] }
        : entry === 'final field'
          ? { report: text }
          : { reportStreams: [stream] }),
    })
    expect(await confirmResearchReports(research)).toEqual([])
    if (entry === 'finished event') {
      expect(writingDrafts(research.reportStreams![0])[0].text).toBe(text)
      expect(research.report).toBe('')
    }
    const restored = applyReceipt(research, receiptFixture('completed'), {
      active_research_id: identity.research_id,
      active_turn_id: identity.turn_id,
      research_status: 'succeeded',
      research_phase: 'complete',
      final_report: text,
      report_research_id: identity.research_id,
      report_run_id: identity.run_id,
      report_turn_id: identity.turn_id,
      report_attempt_id: identity.attempt_id,
      report_writing_attempt_id:
        entry === 'finished event'
          ? stream.events[0].writing_attempt_id
          : identity.writing_attempt_id,
    })
    expect(restored.report).toBe(text)
    expect((await confirmResearchReports(restored)).map((report) => report.text)).toEqual([text])
  })
}

test('stabilize data: managed accepted light manuscript remains readable under an old configuration', async () => {
  const research = managedResearch({ reportVersions: [version()] })
  const reports = await confirmResearchReports(research)
  expect(reports).toHaveLength(1)
  expect(reports[0].text).toBe(text)
  expect(presentReport(research, reports[0]).lightReview?.issues).toHaveLength(4)
  expect(research.report).toBe('')
})

test('stabilize data: managed accepted strict attempt preserves the previous complete manuscript', async () => {
  const currentText = '# 当前严格稿\n\n当前尝试尚未确认最终检查点。'
  const currentRun = 'synthetic-current-run'
  const receipt = receiptFixture('accepted', {
    run_id: currentRun,
    attempt_id: currentRun,
    event_run_id: currentRun,
    attempts: [
      { run_id: identity.run_id, attempt_id: identity.attempt_id, kind: 'submit' },
      { run_id: currentRun, attempt_id: currentRun, kind: 'resume' },
    ],
  })
  const research = managedResearch({
    execution: receipt,
    turns: [
      {
        id: identity.turn_id,
        text: '比较两馆',
        submittedAt: 'now',
        transport: 'accepted',
        runId: currentRun,
        submissionVersion: 1,
      },
    ],
    report: text,
    reportVersions: [
      version(undefined, { review: undefined }),
      version(undefined, {
        review: undefined,
        run_id: currentRun,
        attempt_id: currentRun,
        version_id: digest(currentText),
        report_sha256: digest(currentText),
        text: currentText,
      }),
    ],
  })
  expect((await confirmResearchReports(research)).map((report) => report.text)).toEqual([text])
  expect(research.report).toBe(text)
})

test('stabilize data: classic strict finished event remains readable before a terminal run', async () => {
  const research = researchFixture({
    config: fakeConfig,
    status: 'running',
    phase: 'writing',
    errors: [],
    report: '',
    reportVersions: [],
    reportStreams: [finishedStream()],
  })
  expect((await confirmResearchReports(research)).map((report) => report.text)).toEqual([text])
  expect(research.report).toBe('')
})

for (const entry of ['ledger', 'other finished attempt'] as const) {
  test(`stabilize data: same SHA with a different writer does not add a version beside ${entry}`, async () => {
    const first = finishedStream()
    const next = finishedStream()
    const research = managedResearch({
      config: { ...fakeConfig, report_policy_version: 2 },
      reportVersions: entry === 'ledger' ? [version()] : [],
      reportStreams: entry === 'ledger' ? [next] : [first, next],
    })
    const reports = await confirmResearchReports(research)
    expect(reports).toHaveLength(1)
    expect(reports[0].reportSha256).toBe(identity.report_sha256)
    expect(reports[0].text).toBe(text)
    if (entry === 'ledger') expect(reports[0].writingAttemptId).toBe(identity.writing_attempt_id)
    expect(research.reportStreams?.flatMap((stream) => writingDrafts(stream))).toHaveLength(
      entry === 'ledger' ? 1 : 2,
    )
  })
}

for (const action of ['retry_report_review', 'revise_report', 'add_report_evidence'] as const) {
  test(`stabilize data: modern ${action} explains its bounded action and charges`, () => {
    const receipt = receiptFixture('completed', {
      recovery: {
        allowed: true,
        reason: action,
        report_action: action,
        report_policy_version: 2,
        report_sha256: identity.report_sha256,
        node: 'final_report_generation',
      },
    })
    const message = executionMessage(receipt)
    expect(message).toContain('按本轮配置计费')
    if (action === 'revise_report') {
      expect(message).toContain('一次整稿写作')
      expect(message).toContain('仅在正文变化时复查新稿')
    } else {
      expect(message).toContain('同稿执行一次独立审阅')
      if (action === 'add_report_evidence') expect(message).toContain('你指定的合规页面')
    }
    expect(message).not.toContain('核验')
    expect(message).not.toContain('必要时修订正文')
  })
}

for (const lastStatus of ['completed', 'failed', 'receipt_unknown', 'awaiting_input'] as const) {
  test(`stabilize public receipt UI: five refusals stay outside four dispatched tasks with ${lastStatus}`, async ({
    page,
  }) => {
    const artifact = JSON.parse(
      readFileSync(
        new URL(
          '../../openspec/changes/archive/2026-12-30-stabilize-research-and-report-delivery/evidence/t16-public-task-receipts.json',
          import.meta.url,
        ),
        'utf8',
      ),
    ) as {
      synthetic: boolean
      isolation: {
        blocked_connections: number
        blocked_storage_attempts: number
        real_external_requests: number
      }
      cases: {
        last_status: string
        rejected_plan_count: number
        dispatched_task_count: number
        rejected_plan_ids: string[]
        receipt: unknown
      }[]
    }
    const fixture = artifact.cases.find((item) => item.last_status === lastStatus)!
    const receipt = submissionReceiptSchema.parse(fixture.receipt)
    expect(artifact.synthetic).toBe(true)
    expect(artifact.isolation.blocked_connections).toBe(0)
    expect(artifact.isolation.blocked_storage_attempts).toBe(0)
    expect(artifact.isolation.real_external_requests).toBe(0)
    expect(fixture.rejected_plan_count).toBe(5)
    expect(fixture.dispatched_task_count).toBe(4)
    const base = liveResearchSchema.parse({
      ...managedResearch(),
      id: receipt.research_id,
      config: { ...fakeConfig, submission_recovery_version: 1 },
      phase: 'research',
      reportIdentity: undefined,
      execution: undefined,
      turns: [
        {
          id: receipt.turn_id,
          text: '合成场馆研究',
          submittedAt: '2026-12-30T12:00:00Z',
          runId: receipt.run_id,
          transport: 'accepted',
          submissionVersion: 1,
        },
      ],
    })
    const restored = liveResearchSchema.parse(
      JSON.parse(JSON.stringify(applyReceipt(base, receipt))),
    )
    expect(restored.execution?.tasks?.map((task) => task.status)).toEqual([
      'completed',
      'completed',
      'completed',
      lastStatus,
    ])
    expect(restored.errors).toEqual([])
    expect(restored.report).toBe('')
    expect(restored.execution?.recovery.allowed).toBe(false)
    const nodes = getResearcherNodes(restored)
    expect(nodes).toHaveLength(4)
    expect(nodes.filter((node) => node.status === 'completed')).toHaveLength(
      lastStatus === 'completed' ? 4 : 3,
    )
    expect(nodes.filter((node) => node.status === 'failed')).toHaveLength(
      lastStatus === 'failed' ? 1 : 0,
    )
    expect(nodes.filter((node) => node.status === 'partial')).toHaveLength(
      lastStatus === 'receipt_unknown' ? 1 : 0,
    )
    expect(nodes.filter((node) => node.status === 'waiting')).toHaveLength(
      lastStatus === 'awaiting_input' ? 1 : 0,
    )

    const fake = await fakeLangGraph(page)
    fake.threads.add(receipt.thread_id)
    fake.runs.push(receipt.run!)
    fake.states.set(receipt.thread_id, {
      active_research_id: receipt.research_id,
      active_turn_id: receipt.turn_id,
      research_status: 'running',
      research_phase: 'research',
      notes: receipt.tasks!.flatMap((task) => (task.note ? [task.note] : [])),
      sources: [],
      research_errors: [],
    })
    const reads: string[] = []
    const writes: string[] = []
    page.on('request', (request) => {
      if (new URL(request.url()).pathname.startsWith('/api/') && request.method() === 'POST')
        writes.push(request.url())
    })
    await page.route(/\/api\/atlas\/threads\/[^/]+\/submissions\/[^/?]+(?:\?|$)/, async (route) => {
      expect(route.request().method()).toBe('GET')
      reads.push(route.request().url())
      await route.fulfill({ json: fixture.receipt })
    })
    await page.goto('/')
    await page.evaluate(
      ({ research, serverThreadId }) => {
        const workspace = JSON.parse(localStorage.getItem('atlas-workspace:v1')!)
        const active = workspace.threads.find(
          (thread: { id: string }) => thread.id === workspace.activeThreadId,
        )
        active.source = 'live'
        active.live = { serverUrl: '/api', threadId: serverThreadId, researches: [research] }
        workspace.graphOpen = true
        localStorage.setItem('atlas-workspace:v1', JSON.stringify(workspace))
      },
      { research: base, serverThreadId: receipt.thread_id },
    )
    await page.reload()
    await expect.poll(() => reads.length).toBeGreaterThan(0)
    await expect(page.getByTestId('research-task')).toHaveCount(4)
    await expect(
      page.locator('[data-testid="research-task"][data-status="completed"]'),
    ).toHaveCount(lastStatus === 'completed' ? 4 : 3)
    await expect(page.locator('[data-testid="research-task"][data-status="failed"]')).toHaveCount(
      lastStatus === 'failed' ? 1 : 0,
    )
    for (const node of nodes)
      await expect(page.locator(`[data-flow-node="${node.id}"]`)).toHaveAttribute(
        'data-status',
        node.status,
      )
    for (const id of fixture.rejected_plan_ids)
      await expect(page.locator(`[data-flow-node="researcher-${id}"]`)).toHaveCount(0)
    if (lastStatus === 'receipt_unknown')
      await expect(
        page.locator('[data-testid="research-task"][data-status="receipt_unknown"]'),
      ).toContainText('回执未知')
    if (lastStatus === 'awaiting_input')
      await expect(
        page.locator('[data-testid="research-task"][data-status="awaiting_input"]'),
      ).toContainText('请补充合成场馆适用范围。')
    await page.getByRole('button', { name: '刷新状态', exact: true }).click()
    await page.reload()
    await expect(page.getByTestId('research-task')).toHaveCount(4)
    await expect(page.locator('[data-testid="research-task"][data-status="failed"]')).toHaveCount(
      lastStatus === 'failed' ? 1 : 0,
    )
    expect(writes).toEqual([])
    expect(fake.submissions).toEqual([])
    expect(fake.runs).toHaveLength(1)
  })
}

test('stabilize data: legacy light success markers retain four advisory issues and independent scope', async () => {
  const research = researchFixture()
  const [report] = await confirmResearchReports(research)
  expect(report.text).toBe(text)
  expect(report.published).toBe(false)
  const presentation = presentReport(research, report)
  expect(presentation.lightReview?.status).toBe('completed')
  expect(presentation.lightReview?.issues).toHaveLength(4)
  expect(presentation.verificationState).toBe('reviewed')
  expect(presentation.researchRestricted).toBe(true)
  expect(presentation.verificationLabel).toContain('2 条重要审阅意见')
  expect(reportRevisionAdvice(report)).toBeUndefined()
  const verification = await reportVerification(report, research.sources, research)
  expect(verification.verifiedIds).toBeUndefined()
  expect(verification.pendingIds).toBeUndefined()
  const exported = exportReport(text, presentation, verification.findings)
  expect(exported).toContain('审阅提示')
  expect(exported).toContain('研究范围受限')
  expect(exported).toContain(issues[0].problem)
  expect(exported).not.toMatch(/核验通过|已发布|已核验 \d+|report_sha256/)
  expect(exported.endsWith(text)).toBe(true)
})

for (const status of ['pending', 'running', 'completed', 'unavailable'] as const) {
  test(`stabilize data: independent ${status} summary survives ledger and local roundtrip`, async () => {
    const research = researchFixture({
      reportVersions: [version(undefined, { report_review_summary: summary(status, []) })],
    })
    const restored = liveResearchSchema.parse(JSON.parse(JSON.stringify(research)))
    const [report] = await confirmResearchReports(restored)
    const presentation = presentReport(restored, report)
    expect(presentation.lightReview?.status).toBe(status)
    expect(report.published).toBe(false)
    if (status === 'completed')
      expect(presentation.verificationLabel).toBe('本次审阅未发现明显问题')
    else expect(presentation.lightReview?.issues).toBeUndefined()
    expect(exportReport(text, presentation)).not.toMatch(/核验通过|已发布|已核验 0|零问题/)
  })
}

for (const [name, damage] of [
  ['missing issue list', { issues: undefined }],
  [
    'malformed required issue',
    { issues: [{ category: 'fact', severity: 'important', problem: '缺少建议' }] },
  ],
  ['wrong body', { report_sha256: digest('another manuscript') }],
  ['wrong writer', { writing_attempt_id: 'another-writer' }],
  ['blank writer', { writing_attempt_id: '   ' }],
  ['missing reviewer', { review_attempt_id: undefined }],
  ['empty reviewer', { review_attempt_id: '' }],
  ['blank reviewer', { review_attempt_id: '   ' }],
] as const) {
  test(`stabilize data: ${name} never borrows the legacy empty success`, async () => {
    const review = { ...legacyReview([]), report_review_summary: { ...summary(), ...damage } }
    const research = researchFixture({ reportVersions: [version(review)] })
    const [report] = await confirmResearchReports(research)
    const presentation = presentReport(research, report)
    expect(presentation.lightReview?.status).toBe('unavailable')
    expect(presentation.lightReview?.issues).toBeUndefined()
    expect(presentation.verificationLabel).not.toMatch(/未发现明显问题|核验通过/)
    expect(report.text).toBe(text)
  })
}

test('stabilize data: known light policy with only old success fields is unavailable', async () => {
  const research = researchFixture({
    reportVersions: [version({ ...identity, status: 'completed', passed: true })],
  })
  const [report] = await confirmResearchReports(research)
  expect(presentReport(research, report).lightReview?.status).toBe('unavailable')
  expect(report.published).toBe(false)
})

test('stabilize data: a genuine strict proof retains its original meaning', async () => {
  const review = reportReviewSchema.parse({
    ...identity,
    status: 'completed',
    passed: true,
    source_support: [
      { claim_id: 1, claim_sha256: digest('合成事实'), evidence: [{ url: source.url }] },
    ],
  })
  const research = researchFixture({
    config: fakeConfig,
    reportVersions: [version(review)],
    errors: [],
  })
  const [report] = await confirmResearchReports(research)
  expect(presentReport(research, report).verificationState).toBe('passed')
  expect(presentReport(research, report).lightReview).toBeUndefined()
  expect(exportReport(text, presentReport(research, report))).toBe(text)
})

async function openMockReport(
  page: Page,
  values: (owner: typeof identity) => Record<string, unknown>,
) {
  await page.route(
    (url) => !['127.0.0.1', 'localhost'].includes(url.hostname),
    (route) => route.abort(),
  )
  const fake = await fakeLangGraph(page)
  Object.assign(fake.config, { report_policy_version: 2 })
  await page.goto('/')
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('合成场馆报告展示')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => fake.runs.length).toBe(1)
  const run = fake.runs[0]
  const owner = {
    ...identity,
    research_id: String(run.metadata.atlas_research_id),
    run_id: run.run_id,
    turn_id: String(run.metadata.atlas_turn_id),
    attempt_id: run.run_id,
    writing_attempt_id: randomUUID(),
  }
  fake.change({
    research_status: 'partial',
    research_phase: 'complete',
    notes: ['合成笔记'],
    sources: [source],
    research_errors: [
      { code: 'researcher_failed', node: 'supervisor_subgraph', message: '乙馆公告仍缺必要限定。' },
    ],
    ...values(owner),
  } as GraphValues)
  await page.getByRole('button', { name: '刷新状态', exact: true }).click()
  const card = page.getByTestId('live-report')
  await expect(card).toContainText('报告已生成', { timeout: 15000 })
  return { fake, card, owner }
}

test('stabilize UI: same-SHA owner refresh preserves expanded reading and a different body resets it', async ({
  page,
}) => {
  const body =
    '# 同稿阅读恢复\n\n## 结论摘要\n\n保持当前稿的展开阅读。\n\n## 实际材料\n\n' +
    '同版合成材料。'.repeat(500)
  const sha = digest(body)
  const { fake, card, owner } = await openMockReport(page, (owner) => ({
    final_report: body,
    report_research_id: owner.research_id,
    report_run_id: owner.run_id,
    report_turn_id: owner.turn_id,
    report_attempt_id: owner.attempt_id,
    report_writing_attempt_id: owner.writing_attempt_id,
    report_versions: [
      version(undefined, {
        ...owner,
        review: undefined,
        version_id: sha,
        report_sha256: sha,
        text: body,
        report_review_summary: {
          ...summary('completed', []),
          report_sha256: sha,
          writing_attempt_id: owner.writing_attempt_id,
        },
      }),
    ],
  }))
  await card.getByRole('button', { name: /^展开全文/ }).click()
  await expect(card).toHaveAttribute('data-collapsed', 'false')
  const advisory = card.getByTestId('report-verification')
  await advisory.locator('summary').press('Enter')
  await expect(advisory.locator('details')).toHaveAttribute('open')
  const updatedWriter = randomUUID()
  const updated = version(undefined, {
    ...owner,
    review: undefined,
    version_id: sha,
    report_sha256: sha,
    writing_attempt_id: updatedWriter,
    text: body,
    report_review_summary: {
      ...summary('completed', []),
      report_sha256: sha,
      writing_attempt_id: updatedWriter,
      review_attempt_id: 'same-body-latest-review',
    },
  })
  fake.change({
    report_writing_attempt_id: updatedWriter,
    report_versions: [updated],
  } as GraphValues)
  await page.getByRole('button', { name: '刷新状态', exact: true }).click()
  await expect
    .poll(() =>
      page.evaluate(() => {
        const workspace = JSON.parse(localStorage.getItem('atlas-workspace:v1')!)
        return workspace.threads
          .find((thread: { id: string }) => thread.id === workspace.activeThreadId)
          .live.researches.at(-1).reportVersions[0].writing_attempt_id
      }),
    )
    .toBe(updatedWriter)
  await expect(card).toHaveAttribute('data-collapsed', 'false')
  await expect(advisory.locator('details')).toHaveAttribute('open')
  await expect(card.getByRole('button', { name: '收起全文', exact: true })).toBeVisible()
  const differentBody = body.replace('同稿阅读恢复', '不同正文阅读')
  const differentSha = digest(differentBody)
  fake.change({
    final_report: differentBody,
    report_versions: [
      updated,
      version(undefined, {
        ...owner,
        review: undefined,
        version_id: differentSha,
        report_sha256: differentSha,
        writing_attempt_id: updatedWriter,
        parent_report_sha256: sha,
        text: differentBody,
        report_review_summary: {
          ...summary('completed', []),
          report_sha256: differentSha,
          writing_attempt_id: updatedWriter,
        },
      }),
    ],
  } as GraphValues)
  await page.getByRole('button', { name: '刷新状态', exact: true }).click()
  await card.getByRole('combobox', { name: '阅读报告版本' }).selectOption(differentSha)
  await expect(card).toContainText('不同正文阅读')
  await expect(card).toHaveAttribute('data-collapsed', 'true')
  expect(fake.runs).toHaveLength(1)
  expect(fake.submissions).toHaveLength(1)
})

test('stabilize UI: legacy light conflicts show classified advice on every surface and in identical exports', async ({
  page,
  context,
}) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  const { fake, card } = await openMockReport(page, (owner) => {
    const review = { ...legacyReview(), ...owner }
    return {
      final_report: text,
      report_research_id: owner.research_id,
      report_run_id: owner.run_id,
      report_turn_id: owner.turn_id,
      report_attempt_id: owner.attempt_id,
      report_writing_attempt_id: owner.writing_attempt_id,
      report_reviews: [review],
      report_versions: [version(review, owner)],
      report_selection: {
        version: 1,
        preferred_report_sha256: identity.report_sha256,
        latest_report_sha256: identity.report_sha256,
        action_report_sha256: identity.report_sha256,
        reason: 'verification_passed',
        stop_reason: null,
      },
    }
  })
  const advisory = card.getByTestId('report-verification')
  await expect(advisory).toContainText('2 条重要审阅意见')
  await advisory.locator('summary').press('Enter')
  await expect(advisory.locator('[data-light-review-issue]')).toHaveCount(4)
  for (const issue of issues) {
    await expect(advisory).toContainText(issue.problem)
    await expect(advisory).toContainText(issue.suggestion)
  }
  await expect(card).not.toContainText('核验通过')
  await expect(card).not.toContainText('已通过完整核验')
  await expect(card).not.toContainText('已核验 0')
  await expect(page.getByTestId('live-status')).toContainText('2 条重要审阅意见')
  await expect(
    page.locator('[data-flow-node="report"] [data-verification-state="reviewed"]'),
  ).toContainText('2 条重要审阅意见')
  await card.getByRole('button', { name: '复制 Markdown' }).click()
  const copied = (await page.evaluate(() => navigator.clipboard.readText())).replace(/\r\n/g, '\n')
  expect(copied).toContain('审阅提示')
  expect(copied).toContain(issues[0].problem)
  expect(copied).not.toMatch(/核验通过|已发布|report_sha256|writing_attempt_id/)
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    card.getByRole('button', { name: '下载 Markdown' }).click(),
  ])
  expect(readFileSync(await download.path(), 'utf8')).toBe(copied)
  expect(copied.endsWith(text)).toBe(true)
  await page.reload()
  await expect(page.getByTestId('live-report')).toContainText('2 条重要审阅意见')
  expect(fake.runs).toHaveLength(1)
  expect(fake.submissions).toHaveLength(1)
})

test('stabilize data: a standalone summary reads without any legacy review or final field', async () => {
  const research = researchFixture({
    report: '',
    reportVersions: [
      version(undefined, { review: undefined, report_review_summary: summary('running') }),
    ],
  })
  const [report] = await confirmResearchReports(research)
  expect(report.text).toBe(text)
  expect(presentReport(research, report).lightReview?.status).toBe('running')
})

test('stabilize data: damaged optional positions and irrelevant passed values preserve valid advice', async () => {
  const feedback = issues.map((issue) => ({
    ...issue,
    location: { private: true },
    source_refs: [-1, 'bad'],
  }))
  const research = researchFixture({
    reportVersions: [version({ ...legacyReview(feedback), passed: 'irrelevant-old-field' })],
  })
  const [report] = await confirmResearchReports(research)
  const presentation = presentReport(research, report)
  expect(presentation.lightReview?.status).toBe('completed')
  expect(presentation.lightReview?.issues).toHaveLength(4)
  expect(
    presentation.lightReview?.issues?.every(
      (issue) => issue.location === undefined && issue.source_refs === undefined,
    ),
  ).toBe(true)
  expect((await reportVerification(report)).findings).toEqual([])
})

for (const status of ['completed', 'unavailable'] as const) {
  test(`stabilize data: latest same-body ${status} attempt supersedes an older opposite result`, async () => {
    const oldSummary = {
      ...summary(status === 'completed' ? 'unavailable' : 'completed', []),
      review_attempt_id: 'older-review',
    }
    const latestSummary = { ...summary(status, []), review_attempt_id: 'latest-review' }
    const old = {
      ...legacyReview([]),
      status: oldSummary.status,
      report_review_summary: oldSummary,
    }
    const latest = { ...legacyReview([]), status, report_review_summary: latestSummary }
    const original = { ...old }
    const research = researchFixture({
      reportVersions: [
        version(old, { report_review_summary: oldSummary, review_history: [old, latest] }),
      ],
    })
    const [report] = await confirmResearchReports(research)
    expect(presentReport(research, report).lightReview?.status).toBe(status)
    expect(presentReport(research, report).lightReview?.review_attempt_id).toBe('latest-review')
    expect(research.reportVersions?.[0].review_history).toHaveLength(2)
    expect(original.passed).toBe(true)
    expect(old).toEqual(original)
  })
}

test('stabilize data: an invalid last same-body history slot never restores an old clean review', async () => {
  const clean = { ...legacyReview([]), report_review_summary: summary('completed', []) }
  const research = researchFixture({
    reportVersions: [
      version(clean, {
        report_review_summary: summary('completed', []),
        review_history: [clean, { corrupted: true }],
      }),
    ],
  })
  const [report] = await confirmResearchReports(research)
  expect(report.text).toBe(text)
  expect(presentReport(research, report).lightReview?.status).toBe('unavailable')
  expect(presentReport(research, report).lightReview?.issues).toBeUndefined()
})

for (const risk of ['important', 'unavailable', 'source-risk', 'clean'] as const) {
  test(`stabilize data: ${risk} revision protects the readable default and keeps the action manuscript`, async () => {
    const revisedText = '# 修订场馆报告\n\n保留各馆适用账户与入口条件。'
    const revisedSha = digest(revisedText)
    const revisedSummary = {
      ...summary(
        risk === 'unavailable' ? 'unavailable' : 'completed',
        risk === 'important' ? issues : [],
      ),
      report_sha256: revisedSha,
      writing_attempt_id: 'revised-writing',
      review_attempt_id: 'revision-review',
    }
    const research = researchFixture({
      reportVersions: [
        version(undefined, { review: undefined, report_review_summary: summary('completed', []) }),
        version(undefined, {
          review: undefined,
          text: revisedText,
          version_id: revisedSha,
          report_sha256: revisedSha,
          writing_attempt_id: 'revised-writing',
          parent_report_sha256: identity.report_sha256,
          report_review_summary: revisedSummary,
          source_risk: risk === 'source-risk',
        }),
      ],
      reportSelection: {
        version: 1,
        preferred_report_sha256: revisedSha,
        latest_report_sha256: revisedSha,
        action_report_sha256: revisedSha,
        reason: 'verification_passed',
        stop_reason: null,
      },
    })
    const reports = await confirmResearchReports(research)
    const selected = reportReadingSelection(research.reportSelection, reports)!
    expect(selected.preferred_report_sha256).toBe(
      risk === 'clean' ? revisedSha : identity.report_sha256,
    )
    expect(selected.latest_report_sha256).toBe(revisedSha)
    expect(selected.action_report_sha256).toBe(revisedSha)
    expect(selected.reason).not.toBe('verification_passed')
    expect(research.reportSelection?.preferred_report_sha256).toBe(revisedSha)
    expect(reports.every((report) => !report.published)).toBe(true)
  })
}

test('stabilize data: independent light and genuine strict manuscripts never borrow each other’s conclusions', async () => {
  const strict = reportReviewSchema.parse({
    ...identity,
    status: 'completed',
    passed: true,
    source_support: [
      { claim_id: 1, claim_sha256: digest('合成事实'), evidence: [{ url: source.url }] },
    ],
  })
  const revisedText = '# 新完整稿\n\n另一份正文保持独立意见。'
  const revisedSha = digest(revisedText)
  const revised = {
    ...legacyReview(),
    report_sha256: revisedSha,
    writing_attempt_id: 'other-writing',
  }
  const research = researchFixture({
    config: fakeConfig,
    reportVersions: [
      version(strict),
      version(revised, {
        text: revisedText,
        version_id: revisedSha,
        report_sha256: revisedSha,
        writing_attempt_id: 'other-writing',
        parent_report_sha256: identity.report_sha256,
      }),
    ],
    reportReviews: [strict, revised],
  })
  const reports = await confirmResearchReports(research)
  const original = reports.find((report) => report.reportSha256 === identity.report_sha256)!
  const current = reports.find((report) => report.reportSha256 === revisedSha)!
  expect(presentReport(research, original).verificationState).toBe('passed')
  expect(presentReport(research, original).lightReview).toBeUndefined()
  expect(presentReport(research, current).lightReview?.issues).toHaveLength(4)
  expect(presentReport(research, current).verificationState).toBe('reviewed')
})

for (const damage of [
  'none',
  'unknown_version',
  'bad_item',
  'wrong_ref',
  'wrong_review',
] as const) {
  test(`gap materials: ${damage} extension preserves advisory issues and belongs only to its manuscript`, async () => {
    const publicSummary = {
      ...summary('completed', issues),
      material_limits: {
        version: damage === 'unknown_version' ? 2 : 1,
        items: [
          {
            ref: damage === 'wrong_ref' ? 999 : 1,
            kind: damage === 'bad_item' ? 'PRIVATE_UNKNOWN' : 'partial',
            body: gapPrivateText,
          },
          { ref: 0, kind: 'not_shown' },
        ],
        internal_selection: gapPrivateText,
      },
    }
    const review = {
      ...legacyReview(),
      review_attempt_id: 'synthetic-review-1',
      report_review_summary: {
        ...publicSummary,
        review_attempt_id:
          damage === 'wrong_review' ? 'other-review' : publicSummary.review_attempt_id,
      },
    }
    const research = researchFixture({
      errors: [],
      reportVersions: [version(review)],
      researchCoverage: gapCoverage(identity.research_id, 'resolved'),
    })
    const [report] = await confirmResearchReports(research)
    const presentation = presentReport(research, report)
    const material = presentation.lightReview?.material_limits?.items ?? []
    expect(material).toHaveLength(damage === 'none' ? 1 : 0)
    expect(presentation.researchRestricted).toBe(false)
    if (damage !== 'wrong_review') expect(presentation.lightReview?.issues).toHaveLength(4)
    else expect(presentation.lightReview?.status).toBe('unavailable')
    const exported = exportReport(report.text, presentation)
    expect(exported.endsWith(text)).toBe(true)
    expect(JSON.stringify({ research, presentation, exported })).not.toContain(gapPrivateText)
    if (damage === 'none')
      expect(exported).toContain('来源 \\[1\\]已保存，本次复查未看到完整正文或条件')
  })
}

test('gap materials UI: ambiguous source version remains a non-clickable manuscript notice', async ({
  page,
}) => {
  const { fake, card } = await openMockReport(page, (owner) => ({
    research_errors: [],
    report_versions: [
      version(undefined, {
        ...owner,
        review: undefined,
        report_review_summary: {
          ...summary('completed', issues),
          writing_attempt_id: owner.writing_attempt_id,
          material_limits: {
            version: 1,
            items: [{ ref: 1, kind: 'ambiguous_version' }],
            private_body: gapPrivateText,
          },
        },
      }),
    ],
  }))
  await card.getByTestId('report-verification').locator('summary').press('Enter')
  const notice = card.getByTestId('review-material-limits')
  await expect(notice).toContainText('来源 [1]有多个正文版本')
  await expect(notice).toContainText('尚不能确定本稿使用的是哪一份')
  await expect(notice.getByRole('link')).toHaveCount(0)
  await expect(card.getByTestId('research-coverage')).toHaveCount(0)
  await expect(card.getByTestId('report-verification')).toContainText('重要问题')
  expect(fake.runs).toHaveLength(1)
  expect(fake.submissions).toHaveLength(1)
})

test('gap materials UI: two versions retain the default and keep material limits out of research counts on reload and export', async ({
  page,
}) => {
  const revisedText = text.replace(
    '甲馆开放时间按公告执行；乙馆入口条件仍须核对',
    '甲馆开放时间按公告执行；乙馆改为按完整条款决定预约',
  )
  const revisedSha = digest(revisedText)
  const { fake, card } = await openMockReport(page, (owner) => {
    const first = {
      ...summary('completed', []),
      report_sha256: identity.report_sha256,
      writing_attempt_id: owner.writing_attempt_id,
      review_attempt_id: 'first-reviewed',
    }
    const revised = {
      ...summary('completed', [
        issues[2],
        { ...issues[0], category: 'citation', source_refs: [1] },
      ]),
      report_sha256: revisedSha,
      writing_attempt_id: 'revision-writer',
      review_attempt_id: 'revision-reviewed',
      material_limits: {
        version: 1,
        items: [{ ref: 1, kind: 'partial' }],
        internal_material: gapPrivateText,
      },
    }
    return {
      research_errors: [],
      research_coverage: gapCoverage(owner.research_id),
      report_versions: [
        version(undefined, { ...owner, review: undefined, report_review_summary: first }),
        version(undefined, {
          ...owner,
          review: undefined,
          text: revisedText,
          version_id: revisedSha,
          report_sha256: revisedSha,
          writing_attempt_id: 'revision-writer',
          parent_report_sha256: identity.report_sha256,
          report_review_summary: revised,
        }),
      ],
      report_selection: {
        version: 1,
        preferred_report_sha256: identity.report_sha256,
        latest_report_sha256: revisedSha,
        action_report_sha256: revisedSha,
        reason: 'latest_report_not_promoted',
        stop_reason: 'important_issues',
      },
    }
  })
  const selection = card.getByRole('combobox', { name: '阅读报告版本' })
  await expect(card.getByTestId('coverage-count')).toHaveText('研究范围受限 · 1 项')
  await expect(page.locator('[data-flow-node="report"]')).toHaveAccessibleName(/研究范围受限，查看节点详情$/)
  await expect(card.getByTestId('review-material-limits')).toHaveCount(0)
  const oldExport = await Promise.all([
    page.waitForEvent('download'),
    card.getByRole('button', { name: '下载 Markdown' }).click(),
  ])
  expect(readFileSync(await oldExport[0].path(), 'utf8')).not.toContain('本稿复查材料提示')
  await selection.selectOption(revisedSha)
  await card.getByTestId('report-verification').locator('summary').press('Enter')
  await expect(card.getByTestId('review-material-limits')).toContainText(
    '来源 [1]已保存，本次复查未看到完整正文或条件',
  )
  await expect(card.getByTestId('report-verification')).toContainText('重要问题')
  await expect(card.getByTestId('coverage-count')).toHaveText('研究范围受限 · 1 项')
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    card.getByRole('button', { name: '下载 Markdown' }).click(),
  ])
  const exported = readFileSync(await download.path(), 'utf8')
  expect(exported).toContain('本稿复查材料提示')
  expect(exported).toContain('重要问题')
  expect(exported.endsWith(revisedText)).toBe(true)
  expect(exported).not.toContain(gapPrivateText)
  await page.reload()
  await expect(selection).toHaveValue(revisedSha)
  await card.getByTestId('report-verification').locator('summary').press('Enter')
  await expect(card.getByTestId('review-material-limits')).toContainText('来源 [1]已保存')
  await selection.selectOption(identity.report_sha256)
  await expect(card.getByTestId('review-material-limits')).toHaveCount(0)
  await expect(card.getByTestId('coverage-first-reason')).toContainText('接入代理')
  expect(fake.runs).toHaveLength(1)
  expect(fake.submissions).toHaveLength(1)
})

test('stabilize data: independent activity uses an overall review label without assertion counts', () => {
  const event = activityEventSchema.parse({
    version: 1,
    id: randomUUID(),
    thread_id: 'synthetic-thread',
    research_id: identity.research_id,
    run_id: identity.run_id,
    turn_id: identity.turn_id,
    sequence: 1,
    at: '2026-12-30T12:00:00Z',
    node_id: 'final_report_generation',
    call_id: randomUUID(),
    category: 'model',
    operation: 'report_review',
    kind: 'running',
    attempt: 1,
    max_attempts: 1,
    elapsed_ms: 12,
    phase: 'writing',
    review: {
      id: randomUUID(),
      step: 'light_review',
      batch: 1,
      batches: 1,
      checked: 0,
      total: 0,
      elapsed_ms: 12,
      characters: 2,
    },
  })
  expect(activityTitle(event)).toBe('独立整体审阅')
  expect(activityCaption(event)).toContain('审阅结果')
  expect(activityCaption(event)).not.toMatch(/核验|断言|0\/0|已通过/)
})

for (const status of ['pending', 'running', 'completed', 'unavailable'] as const) {
  test(`stabilize UI: ${status} complete manuscript exports before a terminal checkpoint`, async ({
    page,
    context,
  }) => {
    test.setTimeout(60000)
    await context.grantPermissions(['clipboard-read', 'clipboard-write'])
    const { fake, card } = await openMockReport(page, (owner) => ({
      research_status: ['pending', 'running'].includes(status) ? 'running' : 'partial',
      report_versions: [
        version(undefined, {
          ...owner,
          review: undefined,
          report_review_summary: {
            ...summary(status, []),
            writing_attempt_id: owner.writing_attempt_id,
          },
        }),
      ],
    }))
    const advisory = card.getByTestId('report-verification')
    await expect(advisory).toHaveAttribute('data-review-status', status)
    await advisory.locator('summary').press('Enter')
    await expect(advisory.locator('details')).toHaveAttribute('open')
    await expect(card).not.toContainText('核验通过')
    await expect(card).not.toContainText('已核验 0')
    await card.getByRole('button', { name: '复制 Markdown' }).click()
    const copied = (await page.evaluate(() => navigator.clipboard.readText())).replace(
      /\r\n/g,
      '\n',
    )
    expect(copied).toContain('审阅提示')
    expect(copied.endsWith(text)).toBe(true)
    if (status !== 'completed') expect(copied).not.toContain('未发现明显问题')
    await page.reload()
    await expect(
      page.getByTestId('live-report').getByTestId('report-verification'),
    ).toHaveAttribute('data-review-status', status)
    expect(fake.runs).toHaveLength(1)
    expect(fake.submissions).toHaveLength(1)
  })
}

for (const stop of ['no_effective_next_step', 'tool_decision_unavailable', 'supervisor_decision_not_saved', 'materials_sufficient', 'budget_exhausted']) {
  test(`comparison settlement: pending facts and old ${stop} do not invent a limit`, async () => {
    const research = researchFixture({ status: 'succeeded', phase: 'complete', researchCoverage: gapCoverage(identity.research_id, 'pending'),
      errors: [{ code: 'iteration_limit', node: 'supervisor_subgraph', message: stop }],
      reportVersions: [version(undefined, { review: undefined, report_review_summary: summary('completed', Array.from({ length: 6 }, (_, i) => ({
        category: 'quality', severity: 'suggestion', problem: `建议 ${i}`, suggestion: '保留核心材料。' }))) })] })
    const reasons = scopeReasons(research)
    expect(reasons.map(reason => reason.kind)).toEqual(['pending'])
    expect(scopeLabel(reasons)).toBe('研究范围待判断')
    const [report] = await confirmResearchReports(research)
    expect(presentReport(research, report).lightReview?.issues).toHaveLength(6)
    expect(research.status).toBe('succeeded')
    const exported = exportReport(report.text, presentReport(research, report))
    expect(exported).not.toMatch(/研究范围受限|额度已用尽|任务失败/)
    expect(exported.endsWith(text)).toBe(true)
  })
}

test('comparison settlement: empty legacy coverage and a rejected plan do not manufacture budget work', () => {
  const coverage = { ...gapCoverage(identity.research_id, 'pending'), directions: [], explanation: { version: 1, items: [] } }
  const research = researchFixture({ status: 'succeeded', researchCoverage: coverage,
    errors: [{ code: 'iteration_limit', node: 'supervisor_subgraph', message: '主管轮次已结束' },
      { code: 'delegation_rejected', node: 'supervisor_subgraph', message: '未获准计划没有派发' }] })
  expect(scopeReasons(research)).toEqual([])
  const limited = researchFixture({ researchCoverage: gapCoverage(identity.research_id), errors: [] })
  expect(scopeReasons(limited).some(reason => reason.kind === 'scope_difference')).toBe(true)
  expect(scopeLabel(scopeReasons(limited))).toBe('研究范围受限')
})

for (const width of [1440, 320]) {
  test(`stabilize UI: selected-version advice, stable default and keyboard reading at ${width}`, async ({
    page,
    context,
  }, info) => {
    await context.grantPermissions(['clipboard-read', 'clipboard-write'])
    await page.setViewportSize({ width, height: 900 })
    await page.emulateMedia({
      reducedMotion: 'reduce',
      colorScheme: width === 320 ? 'dark' : 'light',
    })
    const revisedText =
      '# 修订场馆报告 🧪\n\n分别保留两馆的账户类型与入口例外 [1]。\n\n## 来源\n\n[1] 公告 https://example.invalid/notice'
    const revisedSha = digest(revisedText)
    const originalIssue = {
      category: 'quality',
      severity: 'suggestion',
      problem: '原稿可精简背景。',
      suggestion: '保留核心场馆条件。',
    }
    const revisedIssue = {
      category: 'fact',
      severity: 'important',
      problem: '修订稿仍缺一个入口例外。',
      suggestion: '按原公告补充例外账户。',
    }
    const { fake, card, owner } = await openMockReport(page, (owner) => {
      const originalReview = { ...legacyReview([originalIssue]), ...owner }
      const revisedReview = {
        ...legacyReview([revisedIssue]),
        ...owner,
        report_sha256: revisedSha,
        writing_attempt_id: 'revised-writer',
      }
      return {
        final_report: revisedText,
        report_research_id: owner.research_id,
        report_run_id: owner.run_id,
        report_turn_id: owner.turn_id,
        report_attempt_id: owner.attempt_id,
        report_writing_attempt_id: 'revised-writer',
        report_reviews: [originalReview, revisedReview],
        report_versions: [
          version(originalReview, owner),
          version(revisedReview, {
            ...owner,
            text: revisedText,
            version_id: revisedSha,
            report_sha256: revisedSha,
            writing_attempt_id: 'revised-writer',
            parent_report_sha256: identity.report_sha256,
          }),
        ],
        report_selection: {
          version: 1,
          preferred_report_sha256: revisedSha,
          latest_report_sha256: revisedSha,
          action_report_sha256: revisedSha,
          reason: 'verification_passed',
          stop_reason: null,
        },
      }
    })
    const select = card.getByRole('combobox', { name: '阅读报告版本' })
    await expect(select).toHaveValue(identity.report_sha256)
    await expect(card).toContainText('新稿仍有重要审阅意见，保留此前默认稿')
    const advisory = card.getByTestId('report-verification')
    await advisory.locator('summary').press('Enter')
    await expect(advisory).toContainText(originalIssue.problem)
    await expect(advisory).not.toContainText(revisedIssue.problem)
    await select.focus()
    await expect(select).toBeFocused()
    await select.press('ArrowUp')
    await select.press('Enter')
    await expect(select).toHaveValue(revisedSha)
    await expect(card).toContainText('修订场馆报告')
    await advisory.locator('summary').press('Enter')
    await expect(advisory).toContainText(revisedIssue.problem)
    await expect(advisory).not.toContainText(originalIssue.problem)
    await expect(card.getByTestId('light-revision-summary')).toContainText('基于第 1 版修订')
    await expect(card).not.toContainText('已通过完整核验')
    await expect(card.getByTestId('revision-advice')).toHaveCount(0)
    await card.getByRole('button', { name: '复制 Markdown' }).click()
    const copied = (await page.evaluate(() => navigator.clipboard.readText())).replace(
      /\r\n/g,
      '\n',
    )
    expect(copied).toContain(revisedIssue.problem)
    expect(copied).not.toContain(originalIssue.problem)
    expect(copied.endsWith(revisedText)).toBe(true)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(
      true,
    )
    await page.screenshot({
      path: info.outputPath(`light-report-versions-${width}.png`),
      fullPage: true,
    })
    await select.focus()
    await select.press('ArrowDown')
    await select.press('Enter')
    await expect(select).toHaveValue(identity.report_sha256)
    const improved = {
      ...legacyReview([]),
      ...owner,
      report_sha256: revisedSha,
      writing_attempt_id: 'revised-writer',
    }
    fake.change({
      report_reviews: [improved],
      report_selection: {
        version: 1,
        preferred_report_sha256: revisedSha,
        latest_report_sha256: revisedSha,
        action_report_sha256: revisedSha,
        reason: 'review_completed_without_important_issues',
        stop_reason: null,
      },
    } as GraphValues)
    await page.getByRole('button', { name: '刷新状态', exact: true }).click()
    await expect(select).toHaveValue(identity.report_sha256)
    await page.reload()
    await expect(
      page.getByTestId('live-report').getByRole('combobox', { name: '阅读报告版本' }),
    ).toHaveValue(identity.report_sha256)
    expect(fake.runs).toHaveLength(1)
    expect(fake.submissions).toHaveLength(1)
  })
}
