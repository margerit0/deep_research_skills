# Tasks

## 1. 最近对话删除

- [x] 1.1 实现按 ID 持久删除与活动会话切换，使用 Playwright 验证非当前、当前、最后一条、保存失败和迟到更新。
- [x] 1.2 实现桌面与抽屉的右键菜单、键盘操作、关闭与焦点恢复，使用 Playwright 验证 Esc、外部点击、滚动、边界和窄屏。
- [x] 1.3 保持实录隔离，使用 Playwright 验证临时实录无删除菜单、删除本地会话后退出并持久保存。
- [x] 1.4 更新 frontend/README.md 与 frontend/docs/backend-contract.md，核对操作步骤和仅删除本地缓存的边界。

## 2. 综合验证

- [x] 2.1 运行 frontend typecheck 和删除、工作台、存储、实录相关 Playwright 测试，记录浏览器及 API 替身验证结果；本变更不需要真实模型调用。
- [x] 2.2 运行 OpenSpec 严格变更校验和 git diff --check，确认规范、实现与文档一致。

## Validation

- `npm --prefix frontend run typecheck`：通过。
- `npm --prefix frontend test -- tests/recent-conversations.spec.ts`：11 项通过。
- `npm --prefix frontend test -- tests/workspace.spec.ts tests/workspace-storage.spec.ts tests/recordings.spec.ts`：40 项通过。
- 修改的 TypeScript、CSS 与测试文件 Prettier 校验：通过。
- `openspec validate add-recent-conversation-deletion --type change --strict` 与 `git diff --check`：通过。
- 验证使用真实 Chrome 与 API 替身，覆盖本地存储、压缩历史、菜单交互、实录与延迟响应；没有调用真实模型或运行后端全量测试。

## Workflow follow-up

- 实现和验证完成后归档变更，检查合并后的 research-lifecycle 主规范。
- 运行 openspec validate --all --strict 和 git diff --check，报告通过和未验证的范围。
