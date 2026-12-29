import { expect, test } from '@playwright/test'
import { createHash } from 'node:crypto'
import { applyReceipt } from '../src/data/executionRecovery'
import { applySnapshot } from '../src/data/live'
import { confirmResearchReports } from '../src/data/reportDelivery'
import {
  graphValuesSchema,
  liveResearchSchema,
  submissionReceiptSchema,
  type SubmissionReceipt,
} from '../src/data/liveSchema'
import { reportRecoveryMatchesReading, selectReportVersionReview } from '../src/data/reportVersions'
import { fakeConfig } from './langgraph-fixture'

const sha = (text: string) => createHash('sha256').update(text).digest('hex')

function fixture() {
  const text =
    '# 保存完整稿\n\n已有文献支持这份完整稿。[1]\n\n## 来源\n\n[1] https://example.com/source'
  const identity = {
    research_id: 'saved-research',
    run_id: 'saved-run',
    turn_id: 'saved-turn',
    attempt_id: 'saved-turn',
  }
  const review = {
    ...identity,
    status: 'completed' as const,
    passed: true as const,
    writing_attempt_id: 'saved-writer',
    report_sha256: sha(text),
    source_support: [
      {
        claim_id: 1,
        claim_sha256: sha('已有文献支持这份完整稿。[1]'),
        evidence: [{ url: 'https://example.com/source', start: 0, end: 10 }],
      },
    ],
  }
  const version = {
    ...identity,
    version_id: sha(text),
    report_sha256: sha(text),
    parent_report_sha256: null,
    writing_attempt_id: review.writing_attempt_id,
    complete: true as const,
    text,
    review,
  }
  const original = submissionReceiptSchema.parse({
    version: 1,
    thread_id: 'saved-thread',
    ...identity,
    event_run_id: identity.run_id,
    checkpoint_id: 'saved-checkpoint',
    status: 'completed',
    reason: 'accepted',
    retry_allowed: false,
    attempts: [{ attempt_id: identity.attempt_id, run_id: identity.run_id, kind: 'submit' }],
    recovery: { allowed: false, reason: 'unavailable' },
    run: { run_id: identity.run_id, thread_id: 'saved-thread', status: 'success' },
    report_versions: [version],
    report_selection: {
      version: 1,
      preferred_report_sha256: version.report_sha256,
      latest_report_sha256: version.report_sha256,
      action_report_sha256: null,
      reason: 'verification_passed',
      stop_reason: null,
    },
  })
  const research = liveResearchSchema.parse({
    id: identity.research_id,
    prompt: '保存完整稿',
    createdAt: 'now',
    config: fakeConfig,
    turns: [
      {
        id: identity.turn_id,
        text: '保存完整稿',
        submittedAt: 'now',
        runId: identity.run_id,
        transport: 'accepted',
        submissionVersion: 1,
      },
    ],
    status: 'succeeded',
    phase: 'complete',
    brief: '',
    report: text,
    reportIdentity: {
      runId: identity.run_id,
      turnId: identity.turn_id,
      attemptId: identity.attempt_id,
      writingAttemptId: review.writing_attempt_id,
    },
    messages: [],
    notes: ['已确认材料'],
    sources: [],
    errors: [],
    observations: [],
    reportVersions: [version],
    reportSelection: original.report_selection,
    reportReviews: [review],
    execution: original,
  })
  const receipt = submissionReceiptSchema.parse({
    ...original,
    run_id: 'revision-run',
    attempt_id: 'revision-attempt',
    status: 'interrupted',
    reason: 'model_call_may_repeat',
    attempts: [
      ...original.attempts,
      { run_id: 'revision-run', attempt_id: 'revision-attempt', kind: 'review' },
    ],
    recovery: {
      allowed: true,
      reason: 'model_call_may_repeat',
      node: 'final_report_generation',
      checkpoint_id: 'revision-checkpoint',
    },
    run: { run_id: 'revision-run', thread_id: 'saved-thread', status: 'error' },
    report_versions: [],
    report_selection: {},
  })
  const unavailable = {
    research_id: identity.research_id,
    run_id: receipt.run_id,
    turn_id: identity.turn_id,
    attempt_id: receipt.attempt_id,
    writing_attempt_id: 'revision-writer',
    report_sha256: version.report_sha256,
    status: 'unavailable' as const,
    error_type: 'ReportReviewBudgetError' as const,
  }
  const values = (extra: Record<string, unknown> = {}) =>
    graphValuesSchema.parse({
      active_research_id: identity.research_id,
      active_turn_id: identity.turn_id,
      research_status: 'partial',
      research_phase: 'writing',
      notes: ['已确认材料'],
      report_versions: [],
      ...extra,
    })
  return { text, identity, version, review, original, research, receipt, unavailable, values }
}

