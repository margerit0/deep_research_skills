import { backendConfigSchema, type BackendConfig, type RunSelection } from '../src/data/liveSchema'

export const liveToolQuestion = '请比较 Python 3.13 的实验性自由线程 CPython 构建和默认 GIL 构建，面向准备试用的开发者。分别说明 GIL 状态、C 扩展兼容性、适用限制。只使用 Python 官方文档或 PEP，引用至少两份可核对的官方来源。中文报告约 800 字，不确定的条件请明确说明。无需做速度排名或成本测算。'
export const liveToolModel = 'deepseek-v4.1-flash-1017'
export const liveComparisonQuestion = '对比 Claude Code 和 Orca的区别'
export const liveToolRoles = ['SCOPING', 'SUPERVISOR', 'RESEARCHER', 'SUMMARIZATION', 'COMPRESSION', 'FINAL_REPORT'] as const

export function liveToolEnvironment(environment: Record<string, string | undefined>) {
  if (environment.ATLAS_DEEPSEEK_COMPARISON_LIVE === '1') throw new Error('两个真实专项互斥')
  if (environment.ATLAS_DEEPSEEK_TOOL_CALLS_LIVE !== '1' || environment.ATLAS_LIVE !== '1')
    throw new Error('显式启用 ATLAS_LIVE=1 和 ATLAS_DEEPSEEK_TOOL_CALLS_LIVE=1 才能执行本项实跑')
  if (Object.entries(environment).some(([key, value]) =>
    (key === 'ATLAS_SUBMISSION_API' || key === 'ATLAS_OFFLINE_ENABLED' || (key.startsWith('ATLAS_') && key.includes('FIXTURE')))
      && !!value && !['0', 'false'].includes(value.toLowerCase())))
    throw new Error('专项真实验收不能与替身或离线模式混用')
}

export function liveToolConfiguration(value: unknown, expectedBuild: string, expectedScene?: string): { config: BackendConfig; id: string; selection: RunSelection } {
  const config = backendConfigSchema.parse(value)
  const guard = (value as { tool_calls_live_acceptance?: Record<string, unknown> }).tool_calls_live_acceptance
  if (guard?.study === 'comparison_directions') throw new Error('两个真实专项互斥')
  if (guard?.version !== 1 || guard.mode !== 'real' || guard.enabled !== true || guard.graph !== 'research_agent_full'
      || guard.build !== expectedBuild || guard.model !== liveToolModel || guard.provider !== 'openai-responses' || guard.effort !== 'medium')
    throw new Error('后端不是本次构建的专用真实研究入口')
  if (expectedScene !== undefined) {
    const activity = guard.activity as Record<string, unknown> | undefined
    if (guard.scene !== expectedScene || !activity || ['submissions', 'sent_attempts', 'acceptances', 'audit_records', 'browser_posts']
      .some(key => activity[key] !== 0))
      throw new Error('证据目录不一致或已有受理、已发请求和审计；只能只读对账')
  }
  const catalog = config.catalog
  if (config.configuration_version !== 1 || config.submission_recovery_version !== 1 || config.scoping_proposal_version !== 1
      || config.report_policy_version !== 2 || catalog?.research_budget_policy_version !== 1)
    throw new Error('缺少按次配置、提案、预算、回执或报告策略 2')
  const candidates = catalog.models.filter(row => row.model === liveToolModel && row.provider === 'openai-responses'
    && catalog.efforts?.[row.id] === 'medium')
  if (candidates.length !== 1) throw new Error('目标 DeepSeek medium 修订缺失或不唯一，不能回落到默认模型')
  if (!catalog.tavily_providers?.some(row => row.id === 'official' && row.available))
    throw new Error('真实 Tavily 官方供应商不可用')
  const id = candidates[0].id
  return { config, id, selection: { version: 1, models: Object.fromEntries(liveToolRoles.map(role => [role, id])),
    skills: { mode: 'auto', allowed: [] }, research_budget_profile: 'standard', tavily_provider: 'official' } }
}

