## MODIFIED Requirements

### Requirement: 配置并固定模型思考强度

系统 SHALL 接受后端为 OpenAI、Responses 或 xAI 兼容模型显式配置的 `reasoning_effort`，取值为 `none`、`minimal`、`low`、`medium`、`high` 或 `xhigh`。角色配置优先于全局配置，额外模型使用自身配置。在这些兼容连接上，新建的 Grok 配置未指定强度时 SHALL 默认使用 `xhigh`。生效值属于不可变模型修订，普通调用、结构化输出、纠正、兼容读取及恢复均须传递。

#### Scenario: Grok 默认使用 xhigh

- **WHEN** 研究或评估角色使用 Grok 且角色与全局均未指定强度，或额外 Grok 模型未指定自身强度
- **THEN** 新修订固定 `xhigh`，Chat Completions 请求发送 `reasoning_effort=xhigh`，Responses 请求发送 `reasoning.effort=xhigh`，带命名空间和不同大小写的 Grok 模型遵循相同规则

#### Scenario: 显式调整 Grok 强度

- **WHEN** Grok 有适用的显式强度（包括 `none`），或用户选择分角色平衡预设
- **THEN** 发送选定强度并随修订固定，默认值不覆盖显式选择

#### Scenario: 选择配置为 xhigh 的额外模型

- **WHEN** 用户在新研究中选择后端配置为 `xhigh` 的额外 Responses 模型
- **THEN** 请求发送 `reasoning.effort=xhigh`，Chat Completions 模型使用 `reasoning_effort`，原协议、输出校验和请求额度继续生效

#### Scenario: 角色覆盖全局配置

- **WHEN** 后端全局配置为 `high`，Scoping 角色配置为 `xhigh`
- **THEN** Scoping 使用 `xhigh`，其余适用角色使用 `high`，额外模型使用自身配置

#### Scenario: 配置变化后纠正或恢复

- **WHEN** 本轮已固定 `xhigh`，后端将该模型的新修订改为 `low` 或移除目录项
- **THEN** 原修订的纠正、兼容读取和恢复继续发送 `xhigh`，保留已完成成果，不重新执行成功检索

#### Scenario: 未配置的既有修订

- **WHEN** 旧归档（含 Grok）或非 Grok 新配置没有指定思考强度
- **THEN** 不增加该参数，既有修订 ID、公开目录及快照字段保持兼容

#### Scenario: 无效配置或网关拒绝

- **WHEN** 后端使用未知取值、不适用的提供商，或网关拒绝已配置的思考强度
- **THEN** 无效后端配置在请求前被拒绝，网关错误按既有规则报告，保留已完成成果，不静默降低强度或重复成功检索
