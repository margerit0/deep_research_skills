import type { BackendConfig, RunSelection } from '../data/liveSchema'
import { roleLabels } from '../data/live'
import { Icon } from './Icon'
import { Picker } from './Picker'
import { budgetLabels } from '../data/researchUsage'

const effortOrder: Record<string, number> = {
  none: 0,
  minimal: 1,
  low: 2,
  medium: 3,
  high: 4,
  xhigh: 5,
}

function modelFamily(model: string) {
  const name = model.split('/').at(-1)?.toLowerCase() ?? ''
  return name.startsWith('grok') ? 0 : name.startsWith('deepseek') ? 1 : 2
}

export function BackendControls({
  config,
  open,
  onOpen,
  selection,
  locked = false,
  skillOpen = false,
  onSkillOpen,
  tavilyOpen = false,
  onTavilyOpen,
  onChange,
  budgetEnabled = true,
}: {
  config?: BackendConfig
  open: boolean
  onOpen: (open: boolean) => void
  selection?: RunSelection
  locked?: boolean
  skillOpen?: boolean
  onSkillOpen?: (open: boolean) => void
  tavilyOpen?: boolean
  onTavilyOpen?: (open: boolean) => void
  onChange?: (selection: RunSelection) => void
  budgetEnabled?: boolean
}) {
  const catalog = config?.catalog
  const modelOptions =
    catalog?.models
      .filter((item) => item.max_tokens !== 32000)
      .sort(
        (a, b) =>
          modelFamily(a.model) - modelFamily(b.model) ||
          a.model.localeCompare(b.model, undefined, { sensitivity: 'base' }) ||
          (effortOrder[catalog.efforts?.[a.id] ?? ''] ?? 6) -
            (effortOrder[catalog.efforts?.[b.id] ?? ''] ?? 6) ||
          a.provider.localeCompare(b.provider),
      ) ?? []
  const selectable =
    !!catalog && config?.configuration_version === 1 && config?.submission_recovery_version === 1
  const chosen: RunSelection | undefined =
    selection ??
    (catalog
      ? {
          version: 1 as const,
          models: catalog.defaults,
          skills: { mode: 'auto' as const, allowed: [] },
          ...(catalog.tavily_providers ? { tavily_provider: 'official' as const } : {}),
          ...(budgetEnabled && catalog.research_budget_policy_version === 1
            ? { research_budget_profile: catalog.default_research_budget_profile ?? 'standard' }
            : {}),
        }
      : undefined)
  const selectedModel = catalog?.models.find((item) => item.id === chosen?.models.RESEARCHER)?.model
  const balanced = Object.fromEntries(
    Object.entries(chosen?.models ?? {}).map(([role, id]) => [
      role,
      catalog?.balanced?.[id]?.[role] ?? id,
    ]),
  )
  const canBalance = Object.entries(balanced).some(([role, id]) => chosen?.models[role] !== id)
  const selectedBudgetProfile =
    (locked ? config?.research_budget?.profile : undefined) ??
    chosen?.research_budget_profile ??
    catalog?.default_research_budget_profile ??
    'standard'
  const model = config?.models.find((item) => item.role === 'RESEARCHER')?.model
  return (
    <>
      <div className="cw-picker">
        <button
          type="button"
          id="cw-model"
          className="cw-picker-trigger"
          aria-label="查看后端模型"
          aria-expanded={open}
          aria-controls="cw-backend-models"
          onClick={() => onOpen(!open)}
        >
          <span className="cw-picker-trigger-label">{selectedModel || model || '后端模型'}</span>
          <Icon name="chevron" />
        </button>
        {open && (
          <div
            className="cw-picker-menu cw-backend-models"
            id="cw-backend-models"
            role="region"
            aria-label="后端实际配置"
            onKeyDown={(event) => {
              if (event.key === 'Escape') {
                event.preventDefault()
                onOpen(false)
                document.getElementById('cw-model')?.focus()
              }
            }}
          >
            <div className="cw-menu-heading">
              {selectable ? (locked ? '本轮配置 · 已锁定' : '本次研究模型') : '当前服务配置'}
            </div>
            {selectable && chosen && !locked && canBalance && (
              <button
                type="button"
                className="cw-quiet"
                onClick={() => onChange?.({ ...chosen, models: balanced })}
              >
                分角色平衡 · 调整 xhigh 思考强度
              </button>
            )}
            {selectable && chosen
              ? Object.entries(roleLabels).map(([role, label]) => (
                  <label key={role} className="cw-config-role">
                    <span>{label}</span>
                    <select
                      aria-label={`${label}模型`}
                      value={chosen.models[role]}
                      disabled={locked}
                      onChange={(event) =>
                        onChange?.({
                          ...chosen,
                          models: { ...chosen.models, [role]: event.target.value },
                        })
                      }
                    >
                      {!modelOptions.some((item) => item.id === chosen.models[role]) && (
                        <option
                          value={chosen.models[role]}
                          hidden={catalog.models.some((item) => item.id === chosen.models[role])}
                        >
                          {catalog.models.some((item) => item.id === chosen.models[role])
                            ? '当前配置'
                            : '历史配置'}
                          {' · '}
                          {catalog.models.find((item) => item.id === chosen.models[role])?.model ??
                            config?.models.find((item) => item.role === role)?.model}
                        </option>
                      )}
                      {modelOptions.map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.model}
                          {catalog.efforts?.[item.id] ? ` · ${catalog.efforts[item.id]}` : ''}
                          {item.max_tokens ? ` · ${item.max_tokens} tokens` : ''} · {item.provider}
                        </option>
                      ))}
                    </select>
                  </label>
                ))
              : config?.models.map((item) => (
                  <div key={item.role} className="cw-backend-role">
                    <span>{roleLabels[item.role] ?? item.role}</span>
                    <strong>{item.model}</strong>
                  </div>
                ))}
            {selectable &&
              chosen &&
              budgetEnabled &&
              catalog.research_budget_policy_version === 1 &&
              (!locked ||
                !!config?.research_budget ||
                chosen.research_budget_profile !== undefined) &&
              !!catalog.research_budget_profiles?.length && (
                <div className="cw-budget-selection">
                  <label className="cw-config-role">
                    <span>研究预算</span>
                    <select
                      aria-label="研究预算档位"
                      value={selectedBudgetProfile}
                      disabled={locked}
                      onChange={(event) =>
                        onChange?.({
                          ...chosen,
                          research_budget_profile: event.target.value as
                            'quick' | 'standard' | 'deep',
                        })
                      }
                    >
                      {catalog.research_budget_profiles.map((profile) => (
                        <option key={profile.id} value={profile.id}>
                          {profile.label ?? budgetLabels[profile.id]}
                        </option>
                      ))}
                    </select>
                  </label>
                  {catalog.research_budget_profiles
                    .filter((profile) => profile.id === selectedBudgetProfile)
                    .map((profile) => (
                      <p key={profile.id} data-testid="budget-profile-limits">
                        最多 {profile.query_limit} 次新查询、{profile.summary_limit} 次摘要请求、
                        {profile.supervisor_limit} 轮主管决策。来源覆盖检查目标{' '}
                        {profile.source_target} 个，证据充分可提前停止。
                      </p>
                    ))}
                  <p>发送后固定整项研究预算，补答与修订不重置额度。各档均须完整核验。</p>
                </div>
              )}
            {selectable ? (
              <p>
                {locked
                  ? '澄清、重试与恢复沿用本轮配置。'
                  : '发送后固定本轮配置，下一轮可重新选择。'}
              </p>
            ) : (
              <>
                <p>模型由后端配置。Skills 根据研究任务自动加载。</p>
                <p>本轮暂不支持按次切换模型或手选 Skills。</p>
              </>
            )}
          </div>
        )}
      </div>
      {selectable && chosen ? (
        <div className="cw-picker">
          <button
            type="button"
            id="cw-live-skills"
            className="cw-picker-trigger"
            aria-label="配置 Skills 允许集合"
            aria-expanded={skillOpen}
            aria-controls="cw-live-skills-menu"
            onClick={() => onSkillOpen?.(!skillOpen)}
          >
            <Icon name="layers" />
            <span>
              Skills ·{' '}
              {chosen.skills.mode === 'auto' ? '自动' : `允许 ${chosen.skills.allowed.length} 项`}
            </span>
            <Icon name="chevron" />
          </button>
          {skillOpen && (
            <div
              id="cw-live-skills-menu"
              className="cw-picker-menu cw-backend-models"
              role="region"
              aria-label="Skills 允许集合"
              onKeyDown={(event) => {
                if (event.key === 'Escape') {
                  event.preventDefault()
                  onSkillOpen?.(false)
                  document.getElementById('cw-live-skills')?.focus()
                }
              }}
            >
              <div className="cw-menu-heading">
                {locked ? '本轮 Skills · 已锁定' : '允许自动加载的 Skills'}
              </div>
              <label className="cw-config-check">
                <input
                  type="checkbox"
                  checked={chosen.skills.mode === 'auto'}
                  disabled={locked}
                  onChange={(event) =>
                    onChange?.({
                      ...chosen,
                      skills: { mode: event.target.checked ? 'auto' : 'manual', allowed: [] },
                    })
                  }
                />
                自动 · 全部可用
              </label>
              {catalog.skills.map((item) => (
                <label key={item.name} className="cw-config-check" title={item.description}>
                  <input
                    type="checkbox"
                    disabled={locked || chosen.skills.mode === 'auto'}
                    checked={
                      chosen.skills.mode === 'auto' || chosen.skills.allowed.includes(item.name)
                    }
                    onChange={(event) =>
                      onChange?.({
                        ...chosen,
                        skills: {
                          mode: 'manual',
                          allowed: (event.target.checked
                            ? [...chosen.skills.allowed, item.name]
                            : chosen.skills.allowed.filter((name) => name !== item.name)
                          ).sort(),
                        },
                      })
                    }
                  />
                  <span>{item.name}</span>
                </label>
              ))}
              <p>
                手选集合限定允许加载的方法论；实际加载情况见研究员执行记录。空集合表示不加载
                Skills。
              </p>
            </div>
          )}
        </div>
      ) : (
        <span className="cw-picker-trigger cw-fixed-skill" title="由后端研究员按需自动加载方法论">
          <Icon name="layers" />
          <span>Skills · 自动</span>
        </span>
      )}
      {selectable && chosen && catalog.tavily_providers && (
        <Picker
          name="tavily"
          label={`Tavily · ${chosen.tavily_provider === 'ivanli' ? 'Ivanli' : '官方'}`}
          value={chosen.tavily_provider ?? 'official'}
          options={catalog.tavily_providers.map((item) => ({
            id: item.id,
            label: item.available ? item.label : `${item.label} · 未配置`,
            disabled: !item.available,
          }))}
          open={tavilyOpen}
          locked={locked}
          onOpen={(yes) => onTavilyOpen?.(yes)}
          onChange={(id) =>
            onChange?.({ ...chosen, tavily_provider: id === 'ivanli' ? 'ivanli' : 'official' })
          }
        />
      )}
    </>
  )
}
