# Tasks

全部 20 项实施与离线验收已完成，变更于 2026 年 12 月 29 日归档。实际对比、检查结果和未验证范围见 [实施验收记录](../../../../docs/research-cost-and-revision-acceptance.md)。

按 [设计](design.md) 和 [联合验收](acceptance.md) 实施，各组完成后再勾选。测试使用离线替身和临时库。括号中的文件为现有入口，可按职责补充分组。只运行涉及改动的检查。

## 1. 固定基线与配置

- [x] 1.1 用固定搜索结果、失败序列、模型响应和虚构价格创建可复用的脱敏基线，按 C6、R1、R2 先复现计数、定位和截断问题，保留原策略结果。无 `.local` 或开发服务时也能运行。
- [x] 1.2 在公开目录、提交选择和受理快照增加版本化三档策略，保留历史意图摘要与工作流边界。用 `tests/test_run_configuration.py` 及 `tests/test_submission_journal.py` 覆盖 C1，验证旧档案和无策略恢复。
- [x] 1.3 在标准工作台配置区展示档位、额度和默认值，受理后固定。用 `frontend/tests/live-submissions.spec.ts` 验证旧服务不发送字段、恢复不改档。同步 `frontend/docs/backend-contract.md` 的能力协商、旧字段与快照说明。

## 2. 请求计量与可核对费用

- [x] 2.1 增量迁移受理库，按研究、逻辑操作与外发尝试保存身份、状态、Token、金额和计价修订。用临时库覆盖 C2、C5 的重复结算、迟到用量、缺失分量和多币种，检查旧库仍能回读。
- [x] 2.2 接入预研、简报、主管、调查、压缩、摘要、搜索、写作、核验、手动修订和补证。用 `test_activity_events.py`、`test_model_transport.py`、`test_model_responses.py` 及相关调用替身证明兼容路径、失败及重试只计一次，流式累计值不重复相加。
- [x] 2.3 实现回执用量摘要、前端独立运行与研究总量视图。用 `test_event_journal.py`、`activity-events.spec.ts` 和 `node-timing.spec.ts` 验证 C5、C6 的对账、脱敏与缺失降级。同步工作台契约及节点用时说明。

## 3. 全局预算与证据效率

- [x] 3.1 覆盖本地与外部 Worker 的预留、派发、释放、未知回执、补答和改派。用 `test_research_worker_queue.py`、`test_research_budget.py` 验证 C2、C3 的并发上限、单任务既有边界和恢复不重置。
- [x] 3.2 实施初查、交叉核对与必要补查的分配及阶段结转。主管按用户方向、指定页面和冲突判断停止，保留真实覆盖缺口。用 `test_full_workflow.py` 与 `test_research_agent_skills.py` 验证 C7 及三档提前停止。
- [x] 3.3 在真实摘要派发边界计数，优先使用本地摘录，复用同版成功结果，限制连续失败。用 C4 和 `test_source_evidence.py` 核对摘要重试、在途竞态及完整存档不丢失。
- [x] 3.4 限制主管与写作派生材料，保留原有检索、压缩及可追溯原文。用 C8 捕获实际传入模型的内容并检查重复字段。同步 `docs/maintenance.md` 的档位、停用、额度耗尽、缺口和恢复操作。

## 4. 结构化核验与修订

- [x] 4.1 在现有审核步骤中保留完整问题、验证位置、关联和证据，分离展示裁剪与规划。用 `test_review_batches.py`、`test_report_revision_gates.py` 覆盖 R1、R2 的多编号、0 号、前缀、同批独立证明及第十二条之后的真实阻断。
- [x] 4.2 增加跨稿身份、变更映射及不可比状态，分开统计位置和问题。用 `test_report_claims.py`、`test_report_repair.py` 验证编号变化、同句重复、拆并和同稿重审均不虚报解决。
- [x] 4.3 实现问题分组、整组暂缓、最多十二个局部编辑位置和第二次写作逐组授权。用 R2、`test_report_revision_budget.py` 及 `test_full_workflow.py` 核对完整进展、真实写作次数和停止原因。
- [x] 4.4 在实际摘录送审前补齐同版连续语句并重新生成锚点。用 `test_report_review_support.py` 对 R3 的正反例核对独立摘录输入、其他限定和预算，不能靠只检查初次可见窗口通过。
- [x] 4.5 将引用修正、局部修改、必要整稿、显式补证和无可执行操作分开，保留未授权区间和正式发布门槛。用 R4 与 `test_report_resume.py` 检查错误地址、同版替代、无授权、未知回执与零重复写作。同步 `docs/architecture-decisions.md` 的决策规则和契约中的问题字段。

## 5. 防止修订退化与工作台联动

- [x] 5.1 实现可比较性判断、默认保留稿选择、最新审核和可执行父稿的独立归属，历史记录只读。用 R5、R6 和 `test_submission_journal.py` 验证中断恢复、父稿漂移、退化稿及真正通过稿。
- [x] 5.2 更新报告确认与历史回读，让经验证的各个完整稿能按自身审核查看。用 `report-review-recovery.spec.ts`、`live-recovery.spec.ts` 验证 R6、R7，禁止旧稿获得新稿的动作或证明。
- [x] 5.3 在现有卡片展示版本切换、实际修改、复用、未解决与暂缓、停止和保留原因。用 `report-delivery.spec.ts` 和 `live-report.spec.ts` 验证提前交付、移动布局、定位、风险导出和只读操作零执行。更新 `frontend/docs/report-delivery.md` 和工作台契约。

## 6. 联合验收

- [x] 6.1 用同一批离线数据对照两套策略，按验收清单第 5 节交付成本、质量和未验证范围。核对是否转移成本或靠遗漏条件减少请求，记录实际差异及超过参考值的原因。
- [x] 6.2 只复核上述受影响的后端和前端用例、前端类型、变更严格校验及 Git 差异。提交实施验收记录，区分历史、离线替身、真实运行与尚未验证项目，核对无凭据、私人数据或环境文件混入。

## Workflow follow-up

- 所有实施任务完成并验收后，再运行 `openspec archive control-research-costs-and-revise-reports`，检查七份合并后的主规范及归档内的文档链接。
- 运行 `openspec validate --all --strict` 和 `git diff --check`。按 `openspec/README.md` 只暂存相关实现、测试、说明、规范及归档，检查待提交差异，运行 `git diff --cached --check` 后执行一次本地 `git commit`，信息含变更 ID。报告短哈希，不自动推送。