test('version recovery: native identity references survive parsing without becoming complete cached bodies', async () => {
  const f = fixture()
  const { text: _text, ...reference } = f.version
  const values = f.values({ report_versions: [reference] })
  expect(values.report_versions).toHaveLength(1)
  expect(values.report_versions![0].text).toBeUndefined()
  expect(
    submissionReceiptSchema.parse({ ...f.original, report_versions: [reference] }).report_versions,
  ).toEqual([])
  const next = applySnapshot(f.research, f.original.run!, values, f.original.attempt_id)
  expect(next.reportVersions![0].text).toBe(f.text)
  expect((await confirmResearchReports(next))[0].text).toBe(f.text)
})

test('version recovery: an empty archive keeps the local manuscript without authorizing a new report action', async () => {
  const f = fixture()
  const receipt = { ...f.receipt, recovery: { ...f.receipt.recovery, reason: 'revise_report' } }
  const next = applyReceipt(f.research, receipt, f.values())
  const reports = await confirmResearchReports(next)
  expect(reports).toHaveLength(1)
  expect(reports[0].text).toBe(f.text)
  expect(reports[0].published).toBe(false)
  expect(next.execution).toEqual(receipt)
  expect(reportRecoveryMatchesReading(receipt, reports[0].reportSha256, true)).toBe(false)
})

test('version recovery: a same-SHA reference replaces the old approval and its writer ownership', async () => {
  const f = fixture()
  expect((await confirmResearchReports(f.research))[0].published).toBe(true)
  const { text: _text, ...reference } = f.version
  const next = applyReceipt(
    f.research,
    f.receipt,
    f.values({
      report_versions: [{ ...reference, ...f.unavailable, review: f.unavailable }],
      report_reviews: [f.unavailable],
    }),
  )
  const [report] = await confirmResearchReports(next)
  expect(report.text).toBe(f.text)
  expect(report.review?.status).toBe('unavailable')
  expect(report.runId).toBe(f.receipt.run_id)
  expect(report.writingAttemptId).toBe(f.unavailable.writing_attempt_id)
  expect(report.published).toBe(false)
})

test('version recovery: an owned latest review updates the same body when every archive reference is missing', async () => {
  const f = fixture()
  const values = f.values({ report_reviews: [f.unavailable] })
  expect(values.report_reviews![0]).toMatchObject({
    research_id: f.identity.research_id,
    run_id: f.receipt.run_id,
    turn_id: f.identity.turn_id,
    attempt_id: f.receipt.attempt_id,
  })
  const next = applyReceipt(f.research, f.receipt, values)
  const [report] = await confirmResearchReports(next)
  expect(report.text).toBe(f.text)
  expect(report.review?.status).toBe('unavailable')
  expect(report.runId).toBe(f.receipt.run_id)
  expect(report.published).toBe(false)
})

