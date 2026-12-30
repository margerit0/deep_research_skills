# 实施验收记录

日期：2026-12-30（本机 UTC+08:00）。起始基线为 `39db480`，分支为 `public`。全部必要业务验收已完成。本记录区分合成 S、固定旧函数的执行结果、本地替身运行和交接中的历史统计；不将结构校验或替身结果称作真实供应商效果。

## 实施与证据入口

- 必要性、主管材料及两次公开：`research_coverage.py`、`coverage_explanations.py` 沿原轻量决策核对对象、必要维度、可见同版材料及受控类别；未请求基准和定位页不制造缺口。保留 `version=1/details_version=1`，安全原因在父图和 GET 中一致。
- 修订与复查：先为当前引用及重要意见保留可读条件和完整表格，再分配旧建议的其他候选片段；父稿编号在父稿解析，可信版本按 URL 转移。保持原 48,000 字符及更小上下文边界，不搜索、不增加模型步骤。
- 工作台：报告卡默认露出具体首条原因；展开可读原因、影响、核对建议及相关依据。会话、标准图、流程图和检查器使用同一展示数据。研究限制与各稿审阅材料限制独立；缓存、切稿及导出均校验归属。
- [材料分配执行回执](evidence/material-allocation.json)：同一 S 输入执行基线旧函数及当前真实修订/复查，保留关键片段断言、引用归属和调用计数。
- [软件重要意见串联](evidence/native-tools-important.json)、[场馆无重要问题串联](evidence/native-venues-clean.json)、[软件同稿串联](evidence/native-tools-same.json)：真实本地图、主管工具、父图检查点、GET、浏览器点击和重启回读的脱敏摘要；包含实际序列化输入的哈希、材料快照、范围和关键内容断言。临时个人目录已替换为说明性占位，所有业务标识均为本次合成身份。
- [后端九文件结果](evidence/backend-targeted.xml)、[后端最终边界复核](evidence/backend-late-targeted.xml)、[前端相关组及失败记录](evidence/frontend-targeted-results.txt)、[前端就绪复核输出](evidence/frontend-readiness-results.txt)、[真实本地串联输出](evidence/native-targeted-results.txt)。

## 真实反例与材料前后对照

`tests/gaps_citation_fixtures.py` 提供软件和场馆两个主题：43 个来源、44 份正文、17 个编号，编号 10 同 URL 两版，父稿文字编号无结构化数组，另有不同 URL 的高相似文章。旧选材函数实际把该文字意见定位到 `source-18`；新版只接受父稿的准确来源及可证明版本，不能确定时保留未定位。新写作采用版本不能倒填父稿歧义。唯一且无编号的可核实线索另有正向测试。

下表来自合成软件 S 的实际运行。旧逻辑给各项 19 字符的无关前缀，表头、六行及必要条件均不可见；新版修订和复查实际收到完整关键内容。历史统计中的 1–2 字符、47,616 字符及页面偏移未在本次数值重现，不能冒充本次测量。

| 引用与内容 | 固定旧函数 | 实际修订 | 实际复查 |
| --- | ---: | ---: | ---: |
| 12 能力表 | 19 | 2,845 | 2,845 |
| 14 集成说明 | 19 | 3,103 | 3,103 |
| 8 编排术语 | 19 | 3,102 | 3,102 |
| 9 功能限制 | 19 | 3,108 | 3,108 |
| 15 安全例外 | 19 | 3,181 | 3,181 |

软件修订/复查原文为 46,321/47,469 字符；场馆为 46,295/47,443 字符。表头、六行、集成范围、术语、限制及晚出现例外均在模型替身实际收到的序列化消息中核对。意见内原文副本计入同次预算，小上下文重新选材；完整最低输入仍放不下时保稿并零外发。未完整展示的其他材料按真实可见性记录，不用一个标点充当已提供正文。公开 `material_limits` 不清除重要意见、不增加研究缺口、不授予操作权。

## 定向命令与结果

所有 pytest 均由 `tests/conftest.py` 在图导入前安装隔离：禁读正常环境和用户库、替换凭据、禁追踪、连接默认拒绝。原生浏览器仅使用工作台契约 1B 临时专用入口，直连和真实代理身份均核对。没有向正常后端提交测试。

