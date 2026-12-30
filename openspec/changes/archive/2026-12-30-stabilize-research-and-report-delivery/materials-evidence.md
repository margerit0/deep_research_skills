# 材料与轻量审阅定向验证

2026-12-30 在当前工作区复核。行为基线为 `7d87f2a`，变更仍在途。本记录覆盖材料代理的 H1–H4/N 固定输入、A3 选材、A4 摘要读取及 A7 轻量审阅传输和计量；不代替整个 A0–A7 的联合验收。

## 最终命令与结果

```powershell
uv run --locked --extra dev pytest tests/test_stabilize_delivery_fixtures.py tests/test_stabilize_delivery_materials.py tests/test_evidence_control_fixtures.py tests/test_source_evidence.py tests/test_research_material_cache.py tests/test_report_review.py tests/test_activity_events.py tests/test_review_stream.py tests/test_usage_accounting.py -q --tb=short --junitxml=openspec/changes/stabilize-research-and-report-delivery/evidence/materials-pytest.xml
```

最终结果为 **187 passed in 74.31s**，失败、错误、跳过均为 0。JUnit 为 [materials-pytest.xml](evidence/materials-pytest.xml)，其汇总时间为 74.302 秒。此结果包含最后的写作身份校验、H3 无坐标引文及转义、独立摘要优先、旧轻量回读、审阅活动 UUID 身份绑定和请求取消修改、主代理新增的五项计量回归、没有历史意见的首次 H4 选材反例，以及逐稿来源引用映射的联合复核。此前同样 187 项完整通过为 55.77 秒。

| 文件 | 通过 |
| --- | ---: |
| `test_stabilize_delivery_fixtures.py` | 9 |
| `test_stabilize_delivery_materials.py` | 52 |
| `test_evidence_control_fixtures.py` | 10 |
| `test_source_evidence.py` | 35 |
| `test_research_material_cache.py` | 9 |
| `test_report_review.py` | 17 |
| `test_activity_events.py` | 11 |
| `test_review_stream.py` | 9 |
| `test_usage_accounting.py` | 35 |

核心六文件合计 132 项，独立活动、既有流协议及计量三文件合计 55 项。较早一次核心复跑为 126 项；其后新增 H3、摘要优先、超时取消及基线对照。中间九文件结果为 180 项、74.39 秒，随后为 180 项、53.72 秒、181 项、52.94 秒及 186 项、64.23 秒。均非线上研究，最终结果以上述联合命令为准。

```powershell
npx.cmd --yes --package=node@22.22.0 --package=@fission-ai/openspec@2.4.1 openspec validate stabilize-research-and-report-delivery --type change --strict
git diff --check -- src/deep_research/source_evidence.py src/deep_research/report_review.py tests/stabilize_delivery_fixtures.py tests/test_stabilize_delivery_fixtures.py tests/test_stabilize_delivery_materials.py tests/test_research_material_cache.py docs/stabilize-delivery-materials.md
```

两项均通过、退出码 0。全局 `openspec` 未安装，按索引使用固定版本；`list` 仅列出本变更，`status` 为四份规划产物齐全，`instructions apply` 已读取。本代理未勾选总任务、归档、暂存或提交。

## 缺陷与实际复核

原逐页 8,000 字符的轻量输入被同版预算选择器替换。H4 的旧前缀为 277,225 字符；实际请求保留完整 6,956 字符正文，附加来源原文合计不超过 48,000 字符。官方图形化 diff 的两段后部条件和第三方移动会话的三段条件全部可见，第三方限定仍在。目录和存档反序后选材回执相同，所有片段均能回到同研究、同 URL、同正文摘要和连续区间；原始存档不变。2,400 字符的小视图仍保留至少一条独立可定位意见并记录未展示范围。

首次审阅另用 `test_h4_fresh_first_read_locates_cited_conditions_without_historical_feedback` 清空历史意见后捕获真实审阅输入。修前后部条件缺失，不能借历史意见证明首审选材已覆盖；修复后使用报告来源标题作为本地定位线索，保留相邻原文和完整句末，五处条件均进入输入。原文总量仍不超过 48,000 字符，没有扩大预算或新增模型调用。该反例单独通过后纳入上述 187 项联合回归。

