# 保留证据与控制报告修订验收

变更：`preserve-evidence-and-control-report-revisions`。验收日期：2026-12-30（Asia/Shanghai）。原运行的分析基线为 `04fca9f`；下表只记录脱敏固定输入、离线模型和搜索替身、临时 SQLite 与独立浏览器存储的观测。没有执行真实供应商请求，没有修改历史研究或扩大额度。

## 固定输入与关键观测

[公共夹具](../tests/evidence_control_fixtures.py)保留七任务、四轮和单稿 42 个位置。七份笔记共 78096 字符，71 个任务内编号与网址组合对应 66 个匹配来源，15 个编号跨任务多义，七个 `[1]` 各有自己的出处。主管来源轨迹为 47、47、59、67；第二轮仅思考。完整正文为 4461 字符、7281 个 UTF-8 字节。34 项独立证明不抵消 7、14、21 的阻断，实际核验摘要为 31 项已核实、11 项待核实。初写一次，自动语义修订零次。

来源按研究、任务、局部标号、URL、正文摘要和逐字区间核对。任务 2 已取得的 2065 字符完整页保持“已存档”，即使另一任务未命中或写作未展示，也不改成全局未取得。材料、展示、采用与核验各自记录。网址路径、查询串、锚点、代码和限定均按完整单元保留或整项省略，新增破损网址、错版和悬空引用为零。最终派发时连同分隔符计算三档主管 8000/12000/20000、写作 12000/24000/40000 字符上限。

覆盖确认要求所有必要对象和维度有同研究、同版本的实际摘录与明确判断，且必读页满足、冲突已被明确消解。空轮不清零材料，后到正文不倒填旧判断。新主管决定在现有持久化 JSON 中保存首次观察快照；恢复合并任务回执中的冻结记录，同一观察的否定资格优先。旧决定没有原快照时不把后来可见的材料当成此前已观察。新判断仍可评价后到正文。这些处理没有新模型角色或专用请求，公开回执及主图出口不包含私有观察快照。

固定正文的依赖对照 B 按原引用、写作来源和证明逐项移除材料，结果如下。它说明原证明的依赖，不把删任务当成已证明的成本优化。

| 保留任务 | 来源 | 缺失引用 | 缺失写作来源 | 受影响的已核实位置 | 失去全部原证明的位置 |
| --- | ---: | --- | ---: | --- | --- |
| 1–3 | 47 | 1、4、6、8、11、12 | 13 | 1、2、3、8、10、11、12、15、17、20、22、24、25、26、29、34、38、40、41 | 2、3、8、11、20 |
| 1–5 | 59 | 1、8、12 | 6 | 8、11、12、15、34、38、40 | 8、11 |
| 1、2、4–7 | 53 | 10 | 3 | 28、30、42 | 28、30、42 |
| 1、2、4、5 | 45 | 1、8、10、12 | 9 | 8、11、12、15、28、30、34、38、40、42 | 8、11、28、30、42 |

完整十三项审核记录控制修订。0、3、12 条合法兼容详情的换序和裁剪不改变实际写作目标、完整组与暂缓原因；第 37 项不因显示位置变化获得编辑权。第 13 项改成仅补证策略时不进入普通写作，第 39 项可独立修正。跨段共同错误整组修正或暂缓；损坏的新约束不走整稿或改引兜底。旧 107 项的 94/13 摘要、断言 77、原有交叉意见和十二处上限继续回归。

窗口对照 C 使用相同十二个来源版本和 48000 字符额度。旧输入只覆盖 12/13 个必要片段；新分配实际包含第十三个 `[5226,5402)` 原文、13 和 39 的限定、原写作必要范围，覆盖 13/13。各连续区间分别呈现，不拼接远距离原文。错研究、错版、错批次、错误摘要、重复摘录无唯一位置和超限整组暂缓；同名 Projects 页面不能替换原 `[12]` 的语义。窗口可见不等于新稿已通过核验。

串联回归实际执行范围提案与确认、研究图、初写和核验，再接受显式修订。局部写作完成后在核验前中断，重新打开 SQLite 并恢复同一命令：正文和写作回执复用，手动写作只发出一次，搜索零次，模型未再次生成正文；未确认进展时没有第二次语义写作。保留原稿与新版的父子关系，默认阅读原稿，回读不授予操作权。工作台独立展示“报告已生成”、研究范围与本稿核验，单稿建议不算修订，报告核验通过也保留研究限制与带提示导出。

