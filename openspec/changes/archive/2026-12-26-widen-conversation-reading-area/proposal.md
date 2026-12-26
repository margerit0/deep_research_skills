# Proposal

## Why

工作台将正文和滚动条一起限制在居中的 720px 容器中，宽屏阅读报告和比较表格时空间不足。用户希望滚动条向右移动，并增加正文左右的展示空间。

## What Changes

- 将对话滚动区域扩展到对话区右边缘。
- 增加居中正文的最大宽度，同步扩展输入框，保留窄屏自适应布局。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `research-lifecycle`：补充工作台对话与报告的阅读布局要求，覆盖桌面、流程图展开和窄屏。

## Impact

调整 `frontend/src/app.css`，适用于真实研究、模拟对话和实录回放。沿用现有组件、报告折叠与导出方式，不涉及后端接口或依赖变更。使用现有前端测试和临时浏览器布局检查验证。
