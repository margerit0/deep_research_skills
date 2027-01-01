import { z } from 'zod'
import { proposalSchema, proposalDisplaySchema, scopeSelectionSchema, scopeActionSchema, scopeLogSchema } from './scoping'
import { activityLogSchema } from './activityEvents'
import {
  budgetProfileIdSchema,
  budgetProfileSchema,
  effectiveBudgetSchema,
  usageSummarySchema,
} from './researchUsage'
import {
  issueSetSchema,
  reportSelectionSchema,
  revisionAdviceSchema,
  revisionProgressSchema,
} from './reportVersions'
import { researchCoverageSchema } from './researchCoverage'
import {
  workflowBindingSchema,
  workflowNodeEventSchema,
  workflowRefSchema,
  workflowRevisionSchema,
} from './workflowSchema'

export const selectionSchema = z.object({
  version: z.literal(1),
  models: z.record(z.string(), z.string()),
  skills: z.object({ mode: z.enum(['auto', 'manual']), allowed: z.array(z.string()) }),
  tavily_provider: z.enum(['official', 'ivanli']).optional(),
  research_budget_profile: budgetProfileIdSchema.optional(),
})
export type RunSelection = z.infer<typeof selectionSchema>
export function sameSelection(a: RunSelection, b?: RunSelection) {
  return (
    !!b &&
    a.version === b.version &&
    a.skills.mode === b.skills.mode &&
    (a.tavily_provider ?? 'official') === (b.tavily_provider ?? 'official') &&
    a.research_budget_profile === b.research_budget_profile &&
    JSON.stringify([...a.skills.allowed].sort()) === JSON.stringify([...b.skills.allowed].sort()) &&
    Object.keys(a.models).length === Object.keys(b.models).length &&
    Object.entries(a.models).every(([role, id]) => b.models[role] === id)
  )
}
const modelOptionSchema = z.object({
  id: z.string(),
  model: z.string(),
  provider: z.string(),
  max_tokens: z.number().nullable(),
})

export const backendConfigSchema = z.object({
  contract_version: z.literal(1),
  graph_id: z.literal('research_agent_full'),
  model_selection: z.literal('server'),
  skills_mode: z.literal('auto'),
  research_events_version: z.literal(1).optional(),
  activity_events_version: z.literal(1).optional(),
  activity_event_replay_version: z.literal(1).optional(),
  research_event_replay_version: z.literal(1).optional(),
  report_events_version: z.literal(1).optional(),
  report_event_replay_version: z.literal(1).optional(),
  report_policy_version: z.literal(2).optional(),
  submission_recovery_version: z.literal(1).optional(),
  scoping_proposal_version: z.literal(1).optional(),
  scoping_display_version: z.literal(1).optional(),
  scoping_events_version: z.literal(1).optional(),
  scoping_event_replay_version: z.literal(1).optional(),
  configuration_version: z.literal(1).optional(),
  workflow_editor_version: z.literal(1).optional(),
  skill_evolution_version: z.literal(1).optional(),
  workflow_execution_version: z.literal(1).optional(),
  workflow_events_version: z.literal(1).optional(),
  selection: selectionSchema.optional(),
  research_budget: effectiveBudgetSchema.optional().catch(undefined),
  skill_revisions: z.record(z.string(), z.string()).optional(),
  tavily_config_id: z
    .string()
    .regex(/^[a-f0-9]{64}$/)
    .optional(),
  catalog: z
    .object({
      models: z.array(modelOptionSchema),
      balanced: z.record(z.string(), z.record(z.string(), z.string())).optional(),
      efforts: z.record(z.string(), z.string()).optional(),
      defaults: z.record(z.string(), z.string()),
      research_budget_policy_version: z.number().int().positive().optional().catch(undefined),
      research_budget_profiles: z.array(budgetProfileSchema).optional().catch(undefined),
      default_research_budget_profile: budgetProfileIdSchema.optional().catch(undefined),
      skills: z.array(
        z.object({ name: z.string(), description: z.string(), when_to_use: z.string().optional() }),
      ),
      tavily_providers: z
        .array(
          z.object({
            id: z.enum(['official', 'ivanli']),
            label: z.string(),
            available: z.boolean(),
          }),
        )
        .optional(),
    })
    .optional(),
  models: z
    .array(
      z.object({
        role: z.string(),
        model: z.string(),
        provider: z.string(),
        max_tokens: z.number().nullable(),
        config_id: z.string().optional(),
      }),
    )
    .min(1),
})
export const researchStatusSchema = z.enum([
  'running',
  'awaiting_input',
  'succeeded',
  'failed',
  'partial',
])
export const researchPhaseSchema = z.enum(['clarify', 'brief', 'research', 'writing', 'complete'])
export const sourceSchema = z.object({
  title: z.string(),
  url: z.string(),
  retrieval: z.literal('specified_url').optional(),
})
export const errorSchema = z.object({ code: z.string(), message: z.string(), node: z.string() })
const digestSchema = z.string().regex(/^[a-f0-9]{64}$/)
const presentationProofSchema = z.object({
  version: z.literal(1),
  kind: z.literal('report_presentation'),
  report_sha256: digestSchema,
  presentation_report_characters: z.number().int().positive().max(48000),
  claim_step_sha256: digestSchema,
  claim_receipt_key: z.string().regex(/^(?:validated_review_v1:)?[a-f0-9]{64}$/),
  claim_decision_sha256: digestSchema,
  excerpt_step_sha256: digestSchema,
  excerpt_receipt_key: z.string().regex(/^(?:validated_review_v1:)?[a-f0-9]{64}$/),
  excerpt_decision_sha256: digestSchema,
})
const reviewNotes = z.array(z.string().min(1).max(1000)).max(12).optional().catch(undefined)
const claimIds = z.array(z.number().int().min(1).max(160)).max(160).optional().catch(undefined)
const reviewFeedback = {
  warnings: reviewNotes,
  suggestions: reviewNotes,
  repaired_claim_ids: claimIds,
  reused_claim_ids: claimIds,
}
const claimLocations = z
  .array(
    z.object({
      start: z.number().int().nonnegative(),
      end: z.number().int().positive(),
      sha256: digestSchema,
      kind: z.string().optional(),
    }),
  )
  .max(160)
  .optional()
  .catch(undefined)
