import { z } from 'zod'

const publicText = z.string().min(1).max(2000)
const publicId = z.string().min(1).max(200)
export const publicResearchUrl = z
  .string()
  .min(1)
  .max(4096)
  .refine((value) => {
    try {
      const url = new URL(value)
      const host = url.hostname.toLowerCase()
      return (
        ['http:', 'https:'].includes(url.protocol) &&
        !url.username &&
        !url.password &&
        !/^(?:localhost|.*\.localhost|127\.|10\.|192\.168\.|0\.|169\.254\.|\[?::1\]?$)/.test(
          host,
        ) &&
        !/^172\.(?:1[6-9]|2\d|3[01])\./.test(host) &&
        ![...url.searchParams.keys()].some((key) =>
          /(?:token|password|passwd|secret|credential|authorization|api[-_]?key|signature)/i.test(
            key,
          ),
        )
      )
    } catch {
      return false
    }
  })

export const explanationKinds = [
  'pending',
  'missing_condition',
  'scope_difference',
  'conflicting_evidence',
  'required_page_missing',
  'required_page_partial',
  'task_incomplete',
  'budget_limited',
  'detail_unavailable',
] as const
export const explanationFocuses = [
  'native_capability',
  'integration_capability',
  'applicable_version',
  'necessary_condition',
  'comparable_benchmark',
  'time_scope',
  'region_scope',
] as const
export const explanationSubjects = [
  'subagent',
  'parallel_workspace',
  'orchestration',
  'benchmark',
  'group_booking',
  'opening_hours',
  'holiday_hours',
  'fees',
  'accessibility',
] as const
export const explanationRoles = [
  'capability_table',
  'integration_guide',
  'native_feature_list',
  'official_document',
  'comparison',
  'required_page',
  'terms',
  'schedule',
  'quote',
] as const
const publicLabel = publicText.refine((value) => !/[<>\u0000-\u001f]/.test(value))
const explanationItemSchema = z.object({
  direction_id: publicId.optional(),
  object_id: publicId.optional(),
  object_label: publicLabel.optional(),
  dimension: publicLabel,
  kind: z.enum(explanationKinds),
  focus: z.enum(explanationFocuses).optional().catch(undefined),
  subject: z.enum(explanationSubjects).optional().catch(undefined),
  budget: z.enum(['query', 'summary', 'supervisor']).optional().catch(undefined),
  evidence: z
    .array(z.unknown())
    .max(100)
    .transform((items) =>
      items
        .flatMap((item) => {
          const parsed = z
            .object({ role: z.enum(explanationRoles), url: publicResearchUrl })
            .safeParse(item)
          return parsed.success ? [parsed.data] : []
        })
        .slice(0, 4),
    )
    .default([]),
})
const explanationSchema = z.object({
  version: z.literal(1),
  items: z
    .array(z.unknown())
    .max(10000)
    .transform((items) =>
      items.flatMap((item) => {
        const parsed = explanationItemSchema.safeParse(item)
        return parsed.success ? [parsed.data] : []
      }),
    ),
  omitted_count: z.number().int().nonnegative().optional().catch(undefined),
})

