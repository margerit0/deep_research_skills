import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { fakeLangGraph } from './langgraph-fixture'

const id = '2b1c0951-68b1-45af-b8a8-ffd32661eca3'
const parent = 'a'.repeat(64)
const revision = 'b'.repeat(64)
const json = (value: unknown) => ({
  name: 'input.json',
  mimeType: 'application/json',
  buffer: Buffer.from(JSON.stringify(value)),
})
const sets = ['development', 'selection', 'final']
const pair = {
  example_id: 'example',
  baseline: { criteria_coverage_score: 0, source_support_score: 1 },
  candidate: { criteria_coverage_score: 0.75, source_support_score: 1 },
}
const pass = { status: 'pass', reasons: [], pairs: [pair] }
const skill = {
  name: 'product-comparison',
  description: '研究产品之间的差异',
  when_to_use: '产品对比',
  evolvable: true,
  active: parent,
  disk: parent,
  versions: [
    { revision: parent, body: '# 产品对比方法论' },
    { revision, body: '归档版本正文' },
  ],
}
const moreSkills = ['academic-research', 'news-timeline', 'people-research'].map((name, i) => {
  const active = ['c', 'd', 'e'][i].repeat(64)
  return { ...skill, name, active, disk: active, versions: [{ revision: active, body: name }] }
})
const summary = {
  id,
  skill: 'product-comparison',
  name: '配对验证',
  created: '2026-01-01T00:00:00Z',
  state: 'ready',
  stage: 'development',
}
function experiment() {
  return {
    ...summary,
    parent_revision: parent,
    disk: parent,
    budget: { candidates: 2 },
    gates: { coverage_gain: 0.05 },
    datasets: Object.fromEntries(sets.map((k) => [k, { dataset_id: k, version: '1', count: 1 }])),
    failure: null,
    rejected: [],
    hypotheses: [] as unknown[],
    frozen: null as null | string,
    candidates: [] as unknown[],
    attempts: [] as unknown[],
  }
}
async function setup(page: Page) {
  const fake = await fakeLangGraph(page)
  fake.config.skill_evolution_version = 1
  const data = experiment()
  const posts: Record<string, unknown>[] = []
  const reads: string[] = []
  await page.route(/\/api\/atlas\/skill-evolution(\/.*)?$/, async (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (request.method() === 'POST') {
      const body = request.postDataJSON()
      posts.push(body)
      if (path.endsWith('/experiments')) {
        data.skill = body.skill
        data.parent_revision = body.parent_revision
        data.disk = body.parent_revision
      }
      return route.fulfill({ json: path.endsWith('/actions') ? { accepted: true } : { id } })
    }
    if (path.endsWith(id)) {
      reads.push(data.state)
      return route.fulfill({ json: data })
    }
    if (path.endsWith('/report')) {
      return route.fulfill({ contentType: 'text/markdown', body: '# Skill evolution' })
    }
    return route.fulfill({
      json: {
        skills: [...moreSkills, skill, { ...skill, evolvable: false, name: 'custom-skill' }],
        experiments: [{ ...summary, skill: data.skill }],
        unreadable: 0,
      },
    })
  })
  return { posts, data, reads }
}

test('diagnosis, generation and selection stay separate and show failed stages', async ({
  page,
}) => {
  const { data, posts } = await setup(page)
  data.stage = 'diagnose'
  await page.goto('/#skill-evolution/' + id)
  await page.getByRole('button', { name: '诊断失败原因' }).click()
  data.stage = 'generate'
  data.hypotheses = [
    {
      id: 'h',
      cause: 'skill_content',
      hypothesis: '缺少交叉验证',
      counterevidence: ['可能是检索失败'],
      validation: ['核对每一项来源'],
      evidence_refs: ['example/feedback'],
    },
  ]
  await page.getByRole('button', { name: '确认诊断失败原因' }).click()
  await expect(page.getByText('缺少交叉验证')).toBeVisible()
  await page.getByRole('button', { name: '生成候选' }).click()
  data.stage = 'selection'
  data.candidates = ['1', '2'].map((key) => ({
    id: key,
    revision,
    rationale: '修订方案 ' + key,
    hypothesis_id: 'h',
    expected_improvements: ['覆盖率'],
    impact_scope: ['来源'],
    diff: '+修订内容',
    document: '方法',
    decisions: {},
  }))
  await page.getByRole('button', { name: '确认生成候选' }).click()
  await page.getByRole('button', { name: '候选 2' }).click()
  await expect(page.getByText('修订方案 2')).toBeVisible()
  await page.getByRole('button', { name: '运行选择集' }).click()
  data.state = 'interrupted'
  await page.getByRole('button', { name: '确认运行选择集' }).click()
  await expect(page.getByText(/已有记录已保留/)).toBeVisible()
  await expect(page.getByRole('button', { name: '运行选择集' })).toHaveCount(0)
  expect(posts.map((p) => p.action)).toEqual(['diagnose', 'generate', 'selection'])
  expect(posts.every((p) => p.allow_external === true)).toBeTruthy()
})

