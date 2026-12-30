import type { GraphValues, LiveResearch, SubmissionReceipt } from './liveSchema'
import { applySnapshot, safeHttpUrl, snapshotMatchesResearch } from './live'
import { mergeUsageSummary } from './researchUsage'
import { mergeReportVersions, overlayReportReviews } from './reportVersions'
import { mergeResearchCoverage } from './researchCoverage'

export function applyReceipt(
  research: LiveResearch,
  receipt: SubmissionReceipt,
  values?: GraphValues,
): LiveResearch {
  const interrupted = ['interrupted', 'blocked'].includes(receipt.status)
  const server = receipt.run && {
    ...receipt.run,
    status:
      receipt.status === 'completed'
        ? ('success' as const)
        : interrupted
          ? ('interrupted' as const)
          : receipt.run.status,
  }
  const acceptedVersions = receipt.research_id === research.id
    ? mergeReportVersions(research.reportVersions, receipt.report_versions, research.id, {
        turns: research.turns, attempts: receipt.attempts, runId: receipt.run_id,
        turnId: receipt.turn_id, attemptId: receipt.attempt_id,
      })
    : research.reportVersions
  let next =
    server && values
      ? applySnapshot({ ...research, reportVersions: acceptedVersions }, server, values, receipt.attempt_id, receipt.attempts)
      : { ...research }
  next.reportReaderPolicyVersion =
    research.reportReaderPolicyVersion ?? research.config.report_policy_version
  if (receipt.configuration) next.config = receipt.configuration
  const owner = {
    turns: next.turns,
    attempts: receipt.attempts,
    runId: receipt.run_id,
    turnId: receipt.turn_id,
    attemptId: receipt.attempt_id,
  }
  next.reportVersions = mergeReportVersions(
    mergeReportVersions(research.reportVersions, next.reportVersions, research.id, owner),
    receipt.report_versions,
    research.id,
    owner,
  )
  if (
    server &&
    values &&
    receipt.research_id === research.id &&
    receipt.turn_id === research.turns.at(-1)?.id &&
    snapshotMatchesResearch(research, values, server.thread_id)
  )
    next.reportVersions = overlayReportReviews(
      next.reportVersions,
      values.report_reviews,
      research.id,
      owner,
    )
  if (receipt.research_id === research.id && receipt.report_selection !== undefined)
    next.reportSelection = receipt.report_selection
  if (
    receipt.research_id === research.id &&
    receipt.turn_id === research.turns.at(-1)?.id &&
    'research_coverage' in receipt
  )
    next.researchCoverage = mergeResearchCoverage(
      next.researchCoverage,
      receipt.research_coverage,
      research.id,
    )
  next.usageSummary = mergeUsageSummary(
    next.usageSummary,
    receipt.usage_summary,
    research.id,
    receipt.run_id,
  )
  if (interrupted) {
    const confirmed = receipt.tasks?.filter((task) => task.status === 'completed') ?? []
    // Native checkpoints may be older than evidence already confirmed locally.
    // Preserve that evidence without claiming that execution or a report finished.
    next.notes = [
      ...new Set([
        ...research.notes,
        ...next.notes,
        ...confirmed.flatMap((task) => (task.note ? [task.note] : [])),
        ...research.events.flatMap((event) =>
          event.kind === 'completed' && event.output ? [event.output] : [],
        ),
      ]),
    ]
    next.sources = [
      ...new Map(
        [
          ...research.sources,
          ...next.sources,
          ...confirmed.flatMap((task) => task.sources),
          ...research.events.flatMap((event) => event.sources ?? []),
        ]
          .filter((source) => safeHttpUrl(source.url))
          .map((source) => [source.url, source]),
      ).values(),
    ]
    next.report ||= research.report
    next.brief ||= research.brief
    next.status = next.notes.length || next.report || next.sources.length ? 'partial' : 'failed'
    next.errors = next.errors.filter(
      (error) => !['run_interrupted', 'incomplete_run', 'state_mismatch'].includes(error.code),
    )
  } else if (receipt.status === 'accepted' || receipt.status === 'retryable') {
    next.status = 'running'
    next.errors = next.errors.filter(
      (error) => !['run_interrupted', 'incomplete_run'].includes(error.code),
    )
  } else if (receipt.status === 'rejected') next.status = 'failed'
  const pending = research.turns.at(-1)?.recoveryRequest
  const superseded =
    pending &&
    (receipt.attempts.some((attempt) => attempt.attempt_id === pending.id) ||
      receipt.run_id !== pending.parentRunId ||
      (receipt.recovery.allowed &&
        (receipt.recovery.checkpoint_id !== pending.checkpointId ||
          (pending.reportSha256 !== undefined &&
            receipt.recovery.report_sha256 !== undefined &&
            pending.reportSha256 !== receipt.recovery.report_sha256) ||
          receipt.recovery.node !== pending.node ||
          (research.execution?.recovery.allowed &&
            research.execution.recovery.reason !== receipt.recovery.reason))))
  next.execution = receipt
  next.turns = next.turns.map((turn, index) =>
    index !== next.turns.length - 1
      ? turn
      : {
          ...turn,
          runId: receipt.run_id,
          eventRunId: receipt.event_run_id,
          transport: receipt.status === 'rejected' ? 'rejected' : 'accepted',
          recoveryRequest: superseded ? undefined : turn.recoveryRequest,
        },
  )
  return next
}

