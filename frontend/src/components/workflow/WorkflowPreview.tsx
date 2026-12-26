import { useEffect, useState } from 'react'
import { workflowErrorMessage } from '../../api/workflows'
import type { WorkflowApi } from '../../api/workflows'
import type { WorkflowRevision } from '../../data/workflowSchema'
import type { workflowChanges } from '../../data/workflowChanges'

export function useBaseRevision(api: WorkflowApi, workflowId: string, id: string | null) {
  const [attempt, retry] = useState(0)
  const [revision, setRevision] = useState<WorkflowRevision>()
  const [error, setError] = useState('')
  useEffect(() => {
    if (!id) return
    let disposed = false
    setError('')
    void api
      .revision(workflowId, id)
      .then((value) => {
        if (!disposed) setRevision(value)
      })
      .catch((error) => {
        if (!disposed) setError(workflowErrorMessage(error))
      })
    return () => {
      disposed = true
    }
  }, [api, workflowId, id, attempt])
  return {
    revision: revision?.revision_id === id ? revision : undefined,
    error,
    retry: () => retry((v) => v + 1),
  }
}

export function WorkflowPreview({
  base,
  changes,
  first,
  steps,
}: {
  base: ReturnType<typeof useBaseRevision>
  changes?: ReturnType<typeof workflowChanges>
  first: boolean
  steps: string[]
}) {
  const version = base.revision?.revision_number
  return (
    <section className="wf-preview" aria-label="发布预览">
      <h3>
        {first ? '首次发布 · v1' : version ? '对比 v' + version + ' 与当前草稿' : '对比基础修订'}
      </h3>
      <p className="wf-hint">{steps.join(' → ')}</p>
      {base.error && (
        <p role="alert">
          无法读取基础修订，暂时无法比较。{base.error}
          <button className="wf-button" onClick={base.retry}>
            重试对比
          </button>
        </p>
      )}
      {!first && !base.error && !changes && <p role="status">正在读取基础修订…</p>}
      {changes && (
        <>
          {!changes.execution.length && <p>执行内容未变化</p>}
          {(['execution', 'display'] as const).map(
            (kind) =>
              changes[kind].length > 0 && (
                <div key={kind}>
                  <h3>
                    {kind === 'execution' ? '执行变化' : '展示变化'} · {changes[kind].length}
                  </h3>
                  {changes[kind].map((item, i) => (
                    <div key={i} className="wf-difference">
                      <strong>{item.title}</strong>
                      {item.before && (
                        <p>
                          <b>v{version}</b>
                          {item.before}
                        </p>
                      )}
                      {item.after && (
                        <p className="is-draft">
                          <b>草稿</b>
                          {item.after}
                        </p>
                      )}
                    </div>
                  ))}
                </div>
              ),
          )}
        </>
      )}
    </section>
  )
}
