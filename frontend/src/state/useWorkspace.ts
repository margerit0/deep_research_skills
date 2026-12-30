import { useEffect, useMemo, useRef, useState } from 'react'
import { createRun, currentNode, getNodes, initialWorkspace } from '../data/mock'
import { useDemo } from './useDemo'
import { workspaceSchema } from '../data/schema'
import type { Config, InspectorTab, Thread, Workspace } from '../data/schema'
import { apiUrl } from '../api/langgraph'
import { currentLiveNode, getLiveNodes } from '../data/live'
import { useLiveResearch } from './useLiveResearch'
import type { LiveUpdate } from './useLiveResearch'
import type { RunSelection } from '../data/liveSchema'
import type { ScopeSelection, ScopeLog } from '../data/scoping'
import type { WorkflowRevision } from '../data/workflowSchema'
import { getWorkflowNodes, workflowNodeId, mergeWorkflowEvents } from '../data/workflowRuntime'
import { mergeResearchEvents } from '../data/researchEvents'
import { recoveryScope, savedRecovery } from '../data/eventRecovery'
import { applyReceipt } from '../data/executionRecovery'
import { mergeReportEvents } from '../data/reportEvents'
import type { ActivityLog } from '../data/activityEvents'
import {
  createWorkspacePersistence,
  storageFailure,
  WORKSPACE_STORAGE_KEY,
} from '../data/workspaceStorage'
import type { StorageFailure, WorkspacePersistence } from '../data/workspaceStorage'

export const STORAGE_KEY = WORKSPACE_STORAGE_KEY
type Action =
  | { type: 'scope-draft'; turnId: string; selection: ScopeSelection }
  | { type: 'live-config'; selection: RunSelection }
  | {
      type: 'report-select'
      researchId: string
      reportSha256: string
      automatic?: boolean
      expectedRunId?: string
      expectedPreferredReportSha256?: string
    }
  | { type: 'config'; config: Partial<Config> }
  | { type: 'theme'; theme: Workspace['theme'] }
  | { type: 'draft'; text: string }
  | { type: 'send'; taskId?: string }
  | { type: 'new'; source?: 'mock' | 'live'; workflow?: WorkflowRevision }
  | { type: 'switch'; id: string }
  | { type: 'delete-thread'; id: string }
  | { type: 'rename-thread'; id: string; title: string }
  | { type: 'graph'; open: boolean }
  | { type: 'inspect'; node: string; runId?: string }
  | { type: 'inspector'; open: boolean }
  | { type: 'tab'; tab: InspectorTab }
  | { type: 'advance' }
  | LiveUpdate

function emptyThread(source: 'mock' | 'live', workflow?: WorkflowRevision): Thread {
  const id = crypto.randomUUID()
  return {
    id,
    source,
    title: '新研究',
    draft: '',
    runs: [],
    selectedRunId: null,
    ...(source === 'live'
      ? {
          live: {
            threadId: id,
            serverUrl: apiUrl,
            researches: [],
            ...(workflow ? { workflow: structuredClone(workflow) } : {}),
          },
        }
      : {}),
  }
}

function newWorkspace(): Workspace {
  const base = initialWorkspace()
  const thread = emptyThread('live')
  return {
    ...base,
    threads: [thread, ...base.threads],
    activeThreadId: thread.id,
    selectedNode: 'clarify',
  }
}

function restore(persistence: WorkspacePersistence): Workspace {
  try {
    const restored = persistence.read()
    if (!restored) return newWorkspace()
    const result = workspaceSchema.safeParse(restored)
    if (result.success) {
      const saved = result.data
      if (!saved.threads.some((t) => t.id === saved.activeThreadId))
        saved.activeThreadId = saved.threads[0].id
      saved.threads.forEach((t) => {
        const runs = t.source === 'live' ? (t.live?.researches ?? []) : t.runs
        if (!runs.some((r) => r.id === t.selectedRunId)) t.selectedRunId = runs.at(-1)?.id ?? null
      })
      persistence.adopt(saved)
      return saved
    }
  } catch {
    /* Unavailable or stale storage must never prevent the app from opening. */
  }
  return newWorkspace()
}

