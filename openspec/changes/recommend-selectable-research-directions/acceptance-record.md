# 比较方向实施与验收记录

基线 `db4b507`。实施现场日期为 2026-12-31，时区 Asia/Shanghai（UTC+08:00）。本记录只提交公开合成结果与脱敏统计，不读取两个历史私人研究库，不重开旧专项。

## 修复前反例（任务 1.1）

命令：`uv run --locked --extra dev pytest tests/test_comparison_directions_baseline.py -q -s`。修改业务实现前运行，2 项通过，真实外发 0。两种总题表达分别为「Claude Code 和 Orca 有什么区别？」和「Claude Code vs Orca」，均仅产生 1 个选项。

| 同输入检查 | 修复前两组结果 | 调用边界 |
| --- | --- | --- |
| 两个定位 URL、仅域名 URL、仅路径 URL、无 URL | `[拒绝, 拒绝, 拒绝, 准入]` | 4 次本地计划校验，模型读取 0 |
| 单侧任务正常提及另一方关系 | 拒绝 | 本地校验，正式研究员外发 0 |
| 模型写「仅使用以下已确认来源」 | 被解释为两个定位页的精确白名单 | 本地约束解析，查询 0 |
| 只有必要补查自由文字，无可信判断 | 不准入 | 本地核对；后续用同轮可信判断对照 |
| 相同有效材料、任务结清、覆盖仅待判断 | `no_effective_next_step → partial`；`tool_decision_unavailable → succeeded` | 各 2 次实际 `complete_report` 函数调用，写作模型外发 0 |

合成反例只证明程序路径，不称作历史两条运行的统一构建复验。预研模型读取次数另由服务替身测试与新增 L9–L12/C21 测试计数。

## 实施后离线验证

任务 1–5.2 的定向行为检查通过。实际使用本机 PowerShell、Python 3.13.3、OpenSpec 2.4.1；旧变更仍为 23/24，不修改其 8.1。下列模型与检索均为本地替身，真实外发 0。

| 任务与场景 | 修复后证据 | 结果 |
| --- | --- | --- |
| 1.2–1.3；L9–L14/C21 | 预研与契约测试覆盖核心/扩展、原话与对象、窄题、换领域、重复/不可靠提案、按 ID 确认、同数替换、自填与旧映射；模型读取不按方向增加 | 通过 |
| 1.4；工作台 | 桌面与 360px 的 6 项选择、来源类型、完整问题、读屏名称、取消成本并选权限、刷新及旧展示回退；确认前主管 0 | 通过 |
| 2.1–2.3；T41–T44/E25–E27 | 双定位 URL、只域名、只路径和无 URL 的单侧计划均准入；实际 Worker 输入与原计划一致，合法关系允许，独立背景目标和未选成本拒绝；真实白名单/必读/重定向保持 | 通过 |
| 3.1；T45–T48/E28 | 同轮集成材料绑定必要原生缺口；纯文字、伪造 ID/材料、错对象、待判断、无余额和关闭缺口不授许可；同缺口换措辞至多派发一次，最后有效预留可用于本请求 | 通过 |
| 3.2；C22 | 初始与纠正诊断按位置/路径去重，未知键 `unknown_N`；成功、仍错、未配对和传输失败可区分，重放不新增请求 | 通过 |
| 3.3；C23 | 实际流式 MockTransport：两逻辑摘要、4 次发送、2 次重试、3 次不完整、1 次成功，2000 Token；摘要已用 4/24，失败页原文回退，成功摘要单独缓存，费用 4 次未知 | 通过 |
| 4.1–4.2；L15–L18/E29 | 5 个停止原因矩阵经过主管、实际初稿、一次显式修订、同稿重审和回读；仅待判断均 succeeded/complete，真实限制 partial，损坏/无材料/待答/未知不提升 | 通过 |
| 4.3；前端 | 待判断与 6 条建议保持业务成功，真实限制保留具体原因；360px 刷新/导出无新 POST，同稿意见和手动选稿稳定 | 通过 |
| 5.1；C24/C26 | 固定资格、互斥开关、零提交误配、OS 并发/重启锁、最终异步 HTTP 端点、未计量及隐藏重复发送、缺失/重复审计、原资格回读、一次逻辑审阅归类 | 通过 |
| 5.2；原生串联 | 原题 6 项替身推荐，取消成本并选安全后选中 5 项；3 项互补任务+1 次必要补查，4 查询、4 正文，3 轮主管，初稿先交付+一次审阅，再一次离线修订+一次复查，重启零新增调用 | 通过 |

