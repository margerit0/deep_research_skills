# 问题与执行计划验收记录

实施与验证窗口：2026-12-30 至 2026-12-31，Asia/Shanghai（UTC+08:00）。在基线 `10c875e` 及已有 13 项实现上继续，原实现差异备份位于 `.local/question-plan-offline-verification/pre-existing-implementation.diff`。主体离线实现指纹为 `bb22a89d34886b14ac96cc94bd6ceb80beff382b11dac685936f16d027e9e821`。补齐研究员实际外发文本审计并纳入专项脚本后，实跑构建为 `2cc69d766b8d79eef13fa04a9c681e6fa15f306b31c36efa427f3633e248d302`。实跑后修复预算绑定与脚本缺字段诊断，当前构建为 `5238b9f83676aa6b0832831be8bcaac3dd1068a504122b51afdfebc6a95a80d0`，**未再次真实执行**。各指纹按共用清单和源码字节计算。

首次真实失败 `5431ce78` 未改动或继续执行。原 `acceptance-record.md` 的 SHA-256 为 `8a2015311a4455adc75eae97e2314204333ee0abc1237df7a84f5393188558b3`，结束时再次核对。

## 修复前反例

公开合成夹具 `tests/question_plan_fixtures.py` 通过实际 `checked_schema`、提案校验、确认快照、主管准入、任务库及研究员图，不读取私人任务库。

命令：`uv run --locked --extra dev pytest tests/test_research_scope_closure.py -k t35_t36_merged -q --tb=short`。首次结果 **2 failed**，日志 `.local/question-plan-offline-verification/t35-t36-before.txt`。

- T35：三个不同目标仅给方向 ID，准入三项。研究员实际收到同一个比较主题，丢失各自取证重点；不是只有标题或任务 ID 的差异。
- T36：相同目标增加描述性维度，两项在准入时被 `duplicate_plan` 误拒，只准入一项。

## 实施与离线核对

预研在已有决策中产生结构化问题及原文、对象和限定引用，服务分配研究内问题身份并展平成 v1 的独立选项。内部映射独立保存，不向旧严格提案对象添加字段。新确认快照采用 `schema_revision=3`；旧记录保持原语义。

主管在唯一准入入口构造计划，按完整取证目标判重。决定、任务、计划及逻辑结算同事务登记；请求尝试独立保留。执行和 Worker 校验原计划、权限、缺口及租约，不从标题或默认维度再次构造目标。

第一组定向命令：`uv run --locked --extra dev pytest tests/test_research_scope_closure.py tests/test_scoping_contract.py tests/test_scoping_service.py tests/test_agent_tool_calls.py tests/test_tool_decision_recovery.py -q --tb=short`，**135 passed**。日志 `.local/question-plan-offline-verification/questions-first.txt`。包含分组与重排等价、原文及对象引用、取消与自填、未知版本、旧合并项、枚举与对象专属条件，保留原 T26–T31/S11–S14 回归。

扩展 Worker/覆盖/预算的第一组为 **295 passed，1 failed**。失败是合成旧记录直接绕过准入后的混合排除条款兼容，不是真实供应商故障；保留日志 `.local/question-plan-offline-verification/questions-workers.txt`，后续按旧记录的原排除规则核对。所有离线测试由 `tests/offline_isolation.py` 隔离，该阶段尚未执行真实任务。

### 最终定向结果

以下后端分组共 **984 passed**，每组独立进程运行；表内数量不重复累计后续单项复核。日志均在 `.local/question-plan-offline-verification/`。未运行仓库全部测试，不将分组结果称为全量通过。

