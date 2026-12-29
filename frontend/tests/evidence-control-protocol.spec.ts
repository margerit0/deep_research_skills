import { expect, test } from '@playwright/test'
import { createHash } from 'node:crypto'
import { applyReceipt } from '../src/data/executionRecovery'
import { confirmResearchReports, reportVerification } from '../src/data/reportDelivery'
import { exportReport, presentReport } from '../src/data/reportPresentation'
import { reportRevisionAdvice } from '../src/data/reportVersions'
import {
  graphValuesSchema,
  liveResearchSchema,
  submissionReceiptSchema,
} from '../src/data/liveSchema'
import { fakeConfig } from './langgraph-fixture'

const digest = (text: string) => createHash('sha256').update(text).digest('hex')
const privateText = 'PRIVATE_PROTOCOL_EVIDENCE_BODY_OR_PROMPT'

function fixture() {
  const claim = '本稿保留合成方案的适用条件。[1]'
  const text = `# 合成稿\n\n${claim}\n\n## 来源\n\n[1] https://example.org/source?edition=3`
  const sha256 = digest(text)
  const source = { title: '合成来源', url: 'https://example.org/source?edition=3' }
  const identity = {
    research_id: 'protocol-research',
    run_id: 'protocol-run',
    turn_id: 'protocol-turn',
    attempt_id: 'protocol-turn',
  }
  const advice = {
    version: 1,
    report_sha256: sha256,
    action: 'none',
    selected_claim_ids: [],
    deferred_claim_ids: [],
    deferred_reasons: [] as { claim_id: number; code: string }[],
    internal_prompt: privateText,
  }
  const review = {
    ...identity,
    status: 'completed',
    passed: true,
    writing_attempt_id: 'protocol-writer',
    report_sha256: sha256,
    claim_parser_version: 2,
    claim_context_version: 1,
    claim_locations: [
      {
        start: text.indexOf(claim),
        end: text.indexOf(claim) + claim.length,
        sha256: digest(claim),
      },
    ],
    verification_summary: {
      version: 1,
      eligible_ids: [1],
      verified_ids: [1],
      pending_ids: [],
      findings: [],
    },
    source_support: [
      {
        claim_id: 1,
        claim_sha256: digest(claim),
        evidence: [{ url: source.url, start: 0, end: 10 }],
      },
    ],
    revision_advice: advice,
    provider_payload: privateText,
  }
  const version = {
    ...identity,
    version_id: sha256,
    report_sha256: sha256,
    parent_report_sha256: null,
    writing_attempt_id: review.writing_attempt_id,
    complete: true,
    text,
    review,
  }
  const coverage = {
    version: 1,
    details_version: 1,
    research_id: identity.research_id,
    complete: false,
    source_count: 67,
    directions: [
      {
        id: 'boundary',
        text: '适用边界',
        status: 'pending',
        confirmed: false,
        object_ids: ['a', 'b'],
        dimensions: ['边界'],
        source_urls: [source.url],
        gaps: [],
        conflicts: [],
        support: [{ body: privateText }],
        judgments: [privateText],
        reason: privateText,
      },
    ],
    required_pages_missing: [],
    observations: [{ prompt: privateText, task_reply: privateText }],
  }
  const research = liveResearchSchema.parse({
    id: identity.research_id,
    prompt: '合成范围',
    createdAt: '2026-12-29',
    config: fakeConfig,
    turns: [
      {
        id: identity.turn_id,
        text: '合成范围',
        submittedAt: '2026-12-29',
        runId: identity.run_id,
        transport: 'accepted',
      },
    ],
    status: 'partial',
    phase: 'complete',
    report: '',
    brief: '',
    messages: [],
    notes: ['已保存的合成材料'],
    sources: [source],
    errors: [],
    observations: [],
  })
  const rawReceipt = {
    version: 1,
    ...identity,
    thread_id: 'protocol-thread',
    event_run_id: identity.run_id,
    status: 'completed',
    reason: 'accepted',
    retry_allowed: false,
    attempts: [{ attempt_id: identity.attempt_id, run_id: identity.run_id, kind: 'submit' }],
    recovery: { allowed: false, reason: 'unavailable' },
    run: { run_id: identity.run_id, thread_id: 'protocol-thread', status: 'success' },
    report_versions: [version],
    research_coverage: coverage,
  }
  const rawValues = {
    active_research_id: identity.research_id,
    active_turn_id: identity.turn_id,
    research_status: 'partial',
    research_phase: 'complete',
    notes: research.notes,
    sources: [source],
    research_errors: [],
    report_versions: [version],
    report_reviews: [review],
    research_coverage: coverage,
  }
  return {
    text,
    sha256,
    identity,
    source,
    advice,
    review,
    version,
    coverage,
    research,
    rawReceipt,
    rawValues,
  }
}

