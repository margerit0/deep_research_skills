import type { LiveResearch, LiveThread, ReportEvent, ReportStream } from './liveSchema'

export function reportScope(
  thread: LiveThread,
  research: LiveResearch,
  runId?: string,
): ReportStream {
  const turn = research.turns.at(-1)!
  const reportRunId = runId ?? turn.runId!
  return {
    serverUrl: thread.serverUrl,
    threadId: thread.threadId,
    researchId: research.id,
    turnId: turn.id,
    runId: reportRunId,
    attemptId:
      research.execution?.attempts.find((attempt) => attempt.run_id === reportRunId)?.attempt_id ??
      (research.execution && research.execution.run_id === reportRunId
        ? research.execution.attempt_id
        : reportRunId),
    events: [],
    sequence: 0,
    gap: false,
    sealed: false,
    unconfirmedBefore: 0,
    conflicts: [],
  }
}

export function sameReportScope(a: ReportStream, b: ReportStream) {
  return (
    a.serverUrl === b.serverUrl &&
    a.threadId === b.threadId &&
    a.researchId === b.researchId &&
    a.turnId === b.turnId &&
    a.runId === b.runId &&
    a.attemptId === b.attemptId
  )
}

export function savedReportStream(thread: LiveThread, research: LiveResearch, runId?: string) {
  const scope = reportScope(thread, research, runId)
  return research.reportStreams
    ?.slice()
    .reverse()
    .find((stream) => !stream.archived && sameReportScope(stream, scope))
}

export function ownsReportEvent(scope: ReportStream, event: ReportEvent) {
  return (
    event.thread_id === scope.threadId &&
    event.run_id === scope.runId &&
    event.research_id === scope.researchId &&
    event.turn_id === scope.turnId &&
    event.attempt_id === scope.attemptId
  )
}

export type ReportReplay = {
  journalId?: string
  sequence: number
  gap: boolean
  sealed: boolean
  reset?: boolean
  unconfirmedBefore: number
}

export function mergeReportEvents(
  thread: LiveThread,
  research: LiveResearch,
  incoming: ReportEvent[],
  cursor?: string,
  replay?: ReportReplay,
  runId?: string,
): ReportStream[] {
  const scope = reportScope(thread, research, runId)
  if (incoming.some((event) => !ownsReportEvent(scope, event))) return research.reportStreams ?? []
  const saved = savedReportStream(thread, research, runId)
  const replaced = !!saved && !!replay?.reset && saved.journalId !== replay.journalId
  const stream = { ...(replaced ? scope : (saved ?? scope)) }
  const first = incoming[0]
  const append =
    incoming.length === 1 &&
    ownsReportEvent(scope, first) &&
    first.sequence === stream.events.length + 1 &&
    stream.events.length < 10000 &&
    stream.events.every((event, i) => event.sequence === i + 1 && event.id !== first.id)
  if (append) {
    stream.events = [...stream.events, first]
  } else if (incoming.length) {
    const events = new Map(stream.events.map((event) => [event.sequence, event]))
    const ids = new Map(stream.events.map((event) => [event.id, event]))
    const conflicts = new Set(stream.conflicts)
    for (const event of incoming) {
      if (!ownsReportEvent(scope, event)) continue
      const previous = events.get(event.sequence) ?? ids.get(event.id)
      if (previous && JSON.stringify(previous) !== JSON.stringify(event)) {
        conflicts.add(Math.min(previous.sequence, event.sequence))
      } else if (!previous && events.size < 10000) {
        events.set(event.sequence, event)
        ids.set(event.id, event)
      }
    }
    const ordered = [...events.values()].sort((a, b) => a.sequence - b.sequence)
    if (ordered.length !== stream.events.length || ordered.some((e, i) => e !== stream.events[i]))
      stream.events = ordered
    if (conflicts.size !== stream.conflicts.length) stream.conflicts = [...conflicts]
  }
  if (cursor !== undefined) stream.cursor = cursor
  if (replay) {
    stream.sequence = replay.reset ? replay.sequence : Math.max(stream.sequence, replay.sequence)
    stream.journalId = replay.journalId
    stream.gap ||= replay.gap
    stream.sealed = replay.sealed
    stream.unconfirmedBefore = Math.max(stream.unconfirmedBefore, replay.unconfirmedBefore)
  }
  const history = research.reportStreams ?? []
  if (!saved) return [...history, stream]
  if (replaced)
    return [...history.map((item) => (item === saved ? { ...item, archived: true } : item)), stream]
  if (
    stream.events === saved.events &&
    stream.conflicts === saved.conflicts &&
    stream.sequence === saved.sequence &&
    stream.journalId === saved.journalId &&
    stream.sealed === saved.sealed &&
    stream.gap === saved.gap &&
    stream.unconfirmedBefore === saved.unconfirmedBefore &&
    stream.cursor === saved.cursor
  )
    return history
  if (append && !replay) extendCachedDraft(saved, stream, first)
  return history.map((item) => (item === saved ? stream : item))
}

