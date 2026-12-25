# Proposal

## Why

当前额外模型目录不能配置思考强度，用户选中的 DeepSeek Responses 模型无法按要求发送 `xhigh`。需要让该参数随模型修订固定，覆盖首次调用、结构化纠正、兼容读取和恢复。

## What Changes

- 为后端角色环境变量及额外模型目录增加可选 `reasoning_effort`，校验取值和提供商。
- 将显式思考强度纳入不可变修订，未配置的既有模型保持原修订和调用行为。
- OpenAI Chat Completions 发送 `reasoning_effort`，Responses 发送 `reasoning.effort`，各读取路径保留配置。
- 将本地已配置的 DeepSeek 额外模型设为 `xhigh`，补充离线载荷验证及操作说明。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `run-configuration`：配置、固定并传递模型思考强度。

## Impact

涉及模型工厂、配置归档及共享结构化输出读取、相关离线测试、环境模板和操作契约。公开目录及快照继续通过修订 ID 选择；不增加前端请求字段或依赖。
