# Tasks

继续原在途变更，保留此前 13 项的历史完成记录及工作区实现。首次真实验收停在提案阶段，原 4.3 仍未通过，已顺延到 8.1。**从 5.1 开始，完成第 5–7 组后才使用本次新增授权**。不直接重跑旧用例，不把旧记录改成通过。

## 1. 复现异常与统一调用边界

- [x] 1.1 用合成受理库构造 T26 和合法收尾对照。通过实际主管入口、任务持久化和父图运行，记录修复前三份笔记、40 个去重来源、两次主管逻辑操作、仅一轮决定及缺主题异常。用例不读取用户任务库或失败原始响应。
- [x] 1.2 在同步、异步研究工具决策之间共享完整性分类、工具白名单、身份与 schema 校验。扩展 `tests/test_model_transport.py` 和 `tests/test_model_responses.py`，用真实格式的本地协议响应验证 C14、T30 的完整坏 JSON、缺字段、断流与永久失败。
- [x] 1.3 实现 C11–C13、C15 的安全反馈与一次物理纠正上限。用 `tests/test_usage_accounting.py`、`tests/test_structured_output_stream.py` 及定向请求捕获核对修订、材料、两处错误合并、脱敏、重试序列和原有预算。将模型读取、参数纠正与工具重试区别写入 `docs/maintenance.md`。

## 2. 主管与研究员按角色复验

- [x] 2.1 统一主管每轮准入及首轮 JSON 回退，修订工具说明和提示词。扩展 `tests/test_full_workflow.py`、`tests/test_research_budget.py`，覆盖 T26–T30 的纠正收尾、补查、并行有效项保留、身份歧义及无余额。断言落库任务、各层实际请求和工具配对。
- [x] 2.2 按受理范围处理缺少可选 ID 的合法分工。用 `tests/test_research_scope_closure.py` 核对 T31、已有 T9–T11 的实际委派事件、Worker 输入和查询，三个不同研究目标不能被扩为同一题目，对象专属条件不能错配。
- [x] 2.3 实现 T32–T34 的保留成果收束，复核有材料、仅回退原文、无材料、待答、待对账与末轮边界。用 `tests/test_research_coverage.py` 和父图定向测试核对策略 2 的正文、来源、一次审阅、具体限制与旧协议兼容。
- [x] 2.4 接入研究员工具入口，沿用任务内检索复用、真实工具重试及权限检查。用 `tests/test_research_agent_skills.py`、`tests/test_research_worker_queue.py` 覆盖 E18–E21，并核对进程内与独立 Worker 在混合调用、纠正耗尽时的外发次数和笔记内容。

## 3. 持久化、恢复与用户回执

- [x] 3.1 按原操作记录请求尝试与纠正机会，使最终决定、任务和业务结算一致。用 `tests/test_usage_accounting.py` 和 `tests/test_submission_journal.py` 注入 S11–S12 各中断点、重复恢复及租约竞争，验证无孤立派发、无重复外发、计量不丢失。
- [x] 3.2 实现 S13–S14 的历史缺决策对账，覆盖实际剩余额度、实际耗尽、未知回执、错误身份和已保存决定。用合成旧库及 `tests/test_atlas_native_checkpoints.py` 验证显式恢复、三份成果复用和只读回放。保留原检查点与权限边界。
- [x] 3.3 同步 `frontend/docs/backend-contract.md` 和 `docs/maintenance.md` 的诊断、计量和恢复说明。核对回执、检查点与工作台解释一致，禁止把缺决策显示为额度耗尽。用 `frontend/tests/live-recovery.spec.ts`、`frontend/tests/report-delivery.spec.ts` 定向断言可信交付、重新读取及无新权限。涉及前端代码时运行 `npm.cmd --prefix frontend run typecheck`。

## 4. 离线集成与真实 DeepSeek 验收

- [x] 4.1 在现有专用隔离入口增加聚焦的浏览器用例，使用真实受理、主管、账本、父图和本地模型及搜索替身。经确认触发 T26 和 T32，检查写作、同稿审阅、报告已生成、刷新不重发。另用 S13 验证原受理的显式恢复和重启回读。记录命令、各次请求及真实外发为零的证据。
- [x] 4.2 实现 [专项实跑方案](live-acceptance.md) 的单独入口和按次配置检查。在无真实外发下验证 C16 的误连、替身冲突、未启用、错误修订和角色回落都不会启动真实研究。把启动条件、费用和操作步骤同步至维护手册。
- [x] 4.4 在 `acceptance-record.md` 分列 C11–C17、T26–T34、E18–E21、S11–S14 的验证入口、实际结果与未验证范围。记录模型是否自然触发纠正、用量、真实任务和交付的独立结论。执行 `openspec validate validate-and-retry-agent-tool-calls --type change --strict` 和 `git diff --check` 并记录结果。

## 5. 确认独立问题并保留旧协议

