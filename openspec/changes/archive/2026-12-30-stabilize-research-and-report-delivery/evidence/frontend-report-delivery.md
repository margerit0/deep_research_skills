# 工作台报告交付定向证据

日期：2026-12-30。范围：任务 4.3 的前端实现、任务 2.2 的公开任务回执展示及直接关联回归。此记录证明合成数据、浏览器 mock、真实本地任务账本的公共读取和前端类型行为，不替代任务 4.4 的真实本地后端 H3/H4 受理、写作、复查及重启证据。

## 隔离与输入

- 所有本记录的 Playwright 命令设置 `ATLAS_TEST_PORT=5189`、`ATLAS_BACKEND_URL=http://127.0.0.1:1`，清除进程内的 `ATLAS_SUBMISSION_API`。Vite 使用独立端口和 `strictPort`，未复用开发服务。
- 每次浏览器用例使用独立 Playwright 上下文。业务 API 由 `fakeLangGraph` 或定向的受理 mock 返回；新增浏览器用例拒绝非本地页面请求。没有启动原生后端、正常研究或付费模型，没有读取个人研究库。
- 主回归输出为 `frontend/test-results/stabilize-ui`；报告动作补充回归为 `frontend/test-results/stabilize-ui-version-actions`。本组没有运行 `submission-api.spec.ts` 或无关全量测试。
- 新文件使用重新计算 SHA 的合成场馆报告，覆盖 H4 等价的两条重要、一条一般、一条建议，以及陌生主题 N 的分类意见、两份不同稿件与相同稿件多次审阅。H1 的原严格 107 项、94 已核验、13 待核实及缺失明细沿用原回归，没有补造第 77 项原因。

## 修复前的失败与定位

| 检查                                           | 实际失败                                                                                                                                                           | 修复                                                                                                                                                       |
| ---------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 首次 `npm.cmd --prefix frontend run typecheck` | `LiveReport`、`reportDelivery`、`reportVersions` 的轻量损坏回退缺少可读的可选元数据；`ReportReviewNotice` 将轻量完成结果传给需要严格 `source_support` 的已通过分支 | 保持结果类型边界，轻量数据不承担严格证明；栏目依据当前已确认稿展示，严格失败分支明确检查 `passed === false`                                                |
| 新数据反例第一轮，11 项                        | 6 失败、5 通过：独立四态摘要被旧轻量意见覆盖；旧 `revision_advice.action=none` 仍成为建议；只有旧成功字段的策略 2 稿件未标为审阅不可用                             | 从可信策略及稿件归属读取独立摘要，再适配原轻量记录。损坏或缺失结果保持不可用；轻量稿不返回旧逐项修订建议                                                   |
| 新 UI 第一轮，12 项                            | 11 通过，1 失败：测试定位器同时匹配审阅标签与独立研究范围标签                                                                                                      | 定位器收窄到 `data-verification-state=reviewed`，保留范围限制的原断言                                                                                      |
| 扩展新回归，29 项                              | 28 通过，1 失败：新的活动夹具误带 `attempt_id`、`writing_attempt_id` 和 `report_sha256`，公共活动 `strictObject` 正确拒绝                                          | 仅在夹具移除这三个非协议字段。业务校验及旧断言保留                                                                                                         |
| 追加旧版本动作回归，9 项                       | 8 通过，1 失败：新 `unavailable` 回执没有 `review_history` 时，合并沿用旧历史末项，栏目仍显示旧的 68/18 和有待核实内容                                             | 合并时把当前权威结果加入本稿历史；存在无效结果槽时保留无效槽。原核验暂未完成、数量未确认及非零推导断言保留并复跑                                           |
| 旧原生 after-write-restart 的跨组反馈          | 后端已通过且默认指向新稿，页面仍读旧稿。自动阅读保存 `selectedReportSha256`，显式恢复中再次锁回父稿                                                                | 恢复入口由其负责代理在明确受理报告操作时清除阅读选择；`LiveReport` 不在 `running` 中自动锁稿。被动刷新及用户切稿继续保留阅读选择。真实原生复跑由隔离组记录 |
| 旧原生流恢复的跨组反馈                         | 浏览器最后仍读取 `accepted`，完整版本及结束事件已让卡片出现；原断言随后检查本地 `.report` 仍为空。后端写作 2 次、搜索与压缩各 1 次，恢复本身已正确完成             | 原受管严格路径的本次完整稿统一等待可信终态回读；连续草稿、其他运行的父稿与策略 2 完整稿仍可读，不用版本正文填造旧 `.report`                                |
| H3 新原生修订的跨组反馈                        | 服务端只有 2 个正文 SHA，页面因同稿的新写作身份再追加结束事件而显示 3 版                                                                                           | 完整报告追加按 SHA 唯一去重，归属与正文校验仍先执行，审阅尝试保留在本稿历史                                                                                |

