# 范围与研究收尾离线证据

本记录对应任务 2.1 至 2.4、A1/A2。所有输入由可提交夹具或测试内合成数据生成，未读取个人库，未向真实模型、搜索、页面供应商发出请求。pytest 公共隔离在采集图模块前生效；本组无 `offline_blocked_probe` 豁免，任何未替换的外发尝试均使测试失败。

## 缺陷与修复前后

`tests/test_research_scope_closure.py` 初始 11 个反例在旧实现上均失败：六个合法首次维度改写遭逐字拒绝、简称第二参与方被丢弃、未知子项标识被忽略、五个未派发拒绝进入九个任务并制造执行失败、轻量工具缺少短标识协议、格式补齐仍进入研究员及下一轮。修复后该文件扩展为 35 个离线用例，全部通过。

确认快照保留原 `version=1` 并增加 `schema_revision=2`，记录对象简称、原方向到执行方向的一对一映射、稳定子项标识及对象适用关系。比较保留双方，显式专属子项只关联对应对象。策略 2 的任务目标从确认结构重建，旧自然语言维度仅作描述；未知对象、方向、子项标识与越界同名目标在派发前拒绝。原始模型组织说明不再追加为执行目标。

明确未派发的拒绝保存为 `rejected`/`dispatch_status=not_dispatched`，保留配对工具反馈及私有计划记录。从实际任务统计、笔记和失败补查资格中排除；真实执行失败和未知回执仍保留。只缺少回执时不会推断未派发。固定五拒四成回归得到四条完成任务、五条拒绝诊断、九条配对反馈和零条 `researcher_failed`。

策略 2 的实际模型工具定义不含原文哈希、精确偏移字段。主管使用当前有界材料短标识，程序回查同研究、同版连续片段及对象归属。合法完整引用仍可读取。单个错误引用仅影响相应支持项；其他有效支持保留。每个支持项首次可见资格与短标识请求身份落入原观察记录，后到材料及重放不倒填旧判断。

材料已足或所有计划均因无有效下一步被拒绝时，本轮本地收尾。既有必读缺失与具体冲突仍允许预算内补查；只补格式不调用研究员。标准轻量 H2 四轮七项均入档，没有第五轮主管调用，最后两项保留，真实核心条件继续受限。用过最后一轮不单独制造 `iteration_limit`。无判断时保留 `pending` 和实际材料；无有效笔记且无合规原文回退时不写作。

## 执行命令与结果

1. 修复前：`uv run --locked --extra dev pytest tests/test_research_scope_closure.py -q`，11 failed。
2. 第一轮合跑：范围、覆盖、预算、Worker、Scoping、需求、完整图七文件，257 passed / 35 failed。失败逐项处理：两条旧拒绝断言改为未派发语义并补零派发；七个旧预算用例恢复明确存档的双维度夹具，避免用新自然语言投影替换旧协议；其余报告旧严格分流由主代理修复后复跑。
3. 第一次合跑通过：上述七文件 301 passed，54.97 秒。
4. 加入轻量四轮、短标识重放等后，八文件 318 passed，59.83 秒。
5. 逐项支持与简称归属增强后，`uv run --locked --extra dev pytest tests/test_research_scope_closure.py tests/test_research_coverage.py tests/test_research_budget.py -q`，134 passed，28.95 秒。
6. 最后范围文件：`uv run --locked --extra dev pytest tests/test_research_scope_closure.py -q`，35 passed，5.94 秒。
7. 确认结构与损坏短标识加固复核：`uv run --locked --extra dev pytest tests/test_research_scope_closure.py tests/test_research_coverage.py -q`，79 passed，6.57 秒。

最终联合复跑命令为：

```powershell
uv run --locked --extra dev pytest tests/test_research_scope_closure.py tests/test_research_coverage.py tests/test_research_budget.py tests/test_research_worker_queue.py tests/test_scoping_service.py tests/test_research_requirements.py tests/test_research_agent_scope.py tests/test_full_workflow.py -q --tb=short --junitxml=openspec/changes/stabilize-research-and-report-delivery/evidence/scope-closure-pytest.xml
```

该联合组最新为 **327 passed，74.94 秒**，JUnit 为 [scope-closure-pytest.xml](evidence/scope-closure-pytest.xml)，失败、错误、跳过均为 0。此前完整联合为 327 passed，57.01 秒；最后完整名称关系的独立复核另为 35 passed。额外旧严格测试在原协议下核对，不删断言、不跳过。`git diff --check` 通过；CRLF 转换提示仅表示仓库换行策略。

## 可复核计数与边界

- H3 六种首次输入经过实际 `execute_research` → 研究员图 → Tavily 工具，每例正好一次受控搜索；同名 CLI 越界对照累计查询保持一次，没有额外搜索。另用固定 H3 `first_inputs` 六条进行标识与比较关系核对。
- 七条简称官方页面逐条正例通过；异地来源、仅标题相似、另一个终端项目共 21 条归属负例不确认覆盖。
- N 三组场馆名称和语种变化，开放时间关联双方、预约只关联甲、无障碍入口只关联乙；异地同名对象的未知标识拒绝。
- H2 轻量四轮：主管逻辑额度实际 `used=4`，研究员交付七次、有效来源 67，末轮两项均保留；唯一真实局限为 `coverage_gap`，没有 `iteration_limit`。
- 模型、搜索和页面真实外发均为零。本组通过公共隔离自动断言没有未授权外发尝试；合成模型输入和结果不代表线上模型效果或账单。

浏览器工作台任务展示、H3/H4 真实 GET → 点击 → POST → 修订 → 重启回读由主代理及隔离代理在专用服务组验证，本记录不将单元测试替代浏览器验收。真实质量、延迟、费用和线上供应商行为未测。