- [x] 5.1 建立可提交的合成反例。用本地构造的两个对象、一组含三问、三个分组、旧单项合并和三个标题漏一问等提案，从真实提案校验走到确认与实际研究员入口。在 `tests/test_research_scope_closure.py` 中记录修复前 T35–T36 两种失败，包括准入三项但研究员同题，以及误拒两项。不得读取私人任务库。
- [x] 5.2 在现有预研决策和受理中实现问题映射、确认版本、对象与限定绑定，以及自填和排除处理。通过 `tests/test_scoping_contract.py`、`tests/test_scoping_service.py` 的 L5–L7、旧确认、过时标签页、未知版本、顺序及枚举对照，核实无新增正常外发。
- [x] 5.3 工作台提供可独立选择的叶项，保持 v1 严格读者兼容。同步 `frontend/docs/backend-contract.md`、`docs/architecture-decisions.md`。通过前端类型检查及提案定向测试，验证分组变化、撤销、添加、切换、刷新与相同最终选择等价。检查实际确认请求和后端快照。

## 6. 一次构造任务并按问题收束

- [x] 6.1 统一正常、首轮回退和纠正后的任务构造及去重。准入后移除执行、调查和重放时的主题重建。用 `tests/test_agent_tool_calls.py`、`tests/test_research_scope_closure.py` 覆盖 T35–T39 及原 T26–T31，检查各阶段真实目标、研究员消息和越界拒绝。验证同题多任务、多问共用一次任务及真正重复只执行一次。
- [x] 6.2 将最终计划、身份、输入摘要、任务登记与业务结算绑定。用 `tests/test_tool_decision_recovery.py`、`tests/test_tool_call_workers.py`、`tests/test_research_worker_queue.py` 验证 S15–S17。比较进程内、独立 Worker、重启和显式恢复后的目标及用量，覆盖资格变化、并发领取、旧记录和未知回执。记录兼容和回滚步骤。
- [x] 6.3 改造范围投影、材料绑定与停止逻辑。用 `tests/test_research_coverage.py`、`tests/test_research_budget.py`、`tests/test_usage_accounting.py` 验证 T40、E22–E23、C18。核实只对真实必要缺口取证，未判断、材料不足、待对账与预算耗尽分开处理，分组和重复验证零额外外发。
- [x] 6.4 让初稿、整体审阅与显式修订共享同一问题范围。用 `tests/test_report_evidence_control.py`、`tests/test_full_workflow.py` 和工作台定向用例检查 L8、E24、T32–T34 的可写条件、同版引用、具体限制与先交付后审阅。保留无材料、用户待答和原恢复权限对照。

## 7. 贯通离线验收与真实调用保护

- [x] 7.1 在 `frontend/tests/submission-api.spec.ts` 的原生隔离入口跑两份等义提案，比较确认、计划、队列、实际研究员消息、查询、来源、写作、审阅、重启与读取。通过改变目标或丢掉某问题的负例证明断言有效。记录各阶段对照与零真实外发，不能只比较任务数。
- [x] 7.2 按 [实跑方案](live-acceptance.md) 更新浏览器专项、配置守卫、构建指纹、异步搜索审计和只读导出。用 `tests/test_tool_calls_live_guard.py`、`frontend/tests/deepseek-tool-calls-guard.spec.ts` 及本地假响应覆盖 C16、C19–C20。验证合并标题不早退、缺项不误放行、旧目录不重发、错误构建零提交、审计缺失和重复可检测。同步 `docs/maintenance.md` 与 `openspec/README.md`。
- [x] 7.3 将 L5–L8、T35–T40、S15–S17、E22–E24、C18–C20 离线结果、原相关回归结果和未验证内容写入 `question-plan-acceptance.md`，保留原始验收记录。检查定向命令、实际外发计数、身份关联和浏览器证据，运行变更严格校验和 `git diff --check`。

## 8. 一次联合真实验收

- [ ] 8.1 承接原 4.3，依据新增授权按 [实跑方案](live-acceptance.md) 使用新构建、新目录、同一公开题目执行 **一次** C17 真实浏览器任务。核对六角色 DeepSeek、真实取证、问题与任务对应、正式成功、可回查引用、同稿审阅、刷新和费用。将 C17 与 C19–C20 的实跑结果附入新验收记录，分别说明自动提案质量、执行、交付及综合判定。全部必验条件满足后勾选，失败保留现场，不再付费重跑。

## Workflow follow-up

本次新增实跑已执行，研究 `d182b404` 的原生 run 返回 success，但业务状态 failed，没有正式任务或报告。8.1 保持未勾选；只读对账、预算绑定修复及后续离线复核见 [本次验收记录](question-plan-acceptance.md)。没有付费重跑，保持未归档。用户随后明确要求本地 commit，本次按该新指示提交实现、测试、规范与失败记录，不将提交视为验收通过或变更完成。

- 按实际完成情况勾选。存在未通过或未验证的必验项时保留在途变更，报告具体阻塞与可复核证据。完成实现与验收后执行 `openspec archive validate-and-retry-agent-tool-calls`，核对合并的五份主规范。
- 归档后运行 `openspec validate --all --strict`、`git diff --check`，只暂存本变更文件并检查 `git diff --cached --check`。通过后按 `openspec/README.md` 执行一次包含变更 ID 的本地 `git commit`，报告短哈希，不自动推送。
