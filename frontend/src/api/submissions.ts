import { submissionReceiptSchema, sameSelection } from '../data/liveSchema'
import type { LiveResearch, LiveThread, SubmissionReceipt } from '../data/liveSchema'
import { ApiError } from './errors'
import { sameWorkflowRef, matchesWorkflowBinding } from '../data/workflowRuntime'

export class SubmissionError extends ApiError {
  readonly reason: string
  constructor(status: number, reason: string) {
    super(status)
    this.reason = reason
  }
}

async function request(thread: LiveThread, research: LiveResearch, suffix = '', body?: unknown, timeout = 15000) {
  const turn = research.turns.at(-1)!
  const response = await fetch(
    `${thread.serverUrl}/atlas/threads/${thread.threadId}/submissions/${turn.id}${suffix}`,
    {
      method: body === undefined ? 'GET' : 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(timeout),
      cache: 'no-store',
    },
  )
  if (!response.ok) {
    // Keep only recognized machine-readable reasons from the submission API.
    const error = await response.json().catch(() => ({}))
    const reason = [
      'submission_unknown',
      'thread_missing',
      'workflow_binding_conflict',
      'legacy_workflow_locked',
      'workflow_runtime_unavailable',
      'workflow_runtime_incompatible',
      'node_implementation_unavailable',
      'workflow_archived',
      'workflow_revision_not_found',
      'report_source_already_present',
      'report_source_origin_not_allowed',
      'report_source_unavailable',
      'invalid_submission',
      'recovery_report_changed',
      'report_action_requires_policy_version',
      'report_action_mismatch',
      'report_policy_version_locked',
      'report_policy_version_unsupported',
      'scope_changed', 'scope_required', 'invalid_scope_selection', 'workflow_scoping_required', 'thread_changed',
    ].includes(error.reason)
      ? error.reason
      : 'request_failed'
    throw new SubmissionError(response.status, reason)
  }
  const receipt = submissionReceiptSchema.parse(await response.json())
  validateReceipt(thread, research, receipt)
  return receipt
}

export function validateReceipt(
  thread: LiveThread,
  research: LiveResearch,
  receipt: SubmissionReceipt,
) {
  const turn = research.turns.at(-1)!
  if (
    receipt.thread_id !== thread.threadId ||
    !matchesWorkflowBinding(research.workflow, receipt.workflow_binding, thread.threadId) ||
    (!!turn.workflowRef &&
      !sameWorkflowRef(turn.workflowRef, receipt.workflow_binding?.workflow_ref)) ||
    (!!research.execution?.workflow_binding &&
      JSON.stringify(research.execution.workflow_binding) !==
        JSON.stringify(receipt.workflow_binding)) ||
    (turn.selection && !sameSelection(turn.selection, receipt.configuration?.selection)) ||
    receipt.research_id !== research.id ||
    receipt.turn_id !== turn.id ||
    receipt.attempts.at(-1)?.run_id !== receipt.run_id ||
    receipt.attempts.at(-1)?.attempt_id !== receipt.attempt_id ||
    !receipt.attempts.some((attempt) => attempt.run_id === receipt.event_run_id) ||
    (turn.runId && !receipt.attempts.some((attempt) => attempt.run_id === turn.runId)) ||
    (receipt.run &&
      (receipt.run.run_id !== receipt.run_id ||
        receipt.run.thread_id !== thread.threadId ||
        receipt.run.metadata.atlas_turn_id !== turn.id ||
        receipt.run.metadata.atlas_research_id !== research.id))
  )
    throw new Error('Submission receipt identity mismatch')
}

export const getReceipt = (thread: LiveThread, research: LiveResearch, readerPolicy = research.reportReaderPolicyVersion ?? research.config.report_policy_version) =>
  request(thread, research, readerPolicy === 2 ? '?report_policy_version=2' : '')
export const submitResearch = (thread: LiveThread, research: LiveResearch) => {
  const turn = research.turns.at(-1)!
  return request(thread, research, '', {
    research_id: research.id,
    text: turn.text,
    expected_turn_id: turn.expectedTurnId ?? null,
    ...(turn.taskId ? { task_id: turn.taskId } : {}),
    ...(turn.scope ? {scope:turn.scope} : {}),
    ...(turn.selection ? { selection: turn.selection } : {}),
    ...(turn.workflowRef ? { workflow_ref: turn.workflowRef } : {}),
    ...(research.config.report_policy_version === 2 ? { report_policy_version: 2 } : {}),
  })
}
export const resumeResearch = (thread: LiveThread, research: LiveResearch) => {
  const recovery = research.turns.at(-1)!.recoveryRequest!
  return request(
    thread,
    research,
    `/recoveries/${recovery.id}`,
    {
      research_id: research.id,
      parent_run_id: recovery.parentRunId,
      checkpoint_id: recovery.checkpointId,
      ...(recovery.reportSha256 ? { report_sha256: recovery.reportSha256 } : {}),
      ...(recovery.reportSourceUrl ? { report_source_url: recovery.reportSourceUrl } : {}),
      ...(recovery.reportAction && recovery.reportPolicyVersion === 2 ? { report_policy_version: 2 } : {}),
      ...(recovery.reportAction && recovery.reportPolicyVersion === 2 ? { report_action: recovery.reportAction } : {}),
    },
    recovery.reportSourceUrl ? 45000 : 15000,
  )
}
