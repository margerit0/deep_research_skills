import { memo, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { WorkspaceController } from '../state/useWorkspace'
import { Icon } from './Icon'
import { RenameConversationDialog } from './RenameConversationDialog'

type SidebarProps = {
  controller: WorkspaceController
  mobileOpen: boolean
  onClose: () => void
  onWorkflows?: () => void
  onEvolution?: () => void
}

export function Sidebar(props: SidebarProps) {
  // The menu needs current actions, but only titles and selection affect its rows.
  const latest = useRef(props)
  useLayoutEffect(() => {
    latest.current = props
  })
  const dispatch = useCallback<WorkspaceController['dispatch']>(
    (action) => latest.current.controller.dispatch(action),
    [],
  )
  const onClose = useCallback(() => latest.current.onClose(), [])
  const onWorkflows = useCallback(() => latest.current.onWorkflows?.(), [])
  const onEvolution = useCallback(() => latest.current.onEvolution?.(), [])
  const { state, demo } = props.controller
  return (
    <MemoSidebarView
      threads={state.threads}
      activeThreadId={state.activeThreadId}
      demo={demo.active}
      dispatch={dispatch}
      mobileOpen={props.mobileOpen}
      onClose={onClose}
      onWorkflows={props.onWorkflows && onWorkflows}
      onEvolution={props.onEvolution && onEvolution}
    />
  )
}

type ViewProps = Omit<SidebarProps, 'controller'> & {
  threads: { id: string; title: string }[]
  activeThreadId: string
  demo: boolean
  dispatch: WorkspaceController['dispatch']
}

function SidebarView({
  threads,
  activeThreadId,
  demo,
  dispatch,
  mobileOpen,
  onClose,
  onWorkflows,
  onEvolution,
}: ViewProps) {
  const dialog = useRef<HTMLDialogElement>(null)
  const menuElement = useRef<HTMLDivElement>(null)
  const [renaming, setRenaming] = useState<{
    id: string
    title: string
    trigger: HTMLButtonElement
  } | null>(null)
  const [menu, setMenu] = useState<{
    id: string
    x: number
    y: number
    mobile: boolean
    trigger: HTMLButtonElement
  } | null>(null)
  const closeMenu = (restoreFocus = false) => {
    if (restoreFocus) menu?.trigger.focus({ preventScroll: true })
    setMenu(null)
  }
  useLayoutEffect(() => {
    if (!menu || !menuElement.current) return
    const popup = menuElement.current
    popup.showPopover()
    const rect = popup.getBoundingClientRect()
    popup.style.left = `${Math.max(8, Math.min(menu.x, window.innerWidth - rect.width - 8))}px`
    popup.style.top = `${Math.max(8, Math.min(menu.y, window.innerHeight - rect.height - 8))}px`
    popup.querySelector<HTMLButtonElement>('[role="menuitem"]')?.focus({ preventScroll: true })
  }, [menu])
  useEffect(() => {
    setMenu(null)
    setRenaming(null)
  }, [activeThreadId, mobileOpen])
  useEffect(() => {
    if (!menu) return
    const outside = (event: PointerEvent) => {
      if (!menuElement.current?.contains(event.target as Node)) setMenu(null)
    }
    const close = () => setMenu(null)
    document.addEventListener('pointerdown', outside, true)
    document.addEventListener('scroll', close, true)
    window.addEventListener('resize', close)
    window.addEventListener('blur', close)
    return () => {
      document.removeEventListener('pointerdown', outside, true)
      document.removeEventListener('scroll', close, true)
      window.removeEventListener('resize', close)
      window.removeEventListener('blur', close)
    }
  }, [menu])
  useEffect(() => {
    if (mobileOpen) dialog.current?.showModal()
    else dialog.current?.close()
  }, [mobileOpen])
  const content = (mobile = false) => (
    <>
      <div className="cw-brand">
        <span className="cw-brand-icon">
          <Icon name="asterisk" />
        </span>
        <span className="cw-brand-name">Deep Research</span>
        {mobile && (
          <button
            type="button"
            className="cw-icon-button cw-drawer-close"
            aria-label="关闭最近对话"
            onClick={onClose}
          >
            <Icon name="x" />
          </button>
        )}
      </div>
      <button
        type="button"
        className="cw-new-chat"
        onClick={() => {
          dispatch({ type: 'new' })
          onClose()
        }}
      >
        <Icon name="edit" />
        新研究
      </button>
      {onWorkflows && (
        <button
          type="button"
          className="cw-workflows-entry"
          onClick={() => {
            onWorkflows()
            onClose()
          }}
        >
          <Icon name="workflow" />
          流程管理
        </button>
      )}
      {onEvolution && (
        <button
          type="button"
          className="cw-workflows-entry"
          onClick={() => {
            onEvolution()
            onClose()
          }}
        >
          <Icon name="branch" />
          Skill 进化中心
        </button>
      )}
      <div className="cw-sidebar-label">最近对话</div>
      <div className="cw-thread-list">
        {threads.map((thread) => (
          <button
            type="button"
            key={thread.id}
            className="cw-thread"
            aria-current={thread.id === activeThreadId ? 'page' : undefined}
            title={thread.title}
            aria-haspopup={demo && thread.id === 'tour' ? undefined : 'menu'}
            aria-expanded={menu?.id === thread.id && menu.mobile === mobile}
            onContextMenu={(event) => {
              if (demo && thread.id === 'tour') return
              event.preventDefault()
              const trigger = event.currentTarget
              const rect = trigger.getBoundingClientRect()
              setMenu({
                id: thread.id,
                x: event.clientX || rect.left,
                y: event.clientY || rect.bottom,
                mobile,
                trigger,
              })
            }}
            onKeyDown={(event) => {
              if (demo && thread.id === 'tour') return
              if (event.key === 'ContextMenu' || (event.shiftKey && event.key === 'F10')) {
                event.preventDefault()
                const trigger = event.currentTarget
                const rect = trigger.getBoundingClientRect()
                setMenu({ id: thread.id, x: rect.left, y: rect.bottom, mobile, trigger })
              }
            }}
            onClick={() => {
              closeMenu()
              dispatch({ type: 'switch', id: thread.id })
              onClose()
            }}
          >
            <span className="cw-thread-dot" />
            <span>{thread.title}</span>
          </button>
        ))}
      </div>
      <div className="cw-spacer" />
      <div className="cw-person">
        <span className="cw-avatar">ML</span>
        <span>个人研究空间</span>
      </div>
    </>
  )
  const contextMenu = (mobile = false) =>
    menu &&
    menu.mobile === mobile && (
      <div
        ref={menuElement}
        popover="manual"
        className="cw-thread-menu"
        role="menu"
        aria-label="对话操作"
        style={{ left: menu.x, top: menu.y }}
        onKeyDown={(event) => {
          if (event.key === 'Escape' || event.key === 'Tab') {
            event.preventDefault()
            event.stopPropagation()
            closeMenu(true)
          } else if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
            event.preventDefault()
            const items = Array.from(
              event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="menuitem"]'),
            )
            const index = items.indexOf(document.activeElement as HTMLButtonElement)
            const next =
              event.key === 'Home'
                ? 0
                : event.key === 'End'
                  ? items.length - 1
                  : (index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length
            items[next]?.focus()
          }
        }}
      >
        <button
          type="button"
          role="menuitem"
          className="cw-thread-menu-item"
          onClick={() => {
            const target = threads.find((thread) => thread.id === menu.id)
            if (target) setRenaming({ id: target.id, title: target.title, trigger: menu.trigger })
            closeMenu()
          }}
        >
          <Icon name="edit" />
          重命名标题
        </button>
        <button
          type="button"
          role="menuitem"
          className="cw-thread-menu-item cw-thread-delete"
          onClick={() => {
            const nav = menu.trigger.closest('nav')
            dispatch({ type: 'delete-thread', id: menu.id })
            closeMenu()
            requestAnimationFrame(() => {
              nav
                ?.querySelector<HTMLButtonElement>('.cw-thread[aria-current="page"]')
                ?.focus({ preventScroll: true })
            })
          }}
        >
          <Icon name="trash" />
          删除
        </button>
      </div>
    )
  return (
    <>
      <nav className="cw-sidebar" aria-label="研究对话导航">
        {content()}
      </nav>
      {contextMenu()}
      <dialog
        ref={dialog}
        className="cw-drawer"
        aria-label="最近对话"
        onCancel={onClose}
        onClick={(e) => {
          if (e.target === dialog.current) onClose()
        }}
      >
        <nav className="cw-sidebar" aria-label="移动端研究对话导航">
          {content(true)}
        </nav>
        {contextMenu(true)}
      </dialog>
      {renaming && (
        <RenameConversationDialog
          key={renaming.id}
          initialTitle={renaming.title}
          onSave={(title) => dispatch({ type: 'rename-thread', id: renaming.id, title }) === true}
          onClose={() => {
            const trigger = renaming.trigger
            setRenaming(null)
            requestAnimationFrame(() => trigger.focus({ preventScroll: true }))
          }}
        />
      )}
    </>
  )
}

const MemoSidebarView = memo(
  SidebarView,
  (a, b) =>
    a.activeThreadId === b.activeThreadId &&
    a.dispatch === b.dispatch &&
    a.onClose === b.onClose &&
    a.demo === b.demo &&
    a.mobileOpen === b.mobileOpen &&
    a.onWorkflows === b.onWorkflows &&
    a.onEvolution === b.onEvolution &&
    a.threads.length === b.threads.length &&
    a.threads.every(
      (thread, i) => thread.id === b.threads[i].id && thread.title === b.threads[i].title,
    ),
)
