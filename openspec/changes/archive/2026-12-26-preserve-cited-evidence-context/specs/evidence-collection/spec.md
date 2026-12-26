# Spec Delta

## ADDED Requirements

### Requirement: 缓冲短时摘要排队

摘要调度 SHALL 在同批等待时限内为首次提交提供共享的短暂排队机会，维持进程并发限制。

#### Scenario: 摘要队列短暂满载

- **WHEN** 初次提交时没有空位且排队时间内出现空位
- **THEN** 提交该摘要，保持来源顺序与原文存档

#### Scenario: 排队预算耗尽

- **WHEN** 队列持续满载
- **THEN** 无空位的页面保留有界原文，不能按页叠加等待时限或重新检索