## 35 个新增场景

表中的函数名对应实际可运行用例。参数化反例、实际工具输入、冻结回执、整稿事件及 UI 观测共同验收；不只检查提示或辅助函数。下列状态均为离线通过。

| 编号 | 主要用例 | 实际观测 | 状态 |
| --- | --- | --- | --- |
| L1 | [test_full_workflow.py](../tests/test_full_workflow.py) `test_confirmed_scope_rejects_excluded_tasks_before_actual_worker`；[test_research_requirements.py](../tests/test_research_requirements.py) `test_search_cannot_reintroduce_excluded_object_after_valid_delegation` | 简报、委派和最终搜索共用受理范围；合法方向不能恢复同名排除项，混合任务保留主对象版本限定 | 通过 |
| L2 | [test_scoping_service.py](../tests/test_scoping_service.py)、[test_research_worker_queue.py](../tests/test_research_worker_queue.py) `test_worker_rechecks_frozen_scope_after_queue_and_restart`；[test_research_requirements.py](../tests/test_research_requirements.py) `test_accepted_scope_keeps_required_locator_and_allowed_sources_separate` | 定位、必读、允许来源分开；普通、回退、Worker 与恢复保留相同范围及补答隔离 | 通过 |
| L3 | [test_evidence_control_integration.py](../tests/test_evidence_control_integration.py) `test_l3_s1_full_graph_delivers_first_rejected_report_without_automatic_revision`；[evidence-control-delivery.spec.ts](../frontend/tests/evidence-control-delivery.spec.ts) | 完整帧、字节与摘要校验；31/42、11 待核实、单稿零自动修订；残稿不可导出为成稿 | 通过 |
| L4 | [test_research_budget.py](../tests/test_research_budget.py) `test_confirmed_coverage_finishes_within_budget_without_another_model`；[evidence-control-delivery.spec.ts](../frontend/tests/evidence-control-delivery.spec.ts) | 已在额度内确认时正常完成；报告通过但研究受限仍单独提示；不可用核验不借旧通过 | 通过 |
| E1 | [test_source_evidence.py](../tests/test_source_evidence.py) `test_e1_task_local_references_bind_all_seven_notes_before_selection`；[test_research_budget.py](../tests/test_research_budget.py) `test_e1_e2_three_same_input_selectors_are_compared_at_actual_supervisor_request` | 原始、仅改断句和新算法三组实际派发比较；71 组合与七个同号来源可追溯，同名异页不混配 | 通过 |
| E2 | [test_research_budget.py](../tests/test_research_budget.py) `test_e2_complete_units_never_create_url_prefixes_or_cut_code_conditions`、`test_e2_wrapped_exceptions_are_selected_or_omitted_with_the_whole_fact` | 路径、查询串、锚点、代码及并列条件完整；零新增破损网址、错版与悬空编号 | 通过 |
| E3 | [test_research_budget.py](../tests/test_research_budget.py) `test_e3_seven_exact_notes_include_the_six_joining_newlines_in_the_limit`、`test_e1_e3_actual_supervisor_input_keeps_pairs_and_bound_critical_reference` | 六个分隔符计入 24006 字符反例；最终主管/写作三档上限、关键引用与工具配对均核对 | 通过 |
| E4 | [test_source_evidence.py](../tests/test_source_evidence.py) `test_e4_e6_inventory_keeps_captured_body_distinct_from_misses_visibility_and_versions`、`test_e4_capture_denial_blocks_only_the_located_process_claim_without_search` | 2065 字符成功页保留；具体错误取证否定被阻断，不推断另两页结果、不新增搜索 | 通过 |
| E5 | [test_source_evidence.py](../tests/test_source_evidence.py) `test_e1_e5_ambiguous_labels_wrong_versions_and_cross_research_never_bind`、`test_e5_visibility_requires_exact_research_version_and_verbatim_span` | 已存、未展示、采用和证明独立；URL 相同、错摘要、其他研究和错误区间均不借证 | 通过 |
| E6 | [test_source_evidence.py](../tests/test_source_evidence.py) `test_e6_merge_keeps_disjoint_spans_and_note_bindings_independent_of_order`；[test_research_worker_queue.py](../tests/test_research_worker_queue.py) | 成功、未命中、反例、迟到与重复回执换序后归属及冲突一致；失败不抹成功，恢复不重发 | 通过 |
| T1 | [test_research_budget.py](../tests/test_research_budget.py) `test_followup_checks_concrete_gap_before_actual_search`、`test_source_target_requires_a_recorded_gap_before_new_query` | 通用、过期、无关及任意非空理由被拒；零查询外发和名额消耗，真实具体缺口可派发 | 通过 |
| T2 | [test_evidence_control_fixtures.py](../tests/test_evidence_control_fixtures.py) `test_table_b_removes_real_source_versions_and_original_proofs`；[test_research_budget.py](../tests/test_research_budget.py) `test_four_logical_rounds_keep_all_seven_actual_task_deliveries` | 四组表 B 逐项吻合；超过 45 来源仍允许有依据的定向补查，保留迟到结果 | 通过 |
| T3 | [test_research_budget.py](../tests/test_research_budget.py) `test_four_logical_rounds_keep_all_seven_actual_task_deliveries`、`test_last_supervisor_round_delivers_without_an_extra_decision` | 四轮七任务及 47/47/59/67；末轮入账、无第五次判断，未知与等待不重发 | 通过 |
| T4 | [test_research_budget.py](../tests/test_research_budget.py) `test_last_supervisor_round_delivers_without_an_extra_decision`、`test_confirmed_coverage_finishes_within_budget_without_another_model` | 快速第三轮仍可合法补查；充分判断提前停止；提示与执行使用同一冻结轮数 | 通过 |
| T5 | [test_research_coverage.py](../tests/test_research_coverage.py) `test_t5_exact_support_rejects_incomplete_or_wrong_identity`、`test_t5_real_full_positive_and_material_pending_are_distinct` | 同名项目、单对象、缺维度、仅目录不完成；两对象、必要维度、必读与同版判断完整才确认 | 通过 |
| T6 | [test_research_coverage.py](../tests/test_research_coverage.py) `test_t6_specific_resolution_closes_only_its_object_dimension_and_keeps_history`、`test_t6_explicit_opposite_judgments_on_one_version_remain_conflicting` | 冲突换序与重复不被覆盖；空轮和无关消解不能关闭；明确证明仅消解所指事项 | 通过 |
| T7 | [test_research_coverage.py](../tests/test_research_coverage.py) `test_t7_empty_rounds_preserve_47_47_59_67_materials_without_backdating_review`、`test_t7_future_capture_cannot_validate_an_earlier_unobserved_judgment` 及三个真实图重放用例 | 材料不归零；局部后续报告证明不倒填旧判断；公开投影后从持久记录恢复首次观察资格 | 通过 |
| T8 | [test_research_budget.py](../tests/test_research_budget.py) `test_task_answer_records_a_gap_after_siblings_reach_source_target`、`test_last_shared_query_is_claimed_once_by_two_actual_worker_tools`；[test_usage_accounting.py](../tests/test_usage_accounting.py) | 真实补答有任务范围许可；普通恢复与已有材料不增许可；最后名额只派一次，未知占位、未发才释放 | 通过 |
| R1 | [test_report_evidence_control.py](../tests/test_report_evidence_control.py) `test_r1_complete_thirteen_findings_control_all_actual_writer_projections`；[test_evidence_control_integration.py](../tests/test_evidence_control_integration.py) `test_r1_actual_revision_owner_uses_complete_findings_after_display_clipping` | 实际模型目标、完整组、暂缓和阻断数不受合法 0/3/12 投影影响；37 无编辑权；损坏结构闭锁 | 通过 |
| R2 | [test_report_evidence_control.py](../tests/test_report_evidence_control.py) `test_r2_supplement_only_target_does_not_enter_the_actual_local_write`、`test_r2_inconsistent_missing_evidence_strategy_never_authorizes_a_write` | 13 仅补证不进入普通写作，39 独立可处理；非法策略不授予局部或整稿权 | 通过 |
| R3 | [test_report_evidence_control.py](../tests/test_report_evidence_control.py) `test_r3_program_diagnostic_wording_cannot_change_uncited_fact_permissions` | 程序诊断短长文案、同义及顺序变化不改变 27/35/36/37 分流；无引文事实不走禁止加引路径 | 通过 |
| R4 | [test_report_evidence_control.py](../tests/test_report_evidence_control.py) `test_r4_same_name_page_cannot_supply_a_stronger_claim_under_the_original_citation`；[test_source_evidence.py](../tests/test_source_evidence.py) | 原 `[12]` 仅支持桌面并行任务；保留引文收窄，不能借同名页或已采用 URL 放行分组主张 | 通过 |
| R5 | [test_report_evidence_control.py](../tests/test_report_evidence_control.py) `test_r5_rejected_reader_quote_reaches_all_thirteen_actual_writer_windows`；[test_source_evidence.py](../tests/test_source_evidence.py) `test_r5_revision_payload_contains_thirteen_required_spans_and_all_original_writer_intervals` | 实际请求 13/13 必要片段可见，同十二版本、48000 字符内保留原区间和 13/39 限定 | 通过 |
| R6 | [test_report_evidence_control.py](../tests/test_report_evidence_control.py) `test_r6_unreliable_quote_defers_its_whole_group_but_keeps_an_independent_write`、`test_r6_no_safe_group_makes_zero_writer_calls` | 错版、错批次、重复无位置及超限不绑定；整组暂缓、独立组继续，无安全组零写作 | 通过 |
| R7 | [test_report_evidence_control.py](../tests/test_report_evidence_control.py) `test_r7_cross_paragraph_negation_group_cannot_split_around_a_supplement_only_member`、`test_r7_capture_proof_requires_the_two_existing_complete_readers_and_no_new_request` | 6/36 同组，35 独立；取证事实用研究回执并经原两步骤确认，不借网页或夹带外部事实免审 | 通过 |
| R8 | [test_report_evidence_control.py](../tests/test_report_evidence_control.py) `test_r8_absolute_cost_or_performance_claim_cannot_hide_the_remaining_core_conditions`；[test_report_scope_protocol.py](../tests/test_report_scope_protocol.py) | 27 收窄仍须授权及比较边界；7/14/21 核心遗漏阻断；13/39 实质修改并完整重审 | 通过 |
| R9 | [test_report_evidence_control.py](../tests/test_report_evidence_control.py) `test_r9_conditional_inference_note_uses_two_current_full_report_receipts` 及四类反例 | 当前全文、所指段落与两个原步骤均确认；无段落、外部事实、实测/保证或双步不一致不免审 | 通过 |
| R10 | [test_report_evidence_control.py](../tests/test_report_evidence_control.py) `test_r10_same_count_repartition_rechecks_the_note_and_moved_heading_without_unrelated_requests` | 42 项数目未变，37 与移至 38 的标题均实际重审，不复用二者旧证明，不虚增修订次数 | 通过 |
| S1 | [test_evidence_control_public.py](../tests/test_evidence_control_public.py) `test_s1_recovery_uses_full_current_findings_without_advice_authority`；[evidence-control-delivery.spec.ts](../frontend/tests/evidence-control-delivery.spec.ts) | 混合首稿显示同稿建议与待核实项，零自动写作；父稿、结构或预算变化后重新核对并保留原稿 | 通过 |
| S2 | [test_evidence_control_public.py](../tests/test_evidence_control_public.py)；[live-submissions.spec.ts](../frontend/tests/live-submissions.spec.ts)、[report-version-recovery.spec.ts](../frontend/tests/report-version-recovery.spec.ts) | 回读、切换、导出与刷新零执行；动作仅依回执及操作稿摘要，重审不获得写作权，明确点击只受理一次 | 通过 |
| S3 | [test_evidence_control_public.py](../tests/test_evidence_control_public.py) 的新旧/归属/历史负例；[evidence-control-protocol.spec.ts](../frontend/tests/evidence-control-protocol.spec.ts) | 真正旧缺省可读；未知/布尔版本、错稿、非法位置、损坏末次审核不可恢复通过或新增权限；私有嵌套字段剔除 | 通过 |
| S4 | [test_evidence_control_integration.py](../tests/test_evidence_control_integration.py) `test_s4_c2_fixed_report_survives_confirmation_manual_write_and_process_restart`；[test_report_resume.py](../tests/test_report_resume.py)、[evidence-control-delivery.spec.ts](../frontend/tests/evidence-control-delivery.spec.ts) | 已保存写作、重启、重复恢复与原配置/分区核对；零重复写作/搜索/计量，不重置预算，既有绑定不漂移 | 通过 |
| C1 | [test_research_budget.py](../tests/test_research_budget.py)、[test_usage_accounting.py](../tests/test_usage_accounting.py)、[test_workflow_factory.py](../tests/test_workflow_factory.py) | 三档 12/10/3/20、24/24/4/45、40/50/6/80；阶段只向后结转，单任务 15 查询及 15/22/25 来源保护、旧无策略仍生效 | 通过 |
| C2 | [test_evidence_control_integration.py](../tests/test_evidence_control_integration.py)、[test_report_revision_gates.py](../tests/test_report_revision_gates.py)、[test_report_revision_budget.py](../tests/test_report_revision_budget.py) | 归属、覆盖、分组、建议及窗口本地处理零专用请求；显式修订两次上限、无进展停止、完整核验与默认稿保护不退化 | 通过 |
| C3 | [test_usage_accounting.py](../tests/test_usage_accounting.py) `test_c3_public_replay_separates_preresearch_and_counts_sent_attempts_once` | 正式 57 模型/24 搜索/81 未知金额；含预研 59/26/85；Token、缓存子集、失败、重试、纠正和重复事件分别核对 | 通过 |

