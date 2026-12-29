# 研究成本控制与报告修订实施验收

日期：2026 年 12 月 29 日。变更：`control-research-costs-and-revise-reports`。代码基线为 `c354bb6`，独立 worktree 为 `D:/deep_research_public_preview_worktrees/control-research-costs-and-revise-reports`，分支为 `codex/control-research-costs-and-revise-reports`。主检出保持原样。本次只使用固定素材、模型和 HTTP 替身、临时数据库与独立浏览器上下文，没有调用真实付费模型或搜索，也没有读取或修改历史用户数据。

## 实际改动

首次受理冻结三档全局预算及可用价格修订。快速/标准/深度分别限制新查询 12/24/40、摘要外发 10/24/50、主管决策 3/4/6；来源目标 20/45/80 用于检查覆盖。阶段查询分配为 8/2/2、16/4/4、26/7/7，剩余额度只向后结转。原每任务 15 次新查询、每次最多 3 个结果、累计 15/22/25 个来源仍生效。旧无策略配置与发布流程保持原边界。

受理库增量保存研究预算、逻辑操作与真实请求尝试，原子预留并核对当前执行者或 Worker 租约。模型准入失败不计外发；请求已派发失败照计，发送意图已落盘但结果未知时保留占用，禁止自动重发。每个尝试保存自身 run/turn/受理身份，恢复不会把新请求计到原运行。SDK 内部重试关闭或改为应用受控重试，各次传输、兼容回退和格式纠正逐一记录。

流式用量以最终累计值更新同一请求，缓存输入和推理输出作为子集，不重复相加。实付、估算与未知分开，金额用十进制、币种分列，迟到实付覆盖估算。价格按供应商、修订、单位和实际派发时间匹配，受理后环境变化不重价。网页正文和成功摘要存入私有材料表，公开账目仅保留安全身份与计量。

证据按用户方向、必读页面、限制和冲突检查，来源充足可提前停止。达到目标后只补记录的真实缺口；已受理澄清回答可以形成待核对缺口，单纯恢复与“用已有材料”不能获得新增许可。网页先完整存档，优先连续原文与同版成功摘要；连续三次不完整停止该研究同模型修订的新摘要，在途请求仍结算。主管和写作派生材料有界，读取副本移除重复工具参数，原始笔记、工具 ID 和核验证据完整保留。

既有审核在兼容字段裁剪前形成完整 `issue_set`，区分明确目标、只读语境、不确定定位和整稿问题。跨稿只凭已验证映射或唯一归属确认问题，重复、拆并和重编号不能虚报解决。局部修订先组合依赖组再限制十二个位置；摘录补齐和引用修正有独立的同版证据与授权校验。无安全目标不转为全文重写。第二次写作按完整阻断、真实进展和逐组许可决定，最多两次写作，完整发布门槛保持不变。

完整稿继续提前交付。各版通过既有封存正文事件保存引用，回执校验后只读展开正文。默认阅读、最新尝试与可操作稿分别归属；退化或不可比时保留前稿，新稿仍可查看。`atlas_report_action` 固定原受理动作，嵌套恢复继承该动作，同稿重审不能因新意见获得语义写作权。

## C1–C8 证据

| 项目 | 实际覆盖与入口 |
| --- | --- |
| C1 配置 | `test_run_configuration.py` 验证三档、默认、省略、非法覆盖、关闭入口、流程边界、旧档案与首次受理价格冻结；`live-submissions.spec.ts` 验证旧服务不发字段、补答和刷新保持原档位。 |
| C2 并发与恢复 | `test_usage_accounting.py` 验证最后查询/摘要名额争用、重复结算、未派发释放、未知占用、旧执行者及租约失效；`test_research_worker_queue.py` 与材料缓存测试覆盖独立 Worker。 |
| C3 查询 | 真实 `tool_node` 和搜索替身核对有效复用、空命中和两次重试：两次新查询、四次外发搜索。三档阶段上限不能提前借用；同任务范围、不同参数和任务身份分别核对。 |
| C4 摘要 | 原文直用、同版持久缓存、队列/准入失败不计、原生/兼容重试、最后名额竞态、连续三次不完整、已在途成功与恢复均有用例。私有原文先于模型工作落盘，停止摘要后不重复搜索。 |
| C5 用量与价格 | 累计流末帧输入 1000、含缓存 400，输出 200、含推理 50，合计 1200 Token。虚构千单位费率 2/1/4 得估算 2.4；迟到实付 2.1 后只计实付。另覆盖零、缺失、异币种、未知发送、内部重试不可见、供应商/时窗匹配及无效可选元数据。 |
| C6 回放 | 注入脱敏历史计数，首次 196，修订 A/B 分别 21/43，核验后段分别 13/12。同源重复和迟到元数据不增加请求，不同运行、研究独立；前端拒绝较低水位与异研究快照。 |
| C7 覆盖 | 两对象/三方向、必读页、仅标识对象链接、晚到反例、无证据及来源目标后的补答通过真实任务和工具路径验证。证据不足保留缺口，无材料不伪造报告。 |
| C8 上下文 | 四份合计 124638 字符笔记含重复背景、末尾限定和冲突。三档捕获主管实际输入（含覆盖视图、工具参数）和写作材料；标准分别不超过 12000/24000 字符。原笔记、完整原文及工具对应不变。 |

