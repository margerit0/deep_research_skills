import { expect, test } from '@playwright/test'
import type { APIRequestContext, Page, Request as BrowserRequest, TestInfo } from '@playwright/test'
import { spawn } from 'node:child_process'
import type { ChildProcess } from 'node:child_process'
import { mkdtemp, readFile, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { createServer as createHttpServer } from 'node:http'
import { createServer } from 'node:net'
import { join, resolve } from 'node:path'
import { offlineBrowserLaunchArgs, sameFixture, validFixtureIdentity } from './isolationProxy'
import type { FixtureIdentity } from './isolationProxy'
import sample from '../../tests/fixtures/super-agent-acceptance.json' with { type: 'json' }
import { interruptedReview } from '../src/data/executionRecovery'
import type {
  BackendConfig,
  LiveThread,
  RunSelection,
  SubmissionReceipt,
} from '../src/data/liveSchema'

test.describe.configure({ mode: 'default' })
if (process.env.ATLAS_NATIVE_NETLOG_DIR) {
  test.use({
    launchOptions: {
      channel: 'chrome',
      args: [...offlineBrowserLaunchArgs(Number(process.env.ATLAS_TEST_PORT ?? 5177)), `--log-net-log=${join(resolve(process.env.ATLAS_NATIVE_NETLOG_DIR), `browser-${process.pid}.json`)}`],
    },
  })
}
test.beforeEach(async ({ context, baseURL }, info) => {
  test.skip(
    process.env.ATLAS_SUBMISSION_API !== '1',
    'Opt in to the isolated 1B native fault tests.',
  )
  test.setTimeout(180000)
  await context.route('**/*', async (route) => {
    const url = new URL(route.request().url())
    if (url.origin === baseURL || url.protocol === 'data:' || url.protocol === 'blob:') {
      return route.continue()
    }
    await route.abort('blockedbyclient')
    throw new Error('offline_browser_target_blocked')
  })
  if (/^(1B native:|configuration native:|report native:)/.test(info.title)) {
    // These assertions describe the original reader protocol. A legacy
    // reader never negotiates report v2; new acceptance has separate titles.
    await context.route('**/api/atlas/config', async (route) => {
      const response = await route.fetch()
      // A controlled backend restart can produce Vite's empty 500 response.
      // Preserve that transport failure for the workbench; only adapt a
      // successful catalog into the original reader's capability shape.
      if (!response.ok()) return route.fulfill({ response })
      const body = await response.json()
      delete body.report_policy_version
      await route.fulfill({ response, json: body })
    })
    await context.route('**/api/atlas/threads/*/submissions/*', async (route) => {
      if (route.request().method() !== 'GET') return route.continue()
      const url = new URL(route.request().url())
      url.searchParams.delete('report_policy_version')
      await route.continue({ url: url.toString() })
    })
  }
})

async function fixture(
  request: APIRequestContext,
  info: TestInfo,
  configuration = false,
  streaming = false,
  parallel = false,
  supplement = false,
  externalWorkerSearchPort?: number,
  scope = false,
  stabilize?: 'H3' | 'H4',
  gaps?: 'tools' | 'venues',
  toolCalls?: 'T26' | 'T32' | 'S13' | 'questions-one-group' | 'questions-three-groups' | 'comparison-directions',
) {
  const root = resolve('..')
  const port = Number(process.env.ATLAS_SUBMISSION_PORT ?? 2027)
  const base = `http://127.0.0.1:${port}`
  const id = crypto.randomUUID()
  const directory = await mkdtemp(join(tmpdir(), 'atlas-submission-'))
  await writeFile(join(directory, 'fixture-owner'), id)
  if (stabilize) await writeFile(join(directory, 'stabilize-fixture'), stabilize)
  if (gaps) await writeFile(join(directory, 'gaps-fixture'), gaps)
  if (toolCalls) await writeFile(join(directory, 'tool-calls-fixture'), toolCalls)
  if (/^(1B native:|configuration native:|report native:)/.test(info.title)) {
    await writeFile(join(directory, 'legacy-report-policy'), '1')
  }
  if(scope) await writeFile(join(directory,'scope-fixture'),'1')
  if (configuration) await writeFile(join(directory, 'configuration-fixture'), '1')
  if (streaming) await writeFile(join(directory, 'report-streaming-fixture'), '1')
  if (supplement) await writeFile(join(directory, 'report-supplement-fixture'), '1')
  if (parallel) {
    await writeFile(join(directory, 'parallel-fixture'), '1')
    await writeFile(join(directory, 'pause-worker-B'), '1')
  }
  if (externalWorkerSearchPort !== undefined) {
    await writeFile(join(directory, 'parallel-fixture'), '1')
    await writeFile(
      join(directory, 'external-worker-search-port'),
      String(externalWorkerSearchPort),
    )
  }
  let child: ChildProcess | undefined
  let logs = ''
  let instance = ''
  let acceptedIdentity: FixtureIdentity | undefined
  const identityChecks: { fixture_id: string; instance_id: string; storage_id: string }[] = []
  const instances: string[] = []
  const workers: ChildProcess[] = []
  const observedRuns = new Map<string, { run_id: string; status: string }[]>()
  const free = () =>
    new Promise<boolean>((accept) => {
      const probe = createServer()
      probe.once('error', () => accept(false))
      probe.listen(port, '127.0.0.1', () => probe.close(() => accept(true)))
    })
  const identity = async () =>
    (await request.get(`${base}/atlas-fixture/identity`, { timeout: 2000, maxRetries: 2 })).json()
  const launch = (args: string[] = []) => {
    const processHandle = spawn(
      join(root, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python'),
      [
        join(root, 'tests/atlas_submission_server.py'),
        '--port',
        String(port),
        '--directory',
        directory,
        '--fixture-id',
        id,
        ...args,
      ],
      {
        cwd: root,
        windowsHide: true,
        env: { ...process.env, PYTHONUTF8: '1' },
        stdio: ['ignore', 'pipe', 'pipe'],
      },
    )
    processHandle.stdout?.on('data', (bytes) => {
      logs += bytes.toString()
    })
    processHandle.stderr?.on('data', (bytes) => {
      logs += bytes.toString()
    })
    return processHandle
  }
  const start = async () => {
    expect(await free(), 'Never reuse another backend or fixture.').toBe(true)
    child = launch()
    await expect
      .poll(
        async () => {
          if (child?.exitCode !== null) throw new Error(logs.slice(-6000))
          try {
            const body = await identity()
            instance = body.instance_id
            return body.fixture_id
          } catch {
            return ''
          }
        },
        { timeout: 45000 },
      )
      .toBe(id)
    const body = await identity()
    expect(validFixtureIdentity(body), 'Backend credentials, storage and external substitutes must be isolated').toBe(true)
    expect(body.substitutes).toBe(true)
    expect(body.submission_contract).toBe(true)
    expect(instances).not.toContain(instance)
    instances.push(instance)
    const activation = await request.post('/__atlas-test/activate', {
      data: body,
      headers: { 'x-atlas-isolation-token': process.env.ATLAS_ISOLATION_TOKEN! },
      maxRetries: 0,
    })
    expect(activation.ok(), 'The actual Vite proxy must activate this same fixture instance').toBe(true)
    const proxy = await request.get('/api/atlas-fixture/identity', { maxRetries: 0 })
    expect(proxy.ok(), 'Stop before any business write when the actual proxy is wrong').toBe(true)
    expect(sameFixture(body, await proxy.json())).toBe(true)
    acceptedIdentity = body
    identityChecks.push({ fixture_id: body.fixture_id, instance_id: body.instance_id, storage_id: body.storage_id })
  }
  const stopProcess = async (handle?: ChildProcess) => {
    if (handle && handle.exitCode === null && handle.signalCode === null) {
      await new Promise<void>((accept, reject) => {
        const timeout = setTimeout(() => reject(new Error('Fixture did not exit')), 10000)
        handle.once('exit', () => {
          clearTimeout(timeout)
          accept()
        })
        handle.kill('SIGKILL')
      })
    }
  }
  const stop = async () => {
    const handle = child
    child = undefined
    await stopProcess(handle)
    await expect.poll(free, { timeout: 10000 }).toBe(true)
  }
  const startWorker = async () => {
    const workerId = crypto.randomUUID()
    const handle = launch(['--worker', workerId])
    workers.push(handle)
    let pid = 0
    await expect
      .poll(
        async () => {
          if (handle.exitCode !== null) throw new Error(logs.slice(-6000))
          pid = Number(
            await readFile(join(directory, `worker-${workerId}-ready`), 'utf8').catch(() => ''),
          )
          return pid
        },
        { timeout: 30000 },
      )
      .toBeGreaterThan(0)
    return { handle, pid }
  }
  const pause = (point: string) => writeFile(join(directory, `pause-${point}`), 'fixture')
  const release = (point: string) => writeFile(join(directory, `release-${point}`), 'fixture')
  const entered = async (point: string, timeout = 20000) => {
    await expect
      .poll(
        async () => {
          try {
            return await readFile(join(directory, `entered-${point}`), 'utf8')
          } catch {
            return ''
          }
        },
        { timeout },
      )
      .toBe(instance)
  }
  const verify = async () => {
    const direct = await identity()
    const proxy = await (await request.get('/api/atlas-fixture/identity', { maxRetries: 0 })).json()
    expect(acceptedIdentity && sameFixture(direct, acceptedIdentity) && sameFixture(direct, proxy),
      'Recheck direct and actual proxy identity before each business write').toBe(true)
    return {
      'x-atlas-fixture-id': direct.fixture_id,
      'x-atlas-instance-id': direct.instance_id,
      'x-atlas-storage-id': direct.storage_id,
    }
  }
  const post = async (path: string, data: unknown) =>
    request.post(`${base}${path}`, { data, headers: await verify(), timeout: 25000, maxRetries: 0 })
  const remove = async (path: string) =>
    request.delete(`${base}${path}`, { headers: await verify(), maxRetries: 0 })
  const get = async (path: string) =>
    request.get(`${base}${path}`, { headers: await verify(), maxRetries: 2 })
  const counts = async (): Promise<Record<string, number>> => (await identity()).calls
  const newSubmission = async (text = '比较 Python 3.13 free-threaded 与默认构建。') => {
    const thread = crypto.randomUUID(),
      turn = crypto.randomUUID()
    expect((await post('/threads', { thread_id: thread, if_exists: 'do_nothing' })).ok()).toBe(true)
    const path = `/atlas/threads/${thread}/submissions/${turn}`
    const body = {
      research_id: crypto.randomUUID(),
      text,
      expected_turn_id: null,
    }
    return { thread, turn, path, body }
  }
  const runs = async (thread: string): Promise<{ run_id: string; status: string }[]> => {
    const records: { run_id: string; status: string }[] = await (
      await get(`/threads/${thread}/runs?limit=100`)
    ).json()
    const summary = records.map(({ run_id, status }) => ({ run_id, status }))
    observedRuns.set(thread, summary)
    return summary
  }
  const completed = async (path: string) => {
    await expect
      .poll(async () => {
        try {
          return (await (await get(path)).json()).status
        } catch (error) {
          // A busy local runtime can temporarily time out its identity read.
          // Keep the existing read-only polling budget; every retry still
          // verifies the exact instance before reading the business receipt.
          if (error instanceof Error && /apiRequestContext\.get: (?:Timeout \d+ms exceeded|connect ECONNREFUSED|read ECONNRESET|socket hang up)/.test(error.message)) {
            return 'identity_read_pending'
          }
          throw error
        }
      }, { timeout: 25000 })
      .toBe('completed')
    return (await (await get(path)).json()) as SubmissionReceipt
  }
  const finish = async () => {
    const finalCounts = child?.exitCode === null ? await counts().catch(() => ({})) : {}
    const isolation = child?.exitCode === null ? await identity().catch(() => undefined) : undefined
    await Promise.all([stop(), ...workers.map(stopProcess)])
    const evidence = info.outputPath('native-evidence.json')
    const log = info.outputPath('native-fixture.log')
    await writeFile(
      evidence,
      JSON.stringify(
        {
          directory,
          instances,
          calls: finalCounts,
          observedRuns: Object.fromEntries(observedRuns),
          modelAndSearchSubstitutes: true,
          identityChecks,
          isolation,
          realExternalRequests: isolation?.real_external_requests ?? null,
        },
        null,
        2,
      ),
    )
    await writeFile(log, logs)
    await info.attach('native-fixture-evidence', {
      contentType: 'application/json',
      path: evidence,
    })
    await info.attach('native-fixture-log', { contentType: 'text/plain', path: log })
    if (isolation) {
      expect.soft(isolation.real_external_requests).toBe(0)
      expect.soft(isolation.blocked_connections, 'Unexpected outgoing request indicates a missing substitute').toBe(0)
      expect.soft(isolation.blocked_storage_attempts, 'Unexpected personal-store access must fail the case').toBe(0)
      expect.soft(isolation.blocked_storage_attempts, 'Unexpected storage attempt indicates an unsafe fixture path').toBe(0)
    }
  }
  try {
    await start()
  } catch (error) {
    await finish()
    throw error
  }
  return {
    base,
    id,
    start,
    stop,
    startWorker,
    stopWorker: stopProcess,
    pause,
    release,
    entered,
    post,
    remove,
    verify,
    directory,
    get,
    counts,
    newSubmission,
    runs,
    completed,
    finish,
    probeAQuestion: () => writeFile(join(directory, 'probe-A-question'), '1'),
    failCompression: () => writeFile(join(directory, 'fail-compression'), '1'),
    probeMixedReview: () => writeFile(join(directory, 'probe-mixed-review'), '1'),
    probeIncompleteExcerpt: () => writeFile(join(directory, 'probe-incomplete-excerpt'), '1'),
    changeDefaults: () => writeFile(join(directory, 'configuration-revision'), 'v2'),
  }
}

async function assertBrowserSubmissionAccepted(request: BrowserRequest) {
  const response = await request.response()
  if (!response)
    throw new Error(`Browser submission POST failed: ${request.failure()?.errorText ?? 'no HTTP response'}`)
  expect(response.ok(), `Browser submission POST returned HTTP ${response.status()}`).toBe(true)
  const identity = /\/threads\/([^/]+)\/submissions\/([^/]+)$/.exec(new URL(request.url()).pathname)
  expect(identity).not.toBeNull()
  const receipt = await response.json()
  expect(receipt).toMatchObject({
    thread_id: identity![1],
    turn_id: identity![2],
    research_id: request.postDataJSON().research_id,
  })
}

function questionTrace(inspection: any, scope: any, expected: string[]) {
  const questions = new Map<string, any>(scope.questions.map((row: any) => [row.id, row]))
  if (JSON.stringify([...questions.values()].map(row => row.text).sort()) !== JSON.stringify([...expected].sort()))
    throw new Error('confirmed_question_missing')
  const result = inspection.tasks.map((task: any) => {
    const worker = inspection.inputs.filter((row: any) => row.kind === 'researcher' && row.task_id === task.id)
    if (worker.length !== 1 || task.topic !== task.plan.objective || worker[0].objective !== task.plan.objective
      || worker[0].messages.find((row: any) => row.type === 'human')?.content !== task.plan.objective)
      throw new Error('actual_worker_objective_changed')
    const queries = inspection.inputs.filter((row: any) => row.kind === 'query' && row.task_id === task.id)
    if (!queries.length || queries.some((row: any) => !row.query.startsWith(task.plan.objective)))
      throw new Error('actual_query_objective_changed')
    const produced = new Set(queries.flatMap((row: any) => row.sources))
    if (task.result.sources.some((row: any) => !produced.has(row.url))) throw new Error('source_task_membership_changed')
    return { objective: task.plan.objective,
      questions: task.plan.question_ids.map((id: string) => { if (!questions.has(id)) throw new Error('task_question_unknown'); return questions.get(id).text }).sort(),
      objects: task.plan.delegation.object_ids,
      queries: queries.map((row: any) => row.query).sort(), sources: [...produced].sort() }
  }).sort((a: any, b: any) => a.objective.localeCompare(b.objective))
  for (const question of questions.values()) {
    if (!result.some((row: any) => row.questions.includes(question.text))) throw new Error('question_has_no_actual_work')
    for (const kind of ['writing', 'review'])
      if (!inspection.inputs.some((row: any) => row.kind === kind && row.messages.join('\n').includes(question.text)))
        throw new Error('report_question_range_changed')
  }
  return result
}

test('question plans native: equivalent groups preserve actual targets, citations and restart', async ({ page }, info) => {
  test.setTimeout(480000)
  const expected = ['运行状态', '接口兼容性', '适用限制']
  const traces: any[] = []
  const observations: any[] = []
  for (const layout of ['questions-one-group', 'questions-three-groups'] as const) {
    const f = await fixture(page.request, info, false, false, false, false, undefined, true, undefined, undefined, layout)
    const posts: string[] = []
    const capture = (request: BrowserRequest) => {
      if (request.method() === 'POST' && /\/(submissions|recoveries|runs)(\/|$)/.test(new URL(request.url()).pathname)) posts.push(request.url())
    }
    page.on('request', capture)
    try {
      await f.pause('tool-call-review')
      await page.goto('/')
      await page.evaluate(() => localStorage.clear())
      await page.reload()
      await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('比较 Alpha 与 Beta Desktop，分别核对运行状态、接口兼容性和适用限制。仅使用所选对象的官方资料。')
      await page.getByRole('button', { name: '发送消息', exact: true }).click()
      const card = page.getByRole('region', { name: '研究范围提案' })
      await expect(card.getByRole('button', { name: '确认并开始研究' })).toBeEnabled({ timeout: 45000 })
      for (const question of expected) await expect(card.getByRole('checkbox', { name: question, exact: true })).toBeChecked()
      const sent = page.waitForRequest(request => request.method() === 'POST' && request.url().includes('/submissions/'))
      await card.getByRole('button', { name: '确认并开始研究' }).click()
      const confirmed = await sent
      await assertBrowserSubmissionAccepted(confirmed)
      const path = new URL(confirmed.url()).pathname.replace(/^\/api/, '')
      await f.entered('tool-call-review', 60000)
      const delivered = await (await f.get(`${path}?report_policy_version=2`)).json()
      expect(delivered.report_versions[0].complete).toBe(true)
      await expect(page.getByTestId('live-report').last()).toContainText('报告已生成')
      await f.release('tool-call-review')
      const final = await f.completed(path)
      const state = (await (await f.get(`/threads/${final.thread_id}/state`)).json()).values
      expect(state.research_status).toBe('succeeded')
      expect(state.research_phase).toBe('complete')
      const scope = state.research_constraints.accepted_scope
      expect(scope.schema_revision).toBe(3)
      const inspectionPath = `/atlas-tool-call/inspection?thread_id=${final.thread_id}&research_id=${final.research_id}`
      const inspection = await (await f.get(inspectionPath)).json()
      const trace = questionTrace(inspection, scope, expected)
      traces.push(trace)
      const tampered = structuredClone(inspection)
      tampered.tasks[0].plan.objective = '改成另一个目标'
      expect(() => questionTrace(tampered, scope, expected)).toThrow('actual_worker_objective_changed')
      expect(() => questionTrace(inspection, { ...scope, questions: scope.questions.slice(1) }, expected)).toThrow('confirmed_question_missing')
      expect(inspection.rounds).toHaveLength(2)
      expect(inspection.rounds[0].decision.response_metadata.atlas_task_plans).toBeTruthy()
      const version = final.report_versions![0]
      expect(final.report_versions).toHaveLength(1)
      const review = (version as any).report_review_summary ?? (version as any).review?.report_review_summary
      expect(review).toMatchObject({ status: 'completed', report_sha256: version.report_sha256 })
      for (const question of expected) expect(version.text).toContain(question)
      expect(posts).toHaveLength(2)
      const before = { calls: await f.counts(), runs: await f.runs(final.thread_id), posts: posts.length, report: version.report_sha256, review }
      await page.reload()
      await expect(page.getByTestId('live-report').last()).toContainText('报告已生成', { timeout: 30000 })
      expect(await f.counts()).toEqual(before.calls)
      expect(await f.runs(final.thread_id)).toEqual(before.runs)
      expect(posts).toHaveLength(before.posts)
      await f.stop()
      await f.start()
      const reread = await f.completed(path)
      const restarted = await (await f.get(inspectionPath)).json()
      expect(questionTrace(restarted, scope, expected)).toEqual(trace)
      expect(reread.report_versions?.[0].report_sha256).toBe(before.report)
      expect(await f.counts()).toEqual(before.calls)
      observations.push({ layout, scope, trace, counts: before.calls, report: before.report, review })
      await writeFile(info.outputPath('question-plan-observations.json'), JSON.stringify(observations, null, 2))
    } finally {
      page.off('request', capture)
      await f.finish()
    }
  }
  expect(traces[1]).toEqual(traces[0])
  expect(observations[1].counts).toEqual(observations[0].counts)
})

test('comparison directions native: selection, side evidence, necessary followup, revision and restart', async ({ page }, info) => {
  test.setTimeout(300000)
  const f = await fixture(page.request, info, false, false, false, false, undefined, true, undefined, undefined, 'comparison-directions')
  const posts: BrowserRequest[] = []
  const capture = (request: BrowserRequest) => {
    if (request.method() === 'POST' && /\/(submissions|recoveries|runs)(\/|$)/.test(new URL(request.url()).pathname)) posts.push(request)
  }
  page.on('request', capture)
  try {
    await f.pause('comparison-review')
    await page.goto('/')
    await page.evaluate(() => localStorage.clear())
    await page.reload()
    await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('对比 Claude Code 和 Orca的区别')
    await page.getByRole('button', { name: '发送消息', exact: true }).click()
    const card = page.getByRole('region', { name: '研究范围提案' })
    await expect(card.getByRole('button', { name: '确认并开始研究' })).toBeEnabled({ timeout: 45000 })
    await expect(card.getByRole('checkbox')).toHaveCount(6)
    await expect(card.getByRole('checkbox', { name: '使用成本与授权', exact: true })).toBeChecked()
    await expect(card.getByRole('checkbox', { name: '安全与权限', exact: true })).not.toBeChecked()
    const original = await card.getByRole('checkbox').evaluateAll(inputs => inputs.map(input => ({
      id: input.getAttribute('data-question-id'), checked: (input as HTMLInputElement).checked })))
    await card.screenshot({ path: info.outputPath('comparison-proposal-original.png') })
    await card.getByRole('checkbox', { name: '使用成本与授权', exact: true }).uncheck()
    await card.getByRole('checkbox', { name: '安全与权限', exact: true }).check()
    await expect(card).toContainText('已选 5 项')
    const selected = await card.getByRole('checkbox').evaluateAll(inputs => inputs.map(input => ({
      id: input.getAttribute('data-question-id'), checked: (input as HTMLInputElement).checked })))
    const beforeConfirm = await f.counts()
    expect(beforeConfirm).toMatchObject({ 'scope-model': 2, 'scope-search': 1 })
    expect(beforeConfirm.supervisor ?? 0).toBe(0)
    expect(posts).toHaveLength(1)
    await page.reload()
    await expect(card.getByRole('checkbox', { name: '安全与权限', exact: true })).toBeChecked({ timeout: 20000 })
    await expect(card.getByRole('checkbox', { name: '使用成本与授权', exact: true })).not.toBeChecked()
    expect(await f.counts()).toEqual(beforeConfirm)
    await card.screenshot({ path: info.outputPath('comparison-proposal-selected.png') })
    const confirming = page.waitForRequest(request => request.method() === 'POST' && request.url().includes('/submissions/'))
    await card.getByRole('button', { name: '确认并开始研究' }).click()
    const sent = await confirming
    await assertBrowserSubmissionAccepted(sent)
    expect(sent.postDataJSON().scope.selection.direction_ids.sort()).toEqual(selected.filter(row => row.checked).map(row => row.id).sort())
    const path = new URL(sent.url()).pathname.replace(/^\/api/, '')
    await f.entered('comparison-review', 60000)
    const delivered = await (await f.get(`${path}?report_policy_version=2`)).json()
    expect(delivered.report_versions).toHaveLength(1)
    expect(delivered.report_versions[0].complete).toBe(true)
    const report = page.getByTestId('live-report').last()
    await expect(report).toContainText('报告已生成', { timeout: 20000 })
    await f.release('comparison-review')
    await f.completed(path)
    const final: SubmissionReceipt = await (await f.get(`${path}?report_policy_version=2`)).json()
    const state = (await (await f.get(`/threads/${final.thread_id}/state`)).json()).values
    await writeFile(info.outputPath('comparison-current-state.json'), JSON.stringify({ final, state }, null, 2))
    const scope = state.research_constraints.accepted_scope
    expect(scope.question_policy_version).toBe(2)
    expect(scope.questions.map((row: any) => row.id).sort()).toEqual(selected.filter(row => row.checked).map(row => row.id).sort())
    expect(scope.unselected_questions.map((row: any) => row.title)).toEqual(['使用成本与授权'])
    expect(state).toMatchObject({ research_status: 'succeeded', research_phase: 'complete', supervisor_status: 'completed', research_iterations: 3 })
    expect(state.research_coverage.complete).toBe(true)
    expect(state.research_coverage.directions.every((row: any) => row.confirmed && !row.gaps.length && !row.conflicts.length)).toBe(true)
    const inspectionPath = `/atlas-comparison/inspection?thread_id=${final.thread_id}&research_id=${final.research_id}`
    const inspect = await (await f.get(inspectionPath)).json()
    expect(inspect.tasks).toHaveLength(4)
    expect(inspect.rounds).toHaveLength(3)
    const resolved = inspect.rounds[2].decision.tool_calls[0].args.coverage.flatMap((row: any) => row.resolves)
    expect(resolved).toHaveLength(1)
    const workers = inspect.inputs.filter((row: any) => row.kind === 'researcher')
    const queries = inspect.inputs.filter((row: any) => row.kind === 'query')
    expect(workers).toHaveLength(4)
    expect(queries).toHaveLength(4)
    const cancelled = original.find(row => row.checked && !selected.find(item => item.id === row.id)?.checked)!.id
    for (const task of inspect.tasks) {
      const worker = workers.find((row: any) => row.task_id === task.id)
      const query = queries.find((row: any) => row.task_id === task.id)
      expect(task.status).toBe('completed')
      expect(task.topic).toBe(task.plan.objective)
      expect(worker.objective).toBe(task.plan.objective)
      expect(worker.messages.find((row: any) => row.type === 'human').content).toBe(task.plan.objective)
      expect(query.query).toBe(task.plan.objective)
      expect(task.plan.question_ids).not.toContain(cancelled)
      expect(task.plan.objective).not.toMatch(/使用成本与授权|仅使用以下已确认来源/)
      expect(task.result.sources.map((source: any) => source.url)).toEqual(query.sources)
      expect(task.result.source_evidence.some((source: any) => source.text === query.body)).toBe(true)
    }
    expect(inspect.tasks[0].plan.delegation.object_ids).toEqual(['claude'])
    expect(inspect.tasks[0].plan.context_object_ids).toEqual(['orca'])
    expect(inspect.tasks[1].plan.delegation.object_ids).toEqual(['orca'])
    expect(inspect.tasks[1].plan.source_instruction_removed).toBe(true)
    expect(inspect.tasks[2].plan.delegation.object_ids).toEqual(['claude', 'orca'])
    expect(inspect.tasks[3].plan.delegation.gap_id).toBe(resolved[0])
    expect(state.source_evidence.some((source: any) => source.url === 'https://claude.example.org/docs/native' && source.text.includes('does not automatically isolate the workspace'))).toBe(true)
    expect(state.source_evidence.some((source: any) => source.url === 'https://orca.example.org/docs/orchestration' && source.text.includes('supported agents'))).toBe(true)
    const initial = final.report_versions![0]
    expect(initial.report_review_summary).toMatchObject({ status: 'completed', report_sha256: initial.report_sha256 })
    expect(initial.report_review_summary!.issues!.filter((issue: any) => issue.severity === 'important')).toHaveLength(1)
    expect(initial.report_review_summary!.issues!.filter((issue: any) => issue.severity === 'general')).toHaveLength(3)
    for (const question of scope.questions) expect(initial.text).toContain(question.text)
    expect(initial.text).not.toContain('使用成本与授权')
    expect(posts).toHaveLength(2)
    const beforeRevision = await f.counts()
    expect(beforeRevision).toMatchObject({ supervisor: 3, researcher: 8, compression: 4, search: 4, writer: 1, 'light-review': 1 })
    expect(final.recovery).toMatchObject({ allowed: true, report_action: 'revise_report' })
    await expect(page.getByRole('button', { name: '修订报告', exact: true })).toBeEnabled({ timeout: 20000 })
    await f.pause('comparison-revised-review')
    const revising = page.waitForRequest(request => request.method() === 'POST' && request.url().includes('/recoveries/'))
    await page.getByRole('button', { name: '修订报告', exact: true }).click()
    const revision = await revising
    const revisionResponse = await revision.response()
    expect(revisionResponse?.ok()).toBe(true)
    expect((await revisionResponse!.json()).attempts.at(-1).kind).toBe('review')
    expect(revision.postDataJSON()).toMatchObject({ report_sha256: initial.report_sha256, report_action: 'revise_report', report_policy_version: 2 })
    await f.entered('comparison-revised-review', 60000)
    await f.release('comparison-revised-review')
    await f.completed(path)
    const revised: SubmissionReceipt = await (await f.get(`${path}?report_policy_version=2`)).json()
    expect(revised.report_versions).toHaveLength(2)
    const child = revised.report_versions!.find(version => version.report_sha256 !== initial.report_sha256)!
    expect(child.parent_report_sha256).toBe(initial.report_sha256)
    expect(child.text).toContain('并行协作不自动隔离工作区')
    expect(child.report_review_summary).toMatchObject({ status: 'completed', report_sha256: child.report_sha256 })
    expect(child.report_review_summary!.issues).toHaveLength(6)
    expect(child.report_review_summary!.issues!.every((issue: any) => issue.severity === 'suggestion')).toBe(true)
    const revisedState = (await (await f.get(`/threads/${final.thread_id}/state`)).json()).values
    const revisedInspection = await (await f.get(inspectionPath)).json()
    const persistedChild = revisedInspection.deliveries.flatMap((row: any) => row.report_versions)
      .find((version: any) => version.report_sha256 === child.report_sha256)
    expect(persistedChild.required_direction_ids.sort()).toEqual(scope.questions.map((row: any) => row.id).sort())
    expect(revisedState).toMatchObject({ research_status: 'succeeded', research_phase: 'complete' })
    expect(revisedState.research_constraints.accepted_scope).toEqual(scope)
    const after = await f.counts()
    expect(after).toEqual({ ...beforeRevision, writer: 2, 'light-review': 2,
      'native-created': beforeRevision['native-created'] + 1 })
    expect(posts).toHaveLength(3)
    const beforeRead = { versions: revised.report_versions, scope, runs: await f.runs(final.thread_id), counts: after, posts: posts.length }
    await page.reload()
    await expect(report).toContainText('报告已生成', { timeout: 20000 })
    expect(await f.counts()).toEqual(after)
    await f.stop()
    await f.start()
    const reread = await f.completed(path)
    expect(reread.report_versions).toEqual(beforeRead.versions)
    expect(await f.counts()).toEqual(after)
    expect(await f.runs(final.thread_id)).toEqual(beforeRead.runs)
    expect(posts).toHaveLength(beforeRead.posts)
    await writeFile(info.outputPath('comparison-native-observations.json'), JSON.stringify({ original, selected, delivered, final, revised, scope,
      inspection: inspect, counters: after, realExternalRequests: 0, actualRevisionRequests: 1 }, null, 2))
  } finally {
    page.off('request', capture)
    await f.finish()
  }
})

for (const scenario of ['T26', 'T32', 'S13'] as const) {
  test(`tool calls native: ${scenario} preserves forty sources, delivery and restart`, async ({ page }, info) => {
    test.setTimeout(240000)
    const f = await fixture(page.request, info, false, false, false, false, undefined, true, undefined, undefined, scenario)
    const posts: string[] = []
    page.on('request', request => {
      if (request.method() === 'POST' && /\/(submissions|recoveries|runs)(\/|$)/.test(new URL(request.url()).pathname)) posts.push(request.url())
    })
    try {
      await f.pause('tool-call-review')
      await page.goto('/')
      await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('分别核对定位、隔离和支持范围，保留已完成的研究成果。')
      await page.getByRole('button', { name: '发送消息', exact: true }).click()
      const proposal = page.getByRole('region', { name: '研究范围提案' })
      await expect(proposal.getByRole('button', { name: '确认并开始研究', exact: true })).toBeEnabled({ timeout: 30000 })
      const confirmation = page.waitForRequest(request => request.method() === 'POST' && request.url().includes('/submissions/'))
      await proposal.getByRole('button', { name: '确认并开始研究', exact: true }).click()
      const sent = await confirmation
      await assertBrowserSubmissionAccepted(sent)
      const path = new URL(sent.url()).pathname.replace(/^\/api/, '')
      if (scenario === 'S13') {
        await expect.poll(async () => {
          try {
            return (await (await f.get(path)).json()).status
          } catch (error) {
            if (error instanceof Error && error.message.includes('apiRequestContext.get: Timeout')) return 'waiting_for_read'
            throw error
          }
        }, { timeout: 45000 }).toBe('interrupted')
        const crashed = await (await f.get(path)).json()
        expect(crashed.supervisor_decision_status.reason).toBe('supervisor_decision_not_saved')
        expect(crashed.recovery.allowed).toBe(false)
        expect(crashed.recovery.reason).toBe('restart_required')
        expect(crashed.usage_summary.budget.supervisor.remaining).toBe(2)
        await f.stop()
        await f.start()
        await page.reload()
        await expect(page.getByTestId('execution-recovery-note')).toContainText('主管决定未保存', { timeout: 25000 })
        const readable = await (await f.get(path)).json()
        expect(readable.recovery).toMatchObject({ allowed: true, reason: 'resume_saved_research_material' })
        const before = await f.counts()
        const recovery = page.waitForRequest(request => request.method() === 'POST' && request.url().includes('/recoveries/'), { timeout: 30000 })
        await page.getByRole('button', { name: '从检查点继续', exact: true }).click()
        await assertBrowserRecovery(await recovery)
        await f.entered('tool-call-review', 45000)
        const after = await f.counts()
        expect(after.supervisor).toBe(before.supervisor)
        expect(after.researcher).toBe(before.researcher)
        expect(after.search).toBe(before.search)
        expect(after.compression).toBe(before.compression)
      } else await f.entered('tool-call-review', 45000)
      const delivered = await (await f.get(`${path}?report_policy_version=2`)).json()
      expect(delivered.report_versions).toHaveLength(1)
      expect(delivered.report_versions[0].text.trim()).not.toBe('')
      expect(delivered.tasks).toHaveLength(3)
      expect(delivered.tasks.every((task: any) => task.status === 'completed' && task.note)).toBe(true)
      expect(new Set(delivered.tasks.flatMap((task: any) => task.sources.map((source: any) => source.url))).size).toBe(40)
      await expect(page.getByTestId('live-report')).toContainText('报告已生成', { timeout: 25000 })
      await f.release('tool-call-review')
      const completed = await f.completed(path)
      const state = (await (await f.get(`/threads/${completed.thread_id}/state`)).json()).values
      expect(state.research_status).toBe('succeeded')
      expect(state.research_phase).toBe('complete')
      expect(state.notes).toHaveLength(3)
      expect(state.sources).toHaveLength(40)
      expect(completed.report_versions).toHaveLength(1)
      const version = completed.report_versions![0]
      const review = version.report_review_summary ?? (version.review && 'report_review_summary' in version.review
        ? version.review.report_review_summary : undefined)
      expect(review).toMatchObject({ status: 'completed', report_sha256: version.report_sha256 })
      expect(await f.counts()).toMatchObject({ supervisor: scenario === 'S13' ? 2 : 3,
        researcher: 6, compression: 3, search: 15, writer: 1, 'light-review': 1 })
      const before = { calls: await f.counts(), runs: await f.runs(completed.thread_id), posts: posts.length,
        report: version.report_sha256, review }
      await page.reload()
      await expect(page.getByTestId('live-report')).toContainText('报告已生成', { timeout: 25000 })
      const reread = await f.completed(path)
      expect(reread.report_versions?.[0].report_sha256).toBe(before.report)
      const rereadVersion = reread.report_versions?.[0]
      expect(rereadVersion?.report_review_summary ?? (rereadVersion?.review && 'report_review_summary' in rereadVersion.review
        ? rereadVersion.review.report_review_summary : undefined)).toEqual(review)
      expect(await f.counts()).toEqual(before.calls)
      expect(await f.runs(completed.thread_id)).toEqual(before.runs)
      expect(posts).toHaveLength(before.posts)
      await f.stop()
      await f.start()
      const restarted = await f.completed(path)
      expect(restarted.report_versions?.[0].report_sha256).toBe(before.report)
      expect(await f.counts()).toEqual(before.calls)
      await info.attach('tool-calls-native-result', { contentType: 'application/json',
        body: JSON.stringify({ scenario, counters: before.calls, sourceCount: state.sources.length,
          notes: state.notes.length, researchStatus: state.research_status, report: before.report, review,
          modelAndSearchSubstitutes: true, realExternalRequests: 0 }) })
    } finally { await f.finish() }
  })
}

async function assertBrowserRecovery(request: BrowserRequest) {
  const response = await request.response()
  expect(response?.ok()).toBe(true)
  expect((await response!.json()).attempts.at(-1).kind).toBe('resume')
}

async function stabilizeCache(page: Page): Promise<LiveThread> {
  return page.evaluate(async () => {
    const path = '/src/data/workspaceStorage.ts'
    const { readWorkspace } = await import(/* @vite-ignore */ path)
    const workspace = readWorkspace()
    return workspace.threads.find((item: { id: string }) => item.id === workspace.activeThreadId).live
  })
}

async function openHistoricalSession(page: Page, f: Awaited<ReturnType<typeof fixture>>, seed: {
  thread_id: string; turn_id: string; research_id: string; run_id: string; prompt: string
}, configuration: BackendConfig) {
  await page.goto('/')
  await page.evaluate(({ seed, configuration }) => {
    const workspace = JSON.parse(localStorage.getItem('atlas-workspace:v1')!)
    const item = workspace.threads.find((item: { id: string }) => item.id === workspace.activeThreadId)
    item.source = 'live'
    item.title = '合成历史候选稿'
    item.live = {
      threadId: seed.thread_id, serverUrl: '/api',
      researches: [{
        id: seed.research_id, prompt: seed.prompt, createdAt: new Date().toISOString(),
        config: configuration, turns: [{id: seed.turn_id, text: seed.prompt, runId: seed.run_id,
          submissionVersion: 1, transport: 'accepted', submittedAt: new Date().toISOString(), expectedTurnId: null}],
        status: 'partial', phase: 'complete', brief: '', report: '', messages: [], notes: [], sources: [],
        errors: [], observations: [],
      }],
    }
    // Only the known local conversation identity is restored. Drafts and all
    // permissions must arrive through the real GET and native checkpoint APIs.
    localStorage.setItem('atlas-workspace:v1', JSON.stringify(workspace))
  }, {seed, configuration})
  await page.reload()
  expect((await (await page.request.get('/api/atlas-fixture/identity')).json()).fixture_id).toBe(f.id)
}

for (const scenario of [
  { theme: 'tools', outcome: 'important' },
  { theme: 'venues', outcome: 'clean' },
  { theme: 'tools', outcome: 'same' },
] as const) {
  test(`gaps native: S ${scenario.theme} ${scenario.outcome} actual settlement revision and restart`, async ({ page }, info) => {
    test.setTimeout(240000)
    const f = await fixture(page.request, info, false, false, false, false, undefined, true, undefined, scenario.theme)
    const observations: Record<string, unknown> = {}
    const businessPosts: string[] = []
    page.on('request', request => {
      if (request.method() === 'POST' && /\/(?:submissions|recoveries|runs)(?:\/|$)/.test(new URL(request.url()).pathname))
        businessPosts.push(request.url())
    })
    try {
      if (scenario.outcome === 'clean') await writeFile(join(f.directory, 'gaps-clean-recheck'), '1')
      if (scenario.outcome === 'same') await writeFile(join(f.directory, 'gaps-same-report'), '1')
      await f.pause('gaps-first-review')
      const configuration = await (await f.get('/atlas/config')).json()
      expect(configuration.report_policy_version).toBe(2)
      const proxyConfiguration = await page.request.get('/api/atlas/config')
      expect(proxyConfiguration.ok(), 'Confirm the actual proxy catalog before any research submission').toBe(true)
      expect(await proxyConfiguration.json()).toEqual(configuration)
      await page.goto('/')
      const prompt = scenario.theme === 'tools'
        ? '比较 Orion 与 Meridian 的代理编排；仅核对已确认对象的原生功能、工作台接入方式与适用条件。'
        : '比较 North Gallery 与 River Museum 的预约规则；仅核对直接预约、外部服务接入与适用条件。'
      await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill(prompt)
      await page.getByRole('button', { name: '发送消息' }).click()
      const proposal = page.getByRole('region', { name: '研究范围提案' })
      await expect(proposal.getByRole('button', { name: '确认并开始研究' })).toBeEnabled({ timeout: 30000 })
      const beforeConfirmationCalls = await f.counts()
      const postsBeforeConfirmation = businessPosts.length
      const submitted = page.waitForRequest(request => request.method() === 'POST' && request.url().includes('/submissions/'), { timeout: 90000 })
      const unavailableConfiguration = page.getByText('无法确认后端实际配置，问题仍保存在草稿中。请重新连接后发送。', { exact: true })
        .waitFor({ state: 'visible', timeout: 30000 }).then(() => true).catch(() => false)
      await proposal.getByRole('button', { name: '确认并开始研究' }).click()
      const confirmation = await Promise.race([submitted.then(() => false), unavailableConfiguration])
      if (confirmation) {
        expect(businessPosts).toHaveLength(postsBeforeConfirmation)
        expect(await f.counts()).toEqual(beforeConfirmationCalls)
        expect((await (await f.get('/atlas/config')).json()).report_policy_version).toBe(2)
        await page.getByRole('button', { name: '重新读取状态', exact: true }).click()
        await expect(proposal.getByRole('button', { name: '确认并开始研究' })).toBeEnabled({ timeout: 20000 })
        expect(await f.counts()).toEqual(beforeConfirmationCalls)
        await proposal.getByRole('button', { name: '确认并开始研究' }).click()
        observations.configurationReadRecovered = { sameFixture: true, extraModelAndSearchCalls: 0, businessPostBeforeRecovery: 0 }
      }
      const initialPost = await submitted
      await assertBrowserSubmissionAccepted(initialPost)
      const path = new URL(initialPost.url()).pathname.replace(/^\/api/, '')
      const read = async () => (await (await f.get(`${path}?report_policy_version=2`)).json()) as SubmissionReceipt
      await f.entered('gaps-first-review', 75000)
      const during = await read()
      observations.during = during
      expect(during.report_versions?.[0].complete).toBe(true)
      const report = page.getByTestId('live-report')
      await expect(report).toContainText('报告已生成', { timeout: 20000 })
      await expect(report.getByTestId('coverage-first-reason')).toContainText(scenario.theme === 'tools' ? 'Meridian' : 'River Museum')
      await f.release('gaps-first-review')
      await f.completed(path)
      const original = await read()
      const parentHash = original.recovery.report_sha256!
      const coverage = original.research_coverage!
      expect(coverage.explanation?.items).toHaveLength(1)
      expect(coverage.explanation?.items[0]).toMatchObject({ kind: 'scope_difference', object_id: 'object-b',
        focus: 'native_capability', subject: scenario.theme === 'tools' ? 'subagent' : 'group_booking' })
      expect(coverage.explanation?.items[0].evidence?.map(item => item.role).sort()).toEqual(['capability_table', 'integration_guide'])
      expect(coverage.directions).toHaveLength(1)
      expect(coverage.directions[0].status).toBe('limited')
      expect(JSON.stringify(coverage)).not.toContain('s-extra-benchmark')
      expect(original.tasks?.filter(task => task.status === 'completed')).toHaveLength(4)
      const checkpoints = (await (await f.get(`/threads/${original.thread_id}/state/${original.checkpoint_id}`)).json()).values
      expect(checkpoints.research_coverage.explanation).toEqual(coverage.explanation)
      expect(JSON.stringify(coverage)).not.toMatch(/body_sha256|text_sha256|observations|原文私密|私密补答/)
      expect(original.recovery).toMatchObject({ allowed: true, report_action: 'revise_report', report_policy_version: 2 })
      await expect(page.getByRole('button', { name: '修订报告', exact: true })).toBeEnabled({ timeout: 20000 })

      const beforeRead = await f.counts()
      const postsBeforeRead = businessPosts.length
      await report.getByRole('button', { name: '查看原因', exact: true }).click()
      const detail = report.getByTestId('coverage-reason')
      await expect(detail).toContainText('影响')
      await expect(detail).toContainText('建议核对')
      await expect(detail).toContainText(scenario.theme === 'tools' ? '子代理' : '团体预约')
      await expect(detail.getByRole('link', { name: '查看第三方能力表' })).toHaveAttribute('href', /sample\.example\.invalid\/source-12/)
      await expect(detail.getByRole('link', { name: '查看官方集成说明' })).toHaveAttribute('href', /sample\.example\.invalid\/source-14/)
      await page.screenshot({ path: info.outputPath(`gaps-${scenario.theme}-${scenario.outcome}-desktop.png`), animations: 'disabled' })
      await page.setViewportSize({ width: 360, height: 900 })
      await report.getByTestId('coverage-first-reason').scrollIntoViewIfNeeded()
      await expect(report.getByTestId('coverage-first-reason')).toBeVisible()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
      await page.screenshot({ path: info.outputPath(`gaps-${scenario.theme}-${scenario.outcome}-360.png`), animations: 'disabled' })
      await report.getByTestId('research-coverage').screenshot({ path: info.outputPath(`gaps-${scenario.theme}-${scenario.outcome}-360-reasons.png`), animations: 'disabled' })
      await page.setViewportSize({ width: 1024, height: 962 })
      await report.getByRole('button', { name: '收起研究原因' }).click()
      await page.getByRole('button', { name: '查看研究范围原因', exact: true }).first().click()
      await expect(detail).toBeVisible()
      await report.getByRole('button', { name: '收起研究原因' }).click()
      await page.reload()
      await expect(report.getByTestId('coverage-first-reason')).toContainText(scenario.theme === 'tools' ? 'Meridian' : 'River Museum', { timeout: 20000 })
      const [download] = await Promise.all([page.waitForEvent('download'), report.getByRole('button', { name: '下载 Markdown' }).click()])
      const exported = await readFile((await download.path())!, 'utf8')
      expect(exported).toContain('研究范围')
      expect(exported).toContain('影响')
      expect(exported).toContain('建议核对')
      expect(exported).not.toMatch(/body_sha256|text_sha256|s-capability-scope|observation_id/)
      expect(await f.counts()).toEqual(beforeRead)
      expect(businessPosts).toHaveLength(postsBeforeRead)

      await f.pause('gaps-write')
      if (scenario.outcome === 'clean') await f.pause('gaps-recheck')
      const recoveryPost = page.waitForRequest(request => request.method() === 'POST' && request.url().includes('/recoveries/'), { timeout: 30000 })
      await page.getByRole('button', { name: '修订报告', exact: true }).click()
      const sent = await recoveryPost
      expect((await sent.response())?.ok()).toBe(true)
      await f.entered('gaps-write')
      const recoveryPath = new URL(sent.url()).pathname.replace(/^\/api/, '')
      const body = sent.postDataJSON()
      const countsDuringWrite = await f.counts()
      const repeated = await f.post(recoveryPath, body)
      expect(repeated.ok()).toBe(true)
      expect(await f.counts()).toEqual(countsDuringWrite)
      await f.release('gaps-write')
      if (scenario.outcome === 'clean') {
        await f.entered('gaps-recheck')
        // Select the parent manuscript while both versions are readable and
        // the revision review has yet to promote the server default.
        await report.getByLabel('阅读报告版本').selectOption(parentHash)
        await expect.poll(async () => (await stabilizeCache(page)).researches.at(-1)?.selectedReportSource,
          { timeout: 20000 }).toBe('user')
        const selected = (await stabilizeCache(page)).researches.at(-1)!
        expect(selected.selectedReportSha256).toBe(parentHash)
        observations.explicitSelection = { reportSha256: selected.selectedReportSha256,
          source: selected.selectedReportSource, reviewPending: true }
        await f.release('gaps-recheck')
      }
      await f.completed(path)
      const result = await read()
      const after = await f.counts()
      observations.revision = { result, before: beforeRead, after, cache: await stabilizeCache(page) }
      await expect.poll(async () => (await stabilizeCache(page)).researches.at(-1)?.execution?.status,
        { timeout: 20000 }).toBe('completed')
      await expect.poll(async () => (await stabilizeCache(page)).researches.at(-1)?.execution?.run_id,
        { timeout: 20000 }).toBe(result.run_id)
      expect(after.writer).toBe((beforeRead.writer ?? 0) + 1)
      expect(after['light-review']).toBe((beforeRead['light-review'] ?? 0) + (scenario.outcome === 'same' ? 0 : 1))
      expect(after.supervisor).toBe(3)
      expect(after.search).toBe(4)
      for (const key of ['supervisor', 'search', 'researcher', 'compression', 'scope-model', 'scope-search'])
        expect(after[key] ?? 0).toBe(beforeRead[key] ?? 0)
      expect(result.research_coverage).toEqual(coverage)
      const inputs = (await readFile(join(f.directory, 'gaps-inputs.jsonl'), 'utf8')).trim().split('\n').map(line => JSON.parse(line))
      const writes = inputs.filter(row => row.kind === 'writer' && row.revision)
      const rechecks = inputs.filter(row => row.kind === 'light-review' && row.revised)
      expect(writes).toHaveLength(1)
      expect(rechecks).toHaveLength(scenario.outcome === 'same' ? 0 : 1)
      for (const request of [...writes, ...rechecks]) {
        expect(request.source_characters).toBeLessThanOrEqual(48000)
        expect(request.key_checks).toMatchObject({ table_header: true, guide: true, terminology: true, limitation: true, exception: true,
          table_rows: [true, true, true, true, true, true] })
      }
      const citedIssue = writes[0].issue_material.find((row: { issue_index: number }) => row.issue_index === 2)
      expect(citedIssue).toBeDefined()
      expect(citedIssue.source_versions.every((row: { url: string }) => row.url.endsWith('/source-10'))).toBe(true)
      if (citedIssue.status === 'unlocated') expect(citedIssue.source_versions).toEqual([])
      if (scenario.outcome === 'same') {
        expect(result.report_versions).toHaveLength(1)
        expect(result.report_selection?.preferred_report_sha256).toBe(parentHash)
      } else {
        expect(result.report_versions).toHaveLength(2)
        const revised = result.report_versions!.find(version => version.report_sha256 !== parentHash)!
        expect(revised.report_review_summary?.status).toBe('completed')
        if (scenario.outcome === 'important') {
          expect(result.report_selection?.preferred_report_sha256).toBe(parentHash)
          expect(revised.report_review_summary?.issues?.[0].severity).toBe('important')
          await expect(report.getByLabel('阅读报告版本')).toHaveValue(parentHash, { timeout: 20000 })
          await report.getByLabel('阅读报告版本').selectOption(revised.report_sha256)
          await expect(report).toContainText('重要审阅意见', { timeout: 20000 })
        } else {
          expect(result.report_selection?.preferred_report_sha256).toBe(revised.report_sha256)
          expect(revised.report_review_summary?.issues).toEqual([])
          // A successful promotion retains the manuscript explicitly selected
          // by the reader before the revision review completed.
          await expect(report.getByLabel('阅读报告版本')).toHaveValue(parentHash, { timeout: 20000 })
          await report.getByLabel('阅读报告版本').selectOption(revised.report_sha256)
          await expect(report.getByLabel('阅读报告版本')).toHaveValue(revised.report_sha256)
          await expect(report).toContainText('本次审阅未发现明显问题', { timeout: 20000 })
        }
        await report.getByTestId('report-verification').locator('summary').click()
        const limits = revised.report_review_summary?.material_limits?.items ?? []
        if (limits.length) {
          await expect(report.getByTestId('review-material-limits')).toBeVisible()
          for (const item of limits)
            await expect(report.getByTestId('review-material-limits').locator(`[data-material-ref="${item.ref}"]`)).toHaveAttribute('data-kind', item.kind)
        }
        if (limits.some(item => item.ref === 10 && item.kind === 'ambiguous_version')) {
          await expect(report.getByTestId('review-material-limits')).toContainText('来源 [10]')
          await expect(report.getByTestId('review-material-limits')).toContainText('版本')
        }
      }
      observations.initial = { original, during, checkpointCoverage: checkpoints.research_coverage }
      observations.revision = { result, before: beforeRead, after, actualInputs: inputs }
      observations.readonly = { businessPosts: postsBeforeRead, modelAndSearchDelta: 0, exportContainsReasons: true }
      await f.stop()
      await f.start()
      const replay = await f.post(recoveryPath, body)
      expect(replay.ok()).toBe(true)
      expect((await replay.json()).run_id).toBe(result.run_id)
      expect(await f.counts()).toEqual(after)
      const postsBeforeRestartRead = businessPosts.length
      await page.reload()
      await expect(report.getByTestId('coverage-first-reason')).toContainText(scenario.theme === 'tools' ? 'Meridian' : 'River Museum', { timeout: 20000 })
      if (scenario.outcome !== 'same') {
        const revised = result.report_versions!.find(version => version.report_sha256 !== parentHash)!
        await report.getByLabel('阅读报告版本').selectOption(revised.report_sha256)
        await expect(report.getByTestId('coverage-first-reason')).toContainText(scenario.theme === 'tools' ? 'Meridian' : 'River Museum')
      }
      expect((await read()).research_coverage).toEqual(coverage)
      expect(await f.counts()).toEqual(after)
      expect(businessPosts).toHaveLength(postsBeforeRestartRead)
      observations.restarted = { receipt: await read(), calls: await f.counts() }
      await page.screenshot({ path: info.outputPath(`gaps-${scenario.theme}-${scenario.outcome}-restarted.png`), animations: 'disabled' })
    } finally {
      await writeFile(info.outputPath('gaps-S-acceptance.json'), JSON.stringify(observations, null, 2))
      await info.attach('gaps-S-acceptance', { contentType: 'application/json', body: JSON.stringify(observations, null, 2) })
      await f.finish()
    }
  })
}

for (const name of ['H3', 'H4'] as const) {
  test(`stabilize native: ${name} real receipt click revision recheck and restart`, async ({ page }, info) => {
    const f = await fixture(page.request, info, false, false, false, false, undefined, name === 'H4', name)
    const observations: Record<string, unknown> = {}
    let path = ''
    try {
      if (name === 'H3') {
        const response = await f.post('/atlas-fixture/seed-legacy', {})
        expect(response.ok(), await response.text()).toBe(true)
        const seed = await response.json()
        path = `/atlas/threads/${seed.thread_id}/submissions/${seed.turn_id}`
        const legacy = await (await f.get(path)).json()
        expect(legacy.recovery.allowed).toBe(false)
        const modern = await (await f.get(`${path}?report_policy_version=2`)).json()
        expect(modern.recovery).toMatchObject({allowed: true, reason: 'revise_report', report_policy_version: 2,
          report_action: 'revise_report', report_sha256: seed.report_sha256})
        expect(modern.configuration.report_policy_version).toBeUndefined()
        expect(modern.report_versions[0].review.verification_summary.verified_ids).toHaveLength(44)
        expect(modern.report_versions[0].review.verification_summary.pending_ids).toHaveLength(9)
        observations.legacy = {legacy, modern, seed}
        await openHistoricalSession(page, f, seed, modern.configuration)
      } else {
        await f.pause('stabilize-review')
        await page.goto('/')
        const input = page.getByRole('textbox', {name: '研究问题或补充要求'})
        await input.fill('比较 Alpha 与 Beta ADE 的定位和功能；仅选择 Beta Desktop，排除成本与同名终端。')
        await page.getByRole('button', {name: '发送消息'}).click()
        const card = page.getByRole('region', {name: '研究范围提案'})
        await expect(card.getByRole('button', {name: '确认并开始研究'})).toBeEnabled({timeout: 30000})
        await expect(card).toContainText('比较定位')
        await expect(card).toContainText('比较功能')
        const sent = page.waitForRequest(request => request.method() === 'POST' && request.url().includes('/submissions/'))
        await card.getByRole('button', {name: '确认并开始研究'}).click()
        const request = await sent
        await assertBrowserSubmissionAccepted(request)
        path = new URL(request.url()).pathname.replace(/^\/api/, '')
        expect(request.postDataJSON().report_policy_version).toBe(2)
        await f.entered('stabilize-review')
        const pending = await (await f.get(`${path}?report_policy_version=2`)).json()
        expect(pending.status).toBe('accepted')
        expect(pending.report_versions[0].complete).toBe(true)
        const report = page.getByTestId('live-report')
        await expect(report).toContainText('图形化 diff', {timeout: 20000})
        await expect(report).toContainText('移动端会话管理')
        const [download] = await Promise.all([page.waitForEvent('download'), report.getByRole('button', {name: '下载 Markdown'}).click()])
        expect(await readFile((await download.path())!, 'utf8')).toContain('图形化 diff')
        observations.beforeReview = pending
        expect((await f.counts())['light-review'] ?? 0).toBe(0)
        await f.release('stabilize-review')
        await f.completed(path)
      }
      const read = async () => (await (await f.get(`${path}?report_policy_version=2`)).json()) as SubmissionReceipt
      const original = await read()
      const parentHash = original.recovery.report_sha256!
      expect(original.recovery).toMatchObject({allowed: true, reason: 'revise_report', report_action: 'revise_report', report_policy_version: 2})
      const report = page.getByTestId('live-report')
      await expect(report).toBeVisible({timeout: 20000})
      await expect(page.getByRole('button', {name: '修订报告', exact: true})).toBeEnabled({timeout: 20000})
      if (name === 'H4') {
        await expect(report).toContainText('2 条重要审阅意见')
        await report.getByText('查看详情', {exact: true}).first().click()
        await expect(report).toContainText('Mobile session management')
        expect(JSON.stringify(original.report_versions)).not.toContain('"passed":true')
      }
      const before = await f.counts()
      const invalid = {research_id: original.research_id, parent_run_id: original.run_id, checkpoint_id: original.recovery.checkpoint_id,
        report_sha256: parentHash, report_action: 'revise_report', report_policy_version: 2}
      const refusals: {status: number; reason?: string}[] = []
      for (const body of [
        {...invalid, report_sha256: '0'.repeat(64)}, {...invalid, parent_run_id: crypto.randomUUID()},
        {...invalid, report_action: 'retry_report_review'}, {...invalid, report_policy_version: 3},
        {research_id: original.research_id, parent_run_id: original.run_id, checkpoint_id: original.recovery.checkpoint_id,
          report_policy_version: 2, report_action: 'revise_report'},
      ]) {
        const rejected = await f.post(`${path}/recoveries/${crypto.randomUUID()}`, body)
        expect(rejected.ok()).toBe(false)
        refusals.push({status: rejected.status(), ...(await rejected.json())})
      }
      observations.refusals = refusals
      expect(await f.counts()).toEqual(before)
      // H3 interrupts after a saved different draft and before its review.
      // H4 interrupts before writing. Each resumes the original accepted action.
      const pause = name === 'H3' ? 'stabilize-recheck' : 'stabilize-write'
      await f.pause(pause)
      const sent = page.waitForRequest(request => request.method() === 'POST' && request.url().includes('/recoveries/'))
      await page.getByRole('button', {name: '修订报告', exact: true}).click()
      const request = await sent
      const recoveryBody = request.postDataJSON()
      const recoveryPath = new URL(request.url()).pathname.replace(/^\/api/, '')
      expect(recoveryBody).toMatchObject(invalid)
      const accepted = await request.response()
      expect(accepted?.ok()).toBe(true)
      await f.entered(pause)
      const during = await read()
      const duringCounts = await f.counts()
      expect(duringCounts.writer).toBe((before.writer ?? 0) + (name === 'H3' ? 1 : 0))
      expect(duringCounts['light-review'] ?? 0).toBe(before['light-review'] ?? 0)
      if (name === 'H3') {
        expect(during.report_versions).toHaveLength(2)
        expect(during.report_selection?.preferred_report_sha256).toBe(parentHash)
      }
      const duplicate = await f.post(recoveryPath, recoveryBody)
      expect(duplicate.ok()).toBe(true)
      expect(await f.counts()).toEqual(duringCounts)
      await f.stop()
      await f.release(pause)
      await f.start()
      const interrupted = await read()
      observations.interrupted = interrupted
      await page.reload()
      await expect(report).toBeVisible({timeout: 20000})
      const resume = page.getByRole('button', {name: /继续审核报告|继续生成报告|重试恢复请求|重试同一提交/}).first()
      await expect(resume).toBeEnabled({timeout: 20000})
      await resume.click()
      const completed = await f.completed(path)
      const result = await read()
      await expect.poll(async () => (await stabilizeCache(page)).researches.at(-1)?.execution?.status, {timeout: 20000}).toBe('completed')
      await expect.poll(async () => (await stabilizeCache(page)).researches.at(-1)?.execution?.run_id, {timeout: 20000}).toBe(result.run_id)
      const local = await stabilizeCache(page)
      expect(local.threadId).toBe(original.thread_id)
      expect(local.researches.at(-1)?.config).toEqual(original.configuration)
      expect(completed.status).toBe('completed')
      expect(result.report_versions).toHaveLength(2)
      expect(result.report_selection?.preferred_report_sha256).not.toBe(parentHash)
      const revised = result.report_versions!.find(row => row.report_sha256 !== parentHash)!
      expect(revised.text).toContain('修订后保留条件')
      expect(revised.report_review_summary).toMatchObject({status: 'completed', issues: []})
      expect(result.report_selection?.action_report_sha256).toBeNull()
      await expect(report.getByLabel('阅读报告版本')).toHaveValue(revised.report_sha256, {timeout: 20000})
      if (await report.getByRole('button', {name: '展开全文', exact: true}).count())
        await report.getByRole('button', {name: '展开全文', exact: true}).click()
      await expect(report).toContainText('修订后保留条件', {timeout: 20000})
      await expect(report).toContainText('本次审阅未发现明显问题')
      const after = await f.counts()
      expect(after.writer).toBe((before.writer ?? 0) + 1)
      expect(after['light-review']).toBe((before['light-review'] ?? 0) + 1)
      for (const key of ['search', 'scope-search', 'supervisor', 'researcher', 'compression', 'review', 'excerpt-review', 'condition-selection'])
        expect(after[key] ?? 0).toBe(before[key] ?? 0)
      const inputs = (await readFile(join(f.directory, 'stabilize-inputs.jsonl'), 'utf8')).trim().split('\n').map(line => JSON.parse(line))
      const actualWrite = inputs.filter(row => row.kind === 'writer' && row.parent_sha256)
      expect(actualWrite).toHaveLength(1)
      expect(actualWrite[0].source_characters).toBeLessThanOrEqual(48000)
      if (name === 'H4') expect(actualWrite[0].key_passages).toHaveLength(5)
      observations.revision = {original, during, before, duringCounts, after, result, recoveryBody, inputs}
      await f.stop()
      await f.start()
      const replay = await f.post(recoveryPath, recoveryBody)
      expect(replay.ok()).toBe(true)
      expect((await replay.json()).run_id).toBe(result.run_id)
      expect(await f.counts()).toEqual(after)
      const expired = await f.post(`${path}/recoveries/${crypto.randomUUID()}`, recoveryBody)
      expect(expired.status()).toBe(409)
      expect(await f.counts()).toEqual(after)
      observations.expired = {status: expired.status(), ...(await expired.json())}
      await page.reload()
      await expect(report).toBeVisible({timeout: 20000})
      await expect(report.getByLabel('阅读报告版本')).toHaveValue(revised.report_sha256, {timeout: 20000})
      if (await report.getByRole('button', {name: '展开全文', exact: true}).count())
        await report.getByRole('button', {name: '展开全文', exact: true}).click()
      await expect(report).toContainText('修订后保留条件', {timeout: 20000})
      observations.final = await read()
      await report.getByLabel('阅读报告版本').scrollIntoViewIfNeeded()
      await page.screenshot({path: info.outputPath(`stabilize-${name}-complete.png`), animations: 'disabled'})
    } finally {
      await info.attach(`stabilize-${name}-acceptance`, {contentType: 'application/json', body: JSON.stringify(observations, null, 2)})
      await f.finish()
    }
  })
}

test('stabilize native: H3 competing tabs and unknown write never resend', async ({page}, info) => {
  const f = await fixture(page.request, info, false, false, false, false, undefined, false, 'H3')
  const observations: Record<string, unknown> = {}
  const second = await page.context().newPage()
  try {
    const seedResponse = await f.post('/atlas-fixture/seed-legacy', {})
    expect(seedResponse.ok()).toBe(true)
    const seed = await seedResponse.json()
    const path = `/atlas/threads/${seed.thread_id}/submissions/${seed.turn_id}`
    const original = await (await f.get(`${path}?report_policy_version=2`)).json()
    await openHistoricalSession(page, f, seed, original.configuration)
    await expect(page.getByRole('button', {name: '修订报告', exact: true})).toBeEnabled({timeout: 20000})
    await second.goto('/')
    await expect(second.getByRole('button', {name: '修订报告', exact: true})).toBeEnabled({timeout: 20000})
    await writeFile(join(f.directory, 'stabilize-unknown-write'), '1')
    await f.pause('stabilize-unknown-write')
    // Hold the two real same-parent GET responses until both readers have
    // obtained them. The responses and permissions are never fabricated.
    let release!: () => void
    const barrier = new Promise<void>(done => {release = done})
    let readers = 0
    for (const view of [page, second]) {
      let first = true
      await view.route(`**/api${path}*`, async route => {
        if (!first || route.request().method() !== 'GET') return route.continue()
        first = false
        const response = await route.fetch()
        readers += 1
        if (readers === 2) release()
        await barrier
        await route.fulfill({response})
      })
    }
    const sends = [page, second].map(view => view.waitForRequest(request =>
      request.method() === 'POST' && request.url().includes('/recoveries/')))
    await Promise.all([page, second].map(view => view.getByRole('button', {name: '修订报告', exact: true}).click()))
    const requests = await Promise.all(sends)
    const responses = await Promise.all(requests.map(request => request.response()))
    expect(responses.map(response => response!.status()).sort()).toEqual([200, 409])
    const winner = responses.findIndex(response => response!.ok())
    const recoveryPath = new URL(requests[winner].url()).pathname.replace(/^\/api/, '')
    const body = requests[winner].postDataJSON()
    await f.entered('stabilize-unknown-write')
    const sentCounts = await f.counts()
    expect(sentCounts.writer).toBe(1)
    expect(sentCounts['light-review'] ?? 0).toBe(0)
    const duplicate = await f.post(recoveryPath, body)
    expect(duplicate.ok()).toBe(true)
    expect(await f.counts()).toEqual(sentCounts)
    await f.stop()
    await f.release('stabilize-unknown-write')
    await f.start()
    const interrupted = await (await f.get(`${path}?report_policy_version=2`)).json()
    expect(interrupted.status).toBe('interrupted')
    const view = [page, second][winner]
    await view.reload()
    await expect(view.getByTestId('live-report')).toBeVisible({timeout: 20000})
    const resume = view.getByRole('button', {name: /继续审核报告|继续生成报告|重试恢复请求|重试同一提交/}).first()
    await expect(resume).toBeEnabled({timeout: 20000})
    await resume.click()
    await f.completed(path)
    const result = await (await f.get(`${path}?report_policy_version=2`)).json()
    expect(result.report_versions).toHaveLength(1)
    expect(result.report_versions[0].report_sha256).toBe(seed.report_sha256)
    expect(result.usage_summary.research_totals.unknown_requests).toBeGreaterThanOrEqual(1)
    expect(result.recovery.allowed).toBe(false)
    expect(result.report_selection.stop_reason).toBe('request_receipt_unknown')
    const after = await f.counts()
    expect(after.writer).toBe(1)
    expect(after['light-review'] ?? 0).toBe(0)
    const replay = await f.post(recoveryPath, body)
    expect(replay.ok()).toBe(true)
    expect(await f.counts()).toEqual(after)
    observations.competingAndUnknown = {original, statuses: responses.map(response => response!.status()), body, interrupted, result,
      sentCounts, after, callsNotRepeated: true}
  } finally {
    await info.attach('stabilize-native-unknown', {contentType: 'application/json', body: JSON.stringify(observations, null, 2)})
    await second.close()
    await f.finish()
  }
})

test('stabilize native: H3 unknown recheck keeps both manuscripts without a new send', async ({page}, info) => {
  const f = await fixture(page.request, info, false, false, false, false, undefined, false, 'H3')
  const observations: Record<string, unknown> = {}
  try {
    const seedResponse = await f.post('/atlas-fixture/seed-legacy', {})
    expect(seedResponse.ok()).toBe(true)
    const seed = await seedResponse.json()
    const path = `/atlas/threads/${seed.thread_id}/submissions/${seed.turn_id}`
    const read = async () => (await (await f.get(`${path}?report_policy_version=2`)).json()) as SubmissionReceipt
    const original = await read()
    await openHistoricalSession(page, f, seed, original.configuration!)
    await expect(page.getByRole('button', {name: '修订报告', exact: true})).toBeEnabled({timeout: 20000})
    await writeFile(join(f.directory, 'stabilize-unknown-review'), '1')
    await f.pause('stabilize-unknown-review')
    const sent = page.waitForRequest(request => request.method() === 'POST' && request.url().includes('/recoveries/'))
    await page.getByRole('button', {name: '修订报告', exact: true}).click()
    const request = await sent
    const body = request.postDataJSON()
    const recoveryPath = new URL(request.url()).pathname.replace(/^\/api/, '')
    expect((await request.response())!.ok()).toBe(true)
    await f.entered('stabilize-unknown-review')
    const during = await read()
    expect(during.report_versions).toHaveLength(2)
    expect(during.report_selection?.preferred_report_sha256).toBe(seed.report_sha256)
    const sentCounts = await f.counts()
    expect(sentCounts.writer).toBe(1)
    expect(sentCounts['light-review']).toBe(1)
    const duplicate = await f.post(recoveryPath, body)
    expect(duplicate.ok()).toBe(true)
    expect(await f.counts()).toEqual(sentCounts)
    await f.stop()
    await f.release('stabilize-unknown-review')
    await f.start()
    const interrupted = await read()
    expect(interrupted.status).toBe('interrupted')
    await page.reload()
    await expect(page.getByTestId('live-report')).toBeVisible({timeout: 20000})
    const resume = page.getByRole('button', {name: /继续审核报告|继续生成报告|重试恢复请求|重试同一提交/}).first()
    await expect(resume).toBeEnabled({timeout: 20000})
    await resume.click()
    await f.completed(path)
    const result = await read()
    expect(result.report_versions).toHaveLength(2)
    expect(result.report_selection?.preferred_report_sha256).toBe(seed.report_sha256)
    const latest = result.report_versions!.find(row => row.report_sha256 !== seed.report_sha256)!
    expect(latest.report_review_summary?.status).toBe('unavailable')
    expect(latest.text).toContain('修订后保留条件')
    expect(result.recovery.allowed).toBe(false)
    expect(result.usage_summary!.research_totals.unknown_requests).toBeGreaterThanOrEqual(1)
    const after = await f.counts()
    expect(after.writer).toBe(1)
    expect(after['light-review']).toBe(1)
    const replay = await f.post(recoveryPath, body)
    expect(replay.ok()).toBe(true)
    expect(await f.counts()).toEqual(after)
    observations.unknownRecheck = {original, body, during, interrupted, result, sentCounts, after,
      bothManuscriptsReadable: true, newCommandDisallowed: true}
  } finally {
    await info.attach('stabilize-native-unknown-review', {contentType: 'application/json', body: JSON.stringify(observations, null, 2)})
    await f.finish()
  }
})

test('native proposal requests object clues before offering direction edits', async ({ page }, info) => {
  const f = await fixture(page.request, info, false, false, false, false, undefined, true)
  try {
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto('/')
    const input = page.getByRole('textbox', { name: '研究问题或补充要求' })
    const card = page.getByRole('region', { name: '研究范围提案' })
    const retry = card.getByRole('button', { name: '重新生成提案' })
    const confirm = card.getByRole('button', { name: '确认并开始研究' })
    const clue = card.getByRole('textbox', { name: '补充研究对象' })
    const sendClue = card.getByRole('button', { name: '发送线索' })
    await input.fill('对比 Claude Code 和 Orca 的区别')
    await expect(page.getByRole('button', { name: '发送消息' })).toBeEnabled()
    await input.press('Enter')
    await expect(retry).toBeEnabled({ timeout: 30000 })
    await expect(card).toContainText('请提供 Orca 的全名或链接')
    await expect(card).toContainText('Claude Code')
    await expect(card.getByRole('link')).toHaveCount(1)
    await expect(card.getByText('研究方向')).toHaveCount(0)
    await expect(card.getByLabel('自定义研究方向')).toHaveCount(0)
    await expect(confirm).toHaveCount(0)
    await expect(clue).toBeEditable()
    await expect(sendClue).toBeDisabled()
    await expect(page.getByTestId('live-status').last()).toContainText('等待补充')
    await page.setViewportSize({ width: 1440, height: 1050 })
    await card.scrollIntoViewIfNeeded()
    await card.screenshot({ path: info.outputPath('proposal-card.png'), animations: 'disabled' })
    await page.setViewportSize({ width: 390, height: 844 })
    let release!: () => void
    const hold = new Promise<void>((resolve) => {
      release = resolve
    })
    await page.route('**/atlas/threads/*/submissions/*', async (route) => {
      if (route.request().method() === 'POST') await hold
      await route.continue()
    })
    try {
      await retry.click()
      const draft = page.getByRole('region', { name: '补充线索草稿' })
      await draft.getByRole('textbox').fill('Orca')
      await draft.getByRole('textbox').press('Enter')
      await expect(input).toHaveValue('Orca')
      await expect(draft.getByRole('button', { name: '发送线索' })).toBeDisabled()
      await expect(page.locator('details.scope-card textarea')).toHaveCount(0)
      await draft.screenshot({ path: info.outputPath('proposal-pending.png'), animations: 'disabled' })
    } finally {
      release()
    }
    await expect(card).toContainText('第 2 版', { timeout: 20000 })
    await expect(input).toHaveAttribute('placeholder', /全名、链接/)
    await expect(clue).toHaveValue('Orca')
    await input.fill('Orca Editor')
    await expect(clue).toHaveValue('Orca Editor')
    await clue.fill('我指的是 Orca Editor')
    await expect(input).toHaveValue('我指的是 Orca Editor')
    await expect(retry).toBeDisabled()
    await page.reload()
    await expect(input).toHaveValue('我指的是 Orca Editor')
    await expect(retry).toBeDisabled()
    await expect(clue).toHaveValue('我指的是 Orca Editor')
    await expect(sendClue).toBeEnabled({ timeout: 15000 })
    expect(await card.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true)
    await card.screenshot({ path: info.outputPath('proposal-clue.png'), animations: 'disabled' })
    await sendClue.click()
    await expect(confirm).toBeEnabled({ timeout: 20000 })
    await expect(card).toContainText('第 3 版')
    await expect(card.getByLabel('自定义研究方向')).toBeEditable()
    await expect(retry).toHaveCount(0)
    const live = await cache(page)
    const turns = live.researches[0].turns
    expect(turns.map((t) => t.scope?.action)).toEqual(['start', 'revise', 'revise'])
    expect(turns[2].text).toBe('我指的是 Orca Editor')
    expect(turns[2].scope).toMatchObject({
      base_turn_id: turns[1].id,
      selection: { objects: { left: 'cc' }, custom_directions: [] },
    })
    expect((await f.counts()).brief ?? 0).toBe(0)
    expect(await f.runs(live.threadId)).toHaveLength(3)
    const direction = card.getByLabel('自定义研究方向')
    await direction.fill('集成方式')
    await direction.press('Enter')
    await input.fill('模拟提案生成失败')
    await input.press('Enter')
    await expect(card).toContainText('提案生成失败', { timeout: 20000 })
    await expect(card).toContainText('集成方式')
    await expect(card.getByRole('checkbox').first()).toBeDisabled()
    await expect(clue).toBeEditable()
    await expect(retry).toBeEnabled()
    await clue.fill('https://example.org/orca')
    await expect(sendClue).toBeEnabled()
    await expect(retry).toBeDisabled()
    await expect(input).toHaveValue('https://example.org/orca')
    await card.screenshot({ path: info.outputPath('proposal-failed.png'), animations: 'disabled' })
    await expect(confirm).toHaveCount(0)
    await expect(page.getByTestId('live-status').last()).toContainText('等待重试')
    expect((await f.counts()).brief ?? 0).toBe(0)
  } finally {
    await f.finish()
  }
})

test('native proposal waits for explicit confirmation across switch, revision and reload', async ({
  page,
}, info) => {
  const f = await fixture(page.request, info, false, false, false, false, undefined, true)
  try {
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto('/')
    const input = page.getByRole('textbox', { name: '研究问题或补充要求' })
    const card = page.getByRole('region', { name: '研究范围提案' })
    const start = card.getByRole('button', { name: '确认并开始研究' })
    await input.fill('对比 Claude Code 和 Orca')
    await page.getByRole('button', { name: '发送消息' }).click()
    await expect(start).toBeEnabled({ timeout: 30000 })
    await expect(card.getByRole('link')).toHaveCount(3)
    await expect(card).toContainText('待确认')
    await card.getByRole('button', { name: '切换至此对象' }).click()
    await expect(card).toContainText('第 2 版', { timeout: 20000 })
    await card.getByLabel('价格').uncheck()
    const custom = card.getByLabel('自定义研究方向')
    await custom.fill('工具调度')
    await custom.press('Enter')
    await page.reload()
    await expect(start).toBeEnabled({ timeout: 15000 })
    await expect(card.getByLabel('价格')).not.toBeChecked()
    await expect(card).toContainText('工具调度')
    await input.fill('开始，只看底层架构，去掉价格')
    await expect(start).toBeDisabled()
    await input.press('Enter')
    await expect(card).toContainText('第 3 版', { timeout: 20000 })
    await expect(card.getByLabel('价格')).toHaveCount(0)
    const calls = await f.counts()
    for (const key of ['brief', 'supervisor', 'writer']) expect(calls[key] ?? 0).toBe(0)
    expect(await card.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true)
    await page.screenshot({ path: info.outputPath('proposal.png') })
    await start.click()
    await expect(page.getByTestId('live-status').last()).toHaveAttribute(
      'data-status',
      'succeeded',
      { timeout: 30000 },
    )
    const live = await cache(page)
    const run = live.researches[0]
    expect(run.turns.map((t) => t.scope?.action)).toEqual(['start', 'switch', 'revise', 'confirm'])
    expect(run.brief).toContain('Orca Assistant')
    expect(run.brief).toContain('工具调度')
    expect(run.brief).toContain('明确排除：价格')
    expect(run.turns[0].scopeLogs?.[0].events.some((e) => e.kind === 'hit')).toBe(true)
    expect((await f.counts()).brief).toBe(1)
    expect(await f.runs(live.threadId)).toHaveLength(4)
  } finally {
    await f.finish()
  }
})

test('native proposal reconciles a stale tab without replaying confirmation', async ({
  page,
}, info) => {
  const f = await fixture(page.request, info, false, false, false, false, undefined, true)
  try {
    await page.goto('/')
    await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('对比 Claude Code 和 Orca')
    await page.getByRole('button', { name: '发送消息' }).click()
    const confirm = page.getByRole('button', { name: '确认并开始研究' })
    await expect(confirm).toBeEnabled({ timeout: 30000 })
    const live = await cache(page)
    const run = live.researches[0]
    const architecture = run.turns[0].proposal?.directions.find(row => row.title === '底层架构')?.id
    expect(architecture).toBeTruthy()
    const path = '/atlas/threads/' + live.threadId + '/submissions/' + crypto.randomUUID()
    expect(
      (
        await f.post(path, {
          research_id: run.id,
          text: '只看架构',
          expected_turn_id: run.turns[0].id,
          scope: {
            version: 1,
            action: 'revise',
            base_turn_id: run.turns[0].id,
            selection: {
              objects: { left: 'cc', right: 'a' },
              direction_ids: [architecture!],
              custom_directions: [],
            },
          },
        })
      ).ok(),
    ).toBe(true)
    await f.completed(path)
    await confirm.click()
    await expect(page.getByRole('region', { name: '研究范围提案' })).toContainText('第 2 版', {
      timeout: 15000,
    })
    expect(await f.runs(live.threadId)).toHaveLength(2)
    expect((await f.counts()).brief ?? 0).toBe(0)
  } finally {
    await f.finish()
  }
})

test('native proposal confirmation is idempotent and brief recovery keeps scope', async ({
  request,
}, info) => {
  const f = await fixture(request, info, false, false, false, false, undefined, true)
  try {
    const first = await f.newSubmission('对比 Claude Code 和 Orca')
    const start = { ...first.body, scope: { version: 1, action: 'start' } }
    expect((await f.post(first.path, start)).ok()).toBe(true)
    await f.completed(first.path)
    const path = () => `/atlas/threads/${first.thread}/submissions/${crypto.randomUUID()}`
    const body = {
      research_id: start.research_id,
      expected_turn_id: first.turn,
      text: '确认并开始研究',
      scope: {
        version: 1,
        action: 'confirm',
        base_turn_id: first.turn,
        selection: {
          objects: { left: 'cc', right: 'a' },
          direction_ids: ['architecture'],
          custom_directions: ['恢复验证'],
        },
      },
    }
    expect((await f.post(path(), { ...body, scope: undefined })).status()).toBe(409)
    expect(
      (await f.post(path(), { ...body, scope: { ...body.scope, base_turn_id: 'stale' } })).status(),
    ).toBe(409)
    expect(
      (
        await f.post(path(), {
          ...body,
          scope: {
            ...body.scope,
            selection: { ...body.scope.selection, direction_ids: ['foreign'] },
          },
        })
      ).status(),
    ).toBe(400)
    await f.pause('brief')
    const confirm = path()
    const before = await f.post(confirm, body)
    expect(before.ok()).toBe(true)
    await f.entered('brief')
    expect((await (await f.post(confirm, body)).json()).run_id).toBe((await before.json()).run_id)
    expect(await f.runs(first.thread)).toHaveLength(2)
    await f.stop()
    await f.start()
    const interrupted = await (await f.get(confirm)).json()
    expect(interrupted.recovery).toMatchObject({ allowed: true, node: 'write_research_brief' })
    await f.release('brief')
    const recovery = {
      research_id: body.research_id,
      parent_run_id: interrupted.run_id,
      checkpoint_id: interrupted.recovery.checkpoint_id,
    }
    expect((await f.post(confirm + '/recoveries/' + crypto.randomUUID(), recovery)).ok()).toBe(true)
    await f.completed(confirm)
    const state = (await (await f.get('/threads/' + first.thread + '/state')).json()).values
    expect(state.scoping.confirmed_scope.custom_directions).toEqual(['恢复验证'])
    expect(state.research_status).toBe('succeeded')
    expect((await f.counts()).writer).toBe(1)
    expect((await f.post(path(), body)).status()).toBe(409)
    expect(await f.runs(first.thread)).toHaveLength(3)
  } finally {
    await f.finish()
  }
})

const cache = (page: Page): Promise<LiveThread> =>
  page.evaluate(() => {
    const workspace = JSON.parse(localStorage.getItem('atlas-workspace:v1')!)
    return workspace.threads.find((item: { id: string }) => item.id === workspace.activeThreadId)
      .live
  })

test('super agent: persist A while B is in flight and never replay either after a crash', async ({
  request,
}, info) => {
  const f = await fixture(request, info, false, false, true)
  const observations: Record<string, unknown> = {}
  try {
    const { path, body, thread } = await f.newSubmission(sample.prompt)
    expect((await f.post(path, body)).ok()).toBe(true)
    await f.entered('worker-B')
    await expect.poll(async () => (await f.counts())['worker-A']).toBe(1)
    const read = async () => await (await f.get(path)).json()
    await expect.soft
      .poll(async () => (await read()).tasks?.map((t: { status: string }) => t.status), {
        timeout: 5000,
      })
      .toEqual(['completed', 'running'])
    const before = await read()
    observations.before = { receipt: before, calls: await f.counts() }
    await f.stop()
    await f.start()
    const after = await read()
    observations.afterRestart = { receipt: after, calls: await f.counts() }
    expect(after.tasks?.map((t: { status: string }) => t.status)).toEqual([
      'completed',
      'receipt_unknown',
    ])
    expect(after.tasks[0]).toEqual(before.tasks[0])
    expect(after.tasks[0].source_evidence).toMatchObject([sample.sources.A])
    expect(after.recovery).toMatchObject({
      allowed: true,
      reason: 'continue_without_unknown_tasks',
    })
    const recoveryPath = `${path}/recoveries/${crypto.randomUUID()}`
    const recovery = {
      research_id: body.research_id,
      parent_run_id: after.run_id,
      checkpoint_id: after.recovery.checkpoint_id,
    }
    expect((await f.post(recoveryPath, recovery)).ok()).toBe(true)
    await f.completed(path)
    expect((await f.post(recoveryPath, recovery)).ok()).toBe(true)
    const state = (await (await f.get(`/threads/${thread}/state`)).json()).values
    expect(state.research_status).toBe('partial')
    expect(state.notes).toHaveLength(1)
    expect(state.final_report).toContain(sample.claims.condition)
    expect(await f.counts()).toMatchObject({ 'worker-A': 1, 'worker-B': 1, writer: 1 })
    observations.final = { state, calls: await f.counts() }
  } finally {
    const evidence = info.outputPath('super-agent-crash.json')
    await writeFile(evidence, JSON.stringify(observations, null, 2))
    await info.attach('super-agent-crash', { contentType: 'application/json', path: evidence })
    await f.finish()
  }
})

test('super agent: keep external Worker leases across backend restart and skip an unconfirmed search', async ({
  page,
}, info) => {
  const searchRequests: number[] = []
  const search = createHttpServer((request, response) => {
    const url = new URL(request.url ?? '/', 'http://127.0.0.1')
    if (url.pathname !== '/search') {
      response.writeHead(404).end()
      return
    }
    searchRequests.push(Number(url.searchParams.get('pid')))
    // Leave the connection open after the search service receives the request.
  })
  await new Promise<void>((ready, reject) => {
    search.once('error', reject)
    search.listen(0, '127.0.0.1', ready)
  })
  const address = search.address()
  expect(typeof address).toBe('object')
  if (!address || typeof address === 'string') throw new Error('Search fixture must use TCP')
  const observations: Record<string, unknown> = {}
  let f: Awaited<ReturnType<typeof fixture>> | undefined
  try {
    const backend = await fixture(page.request, info, false, false, false, false, address.port)
    f = backend
    await backend.pause('worker-A')
    await page.goto('/')
    await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill(sample.prompt)
    const submitted = page.waitForRequest(
      (request) => request.method() === 'POST' && /\/submissions\/[^/]+$/.test(request.url()),
    )
    await page.getByRole('button', { name: '发送消息' }).click()
    const submission = new URL((await submitted).url()).pathname.replace(/^\/api/, '')
    const read = async (): Promise<SubmissionReceipt> => (await backend.get(submission)).json()
    const thread = (await cache(page)).threadId
    const tasks = page.getByTestId('research-task')
    await expect(tasks.filter({ hasText: 'A · 已排队，等待 Worker 领取' })).toBeVisible()
    const workers = [await backend.startWorker(), await backend.startWorker()]
    await expect(tasks.filter({ hasText: 'A · 进行中' })).toBeVisible()
    await expect(tasks.filter({ hasText: 'B · 已排队，等待 Worker 配额' })).toBeVisible()
    const before = await read()
    expect(before.tasks?.map(({ status, queue_status }) => [status, queue_status])).toEqual([
      ['running', undefined],
      ['pending', 'waiting_for_quota'],
    ])
    observations.beforeRestart = before

    await backend.stop()
    await backend.start()
    expect(
      workers.every(({ handle }) => handle.exitCode === null && handle.signalCode === null),
    ).toBe(true)
    const restarted = await read()
    observations.afterRestart = restarted
    expect(restarted.tasks).toEqual(before.tasks)
    expect(restarted.recovery).toMatchObject({ allowed: true, reason: 'resume_research_tasks' })
    expect(await backend.counts()).toMatchObject({ 'worker-A': 1 })
    await page.reload()
    await expect(tasks.filter({ hasText: 'A · 进行中' })).toBeVisible()
    await expect(tasks.filter({ hasText: 'B · 已排队，等待 Worker 配额' })).toBeVisible()
    await page.getByRole('button', { name: '从检查点继续' }).click()
    await backend.release('worker-A')
    await expect.poll(() => searchRequests.length, { timeout: 20000 }).toBe(1)
    await expect(tasks.filter({ hasText: 'A · 已完成' })).toBeVisible()
    await expect(tasks.filter({ hasText: 'B · 进行中' })).toBeVisible()
    const working = await read()
    observations.afterSearchSend = working
    const crashed = workers.find((worker) => worker.pid === searchRequests[0])
    expect(crashed).toBeDefined()
    await backend.stopWorker(crashed?.handle)
    await backend.startWorker()
    await expect(tasks.filter({ hasText: 'B · 回执未知' })).toBeVisible({ timeout: 20000 })

    const final = await backend.completed(submission)
    const state = (await (await backend.get(`/threads/${thread}/state`)).json()).values
    const counts = await backend.counts()
    observations.final = { final, state, counts, searchRequests }
    expect(final.tasks?.map(({ id, status }) => [id, status])).toEqual([
      [before.tasks?.[0].id, 'completed'],
      [before.tasks?.[1].id, 'receipt_unknown'],
    ])
    expect(final.tasks?.[0]).toEqual(working.tasks?.[0])
    expect(final.tasks?.[0].source_evidence).toMatchObject([sample.sources.A])
    expect(state.research_status).toBe('partial')
    expect(state.final_report).toContain(sample.claims.condition)
    await expect(page.getByTestId('live-report')).toContainText(sample.claims.condition)
    expect(searchRequests).toEqual([crashed?.pid])
    expect(counts).toMatchObject({
      'worker-A': 1,
      'worker-B': 1,
      'search-A': 1,
      'search-B': 1,
      writer: 1,
    })
    expect(await backend.runs(thread)).toHaveLength(2)
  } finally {
    search.closeAllConnections()
    await new Promise<void>((closed) => search.close(() => closed()))
    const evidence = info.outputPath('external-worker-recovery.json')
    await writeFile(evidence, JSON.stringify({ ...observations, searchRequests }, null, 2))
    await info.attach('external-worker-recovery', {
      contentType: 'application/json',
      path: evidence,
    })
    await f?.finish()
  }
})

test('super agent: resume a paused decision after restart without repeating search', async ({ page }, info) => {
  const f = await fixture(page.request, info, false, false, true)
  try {
    await f.pause('decision-outage')
    await f.release('worker-B')
    const first = await f.newSubmission(sample.prompt)
    expect((await f.post(first.path, first.body)).ok()).toBe(true)
    const initial = await f.completed(first.path)
    const target = initial.tasks![0]
    expect(target).toMatchObject({ status: 'awaiting_input', recovery: 'decision' })
    expect(target.source_evidence).toMatchObject([sample.sources.A])
    expect(initial.tasks![1].question).toBe(sample.question)
    await f.stop()
    await f.release('decision-outage')
    await f.start()
    expect((await f.completed(first.path)).tasks).toEqual(initial.tasks)
    const body = { ...first.body, task_id: target.id, expected_turn_id: first.turn, text: '恢复此任务' }
    const path = `/atlas/threads/${first.thread}/submissions/${crypto.randomUUID()}`
    expect((await f.post(path, { ...body, text: 'invalid' })).status()).toBe(409)
    expect((await f.post(path, body)).ok()).toBe(true)
    const resumed = await f.completed(path)
    expect(resumed.tasks![0]).toMatchObject({ id: target.id, status: 'completed' })
    expect(resumed.tasks![1]).toEqual(initial.tasks![1])
    expect(initial.task_work?.[target.id]?.current?.search_count).toBe(1)
    expect(resumed.task_work?.[target.id]?.previous).toEqual(initial.task_work?.[target.id]?.current)
    expect(resumed.task_work?.[target.id]?.current?.search_count).toBe(0)
    expect((await f.post(path, body)).ok()).toBe(true)
    expect(await f.counts()).toMatchObject({ 'worker-A': 2, 'worker-B': 1, 'search-A': 1, compression: 1 })
    expect(await f.runs(first.thread)).toHaveLength(2)
  } finally {
    await f.finish()
  }
})

test('super agent: recover a saved audit after compression times out and review drops support', async ({
  page,
}, info) => {
  const f = await fixture(page.request, info, false, false, true)
  try {
    await f.failCompression()
    await f.pause('omit-claim-support')
    await f.release('worker-B')
    await page.goto('/')
    const input = page.getByRole('textbox', { name: '研究问题或补充要求' })
    const send = page.getByRole('button', { name: '发送消息' })
    await input.fill(sample.prompt)
    await send.click()
    const tasks = page.getByTestId('research-task')
    await expect(tasks.filter({ hasText: 'A · 覆盖缺口' })).toBeVisible({timeout:20000})
    await expect(tasks.filter({ hasText: 'B · 等你回答' })).toContainText(sample.question)
    const live = await cache(page)
    const turn = live.researches.at(-1)!.turns[0]
    const submissions = `/atlas/threads/${live.threadId}/submissions`
    const before = await f.completed(`${submissions}/${turn.id}`)
    expect(before.tasks?.[0].source_evidence).toMatchObject([sample.sources.A])
    const useSaved = async (topic: string) => {
      await tasks.filter({hasText: topic + ' · 覆盖缺口'}).getByRole('link', {name:'打开任务'}).click()
      const submitted = page.waitForRequest(
        (request) => request.method() === 'POST' && request.url().includes('/submissions/'),
      )
      await page.getByRole('button', {name:'用已有材料继续'}).click()
      const target = new URL((await submitted).url()).pathname.replace(/^\/api/, '')
      await page.getByRole('button', {name:'关闭任务收件箱'}).click()
      await f.completed(target)
      return target
    }
    expect(before.tasks?.[0].recovery).toBe('compression')
    await useSaved('A')
    await expect(tasks.filter({hasText:'A · 未完成'})).toBeVisible()
    const reply = page.waitForRequest(
      (request) => request.method() === 'POST' && request.url().includes('/submissions/'),
    )
    await input.fill(sample.answer)
    await send.click()
    const sent = await reply
    const answerPath = new URL(sent.url()).pathname.replace(/^\/api/, '')
    expect(sent.postDataJSON().task_id).toBe(before.tasks![1].id)
    const answered = await f.completed(answerPath)
    expect(answered.tasks?.[1].recovery).toBe('compression')
    const path = await useSaved('B')
    const original = await f.completed(path)
    expect(original.tasks?.map(({ id, status }) => [id, status])).toEqual(
      before.tasks!.map(({ id }) => [id, 'failed']),
    )
    expect(original.tasks?.[1].source_evidence).toMatchObject([sample.sources.B])
    const readState = async (receipt: SubmissionReceipt) =>
      (await (await f.get(`/threads/${live.threadId}/state/${receipt.checkpoint_id}`)).json()).values
    const draft = await readState(original)
    expect(draft).toMatchObject({
      research_status: 'partial', research_phase: 'writing', final_report: '',
    })
    expect(draft.report_reviews).toMatchObject([
      {
        status: 'unavailable', error_type: 'ReportReviewFormatError',
        diagnostics: { validation_error_types: ['incomplete_claim_support'] },
      },
    ])
    expect(original.recovery).toMatchObject({ allowed: true, reason: 'retry_report_review' })
    const report = page.getByTestId('live-report')
    await expect(report).toBeVisible()
    await expect(report.getByTestId('report-verification')).toContainText('核验暂未完成')
    const calls = await f.counts()
    expect(calls).toMatchObject({
      'worker-A': 1, 'worker-B': 2, 'search-A': 1, 'search-B': 1,
      compression: 2, writer: 1, review: 2, 'condition-selection': 1,
    })

    await f.pause('before-create')
    const retry = page.waitForRequest(
      (request) => request.method() === 'POST' && request.url().includes('/recoveries/'),
    )
    await page.getByRole('button', { name: '重新核验', exact: true }).click()
    const request = await retry
    const recoveryPath = new URL(request.url()).pathname.replace(/^\/api/, '')
    const body = request.postDataJSON()
    expect(body).toEqual({
      research_id: original.research_id,
      parent_run_id: original.run_id,
      checkpoint_id: original.checkpoint_id,
    })
    await f.entered('before-create')
    await f.stop()
    await f.release('before-create')
    await f.release('omit-claim-support')
    await f.start()
    await page.reload()
    const pending = (await (await f.get(path)).json()) as SubmissionReceipt
    expect(pending.status).toBe('retryable')
    expect(pending.attempts.at(-1)).toMatchObject({
      attempt_id: recoveryPath.split('/').at(-1), kind: 'review',
    })
    await expect(report).toBeVisible()
    expect(await f.counts()).toEqual(calls)
    await page.getByRole('button', { name: '重试同一提交', exact: true }).click()
    const delivered = await f.completed(path)
    expect(delivered.run_id).toBe(pending.run_id)
    expect(delivered.tasks).toEqual(original.tasks)
    expect(delivered.event_run_id).toBe(original.event_run_id)
    await expect(report).toContainText(sample.claims.condition)
    await expect(report).toContainText(sample.claims.publicB)
    await expect(report).toContainText(sample.claims.userB)
    await expect(report.locator('[data-reviewed="user"]')).toHaveText('来自用户补答')

    const state = await readState(delivered)
    expect(state.research_status).toBe('partial')
    expect(state.research_phase).toBe('complete')
    expect(state.notes).toEqual([])
    expect(state.source_evidence).toEqual(draft.source_evidence)
    expect(state.research_errors.map(({ code }: { code: string }) => code)).toEqual([
      'compression_failed',
      'research_incomplete',
      'compression_failed',
      'research_incomplete',
    ])
    expect(state.report_reviews).toMatchObject([
      draft.report_reviews[0],
      {
        passed: true,
        report_sha256: draft.report_reviews[0].report_sha256,
        source_support: [
          { evidence: [{ url: sample.sources.A.url }] },
          { evidence: [{ url: sample.sources.B.url }] },
          {
            evidence: [],
            task_replies: [{ task_id: before.tasks![1].id, turn_id: answered.turn_id }],
          },
        ],
      },
    ])
    const after = await f.counts()
    expect(after).toEqual({
      ...calls, 'native-created': calls['native-created'] + 1, review: calls.review + 1, 'excerpt-review': 1,
    })
    const replay = await f.post(recoveryPath, body)
    expect(replay.ok()).toBe(true)
    expect((await replay.json()).run_id).toBe(delivered.run_id)
    await page.reload()
    await expect(report.locator('[data-reviewed="user"]')).toBeVisible()
    expect(await f.counts()).toEqual(after)
    expect(await f.runs(live.threadId)).toHaveLength(5)
  } finally {
    await f.finish()
  }
})

test('super agent: resume only B after restart and reject mixed report attribution', async ({
  page,
}, info) => {
  const f = await fixture(page.request, info, false, false, true)
  try {
    await f.probeAQuestion()
    await f.probeMixedReview()
    await f.probeIncompleteExcerpt()
    await page.goto('/')
    expect((await (await page.request.get('/api/atlas-fixture/identity')).json()).fixture_id).toBe(
      f.id,
    )
    const input = page.getByRole('textbox', { name: '研究问题或补充要求' })
    const send = page.getByRole('button', { name: '发送消息' })
    const tasks = page.getByTestId('research-task')
    const question = sample.question
    await input.fill(sample.prompt)
    await expect(send).toBeEnabled({ timeout: 15000 })
    await send.click()
    await f.entered('worker-B')
    await expect(tasks.filter({ hasText: 'A · 已完成' })).toBeVisible()
    await f.release('worker-B')
    await expect(page.getByTestId('live-status')).toHaveAttribute('data-status', 'awaiting_input', {
      timeout: 25000,
    })
    await expect(tasks.filter({ hasText: 'B · 等你回答' })).toContainText(question)
    const live = await cache(page)
    const research = live.researches.at(-1)!
    const submission = `/atlas/threads/${live.threadId}/submissions`
    const original = `${submission}/${research.turns.at(-1)!.id}`
    const before = await f.completed(original)
    expect(before.tasks?.map((t) => t.status)).toEqual(['completed', 'awaiting_input'])
    const beforeCalls = await f.counts()
    expect(beforeCalls).toMatchObject({ 'unplanned-question-A': 1, 'rejected-question-A': 1 })

    await page.reload()
    await expect(tasks.filter({ hasText: 'B · 等你回答' })).toContainText(question)
    await f.stop()
    await f.start()
    const after = await f.completed(original)
    expect(after.tasks).toEqual(before.tasks)
    const restartCalls = await f.counts()
    expect(restartCalls).toEqual(beforeCalls)
    expect(restartCalls).toMatchObject({
      'worker-A': 1,
      'worker-B': 1,
      'search-A': 1,
    })
    expect(restartCalls['search-B'] ?? 0).toBe(0)
    // Drop cached receipts to ensure the restarted workbench reads both tasks
    // from the backend, while keeping only the local conversation identity.
    await page.evaluate(() => {
      const workspace = JSON.parse(localStorage.getItem('atlas-workspace:v1')!)
      const live = workspace.threads.find(
        (t: { id: string }) => t.id === workspace.activeThreadId,
      ).live
      delete live.researches.at(-1).execution
      localStorage.setItem('atlas-workspace:v1', JSON.stringify(workspace))
    })
    await page.reload()
    const done = tasks.filter({ hasText: 'A · 已完成' })
    await expect(done).toBeVisible()
    await done.getByText('查看研究结论').click()
    await expect(done.getByText(/A 受控结论/)).toBeVisible()
    await done.getByText('查看来源原文').click()
    await expect(done.getByText(sample.sources.A.text, { exact: true })).toBeVisible()
    await expect(tasks.filter({ hasText: 'B · 等你回答' })).toContainText(question)
    const target = before.tasks![1].id
    await expect(page.locator('[data-flow-node="clarify"]')).toHaveAttribute(
      'data-status',
      'completed',
    )
    await expect(page.locator(`[data-flow-node="researcher-${target}"]`)).toHaveAttribute(
      'data-status',
      'waiting',
    )
    const body = { research_id: research.id, text: sample.answer, expected_turn_id: before.turn_id }
    const invalid = `${submission}/${crypto.randomUUID()}`
    expect((await f.post(invalid, body)).status()).toBe(409)
    expect((await f.post(invalid, { ...body, task_id: before.tasks![0].id })).status()).toBe(409)
    const answer = page.waitForRequest(
      (req) => req.method() === 'POST' && req.url().includes('/submissions/'),
    )
    await input.fill(sample.answer)
    await expect(send).toBeEnabled()
    await send.click()
    const sent = await answer
    expect(sent.postDataJSON()).toMatchObject({ ...body, task_id: target })
    const answerPath = new URL(sent.url()).pathname.replace(/^\/api/, '')
    const receipt = await f.completed(answerPath)
    expect(receipt.tasks?.map((t) => t.status)).toEqual(['completed', 'completed'])
    expect(receipt.tasks?.[1].id).toBe(target)
    expect((await (await f.post(answerPath, sent.postDataJSON())).json()).checkpoint_id).toBe(
      receipt.checkpoint_id,
    )
    expect(
      (await (await f.post(answerPath, { ...sent.postDataJSON(), text: 'CPython 3.15' })).json())
        .reason,
    ).toBe('submission_payload_conflict')
    expect((await f.completed(original)).tasks).toEqual(before.tasks)
    const report = page.getByTestId('live-report')
    await expect(report).toContainText(sample.claims.condition, { timeout: 15000 })
    await expect(report).toContainText(sample.claims.publicB)
    await expect(report).toContainText(sample.claims.userB)
    await expect(report.getByRole('link', { name: '来源 1', exact: true })).toBeVisible()
    await expect(report.getByRole('link', { name: '来源 2', exact: true })).toBeVisible()
    await expect(report.locator('[data-source-index="1"] a')).toHaveAttribute(
      'href',
      sample.sources.A.url,
    )
    await expect(report.locator('[data-source-index="2"] a')).toHaveAttribute(
      'href',
      sample.sources.B.url,
    )
    const verifiedA = report.getByRole('link', { name: '核对来源 · A', exact: true })
    const verifiedB = report.getByRole('link', { name: '核对来源 · B', exact: true })
    await expect(verifiedA).toHaveAttribute('href', sample.sources.A.url)
    await expect(verifiedB).toHaveAttribute('href', sample.sources.B.url)
    await expect(report.locator('[data-reviewed="user"]')).toHaveText('来自用户补答')
    await expect(report.locator('[data-reviewed="user"]')).not.toHaveAttribute('href')
    await page
      .context()
      .route(sample.sources.A.url, (route) =>
        route.fulfill({ contentType: 'text/plain; charset=utf-8', body: '已打开 A 的出处' }),
      )
    const openedSource = page.waitForEvent('popup')
    await verifiedA.click()
    const sourceTab = await openedSource
    await expect(sourceTab).toHaveURL(sample.sources.A.url)
    await expect(sourceTab.locator('body')).toContainText('已打开 A 的出处')
    await sourceTab.close()
    await page.reload()
    await expect(verifiedB).toBeVisible()
    await expect(report.locator('[data-reviewed="user"]')).toBeVisible()
    const state = (await (await f.get(`/threads/${live.threadId}/state`)).json()).values
    expect(state.research_status).toBe('succeeded')
    expect(state.notes).toHaveLength(2)
    expect(state.notes.filter((note: string) => note.includes('A 受控结论'))).toHaveLength(1)
    expect(state.report_reviews).toHaveLength(2)
    expect(state.report_reviews[0]).toMatchObject({
      status: 'completed',
      passed: false,
      issues: [
        expect.stringContaining('断言 3 同时关联'),
        expect.stringContaining('断言 2 的原文摘录缺少适用版本、对 PEP 779 本身的批准决定'),
      ],
      rejected_source_support: [{ claim_id: 2 }],
      review_model_reads: 3,
    })
    expect(state.report_reviews[0].source_support).toBeUndefined()
    expect(state.report_reviews[1]).toMatchObject({
      status: 'completed',
      passed: true,
      review_model_reads: 4,
      source_support: [
        {
          claim_id: 1,
          evidence: [
            {
              url: sample.sources.A.url,
              start: 0,
              end: sample.sources.A.text.length,
            },
          ],
        },
        {
          claim_id: 2,
          evidence: [{ url: sample.sources.B.url, start: 0, end: sample.sources.B.text.length }],
        },
        {
          claim_id: 3,
          evidence: [],
          task_replies: [{ task_id: target, turn_id: receipt.turn_id }],
        },
      ],
      condition_coverage: [{ condition_id: 1, claim_ids: [1] }],
    })
    const finalCalls = await f.counts()
    expect(finalCalls).toMatchObject({
      'worker-A': 1,
      'worker-B': 2,
      'search-A': 1,
      'search-B': 1,
      clarify: 1,
      brief: 1,
      supervisor: 2,
      writer: 2,
      review: 2,
      'mixed-review': 1,
      'condition-selection': 1,
      'excerpt-review': 1,
    })
    expect(await f.runs(live.threadId)).toHaveLength(2)
    await expect(
      page.locator(`[data-flow-node="researcher-${before.tasks![0].id}"]`),
    ).toHaveAttribute('data-status', 'completed')
    const evidence = info.outputPath('super-agent-answer.json')
    await writeFile(
      evidence,
      JSON.stringify(
        {
          before: before.tasks,
          after: after.tasks,
          final: receipt.tasks,
          report: state.final_report,
          reviews: state.report_reviews,
          calls: { beforeRestart: beforeCalls, afterRestart: restartCalls, final: finalCalls },
        },
        null,
        2,
      ),
    )
    await info.attach('super-agent-answer', { contentType: 'application/json', path: evidence })
  } finally {
    await f.finish()
  }
})

test('super agent: task answer resumes a pinned published workflow', async ({ request }, info) => {
  const f = await fixture(request, info, false, false, true)
  try {
    await f.probeIncompleteExcerpt()
    const draftResponse = await f.post('/atlas/workflows', {
      request_id: crypto.randomUUID(),
      name: 'Super Agent P0 fixture',
      source: { kind: 'template', template_id: 'standard_research' },
    })
    expect(draftResponse.ok()).toBe(true)
    const draft = await draftResponse.json()
    const publish = () =>
      f.post(`/atlas/workflows/${draft.workflow_id}/publish`, {
        request_id: crypto.randomUUID(),
        expected_edit_version: draft.edit_version,
        note: 'Fixed source test',
      })
    const published = await publish()
    expect(published.ok()).toBe(true)
    const revision = await published.json()
    const workflow_ref = { workflow_id: revision.workflow_id, revision_id: revision.revision_id }
    const s = await f.newSubmission(sample.prompt)
    const submit = await f.post(s.path, { ...s.body, workflow_ref })
    expect(submit.ok()).toBe(true)
    await f.entered('worker-B')
    await f.release('worker-B')
    const initial = await f.completed(s.path)
    expect(initial.tasks?.map((t) => t.status)).toEqual(['completed', 'awaiting_input'])
    expect(initial.workflow_binding?.workflow_ref).toEqual(workflow_ref)
    // The pinned workflow and effective configuration survive the process restart.
    await f.stop()
    await f.start()
    const path = `/atlas/threads/${s.thread}/submissions/${crypto.randomUUID()}`
    const answer = {
      ...s.body,
      text: sample.answer,
      task_id: initial.tasks![1].id,
      expected_turn_id: s.turn,
    }
    const wrong = await f.post(path, {
      ...answer,
      workflow_ref: { ...workflow_ref, revision_id: crypto.randomUUID() },
    })
    expect(wrong.status()).toBe(409)
    expect((await f.post(path, { ...answer, workflow_ref })).ok()).toBe(true)
    const result = await f.completed(path)
    expect(result.workflow_binding).toEqual(initial.workflow_binding)
    expect(result.configuration).toEqual(initial.configuration)
    expect(result.tasks?.map((t) => t.status)).toEqual(['completed', 'completed'])
    const state = (await (await f.get(`/threads/${s.thread}/state`)).json()).values
    expect(state.research_status).toBe('succeeded')
    const statusExcerpt = 'Status:\n:   Final\n'
    const statusStart = sample.sources.B.text.indexOf(statusExcerpt)
    expect(state.report_reviews).toMatchObject([
      {
        status: 'completed',
        passed: false,
        issues: [
          expect.stringContaining('断言 2 的原文摘录缺少适用版本、对 PEP 779 本身的批准决定'),
        ],
        rejected_source_support: [
          {
            claim_id: 2,
            evidence: [
              {
                url: sample.sources.B.url,
                start: statusStart,
                end: statusStart + statusExcerpt.length,
              },
            ],
          },
        ],
        review_model_reads: 3,
      },
      {
        status: 'completed',
        passed: true,
        source_support: [
          { claim_id: 1 },
          {
            claim_id: 2,
            evidence: [{ url: sample.sources.B.url, start: 0, end: sample.sources.B.text.length }],
          },
          { claim_id: 3, evidence: [], task_replies: [{ task_id: answer.task_id }] },
        ],
        review_model_reads: 4,
      },
    ])
    expect(state.report_reviews[0].source_support).toBeUndefined()
    const calls = await f.counts()
    expect(calls).toMatchObject({
      'worker-A': 1,
      'worker-B': 2,
      clarify: 1,
      brief: 1,
      writer: 2,
      review: 2,
      'condition-selection': 1,
      'excerpt-review': 1,
    })
    await info.attach('super-agent-excerpt-revision', {
      contentType: 'application/json',
      body: JSON.stringify({ reviews: state.report_reviews, calls }, null, 2),
    })
  } finally {
    await f.finish()
  }
})

async function checkNativeInboxResearch(page: Page, info: TestInfo, failAnswer: boolean) {
  const f = await fixture(page.request, info, false, false, true)
  try {
    await f.release('worker-B')
    await page.goto('/')
    const studies = []
    for (const label of ['收件箱甲', '收件箱乙']) {
      await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill(`${label}。${sample.prompt}`)
      const submitted = page.waitForRequest((request) => request.method() === 'POST' && request.url().includes('/submissions/'))
      await page.getByRole('button', { name: '发送消息' }).click()
      const sent = await submitted
      await assertBrowserSubmissionAccepted(sent)
      const path = new URL(sent.url()).pathname.replace(/^\/api/, '')
      const receipt = await f.completed(path)
      const task = receipt.tasks?.find((task) => task.status === 'awaiting_input')
      expect(task).toBeDefined()
      studies.push({ path, receipt, task: task! })
      await expect(page.getByTestId('live-status')).toHaveAttribute('data-status', 'awaiting_input', { timeout: 20000 })
      if (label === '收件箱甲') await page.getByRole('button', { name: '新研究', exact: true }).click()
    }
    const [first, second] = studies
    expect(first.task.id).not.toBe(second.task.id)
    await page.reload()
    await page.getByRole('button', { name: '收件箱 2 项待答' }).click()
    const inbox = page.getByRole('dialog', { name: '任务收件箱' })
    await expect(inbox.getByRole('link', { name: /B.*收件箱乙.*等你回答/ })).toBeVisible()
    await inbox.getByRole('link', { name: /B.*收件箱甲.*等你回答/ }).click()
    const detail = page.getByRole('dialog', { name: '任务详情' })
    await expect(detail.getByText(sample.question)).toBeVisible()
    await detail.getByRole('textbox', { name: '给此任务的补答' }).fill(sample.answer)
    if (failAnswer) {
      await page.route('**/atlas/threads/*/submissions/*', async (route) => {
        if (route.request().method() === 'POST' && route.request().postDataJSON().task_id === first.task.id)
          await route.abort('failed')
        else
          await route.continue()
      })
    }
    const answer = page.waitForRequest((request) => request.method() === 'POST' && request.url().includes('/submissions/'))
    await detail.getByRole('button', { name: '提交补答' }).click()
    const request = await answer
    expect(request.postDataJSON()).toMatchObject({
      task_id: first.task.id, research_id: first.receipt.research_id, expected_turn_id: first.receipt.turn_id,
    })
    if (failAnswer) {
      await expect(assertBrowserSubmissionAccepted(request)).rejects.toThrow('Browser submission POST failed: net::ERR_FAILED')
      expect((await f.completed(first.path)).tasks).toEqual(first.receipt.tasks)
      expect((await f.completed(second.path)).tasks).toEqual(second.receipt.tasks)
      expect(await f.runs(first.receipt.thread_id)).toHaveLength(1)
      expect(await f.runs(second.receipt.thread_id)).toHaveLength(1)
      expect(await f.counts()).toMatchObject({ 'native-created': 2, 'worker-A': 2, 'worker-B': 2, 'search-A': 2 })
      return
    }
    await assertBrowserSubmissionAccepted(request)
    const result = await f.completed(new URL(request.url()).pathname.replace(/^\/api/, ''))
    expect(result.tasks?.find((task) => task.id === first.task.id)?.status).toBe('completed')
    await expect(detail.getByRole('heading', { name: 'B', exact: true })).toBeVisible()
    await expect(detail.getByText('B 受控结论', { exact: false })).toBeVisible()
    await expect(detail.getByRole('link', { name: 'B', exact: true })).toHaveAttribute('href', sample.sources.B.url)
    expect((await f.completed(second.path)).tasks).toEqual(second.receipt.tasks)
    expect(await f.counts()).toMatchObject({ 'worker-A': 2, 'worker-B': 3, 'search-A': 2, 'search-B': 1 })
  } finally {
    await f.finish()
  }
}

test('super agent: inbox restores two native researches and targets the inactive one', async ({ page }, info) => {
  await checkNativeInboxResearch(page, info, false)
})

test('super agent: inbox transport failure preserves the inactive research', async ({ page }, info) => {
  await checkNativeInboxResearch(page, info, true)
})

test('report native: resume a timed-out review without rewriting or researching', async ({ page }, info) => {
  await checkReviewRecovery(page, info, 'fail-excerpt-review')
})

test('report native: retry invalid JSON within limits and recover the same draft', async ({ page }, info) => {
  await checkReviewRecovery(page, info, 'invalid-review-json')
})

test('report native: recover review budget exhaustion from the saved candidate', async ({ page }, info) => {
  await checkReviewRecovery(page, info, 'fail-review-budget')
})

async function checkReviewRecovery(
  page: Page,
  info: TestInfo,
  failure: 'fail-excerpt-review' | 'invalid-review-json' | 'fail-review-budget',
) {
  const f = await fixture(page.request, info, false, false, true)
  try {
    await f.pause(failure)
    await f.release('worker-B')
    await page.goto('/')
    expect((await (await page.request.get('/api/atlas-fixture/identity')).json()).fixture_id).toBe(f.id)
    const input = page.getByRole('textbox', { name: '研究问题或补充要求' })
    const send = page.getByRole('button', { name: '发送消息' })
    await input.fill(sample.prompt)
    await send.click()
    await expect(page.getByTestId('live-status')).toHaveAttribute('data-status', 'awaiting_input', { timeout: 20000 })
    const sent = page.waitForRequest(
      (request) => request.method() === 'POST' && request.url().includes('/submissions/'),
    )
    await input.fill(sample.answer)
    await send.click()
    const path = new URL((await sent).url()).pathname.replace(/^\/api/, '')
    const original = await f.completed(path)
    const live = await cache(page)
    const originalState = (
      await (await f.get(`/threads/${live.threadId}/state/${original.checkpoint_id}`)).json()
    ).values
    expect(originalState.research_status).toBe('partial')
    expect(originalState.report_reviews.at(-1)).toMatchObject({
      status: 'unavailable',
      ...(failure === 'invalid-review-json'
        ? { error_type: 'ReportReviewFormatError', diagnostics: { validation_error_types: ['json_invalid'] } }
        : failure === 'fail-review-budget'
          ? { error_type: 'ReportReviewBudgetError', diagnostics: { budget_kind: 'total_requests' } }
        : { error_type: 'ReportReviewRequestError', diagnostics: { http_status: 504 } }),
    })
    expect(original.tasks?.map((task) => task.status)).toEqual(['completed', 'completed'])
    expect(original.recovery.reason).toBe('retry_report_review')
    const report = page.getByTestId('live-report')
    await expect(report).toContainText(sample.claims.publicB)
    await expect(report.getByTestId('report-verification')).toContainText('核验暂未完成')
    await expect(page.getByTestId('report-review-notice')).toHaveCount(0)
    const before = await f.counts()
    if (failure === 'invalid-review-json') expect(before['excerpt-review']).toBe(3) // initial read and two format corrections
    await f.stop()
    await f.start()
    await f.release(failure)
    await page.reload()
    await expect(report).toContainText(sample.claims.publicB)
    await expect(report.getByTestId('report-verification')).toContainText('核验暂未完成')
    const retry = page.waitForRequest(
      (request) => request.method() === 'POST' && request.url().includes('/recoveries/'),
    )
    await page.getByRole('button', { name: '重新核验', exact: true }).click()
    const request = await retry
    await expect(page.getByTestId('live-report')).toContainText(sample.claims.publicB)
    await expect(page.getByTestId('report-review-notice')).toHaveCount(0)
    const result = await f.completed(path)
    await expect(report.getByTestId('report-verification')).toContainText('核验通过')
    const state = (
      await (await f.get(`/threads/${live.threadId}/state/${result.checkpoint_id}`)).json()
    ).values
    expect(state.research_status).toBe('succeeded')
    expect(state.report_run_id).toBe(result.run_id)
    expect(state.report_reviews.at(-1)).toMatchObject({
      passed: true,
      report_sha256: originalState.report_reviews.at(-1).report_sha256,
      review_model_reads: 1,
    })
    expect(state.source_evidence).toEqual(originalState.source_evidence)
    expect(result.tasks).toEqual(original.tasks)
    expect(result.event_run_id).toBe(original.event_run_id)
    expect(result.attempts.at(-1)?.kind).toBe('review')
    expect(await f.counts()).toEqual({
      ...before,
      'native-created': before['native-created'] + 1,
      'excerpt-review': before['excerpt-review'] + 1,
    })
    const replay = await f.post(new URL(request.url()).pathname.replace(/^\/api/, ''), request.postDataJSON())
    expect((await replay.json()).run_id).toBe(result.run_id)
    expect(await f.runs(live.threadId)).toHaveLength(3)
  } finally {
    await f.finish()
  }
}

test('report native: supplement survives source failure, interrupted acceptance and replay', async ({ page }, info) => {
  const f = await fixture(page.request, info, false, false, true, true)
  const url = 'https://peps.python.org/pep-0779/#decision'
  try {
    await f.release('worker-B')
    await page.goto('/')
    const input = page.getByRole('textbox', { name: '研究问题或补充要求' })
    const send = page.getByRole('button', { name: '发送消息' })
    await input.fill(sample.prompt)
    await send.click()
    await expect(page.getByTestId('live-status')).toHaveAttribute('data-status', 'awaiting_input', { timeout: 20000 })
    const sent = page.waitForRequest((request) => request.method() === 'POST' && request.url().includes('/submissions/'))
    await input.fill(sample.answer)
    await send.click()
    const path = new URL((await sent).url()).pathname.replace(/^\/api/, '')
    const original = await f.completed(path)
    const live = await cache(page)
    const readState = async (receipt: SubmissionReceipt) => (
      await (await f.get(`/threads/${live.threadId}/state/${receipt.checkpoint_id}`)).json()
    ).values
    const originalState = await readState(original)
    expect(originalState.research_status).toBe('partial')
    expect(original.recovery.reason).toBe('add_report_evidence')
    expect(original.tasks?.map((task) => task.status)).toEqual(['completed', 'completed'])
    const before = await f.counts()

    const supplementInput = page.getByLabel('补充证据链接')
    const addEvidence = page.getByRole('button', { name: '补充证据并核验' })
    await f.pause('report-source')
    await supplementInput.fill(url)
    const failed = page.waitForResponse((response) => response.url().includes('/recoveries/') && response.status() === 422)
    await addEvidence.click()
    expect(await (await failed).json()).toEqual({ reason: 'report_source_unavailable' })
    await expect(page.getByText('未能读取该链接的正文，请检查页面或章节链接。')).toBeVisible()
    expect((await f.completed(path)).attempts).toEqual(original.attempts)
    expect(await f.counts()).toEqual({ ...before, 'supplement-read': 1 })
    await f.release('report-source')

    await f.pause('before-create')
    await supplementInput.fill(url)
    const acceptedRequest = page.waitForRequest((request) => request.method() === 'POST' && request.url().includes('/recoveries/'))
    await addEvidence.click()
    const accepted = await acceptedRequest
    const recoveryPath = new URL(accepted.url()).pathname.replace(/^\/api/, '')
    const recoveryBody = accepted.postDataJSON()
    await f.entered('before-create')
    await f.stop()
    await f.release('before-create')
    await f.start()
    await page.reload()
    const pending = (await (await f.get(path)).json()) as SubmissionReceipt
    expect(pending.status).toBe('retryable')
    expect(pending.attempts.at(-1)).toMatchObject({ attempt_id: recoveryPath.split('/').at(-1), kind: 'review' })
    await page.getByRole('button', { name: '重试同一提交', exact: true }).click()
    const result = await f.completed(path)
    const final = await readState(result)
    await expect(page.getByTestId('live-report')).toContainText(sample.claims.publicB)
    expect(final.research_status).toBe('succeeded')
    expect(result.tasks).toEqual(original.tasks)
    expect(final.report_reviews.at(-1)).toMatchObject({
      passed: true,
      report_sha256: originalState.report_reviews.at(-1).report_sha256,
    })
    expect(final.report_reviews.at(-1).source_support).toContainEqual(expect.objectContaining({
      evidence: [expect.objectContaining({ url })],
    }))
    expect(final.source_evidence).toEqual(expect.arrayContaining([
      ...originalState.source_evidence,
      expect.objectContaining({ url, retrieval: 'specified_url', text: sample.sources.B.text }),
    ]))
    const after = await f.counts()
    expect(after).toMatchObject({
      'supplement-read': 2, 'native-created': before['native-created'] + 1,
      search: before.search, 'worker-A': before['worker-A'], 'worker-B': before['worker-B'], writer: before.writer,
    })

    await f.stop()
    await f.start()
    const duplicate = await f.post(recoveryPath, recoveryBody)
    expect(duplicate.ok()).toBe(true)
    expect((await duplicate.json()).run_id).toBe(result.run_id)
    expect(await f.counts()).toEqual(after)
    expect(await f.runs(live.threadId)).toHaveLength(3)
    await info.attach('supplement-recovery', {
      contentType: 'application/json',
      body: JSON.stringify({ original, result, before, after, reviews: final.report_reviews }, null, 2),
    })
  } finally {
    await f.finish()
  }
})

for (const mode of ['after-write-restart', 'mid-write-restart', 'rejected'] as const) {
  test(`report native: supplement revision ${mode}`, async ({ page }, info) => {
    const f = await fixture(page.request, info, false, false, true, true)
    const url = 'https://peps.python.org/pep-0779/#decision'
    try {
      await f.pause('probe-supplement-revision')
      await f.release('worker-B')
      await page.goto('/')
      const input = page.getByRole('textbox', { name: '研究问题或补充要求' })
      const send = page.getByRole('button', { name: '发送消息' })
      await input.fill(sample.prompt)
      await send.click()
      await expect(page.getByTestId('live-status')).toHaveAttribute('data-status', 'awaiting_input', { timeout: 20000 })
      const submitted = page.waitForRequest((request) =>
        request.method() === 'POST' && request.url().includes('/submissions/'))
      await input.fill(sample.answer)
      await send.click()
      const path = new URL((await submitted).url()).pathname.replace(/^\/api/, '')
      const original = await f.completed(path)
      const live = await cache(page)
      const readState = async (receipt: SubmissionReceipt) =>
        (await (await f.get(`/threads/${live.threadId}/state/${receipt.checkpoint_id}`)).json()).values
      const beforeState = await readState(original)
      const before = await f.counts()
      expect(original.recovery.reason).toBe('add_report_evidence')
      const pausePoint = {
        'after-write-restart': 'revised-report-audit',
        'mid-write-restart': 'supplement-revision',
        rejected: 'reject-revised-report',
      }[mode]
      await f.pause(pausePoint)
      await page.getByLabel('补充证据链接').fill(url)
      const request = page.waitForRequest((item) => item.method() === 'POST' && item.url().includes('/recoveries/'))
      await page.getByRole('button', { name: '补充证据并核验' }).click()
      const supplement = await request
      const recoveryPath = new URL(supplement.url()).pathname.replace(/^\/api/, '')
      let replayPath = recoveryPath
      let replayBody = supplement.postDataJSON()
      await f.entered(pausePoint)
      await expect(page.getByTestId('live-report')).toBeVisible()
      if (mode !== 'rejected') {
        await f.stop()
        await f.release(pausePoint)
        await f.start()
        const interrupted = (await (await f.get(path)).json()) as SubmissionReceipt
        expect(interrupted.status).toBe('interrupted')
        expect(interrupted.recovery, interrupted.reason).toMatchObject({ allowed: true })
        await page.reload()
        const resumed = page.waitForRequest((item) => item.method() === 'POST' && item.url().includes('/recoveries/'))
        const resumeLabel = interrupted.recovery.reason === 'retry_report_review'
          ? '重新核验'
          : interrupted.recovery.reason === 'retry_report_generation'
            ? '重试生成报告'
            : interruptedReview(interrupted) ? '继续审核报告' : '继续生成报告'
        const resumeButton = page.getByRole('button', { name: resumeLabel, exact: true })
        await expect(resumeButton).toBeEnabled({ timeout: 20000 })
        await resumeButton.click()
        const recovery = await resumed
        replayPath = new URL(recovery.url()).pathname.replace(/^\/api/, '')
        replayBody = recovery.postDataJSON()
      }
      const result = await f.completed(path)
      const final = await readState(result)
      expect(result.tasks).toEqual(original.tasks)
      expect(final.report_reviews.slice(0, beforeState.report_reviews.length)).toEqual(beforeState.report_reviews)
      expect(final.source_evidence).toEqual(expect.arrayContaining([
        ...beforeState.source_evidence,
        expect.objectContaining({ url, section_id: 'decision' }),
      ]))
      const originalSha = beforeState.report_reviews.at(-1).report_sha256
      const last = final.report_reviews.at(-1)
      if (mode === 'after-write-restart') {
        expect(final.research_status).toBe('succeeded')
        expect(last).toMatchObject({ passed: true, revision_of_report_sha256: originalSha })
        expect(last.report_sha256).not.toBe(originalSha)
        expect(last.source_support.find(({ claim_id }: { claim_id: number }) => claim_id === 2).evidence)
          .toEqual([expect.objectContaining({ url })])
        await expect(page.getByTestId('live-report')).toContainText(sample.claims.publicB)
        await page.reload()
        await expect(page.getByTestId('live-report')).toContainText(sample.claims.publicB)
      } else {
        expect(final.final_report).toBe('')
        expect(final.research_status).toBe('partial')
        expect(last.passed).toBe(false)
        if (mode === 'rejected') expect(last.revision_of_report_sha256).toBe(originalSha)
        else expect(last.revision_failure.reason).toBe('report_revision_receipt_unknown')
        await expect(page.getByTestId('live-report')).toBeVisible()
        await expect(page.getByTestId('live-report').getByTestId('report-verification')).toContainText('有待核实内容')
      }
      const after = await f.counts()
      expect(after).toMatchObject({
        'supplement-read': 1, 'supplement-revision': 1, 'omit-supplemental-correction': 1,
        search: before.search, 'worker-A': before['worker-A'], 'worker-B': before['worker-B'],
        writer: before.writer + (mode === 'mid-write-restart' ? 0 : 1),
      })
      await f.stop()
      await f.start()
      for (const [url, body] of [[recoveryPath, supplement.postDataJSON()], [replayPath, replayBody]]) {
        const duplicate = await f.post(url, body)
        expect(duplicate.ok()).toBe(true)
        expect((await duplicate.json()).run_id).toBe(result.run_id)
      }
      expect(await f.counts()).toEqual(after)
    } finally {
      await f.finish()
    }
  })
}

test('report native: persisted partial stream survives restart and writer-only recovery', async ({
  page,
}, info) => {
  const f = await fixture(page.request, info, false, true)
  try {
    await f.pause('writer-stream')
    await page.goto('/')
    expect((await (await page.request.get('/api/atlas-fixture/identity')).json()).fixture_id).toBe(
      f.id,
    )
    await page
      .getByRole('textbox', { name: '研究问题或补充要求' })
      .fill('比较 Python 3.13 free-threaded 与默认构建。')
    await expect(page.getByRole('button', { name: '发送消息' })).toBeEnabled()
    await page.getByRole('button', { name: '发送消息' }).click()
    await f.entered('writer-stream')
    await expect(page.getByTestId('live-report-draft')).toContainText('API 测试替身')
    await expect(page.getByTestId('live-report')).toHaveCount(0)
    const beforeLive = await cache(page)
    const original = beforeLive.researches.at(-1)!
    const turn = original.turns.at(-1)!
    const before = await f.counts()
    expect(before.writer).toBe(1)
    expect(before.search).toBe(1)
    expect(before.compression).toBe(1)
    const path = `/atlas/threads/${beforeLive.threadId}/submissions/${turn.id}`
    const query = `?research_id=${original.id}&turn_id=${turn.id}`
    const reportPath = `/atlas/threads/${beforeLive.threadId}/runs/${turn.runId}/report-events${query}`
    const firstPage = await (await f.get(reportPath)).json()
    expect(firstPage.events.some((item: { kind: string }) => item.kind === 'delta')).toBe(true)
    expect(firstPage.sealed).toBe(false)
    const checkpointBefore = (await (await f.get(`/threads/${beforeLive.threadId}/state`)).json())
      .values
    expect(checkpointBefore.final_report).toBe('')
    await f.stop()
    await f.start()
    const interrupted = (await (await f.get(path)).json()) as SubmissionReceipt
    expect(interrupted.status).toBe('interrupted')
    expect(interrupted.recovery.allowed).toBe(true)
    expect(interrupted.recovery.node).toBe('final_report_generation')
    await page.reload()
    await expect(page.getByTestId('live-report-draft')).toContainText('API 测试替身')
    await expect(page.getByTestId('live-report-draft')).toContainText('已中断')
    expect(await f.runs(beforeLive.threadId)).toHaveLength(1)
    expect(await f.counts()).toEqual(before)
    await f.release('writer-stream')
    await page.getByRole('button', { name: '继续生成报告', exact: true }).click()
    const completed = await f.completed(path)
    await expect(page.getByTestId('live-report')).toContainText('API 测试替身')
    const afterLive = await cache(page)
    const final = afterLive.researches.at(-1)!
    const checkpoint = (
      await (await f.get(`/threads/${beforeLive.threadId}/state/${completed.checkpoint_id}`)).json()
    ).values
    expect(final.report).toBe(checkpoint.final_report)
    expect(final.reportIdentity?.runId).toBe(completed.run_id)
    expect(final.reportIdentity?.attemptId).toBe(completed.attempt_id)
    expect(completed.run_id).not.toBe(turn.runId)
    expect(completed.event_run_id).toBe(turn.runId)
    expect(completed.configuration).toEqual(interrupted.configuration)
    expect(final.sources).toEqual(checkpointBefore.sources)
    expect(final.notes).toEqual(checkpointBefore.notes)
    const counts = await f.counts()
    expect(counts.writer).toBe(2)
    expect(counts.search).toBe(before.search)
    expect(counts.compression).toBe(before.compression)
    expect(await f.runs(beforeLive.threadId)).toHaveLength(2)
    expect(
      (
        await f.post(`${path}/recoveries/${completed.attempt_id}`, {
          research_id: original.id,
          parent_run_id: turn.runId,
          checkpoint_id: interrupted.recovery.checkpoint_id,
        })
      ).ok(),
    ).toBe(true)
    await page.reload()
    await expect(page.getByTestId('live-report')).toContainText('API 测试替身')
    expect(await f.runs(beforeLive.threadId)).toHaveLength(2)
    expect(await f.counts()).toEqual(counts)
    await page.screenshot({ path: info.outputPath('native-stream-recovery.png'), fullPage: true })
  } finally {
    await f.finish()
  }
})

test('report native: retry failed generation without researching again', async ({ page }, info) => {
  const f = await fixture(page.request, info, false, true)
  try {
    await f.pause('fail-writer-stream')
    await page.goto('/')
    await page
      .getByRole('textbox', { name: '研究问题或补充要求' })
      .fill('比较 Python 3.13 free-threaded 与默认构建。')
    await page.getByRole('button', { name: '发送消息' }).click()
    const retry = page.getByRole('button', { name: '重试生成报告', exact: true })
    await expect(retry).toBeVisible({ timeout: 45000 })
    const live = await cache(page)
    const research = live.researches.at(-1)!
    const turn = research.turns.at(-1)!
    const path = `/atlas/threads/${live.threadId}/submissions/${turn.id}`
    const original = await f.completed(path)
    expect(original.recovery).toMatchObject({
      allowed: true,
      reason: 'retry_report_generation',
      node: 'final_report_generation',
    })
    const before = await f.counts()
    expect(before.writer).toBe(3)
    await page.reload()
    await expect(retry).toBeVisible()
    expect(await f.counts()).toEqual(before)

    await f.release('fail-writer-stream')
    const accepted = page.waitForResponse(
      (response) =>
        response.request().method() === 'POST' &&
        response.url().includes('/recoveries/') &&
        response.ok(),
    )
    await retry.click()
    await accepted
    const result = await f.completed(path)
    await expect(page.getByTestId('live-report')).toContainText('API 测试替身')
    expect(result.run_id).not.toBe(original.run_id)
    expect(result.event_run_id).toBe(original.event_run_id)
    expect(result.configuration).toEqual(original.configuration)
    expect(result.attempts.at(-1)?.kind).toBe('write')
    const final = (await cache(page)).researches.at(-1)!
    expect(final.sources).toEqual(research.sources)
    expect(final.notes).toEqual(research.notes)
    expect(final.errors).not.toContainEqual(
      expect.objectContaining({ code: 'report_generation_failed' }),
    )
    const after = await f.counts()
    expect(after.writer).toBe(before.writer + 1)
    expect(after.search).toBe(before.search)
    expect(after.compression).toBe(before.compression)

    const request = {
      research_id: research.id,
      parent_run_id: original.run_id,
      checkpoint_id: original.recovery.checkpoint_id,
    }
    expect((await f.post(`${path}/recoveries/${result.attempt_id}`, request)).ok()).toBe(true)
    expect((await f.post(`${path}/recoveries/${crypto.randomUUID()}`, request)).status()).toBe(409)
    expect(await f.runs(live.threadId)).toHaveLength(2)
    expect(await f.counts()).toEqual(after)
  } finally {
    await f.finish()
  }
})

async function configure(
  f: Awaited<ReturnType<typeof fixture>>,
  index: number,
  allowed: string[],
): Promise<RunSelection> {
  const config = (await (await f.get('/atlas/config')).json()) as BackendConfig
  return {
    version: 1,
    models: Object.fromEntries(
      Object.keys(config.catalog!.defaults).map((role) => [role, config.catalog!.models[index].id]),
    ),
    skills: { mode: 'manual', allowed },
  }
}

test('configuration native: concurrent studies execute all six selected roles and restrict actual Skills', async ({
  request,
}, info) => {
  const f = await fixture(request, info, true)
  try {
    const a = await f.newSubmission(),
      b = await f.newSubmission()
    const selections = [
      await configure(f, 0, ['academic-research']),
      await configure(f, 1, ['product-comparison']),
    ]
    const bodies = [a, b].map((s, index) => ({ ...s.body, selection: selections[index] }))
    const replies = await Promise.all([f.post(a.path, bodies[0]), f.post(b.path, bodies[1])])
    replies.forEach((reply) => expect(reply.ok()).toBe(true))
    const results = await Promise.all([f.completed(a.path), f.completed(b.path)])
    const calls = await f.counts()
    for (const [index, s] of [a, b].entries()) {
      expect(await f.runs(s.thread)).toHaveLength(1)
      const snapshot = (await (await f.get(`/threads/${s.thread}/state`)).json()).values
      expect(snapshot.research_status).toBe('succeeded')
      expect(snapshot.effective_config.selection).toEqual(selections[index])
      expect(results[index].configuration).toEqual(snapshot.effective_config)
      const loaded = snapshot.research_events
        .filter(
          (event: { tool: string; kind: string }) =>
            event.tool === 'load_skill' && event.kind === 'tool_finished',
        )
        .map((event: { query: string }) => event.query)
      expect(loaded).toEqual(selections[index].skills.allowed)
      for (const model of results[index].configuration!.models)
        expect(calls[`config:${model.role}:${model.model}`]).toBeGreaterThan(0)
      expect(
        (await f.post(s.path, { ...bodies[index], selection: selections[1 - index] })).status(),
      ).toBe(409)
    }
    expect(calls.search).toBe(2)
    expect(calls.writer).toBe(2)
    const invalid = await f.newSubmission()
    expect(
      (
        await f.post(invalid.path, {
          ...invalid.body,
          selection: { ...selections[0], models: { ...selections[0].models, SCOPING: 'unknown' } },
        })
      ).status(),
    ).toBe(400)
    expect(await f.runs(invalid.thread)).toHaveLength(0)
    expect(await f.counts()).toEqual(calls)
  } finally {
    await f.finish()
  }
})

test('configuration native: clarification inherits archived configuration after defaults change', async ({
  request,
}, info) => {
  const f = await fixture(request, info, true)
  try {
    const s = await f.newSubmission()
    const selection = await configure(f, 0, [])
    const body = { ...s.body, text: '请帮我比较产品。', selection }
    expect((await f.post(s.path, body)).ok()).toBe(true)
    const first = await f.completed(s.path)
    await f.stop()
    await f.changeDefaults()
    await f.start()
    expect((await (await f.get(s.path)).json()).configuration).toEqual(first.configuration)
    const path = `/atlas/threads/${s.thread}/submissions/${crypto.randomUUID()}`
    const answer = { ...s.body, expected_turn_id: s.turn, selection }
    expect((await f.post(path, { ...answer, selection: await configure(f, 0, []) })).status()).toBe(
      409,
    )
    expect((await f.post(path, answer)).ok()).toBe(true)
    expect((await f.completed(path)).configuration).toEqual(first.configuration)
    expect((await f.post(s.path, body)).ok()).toBe(true)
    expect(await f.runs(s.thread)).toHaveLength(2)
    const calls = await f.counts()
    expect(calls.search).toBe(1)
    expect(calls.writer).toBe(1)
    expect(calls.clarify).toBe(2)
    expect(
      Object.keys(calls)
        .filter((key) => key.startsWith('config:'))
        .every((key) => key.includes('/v1/')),
    ).toBe(true)
  } finally {
    await f.finish()
  }
})

for (const point of ['before-create', 'writer']) {
  test(`configuration native: ${point} interruption keeps original configuration across restart and retry`, async ({
    request,
  }, info) => {
    const f = await fixture(request, info, true)
    try {
      const s = await f.newSubmission()
      const body = { ...s.body, selection: await configure(f, 0, ['academic-research']) }
      await f.pause(point)
      const pending = f.post(s.path, body).catch(() => undefined)
      await f.entered(point)
      await f.stop()
      await pending
      await f.release(point)
      await f.changeDefaults()
      await f.start()
      const interrupted = (await (await f.get(s.path)).json()) as SubmissionReceipt
      expect(interrupted.configuration?.selection).toEqual(body.selection)
      if (point === 'writer') {
        expect(interrupted.recovery.allowed).toBe(true)
        const path = `${s.path}/recoveries/${crypto.randomUUID()}`
        const recovery = {
          research_id: s.body.research_id,
          parent_run_id: interrupted.run_id,
          checkpoint_id: interrupted.recovery.checkpoint_id,
        }
        expect((await f.post(path, recovery)).ok()).toBe(true)
      } else expect((await f.post(s.path, body)).ok()).toBe(true)
      const completed = await f.completed(s.path)
      expect(completed.configuration).toEqual(interrupted.configuration)
      const calls = await f.counts()
      expect(calls.search).toBe(1)
      expect(calls.compression).toBe(1)
      expect(calls.writer).toBe(point === 'writer' ? 2 : 1)
      expect(await f.runs(s.thread)).toHaveLength(point === 'writer' ? 2 : 1)
      expect(
        Object.keys(calls)
          .filter((key) => key.startsWith('config:'))
          .every((key) => key.includes('/v1/')),
      ).toBe(true)
      expect((await f.post(s.path, body)).ok()).toBe(true)
      expect(await f.counts()).toEqual(calls)
    } finally {
      await f.finish()
    }
  })
}
async function send(page: Page) {
  await page.goto('/')
  await page
    .getByRole('textbox', { name: '研究问题或补充要求' })
    .fill('比较 Python 3.13 free-threaded 与默认构建。')
  await expect(page.getByRole('button', { name: '发送消息' })).toBeEnabled({ timeout: 20000 })
  await page.getByRole('button', { name: '发送消息' }).click()
}

test('1B native: lost response, completed duplicates and competing tabs create no extra runs or tool calls', async ({
  page,
}, info) => {
  const f = await fixture(page.request, info)
  try {
    expect((await (await page.request.get('/api/atlas-fixture/identity')).json()).fixture_id).toBe(
      f.id,
    )
    await page.route(/\/api\/atlas\/threads\/[^/]+\/submissions\/[^/]+$/, async (route) => {
      if (route.request().method() !== 'POST') return route.continue()
      await route.fetch()
      await route.abort()
    })
    await send(page)
    await expect(page.getByTestId('live-status').last()).toHaveAttribute(
      'data-status',
      'succeeded',
      { timeout: 30000 },
    )
    const live = await cache(page)
    const research = live.researches.at(-1)!,
      turn = research.turns.at(-1)!
    const path = `/atlas/threads/${live.threadId}/submissions/${turn.id}`
    const body = {
      research_id: research.id,
      text: turn.text,
      expected_turn_id: turn.expectedTurnId,
      ...(turn.selection ? { selection: turn.selection } : {}),
    }
    const before = await f.counts()
    // Completed acknowledgement is durable without a background-flush delay.
    await f.stop()
    await f.start()
    const restored = (await (await f.get(path)).json()) as SubmissionReceipt
    expect(restored.status).toBe('completed')
    expect(restored.checkpoint_id).toBeTruthy()
    const duplicates = await Promise.all([f.post(path, body), f.post(path, body)])
    for (const duplicate of duplicates) expect((await duplicate.json()).run_id).toBe(turn.runId)
    expect((await f.post(path, { ...body, text: '改变过的内容' })).status()).toBe(409)
    expect(await f.runs(live.threadId)).toHaveLength(1)
    expect(await f.counts()).toEqual(before)
    expect(before.search).toBe(1)
    expect(before.writer).toBe(1)
    await page.reload()
    await expect(page.getByTestId('live-report')).toContainText('API 测试替身')
    const paths = [crypto.randomUUID(), crypto.randomUUID()].map(
      (id) => `/atlas/threads/${live.threadId}/submissions/${id}`,
    )
    const submissions = paths.map((path) =>
      f.post(path, { ...body, research_id: crypto.randomUUID(), expected_turn_id: turn.id }),
    )
    const responses = await Promise.all(submissions)
    expect(responses.map((response) => response.status()).sort()).toEqual([200, 409])
    const accepted = responses.findIndex((response) => response.ok())
    await f.completed(paths[accepted])
    // Even once the winner has finished, the stale predecessor remains a conflict.
    expect(
      (
        await f.post(`/atlas/threads/${live.threadId}/submissions/${crypto.randomUUID()}`, {
          ...body,
          research_id: crypto.randomUUID(),
          expected_turn_id: turn.id,
        })
      ).status(),
    ).toBe(409)
    expect(await f.runs(live.threadId)).toHaveLength(2)
    expect((await f.counts()).search).toBe(2)
    expect((await f.counts()).writer).toBe(2)
    const oldReceipt = (await (await f.get(path)).json()) as SubmissionReceipt
    expect(oldReceipt.status).toBe('completed')
    const oldState = await (
      await f.get(`/threads/${live.threadId}/state/${oldReceipt.checkpoint_id}`)
    ).json()
    expect(oldState.values.active_turn_id).toBe(turn.id)
    expect((await (await f.post(path, body)).json()).run_id).toBe(turn.runId)
    expect(await f.runs(live.threadId)).toHaveLength(2)
  } finally {
    await f.finish()
  }
})

for (const point of ['before-create', 'after-create']) {
  test(`1B native: process exit ${point} retains the submission key before any execution`, async ({
    request,
  }, info) => {
    const f = await fixture(request, info)
    try {
      const s = await f.newSubmission()
      await f.pause(point)
      const pending = f.post(s.path, s.body).catch(() => undefined)
      await f.entered(point)
      await f.stop()
      await pending
      await f.release(point)
      await f.start()
      const receipt = (await (await f.get(s.path)).json()) as SubmissionReceipt
      expect(receipt.status).toBe('retryable')
      expect(receipt.retry_allowed).toBe(true)
      expect((await f.counts()).search ?? 0).toBe(0)
      expect((await f.counts()).clarify ?? 0).toBe(0)
      const accepted = await f.post(s.path, s.body)
      expect(accepted.ok()).toBe(true)
      expect((await accepted.json()).run_id).toBe(receipt.run_id)
      await f.completed(s.path)
      expect((await (await f.post(s.path, s.body)).json()).run_id).toBe(receipt.run_id)
      expect((await f.runs(s.thread)).map((run) => run.run_id)).toEqual([receipt.run_id])
      expect((await f.counts()).search).toBe(1)
      expect((await f.counts()).writer).toBe(1)
    } finally {
      await f.finish()
    }
  })
}

for (const point of ['clarify', 'brief', 'writer']) {
  test(`1B native: recover ${point} from its verified checkpoint with measured call counts`, async ({
    page,
  }, info) => {
    const f = await fixture(page.request, info)
    try {
      await f.pause(point)
      let s: {
        thread: string
        turn: string
        path: string
        body: {
          research_id: string
          text: string
          expected_turn_id: null
          selection?: RunSelection
        }
      }
      if (point === 'writer') {
        expect(
          (await (await page.request.get('/api/atlas-fixture/identity')).json()).fixture_id,
        ).toBe(f.id)
        await send(page)
        await expect
          .poll(async () => (await cache(page)).researches.at(-1)?.turns.at(-1)?.runId)
          .toBeTruthy()
        const live = await cache(page),
          research = live.researches.at(-1)!,
          turn = research.turns.at(-1)!
        s = {
          thread: live.threadId,
          turn: turn.id,
          path: `/atlas/threads/${live.threadId}/submissions/${turn.id}`,
          body: {
            research_id: research.id,
            text: turn.text,
            expected_turn_id: null,
            ...(turn.selection ? { selection: turn.selection } : {}),
          },
        }
      } else {
        s = await f.newSubmission()
        expect((await f.post(s.path, s.body)).ok()).toBe(true)
      }
      await f.entered(point)
      const before = await f.counts()
      // No ten-second persistence grace period: the node entry is the barrier.
      await f.stop()
      await f.start()
      const receipt = (await (await f.get(s.path)).json()) as SubmissionReceipt
      expect(receipt.status).toBe('interrupted')
      expect(receipt.recovery.allowed).toBe(true)
      expect(await f.runs(s.thread)).toHaveLength(1)
      expect(await f.counts()).toEqual(before)
      await f.release(point)
      let recoveryPath = `${s.path}/recoveries/${crypto.randomUUID()}`
      let recoveryBody = {
        research_id: s.body.research_id,
        parent_run_id: receipt.run_id,
        checkpoint_id: receipt.recovery.checkpoint_id,
      }
      if (point === 'writer') {
        await page.reload()
        await expect(page.getByTestId('execution-recovery-note')).toContainText(
          '已完成的检索不会重跑',
        )
        await expect(page.getByText('已保留的研究笔记', { exact: true })).toBeVisible()
        for (const [width, theme] of [
          [1024, 'light'],
          [390, 'dark'],
          [320, 'light'],
        ] as const) {
          await page.setViewportSize({ width, height: 962 })
          await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' })
          expect(
            await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
          ).toBe(true)
          await page.screenshot({
            path: info.outputPath(`execution-recovery-${theme}-${width}.png`),
            fullPage: true,
          })
        }
        await page.route(
          /\/api\/atlas\/threads\/[^/]+\/submissions\/[^/]+\/recoveries\/[^/]+$/,
          async (route) => {
            recoveryPath = new URL(route.request().url()).pathname.replace(/^\/api/, '')
            recoveryBody = route.request().postDataJSON()
            await route.fetch()
            await route.abort()
          },
        )
        await page.getByRole('button', { name: '继续生成报告', exact: true }).click()
        await expect(page.getByTestId('live-status').last()).toHaveAttribute(
          'data-status',
          'succeeded',
          { timeout: 30000 },
        )
        await expect(page.getByTestId('live-report')).toContainText('API 测试替身')
        await page.reload()
        await expect(page.getByTestId('live-report')).toContainText('API 测试替身')
        expect((await cache(page)).researches.at(-1)?.execution?.attempts).toHaveLength(2)
      } else expect((await f.post(recoveryPath, recoveryBody)).ok()).toBe(true)
      const final = await f.completed(s.path)
      expect(final.attempts).toHaveLength(2)
      expect(final.run_id).not.toBe(receipt.run_id)
      expect((await (await f.post(recoveryPath, recoveryBody)).json()).run_id).toBe(final.run_id)
      expect((await (await f.post(s.path, s.body)).json()).run_id).toBe(final.run_id)
      expect(
        (await f.post(`${s.path}/recoveries/${crypto.randomUUID()}`, recoveryBody)).status(),
      ).toBe(409)
      expect(await f.runs(s.thread)).toHaveLength(2)
      const calls = await f.counts()
      expect(calls.search).toBe(1)
      expect(calls.compression).toBe(1)
      expect(calls.clarify).toBe(point === 'clarify' ? 2 : 1)
      expect(calls.brief).toBe(point === 'brief' ? 2 : 1)
      expect(calls.writer).toBe(point === 'writer' ? 2 : 1)
      await info.attach('call-counts', {
        contentType: 'application/json',
        body: JSON.stringify(
          { before, after: calls, originalRun: receipt.run_id, recoveryRun: final.run_id },
          null,
          2,
        ),
      })
    } finally {
      await f.finish()
    }
  })
}

test('1B native: an interrupted research tool and a missing server thread cannot be restarted by retries', async ({
  request,
}, info) => {
  const f = await fixture(request, info)
  try {
    const s = await f.newSubmission()
    await f.pause('search')
    expect((await f.post(s.path, s.body)).ok()).toBe(true)
    await f.entered('search')
    await f.stop()
    await f.start()
    const receipt = (await (await f.get(s.path)).json()) as SubmissionReceipt
    expect(receipt.status).toBe('interrupted')
    expect(receipt.recovery).toMatchObject({
      allowed: true,
      reason: 'continue_without_unknown_tasks',
    })
    expect(receipt.tasks?.map((t) => t.status)).toEqual(['receipt_unknown'])
    const before = await f.counts()
    expect(
      (
        await f.post(`${s.path}/recoveries/${crypto.randomUUID()}`, {
          research_id: s.body.research_id,
          parent_run_id: receipt.run_id,
          checkpoint_id: crypto.randomUUID(),
        })
      ).status(),
    ).toBe(409)
    expect((await (await f.post(s.path, s.body)).json()).status).toBe('interrupted')
    expect(await f.runs(s.thread)).toHaveLength(1)
    expect((await f.counts()).search).toBe(1)
    expect((await f.counts()).writer ?? 0).toBe(0)
    expect((await f.remove(`/threads/${s.thread}`)).ok()).toBe(true)
    const missing = await (await f.get(s.path)).json()
    expect(missing.status).toBe('blocked')
    expect(missing.reason).toBe('thread_missing')
    expect((await f.post(s.path, s.body)).status()).toBe(200)
    expect((await f.get(`/threads/${s.thread}`)).status()).toBe(404)
    expect(await f.counts()).toEqual(before)
  } finally {
    await f.finish()
  }
})

test('1B native: recovery acceptance survives a second process exit with the same attempt ID', async ({
  request,
}, info) => {
  const f = await fixture(request, info)
  try {
    const s = await f.newSubmission()
    await f.pause('writer')
    expect((await f.post(s.path, s.body)).ok()).toBe(true)
    await f.entered('writer')
    await f.stop()
    await f.start()
    const receipt = (await (await f.get(s.path)).json()) as SubmissionReceipt
    expect(receipt.recovery.allowed).toBe(true)
    const path = `${s.path}/recoveries/${crypto.randomUUID()}`
    const body = {
      research_id: s.body.research_id,
      parent_run_id: receipt.run_id,
      checkpoint_id: receipt.recovery.checkpoint_id,
    }
    await f.pause('after-create')
    const pending = f.post(path, body).catch(() => undefined)
    await f.entered('after-create')
    await f.stop()
    await pending
    await f.release('after-create')
    await f.release('writer')
    await f.start()
    const reserved = (await (await f.get(s.path)).json()) as SubmissionReceipt
    expect(reserved.status).toBe('retryable')
    expect((await (await f.post(path, body)).json()).run_id).toBe(reserved.run_id)
    await f.completed(s.path)
    expect((await f.runs(s.thread)).map((run) => run.run_id).sort()).toEqual(
      [receipt.run_id, reserved.run_id].sort(),
    )
    expect((await f.counts()).search).toBe(1)
    expect((await f.counts()).writer).toBe(2)
  } finally {
    await f.finish()
  }
})
