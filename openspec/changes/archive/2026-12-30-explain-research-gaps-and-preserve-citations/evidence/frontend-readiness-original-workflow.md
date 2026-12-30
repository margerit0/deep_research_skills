# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: workflow-execution.spec.ts >> clarification replies keep the same thread and published revision
- Location: tests\workflow-execution.spec.ts:752:1

# Error details

```
Error: expect(locator).toBeVisible() failed

Locator: getByRole('heading', { name: 'M3 浏览器测试报告' })
Expected: visible
Timeout: 5000ms
Error: element(s) not found

Call log:
  - Expect "toBeVisible" getByRole('heading', { name: 'M3 浏览器测试报告' }) with timeout 5000ms
  - waiting for getByRole('heading', { name: 'M3 浏览器测试报告' })

```

```yaml
- navigation "研究对话导航":
  - text: Deep Research
  - button "新研究"
  - button "流程管理"
  - text: 最近对话
  - button "需要澄清"
  - button "新研究"
  - button "AI 搜索的下一站"
  - text: ML 个人研究空间
- main:
  - heading "需要澄清" [level=1]
  - text: 星图工作台 · 真实研究
  - button "收件箱"
  - button "全流程演示"
  - button "外观：跟随系统"
  - button "流程图" [expanded]
  - region "研究对话":
    - text: 真实研究 · LangGraph 旧版澄清模式
    - article:
      - text: 测试问题 researcher-server-model · 自动 Skills 测试问题 researcher-server-model · 自动 Skills
      - status: 报告已生成暂无核验记录
      - paragraph: 本轮研究已结束
      - button "查看当前步骤"
      - paragraph: "# M3 浏览器测试报告 已确认归属的报告。"
      - region "研究材料":
        - group:
          - text: 已保留的研究笔记 1
          - paragraph: 原始笔记
      - button "研究简报 研究范围已确认 · 查看实际简报"
    - text: 深度研究 选择本次研究的模型、Skills 与搜索供应商 M3 流程 · v1
    - link "查看流程":
      - /url: "#workflows/workflow_1/revisions/revision_m3"
    - form "研究消息输入":
      - text: 研究问题或补充要求
      - textbox "研究问题或补充要求":
        - /placeholder: 你想研究什么？
      - button "查看后端模型": researcher-server-model
      - text: Skills · 自动
      - button "发送消息" [disabled]
    - text: Enter 发送 · Shift + Enter 换行 真实研究 · 后端执行
  - complementary "运行图谱":
    - text: 运行图谱
    - status: 报告已生成
    - button "收起流程图"
    - text: M3 流程 · v1
    - link "查看发布版本":
      - /url: "#workflows/workflow_1/revisions/revision_m3"
    - text: 此会话固定使用该版本 · 运行观察
    - button "开始，已完成，查看节点详情": 开始 已完成
    - text: ↓
    - button "研究初始化，已完成，查看节点详情" [expanded] [pressed]: 研究初始化 已完成
    - text: ↓
    - button "澄清需求，已完成，查看节点详情": 澄清需求 已完成
    - text: ↓
    - button "研究简报，已完成，查看节点详情": 研究简报 已完成
    - text: ↓
    - button "研究计划优化，已完成，查看节点详情": 研究计划优化 已完成
    - text: ↓
    - button "研究协调子流程，已完成，查看节点详情": 研究协调子流程 已完成
    - paragraph: 实际委派的研究员
    - text: 收到委派事件后展示 ↓
    - button "材料整理，已完成，查看节点详情": 材料整理 已完成
    - text: ↓
    - button "最终报告，报告已生成，暂无核验记录，查看节点详情": 最终报告 报告已生成 暂无核验记录
    - text: ↓
    - button "结束，已完成，查看节点详情": 结束 已完成
    - button "定位当前"
    - button "刷新状态"
    - region "节点检查器":
      - text: 节点检查器 已完成
      - button "收起节点检查器"
      - heading "研究初始化" [level=2]
      - text: M3 流程 / v1 / prepare_research
      - tablist "节点详情视图":
        - tab "概览" [selected]
        - tab "输入 / 输出"
        - tab "执行记录"
      - tabpanel "概览":
        - paragraph: 研究初始化。按此研究固定的发布版本执行。
        - term: 执行模型
        - definition: 无需模型
        - term: 已用时
        - definition:
          - button "查看研究初始化的用时详情": 0.1 秒
        - term: 节点事件
        - definition: "2"
        - text: 研究初始化 状态来自已核对归属的节点事件与检查点。
```

# Test source

