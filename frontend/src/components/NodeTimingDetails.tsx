import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { executionHistory, preciseDurationText, type HistoryStep } from '../data/executionHistory'
import type { NodeDetail } from '../data/schema'

function TimingRows({ rows, label }: { rows: HistoryStep[]; label: string }) {
  return (
    <>
      <h4>{label}</h4>
      <ol aria-label={label}>
        {rows.map((row) => (
          <li key={row.id} data-state={row.state}>
            <div className="cw-timing-row">
              <span>{row.title}</span>
              <strong>
                {row.duration === undefined ? '未记录' : preciseDurationText(row.duration)}
              </strong>
            </div>
            <p>{row.summary}</p>
            {['retry', 'recovered', 'failed', 'warning'].includes(row.state) &&
              row.details.map((detail, index) => <p key={index}>{detail}</p>)}
          </li>
        ))}
      </ol>
    </>
  )
}

export function NodeTimingDetails({
  node,
  actualMode,
  interrupted,
}: {
  node: NodeDetail
  actualMode: boolean
  interrupted: boolean
}) {
  const id = useId()
  const anchor = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const popup = useRef<HTMLDivElement>(null)
  const leaveTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const [open, setOpen] = useState(false)
  const history = useMemo(
    () => (open ? executionHistory(node, interrupted) : undefined),
    [open, node, interrupted],
  )
  const calls = history?.calls ?? []
  const callIds = new Set(calls.map((call) => call.id))
  const steps =
    history?.steps.filter((step) => step.duration !== undefined && !callIds.has(step.id)) ?? []
  const cancelClose = useCallback(() => {
    clearTimeout(leaveTimer.current)
  }, [])
  const show = useCallback(() => {
    cancelClose()
    setOpen(true)
  }, [cancelClose])
  const close = useCallback(() => {
    cancelClose()
    setOpen(false)
  }, [cancelClose])
  const scheduleClose = useCallback(() => {
    cancelClose()
    leaveTimer.current = setTimeout(() => {
      if (
        !anchor.current?.matches(':hover') &&
        !popup.current?.matches(':hover') &&
        document.activeElement !== trigger.current
      )
        setOpen(false)
    }, 150)
  }, [cancelClose])

  useEffect(() => cancelClose, [cancelClose])
  useLayoutEffect(() => {
    if (!open || !popup.current || !anchor.current) return
    const element = popup.current
    element.showPopover()
    const position = () => {
      const target = anchor.current!.getBoundingClientRect()
      const rect = element.getBoundingClientRect()
      const below = window.innerHeight - target.bottom - 8
      const above = target.top - 8
      const top =
        rect.height > below && above > below ? target.top - rect.height - 8 : target.bottom + 8
      element.style.left = `${Math.max(12, Math.min(target.left + target.width / 2 - rect.width / 2, window.innerWidth - rect.width - 12))}px`
      element.style.top = `${Math.max(12, Math.min(top, window.innerHeight - rect.height - 12))}px`
    }
    position()
    const observer = new ResizeObserver(position)
    observer.observe(element)
    return () => {
      observer.disconnect()
      if (element.matches(':popover-open')) element.hidePopover()
    }
  }, [open])
  useEffect(() => {
    if (!open) return
    const keydown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.preventDefault()
      event.stopPropagation()
      close()
    }
    const outside = (event: PointerEvent) => {
      if (!anchor.current?.contains(event.target as Node)) close()
    }
    const scroll = (event: Event) => {
      if (event.target instanceof Node && event.target.contains(anchor.current)) close()
    }
    document.addEventListener('keydown', keydown, true)
    document.addEventListener('pointerdown', outside, true)
    document.addEventListener('scroll', scroll, true)
    window.addEventListener('resize', close)
    window.addEventListener('blur', close)
    return () => {
      document.removeEventListener('keydown', keydown, true)
      document.removeEventListener('pointerdown', outside, true)
      document.removeEventListener('scroll', scroll, true)
      window.removeEventListener('resize', close)
      window.removeEventListener('blur', close)
    }
  }, [open, close])

  return (
    <div
      className="cw-timing-stat"
      ref={anchor}
      onPointerEnter={(event) => {
        if (event.pointerType !== 'touch') show()
      }}
      onPointerLeave={(event) => {
        if (event.pointerType !== 'touch') scheduleClose()
      }}
    >
      <dt>已用时</dt>
      <dd>
        <button
          type="button"
          ref={trigger}
          aria-label={`查看${node.title}的用时详情`}
          aria-describedby={open ? id : undefined}
          onFocus={show}
          onBlur={scheduleClose}
          onClick={show}
        >
          {node.duration}
        </button>
        <div
          id={id}
          ref={popup}
          popover="manual"
          role="tooltip"
          aria-label="用时详情"
          className="cw-timing-popover"
        >
          {open && (
            <>
              <h3>用时详情</h3>
              <div className="cw-timing-row cw-timing-total">
                <span>总用时</span>
                <strong>{node.duration === '—' ? '未记录' : node.duration}</strong>
              </div>
              {node.elapsedMs !== undefined && <p>{preciseDurationText(node.elapsedMs)}</p>}
              {!!node.previousElapsedMs && node.elapsedMs !== undefined && (
                <div className="cw-timing-runs">
                  <div className="cw-timing-row">
                    <span>此前执行</span>
                    <span>{preciseDurationText(node.previousElapsedMs)}</span>
                  </div>
                  <div className="cw-timing-row">
                    <span>当前执行</span>
                    <span>{preciseDurationText(node.elapsedMs - node.previousElapsedMs)}</span>
                  </div>
                  <p>不含两次执行之间的等待。</p>
                </div>
              )}
              {steps.length > 0 && <TimingRows rows={steps} label="步骤用时" />}
              {calls.length > 0 && <TimingRows rows={calls} label="调用用时" />}
              {!steps.length && !calls.length && (
                <p className="cw-timing-empty">
                  {node.status === 'pending'
                    ? '尚未执行，暂无用时记录。'
                    : actualMode
                      ? '暂无可核对的分项用时记录。'
                      : '模拟数据暂无可核对的分项用时记录。'}
                </p>
              )}
              {history?.notices.map((notice, index) => (
                <p className="cw-timing-notice" key={index}>
                  {notice}
                </p>
              ))}
              {(steps.length > 0 || calls.length > 0) && (
                <p className="cw-timing-note">
                  耗时截至最近一次事件。调用含重试等待，步骤与调用可能并行或嵌套，不相加作为总用时。
                </p>
              )}
            </>
          )}
        </div>
      </dd>
    </div>
  )
}
