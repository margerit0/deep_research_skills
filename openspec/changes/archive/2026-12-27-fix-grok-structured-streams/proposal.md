# Proposal

## Why

Grok 在预研搜索后有时返回缺少消息角色的结构化流，聊天消息解析器在合并时失败，程序随即要求模型修改提案字段。另一些请求收到 HTTP 504，原样重试可能连续耗尽本轮额度。

## What Changes

- 允许 Grok 的单条完整助手文本流省略角色，保留正常结束和提案校验要求。
- 将无效消息与提案内容错误分开。网关超时后，在同一轮剩余额度内尝试同一模型的 JSON 兼容格式。
- 保留原有网关、模型修订、限流、超时和成功的工具结果。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `run-configuration` 约束 Grok 在 Scoping 读取结构化流、遇到 504、执行纠正时的行为。

## Impact

影响后端共享结构化读取辅助函数、离线测试和维护手册。工作台接口、已存配置、其他模型、Responses 协议和工具调用保持不变。
