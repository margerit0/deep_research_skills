# 幂等受理与执行恢复 Specification

## Purpose

规定工作台在响应丢失、服务重启和检查点不完整时能做哪些操作。保证适用于保留受理库、配置归档和原生持久化数据的受支持本地服务。

## Requirements

### Requirement: 持久化提交意图

声明 `submission_recovery_version: 1` 时，服务端 SHALL 在创建原生 run 前固定提交摘要、前一 turn、有效配置与 run UUID。

#### Scenario: 响应丢失后重试

- **WHEN** 客户端用相同 thread、turn 和相同内容再次请求
- **THEN** 回读原受理及固定的 run 身份，已完成的 turn 仍返回其原终态检查点

#### Scenario: 相同身份更改内容

- **WHEN** 请求复用已受理的 turn 却更改输入或所选配置
- **THEN** 拒绝冲突请求，不覆盖原有记录

#### Scenario: 过时页面提交

- **WHEN** 另一个标签页已推进会话，提交仍指向先前的 turn
- **THEN** 拒绝过时输入，不并发推进同一 thread

### Requirement: 只有显式操作才能启动执行

浏览器 SHALL 先保存提交或恢复身份和请求内容，刷新、重连及结果未知时只对账。

#### Scenario: 本地存储写入失败

- **WHEN** 新标识无法持久保存
- **THEN** 保留内存草稿，阻止发送新的提交或恢复请求

#### Scenario: 旧后端未声明受理能力

- **WHEN** 旧 run 创建响应丢失
- **THEN** 按 metadata 查询原 run，不自动重发问题

### Requirement: 验证原执行边界

服务端 SHALL 在确认旧执行已停止并核对受理归属、节点、阶段、输入摘要、原配置及适用的流程绑定后，才允许从精确检查点继续。

#### Scenario: 恢复常规父节点

- **WHEN** 中断位置为可验证的 `clarify_with_user`、`write_research_brief` 或具备可写材料的 `final_report_generation`
- **THEN** 以 `input: null` 创建独立恢复 run，允许再次调用当前模型，写作恢复不重跑检索或压缩

#### Scenario: 拒绝不完整检查点

- **WHEN** 下一节点不唯一、状态摘要不同或原配置无法验证
- **THEN** 拒绝执行，保留已经确认的成果

#### Scenario: 恢复请求重复送达

- **WHEN** 客户端重试相同恢复 attempt
- **THEN** 返回原 attempt 的记录，不再分配另一个恢复 run

### Requirement: 按委派记录恢复研究阶段

`supervisor_subgraph` 的恢复 SHALL 额外核对持久化首轮输入和所属提交，按任务回执决定后续执行。

#### Scenario: 已有可信委派记录

- **WHEN** 核对通过后存在已完成、未派发和回执未知的任务
- **THEN** 复用已完成结果，只派发尚未发出的任务，跳过回执未知的任务

#### Scenario: 旧研究缺少委派记录

- **WHEN** 父研究节点中断且无法确认首轮输入
- **THEN** 拒绝恢复该节点，允许保留已有成果另建研究
