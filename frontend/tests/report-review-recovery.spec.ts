import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { createHash } from 'node:crypto'
import { applySnapshot } from '../src/data/live'
import { decorateReviewedReport } from '../src/data/reviewedReport'
import { graphValuesSchema, liveResearchSchema, reportReviewSchema } from '../src/data/liveSchema'
import type { LiveResearch, ReportReviewResult } from '../src/data/liveSchema'
import { fakeConfig, fakeLangGraph } from './langgraph-fixture'

const digest = (text: string) => createHash('sha256').update(text).digest('hex')
const identity = {
  writing_attempt_id: 'saved-writing-attempt',
  report_sha256: digest('Saved candidate'),
}
const rejected: ReportReviewResult = {
  ...identity,
  status: 'completed',
  passed: false,
  issues: ['统计数字与引用原文不一致。', '该结论没有来源支持。'],
}
const budget: ReportReviewResult = {
  ...identity,
  status: 'unavailable',
  error_type: 'ReportReviewBudgetError',
}
const refresh = (page: Page) => page.getByRole('button', { name: '刷新状态', exact: true }).click()
const notice = (page: Page) => page.getByTestId('report-review-notice')
const saved = (page: Page): Promise<LiveResearch> =>
  page.evaluate(() => {
    const workspace = JSON.parse(localStorage.getItem('atlas-workspace:v1')!)
    return workspace.threads
      .find((thread: { id: string }) => thread.id === workspace.activeThreadId)
      .live.researches.at(-1)
  })

async function setup(page: Page, review: ReportReviewResult) {
  const fake = await fakeLangGraph(page)
  await page.goto('/')
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('审核结果回读测试')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => fake.runs.length).toBe(1)
  fake.change({
    research_status: 'partial',
    research_phase: 'writing',
    notes: ['已保存的研究笔记'],
    sources: [{ title: '原始来源', url: 'https://example.com/source' }],
    report_reviews: [review],
    research_errors: [
      { code: 'report_failed', node: 'final_report_generation', message: '笼统的报告生成失败' },
    ],
  })
  await refresh(page)
  return fake
}

test('Markdown claim locations handle Unicode, table cells and stale spans', async () => {
  const prefix = '## 1. 🧪 结果\n\n| 维度 | 两组 |\n|---|---|\n| 样品 | '
  const fact = '只适用于盐水 [1]'
  const report = prefix + fact + ' |\n'
  const sources = [{ title: '试验', url: 'https://example.com/measurement' }]
  const span = { start: [...prefix].length, end: [...(prefix + fact)].length, sha256: digest(fact) }
  const review = reportReviewSchema.parse({
    ...identity,
    report_sha256: digest(report),
    claim_parser_version: 2,
    status: 'completed',
    passed: true,
    claim_locations: [span],
    source_support: [
      { claim_id: 1, claim_sha256: digest('维度：样品 | 两组 | ' + fact), evidence: sources },
    ],
  })
  expect((await decorateReviewedReport(report, review, sources))?.markdown).toContain(
    prefix + fact + '\u00a0[出处]',
  )
  for (const change of [{ end: span.end + 1 }, { start: 10000 }, { sha256: digest('other') }]) {
    const stale = { ...review, claim_locations: [{ ...span, ...change }] }
    expect(await decorateReviewedReport(report, stale, sources)).toBeUndefined()
  }
  expect(await decorateReviewedReport(report, { ...review, claim_parser_version: 3 }, sources))
    .toBeUndefined()
})

test('inline headings and comparison limits keep provenance on the factual sentence', async () => {
  const heading = '## 说明\n\n**终端代理。**'
  const fact = '可在终端中运行。[1]'
  const scope = '- **边界**：本报告不对性能或成本作优劣判断。'
  const sources = [{ title: 'Documentation', url: 'https://example.com/guide' }]
  const report = heading + ' ' + fact + '\n' + scope + '\n### 来源\n[1] ' + sources[0].url
  const review = reportReviewSchema.parse({
    ...identity,
    report_sha256: digest(report),
    status: 'completed',
    passed: true,
    source_support: [
      { claim_id: 1, claim_sha256: digest(heading), evidence: [], heading_for: 2 },
      { claim_id: 2, claim_sha256: digest(fact), evidence: sources },
      { claim_id: 3, claim_sha256: digest(scope), evidence: [], scope_note: true },
    ],
  })
  const decorated = await decorateReviewedReport(report, review, sources)
  expect(decorated?.references.size).toBe(1)
  expect(decorated?.markdown).toContain(heading + ' ' + fact + '\u00a0[出处]')
})

