import { useRef } from 'react'
import type { InspectorTab, NodeDetail, Run } from '../data/schema'
import { modelName, statusText } from '../data/mock'
import type { WorkspaceController } from '../state/useWorkspace'
import { Icon } from './Icon'
import { ExecutionHistory } from './ExecutionHistory'
import { NodeTimingDetails } from './NodeTimingDetails'
import type { ReportDelivery } from '../state/useReportDelivery'
import { presentReportNode } from '../data/reportPresentation'
import { ResearchCoverage } from './ResearchCoverage'

const tabs: { id: InspectorTab; label: string }[] = [
  { id: 'overview', label: '概览' },
  { id: 'io', label: '输入 / 输出' },
  { id: 'events', label: '执行记录' },
]
export function Inspector({
  controller,
  node,
  run,
  delivery,
  onClose,
}: {
  controller: WorkspaceController
  node: NodeDetail
  run?: Run
  delivery?: ReportDelivery
  onClose: () => void
}) {
  const { state, dispatch, isLive, liveRun } = controller
  const presentation = presentReportNode(node, delivery?.presentation)
  const actualMode = isLive || Boolean(controller.demo.recording)
  const recordedInterruption =
    Boolean(controller.demo.recording?.observationEnded) &&
    controller.demo.scene.id === 'record-result' &&
    node.status === 'running'
  const role =
    node.modelRole ??
    (
      {
        clarify: 'SCOPING',
        brief: 'SCOPING',
        supervisor: 'SUPERVISOR',
        report: 'FINAL_REPORT',
      } as Record<string, string>
    )[node.id]
  const actualModel =
    liveRun?.config.models.find((model) => model.role === role)?.model ??
    (liveRun?.workflow && ['start', 'end', 'prepare_research'].includes(node.backendId)
      ? '无需模型'
      : '待执行')
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([])
  const pending = node.status === 'pending'
  return (
    <section
      id="cw-inspector"
      className="cw-inspector"
      data-status={node.status}
      data-report-state={presentation ? 'generated' : undefined}
      data-live={actualMode || undefined}
      aria-label="节点检查器"
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.preventDefault()
          onClose()
        }
      }}
    >
      <div className="cw-inspector-heading">
        <Icon name="inspector" />
        <span>节点检查器</span>
        <span className="cw-spacer" />
        <span className="cw-detail-status">
          {presentation?.mainLabel ?? (recordedInterruption ? '记录中断' : statusText[node.status])}
        </span>
        <button
          type="button"
          className="cw-icon-button"
          aria-label="收起节点检查器"
          onClick={onClose}
        >
          <Icon name="x" />
        </button>
      </div>
      <div className="cw-inspector-title">
        <span className="cw-inspector-symbol">
          <Icon name={node.icon} />
        </span>
        <div>
          <h2>{node.title}</h2>
          <div className="cw-detail-path">{node.path}</div>
        </div>
      </div>
      {presentation && (
        <p
          className="cw-node-verification"
          data-verification-state={presentation.verificationState}
        >
          {presentation.lightReview ? '独立审阅' : '证据核验'}：{presentation.verificationLabel}
        </p>
      )}
      {presentation?.researchRestricted && (
        <p className="cw-node-verification" data-research-restricted="true">
          {presentation.scopeLabel ?? '研究范围受限'} · 查看下方原因
        </p>
      )}
      <div className="cw-inspector-tabs" role="tablist" aria-label="节点详情视图">
        {tabs.map((tab, i) => (
          <button
            key={tab.id}
            ref={(el) => {
              tabRefs.current[i] = el
            }}
            type="button"
            role="tab"
            id={`cw-tab-${tab.id}`}
            className="cw-inspector-tab"
            aria-selected={state.inspectorTab === tab.id}
            aria-controls={`cw-pane-${tab.id}`}
            tabIndex={state.inspectorTab === tab.id ? 0 : -1}
            onClick={() => dispatch({ type: 'tab', tab: tab.id })}
            onKeyDown={(e) => {
              if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) return
              e.preventDefault()
              const next =
                e.key === 'Home'
                  ? 0
                  : e.key === 'End'
                    ? 2
                    : (i + (e.key === 'ArrowRight' ? 1 : -1) + 3) % 3
              dispatch({ type: 'tab', tab: tabs[next].id })
              tabRefs.current[next]?.focus()
            }}
          >
            {tab.label}
          </button>
        ))}
      </div>
      <div
        key={`${node.id}-${state.inspectorTab}-overview`}
        role="tabpanel"
        id="cw-pane-overview"
        aria-labelledby="cw-tab-overview"
        className="cw-inspector-pane"
        hidden={state.inspectorTab !== 'overview'}
        tabIndex={0}
      >
        <p className="cw-detail-description">{node.description}</p>
        {presentation && (
          <p className="cw-detail-description">节点执行结果：{statusText[node.status]}</p>
        )}
        {presentation && (
          <ResearchCoverage
            coverage={presentation.researchCoverage}
            issues={presentation.scopeIssues}
            reasons={presentation.scopeReasons}
            researchId={presentation.researchId}
            context="inspector"
          />
        )}
        <dl className="cw-detail-stats">
          <div>
            <dt>执行模型</dt>
            <dd
              title={actualMode ? actualModel : run ? modelName(run.config.model) : '待执行'}
              data-testid="run-model"
            >
              {actualMode
                ? pending
                  ? '待执行'
                  : actualModel
                : pending || !run
                  ? '待执行'
                  : modelName(run.config.model)}
            </dd>
          </div>
          <NodeTimingDetails
            key={JSON.stringify([
              state.activeThreadId,
              liveRun?.id ?? run?.id,
              liveRun?.turns.at(-1)?.id,
              node.id,
              state.inspectorTab,
            ])}
            node={node}
            actualMode={actualMode}
            interrupted={recordedInterruption}
          />
          <div>
            <dt>{node.countLabel}</dt>
            <dd>{node.count}</dd>
          </div>
        </dl>
        <div className="cw-current-step">
          <div className="cw-detail-tool">
            <Icon name="activity" />
            {node.tool}
          </div>
          <div className="cw-query">{node.query}</div>
        </div>
        {node.researcher && (
          <div className="cw-detail-loop">
            <span>模型</span>
            <Icon name="right" />
            <span>工具</span>
            <Icon name="undo" />
            <span>模型</span>
            <Icon name="right" />
            <span>压缩笔记</span>
          </div>
        )}
      </div>
      <div
        key={`${node.id}-${state.inspectorTab}-io`}
        role="tabpanel"
        id="cw-pane-io"
        aria-labelledby="cw-tab-io"
        className="cw-inspector-pane"
        hidden={state.inspectorTab !== 'io'}
        tabIndex={0}
      >
        <code className="cw-node-id">{node.backendId}</code>
        <div className="cw-payload-label">
          <Icon name="down" />
          输入
          <span className="cw-spacer" />
          <span>{pending ? '等待输入' : '本次任务'}</span>
        </div>
        <pre className="cw-payload">{node.input}</pre>
        <div className="cw-payload-label">
          <Icon name="output" />
          输出
          <span className="cw-spacer" />
          <span>
            {presentation
              ? presentation.mainLabel
              : pending
                ? '待执行'
                : recordedInterruption
                  ? '未完成'
                  : node.status === 'completed'
                    ? '已返回'
                    : node.status === 'failed' || node.status === 'partial'
                      ? '未完整返回'
                      : '处理中'}
          </span>
        </div>
        <pre className="cw-payload" data-testid="node-output">
          {presentation ? delivery?.report.text : node.output}
        </pre>
      </div>
      <div
        key={`${node.id}-${state.inspectorTab}-events`}
        role="tabpanel"
        id="cw-pane-events"
        aria-labelledby="cw-tab-events"
        className="cw-inspector-pane"
        hidden={state.inspectorTab !== 'events'}
        tabIndex={0}
      >
        {node.events.length || node.notice ? (
          state.inspectorTab === 'events' && (
            <ExecutionHistory
              key={JSON.stringify([
                state.activeThreadId,
                liveRun?.id ?? run?.id,
                liveRun?.turns.at(-1)?.id,
                node.id,
              ])}
              node={node}
              interrupted={recordedInterruption}
            />
          )
        ) : (
          <div className="cw-inspector-empty">
            {actualMode ? '暂无该节点的执行记录。' : '等待该节点开始执行。'}
          </div>
        )}
      </div>
    </section>
  )
}