最终相关后端命令为 `uv run --locked --extra dev pytest` 加以下文件及 `-q --tb=short`：`test_comparison_directions_baseline.py test_scoping_service.py test_scoping_contract.py test_research_scope_closure.py test_research_worker_queue.py test_agent_tool_calls.py test_tool_decision_recovery.py test_research_requirements.py test_research_agent_skills.py test_source_evidence.py test_research_coverage.py test_research_budget.py test_full_workflow.py test_stabilize_report_actions.py test_tool_calls_live_guard.py test_usage_accounting.py`（均位于 `tests/`）。676 passed，1 项既有 Pydantic serializer warning；日志 `.local/comparison-related-tests.log`。之后只读输入追踪守卫为 38 passed。

原生命令：`ATLAS_SUBMISSION_API=1`、前端 5192、隔离后端 2047，`npm.cmd --prefix frontend test -- tests/submission-api.spec.ts --workers=1 --retries=0 --grep='comparison directions native:|question plans native:|tool calls native:' --output=test-results/comparison-native-regression --reporter=list`：5 passed。没有使用或停止用户的其他服务。结果位于 `frontend/test-results/comparison-native-regression`。

原生比较调用计数为预研模型 2、预研搜索 1、简报 1、主管 3、研究员 8、正式搜索 4、压缩 4、初稿/离线修订写作共 2、轻量审阅共 2，受理 run 共 3。实例重启前后来源、完整问题 ID、父子稿、意见与计数相同。界面留证 `comparison-proposal-original.png`、`comparison-proposal-selected.png`。完整追踪例：自动「原生能力与使用方式」→确认问题 ID→Claude 单侧集成材料→同轮 necessary/native_capability 缺口→Claude 原生文档实际查询→同版原文→初稿/修订/同稿复查。取消「使用成本与授权」不在任何执行计划、查询或稿件的必答范围中。

前端相关 197 项首次执行为 194 passed、2 个真实项 skipped、1 个旧选稿断言失败。该旧断言要求显式手动选稿被恢复动作清空，与 L18 的手动阅读选择保持要求冲突；改为核对精确 action 稿、`selectedReportSource=user`、刷新与重开保持，并单独复核 1 passed。新增终态/导出 7 passed；最终新旧真实守卫 9 passed、2 skipped。跳过不称真实通过。`npm.cmd --prefix frontend run typecheck`、`uv run --locked --extra dev python -m scripts.export_workflow_contract --check`、本变更严格校验、全规范严格校验（14 项）和 `git diff --check` 均通过。没有改变流程 v1 目录：编译器先传入原绑定以隔离标准字段，流程执行 28 passed，剩余 1 项原注册替身失败见下节。

### 全量与未通过范围

首次全量 `uv run --locked --extra dev pytest`：2494 passed、38 failed、23 skipped、2 errors；不能称全量通过。两处本次回归（最后预留查询误拒、明确基准被模型额外标记忽略）已修复，预算与覆盖 138 passed。独立 Worker 20 passed。Skill 单进程复核为 71 passed、2 failed、2 errors；CLI 导入隔离失败已消失，剩余临时 `.env` 用例被原离线存储守卫拒绝。`pytest --ignore=tests/test_skill_evolution.py` 的分组全量另遇 Windows 原生访问异常（exit -1073741819），记录 `.local/comparison-offline-grouped.log`，未记通过。

在 `db4b507` 的独立临时 worktree，用相同 Python 及显式基线 `PYTHONPATH` 只读复核：旧严格报告的存储 getter 缺失、报告 grading 替身流耗尽、两条 scope-edit 旧断言，以及发布流程旧准备字段/注册替身均可复现。历史合成材料的旧选择器负例在单独基线进程通过，首次全量存在导入/环境顺序影响。本次保留这些未通过全量范围，不放宽权限、审核或原文标准，不伪造全量成功；它们与新增比较专项分列。原始库、资格及私人历史未读取。