export function liveToolSubmission(body: Record<string, unknown>, selection: RunSelection, ordinal: number) {
  const choice = body.selection as RunSelection | undefined
  const scope = body.scope as Record<string, unknown> | undefined
  if (body.report_policy_version !== 2 || choice?.version !== 1 || choice.research_budget_profile !== 'standard'
      || choice.tavily_provider !== 'official' || Object.keys(choice.models).length !== 6
      || liveToolRoles.some(role => choice.models[role] !== selection.models[role]))
    throw new Error('发送前拦下错误的六角色、研究预算或检索供应商选择')
  if (ordinal > 1 || scope?.action !== (ordinal === 0 ? 'start' : 'confirm')
      || (ordinal === 0 && body.text !== liveToolQuestion))
    throw new Error('本项只允许一次新提案和一次正式确认，禁止另建研究、补答、修订或重跑')
}

export function liveComparisonEnvironment(environment: Record<string, string | undefined>) {
  if (environment.ATLAS_LIVE !== '1' || environment.ATLAS_DEEPSEEK_COMPARISON_LIVE !== '1')
    throw new Error('显式启用 ATLAS_LIVE=1 和 ATLAS_DEEPSEEK_COMPARISON_LIVE=1')
  if (environment.ATLAS_DEEPSEEK_TOOL_CALLS_LIVE === '1') throw new Error('两个真实专项互斥')
  if (Object.entries(environment).some(([key, value]) =>
    (key === 'ATLAS_SUBMISSION_API' || key === 'ATLAS_OFFLINE_ENABLED' || key.startsWith('ATLAS_') && key.includes('FIXTURE'))
      && !!value && !['0', 'false'].includes(value.toLowerCase()))) throw new Error('真实专项不能与离线或替身模式混用')
}

export function liveComparisonConfiguration(value: unknown, build: string, scene: string) {
  const guard = (value as { tool_calls_live_acceptance?: Record<string, any> }).tool_calls_live_acceptance
  if (guard?.study !== 'comparison_directions' || guard.authorization?.version !== 1 ||
      guard.authorization?.state !== 'preflight' || guard.authorization.consumed !== false ||
      guard.activity?.unsettled_attempts !== 0) throw new Error('固定比较专项未就绪或已消耗，只能只读对账')
  const compatible = { ...(value as object), tool_calls_live_acceptance: { ...guard, study: 'agent_tool_calls' } }
  return liveToolConfiguration(compatible, build, scene)
}

export function liveComparisonSubmission(body: Record<string, unknown>, selection: RunSelection, ordinal: number) {
  const scope = body.scope as Record<string, any> | undefined
  if (ordinal === 0 && body.text !== liveComparisonQuestion) throw new Error('比较专项必须使用固定原题')
  if (body.workflow_ref || body.task_id || (body.selection as RunSelection | undefined)?.skills.mode !== 'auto')
    throw new Error('比较专项只允许标准图与自动 Skill')
  liveToolSubmission({ ...body, text: ordinal === 0 ? liveToolQuestion : body.text }, selection, ordinal)
  if (ordinal === 1 && (!Array.isArray(scope?.selection?.direction_ids) || !scope.selection.direction_ids.length ||
      scope.selection.custom_directions?.length)) throw new Error('比较专项禁止自填或空范围帮助通过')
}

export function liveComparisonBuild(value: any, expectedBuild: string, expectedRoot: string) {
  if (value?.version !== 1 || value.build !== expectedBuild || value.root !== expectedRoot)
    throw new Error('实际前端构建或工作区不一致，禁止业务提交')
}

export function comparisonProposalStructure(proposal: any, mapping: any) {
  const chosen = (proposal?.objects ?? []).map((o: any) => o.candidates?.find((c: any) => c.id === o.selected))
  const objectNames = chosen.filter(Boolean).map((c: any) => c.name)
  const objectValid = proposal?.status === 'ready' && chosen.length === 2 && chosen.every(Boolean) &&
    objectNames.some((name: string) => /Claude\s*Code/i.test(name)) && objectNames.some((name: string) => /Orca/i.test(name))
  const rows = mapping?.version === 2 && mapping.research_id === proposal?.research_id && mapping.proposal_turn_id === proposal?.proposal_turn_id
    ? mapping.questions : []
  const structuralReady = objectValid && rows.length >= 4 && new Set(rows.map((q: any) => q.text.trim())).size === rows.length &&
    rows.every((q: any) => ['explicit', 'recommended', 'optional'].includes(q.origin) && proposal.directions.some((d: any) => d.id === q.id)) &&
    rows.some((q: any) => q.origin === 'recommended' && q.default_checked) &&
    rows.some((q: any) => q.origin === 'optional' && !q.default_checked)
  return { objectValid, objectNames, structuralReady, semanticAssessmentRequired: true,
    questions: rows.map((q: any) => ({ id: q.id, title: q.title, text: q.text, origin: q.origin, default_checked: q.default_checked,
      object_ids: q.object_ids, conditions: q.conditions, user_requirement: q.user_requirement })) }
}

