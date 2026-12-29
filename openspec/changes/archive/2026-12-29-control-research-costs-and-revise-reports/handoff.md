# 实施交接

本变更已于 2026 年 12 月 29 日完成实施并归档；以下保留原实施前交接。实际结果与未验证范围见 [实施验收记录](../../../../docs/research-cost-and-revision-acceptance.md)，不再从本文件启动新任务。

当前提交仅包含待实施的 OpenSpec 文档。实施从 [提案](proposal.md)、[设计](design.md)、[任务](tasks.md) 和 [联合验收](acceptance.md) 开始。历史对照均已脱敏写入验收清单，实施无须任何本地历史库或外部服务。

## 给实施代理的提示词

```text
请在 D:\deep_research_public_preview 直接实施已确认的 OpenSpec 变更 control-research-costs-and-revise-reports。把成本控制和报告修订架构一起完成。沿用现有变更和正式工作台，不重新立项，不另做静态页面。

先读 AGENTS.md、openspec/README.md，再读 openspec/changes/control-research-costs-and-revise-reports/ 下的 proposal.md、design.md、七份 specs、tasks.md 和 acceptance.md。核对 git status、openspec list、对应主规范和测试。按 tasks.md 顺序实施，完成并验证一项再勾选一项，保留无关改动。

先用脱敏离线样例复现原策略和两次真实修订的完整路径。落实三档共享预算、真实请求及 Token 与费用计量、并发恢复、摘要降级、上下文限制和按证据缺口提前停止。标准档的 24 次新查询、24 次摘要外发和 4 轮主管决策是硬上限，45 个来源是覆盖检查目标。实际、估算和未知费用分开。不得为了达到 57–91 次参考值删除用户要求或跳过必要核验。

复用现有核验步骤，在兼容字段裁剪前保存完整问题，区分编辑目标、只读关联和定位不明，按关联组修订或暂缓。处理跨版本身份、同版摘录边界、来源表错误、第二次写作授权、防退化、版本阅读与停止原因。保持完整正文提前交付、显式修订、最多两次写作、真实业务状态和正式发布门槛。默认阅读稿与可操作稿分别校验。禁止额外增加审核 Agent、自动重写、静默切换模型或伪造通过。

按 acceptance.md 对照成本与质量，覆盖 C1–C8、R1–R7。只跑相关离线测试和必要检查，不调用真实付费模型或搜索，不改用户数据，不提交 .local。同步契约和维护文档。实施验收完成后按仓库规则归档、校验、仅提交本变更，不推送。最终说明演示路径、实测差异、未验证项、剩余风险和提交短哈希。
```

## 验收入口

- [配置与计量](specs/run-configuration/spec.md)、[任务调度](specs/task-coordination/spec.md)、[证据采集](specs/evidence-collection/spec.md) 和 [用量回放](specs/event-replay/spec.md) 对应 C1–C8。
- [报告核验](specs/report-review/spec.md)、[提交恢复](specs/submission-recovery/spec.md) 和 [工作台阅读](specs/research-lifecycle/spec.md) 对应 R1–R7。
- 遵循仓库索引中的 CLI 用法。可运行 `openspec instructions apply --change control-research-costs-and-revise-reports --json` 检查任务状态。