## 唯一一次真实研究

已执行唯一一次研究，交付完整报告、完成一次同稿轻量审阅并刷新回读。联合验收未通过；任务 5.3 保持未勾选。没有重新提案、自填帮助通过、重新确认、恢复、真实修订、补证、重审或重复付费研究。

固定现场 `.local/comparison-directions-deepseek-live`，独立资格 `.local/comparison-directions-deepseek-live-authorization.json`。原题逐字为 `对比 Claude Code 和 Orca的区别`。实跑构建为 `0bd1269f4d1bbdba92a02d693cb010b66f7a26c422eb90e4e07303e7480d0795`；结束后核对摘要不变并保留 `loaded-build.zip`、`loaded-build-files.json` 和原导出 `reconciliation-at-live-completion.json`，后续源码修复不覆盖此构建。

研究 `bdae7e79`，提案 turn `5dfd279b` / run `e7f516e0`，确认 turn `03455b09` / run `aa54ca3e`。提案受理于 2026-12-31 04:46:07.763（UTC+08:00），确认受理于 04:47:50.148。标准图 `research_agent_full`、策略 2、配置 v1、标准档、Skill 自动、官方 Tavily；六角色均为 `deepseek-v4.1-flash-1017/openai-responses/medium`，唯一修订为 `32a3f268acf703026411e3d25c494d448ae3d20a1df18eb8aeba2d5f8f16157f`。全部实际模型外发核对角色、修订、协议和强度一致。SCOPING 角色 3 次含预研 2 次及简报 1 次；其他角色均实际用到，没有补发角色请求。

发起前直连与浏览器代理的配置、前端构建及目录资格均通过。一次本地 PowerShell 预检 GET 因系统代理失败，尚未提交且零业务外发；改用 `-NoProxy` 后在同一现场继续。浏览器只运行单进程、单用例、零框架重试。业务 POST 共 2 次：一个提案、一次确认。

### 原始推荐与最终选择

下表来自未经编辑的模型问题、服务映射和 `proposal-original.png`；选择后另存 `proposal-selected.png`。

| 问题 ID 后缀 | 原始标题与实质内容 | 模型来源 / 默认 | 最终选择 |
| --- | --- | --- | --- |
| `6ee9c96e5142322d459f` | 核心区别：Claude Code 与 Orca 的核心区别是什么？ | explicit / 选中 | 取消 |
| `24c442fc08a124ca1c9e` | 产品定位：编程代理与多代理开发环境各解决什么核心问题 | recommended / 选中 | 保留 |
| `3b0d41112ae66991dcf5` | Claude Code 集成：账户、会话、用量跟踪与账户切换，相比直接使用有何变化 | optional / 未选 | 选中 |
| `3a06b511996718983e38` | 并行与支持：并行多代理、diff、远程/移动端、开源与收费模式合在一问 | optional / 未选 | 未选 |

**自动推荐未通过。** 第一项复述总题并与定位重叠，第四项把可分别取舍的问题捆在一起，没有独立适用场景问题。四行不等于四个互补且有用的方向。对象可确认是 Anthropic Claude Code 与 Stably AI Orca ADE，仍有可靠的非空合法范围，故按方案保存失败评价后继续同一次下游诊断。

没有合适的默认成本或部署项可取消，相关优先动作未覆盖；实际取消总题、选择集成扩展，选中数量仍为 2，但 ID 集合发生精确替换。自填 0、重新提案 0。`proposal-review.json` 保留逐项语义理由和 `recommendation_passed=false`，未把编辑后的结果算作自动推荐。

### 派发、查询与正式取证

三份实际计划均为 v2，冻结的目标与首个 Worker 用户输入逐字一致，问题 ID 都属于最终确认。三项实际派发均 completed，没有将拒绝计划记为已执行失败。

| 实际任务短标识 | 主对象 / 背景 | 已选问题 | 正式查询 |
| --- | --- | --- | --- |
| `ed5bb5e5` | Claude Code / Orca | 产品定位 | 5 |
| `787667bf` | Orca / Claude Code | 产品定位 | 4 |
| `50e8a565` | 双方 / 无额外背景 | Claude Code 集成 | 5 |

