# 按次配置与模型调用 Specification

## Purpose

规定一次研究使用的模型及 Skill 修订如何选择、隔离和恢复，防止并行任务相互影响，并约束结构化输出的网关兼容行为。

## Requirements

### Requirement: 固定本轮配置

支持 `configuration_version: 1` 的服务 SHALL 接受目录中的模型和 Skill 修订，随受理意图持久化有效配置，隐藏凭据和网关地址。

#### Scenario: 默认值在澄清期间变化

- **WHEN** 首次受理后管理员调整默认模型或修改 Skill 文件，用户回答澄清
- **THEN** 继续使用原修订，重试和恢复也使用原快照

#### Scenario: 手选空集合

- **WHEN** 用户手动选择零个 Skill
- **THEN** 索引与正文均不可用，不能回退至自动加载全部 Skill

#### Scenario: 无效修订

- **WHEN** 请求选择目录中不可用的修订
- **THEN** 拒绝该选择，不用当前默认值替换

### Requirement: 隔离并行调用

运行时 SHALL 将配置作用域传至异步子图及摘要线程，按角色与修订区分模型，保持进程内共享的研究员、摘要和压缩限流。

#### Scenario: 并行选择不同修订

- **WHEN** 两个研究同时调用网页摘要
- **THEN** 各自使用本轮配置与允许的 Skill 集合，进程默认配置保持不变

### Requirement: 统一校验结构化输出

Scoping 和结构化评估器 SHALL 复用 `structured_output_fallback.py`，只有通过目标 schema 校验的内容才能作为结构化结果。

#### Scenario: Qwen 返回空选择

- **WHEN** 命中 Qwen 兼容路径并收到 `choices=null`
- **THEN** 使用 `/no_think` JSON 和 SDK 原始响应路径，最多尝试两次，仍失败时保留脱敏的载荷诊断

#### Scenario: 显式选择 JSON 流

- **WHEN** `json_object` 流缺少正常结束信号或对象不符合 schema
- **THEN** 报告读取或校验错误，不将局部内容修复成成功结果
