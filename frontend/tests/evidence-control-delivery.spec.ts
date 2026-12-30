import { expect, test, type Locator, type Page } from '@playwright/test'
import { createHash, randomUUID } from 'node:crypto'
import type { GraphValues, ReportEvent, SubmissionReceipt } from '../src/data/liveSchema'
import { fakeLangGraph } from './langgraph-fixture'
import { gapCoverage, gapPrivateText, gapUrls, type GapExample } from './research-gap-fixture'
import { existsSync, mkdirSync, readdirSync } from 'node:fs'
import { join, resolve } from 'node:path'

// All identities, manuscripts and sources are synthetic. Only the local Vite
// server is contacted; the existing LangGraph HTTP substitute owns every API.
function gapEvidenceFile(name: string) {
  const root = resolve('..', 'openspec', 'changes')
  const change = 'explain-research-gaps-and-preserve-citations'
  const pending = join(root, change)
  const directory = existsSync(pending)
    ? pending
    : join(
        root,
        'archive',
        readdirSync(join(root, 'archive'))
          .filter((entry) => entry.endsWith(`-${change}`))
          .sort()
          .at(-1)!,
      )
  const evidence = join(directory, 'evidence')
  mkdirSync(evidence, { recursive: true })
  return join(evidence, name)
}

async function gapUi(page: Page, example: GapExample) {
  const external: string[] = []
  page.on('request', (request) => {
    if (!['127.0.0.1', 'localhost'].includes(new URL(request.url()).hostname))
      external.push(request.url())
  })
  await page.route(
    (url) => !['127.0.0.1', 'localhost'].includes(url.hostname),
    (route) => route.abort(),
  )
  const fake = await fakeLangGraph(page)
  Object.assign(fake.config, { report_policy_version: 2 })
  await page.goto('/')
  await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('脱敏研究范围与材料阅读')
  await page.getByRole('button', { name: '发送消息' }).click()
  await expect.poll(() => fake.runs.length).toBe(1)
  const run = fake.runs[0]
  const researchId = String(run.metadata.atlas_research_id)
  const turnId = String(run.metadata.atlas_turn_id)
  const text =
    '# 合成完整报告\n\n已确认的工作区比较仍可使用。[1]\n\n## 来源\n\n[1] https://compare.example.invalid/capabilities'
  const sha256 = hash(text)
  const writer = randomUUID()
  const review = {
    version: 2,
    status: 'completed',
    report_sha256: sha256,
    writing_attempt_id: writer,
    review_attempt_id: randomUUID(),
    issues: [],
  }
  const coverage = gapCoverage(researchId, example)
  fake.change({
    research_status: 'partial',
    research_phase: 'complete',
    notes: ['四项已完成的合成材料'],
    sources: [{ title: '合成能力表', url: gapUrls.table }],
    research_errors: [],
    report_versions: [
      {
        research_id: researchId,
        run_id: run.run_id,
        turn_id: turnId,
        attempt_id: run.run_id,
        version_id: sha256,
        report_sha256: sha256,
        parent_report_sha256: null,
        writing_attempt_id: writer,
        complete: true,
        text,
        report_policy_version: 2,
        report_review_summary: review,
      },
    ],
    research_coverage: coverage,
  } as GraphValues)
  await page.getByRole('button', { name: '刷新状态', exact: true }).click()
  const card = page.getByTestId('live-report')
  await expect(card).toContainText('报告已生成')
  return { fake, card, coverage, text, external }
}
const hash = (text: string) => createHash('sha256').update(text).digest('hex')
const pendingIds = [6, 7, 13, 14, 21, 23, 27, 35, 36, 37, 39]
const omissionIds = [7, 14, 21]
const selectedIds = [6, 23, 39]
const deferredIds = pendingIds.filter((id) => !selectedIds.includes(id))
const privateText = 'PRIVATE_EVIDENCE_CONTROL_PROMPT_DO_NOT_PERSIST'
type AdviceAction = 'revise_report' | 'supplement' | 'review_report' | 'none'
type RecoveryReason = 'revise_report' | 'retry_report_review' | 'add_report_evidence' | 'none'
type RawReview = Record<string, unknown>
type RawVersion = {
  version_id: string
  report_sha256: string
  parent_report_sha256: string | null
  research_id: string
  run_id: string
  turn_id: string
  attempt_id: string
  writing_attempt_id: string
  complete: true
  text: string
  review: RawReview
  revision_progress?: Record<string, unknown>
}
type Coverage = {
  version: number
  details_version: number
  complete: boolean
  source_count: number
  directions: {
    id: string
    text: string
    status: string
    confirmed: boolean
    source_urls: string[]
    gaps: string[]
    conflicts: string[]
    object_ids: string[]
    dimensions: string[]
    private_quote?: string
  }[]
  required_pages_missing: string[]
}
type Options = {
  review?: 'rejected' | 'passed' | 'unavailable'
  coverage?: 'pending' | 'limited' | 'confirmed' | 'legacy'
  coverageChannel?: 'graph' | 'receipt'
  recovery?: RecoveryReason
  advice?:
    | 'valid'
    | 'legacy'
    | 'unknown_version'
    | 'wrong_report'
    | 'invalid_id'
    | 'overlap'
    | 'invalid_action'
  incomplete?: 'missing_finish' | 'wrong_digest'
  malformedLatestReview?: boolean
}

function manuscript(title = '离线范围与核验报告', changed = false) {
  const lines = Array.from(
    { length: 42 },
    (_, index) =>
      `第 ${index + 1} 项：方案${index % 2 ? '乙' : '甲'}在所指版本下保留使用条件与比较边界 🧪${changed && selectedIds.includes(index + 1) ? '，此处已按同版来源收窄' : ''} [1]。`,
  )
  const text = `# ${title}\n\n${lines.join('\n\n')}\n\n## 来源\n\n[1] 合成版本文档 https://example.org/evidence?edition=3`
  const locations = lines.map((line) => {
    const start = text.indexOf(line)
    return {
      start: [...text.slice(0, start)].length,
      end: [...text.slice(0, start + line.length)].length,
      sha256: hash(line),
      kind: 'paragraph',
    }
  })
  return { text, lines, locations }
}

