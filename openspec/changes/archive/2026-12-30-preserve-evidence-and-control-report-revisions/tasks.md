# Tasks

按 [design.md](design.md) 实施，用 [acceptance.md](acceptance.md) 的编号记录验证结果。以下复选框只记录实施进度。每组随实现提交相应夹具、回归和文档，测试使用离线替身，不提交本机运行资料。

## 1. 固定范围和证据基线

- [x] 1.1 为 L1、L2、T2、T3、L3 构建脱敏的七任务、四轮主管、单稿 42 个位置的公共夹具。核对 47/47/59/67 的来源轨迹、排除项与四组固定正文材料依赖，确认移除任务对证明集合的影响与表 B 一致。
- [x] 1.2 在确认、简报、正常委派与结构化回退中沿用同一受理范围。扩展 `tests/test_scoping_service.py` 和 `tests/test_full_workflow.py`，对 L1、L2 记录实际输入和任务，确认合法方向编号不能恢复排除项。
- [x] 1.3 将范围核对延伸到改派、独立 Worker 和恢复，区分定位链接、必读与允许来源。用 `tests/test_research_requirements.py`、`tests/test_research_worker_queue.py` 覆盖 L1、L2 和补答隔离，更新 `docs/architecture-decisions.md` 中的范围优先级。

## 2. 保留引用归属和研究记录

- [x] 2.1 在切分前提取任务局部引用，关联实际来源、版本、区间和使用记录。用 `tests/test_source_evidence.py` 验证 E1、E5 的七个同号来源、同名异页、片段、异研究和错版负例，确认缺失映射不能充当可用证明。
- [x] 2.2 按完整单元分配主管和写作材料，核算各档最终发送长度，保护网址、代码、限定与工具配对。扩展 `tests/test_research_budget.py`，对 E1–E3 比较原始、仅改断句及新算法三组实际输入，核对零新增截短网址、保留项逐一可追溯及关键项未丢失。
- [x] 2.3 汇总全研究证据状态，区分任务未命中、未展示与全局取证结果。在 E4–E6 上验证 2065 字符正文、反例、乱序、重复投递和重建一致性，核对原证据保持不变。将记录含义和排障方式写入 `docs/maintenance.md`。

## 3. 覆盖核对与有界派发

- [x] 3.1 在现有决策中绑定对象、必要维度、同版证据与判断，保留未决和消解记录。扩展 `tests/test_research_budget.py` 覆盖 T5–T7 的单页误判、冲突换序、空轮、明确消解和真实充分正例，断言重放结果相同。
- [x] 3.2 在委派和实际派发前核对具体未决事项，保留有效补答与必要交叉核对。用搜索替身验证 T1、T2、T8 中拒绝项零外发、有效补查获准、并发最后名额只用一次及普通恢复不重置预算。
- [x] 3.3 统一主管提示、计数、阶段结转和末轮收尾。用 `tests/test_full_workflow.py`、`tests/test_research_budget.py` 核对 T3、T4、T7、C1 的三档边界、合法在途结果、无第五轮和提前成功路径。更新 `docs/architecture-decisions.md`，说明覆盖所需的肯定依据。
- [x] 3.4 在独立 Worker、过期租约、补答与重启路径复用相同覆盖和准入规则。用 `tests/test_research_worker_queue.py`、`tests/test_usage_accounting.py` 复核 E6、T8、C1，确认迟到回执不抹除冲突，未知请求不重发。同步维护手册的对账步骤。

## 4. 由完整问题决定操作

