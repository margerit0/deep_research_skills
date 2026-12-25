# Skill 优化实验 Specification

## Purpose

限定 product-comparison 方法论优化的实验范围、数据隔离、候选比较与晋升方式，保证实验可追溯并保护当前生产正文和历史配置。

## Requirements

### Requirement: 限制外部调用与预算

实验 CLI SHALL 在不可变 manifest 中固定预算和门槛，执行前预留动作，外部诊断、生成和评估需要显式 `--allow-external`。

#### Scenario: 未开启外部访问

- **WHEN** 用户请求运行需要外部服务的阶段但没有提供开关
- **THEN** 在发起外部请求前拒绝，帮助和纯数据操作可独立运行

#### Scenario: 调用失败

- **WHEN** 已预留的动作未返回完整结果
- **THEN** 保留失败尝试，不自动重试整批，无法证明的成本维持未知

### Requirement: 隔离数据与候选

每个实验 SHALL 只用开发集证据诊断和生成，按样本身份与内容隔离选择集和最终集，单轮最多生成两个候选。

#### Scenario: 候选尚未冻结

- **WHEN** 请求提前运行最终测试
- **THEN** 拒绝读取最终集用于该阶段

#### Scenario: 应用候选

- **WHEN** 在独立配置作用域运行候选组
- **THEN** 仅替换 `product-comparison` 修订，保持其他 Skill、生产文件和旧配置不变

### Requirement: 以可验证证据决定晋升

比较 SHALL 核对基线和候选的实际加载记录、配对反馈及来源支持度，区分拒绝与证据不足。生产替换和回退均需显式操作。

#### Scenario: 缺少加载记录

- **WHEN** 候选组缺少对应 Skill 修订实际加载的证据
- **THEN** 不能判为通过或冻结该候选

#### Scenario: 候选通过门槛

- **WHEN** 冻结候选完成最终比较并满足条件
- **THEN** 报告结果和依据，执行显式晋升前生产文件保持原样