const scopeProofSchema = presentationProofSchema.omit({
  kind: true,
  presentation_report_characters: true,
})
const supportAnchor = z.object({
  url: z.string(),
  body_sha256: digestSchema.optional(),
  quote_sha256: digestSchema.optional(),
  start: z.number().int().nonnegative().optional(),
  end: z.number().int().positive().optional(),
})
const minimalClaimSupport = z.object({
  claim_id: z.number().int().min(1).max(160),
  claim_sha256: digestSchema,
  group_sha256: digestSchema.optional(),
  evidence: z.array(supportAnchor).max(8),
  heading_for: z.number().int().min(1).max(160).optional(),
  scope_note: z.literal(true).optional(),
  scope_candidate: z.literal(true).optional(),
  scope_verification: scopeProofSchema.optional().catch(undefined),
  presentation_note: z.literal(true).optional(),
  presentation_verification: presentationProofSchema.optional().catch(undefined),
  task_replies: z
    .array(z.object({ task_id: z.string().min(1), turn_id: z.string().min(1) }))
    .max(4)
    .optional(),
})
const verificationIds = z.array(z.number().int().min(1).max(160)).max(160)
export const verificationSummarySchema = z
  .object({
    version: z.literal(1),
    eligible_ids: verificationIds.optional(),
    verified_ids: verificationIds.optional(),
    pending_ids: verificationIds.optional(),
    findings: z
      .array(
        z.object({
          claim_id: z.number().int().min(0).max(160),
          message: z.string().min(1).max(1000),
        }),
      )
      .max(1000),
  })
  .superRefine((summary, ctx) => {
    const arrays = [summary.eligible_ids, summary.verified_ids, summary.pending_ids]
    if (arrays.every((value) => value === undefined)) return
    if (arrays.some((value) => value === undefined)) {
      ctx.addIssue({ code: 'custom', message: '核验集合缺失' })
      return
    }
    const eligible = new Set(summary.eligible_ids)
    const verified = new Set(summary.verified_ids)
    const pending = new Set(summary.pending_ids)
    if (
      [...verified].some((id) => pending.has(id) || !eligible.has(id)) ||
      [...pending].some((id) => !eligible.has(id)) ||
      eligible.size !== verified.size + pending.size ||
      [...eligible].some((id) => !verified.has(id) && !pending.has(id))
    ) {
      ctx.addIssue({ code: 'custom', message: '核验集合不一致' })
    }
  })
