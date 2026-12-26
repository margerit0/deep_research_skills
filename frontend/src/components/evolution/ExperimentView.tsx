import { useCallback, useEffect, useRef, useState } from 'react'
import { Check, Download, Play, RefreshCw, ShieldCheck, Undo2 } from 'lucide-react'
import { errorText, evolution, splits, stages } from '../../api/skillEvolution'
import type { Candidate, Experiment } from '../../api/skillEvolution'
import { Comparison, percent } from './Comparison'
import { jsonFile } from './NewExperiment'
import {
  metrics,
  parameters,
  short,
  skillTitle,
  splitLabels,
  stageLabels,
  stateLabels,
} from './labels'

const actions = {
  development: '运行开发集',
  diagnose: '诊断失败原因',
  generate: '生成候选',
  selection: '运行选择集',
  freeze: '冻结候选',
  final: '运行最终测试',
  promote: '上线候选',
  rollback: '回滚版本',
}
const explanations = {
  development: '运行基线研究并收集开发集上的失败证据。',
  diagnose: '根据开发集记录分析失败原因，结果仍需验证。',
  generate: '根据方法论缺陷假设生成候选，保留原始用户约束。',
  selection: '在相同样本上比较基线与所有有效候选。',
  freeze: '核对配对结果后，选择一个通过全部门槛的候选。冻结后无法更换。',
  final: '使用独立最终测试集复核基线与冻结的候选。',
  promote: '审核最终结果和正文差异。上线会替换生产文件。',
  rollback: '回滚会恢复上线前的生产文件。',
}
const causeLabels: Record<string, string> = {
  skill_content: '方法内容',
  skill_selection_loading: '选择或加载',
  execution_noncompliance: '执行偏差',
  retrieval_access: '检索与访问',
  compression_writing_loss: '压缩与写作损失',
  infrastructure: '基础设施',
  evaluator: '评估器',
  insufficient_or_mixed: '证据不足或多种原因',
}
const runLabels = {
  complete: '已完成',
  running: '未完成',
  quality_failure: '质量未达标',
  infrastructure_failure: '基础设施故障',
}
type ConfirmData = { title: string; text: string; payload: object }

function Confirmation({
  item,
  cancel,
  submit,
}: {
  item: ConfirmData
  cancel: () => void
  submit: () => void
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current!
    dialog.showModal()
    return () => dialog.close()
  }, [])
  return (
    <dialog ref={ref} className="ev-dialog" onCancel={cancel} aria-labelledby="ev-confirm">
      <h2 id="ev-confirm">{item.title}</h2>
      <p>{item.text}</p>
      <div className="ev-row end">
        <button className="ev-btn" onClick={cancel}>
          取消
        </button>
        <button className="ev-btn primary" onClick={submit}>
          确认{item.title}
        </button>
      </div>
    </dialog>
  )
}

function Settings({ data }: { data: Experiment }) {
  return (
    <details className="ev-card">
      <summary>实验配置与数据集</summary>
      {splits.map((k) => (
        <div key={k} className="ev-line">
          <span>{splitLabels[k]}</span>
          <span>
            {data.datasets[k].dataset_id} · {data.datasets[k].version} · {data.datasets[k].count} 题
          </span>
        </div>
      ))}
      <div className="ev-fields">
        {Object.entries({ ...data.gates, ...data.budget }).map(([key, value]) => (
          <div key={key}>
            <small>{parameters[key] ?? key}</small>
            <p>{key in data.gates ? percent(value) : value}</p>
          </div>
        ))}
      </div>
    </details>
  )
}

