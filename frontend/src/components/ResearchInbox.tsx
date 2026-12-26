import { useEffect, useRef, useState } from 'react'
import type { LiveResearch, SubmissionReceipt } from '../data/liveSchema'
import type { Thread } from '../data/schema'
import type { WorkspaceController } from '../state/useWorkspace'
import { safeHttpUrl } from '../data/live'
import { taskStatusCaption } from '../data/researchEvents'
import { Icon } from './Icon'
import { ReportText } from './LiveConversation'

type Entry = {
  thread: Thread
  research: LiveResearch
  task: NonNullable<SubmissionReceipt['tasks']>[number]
  href: string
}

function TaskDetail({ entry, controller }: { entry: Entry; controller: WorkspaceController }) {
  const { thread, research, task } = entry
  const { live, storageError } = controller
  const [answer, setAnswer] = useState('')
  const [sending, setSending] = useState(false)
  const canReply =
    research.id === thread.live?.researches.at(-1)?.id &&
    research.status === 'awaiting_input' &&
    research.execution?.status === 'completed'
  const sync = live.sync[thread.id]
  return (
    <article className="cw-inbox-detail">
      <p className="cw-muted">
        {research.prompt} · {taskStatusCaption(task)}
      </p>
      <h3>{task.topic}</h3>
      {task.question && <p>{task.question}</p>}
      {task.recovery && task.status === 'awaiting_input' && canReply && (
        <div>
          {['恢复此任务', '用已有材料继续'].map((action) => (
            <button
              type="button"
              className="cw-quiet"
              key={action}
              disabled={
                sending || storageError || !live.connection.config || sync?.state !== 'ready'
              }
              onClick={async () => {
                setSending(true)
                try {
                  await live.replyToTask(thread.id, research.id, task.id, action)
                } finally {
                  setSending(false)
                }
              }}
            >
              {action}
            </button>
          ))}
          {sync?.message && <p role="status">{sync.message}</p>}
        </div>
      )}
      {!task.recovery && task.status === 'awaiting_input' && canReply && (
        <form
          onSubmit={async (event) => {
            event.preventDefault()
            setSending(true)
            try {
              await live.replyToTask(thread.id, research.id, task.id, answer)
            } finally {
              setSending(false)
            }
          }}
        >
          <label>
            给此任务的补答
            <textarea value={answer} onChange={(event) => setAnswer(event.target.value)} required />
          </label>
          <button
            type="submit"
            className="cw-quiet"
            disabled={
              !answer.trim() ||
              sending ||
              storageError ||
              !live.connection.config ||
              sync?.state !== 'ready'
            }
          >
            提交补答
          </button>
          {sync?.message && <p role="status">{sync.message}</p>}
        </form>
      )}
      {task.note && <ReportText>{task.note}</ReportText>}
      {task.sources.length > 0 && (
        <section aria-label="任务来源">
          <h3>来源</h3>
          <ul>
            {task.sources.map((source) => (
              <li key={source.url}>
                {safeHttpUrl(source.url) ? (
                  <a href={source.url} target="_blank" rel="noreferrer">
                    {source.title}
                  </a>
                ) : (
                  source.title
                )}
                {task.source_evidence
                  .filter((evidence) => evidence.url === source.url)
                  .map((evidence, index) => (
                    <details key={index}>
                      <summary>查看原文</summary>
                      <blockquote>{evidence.text}</blockquote>
                    </details>
                  ))}
              </li>
            ))}
          </ul>
        </section>
      )}
    </article>
  )
}

export function ResearchInbox({ controller }: { controller: WorkspaceController }) {
  const { state, live } = controller
  const [location, setLocation] = useState(() => window.location.hash)
  const dialog = useRef<HTMLDialogElement>(null)
  const open = location === '#tasks' || location.startsWith('#tasks/')
  const entries = state.threads.flatMap((thread) =>
    (thread.live?.researches ?? []).flatMap((research) =>
      (research.execution?.tasks ?? []).map((task) => ({
        thread,
        research,
        task,
        href: `#tasks/${thread.id}/${research.id}/${task.id}`,
      })),
    ),
  )
  const pending = entries.filter(({ task }) => task.status === 'awaiting_input')
  const selected = entries.find((entry) => entry.href === location)
  useEffect(() => {
    const update = () => setLocation(window.location.hash)
    window.addEventListener('hashchange', update)
    return () => window.removeEventListener('hashchange', update)
  }, [])
  useEffect(() => {
    const element = dialog.current
    if (open && element && !element.open) element.showModal()
    if (!open && element?.open) element.close()
  }, [open])
  useEffect(() => {
    if (!open) return
    for (const thread of state.threads) {
      if (thread.live?.researches.length) void live.refresh(thread.id)
    }
  }, [open])
  const close = () => {
    window.location.hash = ''
  }
  return (
    <>
      <button
        type="button"
        className="cw-quiet cw-inbox-entry"
        onClick={() => {
          window.location.hash = 'tasks'
        }}
      >
        <Icon name="messages-square" />
        收件箱
        {pending.length > 0 && (
          <span className="cw-inbox-count" aria-label={`${pending.length} 项待答`}>
            {pending.length}
          </span>
        )}
      </button>
      <dialog
        ref={dialog}
        className="cw-inbox"
        aria-labelledby="cw-inbox-heading"
        onCancel={(event) => {
          event.preventDefault()
          close()
        }}
      >
        <header className="cw-row cw-between">
          <h2 id="cw-inbox-heading">{location === '#tasks' ? '任务收件箱' : '任务详情'}</h2>
          <button
            type="button"
            className="cw-icon-button"
            aria-label="关闭任务收件箱"
            onClick={close}
          >
            <Icon name="x" />
          </button>
        </header>
        {location !== '#tasks' ? (
          <>
            <a href="#tasks">返回收件箱</a>
            {selected ? (
              <TaskDetail key={selected.href} entry={selected} controller={controller} />
            ) : (
              <p role="status">当前没有此任务的回执。</p>
            )}
          </>
        ) : entries.length ? (
          <ul className="cw-inbox-list">
            {[...pending, ...entries.filter(({ task }) => task.status !== 'awaiting_input')].map(
              ({ research, task, href }) => (
                <li key={href}>
                  <a href={href}>
                    <span>{task.topic}</span>
                    <span className="cw-muted">
                      {research.prompt} · {taskStatusCaption(task)}
                    </span>
                  </a>
                </li>
              ),
            )}
          </ul>
        ) : (
          <p>暂无研究任务。</p>
        )}
      </dialog>
    </>
  )
}