const reviewIdentity = {
  // Preserve explicit malformed identities so they cannot become legacy omissions.
  research_id: z.string().min(1).nullable().optional().catch(null),
  run_id: z.string().min(1).nullable().optional().catch(null),
  turn_id: z.string().min(1).nullable().optional().catch(null),
  attempt_id: z.string().min(1).nullable().optional().catch(null),
}
const verificationMetadata = {
  ...reviewIdentity,
  revision_advice: revisionAdviceSchema.optional().catch(undefined),
  issue_set: issueSetSchema.optional().catch(undefined),
  revision_progress: revisionProgressSchema.optional().catch(undefined),
  verification_summary: verificationSummarySchema.optional().catch(undefined),
  claim_parser_version: z.number().int().positive().optional().catch(undefined),
  claim_context_version: z.number().int().positive().optional().catch(undefined),
  claim_locations: claimLocations,
  verified_claim_support: z.array(minimalClaimSupport).max(160).optional().catch(undefined),
  rejected_source_support: z.array(minimalClaimSupport).max(160).optional().catch(undefined),
  issue_claim_ids: z.array(z.number().int().min(0).max(160)).max(12).optional().catch(undefined),
}
export const reportReviewSchema = z
  .object({
    ...reviewFeedback,
    ...verificationMetadata,
    status: z.literal('completed'),
    passed: z.literal(true),
    review_strategy: z.never().optional(),
    report_review_summary: z.never().optional(),
    writing_attempt_id: z.string().min(1),
    report_sha256: digestSchema,
    claim_parser_version: z.number().int().positive().optional(),
    claim_context_version: z.number().int().positive().optional(),
    claim_locations: z
      .array(
        z.object({
          start: z.number().int().nonnegative(),
          end: z.number().int().positive(),
          sha256: digestSchema,
          kind: z.string().optional(),
        }),
      )
      .max(160)
      .optional(),
    source_support: z
      .array(
        z.object({
          claim_id: z.number().int().positive(),
          claim_sha256: digestSchema,
          group_sha256: digestSchema.optional(),
          evidence: z.array(supportAnchor).max(8),
          heading_for: z.number().int().min(1).max(160).optional(),
          scope_note: z.literal(true).optional(),
          scope_candidate: z.literal(true).optional(),
          scope_verification: scopeProofSchema.optional().catch(undefined),
          presentation_note: z.literal(true).optional(),
          presentation_verification: presentationProofSchema.optional(),
          task_replies: z
            .array(z.object({ task_id: z.string().min(1), turn_id: z.string().min(1) }))
            .max(4)
            .optional(),
        }),
      )
      .min(1)
      .max(160),
  })
  .superRefine((review, ctx) => {
    for (const [index, support] of review.source_support.entries()) {
      const proof = support.presentation_verification
      if (support.presentation_note || proof) {
        if (
          !support.presentation_note ||
          !proof ||
          proof.report_sha256 !== review.report_sha256 ||
          support.evidence.length ||
          support.task_replies?.length ||
          ![proof.claim_step_sha256, 'validated_review_v1:' + proof.claim_step_sha256].includes(
            proof.claim_receipt_key,
          ) ||
          ![proof.excerpt_step_sha256, 'validated_review_v1:' + proof.excerpt_step_sha256].includes(
            proof.excerpt_receipt_key,
          )
        ) {
          ctx.addIssue({
            code: 'custom',
            path: ['source_support', index],
            message: '报告展示证明与当前报告不匹配',
          })
        }
      }
    }
  })
export type ReportReview = z.infer<typeof reportReviewSchema>
export const lightReviewIssueSchema = z.object({
  category: z.enum(['coverage', 'fact', 'logic', 'citation', 'quality']),
  severity: z.enum(['important', 'general', 'suggestion']),
  problem: z.string().trim().min(1).max(2000),
  suggestion: z.string().trim().min(1).max(2000),
  location: z.string().max(1000).optional().catch(undefined),
  source_refs: z.array(z.number().int().positive()).max(8).optional().catch(undefined),
})
const materialLimitItemSchema = z.object({
  ref: z.number().int().positive(),
  kind: z.enum(['partial', 'not_shown', 'no_body', 'ambiguous_version']),
})
const materialLimitsSchema = z.object({
  version: z.literal(1),
  items: z
    .array(z.unknown())
    .max(10000)
    .transform((items) =>
      [
        ...new Map(
          items.flatMap((item) => {
            const parsed = materialLimitItemSchema.safeParse(item)
            return parsed.success
              ? [[`${parsed.data.ref}:${parsed.data.kind}`, parsed.data] as const]
              : []
          }),
        ).values(),
      ].slice(0, 1000),
    ),
})
export const lightReviewSummarySchema = z
  .object({
    version: z.literal(2),
    status: z.enum(['pending', 'running', 'completed', 'unavailable']),
    report_sha256: digestSchema,
    writing_attempt_id: z
      .string()
      .min(1)
      .refine((value) => !!value.trim()),
    review_attempt_id: z
      .string()
      .min(1)
      .refine((value) => !!value.trim()),
    issues: z.array(lightReviewIssueSchema).max(200).optional(),
    material_limits: materialLimitsSchema.optional().catch(undefined),
    reason: z
      .enum(['review_ownership_unavailable', 'review_result_invalid', 'review_unavailable'])
      .optional()
      .catch(undefined),
  })
  .superRefine((summary, ctx) => {
    if (summary.status === 'completed' && summary.issues === undefined)
      ctx.addIssue({ code: 'custom', message: '审阅意见列表缺失' })
  })
