export function navigate(route: string) {
  window.location.hash = 'skill-evolution' + (route ? '/' + route : '')
}

export function short(id: string) {
  return id.slice(0, 10)
}
export function skillTitle(name: string) {
  const names: Record<string, string> = {
    'product-comparison': '产品对比',
    'academic-research': '学术研究',
    'news-timeline': '时间线梳理',
    'people-research': '人物调研',
  }
  return names[name] ?? name
}

export const stageLabels = {
  development: '开发集评估',
  diagnose: '失败归因',
  generate: '候选生成',
  selection: '选择集评估',
  freeze: '冻结候选',
  final: '最终测试',
  promote: '上线审核',
  rollback: '版本回滚',
}
export const stateLabels = {
  ready: '等待操作',
  running: '执行中',
  failed: '阶段失败',
  interrupted: '执行中断',
  no_candidate: '无可用候选',
  promoted: '已上线',
  rolled_back: '已回滚',
}
export const splitLabels = { development: '开发集', selection: '选择集', final: '最终测试集' }
export const metrics: Record<string, string> = {
  criteria_coverage_score: '标准覆盖率',
  citation_grounding_score: '引用可信度',
  source_support_score: '来源支持度',
}
export const parameters: Record<string, string> = {
  candidates: '最多候选数',
  max_skill_chars: '方法正文上限（字符）',
  max_output_chars: '研究输出上限（字符）',
  max_tokens: 'Token 上限',
  max_searches: '搜索次数',
  max_seconds: '耗时上限（秒）',
  max_failures: '允许失败次数',
  recursion_limit: '图递归上限',
  coverage_gain: '最低覆盖率增幅',
  support_floor: '来源支持度下限',
  max_regression: '最大单项回退幅度',
  rounds: '轮数',
  analysis_calls: '诊断次数',
  generation_calls: '生成次数',
}
