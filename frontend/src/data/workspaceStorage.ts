import LZString from 'lz-string'
import type { Thread, Workspace } from './schema'

export const WORKSPACE_STORAGE_KEY = 'atlas-workspace:v1'
const STORAGE_FORMAT = 'lz-utf16-v1'
const COMPRESSION_THRESHOLD = 128 * 1024
const THREAD_STORAGE_FORMAT = 'thread-chunks-v1'
const CHUNK_COMPRESSION_THRESHOLD = 8 * 1024

type EncodedText = { encoding: 'json' | 'lz-utf16'; data: string }
type StoredThread = Pick<Thread, 'id' | 'title' | 'titleEdited' | 'source' | 'selectedRunId'> & {
  draft: EncodedText
  body: EncodedText
}
type BodyCache = {
  runs: Thread['runs']
  live: Thread['live']
  json: string
  encoded?: EncodedText
}
type DraftCache = { text: string; encoded: EncodedText }
type RestoredChunk = { thread: Thread; body: EncodedText; json: string; draft: EncodedText }
type WorkspaceStorage = Pick<Storage, 'getItem' | 'setItem'>

export type StorageFailure = 'quota' | 'unavailable'

export function storageFailure(error: unknown): StorageFailure {
  return error instanceof DOMException && error.name === 'QuotaExceededError'
    ? 'quota'
    : 'unavailable'
}

function decodeText(value: EncodedText): string {
  if (typeof value?.data !== 'string') throw new Error('Invalid workspace chunk')
  if (value.encoding === 'json') return value.data
  if (value.encoding !== 'lz-utf16') throw new Error('Invalid workspace chunk encoding')
  const decoded = LZString.decompressFromUTF16(value.data)
  if (decoded === null) throw new Error('Invalid compressed workspace chunk')
  return decoded
}

function decodeWorkspace(raw: string | null): { workspace: unknown; chunks: RestoredChunk[] } {
  if (!raw) return { workspace: undefined, chunks: [] }
  const value = JSON.parse(raw)
  if (value?.storageFormat === THREAD_STORAGE_FORMAT) {
    if (!Array.isArray(value.workspace?.threads)) throw new Error('Invalid workspace threads')
    const chunks: RestoredChunk[] = value.workspace.threads.map((stored: StoredThread) => {
      const { body, draft, ...metadata } = stored
      const json = decodeText(body)
      const content = JSON.parse(json)
      const thread = {
        ...metadata,
        draft: decodeText(draft),
        runs: content.runs,
        ...(content.live !== undefined ? { live: content.live } : {}),
      }
      return { thread, body, json, draft }
    })
    return {
      workspace: { ...value.workspace, threads: chunks.map((chunk) => chunk.thread) },
      chunks,
    }
  }
  if (value?.storageFormat !== STORAGE_FORMAT) return { workspace: value, chunks: [] }
  if (typeof value.data !== 'string') throw new Error('Invalid workspace storage')
  const decoded = LZString.decompressFromUTF16(value.data)
  if (!decoded) throw new Error('Invalid compressed workspace')
  return { workspace: JSON.parse(decoded), chunks: [] }
}

export function readWorkspace(storage: Pick<Storage, 'getItem'> = localStorage): unknown {
  return decodeWorkspace(storage.getItem(WORKSPACE_STORAGE_KEY)).workspace
}

function compressWorkspace(json: string): string {
  const packed = JSON.stringify({
    storageFormat: STORAGE_FORMAT,
    data: LZString.compressToUTF16(json),
  })
  return packed.length < json.length ? packed : json
}

export function writeWorkspace(
  workspace: Workspace,
  storage: Pick<Storage, 'setItem'> = localStorage,
): void {
  const json = JSON.stringify(workspace)
  writeJson(json, storage, json.length > COMPRESSION_THRESHOLD)
}

function writeJson(json: string, storage: Pick<Storage, 'setItem'>, compress: boolean) {
  const encoded = compress ? compressWorkspace(json) : json
  try {
    // Replacing the same key is atomic; a failed write retains the previous data.
    storage.setItem(WORKSPACE_STORAGE_KEY, encoded)
  } catch (error) {
    if (storageFailure(error) !== 'quota' || encoded !== json) throw error
    const packed = compressWorkspace(json)
    if (packed === json) throw error
    storage.setItem(WORKSPACE_STORAGE_KEY, packed)
  }
}

