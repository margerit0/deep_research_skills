import { useState } from 'react'
import type { FormEvent } from 'react'
import { CheckCircle2, FileUp, FlaskConical } from 'lucide-react'
import { errorText, evolution, splits } from '../../api/skillEvolution'
import type { Skill } from '../../api/skillEvolution'
import { navigate, parameters, short, skillTitle, splitLabels } from './labels'

const budget: Record<string, [number, number, number?]> = {
  candidates: [2, 1, 2],
  max_tokens: [100000, 1],
  max_searches: [8, 0],
  max_seconds: [900, 1],
  max_failures: [0, 0],
  recursion_limit: [30, 2, 100],
  max_skill_chars: [12000, 200, 30000],
  max_output_chars: [16000, 1],
}
const gates = { coverage_gain: 5, support_floor: 90, max_regression: 2 }
const template = JSON.stringify(
  {
    dataset_id: '替换为已有数据集 ID',
    version: 'v1',
    examples: [
      {
        id: '替换为样本 ID',
        inputs: {
          researcher_messages: [{ role: 'user', content: '已有研究任务原文' }],
          research_topic: '已有研究主题',
        },
        reference_outputs: { criteria: ['已有逐项标准'] },
      },
    ],
  },
  null,
  2,
)

export async function jsonFile(file: File) {
  if (file.size > 8 * 1024 * 1024) throw new Error('文件超过 8 MiB，请核对文件大小。')
  try {
    return JSON.parse(await file.text()) as unknown
  } catch {
    throw new Error(file.name + ' 不是可读取的 JSON 文件。')
  }
}

export function NewExperiment({ skill, targets }: { skill: Skill; targets: Skill[] }) {
  const [files, setFiles] = useState<Record<string, File | undefined>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const ready = skill.disk === skill.active
  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy || !ready) return
    const originalHash = window.location.hash
    const form = new FormData(event.currentTarget)
    setBusy(true)
    setError('')
    try {
      const datasets: Record<string, unknown> = {}
      for (const key of splits) {
        const file = files[key]
        if (!file) throw new Error('请选择' + splitLabels[key] + '文件。')
        datasets[key] = await jsonFile(file)
      }
      const name = String(form.get('name')).trim()
      if (!name) throw new Error('请输入实验名称。')
      const response = await evolution.create({
        name,
        skill: skill.name,
        parent_revision: skill.active,
        datasets,
        budget: Object.fromEntries(Object.keys(budget).map((k) => [k, Number(form.get(k))])),
        gates: Object.fromEntries(Object.keys(gates).map((k) => [k, Number(form.get(k)) / 100])),
      })
      if (window.location.hash === originalHash) navigate(response.id)
    } catch (e) {
      setError(errorText(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <form onSubmit={create}>
      <header className="ev-heading">
        <div>
          <p className="ev-mono">
            {skill.name} · {short(skill.active)}
          </p>
          <h1>新建进化实验</h1>
        </div>
      </header>
      <p className="ev-sub">每个实验只改进一轮，最多生成两个候选。创建时只登记配置与数据。</p>
      {!ready && (
        <div className="ev-note warn" role="alert">
          文件与当前生效修订不一致，请检查文件并重启后端。
        </div>
      )}
      <fieldset disabled={busy} className="ev-form">
        <section className="ev-card">
          <h2>实验信息</h2>
          <div className="ev-fields two">
            <label>
              实验名称
              <input
                required
                name="name"
                maxLength={80}
                placeholder={skillTitle(skill.name) + ' · 提升证据覆盖率'}
              />
            </label>
            <label>
              目标 Skill
              <select
                value={skill.name}
                onChange={(event) => {
                  setError('')
                  window.location.replace('#skill-evolution/new/' + event.currentTarget.value)
                }}
              >
                {targets.map((item) => (
                  <option key={item.name} value={item.name}>
                    {skillTitle(item.name)}
                    {item.disk !== item.active ? '（请核对版本）' : ''}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </section>
        <section className="ev-card">
          <h2>评估数据</h2>
          <p className="ev-sub">
            选择三份独立的 JSON 导出。请确保样本及内容没有重复，文件总计不超过 8 MiB。
          </p>
          <div className="ev-fields">
            {splits.map((k) => (
              <label className="ev-upload" key={k}>
                {files[k] ? <CheckCircle2 /> : <FileUp />}
                <strong>{splitLabels[k]}</strong>
                <span>{files[k]?.name ?? '选择 JSON 文件'}</span>
                <input
                  type="file"
                  aria-label={splitLabels[k]}
                  accept=".json,application/json"
                  required
                  onChange={(event) => {
                    const file = event.currentTarget.files?.[0]
                    setFiles((prev) => ({ ...prev, [k]: file }))
                  }}
                />
              </label>
            ))}
          </div>
          <details>
            <summary>查看数据格式</summary>
            <pre>{template}</pre>
            <p className="ev-sub">
              填写已有评估样本。三份文件应使用不同的数据集 ID 和样本 ID。只有开发集参与诊断和生成。
            </p>
          </details>
        </section>
        <section className="ev-card">
          <h2>质量门槛</h2>
          <p className="ev-sub">选择集和最终测试共用门槛。增幅和回退按百分点计算。</p>
          <div className="ev-fields">
            {Object.entries(gates).map(([key, value]) => (
              <label key={key}>
                {parameters[key]}（{key === 'support_floor' ? '%' : '百分点'}）
                <input
                  name={key}
                  type="number"
                  defaultValue={value}
                  required
                  min={key === 'coverage_gain' ? 0.01 : 0}
                  max={100}
                  step="0.01"
                />
              </label>
            ))}
          </div>
        </section>
        <section className="ev-card">
          <h2>预算与限制</h2>
          <p className="ev-sub">
            按每题每个版本核对。Token、耗时和失败次数用于决定能否采纳，无法保证实时停费。
          </p>
          <div className="ev-fields">
            {Object.entries(budget).map(([key, [value, min, max]]) => (
              <label key={key}>
                {parameters[key]}
                <input
                  type="number"
                  name={key}
                  defaultValue={value}
                  min={min}
                  max={max}
                  step={1}
                  required
                />
              </label>
            ))}
          </div>
        </section>
        {error && (
          <div role="alert" className="ev-note warn">
            {error}
          </div>
        )}
        <div className="ev-row end">
          <button type="button" className="ev-btn" onClick={() => navigate(skill.name)}>
            取消
          </button>
          <button className="ev-btn primary" type="submit" disabled={!ready}>
            <FlaskConical />
            {busy ? '登记中…' : '创建实验'}
          </button>
        </div>
      </fieldset>
    </form>
  )
}
