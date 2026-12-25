# Design

## Context

目录与选择目前以六个默认角色修订为白名单，定义归档只保存凭据环境变量名。模型工厂和恢复路径共同调用 `init_configured_chat_model`。已安装的 ChatOpenAI 支持 `use_responses_api=True` 与 `output_version=responses/v1`，但原始 JSON 兼容分支仍直接调用 Chat Completions。动机见 proposal.md。

## Goals / Non-Goals

**Goals:** 在现有下拉框中增加可用模型，保留默认角色配置和已归档修订；在统一入口固定 Responses 协议并防止兼容路径绕回旧端点。

**Non-Goals:** 不修改本次模型的默认角色分配，不迁移既有研究、不提高请求预算、不放宽输出校验，不将凭据暴露给前端。

## Decisions

- 使用本地 `ATLAS_MODEL_CATALOG` JSON 数组描述额外模型，`key_env` 引用独立的后端凭据变量。选择白名单来自实际公开目录；额外定义按既有修订机制归档。相比借用某个默认角色注册，额外目录不会改变角色默认值。
- 将提供商标识 `openai-responses` 留在不可变定义及公开描述中，在集中工厂映射到 OpenAI 客户端并强制启用 Responses。相比只用环境布尔开关，协议差异会改变修订 ID，旧任务不会跟随当前环境切换协议。
- Responses 原生结构化读取继续走共享 helper；格式兼容读取通过模型 Responses JSON 调用，复用原客户端、消息解析和逻辑决策预算。原 Chat Completions、Grok 与 Qwen 特定分支保持原样。
- 恢复 Responses 模型时要求原 `key_env` 存在，避免 SDK 自动选取其他提供商的全局凭据。
- 真实检查发现 CafeCode 的 `/v1/responses` 和 `/responses` 均返回 `object=chat.completion` 的响应体。仅在显式 Responses 客户端中转换此种 JSON/SSE，保留请求协议；同步和异步客户端复用同一转换状态，保留工具参数与用量，断流不伪造结束。标准 Responses 响应继续透传，其他模型不接入该适配器。

## Risks / Trade-offs

- 网关可能只支持部分 Responses 格式 → 用离线 HTTP 测试验证请求路由及结构，进行最小真实连通性检查并明确验证范围。
- 默认列表变化与历史修订不同 → 受理新请求仅允许当前目录，恢复校验继续读取归档定义，不清理已有检查点。
- 后端导入即构造默认模型 → 先加载本地环境，验证完成且无活动研究时仅重启管理的后端。

## Migration Plan

添加本地凭据和额外目录项，完成离线回归后使后端重新读取配置，核对公开目录和代理健康。无需数据迁移；回退时移除额外目录项，保留归档修订和凭据以支持已受理任务恢复。
