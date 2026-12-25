# Tasks

## 1. 模型目录与协议

- [x] 1.1 添加后端额外模型目录和选择白名单，验证默认值、凭据隔离、未知选择及修订恢复测试。
- [x] 1.2 在工厂及结构化回退中固定 Responses，使用 HTTP 替身验证文本、原生结构化、JSON 兼容和工具调用路由及原请求预算。
- [x] 1.3 更新环境模板、维护手册和工作台契约，并在本地保存新网关的独立凭据与模型目录。

## 2. 验证与生效

- [x] 2.1 运行相关测试及后端全量回归，按 AGENTS.md 分进程复核导入隔离失败，记录通过、跳过及警告。
- [x] 2.2 严格校验变更并完成最小真实模型连通性检查，区分离线替身、真实调用及未验证范围。
- [x] 2.3 确认没有活动研究后仅重启管理的后端，核对模型目录和前端代理健康，完成 git diff --check。

## Validation evidence

- 初版相关离线测试 71 passed、2 warnings；补充兼容响应转换后，Responses 与配置测试 36 passed、2 warnings。最后将标准 Responses 用例也接入兼容客户端复核：16 passed、2 warnings，证明原生 JSON/SSE 透传、UTF-8、同步/异步工具调用、用量、取消与断流处理。
- 最终后端全量：639 passed、23 skipped、3 failed、3 warnings。三项失败均为 AGENTS.md 指定的 Skill CLI 导入隔离断言；按规定先独立运行 Skill 用例 73 passed，再独立运行其余后端 569 passed、23 skipped、3 warnings，共 642 passed。警告来自 Pydantic 的原生结构化响应序列化，不修改生产逻辑掩盖警告。
- 真实模型列表接口 HTTP 200，确认存在 `deepseek-v4.1-flash-1017`。首次 Responses 解析检查失败，原始诊断确认网关的 `/v1/responses` 和 `/responses` 返回 `object=chat.completion`，随后增加明确的响应体兼容转换，所有请求继续采用 Responses 路由及载荷。
- 最终真实结构化输出返回 `answer=ok`，耗时 9.22 秒；真实工具调用返回 `Ping(value=ok)`，耗时 4.75 秒，未执行工具；真实流式读取返回 `OK`，终态 `completed`，首段文本 6.18 秒、总计 6.23 秒。检查未启动研究或写入研究执行记录，完整真实研究流程尚未验证。
- 新凭据仅保存在忽略的后端 `.env`。新增目录未更改六个默认角色，公开目录、快照及归档只包含允许的描述/定义，健康检查确认 HTTP 返回中没有凭据、凭据变量名和网关地址。
- 重启前核对 12 个线程没有 pending/running 研究，并验证启动器进程 PID、创建时间及监听进程归属；仅重启管理的后端，前端复用。后端与前端代理均返回 HTTP 200，两个目录均包含新模型 `provider=openai-responses`。
- 变更严格校验与 git diff --check 通过，无须迁移检查点。前端业务代码及流程契约源无变化。

## Workflow follow-up

- 已归档至 `2026-12-26-add-responses-model-catalog`，核对合并后的 `run-configuration` 主规范；`openspec validate --all --strict` 为 11 passed、0 failed，最终 `git diff --check` 通过。
