# Tasks

## 1. 模型读取策略

- [x] 1.1 在集中工厂设置 read=240、connect=10，保留 write/pool=60；验证启动、恢复及非 Grok 构造测试。
- [x] 1.2 配置 Grok 的 JSON 回退复用模型读取超时，验证 native、JSON 流与非流式 JSON 的实际 HTTP 参数及既有请求预算。
- [x] 1.3 更新维护与接口说明，核对 240 秒读取窗口与重试、研究总时限的区别。

## 2. 验证与生效

- [x] 2.1 运行相关离线测试和后端全量回归，按 AGENTS.md 分进程复核导入隔离失败并记录结果。
- [x] 2.2 严格校验 OpenSpec 与 git diff --check，核对无须迁移检查点。
- [x] 2.3 确认没有活动研究后核对开发服务自动重载，必要时重新启动管理的后端，以健康检查验证服务恢复；不发起真实模型请求。

## Validation evidence

- 相关离线测试：`test_run_configuration.py`、`test_structured_output_stream.py`、`test_model_transport.py`、`test_research_agent_scope.py`，61 passed，1 warning。真实 HTTP 客户端使用模拟传输，native、JSON 流和非流式 JSON 均验证请求的 connect=10、read=240、write/pool=60，且各只发送一次请求。
- 后端全量：620 passed、23 skipped、3 failed、1 warning。失败均为 `test_skill_evolution.py` 的 CLI 导入隔离断言，符合 AGENTS.md 指定的分进程复核情形。
- 先单独运行 `test_skill_evolution.py`：73 passed；再独立运行 `pytest --ignore=tests/test_skill_evolution.py`：550 passed、23 skipped、1 warning。未修改生产逻辑以掩盖警告；warning 来自原生结构化输出测试中的 Pydantic 序列化。
- 变更严格校验与 `git diff --check` 通过。模型修订及检查点字段无变化，无须数据迁移。
- 本地时间 2026-12-26 01:05 重启启动器管理的后端。重启前确认 11 个线程中没有 pending/running 的研究，并核对进程 PID、创建时间及监听进程归属。新进程启动晚于模型工厂修改，`/atlas/config` 和前端代理 `/api/atlas/config` 均返回 HTTP 200；原前端进程继续运行。
- 未调用真实模型供应商，未重跑失败研究；供应商端长请求的端到端成功率尚未验证。

## Workflow follow-up

- 已归档至 `2026-12-26-increase-grok-read-timeout`，检查合并后的 `run-configuration` 主规范，`openspec validate --all --strict` 为 11 passed、0 failed，最终 `git diff --check` 通过。