## 计量和同输入对照

C3 注入的是已发尝试的脱敏回放。正式输入 626422、输出 363005、总 Token 989427，输入中的缓存读取为 93412，不能再次相加。另计预研 10826 Token，含预研合计 1000253。三个摘要不完整失败、两个格式纠正和五个已包含重试不额外叠加；十八次缓存事件不新增外发。没有价格或账单的请求全部记为金额未知，不能写成零费用。

| 阶段 | 正式模型请求 | Token |
| --- | ---: | ---: |
| 简报 | 1 | 3668 |
| 主管 | 4 | 30890 |
| 调查 | 20 | 153493 |
| 摘要 | 4 | 45802 |
| 笔记压缩 | 7 | 207723 |
| 写作 | 1 | 54417 |
| 核验 | 20 | 493434 |
| 正式合计 | 57 | 989427 |
| 另计预研 | 2 | 10826 |

[离线同输入脚本](../scripts/offline_cost_acceptance.py)真实经过搜索工具、网页处理和持久计量边界，使用同一固定响应与摘要故障。旧无策略组 18 次查询、54 次摘要外发（36 次失败）、42 个来源；标准组 9 次查询、3 次摘要外发（3 次失败）、21 个来源。两组均保留三份必读页及后到反例，类型化判断确认同一必要方向。标准组保留 124638 字符原笔记，主管和写作派生材料各 506 字符；未知金额分别为 72、12。脚本未生成报告，不评估报告质量，没有真实 Token 或价格输入，不据此声明真实费用或质量改善。