// Poll responses are JSON data. Skip shared branches (especially report streams)
// without serializing the whole study twice just to detect an unchanged checkpoint.
function sameSnapshot(a: unknown, b: unknown): boolean {
  if (a === b) return true
  if (!a || !b || typeof a !== 'object' || typeof b !== 'object') return false
  if (Array.isArray(a) || Array.isArray(b))
    return (
      Array.isArray(a) &&
      Array.isArray(b) &&
      a.length === b.length &&
      a.every((value, index) => sameSnapshot(value, b[index]))
    )
  const keys = Object.keys(a)
  return (
    keys.length === Object.keys(b).length &&
    keys.every(
      (key) =>
        Object.hasOwn(b, key) &&
        sameSnapshot((a as Record<string, unknown>)[key], (b as Record<string, unknown>)[key]),
    )
  )
}

function reducer(state: Workspace, action: Action): Workspace {
  const thread = state.threads.find((t) => t.id === state.activeThreadId)!
  const update = (next: Thread, patch: Partial<Workspace> = {}): Workspace => ({
    ...state,
    ...patch,
    threads: state.threads.map((t) => (t.id === next.id ? next : t)),
  })
  switch (action.type) {
    case 'report-select': {
      if (!thread.live || !/^[a-f0-9]{64}$/.test(action.reportSha256)) return state
      const readingResearch = thread.live.researches.find(
        (research) => research.id === action.researchId,
      )
      if (
        action.automatic &&
        (!readingResearch ||
          readingResearch.status === 'running' ||
          (readingResearch.execution && readingResearch.execution.status !== 'completed') ||
          !!readingResearch.selectedReportSha256 ||
          readingResearch.turns.at(-1)?.recoveryRequest?.reportAction === 'revise_report' ||
          readingResearch.turns.at(-1)?.runId !== action.expectedRunId ||
          readingResearch.reportSelection?.preferred_report_sha256 !==
            action.expectedPreferredReportSha256)
      )
        return state
      return update({
        ...thread,
        live: {
          ...thread.live,
          researches: thread.live.researches.map((research) =>
            research.id === action.researchId
              ? { ...research, selectedReportSha256: action.reportSha256,
                  selectedReportSource: action.automatic ? 'automatic' : 'user' }
              : research,
          ),
        },
      })
    }
    case 'live-config':
      if (
        !thread.live ||
        thread.live.researches.at(-1)?.status === 'running' ||
        thread.live.researches.at(-1)?.status === 'awaiting_input'
      )
        return state
      return update({ ...thread, live: { ...thread.live, selection: action.selection } })
    case 'config':
      return { ...state, config: { ...state.config, ...action.config } }
    case 'theme':
      return { ...state, theme: action.theme }
    case 'draft':
      return update({ ...thread, draft: action.text })
    case 'graph':
      return { ...state, graphOpen: action.open }
    case 'inspector':
      return { ...state, inspectorOpen: action.open }
    case 'tab':
      return { ...state, inspectorTab: action.tab }
    case 'inspect':
      return update(
        { ...thread, selectedRunId: action.runId ?? thread.selectedRunId },
        { selectedNode: action.node, graphOpen: true, inspectorOpen: true },
      )
    case 'new': {
      const source = action.source ?? thread.source ?? 'mock'
      const empty =
        !action.workflow &&
        state.threads.find(
          (t) =>
            (t.source ?? 'mock') === source &&
            t.runs.length === 0 &&
            !t.live?.researches.length &&
            !t.live?.workflow &&
            !t.draft,
        )
      const next = empty || emptyThread(source, action.workflow)
      return {
        ...state,
        activeThreadId: next.id,
        selectedNode: action.workflow ? 'prepare_research' : 'clarify',
        threads: empty ? state.threads : [next, ...state.threads],
      }
    }
    case 'rename-thread': {
      const target = state.threads.find((t) => t.id === action.id)
      const title = action.title.trim()
      if (!target || !title || (target.title === title && target.titleEdited)) return state
      return update({ ...target, title, titleEdited: true })
    }
    case 'delete-thread': {
      const threads = state.threads.filter((t) => t.id !== action.id)
      if (threads.length === state.threads.length) return state
      if (action.id !== state.activeThreadId) return { ...state, threads }
      const next = threads[0] ?? emptyThread('live')
      return {
        ...state,
        threads: threads.length ? threads : [next],
        activeThreadId: next.id,
        selectedNode:
          next.source === 'live'
            ? currentLiveNode(next.live?.researches.find((r) => r.id === next.selectedRunId))
            : currentNode(next.runs.find((r) => r.id === next.selectedRunId)),
        inspectorTab: 'overview',
      }
    }
    case 'switch': {
      const next = state.threads.find((t) => t.id === action.id)
      return next
        ? {
            ...state,
            activeThreadId: next.id,
            selectedNode:
              next.source === 'live'
                ? currentLiveNode(next.live?.researches.find((r) => r.id === next.selectedRunId))
                : currentNode(next.runs.find((r) => r.id === next.selectedRunId)),
          }
        : state
    }
    case 'send': {
      if (thread.source === 'live') return state
      const prompt = thread.draft.trim()
      if (!prompt) return state
      const run = createRun(prompt, state.config)
      return update(
        {
          ...thread,
          title: thread.runs.length || thread.titleEdited ? thread.title : prompt.slice(0, 28),
          draft: '',
          runs: [...thread.runs, run],
          selectedRunId: run.id,
        },
        { selectedNode: 'clarify', inspectorOpen: true },
      )
    }
    case 'advance': {
      const run = thread.runs.find((r) => r.id === thread.selectedRunId)
      if (!run) return state
      const stages = ['clarify', 'research', 'writing', 'complete'] as const
      const next = { ...run, stage: stages[(stages.indexOf(run.stage) + 1) % stages.length] }
      return update(
        { ...thread, runs: thread.runs.map((r) => (r.id === run.id ? next : r)) },
        { selectedNode: currentNode(next) },
      )
    }
    case 'scope-draft': {
      const run = thread.live?.researches.at(-1)
      if (
        !thread.live ||
        !run ||
        run.status !== 'awaiting_input' ||
        run.turns.at(-1)?.id !== action.turnId
      )
        return state
      const turns = run.turns.map((t) =>
        t.id === action.turnId ? { ...t, scopeDraft: action.selection } : t,
      )
      return update({
        ...thread,
        live: {
          ...thread.live,
          researches: thread.live.researches.map((r) => (r === run ? { ...r, turns } : r)),
        },
      })
    }
    case 'live-frame': {
      const { threadId, serverUrl, researchId, turnId, runId, cursor, payload } = action
      const owner = { threadId, serverUrl, researchId, turnId, runId }
      // Reduce the whole frame before publishing or writing anything. Each
      // family still validates its own run (a recovery can keep the old research run).
      let next = state
      if (payload?.type === 'atlas.activity_event')
        next = reducer(next, { ...owner, type: 'live-activity-events', events: [payload.event] })
      if (payload?.type === 'atlas.scoping_event')
        next = reducer(next, { ...owner, type: 'live-scope-events', events: [payload.event] })
      if (payload?.type === 'atlas.workflow_event')
        next = reducer(next, { ...owner, type: 'live-workflow-events', events: [payload.event] })
      if (payload?.type === 'atlas.report_event' || (cursor && action.reports))
        next = reducer(next, {
          ...owner,
          type: 'live-report-events',
          events: payload?.type === 'atlas.report_event' ? [payload.event] : [],
          cursor,
        })
      if (payload?.type === 'atlas.research_event' || cursor)
        next = reducer(next, {
          ...owner,
          type: 'live-events',
          events: payload?.type === 'atlas.research_event' ? [payload.event] : [],
          cursor,
        })
      return next
    }
    case 'live-activity-events': {
      const target = state.threads.find((t) => t.id === action.threadId)
      const run = target?.live?.researches.at(-1)
      const turn = run?.turns.at(-1)
      if (
        !target?.live ||
        target.live.serverUrl !== action.serverUrl ||
        !run ||
        run.id !== action.researchId ||
        turn?.id !== action.turnId ||
        !(
          turn.runId === action.runId ||
          run.execution?.attempts.some((a) => a.run_id === action.runId)
        )
      )
        return state
      const previous = run.activityLogs?.find((l) => l.runId === action.runId)
      const log: ActivityLog = {
        runId: action.runId,
        events: [],
        sequence: 0,
        gap: false,
        sealed: false,
        unconfirmedBefore: 0,
        ...previous,
        ...action.replay,
      }
      log.events = [...(previous?.events ?? [])]
      for (const event of action.events) {
        if (
          event.thread_id !== target.live.threadId ||
          event.run_id !== action.runId ||
          event.research_id !== run.id ||
          event.turn_id !== turn.id
        )
          continue
        const duplicate = log.events.find((e) => e.id === event.id || e.sequence === event.sequence)
        if (!duplicate) {
          log.events.push(event)
          if (!action.replay) log.sealed = false
        } else if (JSON.stringify(duplicate) !== JSON.stringify(event)) log.conflict = true
      }
      if (previous?.conflict) log.conflict = true
      if (log.conflict) log.gap = true
      log.events.sort((a, b) => a.sequence - b.sequence)
      if (log.sealed && log.events.some((e, i) => e.sequence !== i + 1)) log.gap = true
      if (sameSnapshot(previous, log)) return state
      const activityLogs = [...(run.activityLogs ?? []).filter((l) => l !== previous), log]
      return update({
        ...target,
        live: {
          ...target.live,
          researches: target.live.researches.map((r) => (r === run ? { ...r, activityLogs } : r)),
        },
      })
    }
    case 'live-scope-events': {
      const target = state.threads.find((t) => t.id === action.threadId)
      const run = target?.live?.researches.at(-1)
      const turn = run?.turns.at(-1)
      if (
        !target?.live ||
        target.live.serverUrl !== action.serverUrl ||
        !run ||
        run.id !== action.researchId ||
        !turn?.scope ||
        turn.id !== action.turnId ||
        !(
          turn.runId === action.runId ||
          run.execution?.attempts.some((a) => a.run_id === action.runId)
        )
      )
        return state
      const previous = turn.scopeLogs?.find((l) => l.runId === action.runId)
      const log: ScopeLog = {
        runId: action.runId,
        sequence: 0,
        gap: false,
        sealed: false,
        ...previous,
        ...action.replay,
        events: [...(previous?.events ?? [])],
      }
      for (const event of action.events) {
        if (
          event.thread_id !== target.live.threadId ||
          event.run_id !== log.runId ||
          event.research_id !== run.id ||
          event.turn_id !== turn.id
        )
          continue
        const duplicate = log.events.find((e) => e.id === event.id || e.sequence === event.sequence)
        if (!duplicate) log.events.push(event)
        else if (duplicate.id !== event.id || duplicate.sequence !== event.sequence) log.gap = true
      }
      log.events.sort((a, b) => a.sequence - b.sequence)
      if (log.sealed && log.events.some((e, i) => e.sequence !== i + 1)) log.gap = true
      if (sameSnapshot(previous, log)) return state
      const scopeLogs = [...(turn.scopeLogs ?? []).filter((l) => l !== previous), log]
      const turns = run.turns.map((t) => (t === turn ? { ...t, scopeLogs } : t))
      return update({
        ...target,
        live: {
          ...target.live,
          researches: target.live.researches.map((r) => (r === run ? { ...r, turns } : r)),
        },
      })
    }
    case 'live-workflow-events': {
      const target = state.threads.find((item) => item.id === action.threadId)
      const existing = target?.live?.researches.at(-1)
      if (
        !target?.live ||
        !existing ||
        existing.id !== action.researchId ||
        existing.turns.at(-1)?.id !== action.turnId ||
        target.live.serverUrl !== action.serverUrl
      )
        return state
      const workflowStreams = mergeWorkflowEvents(
        target.live,
        existing,
        action.runId,
        action.events,
        action.replay,
      )
      if (sameSnapshot(workflowStreams, existing.workflowStreams)) return state
      return update({
        ...target,
        live: {
          ...target.live,
          researches: target.live.researches.map((item) =>
            item === existing ? { ...item, workflowStreams } : item,
          ),
        },
      })
    }
    case 'live-report-events': {
      const target = state.threads.find((item) => item.id === action.threadId)
      const existing = target?.live?.researches.find(
        (research) => research.id === action.researchId,
      )
      if (
        !target?.live ||
        target.live.serverUrl !== action.serverUrl ||
        !existing ||
        existing.id !== action.researchId ||
        existing.turns.at(-1)?.id !== action.turnId ||
        (existing.turns.at(-1)?.runId !== action.runId &&
          !existing.execution?.attempts.some((attempt) => attempt.run_id === action.runId))
      )
        return state
      const reportStreams = mergeReportEvents(
        target.live,
        existing,
        action.events,
        action.cursor,
        action.replay,
        action.runId,
      )
      if (reportStreams === existing.reportStreams) return state
      return update({
        ...target,
        live: {
          ...target.live,
          researches: target.live.researches.map((item) =>
            item === existing ? { ...item, reportStreams } : item,
          ),
        },
      })
    }
    case 'live-events': {
      const target = state.threads.find((t) => t.id === action.threadId)
      const existing = target?.live?.researches.at(-1)
      const turn = existing?.turns.at(-1)
      if (
        !target?.live ||
        !existing ||
        existing.id !== action.researchId ||
        turn?.id !== action.turnId ||
        (turn.eventRunId ?? turn.runId) !== action.runId
      )
        return state
      const events = action.events.length
        ? mergeResearchEvents(existing, action.events)
        : existing.events
      let recovery = savedRecovery(target.live, existing)
      if (action.cursor !== undefined || action.replay) {
        recovery = { ...(recovery ?? recoveryScope(target.live, existing)) }
        if (action.cursor !== undefined) recovery.cursor = action.cursor
        if (action.replay) {
          recovery.sequence =
            !action.replay.reset && action.replay.journalId === recovery.journalId
              ? Math.max(recovery.sequence, action.replay.sequence)
              : action.replay.sequence
          recovery.journalId = action.replay.journalId
          recovery.gap ||= action.replay.gap
          recovery.sealed = action.replay.sealed
          recovery.unconfirmedBefore = Math.max(
            recovery.unconfirmedBefore,
            action.replay.unconfirmedBefore,
          )
        }
      }
      if (
        events.length === existing.events.length &&
        JSON.stringify(recovery) === JSON.stringify(existing.eventRecovery)
      )
        return state
      const recovered = { ...existing, events, eventRecovery: recovery }
      const next =
        existing.execution && ['interrupted', 'blocked'].includes(existing.execution.status)
          ? applyReceipt(recovered, existing.execution)
          : recovered
      return update({
        ...target,
        live: {
          ...target.live,
          researches: target.live.researches.map((research) =>
            research.id === existing.id ? next : research,
          ),
        },
      })
    }
    case 'live': {
      const target = state.threads.find((t) => t.id === action.threadId)
      if (!target?.live || target.source !== 'live') return state
      const existing = target.live.researches.find((r) => r.id === action.research.id)
      if (!action.submission && existing?.turns.at(-1)?.id !== action.research.turns.at(-1)?.id)
        return state
      if (action.refresh && sameSnapshot(existing, action.research)) return state
      return update(
        {
          ...target,
          title:
            !target.live.researches.length && !target.titleEdited
              ? action.research.prompt.slice(0, 28)
              : target.title,
          draft: action.clearDraft === target.draft ? '' : target.draft,
          selectedRunId: action.submission ? action.research.id : target.selectedRunId,
          live: {
            ...target.live,
            researches: existing
              ? target.live.researches.map((r) =>
                  r.id === action.research.id
                    ? {
                        ...action.research,
                        activityLogs: r.activityLogs,
                        turns: action.research.turns.map((t) => {
                          const old = r.turns.find((o) => o.id === t.id)
                          return old
                            ? { ...t, scopeDraft: old.scopeDraft, scopeLogs: old.scopeLogs }
                            : t
                        }),
                        events: action.submission
                          ? action.research.events
                          : mergeResearchEvents(action.research, r.events),
                        eventRecovery: action.submission ? undefined : r.eventRecovery,
                        reportStreams: action.submission ? undefined : r.reportStreams,
                        workflowStreams: action.submission
                          ? action.research.workflowStreams
                          : r.workflowStreams,
                      }
                    : r,
                )
              : [...target.live.researches, action.research],
          },
        },
        action.submission && state.activeThreadId === target.id
          ? { selectedNode: currentLiveNode(action.research) }
          : {},
      )
    }
  }
}

