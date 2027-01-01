# Deep Research Agent 行为规范

`specs/` 记录当前可观察行为。按下表查找负责该行为的能力，打开对应的要求和场景，再用右侧的测试或脚本核对实现。一个操作跨越多项能力时，分别检查各自的结果。例如，写作断流后先检查草稿回放，再检查能否恢复执行，最后核对报告是否通过审核。

| 能力 | 目录名 | 测试或实现入口 |
| --- | --- | --- |
| [研究会话与业务状态](specs/research-lifecycle/spec.md) | `research-lifecycle` | [test_full_workflow.py](../tests/test_full_workflow.py)、[live.spec.ts](../frontend/tests/live.spec.ts)、[recordings.spec.ts](../frontend/tests/recordings.spec.ts)、[recent-conversations.spec.ts](../frontend/tests/recent-conversations.spec.ts) |
| [按次配置与模型调用](specs/run-configuration/spec.md) | `run-configuration` | [test_run_configuration.py](../tests/test_run_configuration.py)、[test_usage_accounting.py](../tests/test_usage_accounting.py)、[test_research_agent_scope.py](../tests/test_research_agent_scope.py)、[test_structured_output_stream.py](../tests/test_structured_output_stream.py) |
| [研究约束与证据采集](specs/evidence-collection/spec.md) | `evidence-collection` | [test_research_requirements.py](../tests/test_research_requirements.py)、[test_research_agent_skills.py](../tests/test_research_agent_skills.py)、[test_source_evidence.py](../tests/test_source_evidence.py)、[test_research_material_cache.py](../tests/test_research_material_cache.py) |
| [研究委派与独立 Worker](specs/task-coordination/spec.md) | `task-coordination` | [test_full_workflow.py](../tests/test_full_workflow.py)、[test_research_scope_closure.py](../tests/test_research_scope_closure.py)、[test_research_budget.py](../tests/test_research_budget.py)、[test_research_worker_queue.py](../tests/test_research_worker_queue.py)、[live-recovery.spec.ts](../frontend/tests/live-recovery.spec.ts) |
| [幂等受理与执行恢复](specs/submission-recovery/spec.md) | `submission-recovery` | [test_submission_journal.py](../tests/test_submission_journal.py)、[test_stabilize_report_actions.py](../tests/test_stabilize_report_actions.py)、[test_legacy_report_stream_reconciliation.py](../tests/test_legacy_report_stream_reconciliation.py)、[test_atlas_native_checkpoints.py](../tests/test_atlas_native_checkpoints.py)、[live-submissions.spec.ts](../frontend/tests/live-submissions.spec.ts)、[live-recovery.spec.ts](../frontend/tests/live-recovery.spec.ts) |
| [实时进度与事件回放](specs/event-replay/spec.md) | `event-replay` | [test_event_journal.py](../tests/test_event_journal.py)、[test_report_streaming.py](../tests/test_report_streaming.py)、[live-events.spec.ts](../frontend/tests/live-events.spec.ts)、[live-report.spec.ts](../frontend/tests/live-report.spec.ts) |
| [报告核验与补证](specs/report-review/spec.md) | `report-review` | [test_report_review.py](../tests/test_report_review.py)、[test_report_review_support.py](../tests/test_report_review_support.py)、[test_report_repair.py](../tests/test_report_repair.py)、[test_report_presentation_protocol.py](../tests/test_report_presentation_protocol.py)、[test_submission_journal.py](../tests/test_submission_journal.py)、[test_full_workflow.py](../tests/test_full_workflow.py) |
| [流程编辑与版本管理](specs/workflow-management/spec.md) | `workflow-management` | [test_workflow_definition.py](../tests/test_workflow_definition.py)、[test_workflow_store.py](../tests/test_workflow_store.py)、[workflow-contract.spec.ts](../frontend/tests/workflow-contract.spec.ts)、[workflow-editor.spec.ts](../frontend/tests/workflow-editor.spec.ts) |
| [发布流程执行与绑定](specs/workflow-execution/spec.md) | `workflow-execution` | [test_workflow_execution.py](../tests/test_workflow_execution.py)、[test_workflow_factory.py](../tests/test_workflow_factory.py)、[workflow-execution.spec.ts](../frontend/tests/workflow-execution.spec.ts) |
| [分层评估与结果回读](specs/evaluation/spec.md) | `evaluation` | [run_scoping_eval.py](../scripts/scoping/run_scoping_eval.py)、[fetch_last_eval.py](../scripts/scoping/fetch_last_eval.py)、[test_eval_retry.py](../tests/test_eval_retry.py) |
| [Skill 优化实验](specs/skill-evolution/spec.md) | `skill-evolution` | [test_skill_evolution.py](../tests/test_skill_evolution.py)、[test_skill_evolution_api.py](../tests/test_skill_evolution_api.py)、[skill-evolution.spec.ts](../frontend/tests/skill-evolution.spec.ts)、[skill_evolution.py](../scripts/research_agent/skill_evolution.py) |