export type LightReviewSummary = z.infer<typeof lightReviewSummarySchema>
const lightReportReviewSchema = z
  .object({
    ...reviewFeedback,
    ...verificationMetadata,
    status: z.literal('completed'),
    passed: z
      .unknown()
      .optional()
      .transform(() => undefined),
    review_strategy: z.literal('light').optional(),
    review_attempt_id: z.string().optional().catch(undefined),
    writing_attempt_id: z.string().min(1),
    report_sha256: digestSchema,
    issues: z.array(z.string()).optional().catch(undefined),
    light_issues: z.array(lightReviewIssueSchema).max(200).optional(),
    report_review_summary: lightReviewSummarySchema.optional(),
  })
  .superRefine((review, ctx) => {
    const summary = review.report_review_summary
    if (
      (!summary && review.review_strategy !== 'light') ||
      (summary
        ? summary.status !== 'completed' ||
          summary.report_sha256 !== review.report_sha256 ||
          summary.writing_attempt_id !== review.writing_attempt_id
        : review.light_issues === undefined)
    )
      ctx.addIssue({ code: 'custom', message: '审阅结果与本稿不一致' })
  })
  .transform((review) => ({
    ...review,
    review_strategy: 'light' as const,
    issues: [],
    revision_advice: undefined,
    revision_progress: undefined,
    verification_summary: undefined,
    claim_locations: undefined,
    verified_claim_support: undefined,
    rejected_source_support: undefined,
    repaired_claim_ids: undefined,
    reused_claim_ids: undefined,
  }))
export type LightReportReview = z.infer<typeof lightReportReviewSchema>
const reportReviewUnavailableSchema = z.object({
  ...reviewIdentity,
  status: z.literal('unavailable'),
  review_strategy: z.literal('light').optional(),
  report_review_summary: lightReviewSummarySchema.optional().catch(undefined),
  revision_advice: revisionAdviceSchema.optional().catch(undefined),
  revision_progress: revisionProgressSchema.optional().catch(undefined),
  writing_attempt_id: z.string().min(1),
  report_sha256: digestSchema,
  error_type: z
    .enum([
      'ReportReviewBudgetError',
      'ReportReviewRequestError',
      'ReportReviewFormatError',
      'unknown',
    ])
    .catch('unknown'),
  diagnostics: z
    .object({
      http_status: z.number().int().min(100).max(599).nullish(),
      budget_kind: z
        .enum([
          'step_attempts',
          'total_requests',
          'logical_steps',
          'format_retries',
          'review_seconds',
        ])
        .optional(),
      timeout: z.enum(['idle', 'no_text', 'attempt', 'round']).optional(),
      reason: z
        .enum(['reasoning_loop', 'timeout', 'connection', 'incomplete'])
        .optional()
        .catch(undefined),
      limit: z.number().int().nonnegative().optional(),
      used: z.number().int().nonnegative().optional(),
      review_requests: z.number().int().nonnegative().optional(),
    })
    .optional()
    .catch(undefined),
})
const unavailableLightReportSchema = z
  .object({
    ...verificationMetadata,
    status: z.unknown().optional(),
    review_strategy: z.literal('light').optional(),
    review_attempt_id: z.string().optional().catch(undefined),
    writing_attempt_id: z.string().min(1),
    report_sha256: digestSchema,
    report_review_summary: z.unknown().optional(),
  })
  .refine(
    (review) => review.review_strategy === 'light' || review.report_review_summary !== undefined,
  )
  .transform((review) => {
    const parsed = lightReviewSummarySchema.safeParse(review.report_review_summary)
    const summary: LightReviewSummary | undefined =
      review.report_review_summary === undefined
        ? undefined
        : parsed.success && parsed.data.status === review.status
          ? parsed.data
          : {
              version: 2,
              status: 'unavailable',
              report_sha256: review.report_sha256,
              writing_attempt_id: review.writing_attempt_id,
              review_attempt_id: parsed.success ? parsed.data.review_attempt_id : '',
              reason: 'review_result_invalid',
            }
    return {
      ...review,
      status: 'unavailable' as const,
      review_strategy: 'light' as const,
      report_review_summary: summary,
      passed: undefined,
      revision_advice: undefined,
      revision_progress: undefined,
      error_type: 'ReportReviewFormatError' as const,
      diagnostics: undefined,
    }
  })
const invalidReportReviewIdentitySchema = z.object({
  ...reviewIdentity,
  writing_attempt_id: z.string().min(1),
  report_sha256: digestSchema,
})
function unavailableReviewIdentity(identity: z.infer<typeof invalidReportReviewIdentitySchema>) {
  return reportReviewUnavailableSchema.parse({
    ...identity,
    status: 'unavailable',
    error_type: 'ReportReviewFormatError',
  })
}
const invalidOwnedReportReviewSchema = invalidReportReviewIdentitySchema
  .extend({ status: z.unknown().optional() })
  .refine(
    (identity) =>
      identity.status !== 'running' &&
      (['research_id', 'run_id', 'turn_id', 'attempt_id'] as const).some(
        (key) => identity[key] !== undefined,
      ),
  )
  .transform(unavailableReviewIdentity)