## 实现结果

- 每稿保留 `report_review_summary` 的版本 2、正文 SHA、写作与审阅身份及四态；展示五类问题和三级意见、问题、建议及可用的文字位置。已有独立摘要缺失或空白的审阅身份不得退回旧成功字段。原始旧轻量记录缺少审阅身份时继续按可信写作身份、正文 SHA 和 `light_issues` 兼容阅读。
- 轻量 `passed`、正式字段、`verification_passed` 和旧 `none` 没有严格发布或动作决定权。缺失列表、损坏项、错稿、错写作身份、无效末次历史均保持审阅不可用。严格稿保持原通过、分区、逐项证明、定位和风险提示。
- 同稿新审阅按独立尝试更新；重复回读不新增历史尝试。其他正文、研究或运行的意见不进入所选稿。缺失远端正文保留可验证的本地副本。
- 新稿有重要意见、复查不可用或来源归属风险时保留可验证父稿；合法无风险新稿可成为默认。当前阅读、默认和可操作稿分别处理，不改写服务端授权。
- 轻量卡片显示父稿与复查结果，屏蔽旧逐项复用或解决数量。独立审阅与严格核验按各稿展示，活动 `light_review` 使用整体审阅标签，不展示 0/0 断言进度。
- 复制和下载使用相同完整 Markdown、当前稿审阅提示和独立研究限制，原文与 SHA 不变。320/1440 宽度、深色外观、键盘版本选择与详情展开、刷新后的明确阅读选择均由新增浏览器用例核对。
- 原受管严格路径中，当前 `accepted` 运行及尝试的完整卡片在账本、最终字段和结束事件三个入口统一等待终态；经典旧路径、原稿与轻量提前交付保持可读。同 SHA 的不同写作身份或多个结束流只计一版。
- 现代报告操作以回执 `report_policy_version=2` 展示“重新审阅”和“补充证据并审阅”。文案明确同稿一次独立审阅、一次整稿写作且只复查不同稿、指定合规页面的读取，以及对应按本轮配置计费。历史严格按钮和费用说明保留原文。

## 实际命令与结果

在仓库根目录的 PowerShell 进程中，测试环境设置为：

```powershell
$env:ATLAS_TEST_PORT = '5189'
$env:ATLAS_BACKEND_URL = 'http://127.0.0.1:1'
Remove-Item Env:ATLAS_SUBMISSION_API -ErrorAction SilentlyContinue
```

主回归：

```powershell
npm.cmd --prefix frontend test -- tests/evidence-control-protocol.spec.ts tests/report-delivery.spec.ts tests/live-report.spec.ts tests/report-review-recovery.spec.ts tests/stabilize-report-delivery.spec.ts tests/report-version-recovery.spec.ts tests/activity-events.spec.ts --output=test-results/stabilize-ui --reporter=list
```

