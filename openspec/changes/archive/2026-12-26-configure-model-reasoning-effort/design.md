# Design

## Context

见 proposal.md。启动模型读取角色环境变量，额外模型由严格目录 schema 解析，按次选择及恢复使用归档定义。公开快照通过 config_id 固定定义。锁定的 LangChain 可将 `reasoning_effort` 转换为 Responses 的 `reasoning.effort`；共享非流式 Chat JSON 读取目前没有传递该选项。

## Goals / Non-Goals

**Goals:** 让显式思考强度覆盖模型构造、归档及所有相关读取，保持旧归档和客户端兼容。

**Non-Goals:** 修改模型输出 schema、请求预算、检索逻辑或前端选择接口；承诺网关一定接受 `xhigh` 或模型输出一定有效。

## Decisions

- 角色支持 `{ROLE}_REASONING_EFFORT`，回退到 `LLM_REASONING_EFFORT`；目录使用可选字段并独立配置。额外模型不依赖恢复时的全局环境。
- 统一校验六个取值及 OpenAI、openai-responses、xai 提供商。模型工厂使用 `reasoning_effort` 交给锁定 SDK 转换；直接传 `reasoning` 会触发 Chat 模型自动改用 Responses，因此不采用。
- 仅显式值进入定义，未配置时不序列化新增空字段，保留旧 ID。公开字段不扩充，配置变化通过修订 ID 表达，旧客户端及旧检查点继续校验。
- 原生及 Responses JSON 路径使用模型自带参数，Chat 原始 JSON 读取补传构造或绑定的 `reasoning_effort`。沿用 Qwen 兼容处理、校验及预算。
- 本地仅修改已配置的 DeepSeek 目录项为 `xhigh`；凭据及地址保留在忽略的 `.env`。

## Risks / Trade-offs

- 网关可能不支持 `xhigh` → 通过载荷替身验证应用传递，真实接受情况单独说明；错误继续按原规则报告。
- 意外改变旧修订 → 固定未配置目录定义的哈希回归，并验证旧归档恢复时不继承新全局设置。
- 较强思考仍可能返回无效字段 → 保留原结构化校验及纠正，参数传递不代表原研究已成功。

## Migration Plan

验证后重启空闲后端并刷新模型目录，新研究选择新修订。已受理任务继续使用原修订，不能通过编辑归档替换思考强度。回滚时移除显式配置并恢复实现，保留归档库及检查点。
