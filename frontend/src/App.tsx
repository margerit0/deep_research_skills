import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { useWorkspace } from './state/useWorkspace'
import { Sidebar } from './components/Sidebar'
import { Conversation } from './components/Conversation'
import { Graph } from './components/Graph'
import { Icon } from './components/Icon'
import { DemoPlayer } from './components/DemoPlayer'
import { ResearchInbox } from './components/ResearchInbox'
import './apple.css'
import './app.css'
import './demo.css'

const SkillEvolution = lazy(() => import('./components/evolution/SkillEvolution'))
const WorkflowWorkspace = lazy(() =>
  import('./components/workflow/WorkflowWorkspace').then((module) => ({
    default: module.WorkflowWorkspace,
  })),
)

export default function App() {
  const controller = useWorkspace()
  const {
    state,
    thread,
    dispatch,
    storageError,
    storageFailureReason,
    retryStorage,
    demo,
    isLive,
  } = controller
  const [mobileOpen, setMobileOpen] = useState(false)
  const [hash, setHash] = useState(() => window.location.hash)
  const workflowView = hash.startsWith('#workflows')
  const evolutionView = hash.split('/')[0] === '#skill-evolution'
  useEffect(() => {
    const change = () => setHash(window.location.hash)
    window.addEventListener('hashchange', change)
    return () => window.removeEventListener('hashchange', change)
  }, [])
  const root = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const element = root.current!
    const media = window.matchMedia(
      '(hover:hover) and (pointer:fine) and (prefers-reduced-motion:no-preference) and (prefers-reduced-transparency:no-preference)',
    )
    let frame = 0,
      lastSurface: HTMLElement | null = null
    const clear = () => {
      cancelAnimationFrame(frame)
      lastSurface?.style.removeProperty('--cw-light-x')
      lastSurface?.style.removeProperty('--cw-light-y')
      lastSurface = null
    }
    const move = (event: PointerEvent) => {
      if (!media.matches) {
        clear()
        return
      }
      const surface = (event.target as HTMLElement).closest<HTMLElement>(
        '.cw-sidebar, .cw-composer, .cw-inspector',
      )
      if (surface !== lastSurface) clear()
      if (!surface) return
      lastSurface = surface
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => {
        const box = surface.getBoundingClientRect()
        surface.style.setProperty('--cw-light-x', `${event.clientX - box.left}px`)
        surface.style.setProperty('--cw-light-y', `${event.clientY - box.top}px`)
      })
    }
    element.addEventListener('pointermove', move)
    element.addEventListener('pointerleave', clear)
    media.addEventListener('change', clear)
    return () => {
      clear()
      element.removeEventListener('pointermove', move)
      element.removeEventListener('pointerleave', clear)
      media.removeEventListener('change', clear)
    }
  }, [])
  const themeLabel = { system: '跟随系统', light: '浅色', dark: '深色' }
  return (
    <div
      ref={root}
      id="atlas-conversation-workspace"
      data-palette="apple"
      data-view={workflowView ? 'workflows' : evolutionView ? 'evolution' : 'research'}
      data-graph={state.graphOpen ? 'open' : 'closed'}
      data-demo={demo.active ? (demo.playing ? 'playing' : 'paused') : undefined}
      data-demo-target={demo.active ? demo.scene.target : undefined}
      aria-label="星图工作台 · Apple 银白"
    >
      {evolutionView ? (
        <Suspense
          fallback={
            <div className="cw-workflow-loading" role="status">
              正在加载 Skill 进化中心…
            </div>
          }
        >
          <SkillEvolution route={hash.split('/')[1] ?? ''} targetName={hash.split('/')[2]} />
        </Suspense>
      ) : workflowView ? (
        <Suspense
          fallback={
            <div className="cw-workflow-loading" role="status">
              正在加载流程编辑器…
            </div>
          }
        >
          <WorkflowWorkspace
            controller={controller}
            onExit={() => {
              window.location.hash = ''
            }}
          />
        </Suspense>
      ) : (
        <>
          <Sidebar
            controller={controller}
            onEvolution={
              controller.live.connection.config?.skill_evolution_version === 1
                ? () => {
                    demo.pause()
                    window.location.hash = 'skill-evolution'
                  }
                : undefined
            }
            onWorkflows={
              controller.live.connection.config?.workflow_editor_version === 1
                ? () => {
                    demo.pause()
                    window.location.hash = 'workflows'
                  }
                : undefined
            }
            mobileOpen={mobileOpen}
            onClose={() => setMobileOpen(false)}
          />
          <main className="cw-main">
            <header className="cw-header">
              <button
                type="button"
                className="cw-brand-icon cw-mobile-brand"
                aria-label="打开最近对话"
                aria-haspopup="dialog"
                onClick={() => {
                  demo.pause()
                  setMobileOpen(true)
                }}
              >
                <Icon name="asterisk" />
              </button>
              <div className="cw-header-title">
                <h1>{thread.title}</h1>
                <div className="cw-header-caption">
                  星图工作台
                  {demo.recording ? ' · 真实记录回放' : isLive ? ' · 真实研究' : ' · 演示数据'}
                </div>
              </div>
              <span className="cw-spacer" />
              {!demo.active && <ResearchInbox controller={controller} />}
              {!demo.active && !isLive && (
                <button
                  type="button"
                  className="cw-demo-start"
                  onClick={() => dispatch({ type: 'new', source: 'live' })}
                >
                  真实研究
                </button>
              )}
              {!demo.active && (
                <button
                  id="demo-start"
                  type="button"
                  className="cw-demo-start"
                  onClick={demo.start}
                  aria-label="全流程演示"
                  aria-busy={demo.loadingRecording}
                  disabled={demo.loadingRecording}
                >
                  <Icon name="play" />
                  {demo.loadingRecording ? '加载实录…' : '全流程演示'}
                </button>
              )}
              <button
                type="button"
                className="cw-icon-button cw-theme"
                aria-label={`外观：${themeLabel[state.theme]}`}
                title={`外观：${themeLabel[state.theme]} · 点击切换`}
                onClick={() =>
                  dispatch({
                    type: 'theme',
                    theme:
                      state.theme === 'system'
                        ? 'light'
                        : state.theme === 'light'
                          ? 'dark'
                          : 'system',
                  })
                }
              >
                <Icon name={state.theme} />
              </button>
              <button
                id="graph-toggle"
                type="button"
                className="cw-graph-toggle"
                aria-expanded={state.graphOpen}
                aria-controls="cw-graph-panel"
                onClick={() => dispatch({ type: 'graph', open: !state.graphOpen })}
              >
                <Icon name="panel" />
                流程图
              </button>
              <button
                type="button"
                className="cw-icon-button cw-new-mobile"
                aria-label="开始新研究"
                onClick={() => dispatch({ type: 'new' })}
              >
                <Icon name="edit" />
              </button>
            </header>
            {demo.active && <DemoPlayer controller={controller} />}
            {demo.recordingLoadError && !demo.active && (
              <p className="cw-storage-alert" role="alert">
                实录暂时无法加载，请刷新后重试。当前会话已保留。
              </p>
            )}
            {storageError && (
              <p className="cw-storage-alert" role="status">
                浏览器暂时无法保存本地会话：
                {storageFailureReason === 'quota'
                  ? '本地存储空间不足。'
                  : '本地存储不可用，请检查浏览器是否允许此站点保存数据。'}
                当前内容已保留在页面中，保存成功前不能发送新的研究请求。
                <button type="button" onClick={retryStorage}>
                  重新保存
                </button>
              </p>
            )}
            <div className="cw-workarea">
              <Conversation key={thread.id} controller={controller} />
              <div className="cw-graph-slot">
                {state.graphOpen && <Graph controller={controller} />}
              </div>
            </div>
          </main>
        </>
      )}
    </div>
  )
}
