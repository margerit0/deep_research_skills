# Validation

## 已实现行为

真实研究输入框在 Skills 旁显示 Tavily 供应商菜单，默认官方，可选已配置的 Ivanli。第三方凭据仅写入被 Git 忽略的后端本地 `.env`。本轮供应商与服务端配置修订进入受理快照，预研异步检索、正式同步检索、澄清、重试及恢复共同使用原修订。旧请求省略供应商时不增加 payload 字段，旧快照沿用原客户端。

## 替身与离线验证

- 前端 `npm --prefix frontend run typecheck` 通过。
- 供应商浏览器用例 9 项通过，覆盖默认、切换、发送、澄清锁定、刷新、同身份重试、过期目录及未配置选项。
- `live-submissions.spec.ts`、`live.spec.ts`、`workspace.spec.ts`、`demo.spec.ts`、`recordings.spec.ts` 和 `workflow-execution.spec.ts` 共 103 项通过。
- 320、390 和 1440px 布局通过浏览器边界检查；已查看 320 和 1440px 截图，菜单位置与工具栏正常，无横向溢出。
- 后端全量测试出现仓库指南已记录的 3 项 Skill CLI 导入隔离断言失败。按指南独立进程复核：`tests/test_skill_evolution.py` 为 73 项通过，其余后端测试为 651 项通过、23 项跳过。
- 23 项跳过来自未启用的原生流程 HTTP 用例及性能基准，分别受 `ATLAS_WORKFLOW_M0_API`、`ATLAS_WORKFLOW_M3_API` 和 `ATLAS_WORKFLOW_M4_PERF` 控制。
- Windows 默认 pytest 临时根目录存在访问限制，验证改用项目内新建的独立 `--basetemp` 目录。分组日志保存在 `.local/tavily-provider-validation/`。
- 本变更 OpenSpec 严格校验与 `git diff --check` 通过。后者仅提示当前仓库的 LF/CRLF 转换，不报告空白错误。
- 检查已修改文件、变更文档和真实响应记录，未发现第三方凭据泄漏。

## 真实供应商对比

2026-12-26 按用户追加要求，对官方与 Ivanli 各调用一次，使用完全相同的参数：`query=latest AI agent news`、`topic=general`、`search_depth=basic`、`include_answer=true`、`max_results=5`。请求同时发出，没有重试。

两边均为 HTTP 200，返回 5 条来源，URL、顺序、标题、摘录和相关性分数完全一致。完整 JSON 不同：Ivanli 每条结果增加 `id`，额外返回 `usage={"credits":1}`；`answer`、`request_id` 和 `response_time` 不同。本次官方请求耗时 2.704 秒、Ivanli 3.209 秒。

无凭据的完整响应及对比记录位于 `.local/tavily-provider-validation/response-comparison.json` 和 `comparison.md`。本次观察只覆盖这一组参数。

## 未验证范围

未运行真实模型的完整研究流程，未启用上述原生流程 HTTP 与性能基准。没有中断或重启用户现有后端研究；修改本地环境后须重启后端并刷新页面，才能读取新供应商配置。
