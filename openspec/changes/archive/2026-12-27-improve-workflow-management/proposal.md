# Proposal

## Why

当前主流程发布时只有一条正常链，常见操作仍需在画布、节点库和属性之间切换。用户在选用版本前也难以确认草稿差异及提案兼容性。

## What Changes

- 增加默认步骤编辑、按阶段插入、示例要求和切换高级画布。
- 支持按名称检索、收藏、最近使用与流程快速切换。
- 发布确认展示执行与展示变化，选用发布版本时提前检查交互提案兼容性。

## Capabilities

### New Capabilities

### Modified Capabilities

- `workflow-management` 覆盖流程查找、步骤编辑和发布预览。
- `workflow-execution` 覆盖快速选用已发布修订和发起前检查。

## Impact

仅改工作台、操作手册和前端测试。沿用现有 v1 接口、不可变修订、执行绑定和历史恢复。
