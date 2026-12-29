import { z } from 'zod'

export const budgetProfileIdSchema = z.enum(['quick', 'standard', 'deep'])
export const budgetProfileSchema = z.object({
  version: z.literal(1),
  id: budgetProfileIdSchema,
  label: z.string(),
  query_limit: z.number().int().positive(),
  summary_limit: z.number().int().positive(),
  supervisor_limit: z.number().int().positive(),
  source_target: z.number().int().positive(),
  first_delegations: z.number().int().positive().optional(),
  stage_query_limits: z.array(z.number().int().nonnegative()).optional(),
  supervisor_context_chars: z.number().int().positive().optional(),
  writing_context_chars: z.number().int().positive().optional(),
})
export const effectiveBudgetSchema = budgetProfileSchema.omit({ id: true, label: true }).extend({
  profile: budgetProfileIdSchema,
  label: z.string().optional(),
  pricing_version: z.string().nullish(),
})
const count = z.number().int().nonnegative()
const token = count.nullable()
const totalsSchema = z.object({
  model_requests: count,
  search_requests: count,
  new_queries: count,
  retries: count,
  corrections: count,
  fallbacks: count,
  local_reuse: count,
  original_reads: count,
  failed_requests: count,
  unknown_requests: count,
  input_tokens: token,
  output_tokens: token,
  total_tokens: token,
  cache_read_tokens: token,
  reasoning_tokens: token,
})
const quota = z.object({ used: count, reserved: count, remaining: count })
const amount = z.object({
  currency: z.string().min(1),
  amount: z.string().regex(/^\d+(?:\.\d+)?$/),
  requests: count,
})
const costs = z.object({
  actual: z.array(amount),
  estimated: z.array(amount.extend({ rate_versions: z.array(z.string()) })),
  unknown_requests: count,
})
export const usageSummarySchema = z.object({
  version: z.literal(1),
  as_of: count,
  research_id: z.string().min(1),
  run_id: z.string().min(1),
  budget: z
    .object({
      version: z.literal(1),
      profile: budgetProfileIdSchema,
      stage: z.union([z.string(), count]),
      query_limit: count,
      summary_limit: count,
      supervisor_limit: count,
      source_target: count,
      queries: quota,
      summaries: quota,
      supervisor: quota,
      reason: z.string().nullable(),
    })
    .nullable(),
  run_totals: totalsSchema,
  research_totals: totalsSchema,
  by_stage: z.array(z.object({ phase: z.string(), operation: z.string(), totals: totalsSchema })),
  coverage: z.object({
    complete: z.boolean(),
    requests_observed: count,
    token_complete_requests: count,
    token_incomplete_requests: count,
    unknown_dispatches: count,
    hidden_retry_requests: count,
  }),
  costs: z.object({ run: costs, research: costs }),
})
export type UsageSummary = z.infer<typeof usageSummarySchema>
export const budgetLabels = { quick: '快速', standard: '标准', deep: '深度' }

/** A receipt is a snapshot; replayed activity frames never add to its totals. */
export function mergeUsageSummary(
  current: UsageSummary | undefined,
  incoming: UsageSummary | undefined,
  researchId: string,
  runId: string,
) {
  const valid = (summary: UsageSummary | undefined) =>
    !!summary && summary.research_id === researchId && summary.run_id === runId
  if (!valid(incoming)) return valid(current) ? current : undefined
  if (valid(current) && current!.as_of > incoming!.as_of) return current
  return incoming
}
