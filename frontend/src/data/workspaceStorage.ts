import LZString from 'lz-string'
import type { Workspace } from './schema'

export const WORKSPACE_STORAGE_KEY = 'atlas-workspace:v1'
const STORAGE_FORMAT = 'lz-utf16-v1'
const COMPRESSION_THRESHOLD = 128 * 1024

export type StorageFailure = 'quota' | 'unavailable'

export function storageFailure(error: unknown): StorageFailure {
  return error instanceof DOMException && error.name === 'QuotaExceededError'
    ? 'quota'
    : 'unavailable'
}

export function readWorkspace(storage: Pick<Storage, 'getItem'> = localStorage): unknown {
  const raw = storage.getItem(WORKSPACE_STORAGE_KEY)
  if (!raw) return undefined
  const value = JSON.parse(raw)
  if (value?.storageFormat !== STORAGE_FORMAT) return value
  if (typeof value.data !== 'string') throw new Error('Invalid workspace storage')
  const decoded = LZString.decompressFromUTF16(value.data)
  if (!decoded) throw new Error('Invalid compressed workspace')
  return JSON.parse(decoded)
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
  const encoded = json.length > COMPRESSION_THRESHOLD ? compressWorkspace(json) : json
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
