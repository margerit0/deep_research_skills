# 发布流程执行与绑定 Specification

## Purpose

规定发布后的流程如何在研究工作台中被选择、固定和执行，确保历史研究能沿原有版本回读，且不会因发布或归档改变执行路径。

## Requirements

### Requirement: 按实际能力开放入口

后端 SHALL 独立声明 `workflow_editor_version` 与 `workflow_execution_version`，执行前校验生产工厂、运行时、编译器和节点实现。

#### Scenario: 只有编辑能力

- **WHEN** 管理存储就绪但缺少可执行实现
- **THEN** 允许管理草稿，拒绝需要缺失实现的发布或执行，不切换到内置图

#### Scenario: 历史实现已不可执行

- **WHEN** 原 v1 修订完整且可验证，但业务实现不可用
- **THEN** 仍可按原绑定查看历史，不能用最新修订代替原实现运行

### Requirement: 固定 thread 的修订

工作台 SHALL 在同一受理事务中固定流程绑定、逐提交副本、有效配置和 run 身份。已有绑定的 thread 始终使用原修订。

#### Scenario: 继续已绑定会话

- **WHEN** 新版本发布或流程被归档，原会话省略 `workflow_ref`
- **THEN** 沿用原修订，归档只阻止新绑定，显式切换修订返回 `workflow_binding_conflict`

#### Scenario: 旧图会话请求升级

- **WHEN** 已有内置图历史的 thread 显式选择发布流程
- **THEN** 返回 `legacy_workflow_locked`，省略或传入空引用仍兼容旧请求摘要

#### Scenario: 受理事务回滚

- **WHEN** 创建绑定后受理写入失败
- **THEN** 不留下孤立的 thread 绑定或缺少配置的受理记录

### Requirement: 执行定义限定路由和更新

`research_workflow` SHALL 仅在正常继续时采用定义中的唯一后继，等待、失败或部分完成走系统出口。

#### Scenario: 优化计划

- **WHEN** `optimize_plan` 返回更新后的简报
- **THEN** 同时替换 `research_brief` 和 `supervisor_messages`，避免旧简报叠加

#### Scenario: 整理材料

- **WHEN** `organize_notes` 输出整理结果
- **THEN** 写入独立 `organized_notes`，保留原始笔记与来源，显式空结果按失败处理

#### Scenario: 澄清等待用户

- **WHEN** 澄清节点返回等待补充
- **THEN** 本次执行结束，不沿正常边继续生成简报

### Requirement: 保留恢复兼容性

恢复 SHALL 验证原修订与配置，仅在检查点存在相应字段时把 `workflow_binding` 和 `organized_notes` 计入输入摘要。

#### Scenario: 读取旧检查点

- **WHEN** 历史检查点缺少两个新增字段
- **THEN** 保持原摘要格式，不补写空值

#### Scenario: 扩展节点执行中断

- **WHEN** 中断发生于计划优化或材料整理
- **THEN** 不允许把扩展节点当成可直接恢复的父节点

### Requirement: 提案模式遵守发布流程的澄清边界

新启用交互提案的研究 SHALL 使用包含澄清节点的执行路径。服务端不得插入隐藏节点、篡改已发布修订或在缺少确认时沿正常边启动研究。

#### Scenario: 发布流程包含澄清节点

- **WHEN** 澄清节点生成或更新交互提案
- **THEN** 本次执行以等待补充退出，确认后由同一流程版本沿既有正常边生成简报，计划优化不得改变已确认范围

#### Scenario: 选择无澄清节点的修订

- **WHEN** 新提案研究选择或继承了跳过澄清的发布流程
- **THEN** 在创建受理和执行之前说明不兼容，提示选择含澄清的修订或另开会话，不自动改绑或切换内置图

#### Scenario: 历史执行沿用原修订

- **WHEN** 查看、补答或恢复提案模式启用前的研究
- **THEN** 按原绑定和原规则处理，未含澄清节点的历史版本仍可查看，归档限制保持有效
