# Tasks

## 1. 固化反例，改造预研选择

- [x] 1.1 先用合成数据复现两个同题负例，记录旧行为与调用数。覆盖单个总题、两处网址误拒、正文正常提及、定位页变白名单、缺口文字无法补查、同事实切换停止原因导致结果翻转。依据 [设计](design.md) 在本变更的 `acceptance-record.md` 分列复现与后续结果，禁止在测试中读取私人库或真实调用。
- [x] 1.2 在现有预研决定内区分用户明示、核心建议与可选扩展，保留原始需求引用及可校验映射。用 `tests/test_scoping_service.py` 和 `tests/test_scoping_contract.py` 验证 L9–L12、C21 及旧问题清单的明示多问、窄题、不可靠提案和换领域对照。比较实际模型读取次数，不添加规划阶段。
- [x] 1.3 更新选择校验、确认快照及回读。用上述契约测试与 `tests/test_research_scope_closure.py` 验证 L13–L14，比较问题 ID 集合、语义、对象和条件，覆盖取消后同数替换、仅自填、空选、切换、过时、改名、重排和旧记录。同步 `frontend/docs/backend-contract.md`。
- [x] 1.4 依 [范围卡示例](scope-example.md) 接入工作台。用 `frontend/tests/live.spec.ts`、`frontend/tests/live-recovery.spec.ts` 或相邻范围卡用例检查 L9–L14 的实际勾选、读屏名称、数量、刷新、旧提案和窄屏展示。确认前没有正式派发。记录界面示例与协议回退，运行前端类型检查。

## 2. 从范围准入验到正式查询

- [x] 2.1 将主对象、已选关系背景与定位链接分开，统一正常、纠正、回退和执行前复核。用 `tests/test_agent_tool_calls.py`、`tests/test_research_scope_closure.py` 检查 T41–T43 的四种 URL 对照、三项互补任务、同题合并和真实越界负例。验到研究员实际输入，保留原有任务冻结与去重对照。
- [x] 2.2 将同一授权语义贯穿独立 Worker、重启及改派。用 `tests/test_tool_decision_recovery.py`、`tests/test_research_worker_queue.py` 检查 T44 的计划身份和实际派发次数，覆盖权限变化、陈旧租约、预算耗尽与回执未知。更新 `docs/architecture-decisions.md` 的对象边界和兼容说明。
- [x] 2.3 拒绝模型自行添加的排他来源指令，同时保护用户真实来源规则。用 `tests/test_research_requirements.py`、`tests/test_research_agent_skills.py`、`tests/test_source_evidence.py` 验证 E25–E27。从研究员输入对到实际查询、拒绝原因、已采用原文与对象归属。覆盖同义白名单、真实必读、重定向、查询 URL 和背景提及。

## 3. 核对缺口、工具纠正和用量

- [x] 3.1 在已有主管决定中先核对材料和必要条件，再绑定当轮或现有缺口。用 `tests/test_research_coverage.py`、`tests/test_research_budget.py`、`tests/test_research_scope_closure.py` 检查 T45–T48、E28。覆盖有效单侧补查、无依据文字、伪造标识、等价重复、余额不足、已关闭缺口及仅待判断。逐项核对外发次数，更新架构说明。
- [x] 3.2 实施受控纠正诊断，用 `tests/test_agent_tool_calls.py` 及 `tests/test_tool_decision_recovery.py` 检查 C22。核对字段隔离、错误去重、修复配对与未配对、失败后保留任务、一次纠正及重放零重复。确保原始未知字段和敏感内容不出现在持久化诊断或可信反馈中。
- [x] 3.3 在 `tests/test_usage_accounting.py` 及摘要相关用例核对 C21、C23。复现四次摘要传输、三次不完整和一次成功。验证原文回退、预算扣减、纠正和重试子集、轻量审阅归类、费用未知。补充 `docs/maintenance.md` 的诊断方法，不扩大任何业务额度。

## 4. 统一成稿、修订与恢复结算

- [x] 4.1 统一主管和报告阶段对真实限制的判断。在 `tests/test_full_workflow.py`、`tests/test_research_budget.py` 和 `tests/test_agent_tool_calls.py` 加入 L15–L17 的成对矩阵。固定其余事实只换停止原因并实际经过成稿，另验真实缺口、已解决限制、失败、损坏、无材料和待对账，保留旧严格对照。
- [x] 4.2 在 `tests/test_stabilize_report_actions.py`、`tests/test_full_workflow.py` 验证 L15–L18、E29。用离线替身执行一次显式修订、同稿重审及重启，检查父子稿问题身份、原文例外、操作回执、历史默认稿、来源与终态。禁止触发真实修订。
- [x] 4.3 在 `frontend/tests/stabilize-report-delivery.spec.ts`、`frontend/tests/report-delivery.spec.ts` 验证 L15–L18、E28–E29 的交付、待判断、真实限制解释、回执授权按钮、切稿、刷新及导出。确保不存在只有泛化原因或把建议数量当作研究失败的回退。同步 `frontend/docs/report-delivery.md` 和回执契约。

## 5. 联合验证与一次真实研究

- [x] 5.1 依 [真实验收方案](live-acceptance.md) 加入与旧题目互斥的新入口、构建核对、浏览器用例和只读导出。用 `tests/test_tool_calls_live_guard.py`、`frontend/tests/deepseek-tool-calls-guard.spec.ts` 及本地假响应检查 C24–C26。覆盖错误构建、真实开关、旧目录、并发重启、异步外发、重复或缺失审计、误配零提交。同步 `docs/maintenance.md` 和 `openspec/README.md` 的专项入口，旧专项默认仍跳过。
- [x] 5.2 在 `frontend/tests/submission-api.spec.ts` 的原生隔离入口跑一次完整跨端合成对照。验证 L9、L13、L15–L18、T41–T48、E25–E29、C21 的实际提交、工作分配、查询、来源、报告、操作和回读。在验收记录中列出前后证据、测试命令、零真实外发及未覆盖项。执行相关类型检查、变更严格校验和差异检查。
- [ ] 5.3 在 1–5.2 完成后执行 C25 的唯一一次真实研究，按 C24、C26 处理误配与失败。用原题从未编辑的自动提案跑到一份正式报告、一次同稿轻量审阅和刷新回读，真实修订零次。按实跑方案逐项填写 `acceptance-record.md`，报告真实查询及金额完整性。仅在联合必验项全部通过后勾选本项。

## Workflow follow-up

- 某阶段失败时保存该次现场，继续可以安全开展的离线诊断。未通过或未验证的必验项保持未勾选，不能付费重开、伪造通过或提前归档。
- 仅在本变更全部完成后运行 `openspec archive recommend-selectable-research-directions`，检查合并后的主规范。保持旧变更及其验收状态独立。
- 按 `openspec/README.md` 运行 `openspec validate --all --strict`、`git diff --check`，仅暂存本变更，运行 `git diff --cached --check`。通过后执行一次包含变更 ID 的本地 `git commit`，报告短哈希，不推送。
