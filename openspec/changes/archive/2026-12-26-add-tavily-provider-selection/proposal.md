# Proposal

## Why

工作台目前只能使用后端统一的 Tavily 配置，用户无法在一次研究开始前选择官方服务或 Ivanli 第三方服务。需要在 Skills 旁提供选择，并让本轮澄清、重试和恢复持续使用同一供应商。

## What Changes

- 在真实研究输入框的 Skills 选择旁增加 Tavily 供应商菜单，默认使用现有 `.env` 中的官方配置。
- 后端提供官方与 Ivanli 的公开供应商目录，独立读取第三方地址和凭据，客户端只提交供应商标识。
- 将供应商及服务端配置修订固定到研究快照，保持并行调用隔离和旧提交兼容。
- 更新接口、环境示例和维护说明，验证选择、实际搜索路由、鉴权及恢复行为。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `run-configuration`：按次选择、固定及恢复后端配置的 Tavily 供应商，公开信息不包含凭据或网关地址。
- `evidence-collection`：预研与研究工具根据本轮供应商调用搜索，并保留原有来源处理及独立重试规则。

## Impact

影响 `run_configuration.py`、`utils.py`、`scoping_reads.py`、前端真实研究配置菜单、选择与快照 schema，以及相应后端和浏览器测试。复用 Tavily SDK、现有配置归档与执行作用域，不新增依赖。省略供应商的旧请求和旧快照继续使用原有 Tavily 配置；流程定义格式保持现状，运行时仍可单独选择供应商。
