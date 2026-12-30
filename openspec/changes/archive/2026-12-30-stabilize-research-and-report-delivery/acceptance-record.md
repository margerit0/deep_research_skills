# 实施与离线验收记录

日期：2026-12-30（本机 +08:00）。开发起点为 `f28015c`，旧行为对照为 `7d87f2a`。输入使用提交到 `tests/stabilize_delivery_fixtures.py` 的 H1–H4/N 合成脱敏样本，不读取个人历史库。上一变更的归档及原始失败记录保持原样。

**16 项实施任务和 A0–A7 的必要离线验收全部通过。** 前端阅读竞态及 Vite 环境保护已修复，H3/H4 的两个实际浏览器正例、并发与未知发送两例全部通过，旧九例和最终源码的受影响复核也通过。归档、主规范复核及本地提交依下文流程执行；本文不将替身效果当成线上质量或账单。

## 执行边界

pytest 在收集业务图前启用 `tests/conftest.py` 和 `tests/offline_isolation.py`：替换凭据、清除继承代理、关闭 dotenv/追踪，隔离 SQLite 与子进程；未知连接在 DNS/socket 前拒绝，错误正常存储尝试被计数。业务即使捕获拒绝，正例仍不能通过。每个进程使用自己的临时目录，不调整共享目录权限。

原生组保留实际 LangGraph 状态机、Threads/Runs、检查点、受理事务、报告及用量账本、正式工作台、浏览器本地存储和 Chrome 点击。替身只位于模型、搜索、范围预研模型/读取及页面外发端。H3 以真实存储重建历史正文、连续事件和已结算任务，不预填操作权限或恢复命令；H4 从浏览器输入、范围确认进入新研究。

专用代理在业务提交前核对直连与实际代理的 fixture、instance、隔离存储、替身、受理能力及阻断计数。每次业务写入重新核对，重启必须重新激活。错误目标只用本轮创建的本地服务，正常服务没有收到探测业务。原生端口为新版 5177→2027、旧兼容及 C10 5187→2047；不复用未知服务，不修改个人代理或配置，不停止用户服务。

## 定向测试与产物

以下是各组的实际命令。JUnit 路径是归档前的执行位置；归档后复验可将输出路径改为临时目录。各组存在交叉用例，数量不相加为唯一测试总数。

```powershell
uv run --locked --extra dev pytest tests/test_offline_isolation.py tests/test_run_configuration.py tests/test_tavily_transport.py -q --tb=short
node --experimental-strip-types --test frontend/tests/isolationProxy.node.test.mjs
uv run --locked --extra dev pytest tests/test_research_scope_closure.py tests/test_research_coverage.py tests/test_research_budget.py tests/test_research_worker_queue.py tests/test_scoping_service.py tests/test_research_requirements.py tests/test_research_agent_scope.py tests/test_full_workflow.py -q --tb=short --junitxml=openspec/changes/stabilize-research-and-report-delivery/evidence/scope-closure-pytest.xml
uv run --locked --extra dev pytest tests/test_stabilize_delivery_fixtures.py tests/test_stabilize_delivery_materials.py tests/test_evidence_control_fixtures.py tests/test_source_evidence.py tests/test_research_material_cache.py tests/test_report_review.py tests/test_activity_events.py tests/test_review_stream.py tests/test_usage_accounting.py -q --tb=short --junitxml=openspec/changes/stabilize-research-and-report-delivery/evidence/materials-pytest.xml
uv run --locked --extra dev pytest tests/test_stabilize_report_actions.py tests/test_report_version_storage.py tests/test_evidence_control_public.py tests/test_evidence_control_integration.py tests/test_report_streaming.py tests/test_report_resume.py tests/test_submission_journal.py tests/test_atlas_native_checkpoints.py tests/test_legacy_report_stream_reconciliation.py tests/test_usage_accounting.py tests/test_stabilize_public_task_receipt.py -q --tb=short --junitxml=openspec/changes/stabilize-research-and-report-delivery/evidence/report-backend-pytest.xml
$env:STABILIZE_INITIAL_INPUT_DIR='openspec/changes/stabilize-research-and-report-delivery/evidence/initial-inputs'
uv run --locked --extra dev pytest tests/test_stabilize_report_actions.py -q --tb=short --junitxml=openspec/changes/stabilize-research-and-report-delivery/evidence/report-actions-final-pytest.xml
uv run --locked --extra dev python -m scripts.export_workflow_contract --check
```

