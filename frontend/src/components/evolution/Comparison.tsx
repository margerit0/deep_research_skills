import type { Candidate, Decision } from '../../api/skillEvolution'
import { metrics, short } from './labels'

const outcomes = { pass: '通过', reject: '未通过', insufficient_evidence: '证据不足' }
const reasons: Record<string, string> = {
  'all predeclared gates passed': '全部预设门槛已通过',
  'mean paired coverage gain below predeclared threshold': '平均覆盖率增幅低于预设门槛',
  'unknown tokens': 'Token 用量未知，请补充成本凭证',
  'unknown failures': '失败次数未知，请补充成本凭证',
  'missing matching Skill load evidence': '缺少对应版本的 Skill 加载记录',
  'missing complete visible evidence': '可核查的证据不完整',
  'evidence support below floor': '来源支持度低于下限',
  'expected exactly one attempt': '运行记录缺失或重复',
  'new hard constraint violation': '候选新增了违反用户约束的情况',
  'quality failure': '研究结果未达到质量要求',
  infrastructure_failure: '基础设施故障',
}
function reasonText(text: string) {
  const index = text.lastIndexOf(': ')
  const reason = index === -1 ? text : text.slice(index + 2)
  return (index === -1 ? '' : text.slice(0, index) + ' · ') + (reasons[reason] ?? reason)
}
export function percent(n: number | undefined | null) {
  return n == null ? '缺失' : Number((100 * n).toFixed(2)) + '%'
}
function pairedMeans(decision: Decision, key: string) {
  const pairs = decision.pairs
  if (!pairs.length || pairs.some((p) => p.baseline[key] == null || p.candidate[key] == null))
    return null
  const mean = (arm: 'baseline' | 'candidate') =>
    pairs.reduce((sum, p) => sum + p[arm][key], 0) / pairs.length
  const baseline = mean('baseline'),
    candidate = mean('candidate')
  return { baseline, candidate, delta: Number(((candidate - baseline) * 100).toFixed(2)) }
}

function Scores({ decision, count, title }: { decision: Decision; count: number; title: string }) {
  return (
    <section className="ev-scores">
      <div className="ev-row spread">
        <h3>
          {title} · {decision.pairs.length} / {count} 对
        </h3>
        <span className={'ev-tag ' + (decision.status === 'pass' ? 'good' : 'warn')}>
          {outcomes[decision.status]}
        </span>
      </div>
      <div className="ev-table">
        <table>
          <thead>
            <tr>
              <th>平均得分</th>
              <th>基线</th>
              <th>候选</th>
              <th>变化（百分点）</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(metrics).map(([key, label]) => {
              const mean = decision.pairs.length === count ? pairedMeans(decision, key) : null
              return (
                <tr key={key}>
                  <th>{label}</th>
                  <td>{percent(mean?.baseline)}</td>
                  <td>{percent(mean?.candidate)}</td>
                  <td className={mean && mean.delta > 0 ? 'ev-positive' : ''}>
                    {!mean ? '缺失' : (mean.delta > 0 ? '+' : '') + mean.delta}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {decision.status !== 'pass' && (
        <div className="ev-note warn">
          {decision.reasons.slice(0, 3).map((reason, i) => (
            <p key={i}>{reasonText(reason)}</p>
          ))}
          {decision.reasons.length > 3 && (
            <details>
              <summary>其余 {decision.reasons.length - 3} 条原因</summary>
              {decision.reasons.slice(3).map((reason, i) => (
                <p key={i}>{reasonText(reason)}</p>
              ))}
            </details>
          )}
        </div>
      )}
      <details>
        <summary>逐题配对结果</summary>
        {decision.pairs.map((pair) => (
          <div key={pair.example_id} className="ev-item">
            <strong>{pair.example_id}</strong>
            {Object.entries(metrics).map(([key, label]) => (
              <p key={key}>
                {label}　{percent(pair.baseline[key])} → {percent(pair.candidate[key])}
              </p>
            ))}
          </div>
        ))}
      </details>
    </section>
  )
}

export function Comparison({
  candidate,
  selectionCount,
  finalCount,
}: {
  candidate: Candidate
  selectionCount: number
  finalCount: number
}) {
  const { selection, final } = candidate.decisions
  return (
    <>
      <div className="ev-row">
        <code>{short(candidate.revision)}</code>
        <span>对应假设 {candidate.hypothesis_id}</span>
      </div>
      <p>{candidate.rationale}</p>
      <p className="ev-sub">预期改善　{candidate.expected_improvements.join('、')}</p>
      <p className="ev-sub">影响范围　{candidate.impact_scope.join('、')}</p>
      <details open>
        <summary>正文差异</summary>
        <pre className="ev-diff">
          {candidate.diff.split('\n').map((line, index) => (
            <span
              key={index}
              className={line.startsWith('+') ? 'added' : line.startsWith('-') ? 'removed' : ''}
            >
              {line || ' '}
            </span>
          ))}
        </pre>
      </details>
      <details>
        <summary>候选全文</summary>
        <pre>{candidate.document}</pre>
      </details>
      {selection && <Scores decision={selection} count={selectionCount} title="选择集" />}
      {final && <Scores decision={final} count={finalCount} title="最终测试集" />}
    </>
  )
}