| 分组 | 命令（仓库根目录） | 结果与日志 |
| --- | --- | --- |
| 问题、计划、队列、独立 Worker、覆盖与预算 | `uv run --locked --extra dev pytest tests/test_research_scope_closure.py tests/test_scoping_contract.py tests/test_scoping_service.py tests/test_agent_tool_calls.py tests/test_tool_decision_recovery.py tests/test_tool_call_workers.py tests/test_research_worker_queue.py tests/test_research_agent_skills.py tests/test_research_budget.py tests/test_research_coverage.py -q --tb=short` | **323 passed**；`questions-queue-final.txt` |
| 父图、受理及原生检查点 | `uv run --locked --extra dev pytest tests/test_full_workflow.py tests/test_submission_journal.py tests/test_atlas_native_checkpoints.py -q --tb=short` | **271 passed**；`workflow-recovery-final.txt` |
| 写作、同稿审阅、显式修订与同版原文 | `uv run --locked --extra dev pytest tests/test_stabilize_report_actions.py tests/test_stabilize_delivery_materials.py -q --tb=short` | **114 passed**；`report-compat-finished.txt`。历史引文可选字段读取加固后，`test_stabilize_report_actions.py` 再次 **46 passed**；`report-actions-confirmed.txt` |
| 模型传输、完整性、纠正与计量 | `uv run --locked --extra dev pytest tests/test_model_transport.py tests/test_model_responses.py tests/test_structured_output_stream.py tests/test_usage_accounting.py -q --tb=short` | **154 passed，4 warnings**；`transport-usage-final.txt`。警告为本地 SDK/Pydantic 序列化提示，未改变断言 |
| 报告证据、原文、异步检索与真实守卫 | `uv run --locked --extra dev pytest tests/test_report_evidence_control.py tests/test_source_evidence.py tests/test_tavily_transport.py tests/test_tool_calls_live_guard.py -q --tb=short` | **122 passed**；`evidence-guards-final.txt` |

工作台回归：`npm.cmd --prefix frontend test -- tests/stabilize-report-delivery.spec.ts --workers=1 --retries=0 --output=test-results/question-plan-reading-receipt --reporter=list` 为 **59 passed**。包含同一回执完整稿先合并、错误研究及空正文负例、同稿审阅、旧严格稿、明确选稿、风险导出和桌面/窄屏回读。

实跑前留证检查发现原专项审计只有请求和任务身份，不能直接证明实际外发的任务正文。增加只在专用模式下保存研究员请求的公开用户文本及摘要，过滤系统指令、助手推理和工具回执；浏览器对照实际文本与已登记任务目标。`uv run --locked --extra dev pytest tests/test_tool_calls_live_guard.py -q --tb=short` 为 **18 passed**，`live-input-audit-guard.txt`，含原 16 项及两个新增的真实格式请求角色隔离对照。上述 984 项之外新增两项，互不重复的后端定向用例为 **986 项**。最新类型检查和 diff 检查通过。

第一次专用后端预检在北京时间 2026-12-31 01:13 完成，五类活动计数均为零。补齐审计后停止该实例，保留 `preflight.json`、`preflight-direct-config.json`、`server-process.json` 和原日志；在同一尚未提交的新现场以最终构建重新预检。此次未发出模型、搜索或业务提交，未消耗新增真实研究授权。

`npm.cmd --prefix frontend test -- tests/deepseek-tool-calls-guard.spec.ts tests/live-recovery.spec.ts tests/report-delivery.spec.ts tests/workflow-contract.spec.ts --workers=1 --retries=0 --output=test-results/question-plan-frontend-confirmed --reporter=list` 为 **99 passed**，日志 `frontend-confirmed.txt`。前端两组共 **158 passed**，恢复、存储失败、游标、错误身份、可信交付与流程契约保留原断言。

`npm.cmd --prefix frontend run typecheck`、`uv run --locked --extra dev python -m scripts.export_workflow_contract --check`、变更 `openspec validate ... --type change --strict` 和 `git diff --check` 均通过。CLI 使用索引中的固定 OpenSpec 2.4.1 与 Node 22.22.0。类型检查曾发现新增测试夹具的 `complete` 字段被 TypeScript 推宽为 `boolean`，已改用实际解析后的回执版本构造只读检查点，不更改运行断言。

### 保留的失败与修正依据

