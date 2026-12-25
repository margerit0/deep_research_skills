# Tasks

## 1. 配置与归档

- [x] 1.1 增加角色、全局及目录配置并固定修订，运行配置测试验证优先级、非法输入、恢复及旧 ID 兼容。
- [x] 1.2 更新环境模板、维护说明及接口契约，核对公开字段保持兼容。

## 2. 请求传递

- [x] 2.1 补齐非流式 JSON 读取选项，运行 HTTP 替身验证 Chat 与 Responses 的普通、结构化、工具、纠正和兼容路径实际发送 xhigh。
- [x] 2.2 将本地 DeepSeek 目录项设为 xhigh，脱敏核对配置及实际模型请求载荷，说明替身验证和真实调用范围。

## 3. 集成验证

- [x] 3.1 运行相关测试及全量后端测试，按仓库约定复核 Skill 导入隔离失败并记录结果。
- [x] 3.2 通过变更严格校验和 git diff --check，记录验证范围并核对任务勾选。

## Workflow follow-up

- 完成实施和验证后归档本变更，检查主规范合并结果、全部严格校验和 git diff --check。

## Verification

- 配置、Responses、结构化流、模型传输及 Scoping 离线测试：99 passed，4 项 SDK 序列化警告。
- 首轮默认临时目录存在 Windows 权限错误，改用独立的 `.local/pytest-reasoning-*` 测试目录后通过。原生 Chat 测试使用构造参数验证，绑定覆盖在普通及 JSON 读取中验证。
- 本地 DeepSeek 目录项已配置为 `xhigh`。通过配置作用域构造 Scoping 模型，真实网关一次 Responses 请求实际携带 `reasoning.effort=xhigh`，返回 `ok=true` 并通过严格 schema 校验。
- 真实验证仅覆盖小型结构化请求，原失败研究及完整检索流程未重新执行。既有任务保留原修订；新配置需加载后选择新修订。
- 全量后端测试：658 passed、23 skipped、3 failed、4 warnings；失败均为仓库已说明的 Skill CLI 导入隔离断言。独立 Skill 进程复核：73 passed；独立其余后端进程：588 passed、23 skipped、4 warnings。
- 运行中的 2024 后端尚未加载新目录修订，查询确认存在一个原生 running 研究；按维护约定保留当前运行，待空闲后重启加载。
- 23 项跳过属于显式开启的工作流 M0/M3 原生 API 及 M4 性能测试；本次未改变流程契约或前端实现，未额外运行这些验收及前端测试。
- 变更已归档并合并到 run-configuration 主规范；`openspec validate --all --strict` 为 11 passed、0 failed，`git diff --check` 通过。