核心入口是 [test_usage_accounting.py](../tests/test_usage_accounting.py)、[test_research_budget.py](../tests/test_research_budget.py) 和 [test_research_material_cache.py](../tests/test_research_material_cache.py)。接口与操作说明同步在 [工作台契约](../frontend/docs/backend-contract.md)、[架构约定](architecture-decisions.md) 和 [维护手册](maintenance.md)。

## 相同输入的成本对照

[离线脚本](../scripts/offline_cost_acceptance.py) 通过实际研究工具、网页处理和持久计量路径执行同一组固定结果与故障。未定义查询或模型输入直接失败，不把未知响应判为通过。保存结果为 [research-cost-comparison.json](../tests/fixtures/research-cost-comparison.json)。

| 搜索与网页处理子流程 | 原策略 | 标准策略 |
| --- | ---: | ---: |
| 新查询 / 搜索外发 | 18 / 18 | 9 / 9 |
| 摘要模型请求 | 54 | 3 |
| 摘要成功 / 失败尝试 | 18 / 36 | 0 / 3 |
| 摘要失败回退页 | 18 | 9 |
| 合并来源 | 42 | 21 |
| 必读来源保留 | 3/3 | 3/3 |
| 三个方向与晚到反例 | 保留 | 保留 |
| 主管 / 写作派生字符 | 124638 / 124638 | 486 / 432 |
| 已知 Token | 缺失 | 缺失 |
| 实付 / 估算 | 未提供 | 未提供 |
| 未知费用请求 | 72 | 12 |
| 发布 | 未评估 | 未评估 |

候选策略在三次受控摘要不完整后持久停止该修订摘要，使用已保存的原文，并在方向覆盖满足时停止后续查询，没有为达到 45 个来源凑数。重复负载下，摘要请求和该子流程总模型请求均减少。派生字符下降包含固定笔记中的背景去重，不能据此推算实际 Token。

本对照没有执行完整报告写作与审核，也没有采集完整图 Token 或真实费用，因此不能证明成本没有转移到压缩、写作或核验。首次历史 196 次的分项、修订 A/B 的 21/43 次是 [历史脱敏基线](../tests/fixtures/research-cost-baseline.json) 的注入读数，不能写成新策略实测结果。完整首轮 57–91 次仅是调优参考，本次未测得，不声明账单下降比例。

## R1–R7 回归与质量

[原始审核替身](../tests/revision_architecture_fixtures.py) 从同一批原始分批响应进入真实 `review_report`，再经过完整问题合并和局部计划。原策略直接使用未修改主检出的 `c354bb6` 源码。保存对照为 [report_revision_baseline.json](../tests/fixtures/report_revision_baseline.json)。后续写作、复核、断流恢复和版本保留由集成测试单独验证。

| 原始审核到局部计划 | R1 原策略 | R1 候选 | R2 原策略 | R2 候选 |
| --- | ---: | ---: | ---: | ---: |
| 模型请求 | 10 | 11 | 17 | 21 |
| 搜索 / 写作请求 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| 有据 / 待核实位置 | 27 / 7 | 28 / 6 | 39 / 47 | 66 / 20 |
| 完整问题记录 | 无 | 有 | 无 | 有 |
| 局部计划 | 无安全计划 | 11、14、16、24 | 1–10 | 1–7、15、18、59、68、80 |
| 发布 | 未通过 | 未通过 | 未通过 | 未通过 |