test('presentation proof survives readback without creating a web reference', async () => {
  const note = '本文对英文引文给出中文释义。'
  const fact = '该工具支持导出。[1]'
  const report = note + '\n\n' + fact
  const sources = [{ title: 'Documentation', url: 'https://example.com/guide' }]
  const proof = {
    version: 1, kind: 'report_presentation', report_sha256: digest(report),
    presentation_report_characters: [...report].length,
    claim_step_sha256: digest('claim-input'), claim_receipt_key: digest('claim-input'),
    claim_decision_sha256: digest('claim-decision'),
    excerpt_step_sha256: digest('excerpt-input'), excerpt_receipt_key: digest('excerpt-input'),
    excerpt_decision_sha256: digest('excerpt-decision'),
  }
  const value = {
    ...identity, status: 'completed', passed: true, report_sha256: digest(report),
    claim_parser_version: 2,
    claim_locations: [
      { start: 0, end: [...note].length, sha256: digest(note), kind: 'presentation_candidate' },
      { start: [...note].length + 2, end: [...report].length, sha256: digest(fact), kind: 'paragraph' },
    ],
    source_support: [
      { claim_id: 1, claim_sha256: digest(note), evidence: [], presentation_note: true,
        presentation_verification: proof },
      { claim_id: 2, claim_sha256: digest(fact), evidence: sources },
    ],
  }
  const review = reportReviewSchema.parse(value)
  expect(review.source_support[0].presentation_verification).toEqual(proof)
  const decorated = await decorateReviewedReport(report, review, sources)
  expect(decorated?.references.size).toBe(1)
  expect(decorated?.markdown).toContain(note + '\n\n' + fact + '\u00a0[出处]')
  for (const change of [
    { presentation_verification: undefined },
    { presentation_note: undefined },
    { presentation_verification: { ...proof, report_sha256: digest('different report') } },
    { presentation_verification: { ...proof, claim_receipt_key: digest('different receipt') } },
    { evidence: sources },
  ]) {
    expect(reportReviewSchema.safeParse({ ...value,
      source_support: [{ ...value.source_support[0], ...change }, value.source_support[1]],
    }).success).toBe(false)
  }
})

test('review results preserve rejection and safe unavailable diagnostics without publication proof', () => {
  const parsed = graphValuesSchema.parse({
    report_reviews: [
      rejected,
      {
        ...budget,
        diagnostics: { used: 12, limit: 12, raw_input: 'PRIVATE_INPUT' },
        private: 'SECRET',
      },
    ],
  })
  expect(parsed.report_reviews).toEqual([
    rejected,
    { ...budget, diagnostics: { used: 12, limit: 12 } },
  ])
  expect(reportReviewSchema.safeParse(rejected).success).toBe(false)
  expect(reportReviewSchema.safeParse(budget).success).toBe(false)
  expect(JSON.stringify(parsed)).not.toContain('PRIVATE_INPUT')
  expect(JSON.stringify(parsed)).not.toContain('SECRET')
})

for (const state of ['running', 'wrong-turn', 'native-error'] as const) {
  test(`review result cannot carry over from an old attempt: ${state}`, () => {
    const research = liveResearchSchema.parse({
      id: 'research',
      prompt: 'Question',
      createdAt: 'now',
      config: fakeConfig,
      turns: [{ id: 'turn', text: 'Question', submittedAt: 'now', transport: 'accepted' }],
      status: 'partial',
      phase: 'writing',
      brief: '',
      report: '',
      messages: [],
      notes: ['Saved notes'],
      sources: [],
      errors: [],
      observations: [],
      reportReviewResult: budget,
    })
    const values = graphValuesSchema.parse({
      active_research_id: 'research',
      active_turn_id: state === 'wrong-turn' ? 'old-turn' : 'turn',
      research_status: 'partial',
      research_phase: 'writing',
      notes: ['Saved notes'],
      report_reviews: [budget],
    })
    const next = applySnapshot(
      research,
      {
        run_id: 'run',
        thread_id: 'thread',
        metadata: {},
        status: state === 'running' ? 'running' : state === 'native-error' ? 'error' : 'success',
      },
      values,
    )
    expect(next.reportReviewResult).toBeUndefined()
    expect(next.report).toBe('')
  })
}

test('rejected report shows its issues and preserves them on reload without another run', async ({
  page,
}) => {
  const fake = await setup(page, rejected)
  await expect(notice(page)).toContainText('报告审核未通过')
  await expect(notice(page).getByRole('listitem')).toHaveText(rejected.issues)
  await expect(page.getByTestId('live-report')).toHaveCount(0)
  await expect(page.getByText('笼统的报告生成失败')).toHaveCount(0)
  expect((await saved(page)).reportReviewResult).toEqual(rejected)
  await page.reload()
  await expect(notice(page)).toContainText(rejected.issues[0])
  expect(fake.submissions).toHaveLength(1)
  expect(fake.runs).toHaveLength(1)
})

