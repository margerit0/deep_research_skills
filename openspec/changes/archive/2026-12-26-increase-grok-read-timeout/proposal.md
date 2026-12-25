# Proposal

## Why

实际网关记录的 Grok 请求需要 68–107 秒才完成，当前客户端在约 60 秒时超时并重复请求。用户要求将读取等待提高到 240 秒，以便接收较慢的有效响应。

## What Changes

- Grok 的 HTTP 读取超时改为 240 秒，连接超时单独设为 10 秒。
- 启动、按次选择及恢复构造沿用同一超时策略，兼容 JSON 回退也复用该读取设置。
- 保留现有重试额度、退避、输出校验及非 Grok 模型配置。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `run-configuration`：规定 Grok 请求的读取与连接等待边界，以及恢复和兼容路径的一致性。

## Impact

影响模型工厂、结构化 JSON 回退、模型构造和 HTTP 离线测试、维护及接口说明。无需新增依赖、改变前端事件格式或迁移检查点。更新后需让后端重新构造模型。