- [x] 4.1 在裁剪前保存带版本的原因、位置、策略约束和所需依据，建立只读计划与执行共用的校验。用 `tests/test_report_revision_architecture.py`、`tests/test_report_global_review_safety.py` 校验 R1–R3 的十三项换序、三条展示、短长文案、仅补证限制和损坏结构。比较实际写作目标，不能只比较界面计数。
- [x] 4.2 核对跨段共同否定、回执事实、比较边界和独立限定的操作资格。在 `tests/test_report_repair.py`、`tests/test_report_scope_protocol.py` 验证 R3、R7、R8 的对应位置、成组暂缓、独立项可处理和不得回避核心问题。
- [x] 4.3 将审核已查到的同版相关原文交给修订窗口，校验最后实际可见的逐字区间。扩展 `tests/test_source_evidence.py` 与 `tests/test_review_batches.py`，覆盖 R4–R6 的同名错引、十三处证据、重复摘录、错版和超限暂缓，按对照 C 检查 48000 字符上限及原有范围。
- [x] 4.4 对作者说明进行两步完整核对，重新计算分区和语境变化对证明复用的影响。用 `tests/test_report_claims.py`、`tests/test_report_presentation_protocol.py` 验证 R9、R10 的 37/38、缺失所指段落和夹带外部事实，检查实际重审与复用清单。
- [x] 4.5 将首次建议、显式修改和第二次修订统一到相同的依赖组及预算检查。用 `tests/test_report_revision_gates.py`、`tests/test_report_revision_budget.py` 核对 R1、R2、R6、S1、C2 及既有交叉意见、十二处上限、无进展停止和不可比版本保护。更新 `docs/research-cost-and-revision-acceptance.md` 中的修订验收记录。

## 5. 恢复、接口与工作台

- [x] 5.1 实现版本化的只读建议和覆盖详情，保留旧回执及当前父稿校验。用 `tests/test_submission_journal.py`、`tests/test_report_version_storage.py` 和 `tests/test_report_resume.py` 验证 S1–S4，检查错误身份、未知结构、跨版本、已保存写作和未知请求不产生新权限。更新 `frontend/docs/backend-contract.md` 的字段及兼容说明。
- [x] 5.2 在报告卡片、会话和运行图分开展示交付、研究范围与当前稿核验，区别建议与已执行修改。用 `frontend/tests/report-delivery.spec.ts`、`frontend/tests/report-version-recovery.spec.ts` 验证 L3、L4、S1、S2 的 31/42、单稿无修订、默认稿与操作稿分离、风险导出和不可用状态。更新 `frontend/docs/report-delivery.md`。
- [x] 5.3 用 `frontend/tests/live-submissions.spec.ts` 和 `frontend/tests/report-review-recovery.spec.ts` 核对 S2–S4 的明确点击、刷新、旧稿回读、重复恢复及实际提交次数。运行 `npm.cmd --prefix frontend run typecheck`，核对公开字段无私有正文、凭据或原始提示泄露。
- [x] 5.4 检查研究图和已绑定发布流程的输入输出边界，按 S4、C1 验证旧修订与无策略运行。若改变流程契约源，同步更新注册、导出夹具和流程契约文档，运行 `uv run --locked --extra dev python -m scripts.export_workflow_contract --check` 及索引对应的前后端流程契约测试，核对既有绑定不漂移。

## 6. 计量和整体验收

- [x] 6.1 扩展 `tests/test_usage_accounting.py` 的脱敏回放，验证 C1–C3 的预研与正式运行隔离、金额未知、缓存子集、摘要失败、格式纠正和重复事件。将分阶段计量口径与同输入对照写入 `docs/research-cost-and-revision-acceptance.md`。
- [x] 6.2 用固定输入串联确认、委派、合并、写作、核验、手动修订和重启。核对 L3、L4、T3、R1、R5、R10、S4、C2 的最终请求、终态和工作台一致，确认没有新增专用请求或发布门槛退化。
- [x] 6.3 按验收矩阵记录全部 35 个新增场景及相关历史回归的用例、观测和状态。区分离线结果、真实调用及未验证项，核对所有功能和文档变更。运行 `openspec validate preserve-evidence-and-control-report-revisions --type change --strict` 和 `git diff --check`，确认无未解决的实施差异。

## Workflow follow-up

- 所有实施任务和验证完成后执行 `openspec archive preserve-evidence-and-control-report-revisions`，逐项核对合并后六份主规范和原场景，执行 `openspec validate --all --strict` 与 `git diff --check`。
- 归档并校验通过后按 [OpenSpec 提交规则](../../../README.md#归档后提交) 检查状态，只暂存本变更，运行 `git diff --cached --check`，执行一次包含变更 ID 和摘要的本地 `git commit`。报告短哈希，不自动推送。
