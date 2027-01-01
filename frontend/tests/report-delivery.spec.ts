import { expect, test, type Page } from '@playwright/test'
import { createHash, randomUUID } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { fakeLangGraph } from './langgraph-fixture'
import type { ReportEvent } from '../src/data/liveSchema'
import { annotatePendingReport } from '../src/data/reportAnnotations'
import { gapCoverage } from './research-gap-fixture'
import { researchCoverageSchema } from '../src/data/researchCoverage'

const digest = (text: string) => createHash('sha256').update(text).digest('hex')
const refresh = (page: Page) => page.getByRole('button', { name: '刷新状态', exact: true }).click()
const first = '方案甲已提供明确的使用说明 [1]。'
const second = '条件 🐳 需要核对 [官网](https://example.com/source) 和 `命令`，保留 **原文**。'
const third = '预算口径尚待确认 🐍 [1]。'
const markdown = [
  '# 原创核验报告 🐳',
  '## 结论摘要',
  first,
  '摘要背景与适用条件。'.repeat(50),
  '## 证据与比较',
  second,
  '已有说明与原始材料。'.repeat(350),
  `| 项目 | 条件 |\n| --- | --- |\n| 预算 | ${third} |`,
  '## 来源',
  '[1] 原创测试来源 https://example.com/source',
].join('\n\n')
const locations = [first, second, third].map((text) => {
  const start = markdown.indexOf(text)
  return {
    start: [...markdown.slice(0, start)].length,
    end: [...markdown.slice(0, start + text.length)].length,
    sha256: digest(text),
  }
})

test('delivery: pending research and six suggestions preserve success through refresh and export', async ({ page }) => {
  await page.route(url => !['127.0.0.1', 'localhost'].includes(url.hostname), route => route.abort())
  const fake = await fakeLangGraph(page)
  Object.assign(fake.config, { report_policy_version: 2 })
  await page.setViewportSize({ width: 360, height: 900 })
  await page.goto('/')
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('合成比较的已选问题')
  await page.getByRole('button', { name: '发送消息', exact: true }).click()
  await expect.poll(() => fake.runs.length).toBe(1)
  const run = fake.runs[0]
  const body = '# 完整比较报告\n\n双方材料已取得，适用条件尚待判断。[1]\n\n## 来源\n[1] 合成原文 https://example.com/source'
  const sha = digest(body), writing = randomUUID()
  const owner = { research_id: String(run.metadata.atlas_research_id), turn_id: String(run.metadata.atlas_turn_id), run_id: run.run_id,
    attempt_id: run.run_id, writing_attempt_id: writing, report_sha256: sha }
  fake.change({ research_status: 'succeeded', research_phase: 'complete', notes: ['双方已保存的实际材料'],
    sources: [{ title: '合成原文', url: 'https://example.com/source' }], research_coverage: researchCoverageSchema.parse(gapCoverage(owner.research_id, 'pending')),
    research_errors: [{ code: 'iteration_limit', node: 'supervisor_subgraph', message: '主管轮次已用完' }],
    final_report: body, report_research_id: owner.research_id, report_run_id: owner.run_id, report_turn_id: owner.turn_id,
    report_attempt_id: owner.attempt_id, report_writing_attempt_id: writing,
    report_versions: [{ ...owner, version_id: sha, parent_report_sha256: null, complete: true, text: body,
      report_review_summary: { version: 2, status: 'completed', report_sha256: sha, writing_attempt_id: writing, review_attempt_id: 'review-six',
        issues: Array.from({ length: 6 }, (_, i) => ({ category: 'quality', severity: 'suggestion', problem: `精简建议 ${i}`, suggestion: '保留已选问题的依据。' })) } }] })
  await refresh(page)
  const card = page.getByTestId('live-report').last()
  await expect(card).toContainText('报告已生成', { timeout: 15000 })
  await expect(card).toContainText('研究范围待判断')
  await expect(card).not.toContainText('研究范围受限')
  await expect(card).not.toContainText('额度已用尽')
  const reportNode = page.locator('[data-flow-node="report"]')
  await expect(reportNode).toHaveAccessibleName('最终报告，报告已生成，审阅已完成，研究范围待判断，查看节点详情')
  const [download] = await Promise.all([page.waitForEvent('download'), card.getByRole('button', { name: '下载 Markdown' }).click()])
  const exported = readFileSync((await download.path())!, 'utf8')
  expect(exported.endsWith(body)).toBe(true)
  expect(exported).not.toMatch(/研究范围受限|任务失败|额度已用尽/)
  await refresh(page)
  await page.reload()
  await expect(card).toContainText('报告已生成')
  await expect(card).toContainText('研究范围待判断')
  await expect(reportNode).toHaveAccessibleName('最终报告，报告已生成，审阅已完成，研究范围待判断，查看节点详情')
  expect(fake.runs).toHaveLength(1)
  expect(fake.submissions).toHaveLength(1)
})

