import { useEffect, useMemo, useState } from 'react'
import type { LiveResearch, LiveThread } from '../data/liveSchema'
import {
  confirmResearchReports,
  reportVerification,
  validReportBody,
  type ConfirmedReport,
} from '../data/reportDelivery'
import { presentReport, type ReportPresentation } from '../data/reportPresentation'
import {
  reportReviewMatchesOwner,
  reportReadingSelection,
  selectReportReview,
  selectReportVersionReview,
} from '../data/reportVersions'

export type ReportVerification = Awaited<ReturnType<typeof reportVerification>>
export type ReportDelivery = {
  report: ConfirmedReport
  verification: ReportVerification
  presentation: ReportPresentation
  reports?: ConfirmedReport[]
}

const pending = new WeakMap<LiveResearch, Map<string, Promise<ReportDelivery | undefined>>>()
function load(research: LiveResearch, thread?: LiveThread) {
  const scope = `${thread?.serverUrl ?? ''}|${thread?.threadId ?? ''}`
  const entries = pending.get(research) ?? new Map<string, Promise<ReportDelivery | undefined>>()
  let result = entries.get(scope)
  if (!result) {
    result = confirmResearchReports(research, thread).then(async (reports) => {
      const selected =
        research.selectedReportSha256 ??
        reportReadingSelection(research.reportSelection, reports)?.preferred_report_sha256
      const report = reports.find((item) => item.reportSha256 === selected) ?? reports[0]
      if (!report) return
      return {
        report,
        reports,
        verification: await reportVerification(report, research.sources, research),
        presentation: presentReport(research, report),
      }
    })
    entries.set(scope, result)
    pending.set(research, entries)
  }
  return result
}