function revisionAdvice(reportSha256: string, action: AdviceAction = 'revise_report') {
  return {
    version: 1,
    report_sha256: reportSha256,
    action,
    selected_claim_ids: selectedIds,
    deferred_claim_ids: deferredIds,
    deferred_reasons: deferredIds.map((claim_id) => ({
      claim_id,
      code: claim_id === 37 ? 'ambiguous_location' : 'needs_evidence',
    })),
    internal_prompt: privateText,
  }
}

async function downloadMarkdown(card: Locator) {
  const page = card.page()
  const pending = page.waitForEvent('download')
  await card.getByRole('button', { name: '下载 Markdown', exact: true }).click()
  const download = await pending
  const stream = await download.createReadStream()
  let text = ''
  for await (const chunk of stream!) text += chunk.toString()
  return text
}

async function cachedResearch(page: Page): Promise<Record<string, unknown>> {
  return page.evaluate(async () => {
    const module = await import(`${location.origin}/src/data/workspaceStorage.ts`)
    const workspace = module.readWorkspace()
    const thread = workspace.threads.find(
      (item: { id: string }) => item.id === workspace.activeThreadId,
    )
    return thread.live.researches.at(-1)
  })
}

async function reportBackend(page: Page, options: Options = {}) {
  const fake = await fakeLangGraph(page)
  Object.assign(fake.config, {
    submission_recovery_version: 1,
    report_events_version: 1,
    report_event_replay_version: 1,
  })
  const calls: { method: string; path: string; body?: Record<string, unknown> }[] = []
  const externalRequests: string[] = []
  page.on('request', (request) => {
    const url = new URL(request.url())
    if (url.hostname !== '127.0.0.1' && url.hostname !== 'localhost') {
      externalRequests.push(request.url())
      return
    }
    if (!url.pathname.startsWith('/api/')) return
    calls.push({
      method: request.method(),
      path: url.pathname,
      ...(request.method() === 'POST' ? { body: request.postDataJSON() } : {}),
    })
  })
  await page.route(
    (url) => url.hostname !== '127.0.0.1' && url.hostname !== 'localhost',
    (route) => route.abort(),
  )
  const control = {
    recovery: options.recovery ?? 'revise_report',
    interrupted: false,
    unknownRequest: false,
    loseRecovery: false,
    saveRevision: false,
    rejectRecovery: false,
  }
  let entry:
    | {
        thread: string
        turn: string
        research: string
        attempts: SubmissionReceipt['attempts']
        eventRunId: string
        snapshot?: GraphValues
      }
    | undefined
  let coverage: Coverage | undefined
  let versions: RawVersion[] = []
  let selection: NonNullable<SubmissionReceipt['report_selection']> | undefined
  const acceptedActions: string[] = []
  const savedWriters = new Set<string>()
  const checkpoint = randomUUID()
  const postCalls = () => calls.filter((call) => call.method === 'POST')
  const recoveryCalls = () => postCalls().filter((call) => call.path.includes('/recoveries/'))

  function receipt() {
    const current = entry!
    const last = current.attempts.at(-1)!
    const run = fake.runs.find((item) => item.run_id === last.run_id)!
    if (run.status === 'success' && !current.snapshot)
      current.snapshot = structuredClone(fake.states.get(current.thread))
    const isResume = control.interrupted && last.kind !== 'submit'
    const allowed = !control.unknownRequest && (isResume || control.recovery !== 'none')
    return {
      version: 1,
      configuration: fake.config,
      thread_id: current.thread,
      research_id: current.research,
      turn_id: current.turn,
      attempt_id: last.attempt_id,
      run_id: run.run_id,
      event_run_id: current.eventRunId,
      checkpoint_id: checkpoint,
      status: control.unknownRequest
        ? 'blocked'
        : control.interrupted
          ? 'interrupted'
          : run.status === 'success'
            ? 'completed'
            : 'accepted',
      reason: control.unknownRequest
        ? 'request_result_unknown'
        : isResume
          ? 'model_call_may_repeat'
          : 'accepted',
      retry_allowed: false,
      attempts: current.attempts,
      recovery: allowed
        ? {
            allowed: true,
            reason: isResume ? 'model_call_may_repeat' : control.recovery,
            node: 'final_report_generation',
            checkpoint_id: checkpoint,
            ...(!isResume && selection?.action_report_sha256
              ? { report_sha256: selection.action_report_sha256 }
              : {}),
          }
        : { allowed: false, reason: 'unavailable' },
      run,
      report_versions: versions,
      ...(selection ? { report_selection: selection } : {}),
      ...(coverage && options.coverageChannel === 'receipt' ? { research_coverage: coverage } : {}),
    }
  }

  await page.route(/\/api\/threads\/[^/]+\/state\/[^/]+$/, async (route) => {
    await route.fulfill({
      json: { values: entry?.snapshot ?? fake.states.get(entry!.thread), next: [] },
    })
  })
  await page.route(
    /\/api\/atlas\/threads\/([^/]+)\/submissions\/([^/]+)(?:\/recoveries\/([^/]+))?$/,
    async (route) => {
      const [, thread, turn, recoveryId] = new URL(route.request().url()).pathname.match(
        /threads\/([^/]+)\/submissions\/([^/]+)(?:\/recoveries\/([^/]+))?$/,
      )!
      const reply = (json: unknown, status = 200) => route.fulfill({ json, status })
      if (route.request().method() === 'GET')
        return entry ? reply(receipt()) : reply({ reason: 'submission_unknown' }, 404)
      const body = route.request().postDataJSON() as Record<string, unknown>
      if (!recoveryId) {
        if (!entry) {
          const runId = randomUUID()
          entry = {
            thread,
            turn,
            research: String(body.research_id),
            attempts: [{ attempt_id: turn, run_id: runId, kind: 'submit' }],
            eventRunId: runId,
          }
          fake.runs.push({
            run_id: runId,
            thread_id: thread,
            status: 'running',
            metadata: { atlas_research_id: entry.research, atlas_turn_id: turn },
          })
          fake.states.set(thread, {
            active_research_id: entry.research,
            active_turn_id: turn,
            research_status: 'running',
            research_phase: 'clarify',
            effective_config: fake.config,
            notes: [],
            sources: [],
            research_errors: [],
            final_report: '',
            messages: [{ id: turn, type: 'human', content: String(body.text) }],
          })
        }
        return reply(receipt())
      }
      if (!entry) return reply({ reason: 'submission_unknown' }, 404)
      if (control.rejectRecovery) return reply({ reason: 'recovery_report_changed' }, 409)
      if (!entry.attempts.some((attempt) => attempt.attempt_id === recoveryId)) {
        const resume = control.interrupted
        if (!resume && control.recovery === 'none') return reply({ reason: 'unavailable' }, 409)
        const action = resume ? 'resume' : control.recovery
        const runId = randomUUID()
        entry.attempts.push({
          attempt_id: recoveryId,
          run_id: runId,
          kind: resume ? 'resume' : 'review',
        })
        acceptedActions.push(action)
        fake.runs.push({
          run_id: runId,
          thread_id: thread,
          status: 'running',
          metadata: {
            atlas_research_id: entry.research,
            atlas_turn_id: turn,
            atlas_report_action: action,
          },
        })
        entry.snapshot = undefined
        control.interrupted = false
        control.recovery = 'none'
        if (control.saveRevision && !resume) {
          const version = makeVersion('rejected', true, runId, recoveryId)
          version.parent_report_sha256 = versions.at(-1)!.report_sha256
          version.revision_progress = {
            version: 1,
            comparable: true,
            modified_ids: selectedIds,
            reused_ids: [],
            pending_ids: pendingIds,
            deferred_ids: deferredIds,
            resolved_issue_ids: [],
            new_issue_ids: [],
            unmatched_issue_ids: [],
            blocking_before: 11,
            blocking_after: null,
          }
          version.review = {
            ...version.review,
            status: 'unavailable',
            error_type: 'ReportReviewRequestError',
            diagnostics: { reason: 'connection' },
          }
          versions.push(version)
          savedWriters.add(version.writing_attempt_id)
          selection = {
            ...selection!,
            latest_report_sha256: version.report_sha256,
            action_report_sha256: null,
          }
          fake.change(
            {
              report_versions: versions,
              report_selection: selection,
              report_reviews: [version.review],
            } as GraphValues,
            'error',
          )
          control.interrupted = true
        }
      }
      if (control.loseRecovery) return route.abort()
      return reply(receipt())
    },
  )

  await page.goto('/')
  await page
    .getByRole('textbox', { name: '研究问题或补充要求' })
    .fill('比较方案甲与方案乙的形态和适用条件')
  await page.getByRole('button', { name: '发送消息', exact: true }).click()
  await expect.poll(() => fake.runs.length).toBe(1)
  const run = fake.runs[0]
  const current = entry!
  const source = { title: '合成版本文档', url: 'https://example.org/evidence?edition=3' }
  const original = manuscript()
  const originalHash = hash(original.text)

  function makeVersion(
    state = options.review ?? 'rejected',
    changed = false,
    runId = run.run_id,
    attemptId = current.turn,
  ): RawVersion {
    const report = changed ? manuscript('已保存的离线修订稿', true) : original
    const reportHash = hash(report.text)
    const writer = randomUUID()
    const identity = {
      research_id: current.research,
      run_id: runId,
      turn_id: current.turn,
      attempt_id: attemptId,
      writing_attempt_id: writer,
      report_sha256: reportHash,
    }
    const proof = (id: number) => ({
      claim_id: id,
      claim_sha256: hash(report.lines[id - 1]),
      evidence: [
        {
          url: source.url,
          body_sha256: hash('same-version body'),
          quote_sha256: hash('same-version quote'),
          start: 1,
          end: 32,
        },
      ],
    })
    const summary = {
      version: 1,
      eligible_ids: report.lines.map((_, index) => index + 1),
      verified_ids: report.lines.flatMap((_, index) =>
        state === 'passed' || !pendingIds.includes(index + 1) ? [index + 1] : [],
      ),
      pending_ids: state === 'passed' ? [] : pendingIds,
      findings:
        state === 'passed'
          ? []
          : pendingIds.map((claim_id) => ({
              claim_id,
              message: omissionIds.includes(claim_id)
                ? '整稿核验仍阻断此处的重要条件遗漏。'
                : '此处仍须核对同版依据。',
            })),
    }
    const review: RawReview =
      state === 'unavailable'
        ? {
            ...identity,
            status: 'unavailable',
            error_type: 'ReportReviewBudgetError',
            diagnostics: { budget_kind: 'review_seconds', limit: 480 },
          }
        : {
            ...identity,
            status: 'completed',
            passed: state === 'passed',
            claim_parser_version: 2,
            claim_context_version: 1,
            claim_locations: report.locations,
            verification_summary: summary,
            ...(state === 'passed'
              ? { source_support: report.lines.map((_, index) => proof(index + 1)) }
              : {
                  issues: summary.findings.map((finding) => finding.message),
                  issue_claim_ids: pendingIds,
                  // 34 independent proofs exist. Whole-report findings keep three
                  // of those positions blocked, so the reliable summary is 31/42.
                  verified_claim_support: report.lines.flatMap((_, index) =>
                    !pendingIds.includes(index + 1) || omissionIds.includes(index + 1)
                      ? [proof(index + 1)]
                      : [],
                  ),
                }),
          }
    if (state === 'rejected' && options.advice !== 'legacy') {
      const advice = revisionAdvice(reportHash)
      switch (options.advice) {
        case 'unknown_version':
          advice.version = 2
          break
        case 'wrong_report':
          advice.report_sha256 = hash('another manuscript')
          break
        case 'invalid_id':
          advice.selected_claim_ids = [0, 161]
          break
        case 'overlap':
          advice.deferred_claim_ids = [...advice.deferred_claim_ids, 6]
          break
        case 'invalid_action':
          Object.assign(advice, { action: privateText })
          break
      }
      review.revision_advice = advice
    }
    return {
      ...identity,
      version_id: reportHash,
      parent_report_sha256: null,
      complete: true,
      text: report.text,
      review,
    }
  }

  const version = makeVersion()
  versions = options.incomplete ? [] : [version]
  selection = options.incomplete
    ? undefined
    : {
        version: 1,
        preferred_report_sha256: originalHash,
        latest_report_sha256: originalHash,
        action_report_sha256: control.recovery === 'none' ? null : originalHash,
        reason: 'first_complete_report',
        stop_reason: options.review === 'passed' ? null : 'needs_evidence',
      }
  if (options.coverage !== 'legacy') {
    const confirmed = options.coverage === 'confirmed'
    coverage = {
      version: 1,
      details_version: 1,
      complete: confirmed,
      source_count: 67,
      directions: [
        {
          id: 'comparison-boundary',
          text: '定位、形态与适用边界',
          status: confirmed ? 'confirmed' : options.coverage === 'limited' ? 'limited' : 'pending',
          confirmed,
          source_urls: Array.from(
            { length: 5 },
            (_, index) => `https://example.org/evidence-${index + 1}?edition=3`,
          ),
          gaps: options.coverage === 'limited' ? ['方案乙的版本适用条件尚缺可读正文。'] : [],
          conflicts: [],
          object_ids: ['object-a', 'object-b'],
          dimensions: ['定位', '运行形态', '适用边界'],
          private_quote: privateText,
        },
      ],
      required_pages_missing: [],
    }
  }
  let reviews = [version.review]
  if (options.malformedLatestReview) {
    const prior = makeVersion('passed')
    prior.writing_attempt_id = version.writing_attempt_id
    prior.review.writing_attempt_id = version.writing_attempt_id
    const invalid = {
      ...version.review,
      passed: 'untrusted',
      status: 'completed',
      provider_payload: privateText,
    }
    version.review = invalid
    reviews = [prior.review, invalid]
  }
  const errors =
    options.coverage === 'confirmed'
      ? []
      : [
          {
            code: 'iteration_limit',
            node: 'supervisor_subgraph',
            message: '主管额度已用尽，已取得材料保留；方向判断尚未完成。',
          },
          {
            code: 'coverage_gap',
            node: 'supervisor_subgraph',
            message: '部分方向仍待判断或存在具体研究缺口。',
          },
          ...(options.review === 'passed'
            ? []
            : [
                {
                  code: 'report_failed',
                  node: 'final_report_generation',
                  message: '本稿核验未通过。',
                },
              ]),
        ]
  const values = {
    research_status:
      options.review === 'passed' && options.coverage === 'confirmed' ? 'succeeded' : 'partial',
    research_phase: 'complete',
    notes: ['已保存的七任务合成研究笔记，末轮材料仍可读。'],
    sources: [source],
    research_errors: errors,
    report_versions: versions,
    ...(selection ? { report_selection: selection } : {}),
    report_reviews: reviews,
    ...(coverage && options.coverageChannel !== 'receipt' ? { research_coverage: coverage } : {}),
    ...(options.review === 'passed'
      ? {
          final_report: original.text,
          report_research_id: current.research,
          report_run_id: run.run_id,
          report_turn_id: current.turn,
          report_attempt_id: current.turn,
          report_writing_attempt_id: version.writing_attempt_id,
        }
      : {}),
    internal_evidence_ledger: { prompt: privateText },
  }
  // The HTTP substitute deliberately delivers malformed public payloads too.
  fake.change(values as unknown as GraphValues, 'success')

  const points = [...original.text]
  const events: ReportEvent[] = []
  let bytes = 0
  const event = (kind: ReportEvent['kind'], text?: string): ReportEvent => ({
    version: 1,
    id: randomUUID(),
    thread_id: current.thread,
    run_id: run.run_id,
    research_id: current.research,
    turn_id: current.turn,
    attempt_id: current.turn,
    writing_attempt_id: version.writing_attempt_id,
    sequence: events.length + 1,
    at: '2026-12-29T10:00:00Z',
    kind,
    offset: bytes,
    ...(text ? { text } : {}),
    ...(kind === 'finished'
      ? { sha256: options.incomplete === 'wrong_digest' ? hash('wrong manuscript') : originalHash }
      : {}),
  })
  events.push(event('started'))
  for (let index = 0; index < 22; index++) {
    const text = points
      .slice(
        Math.floor((index * points.length) / 22),
        Math.floor(((index + 1) * points.length) / 22),
      )
      .join('')
    events.push(event('delta', text))
    bytes += Buffer.byteLength(text)
  }
  if (options.incomplete !== 'missing_finish') events.push(event('finished'))
  await page.route(
    /\/api\/atlas\/threads\/[^/]+\/runs\/([^/]+)\/report-events\?/,
    async (route) => {
      const url = new URL(route.request().url())
      const requestedRun = url.pathname.match(/runs\/([^/]+)\/report-events$/)![1]
      const currentEvents = requestedRun === run.run_id ? events : []
      const after = Number(url.searchParams.get('after'))
      await route.fulfill({
        json: {
          version: 1,
          thread_id: current.thread,
          run_id: requestedRun,
          research_id: current.research,
          turn_id: current.turn,
          status: 'ready',
          journal_id: version.writing_attempt_id,
          events: currentEvents.filter((item) => item.sequence > after),
          next_sequence: currentEvents.length,
          last_sequence: currentEvents.length,
          has_more: false,
          sealed: true,
          gap: false,
          reset: false,
          unconfirmed_before_sequence: 0,
        },
      })
    },
  )
  const refresh = () => page.getByRole('button', { name: '刷新状态', exact: true }).click()
  await refresh()
  const card = page.getByTestId('live-report')
  if (!options.incomplete) {
    // The complete manuscript is readable in the lazy fallback before the
    // report card and its verification module finish loading.
    await expect(card).toHaveClass(/\bcw-report-card\b/, { timeout: 15000 })
    await expect(card).toContainText('报告已生成')
  }
  function update(extra: Record<string, unknown>) {
    current.snapshot = undefined
    fake.change(extra as GraphValues, 'success')
  }
  return {
    fake,
    card,
    control,
    calls,
    postCalls,
    recoveryCalls,
    acceptedActions,
    savedWriters,
    externalRequests,
    original,
    originalHash,
    version,
    events,
    coverage,
    refresh,
    update,
    get versions() {
      return versions
    },
    get selection() {
      return selection
    },
    setSelection(next: typeof selection) {
      selection = next
    },
  }
}

