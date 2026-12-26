import { Fragment, useEffect, useRef } from 'react'
import { LockKeyhole, Plus } from 'lucide-react'
import { workflowNodeLabel } from '../../data/workflowEditing'
import { WORKFLOW_MAX_NODES } from '../../data/workflowSchema'
import type { WorkflowDocument, WorkflowNodeCatalog } from '../../data/workflowSchema'
import { WorkflowGlyph } from './WorkflowUI'

type Step = WorkflowDocument['definition']['nodes'][number]

export const examples: Record<string, string> = {
  optimize_plan:
    '在已确认的研究范围内，列出需要独立核实的关键假设，为每个假设补充验证路径与优先查证的来源。',
  organize_notes:
    '按主题合并重复发现，保留每条结论的来源链接和发布日期，单独列出证据不足或来源相互矛盾的内容。',
}

export function WorkflowSteps({
  document,
  catalog,
  ordered,
  selected,
  select,
  insert,
  locked,
  readOnly,
  issueNodes,
  changed,
}: {
  document: WorkflowDocument
  catalog: WorkflowNodeCatalog
  ordered: Step[]
  selected: string | null
  select: (id: string) => void
  insert: (type: string, after: string) => void
  locked: boolean
  readOnly: boolean
  issueNodes: Set<string>
  changed: Map<string, string>
}) {
  const active = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    active.current?.scrollIntoView({ block: 'nearest' })
  }, [selected])
  const types = new Map(catalog.node_types.map((type) => [type.type, type]))
  const steps = ordered.filter((node) => types.get(node.type)?.kind !== 'system')
  const add = (typeName: string, after: string) => {
    const type = types.get(typeName)
    if (!type || readOnly) return null
    const repeat = ordered.some((step) => step.type === typeName)
    return (
      <button
        className="wf-step is-add"
        aria-label={'添加' + type.label}
        title={ordered.length >= WORKFLOW_MAX_NODES ? '已达到 30 个主流程节点上限' : undefined}
        disabled={locked || ordered.length >= WORKFLOW_MAX_NODES}
        onClick={() => insert(typeName, after)}
      >
        <span className="wf-step-icon">
          <Plus />
        </span>
        {repeat ? '再添加' : '添加'}
        {type.label}
      </button>
    )
  }
  return (
    <section className="wf-steps" aria-label="研究步骤">
      <div className="wf-pane-heading">
        <h2>研究步骤</h2>
        <span className="wf-hint">{steps.length} 步 · 已折叠系统节点</span>
      </div>
      <div className="wf-sequence">
        {!ordered.some((n) => n.type === 'clarify_with_user') &&
          add('clarify_with_user', 'prepare_research')}
        {steps.map((step, index) => {
          const type = types.get(step.type)!
          const label = workflowNodeLabel(document, catalog, step.id)
          const next = steps[index + 1]?.type
          return (
            <Fragment key={step.id}>
              <button
                className={'wf-step' + (type.kind === 'extension' ? ' is-extension' : '')}
                aria-pressed={selected === step.id}
                ref={selected === step.id ? active : null}
                onClick={() => select(step.id)}
              >
                <span className="wf-step-icon">
                  <WorkflowGlyph type={step.type} />
                </span>
                <span className="wf-step-title">
                  {label || type.label}
                  {label && !label.startsWith(type.label) && <small>{type.label}</small>}
                </span>
                {issueNodes.has(step.id) ? (
                  <span className="wf-tag is-warning">待检查</span>
                ) : changed.has(step.id) ? (
                  <span className="wf-tag">{changed.get(step.id)}</span>
                ) : (
                  type.min_instances === 1 && <LockKeyhole aria-label="必需步骤" />
                )}
              </button>
              {next === 'supervisor_subgraph' && add('optimize_plan', step.id)}
              {next === 'final_report_generation' && add('organize_notes', step.id)}
            </Fragment>
          )
        })}
      </div>
    </section>
  )
}
