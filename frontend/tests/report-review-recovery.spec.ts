import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { createHash } from 'node:crypto'
import { applySnapshot } from '../src/data/live'
import { decorateReviewedReport } from '../src/data/reviewedReport'
import { confirmResearchReports, reportVerification } from '../src/data/reportDelivery'
import { reportScope, mergeReportEvents } from '../src/data/reportEvents'
import {
  graphValuesSchema,
  liveResearchSchema,
  reportReviewSchema,
  reportReviewResultSchema,
} from '../src/data/liveSchema'
import type {
  LiveResearch,
  LiveThread,
  ReportEvent,
  ReportReviewResult,
} from '../src/data/liveSchema'
import { fakeConfig, fakeLangGraph } from './langgraph-fixture'

const digest = (text: string) => createHash('sha256').update(text).digest('hex')
const identity = {
  writing_attempt_id: 'saved-writing-attempt',
  report_sha256: digest('Saved candidate'),
}

function deliveryFixture(
  count = 107,
  pending = [20, 40, 51, 52, 61, 65, 70, 74, 77, 82, 85, 90, 106],
) {
  const writing = crypto.randomUUID()
  const lines = Array.from(
    { length: count },
    (_, index) => `第 ${index + 1} 组独立样品 🧪 的结果可由本批记录核对。[1]`,
  )
  const report = lines.join('\r\n\r\n')
  let offset = 0
  const locations = lines.map((line) => {
    const start = offset
    offset += [...line].length
    const row = { start, end: offset, sha256: digest(line), kind: 'paragraph' }
    offset += 4
    return row
  })
  const source = { title: '独立实验记录', url: 'https://example.com/measurements' }
  const proof = (id: number) => ({
    claim_id: id,
    claim_sha256: digest(lines[id - 1]),
    evidence: [
      {
        url: source.url,
        body_sha256: digest('source body'),
        quote_sha256: digest('source quote'),
        start: 1,
        end: 12,
      },
    ],
  })
  const detailed =
    pending.length > 12 ? pending.filter((id) => id !== pending[8]).slice(0, 12) : pending
  const review = {
    writing_attempt_id: writing,
    report_sha256: digest(report),
    status: 'completed' as const,
    passed: false as const,
    claim_parser_version: 2,
    claim_context_version: 1,
    claim_locations: locations,
    issues: detailed.map((id) => `第 ${id} 项的引用尚待核实。`),
    issue_claim_ids: detailed,
    verified_claim_support: lines.flatMap((_, i) =>
      pending.includes(i + 1) ? [] : [proof(i + 1)],
    ),
    rejected_source_support: pending.filter((id) => !detailed.includes(id)).map(proof),
  }
  const research = liveResearchSchema.parse({
    id: 'fixture-research',
    prompt: '独立实验',
    createdAt: 'now',
    config: fakeConfig,
    turns: [
      {
        id: 'fixture-turn',
        text: '独立实验',
        submittedAt: 'now',
        transport: 'accepted',
        runId: 'fixture-run',
      },
    ],
    status: 'partial',
    phase: 'writing',
    brief: '',
    report: '',
    messages: [],
    notes: ['实验笔记'],
    sources: [source],
    errors: [],
    observations: [],
    reportReviewResult: review,
    reportReviews: [review],
  })
  const thread: LiveThread = {
    serverUrl: '/api',
    threadId: 'fixture-thread',
    researches: [research],
  }
  const raw = ' \r\n' + report + '\r\n '
  const chunks = [...raw].reduce<string[]>((parts, point, index) => {
    if (index % 500 === 0) parts.push('')
    parts[parts.length - 1] += point
    return parts
  }, [])
  let bytes = 0
  let sequence = 1
  const event = (kind: ReportEvent['kind'], text?: string): ReportEvent => ({
    version: 1,
    id: crypto.randomUUID(),
    thread_id: thread.threadId,
    research_id: research.id,
    turn_id: 'fixture-turn',
    run_id: 'fixture-run',
    attempt_id: 'fixture-run',
    writing_attempt_id: writing,
    sequence: sequence++,
    at: '2026-12-28T12:00:00Z',
    kind,
    offset: bytes,
    ...(text ? { text } : {}),
    ...(kind === 'finished' ? { sha256: digest(report) } : {}),
  })
  const events = [event('started')]
  for (const chunk of chunks) {
    events.push(event('delta', chunk))
    bytes += Buffer.byteLength(chunk)
  }
  events.push(event('finished'), event('failed'))
  const stream = { ...reportScope(thread, research), events, sequence: events.length, sealed: true }
  research.reportStreams = [stream]
  return { research, thread, report, review, stream, pending, source }
}