| 命令或范围 | 结果 |
| --- | --- |
| `uv run --locked --extra dev pytest tests/test_offline_isolation.py` | 9 passed |
| 在 `frontend/` 执行 `node --experimental-strip-types --test tests/isolationProxy.node.test.mjs` | 8 passed |
| 下述九个相关后端文件联合执行 | 612 passed，179.39 秒；JUnit 已保存 |
| `uv run --locked --extra dev pytest tests/test_research_coverage.py tests/test_evidence_control_public.py -q -k "venue_external_service_role or t25" --junitxml=openspec/changes/explain-research-gaps-and-preserve-citations/evidence/backend-late-targeted.xml` | 16 passed，93 deselected；复核最终外部服务角色和对象规范名称隐私边界 |
| `uv run --locked --extra dev python -m scripts.offline_gaps_material_acceptance --output openspec/changes/explain-research-gaps-and-preserve-citations/evidence/material-allocation.json` | 两主题断言通过，零真实外发 |
| 下述五个相关前端文件串行执行 | 143/145 passed；两项懒加载等待失败如实保留，随后定向复核通过 |
| `npm.cmd --prefix frontend test -- tests/evidence-control-delivery.spec.ts:1148 tests/workflow-execution.spec.ts:752 --workers=1 --output=test-results/gaps-ui-readiness --reporter=list` | 6 passed，25.7 秒；包含两项失败及四项同组参数对照 |
| `npm.cmd --prefix frontend run typecheck` | 最终通过 |
| `npm.cmd --prefix frontend test -- tests/submission-api.spec.ts --workers=1 --grep gaps --output=test-results/gaps-native --reporter=list` | 3 passed，2.2 分钟；完整真实本地后端到浏览器串联 |
| 归档前变更严格校验与 `git diff --check` | 均通过；`openspec validate explain-research-gaps-and-preserve-citations --type change --strict` exit 0 |
| 归档后 `openspec validate --all --strict` | 12 passed，0 failed；11 项主规范和生命周期配置均通过 |
| 归档后主规范、链接及差异 | 三份规范新增 4 项要求、15 个场景；187 个本地链接存在；`git diff --check` 通过 |
| 暂存范围与 `git diff --cached --check` | 通过；仅本变更的 77 个实现、测试、文档、规范及证据文件 |

后端联合命令为 `uv run --locked --extra dev pytest` 加以下九个文件、`-q` 及 JUnit 输出参数：`tests/test_research_coverage.py`、`tests/test_research_scope_closure.py`、`tests/test_research_budget.py`、`tests/test_full_workflow.py`、`tests/test_evidence_control_public.py`、`tests/test_submission_journal.py`、`tests/test_source_evidence.py`、`tests/test_stabilize_delivery_materials.py`、`tests/test_stabilize_report_actions.py`。材料三文件和覆盖六文件此前分别为 147、460 项通过，联合最终执行不把重复测试另算为独立覆盖。

前端五文件命令为 `npm.cmd --prefix frontend test -- tests/evidence-control-protocol.spec.ts tests/evidence-control-delivery.spec.ts tests/workflow-execution.spec.ts tests/stabilize-report-delivery.spec.ts tests/report-delivery.spec.ts --workers=1 --output=test-results-gap-ui-final-serial --reporter=list`；设置 `ATLAS_SUBMISSION_API=0`、`ATLAS_TEST_PORT=5189`、`ATLAS_BACKEND_URL=http://127.0.0.1:1`。两项失败已有完整稿 fallback 和成功终态，仅正式卡片/Markdown 连续懒加载超原 5 秒。补充最多 15 秒的可观察卡片就绪等待，保留全部内容、归属、权限及次数断言；6 项复核通过。原五文件执行仍记录为 143/145，不改称一次 145/145 通过。

较早相关组为 131/138、135/141，通过情况及问题均留在前端证据中。旧默认展开断言、已归档夹具路径、加载等待分别修正；恢复操作丢失用户所选稿是真实问题，已删除两处无条件清空阅读选择，保留原 S4 最终断言并通过。

## 本地后端到浏览器串联

原生组设置 `ATLAS_SUBMISSION_API=1`、`ATLAS_TEST_PORT=5177`、`ATLAS_SUBMISSION_PORT=2027`、`ATLAS_BACKEND_URL=http://127.0.0.1:2027`。三例都从浏览器确认新范围，实际派发三项、再一项，第三轮主管主动结束；四任务完成，未请求基准被排除，独立能力/预约规则限制保留。实际主管消息同时包含第三方表头及官方集成边界；原因由真实图结算，经父图和 GET 两次公开，没有前端注入最终原因或许可。

| 对照 | 本次修订增加写作 | 增加复查 | 最终版本与默认选择 |
| --- | ---: | ---: | --- |
| 软件 / 重要意见 | 1 | 1 | 两稿，保留父稿默认；修订稿重要意见未降级 |
| 场馆 / 无重要问题 | 1 | 1 | 两稿，符合条件的新稿提升默认；原阅读选择保留，显式切稿后核对新稿材料限制 |
| 软件 / 同稿 | 1 | 0 | 一稿，正文及默认保持 |

