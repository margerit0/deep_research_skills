# 本地开发与维护

## 工作台无法发送研究请求

页面提示「浏览器暂时无法保存本地会话」时，先区分提示中的「本地存储空间不足」与「本地存储不可用」。工作台必须成功保存请求身份后才能发送，不能通过跳过保存来解除禁用。

较大的完整会话记录会自动无损压缩，已有 JSON 在成功保存时转换，历史报告、事件、提交和恢复标识均保留。更新前端后重新打开页面；若提示仍在，允许此站点保存数据后点击「重新保存」，成功后再显式发送。重新保存不启动研究。压缩后仍超过容量时继续保留页面内的内容并阻止新执行，保存失败期间刷新可能丢失尚未持久化的草稿。

本地存储 key 仍为 `atlas-workspace:v1`。较小记录保持原 JSON，较大记录使用 `storageFormat: lz-utf16-v1` 和 `data` 字段；读取必须先解压再执行原结构校验。回滚旧前端前须用新版本解压成原 JSON 并成功保存，容量不足时不能直接回滚格式。不要将清空站点数据作为此问题的常规修复，浏览器内的历史和请求身份也在其中。

## 交互提案预研

受理和持久化可用时默认声明能力。设置 `ATLAS_SCOPING_PROPOSAL_ENABLED=false` 后重启可撤下新研究的能力声明，已受理的操作继续由兼容处理器校验。

每版按需进行至多两轮预研、四个不同查询，每查询最多三条结果，最多两份正文。单份材料最多 4,000 字符，合计 16,000 字符，最多三次模型决策。检索、校验、逐跳直读和退避共享 300 秒，排除模型及用户等待。检索沿用 Tavily 环境配置，直读只允许经核验的公网地址。单次操作含首次最多六次，鉴权、越界和无效结果直接停止。图谱中可核对实际查询和读取记录。

遇到提案生成故障时保留原问题、上一版和修改，点击「重新生成提案」显式重试。刷新只回读。预研节点执行中断后显式恢复可能重新产生尚未写入检查点的检索费用。确认后的简报恢复直接使用已确认范围。

按功能查阅 [OpenSpec 行为规范和测试入口](../openspec/README.md)。本文保留运行命令、环境配置和排障记录。

## Skill 优化入口

新增 `python -m scripts.research_agent.skill_evolution --help`，使用独立实验目录保存不可变 manifest、失败尝试、诊断、候选 diff 与报告，复用既有配置归档；详见 [操作说明](skill-evolution.md)。帮助／纯数据路径不导入研究图，真实诊断、生成与评估需显式 `--allow-external`。本轮仅做确定性检查，生产 Skill、模型和凭据配置不变；不要把未知费用或缺失评分补零。

本文按当前 `src/deep_research/` 实现整理。历史排障记录中的旧包名、旧目录、配额状态和待办不作为当前开发指令。架构约定见 [架构决策](architecture-decisions.md)，历史实验见 [评估记录](evaluation-history.md)。

## 仓库材料管理

正式前端在 `frontend/`；新设计草稿放入已忽略的 `open_design/` 或 `.local/`，定稿后将需要的源码整合进正式前端。构建输出与浏览器测试报告继续由前端 `.gitignore` 排除。

2026-10-29 从当前版本移除 `ui-drafts/`、一次性设计迁移脚本 `frontend/scripts/import-design.mjs`，以及演示视频 v1/v2。清理前的完整快照为 Git 提交 `dac1870ec56e08603f3e93e58bb5a2e916a45456`；旧文件留在历史中，无需在主目录继续保存副本。例如：

```powershell
git show dac1870ec56e08603f3e93e58bb5a2e916a45456:ui-drafts/atlas-workspace/APPLE_IMPLEMENTATION.md
git ls-tree -r --name-only dac1870ec56e08603f3e93e58bb5a2e916a45456 -- product-video/2026-10-25-v1 product-video/2026-10-25-v2
```

当前 [演示视频](../product-video/README.md) 为 v7：53 秒，沿用 v6 的“Agent 自动进化”章节卡与镜头结构，先解释研究方法与评估的关系，再介绍 Skill 优化机制；重写原创配乐并修订转场；保留源码、批准记录与校验清单。v6、v4 和 v3 原交付包归档保留，其历史文字和版本来源字段不改写；当前说明置于包外。视频材料通过 `.gitattributes` 的 `linguist-documentation` 排除出语言统计，正式应用源码仍正常计入。旧版本的本地缓存继续忽略，不重新入库。

## 环境与入口

Graph 流程编辑器已接入正式编辑、发布与执行，见[实施交接](graph-canvas-editor-handoff.md)。契约模块不导入研究图或模型，修改类型／目录后运行 `uv run --locked --extra dev python -m scripts.export_workflow_contract`，再用 `--check` 核对生成物并运行两端契约测试。

流程表与受理表共用 `ATLAS_SUBMISSION_DB` 指定的数据库，默认 `.langgraph_api/atlas-submissions.sqlite3`。工作流 schema 为 2、受理 `user_version` 仍为 2；生产执行在受理事务中创建工作流绑定。备份使用 SQLite 一致性备份或停服后的完整副本，不能仅拷贝正在写入的主文件。追加迁移不改写已存在的受理和 run 身份。

