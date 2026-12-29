# Verification

## Implementation

- 在 `D:\deep_research_public_preview` 的 `public` 分支实施，起点为 `c256840`，开始时工作区干净。
- 独立报告版本卡片与样式接入 `LiveReport`，版本状态、保留原因与修订摘要分层展示。保留原生版本选择、详情折叠及原有受理授权。
- 摘要使用当前 delivery 的修订记录及可靠待核实集合。未知数量显示未确认；默认保留使用蓝色标签，不作为核验通过标记。
- 更新报告阅读文档，并从预算样式中移除原版本区域样式。

## Validation

- `npm.cmd --prefix frontend run typecheck`：通过，包含截图采集修复后的最终测试源码。
- `npm.cmd --prefix frontend run build`：通过，保留已有的大体积构建块提示。
- 本次变更的六个前端实现、样式、测试与文档文件通过 Prettier 检查。
- 设置 `ATLAS_TEST_PORT=5185`，使用独立前端服务及仓库 HTTP 替身。
- 首轮 `live-submissions.spec.ts --grep versions`：18 passed。
- 六文件组合：`live-submissions.spec.ts`、`live-report.spec.ts`、`report-version-recovery.spec.ts`、`report-delivery.spec.ts`、`report-card.spec.ts`、`report-review-recovery.spec.ts`，实际为 227 passed、1 failed。唯一失败位于可选截图采集，原生页面保存阅读选择时目标元素被替换，错误为 `locator.screenshot: Element is not attached to the DOM`；交互与权限断言没有失败。
- 修复只针对截图：在 5 秒范围内重新解析 Locator 并采集，关闭截图动画。所有点击、键盘操作、导出和运行次数断言均在重试之外。
- 修复后复跑 `live-submissions.spec.ts --grep versions`：18 passed，其中包含原失败的 320px 深色场景。与组合通过项去重后，228 个唯一用例均完成验证；没有把重复复测相加。
- OpenSpec 变更 strict 校验及 `git diff --check` 通过。归档后核对主规范，原有版本要求保留，新卡片要求完整合并；`openspec validate --all --strict` 为 12 passed、0 failed，`openspec list` 无在途变更。

## Review

- 主代理检查最终实现、接入和测试差异，核对桌面、窄屏及深色截图，版本、摘要和只读入口呈现正常。
- 独立代理首次只读 review 通过，覆盖摘要归属、未知统计、授权、原生折叠、容器与主题样式，以及原有恢复竞态和导出断言。
- 截图采集修复后再次独立只读 review 通过，确认重试只包含截图、仍有失败上限，未掩盖产品断言或重复执行研究操作。

## Evidence and Scope

- 六张版本卡片截图保存在 `.local/ui-screenshots/report-version-card-*.png`，分别为 1440px 浅色、320px 浅色与 320px 深色下的默认保留稿和最新稿；截图为离线替身示例。
- 初次截图失败的上下文与 trace 保存在 `.local/ui-review/initial-screenshot-*`，不写入版本控制。
- 全程未发起真实模型、搜索或费用实验，未修改凭据与真实历史。已有 5173 前端和 2024 后端服务保持运行。
