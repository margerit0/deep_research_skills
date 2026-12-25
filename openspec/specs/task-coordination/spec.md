# 研究委派与独立 Worker Specification

## Purpose

规定持久化研究任务的身份、回执和补答方式，以及独立 Worker 的领取与改派边界，避免恢复时重复执行已经交付的工作。

## Requirements

### Requirement: 先记录委派再派发

托管协调器 SHALL 在派发前记录轮次、输入和逻辑任务身份，允许每个任务独立提交结果或待答问题。

#### Scenario: 兄弟任务一成一待答

- **WHEN** 任务 A 已提交笔记和来源，任务 B 有登记的待答问题
- **THEN** 父流程等待补充，受理回执可读回 A 的成果及 B 的问题

#### Scenario: 只补答一个任务

- **WHEN** 下一次提交携带 B 的 `task_id` 和回答
- **THEN** 继续同一研究的 B，沿用 A 的已确认结果，不重跑 A

### Requirement: 限制改派

调度器 SHALL 仅允许因缺少证据而确认失败、未被改派且不在补答流程中的任务接受一次改派。

#### Scenario: 执行结果未知

- **WHEN** 某任务已经发出但没有可确认的回执
- **THEN** 保留 `receipt_unknown`，不能按已确认失败改派

#### Scenario: 重新取证

- **WHEN** 符合条件的任务获得新取证方案
- **THEN** 保存改派原因与方案，保持任务身份，之后不再改派该任务

### Requirement: 跨进程领取与恢复

启用 `ATLAS_RESEARCH_WORKERS=external` 时，Worker SHALL 通过同一受理库在共享并发配额内领取任务并续租。

#### Scenario: 多个进程争用最后一个名额

- **WHEN** 两个独立 Worker 同时领取任务且只余一个可用名额
- **THEN** 仅一个领取成功，其余任务继续排队

#### Scenario: 执行进程退出

- **WHEN** 已领取任务的租约到期
- **THEN** 保留已提交的回执，已发出但没有回执的任务标为未知，不自动再次执行