export type WritingDraft = {
  id: string
  runId: string
  attemptId: string
  text: string
  offset: number
  state: 'writing' | 'finished' | 'failed' | 'unconfirmed'
  sequence: number
  sha256?: string
  failedAfterFinish?: boolean
}

// Only immutable streams are cached. A reset, conflict, gap or replacement
// always goes through the full continuity and ownership checks again.
const draftCache = new WeakMap<ReportStream, WritingDraft[]>()
const encoder = new TextEncoder()

function extendCachedDraft(saved: ReportStream, stream: ReportStream, event: ReportEvent) {
  const drafts = draftCache.get(saved)
  const last = drafts?.at(-1)
  if (
    !drafts ||
    !last ||
    last.state !== 'writing' ||
    event.kind !== 'delta' ||
    event.writing_attempt_id !== last.id ||
    event.offset !== last.offset ||
    event.sequence !== last.sequence + 1 ||
    stream.conflicts.length
  )
    return
  draftCache.set(stream, [
    ...drafts.slice(0, -1),
    {
      ...last,
      text: last.text + event.text!,
      offset: last.offset + encoder.encode(event.text!).length,
      sequence: event.sequence,
    },
  ])
}

export function writingDrafts(stream: ReportStream): WritingDraft[] {
  const cached = draftCache.get(stream)
  if (cached) return cached
  const drafts: WritingDraft[] = []
  let expected = 1
  let current: WritingDraft | undefined
  for (const event of stream.events) {
    // Never concatenate past a missing/conflicting event, even if SSE arrived later.
    if (
      !ownsReportEvent(stream, event) ||
      event.sequence !== expected ||
      stream.conflicts.includes(event.sequence)
    ) {
      if (current && (current.state === 'writing' || stream.conflicts.includes(event.sequence)))
        current.state = 'unconfirmed'
      break
    }
    expected++
    if (event.kind === 'started') {
      if (current?.state === 'writing') current.state = 'unconfirmed'
      current = {
        id: event.writing_attempt_id,
        runId: event.run_id,
        attemptId: event.attempt_id,
        text: '',
        offset: 0,
        state: 'writing',
        sequence: event.sequence,
      }
      drafts.push(current)
    } else {
      // Older servers reused the writing channel for a later review failure.
      // Keep the successful writing boundary; delivery still verifies its hash
      // and requires the matching review before accepting this legacy sequence.
      if (
        current?.state === 'finished' &&
        event.kind === 'failed' &&
        current.id === event.writing_attempt_id &&
        event.offset === current.offset
      ) {
        current.failedAfterFinish = true
        current.sequence = event.sequence
        continue
      }
      if (
        !current ||
        current.id !== event.writing_attempt_id ||
        event.offset !== current.offset ||
        current.state !== 'writing'
      ) {
        if (current) current.state = 'unconfirmed'
        break
      }
      current.sequence = event.sequence
      if (event.kind === 'delta') {
        current.text += event.text!
        current.offset += encoder.encode(event.text!).length
      } else {
        current.state = event.kind === 'failed' ? 'failed' : 'finished'
        if (event.kind === 'finished') current.sha256 = event.sha256
      }
    }
  }
  if (
    current?.state === 'writing' &&
    (stream.gap || stream.archived || current.sequence <= stream.unconfirmedBefore || stream.sealed)
  )
    current.state = 'unconfirmed'
  draftCache.set(stream, drafts)
  return drafts
}

export function reportHasGap(stream: ReportStream) {
  return (
    stream.gap ||
    stream.conflicts.length > 0 ||
    stream.events.some((event, index) => event.sequence !== index + 1)
  )
}
