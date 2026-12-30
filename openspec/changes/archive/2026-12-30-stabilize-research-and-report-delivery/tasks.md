# Tasks

按 [设计](design.md) 和 [验收矩阵](acceptance.md) 实施。A0 的隔离保护须先于任何会提交研究的用例生效。每项完成实现、相应测试及文档后再勾选。旧归档的勾选状态不计入本次完成度。

## 1. 建立离线验收边界

- [x] 1.1 为 `frontend/tests/submission-api.spec.ts`、Playwright 启动配置和 `tests/atlas_submission_server.py` 建立公共隔离入口。用受控错误目标验证 C7、C8 的直连成功但代理 404、不同身份、检查后路由切换和重启。校验首问前即拦截，正常目标业务写入为零。更新 `frontend/docs/backend-contract.md` 的专用端口和身份检查。
- [x] 1.2 隔离测试凭据、代理、追踪、存储和子进程外发。用 A0 的 C9、C10 正反例检查真实外发为零、专用库有预期回执、错误路径拒绝。复核 `tests/test_run_configuration.py` 的七个 Tavily 失败用例及代理专项，记录独立临时目录与进程级配置到 `docs/maintenance.md`。
- [x] 1.3 建立可提交的 H1、H2、H3、H4 和 N 脱敏夹具及说明。扩展 `tests/test_evidence_control_fixtures.py` 或对应专用测试。无个人库时逐项核对旧统计、身份、事件连续性、摘要、未填坐标、错版、用量缺失及合成差异。历史回读与新执行分开，先保留可重现旧缺陷的断言。

## 2. 范围和研究收尾

- [x] 2.1 在受理快照、简报、工具参数、任务和查询处落实对象、方向、维度及适用关系。用 `tests/test_research_agent_scope.py`、`tests/test_full_workflow.py`、`tests/test_research_worker_queue.py` 执行 A1，核对 H3 六个首次输入与 H4 排除对象的实际查询数。更新 `docs/architecture-decisions.md` 的授权边界。
- [x] 2.2 分开记录拒绝计划、实际派发、失败、补答与未知回执，修正受理统计、工具反馈和工作台任务展示。用 A1 的 T16 及真实失败对照在 `tests/test_full_workflow.py`、`tests/test_submission_journal.py` 和 `frontend/tests/live-recovery.spec.ts` 核对四派四成、零假失败、无错误改派。同步公开回执说明。
- [x] 2.3 同时调整轻量主管工具结构、提示、材料绑定和覆盖对账。用 `tests/test_research_coverage.py` 验证 A2 的短标识、合法同义改写、冲突、后到材料和恢复。检查实际传给模型的工具定义不再要求生成技术字段，原严格记录仍可读。
- [x] 2.4 落实已有材料足够、无有效下一步、有效缺口和预算耗尽的分支。用 `tests/test_research_budget.py`、`tests/test_full_workflow.py` 和独立 Worker 回归执行 A2。核实额外主管调用为零、真实限制保留、无材料不写作。同步 `docs/architecture-decisions.md` 的收尾条件。

## 3. 有界材料与交付

- [x] 3.1 在主管、写作、审阅、修订、复查中复用同版来源及任务引用映射。用 `tests/test_source_evidence.py`、`tests/test_research_material_cache.py` 与实际报告输入捕获执行 A3，核对 H4 两段关键依据、原文总量、三档笔记、网页摘要失败与回退。同步材料预算和未展示范围说明。
- [x] 3.2 按受理策略分流初稿和已有命令，先持久化可信完整稿并交付，再独立审阅。用 `tests/test_report_streaming.py`、`tests/test_report_version_storage.py`、`tests/test_report_resume.py` 验证 A4 的审阅挂起、终态前重启和事件过期，检查旧严格路径独立可用。更新交付契约。
- [x] 3.3 实现独立审阅摘要、同稿历史、旧轻量记录适配和状态校验。以 `tests/test_evidence_control_public.py`、`tests/test_report_review.py` 及新增轻量用例覆盖 A4 的合法空意见、损坏结果、H4 错误通过及跨稿归属。核对公开隐私字段，更新 `frontend/docs/backend-contract.md` 的版本示例。
- [x] 3.4 在实际传输处限制单次外发，采集响应及流中的已知用量，保留缺失与迟到计量。用 `tests/test_usage_accounting.py` 和失败传输替身执行 A7，逐档对照外发断言表、原预算与旧命令，更新计量说明。

## 4. 操作、修订与工作台

- [x] 4.1 对齐读者协商、旧候选稿适配、服务端回执、事务受理和派发前校验。用 `tests/test_submission_journal.py`、`tests/test_evidence_control_public.py` 执行 A5。验证 H3 旧配置下的新命令可受理，授权损坏、错稿和越权时拒绝，非报告恢复不携带新动作。同步回执、动作、费用及冲突示例。
- [x] 4.2 实现显式整稿写作、同稿重审、独立补证、不同稿复查及默认版本保护。用 `tests/test_evidence_control_integration.py`、`tests/test_report_version_storage.py`、`tests/test_atlas_native_checkpoints.py` 和隔离故障用例完成 A5、A6。无变化不复查，写作与复查断流或重复提交不重发，重审不能命中旧失败冒充新结果。更新版本选择说明。
- [x] 4.3 统一工作台回执、版本、缓存、活动回放、会话、运行图、审阅栏目和导出。运行 `frontend/tests/evidence-control-protocol.spec.ts`、`report-delivery.spec.ts`、`live-report.spec.ts`、`report-review-recovery.spec.ts` 的相关新旧用例及类型检查。验证 A4、A6 的键盘、窄屏、切稿、复制下载和旧字段冲突，更新 `frontend/docs/report-delivery.md`。
- [x] 4.4 在 A0 通过的专用环境用真实工作台与后端完成 A5。分别用 H3 和新 H4 从 GET 到点击、POST、写作、复查、重启回读。保存两条正例及拒绝对照的脱敏证据。复查原九个 `report native:` 用例，旧语义明确走旧策略并另测新版。不得删断言、跳过或仅凭按钮出现判定通过。

## 5. 联合验收

- [x] 5.1 核对 A0 至 A7 的定向结果、缺陷修复前后对照和上次 18 项追踪表。在 `acceptance-record.md` 填写可复核证据，区分真实本地执行、替身调用和未测线上效果。同步 `openspec/README.md` 测试入口。确认所有必要离线组通过、无未解决的相关失败、无真实外发或正常库污染。对照 [交接说明](handoff.md) 核对范围，运行变更严格校验和 `git diff --check`。

## Workflow follow-up

- 只有上列任务全部完成、A0 至 A7 均有通过证据且 `openspec validate stabilize-research-and-report-delivery --type change --strict` 通过后，运行 `openspec archive stabilize-research-and-report-delivery`。检查四项主规范合并结果和保留场景。若有阻塞，保留在途变更、失败证据及未勾选项，继续可独立完成的工作。
- 归档后运行 `openspec validate --all --strict` 和 `git diff --check`。按 `openspec/README.md` 仅暂存本项实现、测试、相关文档、主规范及归档记录。复核 `git diff --cached --check` 后执行一次含变更 ID 的本地 `git commit` 并报告短哈希，不自动推送。
