import { useState } from 'react'
import { choices, displayFor, proposalGenerationFailed, type ScopeSelection } from '../data/scoping'
import type { LiveTurn } from '../data/liveSchema'
import type { WorkspaceController } from '../state/useWorkspace'
import { safeHttpUrl } from '../data/live'
import './scope.css'

export function ScopeClues({
  controller,
  busy = false,
  onRetry,
}: {
  controller: WorkspaceController
  busy?: boolean
  onRetry?: () => void
}) {
  const { thread, dispatch } = controller
  const pending = !onRetry
  const hasDraft = !!thread.draft.trim()
  const canSend = !pending && !busy && hasDraft
  return (
    <div className="scope-clues">
      <label htmlFor="scope-clue">{pending ? '先写下补充线索' : '补充研究对象'}</label>
      <textarea
        id="scope-clue"
        rows={2}
        maxLength={2000}
        placeholder="输入对象全名、官网链接或其他线索"
        value={thread.draft}
        onChange={(event) => dispatch({ type: 'draft', text: event.target.value })}
        onKeyDown={(event) => {
          if (
            event.key === 'Enter' &&
            !event.shiftKey &&
            !event.nativeEvent.isComposing &&
            event.nativeEvent.keyCode !== 229
          ) {
            event.preventDefault()
            if (canSend) dispatch({ type: 'send' })
          }
        }}
      />
      <div className="scope-actions">
        <button type="button" disabled={!canSend} onClick={() => dispatch({ type: 'send' })}>
          发送线索
        </button>
        {onRetry && (
          <button type="button" disabled={busy || hasDraft} onClick={onRetry}>
            重新生成提案
          </button>
        )}
      </div>
      <p>
        {pending
          ? '新版提案生成中，草稿会保留。等待本次结束后再发送。'
          : '发送后会更新提案。确认研究范围后才会开始研究。'}
      </p>
    </div>
  )
}

