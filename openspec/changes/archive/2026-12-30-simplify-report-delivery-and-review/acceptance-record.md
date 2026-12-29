# simplify-report-delivery-and-review 离线验收记录

执行日期：2026-12-29。所有测试使用脱敏材料、内存或临时 SQLite 和模型／搜索替身，没有发起真实付费研究请求。

## 已执行并通过

- `uv run --locked --extra dev pytest tests/test_research_agent_scope.py tests/test_research_coverage.py tests/test_report_streaming.py -q`，82 passed。
- `uv run --locked --extra dev pytest tests/test_usage_accounting.py -q`，30 passed。
- `uv run --locked --extra dev pytest tests/test_source_evidence.py tests/test_research_material_cache.py -q`，41 passed。
- `uv run --locked --extra dev pytest tests/test_submission_journal.py tests/test_evidence_control_public.py -q`，198 passed。
- `uv run --locked --extra dev pytest tests/test_evidence_control_fixtures.py -q`，10 passed。
- `uv run --locked --extra dev pytest tests/test_report_evidence_control.py -q`，54 passed。
- `npm --prefix frontend run typecheck`，通过。
- `npm --prefix frontend test -- tests/report-delivery.spec.ts tests/evidence-control-protocol.spec.ts tests/live-report.spec.ts tests/report-review-recovery.spec.ts`，93 passed。
- `npm --prefix frontend test -- tests/report-delivery.spec.ts tests/report-review-recovery.spec.ts`，59 passed。
- 轻量审阅离线烟测确认单次 `request_attempt`、五类问题字段、公开 `review_strategy=light` 和安全失败映射。
- `openspec validate simplify-report-delivery-and-review --type change --strict`，通过。

## 变更相关的已知旧断言

`tests/test_full_workflow.py`、`tests/test_evidence_control_integration.py` 和 `tests/test_report_resume.py` 中仍有把旧严格审核当作默认路径的断言。它们观察到两次同一模型对象调用、首稿被审核拒绝后状态为 partial，或审核异常清空交付。这些断言与本变更的版本 2 语义冲突，未为其增加兼容特例。旧严格协议实现仍保留给未声明版本 2 的调用。

`tests/test_run_configuration.py` 的 7 个失败均为 Tavily 异步传输替身未接管当前 SDK，尝试连接外部代理后得到 `httpx.ConnectError`。该失败与本变更的策略字段无关。单独的使用计量、提交日志和范围覆盖测试均通过。

## 未验证范围

- 仓库没有可直接回放的 `a84d9136` 私有历史库。本次没有把该 ID 或 `already_completed` 结果伪造为通过，因此 H3 的历史数据重建、真实保存事件和原始无坐标线索仍未验证。
- `frontend/tests/submission-api.spec.ts --grep "report native:"` 已从 `frontend` 工作目录启动并安装了本地 Playwright Chromium，但 9 个原生报告用例均在隔离 fixture 的身份／状态回读阶段失败。主要表现为 `/api/atlas-fixture/identity` 返回缺少 `fixture_id`、首问仍为 `running` 或旧“重试生成报告”按钮未出现。该 fixture 链路没有形成可复核的 H3 真实回执，因此没有把失败结果当作通过。
- H1、H2、H3 的完整历史等价夹具、真实模型质量、真实 Token、实际费用、在线延迟和真实供应商行为未测。

上述未验证范围不会改变已实现的代码边界，最终提交报告中继续单独列出。