后端重启后，在受理持久化环境受支持且流程存储就绪时，`/atlas/config` 声明 `workflow_editor_version: 1`；前端显示“流程管理”。发布和执行还需要已注册的生产工厂、编译器和节点实现；能力不足时明确拒绝，不静默换用内置图。`ATLAS_WORKFLOW_EDITOR_ENABLED=false` 可关闭管理能力，`ATLAS_WORKFLOW_EXECUTION_ENABLED=false` 可关闭新执行。操作说明见[流程编辑器](../frontend/docs/workflow-editor.md)。

在项目根目录执行：

```powershell
$env:PYTHONUTF8 = "1"
uv sync --locked --extra dev
uv run --locked --extra dev pytest
uv run --locked --extra dev langgraph dev --no-browser --allow-blocking
```

`--extra dev` 安装 `pyproject.toml` 中的 LangGraph CLI/API 等可选开发依赖；默认的 dev dependency group 主要提供 pytest，两者不是同一项配置。`--locked` 使用已提交的锁文件并检查其与项目配置一致。

单元测试自带导入阶段所需的默认模型配置，对模型和搜索调用使用测试替身，不依赖真实密钥。Qwen fallback 测试拦截当前 SDK 的原始响应调用，并验证空 `choices` 的重试与最终诊断。

开发依赖也包含 HTTPX 与 Requests 的 SOCKS 支持，用于当前进程通过 `HTTP_PROXY`、`HTTPS_PROXY` 或 `ALL_PROXY` 使用 SOCKS 代理的情况。HTTPX 需要 `socksio`，Tavily 使用的 Requests 需要 `PySocks`；这些依赖不改变代理地址或路由。

标准工作台的摘录审核发现证据不足时，可从原稿补充来源并重审。通过 `ATLAS_REPORT_SOURCE_ORIGINS` 配置允许的 HTTPS 来源站点，例如 `https://docs.python.org`。多个站点用逗号分隔。表单接受网页或 HTML 章节链接。后端读取并保存实际正文，将它绑定到此次审核恢复。

首次配置使用根目录 [.env.example](../.env.example) 创建本地 `.env`，填写模型角色和凭据。已有本地配置可以沿用。不要搬运旧虚拟环境；用当前项目的锁文件同步依赖。

### 独立研究 Worker

工作台后端设置 `ATLAS_RESEARCH_WORKERS=external` 后，研究任务写入受理库并在回执中显示排队状态。`ATLAS_RESEARCH_WORKER_CONCURRENCY` 设置同一个受理库的执行配额，默认 3。每个独立 Worker 进程同时执行一项任务。用同一工作目录、`ATLAS_SUBMISSION_DB` 路径和后端模型配置启动一个或多个 Worker。

```powershell
uv run --locked python -m deep_research.research_worker
```

独立 Worker 通过 SQLite 事务领取任务，续租期间占用配额。进程退出且租约过期后，已提交的结果仍可读回，已领取但没有回执的任务标为回执未知。后端继续负责原生 run、检查点与报告流程。

P0 / P1 的受控回归、线上对照和独立 Worker 中断复现见[合并验收记录](super-agent-verification.md)。

`langgraph.json` 从项目根目录读取 `.env`。自行编写 Python 入口时，必须在导入任何研究图模块之前调用 `load_dotenv()`，因为模型会在模块导入阶段实例化：

```python
from dotenv import load_dotenv

load_dotenv()
from deep_research.research_agent_full import agent
```

自建 React 界面可以连接 LangGraph API。模型、Tavily 和 LangSmith 凭据保留在后端环境中；前端配置只需提供后端地址。

## 星图工作台真实模式

当前代码保留安全核验诊断和显式启用的流式 JSON 策略；流式策略的完整业务验收尚未通过。2026-10-19 至 2026-10-21 的方案、结果和交接作为历史证据保留，统一见 [P1 实验归档](../frontend/docs/p1-experiments-2026-10.md)。下列日期记录中的“下一步”“最新入口”和未提交状态只描述当时情况，不构成当前开发任务。

2026-10-20 已执行下一批来源条件范围／分类单变量复验：十个离线 arm 没有取得有效选择或核验决定，两次新原生均在首轮澄清业务失败，交付 0/2。八十次模型 HTTP 尝试为 79 × 502、1 × 429，全部无 usage；搜索未触发，质量指标不可评价。实验选择提示已撤下，源码恢复进入本批时版本；本轮 227 项后端测试通过。失败、公开合成案例及新提示原文见[本轮结果](../frontend/docs/p1-selection-results-2026-10-20.md)，后续入口见[来源选择复验交接](../frontend/docs/handoff-after-p1-selection-2026-10-20.md)。本批所有 arm／原生身份已用；网关可用后只能另建有界批次，不能重跑旧入口。

2026-10-20 的历史交接见 [核验提示复验后交接](../frontend/docs/handoff-after-p1-review-2026-10-20.md)。本轮 12 个离线 arm 与两次新原生复验已全部结束，最终交付验收 1/2；新提示仍有误拒、误放行及无必要修订，已经撤下，工作区只保留安全诊断改进。最终代码 227 项后端测试通过，生产配置、P0 默认实录和历史原件不变。详见 [本轮结果](../frontend/docs/p1-review-results-2026-10-20.md)，不得复用本轮或旧批次身份。

2026-10-19 的 [P1 首批交接](../frontend/docs/handoff-after-p1-baseline-2026-10-19.md) 保留当时的未提交文件、已结束实验及后续建议；不作为当前窗口的续接任务。