for (const width of [1440, 360]) {
  test.describe(`gap interaction ${width}px`, () => {
    test.use({ hasTouch: width === 360 })
    test(`gap UI: specific cause impact evidence and return focus on desktop and touch ${width}px`, async ({
      page,
      context,
    }) => {
      await page.setViewportSize({ width, height: 960 })
      await page.emulateMedia({
        reducedMotion: 'reduce',
        colorScheme: width === 360 ? 'dark' : 'light',
      })
      await context.grantPermissions(['clipboard-read', 'clipboard-write'])
      const f = await gapUi(page, 'scope_difference')
      const scope = f.card.getByTestId('research-coverage')
      await expect(scope.getByTestId('coverage-count')).toHaveText('研究范围受限 · 1 项')
      await expect(scope.getByTestId('coverage-first-reason')).toContainText('Orca的代理编排')
      await expect(scope.getByTestId('coverage-first-reason')).toContainText('接入代理')
      const open = scope.getByRole('button', { name: '查看原因', exact: true })
      await open.focus()
      if (width === 360) await open.tap()
      else await open.press('Enter')
      const reason = scope.getByTestId('coverage-reason')
      await expect(reason).toContainText('能查看记录，无法据此确定工作台本身能否创建和运行子代理')
      await expect(reason).toContainText('影响')
      await expect(reason).toContainText('原生子代理能力')
      await expect(reason).toContainText('建议核对')
      await expect(reason.getByRole('link', { name: '查看第三方能力表' })).toHaveAttribute(
        'href',
        gapUrls.table,
      )
      await expect(reason.getByRole('link', { name: '查看官方集成说明' })).toHaveAttribute(
        'href',
        gapUrls.guide,
      )
      await page.screenshot({
        path: gapEvidenceFile(`synthetic-gap-ui-${width}.png`),
        fullPage: true,
      })
      await reason.press('Escape')
      await expect(open).toBeFocused()
      const status = page.getByRole('button', { name: '查看研究范围原因' })
      await status.focus()
      await status.press('Enter')
      await expect(reason).toBeVisible()
      await reason.press('Escape')
      await expect(status).toBeFocused()
      await page.locator('[data-flow-node="report"]').click()
      const inspector = page.locator('#cw-inspector').getByTestId('research-coverage')
      await expect(inspector.getByTestId('coverage-first-reason')).toContainText('Orca的代理编排')
      await inspector.getByRole('button', { name: '查看原因', exact: true }).click()
      await expect(inspector.getByTestId('coverage-reason')).toContainText('建议核对')
      await page.getByRole('button', { name: '收起节点检查器' }).click()
      const exported = await downloadMarkdown(f.card)
      expect(exported).toContain('影响：')
      expect(exported).toContain('建议核对：')
      expect(exported).toContain(gapUrls.table)
      expect(exported.endsWith(f.text)).toBe(true)
      await f.card.getByRole('button', { name: '复制 Markdown' }).click()
      expect(
        (await page.evaluate(() => navigator.clipboard.readText())).replace(/\r\n/g, '\n'),
      ).toBe(exported)
      await page.reload()
      await expect(scope.getByTestId('coverage-first-reason')).toContainText('接入代理')
      expect(JSON.stringify(await cachedResearch(page))).not.toContain(gapPrivateText)
      expect(f.fake.runs).toHaveLength(1)
      expect(f.fake.submissions).toHaveLength(1)
      expect(f.external).toEqual([])
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),
      ).toBe(true)
    })
  })
}

