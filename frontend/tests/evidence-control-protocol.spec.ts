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
import { gapCoverage, gapPrivateText, gapUrls } from './research-gap-fixture'
import { researchCoverageSchema, mergeResearchCoverage } from '../src/data/researchCoverage'
import { scopeReasons, scopeLabel } from '../src/data/researchExplanations'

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

test('public protocol: checkpoint, receipt and local roundtrip retain a passed manuscript and independent pending scope without private fields', async () => {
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
  expect(exportReport(report.text, presentation)).toContain('研究范围待判断')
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

test('gap protocol: optional explanations survive checkpoint receipt cache and export with safe fields only', async () => {
  const f = fixture()
  const raw = gapCoverage(f.identity.research_id)
  const values = graphValuesSchema.parse({ ...f.rawValues, research_coverage: raw })
  const receipt = submissionReceiptSchema.parse({ ...f.rawReceipt, research_coverage: raw })
  const restored = liveResearchSchema.parse(
    JSON.parse(JSON.stringify(applyReceipt(f.research, receipt, values))),
  )
  expect(restored.researchCoverage?.explanation?.items).toHaveLength(1)
  expect(restored.researchCoverage?.explanation).toEqual(values.research_coverage?.explanation)
  const [report] = await confirmResearchReports(restored)
  const presentation = presentReport(restored, report)
  expect(presentation.scopeReasons?.[0].title).toBe('Orca的代理编排')
  expect(presentation.scopeReasons?.[0].detail).toContain('能查看记录')
  const exported = exportReport(report.text, presentation)
  expect(exported).toContain('影响：')
  expect(exported).toContain('建议核对：')
  expect(exported).toContain(gapUrls.table)
  expect(exported.endsWith(f.text)).toBe(true)
  expect(JSON.stringify({ values, receipt, restored, exported })).not.toContain(gapPrivateText)
  expect(restored.execution?.recovery.allowed).toBe(false)
})

for (const damage of [
  'unknown_extension',
  'wrong_direction',
  'wrong_object',
  'bad_url',
  'credentials',
  'sensitive_query',
  'damaged_item',
  'duplicate',
] as const) {
  test(`gap protocol: ${damage} is isolated without promoting coverage or borrowing private input`, () => {
    const raw = gapCoverage('gap-protocol')
    const item = structuredClone(raw.explanation!.items[0])
    if (damage === 'unknown_extension') raw.explanation!.version = 2
    if (damage === 'wrong_direction') item.direction_id = 'foreign-direction'
    if (damage === 'wrong_object') item.object_id = 'foreign-object'
    if (damage === 'bad_url') item.evidence[0].url = 'javascript:alert(1)'
    if (damage === 'credentials')
      item.evidence[0].url = 'https://user:password@compare.example.invalid/capabilities'
    if (damage === 'sensitive_query') item.evidence[0].url = `${gapUrls.table}?token=PRIVATE_SECRET`
    if (damage === 'damaged_item') Object.assign(item, { kind: 'PRIVATE_UNSUPPORTED_KIND' })
    if (damage !== 'unknown_extension') raw.explanation!.items.push(item)
    const coverage = researchCoverageSchema.parse(raw)
    expect(coverage.complete).toBe(false)
    const reasons = scopeReasons({ researchCoverage: coverage, errors: [], execution: undefined })
    expect(reasons).toHaveLength(1)
    expect(scopeLabel(reasons)).toBe('研究范围受限')
    expect(JSON.stringify({ coverage, reasons })).not.toMatch(/PRIVATE|javascript|user:password/)
    if (damage === 'unknown_extension') expect(coverage.explanation).toBeUndefined()
  })
}

test('gap protocol: pending stays separate and settled coverage cannot be revived by an old same-study snapshot', () => {
  const pending = researchCoverageSchema.parse(gapCoverage('study', 'pending'))
  const reasons = scopeReasons({ researchCoverage: pending, errors: [], execution: undefined })
  expect(scopeLabel(reasons)).toBe('研究范围待判断')
  expect(reasons[0].summary).toContain('已有材料已保留')
  expect(reasons[0].summary).not.toContain('没有来源')
  const resolved = researchCoverageSchema.parse(gapCoverage('study', 'resolved'))
  const stale = researchCoverageSchema.parse(gapCoverage('study'))
  expect(mergeResearchCoverage(resolved, stale, 'study')).toEqual(resolved)
  expect(
    mergeResearchCoverage(resolved, { ...stale, research_id: 'other' }, 'study'),
  ).toBeUndefined()
  expect(scopeReasons({ researchCoverage: resolved, errors: [], execution: undefined })).toEqual([])
})

test('gap protocol: equivalent labels still explain different evidence and absent subject does not name subagents', () => {
  const make = (example: Parameters<typeof gapCoverage>[1]) =>
    scopeReasons({
      researchCoverage: researchCoverageSchema.parse(gapCoverage('study', example)),
      errors: [],
      execution: undefined,
    })[0]
  expect(make('scope_difference').summary).toContain('接入代理')
  expect(make('conflicting_evidence').summary).toContain('相反说明')
  expect(make('conflicting_evidence').summary).not.toContain('接入代理')
  expect(JSON.stringify(make('without_subject'))).not.toContain('子代理')
  expect(make('legacy').summary).toContain('旧记录未保存')
  expect(make('legacy').evidence).toEqual([])
})

test('gap protocol: actual budget categories are concrete and recovered tasks do not create new limitations', () => {
  for (const [budget, wording] of [
    ['query', '查询额度已用尽'],
    ['summary', '摘要额度已用尽'],
    ['supervisor', '主管决策轮次已用尽'],
  ] as const) {
    const raw = gapCoverage('study')
    Object.assign(raw.explanation!.items[0], {
      kind: 'budget_limited',
      budget,
      subject: 'holiday_hours',
    })
    const reasons = scopeReasons({
      researchCoverage: researchCoverageSchema.parse(raw),
      errors: [],
      execution: undefined,
    })
    expect(reasons[0].summary).toContain(wording)
    expect(reasons[0].summary).toContain('假日开放时间')
  }
  const f = fixture()
  const receipt = submissionReceiptSchema.parse({
    ...f.rawReceipt,
    tasks: [
      {
        id: 'd4a74f6e-fb36-48ba-a615-3c31a3ef0e52',
        topic: '已完成调查',
        status: 'completed',
        question: null,
        note: '重试成功后已保存材料',
        sources: [],
        source_evidence: [],
      },
    ],
  })
  const recovered = scopeReasons({
    researchCoverage: researchCoverageSchema.parse(gapCoverage(f.identity.research_id, 'resolved')),
    execution: receipt,
    errors: [
      { code: 'researcher_failed', node: 'supervisor_subgraph', message: gapPrivateText },
      { code: 'iteration_limit', node: 'supervisor_subgraph', message: gapPrivateText },
      { code: 'coverage_gap', node: 'supervisor_subgraph', message: gapPrivateText },
    ],
  })
  expect(recovered).toEqual([])
  const unknown = scopeReasons({
    researchCoverage: undefined,
    execution: undefined,
    errors: [{ code: 'researcher_failed', node: 'supervisor_subgraph', message: gapPrivateText }],
  })
  expect(unknown[0].kind).toBe('detail_unavailable')
  expect(unknown[0].summary).toContain('未保存可确认的任务')
  expect(JSON.stringify(unknown)).not.toContain(gapPrivateText)
})

test('gap protocol: an incomplete base with discarded optional details cannot be displayed as confirmed', () => {
  const raw = gapCoverage('study', 'resolved')
  raw.complete = false
  raw.explanation!.version = 99
  const coverage = researchCoverageSchema.parse(raw)
  const reasons = scopeReasons({ researchCoverage: coverage, errors: [], execution: undefined })
  expect(reasons).toHaveLength(1)
  expect(reasons[0].kind).toBe('detail_unavailable')
  expect(scopeLabel(reasons)).toBe('研究范围受限')
})

test('gap protocol: raw historical gap text cannot leak through reading cache or explanations', () => {
  const raw = gapCoverage('study', 'legacy')
  Object.assign(raw.directions[0], { gaps: [gapPrivateText], conflicts: [gapPrivateText] })
  const coverage = researchCoverageSchema.parse(raw)
  const reasons = scopeReasons({ researchCoverage: coverage, errors: [], execution: undefined })
  expect(JSON.stringify({ coverage, reasons })).not.toContain(gapPrivateText)
  expect(reasons[0].summary).toContain('旧记录未保存分歧涉及的具体子项和来源')
  expect(reasons[0].evidence).toEqual([])
})

test('gap protocol: same-direction foreign-object links and object names cannot supply a detailed cause', () => {
  const raw = gapCoverage('study')
  Object.assign(raw.directions[0], {
    object_labels: { 'object-a': '工具甲', 'object-b': 'Orca', foreign: gapPrivateText },
    object_source_urls: {
      'object-a': [gapUrls.table],
      'object-b': [gapUrls.guide],
      foreign: ['https://private.example.invalid/body'],
    },
  })
  const coverage = researchCoverageSchema.parse(raw)
  expect(coverage.explanation?.items[0].kind).toBe('detail_unavailable')
  expect(coverage.explanation?.items[0].evidence.map((link) => link.url)).toEqual([gapUrls.guide])
  expect(coverage.explanation?.items[0].subject).toBeUndefined()
  expect(JSON.stringify(coverage)).not.toContain(gapPrivateText)
  expect(JSON.stringify(coverage)).not.toContain('private.example')
  Object.assign(raw.explanation!.items[0], { object_label: gapPrivateText })
  expect(researchCoverageSchema.parse(raw).explanation?.items).toEqual([])
})

test('gap protocol: direct cached coverage from another research is discarded while preserving the manuscript', async () => {
  const f = fixture()
  const restored = liveResearchSchema.parse({
    ...f.research,
    reportVersions: [f.version],
    researchCoverage: gapCoverage('other-research'),
  })
  expect(restored.researchCoverage).toBeUndefined()
  expect(scopeReasons(restored)).toEqual([])
  const [report] = await confirmResearchReports(restored)
  expect(report.text).toBe(f.text)
  expect(report.review?.status).toBe('completed')
  expect(JSON.stringify(restored)).not.toContain(gapPrivateText)
})

test('gap protocol: a self-reported object name without a canonical mapping cannot enter cache or export', async () => {
  const f = fixture()
  const raw = gapCoverage(f.identity.research_id)
  const { object_labels: _labels, ...direction } = raw.directions[0]
  const damaged = {
    ...raw,
    directions: [direction],
    explanation: {
      ...raw.explanation!,
      items: [{ ...raw.explanation!.items[0], object_label: gapPrivateText }],
    },
  }
  const coverage = researchCoverageSchema.parse(damaged)
  expect(coverage.explanation?.items).toEqual([])
  const restored = liveResearchSchema.parse({
    ...f.research,
    reportVersions: [f.version],
    researchCoverage: damaged,
  })
  const reasons = scopeReasons(restored)
  expect(reasons).toHaveLength(1)
  expect(reasons[0].kind).toBe('detail_unavailable')
  expect(reasons[0].summary).toContain('旧记录未保存')
  expect(JSON.stringify({ coverage, restored, reasons })).not.toContain(gapPrivateText)
  const [report] = await confirmResearchReports(restored)
  expect(exportReport(report.text, presentReport(restored, report))).not.toContain(gapPrivateText)
  expect(report.text).toBe(f.text)
  const withMissingObject = structuredClone(raw)
  Object.assign(withMissingObject.directions[0], { object_labels: { 'object-a': '工具甲' } })
  expect(researchCoverageSchema.parse(withMissingObject).explanation?.items).toEqual([])
})

test('gap protocol: a venue scope difference uses its own subject and two legitimate roles', () => {
  const raw = gapCoverage('venue-study', 'venue')
  Object.assign(raw.explanation!.items[1], {
    kind: 'scope_difference',
    focus: 'necessary_condition',
    subject: 'fees',
    evidence: [
      { role: 'terms', url: gapUrls.quoteA },
      { role: 'quote', url: gapUrls.quoteB },
    ],
  })
  const coverage = researchCoverageSchema.parse(raw)
  const reason = scopeReasons({ researchCoverage: coverage, errors: [], execution: undefined })
    .find((item) => item.directionId === 'fees')!
  expect(reason.kind).toBe('scope_difference')
  expect(reason.summary).toContain('适用范围不同')
  expect(reason.summary).toContain('费用')
  expect(reason.impact).toContain('费用')
  expect(reason.evidence.map((item) => item.label)).toEqual(['适用条款', '报价说明'])
  expect(JSON.stringify(reason)).not.toMatch(/子代理|工作台|原生功能/)
  raw.explanation!.items[1].evidence[1].role = 'terms'
  const unavailable = researchCoverageSchema.parse(raw)
  expect(unavailable.explanation?.items.find((item) => item.direction_id === 'fees')?.kind)
    .toBe('detail_unavailable')
})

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
