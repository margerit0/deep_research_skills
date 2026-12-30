# 工具调用校验与纠正验收记录

日期：2026-12-30，Asia/Shanghai（UTC+08:00）。基线：`10c875e3143146d7ea3d7d8a31cc94358de3dc14`。本次实现使用正常主管、研究员、受理、账本与父图；模拟故障和真实验收分别记录。真实任务创建前不归档。

## 根因与实现

基线仅首轮执行委派校验，后续工具参数在业务操作结算后直接进入 `save_decision`，缺少 `research_topic` 会抛异常。合成 T26 经实际主管入口、父图与任务库复现三份笔记、40 个去重来源、两次已结算操作、仅一轮决定与缺主题异常；不读取历史用户任务或原始失败响应。读取层部分协议又把完整坏 JSON 当成断流原样重试，局部参数检查不能覆盖所有轮次。

统一入口 `agent_tool_calls.py` 校验完整批、实际 schema、身份及角色权限，隔离无效可选观察，冻结合法动作。`ToolDecision` 将四次物理读取余额和唯一纠正关联原逻辑操作，安全反馈只使用可信字段与受控位置。主管最终轮次、合法任务和结算同事务提交，已发尝试独立保留；未知回执禁重发，确定结果只读重放。受理范围按唯一方向与对象专属维度绑定，避免所有任务扩成同题及交叉错配。纠正耗尽时保留笔记和确认原文，真实待答、在途及未知回执仍阻塞。正常合法调用、预研、轻量审阅和手动修订原成本边界保持。

## 定向离线验证

所有 Python 测试使用仓库 `tests/offline_isolation.py` 的网络和存储隔离，模型、搜索和页面均为确定性本地替身。没有运行全量或无关 Skill 优化测试。以下成功记录不代表真实供应商效果。

| 范围 | 命令或入口 | 结果 |
| --- | --- | --- |
| 核心校验、研究员、恢复、两协议读取、真实模式守卫 | `uv run --locked --extra dev pytest tests/test_agent_tool_calls.py tests/test_tool_call_workers.py tests/test_tool_decision_recovery.py tests/test_model_transport.py tests/test_model_responses.py tests/test_tool_calls_live_guard.py -q --tb=short` | 127 passed；3 个已有 Pydantic 序列化警告 |
| 原图、计量、受理、检查点、预研读取、Worker、预算、覆盖、范围、既有轻量报告与流式恢复 | `uv run --locked --extra dev pytest tests/test_full_workflow.py tests/test_usage_accounting.py tests/test_submission_journal.py tests/test_atlas_native_checkpoints.py tests/test_structured_output_stream.py tests/test_research_agent_skills.py tests/test_research_worker_queue.py tests/test_research_budget.py tests/test_research_coverage.py tests/test_research_scope_closure.py tests/test_stabilize_report_actions.py tests/test_legacy_report_stream_reconciliation.py tests/test_report_streaming.py -q --tb=short` | 632 passed；1 个已有 Pydantic 序列化警告 |
| Tavily 原网络重试与模式守卫 | `uv run --locked --extra dev pytest tests/test_tavily_transport.py tests/test_tool_calls_live_guard.py -q --tb=short` | 26 passed |
| 实际模型误配零尝试 | `uv run --locked --extra dev pytest tests/test_tool_calls_live_guard.py -q --tb=short` | 12 passed |
| 最后主管与守卫复核 | `uv run --locked --extra dev pytest tests/test_agent_tool_calls.py tests/test_tool_calls_live_guard.py -q --tb=short` | 40 passed，含真实轮次耗尽零请求 |
| Worker 队列与真实工具故障对照 | `tests/test_research_worker_queue.py`；`tests/test_tool_call_workers.py -k actual_tool_failures` | 分别 7 passed、4 passed；临时工具读取 2 次、永久拒绝 1 次、空结果 1 次、未知回执 0 次外发，均零模型纠正 |
| 真实停止后的异步搜索审计补齐 | `uv run --locked --extra dev pytest tests/test_tool_calls_live_guard.py tests/test_scoping_service.py tests/test_tavily_transport.py -q --tb=short` | 61 passed；替身证明预研异步检索在原唯一请求中记录一次审计，不新增外发 |
| 前端类型 | `npm.cmd --prefix frontend run typecheck` | 通过 |
| 恢复、完整稿交付与真实配置守卫 | `npm.cmd --prefix frontend test -- tests/deepseek-tool-calls-guard.spec.ts tests/live-recovery.spec.ts tests/report-delivery.spec.ts --workers=1 --retries=0 --output=test-results/tool-calls-frontend-final --reporter=list` | 30 passed |
| T26/T32/S13 原生隔离浏览器 | `npm.cmd --prefix frontend test -- tests/submission-api.spec.ts --workers=1 --retries=0 --grep=tool.calls.native:` | 初次三项均通过；最新 T26/T32 通过，S13 瞬时只读探针超时后单项复核通过，详见下文 |

