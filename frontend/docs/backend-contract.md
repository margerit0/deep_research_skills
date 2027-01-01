# 星图工作台后端接口约定 · v1

## 可选择的比较方向

标准策略 2 在原预研决定中提供用户明示、核心建议和默认不勾选的可选扩展；窄题保持原意。`scoping`、`directions: {id,title,checked}`、`scope` 提交体仍是严格 v1。新增的独立可选 `scoping_display` 为 `{version:1,research_id,proposal_turn_id,questions:[{id,title,text,origin,default_checked,object_ids,conditions}]}`，`origin` 仅为 `explicit/recommended/optional`。`GET /atlas/config` 宣告 `scoping_display_version:1`。读者校验版本、研究、提案回合、问题 ID、标题与对象；不支持或损坏时回退原标题，不往旧严格对象添加键。

显示信息不回传为授权。确认仍发送当前提案的精确 `selection.direction_ids` 与自填方向。服务端问题映射 v2 将最终选择保存在既有 `draft` 槽位，按合法 ID 查表并验证兼容标题投影；确认后每个问题保留原话引用、完整问题、来源类型、适用对象与必要限定。取消项保存在独立未选清单，不变成全局禁词、必答条件或查询许可。旧映射 v1、旧提案与冻结计划照原版本读取，不补造建议。

开放总题不占一项细化建议。若 ready 提案仍有可确定的总题复述，`notice` 提示建议不足，原始模型问题、合法 ID 和可编辑选择保持原样；该提示不等于已经验证四个选项的语义差异。对象或来源不合法时继续禁止确认，窄题允许仅一个问题。

标准策略 2 的业务终态由已结算任务、可信材料、覆盖完整性和真实独立限制共同决定，停止原因仅作说明。`succeeded/complete` 可以同时存在可见 `pending`，不表示该问题已经核实；真实必要缺口和未消解执行失败仍保留 `partial/complete`。待答、在途或未知回执不因已出现正文而提升为成功。审阅一般意见或建议数量不改变研究终态。公开覆盖不包含私有 `gap_bindings/active_gaps/resolved_gaps`；本地诊断须用原任务与决策回查。

报告卡片、流程图可见说明及节点读屏名称使用同一 `scopeLabel`。仅待判断时显示“研究范围待判断”，有效限制时显示“研究范围受限”，旧无说明记录保留原回退。

