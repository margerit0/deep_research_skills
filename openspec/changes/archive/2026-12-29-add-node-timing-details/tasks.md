# Tasks

## 1. 用时来源

- [x] 1.1 复用研究员累计与此前执行的毫秒统计，并让执行记录提供独立调用耗时；通过离线数据测试确认恢复统计及重试不重复计数。
- [x] 1.2 更新工作台用时说明与接口文档中的展示语义，核对旧会话、模拟数据和日志缺口的说明。

## 2. 悬停详情

- [x] 2.1 实现概览「已用时」浮层与主题样式，通过 Playwright 验证悬停标题和数值、移入阅读、离开关闭、聚焦、点击与 Esc。
- [x] 2.2 验证切换节点与标签关闭旧详情，并在桌面与窄屏、深浅色下检查视口边界和滚动；使用本地替身与截图，不调用真实模型。

## 3. 集成验证

- [x] 3.1 运行前端类型检查、用时详情测试及现有执行记录和工作台回归，记录通过、跳过和未验证范围。
- [x] 3.2 严格校验变更并检查差异，确认实现、说明与规范一致。

## Verification results

- `npm --prefix frontend run typecheck`：通过。
- `npm --prefix frontend test -- tests/node-timing.spec.ts`：11 项通过。最终截图与追加验证使用 `--output=../.local/node-timing-validation`，检查 1440、390 深色和 320 像素浮层；调用与步骤不会重复展示，浮层滚动和会话区域滚动互不干扰。
- `npm --prefix frontend test -- tests/activity-events.spec.ts tests/live-events.spec.ts tests/workspace.spec.ts tests/recordings.spec.ts tests/workflow-execution.spec.ts`：68 项通过。
- 新组件、检查器、用时测试与操作说明的 Prettier 检查通过；严格变更校验通过。
- 未跳过所选测试。验证使用本地事件与后端替身，未调用真实模型；未修改后端或流程契约，未运行后端全量测试及契约生成检查。

## Workflow follow-up

- 实现与验证完成后归档变更，检查合并后的主规范并运行 `openspec validate --all --strict` 和 `git diff --check`。
- 归档并校验通过后按 `openspec/README.md` 规则仅暂存本变更，运行 `git diff --cached --check` 并执行一次包含变更 ID 的本地 `git commit`，报告短哈希，不推送。
- 本轮使用前端离线数据与后端替身验证，不进行真实模型调用或后端全量测试。