Claude Code 单侧计划正常保留两份 Orca 定位链接及关系提及，并实际取得 Anthropic 正文；Orca 单侧计划正常执行。没有把定位页冻结成排他白名单，也没有把双方并入每个单侧任务。一次 Worker 查询被范围校验拒绝，原查询参数未留在可复核的持久诊断中，不能判断该拒绝是否正确；该分支未记作线上通过，真实越界负例仍以 T43/E27 离线结果证明。

实际正式查询 14 次，预研搜索另为 2 次。取得 39 份正式来源正文，报告正文引用其中 13 份；所有引用 URL 可在同研究正式材料中找到非空原文。双侧关键定位依据分别来自 Anthropic 与 Orca 官方正文，没有用集成方简介冒充 Claude Code 的一手定义。

完整追踪例一：原始“产品定位”（recommended）→确认 `question-24c442fc08a124ca1c9e`→Claude 单侧 `ed5bb5e5`→查询 `Claude Code agentic coding tool site:anthropic.com overview`→[Anthropic Overview](https://docs.anthropic.com/en/docs/claude-code/overview)，正文散列 `69c797c30fe56a7b1d409641efda3cbf0af075d2b5bde2cac597e96a940d5521`、已存窗口 24000 字符→报告“Claude Code：在真实代码库中完成端到端任务”引用 [1]。另一侧 `787667bf` 实际查询 Orca 定位，取得 [Orca 官方正文](https://orca.dev/docs/index)，散列 `b5bc84599165a04f4e820d6f4fb2e75d68e35a9e4ee3749e0569a8c218934d64`、2817 字符→报告 [3] 的桌面环境与 worktree 编排说明。

完整追踪例二：原始“Claude Code 集成”（optional / 未选）→用户选中 `question-3b0d41112ae66991dcf5`→双方任务 `50e8a565`→查询 `Orca Claude Code agent docs account session usage tracking parallel sessions site:orca.dev`→Orca Claude Code、用量及账户切换正文→报告会话、账户切换和用量段落 [5]–[9]。直接使用 Claude Code 的账户说明来自 [11][12] 第三方材料，保持其来源性质。报告保留运行中会话迁移、MCP 登录规则和自动切换适用范围的具体不确定性。

反向核对：取消总题与未选“并行与支持”的 ID 保存在 `unselected_questions`，没有出现在任何已执行计划的必答问题中，也没有成为必要缺口。产品定位及集成说明正常提及 worktree、许可和平台背景；未选标题没有变成禁词。没有独立性能、价格比较或为补齐未选项追加查询。

本场双方材料均实际取得，必要补查分支未在线触发；T45–T48/E28 的有效同轮补查、伪造/关闭/重复缺口与余额不足保留离线证据，不制造线上故障。

### 业务结算、报告和同稿审阅

主管共 3 个逻辑轮、5 次物理请求。首轮完整 JSON 回退后实际派发 3 项合法任务；第二轮仅 think；第三轮原调用含匿名多余字段，唯一纠正未配对到可用动作，按 `tool_decision_unavailable` 停止。写作前主管 completed，三个 Worker 结清，研究错误 0、活动缺口 0、必读页缺失 0、未知回执 0。四个问题/对象对仍为 pending，覆盖观察 0、`coverage.complete=false`，没有伪造已核实。

最终受理 completed，原生 run success，业务 `succeeded/complete`。该结果来自同一组可信研究事实，而非把停止原因或审阅意见改成成功。报告中的版本、MCP 与账户行为限制继续可见，审阅一般意见没有触发研究降级。

完整稿一份，5035 字符 / 9075 UTF-8 字节，散列 `49149d1f797b6585e78065e8fbdd518c8f187cca63a97cbf525ef36b1a3cc657`，写作身份 `ad9ad098`；原正文另存 `report.md`。原 `reports.sqlite3` 有 20 条事件，finished 于 04:54:13.947，唯一审阅物理外发审计于 04:54:14.138，审阅身份 `047fa4bd`。外发审计已包含持久化完整稿散列，结束及存档均早于审阅。浏览器于 04:54:20.022 首次回读到完整稿，当时审阅仍 running，可提前阅读。

首版只读导出误读 `report_sha256`，而原事件字段为 `sha256`，使时间结论为未知。修复导出后用同一批原始事件证明顺序；原导出与新导出的 20 条事件时间、序号、写作身份、offset 完全一致，没有回填事件或修改数据库。

同稿轻量审阅完成一次，物理请求 1、逻辑操作 1，给出 3 项一般意见和 2 项建议：Claude 自身的子代理/SDK 编排边界、MCP 引用归因、切换术语、运行会话与版本解释、Claude 专属 UI 范围。意见与原稿一起保留；没有自动修订。`report-review.json` 的本地逐问验收确认两个已选问题得到回答或具体限制、双方原文可追溯，但不冒充严格事实核验，也不覆盖自动推荐失败。

这一次审阅的原问题、原建议、位置和来源编号另导出为现场 `light-review.md`，与 `report.md` 一同交付；导出不调用模型，也不改写原稿。

刷新前后均为 2 次 POST、2 个原生 run、50 条外发审计、同一稿件散列、同一问题集及同稿意见。原回执授权 `revise_report`，刷新后的原 DOM 快照包含可用“修订报告”按钮；只核对资格，未点击。真实修订、补证、重审、恢复均 0。

### 真实未通过与未验证项

| 项目 | 结果 | 原现场观测 |
| --- | --- | --- |
| 自动推荐 | 未通过 | 总题与定位重叠，扩展捆绑多问，缺独立场景方向 |
| 精确确认、实际派发及双侧定位材料 | 通过 | 两项选择精确传递，三项原计划与 Worker 输入相符 |
| 必要补查 | 本场未触发 | 以独立离线反例验证，不记线上通过 |
| 单次查询范围拒绝 | 未验证 | 缺原参数，不能反推拒绝正确性 |
| 业务结算、完整稿、一次同稿审阅 | 通过 | succeeded/complete，pending 保留，1 写 1 审 |
| 流程图范围说明 | 未通过 | 可见标签为待判断，原节点读屏名称仍写“研究范围受限” |
| 首轮回退诊断 | 未通过 | 原匿名错误仍在 original_batch，最终诊断却写 no_valid_result，实际有 3 项合法任务 |
| 刷新、按钮资格与真实修订零次 | 通过 | 原身份与计数保持，未触发动作 |
| 用量和费用完整性 | 通过 | 原尝试与审计 50/50，无重复；50 次金额均明确未知 |
| 联合验收 / 5.3 | 未通过 | 不能用下游通过或离线修复抵销原始推荐失败 |

Playwright 在第 219 行的 `recommendation_passed === true` 断言失败，另有 30 秒清理超时；原研究、报告、审阅和刷新已完成，不能因此重复运行。浏览器记录为 `failed_or_unverified`。专项服务结束后保留原现场与已消耗资格。

### 实际调用与成本

| 阶段 | 已发模型 | 已发搜索 | 模型 Token | 金额未知的外发 |
| --- | ---: | ---: | ---: | ---: |
| 预研 | 2 | 2 | 15665 | 4 |
| 简报 | 1 | 0 | 4469 | 1 |
| 主管 | 5 | 0 | 63179 | 5 |
| 研究员 | 18 | 0 | 192989 | 18 |
| 正式检索 | 0 | 14 | 不适用 | 14 |
| 网页摘要 | 3 | 0 | 35676 | 3 |
| 压缩 | 3 | 0 | 128861 | 3 |
| 初稿写作 | 1 | 0 | 54130 | 1 |
| 同稿轻量审阅 | 1 | 0 | 53525 | 1 |
| **合计** | **34** | **16** | **548494** | **50** |

输入 362359、输出 186135；缓存读取 69840 是输入子集，不重复加总。34 次模型 Token 均完整，16 次搜索不返回模型 Token。供应商推理分量字段为 0，不据此断言没有推理。正式确认 run 为 32 次模型、14 次搜索、532829 Token；研究累计另含预研。报告审阅按 operation 单列，没有混进写作再重复统计。

2 次主管纠正已包含在 5 次主管物理请求内；总 retries 3 次包含这 2 次及一次摘要重试。两个逻辑摘要页面合计 3 次已发：1 次完成（19122 Token）、2 次 incomplete 失败（9841、6713 Token），后一失败为原页重试；合规原文保留，未把失败当作成功摘要。实际摘要占 3/24、查询占 14/24、主管占 3/4，原档位未增加。隐藏重试 0、未知回执 0、缺失审计 0、重复审计 0、身份不符 0。

**实际实付金额未知。** 50 次外发均未返回金额，也没有匹配费率；实付和可估算项均为空，未知不是免费或零元。金额缺失按方案明确记录，可通过完整性检查，不能宣称节费。研究员与压缩分别消耗 192989、128861 Token，是本场主要用量；不同供应商配置的一次历史对照不能证明质量或成本的因果变化。

## 实跑后的离线修复与验证

只修改源码和离线替身，不改原报告、真实业务状态、原工具决定或已结算费用。开放总题改为背景锚点，同一预研提示要求具体可取舍问题；服务对可确定的总题复述提示不足，保留模型原始文本及 ID，不硬填方向或按关键词宣称语义通过。中文、英文及带命名对象的窄题对照均保持原调用数。

另以本次公开原始提案作离线校验，提示仍含未细分总题，原模型问题与映射保持不变，模型和搜索请求均 0；记录 `post-live-original-proposal-check.json`。这不是重新提案，也不能证明新提示下供应商已经生成四个合格方向。

首轮整项 JSON 回退保存原匿名诊断，整项决定可记 structured_fallback/accepted，不能配对的原位置仍为 unpaired。T28 用实际 MockTransport 分别验证无工具与两个坏调用回退，均为 2 次物理请求、一次纠正；后者得到三项原身份任务，重放不新增请求。第一次新增测试错误地比较按 ID 排序的任务列表顺序，改为核对完整调用顺序及逐 ID 的任务映射，2 项通过，没有放宽数量、范围或次数。

只读导出正确读取原 finished.sha256 并复用受理账目的金额规则。报告事件在原生流上下文或写入器不可用时保留当前相符的用量身份，拒绝借用其他研究；这类上下文故障本场未在线触发。原现场时间与费用对账来自原存档，后续修复构建未再实跑。

流程图节点读屏名称使用同一 scopeLabel。桌面、360px、刷新和真实限制对照确保待判断与受限分别呈现，不直接改变业务终态。

最终相关后端命令为前述 16 个文件加 `tests/test_report_streaming.py tests/test_legacy_report_stream_reconciliation.py -q --tb=short`：**736 passed**，1 项既有 Pydantic warning，日志 `.local/comparison-related-tests-final.log`。前端 `npm.cmd --prefix frontend test -- tests/report-delivery.spec.ts tests/stabilize-report-delivery.spec.ts --workers=1 --retries=0 --output=test-results/comparison-post-live-frontend --reporter=list`：**75 passed**，独立 5194 端口，真实外发 0。类型检查和流程契约 `--check` 均通过。全量及 Skill/Windows 未通过范围仍按前节保留，不能称全量通过。

本变更严格校验通过，`openspec validate --all --strict` 为 14 passed / 0 failed，`git diff --check` 通过。规范结构通过不等于真实联合验收通过。独立交付的 `report.md` 按原 UTF-8 字节写出并核对同一散列，避免 Windows 行尾转换改变下载文件散列；后台原稿没有修改。

## 遗留与归档

自动推荐的真实质量仍未通过；首轮诊断和流程图读屏标签虽已离线修复，不写成新构建线上已通过。金额缺失仍无法核实实付。一次查询拒绝缺原参数；模型任务仍把部分预研链接称为“用户提供”，实际可信来源策略没有受此文字收窄，但措辞归属仍需注意。原稿的 3 项一般意见和 2 项建议保持未修订。

任务 **15/16**，5.3 保持未勾选；本变更保持在途，未归档、未本地 commit、未推送。仅全部必验项通过后才能按仓库规则归档并提交。本次不修改旧 `validate-and-retry-agent-tool-calls` 的 8.1、23/24 状态或历史现场，不再次请求或消费已用完的一次实跑授权。