三例的主管/研究搜索/研究员/压缩总计分别为 3/4/8/4；修订、查看原因、导出及重启回读均不增加这些调用。只读步骤业务 POST、模型和搜索增量均为零；证据中的 `readonly_assertions.businessPosts` 是查看前的基线计数，测试在查看后断言计数未变。重启后同身份恢复 POST 只重放原回执，调用计数不变。每例正常库尝试、意外网络尝试和真实供应商请求均为零。

早期串联揭示三个问题：受控范围差异被自由文本关键词门槛丢弃、非软件外部服务角色缺少英文识别、场馆材料断言在仍阅读父稿时拿新稿回执比较。前两项修复通用判据并补正反例，后一项显式切稿而保留阅读保护。还曾出现真实代理身份核对的暂时 409；验收仅经界面“重新读取状态”和再次显式确认恢复，先断言无业务提交/模型增量，不扩大原两秒身份门槛。最终 3/3 运行未触发该恢复分支。这些失败不计入通过结果。

## 界面截图

已目视核对具体原因、影响、建议、相关链接、换行及无横向溢出。窄屏细节截图来自正式 UI 元素；桌面截图包含真实本地执行的四项任务和报告卡。

- [真实本地软件桌面](evidence/native-tools-important-desktop.png) · [360 CSS 像素原因详情](evidence/native-tools-important-360-reasons.png)
- [真实本地场馆桌面](evidence/native-venues-clean-desktop.png) · [360 CSS 像素原因详情](evidence/native-venues-clean-360-reasons.png)
- [1440 CSS 像素原因交互](evidence/synthetic-gap-ui-1440.png) · [360 CSS 像素原因交互](evidence/synthetic-gap-ui-360.png) · [场馆两项限制与一项待判断](evidence/synthetic-venue-ui-360.png)

后三张是合成公开协议的界面定向测试；前四张是实际本地后端到浏览器串联。键盘、触屏、Esc 关闭和焦点返回由交互断言验证，不用截图替代。

## A1–A6 与全部 15 个规范场景

| 组 / 场景 | 可复核范围 | 结果 |
| --- | --- | --- |
| A1 / T20 | S 的独立限制保留，未请求基准不造缺口；改为明确要求后产生必要性限制 | 通过 |
| A1 / T21 | 错归属定位线索、普通未引页不升级必读；真指定页缺失/部分正文两例 | 通过 |
| A2 / T22 | 实际主管消息/工具、必要对象与双方材料、晚条件、乱序及小窗口 pending；零新增调用 | 通过 |
| A2 / T23 | 真冲突/范围差异/pending、真实失败/额度、拒绝/恢复/消解；双主题实际串联 | 通过 |
| A3 / T24 | 结算、父图检查点、GET 两次公开一致；旧记录、水位、重复、跨研究隔离 | 通过 |
| A3 / T25 | 方向/对象/规范名称/来源越权、未知版本枚举、隐私、坏链接、局部损坏及准确省略 | 通过 |
| A4 / E14 | 四条旧意见竞争，表头六行和未改引用，实际修订/复查消息及预算 | 通过 |
| A4 / E15 | 父稿文字编号、同 URL 双版、另页高相似、重排、唯一无编号及歧义 | 通过 |
| A4 / E16 | 可见/部分/已存未展示/无正文/歧义；重要意见保稿、小窗口和最低输入无法容纳零外发 | 通过 |
| A4 / E17 | 编号、顺序、标题、名称变化，软件和场馆复用，明确例外；零挑选模型调用 | 通过 |
| A5 / D5 | 默认摘要/实质/影响/建议；同标签改变证据则改解释，缺主题不点名；真实截图 | 通过 |
| A5 / D6 | 会话、标准图、流程图、检查器一致；独立数量、桌面/360、键盘/触屏及焦点返回 | 通过 |
| A5 / D7 | pending、必读片段、各稿未展示材料及审阅意见独立 | 通过 |
| A5 / D8 | 真实任务/额度类别、旧大类、坏扩展、成功恢复不再造缺口 | 通过 |
| A6 / D9 | 两稿权限/默认独立、刷新/切稿/复制/下载/重启、消解和跨研究；提升/同稿对照 | 通过 |

## 未验证事项与归档

未调用真实模型、搜索或网页供应商；未验证真实推理质量、账单、线上迁移或全量测试。历史实跑原始数据、数值和版本分布未再次执行；只用可提交的合成等价反例。用户明确禁止全量及真实供应商验证，本次仅执行相关离线定向检查。

业务验收及归档前严格结构、差异检查通过后，13 项任务全部勾选，变更归档为 `2026-12-30-explain-research-gaps-and-preserve-citations`。已核对三份主规范合并，修正归档设计文档的仓库相对链接；归档后全规范 12 项、187 个本地链接、差异及暂存检查通过。仅暂存本变更，提交信息包含变更 ID，执行一次本地提交，不推送。原始生成结果保留在被忽略的 `frontend/test-results/gaps-history/`，提交包含所选脱敏证据。