大体积本地历史保存与切换另见 [workspace-storage.spec.ts](../frontend/tests/workspace-storage.spec.ts) 和 [history-performance.spec.ts](../frontend/tests/history-performance.spec.ts)；长报告按需展示见 [report-card.spec.ts](../frontend/tests/report-card.spec.ts)。它们分别核对提交恢复与研究会话规范。

完整报告提前交付、核验标记与带提示导出见 [report-delivery.spec.ts](../frontend/tests/report-delivery.spec.ts)，历史候选稿及逐项证明恢复见 [report-review-recovery.spec.ts](../frontend/tests/report-review-recovery.spec.ts)。后端的裁剪前核验摘要见 [test_review_batches.py](../tests/test_review_batches.py) 和 [test_report_revision_gates.py](../tests/test_report_revision_gates.py)。操作说明见 [报告阅读与证据核验](../frontend/docs/report-delivery.md)。

当前默认报告交付策略由 `report_policy_version: 2` 协商。完整正文先交付，再进行一次独立整体轻量审阅；显式修订只允许一次整稿写作和一次复查。旧客户端省略该字段时保持历史审核路径。定向验证入口包括 `tests/test_research_agent_scope.py`、`tests/test_research_coverage.py`、`tests/test_report_streaming.py`、`frontend/tests/report-delivery.spec.ts` 和 `frontend/tests/evidence-control-protocol.spec.ts`。

策略 2 的旧稿读者协商、提前持久交付、同稿新重审、一次整稿修订及默认版本保护见 [test_stabilize_report_actions.py](../tests/test_stabilize_report_actions.py)。确认范围、实际 Worker 检索、拒绝计划与四轮收束见 [test_research_scope_closure.py](../tests/test_research_scope_closure.py)。旧严格写作流的已收正文对账及未知回执禁重发见 [test_legacy_report_stream_reconciliation.py](../tests/test_legacy_report_stream_reconciliation.py)，该兼容路径不释放策略 2 的未知发送。

H1–H4/N 公开脱敏输入与同输入旧行为对照见 [test_stabilize_delivery_fixtures.py](../tests/test_stabilize_delivery_fixtures.py) 和 [test_stabilize_delivery_materials.py](../tests/test_stabilize_delivery_materials.py)，材料、身份及单次 HTTP 发送说明见 [轻量报告材料与离线样本](../docs/stabilize-delivery-materials.md)。工作台的分级意见、错误通过字段、所选版本、导出及整体活动展示见 [stabilize-report-delivery.spec.ts](../frontend/tests/stabilize-report-delivery.spec.ts)。

