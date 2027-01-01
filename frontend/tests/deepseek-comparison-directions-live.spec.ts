import { expect, test } from '@playwright/test'
import { createHash } from 'node:crypto'
import { readFile, writeFile } from 'node:fs/promises'
import { resolve, join } from 'node:path'
import { roleLabels } from '../src/data/live'
import { comparisonProposalStructure, formalCitationSources, liveComparisonConfiguration, liveComparisonEnvironment,
  liveComparisonQuestion, liveComparisonSubmission, liveToolRoles, normalizedCitation } from './toolCallsLiveGuard'
import { liveComparisonBuild } from './toolCallsLiveGuard'

test.describe.configure({ mode: 'default', retries: 0 })

function publicState(state: any) {
  const keys = ['active_research_id', 'active_turn_id', 'research_status', 'research_phase', 'supervisor_status',
    'research_iterations', 'research_stop_reason', 'scoping', 'scoping_display', 'scoping_question_map', 'question_results',
    'research_constraints', 'research_coverage', 'coverage_requirements', 'sources', 'source_evidence', 'research_errors',
    'research_brief', 'report_versions', 'report_selection', 'effective_config', 'usage_summary']
  return { values: Object.fromEntries(keys.filter(key => key in state.values).map(key => [key, state.values[key]])) }
}