- 较大定向组首次 **917 passed，14 failed**，`targeted-final.txt`。14 项均在队列校验遇到同一身份冲突：旧入口省略研究身份，准入计划保存空值，而队列使用受理库身份。修复在受理上下文绑定同一身份，存档、队列和执行保持严格比较。原 15 项专项及最终父图/受理 271 项通过；新增断言核对研究员外发前已登记的计划确属原研究。
- 扩展组 `targeted-confirmed.txt` 在运行中出现 Windows 原生访问冲突，未产生有效最终结论。未修改解释器、依赖或断言；以上分组完整通过，未复现该崩溃。该次失败日志保留。
- 两次带 `--junitxml=.local/...` 的报告测试在写 XML 时被原离线存储守卫拒绝；逐项输出不能替代正常结束。保留 `report-compat-confirmed.txt`、`report-actions-final.txt`，取消越界的 XML 输出参数后完整复核为 114/46 项通过，没有放宽守卫。
- 原生扩展组最初 **9 passed，4 failed**，现场为 `frontend/test-results/question-plan-native-regression/`。H3 的旧审阅无坐标引文未进入实际修订选材，已在原适配器中保留为待核对线索，不增预审或检索。H4 的自动阅读选择在中断时再次固定父稿，已区分自动与明确选稿，只在已结算受理固定自动阅读。两项原生修订与重启复核通过。
- 一个新提案用例的后端终态已经 `succeeded`，工作台却在合并同一回执完整稿前对只含引用的检查点误报缺稿。修复合并顺序，保留完整性、身份和状态断言；59 项工作台与该原生用例通过。
- 旧协议提案用例的原搜索/模型替身没有提供可核对原文、覆盖判断和有效旧审核返回。替身改为按实际目标生成原文，主管引用本次已保存材料；旧条件选择引用实际来源行、旧审核沿原协议返回，不更改产品完成状态或改用策略 2。该旧提案确认、幂等和简报重启用例单项通过，日志 `legacy-proposal-conditions.txt`。
- 原生完整组一次错误的 `^` 标题过滤得到 `No tests found`，未执行业务动作；保留 `native-complete.txt`。最终使用未锚定的实际标题过滤，不以空运行计通过。

### 新场景矩阵

| 场景 | 可复核入口及结论 |
| --- | --- |
| L5 | `test_scoping_contract.py`、`test_scoping_service.py`：同组、跨组、重排与展示改名保持问题身份和选择语义，不按标题数判断 |
| L6 | 三个标题漏一问被拒；旧合并项保持原文；产品名枚举及对象专属条件不按标点拆成全组合 |
| L7 | 当前提案确认、取消、自填、对象切换、过时版本与未知映射核对；原文审计不会将取消项重新投影为研究目标 |
| L8 / E24 | `test_stabilize_report_actions.py`：初稿、一次轻量审阅和显式修订共用同一问题范围；两问有依据、一问缺特定版本条件时保持真实 `partial`。H3 无坐标引文沿原许可进入同版材料，写作和复查各一次、检索为零 |
| T35–T36 | 修复前两种失败保留；四种工具写法与分组/旧合并项对照通过。比较实际主管、落库目标、研究员消息和查询，三项不同目标没有在执行时重建为同题 |
| T37–T38 | 一任务多问、同问不同取证合法；排序、可选默认值及调用 ID 的伪差异去重，真重复至多执行一次。未选对象和排除项在派发前拒绝 |
| T39 | 版本、研究、确认、摘要、权限、输入和已回答范围变化在外发前拒绝，不替换目标或释放未知外发 |
| T40 / C18 | 未判断不成为新查询许可；初查后只有具体必要缺口与剩余额度允许补查。无材料、待答、在途、未知回执和预算耗尽各自保持原路径；分组和重复校验零新外发 |
| S15–S17 | 决定、计划、任务和结算同事务；队列及重启读取同一计划。实际独立 `research_worker.run(..., once=True)` 为 2 次研究员读取、1 次检索、1 次压缩；已完成 job 重跑零新增。目标篡改、权限变化、并发领取、旧记录及未知回执均有对照 |
| E22–E23 | 按实际任务的问题与对象核验来源；一份资料可支持多问，错误问题、对象或未展示原文不证明已答。两项任务的同问材料保留各自版本，迟到材料不倒填旧决定 |
| C19 | 前端守卫按两个构建、三个独立关注点及映射核对，一个分组可继续；三个空标题或漏问不能通过，人工编辑不算自动提案通过 |
| C20 | 新旧目录与受理、已发尝试、审计和浏览器 POST 共同守卫；空派发日志不授予重跑许可。导出按完整身份及次数检测缺失、重复和错配，异步预研检索纳入原请求审计 |