for (const [example, expected, absent] of [
  ['conflicting_evidence', '同一版本的两份功能清单对原生子代理支持给出了相反说明', '接入代理'],
  ['without_subject', '现有资料讨论的适用范围不同', '子代理'],
  ['legacy', '旧记录未保存分歧涉及的具体子项和来源', '子代理'],
  ['pending', '已有材料已保留', '研究范围受限'],
] as const) {
  test(`gap UI: evidence determines ${example} wording without inventing missing detail`, async ({
    page,
  }) => {
    const f = await gapUi(page, example)
    const scope = f.card.getByTestId('research-coverage')
    await expect(scope.getByTestId('coverage-first-reason')).toContainText(expected)
    await scope.getByRole('button', { name: '查看原因', exact: true }).click()
    await expect(scope).not.toContainText(absent)
    if (example === 'pending') await expect(scope).toHaveAttribute('data-coverage-state', 'pending')
    if (example === 'legacy') await expect(scope.getByRole('link')).toHaveCount(0)
    expect(f.fake.runs).toHaveLength(1)
    expect(f.fake.submissions).toHaveLength(1)
  })
}

test('gap UI: non-software necessary conditions show two independent limits plus one pending item at 360px', async ({
  page,
}) => {
  await page.setViewportSize({ width: 360, height: 960 })
  const f = await gapUi(page, 'venue')
  const scope = f.card.getByTestId('research-coverage')
  await expect(scope.getByTestId('coverage-count')).toHaveText('研究范围受限 · 2 项')
  await expect(scope).toContainText('另有 1 项待判断')
  await scope.getByRole('button', { name: '查看全部原因' }).click()
  await expect(scope.getByTestId('coverage-reason')).toHaveCount(3)
  await expect(scope).toContainText('团体预约条件')
  await expect(scope).toContainText('同口径基准')
  await expect(scope).toContainText('无障碍入口')
  await expect(scope).not.toContainText('子代理')
  await page.screenshot({ path: gapEvidenceFile('synthetic-venue-ui-360.png'), fullPage: true })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(
    true,
  )
  expect(f.external).toEqual([])
})

