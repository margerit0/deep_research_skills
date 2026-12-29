import { coverageStatusLabels, type ResearchCoverage as Coverage } from '../data/researchCoverage'
import './researchCoverage.css'

export function ResearchCoverage({
  coverage,
  issues,
}: {
  coverage?: Coverage
  issues: readonly string[]
}) {
  if (!coverage && !issues.length) return null
  const restricted = issues.length > 0 || coverage?.complete === false
  return (
    <section
      className="cw-research-coverage"
      data-testid="research-coverage"
      data-coverage-state={restricted ? 'limited' : 'confirmed'}
      aria-label="研究范围"
    >
      <header>
        <h4>研究范围</h4>
        <span className="cw-coverage-state" data-state={restricted ? 'limited' : 'confirmed'}>
          {restricted ? '研究范围受限' : '已确认'}
        </span>
        {coverage && (
          <span className="cw-coverage-count">已记录 {coverage.source_count} 个来源</span>
        )}
      </header>
      {coverage && (
        <ul className="cw-coverage-directions">
          {coverage.directions.map((direction) => (
            <li key={direction.id} data-direction-id={direction.id} data-status={direction.status}>
              <div className="cw-coverage-direction-head">
                <b>{direction.text}</b>
                <span className="cw-coverage-state" data-state={direction.status}>
                  {coverageStatusLabels[direction.status]}
                </span>
              </div>
              {direction.dimensions.length > 0 && (
                <p>必要维度：{direction.dimensions.join('、')}</p>
              )}
              {direction.status === 'pending' && <p>已有材料已保留，方向是否充分仍待判断。</p>}
              {direction.status === 'limited' &&
                !direction.gaps.length &&
                !direction.conflicts.length && <p>该方向尚未完成覆盖核对。</p>}
              {direction.gaps.length > 0 && (
                <div>
                  <b>待补齐事项</b>
                  <ul>
                    {direction.gaps.map((gap, index) => (
                      <li key={index}>{gap}</li>
                    ))}
                  </ul>
                </div>
              )}
              {direction.conflicts.length > 0 && (
                <div>
                  <b>未消解的冲突</b>
                  <ul>
                    {direction.conflicts.map((conflict, index) => (
                      <li key={index}>{conflict}</li>
                    ))}
                  </ul>
                </div>
              )}
              {direction.source_urls.length > 0 && (
                <details>
                  <summary>查看此方向的 {direction.source_urls.length} 个来源</summary>
                  <ul>
                    {direction.source_urls.map((url, index) => (
                      <li key={`${url}-${index}`}>
                        <a href={url} target="_blank" rel="noreferrer">
                          {url}
                        </a>
                      </li>
                    ))}
                  </ul>
                </details>
              )}
            </li>
          ))}
        </ul>
      )}
      {!!coverage?.required_pages_missing.length && (
        <div className="cw-coverage-notes">
          <b>尚未取得的必读页面</b>
          <ul>
            {coverage.required_pages_missing.map((url, index) => (
              <li key={`${url}-${index}`}>
                <a href={url} target="_blank" rel="noreferrer">
                  {url}
                </a>
              </li>
            ))}
          </ul>
        </div>
      )}
      {issues.length > 0 && (
        <div className="cw-coverage-notes" role="status">
          <ul>
            {issues.map((issue, index) => (
              <li key={index}>{issue}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}