function encodeText(text: string): EncodedText {
  if (text.length >= CHUNK_COMPRESSION_THRESHOLD) {
    const data = LZString.compressToUTF16(text)
    if (data.length < text.length) return { encoding: 'lz-utf16', data }
  }
  return { encoding: 'json', data: text }
}

// One instance belongs to one immutable workspace state. Independent callers of
// writeWorkspace keep the legacy, uncached writer for imports and old-format exports.
export function createWorkspacePersistence(storage: WorkspaceStorage = localStorage) {
  const bodies = new Map<string, BodyCache>()
  const drafts = new Map<string, DraftCache>()
  let restored: RestoredChunk[] = []
  return {
    read(): unknown {
      const result = decodeWorkspace(storage.getItem(WORKSPACE_STORAGE_KEY))
      restored = result.chunks
      return result.workspace
    },
    adopt(workspace: Workspace): void {
      const chunks = new Map(restored.map((chunk) => [chunk.thread.id, chunk]))
      for (const thread of workspace.threads) {
        const chunk = chunks.get(thread.id)
        if (!chunk) continue
        const json = JSON.stringify({ runs: thread.runs, live: thread.live })
        // Validation can repair or discard fields; only reuse an exact validated body.
        if (json === chunk.json)
          bodies.set(thread.id, { runs: thread.runs, live: thread.live, json, encoded: chunk.body })
        if (thread.draft === chunk.thread.draft)
          drafts.set(thread.id, { text: thread.draft, encoded: chunk.draft })
      }
      restored = []
    },
    write(workspace: Workspace): void {
      let rawLength = 0
      const entries = workspace.threads.map((thread) => {
        let body = bodies.get(thread.id)
        if (!body || body.runs !== thread.runs || body.live !== thread.live) {
          body = {
            runs: thread.runs,
            live: thread.live,
            json: JSON.stringify({ runs: thread.runs, live: thread.live }),
          }
          bodies.set(thread.id, body)
        }
        rawLength += body.json.length + thread.draft.length + thread.title.length
        return { thread, body }
      })
      if (rawLength <= COMPRESSION_THRESHOLD) {
        // The envelope can cross the threshold before the bodies do.
        // Keep the small-record path plain unless the browser refuses it.
        writeJson(JSON.stringify(workspace), storage, false)
      } else {
        const threads: StoredThread[] = entries.map(({ thread, body }) => {
          // The live body changes on every frame. Keep its JSON until the
          // run stops or storage pressure actually requires compression.
          body.encoded ??=
            thread.live?.researches.at(-1)?.status === 'running'
              ? { encoding: 'json', data: body.json }
              : encodeText(body.json)
          let draft = drafts.get(thread.id)
          if (!draft || draft.text !== thread.draft) {
            draft = { text: thread.draft, encoded: encodeText(thread.draft) }
            drafts.set(thread.id, draft)
          }
          return {
            id: thread.id,
            title: thread.title,
            titleEdited: thread.titleEdited,
            source: thread.source,
            selectedRunId: thread.selectedRunId,
            draft: draft.encoded,
            body: body.encoded,
          }
        })
        const tryWrite = () => {
          const encoded = JSON.stringify({
            storageFormat: THREAD_STORAGE_FORMAT,
            workspace: { ...workspace, threads },
          })
          try {
            storage.setItem(WORKSPACE_STORAGE_KEY, encoded)
            return true
          } catch (error) {
            if (storageFailure(error) !== 'quota') throw error
            return false
          }
        }
        if (!tryWrite()) {
          let reduced = false
          for (const [index, stored] of threads.entries()) {
            if (stored.body.encoding !== 'json') continue
            const { thread, body } = entries[index]
            if (thread.live?.researches.at(-1)?.status !== 'running') continue
            const packed = encodeText(body.json)
            if (packed.encoding === 'json') continue
            body.encoded = stored.body = packed
            reduced = true
          }
          // Whole-history compression can fit even when compressed chunks cannot.
          if (!reduced || !tryWrite()) writeWorkspace(workspace, storage)
        }
      }
      const remaining = new Set(workspace.threads.map((thread) => thread.id))
      for (const id of bodies.keys()) if (!remaining.has(id)) bodies.delete(id)
      for (const id of drafts.keys()) if (!remaining.has(id)) drafts.delete(id)
    },
  }
}
export type WorkspacePersistence = ReturnType<typeof createWorkspacePersistence>
