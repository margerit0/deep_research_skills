## ADDED Requirements

### Requirement: 精简并排序工作台模型选项

工作台 SHALL 从模型下拉菜单的可选列表中排除 `max_tokens=32000` 的修订，按 Grok、DeepSeek、其他模型的顺序分组。同一模型的思考强度 SHALL 按 `low`、`medium`、`high`、`xhigh` 升序展示；若目录包含 `none` 或 `minimal`，它们按该顺序排在 `low` 前。界面筛选与排序 MUST 保留目录修订 ID、后端默认映射及已固定的研究配置。

#### Scenario: 展示普通模型修订

- **WHEN** 目录同时包含 Grok 和 DeepSeek 的四种强度以及 Grok 的 32000 tokens 修订
- **THEN** 六个角色的可选列表均先展示 Grok 的 low、medium、high、xhigh，再展示 DeepSeek 的 low、medium、high、xhigh，不展示 32000 tokens 可选项

#### Scenario: 当前配置属于隐藏修订

- **WHEN** 后端默认或已固定的研究配置选中 32000 tokens 修订
- **THEN** 保留原选中 ID 并显示当前配置，不在可选列表中提供该修订，不静默更换默认值，已完成成果与恢复配置保持原样

#### Scenario: 选择普通修订

- **WHEN** 用户从精简后的列表中选择另一模型强度
- **THEN** 仅更新对应角色的原始目录 ID，其他角色和 Skills 保持原选择，发送后继续按原有规则固定配置