比较专项的 `tool_calls_live_acceptance.study='comparison_directions'` 增加固定 `scene/activity/authorization` 身份，旧专项为 `agent_tool_calls`。独立前端 `/atlas-build` 仅在显式比较模式返回当前构建与工作区摘要。两专项开关互斥；维护步骤见 [唯一一次真实比较方向专项](../../docs/maintenance.md#唯一一次真实比较方向专项)。

## 主管决定恢复诊断

受理 GET 可附 `supervisor_decision_status: {version:1,iteration,reason}`，`iteration` 为正整数。`reason` 仅接受 `supervisor_decision_not_saved` 或 `request_receipt_unknown`：前者表示已结算主管操作缺少同轮决定，已完成成果仍保留；后者表示已发送操作待对账，禁止重复发出。未知版本、非法轮次和未知原因忽略，不公开原始模型载荷。此字段是只读说明，不增加恢复、写作或修订权限，也不等同于预算耗尽。

原生检查点、配置、任务与租约仍决定 `recovery.allowed/reason`。旧缺决定研究只有原边界通过且用户显式恢复时，才可按已有材料本地收束。`resume_saved_research_material` 表示这种受控恢复；`restart_required` 继续优先提示重启，未知回执继续阻塞。刷新、重复 GET 和同稿回读均不发模型、搜索或恢复请求。

专用真实验收服务另附 `tool_calls_live_acceptance: {version:1,mode:'real',enabled:true,graph:'research_agent_full',model,provider,effort,build}`。它仅供单个 `deepseek-tool-calls-live.spec.ts` 验证构建和真实身份，不改变普通工作台协议或默认配置。两端校验必须在首个业务 POST 前完成；启用冲突、目标修订缺失或误连均停止。启动、费用与现场保留见 [维护手册](../../docs/maintenance.md#唯一一次真实工具调用专项)。

## 报告交付策略版本 2

`GET /atlas/config` 返回 `report_policy_version: 2`，新研究在提交顶层发送同名字段，服务端将其固定在不可变受理配置中。未知版本拒绝。省略字段的旧客户端保留原快照和原严格审核契约；已绑定发布流程继续受原绑定约束。

旧稿由新工作台读取时，使用 `GET /atlas/threads/{thread_id}/submissions/{turn_id}?report_policy_version=2` 声明读者能力。它只选择本次回执的报告操作协议，不改写该研究的 `configuration`、预算、费率、已受理命令或原始审核。无 query 的旧读者保持旧恢复边界，不能获得仅对新版读者开放的报告动作；未知 query 版本返回 400 `report_policy_version_unsupported`。补答不能用提交字段将旧研究改为策略 2。

版本 2 在写作结束摘要、正文连续性和归属可验证后，先持久保存完整报告版本，再发出一次整体轻量审阅。回执在节点终态前也可提供可信的 `report_versions[].text`；重启或事件过期时从已保存交付记录回读。`final_report` 和 `report_research_id` 不承担轻量稿的正式发布语义，可能为空，客户端应按完整版本阅读与导出。审阅异常只更新本次结果，不撤回正文。研究覆盖、执行失败和真实局限单独展示。

终态判断先合并同一回执的可信版本，再应用仅保存引用的检查点。错误研究、空正文和不可信版本仍不能补齐报告。浏览器以可选 `selectedReportSource: automatic | user` 保存阅读选择来源；旧缓存省略该字段时按用户选择保留。显式修订只释放自动保存的阅读选择，未结算或中断的受理不能重新固定自动选择；明确选稿、正文哈希与原操作权限继续核对。

每稿的独立 `report_review_summary` 为 `{version:2,status,report_sha256,writing_attempt_id,review_attempt_id,issues?,reason?}`，可出现在该稿及其 `review` 中。`status` 为 `pending | running | completed | unavailable`；完整结果必须有合法 `issues` 列表和同稿非空身份。每项包含 `category: coverage | fact | logic | citation | quality`、`severity: important | general | suggestion`、`problem`、`suggestion`、可选章节或整稿 `location` 与合法 `source_refs`。缺少可选位置可降级为整稿提示，来源编号按本稿来源关系解释，不按材料目录顺序猜测。

合法摘要可附 `material_limits: {version:1,items:[{ref,kind}]}`。`ref` 必须是该稿中存在的正整数引用编号；`kind` 仅为 `partial`（完整条件未展示）、`not_shown`（已存但本次未展示）、`no_body`（未取得可核对正文）或 `ambiguous_version`（本稿采用版本无法确认）。该扩展只说明这次审阅实际看到的材料，随所选稿和审阅身份恢复，不增加研究缺口或审阅意见数量，不清除重要问题、不改变默认稿或恢复授权。歧义项不提供精确原文跳转；未知扩展版本忽略扩展，坏项逐项丢弃。服务端与浏览器均按研究、稿件摘要及写作、审阅身份重新校验，不公开内部 `_light_material`、原文、区间或旧意见选材回执。

只有合法的完成态空列表表示本次审阅未发现明显问题。缺列表、截断、损坏或跨稿归属为不可用，不显示零问题。独立摘要优先于旧意见，损坏时不能回退借用旧结果。可信旧 `review_strategy: light` 的 `light_issues` 仍可读取；没有真实独立审阅身份时不包装成独立摘要、不补造尝试。轻量记录中的旧 `passed=true`、`verification_summary`、`verification_passed` 保留原因、正式正文字段及空的 `revision_advice` 均不能表示严格通过、发布或授予操作权。原严格稿保留其原有证明和发布含义。

### 读者协商与报告操作

当前策略 2 的通常回执根据当前稿返回 `retry_report_review` 或 `revise_report`。原授权边界返回 `add_report_evidence` 时才可补证；客户端不能自行更换动作或以缺证建议扩大来源许可。可执行报告回执包含 `recovery.allowed/reason/node/checkpoint_id/report_sha256/report_policy_version/report_action`，并将 `report_selection.action_report_sha256` 绑定同一稿件。只读版本列表本身不授予操作权，未允许时操作稿摘要为 `null`。

点击前刷新同一提交的回执，比对当前稿、动作、父运行和检查点；展示操作范围及可能产生的模型或读取费用。向原提交的 `/recoveries/{attempt_id}` POST，并先持久保存新的 attempt UUID 和完整请求：

| 请求字段 | 来源与校验 |
| --- | --- |
| `research_id` | 原提交的研究身份 |
| `parent_run_id` | 刷新后回执的当前运行 |
| `checkpoint_id` | 回执允许的精确检查点 |
| `report_sha256` | 与所见可操作稿及回执一致的正文摘要 |
| `report_policy_version` | 新报告操作明确为 `2` |
| `report_action` | 与 `recovery.reason/report_action` 一致 |
| `report_source_url` | 仅允许补证时提供指定的合规页面 |

`report_source_url` 不属于重审或修订。缺少必需补证页面或带入多余页面返回 400；来源越界、已在存档或无法读取保持原边界，不能自动换页或搜索。非报告恢复不携带 `report_sha256/report_policy_version/report_action/report_source_url`；继续已受理报告命令的通用 `resume` 由服务端继承原动作和策略，不根据后来意见升级为修订。

事务受理及派发前均重新检查原执行终态、任务结算、配置、材料、授权、正文归属和剩余额度。父运行、检查点或稿件变化分别拒绝；相同 attempt 改变动作、来源、策略或其他已绑定字段返回冲突。同身份重复和响应丢失沿同一次操作对账；已发且结果未知先确认原回执，不建立新命令重发。确知失败后的获准同稿重审使用新 attempt 和独立审阅身份，不把旧失败缓存作为新结果。原受理配置和研究预算不重置，旧在途严格命令继续执行原协议。

### 单次调用与版本选择

首次传输正常且完整输入可容纳时，报告阶段使用以下边界；检索阶段已有调用不包含在表内，原首稿的既有传输重试须单独记录。

| 本次报告操作 | 写作 | 整体审阅或复查 | 旧逐项审核 | 新搜索、摘要、压缩 |
| --- | ---: | ---: | ---: | ---: |
| 新轻量首稿 | 1 | 1 | 0 | 0 |
| 显式修订得到完整不同稿 | 1 | 1 | 0 | 0 |
| 相同正文或未形成完整新稿 | ≤1 | 0 | 0 | 0 |
| 获准同稿重审 | 0 | ≤1 | 0 | 0 |
| 只读、过期、已受理重放或未知结果对账 | 0 | 0 | 0 | 0 |

原授权允许的轻量补证仅读取指定合规页面，写作为 0，同稿审阅至多 1 次。整体轻量审阅和复查禁用 SDK 及 `RunnableRetry` 的隐式重发，单请求最多 300 秒；超时、格式失败和截断均停止，不拆批、纠正格式或回退旧审核。取消前已观测的用量仍保留。独立活动为 `operation=report_review`、`review.step=light_review`，关联本次审阅身份，不生成逐项通过计数。

修订使用完整父稿、原始需求、同稿可用意见和相关同版来源。来源原文单次累计最多 48,000 个 Unicode 字符，跨消息或意见中的副本也计入；派生笔记仍遵守三档上限。重要意见的条件、例外与反例优先选段，存档不改变，不能仅传网址、引用未采用来源或重新检索。完整稿和最低必要输入放不下时保留父稿并停止该步。

首份可信完整稿先作为默认阅读稿。只有完整不同稿复查完成、无重要意见、来源归属未退化且要求一致时才提升默认；重要意见、复查不可用或来源风险保留上一可验证默认稿并说明原因。新稿仍可单独阅读与带提示导出，相同正文不创建新版本或复查。`preferred_report_sha256`、`latest_report_sha256` 和 `action_report_sha256` 分别表示默认稿、最新尝试及可操作稿，不能互换；服务端默认变化不抢占用户已选阅读版本。一次操作结束后不因仍有意见或余额自动继续写作或审阅。

后文关于逐项证明、严格通过、整轮审核扩容和两次局部写作的说明仅适用于原严格契约，不能作为策略 2 的隐含步骤或额度。

## 研究预算与用量

标准研究的模型目录通过 `catalog.research_budget_policy_version: 1`、`research_budget_profiles` 和 `default_research_budget_profile` 协商预算能力。每档含 `id`、`label`、`version`、`query_limit`、`summary_limit`、`supervisor_limit`、`source_target`；可附首轮委派、阶段查询分配与上下文字符限制。新研究只提交 `selection.research_budget_profile: quick | standard | deep`，默认标准，不发送任意额度或费率。未声明能力、旧服务和已绑定的发布流程不发送新字段。

回执 `configuration.research_budget` 固定实际档位与策略版本，`profile` 为所选档位；标准档为 24 次新查询、24 次摘要外发、4 轮主管决策，45 个来源是覆盖检查目标。省略选择的新研究由服务固定默认策略，原始提交摘要不补写字段。补答、重放、恢复和显式修订沿用原快照，不重置额度；历史无策略的快照保持无策略。

有可用后端费率时，快照另含 `pricing_revision` 指向按内容哈希归档的价格定义。首次受理在同一事务内固定该研究的费率；后续环境变化不重价，缺失价格不补猜。匹配供应商、模型修订与请求实际派发时间后才估算，适用区间为 `valid_from` 含起点、`valid_until` 不含终点。

回执可附 `usage_summary: {version:1, as_of, research_id, run_id, budget, run_totals, research_totals, by_stage, coverage, costs}`。`as_of` 是单调数据库水位。工作台按服务、研究和运行归属替换快照，拒绝较低水位和其他研究的数据；活动帧、核验累计进度和节点耗时不叠加到请求总数。旧服务缺少用量时保留报告与原有恢复，提示未提供计量。

`budget` 为 `null` 或包含策略、阶段、三项硬上限及 `queries/summaries/supervisor: {used,reserved,remaining}`、`source_target`、限制原因。`run_totals/research_totals` 分别列出模型请求、搜索请求、新查询、重试、纠正、兼容回退、本地复用、原文直用、失败及未知回执次数，并保留 `input_tokens/output_tokens/total_tokens/cache_read_tokens/reasoning_tokens`。Token 字段为数值或 `null`，零和缺失分开。缓存是输入的子集，推理是输出的子集，不再次相加。

`by_stage` 按 `phase` 与 `operation` 保留本次运行的分项。`coverage` 明示已观察请求、Token 完整与缺失请求、派发未知及不可见内部重试。`costs.run/research` 各自包含 `actual`、`estimated` 和 `unknown_requests`；金额为定点字符串，按币种分列，估算附 `rate_versions`。同一请求实付覆盖估算，各栏不相加。界面明确标识“已知实付”“估算”“未知费用”，不将不完整读数视为完整账单。

## 完整报告版本与当前操作

检查点与受理回执可附只读 `research_coverage: {version:1,details_version:1,complete,source_count,directions,required_pages_missing}`，可选 `research_id` 必须属于当前研究。每个方向含 `id`、`text`、`status: pending | limited | confirmed`、`confirmed`、`object_ids`、`dimensions`、`source_urls`、`gaps` 与 `conflicts`。`pending` 表示必要判断尚未完成，已取得来源不归零；`limited` 表示已知缺口或冲突，`confirmed` 表示该方向经后端确认。来源数量、方向覆盖、执行错误和当前稿核验相互独立，单稿核验通过不能消除研究限制。

上述字段只提供公开投影。浏览器保存方向身份、必要维度、合法来源链接与安全缺口说明，丢弃 `observations`、`judgments`、原始 `reason`、原文支持、模型提示和用户补答等未声明字段。未知版本、状态矛盾、重复方向或非法链接不用于确认覆盖；可验证正文与原有恢复边界继续保留。真正缺省新增字段的旧回执沿用原读取方式，不强制重新核验或修改历史数据。

`research_coverage` 保持上述协议版本，可附 `settled_round` 和 `observation_count` 两项非负整数水位，以及 `explanation: {version:1,items,omitted_count?}`。水位仅在同研究中用于防止旧快照覆盖后到的可信消解记录；不能据此增加执行许可。明细每项为以下受控字段：

| 字段 | 允许值与归属 |
| --- | --- |
| `direction_id`、`dimension` | 该研究实际受理的方向及其必要维度 |
| `object_id?`、`object_label?` | 方向适用的已确认对象及展示名；方向级事项不强绑对象 |
| `kind` | `pending`、`missing_condition`、`scope_difference`、`conflicting_evidence`、`required_page_missing`、`required_page_partial`、`task_incomplete`、`budget_limited`、`detail_unavailable` |
| `focus?` | `native_capability`、`integration_capability`、`applicable_version`、`necessary_condition`、`comparable_benchmark`、`time_scope`、`region_scope` |
| `subject?` | `subagent`、`parallel_workspace`、`orchestration`、`benchmark`、`group_booking`、`opening_hours`、`holiday_hours`、`fees`、`accessibility`；只有本轮可回查材料或受理子项支持时保留 |
| `budget?` | 仅真实 `budget_limited` 原因可有 `query`、`summary` 或 `supervisor` |
| `evidence` | 至多四个 `{role,url}`，仅当前原因可核实的相关公开 HTTP(S) 来源；可为空 |

材料角色仅为 `capability_table`、`integration_guide`、`native_feature_list`、`official_document`、`comparison`、`required_page`、`terms`、`schedule` 或 `quote`。方向可附可信 `object_labels` 及 `object_source_urls` 供重复公开与前端按对象核对。普通相关来源不能冒充指定必读页，定位页不能升级为必读要求。凭据、敏感参数、内部地址、跨对象链接及任意模型理由不进入明细。下面仅为脱敏字段示例：

```json
{
  "version": 1,
  "items": [{
    "direction_id": "direction-comparison",
    "object_id": "object-b",
    "object_label": "工具乙",
    "dimension": "代理编排",
    "kind": "scope_difference",
    "focus": "native_capability",
    "subject": "subagent",
    "evidence": [
      {"role": "capability_table", "url": "https://research.example.invalid/table"},
      {"role": "integration_guide", "url": "https://research.example.invalid/guide"}
    ]
  }]
}
```

覆盖结算、父图写入及受理 GET 都按允许字段重建，重复公开保持状态与可信明细一致。单纯 `pending` 不并入 `gaps` 或转为 `limited`。按对象、方向、必要事项与依据合并独立原因，派生的通用提示不重复计数；每次至多 256 条，超出保留准确 `omitted_count` 并说明明细有省略。未知扩展版本只忽略扩展，坏项隔离，既有顶层版本非法仍按原规则拒绝。旧记录只有方向与大类时坦诚说明未保存具体功能或来源，不从新稿意见倒造旧研究原因。工作台从同一受控数据生成摘要、影响、核对建议和独立导出提示，查看、刷新、切稿、复制、下载均不提交业务 POST。

检查点及回执可附 `report_versions` 和 `report_selection`。托管检查点保存正文事件的身份引用；回执只读校验已有完整正文后展开 `text`，避免每次检查点重复嵌入各版报告。公开版本含 `report_sha256/version_id`、父稿摘要、研究/运行/提交/受理/写作身份、`complete:true`、该稿最新 `review` 和可选 `revision_progress`。工作台逐份核对归属、完整正文及 SHA-256；错误或残稿不开放报告阅读与导出。存档暂不可读或回执版本列表为空时，保留同研究已有的可验证本地完整稿；同稿新审核覆盖旧结果，保留正文不增加操作许可。运行中可回看已确认版本，操作许可仍以当前终态回执为准；版本读回不产生新执行。

`report_selection: {version:1,preferred_report_sha256,latest_report_sha256,action_report_sha256,reason,stop_reason}` 分别指定默认保留、最新尝试和当前受理允许操作的稿件。后台默认选择变化不覆盖用户已选择的阅读版本。每稿正文、断言位置、核验意见、风险导出与发布资格只取该稿，不能借用另一稿的通过结果；同稿重审取最新可信决定。

审核记录可附 `research_id/run_id/turn_id/attempt_id`。已有字段须与稿件归属一致，显式空值或非法值不能当作旧记录的字段缺失。可识别归属的最新无效决定显示核验不可用；无法确认的末条记录保留其位置，不能跳过后借用旧通过结果。检查点审核覆盖存档前须通过同一研究、提交、受理、流程绑定和配置校验。真正缺省这些字段的旧记录保留原兼容读取边界。

`review.issue_set` 在兼容意见裁剪之前保留完整问题，含 `complete`、稿件摘要及 `issues`。每个问题记录稳定 `issue_id`、类型、严重度、`single/joint/global/uncertain` 定位、明确 `target_ids`、只读 `context_ids`、潜在关联、策略和状态。兼容 `issues/issue_claim_ids` 仍最多十二条，不能据此推算完整问题数。`revision_progress` 分开展示实际修改、复用证明、未解决与暂缓位置、确认解决/新增/未匹配的问题身份、可比性和完整阻断前后数；修改位置数量不等于解决数量。

新审核在服务端另存 `issue_diagnostics.version:1`，按稿件摘要和 `issue_id` 保存原因代码、目标、只读语境、处理约束及所需原文。公开版本只投影校验通过的原因和操作类别，剔除原文要求、观察正文及嵌套提示/补答；损坏的新记录保留正文并显示核验不可用。公开类别与 `revision_advice` 均不用于恢复授权，服务端显式操作读取内部完整记录重新核对。

审核记录可附 `revision_advice: {version:1,report_sha256,action,selected_claim_ids,deferred_claim_ids,deferred_reasons}`。`action` 仅为 `revise_report | supplement | review_report | none`；位置按当前稿的可靠分区校验，选中与暂缓集合不得重复或交叉。每项暂缓原因含 `claim_id` 与受控 `code`；`claim_id:0` 表示整稿原因，正整数须属于暂缓集合。合法必要整稿修订可使用 `revise_report` 与空的选中集合。建议不表示已经修改，也不授予执行权；单份完整稿也可显示其建议。

工作台只显示与当前阅读稿摘要及可靠位置相符的建议，不从裁剪意见或停止提示自行补算目标。未知或损坏版本、错稿、非法位置与矛盾动作不提供建议目标，保留该稿的核验结果与正文；最新损坏审核仍显示核验不可用，不借较早稿的通过或建议。未知原因代码只显示安全通用说明，私有提示、证据正文、用户补答与额外字段不进入本地建议记录。

现有完整小稿审核或长稿最后一致性步骤可附 `review.whole_report_review`，绑定当前与前稿摘要、实际送审的旧整稿问题、步骤、决定及回执身份。仅对应的新整稿核验可支持确认旧整稿问题已解决；局部批次拒绝、意见改措辞和遗漏旧问题都不构成解决依据。缺少该字段的历史稿仍可只读回看，不补造跨稿进展。

`report_selection.stop_reason` 区分 `no_safe_targets`、`ambiguous_location`、`needs_citation_change`、`needs_evidence`、`no_progress`、`write_limit`、`review_budget`、`review_unavailable`；实际写作失败另记 `writing_failed`。缺失、未知版本或不完整问题记录不猜测具体定位；条目字段、位置、身份唯一性、未解决阻断状态及策略均须有效才能提供写作或比较依据。独立程序检查的用户篇幅要求仍按真实正文复测，不使用未知意见。默认稿保留的 `reason` 可进一步区分退化、核心覆盖变化和不可比，与计划停止原因独立。工作台兼容旧停止码并给出受控中文说明。

新发起报告重审、修订、补证或重试生成时，当前阅读稿须等于回执允许的 `action_report_sha256`。继续已受理且中断的命令按原运行和检查点边界恢复，动作摘要为 `null` 不阻断原命令，也不授权对历史阅读稿另开操作。发起前重新 GET 回执，复核受理、检查点、原因、父稿摘要和用户选择；发生另一页面推进时只对账。回执 `recovery.report_sha256` 为当前父稿，新的恢复 POST 附 `report_sha256`；旧客户端省略时继续沿用既有服务端边界校验。切换、展开、定位、复制和下载不调用执行接口，较早稿不会因可阅读而获得修订权。

按钮仅取当前 `recovery.allowed/reason` 与操作稿摘要，`revision_advice`、阅读选择和停止原因均不扩大权限。刷新、导出与版本切换只读；建议出现后父稿或权限变化时只对账，不提交过时操作。已保存同稿的真实修订进展在随后审核缺省该字段时仍保留，不把首次审核或建议数量计作修改。

服务端原生 run metadata 以 `atlas_report_action` 固定已受理的报告动作，`resume` 沿原报告命令继承。`retry_report_review` 不因后来发现问题而获得 `revise_report` 的语义写作许可。历史动作字段缺失时保守保持同稿核验或初稿生成边界，不回写旧审核。

## Skill 进化中心

本机工作台通过 `GET /atlas/config` 中的 `skill_evolution_version: 1` 显示入口。旧服务省略字段。以下路径以 `/atlas/skill-evolution` 为前缀，实验 ID 是服务端分配的 UUID。POST 仅接收 JSON，单次请求上限 8 MiB。接口限定回环地址及本地浏览器来源，不接受服务器路径、凭据和模型地址。可在后端设置 `ATLAS_SKILL_EVOLUTION_ENABLED=false` 关闭。

| 方法和相对路径 | 请求与结果 |
| --- | --- |
| GET 根路径 | `skills` 包含元数据、是否可实验 evolvable、当前进程修订 active、文件修订 disk 和 versions 正文。另有实验摘要 experiments 与不可读取数 unreadable |
| POST `/experiments` | 提交 name、skill、parent_revision、datasets 三份数据导出、budget、gates。服务固定配置和样本身份，返回 201 和 id，不启动实验 |
| GET `/experiments/{id}` | 返回目标 skill、父修订 parent_revision、文件修订 disk、阶段 stage、状态 state、预算、门槛、数据集摘要、hypotheses、candidates 和 decisions、frozen、attempts、拒绝及失败诊断。运行时轮询此接口 |
| POST `/experiments/{id}/actions` | 外部阶段 action 为 development、diagnose、generate、selection 或 final，同时传 allow_external 为 true。返回 202 仅表示受理。其余动作同步返回 200 |
| 同一 actions 接口 | account 传 accounting 单条成本凭证。freeze、promote、rollback 传 candidate 字符串及对应候选的完整 confirm_revision。版本动作分别复核选择集、最终集及生产文件 |
| GET `/experiments/{id}/report` | 下载本地 Markdown 报告，可能包含任务和来源材料 |

表单仅提供目录中 `evolvable=true` 的方法。目前包括 `product-comparison`、`academic-research`、`news-timeline` 和 `people-research`。提交的 `parent_revision` 必须与该方法的生效修订和生产文件一致，冲突返回 409。摘要和详情中的 `skill` 来自固定清单，旧版服务省略时按产品对比展示。后续动作不接受目标覆盖。

状态包括 ready、running、failed、interrupted、no_candidate、promoted、rolled_back。失败或中断保留已有记录，不自动重试。已结束比较返回 pass、reject 或 insufficient_evidence，缺失评分与统计保持缺失，不能作为零分。错误仅返回 reason，400 为输入无效，403 为未授权，404 为实验不存在，409 为阶段、门槛或版本冲突，413 为请求过大，503 为配置或存储不可用。动作响应不明时回读实验，不自动重发。数据和凭证格式见 [Skill 实验手册](../../docs/skill-evolution.md)。

## 本地历史保存与查看

收到一帧实时事件时，工作台一次性保存事件及该执行适用的 SSE 游标。恢复写作沿用旧研究员日志时，旧执行的游标保持不变。保存失败后，草稿继续显示，连接和持久记录保留上次成功保存的位置。重新保存或刷新不会启动新执行。

分会话格式中的运行中会话优先直接保存 JSON 正文，执行结束后恢复常规压缩。空间不足时依次尝试分会话压缩和整体压缩。高频写作期间本地占用可能暂时增大，接近配额时仍会产生压缩开销。复测方法见[流式报告性能验证](live-performance.md)。

工作台继续以 `atlas-workspace:v1` 单键原子替换完整历史。小记录保持原 JSON；大记录使用 `thread-chunks-v1` 信封，包含轻量会话字段及独立编码的草稿、研究正文，复用未变化内容。读取兼容原 JSON、`lz-utf16-v1` 整体压缩和新信封，完整保留报告、事件、提交及恢复身份。首次读取旧大记录后成功保存时转换；保存失败保留旧记录。分会话编码超过容量时尝试既有整体压缩，不删除历史腾出空间。

提交与恢复仍先保存身份，保存失败阻止新执行；重命名与删除均先保存完整结果，失败保留原会话。长笔记、任务研究结论与来源原文按展开挂载，收起的长报告只排版有限预览，展开可查看全文，复制下载始终采用原始 Markdown。服务端接口不变。

最近对话的「重命名标题」仅修改指定本地会话的 `title`，并设置可选布尔标记 `titleEdited: true`。保存前去除首尾空白，空白名称不可保存；失败时保留原标题及编辑框中的内容。自定义标题不被首轮提交或后台研究更新覆盖，草稿、研究成果和执行身份保持原值，不发送服务端修改请求。原 JSON、整体压缩与分会话信封均保留该标记，旧记录缺少标记时继续自动命名。旧前端可能忽略并在再次保存时移除标记。

旧前端不能读取新信封；回退前先用当前版本 `readWorkspace()` 无损读取并用 `writeWorkspace()` 转存旧格式，避免旧版本将新历史当作无效数据覆盖。

## 运行调用状态

Grok 后端读取窗口为 240 秒，连接超时为 10 秒；这属于模型 HTTP 调用策略，不改变事件格式、前端观察超时、重试次数或研究业务终态。原生与配置模型的 JSON 兼容读取、按次选择及恢复采用同一设置。已有后端需重启以重新构造模型。

`GET /atlas/config` 的 `activity_events_version: 1` 声明独立的 `atlas.activity_event`，与现有事件共用原生 `custom` SSE。`activity_event_replay_version: 1` 声明 GET `/atlas/threads/{thread_id}/runs/{run_id}/activity-events`，分页参数及返回 envelope 沿用研究事件回放，日志和序号独立。旧服务未声明能力时，工作台继续展示原有阶段状态。

事件包含 `version: 1`、事件 UUID `id`、`thread_id/research_id/turn_id/run_id`、单调 `sequence`、UTC `at`、父节点 `node_id`、调用 UUID `call_id`、可选研究员 `task_id`。`category` 为 `model/tool`，`operation` 为 `model_request/search/read_page/load_skill/think_tool/tool_call/report_generation/page_summary/task_progress`，`kind` 为 `running/retry_wait/finished/failed`。数值字段为含首次请求的 `attempt`、该逻辑调用上限 `max_attempts` 和调用累计 `elapsed_ms`。退避等待可包含 `delay_ms`，安全原因允许 `timeout/connection/validation/unavailable/cancelled/auth/quota/rate_limit/server/invalid_request/incomplete/capacity`，可选 `http_status` 为 400–599。已知等待时长来自实际重试器，未知时不显示秒数。

`page_summary` 按页记录 `outcome`。成功摘要为 `summarized`，复用为 `cached`，直接采用原文为 `original`，调用失败、超时或队列满后回退原文为 `fallback`。缓存、原文直用和进度记录不计为模型请求。`task_progress` 的 `saved/paused` 对应已提交的来源数 `source_count`。回放日志中的摘要与进度只用于观察，恢复权限以任务回执为准。旧版严格校验事件的工作台需同步刷新。

对话任务列表从回执 `tasks[].topic` 提取简短标题，长说明可通过「任务说明」查看全文。来源数取自 `sources`，研究结论和来源原文分别按需显示 `note` 和 `source_evidence`。标题仅用于展示，任务定位和补答仍按原始任务标识处理。

托管任务因临时模型故障暂停后，回执为 `status=awaiting_input`，附 `recovery=decision` 或 `compression`。本次执行结束后从任务详情发起普通的定向补答提交，保持原 `research_id`、目标 `task_id`、最新 `expected_turn_id`，使用新 turn。仅接受固定文本「恢复此任务」和「用已有材料继续」。其他文本返回 409 `invalid_task_recovery`。控制操作不进入报告补答证据。选择恢复只继续原决策或压缩，选择已有材料会标记覆盖缺口，缺少材料时跳过任务。未带 `recovery` 的待答任务继续接受普通补答。

模型目录可附 `balanced` 和 `efforts`。前者按原 xhigh 修订 ID、角色映射到可选修订 ID，后者标明对应思考强度。仅在新研究中显式选择后使用，提交仍采用原 `selection.models`。旧目录、历史检查点和默认选择均兼容。

工作台显示的重试轮次为 `attempt - 1`，与研究轮次、提交恢复 attempt 和报告修订分开。次数记录应用层读取；已配置的 LangChain 压缩重试逐次观察，供应商 SDK 内部未公开的自动重试不推算。日志先提交再发送；观察或存储故障不改变调用预算和错误传播。前端按执行归属及 UUID/序号去重并持久化，刷新与回放只观察已有 run。只允许当前 run、业务运行中且记录连续可信的调用覆盖节点状态；旧捕获、缺口、已关闭捕获、结束或中断状态仅保留历史。事件不包含输入、模型推理、工具正文、网关地址、凭据或供应商异常正文。

### 节点执行记录

检查器按节点整理已接收的安全事件。全部事件按完整时间戳稳定排序，同刻保留各来源既有顺序。不同来源的序号相互独立。汇总和缺口提示不计入事件条数。关键步骤按任务阶段归纳检索、方法和笔记，来源按已返回的 URL 去重。各执行的调用按 `run_id` 和 `call_id` 分组，请求耗时取该调用累计值，退避期间只统计已经发起的请求。没有共同标识的研究进度和底层调用分别归纳，禁止按时间邻近猜测归属。

筛选、关键词、展开状态仅在当前界面生效。脱敏 JSON 由前端本地按筛选结果生成，只含时间、来源类型、操作、状态、次数、耗时、计数、HTTP 状态码和安全原因等诊断字段。任务说明、查询、URL、正文及身份标识均排除。服务端协议、检查点、回放游标和历史存储保持不变。

## 研究范围提案

当 `scoping.status` 为 `needs_input` 时，提案提示下方直接显示「补充研究对象」输入框和「发送线索」。卡片与底部消息框共用同一份会话草稿。发送全名、链接或其他说明时用当前版本的 `revise` 和原有选择，线索放在 `text`。有未发送内容时「重新生成提案」禁用。缺失对象标为「待补充」，已核对的对象、来源和方向保持可见。新版本就绪后才显示方向编辑和「确认并开始研究」。

修订待补充提案期间，旧版提案只读。其下方的「先写下补充线索」输入框只更新草稿，运行中不能再次发送。新版返回后保留草稿，用户可向最新版本发送修改意见，不自动重提。

当前提案对应的预研日志末条事件为 `limited` 且 `reason=generation` 时，展示生成失败提示和保留的选择，允许补充线索，也可留空直接重试。旧版缺少事件时沿用检查点提示，事件不能决定是否允许确认。

提案提交的回执包含原 `scope`。发生跨页面冲突时，客户端回读最新 turn 的回执与精确终态检查点，旧草稿只保留在原版本。回读本身不发送提案操作。

实时预研按 `scoping_events_version: 1` 识别 `atlas.scoping_event`。声明 `scoping_event_replay_version: 1` 时，使用同级 GET `/atlas/threads/{thread_id}/runs/{run_id}/scoping-events`，参数及分页与研究员回放相同，日志和序号独立。事件含 id、version、sequence、at、四项执行归属与 kind（started/query/hit/read/completed/limited/ready），可选 query、url、attempts、reason。仅从检查点恢复提案。

仅在配置声明 `scoping_proposal_version: 1` 时为新研究启用。沿用 submissions POST 和受理回执。首次附带 `scope: {version: 1, action: "start"}`。后续 `revise`、`switch`、`confirm` 均在 scope 内附带生成该版的 `base_turn_id` 与 `selection: {objects: {槽位: 候选ID}, direction_ids: [], custom_directions: []}`。外层 selection 仍为模型和 Skill。修改用真实意见，重试生成用「重新生成提案」，切换和确认分别使用固定 text「切换研究对象」「确认并开始研究」。不得混用 task_id。旧请求省略 scope。

检查点的 `scoping` 按版本替换。状态为 needs_input、ready 或 confirmed，只有 ready 可以确认并固定 confirmed_scope。选择错误返回 400 invalid_scope_selection，格式错误返回 400 invalid_submission。409 scope_required、scope_changed、thread_changed 需升级客户端或重新读取原会话。重复相同 turn 与内容复用回执，更改内容返回 409 submission_payload_conflict。缺少澄清节点返回 409 workflow_scoping_required，不创建执行。

新标准策略 2 的预研问题展平成可独立选择的 `directions[]` 叶项，继续回传原 `direction_ids`。分组和展示标题不作为权限；内部问题映射不加入严格 v1 提案对象。问题身份包括研究、原文和适用对象关系，同一版本的纯展示变更保持身份。对象或实质问题变化时须确认新版，旧标签页不能恢复取消项。提案和自填各保留 32 项上限，超出时保留草稿并拒绝。

服务在原检查点保存 `scoping_question_map`，确认后保存 `accepted_scope.schema_revision=3`。初稿、审阅、显式修订及恢复使用相同问题和来源规则；对外仍使用原覆盖与报告协议。任务准入后保存唯一计划及摘要，派发、队列和 Worker 校验原计划，不能从方向标题或默认维度重新推导目标。旧提案和历史记录保持原权限，未知格式只读保留，不能作为升级授权的依据。

工作台默认使用 `research_agent_full`，已绑定的发布流程使用 `research_workflow`。自定义接口提供配置、事件回放、幂等受理和受限执行恢复。会话、运行、检查点与 SSE 仍由 LangGraph 管理。前端不持有模型、Tavily 或 LangSmith 凭据。各接口对应的验收场景见 [OpenSpec 索引](../../openspec/README.md)。

## 报告正文事件扩展 · 2026-10-14

`GET /atlas/config` 新增 `report_events_version: 1` 和可选 `report_event_replay_version: 1`。独立类型 `atlas.report_event` 与研究员 v1 共用原生 `custom` SSE 观察连接，不改变研究员事件格式。旧服务 / 缓存仍支持检查点模式；历史受理配置不增加字段，恢复旧配置的写作 run 时使用当前后端能力。

写作活动的 `phase=reasoning` 表示已收到推理，还在等待正文，`phase=writing` 表示开始输出正文。`report_review` 表示候选稿审核。`reasoning_loop` 是确认精确循环并关闭流的诊断，不包含推理文本。四分钟无有效正文、单次达到八分钟或写作累计达到十二分钟时停止相应读取，审核时间单独计算。

审核模型活动可附带 `review` 对象。其 `id` 区分每次候选稿核验，`step` 取 `source_conditions`、`claim_review`、`excerpt_review` 或 `consistency_review`。`batch/batches` 从 1 开始，`checked/total` 是当前稿已完成核验和待核验的实质断言计数，`elapsed_ms` 是整轮累计审核毫秒数。外层 `elapsed_ms` 仍是当前步骤耗时。`characters` 只统计当前请求的有效正文，`last_data_at` 是最近有效增量时间。`timeout` 可取 `idle`、`no_text`、`attempt`、`round`。不传响应文本、推理或原始异常。

同一 `call_id` 可多次更新 `running`，按序号取最新值，不叠加计数。审核的 `phase=reasoning` 表示有数据但尚无正文，`phase=writing` 表示正在接收核验结果。`finished` 配合 `outcome=cached` 表示复用了已校验步骤，实际新增请求为零。只有本次执行归属匹配、连续、未封存且状态确认的活动记录可显示计时。核验计数不能作为发布证明。

当回执为 `interrupted` 且允许恢复报告节点时，从后往前跳过 `resume`，最近一条命令为 `review` 时显示「继续审核报告」。恢复仍使用原检查点和原受理身份，只有用户点击后才发起请求。

事件公共字段为 `version: 1`、事件 `id`、`thread_id`、`research_id`、`turn_id`、`run_id`、`attempt_id`、`writing_attempt_id`、单调 `sequence`、UTC `at`、UTF-8 字节 `offset`。原生 metadata 中没有受理 attempt 的旧 run 使用 run ID 作为该身份。四种类型：

- `started`：真正开始一次写作，offset 为 0，独立写作 UUID；同 run 中重写也更换 UUID。
- `delta`：`text` 是有界正文块；offset 为该块之前的 UTF-8 字节数。
- `failed`：完整正文结束前的生成失败，保留连续草稿，不包含原始异常。新写入不会把结束后的核验拒绝或异常标成写作失败。
- `finished`：完整正文已收到，`sha256` 为去除首尾空白后的正文摘要；客户端验证连续记录、原始字节偏移、有效结束和归属后可提前阅读，正式发布仍由终态检查点确认。

只从最终模型的文本内容提取正文，过滤推理 / 工具块、供应商元数据和跨分片秘密值。按约 150 毫秒或 2048 个 Python 字符合并，上限 1,000,000 字符。常规生成与重试生成在首份有效完整正文后只核验同稿，拒绝、核验异常和一般提示均不自动改写。结束前的有限传输重试保留：普通路径最多尝试三次，Grok 路径最多四次；显式修订另遵守受理的两次写作限制。SDK 请求重试单独计算，不依赖不会重试流的 `RunnableRetry`。取消与退出信号不重试，当前流关闭后直接传播，已收到的稿件保留。非流式独立模型只发布实际完整输出。

持久回放为 `GET /atlas/threads/{thread_id}/runs/{run_id}/report-events`，参数、分页位置、`missing/expired/gap/reset/sealed/unconfirmed_before_sequence` 沿用下方研究日志协议，但事件类型独立。使用单独的 `atlas-report-events.sqlite3`，默认与研究日志同目录，可设 `ATLAS_REPORT_EVENT_DB`；保留期沿用 `ATLAS_EVENT_RETENTION_DAYS`。写入先提交后发布，读取不启动运行。恢复写作使用新 run 的正文日志，原 `event_run_id` 仍指向检索记录。

研究 SSE 的游标可以创建空写作流，但它不证明写作已开始。客户端仅在当前写作流有实际事件或阶段为 `writing` / `complete` 时回读写作日志，分别处理未就绪、暂时失败和真实缺口。可监听 `atlas:report-replay` 获取安全诊断：身份、研究阶段、时间、HTTP 状态、游标和错误类别，不含正文、响应 payload、服务地址、凭据或推理。

浏览器按后端 / thread / research / turn / run / attempt 保存事件和回放位置，去重且只应用连续、offset 匹配的正文。失败草稿独立保留；日志替换建立新的活动记录。存储失败不推进持久化位置，旧进程缺少终态时停止显示为仍在写作。最终结果增加 `report_run_id`、`report_turn_id`、`report_attempt_id`、`report_writing_attempt_id`，匹配后以终态检查点完整正文校准；原生 success、SSE 结束和日志 sealed 都不是业务成功。

草稿和完整报告共用阅读排版。生成中的正文持续展示，停止写作的长草稿可原地展开查看，保留未写完的来源条目。预览仅截取原文，不回写事件或检查点。草稿中的引用编号为文本标记，完整报告中只有匹配到报告来源条目的编号才提供来源定位。复制与下载共用完整原始 Markdown；未确认同稿正式核验通过时，另附状态、风险提示及可验证的问题位置。残稿不提供报告导出。页面标记与导出提示不进入正文哈希、核验、修订输入或历史事件。

研究材料中的历史尝试和长笔记按需排版。检索来源使用本轮 `sources` 的原始顺序和链接，前端每页显示五条，按标题或网址在本地筛选。搜索和翻页不提交请求，不改变报告引用编号或已保存的来源。

### 提前交付、历史阅读与核验摘要

完整正文的阅读资格、证据核验和研究范围各自派生，报告卡片、会话与运行图主状态共同显示“报告已生成”。`run.status`、`research_status`、主管状态、错误、恢复回执与正式发布条件保持真实值。核验中仍观察原 run，不解锁下一轮提交；核验拒绝或不可用可以对应业务 `partial`、阶段 `writing`、`final_report=""`。只有原发布条件满足才写正式报告，提前阅读不解除研究错误。

运行图最终报告节点和检查器的交付标题也消费同一已确认稿件的展示结果，并分别展示核验状态；节点的 `status` 和执行记录仍为真实值。检查器的正文来自已确认的交付稿，可以读取未正式发布的完整候选稿，不回写 `final_report`。其他节点及无可信完整稿的报告节点保持原执行状态。

正文事件以服务地址、thread、research、turn、run、受理 attempt、写作 attempt 及可用配置和流程绑定隔离。必须从 `started` 连续到 `finished`，逐块按原始 UTF-8 字节校验 offset，结束偏移等于原始字节数；按后端候选稿规则移除首尾空白后计算 SHA-256，不改变内部空白、换行和 Markdown。空稿、研究未完成标记、明确截断、结束前失败、缺页、冲突和归属错配不交付。旧的 `finished → failed` 只有在完整边界、同稿哈希与所属审核记录匹配时保留阅读，不将拒绝伪装为成功。

终态优先采用归属可信的正式稿，按其写作身份与哈希匹配核验；没有正式稿时按该次终态的实际审核决定选完整候选稿。已发布旧版优先于其他版本的失败改进，同稿最新拒绝优先于旧通过；解析失败的末条保留未知槽位。新修订完整前可回看上一版，迟到哈希、日志重置和跨归属数据不能覆盖当前稿。

打开当前或较早研究都使用其自己的受理身份、固定检查点与报告所属 run 的只读分页，不能拿研究员 `event_run_id` 代替写作 run。旧缓存即使已有正文，也可只读补取被旧解析器裁掉的审核定位字段。固定检查点及原始日志不改写；本地沿用现有编码保存最小审核元数据。保存失败保留内存内容及提示，不推进持久游标。日志过期且无可信副本时说明记录不完整，阅读、刷新、定位与导出均不 POST。

`report_reviews[]` 完成记录新增可选 `verification_summary`，由后端基于同稿已校验分区、证明和完整阻断记录生成，不向模型请求分数。实际序列化形状示例：

```json
{"version":1,"eligible_ids":[1,2,3],"verified_ids":[1,3],"pending_ids":[2],"findings":[{"claim_id":2,"message":"该处计费周期仍需核对。"},{"claim_id":0,"message":"第二个比较对象仍有整体问题。"}]}
```

三组编号去重、排序，仅包含有效分区内的正整数，最多 160；已核验与待核实互斥，并集等于可计数实质断言。结构、可验证标题别名及已确认的非事实范围或展示说明不计数，候选标签不免审。通过稿采用有效 `source_support`，拒绝稿采用 `verified_claim_support`；明确拒绝及仍有效的局部阻断优先。`findings` 可有多条同编号意见，编号 `0` 是单独的整稿意见，不增加断言数。单条公开文本最多 1000 字符，去重后最多 1000 条；无可信计数时三组数组同时省略，仍可保留公开意见。摘要不改变审核决定或修订授权。

兼容字段 `issues` 和 `issue_claim_ids` 按原顺序成对最多 12 条；摘要在跨批与最终裁剪前保留其余已知目标。旧记录通过 v2 原稿位置、语义证明、拒绝摘录和可信意见编号还原集合，不能从意见条数或进度 `checked/total` 推算通过数。可定位但没有详细意见的缺证项显示“该处尚缺充分核验依据”。缺分区、错误版本、证明归属不明或摘要损坏时局部降级，保留报告及可确认意见，隐藏不可靠的数字和标记。旧客户端可忽略新增可选字段，旧受理输入摘要不回填。

`claim_id - 1` 对应 `claim_locations` 条目，Python 位置为 Unicode 码点半开区间，渲染时转换为 UTF-16。核对整稿哈希、边界及原文切片 SHA-256 后才能定位；包含标题或表头的语义 `claim_sha256` 不直接当作切片哈希。界面标记避开链接、代码与表格分隔符，仅在可验证原句旁生成。核验详情默认收起，支持键盘和双向定位；不提供置信度、准确率或推算百分比。

原生 `submission-api.spec.ts` 的 `report native` 用例在实际流式替身的首块之后停止服务，验证即时落盘、重启回放、浏览器恢复、固定配置、原检索事件 run、搜索 / 压缩不重跑，以及重复恢复零新增调用。沿用下方 1B 启动命令，可用 `--grep 'report native'` 单独运行。实现细节与真实 Kimi 验收边界见 [实施说明](report-streaming-plan.md) 和 [验收记录](verification.md)。

## 标识及生命周期

流程管理和发布执行已接入 [v1 核心契约](../../docs/graph-canvas-editor-contract.md)。前端按服务端声明的编辑与执行能力分别开放入口，选择发布修订时使用下文的 `workflow_ref`。

步骤视图和高级画布共用同一份 `WorkflowDocument`。检索和个人筛选沿用列表游标逐页读取摘要，收藏和最近使用只保存在浏览器。发布预览使用草稿的 `base_revision_id` 读取基础快照。快捷发起按所选修订 ID 回读版本并复核归档状态，交互提案要求所选修订包含澄清步骤。选用时只打开本地会话，仍在发送问题时由服务端核对并固定绑定。

| 标识                              | 所属层                    | 规则                                                   |
| --------------------------------- | ------------------------- | ------------------------------------------------------ |
| `Thread.id` / `live.threadId`     | 工作台 / LangGraph thread | 新真实会话使用同一个 UUID，首次发送才创建服务端 thread |
| `LiveResearch.id` / `research_id` | 一轮逻辑研究              | 首问与所有澄清回答保持不变；终态后新问题换一个 UUID    |
| `LiveTurn.id` / `turn_id`         | 一次用户提交              | 每次回答一个 UUID，同时用作 HumanMessage.id            |
| `LiveTurn.runId` / `run_id`       | 当前执行尝试              | 服务端先生成并持久化；恢复尝试使用新的 run             |
| `attempt_id`                      | 提交 / 恢复尝试           | 初次受理等于 turn ID；每次恢复独立 UUID，相同请求重用  |
| `LiveTurn.eventRunId`             | 研究事件来源              | 写作恢复继续回放原检索 run；不误用新 run 的空事件日志  |
| `report_research_id`              | 报告归属                  | 只有与当前研究标识相等，且业务状态正确，报告才可展示   |

所有标识和用户输入在发送网络请求前持久化。创建 thread 使用 `if_exists: do_nothing`；创建 run 使用 `multitask_strategy: reject`，禁止并发排队修改同一 thread。浏览器单次提交也有内存锁。

原生 HTTP run 创建接口不接受客户端指定 `run_id`。1B 使用可选的 `submission_recovery_version: 1` 契约，由服务端持久化固定 UUID 后调用锁定版本的内部 `create_valid_run(run_id=...)`。旧提交、旧后端仍按 metadata 查找运行，不自动转为可重试操作。所有观察回读均不自动 POST 执行；新契约在经过对账后提供显式重试 / 恢复入口。

## HTTP 请求

### 按次配置扩展 · 2026-10-11

`GET /atlas/config` 新增可选 `configuration_version: 1` 和 `catalog`。目录中的 `models` 是六个后端默认角色与后端配置的额外模型定义去重后的 `{id, model, provider, max_tokens}`；`defaults` 将六个角色映射到 ID，添加额外模型不改变该映射；`skills` 只含名称与描述。ID 对应不可变修订，浏览器不能指定模型名、网关地址或凭据。只有同时支持 `submission_recovery_version: 1` 的后端才在前端开放按次选择。

工作台六个角色的模型下拉菜单排除 `max_tokens=32000` 的可选项，先列 Grok，再列 DeepSeek，其他模型随后。同一模型按 `low → medium → high → xhigh` 展示；`none/minimal` 如有配置则排在 low 前。筛选只影响界面，当前默认或历史配置属于隐藏修订时保留原值并显示当前配置，不在下拉列表提供该项；手选仍提交原目录 ID，后端默认映射和已固定配置保持原样。

额外模型通过后端 `ATLAS_MODEL_CATALOG` 配置，凭据缺失的条目不公开。`provider: openai-responses` 表示固定使用 Responses API，协议与网关属于归档定义，按次选择与恢复保持同一设置。结构化兼容读取也继续使用 Responses；凭据和环境变量名不进入公开目录或研究快照。其他提供商保持原协议。

后端可为兼容模型配置 `reasoning_effort`（`none/minimal/low/medium/high/xhigh`）。Grok 新修订默认使用 `xhigh`，角色配置优先于全局配置，额外模型独立使用目录项的值。显式强度和手选分角色平衡预设优先于默认值。生效强度纳入不可变修订，默认与显式的 `xhigh` 在其余配置相同时共用 ID。客户端沿用现有目录字段，按 ID 选择。首次调用、纠正和恢复沿用原修订强度，未配置强度的旧任务和其他模型保持原行为。

原受理 JSON 新增可选 `selection`：

支持供应商切换的后端还提供 `catalog.tavily_providers: {id, label, available}[]`，其中 `id` 为 `official` 或 `ivanli`。真实研究输入框在 Skills 旁显示 Tavily 菜单，默认官方；不可用选项显示为未配置并禁用。旧后端没有该目录时保留原界面。

```json
{
  "version": 1,
  "models": {
    "SCOPING": "<目录 ID>",
    "SUPERVISOR": "<目录 ID>",
    "RESEARCHER": "<目录 ID>",
    "SUMMARIZATION": "<目录 ID>",
    "COMPRESSION": "<目录 ID>",
    "FINAL_REPORT": "<目录 ID>"
  },
  "skills": { "mode": "manual", "allowed": ["academic-research"] },
  "tavily_provider": "official"
}
```

自动模式为 `{"mode":"auto","allowed":[]}`；手选空集合表示禁止所有 Skills。六个角色必须齐全，未知 ID、未知 skill、重复 skill、未知版本和额外字段明确拒绝。新研究只能选当前目录；同研究的澄清沿用原选择，可使用已归档但不再是默认值的 ID。省略选择的新受理固定当时默认配置；已有旧受理内容和摘要不迁移重写。

选择保存到浏览器 `LiveTurn.selection` 和服务端不可变 payload。受理事务同时写入 `submission_configurations` 的公开快照；回执 `configuration` 与检查点 `effective_config` 使用同一份快照，包含选择、实际六个模型及 Skills 修订。重试先比较原 payload，不因当前目录变化改写内容。浏览器也校验回执和检查点的选择与原提交一致。

`selection.tavily_provider` 可选，省略时沿用既有 `TAVILY_API_URL` / `TAVILY_API_KEY` 配置且不改写旧 payload；`ivanli` 使用独立的后端配置。新快照增加公开 `tavily_config_id`，其归档保存供应商、原地址及凭据环境变量引用，不包含密钥值。目录、快照和请求均不包含网关地址或密钥。澄清、提交重试、Worker 与执行恢复使用原修订，界面锁定本轮供应商；凭据缺失或第三方拒绝请求时明确失败，不自动切换到官方。终态后下一轮可重新选择。

服务端配置归档默认为受理库同目录的 `atlas-configs.sqlite3`，可设 `ATLAS_CONFIG_DB`。归档保存模型名、提供商、原网关、token 上限、凭据环境变量引用和 Skills 正文；不保存凭据值，不向前端返回网关或正文。旧修订不自动清除。备份时一并保留配置归档、受理库、原生检查点与事件库。缺失或不兼容的修订不猜测成当前默认值；凭据仍从后端本地环境读取。

实际调用通过每个父节点的 ContextVar 作用域传给协调器、研究员和工具，网页摘要线程显式复制上下文。模型按角色 / 修订缓存，绑定工具和重试包装均独立；执行时不修改全局环境或全局模型。原共享限流器继续用于研究员、网页摘要与压缩；scoping 和 Qwen 网页摘要使用共享 JSON fallback / `/no_think`，其他网页摘要保留 `function_calling`。独立图与评估默认调用保持兼容。

节点进入时校验 `effective_config` 与受理快照相等。检查点续跑还要验证原检查点和归档修订，受理后再次退出也要重新核对。具体条件见[执行恢复规范](../../openspec/specs/submission-recovery/spec.md)。

手选只限制“允许自动加载的集合”：提示词索引与 `load_skill` 正文都受限制，拒绝项产生失败事件，不计作成功加载。历史配置详情分别展示允许集合与事件中的实际成功加载列表；自动模式同样固定当时可用 Skills 的正文修订。

计划 2 的四项原生验收已加入原 `submission-api.spec.ts`，使用同一组启动命令，额外覆盖并发六角色 / Skills、澄清与默认值变化、创建前退出与写作恢复。每项均核对实际 run、持久调用计数和配置。旧客户端省略 `selection` 的测试继续保留；新客户端的重复请求需包含原 `LiveTurn.selection`。

本地默认访问前端 `/api`，由 Vite 转发到 `http://127.0.0.1:2024`。以下为转发后的 API 路径。

| 方法与路径                                                                                    | 用途                                                |
| --------------------------------------------------------------------------------------------- | --------------------------------------------------- |
| `GET /atlas/config`                                                                           | 契约版本、图 ID、六个实际模型角色、自动 Skills 能力 |
| `POST /threads`                                                                               | 指定 thread UUID 创建或取回 thread                  |
| `POST /threads/{thread_id}/runs`                                                              | 首问或同批次的澄清回答，创建后台执行                |
| `GET /threads/{thread_id}/runs/{run_id}`                                                      | 回读已知运行的执行状态                              |
| `GET /threads/{thread_id}/runs?limit=100&offset=...`                                          | 丢失响应后按 metadata 查找原提交，支持分页          |
| `GET /threads/{thread_id}/state`                                                              | 读取最新检查点，不依赖浏览器是否一直打开            |
| `GET /threads/{thread_id}/state/{checkpoint_id}`                                              | 回读已确认 turn 的固定终态检查点                    |
| `GET /threads/{thread_id}/runs/{run_id}/stream?stream_mode=custom&cancel_on_disconnect=false` | 观察已创建运行的研究员事件，不启动或取消研究        |
| `GET /atlas/threads/{thread_id}/runs/{run_id}/events`                                         | 分页回放持久化研究员事件，不创建或继续运行          |
| `POST /atlas/threads/{thread_id}/submissions/{turn_id}`                                       | 新提交或以原标识重试受理                            |
| `GET /atlas/threads/{thread_id}/submissions/{turn_id}`                                        | 对账受理、当前尝试、终态与恢复条件                  |
| `POST /atlas/threads/{thread_id}/submissions/{turn_id}/recoveries/{attempt_id}`               | 显式恢复已验证的父检查点，或重试同一恢复受理        |

旧严格审核客户端的审核返回无效 JSON 时，后端对同一审核步骤至多纠正两次，与补证遗漏字段共用格式额度。版本 2 不进入这套逐条纠正路径。只有原检查点、配置、研究任务与候选稿日志通过校验后才显示「重新核验」。

最后审核为 `unavailable` 且 `error_type=ReportReviewBudgetError` 时，也可在相同边界通过校验后返回 `recovery.allowed=true/reason=retry_report_review`，兼容缺少诊断字段的旧预算失败记录。显式重审从哈希匹配的已保存候选稿开始，使用新的有界审核额度，不重复检索、压缩或写作。原配置不匹配、候选稿缺失或任务未结束时仍拒绝恢复；重复恢复请求沿用同一 attempt/run，刷新不会启动审核。

标准工作台的写作尝试失败后，已完成的受理可返回 `recovery.allowed=true`、`reason=retry_report_generation` 和 `node=final_report_generation`。点击「重试生成报告」仍使用原恢复接口，从失败终态启动独立的 `kind=write` 尝试，沿用同一提交、配置和 `event_run_id`。新 run 重新写作并按原规则审核，保留原检索、笔记和来源。相同恢复请求只回读已受理的尝试，已推进的检查点拒绝新请求。

未分批审核最多五个逻辑步骤，每步最多三次应用层模型请求，整轮最多十二次，分批额度见下文。小稿每步格式纠正最多两次，整轮最多两次并计入同一步请求额度。成功步骤复用不计请求。完成记录可附带 `review_requests/review_transport_retries`。预算错误诊断可含 `budget_kind/review_step/limit/used/review_requests/decision_available`，请求失败可含安全的 HTTP 状态及步骤计数，不包含异常正文、输入或模型推理。

已保存审核的 `diagnostics.validation_error_types=["invalid_source_range"]` 且 `source_id` 属于 `1..source_count`、`start_line/end_line` 超出有效顺序或可见行数 `visible_line_count` 时，后端核实归属、任务、配置和稿件后可返回 `retry_report_review`。继续使用原恢复接口。已验证的局部修订可通过前稿证明恢复未变断言，工作台按本轮实际待核验项显示进度。已完成批次不代表整稿审核通过，仍以终态的报告归属、审核记录和业务状态为准。

最后审核为 `unavailable/ReportReviewFormatError` 且 `diagnostics.validation_error_types=["empty_source_passage"]` 时，也在原配置、终态、任务、候选稿归属及哈希通过校验后返回 `recovery.allowed=true/reason=retry_report_review`。沿用原恢复接口和保存的修订稿，不重复检索、压缩或写作。空白行仍被拒绝；纠正最多两次，每次依据最新错误，已知位置的提示指出实际 Source 与空白行区间。未知诊断及本地证明身份错误继续拒绝。

旧严格审核客户端的首份完整正文之后不自动语义修订，未通过或不可用不写入 `final_report`。版本 2 使用上方的一次整体轻量审阅和显式整稿修订边界。入口只提供当前回执允许的操作，点击前再核对边界；均沿用原配置、幂等身份与费用提示。刷新不会触发模型调用。

`retry_report_generation` 只在没有已确认完整正文时提供生成重试。浏览器已持有归属和摘要通过校验的完整副本时，隐藏过时的生成入口、保留原始回执，提示回读当前核验与恢复状态。

一次显式修订共用审核额度，最多发起两次写作请求，包含正文前的推理循环重试和局部编辑格式纠正。首次局部修订后，若阻断问题减少且额度足够，可再处理原目标的真子集，或处理全文审核在原修改项及已复用断言上明确定位的严重遗漏或前提矛盾。后一种拒绝记录含 `rejection_step=consistency_review`。每稿均按 `revision_of_report_sha256` 关联直接前稿，完整核验后才能发布。客户端仍仅提交一次恢复请求，无需循环调用。长稿只剩一批待核验时仍独立检查断言、摘录与全文，整轮上限按稿件规模计算。

局部计划可以只包含完整审核中独立、安全且有可验证依据的可修项。暂缓项的原文和问题保留，原 `issues`、编号及 `verification_summary` 不因筛选裁剪；新稿仍核验所有未证明内容及全文。无引文缺证、无法定位或结构超出边界的目标不发给局部写作器；同一严重问题关联的前提和结论作为一组，组内有不可处理目标时整组暂缓。身份、稿件哈希和意见编号配对错误继续拒绝计划。第二轮依据完整审核结果判断进展，不能用筛选后的目标数量获得额外写作授权。

显式局部修订的新审核记录可带 `deferred_revision_claim_ids` 和 `deferred_revision_issue_indexes`。前者为父稿计划中暂缓的断言编号，后者为父审核 `issues` 数组的从零开始索引，按 `revision_of_report_sha256` 在本次操作的直接前一条审核中回读，不任意使用其他运行的同哈希旧意见。两字段只描述这次修改计划，不代表当前审核问题已解决或仍然存在，不替代新稿的 `issues`、编号和 `verification_summary`，也不是全部待核实数量。缺少详细意见的未证明项仍在完整核验中处理。旧客户端可以忽略这些可选诊断，旧记录省略时不补造。

旧摘录证明不能覆盖完整审核的拒绝位置和可信 `pending_ids`，这些位置即使没有被局部修改，也重新核验并占用审核预算。可信完整摘要按唯一阻断位置统计进展，整稿问题另计；同号意见的长文本和裁剪摘要不双计。旧稿已有完整待核实集合而新决定缺少该集合、容器或位置不合法时停止后续写作。没有摘要的旧决定保持原有意见去重判断，并继续服从恢复及完整核验规则。

显式修订如在正文开始前遇到推理循环，关闭当前流并使用新写作身份至多重试一次。部分委派失败时，`research_errors` 可附带 `task_id` 与 `follow_up_task_ids`。审核通过后，`report_reviews` 中的 `task_coverage` 记录原任务、补查任务及已核验断言编号，`resolved_research_errors` 保存已解除的历史错误。任务事件保持原状，最终状态仍以当前检查点为准。

审核完成记录沿用 `issues` 表示阻断问题，另可带 `warnings`（一般问题）和 `suggestions`（优化建议），各最多 12 条。后两项不单独引发 `partial`，也不触发常规生成后的自动改善。仅当断言、来源、适用条件及引用满足原核验条件时才可发布。工作台按 `report_writing_attempt_id` 和正文哈希核对该稿的最新决定及提示，保留独立研究缺口。历史已发布版本优先于其他稿件的失败改进；同稿最新拒绝不得被较早通过记录覆盖，损坏的末条不得回退成旧审核通过。旧问题不重新分级。

断言、摘录和整稿审核统一按实质含义判断，接受已有材料支持的忠实改写、中性功能概括及明确前提的条件性推断。主要事实可核验时，非关键措辞、作者评价和次要限定可记入 `warnings`；严重问题须指出具体错误及实质影响。数字、费用、跨对象事实扩展、实质缺证、虚假引用、关键安全前提和核心问题遗漏继续阻断。程序仍核对真实来源、非空摘录、完整断言和条件覆盖，旧审核记录保留原结论。

缺证复核使用当前已采用的 URL 和原始正文哈希。审核可记录 `evidence_gaps`（断言编号与送审材料编号）和 `archive_check`。后者包含 `ranges`（原始字符位置、URL 和正文哈希）及 `status`，取值为 `rechecked`、`no_additional_context` 或 `budget_exhausted`。分批审核可附带 `batch_ranges` 与 `archive_check.batches`。每批从同一版本的已采用存档选择最多 48000 字符，缺口按断言重新取证一次，已有充分证明的其他项不重读。

`claim_parser_version=2` 表示按 Markdown 结构分区。发布证明按 `claim_id` 排序，`claim_locations` 给出对应正文的 Unicode 码点半开区间 `[start,end)`、`kind` 与原文 `sha256`。语义文本可包含表头、行名或章节语境，`source_support[].claim_sha256` 绑定语义文本。每项最多八处摘录。工作台校验整个报告和分区原文哈希，旧记录仍按旧版算法回读。打开会话不发起重审。继续修订前如分区变化，使用原稿和当前解析器重新核验，不沿用旧编号。

`claim_context_version=1` 是可选审核标记，表示摘录核验同时读取了独立的同段／表格行只读语境。语境只用于理解主语和指代，各项事实仍须由自身摘录证明。修订前后语境发生变化时，即使该项原句未变也重新核验；旧审核缺标记时，只复用无邻接语境且其他校验匹配的独立证明。首稿已被拒绝时，同一次整稿预查可以用真实原文明确定位错误前提并加入修订目标，不能自动修改正确邻句或将预查当作发布依据。

完整返回的拒绝决定也保存本地生成的 `claim_locations`，它只标识分区，不表示审核通过。即使旧稿已有 `scope_review_version=1`，当前新增候选与旧记录的正文哈希、解析版本、位置、原文摘要和类型不匹配时，继续修订先在同一运行重审原稿。恢复已保存局部稿时，仅排除这类候选的旧事实证明，普通事实及已匹配候选仍沿用原校验规则。程序短版或完整版缺证意见与其他语义意见混合时，也逐条阻止需要新增出处的无引文事实进入禁止添引文的局部修改；任意近似意见不能据此扩大出处。

`scope_review_version=1` 仅在稿件含新作者范围候选时出现，表示已使用显式类型协议，不能作为范围通过证明。候选依然逐项送审；两步完整决定分别确认它只声明作者边界后，才生成 `source_support[].scope_note=true` 和空 `evidence`。可选 `scope_verification` 绑定 `version`、`report_sha256`、两步输入哈希 `claim_step_sha256`／`excerpt_step_sha256`、两步完整决定哈希 `claim_decision_sha256`／`excerpt_decision_sha256` 及实际 `claim_receipt_key`／`excerpt_receipt_key`。纠正回执键只允许原输入哈希或 `validated_review_v1:` 加同一哈希。事实、假设、建议和引用标题仍须核验；范围不能证明来源条件或任务覆盖。旧稿含这种候选却无协议标记时，继续修订先重审原稿，不套用旧诊断。类型字段和范围提示仅在当前断言或独立复核输入含候选时启用，其他批次及范围已确认后仅有普通修改的输入保持原事实协议；本地仍严格拒绝未经允许的范围类型。

明示判断仅限于所引材料、未引用维度不纳入结论的作者边界也仅为候选，仍需两个完整决定确认。它不能证明材料完整、可靠或权威，也不能替代事实和建议前提。程序的短版与完整版缺证意见都阻止无引文事实进入不能添加引用的局部修改。

报告自身的引文、释义或概括展示说明使用独立 `presentation_candidate`，不作为范围自动免审。当前待查输入有展示候选时才启用 `report_presentation` 类型，两个现有完整审核步骤读取同一完整报告并确认展示承诺后，保存 `source_support[].presentation_note=true`、空 `evidence` 和 `presentation_verification`。证明包含 `version=1`、`kind=report_presentation`、`report_sha256`、不超过 48000 的 `presentation_report_characters`、两步输入／完整决定哈希及实际回执键；回执键仅允许原输入哈希或 `validated_review_v1:` 加同一哈希。前端保留该证明并核对同稿及回执配对，展示项不生成网页出处标记。全文变化不能复用旧展示证明；承诺不实、混合事实或来源真实性／完整核验保证继续拒绝，不能计入条件与任务覆盖。

仅声明“以下分析／上述判断／本节推断”属于所列材料上的作者推断、与来源直接结论区分的完整有界语句，也进入 `presentation_candidate`。候选及空出处不能形成通过证明；两个现有步骤都须读取当前完整报告、确认所指段落和实际标注。说明的展示证明不支持其中或后文的事实、推断前提、适用限制及实质结论，普通断言继续使用真实来源核验。两步不一致、说明不实或回执与当前稿件不匹配时保留具体问题；历史记录只读，显式恢复按新候选及原稿身份重审。

首次修改邻接语境后，原句未变的已验证断言可能在重新核验中被明确拒绝。仅当前稿语境版本、原句和语义哈希、旧来源锚点及已修改邻句关系都可验证，且问题数量下降时，才能将该新目标纳入剩余的一次修订。该目标不是通过证明，不允许因为原句没改就直接发布，也不追加第三次写作。

`review_batches` 为本稿待核验批数，最多两批并行。`review_budget` 记录逻辑步骤、请求和累计时限上界，以及已用秒数、当前稿次和项数。最多 160 项。超过八项时，B 为整轮最大稿件项数除以八向上取整，步骤上限 `1 + 3 × (4B + 1)`，请求上限另加 `max(7, B)`，每步允许两次格式纠正，整轮至多 `2 * min(6, B)` 次；每步三次请求和原整轮请求上限继续生效。 若首稿分批遭拒，预留的整稿步骤可用于定位其他实质条件遗漏及同段错误前提，失败诊断保存在 `omission_scan_error`。可选 `premise_issues` 只记录关联拒绝目标、错误前提的断言编号、原句哈希、位置及同版来源锚点，不保存模型原响应。该步骤无权批准发布。

`review_budget.revision_reservation` 是可选的修订准入记录，包含整数 `pending_batches`、数值或 `null` 的 `estimated_seconds` 及数值 `remaining_seconds`。依据本轮非缓存成功审核的实测耗时，按两批并行预留当前目标、同块语境、不可复用证明和整稿审核成本；没有实测样本时估计为 `null`，保持原准入方式。合格计划的预检可另记录数值 `projected_seconds` 与 `projected_remaining_seconds`，表示在共享硬限内拟开放的时限和可用时间，预检本身不分配额度。剩余时间不足时保留原稿和明确意见，不生成无法完整核验的新稿。记录不包含模型响应、推理或输入。

实际一次性分配后，`review_budget.revision_allocation` 记录数值 `initial_seconds`、数值 `seconds` 和整数 `draft`，分别表示分配前时限、整轮共享时限及获准进入的稿次。该记录不能表示新增一轮时间；各稿、重试及退避继续累计，后续进入下一稿不能再次扩容。完整拒绝决定需要全文修订时，正文、来源 URL 和正文引用编号均须可验证，全部断言都计为待查内容，不用局部证明减少估计工作量。瞬态审核完成标记只用于节点内核对当前稿件，不进入检查点或接口。

审核连接最多 15 秒，无有效数据 60 秒、无正文 180 秒、单次 300 秒时关闭流。小稿累计时限 480 秒；长稿初始为 `min(1800, 1.5 × (480 + 96 × (B - 1)))` 秒，合格语义修订在写作前可一次性分配尚未开放的 1800 秒共享硬池，当前时间未耗尽且实测成本支持下一稿准入时才可分配。纯预检不改变额度，进入下一稿后锁定，失败或超时不能续期。累计时限耗尽返回 `ReportReviewBudgetError` 和 `diagnostics.budget_kind=review_seconds`。请求故障可附带 `diagnostics.reason` 和 `diagnostics.timeout`。Chat 的 `finish_reason=stop` 和 Responses 的 `status=completed` 均须通过步骤校验才能持久化。重审按稿件、受理归属、配置及步骤输入复用。部分委派失败时，审核中断或返回不完整的断言、摘录、条件覆盖或响应，仍需任务全部结束、至少一项成功、原材料及候选稿可验证或符合既有恢复条件才提供重审。 批次缺证位置或依据集合无效时，当前步骤有界纠正仍失败，可按相同边界发起 `retry_report_review`。

作者范围类型的 `invalid_report_scope_support` 和独立复核的 `invalid_excerpt_support_kind` 在原步骤额度内至多纠正两次，仍核对同一完整输入且不能撤销已保留的严重问题。未完成的 `incomplete_report_scope_review` 立即拒绝，按原终态、材料和归属边界提供显式重审。`invalid_report_scope_receipt` 表示本地回执身份不匹配，不能依靠模型纠正或把它改成范围通过。

私有局部生成的 `revision_failure.diagnostics.repair_error_code` 是可选的固定程序校验类别，用于区分格式、目标、引用和正文边界；未知自定义消息为 `invalid_claim_repair`。工作台只将已知类别转为简短原因，未知字段不会显示。不含私有 JSON、输入或任意异常文字，不改变原异常类型、恢复边界或写作额度。

来源 URL 仍须属于实际采用来源。Markdown 行内代码或代码块中的下载／安装命令，只有完整命令能在已采用的 `raw_content` 存档中核对时，才把其地址作为正文数据处理；普通链接、来源表及同址的其他出现位置仍严格核对，命令相关断言仍须通过语义与摘录审核。脚本地址不加入来源列表。

局部修订沿用 `revise_report` 及有界生成和审核额度。新审核可在 `issue_claim_ids` 按 `issues` 的顺序提供断言编号，0 表示全局问题。程序新增引用或篇幅意见时同时插入编号 0，合并与十二条上限按意见／编号对处理，保留既有证明和被拒摘录。相同分区的旧稿明确以 Claim 或「断言」及编号开头的严重意见也可定位。全部严重意见可安全定位时，只替换对应语句并保留来源表、引用编号及其他正文，非阻断意见不会触发额外改写。正文流只发送校验合并后的完整 Markdown，不发送修改指令。无法合入时保留原稿，显式修订的 `revision_failure` 仅用于提示。

显式恢复发现旧程序引用意见按当前规则已失效或定位不正确时，先重审原稿并追加新记录，然后决定修订；匹配的已验证步骤继续复用。旧 `report_reviews` 保持原样，刷新和升级不会自动改变终态或启动执行。

完成记录可附带 `repaired_claim_ids`（本次修改的断言）、`reused_claim_ids`（复用证据的断言）及原稿哈希 `revision_of_report_sha256`。失败记录中的 `verified_claim_support` 只允许复用已独立核验且归属、文本、原文和摘录均匹配的未改项，不能作为发布成功标志。用户补答、变更项和缺证项始终重新核验。即使已局部修订，也须根据本轮最终状态及正文归属确认是否交付。

比较报告中仅说明报告比较范围或不对某些维度作优劣判断的独立语句可记为 `source_support[].scope_note=true`，保留 `claim_id` 和 `claim_sha256`，`evidence` 为空，不生成网页或补答标记。范围说明不能用于核销任务或证明适用条件。外部没有研究、效果更快或成本更低等断言仍须来源支持。对符合条件的旧稿可按原检查点和明确的缺证编号局部收窄语句，回放仍为新的完整报告正文，旧客户端可忽略该可选字段。

行内小标题与同一行的正文共同核验，原始断言编号保持稳定。标题行记录可含 `heading_for` 指向正文断言，正文依据保留 `group_sha256` 绑定联合核验文本。单独的 `claim_sha256` 仍对应分句后的原文。只有旧稿的程序缺证编号全部是可合并的行内标题时才按此原因返回 `retry_report_review`，不自动提交或跳过核验。

旧契约直接创建 run 的示例（所有 ID 为示意值；新契约见下方 1B 章节）：

```json
{
  "assistant_id": "research_agent_full",
  "input": {
    "research_id": "research-uuid",
    "turn_id": "turn-uuid",
    "messages": [{ "type": "human", "id": "turn-uuid", "content": "研究问题或澄清回答" }]
  },
  "metadata": {
    "atlas_research_id": "research-uuid",
    "atlas_turn_id": "turn-uuid"
  },
  "multitask_strategy": "reject",
  "if_not_exists": "reject",
  "durability": "sync",
  "stream_mode": ["custom"],
  "stream_resumable": true
}
```

澄清采用同一个 thread 的新 run、新 HumanMessage；不是 `Command(resume=...)`，因为现有 `clarify_with_user` 用 `goto=END` 等待回答。本轮请求不传模型 / Skills 覆盖参数。

`GET /atlas/config` 返回 `contract_version: 1`、`graph_id: research_agent_full`、`model_selection: server`、`skills_mode: auto`。支持研究员事件时另有 `research_events_version: 1`，客户端才在上述 POST 中增加 `stream_mode` 和 `stream_resumable`。旧服务没有此能力字段时继续使用检查点模式。

启用本地事件日志时另有 `research_event_replay_version: 1`。这是回放协议能力，不表示存储始终可写；读取失败会单独提示和重试。旧后端、旧配置快照未声明此能力时，仍可使用原生事件缓冲和检查点。

`models` 只包含 `role`、`model`、`provider`、`max_tokens`，来自已经构造的模型快照，不是重新猜测环境配置；模型未就绪返回 503。既不返回 API key，也不返回提供商 base URL。

## 图状态

| 字段                                   | 说明                                                                                                                 |
| -------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| `active_research_id`, `active_turn_id` | 当前检查点已接受并开始处理的研究 / 提交标识                                                                          |
| `research_status`                      | `running`、`awaiting_input`、`succeeded`、`failed`、`partial`                                                        |
| `research_phase`                       | `clarify`、`brief`、`research`、`writing`、`complete`                                                                |
| `effective_config`                     | 本次执行的实际模型及自动 Skills 配置快照                                                                             |
| `messages`                             | 本轮对话；最终报告是命名为 `final_report` 的 AIMessage                                                               |
| `research_brief`                       | 实际生成的研究简报                                                                                                   |
| `notes`, `raw_notes`                   | 有效研究笔记与原始材料；原始材料不进入前端本地存储                                                                   |
| `sources`                              | `{title, url, retrieval?}[]`，从实际工具证据提取并按 URL 去重；直接读取明确指定页面时 `retrieval` 为 `specified_url` |
| `supervisor_status`, `research_errors` | 研究子图完成情况与安全错误摘要 `{code, message, node}`                                                               |
| `final_report`, `report_research_id`   | 报告正文及归属研究                                                                                                   |
| `research_events`                      | 本次提交的安全研究员事件；研究子流程返回时写入父图检查点                                                             |

前端先核对 run 的 thread ID 和 metadata，再核对检查点的 active research / turn。LangGraph run 的 `pending/running` 表示执行中；`success` 仍要检查业务状态。原生 `error/timeout/interrupted` 优先于检查点中的旧状态，显示失败或带已有笔记的部分完成。

澄清问题返回后业务状态为 `awaiting_input`。只有业务状态为 `succeeded`、报告正文非空且归属正确，才能显示完整成功；`partial` 可以有带明确提示的报告，也可以只有已保留的研究笔记。缺少来源时标为部分完成，不能宣称报告完整。

工作台分别保留用于已发布报告来源标注的通过审核记录 `reportReview` 和最后审核结果 `reportReviewResult`。后者兼容 `completed/passed=false/issues` 及 `unavailable/error_type/diagnostics`，只从归属匹配且原生执行结束的检查点更新。本轮 `partial/writing` 的未通过结果显示具体问题；不可用结果显示“报告已生成，审核暂未完成”及预算、504或格式原因，不显示为事实审核不合格。恢复按钮仍依赖受理回执。新 run 正在执行、原生执行失败或研究归属不匹配时清除旧结果提示；旧客户端和缺少新字段的历史继续按原业务状态读取。

新研究进入 `prepare_research` 时用 `Overwrite` 清空带 reducer 的 `notes`、`raw_notes`、`supervisor_messages`，重置研究轮次、简报、报告、来源和错误。澄清续问保留同批次消息；新批次的模型上下文仅保留新的用户问题，旧报告只留在工作台历史中。对已结束的同一个 turn 重复执行，图入口直接结束，不再次调用模型。

`supervisor_tools` 只将有效 `ConductResearch` 结果用于最终笔记，排除思考工具及 `## 研究未完成` 标记。并行研究使用独立异常结果收集，保留成功的兄弟任务。缺少有效笔记时，仅在已确认压缩失败且写作预算内有非空来源原文时允许继续。有部分错误时报告标为部分完成。写作异常或空输出不会抹掉已有笔记。

共享 `structured_output_fallback.py` 及 Qwen `/no_think` 负载诊断保持原实现。原生 API 或提供商错误体不直接展示到前端；凭据、网关响应和原始工具跟踪不写入前端会话缓存。

## 研究员事件 · v1

完整图在 `supervisor_subgraph` 为本次研究建立独立记录器，通过 ContextVar 传入并行研究任务和同步工具线程。记录器同时调用 LangGraph 的 `get_stream_writer()` 和收集检查点记录；并行失败也保留已经发出的安全事件。该机制不向模型提示词或运行配置注入回调，不改变独立研究员图的评估输出。

原生 SSE 的事件名为 `custom`，`data` 是下列对象；SSE 自身的 `id` 是原生缓冲游标，与正文事件 UUID 分开：

```json
{
  "type": "atlas.research_event",
  "event": {
    "version": 1,
    "id": "0eeedc22-b9c8-41b4-80bd-967ad44e2c19",
    "research_id": "research-uuid",
    "turn_id": "turn-uuid",
    "sequence": 3,
    "at": "2026-10-10T15:00:00+00:00",
    "task_id": "35748ec4-cf1d-58d5-bcd7-184646efbdc9",
    "round": 1,
    "kind": "tool_started",
    "elapsed_ms": 1250,
    "tool": "tavily_search",
    "query": "Python 3.13 free threading documentation"
  }
}
```

- `research_id` / `turn_id` 必须与正在观察的 run 对应；客户端还限制所属 thread / run，不接受旧研究或旧澄清提交的事件。
- `id` 用于去重，`sequence` 是所属 run 的业务事件顺序；日志可用时，同 run 再次进入研究子流程沿用序号。它与原生 SSE 游标分开保存。`at` 为后端 UTC 时间，`elapsed_ms` 从该任务委派开始用单调时钟计量。
- `task_id` 由研究、提交、本次子流程调用、协调轮次与工具调用标识生成。每次实际委派展示独立节点，再次进入子流程不会覆盖先前任务。`round` 是协调器的决策轮次，包含未委派任务的决策，因此可跳号。
- 事件类型为 `delegated`、`model_started/finished/failed`、`tool_started/finished/failed`、`compression_started/finished/failed`、`completed`、`failed`。单个工具返回不代表研究员完成，SSE 结束也不代表研究成功。
- `delegated.topic` 保存实际任务；工具只允许公开搜索 `query` 或 Skills 名称。检索完成可带 `sources` / `source_count`，任务完成可带压缩笔记 `output`。不发送模型推理文本、Skills 正文、原始搜索正文、异常响应或凭据。任务 / 查询 / 笔记分别限 2000 / 1000 / 8000 字符，截断有明确标记；单事件最多附 50 个来源。
- 精确来源范围可增加 `source_audit` / `source_audit_count`。每项包含 URL、`decision`、`http_status` 和可选 `retrieval`（`search` 或 `specified_url`），最多保留 50 项并记录总数。范围外命中只属于审计，不进入 `sources` 或模型证据。直接读取只使用明确允许 URL，每一步重定向仍受范围限制。未知字段对旧客户端为可选扩展。

客户端首次用 `Last-Event-ID: -1` 读取当前 run 可用的缓冲，此后将已应用事件与 SSE 游标一起保存。刷新后使用同一作用域的已保存游标；缓冲游标被服务端拒绝时回退到 `-1`，业务日志回放独立继续。浏览器缓存扩展 `LiveResearch.events` 和可选 `eventRecovery`；旧会话缺少事件时默认为空，损坏的恢复位置单独丢弃，不丢弃对话。未知事件版本或无效自定义载荷不会阻止报告回读。

研究员事件更新节点和检查器，不修改业务成功状态。阶段、简报和报告继续以 run + checkpoint 回读为准；事件连接失败不会取消运行或 POST 重发。运行已结束却缺少任务终态时，节点显示“完成状态未确认”。

回执可附 `task_work`。键为任务 ID，`current` 对应 `event_run_id`，`previous` 是同一研究中该受理范围内的其余 run。两者各含 `elapsed_ms` 与 `search_count`。概览将历史统计与当前日志合并，检索工具的开始和结束事件计作一次，回放不重复计数。压缩连续两次确认循环后只拆分失败批次，恢复沿用已确认的批次和拆分计划。

节点概览的「已用时」支持悬停、聚焦或点击数值查看只读详情，展示已有总数、步骤与逻辑调用耗时、重试信息，以及可用的此前和当前执行统计。调用按 run 与 call 隔离，耗时来自最新事件中的累计 `elapsed_ms`，不累计各次请求事件；并行或嵌套分项不相加作为节点总数。缺少记录时明确提示，不新增接口或由浏览器推测时间。操作说明见[节点用时详情](node-timing.md)。

## 持久事件回放 · v1

请求必须带 `research_id`、`turn_id`，可选 `after`（已保存业务序号，默认 0）、`limit`（默认 50，范围 1–100）和 `journal_id`（上次回放的日志 UUID）。路径中的 thread / run 必须是 UUID；所有响应不缓存。该接口只读取安全事件，不调用图或模型，不修改原生 run。

| 返回字段                                                   | 含义                                                             |
| ---------------------------------------------------------- | ---------------------------------------------------------------- |
| `version`, `thread_id`, `run_id`, `research_id`, `turn_id` | 协议版本及完整归属；客户端全部校验                               |
| `status`                                                   | `ready` 可读取、`expired` 已过保留期、`missing` 无可读日志       |
| `journal_id`                                               | 此 run 日志的 UUID；没有日志时为 null                            |
| `events`                                                   | 按业务序号升序排列的安全事件                                     |
| `next_sequence`, `last_sequence`, `has_more`               | 本页恢复位置、服务端已知最高位置、是否还有后续页                 |
| `sealed`                                                   | 本次事件捕获已关闭；不等于任务或研究成功                         |
| `gap`, `reset`                                             | 已知记录缺口、客户端位置需要重置；不会用合成事件补齐             |
| `unconfirmed_before_sequence`                              | 此序号及以前属于旧捕获过程的任务，缺少终态时不能继续显示为执行中 |

`after` 超过服务端位置，或 `journal_id` 不同，返回 `reset: true` 并从头回放可用记录。写入失败可能使序号不连续或缺少末尾事件；服务端用 `gap` 和最高位置明确表示，最后一页不会无限回读。请求参数错误返回 400，归属或日志版本不兼容返回 409，暂时无法访问存储返回 503；日志关闭时为 404，不公开底层路径或异常正文。

`EventRecorder` 先过滤公开字段，再同步提交 SQLite 事务，最后发布 SSE。写入或观察者失败均不终止研究；写入失败只记录异常类型，并在后续写入、关闭记录或回读时显式反映缺口。完整子流程返回后仍把事件写入父检查点。只在原生 API 提供 thread / run 身份时启用日志，独立研究图和评估不需要配置存储。

本地默认文件为 `.langgraph_api/atlas-events.sqlite3`，可用后端 `ATLAS_EVENT_DB` 指定路径。使用 WAL 和 `synchronous=FULL`，同进程首次初始化串行化，避免并发研究竞争建库；后续事件由 SQLite 事务排序。保留期 `ATLAS_EVENT_RETENTION_DAYS` 默认 30，合法范围 1–3650，按最后写入时间计算。在开始捕获或回读时清理过期正文，再保留一个保留期的过期标记；此后返回 `missing`。`LANGGRAPH_DISABLE_FILE_PERSISTENCE=true` 且未显式配置 `ATLAS_EVENT_DB` 时不启用日志。

前端按后端地址、thread、research、turn、run 隔离恢复位置；只有事件与位置一起写入 `localStorage` 成功，才推进可持久化位置。保存失败时保留内存事件和未确认提示，稍后重新读取。每次最多读取四页，剩余内容后续补回；先核对原生 run / checkpoint，回放不会覆盖业务结果。日志接口暂时不可达或研究期间长期缺少日志时提示重试；过期、替换、已知缺口、终态缺失时显示记录不完整。

## 提交确认与执行恢复 · v1

`submission_recovery_version: 1` 只在锁定的 LangGraph 1.1.3、API 0.8.7、inmem runtime 0.28.1、checkpoint 4.1.0 且原生文件持久化启用时声明。`ATLAS_SUBMISSIONS_ENABLED=false` 可关闭能力。版本更新后默认关闭，先跑原生故障验收再调整 `atlas_runtime.py`；不要仅修改版本断言。普通非持久化替身和 1A 专项仍使用旧契约。终态回执的 `checkpoint_id` 来自可按原 ID 独立回读的已提交快照；运行中的最新视图可包含待提交写入，不单独作为完成依据。

初次提交先以原生 `POST /threads` 创建 UUID 会话，再调用受理接口。请求必须包含不可变内容与前一 turn，服务端不接受客户端模型参数、任意 checkpoint 或运行策略：

```json
{
  "research_id": "research-uuid",
  "text": "研究问题或澄清回答",
  "expected_turn_id": null
}
```

同 thread 的下一次提交将 `expected_turn_id` 设为上一 turn ID。服务端检查已有受理、执行状态和检查点；并发或过时的提交返回 409。相同 turn 和完全相同的内容返回原受理，相同 turn 搭配不同内容、研究归属或前一 turn 返回 409。澄清回答仍是新 turn；已完成研究不能再用原 research ID 发起新 turn。

SQLite 受理意图包含固定 run UUID，在创建原生 run 之前提交。原生线程信息先持久化，原生 run 受理完成后再持久化；分配 UUID 不代表模型已执行。图节点在外部调用前必须成功提交进程归属和节点输入摘要，并持久化原生检查点。重启后的旧执行不能直接重放原问题。对尚未开始的意图重试会完成原受理，使用同一个 run UUID，而不是再产生一个执行身份。

受理库默认 `.langgraph_api/atlas-submissions.sqlite3`，`ATLAS_SUBMISSION_DB` 可覆盖，空值沿用默认。使用 WAL、FULL 同步及事务。它保存提交原文、标识、不可变内容摘要、尝试历史和终态检查点位置，不保存凭据；不按事件日志的 30 天保留期清除。请一并备份受理库、原生 `.langgraph_api` 与事件库。文件删除、损坏或版本不一致时关闭恢复，不据此猜测请求未执行。

回执的 `version/thread_id/research_id/turn_id/attempt_id/run_id` 必须全部校验，`attempts` 按顺序列出 `{attempt_id, run_id, kind}`。`event_run_id` 指向实际检索事件所属运行；报告恢复不把旧事件归到新的写作 run。`run` 只包含安全的原生身份 / 状态 / 归属，客户端仍读取检查点判断业务结果。

| 回执状态      | 含义与入口                                                                       |
| ------------- | -------------------------------------------------------------------------------- |
| `accepted`    | 已记录原执行或恢复尝试，继续观察                                                 |
| `retryable`   | 有受理记录但没有节点执行证据，`retry_allowed` 允许使用原内容继续受理             |
| `completed`   | 此 turn 有归属正确的终态检查点；`checkpoint_id` 固定结果位置，不等于研究业务成功 |
| `interrupted` | 执行已结束或所属进程已退出；只在 `recovery.allowed` 为 true 时允许恢复           |
| `blocked`     | 会话、运行或可验证检查点缺失，保留成果，不自动重建                               |
| `rejected`    | 受理发生明确冲突，保留原输入                                                     |

查询一个尚无记录的提交返回 404 `submission_unknown`；若会话不存在则为 `thread_missing`。只有按新契约持久化的提交能利用前者安全重试，旧 metadata 查询没有这一保证。无效请求返回 400，冲突返回 409，存储或运行时暂不可用返回 503；异常正文不会进入前端。

确认 `completed` 前会持久化原生检查点并记录其位置。后续回读使用该 checkpoint，避免新 turn 的状态覆盖旧成果。重复提交已完成 turn 不新增 run；即使终态原生状态仍短暂是 `running`，归属正确的持久终态可以确认完成。业务 `awaiting_input`、`failed`、`partial` 也可能对应已完成的一次 turn，仍按原业务契约展示。

后端重启后，以下父节点可在核验原始受理记录和检查点后继续。

| 下一节点                  | 验证和重复调用范围                                                             |
| ------------------------- | ------------------------------------------------------------------------------ |
| `clarify_with_user`       | active IDs、阶段、原 run、节点输入摘要与实际模型标识一致；澄清模型可能再次调用 |
| `write_research_brief`    | 同上，保留已确认的澄清消息；简报模型可能再次调用                               |
| `final_report_generation` | 同上且具备有效笔记或满足压缩失败原文回退条件。已完成检索和压缩不重跑           |
| `supervisor_subgraph`     | 另需核对首轮持久委派输入和所属提交。复用已确认结果，跳过回执未知的任务         |

没有可验证委派记录的研究子流程不能续跑，也不能从任意内部工具继续。缺少输入摘要、多个下一节点、旧 / 不完整检查点、归属不匹配、模型标识改变或同进程尚不能证明停止时均拒绝恢复。原生异常正文不作为允许恢复的依据。

点击恢复后，浏览器先保存独立 attempt UUID 与下列请求，再提交。后端重新核对当前状态、原 run 与精确 checkpoint，退役旧进程的孤立 run，并以 `input: null` 创建新 run；不重新发送 HumanMessage。

```json
{
  "research_id": "research-uuid",
  "parent_run_id": "interrupted-run-uuid",
  "checkpoint_id": "verified-checkpoint-uuid"
}
```

恢复响应丢失、恢复受理中再次退出时沿用原 attempt；不同恢复操作不能重复消费同一过时的父 run。当前模型节点的内部重试策略保持原样，不承诺任意崩溃下外部请求只发生一次。恢复观察不会增加 run；恢复执行会新增一个明确归属的 run，验收需分别统计。

## 恢复保证与边界

正常状态每 2 秒回读，连接失败使用带少量抖动、最高 30 秒的退避；SSE、状态回读、事件回放分别管理。刷新、切换会话、窗口重新聚焦或网络恢复时也会对账，同一 run 在当前页面只有一个 SSE 观察连接。后台真实研究可在用户查看另一会话或演示时继续完成并接收事件。旧图保留四个主阶段；发布流程按固定定义展示父节点，研究员节点均由实际委派动态加入。

## 发布流程执行（M3）

`workflow_execution_version: 1` 与 `workflow_events_version: 1` 表示生产工厂及父事件能力，独立于编辑能力。后端须注册 `research_workflow: deep_research.workflow_runtime:graph` 并具备兼容实现；同名测试图不构成能力。

研究受理体可增加 `workflow_ref: {workflow_id, revision_id}`。省略或 `null` 在摘要前移除。成功回执另含 `workflow_binding`，匹配所选文档的流程、修订、摘要、兼容版本及 thread。新空 thread 可绑定未归档发布版；既有绑定固定不变，省略引用从受理库解析。不同显式版本返回 `workflow_binding_conflict`，旧图历史返回 `legacy_workflow_locked`。归档不使既有受支持绑定失效；旧后端不能以默认图替代选定流程。

原修订、thread 绑定及逐提交副本、有效配置、原请求摘要和固定 run UUID 在同一受理 SQLite 事务固定。模型／Skills 内容仍在独立配置库预先归档。原生 thread 先刷盘，run 后创建，恢复使用精确 checkpoint 和 `input: null`，并核对原修订与上述父节点恢复条件。

`atlas.workflow_event` 是 `WorkflowNodeEvent`，与动态研究员事件分开。只读分页入口为 `GET /atlas/threads/{thread_id}/runs/{run_id}/workflow-events`，必需 query 为 `research_id/turn_id/attempt_id`，可选 `after=0/limit=50/journal_id`，最多 100 条。

分页沿用 `status/journal_id/events/next_sequence/last_sequence/has_more/sealed/gap/reset/unconfirmed_before_sequence`，另含 `attempt_id/workflow_ref/semantic_hash`。每个 attempt 的 run 从 1 连续计数，事件先落受理库再投递。前端核对归属、节点类型、UUID 和连续序号；旧进程未完成节点不会继续显示为运行中，`sealed` 不等于业务成功。

M3 原生测试须显式设置 `ATLAS_WORKFLOW_M3_API=1`；浏览器测试代理 `ATLAS_BACKEND_URL` 与 `ATLAS_WORKFLOW_M3_PORT` 一致。入口、完整命令与实测边界见 [M3 记录](../../docs/graph-canvas-editor-m3-results.md)。

旧版 `atlas-workspace:v1` 数据保持兼容；没有 `source` 的旧会话按模拟数据解释。新真实会话单独存储 `live` 映射和报告缓存。较大本地记录以 `storageFormat: lz-utf16-v1` 与 `data` 字段无损保存完整 JSON，读取时解压再校验，较小记录保持原格式。容量不足与存储不可用分别提示，点击「重新保存」只保存当前内容，不提交或恢复研究。所有提交、恢复与回放位置仍先确认保存结果；失败不清理历史、不推进持久位置。旧前端不支持压缩 envelope，回滚前需成功恢复原 JSON 格式。

服务端会话不存在、接口不可达或提交结果不明时保留本地内容并停止新提交，不自动创建替代 thread。清除浏览器存储后，本轮没有按账号重新发现远端会话的功能。

最近对话支持右键「删除」本地会话及其全部缓存，保存成功后从列表移除。删除非当前会话保留当前选择与草稿；删除当前会话选择列表首项，删除最后一条创建空白真实研究。保存失败保持原会话并提示错误，恢复存储后可再次删除。操作不调用服务端删除、取消或受理接口，服务端 thread、检查点与运行仍保留；已删除本地会话的迟到更新会被忽略。实录的临时会话不提供删除，实录期间删除本地会话会退出播放并持久保存结果。

本次依据锁定的 LangGraph 1.1.3、API 0.8.7、inmem runtime 0.28.1、CLI 0.4.26 验证。开发运行时的 SSE `message_stores` 位于进程内存，重启会丢失；原生持久化还存在约 10 秒的后台刷盘边界。新增日志保证已提交事件可以在父研究节点返回前、进程停止后从同一数据库补回，不依赖这两个边界。

1A 保证观察与记录恢复；事件日志不会自行恢复执行。1B 受理回执识别旧进程，根据上述验证结果提供恢复操作，不能仅信任原生 `running` 状态。日志中的未确认任务仍显示“完成状态未确认”；无法续跑时保留本地、检查点和后续回放中已确认的笔记、来源与报告。日志文件丢失、保留期已过、从未成功提交的事件不保证补回。

本实现面向单进程本地开发服务；SQLite 文件和进程身份不是多实例部署的共享执行协调协议。未纳入恢复白名单的节点、跨设备会话发现和多用户权限仍属后续范围。

## 原生 API 的可复现替身验证

普通 `npm test` 使用 HTTP 替身和演示数据，不调用真实模型。要同时验证原生 LangGraph API、真实图节点及浏览器，在根目录启动专用测试服务：

```powershell
$env:PYTHONUTF8 = '1'
uv run --locked --extra dev python tests/atlas_fixture_server.py --port 2025
```

启动器读取 `tests/atlas-langgraph.json`，不加载生产 `.env`，模型和搜索是 `tests/atlas_fixture_graph.py` 的确定性替身。它先设置环境，再调用同版本原生服务入口 `run_server(disable_persistence=True)`，自动创建 `.local/atlas-api-fixture/case-*` 工作目录，拒绝占用中的端口。测试在提交前核对服务标识、原生持久化关闭和事件日志关闭。在另一终端启动专用前端（Windows 下显式保留此服务，避免测试器结束时 npm 子进程影响清理）：

```powershell
cd frontend
$env:ATLAS_BACKEND_URL = 'http://127.0.0.1:2025'
npm run dev -- --port 5175 --strictPort
```

再在前端目录运行：

```powershell
$env:ATLAS_TEST_PORT = '5175'
$env:ATLAS_API_FIXTURE = '1'
npm test -- tests/live-api.spec.ts --workers=1 --output test-results/native-fixture
```

该验收同时检查事件记录和原生 SSE 缓冲一致、研究员完成状态、检查点的研究 / 提交 / 报告归属，以及服务端实际只有两个 run；不会只统计浏览器 POST 数。

### 强制停止与重启验收

在前端目录运行独立验收（以下端口需空闲）：

```powershell
$env:ATLAS_TEST_PORT = '5176'
$env:ATLAS_BACKEND_URL = 'http://127.0.0.1:2026'
$env:ATLAS_RECOVERY_API = '1'
$env:ATLAS_RECOVERY_PORT = '2026'
npm test -- tests/recovery-api.spec.ts --workers=1 --output test-results/recovery-native
```

`recovery-api.spec.ts` 为每次测试在 `.local/atlas-recovery-api/case-*` 建立独立配置、数据库和原生持久化目录；使用模型 / 搜索替身，拒绝复用已占用的后端端口，并在提交前核对专属服务标识和前端代理。它在检索工具内部阻塞，确认父检查点尚无事件、浏览器也未收到事件，再停止专用后端、重启同一目录，只开放日志回放。测试核对事件 UUID 全部恢复、旧任务完成状态未确认、无虚构报告，服务端仍只有两次 run，最后停止该测试进程。

该用例等待原生运行元数据独立刷盘后再停止，以便核对两次 run；事件日志已在等待前提交。它不证明提交应答丢失时的幂等受理或执行自动续跑。`test_event_journal.py` 另以直接退出子进程验证不依赖最后检查点或 finalizer 的事件落盘。

### 1B 受理与执行故障验收

由 Playwright 为本轮启动专用前端，不复用未知服务。端口占用时成对换为空闲端口；不要停止正常服务。先执行 A0 的受控代理负例，再运行需要的原生用例：

```powershell
cd frontend
node --experimental-strip-types --test tests/isolationProxy.node.test.mjs
$env:ATLAS_TEST_PORT = '5177'
$env:ATLAS_SUBMISSION_API = '1'
$env:ATLAS_SUBMISSION_PORT = '2027'
$env:ATLAS_BACKEND_URL = 'http://127.0.0.1:2027'
npm.cmd test -- tests/submission-api.spec.ts --workers=1 --grep '需要验证的用例' --output test-results/submission-native
```

测试器通过 `tests/atlas_submission_server.py` 启动实际原生服务，每个用例使用系统临时目录下新建的 `atlas-submission-*` 独立目录，明确启用持久化。启动器先剔除继承的供应商凭据、代理、追踪与存储配置，禁用 dotenv，将受理、配置、事件、报告事件、原生检查点及调用计数固定到本目录。原生前端显式使用 `envDir: false`，关闭 Vite 自定义配置返回后的自动环境文件加载，只采用本轮进程参数。网络审计在 DNS 或连接前拒绝外网和未登记本地目标；独立 Worker 只可访问本轮明确注册的本地替身端口。

公共入口在首次业务写入前分别读取直连 `/atlas-fixture/identity` 和页面真实使用的 `/api/atlas-fixture/identity`，要求 `fixture_id`、当前 `instance_id`、`storage_id` 一致，且替身、受理契约、隔离存储、外发阻断与追踪关闭均可信。Vite 只代理启动参数的固定目标，通过本轮私有启动令牌激活当前实例；页面不能改变目标或声明测试权限。每次代理调用复验实例，每次后端写入再校验实例头。代理 404、身份缺失、错接、检查后切换或重启未接管均在受理、恢复及模型外发前拒绝。重启由同一用例重新核对并显式激活，其他用例不得接管记录。

身份暂时无法读取时拒绝当次请求，后续仍须重新验证原实例。确证实例或存储变化时撤销激活，只有测试器通过私有启动令牌明确接管才能恢复。短暂失联不能使同一可信实例永久不可回读，也不能放开未经确认的请求。

浏览器的正常页面通信只连接本轮回环服务。浏览器背景 HTTP 代理也固定为本轮前端，它拒绝绝对外部目标和 CONNECT；页面上下文拒绝其它来源的请求，避免继承个人代理或向外网发起隐式访问。仅关闭后台功能或设置 `NO_PROXY` 不能替代这个连接边界。

替身模型 / 工具调用计数先同步提交 SQLite。测试在指定受理 / 模型 / 工具内部立即强制退出，不等待十秒后台刷盘。`native-evidence.json` 记录直连及实际代理的身份核对、替身计数、实例变化和真实外发零值；意外被阻断的连接也使正例失败，不能把缺少替身的路径记作通过。失败目录保留供复核，结束只释放本次创建的进程，浏览器历史由新上下文隔离。

旧 `report native:` 兼容组明确使用未协商报告策略 2 的旧读者和原无预算配置，保留原断言；新版 H3/H4 使用新策略及标准预算独立验收。旧完整生成流若在进程终止前已连续保存正文片段，服务端在受理合法恢复、确认原生运行已中断和精确归属后，将未完成的旧发送结算为 `interrupted_report_stream`，保留已发送次数及未知用量。没有收到正文、存在完整稿、归属或存档不可信以及策略 2 的发送均不走该旧协议对账，不重发未知请求。

研究原因与引用分配的 S 串联组使用同一 1B 专用隔离环境，模型、搜索和页面均为可计数的本地替身。从浏览器确认新范围开始，经真实研究图结算、父图检查点及 GET 二次公开，再显式修订一次、切稿、导出及重启回读。它包含重要意见保留父稿、合格无重要问题稿提升以及同稿零复查三个对照，分别使用软件与场馆主题；不在浏览器预填最终原因或报告权限。保持上方环境变量，在仓库根目录执行：

```powershell
npm.cmd --prefix frontend test -- tests/submission-api.spec.ts --workers=1 --grep gaps --output=test-results/gaps-native --reporter=list
```

用例每次创建自己的临时库并核对直连与真实代理身份，结束只停止自己创建的进程。`gaps-S-acceptance` 与 `native-evidence.json` 留存实际模型消息摘要、原文关键片段断言、材料区间和身份、调用计数、两次公开结果及真实外发零值。读取操作不新增模型、搜索或业务 POST；测试框架的重放请求单独标记，不混作用户只读操作。完整证据、界面截图及合成数据与历史统计的差异见本变更验收记录。

8 项覆盖：响应丢失及完成 turn 重复请求 / 并发冲突；原生创建前与创建后但确认前退出；澄清、简报、写作中退出并从检查点继续；研究工具中退出与服务端会话丢失；恢复受理中再次退出。写作用例同时通过 Chrome 点击恢复、丢失恢复响应、刷新和窄屏截图。每项结束停止自己的进程，`native-evidence.json` 保存进程身份与调用数，原生 run 列表另在断言中核对。用例中的直接完整首问加一次恢复为 **2 个 run**，不要与“先澄清一次再回答”的普通两次提交混为一谈。

当前 CLI 0.4.26 / API 0.8.7 会覆盖 `LANGGRAPH_DISABLE_FILE_PERSISTENCE`，其配置校验又会过滤顶层 `disable_persistence`。因此旧命令仅在 `env` 中设为 true，不能证明已关闭持久化。普通替身使用上述专用启动器，提前设置环境并直接传入原生服务参数；恢复用例明确启用持久化、提前注入环境且使用独立目录。不要用正常开发数据目录进行强制停止验收。

真实模型联调使用正常后端与前端，清除 `ATLAS_API_FIXTURE`，显式设置 `$env:ATLAS_LIVE = '1'` 和 `$env:NO_PROXY = '*'` 再运行 `tests/live-api.spec.ts`。此模式调用模型和 Tavily，产生真实费用；测试要求完成澄清、补充回答、报告与来源，并在刷新后仍只有两次运行提交。历史 GLM 简报失败、Kimi 中断与部分写作恢复均保留。2026-10-15 新隔离 Kimi 全流程已通过真实 Skills 加载、来源范围、完整首段、固定检查点和刷新零新增执行的机械检查；原生报告仍有事实限定遗漏，独立修订另行通过内容审查，未替换原生报告。详见 [最新记录](verification.md)；不能将单步成功、原生 run 成功或离线回放画面记为所有事实要求通过。

真实模式当前使用 **600 秒**澄清观察窗口，单测试整体最多 **1800 秒（30 分钟）**。第二次提交后的终态等待取整体剩余时间并预留 **30 秒**回读，替代此前固定的 1140 秒阶段窗口；Kimi 旧用例仍按当时的 1140 秒超时如实记录，不回写成新预算已通过。这些是浏览器观察期限，不会增加 SDK / helper / 节点的有限重试次数，也不会在观察失败时重新提交问题。替身模式仍使用原 180 / 660 / 900 秒预算。真实复测应显式设置测试级 `retries: 0`，为专属后端设置清理期限，结束前先回读受理回执及所属终态检查点；超时只能记为未完成，不能用原生 run 的 `success` 推断报告交付。

离线实录通过 `recordings.json` 保存公开配置、安全对话、笔记、来源、研究事件和客户端请求计数。界面以独立内存会话分章节展示，不调用提交、恢复或事件回放 API，也不宣称补齐服务器历史。最后的 `running` 是中断前快照，显示为记录中断而不改写业务状态。详见 [实录约定](recorded-runs.md)。

## Graph 流程管理（M2）

`/atlas/config` 仅在流程存储检查通过后提供可选 `workflow_editor_version: 1`。编辑入口和请求客户端分别为 `components/workflow/` 与 `api/workflows.ts`，管理数据使用 `workflowSchema.ts`，不复用研究运行的 `NodeDetail` 作为执行定义。

管理路径为 `/atlas/workflow-node-types`、`/atlas/workflows`，及单流程的 `/summary`、`/draft`、`/validate`、`/publish`、`/revisions`、`/revisions/{revision_id}`、`/archive`。请求／响应、分页、并发、幂等与大小限制以 [v1 契约](../../docs/graph-canvas-editor-contract.md)第 4 节和 [机器 Schema](../../docs/contracts/workflow-v1.schema.json)为准。归档不删除历史引用，导入只接受文档内容。

生产发布上下文在 M3 接入前，`validate`／`publish` 返回 503 `workflow_runtime_unavailable`；M2 不声明 `workflow_execution_version` 或 `workflow_events_version`，不提交 `workflow_ref`，也不向内置图回退执行所选流程。测试专用的 `PublicationContext` 只用于管理事务与 UI 验收，不是生产实现。既有 submissions、事件、配置快照与恢复摘要保持原语义。