for (const [width, channel] of [
  [1440, 'graph'],
  [320, 'receipt'],
] as const) {
  test(`L3: single complete 42-position report keeps 31 verified, 11 pending and independent coverage at ${width}px`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 960 })
    await page.emulateMedia({
      colorScheme: width === 320 ? 'dark' : 'light',
      reducedMotion: 'reduce',
    })
    const f = await reportBackend(page, { coverageChannel: channel })
    expect(f.events).toHaveLength(24)
    expect(f.events.at(-1)?.offset).toBe(Buffer.byteLength(f.original.text))
    expect((f.version.review.verified_claim_support as unknown[]).length).toBe(34)
    const baseline = hash(JSON.stringify(f.fake.states.get(f.fake.runs[0].thread_id)))
    await expect(f.card.getByTestId('report-verification')).toContainText(
      '已核验 31 项 · 待核实 11 项',
    )
    await expect(f.card.getByTestId('report-verification')).toHaveAttribute(
      'data-verification-state',
      'pending',
    )
    const scope = f.card.getByTestId('research-coverage')
    await expect(scope).toContainText('待判断')
    await expect(scope).toContainText('定位、形态与适用边界')
    await expect(scope).toContainText('67')
    await expect(scope).not.toContainText('零依据')
    await expect(page.getByTestId('live-status').last()).toContainText('报告已生成')
    await expect(page.getByTestId('live-status').last()).toContainText('研究范围受限')
    const reportNode = page.locator('[data-flow-node="report"]')
    await expect(reportNode).toHaveAttribute('data-status', 'partial')
    await expect(reportNode).toContainText('报告已生成')
    await expect(reportNode).toContainText('有待核实内容')
    await expect(reportNode).toContainText('研究范围受限')
    await expect(f.card.getByRole('combobox', { name: '阅读报告版本' })).toHaveCount(0)
    await expect(f.card.getByTestId('revision-progress')).toHaveCount(0)
    const exported = await downloadMarkdown(f.card)
    expect(exported).toContain('核验提示')
    expect(exported).toContain('研究范围受限')
    expect(exported).toContain(f.original.text)
    expect(exported).not.toContain(privateText)
    expect(exported).not.toContain(f.fake.runs[0].run_id)
    await f.refresh()
    await page.reload()
    await expect(scope).toContainText('67')
    await expect(f.card.getByTestId('report-verification')).toContainText(
      '已核验 31 项 · 待核实 11 项',
    )
    expect(f.recoveryCalls()).toHaveLength(0)
    expect(f.postCalls().filter((call) => /\/submissions\/[^/]+$/.test(call.path))).toHaveLength(1)
    expect(f.fake.runs).toHaveLength(1)
    expect(hash(JSON.stringify(f.fake.states.get(f.fake.runs[0].thread_id)))).toBe(baseline)
    expect(JSON.stringify(await cachedResearch(page))).not.toContain(privateText)
    expect(f.externalRequests).toEqual([])
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(
      true,
    )
  })
}