export function ScopeCard({
  controller,
  turn,
  active,
  index,
}: {
  controller: WorkspaceController
  turn: LiveTurn
  active: boolean
  index: number
}) {
  const { live, thread, dispatch } = controller
  const p = turn.proposal!
  const needsInput = p.status === 'needs_input'
  const failed = proposalGenerationFailed(turn)
  const editable = active && p.status === 'ready'
  const selected = choices(turn)
  const display = displayFor(p, turn.proposalDisplay)
  const [custom, setCustom] = useState('')
  const [sending, setSending] = useState(false)
  const busy =
    sending ||
    controller.storageError ||
    live.sync[thread.id]?.state !== 'ready' ||
    !live.connection.config?.submission_recovery_version
  const save = (value: ScopeSelection) =>
    dispatch({ type: 'scope-draft', turnId: turn.id, selection: value })
  const submit = async (action: 'switch' | 'confirm' | 'revise', selection = selected) => {
    if (!active || busy) return
    setSending(true)
    try {
      const text =
        action === 'switch'
          ? '切换研究对象'
          : action === 'confirm'
            ? '确认并开始研究'
            : '重新生成提案'
      await live.send(thread, undefined, text, {
        version: 1,
        action,
        base_turn_id: turn.id,
        selection,
      })
    } finally {
      setSending(false)
    }
  }
  const count = selected.direction_ids.length + selected.custom_directions.length
  const duplicate = [...p.directions.map((d) => d.title), ...selected.custom_directions].some(
    (t) => t.toLowerCase() === custom.trim().toLowerCase(),
  )
  const add = () => {
    if (!custom.trim() || duplicate || busy || selected.custom_directions.length >= 32) return
    save({ ...selected, custom_directions: [...selected.custom_directions, custom.trim()] })
    setCustom('')
  }
  const reason = busy
    ? '正在核对提交或存储状态'
    : thread.draft.trim()
      ? '请先发送或清空输入框中的修改意见'
      : custom.trim()
        ? '请先添加或清空自填方向'
        : !count
          ? '请至少选择一个研究方向'
          : ''
  const notice = p.notice && (
    <p className="scope-notice" role="status">
      {p.notice}
    </p>
  )
  const contents = (
    <>
      {p.objects.map((o) => (
        <section key={o.slot}>
          <h4>
            {o.name} {o.status === 'recommended' && <small>待确认</small>}
            {o.status === 'missing' && <small>待补充</small>}
          </h4>
          {o.candidates.map((c) => (
            <div
              key={c.id}
              className="scope-option"
              data-chosen={selected.objects[o.slot] === c.id}
            >
              <div className="scope-row">
                <strong>{c.name}</strong>
                {selected.objects[o.slot] === c.id ? (
                  <small>{o.status === 'recommended' ? '推荐' : '已选择'}</small>
                ) : (
                  editable && (
                    <button
                      type="button"
                      disabled={busy || !!custom.trim()}
                      onClick={() =>
                        void submit('switch', {
                          ...selected,
                          objects: { ...selected.objects, [o.slot]: c.id },
                        })
                      }
                    >
                      切换至此对象
                    </button>
                  )
                )}
              </div>
              <p>{c.description}</p>
              {c.source_ids.map((id) => {
                const s = p.sources.find((item) => item.id === id)
                return (
                  s && (
                    <a key={id} href={safeHttpUrl(s.url)} target="_blank" rel="noopener noreferrer">
                      {{ search: '搜索命中', user: '用户提供', read: '已读正文' }[s.via]} ·{' '}
                      {s.title} ↗
                    </a>
                  )
                )
              })}
            </div>
          ))}
        </section>
      ))}
      {(!needsInput || p.directions.length > 0 || count > 0) && (
        <div className="scope-row">
          <h4>研究方向</h4>
          <small aria-live="polite">已选 {count} 项</small>
        </div>
      )}
      {p.directions.map((d) => {
        const checked = selected.direction_ids.includes(d.id)
        const detail = display?.questions.find((q) => q.id === d.id)
        const descriptionId = `scope-${turn.id}-${d.id}`
        return (
          <label key={d.id} className="scope-direction">
            <input
              type="checkbox"
              data-question-id={d.id}
              aria-label={d.title}
              aria-describedby={detail ? descriptionId : undefined}
              checked={checked}
              disabled={!editable || busy}
              onChange={() =>
                save({
                  ...selected,
                  direction_ids: checked
                    ? selected.direction_ids.filter((i) => i !== d.id)
                    : [...selected.direction_ids, d.id],
                })
              }
            />
            <span>
              {d.title}
              {detail && <>
                <small className="scope-origin">{{ explicit: '用户明确要求', recommended: '核心建议', optional: '可选扩展' }[detail.origin]}</small>
                <p id={descriptionId}>{detail.text}</p>
              </>}
            </span>
          </label>
        )
      })}
      {selected.custom_directions.map((t) => (
        <div className="scope-row" key={t}>
          <span>{t} <small>自填方向</small></span>
          {editable && (
            <button
              type="button"
              disabled={busy}
              aria-label={'移除方向 ' + t}
              onClick={() =>
                save({
                  ...selected,
                  custom_directions: selected.custom_directions.filter((v) => v !== t),
                })
              }
            >
              移除
            </button>
          )}
        </div>
      ))}
    </>
  )
  if (!active)
    return (
      <details className="scope-card">
        <summary>研究范围 · 第 {index} 版（只读）</summary>
        {notice}
        {contents}
      </details>
    )
  if (needsInput)
    return (
      <section className="scope-card" aria-label="研究范围提案">
        <div className="scope-row">
          <h3>{failed ? '提案生成失败' : '研究范围待补充'}</h3>
          <small>第 {index} 版</small>
        </div>
        {notice}
        <ScopeClues controller={controller} busy={busy} onRetry={() => void submit('revise')} />
        {contents}
      </section>
    )
  return (
    <section className="scope-card" aria-label="研究范围提案">
      <div className="scope-row">
        <h3>确认研究范围</h3>
        <small>第 {index} 版</small>
      </div>
      {notice}
      <p>逐项选择要回答的内容。确认后，研究将按这些问题和所选对象取证。</p>
      {contents}
      <div className="scope-add">
        <input
          aria-label="自定义研究方向"
          placeholder="添加研究方向"
          maxLength={500}
          value={custom}
          disabled={busy}
          onChange={(event) => setCustom(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
              event.preventDefault()
              add()
            }
          }}
        />
        <button
          type="button"
          disabled={busy || !custom.trim() || duplicate || selected.custom_directions.length >= 32}
          onClick={add}
        >
          添加
        </button>
      </div>
      <p aria-live="polite">
        {duplicate ? '该方向已存在' : reason || '也可以在下方输入修改意见，更新后再确认。'}
      </p>
      <button
        className="scope-start"
        type="button"
        disabled={!!reason}
        onClick={() => void submit('confirm')}
      >
        确认并开始研究
      </button>
    </section>
  )
}