2026-10-19 已按 [P1 方案](../frontend/docs/p1-deepseek-plan-2026-10-19.md)完成三次有界原生重复及两组固定候选稿 high／low 配对。原生业务完成 2/3、独立内容通过 0/3；高思考仍有误放行，低思考也出现不可靠拒绝理由，不能据此自动推广生产默认。P2 同步保留连接失败、429、HTTP 200 后 SDK 错误、实际 token 和完整消费耗时；生产代码、`.env`、旧证据和默认 P0 成功实录未变。最新结果与后续实验边界见 [P1 结果](../frontend/docs/p1-deepseek-results-2026-10-19.md)，本地入口 `.local/p1-deepseek-20261019/README.md`；原三次运行身份与配对 arm 已用，后续必须另建有界清单，不重跑旧身份。

2026-10-19 用户随后要求将已通过 P0 的 DeepSeek 实录设为默认演示，该前端接入及会话隔离检查已完成，旧模拟和历史实录保留。P0 后端已提交为 `fae0c67`；前端接入与新交接在后续提交中。当时的后续任务见 [P1 与后续任务交接](../frontend/docs/handoff-p1-after-deepseek-replay-2026-10-19.md)，不要再按旧交接重做 P0 或新实录接入。下文源码／保护哈希相同的结论对应当时验收快照，此后授权的前端改动另有测试及保护记录。

2026-10-19 收尾复核确认：2026-10-17 的 DeepSeek `af` 原生流程已通过本次固定场景 P0，541 汉字报告的 16 条断言独立核对通过，当前源码与验收快照一致。完整证据清单已补齐至 33 次实验，436 个受保护文件未变。最终实验为模型直连、high 写作／32000、high 核验／128000；这些仍是隔离入口覆盖，普通后端不会自动继承。一次通过不证明重复运行稳定性，后续安排以 [验收记录](../frontend/docs/verification.md) 首节为准，旧交接中的未完成状态保留作历史。

2026-10-17 的 P0 续验增加逐条来源位置校验，以及不读取候选稿的来源条件选择；实质适用／安全／适配前提与其他条件分开，避免被支持声明或数值挤掉。来源选择和两稿核验共用四次读取预算，条件选择在同一写作节点内复用。短报告在来源正文之后再次明确篇幅和取舍要求。真实实验按用户要求将模型客户端改为直连，保留原 DeepSeek、网关、凭据与 TLS；搜索配置独立。实验中的思考和核验 token 覆盖只由隔离入口绑定，不写入生产 `.env` 或原有配置归档。实际结果与复现入口见 [P0 续验记录](../frontend/docs/p0-fact-fidelity-results-2026-10-17.md)，不能将原文定位或模型 `passed=true` 单独视为内容验收通过。

2026-10-15 的 [Kimi 约束修复](../frontend/docs/kimi-fixes-2026-10-15.md) 为委派保留原始要求、真实预加载指定 Skills，并在摘要前执行精确 URL 范围。直接读取指定页面带独立来源标记；摘要支持结构化流式，失败时保留有界原文与安全诊断。写作日志不再因研究 SSE 的空游标记录而提前回读。新要求字段已纳入恢复校验，旧检查点摘要仍兼容；生产 `.env` 与共享结构化 / Qwen fallback 文件保持原样。真实各轮结果以新验收记录为准，不覆盖旧记录。

2026-10-14 的计划 3 已接入最终报告正文流式。独立 `report_streaming.py` 仅发送正文，按约 150 毫秒或 2048 字符合并；明确区分至多三次生成尝试，SDK 重试另计，模型完成不等于业务成功。取消执行时关闭模型流、保留已提交草稿并传播取消信号，不重新生成。正文日志默认与研究事件库同目录，名为 `atlas-report-events.sqlite3`，可设 `ATLAS_REPORT_EVENT_DB`；应与其余恢复数据库一并保留。API 与前端分别使用 `report_events_version`、`report_event_replay_version`、`atlas.report_event` 和 `/report-events`，见 [实施说明](../frontend/docs/report-streaming-plan.md)。

2026-10-14 的新建 Kimi 研究已完成两次提交 / 两个 run，业务为 `succeeded/complete`，报告 1610 字符、3 条来源、103 条正文事件；检查点与刷新回读一致，完整首段截图早于写作结束 29.436 秒。六角色使用同一 Kimi、原网关 / 凭据和显式 SOCKS5 `127.0.0.1:55430`。实际 Skills 加载、严格两页检索及部分报告表述未通过全部场景要求；首段截图上的瞬时日志回读提示原因未确认。结果与独立失败轮的证据见 [最新验收](../frontend/docs/verification.md)。

此前 Kimi 曾从原写作检查点恢复：原两次提交 / 两个 run 加一个写作恢复，共三个 run，业务为部分完成。原研究笔记、8 条来源、失败、配置和部分报告均保留。这次历史恢复与新建成功研究有各自身份，不合并运行次数或改写原状态。生产 `.env`、TLS、共享 limiter 和结构化 fallback 保持不变。

2026-10-11 的计划 2 已支持按次模型 / Skills。前端从现有六角色配置的去重目录选择各角色模型，发送后锁定一轮研究；澄清、提交重试、恢复和历史都沿用受理快照。`run_configuration.py` 通过执行作用域和模型缓存隔离请求，网页摘要线程复制上下文，共享限流器及 Qwen `/no_think` 路径保留。旧独立图、评估和不支持选择的后端继续使用默认调用。

