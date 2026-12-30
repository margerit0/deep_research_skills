import { useEffect, useRef, useState } from 'react'
import * as api from '../api/langgraph'
import * as submissions from '../api/submissions'
import type {
  BackendConfig,
  LiveResearch,
  ResearchEvent,
  ReportEvent,
  RunSelection,
} from '../data/liveSchema'
import type { Thread, Workspace } from '../data/schema'
import { applySnapshot } from '../data/live'
import { applyReceipt } from '../data/executionRecovery'
import { reportRecoveryMatchesReading } from '../data/reportVersions'
import { streamResearchEvents, type ResearchFrame } from '../api/researchStream'
import { readEventPage } from '../api/eventReplay'
import { retryDelay, savedRecovery } from '../data/eventRecovery'
import { getResearcherNodes, mergeResearchEvents } from '../data/researchEvents'
import { readReportPage, ReportReplayError, reportReplayDiagnostic } from '../api/reportReplay'
import { savedReportStream } from '../data/reportEvents'
import type { ReportReplay } from '../data/reportEvents'
import { readWorkflowEventPage } from '../api/workflowEvents'
import { savedWorkflowStream } from '../data/workflowRuntime'
import type { WorkflowReplay } from '../data/workflowRuntime'
import type { WorkflowNodeEvent } from '../data/workflowSchema'
import { sameWorkflowDocument } from '../data/workflowSchema'
import { workflowApi } from '../api/workflows'
import {
  choices,
  scopingEventSchema,
  type ScopeAction,
  type ScopingEvent,
  type ScopeLog,
} from '../data/scoping'
import { eventPageSchema } from '../data/liveSchema'
import { activityEventSchema, type ActivityEvent, type ActivityLog } from '../data/activityEvents'

const scopePage = eventPageSchema.extend({ events: scopingEventSchema.array().max(100) })
const activityPage = eventPageSchema.extend({ events: activityEventSchema.array().max(100) })

export type LiveUpdate =
  | (ResearchFrame & {
      type: 'live-frame'
      threadId: string
      serverUrl: string
      researchId: string
      turnId: string
      runId: string
      reports: boolean
    })
  | {
      type: 'live-activity-events'
      threadId: string
      serverUrl: string
      researchId: string
      turnId: string
      runId: string
      events: ActivityEvent[]
      replay?: Omit<ActivityLog, 'runId' | 'events'>
    }
  | {
      type: 'live-scope-events'
      threadId: string
      researchId: string
      turnId: string
      serverUrl: string
      runId: string
      events: ScopingEvent[]
      replay?: Omit<ScopeLog, 'runId' | 'events'>
    }
  | {
      type: 'live-workflow-events'
      threadId: string
      serverUrl: string
      researchId: string
      turnId: string
      runId: string
      events: WorkflowNodeEvent[]
      replay?: WorkflowReplay
    }
  | {
      type: 'live-report-events'
      threadId: string
      serverUrl: string
      researchId: string
      turnId: string
      runId: string
      events: ReportEvent[]
      cursor?: string
      replay?: ReportReplay
    }
  | {
      type: 'live'
      threadId: string
      research: LiveResearch
      submission?: boolean
      refresh?: boolean
      clearDraft?: string
    }
  | {
      type: 'live-events'
      threadId: string
      researchId: string
      turnId: string
      runId: string
      events: ResearchEvent[]
      cursor?: string
      replay?: {
        journalId?: string
        sequence: number
        gap: boolean
        sealed: boolean
        reset?: boolean
        unconfirmedBefore: number
      }
    }
type Sync = { state: 'loading' | 'ready' | 'error'; message?: string; retrySubmission?: boolean }
type Connection = { config?: BackendConfig; loading: boolean; error?: string }
type EventConnection = 'connecting' | 'live' | 'retrying' | 'ended'
type EventStream = {
  runId: string
  serverUrl: string
  cursor: string
  retryAt: number
  failures: number
  controller?: AbortController
}
type ReplayState = { runId: string; state: 'ready' | 'retrying' | 'incomplete' }
type ReportReplayState = { runId: string; state: ReplayState['state'] | 'pending' }
type Retry = { failures: number; at: number }