test('public protocol: checkpoint, receipt and local roundtrip retain a passed manuscript and independent limited scope without private fields', async () => {
  const f = fixture()
  const values = graphValuesSchema.parse(f.rawValues)
  const receipt = submissionReceiptSchema.parse(f.rawReceipt)
  expect(JSON.stringify(values)).not.toContain(privateText)
  expect(JSON.stringify(receipt)).not.toContain(privateText)
  const restored = liveResearchSchema.parse(
    JSON.parse(JSON.stringify(applyReceipt(f.research, receipt, values))),
  )
  expect(JSON.stringify(restored)).not.toContain(privateText)
  const [report] = await confirmResearchReports(restored)
  expect(report.text).toBe(f.text)
  expect(report.published).toBe(false)
  const presentation = presentReport(restored, report)
  expect(presentation.verificationState).toBe('passed')
  expect(presentation.researchRestricted).toBe(true)
  expect(presentation.researchCoverage?.source_count).toBe(67)
  expect(exportReport(report.text, presentation)).toContain('研究范围受限')
  expect(exportReport(report.text, presentation)).toContain(f.text)
  expect(digest(report.text)).toBe(f.sha256)
  expect(restored.execution?.recovery.allowed).toBe(false)
})

for (const damage of [
  'unknown_version',
  'unknown_details',
  'contradictory_status',
  'duplicate_direction',
  'other_research',
] as const) {
  test(`public protocol: ${damage} coverage cannot reuse an earlier confirmed projection or alter the manuscript`, async () => {
    const f = fixture()
    const confirmed = {
      ...f.coverage,
      complete: true,
      directions: [{ ...f.coverage.directions[0], status: 'confirmed', confirmed: true }],
    }
    const original = liveResearchSchema.parse({ ...f.research, researchCoverage: confirmed })
    const invalid = structuredClone(f.coverage)
    if (damage === 'unknown_version') invalid.version = 2
    if (damage === 'unknown_details') invalid.details_version = 2
    if (damage === 'contradictory_status') invalid.directions[0].confirmed = true
    if (damage === 'duplicate_direction') invalid.directions.push(invalid.directions[0])
    if (damage === 'other_research') invalid.research_id = 'other-research'
    const receipt = submissionReceiptSchema.parse({ ...f.rawReceipt, research_coverage: invalid })
    const values = graphValuesSchema.parse({ ...f.rawValues, research_coverage: invalid })
    const restored = liveResearchSchema.parse(
      JSON.parse(JSON.stringify(applyReceipt(original, receipt, values))),
    )
    expect(restored.researchCoverage).toBeUndefined()
    const [report] = await confirmResearchReports(restored)
    expect(report.text).toBe(f.text)
    expect(report.review?.status).toBe('completed')
    expect(restored.status).toBe('partial')
    expect(restored.execution?.recovery.allowed).toBe(false)
    expect(JSON.stringify(restored)).not.toContain(privateText)
  })
}

