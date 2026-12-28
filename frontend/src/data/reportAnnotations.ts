import { unified } from 'unified'
import remarkParse from 'remark-parse'
import remarkGfm from 'remark-gfm'

type Node = {
  type: string
  position?: { start: { offset?: number }; end: { offset?: number } }
  children?: Node[]
}
type Finding = { claimId: number; start?: number; end?: number }
const parser = unified().use(remarkParse).use(remarkGfm)
function prose(node: Node): Node[] {
  if (node.type === 'paragraph' || node.type === 'tableCell') return [node]
  return node.children?.flatMap(prose) ?? []
}

// Markers are display-only. Neither the manuscript nor its digest is modified.
export function annotatePendingReport(original: string, decorated: string, findings: Finding[]) {
  const claims = new Set<number>()
  if (
    !findings.some(
      (finding) => finding.claimId > 0 && finding.start !== undefined && finding.end !== undefined,
    )
  ) {
    return { markdown: decorated, claims }
  }
  const references = [
    ...decorated.matchAll(/\u00a0\[出处\]\(#reviewed-[\w-]+\)(?: \[出处\]\(#reviewed-[\w-]+\))*/g),
  ]
  if (
    decorated.replace(
      /\u00a0\[出处\]\(#reviewed-[\w-]+\)(?: \[出处\]\(#reviewed-[\w-]+\))*/g,
      '',
    ) !== original
  ) {
    return { markdown: decorated, claims }
  }
  const blocks = prose(parser.parse(original) as Node)
  const insertions = new Map<number, string>()
  for (const finding of findings) {
    if (
      claims.has(finding.claimId) ||
      !finding.claimId ||
      finding.start === undefined ||
      finding.end === undefined
    )
      continue
    const block = blocks.find(
      ({ position }) =>
        (position?.start.offset ?? Infinity) <= finding.start! &&
        finding.end! <= (position?.end.offset ?? -1),
    )
    if (!block) continue
    const child = block.children?.find(
      ({ position }) =>
        (position?.start.offset ?? Infinity) < finding.end! &&
        finding.end! <= (position?.end.offset ?? -1),
    )
    const end = child?.type === 'text' ? finding.end : child?.position?.end.offset
    if (end === undefined) continue
    let shift = 0
    for (const reference of references) {
      if (reference.index - shift > end) break
      shift += reference[0].length
    }
    const offset = end + shift
    const marker = `\u00a0[待核实](#verification-claim-${finding.claimId})`
    insertions.set(offset, (insertions.get(offset) ?? '') + marker)
    claims.add(finding.claimId)
  }
  let markdown = decorated
  for (const [offset, marker] of [...insertions].sort(([a], [b]) => b - a)) {
    markdown = markdown.slice(0, offset) + marker + markdown.slice(offset)
  }
  return { markdown, claims }
}