每项原生浏览器均经一次提案和确认、实际主管与 Worker 图、持久账本、完整初稿、同稿轻量审阅、刷新与服务重启回读。T26/T32 各 3 次主管物理请求，其中 1 次纠正；S13 为 2 次主管请求，显式恢复零新增主管、研究员、搜索与压缩。三项均保留 3 份笔记和 40 个去重来源，研究员决策 6 次、检索 15 次、压缩 3 次、写作 1 次、轻量审阅 1 次；刷新零新增。最终隔离计数均为真实外发 0、阻止连接 0、越界存储 0。

最新 S13 复核在合法取证中遇到 `atlas-fixture/identity` 的 2 秒 GET 超时，尚未进入预期中断点。保留 `frontend/test-results/tool-calls-native-current/` 中失败现场。仅该场景等待循环容忍可识别的只读 GET 超时，45 秒终态条件、身份校验、原恢复权限与写作/审阅断言不变。用 `--grep=tool.calls.native:.*S13 --output=test-results/tool-calls-native-s13-confirm` 单项复核：1 passed，仍零真实外发。早期独立 Worker 夹具的消息 JSON 序列化和跨进程归档配置缺失已修正，实际 `research_worker.run(..., once=True)` 四项复核通过；不将夹具问题记作线上模型故障。

本地日志保留在 `.local/tool-calls-offline-verification/`，原生完整证据在 `frontend/test-results/tool-calls-native-final/`、`tool-calls-native-current/` 与 `tool-calls-native-s13-confirm/`；均不提交完整快照或跟踪文件。

## 场景矩阵

