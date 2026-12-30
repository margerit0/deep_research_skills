import { expect, test } from '@playwright/test'
import { fakeConfig } from './langgraph-fixture'
import { assessLiveProposal, formalCitationSources, liveToolConfiguration, liveToolEnvironment, liveToolModel, liveToolRoles, liveToolSubmission, liveToolQuestion } from './toolCallsLiveGuard'

const build = 'a'.repeat(64)

test('C19 one group preserves independent questions while three headings can omit one', () => {
  const objects = [{ selected: 'free', candidates: [{ id: 'free', name: '自由线程 CPython', description: '实验构建' }] },
    { selected: 'gil', candidates: [{ id: 'gil', name: '默认 GIL CPython', description: '标准构建' }] }]
  const directions = ['GIL 状态', 'C 扩展兼容性', '适用限制'].map((title, index) => ({ id: 'q' + index, title, checked: true }))
  const proposal = { objects, directions, proposal_turn_id: 'p' }
  const mapping = { version: 1, proposal_turn_id: 'p', questions: directions.map(row => ({ selection_id: row.id, text: row.title, group: '同一个展示组' })) }
  expect(assessLiveProposal(proposal, mapping).passed).toBe(true)
  expect(assessLiveProposal({ ...proposal, directions: [{ id: 'merged', checked: true, title: 'GIL 状态、C 扩展兼容性和适用限制' }] }).passed).toBe(false)
  const shells = { ...proposal, directions: [directions[0], directions[1], { id: 'shell', checked: true, title: '更多 GIL 状态' }] }
  expect(assessLiveProposal(shells).missing).toContain('适用限制')
  expect(assessLiveProposal(shells).passed).toBe(false)
})

test('C20 scene mismatch or any prior business or wire record blocks before submission', () => {
  const scene = 'c'.repeat(64)
  const activity = { submissions: 0, sent_attempts: 0, acceptances: 0, audit_records: 0, browser_posts: 0 }
  const good = catalog()
  const config = { ...good, tool_calls_live_acceptance: { ...good.tool_calls_live_acceptance, scene, activity } }
  expect(() => liveToolConfiguration(config, build, scene)).not.toThrow()
  expect(() => liveToolConfiguration(config, build, 'd'.repeat(64))).toThrow('目录')
  for (const field of Object.keys(activity))
    expect(() => liveToolConfiguration({ ...config, tool_calls_live_acceptance: {
      ...config.tool_calls_live_acceptance, activity: { ...activity, [field]: 1 } } }, build, scene)).toThrow('只能只读')
})

test('C17 only body citations count; bare source URLs and uncited entries fail', () => {
  expect(formalCitationSources('https://docs.python.org/3.13/howto/free-threading.html\nhttps://peps.python.org/pep-0703/')).toEqual([])
  const entries = '[1] Official https://docs.python.org/3.13/howto/free-threading.html\n[2] PEP https://peps.python.org/pep-0703/'
  expect(formalCitationSources(entries).filter(row => row.bodyCited)).toHaveLength(0)
  expect(formalCitationSources('运行条件 [1]。扩展兼容条件 [2]。\n' + entries).filter(row => row.bodyCited)).toHaveLength(2)
})
function catalog() {
  return { ...fakeConfig, configuration_version: 1, submission_recovery_version: 1, scoping_proposal_version: 1,
    report_policy_version: 2,
    catalog: { models: [{ id: 'revision', model: liveToolModel, provider: 'openai-responses', max_tokens: null }],
      defaults: Object.fromEntries(liveToolRoles.map(role => [role, 'default'])), skills: [], efforts: { revision: 'medium' },
      tavily_providers: [{ id: 'official', label: '官方', available: true }], research_budget_policy_version: 1,
      default_research_budget_profile: 'standard', research_budget_profiles: [] },
    tool_calls_live_acceptance: { version: 1, enabled: true, mode: 'real', graph: 'research_agent_full', build,
      model: liveToolModel, provider: 'openai-responses', effort: 'medium' } }
}

test('C16 explicit real mode cannot accept disabled, fixture or offline environments', () => {
  expect(() => liveToolEnvironment({})).toThrow('显式启用')
  for (const key of ['ATLAS_API_FIXTURE', 'ATLAS_SUBMISSION_API', 'ATLAS_OFFLINE_ENABLED'])
    expect(() => liveToolEnvironment({ ATLAS_LIVE: '1', ATLAS_DEEPSEEK_TOOL_CALLS_LIVE: '1', [key]: '1' })).toThrow('混用')
})

test('C16 preflight rejects a wrong backend, missing revision, effort or search provider', () => {
  const good = catalog()
  expect(liveToolConfiguration(good, build).id).toBe('revision')
  expect(() => liveToolConfiguration(good, 'b'.repeat(64))).toThrow('构建')
  expect(() => liveToolConfiguration({ ...good, tool_calls_live_acceptance: { ...good.tool_calls_live_acceptance, mode: 'fixture' } }, build)).toThrow('真实')
  expect(() => liveToolConfiguration({ ...good, catalog: { ...good.catalog, models: [] } }, build)).toThrow('修订')
  expect(() => liveToolConfiguration({ ...good, catalog: { ...good.catalog, models: [
    ...good.catalog.models, { ...good.catalog.models[0], id: 'another', max_tokens: 32000 }],
    efforts: { revision: 'medium', another: 'medium' } } }, build)).toThrow('不唯一')
  expect(() => liveToolConfiguration({ ...good, catalog: { ...good.catalog, efforts: { revision: 'high' } } }, build)).toThrow('修订')
  expect(() => liveToolConfiguration({ ...good, catalog: { ...good.catalog, tavily_providers: [] } }, build)).toThrow('Tavily')
})

test('C16 every actual browser POST must retain all six revisions and single study limit', () => {
  const { selection } = liveToolConfiguration(catalog(), build)
  const body = { selection, report_policy_version: 2, text: liveToolQuestion, scope: { action: 'start' } }
  expect(() => liveToolSubmission(body, selection, 0)).not.toThrow()
  for (const role of liveToolRoles) {
    expect(() => liveToolSubmission({ ...body, selection: { ...selection, models: { ...selection.models, [role]: 'default' } } }, selection, 0)).toThrow('发送前')
  }
  expect(() => liveToolSubmission(body, selection, 1)).toThrow('只允许')
  expect(() => liveToolSubmission(body, selection, 2)).toThrow('只允许')
})
