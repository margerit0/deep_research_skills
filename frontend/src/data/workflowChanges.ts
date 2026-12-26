import { normalizedWorkflowDefinition } from './workflowSchema'
import type { WorkflowDocument, WorkflowNodeCatalog } from './workflowSchema'
import { workflowNodeLabel, workflowPositions } from './workflowEditing'

type Change = { title: string; before?: string; after?: string }

export function workflowChanges(
  base: WorkflowDocument,
  draft: WorkflowDocument,
  catalog: WorkflowNodeCatalog,
) {
  const previous = normalizedWorkflowDefinition(base.definition)
  const current = normalizedWorkflowDefinition(draft.definition)
  const oldNodes = new Map(previous.nodes.map((node) => [node.id, node]))
  const newNodes = new Map(current.nodes.map((node) => [node.id, node]))
  const beforeLabel = (id: string) => workflowNodeLabel(base, catalog, id)
  const afterLabel = (id: string) => workflowNodeLabel(draft, catalog, id)
  const changed = new Map<string, string>()
  const execution: Change[] = []
  const display: Change[] = []
  if (base.name !== draft.name)
    display.push({ title: '流程名称', before: base.name, after: draft.name })
  const oldPositions = workflowPositions(base, catalog)
  const newPositions = workflowPositions(draft, catalog)
  let moved = 0
  for (const node of previous.nodes) {
    if (!newNodes.has(node.id))
      execution.push({
        title: '移除 · ' + beforeLabel(node.id),
        before: node.parameters.instructions,
      })
  }
  for (const node of current.nodes) {
    const id = node.id
    const old = oldNodes.get(id)
    const label = afterLabel(id)
    const after = node.parameters.instructions
    if (!old) {
      execution.push({ title: '新增 · ' + label, after })
      changed.set(id, '新增')
      continue
    }
    if (node.type !== old.type || node.type_version !== old.type_version) {
      execution.push({
        title: '步骤类型 · ' + label,
        before: old.type + ' v' + old.type_version,
        after: node.type + ' v' + node.type_version,
      })
      changed.set(id, '修改')
    }
    if (old.parameters.instructions !== after) {
      execution.push({ title: '处理要求 · ' + label, before: old.parameters.instructions, after })
      changed.set(id, '修改')
    }
    if (beforeLabel(id) !== label)
      display.push({ title: '节点名称', before: beforeLabel(id), after: label })
    const a = oldPositions.get(id),
      b = newPositions.get(id)
    if (a?.x !== b?.x || a?.y !== b?.y) moved++
  }
  if (moved) display.push({ title: moved + ' 个节点的位置变化' })
  if (JSON.stringify(base.presentation.viewport) !== JSON.stringify(draft.presentation.viewport))
    display.push({ title: '画布视口变化' })
  if (JSON.stringify(previous.edges) !== JSON.stringify(current.edges)) {
    // A valid v1 definition has exactly one normal successor per step.
    const connections = (
      edges: typeof current.edges,
      other: typeof current.edges,
      label: (id: string) => string,
    ) =>
      edges
        .filter((e) => !other.some((o) => o.source === e.source && o.target === e.target))
        .map((e) => label(e.source) + ' → ' + label(e.target))
        .join('、')
    execution.push({
      title: '正常连接',
      before: connections(previous.edges, current.edges, beforeLabel),
      after: connections(current.edges, previous.edges, afterLabel),
    })
  }
  if (JSON.stringify(previous.defaults) !== JSON.stringify(current.defaults)) {
    const selection = (d: typeof current) =>
      d.defaults.selection ? '使用流程默认配置' : '沿用研究配置'
    execution.push({
      title: '模型与 Skills 配置变化',
      before: selection(previous),
      after: selection(current),
    })
  }
  return { execution, display, changed }
}