for (const foreign of ['older-run', 'other-research', 'other-turn'] as const)
  test(`version recovery: a ${foreign} decision cannot replace the latest same-SHA review`, async () => {
    const f = fixture()
    const latest = applyReceipt(
      f.research,
      f.receipt,
      f.values({ report_reviews: [f.unavailable] }),
    )
    const late =
      foreign === 'older-run'
        ? f.review
        : {
            ...f.review,
            ...f.unavailable,
            status: 'completed',
            passed: true,
            ...(foreign === 'other-research'
              ? { research_id: 'other-research' }
              : { turn_id: 'other-turn' }),
          }
    const next = applyReceipt(
      latest,
      f.receipt,
      f.values({
        report_versions: [f.version],
        report_reviews: [f.unavailable, late],
      }),
    )
    const [report] = await confirmResearchReports(next)
    expect(report.text).toBe(f.text)
    expect(report.review?.status).toBe('unavailable')
    expect(report.runId).toBe(f.receipt.run_id)
  })

test('version recovery: a new writer without provable owner keeps the body and clears borrowed approval', async () => {
  const f = fixture()
  const {
    research_id: _research,
    run_id: _run,
    turn_id: _turn,
    attempt_id: _attempt,
    ...unowned
  } = f.unavailable
  const next = applyReceipt(f.research, f.receipt, f.values({ report_reviews: [unowned] }))
  const [report] = await confirmResearchReports(next)
  expect(report.text).toBe(f.text)
  expect(report.review).toBeUndefined()
  expect(report.runId).toBe(f.identity.run_id)
  expect(report.writingAttemptId).toBe(f.review.writing_attempt_id)
  expect(report.published).toBe(false)
})

test('version recovery: another research or digest reference cannot borrow the saved manuscript', async () => {
  const f = fixture()
  const { text: _text, ...reference } = f.version
  const next = applyReceipt(
    f.research,
    f.receipt,
    f.values({
      report_versions: [
        { ...reference, research_id: 'other-research' },
        { ...reference, version_id: sha('other body'), report_sha256: sha('other body') },
      ],
    }),
  )
  const reports = await confirmResearchReports(next)
  expect(reports).toHaveLength(1)
  expect(reports[0].text).toBe(f.text)
})

for (const text of ['残稿', ''])
  test(`version recovery: remote ${text ? 'conflicting' : 'empty'} text cannot delete an existing complete body`, async () => {
    const f = fixture()
    const next = applyReceipt(
      f.research,
      submissionReceiptSchema.parse({
        ...f.receipt,
        report_versions: [{ ...f.version, ...f.unavailable, text, review: f.unavailable }],
      }),
      f.values({ report_reviews: [f.unavailable] }),
    )
    const [report] = await confirmResearchReports(next)
    expect(report.text).toBe(f.text)
    expect(report.review?.status).toBe('unavailable')
    expect(report.runId).toBe(f.receipt.run_id)
  })

test('version recovery: an embedded review with a different owner cannot inherit approval', async () => {
  const f = fixture()
  const next = applyReceipt(
    f.research,
    submissionReceiptSchema.parse({
      ...f.receipt,
      report_versions: [
        {
          ...f.version,
          run_id: f.receipt.run_id,
          attempt_id: f.receipt.attempt_id,
          writing_attempt_id: f.unavailable.writing_attempt_id,
          review: {
            ...f.review,
            ...f.unavailable,
            status: 'completed',
            passed: true,
            research_id: 'other-research',
          },
        },
      ],
    }),
    f.values(),
  )
  const [report] = await confirmResearchReports(next)
  expect(report.text).toBe(f.text)
  expect(report.review).toBeUndefined()
  expect(report.published).toBe(false)
})

for (const reason of [
  'retry_report_review',
  'revise_report',
  'add_report_evidence',
  'retry_report_generation',
])
  test(`version recovery: fresh ${reason} permission stays bound to the readable action SHA`, () => {
    const f = fixture()
    const allowed: SubmissionReceipt = {
      ...f.receipt,
      recovery: { ...f.receipt.recovery, reason, report_sha256: f.version.report_sha256 },
      report_selection: {
        ...f.original.report_selection!,
        action_report_sha256: f.version.report_sha256,
      },
    }
    expect(reportRecoveryMatchesReading(allowed, f.version.report_sha256, true, allowed)).toBe(true)
    expect(reportRecoveryMatchesReading(allowed, sha('other manuscript'), true)).toBe(false)
    expect(
      reportRecoveryMatchesReading(
        { ...allowed, report_selection: undefined },
        f.version.report_sha256,
        true,
      ),
    ).toBe(false)
    expect(
      reportRecoveryMatchesReading(
        {
          ...allowed,
          report_selection: { ...allowed.report_selection!, action_report_sha256: null },
        },
        f.version.report_sha256,
        true,
      ),
    ).toBe(false)
    expect(reportRecoveryMatchesReading(allowed, f.version.report_sha256, true, f.receipt)).toBe(
      false,
    )
  })