新配置归档默认是受理库同目录的 `atlas-configs.sqlite3`，可用 `ATLAS_CONFIG_DB` 改路径，必须与受理、事件和原生检查点一起备份。归档包含原网关、模型参数、凭据环境变量名和 Skills 正文修订，不含密钥值；前端只看到公开快照与修订 ID。重启后默认模型 / Skills 内容变化不覆盖历史。旧修订的网关仍需可访问，密钥仍从本地 `.env` 加载；不要删除归档后期待恢复旧研究。

Skills 自动模式固定当时全部可用正文；手选是允许自动加载的集合，空集合禁止全部。系统提示词目录和 `load_skill` 均按快照过滤，界面单独显示实际成功加载记录。完整定义见接口文档的“按次配置扩展”。

2026-10-13 的后续真实复测已将澄清观察放宽到 600 秒，并试验每种模型请求最多 5 次、3 / 6 / 12 / 24 秒退避。GLM 两轮均确认 `failed/brief`。按用户要求，同网关 / 同密钥的隔离进程将六角色换为 `moonshotai/kimi-k3`，取得 231 字简报、30 条研究事件、1 份笔记及 8 条来源；1950 秒后端保护期限到达时仍为 `running/writing`、报告为空，不能记作完整交付或业务失败。连接提前关闭及 TLS EOF 与证书校验失败分别记录。上述模型切换和退避仅用于隔离实验，生产 `.env`、TLS、`NO_PROXY=*`、共享 limiter 与结构化 fallback 保持原配置。详见 [最新验收记录](../frontend/docs/verification.md)。

2026-10-14 完成 GLM / Kimi 离线实录回放与证据包整理。回放不创建执行、不修改本地会话，不等同于在线报告流式；下载包包含安全对话、检查点、笔记、来源、研究事件、HTTP 尝试、退避及逐文件校验清单。临时浏览器材料的缺失和 API / 浏览器快照差异单独记录，不能仅凭回放画面推断真实完整验收通过。使用方法与数据边界见 [真实记录回放](../frontend/docs/recorded-runs.md)。

独立前端已接入 `research_agent_full`，启动方式见 [frontend/README.md](../frontend/README.md)，接口定义见 [backend-contract.md](../frontend/docs/backend-contract.md)。自定义 HTTP app 提供配置、事件回放，以及 1B 的 `/atlas/threads/{thread_id}/submissions/{turn_id}` 受理 / 对账和 `/recoveries/{attempt_id}` 恢复入口。配置只返回实际构造的六个模型角色及能力，事件与回执不包含密钥、提供商 URL 或原始异常。运行、检查点及 SSE 仍由 LangGraph 管理。

前端默认用 Vite 的 `/api` 转发访问 2024 端口。它不读取根目录后端 `.env`，也不把本地模拟模型菜单的选择传给后端。调整后端模型、凭据或 Skills 文件后要重启服务，让导入时快照生效。`--allow-blocking` 与现有同步研究工具保持兼容；不要借此认为整个图是同步运行的。

若要求模型、搜索和追踪请求直连，在后端启动终端设置 `$env:NO_PROXY = '*'`，并按需要在本地 `.env` 保存 `NO_PROXY=*`。请求超时或证书错误时，应分别验证代理路径、直连路径与证书信任；不要把一个最小请求的成功当成完整研究成功。

一次 LangGraph run 的 `success` 只表示图执行正常返回；澄清等待、研究失败、部分完成都可能正常返回。前端必须依据 `research_status` 及 `active_research_id` / `active_turn_id` / `report_research_id` 判断结果。后端已在新研究入口重置累积字段；不要从客户端仅用 `notes=[]` 假定能够清空带加法 reducer 的状态。

回归分三层：`pytest` 的图和模型替身、前端的 HTTP / SSE 替身、原生 API 服务配合模型 / 搜索替身。普通 API 替身由 `tests/atlas_fixture_server.py` 读取 `tests/atlas-langgraph.json` 启动，不加载生产 `.env`；它在导入前设置环境，并向同版本的原生 `run_server` 明确传入 `disable_persistence=True`，工作目录固定在 `.local/atlas-api-fixture/case-*`。恢复验收另用 `frontend/tests/recovery-api.spec.ts`，在 `.local/atlas-recovery-api/case-*` 建立专属配置和持久化目录，在工具内部停止并重启自己的后端。真实模型联调必须显式启用 `ATLAS_LIVE=1`，同时检查业务状态、正文、来源及 run 数量。步骤和结果见 [前端验收记录](../frontend/docs/verification.md)。

研究员进度通过原生 `custom` SSE 发送。`research_events_version: 1` 和可选 `research_event_replay_version: 1` 分别表示实时事件与持久日志回放，更新代码后要重启服务。`research_events.py` 在父研究节点建立独立记录器，捕获委派、研究模型、工具、压缩和任务终态；安全事件在发送前同步提交 SQLite，子流程返回后仍写入父图检查点。不收集原始模型推理或工具正文，观察者或存储故障不会让研究失败。