// Only the public projection belongs in browser storage. Evidence bodies,
// judgments, prompts and task replies remain on the server.
export const researchCoverageSchema = z
  .object({
    version: z.literal(1),
    details_version: z.literal(1),
    research_id: publicId.optional(),
    complete: z.boolean(),
    source_count: z.number().int().nonnegative(),
    directions: z
      .array(
        z.object({
          id: publicId,
          text: publicText,
          status: z.enum(['pending', 'limited', 'confirmed']),
          confirmed: z.boolean(),
          object_ids: z.array(publicId).max(160),
          object_labels: z.record(publicId, publicLabel).optional().catch(undefined),
          object_source_urls: z
            .record(publicId, z.array(publicResearchUrl).max(10000))
            .optional()
            .catch(undefined),
          dimensions: z.array(publicText).max(160),
          source_urls: z.array(publicResearchUrl).max(10000),
          gaps: z.array(publicText).max(1000),
          conflicts: z.array(publicText).max(1000),
        }),
      )
      .max(160),
    required_pages_missing: z.array(publicResearchUrl).max(1000),
    explanation: explanationSchema.optional().catch(undefined),
    settled_round: z.number().int().nonnegative().optional().catch(undefined),
    observation_count: z.number().int().nonnegative().optional().catch(undefined),
  })
  .transform((coverage) => {
    coverage = {
      ...coverage,
      directions: coverage.directions.map((direction) => ({
        ...direction,
        gaps: direction.gaps.length ? ['该方向仍有必要事项尚未确认。'] : [],
        conflicts: direction.conflicts.length ? ['该方向仍有未消解的资料分歧。'] : [],
        ...(direction.object_labels
          ? {
              object_labels: Object.fromEntries(
                Object.entries(direction.object_labels).filter(([id]) =>
                  direction.object_ids.includes(id),
                ),
              ),
            }
          : {}),
        ...(direction.object_source_urls
          ? {
              object_source_urls: Object.fromEntries(
                Object.entries(direction.object_source_urls)
                  .filter(([id]) => direction.object_ids.includes(id))
                  .map(([id, urls]) => [
                    id,
                    urls.filter((url) => direction.source_urls.includes(url)),
                  ]),
              ),
            }
          : {}),
      })),
    }
    if (!coverage.explanation) return coverage
    const directions = new Map(coverage.directions.map((direction) => [direction.id, direction]))
    const items = coverage.explanation.items.flatMap((item) => {
      const direction = item.direction_id ? directions.get(item.direction_id) : undefined
      if (item.direction_id && (!direction || direction.confirmed)) return []
      if (
        !direction &&
        !['task_incomplete', 'budget_limited', 'detail_unavailable'].includes(item.kind)
      )
        return []
      if (item.object_id && (!direction || !direction.object_ids.includes(item.object_id)))
        return []
      if (item.object_label && !item.object_id) return []
      if (
        item.object_id &&
        (!direction?.object_labels?.[item.object_id] ||
          item.object_label !== direction.object_labels[item.object_id])
      )
        return []
      if (
        direction &&
        item.dimension !== direction.text &&
        !direction.dimensions.includes(item.dimension)
      )
        return []
      const sources = new Set(
        item.object_id && direction?.object_source_urls
          ? (direction.object_source_urls[item.object_id] ?? [])
          : (direction?.source_urls ?? []),
      )
      const missing = new Set(coverage.required_pages_missing)
      const evidence = item.evidence.filter(
        (link) =>
          sources.has(link.url) ||
          (['required_page_missing', 'required_page_partial'].includes(item.kind) &&
            link.role === 'required_page' &&
            missing.has(link.url)),
      )
      return [{ ...item, evidence }]
    })
    const unique = new Map<string, (typeof items)[number]>()
    for (const item of items) {
      const key = JSON.stringify([
        item.direction_id,
        item.object_id,
        item.dimension,
        item.kind,
        item.focus,
        item.subject,
        item.budget,
      ])
      const previous = unique.get(key)
      unique.set(
        key,
        previous
          ? {
              ...previous,
              evidence: [
                ...new Map(
                  [...previous.evidence, ...item.evidence].map((link) => [
                    `${link.role}:${link.url}`,
                    link,
                  ]),
                ).values(),
              ].slice(0, 4),
            }
          : item,
      )
    }
    const omitted = (coverage.explanation.omitted_count ?? 0) + Math.max(0, unique.size - 256)
    return {
      ...coverage,
      explanation: {
        ...coverage.explanation,
        ...(omitted ? { omitted_count: omitted } : {}),
        items: [...unique.values()].slice(0, 256).map((item) => {
          if (
            item.kind === 'scope_difference' &&
            (new Set(item.evidence.map((link) => link.url)).size < 2 ||
              new Set(item.evidence.map((link) => link.role)).size < 2)
          ) {
            return {
              ...item,
              kind: 'detail_unavailable' as const,
              focus: undefined,
              subject: undefined,
            }
          }
          return item
        }),
      },
    }
  })
  .superRefine((coverage, ctx) => {
    if (
      new Set(coverage.directions.map((direction) => direction.id)).size !==
      coverage.directions.length
    )
      ctx.addIssue({ code: 'custom', message: '研究方向身份重复' })
    for (const direction of coverage.directions) {
      if (
        direction.confirmed !== (direction.status === 'confirmed') ||
        (direction.confirmed && (direction.gaps.length || direction.conflicts.length))
      )
        ctx.addIssue({ code: 'custom', message: '研究方向状态不一致' })
    }
    if (
      coverage.complete &&
      (!coverage.directions.length ||
        coverage.required_pages_missing.length ||
        coverage.directions.some((direction) => !direction.confirmed))
    )
      ctx.addIssue({ code: 'custom', message: '研究覆盖尚未完整确认' })
  })

export type ResearchCoverage = z.infer<typeof researchCoverageSchema>
export type ResearchExplanation = z.infer<typeof explanationItemSchema>
export function mergeResearchCoverage(
  previous: ResearchCoverage | undefined,
  incoming: ResearchCoverage | undefined,
  researchId: string,
): ResearchCoverage | undefined {
  if (!incoming || (incoming.research_id !== undefined && incoming.research_id !== researchId))
    return undefined
  if (!previous || (previous.research_id !== undefined && previous.research_id !== researchId))
    return incoming
  if (previous.settled_round !== undefined) {
    if (incoming.settled_round === undefined || incoming.settled_round < previous.settled_round)
      return previous
    if (
      incoming.settled_round === previous.settled_round &&
      (incoming.observation_count ?? 0) < (previous.observation_count ?? 0)
    )
      return previous
  }
  return incoming
}
export const coverageStatusLabels = {
  pending: '待判断',
  limited: '存在缺口',
  confirmed: '已确认',
}
