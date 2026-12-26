# Proposal

## Why

2026-12-26 的真实提案日志显示模型反复使用错误字段名；仅补充完整 schema 的同模型对照请求 2/2 一次通过。现有请求依赖网关结构参数，纠正提示最多列八项且不保留历史，不能充分说明完整输出契约。

## What Changes

- Scoping 首次及纠正请求在原任务和材料之外显式提供完整输出 schema。
- 增加有界的安全校验反馈覆盖，并在后续纠正保留先前的受信任要求。
- 用原日志对应的字段错误及 Responses 请求替身回归，记录真实对照结果。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `run-configuration`：完整结构提示及历史纠正要求。

## Impact

修改共享 `invoke_with_validated_output` 入口、相关离线测试和维护说明。保留原 schema 校验、模型修订、调用协议和重试上限；没有公开接口或持久化迁移。