export function assessLiveProposal(proposal: any, mapping?: any) {
  const objects = (proposal?.objects ?? []).flatMap((row: any) => (row.candidates ?? [])
    .filter((candidate: any) => candidate.id === row.selected).map((candidate: any) => candidate.name + ' ' + candidate.description)) as string[]
  const free = objects.findIndex(text => /自由线程|free.thread|无\s*GIL/i.test(text))
  const standard = objects.findIndex((text, index) => index !== free && /默认|标准|GIL/i.test(text))
  const objectValid = free >= 0 && standard >= 0
  const directions = proposal?.directions ?? []
  const rows = mapping?.version === 1 && mapping.proposal_turn_id === proposal?.proposal_turn_id
    ? mapping.questions.map((row: any) => ({ id: row.selection_id, text: row.text,
        checked: directions.find((direction: any) => direction.id === row.selection_id)?.checked === true }))
    : directions.map((row: any) => ({ id: row.id, text: row.title, checked: row.checked }))
  const concerns = [{ name: 'GIL 状态', accepts: (text: string) => /GIL|全局解释器锁/i.test(text) },
    { name: 'C 扩展兼容性', accepts: (text: string) => /扩展|extension/i.test(text) && /兼容|适配|支持|compatib/i.test(text) },
    { name: '适用限制', accepts: (text: string) => /限制|适用|试用.*前提|limitations|applicab/i.test(text) }]
  const options = concerns.map(concern => rows.filter((row: any) => row.checked && concern.accepts(row.text)).map((row: any) => row.id))
  const missing = concerns.filter((_, index) => !options[index].length).map(row => row.name)
  const distinct = options[0].some((a: string) => options[1].some((b: string) => b !== a && options[2].some((c: string) => c !== a && c !== b)))
  return { passed: objectValid && !missing.length && distinct, objectValid, missing,
    independentlySelectable: distinct, concerns: concerns.map((row, index) => ({ name: row.name, selection_ids: options[index] })) }
}

export function normalizedCitation(url: string) {
  const parsed = new URL(url.replace(/[.,;。；]+$/, ''))
  parsed.hash = ''
  return parsed.href
}

export function formalCitationSources(text: string) {
  const bibliography = /^\s*(?:[-*]\s*)?\[(\d+)\]\s*.*https?:\/\/[^\s<>)\]]+/gm
  const entries = [...text.matchAll(bibliography)]
  const body = text.replace(bibliography, '')
  const sources = new Map<string, { url: string; labels: string[]; bodyCited: boolean }>()
  for (const match of entries) {
    for (const raw of match[0].match(/https?:\/\/[^\s<>)\]]+/g) ?? []) {
      const url = normalizedCitation(raw)
      const row = sources.get(url) ?? { url, labels: [], bodyCited: false }
      row.labels.push(match[1])
      row.bodyCited ||= new RegExp('\\[' + match[1] + '\\]').test(body)
      sources.set(url, row)
    }
  }
  for (const line of body.split('\n')) {
    if (!/[\p{L}]/u.test(line.replace(/https?:\/\/[^\s<>)\]]+/g, '').replace(/\[[^\]]*\]/g, ''))) continue
    for (const raw of line.match(/https?:\/\/[^\s<>)\]]+/g) ?? []) {
      const url = normalizedCitation(raw)
      const row = sources.get(url) ?? { url, labels: [], bodyCited: false }
      row.bodyCited = true
      sources.set(url, row)
    }
  }
  return [...sources.values()]
}
