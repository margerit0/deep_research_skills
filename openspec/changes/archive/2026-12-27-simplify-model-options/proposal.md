# Proposal

## Why

模型菜单同时展示普通修订与 32000 tokens 修订，且思考强度顺序混杂。用户需要精简选项，并按 Grok、DeepSeek 及从低到高的强度快速查找。

## What Changes

- 工作台的模型下拉菜单排除 `max_tokens=32000` 的可选项。
- 先展示 Grok，再展示 DeepSeek，同一模型按 `low`、`medium`、`high`、`xhigh` 升序展示。
- 当前默认或历史配置若属于被隐藏的修订，保留原值并显示当前配置，不能作为新选项重新选择。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `run-configuration`：约束工作台模型选项的展示与排序，保留已固定配置的兼容性。

## Impact

涉及 `frontend/src/components/BackendControls.tsx`、工作台说明与浏览器替身验证。后端公开目录、角色默认映射、归档修订及受理字段保持原有契约。