async function prepare(page: Page, state: 'checking' | 'rejected' | 'unavailable' = 'rejected') {
  const fake = await fakeLangGraph(page)
  Object.assign(fake.config, {
    research_events_version: 1,
    report_events_version: 1,
    report_event_replay_version: 1,
  })
  await page.goto('/')
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('离线核验交付测试')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => fake.runs.length).toBe(1)
  const run = fake.runs[0]
  const writing = randomUUID()
  const events: ReportEvent[] = []
  const append = (kind: ReportEvent['kind'], offset: number, text?: string) =>
    events.push({
      version: 1,
      id: randomUUID(),
      thread_id: run.thread_id,
      run_id: run.run_id,
      research_id: String(run.metadata.atlas_research_id),
      turn_id: String(run.metadata.atlas_turn_id),
      attempt_id: run.run_id,
      writing_attempt_id: writing,
      sequence: events.length + 1,
      at: '2026-12-28T10:00:00Z',
      kind,
      offset,
      ...(text ? { text } : {}),
      ...(kind === 'finished' ? { sha256: digest(markdown) } : {}),
    })
  append('started', 0)
  let offset = 0
  for (let start = 0; start < markdown.length; start += 2000) {
    const text = markdown.slice(start, start + 2000)
    append('delta', offset, text)
    offset += new TextEncoder().encode(text).length
  }
  append('finished', offset)
  if (state === 'rejected') append('failed', offset)
  const review = {
    status: 'completed' as const,
    passed: false as const,
    writing_attempt_id: writing,
    report_sha256: digest(markdown),
    claim_parser_version: 2 as const,
    claim_locations: locations,
    issues: ['请核对适用条件。', '请核对计费周期。', '第二个对象的要求仍需核对。'],
    issue_claim_ids: [2, 3, 0],
    verified_claim_support: [
      {
        claim_id: 1,
        claim_sha256: digest(first),
        evidence: [
          {
            url: 'https://example.com/source',
            start: 0,
            end: 10,
            body_sha256: digest('body'),
            quote_sha256: digest('quote'),
          },
        ],
      },
    ],
    verification_summary: {
      version: 1 as const,
      eligible_ids: [1, 2, 3],
      verified_ids: [1],
      pending_ids: [2, 3],
      findings: [
        { claim_id: 2, message: '请核对适用条件。' },
        { claim_id: 3, message: '请核对计费周期。' },
        { claim_id: 0, message: '第二个对象的要求仍需核对。' },
      ],
    },
  }
  const control = { sealed: state !== 'checking' }
  await page.route(/\/api\/atlas\/threads\/[^/]+\/runs\/[^/]+\/report-events\?/, async (route) => {
    const after = Number(new URL(route.request().url()).searchParams.get('after'))
    return route.fulfill({
      json: {
        version: 1,
        thread_id: run.thread_id,
        run_id: run.run_id,
        research_id: run.metadata.atlas_research_id,
        turn_id: run.metadata.atlas_turn_id,
        status: 'ready',
        journal_id: writing,
        events: events.filter((event) => event.sequence > after),
        next_sequence: events.length,
        last_sequence: events.length,
        has_more: false,
        sealed: control.sealed,
        gap: false,
        reset: false,
        unconfirmed_before_sequence: 0,
      },
    })
  })
  fake.change(
    {
      research_phase: 'writing',
      research_status: state === 'checking' ? 'running' : 'partial',
      notes: ['已有研究材料'],
      sources: [{ title: '原创测试来源', url: 'https://example.com/source' }],
      report_reviews:
        state === 'checking'
          ? []
          : state === 'rejected'
            ? [review]
            : [
                {
                  status: 'unavailable',
                  writing_attempt_id: writing,
                  report_sha256: digest(markdown),
                  error_type: 'ReportReviewBudgetError',
                  diagnostics: { budget_kind: 'review_seconds', limit: 480 },
                },
              ],
    },
    state === 'checking' ? 'running' : 'success',
  )
  await refresh(page)
  const card = page.getByTestId('live-report')
  await expect(card).toContainText('报告已生成')
  return { fake, run, review, control, card }
}

