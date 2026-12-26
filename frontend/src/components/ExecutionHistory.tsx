import { useId, useMemo, useState } from 'react'
import {
  durationText,
  executionHistory,
  exportDiagnostics,
  filterEvents,
  needsAttention,
  type EventFilter,
  type HistoryEntry,
  type HistoryStep,
  type StepState,
} from '../data/executionHistory'
import type { NodeDetail } from '../data/schema'
import { DeferredDetails } from './DeferredDetails'
import { Icon } from './Icon'
import './executionHistory.css'

const icons: Record<StepState, string> = {
  active: 'activity',
  retry: 'clock',
  recovered: 'reset',
  done: 'check',
  warning: 'info',
  failed: 'x',
  unknown: 'info',
  info: 'history',
}

function Step({ step, longest }: { step: HistoryStep; longest: boolean }) {
  const panel = useId()
  const [choice, setChoice] = useState<{ state: StepState; open: boolean }>()
  const expanded =
    choice?.state === step.state
      ? choice.open
      : step.state === 'active' || needsAttention(step.state)
  return (
    <li className="cw-history-step" data-state={step.state}>
      <button
        type="button"
        aria-expanded={expanded}
        aria-controls={panel}
        onClick={() => setChoice({ state: step.state, open: !expanded })}
      >
        <span className="cw-history-marker">
          <Icon name={icons[step.state]} />
        </span>
        <span className="cw-history-copy">
          <span className="cw-history-title">{step.title}</span>
          <span className="cw-history-summary">{step.summary}</span>
        </span>
        {step.duration !== undefined && (
          <span className="cw-history-time" data-longest={longest}>
            {durationText(step.duration)}
            {longest && <span>用时最长</span>}
          </span>
        )}
        <Icon name={expanded ? 'chevron' : 'next'} />
      </button>
      <div id={panel} className="cw-history-details" hidden={!expanded}>
        {expanded &&
          step.topic &&
          (step.topic.length > 110 && (step.state === 'active' || needsAttention(step.state)) ? (
            <DeferredDetails summary="任务说明">{() => <p>{step.topic}</p>}</DeferredDetails>
          ) : (
            <p>{step.topic}</p>
          ))}
        {expanded && step.details.map((text, i) => <p key={i}>{text}</p>)}
      </div>
    </li>
  )
}

function download(entries: HistoryEntry[]) {
  const url = URL.createObjectURL(
    new Blob([exportDiagnostics(entries)], { type: 'application/json' }),
  )
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = 'execution-events.json'
  anchor.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function EventRow({ entry }: { entry: HistoryEntry }) {
  const { time, title, detail, ctx, state } = entry
  const task = ctx?.source === 'research' && ctx.event.kind === 'delegated'
  return (
    <li className="cw-event" data-state={state}>
      <span className="cw-event-time">{time}</span>
      <span className="cw-event-dot" aria-hidden="true" />
      <div>
        <div className="cw-event-name">{title}</div>
        <div className="cw-event-description">
          {task || detail.length > 110 ? (
            <DeferredDetails summary={task ? '任务说明' : '查看详情'}>
              {() => <p>{detail}</p>}
            </DeferredDetails>
          ) : (
            detail
          )}
        </div>
      </div>
    </li>
  )
}

export function ExecutionHistory({
  node,
  interrupted,
}: {
  node: NodeDetail
  interrupted: boolean
}) {
  const [full, setFull] = useState(false)
  const [filter, setFilter] = useState<EventFilter>('all')
  const [query, setQuery] = useState('')
  const { entries, steps, notices, elapsed } = useMemo(
    () => executionHistory(node, interrupted),
    [node, interrupted],
  )
  const visible = full ? filterEvents(entries, filter, query) : []
  const durations = steps.flatMap((s) => (s.duration === undefined ? [] : [s.duration]))
  const longest = durations.length > 1 ? Math.max(...durations) : 0
  return (
    <div className="cw-history">
      {notices.map((message, i) => (
        <p key={i} className="cw-history-notice" role="status">
          <Icon name="info" />
          {message}
        </p>
      ))}
      {entries.length > 0 && (
        <>
          <div role="group" aria-label="执行记录视图" className="cw-history-views">
            <button type="button" aria-pressed={!full} onClick={() => setFull(false)}>
              关键步骤 <span>{steps.length}</span>
            </button>
            <button type="button" aria-pressed={full} onClick={() => setFull(true)}>
              全部事件 <span>{entries.length}</span>
            </button>
            {elapsed !== undefined && (
              <span className="cw-history-total">
                <Icon name="clock" />
                {durationText(elapsed)}
              </span>
            )}
          </div>
          {full ? (
            <>
              <div className="cw-history-tools">
                <input
                  type="search"
                  aria-label="搜索执行记录"
                  placeholder="搜索事件、查询或状态码"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
                <select
                  aria-label="筛选事件"
                  value={filter}
                  onChange={(e) => setFilter(e.target.value as EventFilter)}
                >
                  <option value="all">全部类型</option>
                  <option value="attention">仅看异常</option>
                  <option value="model">模型调用</option>
                  <option value="tool">工具调用</option>
                </select>
              </div>
              <div className="cw-history-actions">
                <span role="status">{visible.length} 条事件</span>
                <button
                  type="button"
                  onClick={() => download(visible)}
                  disabled={!visible.length}
                  title="仅导出匹配事件的诊断字段，排除正文、查询、网址和运行标识"
                >
                  <Icon name="down" />
                  导出脱敏日志
                </button>
              </div>
              {visible.length ? (
                <ol className="cw-event-list" aria-label="节点执行时间线">
                  {visible.map((entry) => (
                    <EventRow key={entry.id} entry={entry} />
                  ))}
                </ol>
              ) : (
                <p className="cw-inspector-empty">没有匹配的事件。</p>
              )}
            </>
          ) : (
            <ol className="cw-event-list" aria-label="节点执行时间线">
              {steps.map((step) => (
                <Step
                  step={step}
                  key={step.id}
                  longest={longest > 0 && step.duration === longest}
                />
              ))}
            </ol>
          )}
        </>
      )}
    </div>
  )
}
