# Tasks

## 1. 精简模型菜单

- [x] 1.1 统一筛选与排序六个角色的可选模型，保留隐藏修订的当前值；通过 `backend-controls.spec.ts` 核对列表和选择行为。
- [x] 1.2 更新普通模型替身和工作台契约说明；通过现有 `live-submissions.spec.ts` 验证配置选择、平衡预设与锁定行为。

## 2. 集成验证

- [x] 2.1 运行工作台 typecheck、上述两组浏览器替身测试、变更严格校验与 `git diff --check`，记录结果及真实模型调用未验证范围。

## Validation

- `npm.cmd --prefix frontend run typecheck`：通过。
- `npm.cmd --prefix frontend test -- tests/backend-controls.spec.ts tests/live-submissions.spec.ts`：36 项通过，包含六个菜单的完整顺序、隐藏当前修订、手选及已有受理恢复行为。
- `openspec validate simplify-model-options --type change --strict` 与 `git diff --check`：通过。
- 归档后 `openspec validate --all --strict`：12 项通过；合并后的主规范包含新增菜单要求及全部三项场景。
- 未调用真实模型；本次只修改菜单展示，后端模型调用参数及归档行为不变。

## Workflow follow-up

- 完成后归档 `simplify-model-options` 并检查合并后的主规范，运行 `openspec validate --all --strict`。
- 按 `openspec/README.md` 的规则仅提交本变更，核对暂存差异并执行一次本地 git commit，报告短哈希，不推送。
