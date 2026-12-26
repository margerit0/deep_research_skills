# Proposal

## Why

工作台虽然能查看四个内置方法，实验表单却只能选择产品对比。希望为学术、时间线和人物任务评估方法改进时，用户需要对正确的方法进行比较，并确保上线不会覆盖其他方法。

## What Changes

- 从方法库预选目标，新建实验时可切换四个内置 Skill。
- 贯通实验身份、生成提示、加载证据、候选比较和生产版本操作，保留产品对比旧实验的兼容性。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `skill-evolution` 扩展实验可选目标并按实验绑定隔离验证与写入。

## Impact

涉及工作台表单和实验展示、Atlas 实验接口、CLI 共享实验逻辑、文档与测试。无需迁移配置和实验账本。