for (const width of [1440, 320]) {
  test(`delivery: locating verified spans preserves Unicode, links, code and tables at ${width}`, async ({
    page,
  }, info) => {
    await page.setViewportSize({ width, height: 900 })
    await page.emulateMedia({ reducedMotion: 'reduce' })
    const { fake, review, card } = await prepare(page)
    const reportNode = page.locator('[data-flow-node="report"]')
    await expect(reportNode).toHaveAttribute('data-status', 'partial')
    await expect(reportNode.locator('.cw-node-state')).toHaveText('报告已生成')
    await expect(reportNode.locator('.cw-node-verification')).toHaveText('有待核实内容')
    await expect(reportNode).toHaveAccessibleName(
      '最终报告，报告已生成，有待核实内容，查看节点详情',
    )
    await expect(page.locator('[data-flow-node="supervisor"]')).not.toHaveAttribute(
      'data-report-state',
      'generated',
    )
    const verification = card.getByTestId('report-verification')
    await expect(verification).toContainText('已核验 1 项 · 待核实 2 项')
    await expect(verification.locator('details')).not.toHaveAttribute('open')
    await verification.locator('summary').press('Enter')
    await expect(verification).toContainText('整稿意见')
    await expect(verification.locator('[data-verification-finding="0"] button')).toHaveCount(0)
    await verification
      .locator('[data-verification-finding="2"]')
      .getByRole('button', { name: '定位原文' })
      .click()
    await expect(card).toHaveAttribute('data-collapsed', 'false')
    const marker = card.locator('[data-verification-claim="2"]')
    await expect(marker).toBeFocused()
    await expect(marker).toHaveAttribute('data-highlight', 'true')
    await expect(card.getByRole('link', { name: '官网', exact: true })).toHaveAttribute(
      'href',
      'https://example.com/source',
    )
    await expect(card.locator('code')).toContainText('命令')
    await verification
      .locator('[data-verification-finding="3"]')
      .getByRole('button', { name: '定位原文' })
      .click()
    await expect(card.locator('td [data-verification-claim="3"]')).toBeFocused()
    await verification.locator('summary').press('Enter')
    await marker.press('Enter')
    await expect(verification.locator('details')).toHaveAttribute('open')
    await expect(verification.locator('[data-verification-finding="2"]')).toBeFocused()
    fake.change({ report_reviews: [{ ...review, warnings: ['来源表保持原样。'] }] })
    await refresh(page)
    await expect(card).toHaveAttribute('data-collapsed', 'false')
    await expect(verification.locator('details')).toHaveAttribute('open')
    await expect(verification).toContainText('来源表保持原样')
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(
      true,
    )
    await page.screenshot({
      path: info.outputPath(`verified-delivery-${width}.png`),
      fullPage: true,
    })
    expect(fake.runs).toHaveLength(1)
    expect(fake.submissions).toHaveLength(1)
    await page.reload()
    await expect(page.getByTestId('live-report')).toContainText('已核验 1 项 · 待核实 2 项')
    expect(fake.runs).toHaveLength(1)
  })
}

