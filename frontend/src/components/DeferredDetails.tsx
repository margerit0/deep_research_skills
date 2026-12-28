import { useState } from 'react'
import type { ComponentPropsWithoutRef, ReactNode } from 'react'

export function DeferredDetails({
  summary,
  children,
  defaultOpen = false,
  ...props
}: Omit<ComponentPropsWithoutRef<'details'>, 'open' | 'onToggle' | 'children'> & {
  summary: ReactNode
  children: () => ReactNode
  defaultOpen?: boolean
}) {
  const [open, setOpen] = useState(defaultOpen)
  return (
    <details {...props} open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>{summary}</summary>
      {open && children()}
    </details>
  )
}
