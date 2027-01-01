import type { ResearchExplanation } from './researchCoverage'
import type { LiveResearch } from './liveSchema'

export type ScopeReason = {
  key: string
  directionId?: string
  kind: ResearchExplanation['kind']
  title: string
  summary: string
  detail: string
  impact: string
  suggestion: string
  evidence: { role: string; url: string; label: string }[]
}
const subjects = {
  subagent: '子代理',
  parallel_workspace: '并行工作区',
  orchestration: '代理编排',
  benchmark: '量化基准',
  group_booking: '团体预约条件',
  opening_hours: '开放时间',
  holiday_hours: '假日开放时间',
  fees: '费用',
  accessibility: '无障碍入口',
} as const
const roles = {
  capability_table: '第三方能力表',
  integration_guide: '官方集成说明',
  native_feature_list: '原生功能清单',
  official_document: '官方说明',
  comparison: '对照材料',
  required_page: '指定必读页面',
  terms: '适用条款',
  schedule: '时间安排',
  quote: '报价说明',
} as const
const priorities: Record<ScopeReason['kind'], number> = {
  conflicting_evidence: 0,
  scope_difference: 1,
  required_page_missing: 2,
  required_page_partial: 3,
  missing_condition: 4,
  task_incomplete: 5,
  budget_limited: 6,
  detail_unavailable: 7,
  pending: 8,
}