原 C11–C16、T26–T34、E18–E21、S11–S14 的历史结果仍在 `acceptance-record.md`。上述定向分组复核受影响的原读取、工具纠正、原预算、权限、恢复、原文、报告和计量路径；没有使用私人任务库。

### 原生浏览器完整组

在独立后端 2060、前端 5200 下运行 15 项：`npm.cmd --prefix frontend test -- tests/submission-api.spec.ts --workers=1 --retries=0 --repeat-each=1 --grep '(question plans native:|tool calls native:|gaps native:|stabilize native:|native proposal)' --output=test-results/question-plan-native-all-final --reporter=list`。结果 **14 passed，1 failed**，耗时 7.4 分钟，保留 `native-all-final.txt` 和全部现场。唯一失败是场馆 clean 对照要求保留“用户选择的父稿”，但测试此前只自动读取默认稿，没有操作版本选择。

修正该对照，在新稿已持久化、复查尚未结束时通过真实下拉框明确选择父稿，并核对缓存 `selectedReportSource=user` 及父稿摘要。保留默认提升、用户选稿、正文、来源、调用次数、导出和重启的全部原断言，没有修改产品代码或完成状态。单项命令：`npm.cmd --prefix frontend test -- tests/submission-api.spec.ts --workers=1 --retries=0 --repeat-each=1 --grep 'gaps native: S venues clean actual settlement revision and restart' --output=test-results/question-plan-native-explicit-selection --reporter=list`，结果 **1 passed**，耗时 36.8 秒，日志 `native-explicit-selection.txt`。`gaps-S-acceptance.json` 中 `explicitSelection` 证明 `source=user`、`reviewPending=true`。最新类型检查再次通过。该结果是完整组 14/1 后的单项复核，不称作一次完整组 15 项通过。

两份等义提案、T26/T32/S13、H3/H4、未知写作与复查禁重发，以及四项旧提案确认与恢复对照均已通过。等义组比较实际目标与材料去向，并以改目标/漏问题负例证明断言有效；原 T26/T32/S13 保留 40 个来源、完整稿与同稿审阅。完整组与单项复核留存的 16 份 `native-fixture-evidence` 逐份核对：真实外发、意外连接和越界存储计数全部为零，隔离身份均可读。汇总在 `.local/question-plan-offline-verification/native-isolation-summary.json`；两个等义输入各自的结束检查也保留零外发断言。上述离线阶段结束时第 5–7 组必验场景已完成，第 8.1 尚未使用授权。

## 真实验收

**已执行一次，综合未通过。** 使用 `.local/question-plan-deepseek-live`，没有继续旧任务 `5431ce78`。提案原生 run 从北京时间 2026-12-31 01:22:39 到 01:23:14，正式 run 从 01:23:14 到 01:23:37。两个开关均为 1，未启用替身；直连和浏览器代理配置一致，首次业务 POST 前五类活动计数均为零。完整预检在 `preflight-final.json`、`preflight-final-direct-config.json`。

实际命令（仓库根目录，独立进程）：

