import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ArrowLeft,
  BookOpen,
  Check,
  Clock3,
  FlaskConical,
  GitBranch,
  History,
  Plus,
  RefreshCw,
  Scale,
  UserRound,
} from 'lucide-react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { evolution, errorText } from '../../api/skillEvolution'
import type { Library, Skill } from '../../api/skillEvolution'
import { NewExperiment } from './NewExperiment'
import { ExperimentView } from './ExperimentView'
import { navigate, short, skillTitle, stageLabels, stateLabels } from './labels'
import './evolution.css'

const symbols: Record<string, typeof Scale> = {
  'academic-research': BookOpen,
  'news-timeline': Clock3,
  'people-research': UserRound,
}

function Method({ skill }: { skill: Skill }) {
  const [revision, setRevision] = useState(skill.active)
  const [history, setHistory] = useState(false)
  const selected = skill.versions.find((v) => v.revision === revision) ?? skill.versions[0]
  const ready = skill.disk === skill.active
  return (
    <>
      <header className="ev-heading">
        <div>
          <p className="ev-mono">{skill.name}</p>
          <h1>{skillTitle(skill.name)}</h1>
        </div>
        {skill.evolvable ? (
          <button
            className="ev-btn primary"
            disabled={!ready}
            onClick={() => navigate('new/' + skill.name)}
          >
            <Plus />
            新建实验
          </button>
        ) : (
          <span className="ev-tag">仅供查阅</span>
        )}
      </header>
      <p className="ev-sub">{skill.description}</p>
      {!ready && (
        <div className="ev-note warn" role="status">
          {skill.disk
            ? '生产文件已更新至 ' + short(skill.disk) + '，重启后端后新研究才会使用该版本。'
            : '生产文件不可读取，请先核对文件。'}
        </div>
      )}
      <div className="ev-tabs">
        <button aria-pressed={!history} onClick={() => setHistory(false)}>
          <BookOpen />
          方法正文
        </button>
        <button aria-pressed={history} onClick={() => setHistory(true)}>
          <History />
          版本历史 · {skill.versions.length}
        </button>
      </div>
      {history ? (
        <section className="ev-card">
          <h2>已保存的修订</h2>
          <p className="ev-sub">实验候选也会归档。打开修订可查看正文，不会切换线上版本。</p>
          {skill.versions.map((v) => (
            <button
              className="ev-line"
              key={v.revision}
              onClick={() => {
                setRevision(v.revision)
                setHistory(false)
              }}
            >
              <span className="ev-mono">{v.revision}</span>
              <span className="ev-tag">
                {v.revision === skill.active
                  ? '当前生效'
                  : v.revision === skill.disk
                    ? '待重启'
                    : '已归档'}
              </span>
            </button>
          ))}
        </section>
      ) : (
        <section className="ev-card">
          <div className="ev-row">
            {selected.revision === skill.active ? (
              <span className="ev-tag good">
                <Check />
                当前生效
              </span>
            ) : (
              <button className="ev-btn" onClick={() => setRevision(skill.active)}>
                返回生效版本
              </button>
            )}
            <code title={selected.revision}>{short(selected.revision)}</code>
          </div>
          <article className="ev-markdown">
            <Markdown
              remarkPlugins={[remarkGfm]}
              skipHtml
              disallowedElements={['img']}
              components={{ a: ({ children }) => <span>{children}</span> }}
            >
              {selected.body}
            </Markdown>
          </article>
        </section>
      )}
    </>
  )
}

function methodOrder(skill: Skill) {
  if (!skill.evolvable) return 2
  return skill.name === 'product-comparison' ? 0 : 1
}