function explain(item: ResearchExplanation): ScopeReason {
  const subject = item.subject ? subjects[item.subject] : item.dimension
  const title = item.object_label ? `${item.object_label}的${item.dimension}` : item.dimension
  const links = item.evidence.map((link) => ({ ...link, label: roles[link.role] }))
  const result: ScopeReason = {
    key: JSON.stringify([
      item.direction_id,
      item.object_id,
      item.dimension,
      item.kind,
      item.focus,
      item.subject,
      item.budget,
    ]),
    directionId: item.direction_id,
    kind: item.kind,
    title,
    summary: '',
    detail: '',
    impact: '',
    suggestion: '',
    evidence: links,
  }
  switch (item.kind) {
    case 'scope_difference': {
      const native = item.focus === 'native_capability'
      const hasTable = links.some((link) => link.role === 'capability_table')
      const hasGuide = links.some((link) => link.role === 'integration_guide')
      if (native && hasTable && hasGuide && item.subject === 'subagent') {
        result.summary =
          '现有资料能确认工作台如何接入代理，尚不能确认哪些子代理功能由产品自身提供。'
        result.detail =
          '第三方能力表列出产品自身支持的功能。官方集成说明介绍工作台怎样接入外部代理、查看子代理记录。能查看记录，无法据此确定工作台本身能否创建和运行子代理。'
        result.impact =
          '可参考工作区与代理接入方式的比较。若选型要求原生子代理能力，暂时无法据此下结论。'
        result.suggestion = '查看目标版本的原生功能清单，确认子代理由工作台还是接入的代理执行。'
      } else {
        result.summary = `现有资料讨论的适用范围不同，尚不能在同一口径下确认${subject}。`
        result.detail = '两类材料讨论的层次或适用范围不同，当前不能将这种差异直接判作事实矛盾。'
        result.impact = `已确认部分仍可参考，涉及${subject}的比较结论需要保留适用范围。`
        result.suggestion = `按同一对象、版本和条件核对${subject}，分别确认各份材料能支持的范围。`
      }
      break
    }
    case 'conflicting_evidence': {
      const native = item.focus === 'native_capability' && item.subject
      const lists = links.filter((link) => link.role === 'native_feature_list').length === 2
      result.summary =
        native && lists
          ? `同一版本的两份功能清单对原生${subject}支持给出了相反说明。`
          : `同一口径的资料对${subject}给出了相反说明，分歧尚未消解。`
      result.detail = '已有材料涉及同一对象及适用条件，但给出的结论相反；本轮研究保留双方说明。'
      result.impact = `暂时不能根据这些材料对${subject}下确定结论，其余已确认内容仍可使用。`
      result.suggestion = `核对目标版本及相同条件下的原始说明，确认${subject}的实际适用情况。`
      break
    }
    case 'missing_condition':
      result.summary =
        item.focus === 'comparable_benchmark'
          ? `缺少同口径基准，尚不能比较${subject}。`
          : `尚未取得可核对的${subject}必要条件。`
      result.detail =
        item.focus === 'comparable_benchmark'
          ? item.subject === 'fees'
            ? '现有报价的比较条件尚未对齐，不能直接据此比较总费用。'
            : '现有数据的比较条件尚未对齐，不能据此作确定的比较判断。'
          : '本轮材料未能满足已确认问题中的必要条件，限制涉及当前这一项结论。'
      result.impact = `涉及${subject}的结论仍不能确认，已回答的其他部分保留。`
      result.suggestion =
        item.focus === 'comparable_benchmark'
          ? item.subject === 'fees'
            ? '按相同人数和计费范围核对报价，再比较总费用。'
            : '按已确认问题要求的相同条件核对基准，再比较结果。'
          : `核对${subject}的原始要求和完整适用条件。`
      break
    case 'required_page_missing':
    case 'required_page_partial':
      result.summary =
        item.kind === 'required_page_partial'
          ? `指定必读页面只取得片段，尚未读到完整${subject}。`
          : `指定必读页面尚未取得可核对正文，无法确认${subject}。`
      result.detail = '这一限制来自用户明确指定的取证要求；已取得的其他内容继续保留。'
      result.impact = `暂时不能根据现有材料确认${subject}的完整条件。`
      result.suggestion = `查看指定页面中${subject}的完整条款及例外。`
      break
    case 'task_incomplete':
      result.summary = `本轮相关调查尚未完成，未能确认${subject}。`
      result.detail = '实际派发任务的结算记录仍显示未完成；已成功取得的材料继续保留。'
      result.impact = `${subject}仍受影响，不能用其他已完成事项替代这一结论。`
      result.suggestion = `先核对已保存材料能说明的范围，再检查${subject}尚未完成的必要条件。`
      break
    case 'budget_limited':
      result.summary = `${
        item.budget === 'query'
          ? '本轮查询额度已用尽'
          : item.budget === 'summary'
            ? '本轮摘要额度已用尽'
            : item.budget === 'supervisor'
              ? '本轮主管决策轮次已用尽'
              : '本轮研究已触及执行额度'
      }，未能完成${subject}的必要核对。`
      result.detail = '这项限制来自本轮实际执行记录，未使用的额度或派发前拒绝不会被计作研究失败。'
      result.impact = `${subject}仍不能确定；已取得成果继续可用。`
      result.suggestion = `先查看已保存来源，确认${subject}缺少的条件，不直接用其他适用范围的资料替代。`
      break
    case 'pending':
      result.summary = `已有材料已保留，${subject}的适用条件尚待判断。`
      result.detail = '尚待判断表示必要核对未完成，不能据此宣称没有来源。'
      result.impact = `现阶段请勿依据尚未确认的${subject}安排或决策。`
      result.suggestion = `结合已保存材料核对${subject}的完整适用条件。`
      break
    case 'detail_unavailable':
      result.summary = `${item.dimension}仍有未确认事项，旧记录未保存具体影响与来源。`
      result.detail = '目前只能确认这一方向的限制类别，无法确定涉及的具体子项或对应依据。'
      result.impact = '已确认内容仍可阅读；不能根据这条历史提示推测某个来源或具体功能缺失。'
      result.suggestion = '请按报告所列的适用范围阅读；现有记录不足以给出更具体的核对建议。'
  }
  return result
}