test('version review boundary: a malformed latest decision retains its owned unavailable slot', async () => {
  const f = fixture()
  const values = f.values({
    report_reviews: [{ ...f.unavailable, status: 'completed', passed: false, issues: [] }],
  })
  expect(values.report_reviews![0]).toMatchObject({
    status: 'unavailable',
    error_type: 'ReportReviewFormatError',
    run_id: f.receipt.run_id,
    attempt_id: f.receipt.attempt_id,
  })
  const next = applyReceipt(f.research, f.receipt, values)
  const [report] = await confirmResearchReports(liveResearchSchema.parse(next))
  expect(report.text).toBe(f.text)
  expect(report.runId).toBe(f.receipt.run_id)
  expect(report.review?.status).toBe('unavailable')
  expect(report.published).toBe(false)
})

for (const field of ['research_id', 'run_id', 'turn_id', 'attempt_id'] as const)
  for (const [damage, value] of [
    ['null', null],
    ['empty', ''],
    ['number', 0],
    ['array', []],
  ] as const)
    test(`version review boundary: explicit ${field}=${damage} never becomes legacy approval`, async () => {
      const f = fixture()
      const latest = applyReceipt(
        f.research,
        f.receipt,
        f.values({ report_reviews: [f.unavailable] }),
      )
      const values = f.values({
        report_reviews: [
          { ...f.review, ...f.unavailable, status: 'completed', passed: true, [field]: value },
        ],
      })
      expect(values.report_reviews![0]).toMatchObject({
        [field]: null,
        status: 'unavailable',
        error_type: 'ReportReviewFormatError',
      })
      const next = liveResearchSchema.parse(applyReceipt(latest, f.receipt, values))
      expect(next.reportReviews![0]![field]).toBeNull()
      const [report] = await confirmResearchReports(next)
      expect(report.text).toBe(f.text)
      expect(report.runId).toBe(f.receipt.run_id)
      expect(report.review).toBeUndefined()
      expect(report.published).toBe(false)
    })

for (const field of ['research_id', 'run_id', 'turn_id', 'attempt_id'] as const)
  test(`version review boundary: a foreign formal ${field} cannot supply this research's audit`, async () => {
    const f = fixture()
    const values = f.values({
      report_research_id: f.identity.research_id,
      report_run_id: f.identity.run_id,
      report_turn_id: f.identity.turn_id,
      report_attempt_id: f.identity.attempt_id,
      report_writing_attempt_id: f.review.writing_attempt_id,
      final_report: f.text,
      research_status: 'succeeded',
      report_reviews: [{ ...f.review, [field]: 'another-owner' }],
    })
    const next = applyReceipt(
      { ...f.research, reportVersions: undefined },
      { ...f.original, report_versions: [] },
      values,
    )
    expect(next.reportReview).toBeUndefined()
    const [report] = await confirmResearchReports(next)
    expect(report.text).toBe(f.text)
    expect(report.review).toBeUndefined()
  })