R1 多一次独立摘录核验，恢复原先因 0 号交叉意见而丢弃的同批证明；作者说明 26 仍由两个既有步骤确认，不能计为事实。交叉意见前缀变化、中文编号、只读对照和定位损坏分别核对，27/8 不明确时整组保留，其他独立位置可以修订。旧 12 与新 13 的 CLI 深度集成问题只在唯一映射时建立关联，歧义和重复不按位置消失计算解决。

R2 多四次独立摘录核验，恢复被旧流程跳过的批次。15/59、18/68/80 先建立关联组，再限制十二个位置；第十二条之后的 59 不会丢失。明确错误、正确只读对照和无法定位分别处理。完整阻断由 20+2=22 降至 18+3=21 的第二次写作样本，预计审核 504.59 秒、可用 874.14 秒，不能误报时间耗尽；独立旧目标、混合新旧、全无授权、重复问题、全文首写、格式重试占用两次写作和新增严重退化分别验算。

这 1/4 次增加来自恢复必要核验，没有新增专用模型阶段，属于质量成本，不能称为节省。它们统计原始审核到规划，不能和历史 21/43 次动作账目相混。

| 回归 | 验证结果与入口 |
| --- | --- |
| R3 摘录 | 同 URL、正文哈希与连续区间补齐并检查实际送入独立摘录审核的 iOS/Android 文本、行区间与锚点；其他限定仍核验。不同版本、无连续原文及越界预算不补猜。 |
| R4 引用与授权 | 精确 URL 不去参数冒认；只有已采用、充分支持的替代出处和明确修订许可才改必要引用。仅同稿重审、无安全目标或未知回执不启动语义写作。原生嵌套恢复继承初始动作，重放不重复创建 run。新增停止原因回归核对无安全目标、定位不明、引用变更、实质缺证、未知/不完整结构及核验额度/不可用，均不授予新写作权限。 |
| R5 防退化 | 完整问题减少仍须有可靠映射、无新增严重问题、核心覆盖与依据不退化；第二稿不能只和退化的一稿比较。审核中断或不可比保留原默认稿，真正通过稿按原门槛选择。 |
| R6 版本 | 默认、最新、动作稿分别核对；刷新、较早研究、320px 移动布局、定位、复制下载、另一页面推进受理与父稿 SHA 竞争均有浏览器用例。旧稿不能取得新稿动作，所有只读操作零执行。 |
| R7 历史与异常 | 历史 107/94/13/12、完整事件后失败、无归属、残稿、核验不可用保留原兼容边界。缺失统计不填零，完整稿与残稿区分，正式发布继续由所属审核和终态确认。 |

主要回归为 [test_report_revision_architecture.py](../tests/test_report_revision_architecture.py)、[test_report_version_storage.py](../tests/test_report_version_storage.py) 与既有报告/流程测试。旧全文写作 fixture 补充明确整稿结构必要性，另加显式修订无安全目标零写作反例；没有通过放宽门槛使旧测试通过。

## 工作台操作与离线演示

使用现有 `frontend/` 正式工作台：真实会话 → 后端配置 → 研究预算选择 → 发送/确认 → “研究预算与用量”切换本次运行与整项研究。报告完整后即可阅读，“阅读版本”选择默认稿或最新尝试，展开“本次修订进展”与“证据核验”，定位意见并复制/下载同稿。需要执行时先切换到可操作版本，由回执开放相应按钮。详细步骤见 [报告阅读与核验](../frontend/docs/report-delivery.md)。

不需要连接付费后端即可演示这些路径；以下测试使用 HTTP 替身和独立临时浏览器上下文：

```powershell
$env:ATLAS_TEST_PORT='5185'
npm.cmd --prefix frontend test -- tests/live-submissions.spec.ts --grep 'budget:|usage:|versions:'
```

生产工作台按 [frontend/README.md](../frontend/README.md) 启动；本次没有另做静态页面，也没有向真实历史会话注入演示数据。

## 检查结果与范围

