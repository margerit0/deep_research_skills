import { useState, useEffect, useCallback, useRef } from 'react'
import { Workflow, Star } from 'lucide-react'
import type { WorkflowApi } from '../../api/workflows'
import { workflowErrorMessage } from '../../api/workflows'
import type { WorkflowSummary } from '../../data/workflowSchema'

const readIds = (key: string): string[] => {
  try {
    const ids: unknown = JSON.parse(localStorage.getItem(key) ?? '[]')
    if (Array.isArray(ids)) return ids.filter((id) => typeof id === 'string')
  } catch {
    /* Unavailable browser storage does not block viewing workflows. */
  }
  return []
}

export function useWorkflowPreferences(base: string) {
  const prefix = 'atlas.workflow.library.v1:' + encodeURIComponent(base) + ':'
  const [favorites, setFavorites] = useState(() => readIds(prefix + 'favorites'))
  const [recent, setRecent] = useState(() => readIds(prefix + 'recent'))
  const localRecent = useRef(recent)
  const [temporary, setTemporary] = useState(false)
  const write = useCallback(
    (name: string, ids: string[]) => {
      try {
        localStorage.setItem(prefix + name, JSON.stringify(ids))
      } catch {
        setTemporary(true)
      }
    },
    [prefix],
  )
  const remember = useCallback(
    (id: string) => {
      const saved = readIds(prefix + 'recent')
      const next = [
        id,
        ...(saved.length ? saved : localRecent.current).filter((v) => v !== id),
      ].slice(0, 30)
      localRecent.current = next
      write('recent', next)
      setRecent(next)
    },
    [prefix, write],
  )
  const toggle = (id: string) => {
    const stored = temporary ? favorites : readIds(prefix + 'favorites')
    const others = stored.filter((v) => v !== id)
    const next = favorites.includes(id) ? others : [id, ...others]
    setFavorites(next)
    write('favorites', next)
  }
  return { favorites, recent, remember, toggle, temporary }
}

/** Search all summary pages only when the current filter needs them. */
export function useWorkflowList(
  api: WorkflowApi,
  enabled: boolean,
  filter: string,
  complete: boolean,
  generation: number,
) {
  const [items, setItems] = useState<WorkflowSummary[]>([])
  const [cursor, setCursor] = useState<number | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const sequence = useRef(0)
  const read = useCallback(
    async (after = 0) => {
      const request = ++sequence.current
      setLoading(true)
      setError('')
      try {
        let next: number | null = after
        const result = new Map<string, WorkflowSummary>()
        const visited = new Set<number>()
        do {
          if (visited.has(next)) throw new Error('Invalid workflow cursor')
          visited.add(next)
          const page = await api.list(filter, next)
          if (request !== sequence.current) return
          for (const item of page.items) result.set(item.workflow_id, item)
          next = page.next_cursor
        } while (complete && next !== null)
        setItems((previous) =>
          after
            ? [...previous.filter((item) => !result.has(item.workflow_id)), ...result.values()]
            : [...result.values()],
        )
        setCursor(next)
      } catch (error) {
        if (request === sequence.current) setError(workflowErrorMessage(error))
      } finally {
        if (request === sequence.current) setLoading(false)
      }
    },
    [api, filter, complete],
  )
  useEffect(() => {
    if (!enabled) return
    setItems([])
    setCursor(null)
    void read()
    return () => {
      sequence.current++
    }
  }, [enabled, read, generation])
  return {
    items,
    loading,
    error,
    cursor,
    more: () => void read(cursor ?? 0),
    refresh: () => void read(),
  }
}

export function WorkflowLibrary({
  api,
  current,
  favorites,
  onChoose,
  onBack,
}: {
  api: WorkflowApi
  current: WorkflowSummary
  favorites: string[]
  onChoose: (id: string) => void
  onBack: () => void
}) {
  const list = useWorkflowList(api, true, 'active', false, 0)
  const others = list.items
    .filter((item) => item.workflow_id !== current.workflow_id)
    .sort(
      (a, b) =>
        Number(favorites.includes(b.workflow_id)) - Number(favorites.includes(a.workflow_id)),
    )
  return (
    <aside className="wf-library wf-collection" aria-label="我的流程">
      <div className="wf-pane-heading">
        <h2>我的流程</h2>
        <button className="wf-text-button" onClick={onBack}>
          全部流程
        </button>
      </div>
      {[current, ...others].map((item) => {
        const selected = item.workflow_id === current.workflow_id
        return (
          <button
            key={item.workflow_id}
            className="wf-library-item"
            aria-current={selected ? 'page' : undefined}
            onClick={() => {
              if (!selected) onChoose(item.workflow_id)
            }}
          >
            {favorites.includes(item.workflow_id) ? <Star /> : <Workflow />}
            <span>
              {item.name}
              <small>
                {item.archived
                  ? '已归档'
                  : item.latest_revision
                    ? 'v' + item.latest_revision.revision_number + ' 已发布'
                    : '尚未发布'}
              </small>
            </span>
          </button>
        )
      })}
      {list.error && (
        <button className="wf-button" onClick={list.refresh}>
          重新读取列表
        </button>
      )}
      {list.cursor !== null && (
        <button className="wf-button" onClick={list.more} disabled={list.loading}>
          加载更多流程
        </button>
      )}
    </aside>
  )
}
