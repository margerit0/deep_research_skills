import Markdown from 'react-markdown'
import { memo } from 'react'
import remarkGfm from 'remark-gfm'
import { safeHttpUrl } from '../data/live'
import type { ReviewedReferences } from '../data/reviewedReport'

type MdNode = { type: string; value?: string; url?: string; children?: MdNode[] }

const CITE_HREF = /^#cite-(\d+)$/
const VERIFICATION_HREF = /^#verification-claim-(\d+)$/

// Turns bare "[3]" markers in prose into links the card resolves against its source list.
function remarkCitations() {
  const visit = (node: MdNode) => {
    if (!node.children || node.type === 'link' || node.type === 'linkReference') return
    node.children = node.children.flatMap((child) => {
      if (child.type !== 'text' || !child.value?.includes('[')) {
        visit(child)
        return [child]
      }
      const parts: MdNode[] = []
      let last = 0
      for (const match of child.value.matchAll(/\[(\d{1,3})\]/g)) {
        if (match.index > last)
          parts.push({ type: 'text', value: child.value.slice(last, match.index) })
        parts.push({
          type: 'link',
          url: `#cite-${match[1]}`,
          children: [{ type: 'text', value: match[1] }],
        })
        last = match.index + match[0].length
      }
      if (!parts.length) return [child]
      if (last < child.value.length) parts.push({ type: 'text', value: child.value.slice(last) })
      return parts
    })
  }
  return (tree: MdNode) => visit(tree)
}

function ReportText({
  children,
  citations,
  references,
  pendingClaims,
  selectedClaim,
}: {
  children: string
  citations?: ReadonlySet<string>
  references?: ReviewedReferences
  pendingClaims?: ReadonlySet<number>
  selectedClaim?: number
}) {
  return (
    <div className="cw-report-markdown">
      <Markdown
        remarkPlugins={citations ? [remarkGfm, remarkCitations] : [remarkGfm]}
        skipHtml
        urlTransform={(url) =>
          references?.has(url) ||
          (citations && CITE_HREF.test(url)) ||
          pendingClaims?.has(Number(url.match(VERIFICATION_HREF)?.[1]))
            ? url
            : (safeHttpUrl(url) ?? '')
        }
        components={{
          a: ({ href, children: label }) => {
            const pending = href?.match(VERIFICATION_HREF)
            const claimId = Number(pending?.[1])
            if (pending && pendingClaims?.has(claimId))
              return (
                <button
                  type="button"
                  className="cw-verification-marker"
                  data-verification-claim={claimId}
                  data-highlight={selectedClaim === claimId}
                  aria-label={`第 ${claimId} 项待核实，查看意见`}
                  aria-pressed={selectedClaim === claimId}
                >
                  待核实
                </button>
              )
            const reference = href ? references?.get(href) : undefined
            if (reference?.kind === 'user')
              return (
                <span className="cw-reviewed-reference" data-reviewed="user">
                  来自用户补答
                </span>
              )
            if (reference?.kind === 'source')
              return (
                <a
                  className="cw-reviewed-reference"
                  data-reviewed="source"
                  href={reference.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  title={reference.title}
                  aria-label={`核对来源 · ${reference.title}`}
                >
                  {new URL(reference.url).hostname.replace(/^www\./, '')}
                </a>
              )
            const cite = href?.match(CITE_HREF)
            if (cite && !citations?.has(cite[1]))
              return <span className="cw-report-marker">[{cite[1]}]</span>
            if (cite)
              return (
                <a
                  className="cw-cite"
                  href={href}
                  data-cite={cite[1]}
                  aria-label={`来源 ${cite[1]}`}
                >
                  {label}
                </a>
              )
            return href && safeHttpUrl(href) ? (
              <a href={href} target="_blank" rel="noopener noreferrer">
                {label}
              </a>
            ) : (
              <span>{label}</span>
            )
          },
          img: ({ alt }) => <span>{alt}</span>,
          table: ({ children: rows }) => (
            <div className="cw-table-scroll">
              <table>{rows}</table>
            </div>
          ),
        }}
      >
        {children}
      </Markdown>
    </div>
  )
}

export default memo(ReportText)