| 组 | 最新结果 | 可复核产物 |
| --- | --- | --- |
| 公共隔离、配置及 Tavily | 93 passed，18.50s；0 failed/skip | [a0-isolation.json](evidence/a0-isolation.json) |
| 受控代理 | 8 passed；0 failed/skip | [a0-isolation.json](evidence/a0-isolation.json) |
| 范围、覆盖、预算、Worker 与完整图 | 327 passed，74.94s；0 failed/skip | [scope-closure-evidence.md](scope-closure-evidence.md)、[JUnit](evidence/scope-closure-pytest.xml) |
| 材料、整体审阅、活动及计量 | 187 passed，74.31s；0 failed/skip | [materials-evidence.md](materials-evidence.md)、[JUnit](evidence/materials-pytest.xml) |
| 报告动作、版本、交付、公开回执及恢复 | 360 passed，135.72s；0 failed/skip | [JUnit](evidence/report-backend-pytest.xml) |
| 最后报告动作及初稿跨字段原文核算 | 39 passed，26.40s；含新增三档初稿3例，其他36例与360组交叉 | [JUnit](evidence/report-actions-final-pytest.xml)、[quick](evidence/initial-inputs/quick.json)、[standard](evidence/initial-inputs/standard.json)、[deep](evidence/initial-inputs/deep.json) |
| 前端指定四文件、直接阅读/动作回归及类型检查 | 195 原基线、33 新增、20 扩展旧动作，去重248项有通过证据；指定四文件93/93及版本活动60/60；最终关键7/7、类型检查通过。142整轮的1启动失败及定向复验如实保留 | [frontend-report-delivery.md](evidence/frontend-report-delivery.md)、[启动诊断](evidence/frontend-startup-diagnostic.json) |
| 原九个 `report native:` 与 C10 | 完整10/10，8.9m；最后阅读/环境补丁后的受影响旧两例+C10 3/3，2.4m | [native-legacy-regression.json](evidence/native-legacy-regression.json) |
| 新版 `stabilize native:` | 完整4/4，3.5m；无跳过或 flaky；补充清晰视口截图的两正例2/2，1.5m，不计为新用例 | [native-modern-regression.json](evidence/native-modern-regression.json)、[H3截图](evidence/native-H3-complete.png)、[H4截图](evidence/native-H4-complete.png) |
| 流程契约导出 | `--check` 通过，退出码 0；契约源与生成物无变化 | 上列实际命令 |

## A0–A7 的观测与状态