默认日志为 `.langgraph_api/atlas-events.sqlite3`；后端 `ATLAS_EVENT_DB` 可改路径，`ATLAS_EVENT_RETENTION_DAYS` 默认 30，合法范围 1–3650。不要清除日志目录后期待补回旧事件。保留期按最后写入计算，过期正文在开始捕获或回读时清理，过期标记再保留一个保留期。普通非持久化测试未显式配置路径时不启用日志；独立图和评估没有原生 thread / run 身份时也不写事件库。

排查时分别核对事件流、事件日志和业务状态。SSE 关闭或日志 `sealed` 都不表示研究成功；已提交的日志在进程停止后仍可分页读取，最终结果仍核对 run 和 checkpoint。后端可能保留旧 `running` 状态但没有续跑，旧捕获过程的非终态任务会标为“完成状态未确认”。浏览器将事件和恢复位置一起保存，存储失败不推进位置；重连、聚焦与网络恢复只读，不增加 run。

事件回放只读取记录。[执行恢复](../openspec/specs/submission-recovery/spec.md)需核对原受理和检查点。澄清、简报和写作可以在验证通过后继续，写作恢复不会重跑已有检索与压缩。`supervisor_subgraph` 还需验证首轮委派记录，沿用已确认成果，不重发回执未知的任务。旧研究缺少委派记录时应保留成果另建研究。

1B 默认受理库为 `.langgraph_api/atlas-submissions.sqlite3`，`ATLAS_SUBMISSION_DB` 非空时可改路径。受理记录不随事件保留期删除；原文、内容摘要、run / attempt 身份与终态位置均属于本地后端数据。备份或移动服务时保留受理库、原生 `.langgraph_api` 和事件库；缺少任一执行依据时不猜测请求未发生。

`atlas_runtime.py` 将私有运行时依赖集中到版本适配层，仅启用已经验收的 LangGraph 1.1.3 / API 0.8.7 / inmem 0.28.1 / checkpoint 4.1.0。它为原生持久化对象安装串行同步写入，在受理、节点调用和确认终态前设置刷盘边界，不修改安装目录中的包文件。升级依赖后先重跑故障测试，再更新版本支持；不要仅删除版本限制。`ATLAS_SUBMISSIONS_ENABLED=false` 可关闭新能力；旧提交仍按旧协议回读。

M4 修正原生回读：为状态／历史临时构造的 JSON saver 只共享主 saver 的存储，不注册、加载或刷写同名文件；JSON 视图只保留 reducer 需要的 `Overwrite` 指令，不放开其它类型解码。轮询最新状态可能看到待提交的写入；只有按相同 checkpoint ID 独立读到同一尝试的终态，才把该位置持久化到回执。无需迁移、重放或修补旧检查点。

`test_submission_journal.py` 验证并发固定身份、旧进程阻止执行、检查点归属 / 输入摘要、终态位置及迁移。`live-submissions.spec.ts` 验证响应丢失、重试、冲突、恢复记录落盘、结果隔离和成果保留。`submission-api.spec.ts` 在 `.local/atlas-submission-api/case-*` 启动专属原生后端，立即在受理、模型或工具内部停止进程，检查实际 run 列表与持久工具计数；不等待十秒后台刷盘，不读取生产 `.env`。普通 API、1A、1B 的默认专用端口和复现命令均见接口文档。

2026-10-10 用户确认当前网关问题由供应商后续修复，要求跳过连接排障并继续事件图谱开发。保持指定模型、地址、本地密钥与 `NO_PROXY=*`，未关闭 TLS 校验。供应商恢复前，替身验收不能代表完整真实研究已通过。

## 已发布工作流（M3）

正式入口为 `research_workflow`，在 `langgraph.json` 使用 `deep_research.workflow_runtime:graph` 注册。更新后重启后端；`/atlas/config` 只有实际工厂、节点实现和锁定运行时就绪时才声明执行及父事件能力。流程 JSON 不替代实现代码，不能为恢复旧版本换用最新图。

流程、修订、thread 绑定、逐提交绑定副本和父事件共用受理 SQLite。工作流迁移为 `workflow_schema.version=2`，原受理 `user_version=2` 不变。父事件随受理记录保留，不受 `ATLAS_EVENT_RETENTION_DAYS` 清理；备份时保留受理库、配置归档、原生持久化和其他事件库整套数据。

受理前解析模型／Skills 归档，随后同一连接事务固定流程、配置快照和 run 身份。不要在 `WorkflowStore.accept()` 内调用另开连接的 Journal／Store 方法。恢复摘要仅在字段存在时纳入 `workflow_binding/organized_notes`，旧摘要样本已有固定回归。

编译器只对业务结果选择定义后继，不能同时保留旧 `Command.goto` 和正常静态边。计划优化同步替换简报与协调消息；材料整理仅写独立字段，显式空结果失败，不能静默回退。

原生回归使用生产工厂和模型／搜索替身；`ATLAS_WORKFLOW_M3_API=1` 将用例隔离在 `.local/graph-canvas-m3/`。`ATLAS_WORKFLOW_M4_PERF=1` 启用 30 节点本地 HTTP 校验／发布基准和浏览器拖动基准，使用 `.local/graph-canvas-m4/` 单独留存证据。旧完整图回归也自动隔离存储路径。见 [M3 记录](graph-canvas-editor-m3-results.md)与 [M4 记录](graph-canvas-editor-m4-results.md)。

## 结构化输出与网关兼容