真实本地后端到浏览器点击、恢复 POST、写作、复查及重启回读的 H3/H4 用例位于 [submission-api.spec.ts](../frontend/tests/submission-api.spec.ts)，名称前缀为 `stabilize native:`。先按 [工作台契约的 1B 专用隔离入口](../frontend/docs/backend-contract.md#1b-受理与执行故障验收) 完成启动和身份核对，再在仓库根目录执行：

```powershell
npm.cmd --prefix frontend test -- tests/submission-api.spec.ts --workers=1 --grep '^stabilize native:'
```

原 `report native:` 兼容组继续使用未协商策略 2 的旧读者和原配置，保留旧断言；新版原生用例另行验证，不能用按钮出现、空调用或旧组通过代替 H3/H4 的真实受理与输入证据。规范结构校验、替身执行及线上模型效果分别记录。

作者推断说明和混合问题的部分局部修订见 [作者说明与局部修订验收](../docs/report-revision-progress-verification.md)，包括双步骤说明确认、暂缓项保留、完整阻断证明禁复用及原107项报告的只读回归。

三档共享研究预算、真实请求与费用计量、完整问题关联修订和防退化版本保留见 [研究成本与修订验收](../docs/research-cost-and-revision-acceptance.md)。原始审核到规划的两套策略对照见 [test_report_revision_architecture.py](../tests/test_report_revision_architecture.py)，封存正文引用与只读版本回读见 [test_report_version_storage.py](../tests/test_report_version_storage.py)；同输入搜索和网页处理对照由 [offline_cost_acceptance.py](../scripts/offline_cost_acceptance.py) 执行。真实完整首轮 Token 和费用仍未实测。

受理范围、任务内证据归属、覆盖冲突及重放、完整问题修订与工作台建议的 35 个新增场景见 [保留证据与控制修订验收](../docs/evidence-control-acceptance.md)。公共基线由 [test_evidence_control_fixtures.py](../tests/test_evidence_control_fixtures.py) 固定，覆盖与首次观察恢复见 [test_research_coverage.py](../tests/test_research_coverage.py)，实际审核/写作见 [test_report_evidence_control.py](../tests/test_report_evidence_control.py)，确认至手动修订和重启串联见 [test_evidence_control_integration.py](../tests/test_evidence_control_integration.py)。公开回执的隐私与归属见 [test_evidence_control_public.py](../tests/test_evidence_control_public.py)，工作台交付与协议见 [evidence-control-delivery.spec.ts](../frontend/tests/evidence-control-delivery.spec.ts) 和 [evidence-control-protocol.spec.ts](../frontend/tests/evidence-control-protocol.spec.ts)。

节点「已用时」悬停详情、独立调用耗时与恢复统计见 [node-timing.spec.ts](../frontend/tests/node-timing.spec.ts)，对应实时进度与事件回放规范；使用方法见 [节点用时详情](../frontend/docs/node-timing.md)。

研究范围的具体原因、影响与核对建议，以及修订和复查的同稿引用、表头与完整条件见 [研究原因与引用验收](changes/archive/2026-12-30-explain-research-gaps-and-preserve-citations/acceptance-record.md)。研究必要性与主管实际材料由 [test_research_coverage.py](../tests/test_research_coverage.py)、[test_research_scope_closure.py](../tests/test_research_scope_closure.py) 验证；两次公开及隐私由 [test_evidence_control_public.py](../tests/test_evidence_control_public.py) 验证。软件与场馆的合成 S 位于 [gaps_citation_fixtures.py](../tests/gaps_citation_fixtures.py)，实际材料前后回执可用 [offline_gaps_material_acceptance.py](../scripts/offline_gaps_material_acceptance.py) 复核。工作台的新旧协议、桌面和 360 CSS 像素、图谱、切稿与导出分别见 [evidence-control-protocol.spec.ts](../frontend/tests/evidence-control-protocol.spec.ts)、[evidence-control-delivery.spec.ts](../frontend/tests/evidence-control-delivery.spec.ts)、[workflow-execution.spec.ts](../frontend/tests/workflow-execution.spec.ts) 及 [stabilize-report-delivery.spec.ts](../frontend/tests/stabilize-report-delivery.spec.ts)。

S 的真实本地后端到浏览器串联继续使用工作台契约 1B 专用隔离入口，运行 `npm.cmd --prefix frontend test -- tests/submission-api.spec.ts --workers=1 --grep gaps --output=test-results/gaps-native --reporter=list`。该组从浏览器确认新范围，经真实结算、父图和 GET 到一次显式修订、不同稿复查或同稿跳过、默认稿保护及重启回读。模型、搜索、页面均为可计数的本地替身；不将合成数据或结构校验称作真实供应商验收。

主管及研究员每轮工具校验、一次有界纠正与决策事务的定向入口为 [test_agent_tool_calls.py](../tests/test_agent_tool_calls.py)、[test_tool_call_workers.py](../tests/test_tool_call_workers.py) 和 [test_tool_decision_recovery.py](../tests/test_tool_decision_recovery.py)。`submission-api.spec.ts` 的 `tool calls native:` 三项通过原隔离服务核对 T26/T32/S13 的确认、原任务恢复、完整初稿、一次轻量审阅与刷新回读；可执行 `npm.cmd --prefix frontend test -- tests/submission-api.spec.ts --workers=1 --retries=0 --grep=tool.calls.native:`。普通测试保持零真实外发。

独立的 [deepseek-tool-calls-live.spec.ts](../frontend/tests/deepseek-tool-calls-live.spec.ts) 仅在显式授权及两个真实开关同时启用时执行一次公开研究，未启用时跳过。启动和费用边界见 [维护手册](../docs/maintenance.md#唯一一次真实工具调用专项)，无外发误配守卫见 [test_tool_calls_live_guard.py](../tests/test_tool_calls_live_guard.py) 与 [deepseek-tool-calls-guard.spec.ts](../frontend/tests/deepseek-tool-calls-guard.spec.ts)。合成异常覆盖与真实调用结果必须分别记录，跳过、受限和失败不记为真实验收通过。

独立问题、稳定准入计划与按问题取证的定向入口包括 [test_scoping_contract.py](../tests/test_scoping_contract.py)、[test_scoping_service.py](../tests/test_scoping_service.py)、[test_research_scope_closure.py](../tests/test_research_scope_closure.py)、[test_tool_decision_recovery.py](../tests/test_tool_decision_recovery.py) 和 [test_research_coverage.py](../tests/test_research_coverage.py)。原生 `question plans native:` 比较两份等义分组的实际研究员消息、查询、来源、正文、同稿审阅及重启，使用原隔离入口运行 `npm.cmd --prefix frontend test -- tests/submission-api.spec.ts --workers=1 --retries=0 --grep='question plans native:'`。修复前反例、首次真实失败和新授权实跑分别留证。

## 如何使用原有文档

比较方向的新增离线入口见 `tests/comparison_direction_fixtures.py`、`test_comparison_directions_baseline.py`，以及预研、冻结计划、缺口、终态和用量的相邻测试。`submission-api.spec.ts` 的 `comparison directions native:` 使用原 1B 隔离入口，从六项模型替身推荐、取消成本与选择扩展，经三项互补取证和一次必要补查，到完整稿、一次显式离线修订及重启回读；实际模型和搜索均为本地替身，真实外发为零。

独立 `deepseek-comparison-directions-live.spec.ts` 仅执行已授权的唯一一次真实原题研究，默认跳过。启动、固定资格、语义验收与只读成本导出见 [维护手册](../docs/maintenance.md#唯一一次真实比较方向专项) 和本变更 `live-acceptance.md`。旧 CPython 专项及其未通过验收保持独立，不能用新专项的通过替代。

- [工作台接口](../frontend/docs/backend-contract.md)保留请求、回执、事件字段和原生测试步骤。[流程契约](../docs/graph-canvas-editor-contract.md)保留节点目录、约束、错误码和事务细节，[JSON Schema](../docs/contracts/workflow-v1.schema.json)由契约代码生成。
- [架构决策](../docs/architecture-decisions.md)解释设计依据。[维护手册](../docs/maintenance.md)、[流程操作](../frontend/docs/workflow-editor.md)、[评估操作](../docs/evaluation.md)和 [Skill 实验](../docs/skill-evolution.md)提供运行步骤。
- [研究任务验收](../docs/super-agent-verification.md)、[前端验收](../frontend/docs/verification.md)和[历史评估](../docs/evaluation-history.md)记录各次验证的实际范围。尚未实现的计划和单次实验结论不写入现行要求。

## 查看与校验

在仓库根目录运行以下命令。已安装 OpenSpec 时可直接使用 `openspec`。本项目用 OpenSpec 2.4.1 验证，未安装 CLI 或本机 Node 版本较低时，可用下方临时命令，首次运行需要 npm 获取依赖。

```powershell
openspec list --specs
openspec list
openspec validate --all --strict
```

```powershell
npx.cmd --yes --package=node@22.22.0 --package=@fission-ai/openspec@2.4.1 openspec validate --all --strict
```

将临时命令末尾的 `validate --all --strict` 换成所需子命令即可。校验检查规范结构，业务行为由上表对应测试验证。

## 修改规范

按 [AGENTS.md](../AGENTS.md) 中的流程操作。进行中的提案、设计、任务和差异规范放在 `changes/<id>/`。完成后归档到 `changes/archive/`，核对合并后的主规范。起始基线直接从已有实现、契约与回归测试整理，不为历史开发补建提案。

## 归档后提交

每个 OpenSpec 变更完成全部任务、验证和归档后，由开发代理执行一次本地 `git commit`，提交信息包含变更 ID 和摘要。仅提交本变更的实现、测试、文档、主规范和归档记录。保留无关改动及已有暂存内容，必要时按块暂存。检查失败或无法分离改动时说明原因。提交成功后报告短哈希，不自动推送。

[项目配置](config.yaml) 将此操作绑定到 `change.archive.completed`。直接运行 `openspec archive <id>` 时，CLI 只负责归档。使用这条命令的代理仍须在归档后运行 `openspec validate --all --strict` 和 `git diff --check`，核对待提交差异并通过 `git diff --cached --check` 后完成上述提交。
