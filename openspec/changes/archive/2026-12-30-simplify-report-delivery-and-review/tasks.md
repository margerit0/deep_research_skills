# Tasks

按 [设计](design.md) 的兼容边界实施。场景编号见七份增量规范，A1 至 A7 与 H1 至 H3 见 [验收矩阵](acceptance.md)。每项连同相应的测试和文档完成后再勾选。

## 1. 固定样本和策略

- [ ] 1.1 使用 `tests/fixtures/report_revision_baseline.json`、`tests/evidence_control_fixtures.py` 和脱敏等价记录建立 H1、H2、H3 及陌生主题。用离线夹具测试核对旧统计、原始失败回执、连续字节、摘要、缺失字段及两类反例，记录合成数据差异。无本机历史库也能执行。
- [x] 1.2 在服务配置、标准研究受理、按次配置和工作台能力读取处固定策略版本。更新 `frontend/docs/backend-contract.md` 的协商、旧客户端和旧命令示例。用 `tests/test_run_configuration.py`、提交及流程绑定测试验证 C6，覆盖新旧读者对同一稿件分别协商及未知版本被拒，原摘要和已有预算不变。
- [x] 1.3 在实际外发处为轻量步骤限制一次请求并按动作、稿件分别计量。用 `tests/test_usage_accounting.py` 与失败传输替身验证 C4、C5 的预留、已发、未知、重试、纠正、复用和幂等。同步记录计量口径和未实测费用。

## 2. 范围、证据与研究收束

- [x] 2.1 在受理范围、主管工具输入、改派和 Worker 中固定维度标识及适用关系。用 `tests/test_full_workflow.py`、`tests/test_research_worker_queue.py` 和范围定向测试验证 T9、T10、T11。排除对象和伪造标识不派发。更新 `docs/architecture-decisions.md` 的授权说明。
- [x] 2.2 按适用对象、受理任务及来源版本合并覆盖，分离计划拒绝与执行失败。用 `tests/test_research_coverage.py`、`tests/test_research_budget.py` 对照 A1、T12、D5，验证乱序、冲突、末轮收束、补答和错误同名来源，不新增主管调用。
- [x] 2.3 核对网页摘要真实结束原因和回退，保留原始材料及成功缓存。用 `tests/test_source_evidence.py`、`tests/test_research_material_cache.py` 和摘要替身验证 E7 的连续及非连续失败，记录可确认原因与未知项。
- [ ] 2.4 在主管、写作和后续报告操作中复用有界材料，过滤内部调度诊断。以 H2、H3 捕获实际输入，验证 A2、E8、E9 的证据归属、限定、预算和局限。无有效笔记且无合规回退材料仍禁止写作。

## 3. 交付与一次整体审阅

- [x] 3.1 在 `research_agent_full.py`、报告流、状态和版本存储中先保存可信正文，再开始轻量审阅。用 `tests/test_report_streaming.py`、报告版本回读测试和前端报告测试验证 D1、D2、D4、P2，覆盖审阅异常不撤回正文。同步交付、研究和发布字段的契约。
- [x] 3.2 实现五类三级审阅、原文预算、同稿位置与来源校验和公开安全投影。用离线轻量审阅替身、前端回读和不可用结果测试验证 R11、R12、R13、R14、R19。核对完整模型输入、成功和失败返回、同稿历史及隐私字段，补齐公开协议示例。
- [x] 3.3 在轻量入口移除对严格审核、逐条证明、旧修订规划和额外请求的依赖，隔离仅供旧契约使用的调用。用轻量请求烟测和旧协议回归验证 R18，并在 `docs/architecture-decisions.md` 明确各自执行范围。

## 4. 统一受理与整稿修订

- [x] 4.1 对齐 `submission_api.py`、恢复持久化和执行前检查。使用同一动作、原配置、父运行、父稿和检查点判定并公开安全原因。以 `tests/test_submission_journal.py`、`tests/test_evidence_control_public.py` 验证 S5、S6、S7、R20，更新工作台请求与冲突示例。
- [ ] 4.2 增加旧候选稿只读适配。H3 用真实保存事件和原始无坐标线索走受理回执及派发，验证 S8、S9。覆盖无效摘要、错误归属、损坏授权和旧命令，不能预修改历史记录或单独依赖展示意见。记录历史会话的恢复边界。
- [x] 4.3 实现显式整稿写作、新旧版本保存、独立复查和默认选择。用报告流、版本存储、前端报告回读和显式动作代码验证 R15、R16、R17、R21 与 D3。检查写作收到完整原稿和实据，无变化或复查失败不丢旧稿。
- [x] 4.4 在写作与复查前后注入中断、双客户端提交和结果未知。用 `tests/test_evidence_control_integration.py`、`tests/test_atlas_native_checkpoints.py` 的离线用例验证 S10、P2、C5。旧严格断言失败项已记录为新默认策略冲突。

## 5. 工作台与端到端验收

- [x] 5.1 更新 `liveSchema.ts`、`live.ts`、报告版本读模型、本地持久化与回放。用 `evidence-control-protocol.spec.ts`、`live-report.spec.ts` 和历史恢复用例验证 D4、P1、P2、R19，确认完整新稿不会被误判缺失或严格发布。补齐 `frontend/docs/backend-contract.md` 回读示例。
- [x] 5.2 在报告卡片、会话、运行图和导出中实现 D1、D2、D3、D6。通过报告交付、协议和恢复用例检查审阅挂起、版本切换、窄屏、键盘、失败提示、复制与下载。更新 `frontend/docs/report-delivery.md`。
- [ ] 5.3 工作台用真实回执生成修订、重审、补证和只读提示，点击前再核对动作及费用。执行 A5 的浏览器到后端往返，至少覆盖 H3 和一份新稿，检查实际 POST、返回记录、写作输入、版本重读及无权限对照。不能以预制回执或直接预留恢复操作代替。
- [x] 5.4 运行已具备的 A1 至 A7 定向离线回归及工作台类型检查，提交可复查的验收记录，按组区分替身、真实执行、阻塞和未验证内容。更新 `openspec/README.md` 的测试入口和当前默认行为，保留历史验收的原始口径。

## Workflow follow-up

- 全部实施和验收完成后运行 `openspec validate simplify-report-delivery-and-review --type change --strict`，再用 `openspec archive simplify-report-delivery-and-review` 归档。核对合并后七个能力的要求，确认旧严格步骤没有重新成为默认要求。
- 按 `openspec/README.md` 运行 `openspec validate --all --strict` 和 `git diff --check`，仅暂存本变更，复核暂存差异并运行 `git diff --cached --check`。通过后执行一次包含变更 ID 和摘要的本地 `git commit`，报告短哈希，不自动推送。