后端 `.env` 的 `ATLAS_MODEL_CATALOG` 可配置额外模型数组，每项包含 `model`、`provider`、`base_url`、`key_env` 和可选 `max_tokens`、`reasoning_effort`。凭据放在 `key_env` 指定的独立后端环境变量中，缺少凭据的条目不会出现在工作台。新增模型保留六个角色的默认值，在新研究的模型下拉框中按次选择。修改后需重启后端；不要中断正在执行的研究。

使用 `openai`、`openai-responses` 或 `xai` 的 Grok 模型默认发送 `xhigh`。模型名以 `grok-` 开头即可识别，忽略大小写和命名空间前缀。研究和评估角色优先读取 `{ROLE}_REASONING_EFFORT`，其次读取 `LLM_REASONING_EFFORT`。额外模型只读取目录项的 `reasoning_effort`。两种来源都允许显式覆盖默认值，可选 `none`、`minimal`、`low`、`medium`、`high`、`xhigh`。其他模型未配置时仍省略该参数。

Responses 请求发送 `reasoning.effort`，Chat Completions 请求发送 `reasoning_effort`。重启后端并刷新目录后，新研究使用新修订，也可手选分角色平衡预设。生效强度随修订固定，重试、结构化纠正、兼容读取和恢复继续使用原值。未配置强度的旧任务仍省略该参数。网关拒绝参数时按原规则报告，不自动降低强度。

`provider="openai-responses"` 强制通过 Responses API 调用；启动、按次选择、结构化输出、JSON 兼容和归档恢复均保留协议。网关根地址通常对应 `/v1` API base URL。目录只公开修订和描述，凭据不进入规范、前端或模型归档。恢复旧任务时保留原凭据变量和归档库；缺少原凭据会在请求前拒绝恢复，不能使用其他网关的全局凭据。

部分兼容网关在 Responses 路由返回 Chat Completions 形状的 JSON/SSE。显式 Responses 客户端会转换完整的文本、工具调用和用量，流式正文继续增量输出；请求仍发往 Responses。正常的 Responses 响应透传，未正常结束的兼容流会报错并按原预算处理。

2026-10-20 增加显式的流式 JSON 对象策略：共享 helper 可传 `strategy="json_object"`，或在模型构造 metadata 中设置 `structured_output_strategy: json_object`。默认仍为原生优先；普通配置和 `.env` 没有自动切换。新路径复用已有客户端的连接、超时、SDK 重试和共享限流，确认 `stop` / `[DONE]` 后做原 schema 校验，不修复无效流为成功。网页摘要仅显式选择时接入此路径，Qwen `/no_think`、空 choices 两次上限及诊断保留。两份固定简报真实读取 2/2 通过，完整原生样本因隔离遥测重复导入错误为 0/1，不能视为完整接入已验收；240 项后端测试和两个包装修复离线测试通过。新入口见 [JSON 流读取交接](../frontend/docs/handoff-after-glm-jsonstream-2026-10-20.md)，旧身份不可重跑。

Scoping 节点和 LangSmith 结构化评估器复用 [structured_output_fallback.py](../src/deep_research/structured_output_fallback.py)。新增评估器应调用共享 helper，避免独立实现一套 `with_structured_output()` 路径。

Grok 预研通过 OpenAI 兼容的 Chat Completions 接口读取结构化文本流。正常结束的单条助手文本允许缺少 `role` 或返回 `null`。程序必须收到 `finish_reason=stop` 和 `[DONE]`，并按原提案规则校验内容。其他角色、拒答、工具调用和截断输出都不能作为提案。可恢复的断流只重读本次请求，不要求模型改写提案字段。

预研首次使用 `json_schema`。若收到 HTTP 504，退避后在同一网关上改用 `json_object`，继续携带完整 schema 和已有材料。该选择只影响当前决策，所有读取合计最多 6 次，内容纠正最多 2 次。可从活动日志核对 HTTP 状态和尝试次数。启用追踪时，查看 `Grok Scoping` 的 `response_format`。如果仍连续出现 504，请根据请求时间排查网关及其上游超时。延长本机读取窗口无法撤回网关已经返回的错误。

当前 helper 对符合其判定条件的 Qwen 模型使用 `/no_think` JSON 路径，经 OpenAI SDK 的 `with_raw_response.create()` 读取原始响应，再由项目代码检查 `choices`、提取 JSON、执行 schema 校验和有限重试。保留这一层的诊断信息；不要把空 `choices` 当成有效结果。不同网关对 `enable_thinking` 的支持不同，替换模型或端点时需要验证相应路径。

2026 年 5 月的一次 403 故障由特定网关对旧 urllib 客户端签名的拦截造成，后来更换了 transport。该记录说明排障应对比请求头、响应状态和客户端行为，不能把所有 403 都归因于同一个原因。后续的 `KeyError('research_brief')` 也可能只是上游失败后缺少输出的连带结果。

网页摘要默认由 [utils.py](../src/deep_research/utils.py) 使用 `method="function_calling"`。如果网关强制调用摘要工具时返回普通文本或反复截断，可以在后端设置 `SUMMARIZATION_STRUCTURED_OUTPUT_STRATEGY=json_object`，启用共享的流式 JSON 校验。该选择会随摘要模型修订归档并用于恢复。研究覆盖率下降时应检查摘要阶段日志。

## 重试、并发与失败输出