test('delivery data: verified legacy finished then failed retains 107 items, 94 supports and 13 pending', async () => {
  const fixture = deliveryFixture()
  const [report] = await confirmResearchReports(fixture.research, fixture.thread)
  expect(report.text).toBe(fixture.report)
  expect(report.published).toBe(false)
  const verification = await reportVerification(report, [fixture.source], fixture.research)
  expect(verification.eligibleIds).toHaveLength(107)
  expect(verification.verifiedIds).toHaveLength(94)
  expect(verification.pendingIds).toEqual(fixture.pending)
  expect(verification.findings.find((item) => item.claimId === 77)?.message).toContain(
    '尚缺充分核验依据',
  )
  expect(verification.findings.every((item) => item.start !== undefined)).toBe(true)
  expect(fixture.review.issues).toHaveLength(12)
})

test('delivery data: another partition has independent counts without fixed sample rules', async () => {
  const fixture = deliveryFixture(9, [2, 7])
  const [report] = await confirmResearchReports(fixture.research, fixture.thread)
  const verification = await reportVerification(report, [fixture.source], fixture.research)
  expect(verification.eligibleIds).toHaveLength(9)
  expect(verification.verifiedIds).toHaveLength(7)
  expect(verification.pendingIds).toEqual([2, 7])
})

test('delivery data: original headings and table columns bind semantic proofs to the same raw spans', async () => {
  const fixture = deliveryFixture(3, [3])
  const introduction = '# 盐水测量报告\n\n## 结果摘要\n\n'
  const fact = '独立试验得到了测量记录。[1]'
  const tableHeading = '\n\n## 比较表格\n\n'
  const table = '| 维度 | 🧪 A | B |\n|---|---|---|\n| 样品 | 仅用于盐水。[1] | 仍缺试验结果。 |'
  const text = introduction + fact + tableHeading + table
  const cells = [fact, '仅用于盐水。[1]', '仍缺试验结果。']
  const semantic = [
    introduction + fact,
    '## 比较表格\n\n维度：样品 | 🧪 A | 仅用于盐水。[1]',
    '维度：样品 | B | 仍缺试验结果。',
  ]
  const review = fixture.research.reportReviewResult!
  if (review.status !== 'completed' || review.passed) throw new Error('fixture')
  review.report_sha256 = digest(text)
  review.claim_locations = cells.map((value, index) => ({
    start: [...text.slice(0, text.indexOf(value))].length,
    end: [...text.slice(0, text.indexOf(value) + value.length)].length,
    sha256: digest(value),
    kind: index ? 'table' : 'paragraph',
  }))
  review.verified_claim_support!.forEach((proof) => {
    proof.claim_sha256 = digest(semantic[proof.claim_id - 1])
  })
  fixture.research.reportReviews = [review]
  const first = fixture.stream.events[0]
  fixture.stream.events = [
    first,
    { ...first, id: crypto.randomUUID(), sequence: 2, kind: 'delta', text },
    {
      ...first,
      id: crypto.randomUUID(),
      sequence: 3,
      kind: 'finished',
      offset: Buffer.byteLength(text),
      sha256: digest(text),
    },
  ]
  const [report] = await confirmResearchReports(fixture.research, fixture.thread)
  const verification = await reportVerification(report, [fixture.source], fixture.research)
  expect(verification.verifiedIds).toEqual([1, 2])
  expect(verification.pendingIds).toEqual([3])
  expect(verification.findings[0].text).toBe('仍缺试验结果。')
})