| 验收 | 实际观测 | 当前状态与证据 |
| --- | --- | --- |
| A0 隔离 | C7/C8 直连 200 而代理 404、错误身份、检查后实例变化及写入时变化均先拒绝，错误目标业务写入 0；C9 禁正常 dotenv/存储、代理及外发；C10 两个合法运行、writer/search/compression 各 2、重启及重复额外请求 0。Vite实际解析`envDir===false`，补丁后C10实际重启通过；正例连接/存储尝试与供应商外发均 0 | 通过；[隔离记录](evidence/a0-isolation.json)、新旧原生身份与计数 |
| A1 范围 | H3 六种首次合法改写经实际 Worker 各一次受控查询，越界同名对象零新增；七个简称来源逐一验明上下文；H4 双方向保留双方及专属子项；N 名称/语种变化保持开放时间双方、预约仅甲、无障碍仅乙。五拒四成只展示四条实际任务、零假失败；实际失败/未知/待答对照不被删除 | 通过；范围 JUnit、[T16 真实公开回执](evidence/t16-public-task-receipts.json)及前端任务对照 |
| A2 收束 | 当前可见短标识由程序绑定同研究/任务/版本/区间，不要求主管生成哈希或坐标；后到材料不倒填；H2 四轮七成果与最后两项保留，无第五轮；无有效下一步本轮停止，真实必读/冲突可补；无笔记且无合规回退写作 0 | 通过；[范围证据](scope-closure-evidence.md) |
| A3 材料 | H4 初审、整稿修订及复查实际输入受 48,000 原文总量约束，官方 diff 两段及第三方移动会话三段原文可见；首次审阅清空历史意见仍可取到五段。H3 无坐标引文与 Markdown 转义可定位；H2 局部同号及同名异文不混绑；N 同 URL 两版的当前引用在实际修订/复查中不丢失，长文例外及冲突保留。三档实际初稿将原文笔记副本与来源文本一起核算为48,000，原档笔记上限及复查上限均满足；摘要连续失败、成功打断、原文回退均复核 | 通过；材料/报告 JUnit、三档实际输入、新版原生捕获及[材料证据](materials-evidence.md) |
| A4 交付 | 审阅挂起前持久保存可信完整稿，终态前及事件过期可回读；合法空意见与 unavailable 分开，独立摘要及同稿审阅历史有真实身份；H1 保留 94/13 与缺失第77明细，H4 四条分级意见不显示严格通过。前端卡片/会话/运行图/所选稿/复制下载、键盘与窄屏均验证；H4在审阅未返回时实际下载完整稿，重启后仍读取两稿 | 通过；前端248项通过证据及H4真实浏览器正例 |
| A5 操作 | 新读者 GET 不改原配置或预算，H3旧稿保留44/9并按真实原授权允许新命令；POST/派发再检查正文、归属、动作、配置和来源版本。H3/H4均从实际GET、按钮点击、POST受理、写作输入、复查到重启回读完整通过；五类错误POST均被拒且调用不变，完成后过期点击409。无可选坐标不撤销合法操作 | 通过；[新版原生四例](evidence/native-modern-regression.json)及后端授权反例 |
| A6 版本与幂等 | 一次整稿写作，同文不复查，完整不同稿一次复查；重要意见、不可用与来源风险保留父稿；同稿重审创建新审阅身份，重复同命令只读。两页实际POST为200/409；写作未知重启仍writer1/review0，复查未知重启仍writer1/review1且两稿可读/父稿默认/新命令拒绝。已证明未发只在原受理且旧进程被围住时继续；旧严格部分流精确对账通过 | 通过；新版4/4、旧10/10及最终旧3/3、前端阅读复验和后端39/360 |
| A7 调用与兼容 | 三档 × 四传输路径在真实 SDK `httpx.MockTransport` 边界计数：每次写作 ≤1、审阅 ≤1、重试 0、搜索 0、原预算不变；轻量审阅 HTTP 成功/超时/503/残缺均单次。完整响应、流式、真实零值、缺失及迟到用量分开；旧配置/旧读者/旧命令独立验证，原九个旧断言保留并全部通过 | 通过；报告/材料/隔离组、原生10/10及最终受影响3/3 |

## 两条实际浏览器正例及拒绝对照

完整命令为：

```powershell
$env:ATLAS_SUBMISSION_API='1'
$env:ATLAS_TEST_PORT='5177'
$env:ATLAS_SUBMISSION_PORT='2027'
$env:ATLAS_BACKEND_URL='http://127.0.0.1:2027'
$env:PLAYWRIGHT_JSON_OUTPUT_NAME='test-results/stabilize-native-modern-final-results.json'
npm.cmd --prefix frontend test -- tests/submission-api.spec.ts --grep 'stabilize native:' --output=test-results/stabilize-native-modern-final --reporter=list,json
```

此轮4/4通过，207.647秒，无跳过、flaky或未知测试结果。其`ECONNRESET`来自用例要求的受控后端断开；每次重新启动均有直连与实际代理身份重新核对，全部四例的网络/存储违规及真实供应商外发均0。完整合成报告及约9MB原始报告器日志不提交，只保存可复核的身份、回执安全字段、SHA、计数和实际输入摘要。

| 正例 | 实际过程与观测 |
| --- | --- |
| H3旧候选稿 | 真实存储重建35条连续事件、9,921字节完整稿与已结算任务。旧GET不开放新动作；新版GET允许`revise_report`且原配置无策略2，旧44/9不变。工作台点击POST携带原父运行/检查点/正文SHA。写作完成后、复查前重启，复用已写稿而不再写作，复查一次。父SHA`e01d44cbc98e…`，新SHA`6ee937351dbf…`；新稿默认、两稿可读、复查合法空意见、动作稿为空。实际修订原文47,021字符、复查48,000；三段无坐标引文由真实模型替身入口逐项断言存在，不要求预填位置。writer1/review1，新搜索/摘要/压缩/旧审核0。再重启、同命令重放无新增，过期新身份409 |
| H4新研究 | 浏览器首问→真实范围提案→确认POST策略2→真实研究图。首稿审阅挂起时回执仍accepted，完整稿已可读并实际下载Markdown。初审完成后显示两重要、一一般、一建议，无严格通过。点击修订，在写作前重启，仅原受理授权继续一次写作与一次复查。父SHA`4423eaeacee4…`，新SHA`114062e1e20c…`；修订输入47,032字符、初审及复查各48,000，三步均捕获官方diff两段和第三方移动会话三段。修订增量writer1/review1，其余研究计数不变；新稿默认且保留研究局限。再次重启/重放/过期点击均不重发 |

