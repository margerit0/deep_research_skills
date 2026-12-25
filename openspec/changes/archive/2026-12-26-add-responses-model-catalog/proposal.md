# Proposal

## Why

用户要求新增通过 OpenAI Responses 协议调用的 DeepSeek 模型。现有目录只列出六个默认角色的模型，不能在保留默认配置的同时选择独立网关的新模型，也未显式固定 Responses 协议。

## What Changes

- 支持后端本地配置额外的可选模型，公开目录继续只包含修订 ID、模型名、提供商和 token 上限。
- 将 `openai-responses` 映射到显式启用 Responses API 的 OpenAI 客户端，启动、按次选择和恢复使用同一策略。
- 为兼容结构化输出保持 Responses 路由，沿用现有校验与请求额度。
- 在本地配置 CafeCode 的 `deepseek-v4.1-flash-1017`，凭据只放在后端 `.env`，保留现有默认模型。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `run-configuration`：额外模型目录与 Responses 协议选择、修订恢复及凭据隔离。

## Impact

影响模型工厂、配置目录和选择校验、结构化输出兼容路径、离线 HTTP 测试及维护/接口说明。前端沿用现有模型下拉框和公开字段，无新增依赖；既有检查点和模型修订继续可恢复。