test('delivery data: legacy rejected summaries recover closed inline labels without missing note records', async () => {
  const fixture = deliveryFixture(3, [1, 3])
  const heading = '## 研究结果\n\n'
  const label = '**工具定位。**'
  const fact = '可在终端运行。[1]'
  const pending = '另一事实尚待核实。[1]'
  const text = heading + label + ' ' + fact + '\n\n' + pending
  const review = fixture.research.reportReviewResult!
  if (review.status !== 'completed' || review.passed) throw new Error('fixture')
  review.report_sha256 = digest(text)
  review.issues = ['第三项尚缺证据。']
  review.issue_claim_ids = [3]
  review.claim_locations = [label, fact, pending].map((value) => ({
    start: [...text.slice(0, text.indexOf(value))].length,
    end: [...text.slice(0, text.indexOf(value) + value.length)].length,
    sha256: digest(value),
    kind: 'paragraph',
  }))
  review.verified_claim_support![0].claim_sha256 = digest(heading + label + ' ' + fact)
  fixture.research.reportReviews = [review]
  const first = fixture.stream.events[0]
  fixture.stream.events = [
    first,
    { ...first, id: crypto.randomUUID(), sequence: 2, kind: 'delta', text },
    {
      ...first,
      id: crypto.randomUUID(),
      sequence: 3,
      kind: 'finished',
      offset: Buffer.byteLength(text),
      sha256: digest(text),
    },
  ]
  const [report] = await confirmResearchReports(fixture.research, fixture.thread)
  const verification = await reportVerification(report, [fixture.source], fixture.research)
  expect(verification.eligibleIds).toEqual([2, 3])
  expect(verification.verifiedIds).toEqual([2])
  expect(verification.pendingIds).toEqual([3])
})

test('delivery data: foreign claim proofs, false heading aliases and unconfirmed scope types cannot count as verified', async () => {
  for (const change of ['hash', 'heading', 'scope'] as const) {
    const fixture = deliveryFixture(3, [2])
    const review = fixture.research.reportReviewResult!
    if (review.status !== 'completed' || review.passed) throw new Error('fixture')
    const proof = review.verified_claim_support![0]
    if (change === 'hash') proof.claim_sha256 = digest('a claim from another report')
    if (change === 'heading') {
      proof.heading_for = 3
      proof.evidence = []
    }
    if (change === 'scope') {
      proof.scope_note = true
      proof.scope_candidate = true
      review.claim_locations![0].kind = 'scope_candidate'
      proof.evidence = []
    }
    fixture.research.reportReviews = [review]
    const [report] = await confirmResearchReports(fixture.research, fixture.thread)
    const verification = await reportVerification(report, [fixture.source], fixture.research)
    expect(verification.eligibleIds).toEqual([1, 2, 3])
    expect(verification.verifiedIds).toEqual([3])
    expect(verification.pendingIds).toEqual([1, 2])
  }
})

test('delivery data: a summary cannot declare a locally blocked item verified', async () => {
  const fixture = deliveryFixture(3, [2])
  const review = fixture.research.reportReviewResult!
  if (review.status !== 'completed') throw new Error('fixture')
  review.issue_claim_ids = []
  if ('issues' in review) review.issues = []
  review.verification_summary = {
    version: 1,
    eligible_ids: [1, 2, 3],
    verified_ids: [1, 2, 3],
    pending_ids: [],
    findings: [{ claim_id: 2, message: '该项存在严重引用问题。' }],
  }
  fixture.research.reportReviews = [review]
  const [report] = await confirmResearchReports(fixture.research, fixture.thread)
  const verification = await reportVerification(report, [fixture.source], fixture.research)
  expect(verification.verifiedIds).toBeUndefined()
  expect(verification.findings[0]).toMatchObject({ claimId: 2, message: '该项存在严重引用问题。' })
})

for (const [name, diagnostics] of [
  ['valid', { deferred_revision_claim_ids: [1], deferred_revision_issue_indexes: [0] }],
  [
    'malformed',
    { deferred_revision_claim_ids: [999], deferred_revision_issue_indexes: ['old-parent'] },
  ],
] as const) {
  test(`delivery data: parent revision diagnostics preserve current pending findings ${name}`, async () => {
    const fixture = deliveryFixture(3, [2])
    const review = reportReviewResultSchema.parse({
      ...fixture.research.reportReviewResult,
      revision_of_report_sha256: digest('Different parent report'),
      repaired_claim_ids: [1],
      ...diagnostics,
    })
    fixture.research.reportReviewResult = review
    fixture.research.reportReviews = [review]
    const [report] = await confirmResearchReports(fixture.research, fixture.thread)
    const verification = await reportVerification(report, [fixture.source], fixture.research)
    expect(verification.verifiedIds).toEqual([1, 3])
    expect(verification.pendingIds).toEqual([2])
    expect(verification.findings).toEqual([
      expect.objectContaining({ claimId: 2, message: '第 2 项的引用尚待核实。' }),
    ])
  })
}