export const reportReviewResultSchema = z
  .union([
    lightReportReviewSchema,
    reportReviewUnavailableSchema,
    unavailableLightReportSchema,
    reportReviewSchema,
    z.object({
      ...reviewFeedback,
      ...verificationMetadata,
      status: z.literal('completed'),
      passed: z.literal(false),
      revision_failure: z
        .object({
          writing_attempt_id: z.string().min(1),
          diagnostics: z
            .object({
              repair_error_code: z
                .enum([
                  'invalid_claim_edit_format',
                  'claim_edit_targets_changed',
                  'claim_edit_structure_changed',
                  'claim_boundaries_changed',
                  'scope_correction_changed',
                  'unverified_local_changes',
                  'unverified_changes_after_final_target',
                  'invalid_repaired_report',
                  'invalid_claim_repair',
                ])
                .optional()
                .catch(undefined),
            })
            .optional()
            .catch(undefined),
        })
        .optional()
        .catch(undefined),
      writing_attempt_id: z.string().min(1),
      report_sha256: digestSchema,
      issues: z.array(z.string()).min(1).max(12),
    }),
    // An invalid latest decision with a recognizable owner must keep that slot.
    invalidOwnedReportReviewSchema,
  ])
  .transform((review) =>
    (['research_id', 'run_id', 'turn_id', 'attempt_id'] as const).some(
      (key) => review[key] === null,
    )
      ? unavailableReviewIdentity(review)
      : review,
  )
export type ReportReviewResult = z.infer<typeof reportReviewResultSchema>
const reportReviewResultsSchema = z.array(z.unknown()).transform((reviews) =>
  reviews.map((review) => {
    const parsed = reportReviewResultSchema.safeParse(review)
    return parsed.success ? parsed.data : undefined
  }),
)
const reportVersionFieldsSchema = z.object({
  version_id: digestSchema,
  report_sha256: digestSchema,
  parent_report_sha256: digestSchema.nullable(),
  research_id: z.string().min(1),
  run_id: z.string().min(1),
  turn_id: z.string().min(1),
  attempt_id: z.string().min(1),
  writing_attempt_id: z.string().min(1),
  complete: z.literal(true),
  text: z.string().min(1).max(1000000),
  review: reportReviewResultSchema.optional().catch(undefined),
  report_policy_version: z.literal(2).optional().catch(undefined),
  report_review_summary: z.unknown().optional(),
  review_history: reportReviewResultsSchema.optional().catch(undefined),
  source_risk: z.boolean().optional().catch(undefined),
  revision_progress: revisionProgressSchema.optional().catch(undefined),
  retention_reason: z.string().optional(),
})
function normalizeVersionSummary<
  T extends { report_review_summary?: unknown; report_sha256: string; writing_attempt_id: string },
>(version: T): Omit<T, 'report_review_summary'> & { report_review_summary?: LightReviewSummary } {
  const parsed = lightReviewSummarySchema.safeParse(version.report_review_summary)
  const summary: LightReviewSummary | undefined =
    version.report_review_summary === undefined
      ? undefined
      : parsed.success
        ? parsed.data
        : {
            version: 2,
            status: 'unavailable',
            report_sha256: version.report_sha256,
            writing_attempt_id: version.writing_attempt_id,
            review_attempt_id: '',
            reason: 'review_result_invalid',
          }
  const { report_review_summary: _raw, ...owned } = version
  return { ...owned, ...(summary ? { report_review_summary: summary } : {}) }
}
export const reportVersionSchema = reportVersionFieldsSchema.transform(normalizeVersionSummary)
const reportVersionsSchema = z.array(z.unknown()).transform((versions) =>
  versions.flatMap((version) => {
    const parsed = reportVersionSchema.safeParse(version)
    return parsed.success ? [parsed.data] : []
  }),
)
// Native checkpoints retain manuscript identities while the managed archive owns bodies.
const reportVersionReferenceSchema = reportVersionFieldsSchema
  .partial({ text: true })
  .transform(normalizeVersionSummary)