export default function SkillEvolution({
  route,
  targetName,
}: {
  route: string
  targetName?: string
}) {
  const [data, setData] = useState<Library>()
  const [error, setError] = useState('')
  const [refresh, setRefresh] = useState(0)
  const reload = useCallback(() => setRefresh((n) => n + 1), [])
  const main = useRef<HTMLElement>(null)
  useEffect(() => {
    let current = true
    evolution
      .library()
      .then((result) => {
        if (current) {
          setData(result)
          setError('')
        }
      })
      .catch((e) => {
        if (current) setError(errorText(e))
      })
    return () => {
      current = false
    }
  }, [refresh, route])
  useEffect(() => {
    main.current?.scrollTo(0, 0)
  }, [route])
  const list = [...(data?.skills ?? [])].sort((a, b) => methodOrder(a) - methodOrder(b))
  const targets = list.filter((s) => s.evolvable)
  const target = targetName ? targets.find((s) => s.name === targetName) : targets[0]
  const skill = route ? list.find((s) => s.name === route) : list[0]
  const newRoute = skill?.evolvable ? 'new/' + skill.name : 'new'
  const isExperiment = /^[a-f0-9-]{36}$/.test(route)
  const chosen = skill?.name ?? route
  return (
    <div className="ev-shell">
      <header className="ev-top">
        <button
          className="ev-btn"
          onClick={() => {
            window.location.hash = ''
          }}
        >
          <ArrowLeft />
          返回研究
        </button>
        <span className="ev-brand">
          <GitBranch />
          Skill 进化中心
        </span>
        <button className="ev-btn" aria-label="刷新列表" title="刷新列表" onClick={reload}>
          <RefreshCw />
        </button>
      </header>
      {error && (
        <div role="alert" className="ev-note warn">
          {error}{' '}
          <button className="ev-btn" onClick={reload}>
            重新加载
          </button>
        </div>
      )}
      {!data && !error && <p role="status">正在读取方法与实验…</p>}
      {data && (
        <>
          <div className="ev-mobile">
            <select
              aria-label="切换方法或实验"
              value={chosen}
              onChange={(e) => navigate(e.target.value === 'new' ? newRoute : e.target.value)}
            >
              <optgroup label="Skill 方法库">
                {list.map((s) => (
                  <option key={s.name} value={s.name}>
                    {skillTitle(s.name)}
                  </option>
                ))}
              </optgroup>
              <optgroup label="进化实验">
                {targets.length > 0 && <option value="new">新建实验</option>}
                {data.experiments.map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.name} · {skillTitle(x.skill)}
                  </option>
                ))}
              </optgroup>
            </select>
          </div>
          <div className="ev-layout">
            <nav className="ev-nav" aria-label="Skill 和进化实验">
              <h2>Skill 方法库</h2>
              {list.map((s) => {
                const Symbol = symbols[s.name] ?? Scale
                return (
                  <button
                    key={s.name}
                    aria-current={chosen === s.name ? 'page' : undefined}
                    onClick={() => navigate(s.name)}
                  >
                    <Symbol />
                    <span>
                      {skillTitle(s.name)}
                      {s.evolvable && <small>可创建实验</small>}
                    </span>
                  </button>
                )
              })}
              <div className="ev-row spread">
                <h2>进化实验 · {data.experiments.length}</h2>
                {targets.length > 0 && (
                  <button
                    className="ev-btn"
                    aria-label="添加进化实验"
                    title="新建进化实验"
                    onClick={() => navigate(newRoute)}
                  >
                    <Plus />
                  </button>
                )}
              </div>
              {!data.experiments.length && (
                <p className="ev-sub">尚无实验。选择一个 Skill，创建第一次实验。</p>
              )}
              {data.experiments.map((x) => (
                <button
                  key={x.id}
                  aria-current={route === x.id ? 'page' : undefined}
                  onClick={() => navigate(x.id)}
                >
                  <FlaskConical />
                  <span>
                    {x.name}
                    <small>
                      {skillTitle(x.skill)} ·{' '}
                      {x.state === 'ready' ? stageLabels[x.stage] : stateLabels[x.state]} ·{' '}
                      {new Date(x.created).toLocaleDateString('zh-CN')}
                    </small>
                  </span>
                </button>
              ))}
              {data.unreadable > 0 && (
                <p className="ev-sub">有 {data.unreadable} 条归档无法读取。</p>
              )}
            </nav>
            <main className="ev-scroll" ref={main}>
              <div className="ev-content">
                {skill ? (
                  <Method key={skill.name + skill.active} skill={skill} />
                ) : route === 'new' && target ? (
                  <NewExperiment skill={target} targets={targets} />
                ) : isExperiment ? (
                  <ExperimentView key={route} id={route} reload={reload} />
                ) : (
                  <p>
                    没有可用的方法或实验。
                    <button className="ev-btn" onClick={() => navigate('')}>
                      返回方法库
                    </button>
                  </p>
                )}
              </div>
            </main>
          </div>
        </>
      )}
    </div>
  )
}
