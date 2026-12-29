import { useState } from 'react'
import type { LiveResearch } from '../data/liveSchema'
import { budgetLabels, type UsageSummary } from '../data/researchUsage'
import { Icon } from './Icon'
import './researchUsage.css'

const stageLabels: Record<string, string> = {
  scoping: '预研',
  brief: '简报',
  supervisor: '主管',
  research: '调查',
  investigation: '调查',
  search: '搜索',
  query: '新查询',
  summary: '网页摘要',
  page_summary: '网页摘要',
  summarization: '网页摘要',
  compression: '压缩',
  writing: '写作',
  review: '核验',
  verification: '核验',
  report_review: '核验',
  revision: '修订',
  supplement: '补证',
  supervisor_decision: '主管决策',
  model_request: '模型读取',
  report_generation: '报告写作',
  evidence: '补证',
  formal: '正式研究',
  original_review: '原稿核验',
  revised_review: '新稿核验',
}
const quotaLabels: Record<string, string> = {
  budget_exhausted: '研究额度已用尽',
  query_limit: '新查询额度已用尽',
  query_budget_exhausted: '新查询额度已用尽',
  summary_limit: '摘要额度已用尽',
  summary_budget_exhausted: '摘要额度已用尽',
  supervisor_limit: '主管轮次已用尽',
  supervisor_budget_exhausted: '主管轮次已用尽',
  summary_disabled: '连续不完整结果，已停用本研究摘要',
  summary_model_disabled: '连续不完整结果，已停用本研究摘要',
  receipt_unknown: '部分请求回执未知，等待对账',
  request_receipt_unknown: '部分请求回执未知，等待对账',
  budget_unavailable: '预算暂时无法确认',
  budget_journal_unavailable: '预算暂时无法确认',
}
const value = (amount: number | null) =>
  amount === null ? '未记录' : amount.toLocaleString('zh-CN')

function Costs({ costs }: { costs: UsageSummary['costs']['run'] }) {
  return (
    <div className="cw-usage-costs">
      <p>
        <strong>已知实付</strong>{' '}
        {costs.actual.length
          ? costs.actual
              .map((entry) => `${entry.currency} ${entry.amount}（${entry.requests} 次）`)
              .join('；')
          : '未提供金额'}
      </p>
      <p>
        <strong>估算</strong>{' '}
        {costs.estimated.length
          ? costs.estimated
              .map(
                (entry) =>
                  `${entry.currency} ${entry.amount}（${entry.requests} 次；费率 ${entry.rate_versions.join('、')}）`,
              )
              .join('；')
          : '无可验证估算'}
      </p>
      <p>
        <strong>未知费用</strong> {costs.unknown_requests}{' '}
        次请求。实付与估算分开列示，各币种分别统计。
      </p>
    </div>
  )
}

export function ResearchUsage({ research }: { research: LiveResearch }) {
  const [scope, setScope] = useState<'run' | 'research'>('run')
  const summary = research.usageSummary
  if (!summary && !research.config.research_budget) return null
  const budget = summary?.budget
  const profile = budget?.profile ?? research.config.research_budget?.profile
  const totals = scope === 'run' ? summary?.run_totals : summary?.research_totals
  return (
    <details className="cw-research-usage" data-testid="research-usage">
      <summary>
        <Icon name="activity" />
        <span>研究预算与用量{profile ? ` · ${budgetLabels[profile]}` : ''}</span>
        <Icon name="chevron" />
      </summary>
      {budget ? (
        <div className="cw-usage-budget">
          <p>正式研究预算 · {budgetLabels[budget.profile]}</p>
          {(
            [
              ['新查询', budget.queries, budget.query_limit],
              ['摘要请求', budget.summaries, budget.summary_limit],
              ['主管决策', budget.supervisor, budget.supervisor_limit],
            ] as const
          ).map(([label, quota, limit]) => (
            <p key={label}>
              {label}：已用 {quota.used}/{limit}，预留 {quota.reserved}，剩余 {quota.remaining}
            </p>
          ))}
          <p>
            来源覆盖检查目标 {budget.source_target} 个；证据充分可提前停止，达到目标仍须检查缺口。
          </p>
          {budget.reason && (
            <p role="status">
              {quotaLabels[budget.reason] ?? '研究新增操作受到预算限制，请查看已保留的材料与缺口。'}
            </p>
          )}
        </div>
      ) : (
        <p>预算使用回执尚未提供。已接受的档位固定，恢复不重置额度。</p>
      )}
      {summary && totals ? (
        <>
          <div className="cw-usage-scopes" role="group" aria-label="用量统计范围">
            <button type="button" aria-pressed={scope === 'run'} onClick={() => setScope('run')}>
              本次运行
            </button>
            <button
              type="button"
              aria-pressed={scope === 'research'}
              onClick={() => setScope('research')}
            >
              整项研究
            </button>
          </div>
          <dl className="cw-usage-totals">
            {(
              [
                ['模型请求', totals.model_requests],
                ['搜索请求', totals.search_requests],
                ['新查询', totals.new_queries],
                ['重试', totals.retries],
                ['格式纠正', totals.corrections],
                ['兼容回退', totals.fallbacks],
                ['本地复用', totals.local_reuse],
                ['原文直用', totals.original_reads],
                ['失败请求', totals.failed_requests],
                ['回执未知', totals.unknown_requests],
                ['已知输入 Token', totals.input_tokens],
                ['已知输出 Token', totals.output_tokens],
                ['已知总 Token', totals.total_tokens],
                ['缓存读取（输入子集）', totals.cache_read_tokens],
                ['推理输出（输出子集）', totals.reasoning_tokens],
              ] as const
            ).map(([label, amount]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{value(amount)}</dd>
              </div>
            ))}
          </dl>
          <Costs costs={summary.costs[scope]} />
          {summary.by_stage.length > 0 && (
            <details className="cw-usage-stages">
              <summary>本次分阶段请求</summary>
              <ul>
                {summary.by_stage.map((entry, index) => (
                  <li key={`${entry.phase}-${entry.operation}-${index}`}>
                    {stageLabels[entry.phase] ?? entry.phase} ·{' '}
                    {stageLabels[entry.operation] ?? entry.operation}：模型{' '}
                    {entry.totals.model_requests}，搜索 {entry.totals.search_requests}，复用{' '}
                    {entry.totals.local_reuse}
                  </li>
                ))}
              </ul>
            </details>
          )}
          <p className="cw-usage-coverage" role="status">
            {summary.coverage.complete ? '已记录可观察请求用量' : '记录不全'}：已观察{' '}
            {summary.coverage.requests_observed} 次请求，Token 缺失{' '}
            {summary.coverage.token_incomplete_requests} 次，派发待对账{' '}
            {summary.coverage.unknown_dispatches} 次，内部重试不可见{' '}
            {summary.coverage.hidden_retry_requests} 次。缺失值不按零计，当前已知量不代表完整账单。
          </p>
        </>
      ) : (
        <p>本服务尚未提供可核对用量；不会从耗时或活动帧推算费用。</p>
      )}
    </details>
  )
}