结果：186/186 通过，2.5 分钟，无跳过。指定的四份旧回归 93/93，新文件 33/33，直接关联的旧版本与活动回归 60/60。没有删除、跳过或放宽旧业务断言。

报告动作补充回归：

```powershell
npm.cmd --prefix frontend test -- tests/live-submissions.spec.ts --grep '^versions:' --output=test-results/stabilize-ui-version-actions --reporter=list
```

首次结果 8/9 通过，缺失历史的新不可用结果被旧历史覆盖，已定位修复。原显式恢复用例保留 payload 和运行计数断言，追加受理后清除阅读选择、刷新不再次锁父稿及恢复请求仍为一次的检查，新增断言首次即通过。

修复后同时复核旧版本、报告动作与新轻量稿：

```powershell
npm.cmd --prefix frontend test -- tests/live-submissions.spec.ts tests/report-version-recovery.spec.ts tests/stabilize-report-delivery.spec.ts --grep '(versions:|version recovery:|version review boundary:|stabilize)' --output=test-results/stabilize-ui-version-actions --reporter=list
```

结果：97/97 通过，51.5 秒。包括报告动作 9/9、旧版本归属 55/55、新文件 33/33；没有跳过。与主回归去重后共有 195 个已通过的定向用例，重复验证不另计新增数量。

最后一次版本合并修复后，再次验证公开协议：

```powershell
npm.cmd --prefix frontend test -- tests/evidence-control-protocol.spec.ts --output=test-results/stabilize-ui-protocol-final --reporter=list
```

结果：10/10 通过，4.6 秒。

### 原生反馈修复后的展示边界与旧恢复

先增加旧受管三个完整稿入口与同 SHA 不同写作身份的五项断言，运行：

```powershell
npm.cmd --prefix frontend test -- tests/stabilize-report-delivery.spec.ts --grep 'managed strict|same SHA' --output=test-results/stabilize-boundary-before
```

修复前五项全部失败：三个入口均返回了不应提前进入完整卡片的本次稿；账本加结束事件及两个结束尝试均返回两份相同 SHA。失败上下文和 trace 留在上述独立输出目录，未改旧断言或加等待。

修复后运行：

```powershell
npm.cmd --prefix frontend test -- tests/stabilize-report-delivery.spec.ts tests/live-recovery.spec.ts --output=test-results/stabilize-boundary-and-recovery
```

结果：61/61 通过，54.6 秒，无跳过。新文件 44/44（原 33 项及 11 项新增边界和费用说明），`live-recovery.spec.ts` 全部 17/17。新旧恢复检查覆盖重载、过期游标、存储失败、缺失或损坏日志、错误归属及 320/390/1440px 未确认任务；新入口反例恢复为通过，并核对策略 2、原配置下的真实轻量记录、经典严格路径和父稿的可读性。类型检查通过。已通知隔离组在此稳定业务代码上复跑十个旧原生用例。

### T16 实际任务账本与公开回执展示

本组未启动原生服务或真实研究。`tests/conftest.py` 在采集导入前替换凭据、存储并安装外发保护。新增测试使用临时 SQLite `SubmissionJournal` 与实际 `ResearchTasks.save_decision/reject_pending/claim/finish/snapshot` 保存五个拒绝计划和四个派发任务，再调用真实 `submission_api.receipt`。原生运行与检查点仅提供只读本地替身，权限由公共读取自然返回 `allowed=false`。

```powershell
$env:STABILIZE_T16_EVIDENCE = 'D:\deep_research_public_preview\openspec\changes\stabilize-research-and-report-delivery\evidence\t16-public-task-receipts.json'
uv run --locked --extra dev pytest tests/test_stabilize_public_task_receipt.py
```

结果：1/1 通过，3.67 秒。一个用例逐项覆盖四成、三成加实际失败、三成加未知回执、三成加等待补答；每组公共回执只有四个实际任务，拒绝计划的五个 ID 均未出现，原受理尝试与运行不变。生成的可提交 JSON 保留真实公共输出、合成来源说明和隔离计数：外发、被阻断连接及正常库访问尝试均为零。

