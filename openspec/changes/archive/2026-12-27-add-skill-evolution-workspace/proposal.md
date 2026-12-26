# Proposal

## Why

现有实验必须通过命令行串联多个阶段，工作台用户很难查看版本、核对实验结果并安全地采纳改进。把配对评分、证据缺口和版本差异放在同一页面，有助于操作者在上线前复核结论。

## What Changes

- 增加工作台侧栏入口、Skill 正文和版本历史、实验创建与进度、诊断、差异及配对比较。
- 提供实验管理接口，支持分阶段授权、成本凭证导入、冻结、报告、显式上线和回滚。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `skill-evolution` 增加工作台和 HTTP 的操作、隔离及反馈要求。

## Impact

修改 Atlas 配置与路由、React 工作台、测试及接口和操作文档。保留原命令行和研究提交语义，旧服务不展示入口。