test('delivery data: empty legacy proof plus only global findings hides unknown counts', async () => {
  const fixture = deliveryFixture(3, [2])
  const review = fixture.research.reportReviewResult!
  if (review.status !== 'completed' || review.passed) throw new Error('fixture')
  review.verified_claim_support = []
  review.rejected_source_support = []
  review.issues = ['整稿证据范围尚需核对。']
  review.issue_claim_ids = [0]
  fixture.research.reportReviews = [review]
  const [report] = await confirmResearchReports(fixture.research, fixture.thread)
  const verification = await reportVerification(report, [fixture.source], fixture.research)
  expect(report.text).toBe(fixture.report)
  expect(verification.eligibleIds).toBeUndefined()
  expect(verification.verifiedIds).toBeUndefined()
  expect(verification.pendingIds).toBeUndefined()
  expect(verification.findings).toEqual([{ claimId: 0, message: '整稿证据范围尚需核对。' }])
  review.issues = ['第 2 项缺少足够依据。']
  review.issue_claim_ids = [2]
  const local = await reportVerification(
    { ...report, review: { ...review } },
    [fixture.source],
    fixture.research,
  )
  expect(local.eligibleIds).toEqual([1, 2, 3])
  expect(local.verifiedIds).toEqual([])
  expect(local.pendingIds).toEqual([1, 2, 3])
})

test('delivery data: the latest matching review supersedes a cached pass on the same published body', async () => {
  const fixture = deliveryFixture(3, [2])
  const passed = reportReviewSchema.parse({
    ...fixture.review,
    passed: true,
    source_support: fixture.review.verified_claim_support,
    issues: undefined,
    issue_claim_ids: undefined,
  })
  fixture.research.report = fixture.report
  fixture.research.reportIdentity = {
    runId: 'fixture-run',
    turnId: 'fixture-turn',
    attemptId: 'fixture-run',
    writingAttemptId: fixture.review.writing_attempt_id,
  }
  fixture.research.reportReview = passed
  fixture.research.reportReviews = [passed, fixture.research.reportReviewResult]
  const [report] = await confirmResearchReports(fixture.research, fixture.thread)
  expect(report.review?.status === 'completed' && report.review.passed).toBe(false)
})

test('delivery data: uninterrupted finished report is readable before review and sealing', async () => {
  const fixture = deliveryFixture(3, [2])
  fixture.research.status = 'running'
  fixture.research.reportReviewResult = undefined
  fixture.research.reportReviews = undefined
  fixture.stream.events = fixture.stream.events.slice(0, -1)
  fixture.stream.sealed = false
  const [report] = await confirmResearchReports(fixture.research, fixture.thread)
  expect(report.text).toBe(fixture.report)
  expect(report.review).toBeUndefined()
  expect(fixture.research.status).toBe('running')
})

test('delivery data: corrupt offsets, digest, scope and failed-only attempts cannot export', async () => {
  for (const change of [
    'offset',
    'digest',
    'research',
    'turn',
    'run',
    'attempt',
    'server',
    'failed-only',
    'conflict',
  ] as const) {
    const fixture = deliveryFixture(3, [2])
    const finished = fixture.stream.events.at(-2)!
    if (change === 'offset') fixture.stream.events[1].offset = 4
    if (change === 'digest') finished.sha256 = digest('wrong body')
    if (change === 'research') fixture.stream.researchId = 'other'
    if (change === 'turn') fixture.stream.turnId = 'other'
    if (change === 'run') fixture.stream.runId = 'other'
    if (change === 'attempt') fixture.stream.attemptId = 'other'
    if (change === 'server') fixture.stream.serverUrl = '/other-api'
    if (change === 'failed-only')
      fixture.stream.events = fixture.stream.events.filter((item) => item.kind !== 'finished')
    if (change === 'conflict') fixture.stream.conflicts = [2]
    expect(await confirmResearchReports(fixture.research, fixture.thread), change).toEqual([])
  }
})

