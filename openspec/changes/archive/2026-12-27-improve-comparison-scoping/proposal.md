# Proposal

## Why

比较对象有歧义时，仅搜索单个名字会命中无关网页。模型容易过早追问，工作台又把方向编辑框放在补充提示下方。Grok 预研连续决策还会重复等待同一种网关超时。

## What Changes

- 用比较语境规划搜索，纠正尚有有效检索空间时的提前追问，保留有来源的对象。
- 提案待补充时提供明确的线索入口，复用修订提交和草稿。
- 同一份提案内复用 Grok 发生 504 后的兼容格式，每次决策继续独立计数。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `evidence-collection` 补充比较对象消歧校验。
- `research-lifecycle` 区分补充对象与选择方向。
- `run-configuration` 限定 Grok 预研格式复用范围。

## Impact

涉及预研服务、结构化读取、提案卡、输入框与离线测试。沿用原有提交、检查点和模型配置，保留用户的来源限制、原有额度与确认流程。
