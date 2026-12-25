# 流程编辑与版本管理 Specification

## Purpose

定义流程画布从创建草稿到发布不可变修订的规则，确保前后端对执行语义、编辑冲突、版本复制和重复请求得出一致结论。

## Requirements

### Requirement: 区分草稿与可发布定义

流程管理 SHALL 按 v1 结构校验文档，草稿允许未完成拓扑，发布要求包含全部必需节点且形成一条无环的正常链。

#### Scenario: 草稿尚未连通

- **WHEN** 文档结构有效但节点断连或扩展要求未填写
- **THEN** 允许保存并列出问题，拒绝发布

#### Scenario: 超出定义边界

- **WHEN** 文档包含超过 30 个主节点、非法额外字段或规范化后超过 256 KiB
- **THEN** 拒绝保存或导入该文档

#### Scenario: 配置扩展节点

- **WHEN** 发布定义包含 `optimize_plan` 或 `organize_notes`
- **THEN** 每个扩展节点都须提供非空且不超过 4000 个 Unicode 码点的 `instructions`，基础节点参数为空

### Requirement: 分离执行定义和画布展示

前后端 SHALL 对节点身份、类型、版本、参数、正常连接和默认配置计算一致的执行摘要，并在发布时保留完整展示快照。

#### Scenario: 仅移动画布节点

- **WHEN** 用户修改坐标、标签或视口后发布
- **THEN** 执行摘要不变，原修订的展示快照保持不变，新修订保留新布局

#### Scenario: 修改执行参数

- **WHEN** 用户修改扩展节点的处理要求
- **THEN** 执行摘要随之变化

### Requirement: 防止覆盖并发编辑

保存草稿 SHALL 核对 `expected_edit_version`，成功时递增编辑版本，过期请求不得覆盖较新内容。

#### Scenario: 两处同时编辑

- **WHEN** 另一页面已成功保存相同基线的草稿
- **THEN** 过时保存返回 HTTP 409 和 `workflow_edit_conflict`，前端保留本地修改

### Requirement: 不可变发布与复制

发布 SHALL 在事务内复核已校验的草稿，追加修订并更新同一流程草稿基线，以 `request_id` 识别重复发布。

#### Scenario: 发布响应丢失

- **WHEN** 客户端用原请求 ID 和相同内容再次发布
- **THEN** 返回原修订，若同 ID 携带不同内容则返回 `workflow_request_conflict`

#### Scenario: 复制旧版或导入文档

- **WHEN** 用户从历史修订创建副本或导入 `WorkflowDocument`
- **THEN** 新建独立流程，不继承原修订身份、执行绑定或运行事件，不覆盖现有草稿
