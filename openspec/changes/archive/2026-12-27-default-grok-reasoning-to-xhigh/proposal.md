# Proposal

## Why

未指定思考强度时，Grok 调用由网关决定强度。为使各研究角色和额外模型使用一致的默认值，新建的 Grok 配置应主动发送 `xhigh`。

## What Changes

- 对支持思考强度的 Grok 模型默认使用 `xhigh`，保留角色、全局、目录项及手选预设的显式值。
- 将生效值写入新模型修订，普通调用、结构化读取和恢复使用相同的值。旧归档继续使用原配置。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `run-configuration` 的模型思考强度默认规则。

## Impact

涉及后端模型工厂、模型目录、评估模型修订、维护手册和工作台契约。沿用既有协议、目录字段和选择方式，无需迁移历史数据。