## 最终验证与独立自查

后端最终 32 文件相关集合为 **1420 passed、0 failed、0 skipped**，用时 171.33 秒；包含本表用例、原有报告/范围/预算/恢复回归及已绑定流程。前端覆盖十个文件的 350 个不同用例，全部通过；最后源码联合复核 169/169，另有历史联合 231/231，重叠部分不重复计数。`npm.cmd --prefix frontend run typecheck` 通过。浏览器使用独立 5197 端口，未修改原 5173 服务或历史用户存储。

前端文件计数：`evidence-control-delivery` 23、`evidence-control-protocol` 10、`report-delivery` 9、`report-version-recovery` 55、`report-review-recovery` 50、`live-submissions` 76、`live-report` 24、`live-recovery` 17、`workflow-contract` 66、`workflow-execution` 20。结果来自实际 Playwright 页面和协议检查，不以源码快照代替交互。

独立审查分别核对受理范围、实际搜索准入、并发预留、原文版本和区间、首次观察时间、完整问题与操作约束、作者说明双步骤、回执归属、公开字段、历史末槽、工作台动作及绑定流程。发现并修复中文紧邻英文对象名的匹配边界、摘录借整页对象名、布尔/损坏范围、查询多次快照、缺失新约束的整稿/改引兜底、覆盖投影后重放升格、异常诊断嵌套内容、异稿历史通过和已保存修订进展被缺省值覆盖。每项有对应离线反例与合法正例；原记录与审核历史保持不变。