两正例各有五类实际错误POST：错正文SHA、错父运行、动作不匹配、未知策略、缺报告SHA，返回409/409/409/400/409且外发计数不变。另两例使用真实浏览器两页获得同一GET、同时点击产生200/409；已发送未知写作保留`request_receipt_unknown`并不重写。未知复查保留两稿、父稿默认与unavailable，新命令被拒，原命令恢复不重写或重审。

初次长元素截图没有完整展示版本栏；只调整新增测试的截图位置，滚动阅读选择器进入视口，保留全部业务断言，再复跑这两个正例2/2（92.580秒）。两张可读实际Chrome视口截图见[H3](evidence/native-H3-complete.png)和[H4](evidence/native-H4-complete.png)，对应补充轮次的身份与计数也在[原生JSON](evidence/native-modern-regression.json)中，不冒充完整四例同一轮截图。没有运行其他原生场景。

## 报告操作的实际调用上限

报告动作的 12 个 SDK 传输对照覆盖 quick/standard/deep 各档及完整、写作超时、残缺写作、复查 503 四路径。模型同时配置 SDK 与外层重试，实际请求头重试数始终为 0。完整稿每档写作 1、复查 1、已知 1,500 Token；写作超时或残缺仅写作 1、复查 0；复查 503 为写作 1、复查 1。均无新增搜索/摘要/压缩/旧审核步骤，保留原预算快照。用量缺失不补 0，结果未知保留未知。

另有同文写作仅 1 次且不复查、同稿重审写作 0/审阅 1、重复重审新增 0、容量或反馈超限发送 0、只读/错误权限/错误稿件/未知命令发送 0 的可执行对照。明确补证沿用原授权读取指定页面、写作 0、同稿审阅至多 1，不扩大研究范围。初稿既有传输策略和旧严格请求独立记录，不与显式修订上限混算。

N 三个实际报告动作用例覆盖两种名称/目录顺序以及不带产品名的长文，均经真实报告代码、持久账本、动作边界和计量得到写作 1/复查 1/搜索 0，保留两版正文。它们属于离线代码回归，不能代替 H3/H4 的真实浏览器正例，也不能证明模型语义质量。

最后39项动作文件复核补充三档实际初稿输入：故意把原来源正文复制进长研究笔记，再调用真实`final_report_generation`。各档实收派生笔记1,752字符、附加原文46,248字符，保守累计48,000；分别服从12,000/24,000/40,000笔记上限。每档写作1/整体审阅1/新搜索0、复查原文48,000、原配置不变。详见三份[初稿输入证据](evidence/initial-inputs/standard.json)，其他档位在同目录；不以逻辑次数代替SDK传输的12条专项。

## 失败、修复和复跑