function Attempts({
  data,
  upload,
  busy,
}: {
  data: Experiment
  upload: (file: File) => void
  busy: boolean
}) {
  const accepting = (data.stage === 'freeze' || data.stage === 'promote') && data.state === 'ready'
  return (
    <section className="ev-card">
      <div className="ev-row spread">
        <h2>运行记录 · {data.attempts.length}</h2>
        {accepting && (
          <label className="ev-btn ev-file">
            导入成本凭证
            <input
              type="file"
              disabled={busy}
              aria-label="导入成本凭证"
              accept=".json,application/json"
              onChange={(e) => {
                const file = e.target.files?.[0]
                if (file) upload(file)
                e.target.value = ''
              }}
            />
          </label>
        )}
      </div>
      {accepting && (
        <p className="ev-sub">
          成本未知会阻止采纳。展开运行记录，核对运行 ID
          和结果摘要，再按次导入包含重试与评估请求的完整 JSON 凭证。
        </p>
      )}
      {data.attempts.map((row) => (
        <details key={row.run_id} className="ev-run">
          <summary>
            {splitLabels[row.split]} · {row.example_id} ·{' '}
            {row.arm === 'baseline' ? '基线' : '候选 ' + row.arm} · {runLabels[row.status]}
            {row.accounted ? ' · 已补录' : ''}
          </summary>
          <p>
            运行 ID　<code>{row.run_id}</code>
          </p>
          <p>
            结果摘要　<code>{row.result_digest ?? '尚无结果'}</code>
          </p>
          {accepting &&
            !row.accounted &&
            row.result_digest &&
            row.split === (data.stage === 'freeze' ? 'selection' : 'final') && (
              <details>
                <summary>查看本次成本凭证格式</summary>
                <p className="ev-sub">
                  按服务商或代理的原始账本填写每条请求。请保留所有失败、重试和评估记录，只在核对完整后将完整性声明改为
                  true。无法核实的用量保持未知。
                </p>
                <pre>
                  {JSON.stringify(
                    {
                      run_id: row.run_id,
                      result_digest: row.result_digest,
                      source_artifact_sha256: '原始账本文件的 SHA-256',
                      source_description: '账本来源说明',
                      attested_by: '核对人',
                      includes_all_retries_and_judges: false,
                      requests: [
                        {
                          request_id: '请求标识',
                          kind: 'model | search | source_access',
                          failed: '布尔值',
                          tokens: null,
                        },
                      ],
                    },
                    null,
                    2,
                  )}
                </pre>
              </details>
            )}
          <p>
            Token {row.statistics.tokens ?? '未知'}　搜索 {row.statistics.searches ?? '未知'}{' '}
            次　失败 {row.statistics.failures ?? '未知'} 次　用时{' '}
            {row.statistics.seconds?.toFixed(1) ?? '未知'} 秒
          </p>
          {row.violations?.length ? <p>违反约束　{row.violations.join('、')}</p> : null}
          {row.error && (
            <p>异常　{row.error.validation_reason ?? row.error.reason ?? row.error.category}</p>
          )}
          {Object.entries(metrics).map(([key, label]) => {
            const feedback = row.feedback.find((f) => f.key === key)
            return (
              <p key={key}>
                {label}　{percent(feedback?.score)}　{feedback?.comment}
              </p>
            )
          })}
        </details>
      ))}
    </section>
  )
}

function Progress({ data }: { data: Experiment }) {
  const { stage, state } = data
  const batch = splits.find((k) => k === stage)
  const completed = data.attempts.filter((a) => a.split === batch && a.result_digest).length
  const total = batch
    ? data.datasets[batch].count *
      (batch === 'selection' ? data.candidates.length + 1 : batch === 'final' ? 2 : 1)
    : 0
  const index = stages.indexOf(stage)
  return (
    <>
      <ol className="ev-steps">
        {stages.slice(0, -1).map((key, i) => (
          <li key={key} className={i < index ? 'done' : i === index ? 'current' : ''}>
            <span>{i < index ? <Check /> : i + 1}</span>
            {stageLabels[key]}
          </li>
        ))}
      </ol>
      <div aria-live="polite">
        {state === 'ready' && <p>{explanations[stage]}</p>}
        {state === 'running' && (
          <>
            <p>
              {stageLabels[stage]}进行中
              {batch ? '，已记录 ' + completed + ' / ' + total + ' 次运行' : ''}
              。离开此页后仍会继续执行。
            </p>
            <progress
              aria-label="阶段进度"
              max={total || 1}
              value={batch ? completed : undefined}
            />
          </>
        )}
        {(state === 'failed' || state === 'interrupted') && (
          <p className="ev-note warn">
            {stageLabels[stage]}
            {stateLabels[state]}。已有记录已保留，不会重复执行。请核查报告与本地账本。{' '}
            {data.failure?.validation_reason ?? data.failure?.reason ?? data.failure?.category}
          </p>
        )}
        {state === 'no_candidate' && (
          <p className="ev-note warn">本轮未产生有效候选。请查看归因假设和候选校验结果。</p>
        )}
        {(state === 'promoted' || state === 'rolled_back') && (
          <p className="ev-note">
            {stateLabels[state]}。文件变更需重启后端后才会用于新研究。已有研究沿用原修订。
          </p>
        )}
      </div>
    </>
  )
}

