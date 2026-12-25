# Deep Research Agent 协作指南

## 从任务定位规范

先读 [OpenSpec 能力索引](openspec/README.md)，再打开相关的 `openspec/specs/<capability>/spec.md` 和对应测试。用 `openspec list` 检查是否有重叠的在途变更。未安装 CLI 时可用索引中的 npx 命令。

- 后端位于 `src/deep_research/`，[langgraph.json](langgraph.json) 注册图与 HTTP 入口。正式工作台位于 `frontend/`。
- [架构约定](docs/architecture-decisions.md)解释设计取舍，[维护手册](docs/maintenance.md)记录环境、运行与排障步骤。接口字段查[工作台契约](frontend/docs/backend-contract.md)和[流程 v1 契约](docs/graph-canvas-editor-contract.md)。
- `.local/`、带日期的交接、实验和验收记录保留历史证据。不要将其中的待办、实验参数或临时结论当作当前开发指令。

## 用 OpenSpec 管理变更

1. 新增或改变可观察行为时，先查找已有变更。需要新建时运行 `openspec new change <动词开头的短横线名称>`，用 `openspec status --change <id>` 查看依赖，按 `openspec instructions <artifact> --change <id>` 准备 proposal、specs、design 和 tasks。纯文案、无行为变化的重构或恢复既有规范的修复可以直接处理。
2. 在 `openspec/changes/<id>/specs/<capability>/spec.md` 写增量。沿用已有能力名，使用 `ADDED`、`MODIFIED`、`REMOVED` 或 `RENAMED Requirements` 对应章节。修改既有要求时复制完整要求和保留的场景。正文用简体中文，保留英文结构标题、`SHALL` 或 `MUST`、`#### Scenario:`、`WHEN` 和 `THEN`。
3. 运行 `openspec validate <id> --type change --strict`，按任务实施并验证，完成一项勾选一项。接口或使用方式变化时同步更新契约和操作说明。
4. 实现和验证完成后，用 `openspec archive <id>` 归档并检查合并后的主规范。新增或更名能力时更新索引。运行 `openspec validate --all --strict` 和 `git diff --check`，说明通过、跳过和未验证的范围。

## 按改动选择检查

| 涉及范围 | 在仓库根目录执行 |
| --- | --- |
| 后端与研究图 | `uv run --locked --extra dev pytest`，可追加索引中的测试路径 |
| 流程契约 | `uv run --locked --extra dev python -m scripts.export_workflow_contract --check`，再跑前后端契约测试。契约源变更后先去掉 `--check` 重新生成 |
| 工作台 | `npm --prefix frontend run typecheck` 和 `npm --prefix frontend test -- tests/<文件名>.spec.ts` |
| 评估与 Skill 优化 | 先跑离线测试。CLI 导入隔离检查可单独运行 `uv run --locked --extra dev pytest tests/test_skill_evolution.py` |

如果全量测试中 Skill CLI 用例因 `research_agent_skills` 已导入而失败，分两个进程复核。先单独运行上表的 Skill 优化测试，再运行 `uv run --locked --extra dev pytest --ignore=tests/test_skill_evolution.py`。同时报告全量和分组结果。

## 后端与评估约束

- 图模块导入时会构造模型。自建入口先加载环境配置，再导入图。凭据保留在后端本地 `.env`，不要写入前端、规范或日志。
- 使用 `ChatOpenAI` 连接 OpenAI 兼容网关的 LangSmith 评估器复用 `src/deep_research/structured_output_fallback.py`，不要在评估器中直接调用 `with_structured_output()`。对 Qwen 等可能返回 `choices=null` 的端点保留共享的 `/no_think` JSON 回退和载荷诊断，不先另走 LangChain `.invoke()`。
- 写入与回读保持 `score` 为数值、`comment` 为解释，Scoping 逐项明细放在 `value.individual_evaluations`。按实验核对失败 run、缺失反馈和明细，区分零分与缺失，不能只看退出码。参见[评估操作手册](docs/evaluation.md)。

## Windows 编辑

优先用 `apply_patch`。遇到 `windows sandbox: setup refresh failed with status exit code: 1` 时先确认目标文件可写，避免盲目重复。确认可写但补丁仍失败时，只对该文件用 PowerShell 做最小修改并核对 diff。尤其留意 `tests/` 下的文件。