const reportVersionReferencesSchema = z.array(z.unknown()).transform((versions) =>
  versions.flatMap((version) => {
    const parsed = reportVersionReferenceSchema.safeParse(version)
    return parsed.success ? [parsed.data] : []
  }),
)
export type ResearchSource = z.infer<typeof sourceSchema>
export const researchEventSchema = z.object({
  version: z.literal(1),
  id: z.uuid(),
  research_id: z.string().min(1),
  turn_id: z.string().min(1),
  sequence: z.number().int().positive(),
  at: z.iso.datetime({ offset: true }),
  task_id: z.uuid(),
  round: z.number().int().positive(),
  kind: z.enum([
    'delegated',
    'model_started',
    'model_finished',
    'model_failed',
    'tool_started',
    'tool_finished',
    'tool_failed',
    'compression_started',
    'compression_finished',
    'compression_failed',
    'completed',
    'failed',
  ]),
  elapsed_ms: z.number().int().nonnegative(),
  topic: z.string().max(2050).optional(),
  tool: z.enum(['tavily_search', 'load_skill', 'think_tool', 'unknown']).optional(),
  query: z.string().max(1050).optional(),
  sources: z.array(sourceSchema).max(50).optional(),
  source_count: z.number().int().nonnegative().optional(),
  source_audit: z
    .array(
      z.object({
        url: z.string().max(2100),
        decision: z.enum([
          'accepted',
          'out_of_scope',
          'redirect_out_of_scope',
          'redirect_unverified',
          'redirect_limit',
          'source_http_error',
          'source_unverified',
        ]),
        http_status: z.number().int().nullable(),
        retrieval: z.enum(['search', 'specified_url']).optional(),
      }),
    )
    .max(50)
    .optional(),
  source_audit_count: z.number().int().nonnegative().optional(),
  output: z.string().max(8050).optional(),
})
export type ResearchEvent = z.infer<typeof researchEventSchema>
export const eventPageSchema = z.object({
  version: z.literal(1),
  thread_id: z.string(),
  run_id: z.string(),
  research_id: z.string(),
  turn_id: z.string(),
  status: z.enum(['ready', 'missing', 'expired']),
  journal_id: z.uuid().nullable(),
  events: z.array(researchEventSchema).max(100),
  next_sequence: z.number().int().nonnegative(),
  last_sequence: z.number().int().nonnegative(),
  has_more: z.boolean(),
  sealed: z.boolean(),
  gap: z.boolean(),
  reset: z.boolean(),
  unconfirmed_before_sequence: z.number().int().nonnegative().default(0),
})
export type EventPage = z.infer<typeof eventPageSchema>
export const reportEventSchema = z
  .object({
    version: z.literal(1),
    id: z.uuid(),
    thread_id: z.string().min(1),
    run_id: z.string().min(1),
    research_id: z.string().min(1),
    turn_id: z.string().min(1),
    attempt_id: z.string().min(1),
    writing_attempt_id: z.uuid(),
    sequence: z.number().int().positive(),
    at: z.iso.datetime({ offset: true }),
    kind: z.enum(['started', 'delta', 'failed', 'finished']),
    offset: z.number().int().nonnegative(),
    text: z.string().max(4096).optional(),
    sha256: z
      .string()
      .regex(/^[a-f0-9]{64}$/)
      .optional(),
  })
  .refine((event) => event.kind !== 'delta' || !!event.text)
  .refine((event) => event.kind !== 'started' || event.offset === 0)
  .refine((event) => event.kind !== 'finished' || !!event.sha256)