export function useWorkspace() {
  const [persistence] = useState(createWorkspacePersistence)
  const [savedState, setSavedState] = useState(() => restore(persistence))
  const savedRef = useRef(savedState)
  const [storageFailureReason, setStorageFailureReason] = useState<StorageFailure | null>(null)
  const persistedRef = useRef<Workspace | null>(null)
  const persist = (workspace: Workspace): boolean => {
    try {
      persistence.write(workspace)
      persistedRef.current = workspace
      setStorageFailureReason(null)
      return true
    } catch (error) {
      setStorageFailureReason(storageFailure(error))
      return false
    }
  }
  const savedDispatch = (action: Action, durable = false): boolean => {
    let next = reducer(savedRef.current, action)
    if (next === savedRef.current) return true
    const saved = persist(next)
    if (!saved && durable) return false
    if (!saved && action.type === 'live-frame' && action.cursor) {
      // Keep text visible, but a later unrelated write must not persist a
      // cursor that the failed frame never committed.
      next = reducer(savedRef.current, { ...action, cursor: undefined })
    }
    savedRef.current = next
    setSavedState(next)
    return action.type !== 'live-frame' || saved
  }
  const live = useLiveResearch(savedState, savedDispatch)
  const demo = useDemo(savedState)
  const state = demo.state ?? savedState
  const dispatch = (action: Action) => {
    if (action.type === 'delete-thread') {
      if (demo.active || demo.loadingRecording) demo.exit()
      return savedDispatch(action, true)
    }
    if (action.type === 'rename-thread') {
      const renamed = savedDispatch(action, true)
      if (renamed && (demo.active || demo.loadingRecording)) demo.exit()
      return renamed
    }
    if (demo.loadingRecording && (action.type === 'new' || action.type === 'switch')) demo.exit()
    if (!demo.active && action.type === 'send') {
      const active = savedRef.current.threads.find((t) => t.id === savedRef.current.activeThreadId)!
      if (active.source === 'live') {
        void live.send(active, action.taskId)
        return
      }
    }
    if (!demo.active) return savedDispatch(action)
    if (action.type === 'new' || (action.type === 'switch' && action.id !== 'tour')) {
      demo.exit()
      savedDispatch(action)
    } else if (action.type === 'advance') demo.seek(demo.index + 1)
    else demo.interact(reducer(state, action))
  }
  useEffect(() => {
    // Initial migration only. Dispatch has already attempted each later write.
    if (persistedRef.current !== savedRef.current) persist(savedRef.current)
  }, [])
  useEffect(() => {
    document.documentElement.style.colorScheme =
      state.theme === 'system' ? 'light dark' : state.theme
  }, [state.theme])
  const thread = state.threads.find((t) => t.id === state.activeThreadId)!
  const run = thread.runs.find((r) => r.id === thread.selectedRunId)
  const isLive = !demo.active && thread.source === 'live'
  const liveRun =
    demo.recordedRun ??
    (isLive ? thread.live?.researches.find((r) => r.id === thread.selectedRunId) : undefined)
  const inspectNode = (node: string, runId?: string) => {
    if (isLive && thread.live?.workflow) node = workflowNodeId(node)
    dispatch({ type: 'inspect', node, runId })
    // On narrow screens the graph follows the conversation; bring the requested
    // detail into view instead of silently changing a panel below the fold.
    if (window.matchMedia('(max-width:660px)').matches) {
      requestAnimationFrame(() => {
        document.getElementById('cw-inspector')?.scrollIntoView({
          block: 'nearest',
          behavior: window.matchMedia('(prefers-reduced-motion:reduce)').matches
            ? 'instant'
            : 'smooth',
        })
      })
    }
  }
  // Streaming draft text and transport cursors are not graph inputs.
  const workflow = thread.live?.workflow
  const liveNodes = useMemo(() => {
    if (!isLive || !state.graphOpen) return []
    return workflow ? getWorkflowNodes(liveRun, workflow) : getLiveNodes(liveRun)
  }, [
    isLive,
    state.graphOpen,
    workflow,
    liveRun?.id,
    liveRun?.phase,
    liveRun?.status,
    liveRun?.workflow,
    liveRun?.workflowStreams,
    liveRun?.activityLogs,
    liveRun?.execution,
    liveRun?.messages,
    liveRun?.turns,
    liveRun?.brief,
    liveRun?.notes,
    liveRun?.organizedNotes,
    liveRun?.sources,
    liveRun?.report,
    liveRun?.errors,
    liveRun?.events,
    liveRun?.observations,
    liveRun?.eventRecovery?.gap,
    liveRun?.eventRecovery?.unconfirmedBefore,
  ])
  const nodes = demo.active ? demo.nodes : isLive ? liveNodes : getNodes(run)
  return {
    state,
    dispatch,
    thread,
    run,
    nodes,
    storageError: storageFailureReason !== null,
    storageFailureReason,
    retryStorage: () => persist(savedRef.current),
    inspectNode,
    demo,
    live,
    liveRun,
    isLive,
  }
}
export type WorkspaceController = ReturnType<typeof useWorkspace>