使用 `openai-responses` 调用 `deepseek-v4.1-flash-1017` 时，默认连接超时为 10 秒，连续 240 秒未读到数据触发读取超时，写入和连接池等待各 60 秒。正常持续生成可以超过 240 秒。研究员压缩正文开始前，若最近 8192 个推理摘要字符按不超过 2048 个字符的周期精确重复，活动日志会将本次读取记为 `incomplete`，并在原有四次请求额度内退避重试。仅重读同一批材料，保留选定的输出额度和思考强度。该检查依赖网关提供摘要增量，不检测正文或工具调用。重载后端后新请求生效。

运行图谱和节点检查器通过 `atlas.activity_event` 展示模型／工具正在调用、重试轮次及实际退避等待。首次请求是第 1 次；第 1 轮重试对应第 2 次请求。研究轮次、受理恢复和报告修订另行计数。已配置的压缩模型 LangChain 重试会逐次观察；SDK 内部未公开的重试不推算。

活动日志默认为研究事件库同目录的 `atlas-activity-events.sqlite3`，沿用 `ATLAS_EVENT_DB` 的目录及 `ATLAS_EVENT_RETENTION_DAYS`。升级后重启后端并刷新前端，核对 `/atlas/config` 中的 `activity_events_version` 和可选 `activity_event_replay_version`。`/activity-events` 分页回读不启动执行；最后一条调用事件、SSE 结束和日志关闭均不证明业务完成。记录有缺口、旧捕获或执行已结束时保留历史并停止展示正在调用，不自动重跑。排查长等待时分别核对调用状态、原生 run 和终态检查点。

- Tavily 的自定义 `tavily.errors.TimeoutError` 与 Python 内建 `TimeoutError`、`requests.exceptions.Timeout` 不同，修改重试逻辑时要核对实际异常类型。
- 研究工具每次独立调用遇到超时、断流、临时网络故障或服务端临时错误时，首次请求后最多重试 5 次，共 6 次，依次等待 1、2、4、8、16 秒。每条 Tavily 查询、指定页面核验、正文直读和报告补证各自计数，复合工具不会再从外层重跑。工具事件按逻辑调用记录。鉴权、配额、参数和来源限制错误立即停止。只有 `site:` 或 URL 的查询不会发送给 Tavily。已派发或回执未知的研究任务按原身份对账。
- 澄清和研究简报每次模型决策最多发 6 次请求（含首次），传输重试、兼容回退、结构纠正和业务纠正共享上限。完整输出的结构及业务错误合计最多反馈纠正两次，Qwen 特定空选择最多尝试两次。纠正请求保留原任务和已有材料，将受信任的完整字段路径、错误类型和具体修正要求交给模型。例如候选简介超长时反馈 `objects.0.candidates.1.description`、`string_too_long` 和 500 字符上限；未知来源、候选选择或收束错误反馈对应业务原因。原生解析器的结构化原因也进入反馈；JSON 解析异常有可核验位置时给出行列。反馈不包含原始错误载荷、无效响应、未知字段名或未知异常文字，成功检索不会因模型纠正而重复。重试失败不会自动重新启动研究。
- Scoping 的首次及纠正请求还在文本中提供完整 JSON schema，避免兼容网关没有实际约束字段时让模型猜测结构。每轮最多反馈 64 项安全诊断，第二次纠正保留第一次的要求；完整 schema 始终保留。无效字段不会被程序自动改名或补造后接受。更新共享 helper 后需让后端加载新代码；旧研究不会自动重跑。
- Grok 的 HTTP 读取超时为 240 秒，连接超时单独为 10 秒，发送与连接池等待保留 60 秒。启动、按次模型选择、恢复及配置模型的 JSON 兼容读取使用同一设置；这不是整个研究的总时限。修改后重启后端，使已有模型缓存重新构造。其他 Grok 流式模型读取默认最多发 4 次（含首次），SDK 不额外叠加重试。报告写作与修订共享 4 次生成尝试。审核最多 4 个逻辑步骤，每步最多 3 次应用层请求（含首次、传输重试和格式纠正），整轮最多 12 次请求，格式纠正最多 1 次。成功步骤直接复用，前序重试不挤占后序步骤额度。
- 报告候选稿已生成但审核请求失败或预算耗尽时，业务保持 `partial`。工作台区分“报告审核未通过”和“报告已生成，审核暂未完成”。后者在原检查点、配置、任务及候选稿哈希校验通过时显示“重试审核”；既有 `ReportReviewBudgetError` 记录也适用。显式重审使用保存的稿件及新的审核额度，刷新只对账，不重复检索、压缩或写作。真实网关是否能在额度内恢复仍须按实际日志判断。
- Tavily 调用点的重试、评估整案重试、压缩与最终报告模型的重试处在不同层。调参时核算整体尝试次数与成本，避免叠加出过大的重试量。
- `AGENT_RPM` 在单个进程中由 researcher、网页摘要和 compression 共享。评估的 example 并发与 judge 并发另行控制；降低一个参数不代表另一个也降低。
- 无有效搜索结果或压缩输出为空时，研究员返回以 `## 研究未完成` 开头的标记。界面应展示失败状态，而不是把该文本当成成功报告。
- 完整图排除思考工具输出和失败标记，保留并行研究中的成功结果。没有有效笔记时，只有记录了 `compression_failed` 且写作预算内仍有非空来源原文，才能从原文继续写作。写作失败返回 `partial` 并保留已有笔记及来源。
- 本地进程异常结束后，远端追踪的状态可能滞后。排障同时检查本地进程、日志和远端记录。

