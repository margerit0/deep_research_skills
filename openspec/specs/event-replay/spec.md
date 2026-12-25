# 实时进度与事件回放 Specification

## Purpose

为研究员进度、写作草稿和已发布流程的父节点分别提供可核对的观察记录，使页面在断流后能够补回已确认内容并准确提示缺口。

## Requirements

### Requirement: 分离进度事件

工作台 SHALL 按后端能力区分研究员、`atlas.report_event` 和 `atlas.workflow_event`，校验归属、事件 UUID 与序号。

#### Scenario: 并行或追加委派

- **WHEN** 不同轮次产生多个任务且 SSE 重复推送一个事件
- **THEN** 按实际任务身份分别展示，每个事件只应用一次，其他 run 的事件不能混入

#### Scenario: 安全展示进度

- **WHEN** 工具调用有原始正文、模型推理或供应商异常
- **THEN** 研究员事件只暴露允许的任务、阶段、查询、Skill、来源与笔记等字段，排除上述原始内容和凭据

### Requirement: 恢复观察位置

启用持久回放时，系统 SHALL 先尝试提交事件日志再投递；浏览器将事件与对应回放位置一并保存，独立管理 SSE 游标。

#### Scenario: 后端进程中断

- **WHEN** 父节点尚未写入检查点但部分事件已经提交
- **THEN** 按原 run 分页补回这些事件，未确认结束的任务显示状态未确认，不启动新执行

#### Scenario: 日志或本地存储不可用

- **WHEN** 日志过期或有缺口，或浏览器持久化失败
- **THEN** 提示记录不完整或保存失败，保留已知内容，不以未保存的数据推进持久位置

### Requirement: 拼接连续草稿

客户端 SHALL 按 run、受理 attempt 和 `writing_attempt_id` 隔离草稿，只拼接连续序号且 UTF-8 字节偏移相符的正文块。

#### Scenario: 中文正文中间丢块

- **WHEN** 后续 `delta` 的 offset 超过已有正文的字节数
- **THEN** 暂停拼接缺口之后的内容，等待补回或由终态正文校准

#### Scenario: 写作尝试替换

- **WHEN** 一次写作失败后收到新尝试的 `started`
- **THEN** 保留原失败草稿，以新身份从零开始显示正文

#### Scenario: 正文结束但终态未到

- **WHEN** 收到 `finished`、SSE 结束或日志 `sealed`
- **THEN** 继续等待终态检查点，不据此宣告研究成功