for (const state of ['checking', 'rejected', 'unavailable'] as const) {
  test(`delivery: ${state} exports the same complete manuscript and visible warning`, async ({
    page,
    context,
  }) => {
    await context.grantPermissions(['clipboard-read', 'clipboard-write'])
    const { fake, run, card } = await prepare(page, state)
    const originalStatus = state === 'checking' ? 'running' : 'partial'
    const verificationLabel = {
      checking: '核验中',
      rejected: '有待核实内容',
      unavailable: '核验暂未完成',
    }[state]
    const reportNode = page.locator('[data-flow-node="report"]')
    await expect(reportNode).toHaveAttribute('data-status', originalStatus)
    await expect(reportNode).toHaveAttribute('data-report-state', 'generated')
    await expect(reportNode.locator('.cw-node-state')).toHaveText('报告已生成')
    await expect(reportNode.locator('.cw-node-verification')).toHaveText(verificationLabel)
    await expect(reportNode).toHaveAccessibleName(
      `最终报告，报告已生成，${verificationLabel}，查看节点详情`,
    )
    await reportNode.click()
    const inspector = page.getByRole('region', { name: '节点检查器', exact: true })
    await expect(inspector).toHaveAttribute('data-status', originalStatus)
    await expect(inspector.locator('.cw-detail-status')).toHaveText('报告已生成')
    await expect(inspector.locator('.cw-node-verification')).toHaveText(
      `证据核验：${verificationLabel}`,
    )
    await expect(inspector).toContainText(
      `节点执行结果：${state === 'checking' ? '执行中' : '部分完成'}`,
    )
    await inspector.getByRole('tab', { name: '输入 / 输出' }).click()
    await expect(inspector.getByTestId('node-output')).toHaveText(markdown)
    await expect(inspector.locator('.cw-payload-label').filter({ hasText: '输出' })).toContainText(
      '报告已生成',
    )
    await card.getByRole('button', { name: '复制 Markdown' }).click()
    const copied = (await page.evaluate(() => navigator.clipboard.readText())).replace(
      /\r\n/g,
      '\n',
    )
    expect(copied).toContain('核验提示')
    expect(copied.endsWith(markdown)).toBe(true)
    expect(copied).not.toMatch(/#verification-claim-|#reviewed-|report_sha256|writing_attempt_id/)
    const [download] = await Promise.all([
      page.waitForEvent('download'),
      card.getByRole('button', { name: '下载 Markdown' }).click(),
    ])
    expect(readFileSync(await download.path(), 'utf8')).toBe(copied)
    if (state === 'unavailable') {
      await expect(card).toContainText('本轮核验达到时间上限')
      await expect(card).not.toContainText('已核验 0')
      await expect(card).not.toContainText('研究范围受限')
    }
    expect(fake.submissions).toHaveLength(1)
    expect(fake.runs).toHaveLength(1)
    expect(fake.states.get(run.thread_id)?.research_status).toBe(originalStatus)
    expect(fake.states.get(run.thread_id)?.final_report).toBe('')
  })
}

test('annotations: invalid or code-only locations never create clickable markers', () => {
  expect(
    annotatePendingReport('```\n秘密\n```', '```\n秘密\n```', [{ claimId: 1, start: 4, end: 6 }])
      .claims.size,
  ).toBe(0)
  expect(
    annotatePendingReport('正文', '不同正文', [{ claimId: 1, start: 0, end: 2 }]).claims.size,
  ).toBe(0)
})

test('delivery: a trusted published body survives unavailable hashing with consistent states and warning exports', async ({
  page,
  context,
}) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  await page.addInitScript(() => {
    Object.defineProperty(window.crypto, 'subtle', { value: undefined, configurable: true })
  })
  const fake = await fakeLangGraph(page)
  await page.goto('/')
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('已发布报告能力降级测试')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => fake.runs.length).toBe(1)
  const run = fake.runs[0]
  const writing = randomUUID()
  fake.change({
    research_status: 'succeeded',
    research_phase: 'complete',
    final_report: markdown,
    report_research_id: String(run.metadata.atlas_research_id),
    report_run_id: run.run_id,
    report_turn_id: String(run.metadata.atlas_turn_id),
    report_attempt_id: run.run_id,
    report_writing_attempt_id: writing,
    notes: ['已保存的研究材料'],
    sources: [{ title: '原创测试来源', url: 'https://example.com/source' }],
    report_reviews: [
      {
        status: 'completed',
        passed: true,
        writing_attempt_id: writing,
        report_sha256: digest(markdown),
        source_support: [
          {
            claim_id: 1,
            claim_sha256: digest(first),
            evidence: [{ url: 'https://example.com/source' }],
          },
        ],
      },
    ],
  })
  await refresh(page)
  expect(await page.evaluate(() => window.crypto.subtle)).toBeUndefined()
  const card = page.getByTestId('live-report')
  await expect(card).toContainText('报告已生成')
  await expect(card).toHaveAttribute('data-collapsed', 'true')
  await expect(page.getByTestId('live-status')).toContainText('报告已生成')
  await expect(page.getByTestId('live-status')).toHaveAttribute('data-status', 'succeeded')
  await expect(
    page
      .getByRole('complementary', { name: '运行图谱' })
      .locator('.cw-graph-header [role="status"]'),
  ).toHaveText('报告已生成')
  await expect(card.getByTestId('report-verification')).toHaveAttribute(
    'data-verification-state',
    'unknown',
  )
  await expect(card).toContainText('暂无核验记录')
  await expect(card).not.toContainText('核验通过')
  await card.getByRole('button', { name: '复制 Markdown' }).click()
  const copied = (await page.evaluate(() => navigator.clipboard.readText())).replace(/\r\n/g, '\n')
  expect(copied).toContain('核验提示')
  expect(copied).toContain('暂无核验记录')
  expect(copied.endsWith(markdown)).toBe(true)
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    card.getByRole('button', { name: '下载 Markdown' }).click(),
  ])
  expect(readFileSync(await download.path(), 'utf8')).toBe(copied)
  await page.reload()
  await expect(page.getByTestId('live-report')).toContainText('报告已生成')
  await expect(page.getByTestId('live-status')).toContainText('报告已生成')
  await expect(page.getByTestId('live-report')).toContainText('暂无核验记录')
  expect(fake.runs).toHaveLength(1)
  expect(fake.submissions).toHaveLength(1)
})

