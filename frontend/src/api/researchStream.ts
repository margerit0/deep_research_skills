import { z } from 'zod'
import { researchEventSchema, reportEventSchema, type LiveThread } from '../data/liveSchema'
import { scopingEventSchema } from '../data/scoping'
import { workflowNodeEventSchema } from '../data/workflowSchema'
import { activityEventSchema } from '../data/activityEvents'
import { ApiError } from './errors'

const customEvent = z.discriminatedUnion('type', [
  z.object({ type: z.literal('atlas.research_event'), event: researchEventSchema }),
  z.object({ type: z.literal('atlas.report_event'), event: reportEventSchema }),
  z.object({ type: z.literal('atlas.activity_event'), event: activityEventSchema }),
  z.object({ type: z.literal('atlas.scoping_event'), event: scopingEventSchema }),
  z.object({ type: z.literal('atlas.workflow_event'), event: workflowNodeEventSchema }),
])

export type ResearchFrame = { payload?: z.infer<typeof customEvent>; cursor?: string }

interface StreamOptions {
  signal: AbortSignal
  after: string
  onOpen: () => void
  onFrame: (frame: ResearchFrame) => void
}

// Joining is read-only. Disconnecting this observer never cancels the research.
export async function streamResearchEvents(
  thread: LiveThread,
  runId: string,
  options: StreamOptions,
) {
  const handshake = new AbortController()
  const timeout = window.setTimeout(() => handshake.abort(), 15000)
  let response: Response
  try {
    response = await fetch(
      `${thread.serverUrl}/threads/${thread.threadId}/runs/${runId}/stream?stream_mode=custom&cancel_on_disconnect=false`,
      {
        headers: { Accept: 'text/event-stream', 'Last-Event-ID': options.after },
        signal: AbortSignal.any([options.signal, handshake.signal]),
        cache: 'no-store',
      },
    )
  } finally {
    clearTimeout(timeout)
  }
  if (!response.ok || !response.body) throw new ApiError(response.status)
  options.onOpen()
  await readResearchEvents(response.body, options.onFrame)
}

export async function readResearchEvents(
  body: ReadableStream<Uint8Array>,
  onFrame: StreamOptions['onFrame'],
) {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = '',
    eventName = '',
    eventId = '',
    data: string[] = []
  try {
    while (true) {
      const chunk = await reader.read()
      if (chunk.done) return
      buffer += decoder.decode(chunk.value, { stream: true })
      if (buffer.length + data.join('\n').length > 256000)
        throw new Error('Research event frame too large')
      let newline: number
      while ((newline = buffer.indexOf('\n')) !== -1) {
        const line = buffer.slice(0, newline).replace(/\r$/, '')
        buffer = buffer.slice(newline + 1)
        if (line === '') {
          if (eventName === 'error') throw new Error('Research event stream ended with an error')
          if (eventName === 'end') return
          const cursor = eventId && !eventId.includes('\0') ? eventId : undefined
          let payload: ResearchFrame['payload']
          if (eventName === 'custom' && data.length) {
            try {
              payload = customEvent.safeParse(JSON.parse(data.join('\n'))).data
            } catch {
              // Malformed custom data can still have a valid transport cursor.
            }
          }
          if (payload || cursor) onFrame({ payload, cursor })
          eventName = ''
          eventId = ''
          data = []
        } else if (!line.startsWith(':')) {
          const colon = line.indexOf(':')
          const field = colon === -1 ? line : line.slice(0, colon)
          const value = colon === -1 ? '' : line.slice(colon + 1).replace(/^ /, '')
          if (field === 'event') eventName = value
          else if (field === 'id') eventId = value
          else if (field === 'data') data.push(value)
        }
      }
    }
  } finally {
    await reader.cancel().catch(() => undefined)
    reader.releaseLock()
  }
}
