# Design

## Context

见 proposal.md。当前 savedDispatch 必须同步确认保存结果，然后才允许创建 thread 或提交研究；事件回放位置也依赖此同步结果。保留该边界，使用同一 localStorage key 的原子替换。

## Goals / Non-Goals

**Goals:** 无损降低本地记录占用，支持原 JSON 和压缩格式，区分容量与写入限制，提供纯保存重试。

**Non-Goals:** 本轮不改变服务器契约，不引入跨设备同步或删除历史，不将异步数据库迁移与提交 outbox 重构混入修复。

## Decisions

- 通过同步 lz-string UTF-16 编码保存较大的完整 JSON，使用带版本标识的 JSON envelope。128 Ki 字符以内保持原 JSON；只有压缩后更小才采用 envelope。较小原 JSON 遇到 QuotaExceededError 也尝试压缩。写入使用原 key 的单次 setItem，不先删除旧记录、不保留第二份占用容量的副本。
- 读取先识别 envelope、解压，再执行原 workspaceSchema 校验。完整字符串、Unicode、报告、事件顺序和身份保持原值。不裁剪报告、不放弃回放游标。
- 保留同步提交确认。异步 IndexedDB 可提供更大容量，但需要重构提交、恢复和回放确认链，本轮采用较小且可验证的同步改动。
- 将失败原因限定为 quota 或 unavailable，页面显示对应中文说明；重新保存直接保存 savedRef 的最新状态，不调用 send 或 recovery。

## Risks / Trade-offs

- 同步压缩有 CPU 开销 → 仅压缩较大记录或容量失败；较小常规数据保持原保存方式。
- 压缩仍有容量上限 → 保留失败保护与明确提示，不保证无限历史。
- 旧前端不能读取新 envelope → 同一部署更新全部前端资源；回滚前使用更新版本读取并还原 JSON，容量不足时不能直接回滚存储格式。
- 压缩数据损坏 → 解压后继续原 schema 校验，不将损坏内容解释为合法提交。

## Migration Plan

安装锁定的压缩依赖并更新前端。现有 JSON 在首次成功保存时按大小自动转换，无后台执行。较小记录继续可被旧版本读取；后端检查点和归档配置不变。验证大记录迁移、Unicode、真实浏览器容量限制、刷新身份、保存失败零请求和纯保存重试。
