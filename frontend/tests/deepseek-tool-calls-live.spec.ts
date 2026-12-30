import { expect, test } from '@playwright/test'
import { createHash } from 'node:crypto'
import { readFile, mkdir, writeFile } from 'node:fs/promises'
import { resolve, join } from 'node:path'
import { roleLabels } from '../src/data/live'
import { assessLiveProposal, formalCitationSources, liveToolConfiguration, liveToolEnvironment, liveToolQuestion, liveToolRoles, liveToolSubmission, normalizedCitation } from './toolCallsLiveGuard'

test.describe.configure({ mode: 'default', retries: 0 })

test('C17 one real DeepSeek study delivers, reviews and rereads the same report', async ({ page, request, context, baseURL }, info) => {
  test.skip(process.env.ATLAS_DEEPSEEK_TOOL_CALLS_LIVE !== '1', '本项必须显式启用；跳过不是通过')
  test.setTimeout(30 * 60 * 1000)
  liveToolEnvironment(process.env)
  expect(info.retry).toBe(0)
  expect(info.repeatEachIndex).toBe(0)
  const root = resolve('..')
  const directory = process.env.ATLAS_TOOL_CALLS_LIVE_EVIDENCE_DIR ?? join(root, '.local', 'question-plan-deepseek-live')
  await mkdir(directory, { recursive: true })
  const manifest = await readFile(join(root, 'src', 'deep_research', 'tool_calls_live_build.json'))
  const digest = createHash('sha256').update(manifest)
  for (const name of JSON.parse(manifest.toString()).files) {
    digest.update(name + '\0')
    digest.update(await readFile(join(root, name)))
  }
  const build = digest.digest('hex')
  const backend = process.env.ATLAS_BACKEND_URL
  if (!backend) throw new Error('必须显式提供加载本次代码的真实后端')
  const direct = await request.get(`${backend}/atlas/config`, { maxRetries: 0, timeout: 15000 })
  expect(direct.ok(), '首次业务 POST 前核对真实后端').toBe(true)
  const directConfig = await direct.json()
  const scene = createHash('sha256').update(resolve(directory).replaceAll('\\', '/').toLowerCase()).digest('hex')
  const { id, selection } = liveToolConfiguration(directConfig, build, scene)
  const proxied = await request.get('/api/atlas/config', { maxRetries: 0, timeout: 15000 })
  expect(proxied.ok()).toBe(true)
  expect(await proxied.json()).toEqual(directConfig)
  const readAudit = async (): Promise<Record<string, unknown>[]> => (await readFile(join(directory, 'dispatch.jsonl'), 'utf8')
    .catch(() => '')).trim().split('\n').filter(Boolean).map(line => JSON.parse(line))
  expect(await readAudit(), '已有付费现场只能回读，不能重复运行专项任务').toEqual([])
  const evidence: Record<string, unknown> = { build, selectedRevision: id, selection, stages: [], result: 'not_completed' }
  const failures: string[] = []
  const posts: { path: string; turn: string; research: unknown; action: unknown }[] = []
  let receiptPath = ''
  const save = () => writeFile(join(directory, 'browser-acceptance.json'), JSON.stringify({ ...evidence, posts }, null, 2))
  const read = async (path: string) => {
    const reply = await request.get(path, { maxRetries: 0, timeout: 20000 })
    if (!reply.ok()) throw new Error(`只读对账失败: ${reply.status()}`)
    return reply.json()
  }
  await context.route('**/*', async route => {
    const url = new URL(route.request().url())
    if (url.origin === baseURL || ['data:', 'blob:'].includes(url.protocol)) return route.continue()
    return route.abort('blockedbyclient')
  })
  await page.route('**/api/atlas/threads/*/submissions/*', async route => {
    if (route.request().method() !== 'POST') return route.continue()
    const body = route.request().postDataJSON()
    liveToolSubmission(body, selection, posts.length)
    if (posts.length && (body.research_id !== posts[0].research || body.scope.base_turn_id !== posts[0].turn))
      throw new Error('确认必须属于原研究及原提案')
    const path = new URL(route.request().url()).pathname
    posts.push({ path, turn: path.split('/').at(-1)!, research: body.research_id, action: body.scope.action })
    receiptPath = path
    await save()
    return route.continue()
  })
  await page.route('**/api/atlas/threads/*/submissions/*/recoveries/*', route => route.abort('blockedbyclient'))
  await page.route('**/api/threads/*/runs', async route => {
    if (route.request().method() === 'POST') throw new Error('专项验收不能绕过受理层直接重跑')
    return route.continue()
  })
  try {
    await page.goto('/')
    await page.getByRole('button', { name: '查看后端模型', exact: true }).click()
    for (const role of liveToolRoles) await page.getByLabel(`${roleLabels[role]}模型`, { exact: true }).selectOption(id)
    await page.getByLabel('研究预算档位', { exact: true }).selectOption('standard')
    await page.getByRole('button', { name: '查看后端模型', exact: true }).click()
    await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill(liveToolQuestion)
    await page.getByRole('button', { name: '发送消息', exact: true }).click()
    const proposal = page.getByRole('region', { name: '研究范围提案' })
    await expect(proposal.getByRole('button', { name: '确认并开始研究', exact: true })).toBeEnabled({ timeout: 10 * 60 * 1000 })
    expect(posts).toHaveLength(1)
    const proposed = await read(`${receiptPath}?report_policy_version=2`)
    const proposalState = await read(`/api/threads/${proposed.thread_id}/state`)
    evidence.proposal = { thread_id: proposed.thread_id, research_id: proposed.research_id, turn_id: proposed.turn_id,
      run_id: proposed.run_id, status: proposed.status, scope: proposalState.values.scoping,
      usage: proposed.usage_summary }
    const assessment = assessLiveProposal(proposalState.values.scoping, proposalState.values.scoping_question_map)
    evidence.automaticProposal = assessment
    evidence.proposalQuestionMap = proposalState.values.scoping_question_map
    await save()
    if (!assessment.objectValid) throw new Error('两个构建对象无法安全确认，保留本次现场')
    if (!assessment.passed) {
      failures.push('自动提案未逐项保留固定题目的独立问题；人工编辑仅验证安全下游')
      const checkboxes = proposal.getByRole('checkbox')
      for (const checkbox of await checkboxes.all()) await checkbox.uncheck()
      for (const text of ['比较所选两种构建的 GIL 状态', '比较所选两种构建的 C 扩展兼容性', '比较所选两种构建的适用限制']) {
        await proposal.getByLabel('自定义研究方向').fill(text)
        await proposal.getByRole('button', { name: '添加', exact: true }).click()
      }
      evidence.proposalEdits = { reason: assessment, custom_directions: ['比较所选两种构建的 GIL 状态', '比较所选两种构建的 C 扩展兼容性', '比较所选两种构建的适用限制'] }
    }
    expect(proposed.configuration.selection).toEqual(selection)
    await save()
    await proposal.getByRole('button', { name: '确认并开始研究', exact: true }).click()
    await expect.poll(() => posts.length, { timeout: 20000 }).toBe(2)
    let final: Record<string, any> = {}
    await expect.poll(async () => {
      final = await read(`${receiptPath}?report_policy_version=2`)
      evidence.latestReceipt = final
      await save()
      if (['interrupted', 'blocked', 'rejected'].includes(final.status)) throw new Error(`正式任务停止: ${final.status}/${final.reason}`)
      return final.status
    }, { timeout: 20 * 60 * 1000, intervals: [2000, 5000, 10000] }).toBe('completed')
    const state = await read(`/api/threads/${final.thread_id}/state`)
    const runs = await read(`/api/threads/${final.thread_id}/runs?limit=100`)
    const audit = await readAudit()
    evidence.finalState = state
    evidence.runs = runs
    evidence.dispatch = audit
    evidence.usage = final.usage_summary
    evidence.confirmedQuestionScope = state.values.research_constraints?.accepted_scope
    evidence.questionResults = state.values.question_results
    await save()
    if (!Array.isArray(final.tasks))
      throw new Error('正式受理没有可回读的任务记录，无法证明真实研究执行')
    const researcherInputs = audit.filter(row => row.phase === 'investigation').map(row => {
      const task = final.tasks.find((candidate: any) => candidate.id === row.task_id)
      return { request_id: row.request_id, task_id: row.task_id, topic: task?.topic,
        user_input_texts: row.user_input_texts, user_input_sha256: row.user_input_sha256 }
    })
    evidence.actualResearcherInputs = researcherInputs
    await save()
    for (const input of researcherInputs) {
      expect.soft(input.topic, '实际外发必须对应本研究已登记的任务').toBeTruthy()
      expect.soft((input.user_input_texts as string[] | undefined)?.[0],
        '实际发送给研究员的目标必须与准入后保存的目标相同').toBe(input.topic)
    }
    for (const task of final.tasks.filter((candidate: any) => candidate.status === 'completed'))
      expect.soft(researcherInputs.some(input => input.task_id === task.id), '完成任务须有实际研究员输入证据').toBe(true)
    expect(final.configuration.selection).toEqual(selection)
    expect(state.values.effective_config).toEqual(final.configuration)
    expect(state.values.research_phase).toBe('complete')
    expect(runs.find((run: any) => run.run_id === final.run_id)?.status).toBe('success')
    expect.soft(final.report_versions).toHaveLength(1)
    const report = final.report_versions?.[0]
    if (!report) throw new Error('没有可回读的完整初稿')
    expect(report.complete).toBe(true)
    expect(report.research_id).toBe(final.research_id)
    expect(report.text.trim().length).toBeGreaterThan(300)
    expect(createHash('sha256').update(report.text).digest('hex')).toBe(report.report_sha256)
    const review = report.report_review_summary ?? report.review?.report_review_summary
    expect.soft(review?.status).toBe('completed')
    expect.soft(review?.report_sha256).toBe(report.report_sha256)
    expect.soft(review?.writing_attempt_id).toBe(report.writing_attempt_id)
    expect.soft(review?.review_attempt_id).toBeTruthy()
    const actualReviews = audit.filter(row => row.phase === 'verification')
    expect.soft(actualReviews).toHaveLength(1)
    expect.soft(actualReviews[0]?.persisted_report_hashes).toEqual([report.report_sha256])
    expect(audit.filter(row => row.phase === 'revision')).toHaveLength(0)
    expect(final.tasks.some((task: any) => task.status === 'completed')).toBe(true)
    for (const role of ['SCOPING', 'SUPERVISOR', 'RESEARCHER', 'FINAL_REPORT'])
      expect(audit.some(row => row.role === role && row.model_revision === id)).toBe(true)
    expect(audit.some(row => row.kind === 'search' && row.provider === 'official')).toBe(true)
    expect(audit.filter(row => row.kind !== 'search').every(row => row.model_revision === id && row.protocol === 'openai-responses' && row.effort === 'medium')).toBe(true)
    const urls = [...new Set<string>((report.text.match(/https?:\/\/[^\s<>)\]]+/g) ?? []).map((url: string) => url.replace(/[.,;。；]+$/, '')))]
    const cited = [...new Set(urls.filter(url => ['docs.python.org', 'peps.python.org'].includes(new URL(url).hostname)).map(normalizedCitation))]
    const formalCitations = formalCitationSources(report.text)
    evidence.formalCitations = formalCitations
    expect.soft(formalCitations.filter(row => row.bodyCited && cited.includes(row.url)).length).toBeGreaterThanOrEqual(2)
    expect.soft(cited.length).toBeGreaterThanOrEqual(2)
    expect.soft(urls.every(url => ['docs.python.org', 'peps.python.org'].includes(new URL(url).hostname))).toBe(true)
    evidence.citations = cited.map(url => {
      const archive = state.values.source_evidence.find((row: any) => normalizedCitation(row.url) === url && row.text?.trim() && row.body_kind === 'raw_content')
      return { url, captured: !!archive, retained: state.values.sources.some((row: any) => normalizedCitation(row.url) === url),
        body_sha256: archive?.body_sha256, body_characters: archive?.body_characters, excerpt: archive?.text?.slice(0, 500) }
    })
    expect.soft((evidence.citations as { captured: boolean; retained: boolean }[]).every(row => row.captured && row.retained)).toBe(true)
    for (const term of [/GIL/i, /C\s*扩展|扩展模块/, /限制|实验性/]) expect.soft(report.text).toMatch(term)
    await expect(page.getByTestId('live-report')).toContainText('报告已生成', { timeout: 30000 })
    const before = { posts: posts.length, runs: runs.length, audit: audit.length,
      versions: final.report_versions.map((row: any) => row.report_sha256), review }
    evidence.beforeRefresh = before
    await page.reload()
    const current = page.getByRole('navigation', { name: '研究对话导航', exact: true }).locator('.cw-thread-list [aria-current="page"]')
    await expect(current).toHaveCount(1)
    await current.click()
    await expect(page.getByTestId('live-report')).toContainText('报告已生成', { timeout: 30000 })
    const reread = await read(`${receiptPath}?report_policy_version=2`)
    const after = { posts: posts.length, runs: (await read(`/api/threads/${final.thread_id}/runs?limit=100`)).length,
      audit: (await readAudit()).length, versions: reread.report_versions.map((row: any) => row.report_sha256),
      review: reread.report_versions[0].report_review_summary ?? reread.report_versions[0].review?.report_review_summary }
    evidence.afterRefresh = after
    expect(after).toEqual(before)
    evidence.delivery = 'delivered'
    evidence.review = 'completed'
    evidence.researchStatus = state.values.research_status
    await save()
    // Delivery and review remain verified if independent research restrictions
    // exist. Never relabel partial as a successful study to obtain a green test.
    expect(state.values.research_status, '严格任务成功要求；partial 必须据实保留，禁止另开付费任务').toBe('succeeded')
    expect(failures, '提案质量与下游结果独立判定').toEqual([])
    expect(info.errors, '所有原有必验断言仍须通过').toEqual([])
    evidence.result = 'passed'
  } catch (error) {
    evidence.result = 'failed_or_unverified'
    evidence.error = error instanceof Error ? error.message : String(error)
    if (receiptPath) evidence.lastReadOnlyReceipt = await read(`${receiptPath}?report_policy_version=2`).catch(() => undefined)
    throw error
  } finally {
    evidence.dispatch = await readAudit()
    await save()
  }
})