export function useReportDelivery(research?: LiveResearch, thread?: LiveThread) {
  const scope = `${thread?.serverUrl ?? ''}|${thread?.threadId ?? ''}`
  const validPublished = useMemo(
    () => !!research?.report && validReportBody(research.report),
    [research?.report],
  )
  const hasLightReview =
    !!research?.reportReviewResult &&
    'review_strategy' in research.reportReviewResult &&
    research.reportReviewResult.review_strategy === 'light'
  const published: ConfirmedReport | undefined =
    research &&
    validPublished &&
    research.config.report_policy_version !== 2 &&
    !hasLightReview &&
    !research.errors.some((error) => error.code === 'state_mismatch')
      ? {
          text: research.report,
          published: true,
          reportSha256: '',
          runId: research.reportIdentity?.runId ?? research.turns.at(-1)?.runId ?? '',
          turnId: research.reportIdentity?.turnId ?? research.turns.at(-1)!.id,
          attemptId: research.reportIdentity?.attemptId,
          writingAttemptId: research.reportIdentity?.writingAttemptId ?? '',
        }
      : undefined
  const fallback: ReportDelivery | undefined =
    published && research && !research.selectedReportSha256 && !research.reportVersions?.length
      ? {
          report: published,
          verification: { findings: [] },
          presentation: presentReport(research, published),
        }
      : undefined
  const [saved, setSaved] = useState<{
    research: LiveResearch
    scope: string
    delivery?: ReportDelivery
  }>()
  useEffect(() => {
    if (!research) return
    let current = true
    void load(research, thread)
      .then((delivery) => {
        if (current) setSaved({ research, scope, delivery })
      })
      .catch(() => {
        if (current) setSaved({ research, scope })
      })
    return () => {
      current = false
    }
  }, [research, scope])
  if (research?.errors.some((error) => error.code === 'state_mismatch')) return
  if (saved?.scope !== scope || !research || saved.research.id !== research.id) return fallback
  if (saved.research === research) return saved.delivery ?? fallback
  const report = saved.delivery?.report
  if (!report) return fallback
  if (
    research.turns.at(-1)?.id !== saved.research.turns.at(-1)?.id ||
    research.selectedReportSha256 !== saved.research.selectedReportSha256 ||
    (!research.selectedReportSha256 &&
      research.reportSelection?.preferred_report_sha256 !==
        saved.research.reportSelection?.preferred_report_sha256) ||
    JSON.stringify(research.config) !== JSON.stringify(saved.research.config) ||
    JSON.stringify(research.workflow?.document) !==
      JSON.stringify(saved.research.workflow?.document)
  )
    return fallback
  const previous = saved.research.reportStreams?.find(
    (stream) =>
      !stream.archived &&
      stream.runId === report.runId &&
      stream.turnId === report.turnId &&
      stream.attemptId === report.attemptId,
  )
  const version = research.reportVersions?.find(
    (item) => item.report_sha256 === report.reportSha256,
  )
  const retained = version
    ? version.research_id === research.id &&
      version.text === report.text &&
      (research.turns.some(
        (turn) => turn.id === version.turn_id && turn.runId === version.run_id,
      ) ||
        (version.turn_id === research.turns.at(-1)?.id &&
          research.execution?.attempts.some(
            (attempt) =>
              attempt.run_id === version.run_id && attempt.attempt_id === version.attempt_id,
          )))
    : report.published
      ? research.report === report.text &&
        JSON.stringify(research.reportIdentity) === JSON.stringify(saved.research.reportIdentity)
      : !research.report &&
        previous &&
        research.reportStreams?.some(
          (stream) =>
            !stream.archived &&
            !stream.conflicts.length &&
            stream.researchId === research.id &&
            stream.serverUrl === previous.serverUrl &&
            stream.threadId === previous.threadId &&
            stream.runId === report.runId &&
            stream.turnId === report.turnId &&
            stream.attemptId === report.attemptId &&
            stream.journalId === previous.journalId &&
            stream.unconfirmedBefore === previous.unconfirmedBefore &&
            stream.events.length >= previous.events.length &&
            previous.events.every(
              (event, index) =>
                stream.events[index] === event ||
                JSON.stringify(stream.events[index]) === JSON.stringify(event),
            ),
        )
  if (!retained) return fallback
  const ownerChanged =
    !!version &&
    (version.run_id !== report.runId ||
      version.turn_id !== report.turnId ||
      version.attempt_id !== report.attemptId ||
      version.writing_attempt_id !== report.writingAttemptId)
  const currentReview = version
    ? selectReportVersionReview(version, research.reportReviews, {
        research_id: research.id,
        run_id:
          research.execution?.run_id ??
          research.reportIdentity?.runId ??
          research.turns.at(-1)?.runId,
        turn_id: research.execution?.turn_id ?? research.turns.at(-1)?.id,
        attempt_id:
          research.execution?.attempt_id ??
          research.reportIdentity?.attemptId ??
          research.turns.at(-1)?.runId,
      })
    : selectReportReview(
        research.reportReviews,
        [research.reportReviewResult, report.review],
        (review) =>
          review.writing_attempt_id === report.writingAttemptId &&
          review.report_sha256 === report.reportSha256 &&
          reportReviewMatchesOwner(review, {
            research_id: research.id,
            run_id: report.runId,
            turn_id: report.turnId,
            attempt_id: report.attemptId,
          }),
      )
  if (
    ownerChanged ||
    (currentReview !== report.review &&
      JSON.stringify(currentReview) !== JSON.stringify(report.review)) ||
    JSON.stringify(version?.report_review_summary) !== JSON.stringify(report.reportReviewSummary)
  ) {
    const updated = {
      ...report,
      ...(ownerChanged && version
        ? {
            runId: version.run_id,
            turnId: version.turn_id,
            attemptId: version.attempt_id,
            writingAttemptId: version.writing_attempt_id,
            published: false,
            revisionProgress: version.revision_progress ?? currentReview?.revision_progress,
          }
        : {}),
      review: currentReview,
      reportReviewSummary: version?.report_review_summary,
      reportPolicyVersion: version?.report_policy_version ?? report.reportPolicyVersion,
      sourceRisk: version?.source_risk ?? report.sourceRisk,
    }
    return {
      report: updated,
      reports: saved.delivery?.reports?.map((item) =>
        item.reportSha256 === updated.reportSha256 ? updated : item,
      ),
      verification: { findings: [] },
      presentation: presentReport(research, updated),
    }
  }
  return { ...saved.delivery!, presentation: presentReport(research, report) }
}