const unavailable: { name: string; review: ReportReviewResult; reason: string }[] = [
  {
    name: 'long report deadline',
    review: { ...budget, diagnostics: { budget_kind: 'review_seconds', limit: 1200, used: 1200 } },
    reason: '本轮审核达到 20 分钟上限',
  },
  {
    name: 'review deadline',
    review: { ...budget, diagnostics: { budget_kind: 'review_seconds', limit: 480, used: 480 } },
    reason: '本轮审核达到 8 分钟上限',
  },
  {
    name: 'reasoning loop',
    review: {
      ...budget,
      error_type: 'ReportReviewRequestError',
      diagnostics: { reason: 'reasoning_loop' },
    },
    reason: '检测到重复推理',
  },
  {
    name: 'stalled review',
    review: { ...budget, error_type: 'ReportReviewRequestError', diagnostics: { timeout: 'idle' } },
    reason: '连续 60 秒未收到有效数据',
  },
  { name: 'legacy budget error', review: budget, reason: '本次审核额度已用尽' },
  {
    name: 'diagnosed budget error',
    review: { ...budget, diagnostics: { budget_kind: 'total_requests', used: 12, limit: 12 } },
    reason: '本次审核额度已用尽',
  },
  {
    name: 'gateway timeout',
    review: {
      ...budget,
      error_type: 'ReportReviewRequestError',
      diagnostics: { http_status: 504 },
    },
    reason: '网关超时（504）',
  },
  {
    name: 'invalid review format',
    review: { ...budget, error_type: 'ReportReviewFormatError' },
    reason: '格式无效',
  },
]

for (const { name, review, reason } of unavailable) {
  test(`unavailable review has a distinct recoverable explanation: ${name}`, async ({ page }) => {
    const fake = await setup(page, review)
    await expect(notice(page)).toContainText('报告已生成，审核暂未完成')
    await expect(notice(page)).toContainText(reason)
    await expect(notice(page)).not.toContainText('报告审核未通过')
    await expect(page.getByTestId('live-status')).toHaveAttribute('data-status', 'partial')
    await expect(page.getByTestId('live-report')).toHaveCount(0)
    expect((await saved(page)).notes).toEqual(['已保存的研究笔记'])
    await page.reload()
    await expect(notice(page)).toContainText(reason)
    await refresh(page)
    expect(fake.submissions).toHaveLength(1)
  })
}

test('successful review replaces the unavailable explanation with an owned published report', async ({
  page,
}) => {
  const fake = await setup(page, budget)
  await expect(notice(page)).toBeVisible()
  const run = fake.runs[0]
  const report = '# 已审核报告\n\n已核验结论 [1]。\n\n### 来源\n[1] https://example.com/source'
  fake.change({
    research_status: 'succeeded',
    research_phase: 'complete',
    final_report: report,
    report_research_id: String(run.metadata.atlas_research_id),
    report_run_id: run.run_id,
    report_turn_id: String(run.metadata.atlas_turn_id),
    report_attempt_id: run.run_id,
    report_writing_attempt_id: identity.writing_attempt_id,
    research_errors: [],
    report_reviews: [
      {
        ...identity,
        report_sha256: digest(report),
        status: 'completed',
        passed: true,
        source_support: [
          {
            claim_id: 1,
            claim_sha256: digest('已核验结论 [1]。'),
            evidence: [{ url: 'https://example.com/source' }],
          },
        ],
      },
    ],
  })
  await refresh(page)
  await expect(notice(page)).toHaveCount(0)
  await expect(page.getByTestId('live-status')).toHaveAttribute('data-status', 'succeeded')
  await expect(page.getByTestId('live-report')).toContainText('已核验结论')
  expect((await saved(page)).reportReview?.passed).toBe(true)
})