```ts
  664 |
  665 | for (const width of [1440, 360]) {
  666 |   test.describe(`gap workflow ${width}px`, () => {
  667 |     test.use({ hasTouch: width === 360 })
  668 |     test(`gap workflow: confirmed required-page cause reaches the published graph inspector at ${width}px`, async ({
  669 |       page,
  670 |     }) => {
  671 |       await page.setViewportSize({ width, height: 960 })
  672 |       await page.emulateMedia({ reducedMotion: 'reduce' })
  673 |       const f = await backend(page)
  674 |       f.control.partialReport = true
  675 |       f.control.richCoverage = true
  676 |       await f.open()
  677 |       await f.send()
  678 |       const reportNode = page.locator('[data-flow-node="final_report_generation"]')
  679 |       await expect(reportNode).toContainText('研究范围受限')
  680 |       await expect(reportNode).toHaveAttribute('data-status', 'partial')
  681 |       if (width === 360) await reportNode.tap()
  682 |       else {
  683 |         await reportNode.focus()
  684 |         await reportNode.press('Enter')
  685 |       }
  686 |       const scope = page.locator('#cw-inspector').getByTestId('research-coverage')
  687 |       await expect(scope.getByTestId('coverage-first-reason')).toContainText('场馆乙的边界')
  688 |       await expect(scope.getByTestId('coverage-first-reason')).toContainText('团体预约条件')
  689 |       const open = scope.getByRole('button', { name: '查看原因', exact: true })
  690 |       await open.press('Enter')
  691 |       await expect(scope.getByTestId('coverage-reason')).toContainText('完整条款及例外')
  692 |       await scope.getByTestId('coverage-reason').press('Escape')
  693 |       await expect(open).toBeFocused()
  694 |       await page.getByRole('button', { name: '收起节点检查器' }).click()
  695 |       await page.getByRole('button', { name: '刷新状态', exact: true }).click()
  696 |       await page.reload()
  697 |       await expect(
  698 |         page.getByTestId('live-report').getByTestId('coverage-first-reason'),
  699 |       ).toContainText('团体预约条件')
  700 |       expect(f.submissions).toHaveLength(1)
  701 |       expect(f.reads.filter((path) => /^POST .*\/runs/.test(path))).toEqual([])
  702 |       expect(
  703 |         await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),
  704 |       ).toBe(true)
  705 |     })
  706 |   })
  707 | }
  708 |
  709 | test('each use of a published version creates a separate local session', async ({ page }) => {
  710 |   const f = await backend(page)
  711 |   await f.open()
  712 |   const id = await page.evaluate(
  713 |     () => JSON.parse(localStorage.getItem('atlas-workspace:v1')!).activeThreadId,
  714 |   )
  715 |   await page.getByRole('link', { name: '查看流程', exact: true }).click()
  716 |   await page.getByRole('button', { name: '使用此版本发起研究' }).click()
  717 |   const next = await page.evaluate(
  718 |     () => JSON.parse(localStorage.getItem('atlas-workspace:v1')!).activeThreadId,
  719 |   )
  720 |   expect(next).not.toBe(id)
  721 |   expect(f.submissions).toEqual([])
  722 | })
  723 |
  724 | test('old backend capability cannot silently execute the default graph', async ({ page }) => {
  725 |   const f = await backend(page)
  726 |   await f.open()
  727 |   f.control.executable = false
  728 |   await page.getByRole('textbox', { name: '研究问题或补充要求' }).fill('保留这个问题')
  729 |   await page.getByRole('button', { name: '发送消息' }).click()
  730 |   await expect(page.locator('.cw-workflow-choice')).toContainText('当前后端不支持此流程执行')
  731 |   await expect(page.getByRole('textbox', { name: '研究问题或补充要求' })).toHaveValue(
  732 |     '保留这个问题',
  733 |   )
  734 |   expect(f.submissions).toEqual([])
  735 |   expect(f.creations).toEqual([])
  736 | })
  737 |
  738 | test('lost acceptance response preserves the workflow reference without a second run', async ({
  739 |   page,
  740 | }) => {
  741 |   const f = await backend(page)
  742 |   await f.open()
  743 |   f.control.loseResponse = true
  744 |   await f.send()
  745 |   await expect(page.getByRole('heading', { name: 'M3 浏览器测试报告' })).toBeVisible()
  746 |   await page.reload()
  747 |   await expect(page.getByRole('heading', { name: 'M3 浏览器测试报告' })).toBeVisible()
  748 |   expect(f.submissions).toHaveLength(1)
  749 |   expect(f.records.size).toBe(1)
  750 | })
  751 |
  752 | test('clarification replies keep the same thread and published revision', async ({ page }) => {
  753 |   const f = await backend(page)
  754 |   f.control.awaiting = true
  755 |   await f.open()
  756 |   await f.send('需要澄清')
  757 |   await expect(page.locator('[data-flow-node="clarify_with_user"]')).toHaveAttribute(
  758 |     'data-status',
  759 |     'waiting',
  760 |   )
  761 |   f.control.awaiting = false
  762 |   await f.send('补充研究范围')
  763 |   await expect.poll(() => f.submissions.length).toBe(2)
> 764 |   await expect(page.getByRole('heading', { name: 'M3 浏览器测试报告' })).toBeVisible()
      |                                                                   ^ Error: expect(locator).toBeVisible() failed
  765 |   expect(f.submissions[1].thread).toBe(f.submissions[0].thread)
  766 |   expect(f.submissions[1].body.workflow_ref).toEqual(f.submissions[0].body.workflow_ref)
  767 |   expect(f.submissions[1].body.research_id).toBe(f.submissions[0].body.research_id)
  768 |   expect(f.submissions[1].body.expected_turn_id).toBe(f.submissions[0].turn)
  769 |   expect(f.creations).toHaveLength(1)
  770 | })
  771 |
  772 | test('wrong revision snapshots and events never confirm a report or node', async ({ page }) => {
  773 |   const f = await backend(page)
  774 |   f.control.wrongSnapshot = f.control.wrongEvents = true
  775 |   await f.open()
  776 |   await f.send()
  777 |   await expect(page.getByTestId('live-status').last()).toContainText('研究失败')
  778 |   await expect(page.getByRole('heading', { name: 'M3 浏览器测试报告' })).toHaveCount(0)
  779 |   await expect(page.locator(`[data-flow-node="${f.plan}"]`)).toHaveAttribute(
  780 |     'data-status',
  781 |     'pending',
  782 |   )
  783 |   expect(f.submissions).toHaveLength(1)
  784 | })
  785 |
  786 | test('published graph displays model retry on the active plan node', async () => {
  787 |   const { revision, plan } = await published()
  788 |   const { research, thread, receipt, events } = runData(revision)
  789 |   research.status = 'running'
  790 |   research.execution = { ...receipt, status: 'accepted', reason: 'run_running' }
  791 |   const planStart = events.find((e) => e.node_id === plan && e.kind === 'started')!
  792 |   research.workflowStreams = mergeWorkflowEvents(
  793 |     thread,
  794 |     research,
  795 |     receipt.run_id,
  796 |     events.filter((e) => e.sequence <= planStart.sequence),
  797 |   )
  798 |   const first: ActivityEvent = {
  799 |     version: 1,
  800 |     id: crypto.randomUUID(),
  801 |     thread_id: thread.threadId,
  802 |     research_id: research.id,
  803 |     turn_id: receipt.turn_id,
  804 |     run_id: receipt.run_id,
  805 |     sequence: 1,
  806 |     at,
  807 |     node_id: plan,
  808 |     call_id: crypto.randomUUID(),
  809 |     category: 'model',
  810 |     operation: 'model_request',
  811 |     kind: 'running',
  812 |     attempt: 1,
  813 |     max_attempts: 4,
  814 |     elapsed_ms: 0,
  815 |   }
  816 |   research.activityLogs = [
  817 |     {
  818 |       runId: receipt.run_id,
  819 |       sequence: 0,
  820 |       gap: false,
  821 |       sealed: false,
  822 |       unconfirmedBefore: 0,
  823 |       events: [
  824 |         first,
  825 |         { ...first, id: crypto.randomUUID(), sequence: 2, kind: 'failed' },
  826 |         {
  827 |           ...first,
  828 |           id: crypto.randomUUID(),
  829 |           sequence: 3,
  830 |           kind: 'retry_wait',
  831 |           attempt: 2,
  832 |           delay_ms: 1000,
  833 |         },
  834 |       ],
  835 |     },
  836 |   ]
  837 |   const node = getWorkflowNodes(research).find((n) => n.id === plan)!
  838 |   expect(node.status).toBe('running')
  839 |   expect(node.caption).toContain('模型等待第 1 轮重试')
  840 |   expect(node.events.at(-1)![1]).toContain('第 1 轮重试')
  841 | })
  842 |
  843 | test('scoping history stays on clarification and does not inflate research counts', async () => {
  844 |   const { revision } = await published()
  845 |   const { research, thread } = runData(revision)
  846 |   const turn = research.turns[0]
  847 |   const sources = research.sources.length
  848 |   turn.scopeLogs = [
  849 |     {
  850 |       runId: 'scope-run',
  851 |       sequence: 2,
  852 |       sealed: true,
  853 |       gap: false,
  854 |       events: (['hit', 'read'] as const).map((kind, i) => ({
  855 |         kind,
  856 |         sequence: i + 1,
  857 |         id: crypto.randomUUID(),
  858 |         at: new Date().toISOString(),
  859 |         thread_id: thread.threadId,
  860 |         version: 1,
  861 |         run_id: 'scope-run',
  862 |         turn_id: turn.id,
  863 |         research_id: research.id,
  864 |         url: 'https://example.org/',
```