for (const [name, text] of [
  ['whitespace', ' \t\r\n\u0085\u3000 '],
  ['failed-note marker', ' \r\n\u3000## 研究未完成\n本轮写作未产出完整报告。'],
] as const) {
  test(`delivery: a ${name} final field never exposes a complete card or export`, async ({
    page,
  }) => {
    const fake = await fakeLangGraph(page)
    await page.goto('/')
    await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('无有效完整正文的回读测试')
    await page.getByRole('button', { name: '发送消息' }).click()
    await expect.poll(() => fake.runs.length).toBe(1)
    const run = fake.runs[0]
    fake.change({
      research_status: 'partial',
      research_phase: 'writing',
      final_report: text,
      report_research_id: String(run.metadata.atlas_research_id),
      report_run_id: run.run_id,
      report_turn_id: String(run.metadata.atlas_turn_id),
      report_attempt_id: run.run_id,
      report_writing_attempt_id: randomUUID(),
      notes: ['保留有效研究笔记'],
      sources: [{ title: '保留原始来源', url: 'https://example.com/source' }],
      report_reviews: [
        {
          status: 'unavailable',
          writing_attempt_id: randomUUID(),
          report_sha256: digest(text),
          error_type: 'ReportReviewRequestError',
          diagnostics: { http_status: 504 },
        },
      ],
    })
    await refresh(page)
    await expect(page.getByTestId('live-report')).toHaveCount(0)
    await expect(page.getByRole('button', { name: '复制 Markdown', exact: true })).toHaveCount(0)
    await expect(page.getByRole('button', { name: '下载 Markdown', exact: true })).toHaveCount(0)
    await expect(page.getByTestId('live-status')).not.toContainText('报告已生成')
    const reportNode = page.locator('[data-flow-node="report"]')
    await expect(reportNode.locator('.cw-node-state')).toHaveText('部分完成')
    await expect(reportNode).not.toHaveAttribute('data-report-state', 'generated')
    await expect(reportNode.locator('.cw-node-verification')).toHaveCount(0)
    await reportNode.click()
    await expect(page.locator('#cw-inspector .cw-detail-status')).toHaveText('部分完成')
    const notice = page.getByTestId('report-review-notice')
    await expect(notice).toContainText('核验暂未完成')
    await expect(notice).not.toContainText('报告已生成')
    await expect(page.getByRole('link', { name: '保留原始来源', exact: true })).toBeVisible()
    await page.reload()
    await expect(page.getByTestId('live-report')).toHaveCount(0)
    await expect(notice).toContainText('核验暂未完成')
    expect(fake.runs).toHaveLength(1)
    expect(fake.submissions).toHaveLength(1)
  })
}
