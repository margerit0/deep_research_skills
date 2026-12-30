# Tasks

按 [设计](design.md) 和 [验收矩阵](acceptance.md) 实施。每项在实现及指定证据齐备后勾选。现有单次交付、轻量复查和默认稿保护继续生效。

## 1. 固定反例并核对研究必要性

- [x] 1.1 按样本 S 建立脱敏双主题夹具，补充到现有稳定交付夹具或专用测试。证明旧逻辑或旧回执确实触发错误关联、其余引用退化和原因丢失。记录合成数据与历史统计的差异，测试不依赖个人库。
- [x] 1.2 在受理关系、轻量主管工具及覆盖结算中分清必要条件、额外比较、定位链接和必读页。用 `tests/test_research_scope_closure.py`、`tests/test_research_coverage.py` 验证 A1 正反例。同步 `docs/architecture-decisions.md` 中的判定边界。
- [x] 1.3 更新主管可见材料选择及短标识绑定。用实际序列化输入和 `tests/test_research_budget.py`、`tests/test_research_scope_closure.py` 验证 A2 的双方依据、窗口不足、顺序扰动、恢复和零额外请求。记录选择规则。

## 2. 保留可信的具体原因

- [x] 2.1 在现有轻量决策中记录受控分类与已验证材料关系，结算时关联对象、必要项、未解决状态及实际执行限制。用 `tests/test_research_coverage.py` 和 `tests/test_full_workflow.py` 核对 A2、A3 的待判断、真冲突、口径差异、真实任务失败、重试恢复和缺口消解。
- [x] 2.2 完成检查点、回执的兼容公开处理。用 `tests/test_evidence_control_public.py`、`tests/test_submission_journal.py` 跑 A3 的连续两次处理、旧记录、越权、未知版本、私密字段和局部损坏对照。同步 `frontend/docs/backend-contract.md` 字段、示例和回退策略。

## 3. 保护当前稿的原文依据

- [x] 3.1 分开解析父稿意见与当前稿编号，修复多版本和无编号的归属。用 `tests/test_source_evidence.py`、`tests/test_stabilize_delivery_materials.py` 核实 A4 编号重排、同网址双版本、无关高相似网页、唯一文字线索和歧义对照。
- [x] 3.2 在实际修订与复查中为必要引用、修改处和关键反例保留可读原文，逐项记录可见范围。用 `tests/test_stabilize_report_actions.py`、`tests/test_stabilize_delivery_materials.py` 捕获请求，核对 A4 两个主题、表头和数据、完整条件、受限窗口、跨消息预算与真实传输次数。同步 `docs/stabilize-delivery-materials.md`。
- [x] 3.3 按稿件和审阅身份公开必要的材料限制。用 `tests/test_evidence_control_public.py`、`tests/test_stabilize_report_actions.py` 检查只读回放、错误归属、同稿不复查、不同稿仅一次复查以及重要意见保留默认稿，更新公开契约。

## 4. 工作台原因与阅读体验

- [x] 4.1 完成前端公开字段校验、缓存合并、原因去重与统一展示数据。运行 `frontend/tests/evidence-control-protocol.spec.ts` 相关用例验证 A3、A5 的新旧组合、失效扩展、跨研究隔离和过期状态。检查无私有字段进入存储。
- [x] 4.2 实现卡片首条摘要、可展开原因、相关依据和核对建议。接入会话、标准图、流程图及检查器。用 `frontend/tests/evidence-control-delivery.spec.ts`、`frontend/tests/workflow-execution.spec.ts` 核对 A5 两类视口、键盘、触屏、焦点和独立数量，保存截图，更新 `frontend/docs/report-delivery.md`。
- [x] 4.3 完成切稿、刷新、复制和下载的独立提示。用 `frontend/tests/stabilize-report-delivery.spec.ts`、`frontend/tests/report-delivery.spec.ts` 验证 A6 的版本归属、正文不变、权限及无重发。执行 `npm.cmd --prefix frontend run typecheck`，同步导出说明。

## 5. 联合验证

- [x] 5.1 按工作台契约 1B 专用隔离入口扩展 `frontend/tests/submission-api.spec.ts`，验证 [验收矩阵](acceptance.md) 末尾的真实本地后端到浏览器链路和重启回读。记录身份、隔离、真实外发为零、替身调用计数和只读操作证据。
- [x] 5.2 在本变更的 `acceptance-record.md` 逐组登记 A1–A6 的命令、结果、脱敏证据及未测范围。核对全部 15 个场景、兼容回归和相关文档。执行 `openspec validate explain-research-gaps-and-preserve-citations --type change --strict` 及 `git diff --check`。有必要验收未通过时保留在途变更和未勾选项。

## Workflow follow-up

- 所有实施任务和必要验收完成后运行 `openspec archive explain-research-gaps-and-preserve-citations`，核对三项合并后的主规范及归档内链接。新增测试入口同步到 `openspec/README.md`。
- 归档后运行 `openspec validate --all --strict`、`git diff --check`，检查暂存范围和 `git diff --cached --check`。按 `openspec/README.md` 只提交本变更，执行一次包含变更 ID 的本地 `git commit`。报告短哈希、通过及未验证范围，不自动推送。
