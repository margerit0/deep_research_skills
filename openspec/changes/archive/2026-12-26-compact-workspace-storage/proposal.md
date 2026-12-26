# Proposal

## Why

工作台将所有会话、报告与回放记录直接写入同一份 localStorage JSON。历史记录增长后，容量不足会同时阻止保存草稿和提交新的研究，页面只显示通用保存失败提示。

## What Changes

- 无损压缩较大的本地工作台记录，兼容已有 JSON，完整保留会话、报告、回放与提交身份。
- 明确区分容量不足和存储不可用，提供重新保存操作。
- 保存失败时继续阻止新提交与恢复；重新保存成功只解除存储阻塞，不自动发送问题。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `submission-recovery`：增加大体积本地记录的无损保存与显式重新保存要求，保持提交前持久化和刷新只对账的语义。

## Impact

涉及 `frontend/src/state/useWorkspace.ts`、本地存储模块、保存失败提示、相关前端测试及维护说明。新增同步压缩依赖 `lz-string`。后端接口、检查点、配置归档与请求身份保持原契约；较小记录保持旧 JSON 格式，较大压缩记录须由更新后的前端读取。
