# Tasks

## 1. 本地标题状态与保存

- [x] 1.1 增加定向重命名动作、自定义标记和原子保存，使用浏览器回归核对非当前会话、失败重试、刷新及首轮研究命名。
- [x] 1.2 扩展分会话历史元数据，使用大历史回归核对标题标记与全部草稿、成果完整回读。
- [x] 1.3 更新 `frontend/docs/backend-contract.md` 的本地保存契约，核对旧格式兼容与服务端接口不变。

## 2. 菜单与标题编辑

- [x] 2.1 增加「重命名标题」菜单项、完整标题编辑框及键盘导航，浏览器测试验证预填、保存、空白禁用、取消和焦点恢复。
- [x] 2.2 验证浅色与深色窄屏抽屉和实录隔离，保留并复核既有删除菜单回归。
- [x] 2.3 更新 `frontend/README.md` 的右键与键盘使用说明，核对操作名称与实现一致。

## 3. 集成验证

- [x] 3.1 运行 `npm --prefix frontend run typecheck` 和最近对话、存储、提交及演示相关离线浏览器测试，记录替身验证结果与未进行真实模型调用的范围。
- [x] 3.2 运行 `openspec validate add-conversation-title-renaming --type change --strict` 与 `git diff --check`，核对本次差异保留已有未提交工作。

## Validation

- 最近对话、历史存储、研究提交、真实模式与演示的离线组合测试：86 项通过。补强演示期间保存失败处理后，最近对话 21 项再次全部通过。
- 最终 `npm --prefix frontend run typecheck`、`npm --prefix frontend run build`、涉及的 TypeScript 与 CSS 的 Prettier 检查通过。
- 变更 OpenSpec 严格校验、归档后的 `openspec validate --all --strict`（12 项通过）及保持仓库既有换行设置的 `git diff --check` 通过。合并保留既有要求，并加入两项重命名要求。
- 独立提交快照的 `npm --prefix frontend run typecheck`、最近对话与存储的 31 项离线浏览器测试，以及 OpenSpec 全量严格校验（12 项）全部通过。
- 后端使用浏览器替身，未进行真实模型调用或后端全量测试；本次只修改工作台本地标题管理。
- Markdown 全文件 Prettier 警告在任务前的文件快照中已存在，保留原有文档格式。

## Workflow follow-up

- 实现与验证完成后运行 `openspec archive add-conversation-title-renaming`，检查合并后的主规范，并运行 `openspec validate --all --strict` 和 `git diff --check`。
- 归档并校验通过后按 `openspec/README.md` 规则执行一次本地 `git commit`；仅暂存本变更，保留已有未提交与暂存内容，无法隔离时说明原因，不自动推送。
- 按用户明确要求执行本地提交，包含重命名、必要的右键删除菜单和分会话保存依赖，按块暂存样式、说明和主规范，其余已有工作区改动保留。提交前验证暂存内容可独立运行。