本变更没有修改流程契约源或执行拓扑。契约导出 `uv run --locked --extra dev python -m scripts.export_workflow_contract --check` 通过；后端四个流程文件 145/145、前端流程契约与执行 86/86 通过。全部已改 Python 的 Ruff `--select F --ignore F811` 通过；测试夹具同名导入按原处理排除 F811。全规则 Ruff 探查包含既有文档字符串、导入排序及夹具同名规则，未将其声明为全规则通过。

归档前 `openspec validate preserve-evidence-and-control-report-revisions --type change --strict` 和 `git diff --check` 均通过，22 项实施任务与 35 项离线场景全部完成。变更已归档到 [2026-12-30 归档记录](../openspec/changes/archive/2026-12-30-preserve-evidence-and-control-report-revisions/tasks.md)。六份合并后的主规范保留原有 114 项要求与 404 个场景，增加 2 项要求和 35 个场景，总计 116 项要求、439 个场景；逐项标题及重复数量均核对，无原场景丢失。`openspec validate --all --strict` 为 12 passed、0 failed；能力索引已同步新验收入口。只暂存本变更并按仓库规则创建一次本地提交，不自动推送。

真实供应商语义质量、实际账单、真实模型 Token、远端取消计费和在线性能没有执行，标为未验证。本轮也未运行无关评估、Skill 进化、真实原生 HTTP 或全仓库测试。没有以少查、少审、丢证、固定价格假设或放宽核验证明通过。