test('version review boundary: truly omitted legacy owner fields retain formal-report compatibility', async () => {
  const f = fixture()
  const {
    research_id: _research,
    run_id: _run,
    turn_id: _turn,
    attempt_id: _attempt,
    ...legacy
  } = f.review
  const values = f.values({
    report_research_id: f.identity.research_id,
    report_run_id: f.identity.run_id,
    report_turn_id: f.identity.turn_id,
    report_attempt_id: f.identity.attempt_id,
    report_writing_attempt_id: f.review.writing_attempt_id,
    final_report: f.text,
    research_status: 'succeeded',
    report_reviews: [legacy],
  })
  const next = applyReceipt(
    { ...f.research, reportVersions: undefined },
    { ...f.original, report_versions: [] },
    values,
  )
  expect(next.reportReview?.passed).toBe(true)
  const [report] = await confirmResearchReports(next)
  expect(report.text).toBe(f.text)
  expect(report.review?.status).toBe('completed')
  expect(report.published).toBe(true)
})

test('version review boundary: a latest same-owner audit overlays the archived older approval', async () => {
  const f = fixture()
  const unavailable = {
    ...f.unavailable,
    ...f.identity,
    writing_attempt_id: f.review.writing_attempt_id,
  }
  const next = applyReceipt(f.research, f.original, f.values({ report_reviews: [unavailable] }))
  const [report] = await confirmResearchReports(liveResearchSchema.parse(next))
  expect(report.text).toBe(f.text)
  expect(report.runId).toBe(f.identity.run_id)
  expect(report.review?.status).toBe('unavailable')
})

for (const reason of [
  'retry_report_review',
  'revise_report',
  'add_report_evidence',
  'retry_report_generation',
])
  test(`version review boundary: legacy ${reason} still respects an explicit readable boundary SHA`, () => {
    const f = fixture()
    const receipt = {
      ...f.receipt,
      report_versions: [],
      report_selection: undefined,
      recovery: { ...f.receipt.recovery, reason, report_sha256: f.version.report_sha256 },
    }
    expect(reportRecoveryMatchesReading(receipt, f.version.report_sha256, false, receipt)).toBe(
      true,
    )
    expect(reportRecoveryMatchesReading(receipt, sha('earlier body'), false, receipt)).toBe(false)
    expect(reportRecoveryMatchesReading(receipt, undefined, false, receipt)).toBe(true)
    expect(
      reportRecoveryMatchesReading(
        { ...receipt, recovery: { ...receipt.recovery, reason: 'model_call_may_repeat' } },
        sha('earlier body'),
        false,
      ),
    ).toBe(true)
  })

for (const ledger of [false, true])
  for (const damage of ['digest', 'status'] as const)
    test(`version review boundary: a malformed terminal ${damage} ${ledger ? 'with' : 'without'} a ledger never falls back to an older formal approval`, async () => {
      const f = fixture()
      const malformed =
        damage === 'digest'
          ? { ...f.review, report_sha256: 'invalid' }
          : { ...f.review, status: 'unknown' }
      const values = f.values({
        report_research_id: f.identity.research_id,
        report_run_id: f.identity.run_id,
        report_turn_id: f.identity.turn_id,
        report_attempt_id: f.identity.attempt_id,
        report_writing_attempt_id: f.review.writing_attempt_id,
        final_report: f.text,
        research_status: 'succeeded',
        report_reviews: [f.review, malformed],
      })
      const next = liveResearchSchema.parse(
        applyReceipt(
          ledger ? f.research : { ...f.research, reportVersions: undefined },
          ledger ? f.original : { ...f.original, report_versions: [] },
          values,
        ),
      )
      expect(next.reportReview).toBeUndefined()
      const [report] = await confirmResearchReports(next)
      expect(report.text).toBe(f.text)
      expect(report.published).toBe(true)
      if (damage === 'digest') {
        expect(report.review).toBeUndefined()
        if (ledger) expect(next.reportVersions![0].review).toBeUndefined()
      } else {
        expect(report.review?.status).toBe('unavailable')
        if (ledger) expect(next.reportVersions![0].review?.status).toBe('unavailable')
      }
      if (ledger) {
        const direct = { ...f.research, reportReviews: values.report_reviews }
        const [confirmed] = await confirmResearchReports(direct)
        expect(confirmed.review?.status).not.toBe('completed')
        expect(
          selectReportVersionReview(f.version, values.report_reviews, f.identity)?.status,
        ).not.toBe('completed')
      }
    })

