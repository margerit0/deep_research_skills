import { useState } from 'react'
import type { ReactNode } from 'react'

export function DeferredDetails({
  summary,
  children,
  className,
  defaultOpen = false,
}: {
  summary: string
  children: () => ReactNode
  className?: string
  defaultOpen?: boolean
}) {
  const [open, setOpen] = useState(defaultOpen)
  return (
    <details
      className={className}
      open={open}
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>{summary}</summary>
      {open && children()}
    </details>
  )
}