最终后端命令在仓库根目录执行。再次复现时使用新的 `--basetemp` 路径，避免覆盖先前的测试证据。

```powershell
uv run --locked --extra dev pytest tests/test_evidence_control_fixtures.py tests/test_evidence_control_integration.py tests/test_evidence_control_public.py tests/test_research_coverage.py tests/test_scoping_service.py tests/test_research_requirements.py tests/test_research_budget.py tests/test_research_worker_queue.py tests/test_research_agent_skills.py tests/test_research_material_cache.py tests/test_usage_accounting.py tests/test_source_evidence.py tests/test_review_batches.py tests/test_full_workflow.py tests/test_submission_journal.py tests/test_report_version_storage.py tests/test_report_resume.py tests/test_report_revision_gates.py tests/test_report_revision_budget.py tests/test_report_evidence_control.py tests/test_report_review_support.py tests/test_report_global_review_safety.py tests/test_report_repair.py tests/test_report_scope_protocol.py tests/test_report_claims.py tests/test_report_presentation_protocol.py tests/test_report_revision_architecture.py tests/test_report_review.py tests/test_workflow_definition.py tests/test_workflow_store.py tests/test_workflow_execution.py tests/test_workflow_factory.py -q --tb=short --maxfail=5 --basetemp D:/deep_research_public_preview/.local/pytest-preserve-final-1
uv run --locked --extra dev python -m scripts.offline_cost_acceptance
uv run --locked --extra dev python -m scripts.export_workflow_contract --check
```

前端按上述十个文件运行。最后源码联合命令如下，其余六个历史文件的联合为 231/231；协议集合从 9 扩为 10 时分别复核，不将重叠运行相加。

```powershell
$env:ATLAS_TEST_PORT='5197'
npm.cmd --prefix frontend test -- tests/evidence-control-delivery.spec.ts tests/evidence-control-protocol.spec.ts tests/report-review-recovery.spec.ts tests/workflow-contract.spec.ts tests/workflow-execution.spec.ts
npm.cmd --prefix frontend test -- tests/live-recovery.spec.ts tests/live-report.spec.ts tests/live-submissions.spec.ts tests/report-delivery.spec.ts tests/report-review-recovery.spec.ts tests/report-version-recovery.spec.ts
npm.cmd --prefix frontend run typecheck
```