| 场景 | 验证入口与实际结果 |
| --- | --- |
| C11 | `test_c11_c13_physical_requests_share_one_budget_and_no_sdk_retry`：合法 1 次，两个错误合并一次纠正后总 2 次；逻辑决策均 1，搜索/摘要 0，SDK retry header 为 0 |
| C12 | 上述 HTTP 请求捕获及安全反馈用例：原修订、范围、有界材料与合法配对历史保留；可信字段位置、错误类别、约束齐全；坏助手载荷、未知字段、私有异常和注入文字不进入纠正输入 |
| C13 | 2 次临时失败后坏参数，最多第 4 次纠正；第 4 次才收到坏参数则零纠正；纠正断流/仍错不再发送 |
| C14 | `test_model_transport.py`、`test_model_responses.py`：同步/异步、Responses 与 Chat SSE 及转换路径，完整坏 JSON 按内容处理，真实断流按读取预算，永久失败/取消/输出限制停止 |
| C15 | 632 项相关回归：预研原预算、实际工具网络重试、压缩、策略 2 一次审阅、一次手动修订与复查、旧流对账保持；无新日常付费调用 |
| C16 | Python 与前端守卫：未启用、替身/离线冲突、构建错误、目标缺失/不唯一、错误 effort/角色/预算/供应商、实际模型回落在受理或尝试前拒绝；第二研究、提案、确认与恢复拒绝 |
| C17 | **未通过**：真实提案将三个指定方向合成一个，严格检查在正式确认前停止。只有本次提案运行成功；主管、正式研究、报告、引用、审阅和报告刷新均未验证，详见下一节 |
| T26 | 实际父图/任务库及原生浏览器：第二轮缺主题只反馈一次，合法完成后 3 笔记/40 来源、2 逻辑轮、一次初稿与审阅；零重派发 |
| T27 | 纠正后的合法补查仅对当前真实未决条件派发一次；已关闭条件拒绝，零检索，不再纠正 |
| T28 | 首轮纯答复/提前完成/坏参数使用一次 JSON 计划回退；本地 HTTP 捕获总 2 次物理请求，回退与纠正不叠加 |
| T29 | 混合合法/坏调用、重复与改目标、额外动作和覆盖坏项：冻结独立合法项，受控位置合并，最多执行一次 |
| T30 | 缺 ID/重复 ID/非对象/未知工具/坏 JSON 隔离，合法后续完成优先；独立可配对项仍保留 |
| T31 | `test_research_scope_closure.py`：正常、JSON 回退、后续纠正的三个任务，实际派发事件、Worker 输入与检索保持不同方向，乙专属工作区不分配给甲 |
| T32 | 缺主题、纠正读取失败、末轮；保留 3 笔记/40 来源本地收束；策略 2 原生浏览器出稿、一次审阅、刷新和重启同稿。另以仅确认原文/无笔记对照旧策略与策略 2，进入父图原写作路径，保留压缩失败限制 |
| T33 | 无材料、待答、真实在途、未知回执分别失败/等待，不绕过；真实轮次耗尽不发新请求 |
| T34 | 范围/预算/覆盖回归与主管准入：可本地绑定字段、展示补查、重复/越界/无实质缺口均不买纠正或新取证 |
| E18 | 实际进程内与独立 Worker：缺查询、错误类型、仅 site 先校验，不占无效查询名额；纠正后仅一次有效新查询 |
| E19 | 缓存查询、新查询和坏思考混合；纠正重复有效项仍复用旧回执，新查询只执行一次，工具结果一一配对；独立 Worker 同样保持 |
| E20 | 范围、未授权 Skill、用户提问零专门纠正；原 Tavily 临时故障六次工具读取、永久拒绝一次、空结果和未知回执保留原规则，不重复成功检索 |
| E21 | 纠正耗尽后有效搜索压缩一次、压缩失败原文可回退、仅确认原文完整保留、完全无材料失败；四种独立 Worker 情况均结束，重启已完成 job 零新增费用 |
| S11 | 纠正前明确未发、发送后未知、validated 未提交三处中断：分别原机会/待对账/本地登记，计量保留 |
| S12 | 决定、任务、结算与提交后返回四处故障及两执行者竞争：无可领取孤立任务，最终一轮一批，旧 owner 拒绝；已发计量不回滚 |
| S13 | 合成旧已结算摘要缺决定、剩余 2 轮与未知对照；原生 S13 保留 restart_required 后显式恢复，复用 3 成果，零第二轮重发 |
| S14 | 过期 owner、输入/配置/提交/检查点不符拒绝；GET/刷新/原恢复身份幂等；旧读者与绑定流程未升级权限 |

## 真实 DeepSeek 验收

状态：**真实专项未通过，保留现场，不重复提交**。依照本次授权执行了一次固定公开题目的浏览器提案。直连和浏览器代理的 `/atlas/config` 一致，正常 `research_agent_full`、按次配置、提案、预算和策略 2 可用。六角色均选择目录中唯一 `deepseek-v4.1-flash-1017 / openai-responses / medium` 修订 `32a3f268…`，标准档、官方 Tavily。有效配置与受理选择一致，未改默认配置。真实构建指纹为 `11e0378b9d07e163fb74dc8f9021d0da39fc63cb624ce633e6fd2c2e9ddd6c70`。

真实服务在独立 `.local/validate-and-retry-agent-tool-calls-live/`、2034 端口；2024 的既有服务保持原样。日期为 2026-12-30，Asia/Shanghai。研究短标识 `5431ce78`，会话 `70887fe5`，提案 turn `8df711ce`，提案 run `83ca88ff`。只发送 1 个提案 POST，没有正式确认、补答、修订、重审、恢复或第二研究。Playwright 专项 `--workers=1 --retries=0 --repeat-each=1` 结果为 1 failed。

### 实际停止原因

预研返回两项可识别构建对象，却把 GIL 状态、C 扩展兼容性、适用限制合并为一个方向。工作台截图显示“已选 1 项”，实际 `scoping.directions` 也只有一项。专项在 `deepseek-tool-calls-live.spec.ts` 的“三个方向”断言停止，未点击“确认并开始研究”。这不是已验证的正式研究失败或工具参数纠正失败；本次尚未进入主管工具边界。不能用一个大方向冒充三个独立方向，也没有追加修改意见、重生成提案或新建任务。

`scoping_service.Decision` 与现有提案协议允许 `ready` 提供至少一个方向，当前提示要求“简短具体的方向”，未强制保留用户逐项列出的三个独立维度。此次真实模型输出通过原提案 schema，却不满足本专项更严格的三个方向要求。后续需要完善预研提案的独立方向保留，再经另行授权验证；本轮不扩大预研纠正预算、不改写本次现场，也不将该缺口作为已验证修复。

