# 分层评估与结果回读 Specification

## Purpose

界定三套 LangSmith 评估各自能说明的质量维度，并约束评分、解释和逐项明细的写入与回读，以便识别失败用例及缺失反馈。

## Requirements

### Requirement: 按目标解释分数

评估流程 SHALL 分开报告 Scoping 的简报质量、研究员的压缩结果质量和 Supervisor 的单步委派质量。

#### Scenario: 研究员结果有完整引用

- **WHEN** 对 `compressed_research` 计算覆盖率和引用依据分数
- **THEN** 分数只归属于本次研究员结果，不据此判定 `final_report` 合格

#### Scenario: 评估协调决策

- **WHEN** 运行 Supervisor 单步评估
- **THEN** 评估下一步和委派质量，无需实际执行被委派的研究员

### Requirement: 保持反馈字段可回读

评估写入和回读 SHALL 使用 `score` 保存数值，`comment` 保存解释，Scoping 逐项判定放在 `value.individual_evaluations`。

#### Scenario: 回读成功标准评分

- **WHEN** 按实验身份读取含逐项判定的 Scoping feedback
- **THEN** 能够同时取得数值、判定理由和各项结果，无需从 metadata 或解释文本推断明细

### Requirement: 区分缺失与零分

评估验收 SHALL 对照预期用例数核查失败 run、缺失 feedback 与所需明细，保留缺失状态。

#### Scenario: 批次正常退出但反馈不全

- **WHEN** 部分 run 出错或某项 judge 没有写回反馈
- **THEN** 分别报告失败和缺失，不把缺失当作零分或宣称整批完整

#### Scenario: 有效得分为零

- **WHEN** 成功回读到 `score` 为 0 的反馈
- **THEN** 按有效评分统计，保留对应解释