test('C25 one real comparison delivers, reviews and rereads the selected questions', async ({ page, request, context, baseURL }, info) => {
  test.skip(process.env.ATLAS_DEEPSEEK_COMPARISON_LIVE !== '1', '比较专项需要独立授权；跳过不是通过')
  test.setTimeout(45 * 60 * 1000)
  liveComparisonEnvironment(process.env)
  expect(info.config.workers).toBe(1)
  expect(info.retry).toBe(0)
  expect(info.repeatEachIndex).toBe(0)
  const root = resolve('..')
  const directory = resolve(process.env.ATLAS_TOOL_CALLS_LIVE_EVIDENCE_DIR ?? '')
  if (directory !== join(root, '.local', 'comparison-directions-deepseek-live')) throw new Error('必须使用本工作区固定比较现场')
  const previous = await readFile(join(directory, 'browser-acceptance.json'), 'utf8').then(JSON.parse).catch(() => undefined)
  if (previous?.posts?.length) throw new Error('已有浏览器提交，只能只读对账，不覆盖原始现场')
  const manifest = await readFile(join(root, 'src/deep_research/tool_calls_live_build.json'))
  const digest = createHash('sha256').update(manifest)
  for (const name of JSON.parse(manifest.toString()).files) {
    digest.update(name + '\0')
    digest.update(await readFile(join(root, name)))
  }
  const build = digest.digest('hex')
  const evidence: Record<string, any> = { build, result: 'not_completed', stages: [] }
  const posts: { path: string; turn: string; research: string; action: string; body: unknown }[] = []
  const save = () => writeFile(join(directory, 'browser-acceptance.json'), JSON.stringify({ ...evidence, posts }, null, 2))
  const audit = async (): Promise<Record<string, any>[]> => (await readFile(join(directory, 'dispatch.jsonl'), 'utf8').catch(() => ''))
    .split('\n').filter(Boolean).map(line => JSON.parse(line))
  const read = async (path: string) => {
    const response = await request.get(path, { maxRetries: 0, timeout: 20000 })
    if (!response.ok()) throw new Error(`只读对账失败: ${response.status()}`)
    return response.json()
  }
  const localAssessment = async (name: string) => {
    let value: any
    await expect.poll(async () => {
      value = await readFile(join(directory, name), 'utf8').then(JSON.parse).catch(() => undefined)
      return value?.version
    }, { timeout: 10 * 60 * 1000, intervals: [1000, 2000] }).toBe(1)
    return value
  }
  let receiptPath = ''
  try {
    const backend = process.env.ATLAS_BACKEND_URL
    if (!backend || new URL(backend).hostname !== '127.0.0.1') throw new Error('必须使用明确的本地专用后端')
    const config = await read(`${backend}/atlas/config`)
    const scene = createHash('sha256').update(directory.replaceAll('\\', '/').toLowerCase()).digest('hex')
    const { id, selection } = liveComparisonConfiguration(config, build, scene)
    expect(await read('/api/atlas/config')).toEqual(config)
    const front = await read('/atlas-build')
    liveComparisonBuild(front, build, createHash('sha256').update(root.replaceAll('\\', '/').toLowerCase()).digest('hex'))
    expect(await audit()).toEqual([])
    evidence.preflight = { config, front, selectedRevision: id, selection, scene }
    await save()
    await context.route('**/*', route => {
      const url = new URL(route.request().url())
      return url.origin === baseURL || ['data:', 'blob:'].includes(url.protocol) ? route.continue() : route.abort('blockedbyclient')
    })
    await page.route('**/api/atlas/threads/*/submissions/*', async route => {
      if (route.request().method() !== 'POST') return route.continue()
      const body = route.request().postDataJSON()
      liveComparisonSubmission(body, selection, posts.length)
      if (posts.length && (body.research_id !== posts[0].research || body.scope.base_turn_id !== posts[0].turn)) throw new Error('确认身份必须属于原提案')
      const path = new URL(route.request().url()).pathname
      posts.push({ path, turn: path.split('/').at(-1)!, research: body.research_id, action: body.scope.action, body })
      receiptPath = path
      await save()
      return route.continue()
    })
    await page.route('**/api/atlas/threads/*/submissions/*/recoveries/*', async route => {
      if (route.request().method() === 'POST') {
        await route.abort('blockedbyclient')
        throw new Error('比较专项禁止修订、补证、重审和恢复')
      }
      return route.continue()
    })
    await page.route('**/api/threads/*/runs', async route => {
      if (route.request().method() === 'POST') {
        await route.abort('blockedbyclient')
        throw new Error('禁止绕过受理层另建运行')
      }
      return route.continue()
    })
    await page.goto('/')
    await page.getByRole('button', { name: '查看后端模型', exact: true }).click()
    for (const role of liveToolRoles) await page.getByLabel(`${roleLabels[role]}模型`, { exact: true }).selectOption(id)
    await page.getByLabel('研究预算档位', { exact: true }).selectOption('standard')
    await page.getByRole('button', { name: '查看后端模型', exact: true }).click()
    await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill(liveComparisonQuestion)
    await page.getByRole('button', { name: '发送消息', exact: true }).click()
    const card = page.getByRole('region', { name: '研究范围提案' })
    await expect(card.getByRole('button', { name: '确认并开始研究', exact: true })).toBeEnabled({ timeout: 10 * 60 * 1000 })
    expect(posts).toHaveLength(1)
    const proposed = await read(`${receiptPath}?report_policy_version=2`)
    const proposedState = await read(`/api/threads/${proposed.thread_id}/state`)
    evidence.proposal = proposed
    evidence.proposalState = publicState(proposedState)
    evidence.proposalQuestionMap = proposedState.values.scoping_question_map
    evidence.automaticStructure = comparisonProposalStructure(proposedState.values.scoping, evidence.proposalQuestionMap)
    evidence.stage = 'awaiting_proposal_semantic_assessment'
    await card.screenshot({ path: join(directory, 'proposal-original.png') })
    await save()
    // The implementation agent checks the actual public questions, not a
    // keyword score. This is acceptance inspection, not a paid product stage.
    const assessment = await localAssessment('proposal-review.json')
    expect(assessment.research_id).toBe(proposed.research_id)
    expect(assessment.proposal_turn_id).toBe(proposedState.values.scoping.proposal_turn_id)
    evidence.automaticProposal = assessment
    if (!assessment.object_valid) throw new Error('对象无法安全确认，保持原现场，不正式派发')
    const ids = proposedState.values.scoping.directions.map((q: any) => q.id)
    const before = await card.getByRole('checkbox').evaluateAll(inputs => inputs.map(input => ({
      id: (input as HTMLInputElement).getAttribute('data-question-id'), checked: (input as HTMLInputElement).checked })))
    if (assessment.cancel_id) {
      expect(ids).toContain(assessment.cancel_id)
      const direction = proposedState.values.scoping.directions.find((q: any) => q.id === assessment.cancel_id)
      await card.getByRole('checkbox', { name: direction.title, exact: true }).uncheck()
    }
    if (assessment.expand_id) {
      expect(ids).toContain(assessment.expand_id)
      const direction = proposedState.values.scoping.directions.find((q: any) => q.id === assessment.expand_id)
      await card.getByRole('checkbox', { name: direction.title, exact: true }).check()
    }
    if (!assessment.legal_scope_valid) throw new Error('无法核对可靠的合法范围，停止确认')
    const after = await card.getByRole('checkbox').evaluateAll(inputs => inputs.map(input => ({
      id: (input as HTMLInputElement).getAttribute('data-question-id'), checked: (input as HTMLInputElement).checked })))
    evidence.proposalEdits = { before, after, cancel_id: assessment.cancel_id, expand_id: assessment.expand_id }
    evidence.stage = 'confirming_original_proposal'
    await card.screenshot({ path: join(directory, 'proposal-selected.png') })
    await save()
    await card.getByRole('button', { name: '确认并开始研究', exact: true }).click()
    await expect.poll(() => posts.length, { timeout: 20000 }).toBe(2)
    let final: Record<string, any> = {}
    await expect.poll(async () => {
      final = await read(`${receiptPath}?report_policy_version=2`)
      evidence.latestReceipt = final
      evidence.stage = 'research_and_same_report_review'
      if (final.report_versions?.some((row: any) => row.complete) && !evidence.firstDelivered) evidence.firstDelivered = { at: new Date().toISOString(), receipt: final }
      await save()
      if (['interrupted', 'blocked', 'rejected'].includes(final.status)) throw new Error(`研究停止，保持只读: ${final.status}/${final.reason}`)
      return final.status
    }, { timeout: 20 * 60 * 1000, intervals: [2000, 5000, 10000] }).toBe('completed')
    const state = await read(`/api/threads/${final.thread_id}/state`)
    const runs = await read(`/api/threads/${final.thread_id}/runs?limit=100`)
    const wire = await audit()
    evidence.finalState = publicState(state)
    evidence.latestReceipt = final
    evidence.runs = runs
    evidence.dispatch = wire
    evidence.usage = final.usage_summary
    const scope = state.values.research_constraints.accepted_scope
    evidence.confirmedQuestionScope = scope
    expect(scope.question_policy_version).toBe(2)
    const selected = (posts[1].body as any).scope.selection.direction_ids
    expect(scope.questions.filter((q: any) => !q.custom).map((q: any) => q.id).sort()).toEqual([...selected].sort())
    const report = final.report_versions?.[0]
    expect(final.report_versions).toHaveLength(1)
    expect(report?.complete).toBe(true)
    expect(report?.research_id).toBe(final.research_id)
    expect(createHash('sha256').update(report.text).digest('hex')).toBe(report.report_sha256)
    const review = report.report_review_summary ?? report.review?.report_review_summary
    expect(review?.status).toBe('completed')
    expect(review?.report_sha256).toBe(report.report_sha256)
    expect(review?.writing_attempt_id).toBe(report.writing_attempt_id)
    const reviews = wire.filter(row => row.operation === 'report_review')
    expect(new Set(reviews.map(row => row.operation_id)).size).toBe(1)
    expect(reviews.length).toBeGreaterThan(0)
    expect(reviews.every(row => row.persisted_report_hashes?.includes(report.report_sha256))).toBe(true)
    expect(wire.filter(row => ['revision', 'supplement'].includes(row.phase))).toHaveLength(0)
    for (const row of wire.filter(row => row.kind !== 'search')) {
      expect(liveToolRoles).toContain(row.role)
      expect(row.model_revision).toBe(selection.models[row.role as keyof typeof selection.models])
      expect(row.protocol).toBe('openai-responses')
      expect(row.model).toBe('deepseek-v4.1-flash-1017')
      expect(row.effort).toBe('medium')
    }
    if (assessment.cancel_id) expect(scope.unselected_questions.some((q: any) => q.id === assessment.cancel_id)).toBe(true)
    expect(runs.find((row: any) => row.run_id === final.run_id)?.status).toBe('success')
    const cited = formalCitationSources(report.text).filter(row => row.bodyCited)
    evidence.formalCitations = cited
    expect(cited.length).toBeGreaterThanOrEqual(2)
    for (const citation of cited) expect(state.values.source_evidence.some((row: any) => normalizedCitation(row.url) === citation.url && row.text?.trim())).toBe(true)
    evidence.stage = 'awaiting_report_semantic_assessment'
    await expect(page.getByTestId('live-report').last()).toContainText('报告已生成', { timeout: 30000 })
    await page.getByTestId('live-report').last().screenshot({ path: join(directory, 'report-delivered.png') })
    await save()
    const reportAssessment = await localAssessment('report-review.json')
    expect(reportAssessment.report_sha256).toBe(report.report_sha256)
    evidence.reportSemanticAssessment = reportAssessment
    const beforeRefresh = { posts: posts.length, runs: runs.length, audit: wire.length,
      versions: final.report_versions.map((row: any) => row.report_sha256), review, question_ids: scope.questions.map((q: any) => q.id).sort() }
    evidence.beforeRefresh = beforeRefresh
    await page.reload()
    await expect(page.getByTestId('live-report').last()).toContainText('报告已生成', { timeout: 30000 })
    const reread = await read(`${receiptPath}?report_policy_version=2`)
    const rereadState = await read(`/api/threads/${final.thread_id}/state`)
    const afterRefresh = { posts: posts.length, runs: (await read(`/api/threads/${final.thread_id}/runs?limit=100`)).length,
      audit: (await audit()).length, versions: reread.report_versions.map((row: any) => row.report_sha256),
      review: reread.report_versions[0].report_review_summary ?? reread.report_versions[0].review?.report_review_summary,
      question_ids: rereadState.values.research_constraints.accepted_scope.questions.map((q: any) => q.id).sort() }
    evidence.afterRefresh = afterRefresh
    expect(afterRefresh).toEqual(beforeRefresh)
    expect(state.values.research_status).toBe('succeeded')
    expect(state.values.research_phase).toBe('complete')
    expect(assessment.recommendation_passed).toBe(true)
    expect(reportAssessment.passed).toBe(true)
    expect(info.errors).toEqual([])
    evidence.result = 'passed'
    evidence.stage = 'completed'
  } catch (error) {
    evidence.result = 'failed_or_unverified'
    evidence.error = error instanceof Error ? error.message : String(error)
    if (receiptPath) evidence.lastReadOnlyReceipt = await read(`${receiptPath}?report_policy_version=2`).catch(() => undefined)
    throw error
  } finally {
    evidence.dispatch = await audit()
    await save()
  }
})
