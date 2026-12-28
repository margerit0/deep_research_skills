# 本地历史会话性能验证

2026-12-26 使用 Chrome 隔离浏览器、现有 API 替身与 12 条模拟历史测试。JSON 共 4,965,062 个 JavaScript 字符，每条研究笔记约 40 万字符；不访问日常浏览器历史，不调用真实模型。

| 操作 | 优化前保存前同步处理 | 优化后保存前同步处理 | 优化后点击到下一帧 |
| --- | --- | --- | --- |
| 切换历史 | 577–677 ms | 1.4–3.2 ms | 34–62 ms |
| 删除另一会话 | 548 ms | 2.8 ms | 36 ms |

优化前长笔记完整排版，热身后切换到下一帧约 2.2 秒；优化后长笔记先提供展开入口。下一帧测量不等同于完整可交互时间，数据是本机受控样本，不代表所有设备。首次旧格式转换和接近容量时的整体压缩回退仍有编码成本。

实现使用单键 `thread-chunks-v1` 信封和会话正文编码缓存，切换、草稿和研究选择变化复用未变化的正文，删除移除指定条目；写入失败保留旧持久记录。校验后读取新格式可复用已保存编码。完整存储兼容与执行边界见 [后端契约](backend-contract.md#本地历史保存与查看)。

长笔记和任务材料展开后才挂载完整内容。长报告收起时只挂载有限预览，展开时显示所有章节；复制与下载保留完整原始 Markdown。

## 复验

在仓库根目录运行：

```powershell
npm --prefix frontend run typecheck
npm --prefix frontend test -- tests/workspace-storage.spec.ts tests/recent-conversations.spec.ts tests/report-card.spec.ts tests/history-performance.spec.ts
$env:ATLAS_HISTORY_PERF = '1'
npm --prefix frontend test -- tests/history-performance.spec.ts --workers=1
Remove-Item Env:ATLAS_HISTORY_PERF
```

桌面计时测试默认跳过；显式开启时要求每次导航保存前处理少于 50 ms、下一帧少于 100 ms，附带 JSON 指标，并核对删除后的全部研究成果。应避免同时运行其他 Playwright 进程，它们默认共用报告目录。

已通过类型检查、生产构建、33 项存储/最近对话/报告卡测试，以及 2 项历史浏览器测试（含显式桌面计时）。完整前端回归为 **271 passed / 34 skipped**；跳过 32 项显式启用的原生 API 场景和历史、流程两个计时场景，历史计时已在独立分组显式执行通过。真实模型调用和日常浏览器历史不在本次验证范围。

前一轮两个 Playwright 进程共用输出目录，导致恢复用例在收尾时出现 `ENOENT`（84 passed / 1 failed）；单次完整回归已通过该用例。后续复验使用单个 Playwright 进程。

OpenSpec 变更已归档为 `2026-12-26-optimize-history-interactions`；归档后的全部规范严格校验为 **11 passed / 0 failed**，`git diff --check` 通过。