export type ReportEvent = z.infer<typeof reportEventSchema>
export const reportPageSchema = eventPageSchema.extend({
  events: z.array(reportEventSchema).max(100),
})
export type ReportPage = z.infer<typeof reportPageSchema>
export const reportStreamSchema = z.object({
  serverUrl: z.string(),
  threadId: z.string(),
  researchId: z.string(),
  turnId: z.string(),
  runId: z.string(),
  attemptId: z.string(),
  events: z.array(reportEventSchema).max(10000),
  sequence: z.number().int().nonnegative(),
  cursor: z
    .string()
    .max(256)
    .regex(/^(?:-1|\d+-\d+)$/)
    .optional(),
  journalId: z.uuid().optional(),
  gap: z.boolean(),
  sealed: z.boolean(),
  unconfirmedBefore: z.number().int().nonnegative(),
  conflicts: z.array(z.number().int().positive()),
  archived: z.boolean().optional(),
})
export type ReportStream = z.infer<typeof reportStreamSchema>
export const workflowStreamSchema = z.object({
  serverUrl: z.string(),
  threadId: z.string(),
  researchId: z.string(),
  turnId: z.string(),
  runId: z.uuid(),
  attemptId: z.string(),
  events: z.array(workflowNodeEventSchema).max(100),
  sequence: z.number().int().nonnegative(),
  journalId: z.uuid().optional(),
  gap: z.boolean(),
  sealed: z.boolean(),
  unconfirmedBefore: z.number().int().nonnegative(),
  conflicts: z.array(z.number().int().positive()),
})
export type WorkflowStream = z.infer<typeof workflowStreamSchema>
export const workflowEventPageSchema = eventPageSchema.extend({
  attempt_id: z.string(),
  workflow_ref: workflowRefSchema,
  semantic_hash: z.string().regex(/^[a-f0-9]{64}$/),
  events: z.array(workflowNodeEventSchema).max(100),
})
export type WorkflowEventPage = z.infer<typeof workflowEventPageSchema>
export const eventRecoverySchema = z.object({
  serverUrl: z.string(),
  threadId: z.string(),
  researchId: z.string(),
  turnId: z.string(),
  runId: z.string(),
  cursor: z
    .string()
    .max(256)
    .regex(/^(?:-1|\d+-\d+)$/)
    .optional(),
  journalId: z.uuid().optional(),
  sequence: z.number().int().nonnegative().default(0),
  gap: z.boolean().default(false),
  sealed: z.boolean().default(false),
  unconfirmedBefore: z.number().int().nonnegative().default(0),
})
export type EventRecovery = z.infer<typeof eventRecoverySchema>
export const messageSchema = z.object({
  id: z.string(),
  type: z.enum(['human', 'ai']),
  content: z.string(),
  name: z.string().optional(),
})
export const serverRunSchema = z.object({
  run_id: z.string(),
  thread_id: z.string(),
  status: z.enum(['pending', 'running', 'success', 'error', 'timeout', 'interrupted']),
  metadata: z.record(z.string(), z.unknown()).default({}),
})
const taskWorkSchema = z.object({
  elapsed_ms: z.number().int().nonnegative(),
  search_count: z.number().int().nonnegative(),
})
const researchTaskSchema = z.object({
  id: z.uuid(),
  topic: z.string(),
  status: z.enum([
    'pending',
    'running',
    'awaiting_input',
    'completed',
    'failed',
    'receipt_unknown',
  ]),
  question: z.string().nullable(),
  recovery: z.enum(['decision', 'compression']).optional(),
  note: z.string().nullable(),
  queue_status: z.enum(['queued', 'waiting_for_quota']).optional(),
  sources: z.array(sourceSchema),
  source_evidence: z.array(z.object({ url: z.string(), text: z.string() })),
})
export const submissionReceiptSchema = z.object({
  scope: scopeActionSchema.optional(),
  version: z.literal(1),
  configuration: backendConfigSchema.optional(),
  workflow_binding: workflowBindingSchema.optional(),
  usage_summary: usageSummarySchema.optional().catch(undefined),
  research_coverage: researchCoverageSchema.optional().catch(undefined),
  report_versions: reportVersionsSchema.optional().catch(undefined),
  report_selection: reportSelectionSchema.optional().catch(undefined),
  thread_id: z.string(),
  research_id: z.string(),
  turn_id: z.string(),
  attempt_id: z.string(),
  run_id: z.string(),
  event_run_id: z.string(),
  checkpoint_id: z.string().optional(),
  status: z.enum(['accepted', 'completed', 'retryable', 'interrupted', 'blocked', 'rejected']),
  reason: z.string(),
  retry_allowed: z.boolean(),
  tasks: z.array(researchTaskSchema).optional(),
  supervisor_decision_status: z.object({
    version: z.literal(1),
    iteration: z.number().int().positive(),
    reason: z.enum(['supervisor_decision_not_saved', 'request_receipt_unknown']),
  }).optional().catch(undefined),
  task_work: z
    .record(
      z.string(),
      z.object({ previous: taskWorkSchema.optional(), current: taskWorkSchema.optional() }),
    )
    .optional(),
  attempts: z
    .array(
      z.object({
        attempt_id: z.string(),
        run_id: z.string(),
        kind: z.enum(['submit', 'resume', 'review', 'write']),
      }),
    )
    .min(1),
  recovery: z.object({
    allowed: z.boolean(),
    reason: z.string(),
    report_sha256: digestSchema.optional().catch(undefined),
    report_policy_version: z.literal(2).optional(),
    report_action: z
      .enum(['revise_report', 'retry_report_review', 'add_report_evidence'])
      .optional(),
    checkpoint_id: z.string().optional(),
    node: z
      .enum([
        'clarify_with_user',
        'write_research_brief',
        'supervisor_subgraph',
        'final_report_generation',
      ])
      .optional(),
  }),
  run: serverRunSchema.nullable(),
})
export type SubmissionReceipt = z.infer<typeof submissionReceiptSchema>
export const turnSchema = z.object({
  scope: scopeActionSchema.optional(),
  proposal: proposalSchema.optional().catch(undefined),
  proposalDisplay: proposalDisplaySchema.optional().catch(undefined),
  scopeDraft: scopeSelectionSchema.optional().catch(undefined),
  scopeLogs: z.array(scopeLogSchema).optional().catch(undefined),
  id: z.string(),
  text: z.string(),
  submittedAt: z.string(),
  runId: z.string().optional(),
  eventRunId: z.string().optional(),
  submissionVersion: z.literal(1).optional(),
  selection: selectionSchema.optional(),
  workflowRef: workflowRefSchema.optional(),
  expectedTurnId: z.string().nullable().optional(),
  taskId: z.uuid().optional(),
  recoveryRequest: z
    .object({
      id: z.uuid(),
      parentRunId: z.string(),
      checkpointId: z.string(),
      node: z.string(),
      reportSourceUrl: z.string().optional(),
      reportSha256: digestSchema.optional(),
      reportAction: z.string().optional(),
      reportPolicyVersion: z.literal(2).optional(),
    })
    .optional(),
  transport: z.enum(['sending', 'accepted', 'uncertain', 'rejected']),
})
export const liveResearchSchema = z
  .object({
    reportReaderPolicyVersion: z.literal(2).optional(),
    id: z.string(),
    prompt: z.string(),
    createdAt: z.string(),
    config: backendConfigSchema,
    workflow: workflowRevisionSchema.optional(),
    workflowStreams: z.array(workflowStreamSchema).optional().catch(undefined),
    activityLogs: z.array(activityLogSchema).optional().catch(undefined),
    organizedNotes: z.string().nullable().optional(),
    turns: z.array(turnSchema).min(1),
    status: researchStatusSchema,
    phase: researchPhaseSchema,
    messages: z.array(messageSchema),
    brief: z.string(),
    report: z.string(),
    reportReview: reportReviewSchema.optional().catch(undefined),
    reportReviewResult: reportReviewResultSchema.optional().catch(undefined),
    reportReviews: reportReviewResultsSchema.optional().catch(undefined),
    reportVersions: reportVersionsSchema.optional().catch(undefined),
    reportSelection: reportSelectionSchema.optional().catch(undefined),
    selectedReportSha256: digestSchema.optional().catch(undefined),
    selectedReportSource: z.enum(['automatic', 'user']).optional().catch(undefined),
    usageSummary: usageSummarySchema.optional().catch(undefined),
    researchCoverage: researchCoverageSchema.optional().catch(undefined),
    notes: z.array(z.string()),
    sources: z.array(sourceSchema),
    errors: z.array(errorSchema),
    events: z.array(researchEventSchema).default([]),
    // A damaged recovery position must not discard the user's conversation.
    eventRecovery: eventRecoverySchema.optional().catch(undefined),
    reportStreams: z.array(reportStreamSchema).optional().catch(undefined),
    reportIdentity: z
      .object({
        runId: z.string(),
        turnId: z.string(),
        attemptId: z.string(),
        writingAttemptId: z.string(),
      })
      .optional()
      .catch(undefined),
    execution: submissionReceiptSchema.optional().catch(undefined),
    observations: z.array(
      z.object({ at: z.string(), phase: researchPhaseSchema, status: researchStatusSchema }),
    ),
  })
  .transform((research) => ({
    ...research,
    ...(research.researchCoverage?.research_id && research.researchCoverage.research_id !== research.id
      ? { researchCoverage: undefined } : {}),
  }))
