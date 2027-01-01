import { z } from 'zod'
import type { LiveResearch, LiveTurn } from './liveSchema'
import type { NodeEvent } from './schema'

const id = z.string().regex(/^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$/)
const text = z.string().trim().min(1).max(500)
const identity = z.string().min(1).max(128)
const url = z
  .url({ protocol: /^https?$/ })
  .max(2048)
  .refine((value) => {
    if (!URL.canParse(value)) return false
    const u = new URL(value)
    return !u.username && !u.password && !/[\\\s]/.test(value)
  })
const unique = (values: string[]) =>
  new Set(values.map((v) => v.toLowerCase())).size === values.length
export const scopeSelectionSchema = z.strictObject({
  objects: z.record(id, id).refine((v) => Object.keys(v).length <= 16),
  direction_ids: z.array(id).max(32).refine(unique),
  custom_directions: z.array(text).max(32).refine(unique),
})
export type ScopeSelection = z.infer<typeof scopeSelectionSchema>
export const scopeActionSchema = z.discriminatedUnion('action', [
  z.strictObject({ version: z.literal(1), action: z.literal('start') }),
  z.strictObject({
    version: z.literal(1),
    action: z.enum(['switch', 'revise', 'confirm']),
    base_turn_id: identity,
    selection: scopeSelectionSchema,
  }),
])
export type ScopeAction = z.infer<typeof scopeActionSchema>
const candidate = z.strictObject({
  id,
  name: text,
  description: text,
  source_ids: z.array(id).min(1).max(16).refine(unique),
})
const subject = z.strictObject({
  slot: id,
  name: text,
  selected: id.nullable(),
  status: z.enum(['identified', 'recommended', 'missing']),
  candidates: z.array(candidate).max(8),
})
const source = z.strictObject({ id, title: text, url, via: z.enum(['user', 'search', 'read']) })
export const proposalSchema = z
  .strictObject({
    version: z.literal(1),
    research_id: identity,
    proposal_turn_id: identity,
    status: z.enum(['needs_input', 'ready', 'confirmed']),
    objects: z.array(subject).max(16),
    sources: z.array(source).max(32),
    directions: z.array(z.strictObject({ id, title: text, checked: z.boolean() })).max(32),
    notice: text.nullish(),
    excluded: z.array(text).max(32).optional(),
    draft: scopeSelectionSchema.nullish(),
    confirmed_scope: z
      .strictObject({
        turn_id: identity,
        objects: z
          .array(z.strictObject({ slot: id, id, name: text, urls: z.array(url).max(16) }))
          .max(16),
        directions: z.array(text).max(32),
        custom_directions: z.array(text).max(32),
        excluded: z.array(text).max(64),
      })
      .nullish(),
  })
  .refine(
    (p) =>
      (p.status === 'confirmed') === !!p.confirmed_scope &&
      (p.status === 'needs_input' || p.directions.length > 0) &&
      unique(p.objects.map((o) => o.slot)) &&
      unique(p.sources.map((s) => s.id)) &&
      unique(p.objects.flatMap((o) => o.candidates.map((c) => c.id))) &&
      unique(p.directions.map((d) => d.id)) &&
      unique(p.directions.map((d) => d.title)) &&
      p.objects.every(
        (o) =>
          (o.status === 'missing'
            ? p.status === 'needs_input' && !o.selected
            : o.candidates.some((c) => c.id === o.selected)) &&
          o.candidates.every((c) => c.source_ids.every((i) => p.sources.some((s) => s.id === i))),
      ),
  )
export type Proposal = z.infer<typeof proposalSchema>

export const proposalDisplaySchema = z.strictObject({
  version: z.literal(1),
  research_id: identity,
  proposal_turn_id: identity,
  questions: z.array(z.strictObject({
    id, title: text, text,
    origin: z.enum(['explicit', 'recommended', 'optional']),
    default_checked: z.boolean(),
    object_ids: z.array(id).max(16).refine(unique),
    conditions: z.array(z.strictObject({ text, object_ids: z.array(id).max(16).refine(unique) })).max(32),
  })).max(32),
}).refine((value) => unique(value.questions.map((q) => q.id)))
export type ProposalDisplay = z.infer<typeof proposalDisplaySchema>

