import { useEffect, useState } from 'react'
import { activityReason, activityTitle, type ActivityEvent } from '../data/activityEvents'
import type { LiveResearch } from '../data/liveSchema'

function clock(ms: number) {
  const seconds = Math.floor(Math.max(0, ms) / 1000)
  return [Math.floor(seconds / 60), seconds % 60].map((n) => String(n).padStart(2, '0')).join(':')
}

function active(e: ActivityEvent) {
  return e.kind === 'running' || e.kind === 'retry_wait'
}

function stage(e: ActivityEvent) {
  if (e.outcome === 'cached') return '已复用'
  if (e.kind === 'finished') return e.review?.step === 'light_review' ? '审阅已完成' : '已核验'
  if (e.kind === 'failed') return activityReason(e) ?? '本次请求失败'
  if (e.kind === 'retry_wait')
    return `${activityReason(e) ?? '请求失败'}，等待第 ${e.attempt - 1} 轮重试`
  if (e.phase === 'writing')
    return e.review?.step === 'light_review' ? '正在接收审阅结果' : '正在接收审核结果'
  if (e.phase === 'reasoning') return '已收到数据，等待正文'
  return '等待模型返回'
}

function ReviewClock({ calls, last }: { calls: ActivityEvent[]; last: ActivityEvent }) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [])
  const review = last.review!
  const light = review.step === 'light_review'
  const current = calls.filter(active)
  const complete = calls.filter((e) => !active(e))
  const row = (e: ActivityEvent) => {
    const data = e.review!
    const since = active(e) ? Math.max(0, now - Date.parse(e.at)) : 0
    const age =
      data.last_data_at && Math.max(0, Math.floor((now - Date.parse(data.last_data_at)) / 1000))
    return (
      <li key={e.call_id}>
        <strong>{activityTitle(e)}</strong>
        {' · '}
        {stage(e)}
        {e.outcome !== 'cached' && <> · {clock(e.elapsed_ms + since)}</>}
        {e.kind === 'running' && e.attempt > 1 && <> · 第 {e.attempt - 1} 轮重试</>}
        {e.kind === 'running' && (
          <div className="cw-muted">
            有效输出 {data.characters.toLocaleString('zh-CN')} 字符
            {typeof age === 'number' && <> · 最近数据 {age} 秒前</>}
          </div>
        )}
      </li>
    )
  }
  return (
    <section
      className="cw-report-review-notice"
      aria-label={light ? '独立审阅进度' : '审核进度'}
      data-testid="review-progress"
    >
      <h3>
        {light ? '正在独立审阅报告' : '正在审核报告'} ·{' '}
        {clock(review.elapsed_ms + Math.max(0, now - Date.parse(last.at)))}
        {!light && review.total > 0 && (
          <>
            {' '}
            · 已处理断言 {review.checked}/{review.total}
          </>
        )}
      </h3>
      {!light && review.total > 0 && (
        <p className="cw-muted">处理进度包含待核实断言，核验结论以报告中的证据核验为准。</p>
      )}
      <ul>{current.map(row)}</ul>
      {complete.length > 4 ? (
        <details>
          <summary>查看此前 {complete.length} 个审核步骤</summary>
          <ul>{complete.map(row)}</ul>
        </details>
      ) : complete.length > 0 ? (
        <ul>{complete.map(row)}</ul>
      ) : null}
    </section>
  )
}

export function ReviewProgress({ research }: { research: LiveResearch }) {
  const turn = research.turns.at(-1)
  const runId = research.execution?.run_id ?? turn?.runId
  const log = research.activityLogs?.find((item) => item.runId === runId)
  if (
    !log ||
    log.sealed ||
    log.gap ||
    log.conflict ||
    research.status !== 'running' ||
    (research.execution && research.execution.status !== 'accepted') ||
    log.events.some((e, i) => e.sequence !== i + 1)
  )
    return null
  const events = log.events.filter(
    (e) =>
      e.sequence > log.unconfirmedBefore &&
      e.run_id === runId &&
      e.research_id === research.id &&
      e.turn_id === turn?.id &&
      e.node_id === 'final_report_generation' &&
      !e.task_id,
  )
  const last = events.at(-1)
  if (!last?.review) return null
  const id = last.review.id
  const calls = [
    ...new Map(events.filter((e) => e.review?.id === id).map((e) => [e.call_id, e])).values(),
  ]
  return calls.some(active) ? <ReviewClock key={id} calls={calls} last={last} /> : null
}
