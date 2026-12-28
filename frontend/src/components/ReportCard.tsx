import { useEffect, useMemo, useRef, useState, type MouseEvent, type ReactNode } from 'react'
import { safeHttpUrl, type ReportStatus } from '../data/live'
import type { ReportReview, ResearchSource } from '../data/liveSchema'
import { outlineReport } from '../data/reportOutline'
import { decorateReviewedReport } from '../data/reviewedReport'
import { annotatePendingReport } from '../data/reportAnnotations'
import { exportReport, type ReportPresentation } from '../data/reportPresentation'
import type { ReportVerification as Verification } from '../state/useReportDelivery'
import { ReportVerification } from './ReportVerification'
import { Icon } from './Icon'
import ReportText from './ReportText'

const COLLAPSE_CHARS = 3000
const COLLAPSE_SECTIONS = 6
const SOURCES_SHOWN = 5
const PREVIEW_CHARS = 600
const SUMMARY_CHARS = 220
const NO_CITATIONS: ReadonlySet<string> = new Set()
const SUMMARY_HEADING =
  /^(?:结论摘要|核心结论|关键结论|执行摘要|内容摘要|摘要|要点摘要|(?:executive )?summary)[:：]?$/i

function preview(markdown: string, limit = PREVIEW_CHARS): string {
  if (markdown.length <= limit) return markdown
  // Keep a review link attached to the preceding sentence, even at the cutoff.
  let end = limit
  for (const match of markdown.matchAll(/\[出处\]\(#reviewed-[\w-]+\)/g)) {
    if (match.index >= end) break
    end += match[0].length
  }
  if (end >= markdown.length) return markdown
  const excerpt = markdown.slice(0, end)
  const paragraph = excerpt.lastIndexOf('\n\n')
  if (paragraph >= limit / 3) return excerpt.slice(0, paragraph)
  const sentence = excerpt.lastIndexOf('。')
  if (sentence >= limit / 2) {
    const tail = excerpt
      .slice(sentence + 1)
      .match(/^(?:\s*(?:\[出处\]\(#reviewed-[\w-]+\)|\[\d+\]))+/)
    return excerpt.slice(0, sentence + 1 + (tail?.[0].length ?? 0))
  }
  return `${excerpt}…`
}

export type ReportCardProps = {
  markdown: string
  status: ReportStatus
  draft?: { id: string; label: string }
  topic?: string
  lanes?: number
  completedTasks?: number
  retrievedCount?: number
  duration?: string
  model?: string
  disclaimer?: string
  className?: string
  testId?: string
  ariaLabel?: string
  reportReview?: ReportReview
  reviewedSources?: ResearchSource[]
  presentation?: ReportPresentation
  verification?: Verification
  versionLabel?: string
  children?: ReactNode
}

const statusLabels: Record<ReportStatus, [tone: string, label: string] | undefined> = {
  done: ['good', '已完成'],
  partial: ['warn', '部分完成'],
  demo: ['warn', '模拟内容'],
  writing: ['warn', '正在撰写'],
  unconfirmed: undefined,
}

const sectionNumber = (index: number) => String(index + 1).padStart(2, '0')
const hostOf = (url: string) => new URL(url).host.replace(/^www\./, '')
const scrollMotion = (): ScrollBehavior =>
  matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth'
const fileName = (title: string) => `${title.replace(/[\\/:*?"<>|\s]+/g, '-').slice(0, 60)}.md`

export default function ReportCard({
  markdown,
  status,
  draft,
  topic,
  lanes,
  completedTasks,
  retrievedCount = 0,
  duration,
  model,
  disclaimer,
  className = '',
  testId,
  ariaLabel,
  reportReview,
  reviewedSources,
  presentation,
  verification,
  versionLabel,
  children,
}: ReportCardProps) {
  const [decoration, setDecoration] = useState<{
    original: string
    review: ReportReview
    sources: ResearchSource[]
    result: Awaited<ReturnType<typeof decorateReviewedReport>>
  }>()
  useEffect(() => {
    if (!reportReview || !reviewedSources || status === 'writing') return
    let active = true
    void decorateReviewedReport(markdown, reportReview, reviewedSources)
      .then((result) => {
        if (active)
          setDecoration({
            original: markdown,
            review: reportReview,
            sources: reviewedSources,
            result,
          })
      })
      .catch(() => undefined)
    return () => {
      active = false
    }
  }, [markdown, reportReview, reviewedSources, status])
  const display =
    status !== 'writing' &&
    decoration?.original === markdown &&
    decoration.review === reportReview &&
    decoration.sources === reviewedSources
      ? decoration.result
      : undefined
  const annotations = useMemo(
    () =>
      annotatePendingReport(markdown, display?.markdown ?? markdown, verification?.findings ?? []),
    [markdown, display?.markdown, verification?.findings],
  )
  const displayMarkdown = annotations.markdown
  const mode = draft ? 'draft' : 'report'
  const outline = useMemo(() => outlineReport(displayMarkdown, mode), [displayMarkdown, mode])
  const { lead, conclusion, sources } = outline
  const first = outline.sections[0]
  const summary = !lead && first?.body && SUMMARY_HEADING.test(first.heading) ? first : undefined
  const sections = summary ? outline.sections.slice(1) : outline.sections
  const title = outline.title || (draft ? '报告草稿' : '研究报告')
  const collapseAt = draft || summary ? PREVIEW_CHARS : COLLAPSE_CHARS
  const collapsible =
    status !== 'writing' &&
    (markdown.length > collapseAt || outline.sections.length > COLLAPSE_SECTIONS)
  const [expanded, setExpanded] = useState(false)
  const [allSources, setAllSources] = useState(false)
  const [copied, setCopied] = useState<'done' | 'failed'>()
  const [flash, setFlash] = useState<{ index: string; at: number }>()
  const [verificationOpen, setVerificationOpen] = useState(false)
  const [selectedClaim, setSelectedClaim] = useState<number>()
  const [locating, setLocating] = useState<{
    claimId: number
    target: 'text' | 'finding'
    at: number
  }>()
  const card = useRef<HTMLElement>(null)
  const open = expanded || !collapsible
  const highlight = summary ?? (!open ? conclusion : undefined)
  const excerpt = highlight && (open ? highlight.body : preview(highlight.body, SUMMARY_CHARS))
  const visibleSections = open ? sections : sections.slice(0, summary ? 0 : 1)
  const hiddenSections = sections.length - visibleSections.length + (conclusion ? 1 : 0)
  const sourceCount = sources.length
  const shownSources = allSources ? sources : sources.slice(0, SOURCES_SHOWN)

  // The target row only exists once the longer source list has rendered.
  useEffect(() => {
    if (!flash) return
    card.current
      ?.querySelector(`[data-source-index="${flash.index}"]`)
      ?.scrollIntoView({ block: 'center', behavior: scrollMotion() })
    const timer = setTimeout(() => setFlash(undefined), 1800)
    return () => clearTimeout(timer)
  }, [flash])

  useEffect(() => {
    if (!copied) return
    const timer = setTimeout(() => setCopied(undefined), 1600)
    return () => clearTimeout(timer)
  }, [copied])

  useEffect(() => {
    if (!locating) return
    const selector =
      locating.target === 'text' ? 'data-verification-claim' : 'data-verification-finding'
    const target = card.current?.querySelector<HTMLElement>(`[${selector}="${locating.claimId}"]`)
    target?.scrollIntoView({ block: 'center', behavior: scrollMotion() })
    target?.focus({ preventScroll: true })
  }, [locating, open, verificationOpen, displayMarkdown])

  const followCitation = (event: MouseEvent) => {
    const pending = (event.target as HTMLElement).closest<HTMLElement>('[data-verification-claim]')
    if (pending) {
      const claimId = Number(pending.dataset.verificationClaim)
      if (!annotations.claims.has(claimId)) return
      setVerificationOpen(true)
      setSelectedClaim(claimId)
      setLocating({ claimId, target: 'finding', at: Date.now() })
      return
    }
    const cite = (event.target as HTMLElement).closest<HTMLElement>('[data-cite]')
    if (!cite) return
    event.preventDefault()
    const index = cite.dataset.cite!
    if (!sources.some((source) => source.index === index)) return
    setAllSources(true)
    setFlash({ index, at: Date.now() })
  }
  const exportMarkdown = exportReport(markdown, presentation, verification?.findings)
  const copy = () =>
    navigator.clipboard.writeText(exportMarkdown).then(
      () => setCopied('done'),
      () => setCopied('failed'),
    )
  const download = () => {
    const url = URL.createObjectURL(
      new Blob([exportMarkdown], { type: 'text/markdown;charset=utf-8' }),
    )
    const link = document.createElement('a')
    link.href = url
    link.download = fileName(title)
    link.click()
    URL.revokeObjectURL(url)
  }
  const toggle = () => {
    setExpanded(!open)
    if (open) card.current?.scrollIntoView({ block: 'start', behavior: scrollMotion() })
  }

  const citations = useMemo(
    () => (sources.length ? new Set(sources.map((source) => source.index)) : NO_CITATIONS),
    [sources],
  )
  const pill = draft
    ? [status === 'writing' ? 'active' : 'warn', draft.label]
    : presentation
      ? ['neutral', presentation.mainLabel]
      : statusLabels[status]
  return (
    <section
      ref={card}
      className={`cw-report-message cw-report-card ${className}`}
      data-testid={testId}
      data-writing-attempt={draft?.id}
      data-streaming={status === 'writing'}
      data-collapsed={!open}
      aria-label={ariaLabel ?? title}
      onClick={followCitation}
    >
      <header className="cw-report-head">
        <div className="cw-report-toolbar">
          <div className="cw-report-label" role={draft ? 'status' : undefined}>
            <Icon name={draft || status !== 'done' ? 'file-text' : 'file-check-2'} />
            {draft ? '报告草稿' : '研究报告'}
            {pill && (
              <span className="cw-report-status" data-tone={pill[0]}>
                {pill[1]}
              </span>
            )}
          </div>
          {draft && <span className="cw-report-hint">内容以最终确认的报告为准。</span>}
          {versionLabel && <span className="cw-report-hint">{versionLabel}</span>}
          {!draft && status !== 'writing' && (
            <div className="cw-report-actions">
              <button
                type="button"
                className="cw-icon-button"
                aria-label={copied === 'failed' ? '复制失败' : copied ? '已复制' : '复制 Markdown'}
                title={copied === 'failed' ? '复制失败' : copied ? '已复制' : '复制 Markdown'}
                onClick={copy}
              >
                <Icon name={copied === 'done' ? 'check' : copied ? 'x' : 'copy'} />
              </button>
              <button
                type="button"
                className="cw-icon-button"
                aria-label="下载 Markdown"
                title="下载 Markdown"
                onClick={download}
              >
                <Icon name="down" />
              </button>
            </div>
          )}
        </div>
        {(outline.title || !draft) && <h3 className="cw-report-title">{title}</h3>}
        {topic && topic !== title && <p className="cw-report-topic">{topic}</p>}
        {!draft && (
          <ul className="cw-report-meta">
            {completedTasks !== undefined ? (
              <li>
                <Icon name="branch" />
                已完成 {completedTasks} 个研究任务
              </li>
            ) : (
              !!lanes && (
                <li>
                  <Icon name="branch" />
                  {presentation ? `已委派 ${lanes} 个研究任务` : `${lanes} 个研究方向`}
                </li>
              )
            )}
            {retrievedCount > 0 && (
              <li>
                <Icon name="link" />
                检索来源 {retrievedCount} 条
              </li>
            )}
            <li>
              <Icon name="link" />
              {sourceCount ? `报告引用 ${sourceCount} 条` : '暂无报告引用'}
            </li>
            {duration && (
              <li>
                <Icon name="clock" />
                {duration}
              </li>
            )}
            {model && (
              <li>
                <Icon name="bot" />
                {model}
              </li>
            )}
          </ul>
        )}
      </header>
      {presentation && verification && (
        <ReportVerification
          presentation={presentation}
          verification={verification}
          open={verificationOpen}
          selectedClaim={selectedClaim}
          locatable={annotations.claims}
          onOpen={setVerificationOpen}
          onLocate={(finding) => {
            setExpanded(true)
            setSelectedClaim(finding.claimId)
            setLocating({ claimId: finding.claimId, target: 'text', at: Date.now() })
          }}
        />
      )}
      {children}
      {highlight && excerpt && (
        <aside className="cw-report-summary" aria-label={highlight.heading}>
          <h4>
            <Icon name="target" />
            {highlight.heading}
            {excerpt !== highlight.body && <small>节选</small>}
          </h4>
          <ReportText
            citations={citations}
            references={display?.references}
            pendingClaims={annotations.claims}
            selectedClaim={selectedClaim}
          >
            {excerpt}
          </ReportText>
        </aside>
      )}
      <div className="cw-report-body">
        {lead && (
          <div className="cw-report-lead">
            <ReportText
              citations={citations}
              references={display?.references}
              pendingClaims={annotations.claims}
              selectedClaim={selectedClaim}
            >
              {open ? lead : preview(lead)}
            </ReportText>
          </div>
        )}
        {visibleSections.map((section, index) => (
          <section key={`${index}-${section.heading}`} className="cw-report-section">
            <h4>
              <span className="cw-report-number" aria-hidden="true">
                {sectionNumber(index)}
              </span>
              {section.heading}
            </h4>
            <ReportText
              citations={citations}
              references={display?.references}
              pendingClaims={annotations.claims}
              selectedClaim={selectedClaim}
            >
              {open ? section.body : preview(section.body)}
            </ReportText>
          </section>
        ))}
        {open && conclusion && (
          <div className="cw-report-conclusion">
            <Icon name="target" />
            <div>
              <b>{conclusion.heading}</b>
              <ReportText
                citations={citations}
                references={display?.references}
                pendingClaims={annotations.claims}
                selectedClaim={selectedClaim}
              >
                {conclusion.body}
              </ReportText>
            </div>
          </div>
        )}
      </div>
      {collapsible && (
        <div className="cw-report-toggle">
          <button type="button" aria-expanded={open} onClick={toggle}>
            <Icon name="chevron" />
            {open ? '收起' : '展开'}
            {draft ? '草稿' : '全文'}
            {!open && !!hiddenSections && <em>还有 {hiddenSections} 节</em>}
          </button>
        </div>
      )}
      {sources.length > 0 && (
        <section className="cw-report-sources" aria-label="报告引用来源">
          <h4>引用来源 · {sources.length}</h4>
          <ol>
            {shownSources.map((source) => (
              <li
                key={`${source.index}-${source.url}`}
                data-source-index={source.index}
                data-flash={flash?.index === source.index}
              >
                <span className="cw-cite">{source.index}</span>
                <a href={safeHttpUrl(source.url)} target="_blank" rel="noopener noreferrer">
                  <span>{source.title}</span>
                  <small>{hostOf(source.url)}</small>
                </a>
              </li>
            ))}
          </ol>
          {sources.length > SOURCES_SHOWN && (
            <button type="button" onClick={() => setAllSources(!allSources)}>
              {allSources ? '收起来源' : `显示全部 ${sources.length} 条来源`}
            </button>
          )}
        </section>
      )}
      {disclaimer && (
        <footer className="cw-report-foot">
          <Icon name="info" />
          <p>{disclaimer}</p>
        </footer>
      )}
    </section>
  )
}
