import { useState } from 'react'
import { choices, type ScopeSelection } from '../data/scoping'
import type { LiveTurn } from '../data/liveSchema'
import type { WorkspaceController } from '../state/useWorkspace'
import { safeHttpUrl } from '../data/live'
import './scope.css'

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
  const selected = choices(turn)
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
        : p.status !== 'ready'
          ? '提案尚未就绪，请补充线索或重试'
          : !count
            ? '请至少选择一个研究方向'
            : ''
  const contents = (
    <>
      {p.notice && (
        <p className="scope-notice" role="status">
          {p.notice}
        </p>
      )}
      {p.objects.map((o) => (
        <section key={o.slot}>
          <h4>
            {o.name} {o.status === 'recommended' && <small>待确认</small>}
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
                  active && (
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
      <div className="scope-row">
        <h4>研究方向</h4>
        <small>已选 {count} 项</small>
      </div>
      {p.directions.map((d) => {
        const checked = selected.direction_ids.includes(d.id)
        return (
          <label key={d.id}>
            <input
              type="checkbox"
              checked={checked}
              disabled={!active || busy}
              onChange={() =>
                save({
                  ...selected,
                  direction_ids: checked
                    ? selected.direction_ids.filter((i) => i !== d.id)
                    : [...selected.direction_ids, d.id],
                })
              }
            />
            {d.title}
          </label>
        )
      })}
      {selected.custom_directions.map((t) => (
        <div className="scope-row" key={t}>
          <span>{t}</span>
          {active && (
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
        {contents}
      </details>
    )
  return (
    <section className="scope-card" aria-label="研究范围提案">
      <div className="scope-row">
        <h3>确认研究范围</h3>
        <small>第 {index} 版</small>
      </div>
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
      {p.status === 'needs_input' && (
        <button
          type="button"
          disabled={busy || !!thread.draft.trim()}
          onClick={() => void submit('revise')}
        >
          重新生成提案
        </button>
      )}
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
