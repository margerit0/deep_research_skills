import { test, expect } from '@playwright/test'
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import type { Page } from '@playwright/test'
import type { ReportReview, ResearchSource } from '../src/data/liveSchema'
import { outlineReport } from '../src/data/reportOutline'
import { decorateReviewedReport } from '../src/data/reviewedReport'
import latest from '../src/data/deepseek-p0-recording.json' with { type: 'json' }
import { fakeLangGraph } from './langgraph-fixture'

const example = (slug: string) =>
  readFileSync(new URL(`../../examples/${slug}.md`, import.meta.url), 'utf8')
    .split('## 📄 最终报告')[1]
    .split('## 🧭 决策与执行轨迹')[0]

const longReport = [
  '# 长篇研究报告',
  ...Array.from(
    { length: 8 },
    (_, index) =>
      `## ${index + 1}. 第 ${index + 1} 节\n\n${'这一节的正文引用了来源 [1]，篇幅足够长以触发折叠。'.repeat(14)}`,
  ),
  '## 结论\n\n长报告的结论摘要 [2]。',
  '### 来源\n\n' +
    Array.from(
      { length: 7 },
      (_, index) => `[${index + 1}] 来源标题 ${index + 1}: https://example.com/${index + 1}`,
    ).join('\n'),
].join('\n\n')

async function finishWith(
  page: Page,
  report: string,
  verified?: { review: ReportReview; sources: ResearchSource[] },
) {
  const fake = await fakeLangGraph(page)
  await page.goto('/')
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('研究测试主题')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => fake.runs.length).toBe(1)
  fake.succeed()
  const run = fake.runs.at(-1)!
  fake.change(
    {
      final_report: report,
      ...(verified && {
        report_run_id: run.run_id,
        report_turn_id: fake.submissions.at(-1)!.input.turn_id,
        report_attempt_id: run.run_id,
        report_writing_attempt_id: verified.review.writing_attempt_id,
        report_reviews: [verified.review],
        sources: verified.sources,
      }),
    },
    'success',
  )
  await page.getByRole('button', { name: '刷新状态', exact: true }).click()
  return page.getByTestId('live-report')
}

test('outline: headings give title, sections, conclusion and numbered sources', () => {
  const outline = outlineReport(
    [
      '# 报告标题',
      '开场导语。',
      '## 一、GIL 状态',
      '正文 [1]。',
      '## 2. C 扩展',
      '正文 [2]。',
      '## 结论',
      '结论正文。',
      '### 来源',
      '[1] 文档一: https://docs.python.org/a',
      '[2] 文档二，https://docs.python.org/b',
    ].join('\n\n'),
  )
  expect(outline.title).toBe('报告标题')
  expect(outline.lead).toBe('开场导语。')
  expect(outline.sections.map((section) => section.heading)).toEqual(['GIL 状态', 'C 扩展'])
  expect(outline.conclusion?.heading).toBe('结论')
  expect(outline.sources).toEqual([
    { index: '1', title: '文档一', url: 'https://docs.python.org/a' },
    { index: '2', title: '文档二', url: 'https://docs.python.org/b' },
  ])
})

test('outline: a report without headings splits on labelled paragraphs', () => {
  const outline = outlineReport(latest.research.report)
  expect(outline.title).toBe('Python 3.13 free-threaded 与默认 GIL 构建对比')
  expect(outline.sections.map((section) => section.heading)).toEqual([
    'GIL 状态',
    'C 扩展兼容性',
    '适用限制',
  ])
  expect(outline.conclusion?.heading).toContain('试用建议')
  expect(outline.sources).toHaveLength(2)
})

test('outline: published examples keep their structure and every source', () => {
  const deepseek = outlineReport(example('deepseek-360'))
  expect(deepseek.title).toBe('DeepSeek 系统性研究报告')
  expect(deepseek.sections).toHaveLength(6)
  expect(deepseek.conclusion?.heading).toBe('结论')
  expect(deepseek.sources.map((source) => source.index)).toEqual(
    Array.from({ length: 11 }, (_, index) => String(index + 1)),
  )
  const iceland = outlineReport(example('iceland-self-drive'))
  expect(iceland.title).toBe('')
  expect(iceland.sections[1].heading).toBe('8 天可执行环岛方案（首次自驾版）')
  expect(iceland.conclusion?.heading).toBe('最终建议')
})

test('outline: headings in code stay in the body and unparsed sources are not dropped', () => {
  const fenced = outlineReport('## 一节\n\n```\n## 不是标题\n```\n\n## 二节\n\n正文')
  expect(fenced.sections.map((section) => section.heading)).toEqual(['一节', '二节'])
  const unparsed = outlineReport('## 分析\n\n正文\n\n## 来源\n\n官方文档与公开报道')
  expect(unparsed.sources).toEqual([])
  expect(unparsed.sections.at(-1)?.body).toContain('官方文档与公开报道')
})

