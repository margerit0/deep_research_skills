import { safeHttpUrl } from './live'
import type {
  LiveResearch,
  LiveThread,
  ReportReviewResult,
  ReportStream,
  ResearchSource,
  LightReviewSummary,
} from './liveSchema'
import { reportDigest } from './reportDigest'
import { lightReportSummary } from './lightReportReview'
import { writingDrafts } from './reportEvents'
import type { RevisionProgress } from './reportVersions'
import {
  reportReviewMatchesOwner,
  selectReportReview,
  selectReportVersionReview,
} from './reportVersions'
import remarkGfm from 'remark-gfm'
import remarkParse from 'remark-parse'
import { unified } from 'unified'

type MarkdownNode = {
  type: string
  position?: { start: { offset?: number }; end: { offset?: number } }
  children?: MarkdownNode[]
}
const markdownParser = unified().use(remarkParse).use(remarkGfm)
function descendants(node: MarkdownNode, type: string): MarkdownNode[] {
  return node.type === type
    ? [node]
    : (node.children?.flatMap((child) => descendants(child, type)) ?? [])
}

/** Reconstruct context for saved spans, without repartitioning or renumbering. */
function semanticTexts(
  report: string,
  review: Extract<ReportReviewResult, { status: 'completed' }>,
  positions: Map<number, { start: number; end: number; text: string }>,
) {
  const tree = markdownParser.parse(report) as MarkdownNode
  const raw = (node: MarkdownNode) =>
    report.slice(node.position?.start.offset ?? 0, node.position?.end.offset ?? 0)
  const cellText = (node: MarkdownNode) =>
    stripCandidate(
      stripCandidate(raw(node))
        .replace(/^\|/, '')
        .replace(/(?<!\\)\|$/, ''),
    )
  const headings = descendants(tree, 'heading').filter((heading) => {
    const start = heading.position?.start.offset ?? 0,
      end = heading.position?.end.offset ?? 0
    return ![...positions.values()].some((position) => position.start < end && position.end > start)
  })
  const tables = descendants(tree, 'table')
  const texts = new Map<number, string>()
  let headingCursor = 0
  let pending = ''
  for (const [id, position] of positions) {
    while (
      headingCursor < headings.length &&
      (headings[headingCursor].position?.end.offset ?? Infinity) <= position.start
    ) {
      const heading = headings[headingCursor++]
      const start = heading.position?.start.offset ?? 0
      let end = heading.position?.end.offset ?? start
      const newline = report.slice(end).match(/^(?:\r\n?|\n)/)?.[0]
      if (newline) end += newline.length
      const blank = report.slice(end).match(/^[ \t]*(?:\r\n?|\n)/)?.[0]
      if (blank) end += blank.length
      pending += report.slice(start, end)
    }
    const kind = review.claim_locations?.[id - 1]?.kind
    let prefix = ''
    if (kind === 'table') {
      for (const table of tables) {
        const rows = table.children ?? []
        for (const [rowIndex, row] of rows.entries()) {
          const cells = row.children ?? []
          const index = cells.findIndex(
            (cell) =>
              (cell.position?.start.offset ?? Infinity) <= position.start &&
              (cell.position?.end.offset ?? -1) >= position.end,
          )
          if (index < 0 || rowIndex === 0) continue
          const columns = (rows[0]?.children ?? []).map(cellText)
          const name = cellText(cells[0])
          const label =
            cells.length > 1 &&
            !!name &&
            [...name].length <= 32 &&
            !/\[\d{1,3}\](?!\()|https?:\/\//i.test(name) &&
            (!columns[0] ||
              /^(?:(?:比较|对比)?(?:维度|项目|项|指标|特性|功能|类别|参数|场景|对象|名称|条件|要点)|工具|产品|服务|平台|方案|框架|feature|metric|category|item|product|tool|name)$/i.test(
                columns[0],
              )) &&
            cells.slice(1).some(cellText)
          const context: string[] = []
          if (label) context.push(`${columns[0]}：${name}`)
          if (index < columns.length) context.push(columns[index])
          prefix = context.join(' | ') + ' | '
        }
      }
    } else if (kind === 'heading' || kind === 'list') {
      const lineStart =
        Math.max(
          report.lastIndexOf('\n', position.start - 1),
          report.lastIndexOf('\r', position.start - 1),
        ) + 1
      const before = report.slice(lineStart, position.start)
      if (kind === 'heading' && /^[ \t]{0,3}#{1,6}[ \t]+(?:[\d.、)．]+[ \t]*)?$/.test(before))
        prefix = before
      else if (kind === 'list' && /^(?:[ \t]*(?:>|[-*+]|\d+[.)])[ \t]*)+$/.test(before))
        prefix = before.trimStart()
    }
    const scoped = ['scope', 'scope_candidate', 'presentation_candidate'].includes(kind ?? '')
    texts.set(id, (scoped ? '' : pending) + prefix + position.text)
    if (!scoped) pending = ''
  }
  return texts
}

export type ConfirmedReport = {
  text: string
  runId: string
  turnId: string
  attemptId?: string
  writingAttemptId: string
  reportSha256: string
  published: boolean
  review?: ReportReviewResult
  revisionProgress?: RevisionProgress
  retentionReason?: string
  versionId?: string
  reportPolicyVersion?: 2
  reportReviewSummary?: LightReviewSummary
  parentReportSha256?: string | null
  sourceRisk?: boolean
}
export type VerificationFinding = {
  claimId: number
  message: string
  start?: number
  end?: number
  text?: string
}
export type ReportVerification = {
  positionIds?: number[]
  eligibleIds?: number[]
  verifiedIds?: number[]
  pendingIds?: number[]
  findings: VerificationFinding[]
  warnings?: string[]
  suggestions?: string[]
}

const confirmedStreams = new WeakMap<ReportStream, Promise<ConfirmedReport[]>>()
const hashes = new Map<string, Promise<string>>()
function digest(text: string) {
  let result = hashes.get(text)
  if (!result) {
    result = reportDigest(text)
    hashes.set(text, result)
    if (hashes.size > 2048) hashes.delete(hashes.keys().next().value!)
  }
  return result
}

export function validReportBody(text: string) {
  const normalized = stripCandidate(text)
  return !!normalized && [...text].length <= 1_000_000 && !normalized.startsWith('## 研究未完成')
}

// Match Python str.strip(), including NEL/control separators and excluding BOM.
// JavaScript trim() has a different Unicode whitespace set.
function stripCandidate(text: string) {
  return text.replace(
    /^[\t-\r \u001c-\u001f\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+|[\t-\r \u001c-\u001f\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+$/g,
    '',
  )
}

async function confirmStream(stream: ReportStream) {
  if (stream.archived || stream.conflicts.length) return []
  let result = confirmedStreams.get(stream)
  if (!result) {
    result = (async () => {
      const reports: ConfirmedReport[] = []
      for (const draft of writingDrafts(stream)) {
        if (draft.state !== 'finished' || !draft.sha256) continue
        // Events use raw UTF-8 offsets; the server hashes the stripped candidate.
        const text = stripCandidate(draft.text)
        if (
          !validReportBody(text) ||
          [...draft.text].length > 1_000_000 ||
          (await digest(text)) !== draft.sha256
        )
          continue
        reports.push({
          text,
          runId: stream.runId,
          turnId: stream.turnId,
          attemptId: stream.attemptId,
          writingAttemptId: draft.id,
          reportSha256: draft.sha256,
          published: false,
        })
      }
      return reports
    })()
    confirmedStreams.set(stream, result)
  }
  return result
}

/** Reading eligibility never changes the run, receipt or formal report fields. */
export async function confirmResearchReports(
  research: LiveResearch,
  thread?: LiveThread,
): Promise<ConfirmedReport[]> {
  try {
    return await confirmOwnedReports(research, thread)
  } catch {
    return []
  }
}

async function confirmOwnedReports(
  research: LiveResearch,
  thread?: LiveThread,
): Promise<ConfirmedReport[]> {
  if (
    !globalThis.crypto?.subtle ||
    research.errors.some((error) => error.code === 'state_mismatch')
  )
    return []
  const turn = research.turns.at(-1)!
  const latestReview = research.reportReviews
    ? research.reportReviews.at(-1)
    : research.reportReviewResult
  const terminal = research.status !== 'running'
  const reports: ConfirmedReport[] = []
  // New ledgers preserve every independently confirmed complete manuscript.
  // Their reviews stay attached to their own body and writing identity.
  const versions = new Map(
    (research.reportVersions ?? []).map((version) => [version.report_sha256, version]),
  )
  for (const version of [...versions.values()].reverse()) {
    const owned =
      version.research_id === research.id &&
      (research.turns.some(
        (item) => item.id === version.turn_id && item.runId === version.run_id,
      ) ||
        (version.turn_id === turn.id &&
          research.execution?.attempts.some(
            (item) => item.run_id === version.run_id && item.attempt_id === version.attempt_id,
          )))
    if (
      !owned ||
      !validReportBody(version.text) ||
      (await digest(version.text)) !== version.report_sha256
    )
      continue
    const review = selectReportVersionReview(version, research.reportReviews, {
      research_id: research.id,
      run_id: research.execution?.run_id ?? research.reportIdentity?.runId ?? turn.runId,
      turn_id: research.execution?.turn_id ?? turn.id,
      attempt_id:
        research.execution?.attempt_id ?? research.reportIdentity?.attemptId ?? turn.runId,
    })
    const invalidHistory =
      !!version.review_history?.length && version.review_history.at(-1) === undefined
    const unconfirmedSummary =
      !review && (invalidHistory || !!version.review) && version.report_review_summary
        ? {
            ...version.report_review_summary,
            status: 'unavailable' as const,
            issues: undefined,
            reason: 'review_result_invalid' as const,
          }
        : version.report_review_summary
    const report: ConfirmedReport = {
      text: version.text,
      reportSha256: version.report_sha256,
      runId: version.run_id,
      turnId: version.turn_id,
      attemptId: version.attempt_id,
      writingAttemptId: version.writing_attempt_id,
      published: false,
      review,
      versionId: version.version_id,
      revisionProgress: version.revision_progress ?? review?.revision_progress,
      retentionReason: version.retention_reason,
      reportPolicyVersion: version.report_policy_version ?? research.config.report_policy_version,
      reportReviewSummary: unconfirmedSummary,
      parentReportSha256: version.parent_report_sha256,
      sourceRisk: version.source_risk,
    }
    if (lightReportSummary(report)) report.revisionProgress = undefined
    reports.push(report)
  }
  const hasVersionLedger = reports.length > 0
  if (research.report && validReportBody(research.report)) {
    const hash = await digest(research.report)
    const identity = research.reportIdentity
    const published =
      terminal &&
      ['succeeded', 'partial'].includes(research.status) &&
      (!identity || (identity.runId === turn.runId && identity.turnId === turn.id))
    const matches = (item: ReportReviewResult | undefined) =>
      !!item &&
      item.report_sha256 === hash &&
      (!identity || item.writing_attempt_id === identity.writingAttemptId) &&
      reportReviewMatchesOwner(item, {
        research_id: research.id,
        run_id: identity?.runId ?? turn.runId,
        turn_id: identity?.turnId ?? turn.id,
        attempt_id: identity?.attemptId ?? research.execution?.attempt_id,
      })
    const review = selectReportReview(
      research.reportReviews,
      [research.reportReviewResult, research.reportReview],
      matches,
    )
    const existing = reports.find((report) => report.reportSha256 === hash)
    if (existing) {
      existing.published =
        published &&
        !lightReportSummary(existing) &&
        !!identity &&
        existing.runId === identity.runId &&
        existing.turnId === identity.turnId &&
        existing.attemptId === identity.attemptId &&
        existing.writingAttemptId === identity.writingAttemptId
    } else
      reports.push({
        text: research.report,
        published:
          published &&
          research.config.report_policy_version !== 2 &&
          !(review && 'review_strategy' in review && review.review_strategy === 'light'),
        reportSha256: hash,
        runId: identity?.runId ?? turn.runId ?? '',
        turnId: identity?.turnId ?? turn.id,
        attemptId: identity?.attemptId,
        writingAttemptId: identity?.writingAttemptId ?? review?.writing_attempt_id ?? '',
        review,
        reportPolicyVersion: research.config.report_policy_version,
      })
  }
  for (const stream of [...(research.reportStreams ?? [])].reverse()) {
    if (
      stream.archived ||
      stream.conflicts.length ||
      stream.researchId !== research.id ||
      stream.turnId !== turn.id ||
      (thread && (stream.serverUrl !== thread.serverUrl || stream.threadId !== thread.threadId))
    )
      continue
    const attempt = research.execution?.attempts.find((item) => item.run_id === stream.runId)
    const owned = attempt
      ? attempt.attempt_id === stream.attemptId
      : stream.runId === turn.runId &&
        stream.attemptId === (research.execution?.attempt_id ?? turn.runId)
    if (!owned) continue
    for (const candidate of [...(await confirmStream(stream))].reverse()) {
      const matching =
        latestReview?.writing_attempt_id === candidate.writingAttemptId &&
        latestReview.report_sha256 === candidate.reportSha256 &&
        reportReviewMatchesOwner(latestReview, {
          research_id: research.id,
          run_id: candidate.runId,
          turn_id: candidate.turnId,
          attempt_id: candidate.attemptId,
        })
          ? latestReview
          : undefined
      // A final checkpoint chooses its actual reviewed version, not any older
      // successful write which happens to remain in the journal.
      if (terminal && latestReview && !matching && !hasVersionLedger) continue
      const draft = writingDrafts(stream).find((item) => item.id === candidate.writingAttemptId)
      if (draft?.failedAfterFinish && !matching) continue
      if (!reports.some((item) => item.reportSha256 === candidate.reportSha256))
        reports.push({
          ...candidate,
          review: matching,
          revisionProgress: matching?.revision_progress,
          reportPolicyVersion: research.config.report_policy_version,
        })
    }
  }
  const execution = research.execution
  if (turn.submissionVersion === 1 && execution?.status === 'accepted') {
    // The original managed reader confirms its current complete manuscript
    // through the terminal receipt and checkpoint. Drafts remain in the stream.
    return reports.filter(
      (report) =>
        !!lightReportSummary(report) ||
        report.runId !== execution.run_id ||
        report.turnId !== execution.turn_id ||
        (report.attemptId ?? execution.attempt_id) !== execution.attempt_id,
    )
  }
  return reports
}

const verificationCache = new WeakMap<
  ReportReviewResult,
  Map<string, Promise<ReportVerification>>
>()

/** Validate server code-point spans against the original report before locating. */
export async function reportVerification(
  report: ConfirmedReport,
  sources?: ResearchSource[],
  research?: LiveResearch,
): Promise<ReportVerification> {
  if (lightReportSummary(report)) return { findings: [] }
  const review = report.review
  if (
    !review ||
    !globalThis.crypto?.subtle ||
    review.report_sha256 !== report.reportSha256 ||
    review.writing_attempt_id !== report.writingAttemptId ||
    (await digest(report.text)) !== review.report_sha256
  )
    return { findings: [] }
  let cache = verificationCache.get(review)
  if (!cache) {
    cache = new Map()
    verificationCache.set(review, cache)
  }
  const key =
    report.reportSha256 +
    '\0' +
    JSON.stringify(sources ?? []) +
    '\0' +
    JSON.stringify(research?.turns.map((t) => [t.id, t.taskId]))
  let result = cache.get(key)
  if (!result) {
    result = verify(report, sources, research)
    cache.set(key, result)
  }
  return result
}

async function verify(
  report: ConfirmedReport,
  sources?: ResearchSource[],
  research?: LiveResearch,
): Promise<ReportVerification> {
  const review = report.review!
  if (review.status !== 'completed') return { findings: [] }
  const value: ReportVerification = {
    findings: [],
    warnings: review.warnings,
    suggestions: review.suggestions,
  }
  // Light review is advisory only. It has no claim proof or verification
  // spans, so keep its categories visible without manufacturing findings.
  if ('review_strategy' in review && review.review_strategy === 'light') return value
  const offsets = [0]
  for (const point of report.text) offsets.push(offsets.at(-1)! + point.length)
  const positions = new Map<number, { start: number; end: number; text: string }>()
  let reliable = review.claim_parser_version === 2 && !!review.claim_locations?.length
  let previous = 0
  for (const [index, location] of (review.claim_locations ?? []).entries()) {
    if (
      !reliable ||
      location.start < previous ||
      location.end <= location.start ||
      location.end >= offsets.length
    ) {
      reliable = false
      break
    }
    const start = offsets[location.start],
      end = offsets[location.end]
    const text = report.text.slice(start, end)
    if ((await digest(text)) !== location.sha256) {
      reliable = false
      break
    }
    positions.set(index + 1, { start, end, text })
    previous = location.end
  }
  if (!reliable) positions.clear()
  else value.positionIds = [...positions.keys()]
  const unique = (ids: number[]) => [...new Set(ids)].sort((a, b) => a - b)
  const summary = review.verification_summary
  const issues = 'issues' in review ? review.issues : []
  const ids = review.issue_claim_ids?.length === issues.length ? review.issue_claim_ids : undefined
  const findings =
    summary?.findings.map((item) => ({ claimId: item.claim_id, message: item.message })) ??
    issues.map((message, index) => ({ claimId: ids?.[index] ?? 0, message }))
  const structured =
    review.issue_set?.report_sha256 === report.reportSha256
      ? review.issue_set.issues
          .filter((issue) => issue.status !== 'resolved')
          .flatMap((issue) => {
            const targets =
              ['single', 'joint'].includes(issue.location) && issue.target_ids.length
                ? issue.target_ids
                : [0]
            return targets.map((claimId) => ({ claimId, message: issue.reason }))
          })
      : []
  findings.push(...structured)
  const explicitBlocked = new Set([
    ...(review.rejected_source_support ?? []).map((item) => item.claim_id),
    ...(ids ?? []).filter((id) => id > 0),
    ...(summary?.findings.map((item) => item.claim_id).filter((id) => id > 0) ?? []),
    ...structured.map((item) => item.claimId).filter((id) => id > 0),
  ])
  if (
    reliable &&
    summary?.eligible_ids &&
    summary.verified_ids &&
    summary.pending_ids &&
    summary.eligible_ids.every((id) => positions.has(id)) &&
    summary.findings.every((item) => !item.claim_id || positions.has(item.claim_id)) &&
    summary.verified_ids.every((id) => !explicitBlocked.has(id))
  ) {
    value.eligibleIds = unique(summary.eligible_ids)
    value.verifiedIds = unique(summary.verified_ids)
    value.pendingIds = unique(summary.pending_ids)
  } else if (reliable && !summary) {
    const support = (
      'source_support' in review ? review.source_support : review.verified_claim_support
    ) as Array<{
      claim_id: number
      claim_sha256: string
      group_sha256?: string
      evidence: Array<{
        url: string
        body_sha256?: string
        quote_sha256?: string
        start?: number
        end?: number
      }>
      task_replies?: Array<{ task_id: string; turn_id: string }>
      scope_note?: boolean
      scope_candidate?: boolean
      scope_verification?: {
        report_sha256: string
        claim_step_sha256: string
        claim_receipt_key: string
        excerpt_step_sha256: string
        excerpt_receipt_key: string
      }
      presentation_note?: boolean
      presentation_verification?: {
        report_sha256: string
        claim_step_sha256: string
        claim_receipt_key: string
        excerpt_step_sha256: string
        excerpt_receipt_key: string
      }
    }>
    // Missing proof metadata is unknown, not a zero score or an empty set.
    if (support) {
      const semantic = semanticTexts(report.text, review, positions)
      const semanticHashes = new Map<number, string>()
      for (const [id, text] of semantic) semanticHashes.set(id, await digest(text))
      const aliases = new Map<number, string>()
      const aliasLabels = new Set<number>()
      for (const [id, label] of positions) {
        const target = positions.get(id + 1)
        const labelText = semantic.get(id)!
        const lineStart =
          Math.max(
            report.text.lastIndexOf('\n', label.start - 1),
            report.text.lastIndexOf('\r', label.start - 1),
          ) + 1
        if (
          target &&
          /^(?:#{1,6}[ \t]+[^\n]+\n+)*(?:\*\*[^*\n]{1,50}[。！？.]\*\*|__[^_\n]{1,50}[。！？.]__)$/.test(
            labelText,
          ) &&
          !report.text.slice(lineStart, label.start).trim() &&
          /^[ \t]{1,100}$/.test(report.text.slice(label.end, target.start)) &&
          !/^(?:\*\*|__|#)/.test(semantic.get(id + 1)!)
        ) {
          aliases.set(id + 1, await digest(labelText + ' ' + semantic.get(id + 1)!))
          aliasLabels.add(id)
        }
      }
      const matchesClaim = (item: {
        claim_id: number
        claim_sha256: string
        group_sha256?: string
      }) => {
        const expected = semanticHashes.get(item.claim_id)
        const joined = aliases.get(item.claim_id)
        return (
          !!expected &&
          (joined
            ? item.claim_sha256 === joined ||
              (item.group_sha256 === joined && item.claim_sha256 === expected)
            : item.claim_sha256 === expected && !item.group_sha256)
        )
      }
      const validSupport = support.filter(matchesClaim)
      const rejectedTargets = (review.rejected_source_support ?? [])
        .filter(matchesClaim)
        .map((item) => item.claim_id)
      const excluded = new Set<number>(aliasLabels)
      for (const [index, location] of review.claim_locations!.entries())
        if (['scope', 'structure', 'heading_alias'].includes(location.kind ?? ''))
          excluded.add(index + 1)
      const noteProof = (proof: (typeof support)[number]['scope_verification']) =>
        !!proof &&
        proof.report_sha256 === report.reportSha256 &&
        [proof.claim_step_sha256, 'validated_review_v1:' + proof.claim_step_sha256].includes(
          proof.claim_receipt_key,
        ) &&
        [proof.excerpt_step_sha256, 'validated_review_v1:' + proof.excerpt_step_sha256].includes(
          proof.excerpt_receipt_key,
        )
      for (const item of validSupport) {
        const kind = review.claim_locations![item.claim_id - 1]?.kind
        const scope =
          item.scope_note &&
          (kind === 'scope' || (kind === 'scope_candidate' && noteProof(item.scope_verification)))
        const presentation =
          item.presentation_note &&
          kind === 'presentation_candidate' &&
          noteProof(item.presentation_verification)
        if (aliasLabels.has(item.claim_id) || scope || presentation) excluded.add(item.claim_id)
      }
      const eligible = [...positions.keys()].filter((id) => !excluded.has(id))
      const allowed = sources
        ? new Set(sources.map((item) => safeHttpUrl(item.url)).filter(Boolean))
        : undefined
      const blocked = new Set([...rejectedTargets, ...(ids ?? []).filter((id) => id > 0)])
      const verified = new Set<number>()
      for (const item of validSupport) {
        if (
          !positions.has(item.claim_id) ||
          excluded.has(item.claim_id) ||
          blocked.has(item.claim_id)
        )
          continue
        if (item.scope_candidate) continue
        const web =
          item.evidence.length > 0 &&
          item.evidence.every((anchor) => {
            const url = safeHttpUrl(anchor.url)
            return (
              !!url &&
              (!allowed || allowed.has(url)) &&
              !!anchor.body_sha256 &&
              !!anchor.quote_sha256 &&
              anchor.start !== undefined &&
              anchor.end !== undefined &&
              anchor.end > anchor.start
            )
          })
        const replies =
          !!item.task_replies?.length &&
          !!research &&
          item.task_replies.every((reply) =>
            research.turns.some(
              (turn) => turn.id === reply.turn_id && turn.taskId === reply.task_id,
            ),
          )
        if (web || replies) verified.add(item.claim_id)
      }
      const locatedBlock =
        (ids ?? []).some((id) => id > 0 && positions.has(id)) ||
        rejectedTargets.some((id) => positions.has(id))
      if (verified.size > 0 || locatedBlock) {
        value.eligibleIds = unique(eligible)
        value.verifiedIds = unique([...verified])
        value.pendingIds = eligible.filter((id) => !verified.has(id))
      }
    }
  }
  for (const id of value.pendingIds ?? [])
    if (!findings.some((item) => item.claimId === id))
      findings.push({ claimId: id, message: '该处尚缺充分核验依据。' })
  const seen = new Set<string>()
  for (const finding of findings) {
    const key = finding.claimId + '\0' + finding.message
    if (seen.has(key)) continue
    seen.add(key)
    value.findings.push({ ...finding, ...(positions.get(finding.claimId) ?? {}) })
  }
  return value
}