for (const incomplete of ['missing_finish', 'wrong_digest'] as const) {
  test(`L3: ${incomplete} retains a draft without manuscript export or automatic recovery`, async ({
    page,
  }) => {
    const f = await reportBackend(page, { incomplete, recovery: 'none' })
    await expect(page.getByTestId('live-report-draft')).toBeVisible()
    await expect(page.getByTestId('live-report')).toHaveCount(0)
    await expect(page.getByRole('button', { name: '下载 Markdown', exact: true })).toHaveCount(0)
    await f.refresh()
    await page.reload()
    await expect(page.getByTestId('live-report')).toHaveCount(0)
    expect(f.recoveryCalls()).toHaveLength(0)
    expect(f.fake.runs).toHaveLength(1)
  })
}

for (const state of ['passed_limited', 'unavailable_limited', 'passed_complete'] as const) {
  test(`L4: ${state} keeps delivery, current review and research restrictions independent`, async ({
    page,
  }) => {
    const passed = state !== 'unavailable_limited'
    const complete = state === 'passed_complete'
    const f = await reportBackend(page, {
      review: passed ? 'passed' : 'unavailable',
      coverage: complete ? 'confirmed' : 'limited',
      recovery: 'none',
    })
    const verification = f.card.getByTestId('report-verification')
    await expect(verification).toHaveAttribute(
      'data-verification-state',
      passed ? 'passed' : 'unavailable',
    )
    const scope = f.card.getByTestId('research-coverage')
    if (!complete) await scope.getByRole('button', { name: '查看全部原因' }).click()
    await expect(scope).toContainText(complete ? '已确认' : '旧记录未保存具体条件、影响和来源')
    if (!complete)
      await expect(page.getByTestId('live-status').last()).toContainText('研究范围受限')
    else await expect(page.getByTestId('live-status').last()).not.toContainText('研究范围受限')
    if (!passed) {
      await expect(verification).not.toContainText('已核验 42 项')
      await expect(verification).not.toContainText('待核实 0 项')
      await expect(f.card).toContainText('核验')
    }
    await f.refresh()
    await page.reload()
    await expect(verification).toHaveAttribute(
      'data-verification-state',
      passed ? 'passed' : 'unavailable',
    )
    expect(f.recoveryCalls()).toHaveLength(0)
    expect(f.fake.runs).toHaveLength(1)
  })
}