```powershell
uv run --locked --extra dev python scripts/tool_calls_live_server.py --port 2044 --directory .local/question-plan-deepseek-live
npm.cmd --prefix frontend test -- tests/deepseek-tool-calls-live.spec.ts --workers=1 --retries=0 --repeat-each=1 --output=test-results/question-plan-deepseek-live --reporter=list
uv run --locked --extra dev python scripts/export_tool_calls_acceptance.py --directory .local/question-plan-deepseek-live
```

后端和浏览器设置 `ATLAS_LIVE=1`、`ATLAS_DEEPSEEK_TOOL_CALLS_LIVE=1`、`NO_PROXY=*`；浏览器明确使用后端 2044、前端 5189 和上述证据目录。一次测试结果 **1 failed**，耗时约 1.2 分钟，`browser-run.txt`。测试未重试、未重复；后续仅 GET、数据库只读查询与导出。

### 身份、选择与自动提案

| 身份 | 短标识 |
| --- | --- |
| 会话 | `4a10b725` |
| 新研究 | `d182b404` |
| 提案 turn / run | `b751e07d` / `656d1543` |
| 正式确认 turn / run | `658a6d28` / `5805a585` |
| 目录中的唯一模型修订 | `32a3f268` |

固定题目完全沿用 `live-acceptance.md`。六角色均选择目录中的唯一 `deepseek-v4.1-flash-1017 / openai-responses / medium` 修订，标准档、官方 Tavily、报告策略 2。只读核对两次受理的实际 payload、两份配置、终态 `effective_config` 及全部已发模型记录，选择与归属一致。数据库的单研究受理行只有一次 start 和一次 confirm，确认引用原提案。详见 `readonly-configuration.json`。

原生提案的两种构建可识别；GIL 状态、C 扩展兼容性与适用限制有三个不同、默认选中的问题身份。提案还把来源、写作格式和受众列为三个独立选项，实际默认确认六项；**通过依据是三项关注点与两个对象均可核对和独立选择，不是六项或三个标题的数量**。无自定义方向、撤销或人工编辑，`automaticProposal.passed=true`。确认快照为修订 3，保留原文关联、对象条件、来源要求及速度排名/成本测算的排除。定位链接含 dev/3 的多语言官方页面，未取得正式 Python 3.13 证据，不计作两份正式依据。

### 正式研究与失败原因

首轮真实主管响应触发两个 `ConductResearch` 参数问题，保存的安全分类均为 `extra_forbidden`。最终保存一轮收束决定，`research_tasks=0`、`research_task_plans=0`。`research_tool_decisions.correction_claimed=1`，实际纠正请求为零，不能把已占机会记作一次付费纠正。

现场日志只记录 `ConfigurationError`，最终决定原因是 `supervisor_read_failed`。通过同路径的纯合成响应复现，发现首轮 JSON 回退的 `_OnePlanRead` 沿用计数器，却没有绑定实际模型；共享读取以 `model=None` 进入供应商守卫，出现 `tool_calls_live_actual_model_mismatch`，阻止纠正外发。这个程序问题位于实际任务登记前。真实回执、决定、用量和失败状态均未改写。

| 结果层 | 实际结果 |
| --- | --- |
| 原生正式 run | `success`，表示图执行返回 |
| 受理 | `completed / checkpoint_completed` |
| 业务研究 | `research_status=failed`，`research_phase=research` |
| 业务错误 | `supervisor_failed`、`no_findings` |
| 工作台与图谱 | “研究失败”；最终报告待执行 |
| 完成任务、笔记、正式来源、原文与报告版本 | 均为 0 |
| 问题结果 | 均为 `pending`，无伪造已答或独立限制 |

业务失败先于浏览器脚本读取异常。脚本在保存终态、运行列表和审计后，对缺失的 `tasks` 调用了 `.filter()`，记录 `TypeError`。当前脚本对缺失任务明确失败，保留原“至少一个实际完成任务”、完整初稿和成功状态断言；原 `browser-acceptance.json`、截图和跟踪没有覆盖，没有再次运行真实用例。

### 各项验收结论

