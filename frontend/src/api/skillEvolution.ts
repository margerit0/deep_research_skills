import { z } from 'zod'
import { apiUrl } from './langgraph'

const root = apiUrl + '/atlas/skill-evolution'
const digest = z.string().regex(/^[0-9a-f]{64}$/)
const strings = z.array(z.string())
const numbers = z.record(z.string(), z.number())
const issue = z.object({
  category: z.string(),
  validation_reason: z.string().optional(),
  reason: z.string().optional(),
})
const skill = z.object({
  name: z.string(),
  description: z.string(),
  when_to_use: z.string(),
  evolvable: z.boolean(),
  active: digest,
  disk: digest.nullable(),
  versions: z.array(z.object({ revision: digest, body: z.string() })).min(1),
})
export type Skill = z.infer<typeof skill>
export const stages = [
  'development',
  'diagnose',
  'generate',
  'selection',
  'freeze',
  'final',
  'promote',
  'rollback',
] as const
export const splits = ['development', 'selection', 'final'] as const
const summary = z.object({
  id: z.uuid(),
  skill: z.string().default('product-comparison'),
  name: z.string(),
  created: z.string(),
  stage: z.enum(stages),
  state: z.enum([
    'ready',
    'running',
    'failed',
    'interrupted',
    'no_candidate',
    'promoted',
    'rolled_back',
  ]),
})
const library = z.object({
  skills: z.array(skill),
  experiments: z.array(summary),
  unreadable: z.number(),
})
export type Library = z.infer<typeof library>
const pair = z.object({
  example_id: z.string(),
  baseline: numbers,
  candidate: numbers,
})
const decision = z.object({
  status: z.enum(['pass', 'reject', 'insufficient_evidence']),
  reasons: strings,
  pairs: z.array(pair),
})
export type Decision = z.infer<typeof decision>
const candidate = z.object({
  id: z.enum(['1', '2']),
  revision: digest,
  rationale: z.string(),
  diff: z.string(),
  document: z.string(),
  hypothesis_id: z.string(),
  expected_improvements: strings,
  impact_scope: strings,
  decisions: z.object({ selection: decision.optional(), final: decision.optional() }),
})
export type Candidate = z.infer<typeof candidate>
const attempt = z.object({
  run_id: z.string(),
  example_id: z.string(),
  split: z.enum(splits),
  arm: z.string(),
  status: z.enum(['running', 'complete', 'infrastructure_failure', 'quality_failure']),
  feedback: z.array(
    z.object({ key: z.string(), score: z.number().nullable(), comment: z.string() }),
  ),
  statistics: z.record(z.string(), z.number().nullable()),
  accounted: z.boolean(),
  result_digest: digest.nullable(),
  violations: strings.nullable(),
  error: issue.nullable(),
})
const detail = summary.extend({
  budget: numbers,
  gates: numbers,
  parent_revision: digest,
  disk: digest.nullable(),
  datasets: z.record(
    z.enum(splits),
    z.object({ dataset_id: z.string(), version: z.string(), count: z.number() }),
  ),
  failure: issue.nullable(),
  rejected: z.array(issue),
  frozen: z.string().nullable(),
  hypotheses: z.array(
    z.object({
      id: z.string(),
      cause: z.string(),
      hypothesis: z.string(),
      evidence_refs: strings,
      counterevidence: strings,
      validation: strings,
    }),
  ),
  candidates: z.array(candidate),
  attempts: z.array(attempt),
})
export type Experiment = z.infer<typeof detail>
const messages: Record<string, string> = {
  invalid_request: '请检查输入格式、样本与预算范围。',
  invalid_development: '开发集格式有误，请检查样本 ID、输入字段和逐项评分标准。',
  invalid_selection: '选择集格式有误，请检查样本 ID、输入字段和逐项评分标准。',
  invalid_final: '最终测试集格式有误，请检查样本 ID、输入字段和逐项评分标准。',
  overlap: '数据集身份、样本 ID 或内容有重复。请使用三份独立数据。',
  too_large: '提交内容超过 8 MiB，请减小文件后重试。',
  unavailable: '当前服务未开放本机 Skill 进化功能。',
  not_found: '找不到该实验，请返回实验列表。',
  configuration_unavailable:
    '无法固定配置。请检查后端评估模型、研究角色、Tavily 官方凭据和配置归档。',
  version_changed: '目标修订已变化，请刷新后核对版本。',
  implementation_changed: '实验登记后代码或提示词已变更，请新建实验。',
  stage_closed: '本阶段已关闭或尚未开放，请刷新查看最新进度。',
  invalid_accounting: '凭证不完整、重复或与运行结果不符，请核对运行标识和摘要。',
  external_confirmation_required: '请先确认本阶段的外部调用。',
  gates_failed: '尚未通过质量或证据检查，请核对比较结果。',
  storage_unavailable: '实验存储暂时不可用，请检查本地归档与文件权限。',
}
export function errorText(error: unknown) {
  return error instanceof Error ? error.message : '操作未完成，请刷新核对最新记录。'
}
async function request<T>(path: string, schema: z.ZodType<T>, value?: unknown): Promise<T> {
  let response: Response
  try {
    response = await fetch(root + path, {
      method: value === undefined ? 'GET' : 'POST',
      cache: 'no-store',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(value),
      signal: AbortSignal.timeout(30000),
    })
  } catch {
    throw new Error('未收到服务响应。请刷新核对实验记录，避免重复提交。')
  }
  const data = await response.json().catch(() => null)
  if (!response.ok)
    throw new Error(
      Object.hasOwn(messages, data?.reason)
        ? messages[data.reason]
        : '进化服务暂时不可用，请检查后端版本和连接。',
    )
  const parsed = schema.safeParse(data)
  if (!parsed.success) throw new Error('实验数据不完整，请刷新核对。')
  return parsed.data
}

const path = (id: string) => '/experiments/' + encodeURIComponent(id)
export const evolution = {
  library: () => request('', library),
  detail: (id: string) => request(path(id), detail),
  create: (value: unknown) => request('/experiments', z.object({ id: z.uuid() }), value),
  act: (id: string, value: unknown) =>
    request(path(id) + '/actions', z.object({ accepted: z.literal(true) }), value),
  async report(id: string) {
    const response = await fetch(root + path(id) + '/report', {
      cache: 'no-store',
      signal: AbortSignal.timeout(60000),
    })
    if (!response.ok || !response.headers.get('content-type')?.startsWith('text/markdown')) {
      throw new Error('无法读取报告。')
    }
    return response.blob()
  },
}