test('S1: mixed advice is a same-manuscript preview; only an explicit authorized click submits a revision', async ({
  page,
}) => {
  const f = await reportBackend(page)
  const advice = f.card.getByTestId('revision-advice')
  await expect(advice).toHaveAttribute('data-action', 'revise_report')
  await expect(advice).toHaveAttribute('data-report-sha256', f.originalHash)
  await expect(advice).toContainText('6、23、39')
  await expect(advice).toContainText(deferredIds.join('、'))
  await expect(advice).toContainText('证据')
  await expect(f.card.getByTestId('revision-progress')).toHaveCount(0)
  await expect(page.getByTestId('execution-recovery-note')).toContainText('计费')
  await downloadMarkdown(f.card)
  await f.refresh()
  await page.reload()
  await expect(advice).toHaveAttribute('data-report-sha256', f.originalHash)
  expect(f.recoveryCalls()).toHaveLength(0)
  await page.getByRole('button', { name: '修订报告', exact: true }).click()
  await expect.poll(() => f.recoveryCalls().length).toBe(1)
  expect(f.recoveryCalls()[0].body).toMatchObject({
    report_sha256: f.originalHash,
    parent_run_id: f.fake.runs[0].run_id,
  })
  expect(f.acceptedActions).toEqual(['revise_report'])
  expect(f.fake.runs).toHaveLength(2)
  expect(f.externalRequests).toEqual([])
})

for (const change of ['parent', 'permission'] as const) {
  test(`S1: ${change} changes after advice only reconcile the stale click`, async ({ page }) => {
    const f = await reportBackend(page)
    const button = page.getByRole('button', { name: '修订报告', exact: true })
    await expect(button).toBeEnabled()
    if (change === 'parent')
      f.setSelection({ ...f.selection!, action_report_sha256: hash('new action parent') })
    else f.control.recovery = 'none'
    await button.click()
    await expect(button).toHaveCount(0)
    await expect(f.card).toContainText('报告已生成')
    expect(f.recoveryCalls()).toHaveLength(0)
    expect(f.fake.runs).toHaveLength(1)
  })
}

for (const recovery of ['none', 'retry_report_review', 'add_report_evidence'] as const) {
  test(`S2: revise advice cannot expand ${recovery} receipt permissions`, async ({ page }) => {
    const f = await reportBackend(page, { recovery })
    await expect(f.card.getByTestId('revision-advice')).toHaveAttribute(
      'data-action',
      'revise_report',
    )
    await expect(page.getByRole('button', { name: '修订报告', exact: true })).toHaveCount(0)
    const before = f.postCalls().length
    await downloadMarkdown(f.card)
    await f.refresh()
    await page.reload()
    await expect(f.card).toContainText('报告已生成')
    expect(f.postCalls()).toHaveLength(before)
    expect(f.recoveryCalls()).toHaveLength(0)
    if (recovery !== 'none') {
      await expect(page.getByTestId('execution-recovery-note')).toContainText('计费')
      if (recovery === 'retry_report_review')
        await page.getByRole('button', { name: '重新核验', exact: true }).click()
      else {
        await page
          .getByRole('textbox', { name: '补充证据链接' })
          .fill('https://example.org/supplement?edition=3')
        await page.getByRole('button', { name: '补充证据并核验', exact: true }).click()
      }
      await expect.poll(() => f.recoveryCalls().length).toBe(1)
      expect(f.acceptedActions).toEqual([recovery])
      expect(f.recoveryCalls()[0].body).toMatchObject({ report_sha256: f.originalHash })
    }
    expect(f.externalRequests).toEqual([])
  })
}

test('S2: retained reading version keeps its own advice and export; switching never changes the action parent', async ({
  page,
}) => {
  const f = await reportBackend(page)
  const latestReport = manuscript('另一个可操作的完整稿', true)
  const latestHash = hash(latestReport.text)
  const latest: RawVersion = {
    ...f.version,
    version_id: latestHash,
    report_sha256: latestHash,
    parent_report_sha256: f.originalHash,
    writing_attempt_id: randomUUID(),
    text: latestReport.text,
    review: {
      ...f.version.review,
      report_sha256: latestHash,
      claim_locations: latestReport.locations,
      revision_advice: {
        ...revisionAdvice(latestHash),
        selected_claim_ids: [13],
        deferred_claim_ids: [27],
        deferred_reasons: [{ claim_id: 27, code: 'needs_evidence' }],
      },
    },
  }
  latest.review.writing_attempt_id = latest.writing_attempt_id
  const selection = {
    ...f.selection!,
    latest_report_sha256: latestHash,
    action_report_sha256: latestHash,
  }
  f.versions.push(latest)
  f.setSelection(selection)
  f.update({
    report_versions: f.versions,
    report_selection: selection,
    report_reviews: [f.version.review, latest.review],
  })
  await f.refresh()
  await expect(f.card).toContainText('离线范围与核验报告')
  await expect(page.getByRole('button', { name: '修订报告', exact: true })).toHaveCount(0)
  const advice = f.card.getByTestId('revision-advice')
  await expect(advice).toHaveAttribute('data-report-sha256', f.originalHash)
  await expect(advice).toContainText('6、23、39')
  const before = f.postCalls().length
  await page.getByRole('combobox', { name: '阅读报告版本' }).selectOption(latestHash)
  await expect(advice).toHaveAttribute('data-report-sha256', latestHash)
  await expect(advice).not.toContainText('6、23、39')
  const exported = await downloadMarkdown(f.card)
  expect(exported).toContain(latestReport.text)
  expect(exported).not.toContain(f.original.text)
  await page.reload()
  await expect(page.getByRole('combobox', { name: '阅读报告版本' })).toHaveValue(latestHash)
  await page.getByRole('combobox', { name: '阅读报告版本' }).selectOption(f.originalHash)
  await expect(advice).toHaveAttribute('data-report-sha256', f.originalHash)
  await expect(page.getByRole('button', { name: '修订报告', exact: true })).toHaveCount(0)
  expect(f.selection?.action_report_sha256).toBe(latestHash)
  expect(f.postCalls()).toHaveLength(before)
})

