# Tasks

## 1. 报告版本卡片

- [x] 1.1 实现独立版本卡片、主题样式和版本状态层级，通过前端 typecheck 与构建核对组件接入。
- [x] 1.2 展示当前稿的默认可见修订摘要与可展开详情，保留未知数量、不可比说明及只读切换，更新并通过 `live-submissions.spec.ts` 中的多版本、核验不可用与恢复用例。
- [x] 1.3 更新 `frontend/docs/report-delivery.md`，说明摘要和详情的展示位置，并核对与实际交互一致。

## 2. 集成与复审

- [x] 2.1 运行报告阅读、版本恢复、交付、长报告及提交相关离线回归，记录 HTTP 替身验证范围；此次展示调整不发起真实模型或搜索调用。
- [x] 2.2 核对桌面、320px 窄屏、深色外观和键盘操作，交付本地截图；检查差异并 review，发现问题修复后再次 review。
- [x] 2.3 通过 OpenSpec 变更 strict 校验和 `git diff --check`，记录测试与复审结果。

## Workflow follow-up

- 实现与复审完成后归档变更，运行 `openspec validate --all --strict` 和 `git diff --check`，核对合并后的主规范。
- 归档且校验通过后，按 `openspec/README.md` 提交规则执行一次包含变更 ID 的本地 `git commit`，报告短哈希，不自动推送。