```powershell
npm.cmd --prefix frontend test -- tests/stabilize-report-delivery.spec.ts --grep 'stabilize public receipt UI' --output=test-results/stabilize-t16-public-receipt
```

结果：4/4 通过，32.7 秒。前端直接解析该实际公共 JSON，经过 `submissionReceiptSchema`、`applyReceipt`、本地序列化、mock GET、真实工作台任务列表与运行图，再刷新和重载。每组只显示四个任务；四成组零失败，真实失败只显示一个失败，未知与补答各保持自身状态。拒绝计划不生成节点、错误或改派，浏览器 POST 与新提交均为零。新增后的类型检查再次通过。

当时原 195 个通过用例独立保留，上述新增共 32 个唯一前端用例（新文件新增 15 个、旧 `live-recovery` 新纳入 17 个），44 项中复跑的原 33 项不另计；本地任务账本 pytest 的 1 个用例不混入前端数量。后续同稿阅读用例使新文件达到 49 项，最终新增计数见下节。

### 当前业务代码上的指定旧回归复核

原受管展示边界、同 SHA 去重和现代费用说明稳定后，再运行：

```powershell
$env:PLAYWRIGHT_JSON_OUTPUT_FILE = 'test-results/stabilize-legacy-final/results.json'
npm.cmd --prefix frontend test -- tests/evidence-control-protocol.spec.ts tests/report-delivery.spec.ts tests/live-report.spec.ts tests/report-review-recovery.spec.ts tests/report-version-recovery.spec.ts tests/activity-events.spec.ts --output=test-results/stabilize-legacy-final --reporter=list,json
```

结果：153/153 通过，3.0 分钟，无跳过或删除断言。其中任务 4.3 明确指定的四文件 93/93，直接版本与活动回归 60/60。JSON 结果保存在独立输出目录，复跑数量不新增到 195 基线或新增 32 项中。

### 同稿身份回读的阅读状态

H3 最终原生反馈另发现：同一正文的写作身份更新后，已经展开的全文又折叠，隐藏了测试所需的正文标记。新增一条直接 UI 断言，先核对真实本地缓存已经换成新 writer，再核对全文与审阅详情保持展开；最后明确切换不同 SHA，要求新稿恢复折叠。

最初新增测试误用全文按钮的精确名称，未包含按钮里的剩余章节提示，定位超时；仅修正新定位器为名称前缀，不计为业务缺陷。随后在旧 key 上真实复现 `data-collapsed` 从 `false` 变 `true`，用例 9.3 秒失败，trace 留在 `frontend/test-results/stabilize-reading-before-owner`。单改卡片 key 为 SHA 后仍失败，8.7 秒，trace 留在 `stabilize-reading-sha-key`：`useReportDelivery.retained` 仍要求 writer 不变，异步回读前卸载卡片。

最终按可信完整稿 SHA 固定卡片，并在同 SHA、相同正文且版本归属可由本研究的 turn 或已受理 attempts 验证时同步保留阅读。身份变化重新绑定当前版本，清除旧 `published` 与证明，并重新选择本稿审阅；没有调整动作权限或完整稿 SHA/归属检查。

```powershell
npm.cmd --prefix frontend test -- tests/stabilize-report-delivery.spec.ts --grep 'same-SHA owner refresh' --output=test-results/stabilize-reading-final --reporter=list
```

结果：1/1 通过，5.4 秒；新 writer 的同稿全文与审阅详情保持展开，切换不同 SHA 正确折叠，新提交与运行计数仍为一次。类型检查再次通过。此用例使新文件达到 49 项，新增唯一前端用例为 33 项（本文件新增 16 项及 `live-recovery` 新纳入 17 项），195 基线继续独立记录。业务代码已向隔离组释放，原生最终复跑与后续 mock 定向组互不修改源代码。

