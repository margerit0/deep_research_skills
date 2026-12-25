## ADDED Requirements

### Requirement: 选择后端配置的额外模型

系统 SHALL 将后端显式配置且凭据可用的额外模型加入可选目录，保留默认角色映射。公开目录和本轮快照只包含模型修订及公开描述，不包含凭据、凭据环境变量名或网关地址。客户端只能选择当前目录中的修订。

#### Scenario: 添加额外模型并按次选择

- **WHEN** 后端配置独立模型和其凭据，用户在本轮选择该模型
- **THEN** 目录展示该模型并固定本轮修订，其他角色默认模型保持原样

#### Scenario: 未配置凭据或选择未知修订

- **WHEN** 额外模型所需凭据缺失，或客户端选择当前目录中不存在的修订
- **THEN** 缺少凭据的额外模型不进入目录，未知选择被拒绝，不将任意客户端模型或网关作为调用配置

### Requirement: 固定 Responses 调用协议

显式配置 `openai-responses` 的模型 SHALL 在启动、按次选择、恢复、结构化输出及兼容读取时使用 Responses API。协议属于模型不可变修订的一部分。既有 OpenAI Chat Completions 模型沿用原路径；Responses 请求保留适用的校验和请求额度，不暗中切换到 Chat Completions。

#### Scenario: 恢复选中的 Responses 模型

- **WHEN** 本轮选中 Responses 模型后，后端默认模型或额外目录配置发生变化并重启
- **THEN** 按原修订恢复模型、网关和 Responses 协议，凭据仍从原指定环境变量读取，已完成的搜索不被重复执行

#### Scenario: Responses 结构化读取与兼容回退

- **WHEN** Responses 返回文本、结构化结果或工具调用，或原生结构化格式不被网关支持
- **THEN** 按现有消息及 schema 规则读取结果，兼容读取继续使用 Responses 并共享当前决策请求额度

#### Scenario: 恢复时凭据不可用

- **WHEN** 恢复 Responses 修订时原指定凭据缺失
- **THEN** 在发送请求前报告配置不可用，保留已有成果，不使用其他网关的全局凭据发送请求

#### Scenario: 网关在 Responses 路由返回兼容响应体

- **WHEN** 显式选择 Responses 的请求收到完整的 Chat Completions 形状 JSON 或 SSE 响应
- **THEN** 保持原 Responses 请求路由及载荷，转换可验证的文本、工具调用和用量，增量流继续及时输出；未正常结束的响应不能转换为成功
