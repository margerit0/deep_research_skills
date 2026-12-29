import { useEffect, useRef, useState } from 'react'
import { initialWorkspace, models, modelName, skills, skillInfo } from '../data/mock'
import { proposalGenerationFailed } from '../data/scoping'
import type { ModelId, SkillId } from '../data/schema'
import type { WorkspaceController } from '../state/useWorkspace'
import { Icon } from './Icon'
import { Picker } from './Picker'
import { BackendControls } from './BackendControls'

export function Composer({ controller }: { controller: WorkspaceController }) {
  const { state, thread, dispatch, demo, isLive, live, storageError } = controller
  const lastLive = thread.live?.researches.at(-1)
  const lastTurn = lastLive?.turns.at(-1)
  const proposal = lastTurn?.proposal
  const needsClue = proposal?.status === 'needs_input' && !proposalGenerationFailed(lastTurn)
  const pending =
    lastLive?.execution?.tasks?.filter((task) => task.status === 'awaiting_input') ?? []
  const [selectedTask, setSelectedTask] = useState('')
  const taskId = pending.find((task) => task.id === selectedTask)?.id ?? pending[0]?.id
  const recovery = pending.find((task) => task.id === taskId)?.recovery
  const liveBusy =
    isLive &&
    (lastLive?.status === 'running' ||
      (lastLive?.execution && lastLive.execution.status !== 'completed') ||
      (lastLive && live.sync[thread.id]?.state !== 'ready'))
  const canSend =
    !recovery &&
    !demo.active &&
    (!isLive ||
      (!!live.connection.config &&
        !liveBusy &&
        !storageError &&
        (!thread.live?.workflow || live.connection.config.workflow_execution_version === 1)))
  const [localOpen, setLocalOpen] = useState<'model' | 'skill' | 'tavily' | null>(null)
  const open = demo.active ? demo.menu : localOpen
  const setOpen = (value: 'model' | 'skill' | 'tavily' | null) =>
    demo.active ? demo.setMenu(value === 'tavily' ? null : value) : setLocalOpen(value)
  const demoPrompt = initialWorkspace().threads[0].runs[0].prompt
  const form = useRef<HTMLFormElement>(null)
  const composing = useRef(false)
  const skill = skillInfo(state.config.skill)
  useEffect(() => {
    if (!open || (demo.active && demo.playing)) return
    const dismiss = (event: Event) => {
      if (!(event.target instanceof Element) || !event.target.closest('.cw-picker')) setOpen(null)
    }
    document.addEventListener('pointerdown', dismiss)
    document.addEventListener('focusin', dismiss)
    return () => {
      document.removeEventListener('pointerdown', dismiss)
      document.removeEventListener('focusin', dismiss)
    }
  }, [open, demo.active, demo.playing])
  function send() {
    if (composing.current || !canSend) return
    setOpen(null)
    dispatch({ type: 'send', taskId })
    form.current?.querySelector('textarea')?.focus()
  }
  return (
    <div className="cw-composer-wrap">
      <div className="cw-composer-context">
        <span className="cw-row">
          <Icon name="compass" />
          深度研究
        </span>
        <span>
          {demo.active
            ? '正在体验演示 · 退出后可输入问题'
            : isLive
              ? lastLive?.status === 'awaiting_input'
                ? taskId
                  ? recovery
                    ? '请打开任务选择恢复方式'
                    : '回答待答子任务'
                  : needsClue
                    ? '发送补充线索后将更新提案'
                    : proposal
                      ? '发送修改意见后将更新提案'
                      : '回答澄清问题，继续本轮研究'
                : lastLive?.status === 'running'
                  ? '研究进行中，可先保存补充草稿'
                  : '选择本次研究的模型、Skills 与搜索供应商'
              : thread.runs.length
                ? '可以继续补充研究要求'
                : '模型与 Skills 用于本次研究'}
        </span>
      </div>
      {isLive && thread.live?.workflow && (
        <div className="cw-workflow-choice">
          <Icon name="workflow" />
          <span>
            {thread.live.workflow.document.name} · v{thread.live.workflow.revision_number}
          </span>
          <a
            href={`#workflows/${encodeURIComponent(thread.live.workflow.workflow_id)}/revisions/${encodeURIComponent(thread.live.workflow.revision_id)}`}
          >
            查看流程
          </a>
          {live.connection.config && live.connection.config.workflow_execution_version !== 1 && (
            <span role="alert">当前后端不支持此流程执行</span>
          )}
        </div>
      )}
      <form
        ref={form}
        className="cw-composer"
        aria-label="研究消息输入"
        onSubmit={(e) => {
          e.preventDefault()
          send()
        }}
      >
        {pending.length > 1 && (
          <label>
            回答哪个子任务
            <select value={taskId} onChange={(event) => setSelectedTask(event.target.value)}>
              {pending.map((task) => (
                <option key={task.id} value={task.id}>
                  {task.topic}
                </option>
              ))}
            </select>
          </label>
        )}
        {!isLive && state.config.skill !== 'auto' && (
          <div className="cw-skill-hint">
            <Icon name="layers" />
            <span className="cw-skill-hint-text">
              {skill.label} · {skill.description}
            </span>
            <button
              type="button"
              className="cw-skill-remove"
              aria-label="恢复自动选择 Skills"
              onClick={() => dispatch({ type: 'config', config: { skill: 'auto' } })}
            >
              <Icon name="x" />
            </button>
          </div>
        )}
        <label className="cw-sr-only" htmlFor="cw-message">
          研究问题或补充要求
        </label>
        <textarea
          id="cw-message"
          name="message"
          rows={3}
          maxLength={2000}
          readOnly={demo.active || !!recovery}
          value={
            demo.active && demo.scene.id === 'prompt'
              ? demoPrompt.slice(
                  0,
                  Math.ceil((demo.reducedMotion ? 1 : demo.progress) * demoPrompt.length),
                )
              : thread.draft
          }
          placeholder={
            isLive
              ? lastLive?.status === 'awaiting_input'
                ? taskId
                  ? recovery
                    ? '在任务详情中恢复或使用已有材料继续'
                    : `回答 ${pending.find((task) => task.id === taskId)?.topic} 的问题…`
                  : needsClue
                    ? '输入研究对象的全名、链接或其他线索…'
                    : proposal
                      ? '修改研究方向或补充对象线索…'
                      : '回答研究助手的澄清问题…'
                : '你想研究什么？'
              : thread.runs.length
                ? '补充研究要求，或追问一个问题…'
                : '你想研究什么？'
          }
          aria-describedby="cw-composer-help"
          onChange={(e) => dispatch({ type: 'draft', text: e.target.value })}
          onCompositionStart={() => {
            composing.current = true
          }}
          onCompositionEnd={() => {
            composing.current = false
          }}
          onKeyDown={(e) => {
            if (
              e.key === 'Enter' &&
              !e.shiftKey &&
              !composing.current &&
              !e.nativeEvent.isComposing &&
              e.nativeEvent.keyCode !== 229
            ) {
              e.preventDefault()
              send()
            }
          }}
        />
        <div className="cw-composer-toolbar">
          {isLive ? (
            <BackendControls
              budgetEnabled={!thread.live?.workflow}
              config={
                lastLive && (liveBusy || lastLive.status === 'awaiting_input')
                  ? { ...lastLive.config, catalog: live.connection.config?.catalog }
                  : live.connection.config
              }
              selection={
                lastLive && (liveBusy || lastLive.status === 'awaiting_input')
                  ? lastLive.config.selection
                  : (thread.live?.selection ??
                    thread.live?.workflow?.document.definition.defaults.selection ??
                    undefined)
              }
              locked={!!liveBusy || lastLive?.status === 'awaiting_input'}
              skillOpen={open === 'skill'}
              onSkillOpen={(yes) => setOpen(yes ? 'skill' : null)}
              tavilyOpen={open === 'tavily'}
              onTavilyOpen={(yes) => setOpen(yes ? 'tavily' : null)}
              onChange={(selection) => dispatch({ type: 'live-config', selection })}
              open={open === 'model'}
              onOpen={(yes) => setOpen(yes ? 'model' : null)}
            />
          ) : (
            <>
              <Picker
                name="model"
                label={modelName(state.config.model)}
                value={state.config.model}
                options={models}
                open={open === 'model'}
                autoFocus={!demo.active || demo.manualMenu}
                onOpen={(yes) => setOpen(yes ? 'model' : null)}
                onChange={(id) => dispatch({ type: 'config', config: { model: id as ModelId } })}
              />
              <Picker
                name="skill"
                label={state.config.skill === 'auto' ? 'Skills' : `Skills · ${skill.label}`}
                value={state.config.skill}
                options={skills}
                open={open === 'skill'}
                autoFocus={!demo.active || demo.manualMenu}
                onOpen={(yes) => setOpen(yes ? 'skill' : null)}
                onChange={(id) => dispatch({ type: 'config', config: { skill: id as SkillId } })}
              />
            </>
          )}
          <span className="cw-spacer" />
          <button
            type="submit"
            className="cw-send"
            aria-label="发送消息"
            disabled={!canSend || !thread.draft.trim()}
          >
            <Icon name="up" />
          </button>
        </div>
      </form>
      <div className="cw-composer-hint" id="cw-composer-help">
        <span>Enter 发送 · Shift + Enter 换行</span>
        <span>
          {isLive
            ? live.connection.loading
              ? '连接后端中…'
              : live.connection.config
                ? '真实研究 · 后端执行'
                : '后端未连接'
            : '本地模拟 · 未连接后端'}
        </span>
      </div>
    </div>
  )
}
