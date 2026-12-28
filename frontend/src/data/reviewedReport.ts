import remarkGfm from 'remark-gfm'
import remarkParse from 'remark-parse'
import { unified } from 'unified'
import { safeHttpUrl } from './live'
import { reportDigest as digest } from './reportDigest'
import type { ReportReview, ResearchSource } from './liveSchema'

export type ReviewedReference = { kind: 'source'; url: string; title: string } | { kind: 'user' }
export type ReviewedReferences = ReadonlyMap<string, ReviewedReference>

type Claim = { text: string; end: number }
type MarkdownNode = {
  type: string
  position?: { start: { offset?: number }; end: { offset?: number } }
  children?: MarkdownNode[]
}

// Historical reports predate server-side Markdown locations.
function partitionClaims(report: string): Claim[] {
  const body = report.split(/\n#+\s*(?:来源|Sources|参考)/, 1)[0]
  const boundaries = [
    ...body.matchAll(/(?<=[。！？])|(?<=[.!?])(?=\s|(?:\*{1,3}|_{1,3})(?=\s|$|\[\d+\]))/g),
  ].map((match) => match.index)
  const sentences: Claim[] = []
  let start = 0
  for (const end of [...boundaries, body.length]) {
    let piece = body.slice(start, end)
    const previous = sentences.at(-1)
    const closing = previous && piece.match(/^(?:\*{1,3}|_{1,3})(?=\s|$|\[\d+\])/)?.[0]
    if (closing) {
      previous.text += closing
      previous.end = start + closing.length
      piece = piece.slice(closing.length)
    }
    const citations = previous && piece.match(/^\s*(?:\[\d+\]\s*)+/)?.[0]
    if (citations) {
      previous.text += citations.trimEnd()
      previous.end = start + (closing?.length ?? 0) + citations.trimEnd().length
      piece = piece.slice(citations.length)
    }
    if (piece.trim()) {
      sentences.push({ text: piece.trim(), end: end - (piece.length - piece.trimEnd().length) })
    }
    start = end
  }
  const size = Math.max(1, Math.ceil(sentences.length / 80))
  const claims: Claim[] = []
  for (let start = 0; start < sentences.length; start += size) {
    const group = sentences.slice(start, start + size)
    claims.push({ text: group.map(({ text }) => text).join('\n'), end: group.at(-1)!.end })
  }
  return claims
}

const markdownParser = unified().use(remarkParse).use(remarkGfm)

function locatedClaims(report: string, review: ReportReview): Claim[] | undefined {
  if (review.claim_parser_version === undefined) return partitionClaims(report)
  if (review.claim_parser_version !== 2 || !review.claim_locations) return
  // Python indexes Unicode code points. Markdown positions use UTF-16 offsets.
  const offsets = [0]
  for (const point of report) offsets.push(offsets[offsets.length - 1] + point.length)
  let cursor = 0
  const claims: Claim[] = []
  for (const { start, end } of review.claim_locations) {
    if (start < cursor || end <= start || end >= offsets.length) return
    claims.push({ text: report.slice(offsets[start], offsets[end]), end: offsets[end] })
    cursor = end
  }
  return claims
}

function proseBlocks(node: MarkdownNode): MarkdownNode[] {
  if (node.type === 'paragraph' || node.type === 'tableCell') return [node]
  return node.children?.flatMap(proseBlocks) ?? []
}

function insertionOffset(blocks: MarkdownNode[], end: number) {
  // Place references outside existing links, inline code and other markup.
  const block = blocks.find(
    ({ position }) =>
      (position?.start.offset ?? Infinity) < end && end <= (position?.end.offset ?? -1),
  )
  const ending = block?.children?.find(
    ({ position }) =>
      (position?.start.offset ?? Infinity) < end && end <= (position?.end.offset ?? -1),
  )
  return ending?.type === 'text' ? end : ending?.position?.end.offset
}

export async function decorateReviewedReport(
  report: string,
  review: ReportReview,
  sources: ResearchSource[],
) {
  if (!globalThis.crypto?.subtle || (await digest(report)) !== review.report_sha256) return
  const claims = locatedClaims(report, review)
  if (!claims) return
  const support = [...review.source_support].sort((a, b) => a.claim_id - b.claim_id)
  if (claims.length !== support.length || support.some(({ claim_id }, i) => claim_id !== i + 1))
    return
  const hashes = await Promise.all(claims.map(({ text }) => digest(text)))
  if (support.some(({ claim_sha256 }, i) =>
    (review.claim_parser_version === 2 ? review.claim_locations?.[i].sha256 : claim_sha256) !== hashes[i]
  )) return

  const allowed = new Map(
    sources.flatMap(({ url, title }) => {
      const safe = safeHttpUrl(url)
      return safe ? [[safe, title] as const] : []
    }),
  )
  const blocks = proseBlocks(markdownParser.parse(report))
  const references = new Map<string, ReviewedReference>()
  const prefix = `#reviewed-${crypto.randomUUID()}-`
  const marker = (reference: ReviewedReference) => {
    const href = prefix + references.size
    references.set(href, reference)
    return `[出处](${href})`
  }
  const insertions = new Map<number, string>()
  for (const [i, claim] of claims.entries()) {
    const offset = insertionOffset(blocks, claim.end)
    if (offset === undefined) continue
    const record = support[i]
    const urls = new Set(record.evidence.map(({ url }) => safeHttpUrl(url)))
    const markers: string[] = []
    for (const url of urls) {
      if (url && allowed.has(url)) {
        markers.push(
          marker({ kind: 'source', url, title: allowed.get(url) || new URL(url).hostname }),
        )
      }
    }
    if (record.task_replies?.length) markers.push(marker({ kind: 'user' }))
    if (markers.length)
      insertions.set(offset, (insertions.get(offset) ?? '') + '\u00a0' + markers.join(' '))
  }
  if (!insertions.size) return
  let markdown = report
  for (const [offset, text] of [...insertions].sort(([a], [b]) => b - a)) {
    markdown = markdown.slice(0, offset) + text + markdown.slice(offset)
  }
  return { markdown, references }
}