test('delivery data: an empty or failed-note published field cannot become an exportable report', async () => {
  for (const text of ['   \r\n', '\u0085\u3000', ' \n## 研究未完成\n没有报告正文']) {
    const fixture = deliveryFixture(3, [2])
    fixture.research.report = text
    fixture.research.reportStreams = undefined
    expect(await confirmResearchReports(fixture.research, fixture.thread)).toEqual([])
  }
})

test('delivery data: stripping matches Python whitespace while preserving a leading BOM', async () => {
  for (const [prefix, suffix, bodyPrefix] of [
    ['\u0085\u001c', '\u3000\u0085', ''],
    ['', '', '\ufeff'],
  ]) {
    const fixture = deliveryFixture(3, [2])
    const text = bodyPrefix + fixture.report
    const raw = prefix + text + suffix
    const stream = fixture.stream
    const first = stream.events[0]
    stream.events = [
      { ...first },
      { ...first, id: crypto.randomUUID(), sequence: 2, kind: 'delta', offset: 0, text: raw },
      {
        ...first,
        id: crypto.randomUUID(),
        sequence: 3,
        kind: 'finished',
        offset: Buffer.byteLength(raw),
        sha256: digest(text),
      },
    ]
    fixture.research.reportReviews = undefined
    fixture.research.reportReviewResult = undefined
    expect((await confirmResearchReports(fixture.research, fixture.thread))[0].text).toBe(text)
  }
})

test('delivery data: missing or stale partitions hide counts and guessed locations', async () => {
  for (const change of ['missing', 'version', 'span', 'hash'] as const) {
    const fixture = deliveryFixture(3, [2])
    const review = fixture.research.reportReviewResult!
    if (review.status !== 'completed') throw new Error('fixture')
    if (change === 'missing') review.claim_locations = undefined
    if (change === 'version') review.claim_parser_version = 3
    if (change === 'span') review.claim_locations![0].end += 1
    if (change === 'hash') review.claim_locations![0].sha256 = digest('wrong span')
    fixture.research.reportReviews = [review]
    const [report] = await confirmResearchReports(fixture.research, fixture.thread)
    const verification = await reportVerification(report, [fixture.source], fixture.research)
    expect(verification.eligibleIds).toBeUndefined()
    expect(verification.findings).toHaveLength(1)
    expect(verification.findings[0].start).toBeUndefined()
  }
})

test('delivery data: invalid last review keeps its slot and never falls back to earlier approval', () => {
  const fixture = deliveryFixture(3, [2])
  const values = graphValuesSchema.parse({
    report_reviews: [fixture.review, { ...fixture.review, report_sha256: 'invalid' }],
  })
  expect(values.report_reviews).toHaveLength(2)
  expect(values.report_reviews?.at(-1)).toBeUndefined()
  fixture.research.reportReviews = values.report_reviews
  const restored = liveResearchSchema.parse(JSON.parse(JSON.stringify(fixture.research)))
  expect(restored.reportReviews).toHaveLength(2)
  expect(restored.reportReviews?.at(-1)).toBeUndefined()
})

test('delivery data: optional malformed summary degrades without losing its report or legacy proof', async () => {
  const fixture = deliveryFixture(3, [2])
  const parsed = graphValuesSchema.parse({
    report_reviews: [
      {
        ...fixture.review,
        verification_summary: {
          version: 1,
          eligible_ids: [1, 2, 3],
          verified_ids: [1, 2],
          pending_ids: [2, 3],
          findings: [],
        },
      },
    ],
  }).report_reviews?.[0]!
  expect(parsed).toBeDefined()
  expect(parsed.status === 'completed' && parsed.verification_summary).toBeUndefined()
  fixture.research.reportReviewResult = parsed
  fixture.research.reportReviews = [parsed]
  const [report] = await confirmResearchReports(fixture.research, fixture.thread)
  expect((await reportVerification(report, [fixture.source], fixture.research)).pendingIds).toEqual(
    [2],
  )
})

