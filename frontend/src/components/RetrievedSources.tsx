import { useId, useState } from 'react'
import { safeHttpUrl } from '../data/live'
import type { ResearchSource } from '../data/liveSchema'
import { Icon } from './Icon'

const PAGE_SIZE = 5

function SourceRow({ source }: { source: ResearchSource }) {
  const href = safeHttpUrl(source.url)
  const title = source.title.trim()
  if (!href) return <li>{title || '无可用链接'}</li>
  const url = new URL(href)
  const site = url.host.replace(/^www\./, '')
  const hasTitle = title && title !== source.url && title !== href
  const path = url.pathname.replace(/^\/+|\/+$/g, '')
  const label = hasTitle ? title : path || site
  return (
    <li>
      <a
        href={source.url}
        target="_blank"
        rel="noopener noreferrer"
        title={hasTitle ? `${title}\n${source.url}` : source.url}
      >
        <span>{label}</span>
        <Icon name="external" />
      </a>
      {label !== site && <span>{site}</span>}
    </li>
  )
}

export function RetrievedSources({ sources }: { sources: ResearchSource[] }) {
  const id = useId()
  const [open, setOpen] = useState(true)
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(0)
  const searchable = sources.length > PAGE_SIZE
  const term = searchable ? query.trim().toLowerCase() : ''
  const results = term
    ? sources.filter(
        ({ title, url }) => title.toLowerCase().includes(term) || url.toLowerCase().includes(term),
      )
    : sources
  const pages = Math.ceil(results.length / PAGE_SIZE)
  const current = Math.min(page, Math.max(0, pages - 1))
  const start = current * PAGE_SIZE
  const search = (value: string) => {
    setQuery(value)
    setPage(0)
  }
  return (
    <section className="cw-sources" aria-label="检索来源">
      <h3 aria-label={`检索来源 · ${sources.length}`}>
        <button
          type="button"
          aria-expanded={open}
          aria-controls={id}
          onClick={() => setOpen(!open)}
        >
          <Icon name="link" />
          检索来源
          <span className="cw-material-count">{sources.length}</span>
          <Icon name="chevron" />
        </button>
      </h3>
      <div hidden={!open} id={id}>
        <div className="cw-source-tools">
          <p className="cw-muted">本轮检索结果，引用编号以报告正文为准。</p>
          {searchable && (
            <label>
              <Icon name="search" />
              <input
                type="search"
                autoComplete="off"
                aria-label="搜索检索来源"
                placeholder="搜索标题或网址"
                value={query}
                onChange={(event) => search(event.target.value)}
              />
            </label>
          )}
        </div>
        {results.length > 0 ? (
          <ul>
            {results.slice(start, start + PAGE_SIZE).map((source, index) => (
              <SourceRow key={`${start + index}-${source.url}`} source={source} />
            ))}
          </ul>
        ) : (
          <div className="cw-source-empty" role="status">
            未找到匹配的来源
            <button type="button" onClick={() => search('')}>
              清空搜索
            </button>
          </div>
        )}
        {searchable && results.length > 0 && (
          <div className="cw-source-pages">
            <span role="status">
              {start + 1}–{Math.min(start + PAGE_SIZE, results.length)} / {results.length} 条
            </span>
            {pages > 1 && (
              <>
                <button
                  type="button"
                  aria-label="上一页来源"
                  title="上一页来源"
                  disabled={!current}
                  onClick={() => setPage(current - 1)}
                >
                  <Icon name="next" />
                </button>
                <button
                  type="button"
                  aria-label="下一页来源"
                  title="下一页来源"
                  disabled={current + 1 >= pages}
                  onClick={() => setPage(current + 1)}
                >
                  <Icon name="next" />
                </button>
              </>
            )}
          </div>
        )}
      </div>
    </section>
  )
}
