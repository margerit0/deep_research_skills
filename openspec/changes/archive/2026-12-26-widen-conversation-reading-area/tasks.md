# Tasks

## 1. 阅读布局

- [x] 1.1 调整共享滚动容器、正文上限和输入框宽度，通过 320、768、1024、1440 和 1920px 的临时浏览器布局检查核对加宽效果、滚动条位置及横向溢出。
- [x] 1.2 运行 `npm --prefix frontend run typecheck`，以及 `report-card.spec.ts`、`live-report.spec.ts` 和 `recordings.spec.ts`，验证报告展开、引用、导出与实录回放。

## 2. 规范核对

- [x] 2.1 运行本变更的严格校验并核对 `git diff --check`，记录替身验证通过范围与未验证范围。

## Validation scope

前端验证使用独立临时浏览器和 HTTP 替身，不创建真实后端研究。本次为 CSS 布局调整，不需要后端测试或真实模型调用。

- 类型检查通过，三组前端测试共 48 项通过。
- 六种布局组合通过，包括 1440px 流程图展开与关闭、1920px 关闭、1024px 展开、768px 和 320px 关闭。
- 1440px 关闭流程图时，报告正文由 610px 加宽到 886px；滚动区域右边缘由 1158px 移至对话区右边缘 1429px。所有检查尺寸均无页面横向溢出。
- 变更严格校验与 `git diff --check` 通过。临时截图和测量结果位于 `.local/widen-conversation-reading-area/`。
- 归档后主规范已合并；全量严格校验的 11 项主规范通过，另一项进行中的 `add-tavily-provider-selection` 变更因尚无增量规范失败。本次不修改该变更。

## Workflow follow-up

- 实现与验证完成后归档变更，核对合并后的主规范。
- 运行 `openspec validate --all --strict` 和 `git diff --check`。