test('delivery data: completed earlier copy is preferred to a later failed optional revision', async () => {
  const fixture = deliveryFixture(3, [2])
  fixture.research.report = fixture.report
  fixture.research.reportIdentity = {
    runId: 'fixture-run',
    turnId: 'fixture-turn',
    attemptId: 'fixture-run',
    writingAttemptId: fixture.review.writing_attempt_id,
  }
  fixture.research.reportReviews!.push({
    ...fixture.review,
    writing_attempt_id: crypto.randomUUID(),
    report_sha256: digest('bad revision'),
  })
  const reports = await confirmResearchReports(fixture.research, fixture.thread)
  expect(reports).toHaveLength(1)
  expect(reports[0].published).toBe(true)
  expect(reports[0].text).toBe(fixture.report)
})

test('delivery data: an unfinished or rejected manual revision retains an owned published legacy copy without a journal', async () => {
  for (const status of ['running', 'success', 'error'] as const) {
    const fixture = deliveryFixture(3, [2])
    fixture.research.reportStreams = undefined
    fixture.research.report = fixture.report
    fixture.research.reportIdentity = {
      runId: 'fixture-run',
      turnId: 'fixture-turn',
      attemptId: 'fixture-run',
      writingAttemptId: fixture.review.writing_attempt_id,
    }
    fixture.research.execution = {
      version: 1,
      thread_id: fixture.thread.threadId,
      research_id: fixture.research.id,
      turn_id: 'fixture-turn',
      run_id: 'revision-run',
      attempt_id: 'revision-attempt',
      event_run_id: 'fixture-run',
      status: status === 'running' ? 'accepted' : 'completed',
      reason: '',
      retry_allowed: false,
      attempts: [
        { attempt_id: 'fixture-run', run_id: 'fixture-run', kind: 'submit' },
        { attempt_id: 'revision-attempt', run_id: 'revision-run', kind: 'review' },
      ],
      recovery: { allowed: false, reason: '' },
      run: null,
    }
    const values = graphValuesSchema.parse({
      active_research_id: fixture.research.id,
      active_turn_id: 'fixture-turn',
      effective_config: fixture.research.config,
      research_status: 'partial',
      research_phase: 'writing',
      final_report: '',
      report_reviews: [
        {
          ...fixture.review,
          writing_attempt_id: 'failed-new-revision',
          report_sha256: digest('new text'),
        },
      ],
      notes: ['原笔记'],
      research_errors: [
        { code: 'report_failed', message: '新稿核验失败', node: 'final_report_generation' },
      ],
    })
    const next = applySnapshot(
      fixture.research,
      {
        run_id: 'revision-run',
        thread_id: fixture.thread.threadId,
        status,
        metadata: { atlas_research_id: fixture.research.id, atlas_turn_id: 'fixture-turn' },
      },
      values,
      'revision-attempt',
    )
    expect(next.report).toBe(fixture.report)
    expect(next.reportIdentity).toEqual(fixture.research.reportIdentity)
    expect(values.final_report).toBe('')
    expect((await confirmResearchReports(next, fixture.thread))[0].text).toBe(fixture.report)
    expect(next.status).toBe(status === 'running' ? 'running' : 'partial')
  }
})

test('delivery data: repeated pages deduplicate and missing UTF8 chunks can be filled', async () => {
  const fixture = deliveryFixture(3, [2])
  const events = fixture.stream.events
  fixture.research.reportStreams = []
  fixture.research.reportStreams = mergeReportEvents(fixture.thread, fixture.research, [
    events[0],
    ...events.slice(2),
  ])
  expect(await confirmResearchReports(fixture.research, fixture.thread)).toEqual([])
  fixture.research.reportStreams = mergeReportEvents(fixture.thread, fixture.research, events)
  fixture.research.reportStreams = mergeReportEvents(fixture.thread, fixture.research, events)
  expect((await confirmResearchReports(fixture.research, fixture.thread))[0].text).toBe(
    fixture.report,
  )
  expect(fixture.research.reportStreams[0].events).toHaveLength(events.length)
})

