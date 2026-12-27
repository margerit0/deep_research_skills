# Proposal

## Why

DeepSeek 的一次研究员读取卡在 TLS 握手，两次压缩持续重复同一片段直至没有正文。真实回放中另有成功响应超过 32,000 个输出 token，统一压低上限会影响这类请求。

## What Changes

- 为已验证的 DeepSeek Responses 模型设置连接和空闲读取超时。
- 压缩正文开始前识别长段精确循环，在原额度内重试同一输入。保留正常输出长度和思考强度。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `run-configuration` 调整目标模型的传输和压缩重试行为。

## Impact

影响后端模型工厂、研究员压缩、重试与测试。现有工作台接口、数据库和模型修订保持兼容。