test('public protocol: a necessary whole-report preview retains zero selected positions without granting execution', async () => {
  const f = fixture()
  const review = {
    ...f.review,
    passed: false,
    issues: ['整稿结构尚需核对'],
    issue_claim_ids: [0],
    revision_advice: { ...f.advice, action: 'revise_report' },
  }
  const version = { ...f.version, review }
  const next = applyReceipt(
    f.research,
    submissionReceiptSchema.parse({ ...f.rawReceipt, report_versions: [version] }),
    graphValuesSchema.parse({
      ...f.rawValues,
      report_versions: [version],
      report_reviews: [review],
    }),
  )
  const [report] = await confirmResearchReports(next)
  const advice = reportRevisionAdvice(report)
  expect(advice).toMatchObject({
    action: 'revise_report',
    selected_claim_ids: [],
    deferred_reasons: [],
  })
  expect(next.execution?.recovery.allowed).toBe(false)
  expect(report.revisionProgress).toBeUndefined()
})

test('public protocol: controlled whole-report reasons remain available without supplying position zero as a target', async () => {
  const f = fixture()
  const review = {
    ...f.review,
    passed: false,
    issues: ['整稿结构尚需核对'],
    issue_claim_ids: [0],
    revision_advice: { ...f.advice, deferred_reasons: [{ claim_id: 0, code: 'review_budget' }] },
  }
  const version = { ...f.version, review }
  const next = applyReceipt(
    f.research,
    submissionReceiptSchema.parse({ ...f.rawReceipt, report_versions: [version] }),
    graphValuesSchema.parse({
      ...f.rawValues,
      report_versions: [version],
      report_reviews: [review],
    }),
  )
  const [report] = await confirmResearchReports(next)
  expect(reportRevisionAdvice(report)).toMatchObject({
    action: 'none',
    selected_claim_ids: [],
    deferred_claim_ids: [],
    deferred_reasons: [{ claim_id: 0, code: 'review_budget' }],
  })
  expect(next.execution?.recovery.allowed).toBe(false)
})

test('public protocol: numerically valid advice outside the current verified partition supplies no preview targets', async () => {
  const f = fixture()
  const review = {
    ...f.review,
    revision_advice: {
      ...f.advice,
      action: 'revise_report',
      selected_claim_ids: [2],
      deferred_reasons: [],
    },
  }
  const version = { ...f.version, review }
  const next = applyReceipt(
    f.research,
    submissionReceiptSchema.parse({ ...f.rawReceipt, report_versions: [version] }),
    graphValuesSchema.parse({
      ...f.rawValues,
      report_versions: [version],
      report_reviews: [review],
    }),
  )
  const [report] = await confirmResearchReports(next)
  const verification = await reportVerification(report, next.sources, next)
  expect(verification.eligibleIds).toEqual([1])
  expect(reportRevisionAdvice(report, verification.positionIds)).toBeUndefined()
  expect(report.text).toBe(f.text)
  expect(next.execution?.recovery.allowed).toBe(false)
})

test('public protocol: a deferred position excluded from verification counts remains owned by the hash-checked partition', async () => {
  const f = fixture()
  const review = {
    ...f.review,
    passed: false,
    issues: ['展示说明尚需确认'],
    issue_claim_ids: [0],
    claim_locations: f.review.claim_locations.map((location) => ({
      ...location,
      kind: 'presentation_candidate',
    })),
    verification_summary: {
      version: 1,
      eligible_ids: [],
      verified_ids: [],
      pending_ids: [],
      findings: [{ claim_id: 0, message: '展示说明尚需确认' }],
    },
    revision_advice: {
      ...f.advice,
      deferred_claim_ids: [1],
      deferred_reasons: [{ claim_id: 1, code: 'ambiguous_location' }],
    },
  }
  const version = { ...f.version, review }
  const next = applyReceipt(
    f.research,
    submissionReceiptSchema.parse({ ...f.rawReceipt, report_versions: [version] }),
    graphValuesSchema.parse({
      ...f.rawValues,
      report_versions: [version],
      report_reviews: [review],
    }),
  )
  const [report] = await confirmResearchReports(next)
  const verification = await reportVerification(report, next.sources, next)
  expect(verification.eligibleIds).toEqual([])
  expect(verification.positionIds).toEqual([1])
  expect(reportRevisionAdvice(report, verification.positionIds)?.deferred_claim_ids).toEqual([1])
  expect(next.execution?.recovery.allowed).toBe(false)
})