## 评估明细必须可回读

当前 Scoping 评估器与回读脚本使用以下约定：

| 数据           | Feedback 字段                  |
| -------------- | ------------------------------ |
| 数值评分       | `score`                        |
| 文本摘要或理由 | `comment`                      |
| 逐项结构化明细 | `value.individual_evaluations` |

历史文档曾推荐把明细写入 `metadata`，该建议后来被纠正；当时 `extra` 路径也没有保存所需数据。维护这里时以 [写入实现](../scripts/scoping/run_scoping_eval.py) 和 [回读实现](../scripts/scoping/fetch_last_eval.py) 为准，并验证写入后能读回。

`error_handling="log"` 允许批量评估在部分调用失败后继续，因此退出码为 0 或打印“评估已完成”不能证明每条用例都有有效评分。应核对用例数量、agent 错误、缺失 feedback，以及各项明细；缺失评分与真实零分应分开统计。

运行方法见 [评估操作手册](evaluation.md)。真实评估会调用模型、搜索服务和 LangSmith，先用 `--limit 1 --max-concurrency 1` 检查改动路径，再按需要扩大。对照实验使用明确的 `--project-name` 回读，记录模型、judge、数据集版本及失败数量。

## 研究阶段的模型读取

兼容 OpenAI 的主管决策、研究员与压缩每次读取至多四次请求，关闭这些角色的 SDK 自动重试。临时故障按指数退避和抖动等待，鉴权、参数和配额错误立即停止。预研、报告和审核仍有独立预算。更新后需在无运行任务时重载后端。

托管任务每次取得有效搜索结果后保存进度。读取持续中断时，等待同批任务提交回执后，在任务收件箱选择「恢复此任务」继续原决策或压缩，或选择「用已有材料继续」。后者将已有搜索结果送入压缩，压缩已中断则保留可用原文，无来源则跳过并标记缺口。后续主管仍可按缺口安排新任务。旧版无进度的失败回执和回执未知的任务不会自动重跑。

## 报告证据和重审

写作和审核各次原文选择最多 48000 字符。超出时优先指定章节与直读来源，按任务笔记、研究主题、域名与文档路径分配连续摘录，独立选取决策前提。断言核对再优先选入候选稿实际引用的已采集页面，用相邻引用文字定位相关片段。文档路径只影响排序。来源进入窗口不能证明断言已通过核验。排查时区分归档来源数、可见摘录和已通过的断言锚点。

断言审核先保留已选的引用、指定章节和直读来源，再借用普通未引用来源的预算，向两侧各查找最多 200 字符内的行边界，并尽量合并同一存档中与写作重叠的连续区间。还有空间时，优先补全缺口小的引用页面，每页额外补全最多 2000 字符。引用过多、单行过长或两处摘录相距较远时，仍可能看不到完整依据。核对时按 URL、正文哈希和字符区间定位，不能沿用另一次选段的行号。修订需核对计量周期、比较基线，以及建议的触发条件和决策对象。

用户未指定篇幅和详略时，写作提示建议正文 1500–2500 汉字，简单问题可更短。用户明确的长度要求优先。审核 JSON 无法解析时最多纠正一次，仍失败会保留材料。对于已有候选稿，更新后端并刷新受理状态，回执允许时使用「重试审核」。这会创建新的审核运行并可能产生模型费用，刷新本身不会调用模型。

## 摘要和决策开销

每批先复用缓存并处理短文和低相关命中。指定页面直读优先，其他待摘要网页按得分最多选两条，其余记为原文直用，保留原始证据和检索顺序。这个限制约束单批选页数，进程并发和等待时间仍独立生效。同一研究任务复用成功查询时忽略首尾空白和显式默认值（`max_results=3`、`topic=general`），保留不同参数与不同查询。压缩只读取一次完全相同的结果，原始回执仍保留。

兼容模型的普通工具调用摘要在剩余时间允许时可以重试一次。兼容 JSON、Grok、Qwen 路径沿用各自读取策略，外层不叠加重试。配置 `AGENT_RPM` 时，共享限流器优先放行等待中的研究员决策和压缩，摘要排队超时后放弃。60 秒等待上限仅用于同批网页处理，研究员最终压缩独立按模型读取规则执行。

摘要每进程默认并发 3（`ATLAS_SUMMARY_CONCURRENCY`，1–12），同批页面共用 60 秒等待时间（`ATLAS_SUMMARY_TIMEOUT_SECONDS`，1–300）。首次提交可在批次开头的 10% 时间内等待队列空位，最多共享 5 秒，计入原时限。重试不再等待空位。队列持续满载或超时保留有界原文。在途同步请求可能继续占用工作线程，迟到结果不会进入缓存。进程内按模型修订、URL、正文哈希最多复用 256 条成功摘要。1200 字符以内的原文及相关性得分低于 0.25 的普通命中直接使用有界原文。研究员每轮决策的搜索材料上限为 24000 字符，压缩与证据不受该摘录影响。

后端已配置 xhigh 的模型可在模型菜单选择「分角色平衡」预设。它只调整选中的 xhigh 修订，预研、研究员和压缩用 medium，摘要用 low，主管和报告用 high。使用前确认网关支持所选强度。未选预设时保持原配置和归档修订。