稿件来源编号不再按材料数组位置解释。错版、同 URL 多版、无可信对应编号和多页相同线索不产生精确意见绑定。H3 的三段重复无坐标引文及 Markdown 转义实际进入本地选材，审阅请求得到原始条件；不把反馈文本另作第二份原文发送，不预填坐标或写作权限。

修前超量输入和错误通过标记另由同输入基线对照实际复现：在隔离 pytest 内读取 `git show 7d87f2a:src/deep_research/report_review.py`，只提取并执行提交中的 `review_report_light` 函数，不加载历史研究图或修改共享源码。旧入口实收来源原文为 277,225 字符，并在四条意见存在时返回 `passed=true`，不满足 E10 和 R22；当前入口同输入不超过 48,000 字符、无 `passed`，四条意见仍可读。对照测试有意断言旧缺陷存在，因此本身通过，不能把它解释为旧入口满足新规范。

```powershell
uv run --locked --extra dev pytest tests/test_stabilize_delivery_materials.py::test_h4_same_input_reproduces_baseline_material_overflow_and_fake_pass_before_the_fix -q --tb=short
```

单独基线对照为 **1 passed in 1.79s**，随后纳入最终联合复跑。

独立摘要必须具有正确版本、正文摘要及同一非空写作和审阅身份。空白身份、跨写作身份、缺失必填字段或显式请求的另一审阅身份均为不可用，不能补齐后宣称完成。合法空列表仅表示本次无明显意见；独立摘要优先于存量 `light_issues`，损坏时不回退借用旧列表。真实 `keep_report_version/public_versions` 回读覆盖两者。缺少真实审阅身份的原始旧轻量记录保留经校验的 `light_issues`，不输出独立摘要、不虚构历史尝试；H4 仍可读四条分级意见，公开字段无 `passed` 或 `revision_advice`。H1/H2/H3 严格历史分别保持 94/13、31/11、44/9，不根据旧明细数重算；原始夹具保持不变。

整体审阅复用 `ReviewCall` 的单次 `CallStatus`，`review.step=light_review`，活动与独立摘要具有相同审阅身份。命令与稿件的派生身份使用确定的 UUID5，显式回执身份仍沿用本次尝试。完成为 `running → finished`，超时、503 或结构异常为 `running → failed`。活动回读经过真实本地事件库，不含原文、反馈、原始响应或逐项核验计数。缓冲请求使用 300 秒上限；测试将同一上限缩短到 0.01 秒以实际触发取消，未等待 300 秒，结束原因保留 `timeout=attempt`。

活动与摘要绑定后的格式反例有实际红灯及修复结果。原派生值 `command:light:sha` 不满足工作台 `review.id` 的 UUID 契约，单次 HTTP 成功测试在 UUID 解析处失败；它此前的 HTTP 一次发送与计量断言已通过。改为 UUID5 后同一命令通过，再作完整联合复跑。

```powershell
uv run --locked --extra dev pytest tests/test_stabilize_delivery_materials.py -k 'http_transport and complete' -q --tb=short
```

修前 **1 failed, 50 deselected in 5.15s**，原因为 `ValueError: badly formed hexadecimal UUID string`；修后 **1 passed, 50 deselected in 4.46s**。这里的 deselected 是定向选择，其余用例全部在最终 187 项联合中执行，无遗留失败或跳过。

## 外发计数与用量

以下 HTTP 数量来自 `httpx.MockTransport` 的实际请求处理器；逻辑替身单独标注。均未连接真实供应商。

