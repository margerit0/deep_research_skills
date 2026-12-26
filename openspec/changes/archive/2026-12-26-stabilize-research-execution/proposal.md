# Proposal

## Why

短暂的网关故障会使研究员失去已检索材料，用户只能重新发起研究。网页摘要的等待、降级与重试难以追踪，工作台无法说明耗时原因。

## What Changes

- 对研究决策和压缩采用有界读取，允许从已确认的任务进度恢复并利用已有原文。
- 减少无效摘要和重复上下文，提供可选的分角色配置。
- 展示调用状态、局部覆盖缺口和恢复操作。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `run-configuration` 研究模型读取预算和思考强度。
- `task-coordination` 任务进度、降级与主动恢复。
- `evidence-collection` 网页摘要预算、复用和上下文。
- `event-replay` 安全的调用诊断和工作台提示。

## Impact

影响研究子图、托管任务及独立 Worker、调用日志和工作台。复用现有受理与配置归档，不自动重新执行旧研究。