test('old services keep the original research controls', async ({ page }) => {
  await fakeLangGraph(page)
  await page.goto('/')
  await expect(page.getByRole('button', { name: '查看后端模型' })).toBeVisible()
  await expect(page.getByText('Skill 进化中心')).toHaveCount(0)
})

test('browse archived documents, create a sealed experiment and authorize exactly one stage', async ({
  page,
}) => {
  const { posts, reads, data } = await setup(page)
  await page.goto('/')
  await page.getByRole('button', { name: 'Skill 进化中心' }).click()
  await expect(page.getByText('产品对比方法论')).toBeVisible()
  await page.getByRole('button', { name: /版本历史/ }).click()
  await page.getByRole('button', { name: /已归档/ }).click()
  await expect(page.getByText('归档版本正文')).toBeVisible()
  await page.getByRole('button', { name: 'custom-skill' }).click()
  await expect(page.getByText('仅供查阅')).toBeVisible()
  await page.getByRole('button', { name: /产品对比.*可创建实验/ }).click()
  await page.getByRole('button', { name: '新建实验' }).click()
  await page.getByLabel('实验名称').fill('我的实验')
  await page.getByLabel(/最低覆盖率增幅/).fill('8')
  const inputs = page.locator('input[type=file]')
  for (const [i, k] of sets.entries()) {
    await inputs.nth(i).setInputFiles(
      json({
        dataset_id: k,
        version: 'v1',
        examples: [
          { id: k, inputs: { research_topic: k }, reference_outputs: { criteria: ['unit'] } },
        ],
      }),
    )
  }
  await page.getByRole('button', { name: '创建实验', exact: true }).click()
  await expect(page.getByRole('button', { name: '运行开发集' })).toBeVisible()
  expect(posts).toHaveLength(1)
  expect(posts[0]).toMatchObject({
    name: '我的实验',
    skill: 'product-comparison',
    parent_revision: parent,
    gates: { coverage_gain: 0.08 },
  })
  await page.getByRole('button', { name: '运行开发集' }).click()
  await page.getByRole('button', { name: '取消' }).click()
  expect(posts).toHaveLength(1)
  await page.getByRole('button', { name: '运行开发集' }).click()
  data.state = 'running'
  await page.getByRole('button', { name: '确认运行开发集' }).click()
  await expect(page.getByRole('progressbar')).toBeVisible()
  await page.reload()
  await expect(page.getByRole('progressbar')).toBeVisible()
  data.state = 'ready'
  data.stage = 'diagnose'
  await expect(page.getByRole('button', { name: '诊断失败原因' })).toBeVisible({ timeout: 8000 })
  expect(reads.length).toBeGreaterThan(2)
  expect(posts.slice(1)).toEqual([{ action: 'development', allow_external: true }])
  await page.getByRole('button', { name: '返回研究' }).click()
  await expect(page.getByRole('button', { name: 'Skill 进化中心' })).toBeVisible()
})