for (const state of ['succeeded', 'partial', 'wrong-hash', 'wrong-attempt'] as const) {
  test(`published review feedback belongs to the delivered draft: ${state}`, async ({ page }) => {
    const fake = await setup(page, budget)
    const run = fake.runs[0]
    const report = '已核验结论 [1]。\n\n### 来源\n[1] https://example.com/source'
    fake.change({
      research_status: state === 'partial' ? 'partial' : 'succeeded',
      research_phase: 'complete',
      final_report: report,
      report_research_id: String(run.metadata.atlas_research_id),
      report_run_id: run.run_id,
      report_turn_id: String(run.metadata.atlas_turn_id),
      report_attempt_id: run.run_id,
      report_writing_attempt_id: identity.writing_attempt_id,
      research_errors:
        state === 'partial'
          ? [{ code: 'researcher_failed', message: '部分取证未完成', node: 'supervisor_subgraph' }]
          : [],
      report_reviews: [
        {
          ...identity,
          writing_attempt_id: state === 'wrong-attempt' ? 'old' : identity.writing_attempt_id,
          report_sha256: state === 'wrong-hash' ? digest('wrong') : digest(report),
          status: 'completed',
          passed: true,
          warnings: ['引用位置可调整。'],
          suggestions: ['可补充历史版本。'],
          repaired_claim_ids: [1],
          source_support: [
            {
              claim_id: 1,
              claim_sha256: digest('已核验结论 [1]。'),
              evidence: [{ url: 'https://example.com/source' }],
            },
          ],
        },
        { ...rejected, writing_attempt_id: 'failed-optional-revision' },
      ],
    })
    await refresh(page)
    const feedback = page.getByTestId('report-review-feedback')
    await expect(page.getByTestId('live-report')).toContainText('已核验结论')
    await expect(notice(page)).toHaveCount(0)
    if (state.startsWith('wrong')) {
      await expect(feedback).toHaveCount(0)
      return
    }
    await expect(feedback).toContainText('引用位置可调整')
    await expect(feedback).toContainText('已局部修订第 1 条断言')
    await feedback.getByText(/优化建议/).click()
    await expect(feedback.getByText('可补充历史版本。')).toBeVisible()
    await expect(page.getByTestId('live-status')).toHaveAttribute('data-status', state)
    await page.reload()
    await expect(feedback).toContainText('一般问题')
    expect(fake.runs).toHaveLength(1)
  })
}

test('blocking findings stay visible alongside secondary feedback', async ({ page }) => {
  await setup(page, { ...rejected, warnings: ['引用位置可调整。'], suggestions: ['可精简背景。'] })
  await expect(notice(page)).toContainText('需修正的严重问题')
  await expect(notice(page)).toContainText('一般问题')
  await expect(notice(page)).toContainText('优化建议')
  await expect(page.getByTestId('live-report')).toHaveCount(0)
})

test('a local repair can still fail review without publishing the candidate', async ({ page }) => {
  await setup(page, { ...rejected, repaired_claim_ids: [20], reused_claim_ids: [1, 3] })
  await expect(notice(page)).toContainText('已局部修订第 20 条断言')
  await expect(notice(page)).toContainText('已复用 2 条断言的核验依据')
  await expect(notice(page)).toContainText('尚未发布')
  await expect(page.getByTestId('live-report')).toHaveCount(0)
})

test('an invalid edit keeps the original candidate without claiming a repair', async ({ page }) => {
  await setup(page, {
    ...rejected,
    repaired_claim_ids: [2],
    revision_failure: { writing_attempt_id: 'bad' },
  })
  await expect(notice(page)).toContainText('本次修改未能合入')
  await expect(notice(page)).not.toContainText('已局部修订')
  await expect(notice(page)).toContainText(rejected.issues[0])
})

for (const [code, reason] of [
  ['invalid_claim_edit_format', '修改结果格式无效。'],
  ['claim_edit_structure_changed', '修改改变了原有结构或引用。'],
  ['claim_boundaries_changed', '修改拆分或合并了原断言。'],
] as const) {
  test(`a rejected local edit explains its safe ${code} category after reload`, async ({ page }) => {
    const fake = await setup(page, {
      ...rejected,
      revision_failure: {
        writing_attempt_id: 'bad',
        diagnostics: { repair_error_code: code },
      },
    })
    await expect(notice(page)).toContainText(reason)
    await expect(notice(page)).toContainText(rejected.issues[0])
    await expect(page.getByTestId('live-report')).toHaveCount(0)
    await page.reload()
    await expect(notice(page)).toContainText(reason)
    expect(fake.runs).toHaveLength(1)
  })
}

test('unknown local edit diagnostics keep the candidate without exposing arbitrary text', async ({ page }) => {
  const wireReview = {
    ...rejected,
    revision_failure: {
      writing_attempt_id: 'bad',
      diagnostics: { repair_error_code: 'arbitrary_private_model_output', reason: 'untrusted_detail' },
    },
  }
  await setup(page, JSON.parse(JSON.stringify(wireReview)))
  await expect(notice(page)).toContainText('本次修改未能合入')
  await expect(notice(page)).not.toContainText('arbitrary_private_model_output')
  await expect(notice(page)).not.toContainText('untrusted_detail')
  await expect(page.getByTestId('live-report')).toHaveCount(0)
})

test('long review issues wrap within a narrow viewport', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 })
  await setup(page, {
    ...rejected,
    issues: ['https://example.com/' + 'long-evidence-path'.repeat(45)],
  })
  await expect(notice(page)).toBeVisible()
  expect(await notice(page).evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
    true,
  )
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})
