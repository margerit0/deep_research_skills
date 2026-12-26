# Deep Research Agent

一个基于 LangGraph 的深度研究智能体。它先澄清开放式问题并生成研究简报，再委派多个研究员并行取证。研究员从 Skills 索引按需加载学术、新闻、人物或产品比较的方法论。写作阶段汇总研究结果，并对照原文审核报告中的事实断言。

在 **星图工作台** 可以编排和发布研究流程、追踪每个子任务、定向补答，以及查看通过审核的报告出处。受支持的中断恢复会复用已确认的研究结果。只想体验界面时，可启动前端查看内置演示。详见[工作台启动说明](frontend/README.md#启动)。

## 产品演示

60 秒浏览星图工作台的流程画布、Skills 路由、并行研究、收件箱补答、报告审核与评估驱动的 Skill 持续优化。包含原创配乐与界面音效。

https://github.com/user-attachments/assets/09e7e820-edf6-423b-b9be-536578d5e19b

[下载 MP4](product-video/2026-12-11-v9/final/product-demo-web.mp4) · [往期演示与制作记录](product-video/README.md#v8)

*合成演示 · 流程已压缩。使用项目内置模拟数据，演示时长不代表真实研究的响应速度。Skill 优化部分为机制示意，尚无真实模型优化实验的效果提升结论。*

## 前端预览

左侧管理会话，中间展示研究对话，右侧运行图谱展示阶段与并行研究员。点击节点可查看输入输出、检索与 Skills 加载记录。

![星图工作台：研究对话、并行研究图谱与节点检查器](docs/images/frontend-workspace.png)

*工作台总览使用内置示例对话（模拟数据），展示并行研究与节点检查器。*

真实研究支持按角色选择模型和设置允许加载的 Skills。后端受理时固定本轮配置，澄清、重试和受支持的恢复沿用原选择。浏览器只读取公开配置，API key 保留在后端。

<details>
<summary>查看模型与 Skills 配置截图</summary>

**按角色配置模型**：分别设置范围与简报、研究协调、研究员、网页摘要、笔记压缩和最终报告所用模型，候选项来自后端配置目录。

![星图工作台真实模式：按角色配置本轮研究模型](docs/images/frontend-models.png)

**选择研究方法论**：自动模式允许按需加载全部 Skills，也可以手选允许集合；实际加载情况显示在研究员执行记录中。

![星图工作台真实模式：手选允许加载的 Skills](docs/images/frontend-skills.png)

*配置截图来自本地运行的前后端服务，展示发送研究请求前的选择界面。*

</details>

## 研究流程画布

在星图工作台的 **流程管理** 中，你可以从节点库拖入研究步骤，用连线安排执行顺序，再为每个可配置节点填写处理要求。例如，在并行研究前加一步 **研究计划优化**，在撰写报告前加一步 **材料整理**。**流程画布用来设计研究怎么跑，运行图谱用来查看研究实际怎么跑。**

![星图工作台的研究流程画布：左侧是节点库，中间是连线编排区，右侧是选中节点的处理要求](docs/images/frontend-workflow-canvas.png)

*示例草稿：在画布中选中「材料整理」，即可在右侧编辑它的处理要求。*

1. **创建草稿**：按[快速开始](#快速开始)启动前后端，在桌面侧栏打开 **流程管理 → 使用标准模板**，填写名称并创建草稿。
2. **编排并发布**：从左侧添加节点，在画布上拖动节点或调整连线，在右侧填写处理要求，然后保存、校验并发布。
3. **按版本运行**：在已发布版本页点击 **使用此版本发起研究**，输入问题并发送。运行图谱会显示该版本的步骤、实际委派的研究员和节点详情。

从发布页发起研究后，会话会绑定这个不可变版本，澄清、重试和受支持的恢复沿用该版本。未选版本的新会话使用内置流程。编排、发布和执行需要后端声明对应能力。

详见[流程编辑器使用指南](frontend/docs/workflow-editor.md)、[M4 验收记录](docs/graph-canvas-editor-m4-results.md)和[前端启动与代理配置](frontend/README.md)。

## 任务恢复与报告审核

流程画布上线后的版本 `3f9ac1d` 已支持并行研究、实时草稿和来源审核。后续升级让工作台可以按单项任务恢复研究，并从保存的草稿继续交付。

| 遇到的情况 | 流程画布上线时 | 现在 |
|---|---|---|
| 查到一半，后端重启 | 并行研究阶段中断时，工作台无法从该阶段续跑 | 每项任务单独保存结果。在受支持的检查点，已完成的成果可以直接复用，尚未发出的任务可以继续，已发出但回执未知的任务会被跳过 |
| 其中一项需要你确认 | 工作台可以在研究开始时澄清整轮需求 | 某项任务可单独提问，从 **收件箱** 找到问题并补答，只继续这项任务 |
| 想核对报告里的一句话 | 报告使用编号引用，后台已有来源审核 | 可在正文的对应说法旁打开已核验的来源网页，用户补答单独标注 |
| 草稿有了，审核卡住 | 保留已有材料，可从受支持的写作检查点继续生成 | 符合条件时可 **重试审核**，或提交已许可的 HTTPS 来源并 **添加证据并重审**。原稿和研究结果可以复用，必要时修订后再审 |

调度也有变化。Manager 可以安排任务先后，并对符合条件的缺证任务换一种取证方式再查一次。可选的独立 Worker 能从队列领取任务，符合相同来源约束的任务可以共享已读取的网页原文。

2026 年 12 月 7 日的固定 A/B 对照中，旧版重启后无法从并行研究阶段续跑。当前版保留了 A 的结论和原文，跳过回执未知的 B，恢复过程没有增加研究员或搜索调用。另一项真实复验给存档草稿补入一份官方文档后完成修订和发布，期间没有新增研究员或 Tavily 调用。Manager 对真实发布率、成本及延迟的影响仍待验证。 [验收结果与调用计数](docs/super-agent-verification.md)

---

## 整体架构

![内置研究流程与并行研究、报告交付的关系](docs/images/research-flow-overview.svg)

图中外层展示内置流程 `research_agent_full` 的阶段顺序，内层展开并行研究阶段如何由 Supervisor、可选的 Manager 和多个 Researcher 协作，再进入 Writer 与 Reviewer 的报告交付环节。

### 内置研究流程

内置流程 `research_agent_full` 从用户问题开始，依次完成范围界定、并行研究和汇总成文。需要澄清时，用户在同一会话补充，系统重新判断研究范围。

已发布的流程可以在并行研究前加入 **研究计划优化**，在写作前加入 **材料整理**。

### Agent 职责

研究链路由多个角色协作。Scope 和 Supervisor 负责理解需求与编排，Manager 可按需安排任务批次，Researcher 负责取证，Writer 和 Reviewer 负责报告交付。独立 Worker 是执行研究员子图的进程，网页摘要与笔记压缩是研究员调用的辅助模型。

| 角色 | 职责 | 入口与配置 |
|---|---|---|
| **Scope（范围界定）** | 读取对话，判断是否需要全局澄清，并把已确认的需求整理成研究简报和下游约束。任务级澄清会留给对应的研究任务。 | [`research_agent_scope.py`](src/deep_research/research_agent_scope.py) · `SCOPING` |
| **Supervisor（研究主管）** | 根据简报和来源约束拆分子课题，通过 `ConductResearch` 并行委派研究员，合并研究笔记、来源与错误，决定继续委派还是收尾。 | [`multi_agent_supervisor.py`](src/deep_research/multi_agent_supervisor.py) · `SUPERVISOR` |
| **Manager（任务调度）** | 在启用持久化任务调度时按优先级和并发配额安排批次，接收批次回执，并可对缺证任务沿用原任务 ID 和来源约束改派一次。Manager 的决策模型复用 `SUPERVISOR` 配置。 | [`research_manager.py`](src/deep_research/research_manager.py) 与 [`multi_agent_supervisor.py`](src/deep_research/multi_agent_supervisor.py) |
| **Researcher（研究员）** | 在隔离上下文中处理一个子课题，按需加载 Skills，必要时请求任务级补答，通过 Tavily 检索并保留来源原文和证据，最后压缩成可供主管和写作者使用的研究笔记。 | [`research_agent_skills.py`](src/deep_research/research_agent_skills.py) · `RESEARCHER`、`COMPRESSION` |
| **Worker（独立执行进程）** | 从 SQLite 队列领取研究任务、续租并执行同一个 Researcher 子图，再提交回执。Worker 没有独立的研究提示词，多个进程共享任务并发配额。 | [`research_worker.py`](src/deep_research/research_worker.py)、[`research_worker_queue.py`](src/deep_research/research_worker_queue.py) |
| **Writer（报告写作）** | 根据研究简报、研究笔记、来源证据和用户补答生成报告草稿。研究员压缩失败时仍可使用已保存的原文材料。 | [`research_agent_full.py`](src/deep_research/research_agent_full.py) · `FINAL_REPORT` |
| **Reviewer（报告审核）** | 对草稿中的事实断言、适用条件、来源摘录和用户补答归因进行逐项核对。审核不通过时保留原稿，只允许一次受约束的修订并再次审核。 | [`report_review.py`](src/deep_research/report_review.py) · `FINAL_REPORT` |
| **网页摘要辅助模型** | 把 Tavily 返回的网页原文整理为摘要和关键摘录，供 Researcher 阅读，同时保留可核对的原文。 | [`utils.py`](src/deep_research/utils.py) · `SUMMARIZATION` |
| **笔记压缩辅助模型** | 将 Researcher 的检索过程和证据压缩为结构化研究笔记。压缩失败时不丢弃已取得的来源材料。 | [`research_agent_skills.py`](src/deep_research/research_agent_skills.py) · `COMPRESSION` |

### 并行研究与报告交付

以比较两款产品为例。研究员可以并行核查两款产品的价格、功能和适用条件。图中展示的是取得来源原文、进入审核的交付路径。

**收到补答请求时**，打开**收件箱**，找到对应问题并回答。系统用你的回答继续这项研究，其他已经完成的结果直接沿用。

**草稿还没通过审核时**，可以先查看已取得的材料。如果页面提供 **重试审核** 或 **添加证据并重审**，可以用原稿继续核对。补充来源后，系统可能修订草稿再审核，通过后才会交付最终报告。

<details>
<summary>实现细节</summary>

Manager 在启用任务持久化和调度的运行中工作，需要模型决策时复用 `SUPERVISOR` 配置。改派沿用原任务和来源约束，换一种取证方式再查。独立 Worker 从 SQLite 队列领取并执行同一个研究员子图。研究员按需加载 Skills，并可复用同轮、同一来源约束下对同一 URL 的原文读取。

网页摘要和笔记压缩分别使用 `SUMMARIZATION` 与 `COMPRESSION` 配置。压缩失败时，保留的可核对原文仍可用于写作。有来源原文或子任务补答时触发审核，Writer 和 Reviewer 共用 `FINAL_REPORT` 配置。

</details>

### LangGraph 图入口

[`langgraph.json`](langgraph.json) 注册了五个入口。前三个可用于分阶段运行和调试。

| 图名 | 说明 | 实现文件 |
|---|---|---|
| `scope_research` | 澄清需求并生成研究简报 | [`research_agent_scope.py`](src/deep_research/research_agent_scope.py) |
| `research_agent_skills` | 单个研究员的 Skills 加载、检索与压缩 | [`research_agent_skills.py`](src/deep_research/research_agent_skills.py) |
| `research_agent_supervisor` | 主管并行调度研究员 | [`multi_agent_supervisor.py`](src/deep_research/multi_agent_supervisor.py) |
| `research_agent_full` | 内置端到端研究流程 | [`research_agent_full.py`](src/deep_research/research_agent_full.py) |
| `research_workflow` | 按工作台受理时绑定的版本执行已发布流程 | [`workflow_runtime.py`](src/deep_research/workflow_runtime.py) |

---

## 核心特性

- **Skills 渐进式披露**。研究员先看到名称和描述，执行时通过 `load_skill` 加载方法论正文。用户明确指定的 Skill 在检索前加载。
- **按角色路由模型**。范围界定、研究主管、研究员、网页摘要、笔记压缩和最终报告可各自配置模型、端点和凭据。 [模型配置实现](src/deep_research/model_config.py)
- **模型与搜索故障处理**。共享结构化输出回退、Tavily 瞬时故障重试和 `AGENT_RPM` 限流。 [维护说明](docs/maintenance.md#重试并发与失败输出)
- **[分层评估](#评估)与 [Skill 优化](#评估驱动的-skill-持续优化)**。用 LangSmith 检查简报、单个研究员和主管委托决策。四个内置 Skill 均可从开发集失败证据生成修订，经独立数据集配对验证后显式晋升或回退。

### 内置 Skills

| Skill | 适用场景 |
|---|---|
| `academic-research` | 学术/科研类（论文、综述、研究方法、引用追溯） |
| `news-timeline` | 时事/事件时间线（持续发酵的新闻、产品迭代史、政策序列） |
| `people-research` | 人物背景调研（履历、代表作、近况、所在机构） |
| `product-comparison` | 产品/服务横向对比（在多个候选间做选择） |

在 [`src/deep_research/skills/`](src/deep_research/skills/) 添加带 `name` 和 `description` 的 YAML frontmatter Markdown 文件即可注册 Skill，`name` 须与文件名主干一致。重启后端会刷新导入时的正文快照。

---

## 评估驱动的 Skill 持续优化

工作台侧栏的 **Skill 进化中心** 提供方法正文与版本历史。选择「产品对比」「学术研究」「时间线梳理」或「人物调研」均可创建实验、查看失败归因、比较候选、导入成本凭证、审核上线或回滚。也可以使用后端 CLI。每个实验固定一个目标，最多一轮改进、两个候选。真实调用和生产版本变更分别需要显式确认。详见[工作台操作步骤](docs/skill-evolution.md#在工作台使用)。

```mermaid
flowchart TB
    Evidence([开发集失败证据<br/>实际加载、工具轨迹、来源与逐项反馈]):::io
    Diagnose{"① 诊断归因<br/>证据是否支持修改 Skill 内容？"}:::scope
    Candidate["② 生成候选方法论<br/>最多 2 个修订 · 保存正文与 diff"]:::candidate
    Selection{"③ 选择集配对比较<br/>基线与候选是否通过全部门槛？"}:::compare
    Freeze["冻结 1 个候选<br/>之后才读取最终测试集"]:::compare
    Final{"④ 最终集配对测试<br/>基线与冻结候选是否通过全部门槛？"}:::verify
    Report([保存通过报告<br/>默认到此结束]):::io
    Hold([保留诊断、失败与不足记录<br/>输出报告 · 不晋升]):::hold
    Promote["晋升为默认 Skill<br/>归档旧版本 · 重启后新请求生效"]:::verify
    Rollback["回退到晋升前版本<br/>核对修订并恢复归档正文"]:::io

    Evidence ==> Diagnose
    Diagnose ==>|内容归因成立且证据充分| Candidate
    Diagnose -.->|其他归因或证据不足| Hold
    Candidate ==> Selection
    Selection ==>|通过| Freeze
    Selection -.->|拒绝或证据不足| Hold
    Freeze ==> Final
    Final ==>|通过| Report
    Final -.->|拒绝或证据不足| Hold
    Report -.->|审阅后显式 promote| Promote
    Promote -.->|需要时显式 rollback| Rollback

    classDef scope fill:#e3f2fd,stroke:#1976d2,stroke-width:1px,color:#0d47a1;
    classDef candidate fill:#f3e5f5,stroke:#8e24aa,stroke-width:1px,color:#4a148c;
    classDef compare fill:#ede7f6,stroke:#5e35b1,stroke-width:1px,color:#311b92;
    classDef verify fill:#e8f5e9,stroke:#43a047,stroke-width:1px,color:#1b5e20;
    classDef hold fill:#fff8e1,stroke:#f9a825,stroke-width:1px,color:#e65100;
    classDef io fill:#eceff1,stroke:#546e7a,stroke-width:1.5px,color:#263238;
```

1. **收集开发证据**：运行已登记的开发集，或导入有明确身份的历史证据，保留实际 Skill 加载、工具调用、来源正文、压缩结果和逐项 feedback。执行异常时也保留已捕获的有界来源正文。
2. **诊断并生成候选**：区分方法论内容、选择／加载、执行、检索、压缩／写作、基础设施、评估器和证据不足等原因。只有实际加载正文一致、轨迹完整且有逐项失败证据时，才允许生成内容修订，并保存 diff、理由与预期改善。
3. **在选择集配对比较**：固定输入、模型、提示词、评估器和预算，对基线与候选逐题比较覆盖度、引用可信度及基于来源正文的支持度，同时检查用户约束、回归、成本和长度。
4. **冻结后做最终测试**：选择集通过门槛后冻结一个候选，再读取独立最终测试集；最终反馈不回流生成器。最终门槛通过后可显式晋升，保留原版本以供回退；晋升后需重启服务，让新请求加载新默认正文。

开发集、选择集和最终测试集分开登记，候选生成只读取开发证据与父版本正文。基线和候选都必须有与各自版本匹配的成功 `load_skill` 记录；缺失运行、证据、评分或完整成本统计时，结果为 `insufficient_evidence`，不能冻结或晋升。命令退出码为 0 仅表示执行完成，仍需查看报告中的门槛结论。

在仓库根目录、已激活项目虚拟环境时，可先查看帮助和数据契约；以下命令不调用模型或搜索服务：

```bash
python -m scripts.research_agent.skill_evolution --help
python -m scripts.research_agent.skill_evolution schema --kind manifest
python -m scripts.research_agent.skill_evolution schema --kind evidence
```

模型诊断、候选生成和研究执行均需显式传入 `--allow-external`。数据准备、配置归档、完整 CLI 流程、成本记录及晋升／回退步骤见 **[Skill 持续优化指南](docs/skill-evolution.md)**。

**验证状态**：目前已完成实现与确定性单元检查，尚未运行真实模型优化实验，暂无效果提升结论。该流程评估研究员的 `compressed_research`，不直接代表最终 `final_report` 的质量。

---

## 示例

[`examples/`](examples/) 收录了由 `research_agent_full` 全流程**自动生成**的完整示例报告，每份都附「**决策与执行轨迹**」——逐一记录 Scope 的研究简报、Supervisor 的拆解/并行调度决策、以及每个研究员加载了哪个 skill、搜了哪些 query。

| 示例 | 看点 |
|---|---|
| [DeepSeek 360° 全景调研](examples/deepseek-360.md) | 一题拆成 3 路并行，3 名研究员分别路由到 `academic-research` / `people-research` / `product-comparison` 三个不同 skill |
| [冰岛自驾环岛 8 天规划](examples/iceland-self-drive.md) | 拆成「行程+景点」「自驾+住宿」2 路并行，输出带 `[N]` 引用的可执行规划 |

一键复现或跑自己的主题：`uv run python examples/run_example.py --slug deepseek-360`（详见 [examples/README.md](examples/README.md)）。

---

## 评估

三套 LangSmith 评估分别检查研究简报、单个 Skills 研究员的压缩笔记、主管的单步委托。下表保留历史实验的均分，每套使用 10 条中文用例，分数取决于当时的模型、judge 和端点。最终报告的实际内容与恢复行为见[工作台验收记录](docs/super-agent-verification.md)。

| 评估层 | 轴 A · 覆盖 / 正确 | 平均分 | 轴 B · 质量 / 可信 | 平均分 |
|---|---|:---:|---|:---:|
| **Scoping**（需求 → 简报） | **完整性** 简报是否覆盖用户说过的要点 | **1.00** | **忠实性** 是否零幻觉、不脑补假设 | **1.00** |
| **Research**（单个研究员） | **覆盖度** `compressed_research` 是否覆盖要求的维度 | **0.96** | **引用对应** 抽查断言是否有编号及对应来源 URL | **0.97** |
| **Supervisor**（单步委托） | **决策正确** `ConductResearch` 调用数是否符合预期 | **1.00** | **委托质量** 合计覆盖问题、互不重叠、各自包含所需上下文 | **1.00** |

历史模型配置为 Scoping 使用 Qwen3-235B-A22B、judge 使用 GPT-5.4，Research 和 Supervisor 使用 GPT-5.4、judge 使用 GPT-5.5。Supervisor 的调用数由程序直接核对。

在仓库根目录运行。首次先用相应 `upload_*` 脚本创建数据集。评分默认使用 `JUDGE_MODEL`，可用 `--judge-role` 切换。运行后还需检查失败样本和缺失反馈。 [完整评估步骤](docs/evaluation.md)

```bash
uv run --locked python -m scripts.scoping.run_scoping_eval --limit 1
uv run --locked python -m scripts.research_agent.run_research_eval --limit 1
uv run --locked python -m scripts.supervisor.run_supervisor_eval --limit 1
```

---

## 目录结构

```
.
├── src/deep_research/
│   ├── research_agent_full.py         # 内置端到端图
│   ├── research_agent_scope.py        # 澄清与研究简报
│   ├── multi_agent_supervisor.py      # 并行委派与汇总
│   ├── research_agent_skills.py       # 研究员取证与笔记压缩
│   ├── research_tasks.py              # 委派、任务补答和结果回执
│   ├── research_manager.py            # 批次优先级与缺证改派
│   ├── research_worker*.py            # 独立 Worker 与 SQLite 队列
│   ├── atlas_api.py / submission_*.py  # 工作台接口、幂等受理与恢复
│   ├── workflow_*.py                  # 可发布流程的存储、校验与执行
│   ├── report_*.py / source_evidence.py # 草稿流式、原文证据与审核
│   ├── skills/                        # 研究方法论
│   └── skill_evolution*.py            # Skill 优化与验证
├── frontend/                         # 星图工作台（React + TypeScript + Vite）
├── examples/                         # 示例报告、决策与执行轨迹
├── scripts/                          # 评估脚本与 Skill 优化 CLI
├── tests/                            # 后端单元与集成测试
├── docs/                             # 维护说明与验收记录
└── langgraph.json                    # LangGraph 图与 Atlas HTTP 接口注册
```

---

## 快速开始

### 环境要求

- Python 3.11+（< 3.14）
- [uv](https://docs.astral.sh/uv/) 包管理器
- Node.js 22.12+ 与 npm（运行星图工作台前端时需要）

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

### 安装

```bash
git clone <你的仓库地址> deep_research
cd deep_research
uv sync --locked --extra dev  # 安装运行、测试及 LangGraph 本地 API 依赖
```

### 配置 `.env`

首次配置可参考根目录的 [.env.example](.env.example) 创建本地 `.env`，已有配置可直接沿用。**模型按「角色」配置**：每个角色至少给一个 `{ROLE}_MODEL`；端点与 key 可以用全局 `LLM_BASE_URL` / `LLM_API_KEY` 统一指定，也可用 `{ROLE}_BASE_URL` / `{ROLE}_API_KEY` 单独覆盖。

```env
# ── 搜索 ──
TAVILY_API_KEY=your_tavily_api_key
# 可选：走第三方/自建 Tavily 网关；不设则用官方 https://api.tavily.com
# TAVILY_API_URL=https://your-tavily-gateway/

# ── 模型：全局默认（OpenAI 兼容端点）──
LLM_PROVIDER=openai
LLM_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=sk-xxxxxxxx

# ── 各角色模型（必填）──
SCOPING_MODEL=gpt-4o
RESEARCHER_MODEL=gpt-4o
SUPERVISOR_MODEL=gpt-4o
SUMMARIZATION_MODEL=gpt-4o-mini
COMPRESSION_MODEL=gpt-4o-mini
FINAL_REPORT_MODEL=gpt-4o

# ── 可选：研究员、摘要和压缩的共享限速 ──
# AGENT_RPM=30

# ── 可选：允许补证重审时读取的 HTTPS 站点，多个用逗号分隔 ──
# ATLAS_REPORT_SOURCE_ORIGINS=https://docs.python.org

# ── 可选：LangSmith 评估 / 追踪 ──
# LANGSMITH_API_KEY=your_langsmith_api_key
# LANGSMITH_TRACING=true
# LANGSMITH_PROJECT=deep_research
# JUDGE_MODEL=gpt-4o            # 评估脚本里的 LLM-as-judge 角色
```

> 角色路由的完整规则与混合端点示例（如 agent 走自建网关、judge 直连 OpenAI）见 `src/deep_research/model_config.py` 的模块文档。

### 运行

Windows 用户可直接双击项目根目录的 **`start.cmd`**：脚本会启动后端和前端，在确认接口与代理就绪后打开星图工作台。服务在后台运行，重复启动会复用已就绪的服务；双击 **`stop.cmd`** 可停止脚本启动的进程，研究记录会保留。启动日志位于 `.local/launcher/`。已有依赖直接使用，缺少前端依赖时自动执行 `npm ci`；首次使用仍需配置根目录 `.env` 并安装 uv 和 Node.js 22.12+。启用独立研究 Worker 时，脚本也会启动一个 Worker。

需要手动启动或查看终端输出时，使用以下命令。

在项目根目录启动 LangGraph 本地 API 服务（默认端口 `2024`）：

```bash
uv run --locked --extra dev langgraph dev --no-browser --allow-blocking
```

Windows PowerShell 若出现控制台 GBK 编码错误，先执行 `$env:PYTHONUTF8 = "1"` 再启动服务。

然后在另一个终端启动星图工作台：

```bash
cd frontend
npm ci
npm run dev
```

打开 [http://127.0.0.1:5173](http://127.0.0.1:5173)，在真实会话中输入研究问题。Vite 默认把 `/api` 请求转发到 `http://127.0.0.1:2024`；后端地址调整方式见 [前端说明](frontend/README.md)。模型和搜索凭据只需配置在项目根目录的 `.env` 中。

只浏览界面时，可以独立启动前端并点击 **全流程演示**，查看澄清、并行检索与报告生成的模拟流程；演示不会调用模型或搜索服务。

或在代码中直接调用端到端图（图内含并行 async 节点，用 `ainvoke`）：

```python
import asyncio
from dotenv import load_dotenv

load_dotenv()
from deep_research.research_agent_full import agent

async def main():
    result = await agent.ainvoke({
        "messages": [{"role": "user", "content": "对比 2025 年主流开源大模型的长上下文能力"}]
    })
    print(result["final_report"])

asyncio.run(main())
```

### 可选的独立研究 Worker

在后端 `.env` 中设置 `ATLAS_RESEARCH_WORKERS=external`，重启 API 服务，并在同一项目目录用相同的受理库路径和后端模型配置启动一个或多个 Worker 进程。

```bash
uv run --locked python -m deep_research.research_worker
```

每个 Worker 同时处理一项任务，所有 Worker 共享 `ATLAS_RESEARCH_WORKER_CONCURRENCY` 配额（默认 3）。LangGraph 服务继续负责协调、检查点与写作。持久化路径及中断恢复边界见[独立研究 Worker](docs/maintenance.md#独立研究-worker)。

---

## 测试

```bash
uv run --locked --extra dev pytest
```

## 开发与维护

[OpenSpec 行为规范](openspec/README.md)按能力列出当前要求、验收场景和测试入口。变更与校验流程见 [AGENTS.md](AGENTS.md)。

- [本地开发与维护](docs/maintenance.md)：配置、网关兼容、重试与评估排障。
- [架构约定](docs/architecture-decisions.md)：Skills 加载、证据过滤、失败信号和评估边界。
- [任务恢复与报告审核验收](docs/super-agent-verification.md)记录受控中断、真实模型对照、补证修订及独立 Worker 的验证结果。
- [Skill 持续优化](docs/skill-evolution.md)：证据诊断、候选修订、配对验证、成本记录与显式晋升／回退。
- [历史评估记录](docs/evaluation-history.md)：提示词与摘要器调整的实验依据及局限。