test('S3: truly omitted legacy advice and coverage fields preserve readback and the existing review permission', async ({
  page,
}) => {
  const f = await reportBackend(page, {
    advice: 'legacy',
    coverage: 'legacy',
    recovery: 'retry_report_review',
  })
  await expect(f.card.getByTestId('revision-advice')).toHaveCount(0)
  await expect(f.card.getByTestId('report-verification')).toContainText(
    '已核验 31 项 · 待核实 11 项',
  )
  await expect(page.getByRole('button', { name: '重新核验', exact: true })).toBeEnabled()
  await page.reload()
  await expect(page.getByRole('button', { name: '重新核验', exact: true })).toBeEnabled()
  expect(f.recoveryCalls()).toHaveLength(0)
  expect(f.fake.runs).toHaveLength(1)
})

for (const invalid of [
  'unknown_version',
  'wrong_report',
  'invalid_id',
  'overlap',
  'invalid_action',
] as const) {
  test(`S3: ${invalid} advice grants no targets or action while the valid manuscript stays readable`, async ({
    page,
  }) => {
    const f = await reportBackend(page, { advice: invalid, recovery: 'none' })
    await expect(
      f.card.locator('[data-testid="revision-advice"][data-action="revise_report"]'),
    ).toHaveCount(0)
    await expect(
      f.card.getByTestId('revision-advice').filter({ hasText: '6、23、39' }),
    ).toHaveCount(0)
    await expect(page.getByRole('button', { name: '修订报告', exact: true })).toHaveCount(0)
    await expect(f.card.getByTestId('report-verification')).toContainText(
      '已核验 31 项 · 待核实 11 项',
    )
    const exported = await downloadMarkdown(f.card)
    expect(exported).toContain(f.original.text)
    expect(exported).not.toContain(privateText)
    await page.reload()
    await expect(f.card).toContainText('报告已生成')
    await expect(page.getByRole('button', { name: '修订报告', exact: true })).toHaveCount(0)
    expect(f.recoveryCalls()).toHaveLength(0)
    expect(f.fake.runs).toHaveLength(1)
    expect(JSON.stringify(await cachedResearch(page))).not.toContain(privateText)
  })
}

test('S3: malformed latest owned audit stays unavailable instead of borrowing an earlier pass or its advice', async ({
  page,
}) => {
  const f = await reportBackend(page, { malformedLatestReview: true, recovery: 'none' })
  const verification = f.card.getByTestId('report-verification')
  await expect(verification).toHaveAttribute('data-verification-state', 'unavailable')
  await expect(verification).not.toContainText('已核验 42 项')
  await expect(f.card.getByTestId('revision-advice').filter({ hasText: '6、23、39' })).toHaveCount(
    0,
  )
  await f.refresh()
  await page.reload()
  await expect(verification).toHaveAttribute('data-verification-state', 'unavailable')
  const exported = await downloadMarkdown(f.card)
  expect(exported).toContain('核验提示')
  expect(exported).toContain(f.original.text)
  expect(f.recoveryCalls()).toHaveLength(0)
  expect(f.fake.runs).toHaveLength(1)
  expect(JSON.stringify(await cachedResearch(page))).not.toContain(privateText)
})

test('S4: saved revision and lost response reconcile across reload; continuing review creates no second writer', async ({
  page,
}) => {
  test.setTimeout(60000)
  const f = await reportBackend(page)
  f.control.saveRevision = true
  f.control.loseRecovery = true
  await page.getByRole('button', { name: '修订报告', exact: true }).click()
  await expect.poll(() => f.recoveryCalls().length).toBe(1)
  await expect.poll(() => f.versions.length).toBe(2)
  const saved = f.versions.at(-1)!
  expect(saved.parent_report_sha256).toBe(f.originalHash)
  await page.reload()
  await page.getByRole('combobox', { name: '阅读报告版本' }).selectOption(saved.report_sha256)
  await expect(f.card).toContainText('已保存的离线修订稿')
  await expect(f.card.getByTestId('report-verification')).toHaveAttribute(
    'data-verification-state',
    'unavailable',
  )
  await expect(f.card.locator('[data-metric="modified"] dd')).toHaveText('3 处')
  await f.refresh()
  await page.reload()
  await expect(f.card).toContainText('已保存的离线修订稿')
  expect(f.recoveryCalls()).toHaveLength(1)
  expect(f.savedWriters.size).toBe(1)
  expect(f.fake.runs).toHaveLength(2)
  f.control.loseRecovery = false
  await page.getByRole('button', { name: '继续审核报告', exact: true }).click()
  await expect.poll(() => f.recoveryCalls().length).toBe(2)
  await f.refresh()
  await page.reload()
  await expect(f.card).toContainText('已保存的离线修订稿')
  expect(f.savedWriters.size).toBe(1)
  expect(f.versions.at(-1)?.writing_attempt_id).toBe(saved.writing_attempt_id)
  expect(f.acceptedActions).toEqual(['revise_report', 'resume'])
  expect(f.postCalls().filter((call) => /\/submissions\/[^/]+$/.test(call.path))).toHaveLength(1)
  expect(f.recoveryCalls()).toHaveLength(2)
  expect(f.externalRequests).toEqual([])
})

test('S4: dispatched request of unknown result preserves the report and never retries during readback', async ({
  page,
}) => {
  const f = await reportBackend(page)
  f.control.unknownRequest = true
  await f.refresh()
  await expect(f.card).toContainText('报告已生成')
  await expect(page.getByRole('button', { name: '修订报告', exact: true })).toHaveCount(0)
  const before = f.postCalls().length
  await downloadMarkdown(f.card)
  await page.reload()
  await f.refresh()
  await expect(f.card).toContainText('报告已生成')
  expect(f.postCalls()).toHaveLength(before)
  expect(f.recoveryCalls()).toHaveLength(0)
  expect(f.fake.runs).toHaveLength(1)
})
