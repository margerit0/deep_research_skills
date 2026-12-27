import { useLayoutEffect, useRef, useState } from 'react'

export function RenameConversationDialog({
  initialTitle,
  onSave,
  onClose,
}: {
  initialTitle: string
  onSave: (title: string) => boolean
  onClose: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const [title, setTitle] = useState(initialTitle)
  const [error, setError] = useState<string | null>(null)
  useLayoutEffect(() => {
    const modal = dialog.current!
    modal.showModal()
    input.current?.focus()
    input.current?.select()
    return () => modal.close()
  }, [])

  return (
    <dialog
      ref={dialog}
      className="cw-rename-dialog"
      aria-labelledby="cw-rename-heading"
      onCancel={(event) => {
        event.preventDefault()
        event.stopPropagation()
        onClose()
      }}
      onClick={(event) => {
        if (event.target !== event.currentTarget) return
        const rect = event.currentTarget.getBoundingClientRect()
        if (
          event.clientX < rect.left ||
          event.clientX > rect.right ||
          event.clientY < rect.top ||
          event.clientY > rect.bottom
        )
          onClose()
      }}
    >
      <form
        onSubmit={(event) => {
          event.preventDefault()
          const nextTitle = title.trim()
          if (!nextTitle) return
          if (onSave(nextTitle)) onClose()
          else setError('标题未保存，本地存储不可用或空间不足，请恢复存储后重试。')
        }}
      >
        <h2 id="cw-rename-heading">重命名标题</h2>
        <label htmlFor="cw-rename-input">对话标题</label>
        <input
          ref={input}
          id="cw-rename-input"
          type="text"
          value={title}
          aria-describedby={error ? 'cw-rename-error' : undefined}
          onChange={(event) => {
            setTitle(event.target.value)
            setError(null)
          }}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && event.nativeEvent.isComposing) event.preventDefault()
          }}
        />
        {error && (
          <p id="cw-rename-error" className="cw-rename-error" role="alert">
            {error}
          </p>
        )}
        <div className="cw-rename-actions">
          <button type="button" onClick={onClose}>
            取消
          </button>
          <button type="submit" disabled={!title.trim()}>
            保存
          </button>
        </div>
      </form>
    </dialog>
  )
}