### 实际请求与用量

| 阶段 | 模型请求 | 检索请求 | 摘要 | 纠正/回退/重试 | 已知 Token |
| --- | ---: | ---: | ---: | --- | ---: |
| 提案预研 | 3 | 4 | 0 | 0 / 0 / 0 | 输入 10,332；输出 9,660；总计 19,992 |
| 正式研究及主管 | 0 | 0 | 0 | 0 / 0 / 0 | 未调用 |
| 写作 | 0 | 0 | 0 | 0 / 0 / 0 | 未调用 |
| 轻量审阅 | 0 | 0 | 0 | 0 / 0 / 0 | 未调用 |
| 手动修订/重审/恢复 | 0 | 0 | 0 | 0 / 0 / 0 | 未调用 |

三次真实模型请求的 HTTP 外发审计均为 SCOPING、同一目标修订、Responses、medium，调用身份与已结算账本一一匹配，Token 均有回执。供应商回执报告缓存输入 0、独立推理 Token 0；这些分量不重复叠加到输入/输出。四次检索在真实受理账本中为 `official` 修订 `5ef680fa…`、`known_sent=1/status=completed`，有真实结果。没有未知请求回执、隐藏 SDK 重试或参数纠正。

**金额未知**：7 个实际请求都没有权威实付或匹配费率，`costs.actual/estimated` 为空、`unknown_requests=7`。这表示金额缺失，与请求回执未知不同，不能填零。正式共享预算仍为 24 查询、24 摘要、4 主管轮的全部余额，预研请求独立计入研究总用量。

专项 `dispatch.jsonl` 当前只覆盖这三次模型 HTTP 请求；预研异步 Tavily 通过 `scoping_reads.search_once` 发出，未经过正式研究使用的 `_MeteredTavilySearch` 审计钩子。四次检索可由归档选择、真实结果与已结算账本核对，专用 wire 审计仍缺四条，`wire_attempt_ids_match=false`。真实停止后仅在代码中补齐专项异步搜索的原请求审计，并把该模块纳入构建指纹，61 项离线复核通过。没有重启或继续本次真实任务，未来代码修复不能替代本次缺失的审计；未向历史记录补造内容。

### 判据分列

| 判据 | 实际结果 |
| --- | --- |
| 身份及按次配置 | 六角色受理选择和 effective_config 一致；真实 SCOPING 三次 wire 身份通过。其余五角色未调用，正式研究身份未验证 |
| 原生运行 | 仅提案 run `success`、受理 `completed`；不能称为正式研究成功 |
| 业务状态 | 原检查点 `research_phase=clarify`、`research_status=awaiting_input`、提案 `ready`；没有 `complete/succeeded` |
| 主管及任务 | 轮次 0、任务 0、正式取证 0；未验证 |
| 完整报告及引用 | `report_versions=0`、笔记 0、正式来源 0；未交付。没有可核对的报告引用，两个官方原文引用验收未验证 |
| 轻量审阅 | 0 次，未验证；没有同稿审阅摘要 |
| 工作台 | 展示等待确认和一项合并方向；没有“报告已生成” |
| 刷新与回读 | 失败后仅 GET 原状态/运行列表及本地只读 SQLite 对账，重复 GET 水位同为 24、同一提案 run、模型 3/搜索 4、版本 0、业务 POST 1，不新增请求；完整报告刷新/重新打开未验证 |
| 自然纠正 | 主管/研究员未运行，真实工具纠正未触发；离线异常覆盖单独成立 |

完整现场在该独立目录的 `browser-acceptance.json`、`dispatch.jsonl`、`reconciliation.json`、只读状态/运行列表及 SQLite 与原生检查点中。截图和跟踪在 `frontend/test-results/deepseek-tool-calls-live/`。服务和文件保留，不提交凭据、地址、完整对话、网页快照或未脱敏跟踪。

## 规范与提交

`openspec validate validate-and-retry-agent-tool-calls --type change --strict` 通过；`openspec validate --all --strict` 为 13 passed、0 failed；`git diff --check` 通过。C17 必验项未通过，按 tasks 的 Workflow follow-up 与 `live-acceptance.md` 保留在途变更，不归档。任务共 13/14 完成，4.3 保持未勾选。仓库要求归档后执行本地 commit，因此本次尚无 commit 哈希，也未 push。