| 路径 | HTTP 替身发送 | 模型逻辑调用 | 重试 | 已知 Token |
| --- | ---: | ---: | ---: | --- |
| H4 合法完整审阅 | 1 | 1 | 0 | 600 |
| H4 读取超时 | 1 | 1 | 0 | 缺失 |
| H4 HTTP 503 | 1 | 1 | 0 | 缺失 |
| H4 完整传输但缺少 `issues` | 1 | 1 | 0 | 600 |
| 单次期限触发取消 | 0，使用异步逻辑替身 | 1 | 0 | 49，取消前已观测 |
| 合法空列表且完整用量 | 0，使用异步逻辑替身 | 1 | 0 | 49 |
| 合法空列表且真实零值 | 0，使用异步逻辑替身 | 1 | 0 | 0 |
| 合法空列表且未回传用量 | 0，使用异步逻辑替身 | 1 | 0 | 缺失 |
| 原命令已知失败、原命令重放 | 0，使用异步逻辑替身 | 首次 1，重放 0 | 0 | 未回传 |
| 获准的新审阅命令、同身份重放 | 0，使用异步逻辑替身 | 新命令 1，重放 0 | 0 | 未回传 |
| 完整稿不能放入已知窗口 | 0 | 0 | 0 | 无新调用 |
| 同输入基线对照 | 0，使用异步逻辑替身 | 旧入口 1，当前入口 1 | 0 | 未回传 |

四个 HTTP 用例的模型均配置 SDK `max_retries=4` 和外层 `with_retry(stop_after_attempt=3)`，实际仍各只有一次发送。轻量整体路径的写作、旧严格审核步骤、新搜索、摘要和压缩均为 0；本地选材不调用模型。失败前已回传用量不丢失，缺失不补零。

`tests/conftest.py` 在收集导入前建立独立临时目录、替换凭据、禁用正常 `.env` 与追踪，并安装连接和 SQLite 存储拒绝边界。未显式标注的外部或未知本地连接尝试会使用例失败。本组真实供应商请求为 0，正常研究库读写为 0；仅使用测试创建的临时库和传输替身，没有启动正常研究、读取个人历史库或裸 Python 导入图。

## 样本差异与验证边界

夹具入口为 `sample('H1')` 至 `sample('H4')`、`sample('N')` 和 `material_state`；最后者只提供存档输入，不设置允许操作、授权或恢复命令。正文、名称、URL 和摘要均为合成值。H1 保留 107/94/13、缺失第 77 条明细及修订 35/29/6；H2 保留七任务、四轮、47/47/59/67、局部同号、同名异文与五页十六段；H3 保留 35 条连续事件及 9,921 UTF-8 字节，历史区间只作外部核对提示；H4 保留 59 条连续事件、6,956 字符及 12,255 UTF-8 字节，使用一个合成 `é` 匹配字节形状。旧用量和错误标签是历史观察，不是新版执行次数。

H3 五次摘要中三次不完整不是连续三次失败；H4 七次摘要中五次不完整的末尾三次才形成停用。相关定向测试还插入同模型成功请求验证连续序列会中断，并验证已停用后的恢复不重新摘要。陌生场馆及不带产品名的长文分别核对对象专属问题、同名异地、不同版本、完整例外和冲突。

本记录限于材料与轻量审阅，不单独代替浏览器点击、服务端授权、版本恢复或整个工作台验收。主代理随后在最终39项报告动作回归中捕获三档初稿笔记与来源副本，保守累计均为48,000字符；修订对反馈整体预留额度，反馈本身超限在派发前拒绝。H3/H4真实浏览器输入与重启闭环分别通过，完整证据见 [实施与离线验收记录](acceptance-record.md)。真实模型语义质量、供应商线上行为、延迟、价格和账单均未测。

主代理随后补充 N 两种场馆名称/顺序与不带产品名的长文的实际整稿修订和复查，发现并修复同 URL 两版导致原稿引用丢失。每稿私有保存当前引用到捕获版本的映射，后续修订/复查不借全库身份扩大已选版本。三例修后通过并纳入报告 360 项联合；本材料 187 项在该修复后再次完整通过。完整联合状态、原文副本的实际输入核算及原生结果见 [实施与离线验收记录](acceptance-record.md)。

操作与样本说明见 [轻量报告材料与离线样本](../../../../docs/stabilize-delivery-materials.md)。