| 项目 | 结论及边界 |
| --- | --- |
| 自动提案 | 结构与独立选择通过；没有人工编辑。正式取证尚未核实提案中的事实措辞 |
| 正式研究 | **未通过**：没有有效完成任务，首轮在 JSON 纠正上下文处停止 |
| 交付与审阅 | **未执行、未验证**：初稿和审阅请求均为 0，不能记为已交付或审阅不可用 |
| 原 C17 | **未通过**：研究状态 failed，阶段未 complete，缺少研究员、写作、正式来源和同稿审阅 |
| C19 真实分组与选择 | 三项关注点独立可选，默认确认安全继续；没有按方向数量提前终止 |
| C20 已发生的审计 | 六次已发尝试与六条审计按次数和完整身份一致，缺失、重复、错配及未知回执均为 0；包含两次异步预研检索 |
| 尚未发生的执行语义 | 实际研究员输入、多任务、第二轮、正式引用及报告读回均未观察，不补调用 |
| 刷新与重新打开 | 浏览器没有执行到这一阶段，**未验证**。另行只读对账不能替代同稿浏览器回读 |
| 综合结果 | **未通过**；任务 8.1 不勾选，保留在途变更 |

### Token、请求与金额

四次实际模型调用均为目标修订、Responses 和 medium。按角色为 SCOPING 3 次（含确认简报）、SUPERVISOR 1 次；RESEARCHER、SUMMARIZATION、COMPRESSION、FINAL_REPORT 选定但未调用。官方 Tavily 两次仅发生在预研，没有正式检索。没有读取重试、隐式重试、纠正、回退或修订的实际外发。

| 阶段 | 模型请求 | 搜索请求 | 输入 Token | 输出 Token | 总 Token |
| --- | ---: | ---: | ---: | ---: | ---: |
| 提案预研及确认简报 | 3 | 2 | 8,850 | 14,093 | 22,943 |
| 正式主管 | 1 | 0 | 11,482 | 2,135 | 13,617 |
| 写作、审阅、修订及其余角色 | 0 | 0 | 未调用 | 未调用 | 未调用 |
| 合计 | **4** | **2** | **20,332** | **16,228** | **36,560** |

四个模型请求的输入、输出和总 Token 均有记录。账本整体 `coverage.complete=false`，计数为 4 个 Token 完整请求和 2 个 Token 不完整请求，后者是 Tavily；没有将搜索 Token 补成零。缓存及推理 Token 按接口回执记录为 0，不另推断实际推理过程。六个已发请求的实际金额及匹配权威价格均缺失，`costs.research.unknown_requests=6`，**金额未知，不是零**。正式确认 run 的模型 Token 为 19,746（简报加主管），全研究口径为 36,560，两者不混用。

### 只读对账与证据保存

`readonly-after-failure.json` 在失败后通过受理、原生状态和运行列表 GET 核对：前后都是 2 次提交、6 个已发尝试、6 条审计、2 个浏览器 POST、2 个原生 run、0 个任务和报告。两次受理配置的再次 GET 也保持选择一致。没有恢复、重审、修订、再次提案或第二项研究。

完整身份、决定、阶段用量和审计在 `.local/question-plan-deepseek-live/reconciliation.json`。实际失败截图、页面状态及跟踪保存在 `frontend/test-results/question-plan-deepseek-live/deepseek-tool-calls-live-C-3a234-and-rereads-the-same-report/`；页面明确显示“研究失败”。本次专用服务已停止，未操作旧服务、旧任务或私人历史库。

已保存只读 SQLite 备份 `submissions-readonly-snapshot.sqlite3`，13 份关键证据的大小与 SHA-256 在 `evidence-manifest.json`。`build-sources/` 保存实跑的 40 份源码：仅回退两个实跑后文件的已知差异，重算指纹准确匹配实跑的 `2cc69d76…`，生成时间及回退文件见 `build-source.json`。这些完整本地证据不暂存，不提交凭据、地址、完整对话或未脱敏跟踪。

## 实跑后修复与定向复核

