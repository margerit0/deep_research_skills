# Proposal

## Why

研究对象待补充时，用户在提示下找不到可编辑的输入框。重新生成期间旧提案变为只读，底部的通用消息框难以辨认用途。

## What Changes

- 在待补充和生成失败的提案中直接输入并发送线索。
- 修订等待期间提供草稿入口，与底部消息框共用内容。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `research-lifecycle` 补充线索、暂存草稿及重新生成时的操作边界。

## Impact

涉及工作台、提案交互测试及契约。沿用原有后端、历史记录与修订请求。
