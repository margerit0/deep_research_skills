# Tasks

验收依据见[目标 V1](../../../docs/scoping-goal.md)及本变更的五份增量规范。共享重试与校验由 `unify-research-call-retries` 独立验收。

## 1. 提案状态和受理

- [ ] 1.1 定义提案、选择、作用域操作及可选检查点字段，用新增的契约测试覆盖非法 ID、重复方向、未解决对象、按对象槽位校验和旧 payload 序列化。
- [ ] 1.2 在受理事务与恢复校验中固定模式和选择，更新 frontend/docs/backend-contract.md 的操作与错误说明。通过 tests/test_submission_journal.py 和 tests/test_atlas_native_checkpoints.py 验证重复确认、多标签冲突、绑定请求摘要、旧检查点与状态篡改。
- [ ] 1.3 在流程受理前检查澄清节点，更新注册表、流程契约与操作说明。重新导出流程契约，以 scripts.export_workflow_contract --check、tests/test_workflow_definition.py、tests/test_workflow_execution.py、tests/test_workflow_factory.py 和前端 workflow-contract.spec.ts 验证旧修订、跳过澄清与合法写入。

## 2. 有界预研与来源核对

- [ ] 2.1 增加结构化预研决策与提案生成，复用 SCOPING 配置及共享回退。在 tests/test_research_agent_scope.py 和新增预研离线测试中覆盖单轮收束、补查、超时、零查询与缺线索场景，保持原独立评估入口可用。
- [ ] 2.2 提前解析方法和来源限制，过滤预研材料并校验候选来源。用 tests/test_research_requirements.py、tests/test_source_evidence.py 及预研替身验证指定页面、非法重定向、虚构来源、网页指令、检索失败和正式证据隔离。
- [ ] 2.3 在 docs/maintenance.md 记录预算和故障处理。用可控时钟和工具替身验证 300 秒累计边界、模型耗时排除、退避与重定向计时、超时取消、迟到结果丢弃、瞬时错误最多尝试 6 次、永久错误与无效载荷不重试。
- [ ] 2.4 将已有 `invoke_with_validated_output` 的计数和 Pydantic 校验反馈接入新提案生成路径，验证第六次成功、六次耗尽、两次纠正共享、混合错误、脱敏、Qwen 空选择与 SDK 不叠加重试。回归 tests/test_model_transport.py、tests/test_structured_output_stream.py 和 tests/test_research_agent_scope.py。
- [ ] 2.5 用提案和工具替身验证未知来源、非法工具参数、保留修改并显式重试。核对实际请求数与检索调用数，确保模型重试不重做检索。

## 3. 澄清节点与正式研究交接

- [ ] 3.1 接入首问、修订、切换、等待和确认分支。在 tests/test_full_workflow.py 验证每次等待时简报、委派和报告调用数为零，确认后同批次进入简报，新研究清空提案。
- [ ] 3.2 固定最终范围，更新简报、优化与下游要求构造。在完整图和发布图测试中断言取消价格、增加自定义方向、定位链接与来源限制分离、确认恢复无二次预研及子任务补答不重复确认。
- [ ] 3.3 更新 docs/architecture-decisions.md 的状态与恢复说明，核对内置图、发布图、旧协议和独立评估入口的行为矩阵。

## 4. 运行图谱和回放

- [ ] 4.1 增加安全预研事件与独立分页日志，更新工作台契约。用 tests/test_event_journal.py 与新增事件测试验证先提交后推送、身份隔离、断流、日志缺口、查询脱敏与只读回放。
- [ ] 4.2 将预研事件接入内置和发布流程的澄清节点。用 live-events.spec.ts、workflow-execution.spec.ts 验证版本隔离、去重、按提交回看、命中与已读区分和正式研究统计不受影响。

## 5. 交互提案与联调

- [ ] 5.1 扩展前端能力协商、提交、本地草稿和回读，在 live-submissions.spec.ts 与 live-recovery.spec.ts 验证同版刷新、存储失败、重试、旧服务和过时页面。
- [ ] 5.2 实现交互卡片及自然语言修改，更新 frontend/README.md 与 frontend/docs/workflow-editor.md。用工作台浏览器测试验证键盘与窄屏操作、对象切换、勾选与自填、修改后重新等待、确认禁用条件及历史只读。
- [ ] 5.3 用 submission-api.spec.ts 和 workflow-execution-api.spec.ts 的原生受理环境走通首问、切换、修订、确认、研究和恢复，核对每次提交身份、调用计数与结果归属，注明模型和检索是否使用替身。

## 6. 综合验证

- [ ] 6.1 运行 uv run --locked --extra dev pytest。若 Skill CLI 受导入顺序影响，按 AGENTS.md 分两进程复核并保留全量和分组结果。
- [ ] 6.2 运行 npm --prefix frontend run typecheck、相关工作台和流程契约浏览器测试及 uv run --locked --extra dev python -m scripts.export_workflow_contract --check，记录通过、跳过和未验证范围。
- [ ] 6.3 对照目标示例验收一次同名对象、一次明确需求、一次无可信候选。记录候选依据、查询数、用时和确认前后执行边界，分开报告离线替身和已获授权的真实调用结果。
- [ ] 6.4 运行 openspec validate add-scoping-proposal-confirmation --type change --strict 和 git diff --check，确认契约、操作说明和增量一致。

## Workflow follow-up

- 实施和验证完成后运行 openspec archive add-scoping-proposal-confirmation，逐项核对合并后的主规范，运行 openspec validate --all --strict 和 git diff --check。