最终后端涉及 34 份相关文件：首次组合包含 1203 个唯一用例，1202 passed、1 failed、4 条现有 Pydantic 序列化警告。唯一失败为旧 `test_atlas_native_checkpoints.py` 的受理库替身不具备计量连接，并非业务执行失败；该 fixture 明确保持无账目场景，修复后该文件 4 passed。配置/计量/受理的定向复核其余 193 项通过。最后停止原因补丁增加 8 个唯一用例：报告架构/预算/恢复三文件 110 passed，实际完整图相关路径 21 passed、77 deselected，共 131 项定向用例通过。当前集合为 1211 个用例，未重新执行全套 1211 项，不把定向复核与原组合重复相加。

新文件 Ruff `--select F`、已修改 Python 文件 `--select F --ignore F811` 与 Git 差异检查通过；旧测试的 `capture` fixture 与导入同名（F811）沿用现状。分支阶段的 639 项报告回归、253 项配置/计量/受理回归与 93 项材料/预算/Worker 等回归存在交叠，不相加宣称总用例数。

前端合并范围是七份相关文件的 170 个唯一用例，类型检查独立通过。首次组合复用了 5173 端口主 checkout 的旧 Vite 服务，导致 11 个新增用例失败、159 passed；保留该服务，在本 worktree 设置 `ATLAS_TEST_PORT=5185` 后一次连续运行 **170/170 passed（3.6 分钟）**。没有修改业务门槛或测试断言，专用测试服务退出，原 5173 服务继续运行。

后端检查命令（在 worktree 根目录，`NO_PROXY=*`、`LANGSMITH_TRACING=false`）：

```powershell
uv run --locked --extra dev pytest tests/test_usage_accounting.py tests/test_run_configuration.py tests/test_submission_journal.py tests/test_activity_events.py tests/test_model_transport.py tests/test_model_responses.py tests/test_structured_output_stream.py tests/test_tavily_transport.py tests/test_review_stream.py tests/test_report_review_budget.py tests/test_scoping_service.py tests/test_scoping_contract.py tests/test_atlas_native_checkpoints.py tests/test_event_journal.py tests/test_source_evidence.py tests/test_research_requirements.py tests/test_research_agent_skills.py tests/test_research_worker_queue.py tests/test_research_budget.py tests/test_research_material_cache.py tests/test_report_repair.py tests/test_review_batches.py tests/test_report_review_support.py tests/test_report_revision_gates.py tests/test_report_revision_budget.py tests/test_report_revision_architecture.py tests/test_report_version_storage.py tests/test_report_review.py tests/test_report_resume.py tests/test_full_workflow.py tests/test_report_presentation_protocol.py tests/test_research_agent_scope.py tests/test_report_claims.py tests/test_report_streaming.py --basetemp=.local/pytest-final-affected-01 -q --tb=line
uv run --locked --extra dev pytest tests/test_atlas_native_checkpoints.py --basetemp=.local/pytest-final-native-03 -q --tb=short
uv run --locked --extra dev pytest tests/test_report_revision_architecture.py tests/test_report_revision_budget.py tests/test_report_resume.py -q --tb=line --basetemp=.local/pytest-report-stop-reasons-final
npm.cmd --prefix frontend run typecheck
$env:ATLAS_TEST_PORT='5185'
npm.cmd --prefix frontend test -- tests/live-submissions.spec.ts tests/report-delivery.spec.ts tests/live-report.spec.ts tests/report-review-recovery.spec.ts tests/live-recovery.spec.ts tests/node-timing.spec.ts tests/activity-events.spec.ts
```

20 项任务完成后使用 `openspec archive control-research-costs-and-revise-reports --yes` 归档，七份主规范已合并（12 项新增要求、5 项修改要求，无删除）。归档后的 `openspec validate --all --strict` 为 **12 passed、0 failed**，含生命周期配置。Git 差异检查通过；归档文档、能力索引与本验收记录的本地链接检查全部存在。归档任务见 [tasks.md](../openspec/changes/archive/2026-12-29-control-research-costs-and-revise-reports/tasks.md)。只暂存本变更的实现、测试、文档、主规范与归档，完成一次本地提交，不推送。

未进行真实供应商调用、全量无关测试、真实报告语义质量评估或完整首轮成本实验。Windows 下采用独立 worktree `.local/pytest-*` 临时目录，测试环境关闭追踪并使用 `NO_PROXY=*`，不提交临时目录、环境文件或凭据。真实供应商用量覆盖、远端取消是否停止计费、真实延迟与多实例部署仍须独立验证。新版本元数据增加检查点体积；正文只保留事件引用，历史全稿日志不可丢失。