test('inspect missing scores, import accounting and confirm frozen revisions', async ({ page }) => {
  const { data, posts } = await setup(page)
  data.stage = 'freeze'
  const candidate = {
    id: '1',
    revision,
    rationale: '补足覆盖范围',
    hypothesis_id: 'h',
    expected_improvements: ['覆盖率'],
    impact_scope: ['来源'],
    diff: '-旧方法\n+按维度核对来源',
    document: '新方法',
    decisions: {
      selection: { ...pass, status: 'insufficient_evidence', reasons: ['run: unknown tokens'] },
    },
  }
  data.candidates = [candidate]
  data.attempts = [
    {
      run_id: 'run',
      example_id: 'example',
      split: 'selection',
      arm: '1',
      status: 'complete',
      feedback: [],
      statistics: { tokens: null },
      accounted: false,
      result_digest: parent,
      violations: [],
      error: null,
    },
  ]
  await page.goto('/#skill-evolution/' + id)
  await expect(page.getByText('+按维度核对来源')).toBeVisible()
  await expect(page.getByText('证据不足', { exact: true })).toBeVisible()
  await expect(page.getByRole('cell', { name: '0%', exact: true })).toBeVisible()
  await expect(page.getByRole('cell', { name: '缺失' })).toHaveCount(3)
  await expect(page.getByRole('button', { name: '冻结候选 1' })).toBeDisabled()
  await page.getByText(/选择集 · example · 候选 1/).click()
  await page.getByText('查看本次成本凭证格式').click()
  await expect(page.getByText(/"result_digest"/)).toContainText(parent)
  await page.getByLabel('导入成本凭证').setInputFiles(json({ run_id: 'run' }))
  candidate.decisions.selection = pass
  await page.getByRole('button', { name: '确认导入成本凭证' }).click()
  await page.getByRole('button', { name: '冻结候选 1' }).click()
  data.frozen = '1'
  data.stage = 'final'
  await page.getByRole('button', { name: '确认冻结候选' }).click()
  await page.getByRole('button', { name: '运行最终测试' }).click()
  data.candidates = [{ ...candidate, decisions: { selection: pass, final: pass } }]
  data.stage = 'promote'
  await page.getByRole('button', { name: '确认运行最终测试' }).click()
  await page.getByRole('button', { name: '上线候选 1' }).click()
  data.stage = 'rollback'
  data.state = 'promoted'
  data.disk = revision
  await page.getByRole('button', { name: '确认上线候选' }).click()
  await page.getByRole('button', { name: '回滚版本' }).click()
  data.state = 'rolled_back'
  data.disk = parent
  await page.getByRole('button', { name: '确认回滚版本' }).click()
  await expect(page.getByText('已回滚', { exact: true })).toBeVisible()
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: '下载报告' }).click()
  expect((await download).suggestedFilename()).toBe('experiment-' + id + '.md')
  expect(posts.map((p) => p.action)).toEqual(['account', 'freeze', 'final', 'promote', 'rollback'])
  for (const i of [1, 3, 4])
    expect(posts[i]).toMatchObject({ candidate: '1', confirm_revision: revision })
})

test('select another target without losing form data and bind its own revision', async ({
  page,
}) => {
  const { posts } = await setup(page)
  await page.goto('/#skill-evolution/academic-research')
  await page.getByRole('button', { name: '新建实验' }).click()
  const target = page.getByLabel('目标 Skill')
  await expect(target).toBeEnabled()
  await expect(target).toHaveValue('academic-research')
  await expect(target.locator('option')).toHaveText([
    '产品对比',
    '学术研究',
    '时间线梳理',
    '人物调研',
  ])
  await page.getByLabel('实验名称').fill('跨版本验证')
  const files = page.locator('input[type=file]')
  for (const [i, k] of sets.entries()) {
    await files.nth(i).setInputFiles(json({ dataset_id: k }))
  }
  await target.selectOption('news-timeline')
  await expect(page.locator('main .ev-mono')).toContainText('news-timeline · dddddddddd')
  await target.selectOption('people-research')
  await expect(page.locator('main .ev-mono')).toContainText('people-research · eeeeeeeeee')
  await expect(page.getByLabel('实验名称')).toHaveValue('跨版本验证')
  await page.getByRole('button', { name: '创建实验', exact: true }).click()
  await expect(page.locator('main .ev-mono')).toContainText(
    '人物调研 · people-research · 基线 eeeeeeeeee',
  )
  await expect(page.getByRole('navigation').getByText(/人物调研 · 开发集评估/)).toBeVisible()
  expect(posts).toHaveLength(1)
  expect(posts[0]).toMatchObject({
    name: '跨版本验证',
    skill: 'people-research',
    parent_revision: moreSkills[2].active,
  })
})

test('mobile navigation and form fit narrow screens', async ({ page }) => {
  await setup(page)
  await page.setViewportSize({ width: 360, height: 740 })
  await page.goto('/')
  await page.getByRole('button', { name: '打开最近对话' }).click()
  await page.getByRole('button', { name: 'Skill 进化中心' }).click()
  await page.getByLabel('切换方法或实验').selectOption('news-timeline')
  await page.getByRole('button', { name: '新建实验' }).click()
  await expect(page.getByLabel('目标 Skill')).toHaveValue('news-timeline')
  await page.reload()
  await expect(page.getByLabel('目标 Skill')).toHaveValue('news-timeline')
  await expect(page.getByLabel('实验名称')).toBeVisible()
  for (const route of ['new', id]) {
    await page.getByLabel('切换方法或实验').selectOption(route)
    await expect(page.locator('.ev-card').first()).toBeVisible()
    expect(
      await page.locator('.ev-scroll').evaluate((el) => el.scrollWidth - el.clientWidth),
    ).toBeLessThanOrEqual(1)
  }
})
