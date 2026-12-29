import { z } from 'zod'

const publicText = z.string().min(1).max(2000)
const publicId = z.string().min(1).max(200)
const publicUrl = z
  .string()
  .min(1)
  .max(4096)
  .refine((value) => {
    try {
      const url = new URL(value)
      return ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password
    } catch {
      return false
    }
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
          dimensions: z.array(publicText).max(160),
          source_urls: z.array(publicUrl).max(10000),
          gaps: z.array(publicText).max(1000),
          conflicts: z.array(publicText).max(1000),
        }),
      )
      .max(160),
    required_pages_missing: z.array(publicUrl).max(1000),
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
export const coverageStatusLabels = {
  pending: '待判断',
  limited: '存在缺口',
  confirmed: '已确认',
}