for (const field of ['research_id', 'run_id', 'turn_id', 'attempt_id'] as const)
  test(`version review boundary: an invalid same-owner ${field} cannot borrow the ledger's passed review`, async () => {
    const f = fixture()
    const values = f.values({
      report_reviews: [f.review, { ...f.review, [field]: null }],
    })
    const next = liveResearchSchema.parse(applyReceipt(f.research, f.original, values))
    expect(next.reportVersions![0].review).toBeUndefined()
    const [report] = await confirmResearchReports(next)
    expect(report.text).toBe(f.text)
    expect(report.review).toBeUndefined()
    expect(selectReportVersionReview(f.version, values.report_reviews, f.identity)).toBeUndefined()
    const [cached] = await confirmResearchReports({
      ...f.research,
      reportReviews: values.report_reviews,
    })
    expect(cached.review).toBeUndefined()
  })

test('version review boundary: an unidentified terminal in a newer accepted run preserves the older owned manuscript review', async () => {
  const f = fixture()
  const values = f.values({
    report_reviews: [f.review, { ...f.unavailable, report_sha256: 'invalid' }],
  })
  expect(values.report_reviews!.at(-1)).toBeUndefined()
  const next = liveResearchSchema.parse(applyReceipt(f.research, f.receipt, values))
  expect(next.reportVersions![0].review).toMatchObject({ status: 'completed', passed: true })
  const [report] = await confirmResearchReports(next)
  expect(report.text).toBe(f.text)
  expect(report.runId).toBe(f.identity.run_id)
  expect(report.review).toMatchObject({ status: 'completed', passed: true })
  expect(report.published).toBe(false)
  expect(
    selectReportVersionReview(f.version, values.report_reviews, {
      research_id: f.identity.research_id,
      run_id: f.receipt.run_id,
      turn_id: f.receipt.turn_id,
      attempt_id: f.receipt.attempt_id,
    }),
  ).toMatchObject({ status: 'completed', passed: true })
})

for (const mismatch of ['workflow', 'selection'] as const)
  test(`version review boundary: a native ${mismatch} mismatch cannot overlay a valid local manuscript`, async () => {
    const f = fixture()
    const research =
      mismatch === 'selection'
        ? {
            ...f.research,
            turns: f.research.turns.map((turn) => ({
              ...turn,
              selection: {
                version: 1 as const,
                models: { FINAL_REPORT: 'saved-model' },
                skills: { mode: 'auto' as const, allowed: [] },
              },
            })),
          }
        : f.research
    const values = f.values({
      report_reviews: [{ ...f.review, ...f.unavailable, status: 'completed', passed: true }],
      ...(mismatch === 'workflow'
        ? {
            workflow_binding: {
              schema_version: 1,
              thread_id: 'saved-thread',
              workflow_ref: { workflow_id: 'other-workflow', revision_id: 'other-revision' },
              semantic_hash: f.version.report_sha256,
              compatibility: {
                graph_id: 'research_workflow',
                compiler_version: 1,
                node_registry_version: 1,
                state_schema_version: 1,
              },
              bound_at: '2026-12-29T00:00:00Z',
            },
          }
        : {
            effective_config: {
              ...fakeConfig,
              selection: {
                version: 1,
                models: { FINAL_REPORT: 'changed-model' },
                skills: { mode: 'auto', allowed: [] },
              },
            },
          }),
    })
    const next = applyReceipt(research, f.receipt, values)
    expect(next.reportVersions![0].run_id).toBe(f.identity.run_id)
    expect(next.reportVersions![0].writing_attempt_id).toBe(f.review.writing_attempt_id)
    const [report] = await confirmResearchReports(next)
    expect(report.text).toBe(f.text)
    expect(report.runId).toBe(f.identity.run_id)
  })

test('version recovery: an accepted-command resume uses its verified checkpoint while reading an earlier body', () => {
  const f = fixture()
  expect(reportRecoveryMatchesReading(f.receipt, sha('earlier manuscript'), true, f.receipt)).toBe(
    true,
  )
})