test('card: long reports collapse behind a conclusion summary and expand in place', async ({
  page,
}) => {
  const card = await finishWith(page, longReport)
  await expect(card).toHaveAttribute('data-collapsed', 'true')
  await expect(card.getByRole('heading', { name: '长篇研究报告' })).toBeVisible()
  await expect(card.getByRole('complementary', { name: '结论' })).toContainText('长报告的结论摘要')
  await expect(card.locator('.cw-report-body')).not.toContainText('长报告的结论摘要')
  const toggle = card.getByRole('button', { name: /展开全文/ })
  await expect(card.locator('.cw-report-section')).toHaveCount(1)
  await expect(card.locator('.cw-report-body')).not.toContainText('第 8 节')
  await expect(toggle).toContainText(/还有 \d+ 节/)
  await toggle.click()
  await expect(card).toHaveAttribute('data-collapsed', 'false')
  await expect(card.locator('.cw-report-section')).toHaveCount(8)
  await expect(card.getByRole('complementary', { name: '结论' })).toHaveCount(0)
  await expect(card.locator('.cw-report-body')).toContainText('长报告的结论摘要')
  await expect(card.getByRole('button', { name: '收起全文' })).toHaveAttribute(
    'aria-expanded',
    'true',
  )
  await card.getByRole('button', { name: '收起全文' }).click()
  await expect(card.locator('.cw-report-section')).toHaveCount(1)
})

test('card: citations jump to their source, revealing the full list', async ({ page }) => {
  const card = await finishWith(page, longReport)
  const sources = card.getByRole('region', { name: '报告引用来源' })
  await expect(sources.getByRole('link')).toHaveCount(5)
  await card.getByRole('button', { name: /展开全文/ }).click()
  await card.locator('.cw-report-conclusion [data-cite="2"]').click()
  await expect(sources.locator('[data-source-index="2"]')).toHaveAttribute('data-flash', 'true')
  await expect(sources.getByRole('link')).toHaveCount(7)
  await expect(page).not.toHaveURL(/#/)
  await expect(sources.getByRole('link').first()).toHaveAttribute('href', 'https://example.com/1')
})

test('card: citations stay plain text when the report lists no sources', async ({ page }) => {
  const card = await finishWith(page, '# 无来源报告\n\n结论 [1]。')
  await expect(card).toContainText('[1]')
  await expect(card.locator('[data-cite]')).toHaveCount(0)
  await expect(card.getByRole('region', { name: '报告引用来源' })).toHaveCount(0)
})

test('card: opening summary takes priority and only matching citations navigate', async ({
  page,
}) => {
  const markdown = [
    '# 两种开发方案的比较',
    '## 结论摘要',
    '首要区别 [1][2][20]，代码 `[1]` 和 [示例](https://example.com/) 保持原样。',
    '需要核对的条件。'.repeat(60),
    '摘要末尾。',
    '## 具体比较',
    '| 维度 | 方案一 | 方案二 |\n| --- | --- | --- |\n| 条件 | 独立操作 | 多人协作 |',
    '## 最终建议\n\n结尾的独立建议。',
    '## 来源\n\n[1] 第一项: https://example.com/1\n[2] 第二项: https://example.com/2',
  ].join('\n\n')
  const card = await finishWith(page, markdown)
  const summary = card.getByRole('complementary', { name: '结论摘要' })
  await expect(summary).toContainText('首要区别')
  await expect(summary.getByText('节选')).toBeVisible()
  await expect(card).not.toContainText('摘要末尾')
  await expect(card).not.toContainText('结尾的独立建议')
  await expect(summary.locator('[data-cite]')).toHaveCount(2)
  await expect(summary.locator('code')).toHaveText('[1]')
  await expect(summary.getByRole('link', { name: '示例' })).toHaveAttribute(
    'href',
    'https://example.com/',
  )
  await expect(summary.locator('.cw-report-marker')).toHaveText('[20]')
  await summary.getByRole('link', { name: '来源 2' }).click()
  await expect(card.locator('[data-source-index="2"]')).toHaveAttribute('data-flash', 'true')
  await card.getByRole('button', { name: /展开全文/ }).click()
  await expect(summary).toContainText('摘要末尾')
  await expect(summary.getByText('节选')).toHaveCount(0)
  await expect(card.getByText('结论摘要', { exact: true })).toHaveCount(1)
  await expect(card.getByRole('table')).toBeVisible()
  await expect(card).toContainText('结尾的独立建议')
  await card.getByRole('button', { name: '收起全文' }).click()
  await expect(card).not.toContainText('摘要末尾')
})

const sha256 = (text: string) => createHash('sha256').update(text).digest('hex')
const publicSentence = '在自由线程构建中，导入未标记的 `C-API` 扩展时，GIL 可能启用。'
const privateSentence = '用户补答中的样品颜色为蓝色。'
const firstClaim = `# 核对报告 🐍\n\n${publicSentence}`
const reviewedMarkdown = `${firstClaim}\n\n${privateSentence}`
const acceptedSource = {
  url: 'https://docs.python.org/3.13/howto/free-threading-python.html',
  title: 'Python 官方文档',
}
const review: ReportReview = {
  status: 'completed',
  passed: true,
  writing_attempt_id: 'accepted-attempt',
  report_sha256: sha256(reviewedMarkdown),
  source_support: [
    {
      claim_id: 1,
      claim_sha256: sha256(firstClaim),
      evidence: [
        { url: acceptedSource.url },
        { url: acceptedSource.url },
        { url: 'https://example.test/unread' },
      ],
    },
    {
      claim_id: 2,
      claim_sha256: sha256(privateSentence),
      evidence: [],
      task_replies: [{ task_id: 'B', turn_id: 'test-answer' }],
    },
  ],
}

test('card: reviewed sources appear next to the correct fact without writer citations', async ({
  page,
}) => {
  const card = await finishWith(page, reviewedMarkdown, { review, sources: [acceptedSource] })
  const body = card.locator('.cw-report-body')
  const publicFact = body.locator('p').filter({ hasText: '导入未标记的' })
  const privateFact = body.locator('p').filter({ hasText: privateSentence })
  const link = publicFact.getByRole('link', { name: '核对来源 · Python 官方文档' })
  await expect(link).toHaveAttribute('href', acceptedSource.url)
  await expect(publicFact.getByRole('link')).toHaveCount(1)
  await expect(publicFact.locator('code')).toHaveText('C-API')
  await expect(privateFact.getByText('来自用户补答', { exact: true })).toBeVisible()
  await expect(privateFact.getByRole('link')).toHaveCount(0)
  await expect(body.locator('a[href*="example.test"]')).toHaveCount(0)
})

test('card: saved review metadata cannot annotate a changed report or a mismatched claim', async ({
  page,
}) => {
  const updated = reviewedMarkdown.replace('蓝色', '红色')
  const mismatchedClaim = { ...review, report_sha256: sha256(updated) }
  expect(await decorateReviewedReport(updated, review, [acceptedSource])).toBeUndefined()
  expect(await decorateReviewedReport(updated, mismatchedClaim, [acceptedSource])).toBeUndefined()
  const card = await finishWith(page, updated, {
    review: mismatchedClaim,
    sources: [acceptedSource],
  })
  await expect(card).toContainText('用户补答中的样品颜色为红色')
  await expect(card.locator('[data-reviewed]')).toHaveCount(0)
})

test('card: unverified copy and download include a notice and the complete original Markdown', async ({
  page,
  context,
}) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  const card = await finishWith(page, longReport)
  await card.getByRole('button', { name: '复制 Markdown' }).click()
  await expect(card.getByRole('button', { name: '已复制' })).toBeVisible()
  // The Windows clipboard reads text back with CRLF line endings.
  const copied = await page.evaluate(() => navigator.clipboard.readText())
  const exported = copied.replace(/\r\n/g, '\n')
  expect(exported).toContain('核验提示')
  expect(exported).toContain('暂无核验记录')
  expect(exported.endsWith(longReport)).toBe(true)
  expect(exported).not.toMatch(/#verification-claim-|#reviewed-|writing_attempt|report_sha256/)
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    card.getByRole('button', { name: '下载 Markdown' }).click(),
  ])
  expect(download.suggestedFilename()).toBe('长篇研究报告.md')
  expect(readFileSync(await download.path(), 'utf8')).toBe(exported)
})