test('history: an earlier research restores its fixed checkpoint and paged report with zero POSTs', async ({
  page,
}) => {
  const fixture = deliveryFixture(9, [2, 7])
  Object.assign(fixture.research.config, {
    report_events_version: 1,
    report_event_replay_version: 1,
  })
  const oldRun = {
    run_id: 'fixture-run',
    thread_id: 'fixture-thread',
    status: 'success' as const,
    metadata: { atlas_research_id: fixture.research.id, atlas_turn_id: 'fixture-turn' },
  }
  const latestRun = {
    run_id: 'latest-run',
    thread_id: 'fixture-thread',
    status: 'success' as const,
    metadata: { atlas_research_id: 'latest-research', atlas_turn_id: 'latest-turn' },
  }
  const receipt = {
    version: 1,
    configuration: fixture.research.config,
    thread_id: 'fixture-thread',
    research_id: fixture.research.id,
    turn_id: 'fixture-turn',
    attempt_id: 'fixture-run',
    run_id: 'fixture-run',
    event_run_id: 'fixture-run',
    checkpoint_id: 'original-fixed-checkpoint',
    status: 'completed',
    reason: '',
    retry_allowed: false,
    attempts: [{ run_id: 'fixture-run', attempt_id: 'fixture-run', kind: 'submit' }],
    recovery: { allowed: false, reason: 'historical' },
    run: oldRun,
  }
  const old = structuredClone(fixture.research)
  old.turns[0].submissionVersion = 1
  old.reportStreams = undefined
  old.reportReviews = undefined
  old.reportReviewResult = {
    ...identity,
    writing_attempt_id: fixture.review.writing_attempt_id,
    report_sha256: digest(fixture.report),
    status: 'completed',
    passed: false,
    issues: fixture.review.issues,
  }
  const latest = liveResearchSchema.parse({
    ...old,
    id: 'latest-research',
    prompt: '后续研究',
    turns: [
      {
        id: 'latest-turn',
        text: '后续研究',
        submittedAt: 'now',
        transport: 'accepted',
        runId: 'latest-run',
      },
    ],
    status: 'succeeded',
    phase: 'complete',
    report: '# 后续研究报告\n\n这是后一轮保存的正文。',
    reportReviewResult: undefined,
  })
  const fake = await fakeLangGraph(page)
  fake.threads.add('fixture-thread')
  fake.runs.push(oldRun, latestRun)
  fake.states.set('fixture-thread', {
    active_research_id: latest.id,
    active_turn_id: 'latest-turn',
    report_research_id: latest.id,
    research_status: 'succeeded',
    research_phase: 'complete',
    final_report: latest.report,
    effective_config: latest.config,
    notes: [],
    sources: [],
  })
  const posts: string[] = []
  const checkpoints: string[] = []
  const positions: number[] = []
  page.on('request', (request) => {
    if (request.method() === 'POST') posts.push(request.url())
  })
  await page.route('**/api/atlas/threads/fixture-thread/submissions/fixture-turn', (route) =>
    route.fulfill({ json: receipt }),
  )
  await page.route('**/api/threads/fixture-thread/state/original-fixed-checkpoint', (route) => {
    checkpoints.push(new URL(route.request().url()).pathname)
    return route.fulfill({
      json: {
        values: {
          active_research_id: old.id,
          active_turn_id: 'fixture-turn',
          effective_config: fixture.research.config,
          research_status: 'partial',
          research_phase: 'writing',
          final_report: '',
          report_reviews: [fixture.review],
          notes: ['原研究笔记'],
          sources: [fixture.source],
          research_errors: [],
        },
        next: [],
      },
    })
  })
  const journal = crypto.randomUUID()
  await page.route(
    /\/api\/atlas\/threads\/fixture-thread\/runs\/[^/]+\/report-events\?/,
    (route) => {
      const url = new URL(route.request().url())
      const earlier = url.pathname.includes('/fixture-run/')
      const run = earlier ? oldRun : latestRun
      const after = Number(url.searchParams.get('after'))
      if (earlier) positions.push(after)
      const pending = earlier ? fixture.stream.events.filter((event) => event.sequence > after) : []
      const events = pending.slice(0, 2)
      const last = earlier ? fixture.stream.events.length : 0
      return route.fulfill({
        json: {
          version: 1,
          thread_id: run.thread_id,
          run_id: run.run_id,
          research_id: run.metadata.atlas_research_id,
          turn_id: run.metadata.atlas_turn_id,
          status: earlier ? 'ready' : 'missing',
          journal_id: earlier ? journal : null,
          events,
          next_sequence: events.at(-1)?.sequence ?? last,
          last_sequence: last,
          has_more: pending.length > 2,
          sealed: true,
          gap: !earlier,
          reset: false,
          unconfirmed_before_sequence: 0,
        },
      })
    },
  )
  await page.goto('/')
  await page.evaluate(
    ({ old, latest }) => {
      const workspace = JSON.parse(localStorage.getItem('atlas-workspace:v1')!)
      const thread = {
        id: 'history-local',
        source: 'live',
        title: '两轮历史',
        draft: '',
        runs: [],
        selectedRunId: old.id,
        live: { threadId: 'fixture-thread', serverUrl: '/api', researches: [old, latest] },
      }
      workspace.threads = [thread]
      workspace.activeThreadId = thread.id
      localStorage.setItem('atlas-workspace:v1', JSON.stringify(workspace))
    },
    { old, latest },
  )
  await page.reload()
  const report = page.getByTestId('live-report').filter({ hasText: '第 1 组独立样品' })
  await expect(report).toBeVisible()
  await expect(report.getByTestId('report-verification')).toContainText('已核验 7 项 · 待核实 2 项')
  expect(checkpoints).toContain('/api/threads/fixture-thread/state/original-fixed-checkpoint')
  expect(positions.slice(0, 2)).toEqual([0, 2])
  await page.reload()
  await expect(report).toBeVisible()
  expect(posts).toEqual([])
  expect(fake.runs).toHaveLength(2)
})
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
  expect(
    await decorateReviewedReport(report, { ...review, claim_parser_version: 3 }, sources),
  ).toBeUndefined()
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
    version: 1,
    kind: 'report_presentation',
    report_sha256: digest(report),
    presentation_report_characters: [...report].length,
    claim_step_sha256: digest('claim-input'),
    claim_receipt_key: digest('claim-input'),
    claim_decision_sha256: digest('claim-decision'),
    excerpt_step_sha256: digest('excerpt-input'),
    excerpt_receipt_key: digest('excerpt-input'),
    excerpt_decision_sha256: digest('excerpt-decision'),
  }
  const value = {
    ...identity,
    status: 'completed',
    passed: true,
    report_sha256: digest(report),
    claim_parser_version: 2,
    claim_locations: [
      { start: 0, end: [...note].length, sha256: digest(note), kind: 'presentation_candidate' },
      {
        start: [...note].length + 2,
        end: [...report].length,
        sha256: digest(fact),
        kind: 'paragraph',
      },
    ],
    source_support: [
      {
        claim_id: 1,
        claim_sha256: digest(note),
        evidence: [],
        presentation_note: true,
        presentation_verification: proof,
      },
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
    expect(
      reportReviewSchema.safeParse({
        ...value,
        source_support: [{ ...value.source_support[0], ...change }, value.source_support[1]],
      }).success,
    ).toBe(false)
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
    await expect(notice(page)).toContainText('核验暂未完成')
    await expect(notice(page)).not.toContainText('报告已生成')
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
    const feedback = page.getByTestId('report-verification')
    await expect(page.getByTestId('live-report')).toContainText('已核验结论')
    await expect(notice(page)).toHaveCount(0)
    if (state.startsWith('wrong')) {
      await feedback.locator('summary').click()
      await expect(feedback).not.toContainText('引用位置可调整')
      await expect(feedback).not.toContainText('可补充历史版本')
      return
    }
    await expect(feedback.locator('details')).not.toHaveAttribute('open')
    await feedback.locator('summary').click()
    await expect(feedback).toContainText('引用位置可调整')
    expect((await saved(page)).reportReview?.repaired_claim_ids).toEqual([1])
    await expect(feedback.getByText('可补充历史版本。')).toBeVisible()
    await expect(page.getByTestId('live-status')).toHaveAttribute('data-status', state)
    await page.reload()
    await feedback.locator('summary').click()
    await expect(feedback).toContainText('一般提示')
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
  test(`a rejected local edit explains its safe ${code} category after reload`, async ({
    page,
  }) => {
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

test('unknown local edit diagnostics keep the candidate without exposing arbitrary text', async ({
  page,
}) => {
  const wireReview = {
    ...rejected,
    revision_failure: {
      writing_attempt_id: 'bad',
      diagnostics: {
        repair_error_code: 'arbitrary_private_model_output',
        reason: 'untrusted_detail',
      },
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