export const liveThreadSchema = z.object({
  threadId: z.string(),
  serverUrl: z.string(),
  researches: z.array(liveResearchSchema),
  selection: selectionSchema.optional(),
  workflow: workflowRevisionSchema.optional(),
})
export type BackendConfig = z.infer<typeof backendConfigSchema>
export type LiveResearch = z.infer<typeof liveResearchSchema>
export type LiveThread = z.infer<typeof liveThreadSchema>
export type LiveTurn = z.infer<typeof turnSchema>

// Deliberately ignore raw tool traces and provider errors from native API payloads.
export const graphValuesSchema = z.object({
  scoping: proposalSchema.nullish(),
  scoping_display: proposalDisplaySchema.nullish().catch(undefined),
  workflow_binding: workflowBindingSchema.optional(),
  organized_notes: z.string().nullable().optional(),
  active_research_id: z.string().optional(),
  active_turn_id: z.string().optional(),
  report_research_id: z.string().optional(),
  report_run_id: z.string().optional(),
  report_turn_id: z.string().optional(),
  report_attempt_id: z.string().optional(),
  report_writing_attempt_id: z.string().optional(),
  research_status: researchStatusSchema.optional(),
  research_phase: researchPhaseSchema.optional(),
  effective_config: backendConfigSchema.optional(),
  report_versions: reportVersionReferencesSchema.optional().catch(undefined),
  report_selection: reportSelectionSchema.optional().catch(undefined),
  usage_summary: usageSummarySchema.optional().catch(undefined),
  research_coverage: researchCoverageSchema.optional().catch(undefined),
  research_brief: z.string().nullish(),
  final_report: z.string().optional(),
  // Keep invalid terminal slots rather than falling back to older decisions.
  report_reviews: reportReviewResultsSchema.optional().catch(undefined),
  notes: z.array(z.string()).optional(),
  sources: z.array(sourceSchema).optional(),
  research_errors: z.array(errorSchema).optional(),
  // Unknown event versions must not prevent report/status recovery.
  research_events: z
    .array(z.unknown())
    .transform((events) =>
      events.flatMap((event) => {
        const parsed = researchEventSchema.safeParse(event)
        return parsed.success ? [parsed.data] : []
      }),
    )
    .optional(),
  messages: z
    .array(
      z.object({
        id: z.string().nullish(),
        type: z.string(),
        content: z.unknown(),
        name: z.string().nullish(),
      }),
    )
    .optional(),
})
export type GraphValues = z.infer<typeof graphValuesSchema>