export function displayFor(proposal: Proposal, display?: ProposalDisplay | null) {
  if (!display || display.research_id !== proposal.research_id ||
      display.proposal_turn_id !== proposal.proposal_turn_id ||
      display.questions.length !== proposal.directions.length ||
      display.questions.some((q, index) => q.id !== proposal.directions[index]?.id ||
        q.title !== proposal.directions[index]?.title ||
        q.object_ids.some((id) => !proposal.objects.some((o) => o.selected === id)))) return undefined
  return display
}

export function proposalGenerationFailed(turn?: LiveTurn) {
  if (turn?.proposal?.status !== 'needs_input') return false
  const log = turn.scopeLogs?.find((item) => item.runId === turn.runId)
  const last = log?.events.at(-1)
  return (
    last?.turn_id === turn.id &&
    last.research_id === turn.proposal.research_id &&
    last.run_id === turn.runId &&
    last.kind === 'limited' &&
    last.reason === 'generation'
  )
}

export function choices(turn: LiveTurn): ScopeSelection {
  const p = turn.proposal!
  return (
    turn.scopeDraft ??
    p.draft ?? {
      objects: Object.fromEntries(
        p.objects.flatMap((o) => (o.selected ? [[o.slot, o.selected]] : [])),
      ),
      direction_ids: p.directions.filter((d) => d.checked).map((d) => d.id),
      custom_directions: [],
    }
  )
}

export const scopingEventSchema = z.strictObject({
  id: z.uuid(),
  version: z.literal(1),
  sequence: z.number().int().positive(),
  thread_id: identity,
  run_id: identity,
  research_id: identity,
  turn_id: identity,
  at: z.iso.datetime({ offset: true }),
  kind: z.enum(['started', 'query', 'hit', 'read', 'completed', 'limited', 'ready']),
  attempts: z.number().int().min(0).max(6).optional(),
  url: url.optional(),
  query: z.string().max(120).optional(),
  reason: z.enum(['generation', 'deadline', 'unavailable', 'transient']).optional(),
})
export type ScopingEvent = z.infer<typeof scopingEventSchema>
export const scopeLogSchema = z.object({
  runId: identity,
  events: z.array(scopingEventSchema),
  gap: z.boolean(),
  sequence: z.number().int().nonnegative(),
  journalId: z.uuid().optional(),
  sealed: z.boolean(),
})
export type ScopeLog = z.infer<typeof scopeLogSchema>
const labels = {
  started: '开始预研',
  query: '搜索',
  hit: '搜索命中',
  read: '已读正文',
  completed: '操作完成',
  limited: '预研受限',
  ready: '提案就绪',
}

export function scopeTimeline(run: LiveResearch): NodeEvent[] {
  return run.turns.flatMap((turn, index) =>
    (turn.scopeLogs ?? []).flatMap((log) => {
      const current =
        index === run.turns.length - 1 &&
        log.runId === (run.execution?.run_id ?? turn.runId) &&
        !log.gap &&
        !log.sealed &&
        run.status === 'running' &&
        (!run.execution || run.execution.status === 'accepted')
      const rows = log.events
        .filter((e) => e.research_id === run.id && e.turn_id === turn.id && e.run_id === log.runId)
        .map((e): NodeEvent => [
          new Date(e.at).toLocaleTimeString('zh-CN', { hour12: false }),
          '第 ' + (index + 1) + ' 次提交 · ' + labels[e.kind],
          e.query ?? e.url ?? (e.attempts ? e.attempts + ' 次尝试' : '澄清需求'),
          { source: 'scope', event: e, turn: index + 1, current },
        ])
      if (log.gap)
        rows.push(['—', '第 ' + (index + 1) + ' 次提交', '预研记录不完整', { source: 'gap' }])
      return rows
    }),
  )
}
