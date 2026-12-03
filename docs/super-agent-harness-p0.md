# Super Agent P0 交接 · 研究子任务独立交付与恢复

## 要交付的体验

用户发起一项研究，主管委派 A、B 两个子任务。A 先交回一条有出处的结论，B 需要用户补充信息。用户关掉工作台，后端也经历一次重启。用户回来后能看见 A 的结论和 B 的原问题。回答只交给 B，最终报告引用 A、B 各自的来源。调用记录能证明 A 只执行了一次。

本轮借鉴 DeepSeek Super Agent 的职责划分。工作台和主管负责和用户沟通、分派及汇总，研究员负责取证，运行时负责记录谁接了任务、哪份结果已经提交、下一步允许做什么。沿用目前的 LangGraph、研究员和检索工具。独立 RAG 知识库、自动改派和跨进程 Worker 调度留到 P1。

## 从哪里读起

- 先读 [AGENTS.md](../AGENTS.md)。[架构决策](architecture-decisions.md) 中的“事件日志与执行恢复分开”“幂等受理与执行恢复”说明了兼容边界。[维护说明](maintenance.md) 包含本地验证命令。
- [multi_agent_supervisor.py](../src/deep_research/multi_agent_supervisor.py) 的 `supervisor_tools` 用 `asyncio.gather` 等同批研究员返回后再合并笔记和证据。[research_events.py](../src/deep_research/research_events.py) 已经给委派分配事件身份。先确认该身份能否跨恢复尝试复用。
- [submission_journal.py](../src/deep_research/submission_journal.py) 和 [submission_api.py](../src/deep_research/submission_api.py) 管理受理、尝试和检查点验证。[useLiveResearch.ts](../frontend/src/state/useLiveResearch.ts) 是工作台真实研究入口。现有整轮澄清与这里新增的子任务澄清需要能区分。
- 先看 [test_full_workflow.py](../tests/test_full_workflow.py) 的 `test_partial_parallel_failure_preserves_successful_sibling`，它覆盖同一进程里一个研究员失败的情况。再看 [test_submission_journal.py](../tests/test_submission_journal.py) 的 `test_interrupted_research_subgraph_requires_a_new_study`，它记录了旧数据在研究阶段中断时的既有行为。

## 实施顺序与验收

1. **先复现重启缺口。** 用固定来源和可计数的 Worker 替身，让 A、B 都收到委派，A 先返回，B 暂停。等 A 的结果应当已提交时结束执行进程，再使用同一持久化存储启动。此时能单独读回 A 的结论和原文证据。通过受支持入口恢复后，A 的调用计数仍为 1，最终汇总只包含一份 A 的结果。浏览器刷新和后端重启分别验证。
2. **建立可恢复的委派记录。** 在调用前固定逻辑任务身份、归属、输入及配置版本。单项结果与完成状态应能一致地读回。重试同一委派复用已提交结果。区分尚未发出的委派、已经提交的结果、已发出但回执未知的调用，为回执未知的情况给出明确状态和可选操作。保留对旧检查点、流程修订和有效配置的校验。尤其要覆盖没有新任务记录的旧研究，避免仅放开父节点恢复白名单就重跑整批。
3. **接通最小用户路径。** 工作台能显示“A 已完成”和“B 等你回答”，刷新后仍能读回两者。向 B 提交答案后只推进 B。重复提交同一回答可以回读原结果。用一个经过研究提交、回执和工作台的用例证明用户能完成整条路径。
4. **分别验收执行和内容。** 固定问题、来源和预算，对比改造前后的业务终态、各任务调用数、重复结果及报告断言是否得到原文支持。用例包含一项有适用条件的事实，检查报告是否保留条件和出处。保留失败及缺失评分。[历史复验](../frontend/docs/p1-deepseek-results-2026-10-19.md) 可用来选回归样本。历史实验的 P0/P1 编号属于当时的工作。

第一批改动先打通第 1、2 项，用调用次数和读回的证据做演示。完整 P0 还包括第 3、4 项。优先复用现有受理、快照、来源证据和前端回读路径，具体表结构和 API 由实施时根据当前代码决定。

## 验证与交付

从项目根目录运行以下后端基线，并运行变更涉及的恢复 API 和工作台测试。受控用例用测试替身，能够重复触发同一中断点。

```powershell
uv run --locked --extra dev pytest tests/test_full_workflow.py tests/test_submission_journal.py
```

交付时附上实际测试命令与结果、A 和 B 的调用记录、重启后读回的任务状态、最终报告的来源对应关系。注明哪些结果来自固定替身，哪些经过真实网关验证，以及仍未验证的边界。