修复共享结构化、Responses JSON 和原始 JSON 读取的实际模型与输入绑定，继续使用调用者原计数器。没有放宽供应商、工具 schema、范围、权限、预算、完成状态或验收条件，没有增加正常模型步骤。

三个合成回归 `test_c16_supplied_budget_keeps_selected_model_for_schema_and_plan_reads` 在修复前均失败，精确错误为 `tool_calls_live_actual_model_mismatch`，`budget-binding-before.txt`。修复后的完整守卫为 **21 passed，1 warning**，`budget-binding-confirmed.txt`；首轮注入坏参数后的 JSON 纠正实际只发一次，仍为原 SUPERVISOR 修订和 medium，不可信坏载荷不进入请求。中间一次原生/JSON 用例使用父节点默认研究员阶段，结果 19 passed、2 failed，`budget-binding-after.txt`；将夹具放在实际主管节点后保留原角色断言并通过，没有修改产品角色映射。

最终再次复核：

| 命令 | 结果与日志 |
| --- | --- |
| `uv run --locked --extra dev pytest tests/test_model_transport.py tests/test_model_responses.py tests/test_structured_output_stream.py tests/test_usage_accounting.py -q --tb=short` | **154 passed，4 warnings**；`transport-after-live.txt` |
| `uv run --locked --extra dev pytest tests/test_research_scope_closure.py tests/test_scoping_contract.py tests/test_scoping_service.py tests/test_agent_tool_calls.py tests/test_tool_decision_recovery.py -q --tb=short` | **161 passed**；`questions-after-live.txt` |
| `uv run --locked --extra dev pytest tests/test_full_workflow.py tests/test_submission_journal.py tests/test_atlas_native_checkpoints.py -q --tb=short` | **271 passed**；`workflow-after-live.txt` |
| `uv run --locked --extra dev pytest tests/test_stabilize_report_actions.py tests/test_stabilize_delivery_materials.py -q --tb=short` | **114 passed**；`report-after-live.txt` |
| `uv run --locked --extra dev pytest tests/test_tool_calls_live_guard.py -q --tb=short` | **21 passed，1 warning**；`budget-binding-confirmed.txt` |

以上最后复核共 **721 passed**，警告为已有 SDK/Pydantic 序列化提示。此前 984 个用例加两个实际输入审计和三个预算绑定回归，累计 **989 个不重复的后端定向用例通过**，不重复累计后续复核。前端 158 项结果保留，最新类型检查通过，`typecheck-after-live.txt`。没有运行仓库全量测试。当前修复构建 `5238b9f8…` 仅离线验证，不能据此改写真实结果。

## 归档与提交

实施与验收结束时**未归档、未暂存、未提交、未推送**。本次新增真实授权已使用，8.1 的严格必验条件未满足；保留在途变更、首次失败与本次新失败。第 5–7 组已完成并勾选。规范校验通过不能替代业务验收通过。

最终检查：变更严格校验通过；`openspec validate --all --strict` 为 **13 passed，0 failed**，`openspec-all-final.txt`；流程契约导出 `--check` 通过，`workflow-contract-final.txt`；`git diff --check` 通过，`diff-check-finished.txt`（仅正常 LF/CRLF 提示）。13 份本地关键证据的大小与 SHA-256 全部匹配，实跑源码副本指纹与浏览器及预检一致。原 `acceptance-record.md` 的 SHA-256 再次为 `8a2015311a4455adc75eae97e2314204333ee0abc1237df7a84f5393188558b3`，未改动。清单为 **23/24**，唯一未勾选项是 8.1；暂存区为空，HEAD 保持 `10c875e`。

用户随后明确要求“commit改动”。按此新指示本地提交本变更的实现、测试、文档、在途规范与验收失败记录，保持 8.1 未勾选及 OpenSpec 未归档，不推送。完整运行数据库、源码副本、页面、截图和跟踪继续留在本地，不纳入提交。该提交保存当前工作，不代表真实验收通过；修复后的构建仍未再次真实验证。