### 过时的自动阅读选择与最终动作回归

随后执行报告阅读、旧版本边界、旧浏览器动作及新文件，共 142 项：

```powershell
$env:PLAYWRIGHT_JSON_OUTPUT_FILE = 'test-results/stabilize-reading-and-actions/results.json'
npm.cmd --prefix frontend test -- tests/stabilize-report-delivery.spec.ts tests/report-version-recovery.spec.ts tests/live-submissions.spec.ts tests/report-delivery.spec.ts --grep '(stabilize|version recovery:|version review boundary:|version review boundary browser:|versions|delivery:|annotations:)' --output=test-results/stabilize-reading-and-actions --reporter=list,json
```

首次结果：141 通过、1 失败，174.16 秒。失败为保留的旧 `latest same-owner audit overrides an older archived approval`，发生在 helper 的首次同稿 `unavailable` 回读；页面回到更早父稿的 66/20，尚未执行测试自身的远端历史覆盖。失败 screenshot/trace 留在独立目录。其余新文件 49/49、数据版本 55/55、报告阅读 9/9、旧浏览器版本动作 28/29 均通过。

定位期间隔离组正在运行旧九个原生用例及 C10，共享业务源码保持冻结。使用临时前端副本和 mock 端口 5189 做只读状态定位，未改共享旧断言。确认已受理报告操作会清阅读选择，随后旧 render 的自动保存回调可能在运行身份变化后把父稿 SHA 写入当前研究。最终在自动保存时携带显示中的运行及默认 SHA，reducer 对当前状态核对：执行中、已有明确选择、运行变化或默认变化时拒绝过时的自动选择；手动选择保持原接口。`LiveReport` 还确认候选稿正是当前阅读默认后才自动保存。

在旧原生整组 10/10 完成释放源码后落该最小补丁，再运行两个相关旧断言各三次：

```powershell
npm.cmd --prefix frontend test -- tests/live-submissions.spec.ts --grep '(newest same-SHA review survives|latest same-owner audit overrides)' --repeat-each=3 --output=test-results/stabilize-automatic-reading --reporter=list
```

结果：6/6 通过，25.5 秒，两个唯一用例不按重复次数增加计数。再次执行相同 142 项至 `stabilize-reading-and-actions-final`：141 通过、1 失败，123.80 秒，原同稿审阅失败已通过。唯一失败为 `backend preferred-version update keeps the manuscript already being read` 首次页面启动后的 textbox 定位 30 秒超时，尚未提交或进入报告业务，截图为空页面。新文件 49/49、数据版本 55/55、报告阅读 9/9、旧浏览器版本动作 28/29；旧业务断言没有删改或放宽。类型检查和本分工 Prettier 检查通过，已对该启动失败与关键阅读范围定向复核。

隔离组在无浏览器运行的安全窗口补上 Vite 原生模式 `envDir:false`，避免 Vite 自身自动读取前端 `.env`；普通 mock 模式保留原配置。本组未修改该配置，随后运行：

```powershell
$env:PLAYWRIGHT_JSON_OUTPUT_FILE = 'test-results/stabilize-reading-recheck/results.json'
npm.cmd --prefix frontend test -- tests/stabilize-report-delivery.spec.ts tests/live-submissions.spec.ts --grep '(backend preferred-version update keeps|latest same-owner audit overrides|newest same-SHA review survives|same-SHA owner refresh|selected-version advice|explicit recovery submits)' --output=test-results/stabilize-reading-recheck --reporter=list,json
npm.cmd --prefix frontend run typecheck
```

结果：7/7 通过，34.8 秒，类型检查通过。唯一启动失败的原用例重新通过；显式恢复的 SHA payload、旧同稿审阅回读、同 SHA 展开阅读与不同稿重置，以及 320/1440px 键盘/default 保护均通过。不存在未解决的相关业务失败。142 项最终整轮仍如实记为 141 通过、1 启动失败并经定向复核通过，不改写为一次性 142/142。

