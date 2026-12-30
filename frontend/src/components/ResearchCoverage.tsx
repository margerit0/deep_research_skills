import { useEffect, useId, useRef, useState } from 'react'
import { coverageStatusLabels, type ResearchCoverage as Coverage } from '../data/researchCoverage'
import { scopeReasons, scopeLabel, type ScopeReason } from '../data/researchExplanations'
import './researchCoverage.css'

const OPEN_EVENT = 'open-research-scope'
export function openResearchScope(researchId: string, trigger: HTMLElement) {
  const target = document.querySelector<HTMLElement>(
    `[data-testid="research-coverage"][data-context="report"][data-research-id="${CSS.escape(researchId)}"]`,
  )
  target?.dispatchEvent(new CustomEvent(OPEN_EVENT, { detail: { trigger } }))
  target?.scrollIntoView({ block: 'center', behavior: 'instant' })
}

export function ResearchCoverage({
  coverage,
  issues,
  reasons,
  researchId,
  context = 'report',
}: {
  coverage?: Coverage
  issues: readonly string[]
  reasons?: readonly ScopeReason[]
  researchId?: string
  context?: 'report' | 'inspector'
}) {
  const [expanded, setExpanded] = useState(false)
  const container = useRef<HTMLElement>(null)
  const button = useRef<HTMLButtonElement>(null)
  const first = useRef<HTMLElement>(null)
  const returnFocus = useRef<HTMLElement | null>(null)
  const detailId = useId()
  const known =
    reasons ??
    scopeReasons({
      researchCoverage: coverage,
      errors: issues.length
        ? [{ code: 'coverage_gap', message: '', node: 'supervisor_subgraph' }]
        : [],
      execution: undefined,
    })
  const label = scopeLabel(known)
  const limited = known.filter((reason) => reason.kind !== 'pending').length
  const pending = known.length - limited
  const firstReason = known[0]
  const close = () => {
    setExpanded(false)
    const previous = returnFocus.current
    ;(previous?.isConnected ? previous : button.current)?.focus()
  }
  useEffect(() => {
    const node = container.current
    const open = (event: Event) => {
      returnFocus.current =
        (event as CustomEvent<{ trigger?: HTMLElement }>).detail?.trigger ?? null
      setExpanded(true)
    }
    node?.addEventListener(OPEN_EVENT, open)
    return () => node?.removeEventListener(OPEN_EVENT, open)
  }, [researchId])
  useEffect(() => {
    if (expanded) first.current?.focus({ preventScroll: true })
  }, [expanded, researchId])
  if (!coverage && !issues.length && !known.length) return null
  const state = limited ? 'limited' : pending ? 'pending' : 'confirmed'
  return (
    <section
      ref={container}
      className="cw-research-coverage"
      data-testid="research-coverage"
      data-context={context}
      data-research-id={researchId ?? coverage?.research_id}
      data-coverage-state={state}
      aria-label="研究范围"
      onKeyDown={(event) => {
        if (event.key === 'Escape' && expanded) {
          event.preventDefault()
          event.stopPropagation()
          close()
        }
      }}
    >
      <header>
        <h4>研究范围</h4>
        <span className="cw-coverage-state" data-state={state} data-testid="coverage-count">
          {label}
          {limited || pending ? ` · ${limited || pending} 项` : ''}
        </span>
        {limited > 0 && pending > 0 && <span>另有 {pending} 项待判断</span>}
        {coverage && (
          <span className="cw-coverage-count">已记录 {coverage.source_count} 个来源</span>
        )}
      </header>
      {firstReason && (
        <div className="cw-coverage-first" data-testid="coverage-first-reason">
          <b>{firstReason.title}</b>
          <p>{firstReason.summary}</p>
        </div>
      )}
      {known.length > 0 && (
        <button
          ref={button}
          type="button"
          className="cw-quiet cw-coverage-toggle"
          aria-expanded={expanded}
          aria-controls={detailId}
          onClick={(event) => {
            if (expanded) close()
            else {
              returnFocus.current = event.currentTarget
              setExpanded(true)
            }
          }}
        >
          {expanded ? '收起研究原因' : known.length > 1 ? '查看全部原因' : '查看原因'}
        </button>
      )}
      {expanded && (
        <div id={detailId} className="cw-coverage-explanations">
          {known.map((reason, index) => (
            <article
              key={reason.key}
              ref={index === 0 ? first : undefined}
              tabIndex={-1}
              data-testid="coverage-reason"
              data-direction-id={reason.directionId}
              data-kind={reason.kind}
              aria-label={reason.title}
            >
              <h5>
                {reason.title} · {reason.kind === 'pending' ? '待判断' : '判断受限'}
              </h5>
              <p>{reason.summary}</p>
              <p>{reason.detail}</p>
              <p>
                <b>影响</b>　{reason.impact}
              </p>
              <p>
                <b>建议核对</b>　{reason.suggestion}
              </p>
              {reason.evidence.length > 0 && (
                <ul className="cw-coverage-evidence" aria-label="本项相关依据">
                  {reason.evidence.map((link) => (
                    <li key={`${link.role}-${link.url}`}>
                      <a href={link.url} target="_blank" rel="noreferrer">
                        查看{link.label}
                      </a>
                    </li>
                  ))}
                </ul>
              )}
            </article>
          ))}
          <button type="button" className="cw-quiet cw-coverage-toggle" onClick={close}>
            返回研究范围摘要
          </button>
        </div>
      )}
      {!!coverage?.explanation?.omitted_count && (
        <p className="cw-coverage-notes">
          另有 {coverage.explanation.omitted_count}{' '}
          条原因明细未展示；以上仅为已公开条目，并非完整确认。
        </p>
      )}
      {!!coverage?.directions.length && (
        <details className="cw-coverage-directions">
          <summary>查看已记录方向</summary>
          <ul>
            {coverage.directions.map((direction) => (
              <li
                key={direction.id}
                data-direction-id={direction.id}
                data-status={direction.status}
              >
                <b>{direction.text}</b> · {coverageStatusLabels[direction.status]}
                {!!direction.dimensions.length && (
                  <p>必要维度：{direction.dimensions.join('、')}</p>
                )}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  )
}