export function interruptedReview(receipt: SubmissionReceipt) {
  return (
    receipt.status === 'interrupted' &&
    receipt.recovery.allowed &&
    receipt.recovery.node === 'final_report_generation' &&
    [...receipt.attempts].reverse().find((a) => a.kind !== 'resume')?.kind === 'review'
  )
}

export function executionMessage(receipt: SubmissionReceipt): string {
  if (receipt.supervisor_decision_status?.reason === 'supervisor_decision_not_saved')
    return receipt.recovery.allowed
      ? '主管决定未保存，已保留已完成的研究结果。可以从已验证的检查点用已有材料继续，不会重发该轮主管请求。'
      : '主管决定未保存，已保留已完成的研究结果。当前恢复条件尚未满足，请重新读取状态。'
  if (receipt.supervisor_decision_status?.reason === 'request_receipt_unknown')
    return '主管请求回执未知，已保留已有材料等待对账，不会自动重发或重置额度。'
  if (
    [
      'node_implementation_unavailable',
      'workflow_runtime_incompatible',
      'workflow_runtime_unavailable',
    ].includes(receipt.reason)
  )
    return '原流程版本的执行实现当前不可用。历史成果仍可查看，恢复需要原版本的兼容实现。'
  if (receipt.status === 'retryable') return '提交已记录，执行尚未开始。可以安全重试同一提交。'
  if (receipt.reason === 'thread_missing') return '服务端会话已不存在。已保留本地成果，请新建研究。'
  if (receipt.status === 'blocked')
    return '服务端缺少可验证的运行或检查点，暂时无法继续。已保留确认过的成果。'
  if (receipt.status === 'rejected')
    return '此会话的提交发生冲突。请读取最新状态，或新建研究并保留当前记录。'
  if (receipt.recovery.allowed && receipt.recovery.report_policy_version === 2) {
    if (receipt.recovery.reason === 'retry_report_review')
      return '报告稿件已保存。重新审阅会对同稿执行一次独立审阅，复用已完成的研究结果。此次模型调用按本轮配置计费。'
    if (receipt.recovery.reason === 'revise_report')
      return '将按审阅意见执行一次整稿写作；仅在正文变化时复查新稿。复用现有来源和笔记，写作与复查模型调用按本轮配置计费。'
    if (receipt.recovery.reason === 'add_report_evidence')
      return '补充证据会读取你指定的合规页面，并对同稿执行一次独立审阅。页面读取及审阅模型调用按本轮配置计费。'
  }
  if (receipt.recovery.allowed && receipt.recovery.reason === 'retry_report_review')
    return '报告稿件已保存。重新核验只审原稿，复用已完成的研究结果，不改写正文。剩余核验步骤会调用模型并按本轮配置计费。'
  if (receipt.recovery.allowed && receipt.recovery.reason === 'revise_report')
    return '可按核验意见修订已保存的报告并重新核验。将复用现有来源和笔记，无需重新检索；会调用写作和核验模型，按本轮配置计费。'
  if (receipt.recovery.allowed && receipt.recovery.reason === 'add_report_evidence')
    return '报告稿件已保存。补充证据并核验会读取新来源，必要时修订正文；会调用检索及模型，按本轮配置计费。'
  if (receipt.recovery.allowed && receipt.recovery.reason === 'retry_report_generation')
    return '报告生成失败，研究笔记和来源已保存。可单独重试报告。'
  if (receipt.status !== 'interrupted') return ''
  if (interruptedReview(receipt))
    return '报告审核已中断。继续后会复用可验证的审核步骤，剩余步骤可能产生模型费用，已完成的检索不会重跑。'
  if (receipt.recovery.allowed) {
    if (receipt.recovery.node === 'supervisor_subgraph') {
      return receipt.recovery.reason === 'continue_without_unknown_tasks'
        ? '已保存完成的子任务。有任务的回执未知，可跳过这些任务，继续汇总已确认的结果。'
        : '已保存完成的子任务，可继续本轮研究。'
    }
    return receipt.recovery.node === 'final_report_generation'
      ? '执行已中断，研究笔记和来源已保存。可继续生成报告；写作模型可能再次调用，已完成的检索不会重跑。'
      : '执行已中断，可从已验证的检查点继续。当前澄清或简报模型可能再次调用。'
  }
  return receipt.reason === 'research_node_not_resumable'
    ? receipt.workflow_binding
      ? '研究执行已中断，当前节点尚不能安全续跑。已保留确认过的笔记与来源，可新建研究。'
      : '研究执行已中断，当前研究子流程尚不能安全续跑。已保留确认过的笔记与来源，可新建研究。'
    : '执行已中断，当前检查点尚不能安全续跑。已保留确认过的成果，可重新读取状态或新建研究。'
}