| 实际失败或旧缺陷 | 修复与复核 |
| --- | --- |
| 旧实现的范围/工具/未派发分类 11 个反例全失败；首次联合 257 passed/35 failed | 修复确认关系、描述与授权分离、短标识和本轮停止；旧预算/严格夹具恢复原协议；最终范围联合 327/327 |
| Windows 共享 pytest 目录 56 个 setup error；3 个角色配置优先级失败；Tavily 继承 SOCKS | 每进程独立 basetemp、正确安全凭据和进程代理隔离；原用例保留并在 93/93 中通过，没有调整个人配置或跳过 |
| 旧 H4 同输入实收 277,225 字符且有四条意见仍 `passed=true` | 隔离内提取 `7d87f2a` 旧函数，明确断言旧缺陷；当前同输入 ≤48,000 且无 passed。另一次清空旧意见的首审反例发现后部条件缺失，补标题定位/相邻原文/完整句末后通过 |
| 派生审阅 ID 不满足 UUID；同稿缺 reviewer 或损坏独立摘要借用旧意见 | UUID5、严格摘要身份及独立结果优先，旧无 reviewer 合法意见只读；最终材料 187/187 |
| N 同 URL 两版在实际修订中丢失编号1，2 failed/1 passed | 每稿私有保存实际引用到捕获版本的映射，并用于后续选材；相同三例 3/3 通过，加入损坏映射负例并纳入报告联合 360/360 |
| 报告联合曾因测试插入位置 NameError、旧严格夹具新策略冲突、journal 替身缺读取接口失败 | 恢复原断言、原协议配置及空读接口，不放松业务断言；最后报告 360/360 |
| 旧原生前两轮各 8 passed/2 failed：已收部分流与重启对账、只读身份轮询故障 | 精确旧流对账 24/24；明确 GET timeout/ECONNRESET 才重读，身份错仍拒绝、写入不重试；完整旧九例+C10 最后 10/10，前两轮证据保留 |
| 新原生此前 1 passed/3 failed：同 SHA 卡片重建收起、只读 poll、未知异常被包装为 writing_failed | 保留同 SHA 同正文的阅读卡片，身份变化清旧证明并重绑定；受控只读重读；从异常cause保留unknown原因。最终完整4/4，随后截图两正例2/2；前轮1/3保留在脱敏记录，不以部分成功算通过 |
| 前端142项首次141 passed/1 failed，同稿最新unavailable被过时parent自动选择覆盖 | 自动选择携带当前运行及默认SHA，由fresh state拒绝旧render选择；两个旧例repeat3为6/6。第二142轮原业务失败通过，但另一个首次启动页面全白：GET/ESM入口200、8同源模块`net::ERR_NETWORK_CHANGED`、API/POST均0。该旧例及关键阅读7/7实际复跑通过。保留两轮141/1与启动诊断，网络变化底因未确认；未跳过或将整轮改写成142/142 |
| Vite在配置解析后仍可能自动读取frontend dotenv | 专用原生模式`envDir:false`，实际resolveConfig断言及C10/受影响旧两例最终3/3；未读取实际dotenv内容或创建环境文件探针 |

## 本次 16 项任务追踪

| 任务 | 实现及证据 |
| --- | --- |
| 1.1 | 公共代理激活/逐写入身份校验，受控 C7/C8 与重启；工作台契约专用端口 |
| 1.2 | 收集前凭据/追踪/代理/存储/子进程保护，93+8与C9/C10；维护手册；最终Vite/C10通过 |
| 1.3 | 提交 H1–H4/N 样本及旧统计/事件/字节/摘要/缺失与合成差异说明；材料联合 |
| 2.1 | 冻结对象/方向/维度/简称/适用关系，实际 Worker 输入及范围负例；架构说明 |
| 2.2 | 拒绝与实际任务分离，真实 public receipt 四成/失败/未知/待答及工作台展示 |
| 2.3 | 实际工具与提示移除技术字段义务，可见短标识、首次资格冻结及来源回查 |
| 2.4 | 材料足/无下一步本轮收束，真实缺口/预算/无笔记分支；H2 四轮七成果 |
| 3.1 | 同版有界选材、逐稿引用映射、H3 无坐标、H4 五段与 N 例外；报告及材料输入捕获 |
| 3.2 | 策略分流、审阅前独立持久交付、事件过期/重启读取、旧严格独立 |
| 3.3 | 独立四态五类三级、同稿历史、旧 light 只读适配及摘要身份校验 |
| 3.4 | 单次实际传输、响应/流/迟到计量与未知禁重发，三档12路径 |
| 4.1 | 同一动作授权用于 GET/事务 POST/派发，旧读者协商及原配置/预算保护 |
| 4.2 | 一次整稿、同文停止、不同稿复查、重审/补证、默认保护及中断幂等 |
| 4.3 | 回执/缓存/版本/活动/会话/图/审阅/导出统一，阅读竞态已修复，最终7/7及类型检查通过 |
| 4.4 | 旧9+C10完整10/10；最终新H3/H4正例及未知/并发4/4，旧源码3/3，清晰截图正例2/2 |
| 5.1 | 本记录、A0–A7、原18任务、失败修复、外发与未测范围完整；变更strict和diff检查通过后依Workflow follow-up归档 |

## 上一变更 18 项逐项复核