启动失败另从原 trace 逐项核对，脱敏记录为 `evidence/frontend-startup-diagnostic.json`：2026-12-30 07:01:44 UTC，`GET /` 返回 200 HTML，`src/main.tsx`、`src/App.tsx` 和 Vite client 均为 200，控制台先显示 Vite connected。随后 `reportVersions.ts`、`workflowSchema.ts`、`submissions.ts`、`researchStream.ts`、`eventReplay.ts`、`reportReplay.ts`、`workflowEvents.ts`、`workflows.ts` 八个同源 ESM 请求均没有 HTTP 结果（trace 状态 -1），控制台分别明确报 `net::ERR_NETWORK_CHANGED`。人工查看 1024×962 失败截图为全白，没有工作台或研究输入框；captured console 没有 React 校验或源码编译错误。业务 `/api/` 请求和 POST 均为零，原断言未到提交或报告逻辑。证据支持“依赖请求失败后应用未挂载”，未确定这次浏览器网络变化的底层原因，不笼统归为环境问题，也未据此修改业务源码或放宽启动断言。

最终本组数量：原 195 个唯一前端基线独立保留；本文件最终 49 项中的原 33 项已在基线，新增加 16 项，`live-recovery` 新纳入 17 项，共新增 33 项。扩展旧浏览器版本动作另纳入 20 项（总 29 项中的 9 项已在基线），全部在最终 142 项或上述必要复核中通过。去重后本组覆盖 248 个唯一已通过的前端用例；不同轮次与重复三次不另计。实际任务账本 pytest 为独立 1 项，不混入前端总数。

受最小自动阅读修复影响的旧原生路径是 after-write-restart 与 persisted partial stream 的报告阅读；隔离组另复核这两项及 C10，保留已有完整 10/10 结果。H3/H4 新原生受理闭环由主代理在最终冻结源码上执行，本组在此后只更新证据和文档。

类型与规范检查：

```powershell
npm.cmd --prefix frontend run typecheck
npx.cmd --yes --package=node@22.22.0 --package=@fission-ai/openspec@2.4.1 openspec validate stabilize-research-and-report-delivery --type change --strict
git diff --check
```

最终 `npm.cmd --prefix frontend run typecheck` 通过，变更严格校验通过。联合工作中曾因另一组新增原生测试的未使用 `stabilizeCache` 暂时失败，该文件由其负责代理补齐，补齐后的联合类型检查再次通过。`git diff --check` 通过，仅有 Windows LF/CRLF 提示。

最小自动阅读修复、Vite 原生环境保护及最终 7 项必要复核后再次执行上述类型检查、变更严格校验、`git diff --check` 与本分工文件 Prettier 检查，均通过。此后本分工没有业务源码变动，仅补写证据。原生受理/恢复后续结果由主代理与隔离组补齐，本分工不据 mock 结果勾选任务或归档。

## 证据与未测范围

截图已由测试生成并人工查看 320px 深色页面：`frontend/test-results/stabilize-ui/stabilize-report-delivery--26ada-and-keyboard-reading-at-320/light-report-versions-320.png`；1440px 为对应的 `stabilize-report-delivery--42c20-nd-keyboard-reading-at-1440/light-report-versions-1440.png`。意见、默认保留原因、父稿关系和输入控件可换行，页面横向溢出断言通过。

本记录未验证真实供应商效果、账单、线上延迟、个人历史库或完整原生受理与恢复。真实模型、搜索与页面读取调用未执行，mock 中的运行与请求计数不是后端外发计量。T16 为实际本地任务账本的公共读取与其数据的浏览器 mock 展示，未把原生只读替身当作执行授权。H3/H4 真实本地受理与模型替身计数、旧原生复跑结果由联合记录及隔离组证据单独给出。本代理不归档、提交或批量勾选任务。