export function useLiveResearch(
  workspace: Workspace,
  commit: (action: LiveUpdate, durable?: boolean) => boolean,
) {
  const current = useRef(workspace)
  current.current = workspace
  const commitRef = useRef(commit)
  commitRef.current = commit
  const [connection, setConnection] = useState<Connection>({ loading: true })
  const [sync, setSync] = useState<Record<string, Sync>>({})
  const syncing = useRef(new Set<string>())
  const [refreshing, setRefreshing] = useState<ReadonlySet<string>>(() => new Set())
  const sending = useRef(new Set<string>())
  const mounted = useRef(true)
  const streams = useRef(new Map<string, EventStream>())
  const [eventConnections, setEventConnections] = useState<Record<string, EventConnection>>({})
  const [replayStates, setReplayStates] = useState<Record<string, ReplayState>>({})
  const replays = useRef(new Map<string, AbortController>())
  const replayRetries = useRef(new Map<string, Retry>())
  const syncRetries = useRef(new Map<string, Retry>())
  const reportReplays = useRef(new Map<string, AbortController>())
  const reportRetries = useRef(new Map<string, Retry>())
  const historicalReads = useRef(new Set<string>())
  const historicalSnapshots = useRef(new Set<string>())
  const workflowReplays = useRef(new Map<string, AbortController>())
  const workflowRetries = useRef(new Map<string, Retry>())
  const [workflowReplayStates, setWorkflowReplayStates] = useState<Record<string, ReplayState>>({})
  const capabilities = useRef(new Map<string, BackendConfig>())
  const [reportReplayStates, setReportReplayStates] = useState<Record<string, ReportReplayState>>(
    {},
  )

  async function recoverActivities(thread: Thread, research: LiveResearch) {
    const live = thread.live
    const turn = research.turns.at(-1)!
    if (
      !live ||
      (research.config.activity_event_replay_version ??
        capabilities.current.get(live.serverUrl)?.activity_event_replay_version) !== 1
    )
      return
    const runIds =
      research.execution?.attempts.map((a) => a.run_id) ?? (turn.runId ? [turn.runId] : [])
    for (const runId of runIds) {
      const old = research.activityLogs?.find((l) => l.runId === runId)
      if (old?.sealed && !old.gap && runId !== (research.execution?.run_id ?? turn.runId)) continue
      const action = {
        type: 'live-activity-events' as const,
        threadId: thread.id,
        serverUrl: live.serverUrl,
        researchId: research.id,
        turnId: turn.id,
        runId,
      }
      let sequence = old?.sequence ?? 0
      let journalId = old?.journalId
      try {
        for (let i = 0; i < 4; i++) {
          const query = new URLSearchParams({
            research_id: research.id,
            turn_id: turn.id,
            after: String(sequence),
            limit: '100',
          })
          if (journalId) query.set('journal_id', journalId)
          const response = await fetch(
            `${live.serverUrl}/atlas/threads/${live.threadId}/runs/${runId}/activity-events?${query}`,
            { cache: 'no-store', signal: AbortSignal.timeout(10000) },
          )
          if (!response.ok) throw new Error('Activity log unavailable')
          const page = activityPage.parse(await response.json())
          if (!mounted.current) return
          if (
            page.thread_id !== live.threadId ||
            page.run_id !== runId ||
            page.research_id !== research.id ||
            page.turn_id !== turn.id ||
            page.next_sequence > page.last_sequence ||
            page.events.some(
              (e, j) =>
                e.thread_id !== live.threadId ||
                e.run_id !== runId ||
                e.research_id !== research.id ||
                e.turn_id !== turn.id ||
                e.sequence > page.next_sequence ||
                e.sequence <= (j ? page.events[j - 1].sequence : page.reset ? 0 : sequence),
            )
          )
            throw new Error('Activity log mismatch')
          const replay = {
            sequence: page.next_sequence,
            journalId: page.journal_id ?? undefined,
            sealed: page.sealed,
            gap: page.gap || page.reset,
            unconfirmedBefore: page.unconfirmed_before_sequence,
          }
          if (!commitRef.current({ ...action, events: page.events, replay }, true)) return
          sequence = replay.sequence
          journalId = replay.journalId
          if (!page.has_more) break
        }
      } catch {
        if (mounted.current)
          commitRef.current({
            ...action,
            events: [],
            replay: {
              sequence,
              journalId,
              sealed: false,
              gap: true,
              unconfirmedBefore: old?.unconfirmedBefore ?? 0,
            },
          })
      }
    }
  }

  async function recoverScope(thread: Thread, research: LiveResearch) {
    const live = thread.live
    const turn = research.turns.at(-1)!
    if (
      !live ||
      !turn.scope ||
      turn.scope.action === 'confirm' ||
      research.turns[0].scope?.action !== 'start' ||
      (research.config.scoping_event_replay_version ??
        capabilities.current.get(live.serverUrl)?.scoping_event_replay_version) !== 1
    )
      return
    for (const attempt of research.execution?.attempts ?? []) {
      const runId = attempt.run_id
      const old = turn.scopeLogs?.find((l) => l.runId === runId)
      if (old?.sealed && !old.gap) continue
      const action = {
        type: 'live-scope-events' as const,
        threadId: thread.id,
        researchId: research.id,
        turnId: turn.id,
        serverUrl: live.serverUrl,
        runId,
      }
      let sequence = old?.sequence ?? 0
      let journalId = old?.journalId
      try {
        for (let i = 0; i < 4; i++) {
          const query = new URLSearchParams({
            turn_id: turn.id,
            research_id: research.id,
            after: String(sequence),
            limit: '50',
          })
          if (journalId) query.set('journal_id', journalId)
          const response = await fetch(
            `${live.serverUrl}/atlas/threads/${live.threadId}/runs/${runId}/scoping-events?${query}`,
            { cache: 'no-store', signal: AbortSignal.timeout(10000) },
          )
          if (!response.ok) throw new Error('Scoping log unavailable')
          const page = scopePage.parse(await response.json())
          if (!mounted.current) return
          if (
            page.thread_id !== live.threadId ||
            page.run_id !== runId ||
            page.research_id !== research.id ||
            page.turn_id !== turn.id ||
            page.next_sequence > page.last_sequence ||
            page.events.some(
              (e, j) =>
                e.run_id !== runId ||
                e.thread_id !== live.threadId ||
                e.turn_id !== turn.id ||
                e.research_id !== research.id ||
                e.sequence > page.next_sequence ||
                e.sequence <= (j ? page.events[j - 1].sequence : page.reset ? 0 : sequence),
            )
          )
            throw new Error('Scoping log mismatch')
          const replay = {
            sequence: page.next_sequence,
            journalId: page.journal_id ?? undefined,
            sealed: page.sealed,
            gap:
              page.gap ||
              page.reset ||
              (research.status !== 'running' && (!page.sealed || page.status !== 'ready')),
          }
          if (!commitRef.current({ ...action, events: page.events, replay }, true)) return
          sequence = replay.sequence
          journalId = replay.journalId
          if (!page.has_more) break
        }
      } catch {
        if (mounted.current && research.status !== 'running')
          commitRef.current({
            ...action,
            events: [],
            replay: { sequence, journalId, sealed: false, gap: true },
          })
      }
    }
  }

  async function recoverWorkflowEvents(thread: Thread, research: LiveResearch, force: boolean) {
    if (
      !research.workflow ||
      !research.execution?.workflow_binding ||
      !thread.live ||
      workflowReplays.current.has(thread.id)
    )
      return
    const controller = new AbortController()
    workflowReplays.current.set(thread.id, controller)
    try {
      for (const attempt of research.execution.attempts) {
        const saved = savedWorkflowStream(thread.live, research, attempt.run_id)
        const retry = workflowRetries.current.get(attempt.run_id)
        if (
          !force &&
          (saved?.sealed ||
            (saved?.unconfirmedBefore && attempt.run_id !== research.execution.run_id) ||
            (retry && retry.at > Date.now()))
        )
          continue
        let after = saved?.sequence ?? 0
        let journalId = saved?.journalId
        try {
          for (let index = 0; index < 4; index++) {
            const page = await readWorkflowEventPage(
              thread.live,
              research,
              attempt.run_id,
              after,
              journalId,
              controller.signal,
            )
            const latest = current.current.threads
              .find((item) => item.id === thread.id)
              ?.live?.researches.at(-1)
            if (
              !mounted.current ||
              controller.signal.aborted ||
              latest?.id !== research.id ||
              latest.turns.at(-1)?.id !== research.turns.at(-1)?.id
            )
              return
            const action: LiveUpdate = {
              type: 'live-workflow-events',
              threadId: thread.id,
              serverUrl: thread.live.serverUrl,
              researchId: research.id,
              turnId: research.turns.at(-1)!.id,
              runId: attempt.run_id,
              events: page.events,
              replay: {
                journalId: page.journal_id ?? undefined,
                sequence: page.next_sequence,
                gap: page.gap || (latest.status !== 'running' && !page.sealed),
                sealed: page.sealed,
                reset: page.reset,
                unconfirmedBefore: page.unconfirmed_before_sequence,
              },
            }
            if (!commitRef.current(action, true)) {
              commitRef.current({
                ...action,
                replay: { ...action.replay!, sequence: after, journalId, reset: false },
              })
              throw new Error('Workflow observation storage unavailable')
            }
            after = page.next_sequence
            journalId = page.journal_id ?? undefined
            setWorkflowReplayStates((previous) => ({
              ...previous,
              [thread.id]: {
                runId: attempt.run_id,
                state: action.replay!.gap ? 'incomplete' : 'ready',
              },
            }))
            workflowRetries.current.delete(attempt.run_id)
            if (!page.has_more) break
          }
        } catch {
          if (!mounted.current || controller.signal.aborted) return
          const failures = (retry?.failures ?? 0) + 1
          workflowRetries.current.set(attempt.run_id, {
            failures,
            at: Date.now() + retryDelay(failures),
          })
          setWorkflowReplayStates((previous) => ({
            ...previous,
            [thread.id]: { runId: attempt.run_id, state: 'retrying' },
          }))
        }
      }
    } finally {
      if (workflowReplays.current.get(thread.id) === controller)
        workflowReplays.current.delete(thread.id)
    }
  }

  function supportsReports(thread: Thread, research: LiveResearch) {
    return (
      research.config.report_events_version === 1 ||
      !!savedReportStream(thread.live!, research)?.events.length ||
      (!!research.execution &&
        research.execution.attempts.at(-1)?.kind !== 'submit' &&
        capabilities.current.get(thread.live!.serverUrl)?.report_events_version === 1)
    )
  }

  async function recoverReports(thread: Thread, research: LiveResearch, force: boolean) {
    const turn = research.turns.at(-1)!
    const runIds = [
      ...new Set([
        ...(research.execution?.attempts.map((attempt) => attempt.run_id) ?? []),
        ...(turn.runId ? [turn.runId] : []),
      ]),
    ]
    for (const runId of runIds) {
      const replayResearch =
        runId === turn.runId
          ? research
          : {
              ...research,
              turns: research.turns.map((item) =>
                item.id === turn.id ? { ...item, runId } : item,
              ),
            }
      await recoverReportRun(thread, replayResearch, force)
    }
  }

  async function recoverHistoricalReports(thread: Thread, force: boolean) {
    const live = thread.live
    if (!live || current.current.activeThreadId !== thread.id) return
    for (const old of live.researches.slice(0, -1)) {
      const turn = old.turns.at(-1)!
      const key = `${live.serverUrl}:${live.threadId}:${old.id}:${turn.id}:${turn.runId}`
      if (historicalReads.current.has(key)) continue
      historicalReads.current.add(key)
      let research = old
      try {
        // An earlier research must never be paired with /state's latest study.
        // Re-read its accepted fixed checkpoint even if an older browser kept
        // the report body but stripped rejection locations and proof metadata.
        if (turn.submissionVersion === 1 && !historicalSnapshots.current.has(key)) {
          const receipt = await submissions.getReceipt(
            live,
            old,
            capabilities.current.get(live.serverUrl)?.report_policy_version,
          )
          if (receipt.run && receipt.checkpoint_id) {
            const snapshot = await api.getState(live, receipt.checkpoint_id)
            const currentThread = current.current.threads.find((item) => item.id === thread.id)
            const latest = currentThread?.live?.researches.find((item) => item.id === old.id)
            if (
              !mounted.current ||
              !latest ||
              currentThread?.live?.serverUrl !== live.serverUrl ||
              currentThread.live.threadId !== live.threadId ||
              latest.turns.at(-1)?.id !== turn.id ||
              latest.turns.at(-1)?.runId !== turn.runId
            )
              continue
            submissions.validateReceipt(live, latest, receipt)
            research = applyReceipt(latest, receipt, snapshot.values)
            if (
              !commitRef.current(
                { type: 'live', threadId: thread.id, research, refresh: true },
                true,
              )
            ) {
              commitRef.current({ type: 'live', threadId: thread.id, research, refresh: true })
            } else historicalSnapshots.current.add(key)
          }
        }
        await recoverReports(thread, research, force)
      } catch {
        // Saved verified copies remain readable. Missing/expired history is
        // a read failure, never permission to submit, review or generate.
        await recoverReports(thread, research, force)
      } finally {
        historicalReads.current.delete(key)
      }
    }
  }

  async function recoverReportRun(thread: Thread, research: LiveResearch, force: boolean) {
    const turn = research.turns.at(-1)!
    const saved = savedReportStream(thread.live!, research)
    // Research SSE cursors do not establish that writing has started.
    if (!saved?.events.length && !['writing', 'complete'].includes(research.phase)) {
      if (turn.runId) reportRetries.current.delete(turn.runId)
      setReportReplayStates((previous) => {
        if (previous[thread.id]?.runId !== turn.runId) return previous
        const next = { ...previous }
        delete next[thread.id]
        return next
      })
      return
    }
    if (
      !turn.runId ||
      !supportsReports(thread, research) ||
      (research.config.report_event_replay_version !== 1 &&
        capabilities.current.get(thread.live!.serverUrl)?.report_event_replay_version !== 1)
    )
      return
    const replayKey = `${thread.id}:${research.id}:${turn.runId}`
    if (reportReplays.current.has(replayKey)) return
    const retry = reportRetries.current.get(turn.runId)
    if (!force && retry && retry.at > Date.now()) return
    const controller = new AbortController()
    reportReplays.current.set(replayKey, controller)
    let after = saved?.sequence ?? 0
    let journalId = saved?.journalId
    const state = (value: ReportReplayState['state']) => {
      if (mounted.current)
        setReportReplayStates((previous) =>
          previous[thread.id]?.runId === turn.runId && previous[thread.id]?.state === value
            ? previous
            : { ...previous, [thread.id]: { runId: turn.runId!, state: value } },
        )
    }
    let requestId = crypto.randomUUID()
    let requestedAt = performance.now()
    const diagnose = (
      details: Omit<
        Parameters<typeof reportReplayDiagnostic>[2],
        'requestId' | 'after' | 'elapsedMs'
      >,
    ) =>
      reportReplayDiagnostic(thread.live!, research, {
        requestId,
        after,
        elapsedMs: Math.round(performance.now() - requestedAt),
        writingAttemptId: saved?.events.at(-1)?.writing_attempt_id,
        ...details,
      })
    try {
      for (let index = 0; index < 4; index++) {
        requestId = crypto.randomUUID()
        requestedAt = performance.now()
        const page = await readReportPage(
          thread.live!,
          research,
          after,
          journalId,
          controller.signal,
        )
        const latest = current.current.threads
          .find((item) => item.id === thread.id)
          ?.live?.researches.find((item) => item.id === research.id)
        if (
          !mounted.current ||
          controller.signal.aborted ||
          latest?.id !== research.id ||
          latest.turns.at(-1)?.id !== turn.id ||
          (latest.turns.at(-1)?.runId !== turn.runId &&
            !latest.execution?.attempts.some((attempt) => attempt.run_id === turn.runId)) ||
          current.current.threads.find((item) => item.id === thread.id)?.live?.serverUrl !==
            thread.live!.serverUrl
        )
          return
        const pending =
          page.status === 'missing' &&
          latest.status === 'running' &&
          !journalId &&
          !saved?.events.length
        const gap = page.gap || (latest.status !== 'running' && !page.sealed)
        diagnose({
          outcome: pending ? 'pending' : gap ? 'incomplete' : 'ready',
          httpStatus: 200,
          pageStatus: page.status,
          journalId: page.journal_id,
          writingAttemptId:
            page.events.at(-1)?.writing_attempt_id ?? saved?.events.at(-1)?.writing_attempt_id,
          nextSequence: page.next_sequence,
          lastSequence: page.last_sequence,
          eventCount: page.events.length,
          gap: page.gap,
          sealed: page.sealed,
        })
        if (pending) {
          const failures = (retry?.failures ?? 0) + 1
          reportRetries.current.set(turn.runId, { failures, at: Date.now() + retryDelay(failures) })
          state('pending')
          return
        }
        const action: LiveUpdate = {
          type: 'live-report-events',
          threadId: thread.id,
          serverUrl: thread.live!.serverUrl,
          researchId: research.id,
          turnId: turn.id,
          runId: turn.runId,
          events: page.events,
          replay: {
            journalId: page.journal_id ?? undefined,
            sequence: page.status === 'ready' ? page.next_sequence : after,
            gap,
            sealed: page.sealed,
            reset: page.reset,
            unconfirmedBefore: page.unconfirmed_before_sequence,
          },
        }
        if (!commitRef.current(action, true)) {
          // Preserve the actual draft in memory, but retry from the old saved position.
          commitRef.current({
            ...action,
            replay: { ...action.replay!, sequence: after, journalId, reset: false },
          })
          throw new ReportReplayError('storage', 200)
        }
        after = page.next_sequence
        journalId = page.journal_id ?? undefined
        state(gap ? 'incomplete' : 'ready')
        if (!page.has_more) {
          reportRetries.current.delete(turn.runId)
          return
        }
      }
      reportRetries.current.set(turn.runId, { failures: 0, at: Date.now() + 2000 })
    } catch (error) {
      if (!mounted.current || controller.signal.aborted) return
      diagnose({
        outcome: 'failed',
        category: error instanceof ReportReplayError ? error.category : 'unknown',
        httpStatus: error instanceof ReportReplayError ? error.httpStatus : undefined,
        journalId,
      })
      const failures = (retry?.failures ?? 0) + 1
      reportRetries.current.set(turn.runId, { failures, at: Date.now() + retryDelay(failures) })
      state('retrying')
    } finally {
      if (reportReplays.current.get(replayKey) === controller)
        reportReplays.current.delete(replayKey)
    }
  }

  function updateReplayState(id: string, value: ReplayState) {
    if (mounted.current)
      setReplayStates((previous) =>
        previous[id]?.runId === value.runId && previous[id]?.state === value.state
          ? previous
          : { ...previous, [id]: value },
      )
  }

  async function recoverEvents(thread: Thread, research: LiveResearch, force: boolean) {
    const live = thread.live!
    const turn = research.turns.at(-1)!
    if (
      !mounted.current ||
      !turn.runId ||
      research.config.research_event_replay_version !== 1 ||
      (!research.events.length && !['research', 'writing', 'complete'].includes(research.phase))
    )
      return
    if (replays.current.has(thread.id)) return
    const retry = replayRetries.current.get(turn.runId)
    if (!force && retry && retry.at > Date.now()) return
    const controller = new AbortController()
    replays.current.set(thread.id, controller)
    const saved = savedRecovery(live, research)
    let after = saved?.sequence ?? 0
    let journalId = saved?.journalId
    try {
      // Bound work per tick; later pages continue from the durably saved position.
      for (let index = 0; index < 4; index++) {
        const page = await readEventPage(live, research, after, journalId, controller.signal)
        if (!mounted.current || controller.signal.aborted) return
        const latest = current.current.threads
          .find((t) => t.id === thread.id)
          ?.live?.researches.at(-1)
        if (latest?.id !== research.id || latest.turns.at(-1)?.runId !== turn.runId) return
        const terminal = research.status !== 'running' || latest.status !== 'running'
        if (page.status === 'missing' && !terminal && !saved?.journalId) {
          // The research checkpoint can arrive just before the recorder starts.
          // Allow the first miss, but never hide a persistently missing journal.
          const failures = (retry?.failures ?? 0) + 1
          replayRetries.current.set(turn.runId, { failures, at: Date.now() + retryDelay(failures) })
          if (failures > 1) updateReplayState(thread.id, { runId: turn.runId, state: 'retrying' })
          return
        }
        const unfinished =
          terminal &&
          !page.has_more &&
          getResearcherNodes({
            ...research,
            events: mergeResearchEvents(latest, page.events),
          }).some((node) => node.status === 'partial')
        const gap = page.gap || page.reset || (terminal && !page.sealed) || unfinished
        const action: LiveUpdate = {
          type: 'live-events',
          threadId: thread.id,
          researchId: research.id,
          turnId: turn.id,
          runId: turn.eventRunId ?? turn.runId,
          events: page.events,
          replay: {
            journalId: page.journal_id ?? journalId,
            sequence: page.status === 'ready' ? page.next_sequence : after,
            gap,
            sealed: page.sealed,
            reset: page.reset,
            unconfirmedBefore: page.unconfirmed_before_sequence,
          },
        }
        if (!commitRef.current(action, true)) {
          // Keep usable progress in memory without advancing a durable cursor.
          commitRef.current({
            ...action,
            replay: { ...action.replay!, sequence: after, journalId, reset: false },
          })
          throw new Error('Event recovery could not be saved')
        }
        after = page.next_sequence
        journalId = page.journal_id ?? undefined
        updateReplayState(thread.id, { runId: turn.runId, state: gap ? 'incomplete' : 'ready' })
        if (!page.has_more) {
          replayRetries.current.delete(turn.runId)
          return
        }
      }
      replayRetries.current.set(turn.runId, { failures: 0, at: Date.now() + 2000 })
    } catch {
      if (controller.signal.aborted || !mounted.current) return
      const failures = (retry?.failures ?? 0) + 1
      replayRetries.current.set(turn.runId, { failures, at: Date.now() + retryDelay(failures) })
      updateReplayState(thread.id, { runId: turn.runId, state: 'retrying' })
    } finally {
      if (replays.current.get(thread.id) === controller) replays.current.delete(thread.id)
    }
  }

  function updateEventConnection(id: string, value: EventConnection) {
    if (mounted.current)
      setEventConnections((previous) =>
        previous[id] === value ? previous : { ...previous, [id]: value },
      )
  }

  function syncStreams() {
    if (!mounted.current) return
    const candidates = current.current.threads.filter((thread) => {
      const research = thread.live?.researches.at(-1)
      return (
        research?.status === 'running' &&
        research.config.research_events_version === 1 &&
        research.turns.at(-1)?.runId &&
        (supportsReports(thread, research) ||
          !research.turns.at(-1)?.eventRunId ||
          research.turns.at(-1)?.eventRunId === research.turns.at(-1)?.runId)
      )
    })
    for (const [id, stream] of streams.current) {
      const candidate = candidates.find((thread) => thread.id === id)
      if (
        candidate?.live?.researches.at(-1)?.turns.at(-1)?.runId !== stream.runId ||
        candidate?.live?.serverUrl !== stream.serverUrl
      ) {
        stream.controller?.abort()
        streams.current.delete(id)
        updateEventConnection(id, 'ended')
      }
    }
    for (const thread of candidates) {
      const research = thread.live!.researches.at(-1)!
      const turn = research.turns.at(-1)!
      const stream: EventStream = streams.current.get(thread.id) ?? {
        runId: turn.runId!,
        serverUrl: thread.live!.serverUrl,
        cursor:
          savedReportStream(thread.live!, research)?.cursor ??
          savedRecovery(thread.live!, research)?.cursor ??
          '-1',
        retryAt: 0,
        failures: 0,
      }
      streams.current.set(thread.id, stream)
      if (stream.controller || stream.retryAt > Date.now()) continue
      const controller = new AbortController()
      stream.controller = controller
      updateEventConnection(thread.id, 'connecting')
      const serverUrl = thread.live!.serverUrl
      const acceptFrame = ({ payload, cursor }: ResearchFrame) => {
        if (!mounted.current || controller.signal.aborted) return
        const config = capabilities.current.get(serverUrl)
        if (
          (payload?.type === 'atlas.activity_event' &&
            (research.config.activity_events_version ?? config?.activity_events_version) !== 1) ||
          (payload?.type === 'atlas.scoping_event' &&
            (!turn.scope ||
              (research.config.scoping_events_version ?? config?.scoping_events_version) !== 1))
        )
          payload = undefined
        if (payload?.type === 'atlas.report_event' || payload?.type === 'atlas.research_event')
          stream.failures = 0
        const saved = commitRef.current({
          type: 'live-frame',
          threadId: thread.id,
          serverUrl,
          researchId: research.id,
          turnId: turn.id,
          runId: turn.runId!,
          reports: supportsReports(thread, research),
          payload,
          cursor,
        })
        if (saved && cursor) stream.cursor = cursor
      }
      void streamResearchEvents(thread.live!, turn.runId!, {
        signal: controller.signal,
        after: stream.cursor,
        onOpen: () => updateEventConnection(thread.id, 'live'),
        onFrame: acceptFrame,
      })
        .then(() => {
          if (!controller.signal.aborted) updateEventConnection(thread.id, 'ended')
        })
        .catch((error) => {
          if (error instanceof api.ApiError && [400, 404, 410, 422].includes(error.status)) {
            // A stale native buffer cursor is independent of journal sequence.
            stream.cursor = '-1'
            acceptFrame({ cursor: '-1' })
          }
          if (!controller.signal.aborted) updateEventConnection(thread.id, 'retrying')
        })
        .finally(() => {
          if (streams.current.get(thread.id) !== stream || controller.signal.aborted) return
          stream.controller = undefined
          stream.failures++
          stream.retryAt = Date.now() + retryDelay(stream.failures)
          // A stream's end is not a business result. Always reread run + checkpoint.
          void refresh(thread.id, false)
        })
    }
  }

  async function connect() {
    setConnection({ loading: true })
    try {
      const config = await api.getConfig()
      capabilities.current.set(api.apiUrl, config)
      if (mounted.current) setConnection({ loading: false, config })
    } catch {
      if (mounted.current)
        setConnection({
          loading: false,
          error: '无法读取后端配置。请启动 LangGraph 服务并检查接口地址。',
        })
    }
  }

  function updateSync(id: string, value: Sync) {
    if (mounted.current)
      setSync((previous) => {
        const saved = previous[id]
        return saved?.state === value.state &&
          saved.message === value.message &&
          saved.retrySubmission === value.retrySubmission
          ? previous
          : { ...previous, [id]: value }
      })
  }

  async function readNewerProposal(thread: Thread, research: LiveResearch) {
    const live = thread.live!
    const snapshot = await api.getState(live)
    const turnId = snapshot.values.active_turn_id
    if (
      !turnId ||
      snapshot.values.active_research_id !== research.id ||
      research.turns.some((t) => t.id === turnId)
    )
      return false
    const original = research.turns.at(-1)!
    const text = snapshot.values.messages?.find(
      (m) => m.id === turnId && m.type === 'human',
    )?.content
    if (typeof text !== 'string') return false
    const turns = research.turns.slice(0, -1)
    const next = {
      ...research,
      execution: undefined,
      turns: [
        ...turns,
        {
          id: turnId,
          text,
          submittedAt: new Date().toISOString(),
          transport: 'accepted' as const,
          selection: original.selection,
          workflowRef: original.workflowRef,
          submissionVersion: 1 as const,
        },
      ],
    }
    const receipt = await submissions.getReceipt(
      live,
      next,
      capabilities.current.get(live.serverUrl)?.report_policy_version,
    )
    if (!receipt.scope || receipt.scope.action === 'start' || !receipt.checkpoint_id) return false
    const exact = await api.getState(live, receipt.checkpoint_id)
    const latest = current.current.threads.find((t) => t.id === thread.id)?.live?.researches.at(-1)
    if (!mounted.current || latest?.turns.at(-1)?.id !== original.id) return false
    const restored = applyReceipt(
      {
        ...next,
        turns: [
          ...turns,
          {
            ...next.turns.at(-1)!,
            scope: receipt.scope,
            expectedTurnId: receipt.scope.base_turn_id,
          },
        ],
      },
      receipt,
      exact.values,
    )
    commitRef.current({ type: 'live', threadId: thread.id, research: restored, submission: true })
    updateSync(thread.id, {
      state: 'ready',
      message: '已读取其他页面提交的新版本，旧版草稿保留在历史提案中。',
    })
    await recoverScope(thread, restored)
    await recoverActivities(thread, restored)
    return true
  }

  async function refresh(threadId: string, force = true) {
    if (!mounted.current) return
    if (syncing.current.has(threadId) || sending.current.has(threadId)) return
    const retry = syncRetries.current.get(threadId)
    if (!force && retry && retry.at > Date.now()) return
    const thread = current.current.threads.find((t) => t.id === threadId)
    const research = thread?.live?.researches.at(-1)
    if (!thread?.live || !research) {
      updateSync(threadId, { state: 'ready' })
      return
    }
    const turnId = research.turns.at(-1)!.id
    syncing.current.add(threadId)
    // Recovery is locked until both the checkpoint and its event replays settle.
    setRefreshing(new Set(syncing.current))
    try {
      if (research.turns.at(-1)!.submissionVersion === 1) {
        if (
          research.turns.at(-1)?.scope &&
          research.turns.at(-1)?.transport === 'rejected' &&
          (await readNewerProposal(thread, research))
        )
          return
        if (!capabilities.current.has(thread.live.serverUrl))
          capabilities.current.set(
            thread.live.serverUrl,
            await api.getConfig(thread.live.serverUrl),
          )
        const readerPolicy = capabilities.current.get(thread.live.serverUrl)?.report_policy_version
        const receipt = await submissions.getReceipt(thread.live, research, readerPolicy)
        const snapshot =
          receipt.run && !['blocked', 'rejected'].includes(receipt.status)
            ? await api.getState(thread.live, receipt.checkpoint_id)
            : undefined
        if (!mounted.current) return
        const latest = current.current.threads
          .find((t) => t.id === threadId)
          ?.live?.researches.at(-1)
        if (!latest || latest.id !== research.id || latest.turns.at(-1)?.id !== turnId) return
        submissions.validateReceipt(thread.live, latest, receipt)
        const next = applyReceipt(
          { ...latest, reportReaderPolicyVersion: readerPolicy },
          receipt,
          snapshot?.values,
        )
        commitRef.current({ type: 'live', threadId, research: next, refresh: true })
        updateSync(threadId, { state: 'ready' })
        syncRetries.current.delete(threadId)
        await Promise.all([
          recoverEvents(thread, next, force),
          recoverReports(thread, next, force),
          recoverWorkflowEvents(thread, next, force),
          recoverScope(thread, next),
          recoverActivities(thread, next),
        ])
        return
      }
      const serverRun = await api.findRun(thread.live, research)
      if (!serverRun) {
        const failures = (retry?.failures ?? 0) + 1
        syncRetries.current.set(threadId, { failures, at: Date.now() + retryDelay(failures) })
        updateSync(threadId, {
          state: 'error',
          message: '提交结果尚未确认。未找到对应运行，不会自动重复提交；可重新读取状态或新建研究。',
        })
        return
      }
      // Read the checkpoint after the run status, so a terminal run is not paired
      // with an earlier state read that raced with its final checkpoint write.
      const snapshot = await api.getState(thread.live)
      if (!mounted.current) return
      const latest = current.current.threads.find((t) => t.id === threadId)?.live?.researches.at(-1)
      if (!latest || latest.id !== research.id || latest.turns.at(-1)?.id !== turnId) return
      const next = applySnapshot(latest, serverRun, snapshot.values)
      commitRef.current({ type: 'live', threadId, research: next, refresh: true })
      updateSync(threadId, { state: 'ready' })
      syncRetries.current.delete(threadId)
      await Promise.all([
        recoverEvents(thread, next, force),
        recoverReports(thread, next, force),
        recoverWorkflowEvents(thread, next, force),
        recoverActivities(thread, next),
      ])
    } catch (error) {
      const latest = current.current.threads
        .find((item) => item.id === threadId)
        ?.live?.researches.at(-1)
      if (latest?.id !== research.id || latest.turns.at(-1)?.id !== turnId) return
      const rejected = latest.turns.at(-1)?.transport === 'rejected'
      const failures = (retry?.failures ?? 0) + 1
      syncRetries.current.set(threadId, { failures, at: Date.now() + retryDelay(failures) })
      updateSync(threadId, {
        state: 'error',
        retrySubmission:
          error instanceof submissions.SubmissionError &&
          error.status === 404 &&
          error.reason === 'submission_unknown' &&
          !rejected,
        message:
          error instanceof submissions.SubmissionError &&
          error.status === 404 &&
          error.reason === 'submission_unknown'
            ? rejected
              ? '此次提交发生冲突或被拒绝。已保留输入和成果，可新建研究。'
              : '服务端尚无此提交记录。可使用原提交标识安全重试。'
            : error instanceof api.ApiError && error.status === 404
              ? '服务端找不到此会话或运行。保留本地记录；不会自动重建或重发。'
              : '暂时无法回读研究状态。已保留本地内容，将继续尝试连接；不会重复提交。',
      })
      // Progress can survive even when native dev run metadata was not flushed.
      await Promise.all([
        recoverEvents(thread, research, force),
        recoverWorkflowEvents(thread, research, force),
        recoverActivities(thread, research),
      ])
    } finally {
      await recoverHistoricalReports(thread, force)
      syncing.current.delete(threadId)
      if (mounted.current) setRefreshing(new Set(syncing.current))
    }
  }

  async function send(thread: Thread, taskId?: string, reply?: string, operation?: ScopeAction) {
    let config = connection.config
    const live = thread.live
    const prompt = (reply ?? thread.draft).trim()
    const last = live?.researches.at(-1)
    if (!config || !live || !prompt || sending.current.has(thread.id) || last?.status === 'running')
      return
    if (last && sync[thread.id]?.state !== 'ready') return
    if (last?.execution && last.execution.status !== 'completed') return
    const pending = last?.execution?.tasks?.filter((task) => task.status === 'awaiting_input') ?? []
    if (pending.length && !pending.some((task) => task.id === taskId)) return
    sending.current.add(thread.id)
    try {
      // A restarted backend may have new process-level configuration. Refresh
      // its public snapshot before recording this submission's actual models.
      config = await api.getConfig(live.serverUrl)
      capabilities.current.set(live.serverUrl, config)
      if (!mounted.current) {
        sending.current.delete(thread.id)
        return
      }
      setConnection({ loading: false, config })
    } catch {
      sending.current.delete(thread.id)
      if (mounted.current)
        setConnection({
          loading: false,
          error: '无法确认后端实际配置，问题仍保存在草稿中。请重新连接后发送。',
        })
      return
    }
    if (live.workflow) {
      if (config.workflow_execution_version !== 1 || config.submission_recovery_version !== 1) {
        sending.current.delete(thread.id)
        updateSync(thread.id, {
          state: 'error',
          message: '当前后端不支持所选流程版本，研究问题已保留。请连接支持流程执行的后端。',
        })
        return
      }
      try {
        const revision = await workflowApi(live.serverUrl).revision(
          live.workflow.workflow_id,
          live.workflow.revision_id,
        )
        if (
          revision.semantic_hash !== live.workflow.semantic_hash ||
          !sameWorkflowDocument(revision.document, live.workflow.document)
        )
          throw new Error('Workflow revision mismatch')
      } catch {
        sending.current.delete(thread.id)
        updateSync(thread.id, {
          state: 'error',
          message: '无法核对所选流程的原发布版本，研究问题已保留。请重新连接后再发送。',
        })
        return
      }
    }
    const continuing = last?.status === 'awaiting_input'
    const base = last?.turns.at(-1)
    let scope: ScopeAction | undefined
    if (!taskId && continuing && last.turns[0].scope) {
      if (
        !base?.proposal ||
        !config.submission_recovery_version ||
        (operation && (operation.action === 'start' || operation.base_turn_id !== base.id))
      ) {
        sending.current.delete(thread.id)
        updateSync(thread.id, {
          state: 'error',
          message: '无法核对当前提案。请连接支持提案的后端并重新读取。',
        })
        return
      }
      scope = operation ?? {
        version: 1,
        action: 'revise',
        base_turn_id: base.id,
        selection: choices(base),
      }
    } else if (
      !continuing &&
      config.scoping_proposal_version === 1 &&
      config.submission_recovery_version === 1
    ) {
      if (
        live.workflow &&
        !live.workflow.document.definition.nodes.some((n) => n.type === 'clarify_with_user')
      ) {
        sending.current.delete(thread.id)
        updateSync(thread.id, {
          state: 'error',
          message: '该流程缺少澄清需求步骤。请另开会话选择包含澄清的发布版本。',
        })
        return
      }
      scope = { version: 1, action: 'start' }
    }
    let selection: RunSelection | undefined = continuing
      ? last.config.selection
      : config.configuration_version === 1 &&
          config.submission_recovery_version === 1 &&
          config.catalog
        ? (live.selection ??
          live.workflow?.document.definition.defaults.selection ?? {
            version: 1 as const,
            models: config.catalog.defaults,
            skills: { mode: 'auto' as const, allowed: [] },
            ...(config.catalog.tavily_providers ? { tavily_provider: 'official' as const } : {}),
          })
        : undefined
    if (selection && !continuing) {
      const { research_budget_profile, ...existingSelection } = selection
      const supported =
        !live.workflow &&
        config.catalog?.research_budget_policy_version === 1 &&
        !!config.catalog.research_budget_profiles?.length
      selection = supported
        ? {
            ...existingSelection,
            research_budget_profile:
              research_budget_profile ??
              config.catalog?.default_research_budget_profile ??
              'standard',
          }
        : existingSelection
    }
    const directory = config.catalog
    if (
      selection &&
      !continuing &&
      (!directory ||
        Object.values(selection.models).some(
          (id) => !directory.models.some((model) => model.id === id),
        ) ||
        selection.skills.allowed.some(
          (name) => !directory.skills.some((skill) => skill.name === name),
        ) ||
        (selection.research_budget_profile !== undefined &&
          !directory.research_budget_profiles?.some(
            (profile) => profile.id === selection.research_budget_profile,
          )) ||
        (selection.tavily_provider !== undefined &&
          !directory.tavily_providers?.some(
            (provider) => provider.id === selection.tavily_provider && provider.available,
          )))
    ) {
      sending.current.delete(thread.id)
      updateSync(thread.id, {
        state: 'error',
        message: '所选配置已不在后端目录中，请重新选择后发送。',
      })
      return
    }
    const turn = {
      id: crypto.randomUUID(),
      text: prompt,
      submittedAt: new Date().toISOString(),
      transport: 'sending' as const,
      ...(taskId ? { taskId } : {}),
      ...(scope ? { scope } : {}),
      ...(selection ? { selection: structuredClone(selection) } : {}),
      ...(live.workflow
        ? {
            workflowRef: {
              workflow_id: live.workflow.workflow_id,
              revision_id: live.workflow.revision_id,
            },
          }
        : {}),
      ...(config.submission_recovery_version === 1
        ? { submissionVersion: 1 as const, expectedTurnId: last?.turns.at(-1)?.id ?? null }
        : {}),
    }
    if (continuing) config = last.config
    else if (selection && config.catalog)
      config = {
        ...config,
        selection,
        models: Object.entries(selection.models).map(([role, id]) => ({
          role,
          config_id: id,
          ...config!.catalog!.models.find((model) => model.id === id)!,
        })),
      }
    const research: LiveResearch = {
      id: continuing ? last.id : crypto.randomUUID(),
      prompt: continuing ? last.prompt : prompt,
      createdAt: continuing ? last.createdAt : turn.submittedAt,
      config,
      ...(live.workflow
        ? {
            workflow: structuredClone(live.workflow),
            workflowStreams: continuing ? last.workflowStreams : undefined,
          }
        : {}),
      status: 'running',
      phase: taskId ? 'research' : 'clarify',
      turns: [...(continuing ? last.turns : []), turn],
      messages: [
        ...(continuing ? last.messages : []),
        { id: turn.id, type: 'human', content: prompt },
      ],
      brief: taskId ? (last?.brief ?? '') : '',
      report: '',
      notes: taskId ? (last?.notes ?? []) : [],
      sources: taskId ? (last?.sources ?? []) : [],
      errors: [],
      events: [],
      observations: continuing ? last.observations : [],
    }
    // Durable outbox BEFORE either POST. If storage fails, there is no network write.
    if (
      !commitRef.current(
        {
          type: 'live',
          threadId: thread.id,
          research,
          submission: true,
          clearDraft: reply === undefined ? thread.draft : undefined,
        },
        true,
      )
    ) {
      sending.current.delete(thread.id)
      updateSync(thread.id, {
        state: 'error',
        message: '浏览器无法保存提交记录，请恢复本地存储后再发送。',
      })
      return
    }
    updateSync(thread.id, { state: 'loading' })
    try {
      if (!last) await api.createThread(live)
      if (turn.submissionVersion === 1) {
        const receipt = await submissions.submitResearch(live, research)
        if (mounted.current)
          commitRef.current({
            type: 'live',
            threadId: thread.id,
            research: applyReceipt(research, receipt),
          })
        return
      }
      const serverRun = await api.createRun(live, research, turn)
      if (!mounted.current) return
      commitRef.current({
        type: 'live',
        threadId: thread.id,
        research: {
          ...research,
          turns: research.turns.map((t) =>
            t.id === turn.id ? { ...t, runId: serverRun.run_id, transport: 'accepted' } : t,
          ),
        },
      })
    } catch (error) {
      if (!mounted.current) return
      // 4xx (except a conflict) is a definite rejection. Timeouts, 5xx and lost
      // responses are ambiguous: preserve the ID and reconcile without reposting.
      const rejected =
        error instanceof api.ApiError &&
        ([400, 401, 403, 404, 422].includes(error.status) ||
          (turn.submissionVersion === 1 && error.status === 409))
      if (rejected && scope && last && continuing && error.status === 400) {
        commitRef.current({ type: 'live', threadId: thread.id, research: last, submission: true })
        updateSync(thread.id, { state: 'ready', message: '所选范围无效，请核对提案后再提交。' })
        return
      }
      if (
        rejected &&
        scope &&
        error.status === 409 &&
        continuing &&
        (await readNewerProposal(thread, research).catch(() => false))
      )
        return
      commitRef.current({
        type: 'live',
        threadId: thread.id,
        research: {
          ...research,
          status: rejected ? 'failed' : 'running',
          turns: research.turns.map((t) =>
            t.id === turn.id ? { ...t, transport: rejected ? 'rejected' : 'uncertain' } : t,
          ),
          errors: rejected
            ? [
                {
                  code: 'submission_rejected',
                  message:
                    error instanceof submissions.SubmissionError &&
                    error.reason === 'workflow_scoping_required'
                      ? '原流程缺少澄清需求步骤，请另开会话选择兼容版本。'
                      : scope
                        ? '提案已变化或选择无效。已保留原草稿，请重新读取最新版本。'
                        : '后端拒绝此次提交，请检查服务配置后新建研究。',
                  node: 'clarify_with_user',
                },
              ]
            : [],
        },
      })
      updateSync(thread.id, {
        state: 'error',
        message: rejected
          ? '提交被拒绝。可保留当前记录并新建研究。'
          : '提交结果待确认，正在回读服务端；不会重复发送。',
      })
    } finally {
      sending.current.delete(thread.id)
      void refresh(thread.id)
    }
  }

  function replyToTask(threadId: string, researchId: string, taskId: string, text: string) {
    const thread = current.current.threads.find((item) => item.id === threadId)
    const last = thread?.live?.researches.at(-1)
    if (
      thread &&
      last?.id === researchId &&
      last.status === 'awaiting_input' &&
      last.execution?.tasks?.some((task) => task.id === taskId && task.status === 'awaiting_input')
    )
      return send(thread, taskId, text)
  }

  async function retrySubmission(threadId: string) {
    const thread = current.current.threads.find((item) => item.id === threadId)
    const research = thread?.live?.researches.at(-1)
    if (
      !thread?.live ||
      !research ||
      research.turns.at(-1)?.submissionVersion !== 1 ||
      sending.current.has(threadId) ||
      syncing.current.has(threadId)
    )
      return
    if (research.turns.at(-1)?.transport === 'rejected') return
    if (!research.execution?.retry_allowed && !sync[threadId]?.retrySubmission) return
    sending.current.add(threadId)
    updateSync(threadId, { state: 'loading' })
    try {
      // Re-persist the original immutable envelope before every authorized retry.
      if (!commitRef.current({ type: 'live', threadId, research }, true))
        throw new Error('Storage unavailable')
      const receipt = await submissions.submitResearch(thread.live, research)
      if (mounted.current)
        commitRef.current({
          type: 'live',
          threadId,
          research: applyReceipt(research, receipt),
        })
    } catch {
      updateSync(threadId, {
        state: 'error',
        message: '提交确认暂时未完成，原提交标识已保留。正在重新读取状态。',
      })
    } finally {
      sending.current.delete(threadId)
      void refresh(threadId)
    }
  }

  async function recoverExecution(threadId: string, reportSourceUrl?: string) {
    const thread = current.current.threads.find((item) => item.id === threadId)
    const research = thread?.live?.researches.at(-1)
    if (
      !thread?.live ||
      !research ||
      research.turns.at(-1)?.submissionVersion !== 1 ||
      sending.current.has(threadId) ||
      syncing.current.has(threadId)
    )
      return
    sending.current.add(threadId)
    updateSync(threadId, { state: 'loading' })
    let pending: LiveResearch | undefined
    let reread = true
    try {
      // A displayed button is not proof that a checkpoint is still current.
      const receipt = await submissions.getReceipt(
        thread.live,
        research,
        capabilities.current.get(thread.live.serverUrl)?.report_policy_version,
      )
      let next = applyReceipt(research, receipt)
      const boundary = receipt.recovery
      const existing = next.turns.at(-1)!.recoveryRequest
      const displayed = research.execution
      const readingHash =
        research.selectedReportSha256 ?? research.reportSelection?.preferred_report_sha256
      // Reconciliation can consume a pending request, or another tab can
      // advance to a different recovery. Neither authorizes a new click.
      if (
        !boundary.allowed ||
        !boundary.checkpoint_id ||
        !boundary.node ||
        !displayed ||
        receipt.run_id !== displayed.run_id ||
        receipt.status !== displayed.status ||
        boundary.reason !== displayed.recovery.reason ||
        boundary.node !== displayed.recovery.node ||
        boundary.checkpoint_id !== displayed.recovery.checkpoint_id ||
        boundary.report_sha256 !== displayed.recovery.report_sha256 ||
        boundary.report_policy_version !== displayed.recovery.report_policy_version ||
        boundary.report_action !== displayed.recovery.report_action ||
        (displayed.recovery.reason !== 'resume_research_tasks' &&
          displayed.recovery.reason !== boundary.reason) ||
        (research.turns.at(-1)?.recoveryRequest && !existing) ||
        !reportRecoveryMatchesReading(
          receipt,
          readingHash,
          !!research.reportVersions?.length || !!research.reportSelection,
          displayed,
        )
      ) {
        commitRef.current({ type: 'live', threadId, research: next })
        return
      }
      if (!existing && boundary.reason === 'add_report_evidence' && !reportSourceUrl) return
      const recoveryRequest = {
        ...(existing ?? {
          id: crypto.randomUUID(),
          parentRunId: receipt.run_id,
          checkpointId: boundary.checkpoint_id!,
          node: boundary.node!,
        }),
        ...(reportSourceUrl ? { reportSourceUrl } : {}),
        ...(boundary.report_sha256 ? { reportSha256: boundary.report_sha256 } : {}),
        ...(boundary.reason === 'revise_report' ||
        boundary.reason === 'retry_report_review' ||
        boundary.reason === 'add_report_evidence'
          ? { reportAction: boundary.reason, reportPolicyVersion: boundary.report_policy_version }
          : {}),
      }
      next = {
        ...next,
        turns: next.turns.map((turn, index) =>
          index === next.turns.length - 1 ? { ...turn, recoveryRequest } : turn,
        ),
      }
      if (recoveryRequest.reportAction === 'revise_report' && next.selectedReportSource === 'automatic')
        next = { ...next, selectedReportSha256: undefined, selectedReportSource: undefined }
      if (!commitRef.current({ type: 'live', threadId, research: next }, true)) {
        updateSync(threadId, {
          state: 'error',
          message: '浏览器无法保存恢复标识，请恢复本地存储后再继续。',
        })
        return
      }
      pending = next
      const accepted = await submissions.resumeResearch(thread.live, next)
      if (mounted.current)
        commitRef.current({
          type: 'live',
          threadId,
          research: applyReceipt(next, accepted),
        })
    } catch (error) {
      const sourceErrors: Record<string, string> = {
        invalid_submission: '请填写有效的 HTTPS 来源链接。',
        report_source_already_present: '该链接已在证据中，请填写补充来源。',
        report_source_origin_not_allowed: '此链接不在服务端允许的证据来源内。',
        report_source_unavailable: '未能读取该链接的正文，请检查页面或章节链接。',
      }
      const attempted = pending
      const reportChanged =
        error instanceof submissions.SubmissionError && error.reason === 'recovery_report_changed'
      const sourceError =
        attempted?.turns.at(-1)?.recoveryRequest?.reportSourceUrl &&
        error instanceof submissions.SubmissionError &&
        sourceErrors[error.reason]
      if ((sourceError || reportChanged) && attempted) {
        const turns = attempted.turns.map((turn, index) =>
          index === attempted.turns.length - 1 ? { ...turn, recoveryRequest: undefined } : turn,
        )
        const research = { ...attempted, turns }
        const savedRecovery = commitRef.current({ type: 'live', threadId, research }, true)
        reread = reportChanged || !savedRecovery
      }
      updateSync(threadId, {
        state: 'error',
        message: reportChanged
          ? '可操作报告已变化，请回读当前版本并重新选择。'
          : sourceError || '恢复请求结果待确认，已保留恢复标识。正在重新读取状态。',
      })
    } finally {
      sending.current.delete(threadId)
      if (reread) void refresh(threadId)
    }
  }

  useEffect(() => {
    mounted.current = true
    void connect()
    return () => {
      mounted.current = false
      for (const stream of streams.current.values()) stream.controller?.abort()
      streams.current.clear()
      for (const controller of replays.current.values()) controller.abort()
      replays.current.clear()
      for (const controller of reportReplays.current.values()) controller.abort()
      reportReplays.current.clear()
      for (const controller of workflowReplays.current.values()) controller.abort()
      workflowReplays.current.clear()
    }
  }, [])
  useEffect(() => {
    void refresh(workspace.activeThreadId)
  }, [workspace.activeThreadId])
  useEffect(() => {
    syncStreams()
  }, [workspace])
  useEffect(() => {
    const tick = () => {
      for (const thread of current.current.threads) {
        const last = thread.live?.researches.at(-1)
        const runId = last?.turns.at(-1)?.runId
        const historicalReportPending =
          thread.id === current.current.activeThreadId &&
          thread.live?.researches.some((research) =>
            research.execution?.attempts.some((attempt) =>
              reportRetries.current.has(attempt.run_id),
            ),
          )
        if (
          last?.status === 'running' ||
          historicalReportPending ||
          (runId &&
            (replayRetries.current.has(runId) ||
              reportRetries.current.has(runId) ||
              workflowRetries.current.has(runId)))
        )
          void refresh(thread.id, false)
      }
      syncStreams()
    }
    const focus = () => {
      for (const stream of streams.current.values()) stream.retryAt = 0
      for (const retry of syncRetries.current.values()) retry.at = 0
      for (const retry of replayRetries.current.values()) retry.at = 0
      for (const retry of reportRetries.current.values()) retry.at = 0
      for (const retry of workflowRetries.current.values()) retry.at = 0
      syncStreams()
      for (const thread of current.current.threads) {
        if (
          thread.id === current.current.activeThreadId ||
          thread.live?.researches.at(-1)?.status === 'running'
        )
          void refresh(thread.id)
      }
    }
    const interval = window.setInterval(tick, 2000)
    window.addEventListener('focus', focus)
    window.addEventListener('online', focus)
    return () => {
      clearInterval(interval)
      window.removeEventListener('focus', focus)
      window.removeEventListener('online', focus)
    }
  }, [])

  return {
    connection,
    sync,
    refreshing,
    send,
    replyToTask,
    refresh,
    connect,
    eventConnections,
    replayStates,
    reportReplayStates,
    workflowReplayStates,
    retrySubmission,
    recoverExecution,
  }
}
