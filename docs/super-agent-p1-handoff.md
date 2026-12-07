# Super Agent P1 交接 · 2026 年 12 月 5 日

## 本轮任务

在现有 Super Agent P0 实现上完成下面四项 P1。用户已决定先做 P1，把 P0 搜索中断回归、补证据交付验收，以及固定输入、来源和预算的 P0 全流程前后对照留到后续。可以针对本轮 P1 改动单独做验证。

- 工作目录 `C:/Users/ml/.codex/worktrees/super-agent-p0/deep_research_public_preview`
- 基线分支 `codex/super-agent-p0`，基线提交 `981e9d0`（补证据后从原报告重审）。`D:/deep_research_public_preview` 的本地 `public` 仍在 `3f9ac1d`，从上面的工作树接续。
- 先读 [AGENTS.md](../AGENTS.md)、[P0 交接](super-agent-harness-p0.md)和[架构决策](architecture-decisions.md#幂等受理与执行恢复)。

## 四项 P1

### 1. 模型驱动的 Manager

当前 Supervisor 已能按简报拆解任务、分轮并行委派和继续委派。`ConductResearch` 的首轮委派有结构校验，决策与委派写入任务日志，恢复时复用。入口为 [multi_agent_supervisor.py](../src/deep_research/multi_agent_supervisor.py) 的 `supervisor`、`supervisor_tools`、`investigate`，以及 [research_tasks.py](../src/deep_research/research_tasks.py) 的 `ResearchTasks`。

P1 要让 Manager 根据任务进展和阶段结果调整待执行任务的优先级，并在有明确触发条件时改派。让调序与改派可追溯，保留原任务身份及历史尝试，沿用已完成与回执未知的恢复语义。用同一批固定样本和预算与当前 Supervisor 对照，分别记录业务交付、证据支持、调用次数与成本。保留失败和缺失反馈。

### 2. 共享证据区与跨任务复用

当前 Worker 独立提交来源和原文证据，报告汇总并定位摘录。搜索复用发生在同一次 Worker 执行内，且限于相同参数、已有有效来源的 Tavily 响应。入口为 [source_evidence.py](../src/deep_research/source_evidence.py)、[research_agent_skills.py](../src/deep_research/research_agent_skills.py) 和 [submission_journal.py](../src/deep_research/submission_journal.py) 的研究任务表。

P1 让多个 Worker 在检索前发现并复用符合任务来源约束的证据。先从同一研究内的 A、B 做起，保留来源、版本或正文哈希、原文位置，以及产出和引用证据的任务归属。用可计数替身验证两个任务需要同一份材料时减少重复读取，版本或来源约束不匹配时仍各自取证。用户补答继续使用原有任务和 turn 归属。

### 3. 后台调度、并发配额与跨进程 Worker

当前同一进程内由 `supervisor_tools` 并行执行 Worker，依靠本地受理库和持久检查点做恢复。入口为 [submission_api.py](../src/deep_research/submission_api.py)、[submission_journal.py](../src/deep_research/submission_journal.py) 和 [research_tasks.py](../src/deep_research/research_tasks.py)。现有本地恢复契约见[架构决策](architecture-decisions.md#幂等受理与执行恢复)。

P1 需要后台领取和执行、可配置的并发配额，以及可由另一个进程运行的 Worker。服务拆分可依据任务时长、等待时间和调用量决定。用受控任务验证两个进程竞争领取时只有一次执行，配额产生可见的等待，Worker 中途退出后已确认结果仍可复用，外部调用回执未知时保持原有恢复语义。

### 4. 任务 Inbox、通知和独立结果面板

当前工作台在研究会话内展示子任务、结论和原文，用户可向指定待答任务补答。入口为 [LiveConversation.tsx](../frontend/src/components/LiveConversation.tsx)、[Composer.tsx](../frontend/src/components/Composer.tsx) 和 [useLiveResearch.ts](../frontend/src/state/useLiveResearch.ts)。

P1 把待答和交付入口扩展到多个并行研究。Inbox 含任务所属研究、状态及可执行动作，通知可定位到具体任务，独立结果面板可查看结论与来源。验证两个研究同时有待答任务时，刷新后都能找回，从任一入口补答只推进指定任务，并可从完成项打开对应结果。

建议从同一研究内跨 Worker 证据复用的可计数用例开始。它可以沿用现有受理和执行拓扑。Manager 和 Inbox 可以先基于现有持久任务记录开发，后台队列和跨进程调度单独验证。

## P0 已验与延期项

- A 完成、B 中断的旧版缺口已复现。修复版恢复后 A 的 Worker 与搜索均保持 1 次。工作台刷新及后端重启后能读回 A 的证据与 B 的待答问题，补答只推进 B。见[受控对照记录](../.local/super-agent-p0-acceptance-20261203/verification.md)和[浏览器验收](../frontend/tests/submission-api.spec.ts)。
- 补证据已有一轮原生工作台恢复成功。复用了 A、B，原报告发布，执行和独立内容均得 1/1。见[本地评分记录](../.local/super-agent-report-review-native-supplement-resume-20261205/score.json)。目标环境的来源不可用与重启后重复提交等交付场景留待后续。
- 原生工作流 M3 套件为 13 通过、1 失败。失败用例是 `tests/test_workflow_execution_api.py::test_native_restart_recovers_only_safe_bound_checkpoints[search-False]`，实际 `recovery.allowed` 为 `true`，同样复现于 `22a6b71`。后续需要取得实际恢复理由，发起恢复并比较搜索调用数，据此修测试或实现，再跑全套。现有 P0 浏览器场景已验证回执未知的任务会被跳过，M3 的这一用例仍待单独核对。