export function scopeReasons(
  research: Pick<LiveResearch, 'researchCoverage' | 'errors' | 'execution'> & { id?: string },
): ScopeReason[] {
  const incoming = research.researchCoverage
  const coverage =
    research.id && incoming?.research_id && incoming.research_id !== research.id
      ? undefined
      : incoming
  const result = (coverage?.explanation?.items ?? []).map(explain)
  for (const direction of coverage?.directions ?? []) {
    if (direction.confirmed || result.some((reason) => reason.directionId === direction.id))
      continue
    const item: ResearchExplanation = {
      direction_id: direction.id,
      dimension: direction.text,
      kind: direction.status === 'pending' ? 'pending' : 'detail_unavailable',
      evidence: [],
    }
    const reason = explain(item)
    if (direction.conflicts.length) {
      reason.summary = `${direction.text}仍有资料分歧。旧记录未保存分歧涉及的具体子项和来源，无法确定哪项结论受影响。`
    } else if (direction.gaps.length) {
      reason.summary = `${direction.text}仍有未补齐事项。旧记录未保存具体条件、影响和来源。`
    }
    result.push(reason)
  }
  for (const url of coverage?.required_pages_missing ?? []) {
    if (result.some((reason) => reason.evidence.some((link) => link.url === url))) continue
    result.push(
      explain({
        dimension: '指定必读要求',
        kind: 'required_page_missing',
        evidence: [{ role: 'required_page', url }],
      }),
    )
  }
  const codes = new Set(
    research.errors
      .filter((error) => error.node !== 'final_report_generation')
      .map((error) => error.code),
  )
  if (codes.has('coverage_gap') && !result.length && coverage?.complete !== true)
    result.push(explain({ dimension: '研究范围', kind: 'detail_unavailable', evidence: [] }))
  const tasks = research.execution?.tasks ?? []
  const failedTasks = tasks.filter((task) => ['failed', 'receipt_unknown'].includes(task.status))
  const settled = coverage?.complete === true && !failedTasks.length
  const necessaryWorkMissing = !!coverage?.required_pages_missing.length ||
    !!coverage?.directions.some((direction) => direction.status === 'limited' || direction.gaps.length || direction.conflicts.length)
  if (
    !settled &&
    necessaryWorkMissing &&
    [...codes].some((code) =>
      [
        'iteration_limit',
        'query_limit',
        'research_budget_exhausted',
        'search_budget_exhausted',
      ].includes(code),
    ) &&
    !result.some((reason) => reason.kind === 'budget_limited')
  )
    result.push(explain({ dimension: '尚未完成的研究项', kind: 'budget_limited', evidence: [] }))
  if (
    !settled &&
    [...codes].some((code) =>
      ['research_failed', 'researcher_failed', 'task_failed'].includes(code),
    ) &&
    !result.some((reason) => reason.kind === 'task_incomplete')
  ) {
    if (failedTasks.length) {
      for (const task of failedTasks) {
        const reason = explain({ dimension: task.topic, kind: 'task_incomplete', evidence: [] })
        reason.key += task.id
        result.push(reason)
      }
    } else if (!tasks.length && !result.length) {
      const reason = explain({
        dimension: '研究执行情况',
        kind: 'detail_unavailable',
        evidence: [],
      })
      reason.summary = '记录包含研究执行限制，但未保存可确认的任务及影响范围。'
      result.push(reason)
    }
  }
  for (const reason of result.filter((item) => item.kind === 'budget_limited')) {
    if ([...codes].some((code) => ['query_limit', 'search_budget_exhausted'].includes(code))) {
      reason.summary = `本轮查询额度已用尽，未能完成${reason.title}的必要核对。`
      reason.detail = '实际查询记录显示本轮额度已用尽，已有来源继续保留；这不表示外部没有相应资料。'
    } else if (codes.has('iteration_limit')) {
      reason.summary = `本轮主管决策轮次已用尽，${reason.title}的判断仍未完成。`
      reason.detail = '已收齐的材料继续保留；主管轮次用尽不能被记作任务失败或全方向已确认。'
    }
  }
  const unique = [...new Map(result.map((reason) => [reason.key, reason])).values()]
  return unique.sort((a, b) => priorities[a.kind] - priorities[b.kind])
}

export function scopeLabel(reasons: readonly ScopeReason[]) {
  const limited = reasons.filter((reason) => reason.kind !== 'pending').length
  const pending = reasons.length - limited
  return limited ? '研究范围受限' : pending ? '研究范围待判断' : '已确认'
}
