# 交接给实施 Agent

下方文字可直接复制到同一工作区的新会话。已完成设计，代码实现与验收仍待执行。

```text
请在 D:\deep_research_public_preview 直接实施已确认的 OpenSpec 变更 deliver-reports-before-review。用户即将演示，请先打通历史报告，再完成实时交付、手动修订和回归验收。不要重新立项，不要只给计划，也不要另做静态演示页。

先读 AGENTS.md、openspec/README.md，再读 openspec/changes/deliver-reports-before-review/ 下的 proposal.md、design.md、specs/、tasks.md 和 acceptance.md。核对对应主规范、测试、openspec list 和 git status。当前工作区有未提交和未跟踪的前端组件、样式、测试及文档，尤其是 LiveReport.tsx。基于当前工作树增量修改，不要重置、丢弃或混入无关改动。

目标是完整正文可验证后立即交付，原 run 继续核验。有完整报告时主界面显示“报告已生成”，核验中、核验通过、有待核实内容、核验暂未完成和研究范围受限独立呈现。保留真实业务状态和正式发布条件，不把审核拒绝改成成功。核验详情默认收起，可信数量按唯一断言统计，不给置信度。可定位项支持正文标记与双向跳转。完整稿可复制和下载，未核验通过的导出带风险提示，残稿不能当报告导出。

优先验证历史 finished → failed、107 项中 94 项有依据而 13 项待核实但只有 12 条详细意见的案例。只有动作回执允许且用户主动选择时才重新核验、修订或补证。取消常规生成后的自动语义重写，保留传输重试、格式纠正和同稿回查。严禁仅删审核回调或直接把未通过稿写入 final_report。

按 tasks.md 实施并逐项勾选，按 acceptance.md 验收。历史样本只读，不用真实付费调用做演示，不改用户数据，不硬编码样本。历史可演示后先告知我如何打开，再继续完成剩余工作。完成后同步契约和维护说明，按仓库规则验证、归档并仅提交本变更，不推送。最终报告演示路径、验证结果、未验证项和提交情况。
```

## 快速入口

- [提案](proposal.md) 和 [技术设计](design.md)
- [实施清单](tasks.md) 和 [演示验收](acceptance.md)
- [研究会话](specs/research-lifecycle/spec.md)、[事件回放](specs/event-replay/spec.md)、[报告核验](specs/report-review/spec.md)、[操作恢复](specs/submission-recovery/spec.md)

未安装全局 CLI 时，在仓库根目录用以下命令读取实施指引。其他 OpenSpec 命令使用相同前缀。

```powershell
npx.cmd --yes --package=node@22.22.0 --package=@fission-ai/openspec@2.4.1 openspec instructions apply --change deliver-reports-before-review
```
