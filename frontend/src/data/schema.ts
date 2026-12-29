import { z } from 'zod'
import { liveThreadSchema, type LiveResearch, type ResearchEvent } from './liveSchema'
import type { ActivityEvent } from './activityEvents'
import type { ScopingEvent } from './scoping'
import type { WorkflowNodeEvent } from './workflowSchema'

export const modelSchema = z.enum(['qwen', 'deepseek', 'gpt4o'])
export const skillSchema = z.enum([
  'auto',
  'product-comparison',
  'academic-research',
  'news-timeline',
  'people-research',
])
export const stageSchema = z.enum(['clarify', 'research', 'writing', 'complete'])
const configSchema = z.object({ model: modelSchema, skill: skillSchema })
const researcherSchema = z.object({
  id: z.string(),
  title: z.string(),
  shortTitle: z.string(),
  task: z.string(),
  icon: z.string(),
})
const runSchema = z.object({
  id: z.string(),
  prompt: z.string(),
  config: configSchema,
  stage: stageSchema,
  kind: z.enum(['example', 'custom']),
  researchers: z.array(researcherSchema).min(1),
})
const threadSchema = z
  .object({
    id: z.string(),
    title: z.string(),
    titleEdited: z.boolean().optional(),
    draft: z.string(),
    runs: z.array(runSchema),
    selectedRunId: z.string().nullable(),
    source: z.enum(['mock', 'live']).optional(),
    live: liveThreadSchema.optional(),
  })
  .refine((thread) => thread.source !== 'live' || !!thread.live, {
    message: 'A live thread must include its server mapping.',
  })
export const workspaceSchema = z.object({
  version: z.literal(1),
  threads: z.array(threadSchema).min(1),
  activeThreadId: z.string(),
  config: configSchema,
  theme: z.enum(['system', 'light', 'dark']),
  graphOpen: z.boolean(),
  inspectorOpen: z.boolean(),
  inspectorTab: z.enum(['overview', 'io', 'events']),
  selectedNode: z.string(),
})
export type Config = z.infer<typeof configSchema>
export type ModelId = Config['model']
export type SkillId = Config['skill']
export type Run = z.infer<typeof runSchema>
export type Researcher = z.infer<typeof researcherSchema>
export type Thread = z.infer<typeof threadSchema>
export type Workspace = z.infer<typeof workspaceSchema>
export type InspectorTab = Workspace['inspectorTab']
export type NodeStatus = 'pending' | 'waiting' | 'running' | 'completed' | 'failed' | 'partial'
// Simulations only have a display time. Live rows retain the typed event until the inspector
// groups them, so neither timestamps nor call identity need to be inferred from localized text.
type EventContext =
  | { source: 'research'; event: ResearchEvent }
  | { source: 'activity'; event: ActivityEvent; current: boolean; execution?: string }
  | { source: 'scope'; event: ScopingEvent; turn: number; current: boolean }
  | { source: 'workflow'; event: WorkflowNodeEvent }
  | { source: 'observation'; event: LiveResearch['observations'][number] }
  | { source: 'http'; event: { at: string; status?: number; interrupted: boolean } }
  | { source: 'gap' }
export type NodeEvent = [time: string, title: string, detail: string, context?: EventContext]

export interface NodeDetail {
  id: string
  title: string
  shortTitle: string
  icon: string
  path: string
  backendId: string
  status: NodeStatus
  caption: string
  description: string
  duration: string
  elapsedMs?: number
  previousElapsedMs?: number
  countLabel: string
  count: string
  tool: string
  query: string
  input: string
  output: string
  events: NodeEvent[]
  notice?: string
  researcher: boolean
  modelRole?: string
}
