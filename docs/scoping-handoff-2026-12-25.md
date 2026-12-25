# Scoping 交接记录 · 2026 年 12 月 25 日

## 当前停点

分支为 `public`。本轮保留已完成的重试改动并提交技术设计，到交接为止。自主预研、交互提案及确认流程尚未实现。现有工作台仍可能直接发出澄清问题，当前运行图谱没有预研检索明细。

| 交付物 | 状态与入口 |
| --- | --- |
| 基线 `f290a84` | [已确认的产品目标 V1](scoping-goal.md)、OpenSpec 主规范基线、启动脚本与文档 |
| 重试实现 `57eb851` | [归档变更](../openspec/changes/archive/2026-12-25-unify-research-call-retries/design.md)、[维护说明](maintenance.md)、后端及离线测试 |
| 交互提案设计 | [变更说明](../openspec/changes/add-scoping-proposal-confirmation/proposal.md)、[技术设计](../openspec/changes/add-scoping-proposal-confirmation/design.md)、[实施清单](../openspec/changes/add-scoping-proposal-confirmation/tasks.md)。五份增量规范仍在变更目录，未归档 |

本轮未推送。原有 `product-video/2026-12-11-v9/` 未跟踪素材未纳入提交。本记录描述本次交接，后续工作以用户最新要求和当前 OpenSpec 为准。

## 已经落地的行为

- [工具重试](../src/deep_research/call_retries.py)对可恢复故障采用首次 1 次加最多重试 5 次，单次操作最多 6 次，依次等待 1、2、4、8、16 秒。各查询、指定来源核验、正文直读和报告补证分别计数。复合检索只重试失败的读取。鉴权、配额和范围错误不原样重发，取消直接传播。持久化任务委派继续依赖原回执，避免重复执行。
- [澄清与研究简报](../src/deep_research/research_agent_scope.py)接入共享的 [invoke_with_validated_output](../src/deep_research/structured_output_fallback.py)。一次决策的传输、兼容回退和纠正合计最多 6 次。完整响应的结构与业务错误共享最多 2 次反馈纠正，Qwen 特定空选择保留两次上限。当前业务校验覆盖有效澄清文本、确认文本与简报非空。候选来源归属、方向及预研工具参数仍依赖未来提案模型。
- 正式报告的生成次数、审核预算与其他模型角色的已有重试策略沿用原规则。在工具重试之外，已确认的任务或报告不能因一次读取失败而整体重放。

## 交互提案的设计边界

在既有澄清节点内按信息缺口预研。单份提案最多两轮、四个不同查询、每个查询三条结果、两份正文。搜索、来源核验、直读、重试和退避累计共用 **300 秒**，排除模型和用户等待时间。该时限尚未接入运行代码。后续接入共享重试时要把剩余时间传至每次请求和退避，不能简单在工具外再套一层重试。

聊天区域在同一份提案中展示候选、真实来源和方向。用户可勾选、增删、切换对象或用文字修改。修改后重新等待，只有明确点击确认才能进入简报。预研记录复用运行图谱的澄清节点。已发布流程缺少澄清节点时，拟在受理前说明不兼容，保留原修订。

若后续启动实现，建议从实施清单第 1 组的提案状态、版本与幂等受理开始。用「对比 Claude Code 和 Orca」验证同名候选与一次确认，再用「只关心底层架构，去掉价格」验证新版等待以及最终简报范围。确认前简报、委派和报告调用数都应为零。

## 验证记录

| 后端离线检查 | 结果 |
| --- | --- |
| 全量 pytest，同一进程 | 580 通过，3 失败，23 跳过。失败集中在 Skill CLI 的模块导入隔离断言 |
| 单独运行 tests/test_skill_evolution.py | 73 通过 |
| 新进程运行其余用例 | 510 通过，23 跳过。两组共 583 通过 |
| 补充故障注入 | 异步取消、连续 6 次超时、永久错误立即停止均符合预期 |
| OpenSpec 严格校验 | 重试归档后 11 项主规范和 1 项在途变更通过 |

23 项跳过包括 14 项 M3 API、8 项 M0 API 和 1 项原生性能测试。本次未调用真实模型或检索网关，未验证线上延迟、费用和故障率。前端没有改动，未运行工作台浏览器测试与类型检查。

Windows 默认 pytest 临时目录曾返回访问拒绝。以下命令使用独立新目录，避免复用已有目录或清理其他任务的文件。

```powershell
uv run --locked --extra dev pytest --basetemp="$(Join-Path $env:TEMP ([guid]::NewGuid().ToString()))"
uv run --locked --extra dev pytest tests/test_skill_evolution.py --basetemp="$(Join-Path $env:TEMP ([guid]::NewGuid().ToString()))"
uv run --locked --extra dev pytest --ignore=tests/test_skill_evolution.py -rs --basetemp="$(Join-Path $env:TEMP ([guid]::NewGuid().ToString()))"
npx.cmd --yes --package=node@22.22.0 --package=@fission-ai/openspec@2.4.1 openspec validate --all --strict
git diff --check
```