export function ExperimentView({ id, reload }: { id: string; reload: () => void }) {
  const [data, setData] = useState<Experiment>()
  const [pick, setPick] = useState('')
  const [error, setError] = useState('')
  const [readError, setReadError] = useState('')
  const [busy, setBusy] = useState(false)
  const [downloading, setDownloading] = useState(false)
  const [confirm, setConfirm] = useState<ConfirmData>()
  const seq = useRef(0)
  const read = useCallback(async () => {
    const request = ++seq.current
    try {
      const next = await evolution.detail(id)
      if (seq.current === request) {
        setData(next)
        setReadError('')
      }
    } catch (e) {
      if (seq.current === request) setReadError(errorText(e))
    }
  }, [id])
  useEffect(() => {
    void read()
    return () => {
      seq.current++
    }
  }, [read])
  const running = data?.state === 'running'
  useEffect(() => {
    if (!running) return
    let active = true
    let timer = window.setTimeout(poll, 2000)
    async function poll() {
      await read()
      if (active) timer = window.setTimeout(poll, 2000)
    }
    return () => {
      active = false
      window.clearTimeout(timer)
    }
  }, [running, read])
  const previous = useRef(false)
  useEffect(() => {
    if (previous.current && !running) reload()
    previous.current = running
  }, [running, reload])
  async function submit() {
    if (!confirm || busy) return
    setBusy(true)
    setConfirm(undefined)
    setError('')
    try {
      await evolution.act(id, confirm.payload)
    } catch (e) {
      setError(errorText(e))
    } finally {
      await read()
      reload()
      setBusy(false)
    }
  }
  async function download() {
    setDownloading(true)
    setError('')
    try {
      const url = URL.createObjectURL(await evolution.report(id))
      const link = document.createElement('a')
      link.href = url
      link.download = 'experiment-' + id + '.md'
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 30000)
    } catch {
      setError('报告下载失败，请刷新后重试。')
    } finally {
      setDownloading(false)
    }
  }
  async function upload(file: File) {
    setError('')
    try {
      const accounting = await jsonFile(file)
      setConfirm({
        title: '导入成本凭证',
        text: '请核对 ' + file.name + ' 已包含该次运行全部重试与评估请求。成功导入后不能覆盖。',
        payload: { action: 'account', accounting },
      })
    } catch (e) {
      setError(errorText(e))
    }
  }
  if (!data)
    return readError ? (
      <div role="alert">
        {readError}
        <button className="ev-btn" onClick={read}>
          重试
        </button>
      </div>
    ) : (
      <p role="status">正在读取实验…</p>
    )
  const { state, stage, frozen } = data
  const candidate = data.candidates.find((c) => c.id === (pick || frozen)) ?? data.candidates[0]
  const reviewing = stage === 'freeze' || stage === 'promote' || stage === 'rollback'
  const canAct = state === 'ready' || state === 'promoted'
  const changed =
    stage === 'promote'
      ? data.disk !== data.parent_revision
      : stage === 'rollback' && data.disk !== candidate?.revision
  const decision = stage === 'freeze' ? candidate?.decisions.selection : candidate?.decisions.final
  function confirmCandidate(item: Candidate) {
    const target = stage === 'rollback' ? data!.parent_revision : item.revision
    setConfirm({
      title: actions[stage],
      text:
        '目标方法为' +
        skillTitle(data!.skill) +
        '。' +
        explanations[stage] +
        ' 候选 ' +
        item.id +
        '，目标修订 ' +
        short(target) +
        '。' +
        (stage === 'freeze' ? '' : '完成后请重启后端。'),
      payload: { action: stage, candidate: item.id, confirm_revision: item.revision },
    })
  }
  return (
    <>
      <header className="ev-heading">
        <div>
          <p className="ev-mono">
            {skillTitle(data.skill)} · {data.skill} · 基线 {short(data.parent_revision)}
          </p>
          <h1>{data.name}</h1>
        </div>
        <div className="ev-row">
          <button
            className="ev-btn"
            onClick={() => {
              setError('')
              void read()
              reload()
            }}
            disabled={busy}
            aria-label="刷新进度"
          >
            <RefreshCw />
          </button>
          <button className="ev-btn" onClick={download} disabled={downloading}>
            <Download />
            {downloading ? '正在下载…' : '下载报告'}
          </button>
        </div>
      </header>
      {(error || readError) && (
        <div role="alert" className="ev-note warn">
          {error || readError}
        </div>
      )}
      <section className="ev-card">
        <div className="ev-row spread">
          <h2>
            {state === 'promoted' || state === 'rolled_back' ? '版本管理' : stageLabels[stage]}{' '}
            <span className="ev-tag">{stateLabels[state]}</span>
          </h2>
          {!reviewing && canAct && (
            <button
              className="ev-btn primary"
              disabled={busy || !!readError}
              onClick={() =>
                setConfirm({
                  title: actions[stage],
                  text:
                    explanations[stage] +
                    ' 此操作会向配置的模型或搜索服务发送研究材料，可能产生费用。本阶段只能执行一次。',
                  payload: { action: stage, allow_external: true },
                })
              }
            >
              <Play />
              {actions[stage]}
            </button>
          )}
        </div>
        <Progress data={data} />
      </section>
      <Settings data={data} />
      {data.hypotheses.length > 0 && (
        <section className="ev-card">
          <h2>失败归因 · 待验证假设</h2>
          {data.hypotheses.map((h) => (
            <div key={h.id} className="ev-item">
              <h3>
                {h.id} · {causeLabels[h.cause] ?? h.cause}
              </h3>
              <p>{h.hypothesis}</p>
              <p className="ev-sub">可能的反证　{h.counterevidence.join('、')}</p>
              <p className="ev-sub">验证方式　{h.validation.join('、')}</p>
              <details>
                <summary>证据引用</summary>
                {h.evidence_refs.map((ref, i) => (
                  <p key={i}>{ref}</p>
                ))}
              </details>
            </div>
          ))}
        </section>
      )}
      {data.rejected.map((item, i) => (
        <p className="ev-note warn" key={i}>
          候选未通过校验　{item.validation_reason ?? item.category}
        </p>
      ))}
      {candidate && (
        <section className="ev-card">
          <h2>候选与效果对比</h2>
          <p className="ev-sub">
            评分针对研究员的压缩结果，不代表最终报告质量。缺少配对或分数时不计算该项均值。
          </p>
          <div className="ev-tabs">
            {data.candidates.map((c) => (
              <button key={c.id} aria-pressed={candidate.id === c.id} onClick={() => setPick(c.id)}>
                候选 {c.id}
                {frozen === c.id ? ' · 已冻结' : ''}
              </button>
            ))}
          </div>
          <Comparison
            key={candidate.id}
            candidate={candidate}
            selectionCount={data.datasets.selection.count}
            finalCount={data.datasets.final.count}
          />
          {reviewing && canAct && (!frozen || candidate.id === frozen) && (
            <>
              {changed && <p className="ev-note warn">当前生产文件与预期版本不符，已阻止覆盖。</p>}
              <div className="ev-row end">
                <button
                  className="ev-btn primary"
                  disabled={busy || !!readError || changed || decision?.status !== 'pass'}
                  onClick={() => confirmCandidate(candidate)}
                >
                  {stage === 'rollback' ? <Undo2 /> : <ShieldCheck />}
                  {actions[stage]}
                  {stage !== 'rollback' ? ' ' + candidate.id : ''}
                </button>
              </div>
            </>
          )}
        </section>
      )}
      {data.attempts.length > 0 && <Attempts data={data} busy={busy} upload={upload} />}
      {confirm && (
        <Confirmation item={confirm} cancel={() => setConfirm(undefined)} submit={submit} />
      )}
    </>
  )
}