此表追踪原 `2026-12-30-simplify-report-delivery-and-review/tasks.md`，不改原勾选或归档。原未完成四项已在本次补实现和可执行验收，原已勾选十四项以实际结果重新核对。

| 原任务 | 原状态 | 本次证据 |
| --- | --- | --- |
| 1.1 | 未完成 | H1–H4/N 可提交夹具，连续事件与重算摘要，材料联合 |
| 1.2 | 已勾选 | A7 配置/读者协商、未知策略拒绝、旧摘要/预算不变 |
| 1.3 | 已勾选 | A7 12 个 SDK 路径与响应/流/迟到计量，未知对账 |
| 2.1 | 已勾选 | A1 确认到实际 Worker，简称与专属子项，越界零派发 |
| 2.2 | 已勾选 | A1/A2 五拒四成、覆盖冲突、末轮及后到重放 |
| 2.3 | 已勾选 | A3 H3 五次/三不完整与 H4 七次/五不完整，按真实结算顺序核对连续失败 |
| 2.4 | 未完成 | A3 有界同版、逐稿引用、意见原文与 N 实际修订/复查，无笔记禁写 |
| 3.1 | 已勾选 | A4 审阅挂起及事件过期仍读可信完整稿，独立落盘 |
| 3.2 | 已勾选 | A3/A4 分级摘要、身份/位置/来源校验、损坏和隐私投影 |
| 3.3 | 已勾选 | A7 轻量旧审核/证明/规划额外请求均0，原严格独立 |
| 4.1 | 已勾选 | A5 GET/POST/派发同一授权、原配置/父稿/任务边界 |
| 4.2 | 未完成 | A5 H3真实历史存储回读、无坐标、旧配置GET/点击/POST/修订/重启完整通过 |
| 4.3 | 已勾选 | A6 整稿一次、同文不复查、来源风险/重要/不可用保留父稿 |
| 4.4 | 已勾选 | A6/A7未发/已发未知/完成后恢复及并发，旧流24；新原生4/4、旧原生10/10及最终3/3 |
| 5.1 | 已勾选 | A4 前端回执/schema/缓存/活动/历史及不同策略隔离 |
| 5.2 | 已勾选 | A4窄屏/键盘/所选版本/会话/运行图/导出，最终阅读修复7/7及新旧原生通过 |
| 5.3 | 未完成 | A5实际GET→点击→POST→写作→复查→重启，两条H3/H4正例及拒绝/未知/并发对照通过 |
| 5.4 | 已勾选 | 本记录与各组脱敏证据；规范结构、离线执行和线上未测分开 |

## 外发、未验证范围与流程

所有已通过离线正例的真实模型/搜索/页面供应商外发为 **0**，正常研究库读写及意外连接/存储尝试为 **0**。故障负例的受控拒绝有明确标记，不作为真实请求或正例通过。CLI 包获取属于开发工具运行，不计为研究供应商请求。

未运行付费研究、个人库迁移/重跑、无关后端全量测试、Skill优化或新增模型评测；未向其他人发送消息、未推送。真实模型准确性、语义质量、供应商线上重试/延迟、价格、账单、Token节省及生产环境部署均未验证。前端一次启动`ERR_NETWORK_CHANGED`的底层原因未确认，该失败用例已实际复跑通过；保留原诊断，不以环境归因跳过。离线已知用量只证明本地计量行为。

全部16项任务、A0–A7和必要组已有通过证据，无尚未复核通过的相关失败。16项全部勾选后再次运行变更strict及`git diff --check`，均通过，再执行`openspec archive stabilize-research-and-report-delivery --yes`。

变更已归档为`2026-12-30-stabilize-research-and-report-delivery`。四项主规范合并为3条新增、2条修改、0条删除。逐要求比较归档前主规范与合并结果：原要求、原场景全部保留，增量之外的要求内容相同，新增/修改要求与完整增量逐字一致（只归一换行）。证据见[spec-merge.json](evidence/spec-merge.json)。

归档后`openspec validate --all --strict`为12/12通过，`git diff --check`通过。最终`npm.cmd --prefix frontend run typecheck`通过，流程导出`--check`通过。仅暂存本项实现、测试、文档、四项主规范和归档证据，再通过`git diff --cached --check`执行一次含变更ID的本地提交；提交哈希由最终答复及`git log -1`给出，不推送。