test('card: a matching passed publication exports the original without a notice', async ({
  page,
  context,
}) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  const card = await finishWith(page, reviewedMarkdown, { review, sources: [acceptedSource] })
  await expect(card.getByTestId('report-verification')).toContainText('核验通过')
  await card.getByRole('button', { name: '复制 Markdown' }).click()
  const copied = await page.evaluate(() => navigator.clipboard.readText())
  expect(copied.replace(/\r\n/g, '\n')).toBe(reviewedMarkdown)
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    card.getByRole('button', { name: '下载 Markdown' }).click(),
  ])
  expect(readFileSync(await download.path(), 'utf8')).toBe(reviewedMarkdown)
})

test('card: recorded playback shows the whole card, not a shrunken flex item', async ({ page }) => {
  await fakeLangGraph(page)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto('/')
  await page.getByRole('button', { name: '全流程演示', exact: true }).click()
  await page.getByLabel('演示数据来源').selectOption(latest.id)
  await page.getByRole('button', { name: '暂停演示' }).click()
  await page.getByRole('button', { name: '跳转：实际报告与来源', exact: true }).click()
  const card = page.getByTestId('recorded-report')
  await expect(card.locator('.cw-report-section')).toHaveCount(3)
  const height = await card.evaluate((element) => element.getBoundingClientRect().height)
  expect(height).toBeGreaterThan(400)
})

test('card: narrow screens keep the collapsed card inside the viewport', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 })
  const card = await finishWith(page, `${longReport}\n\n| 列一 | 列二 |\n| --- | --- |\n| A | B |`)
  await expect(card).toHaveAttribute('data-collapsed', 'true')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})
