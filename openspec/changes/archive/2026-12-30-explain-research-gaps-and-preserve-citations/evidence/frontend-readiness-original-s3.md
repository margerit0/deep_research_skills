# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: evidence-control-delivery.spec.ts >> S3: invalid_action advice grants no targets or action while the valid manuscript stays readable
- Location: tests\evidence-control-delivery.spec.ts:1143:3

# Error details

```
Error: expect(locator).toContainText(expected) failed

Locator: getByTestId('live-report')
Timeout: 5000ms
- Expected substring  -  1
+ Received string     + 89

- 报告已生成
+ 报告版本共 1 版第 1 版默认保留最新尝试默认保留原因：保留第一份完整稿。本次停止原因：仍缺少实际证据。# 离线范围与核验报告
+
+ 第 1 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 2 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 3 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 4 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 5 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 6 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 7 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 8 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 9 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 10 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 11 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 12 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 13 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 14 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 15 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 16 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 17 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 18 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 19 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 20 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 21 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 22 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 23 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 24 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 25 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 26 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 27 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 28 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 29 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 30 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 31 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 32 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 33 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 34 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 35 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 36 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 37 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 38 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 39 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 40 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 41 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ 第 42 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。
+
+ ## 来源
+
+ [1] 合成版本文档 https://example.org/evidence?edition=3

Call log:
  - Expect "toContainText" getByTestId('live-report') with timeout 5000ms
  - waiting for getByTestId('live-report')
    13 × locator resolved to <section data-streaming="false" data-testid="live-report" class="cw-report-message ">…</section>
       - unexpected value "报告版本共 1 版第 1 版默认保留最新尝试默认保留原因：保留第一份完整稿。本次停止原因：仍缺少实际证据。# 离线范围与核验报告

第 1 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。

第 2 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。

第 3 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。

第 4 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。

第 5 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。

第 6 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。

第 7 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。

第 8 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。

第 9 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。

第 10 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。

第 11 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。

第 12 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。

第 13 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。

第 14 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。

第 15 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。

第 16 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。

第 17 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。

第 18 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。

第 19 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。

第 20 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。

第 21 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。

第 22 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。

第 23 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。

第 24 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。

第 25 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。

第 26 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。

第 27 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。

第 28 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。

第 29 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。

第 30 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。

第 31 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。

第 32 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。

第 33 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。

第 34 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。

第 35 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。

第 36 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。

第 37 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。

第 38 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。

第 39 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。

第 40 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。

第 41 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。

第 42 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。

## 来源

[1] 合成版本文档 https://example.org/evidence?edition=3"

```

```yaml
- region "报告版本":
  - heading "报告版本" [level=4]
  - text: 共 1 版 第 1 版 默认保留 最新尝试
  - paragraph: 默认保留原因：保留第一份完整稿。
  - paragraph: 本次停止原因：仍缺少实际证据。
- paragraph: "# 离线范围与核验报告 第 1 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。 第 2 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。 第 3 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。 第 4 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。 第 5 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。 第 6 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。 第 7 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。 第 8 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。 第 9 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。 第 10 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。 第 11 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。 第 12 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。 第 13 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。 第 14 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。 第 15 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。 第 16 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。 第 17 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。 第 18 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。 第 19 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。 第 20 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。 第 21 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。 第 22 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。 第 23 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。 第 24 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。 第 25 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。 第 26 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。 第 27 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。 第 28 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。 第 29 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。 第 30 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。 第 31 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。 第 32 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。 第 33 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。 第 34 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。 第 35 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。 第 36 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。 第 37 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。 第 38 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。 第 39 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。 第 40 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。 第 41 项：方案甲在所指版本下保留使用条件与比较边界 🧪 [1]。 第 42 项：方案乙在所指版本下保留使用条件与比较边界 🧪 [1]。 ## 来源 [1] 合成版本文档 https://example.org/evidence?edition=3"
```

# Test source

```ts
  613 |           ...(options.review === 'passed'
  614 |             ? []
  615 |             : [
  616 |                 {
  617 |                   code: 'report_failed',
  618 |                   node: 'final_report_generation',
  619 |                   message: '本稿核验未通过。',
  620 |                 },
  621 |               ]),
  622 |         ]
  623 |   const values = {
  624 |     research_status:
  625 |       options.review === 'passed' && options.coverage === 'confirmed' ? 'succeeded' : 'partial',
  626 |     research_phase: 'complete',
  627 |     notes: ['已保存的七任务合成研究笔记，末轮材料仍可读。'],
  628 |     sources: [source],
  629 |     research_errors: errors,
  630 |     report_versions: versions,
  631 |     ...(selection ? { report_selection: selection } : {}),
  632 |     report_reviews: reviews,
  633 |     ...(coverage && options.coverageChannel !== 'receipt' ? { research_coverage: coverage } : {}),
  634 |     ...(options.review === 'passed'
  635 |       ? {
  636 |           final_report: original.text,
  637 |           report_research_id: current.research,
  638 |           report_run_id: run.run_id,
  639 |           report_turn_id: current.turn,
  640 |           report_attempt_id: current.turn,
  641 |           report_writing_attempt_id: version.writing_attempt_id,
  642 |         }
  643 |       : {}),
  644 |     internal_evidence_ledger: { prompt: privateText },
  645 |   }
  646 |   // The HTTP substitute deliberately delivers malformed public payloads too.
  647 |   fake.change(values as unknown as GraphValues, 'success')
  648 |
  649 |   const points = [...original.text]
  650 |   const events: ReportEvent[] = []
  651 |   let bytes = 0
  652 |   const event = (kind: ReportEvent['kind'], text?: string): ReportEvent => ({
  653 |     version: 1,
  654 |     id: randomUUID(),
  655 |     thread_id: current.thread,
  656 |     run_id: run.run_id,
  657 |     research_id: current.research,
  658 |     turn_id: current.turn,
  659 |     attempt_id: current.turn,
  660 |     writing_attempt_id: version.writing_attempt_id,
  661 |     sequence: events.length + 1,
  662 |     at: '2026-12-29T10:00:00Z',
  663 |     kind,
  664 |     offset: bytes,
  665 |     ...(text ? { text } : {}),
  666 |     ...(kind === 'finished'
  667 |       ? { sha256: options.incomplete === 'wrong_digest' ? hash('wrong manuscript') : originalHash }
  668 |       : {}),
  669 |   })
  670 |   events.push(event('started'))
  671 |   for (let index = 0; index < 22; index++) {
  672 |     const text = points
  673 |       .slice(
  674 |         Math.floor((index * points.length) / 22),
  675 |         Math.floor(((index + 1) * points.length) / 22),
  676 |       )
  677 |       .join('')
  678 |     events.push(event('delta', text))
  679 |     bytes += Buffer.byteLength(text)
  680 |   }
  681 |   if (options.incomplete !== 'missing_finish') events.push(event('finished'))
  682 |   await page.route(
  683 |     /\/api\/atlas\/threads\/[^/]+\/runs\/([^/]+)\/report-events\?/,
  684 |     async (route) => {
  685 |       const url = new URL(route.request().url())
  686 |       const requestedRun = url.pathname.match(/runs\/([^/]+)\/report-events$/)![1]
  687 |       const currentEvents = requestedRun === run.run_id ? events : []
  688 |       const after = Number(url.searchParams.get('after'))
  689 |       await route.fulfill({
  690 |         json: {
  691 |           version: 1,
  692 |           thread_id: current.thread,
  693 |           run_id: requestedRun,
  694 |           research_id: current.research,
  695 |           turn_id: current.turn,
  696 |           status: 'ready',
  697 |           journal_id: version.writing_attempt_id,
  698 |           events: currentEvents.filter((item) => item.sequence > after),
  699 |           next_sequence: currentEvents.length,
  700 |           last_sequence: currentEvents.length,
  701 |           has_more: false,
  702 |           sealed: true,
  703 |           gap: false,
  704 |           reset: false,
  705 |           unconfirmed_before_sequence: 0,
  706 |         },
  707 |       })
  708 |     },
  709 |   )
  710 |   const refresh = () => page.getByRole('button', { name: '刷新状态', exact: true }).click()
  711 |   await refresh()
  712 |   const card = page.getByTestId('live-report')
> 713 |   if (!options.incomplete) await expect(card).toContainText('报告已生成')
      |                                               ^ Error: expect(locator).toContainText(expected) failed
  714 |   function update(extra: Record<string, unknown>) {
  715 |     current.snapshot = undefined
  716 |     fake.change(extra as GraphValues, 'success')
  717 |   }
  718 |   return {
  719 |     fake,
  720 |     card,
  721 |     control,
  722 |     calls,
  723 |     postCalls,
  724 |     recoveryCalls,
  725 |     acceptedActions,
  726 |     savedWriters,
  727 |     externalRequests,
  728 |     original,
  729 |     originalHash,
  730 |     version,
  731 |     events,
  732 |     coverage,
  733 |     refresh,
  734 |     update,
  735 |     get versions() {
  736 |       return versions
  737 |     },
  738 |     get selection() {
  739 |       return selection
  740 |     },
  741 |     setSelection(next: typeof selection) {
  742 |       selection = next
  743 |     },
  744 |   }
  745 | }
  746 |
  747 | for (const width of [1440, 360]) {
  748 |   test.describe(`gap interaction ${width}px`, () => {
  749 |     test.use({ hasTouch: width === 360 })
  750 |     test(`gap UI: specific cause impact evidence and return focus on desktop and touch ${width}px`, async ({
  751 |       page,
  752 |       context,
  753 |     }) => {
  754 |       await page.setViewportSize({ width, height: 960 })
  755 |       await page.emulateMedia({
  756 |         reducedMotion: 'reduce',
  757 |         colorScheme: width === 360 ? 'dark' : 'light',
  758 |       })
  759 |       await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  760 |       const f = await gapUi(page, 'scope_difference')
  761 |       const scope = f.card.getByTestId('research-coverage')
  762 |       await expect(scope.getByTestId('coverage-count')).toHaveText('研究范围受限 · 1 项')
  763 |       await expect(scope.getByTestId('coverage-first-reason')).toContainText('Orca的代理编排')
  764 |       await expect(scope.getByTestId('coverage-first-reason')).toContainText('接入代理')
  765 |       const open = scope.getByRole('button', { name: '查看原因', exact: true })
  766 |       await open.focus()
  767 |       if (width === 360) await open.tap()
  768 |       else await open.press('Enter')
  769 |       const reason = scope.getByTestId('coverage-reason')
  770 |       await expect(reason).toContainText('能查看记录，无法据此确定工作台本身能否创建和运行子代理')
  771 |       await expect(reason).toContainText('影响')
  772 |       await expect(reason).toContainText('原生子代理能力')
  773 |       await expect(reason).toContainText('建议核对')
  774 |       await expect(reason.getByRole('link', { name: '查看第三方能力表' })).toHaveAttribute(
  775 |         'href',
  776 |         gapUrls.table,
  777 |       )
  778 |       await expect(reason.getByRole('link', { name: '查看官方集成说明' })).toHaveAttribute(
  779 |         'href',
  780 |         gapUrls.guide,
  781 |       )
  782 |       await page.screenshot({
  783 |         path: gapEvidenceFile(`synthetic-gap-ui-${width}.png`),
  784 |         fullPage: true,
  785 |       })
  786 |       await reason.press('Escape')
  787 |       await expect(open).toBeFocused()
  788 |       const status = page.getByRole('button', { name: '查看研究范围原因' })
  789 |       await status.focus()
  790 |       await status.press('Enter')
  791 |       await expect(reason).toBeVisible()
  792 |       await reason.press('Escape')
  793 |       await expect(status).toBeFocused()
  794 |       await page.locator('[data-flow-node="report"]').click()
  795 |       const inspector = page.locator('#cw-inspector').getByTestId('research-coverage')
  796 |       await expect(inspector.getByTestId('coverage-first-reason')).toContainText('Orca的代理编排')
  797 |       await inspector.getByRole('button', { name: '查看原因', exact: true }).click()
  798 |       await expect(inspector.getByTestId('coverage-reason')).toContainText('建议核对')
  799 |       await page.getByRole('button', { name: '收起节点检查器' }).click()
  800 |       const exported = await downloadMarkdown(f.card)
  801 |       expect(exported).toContain('影响：')
  802 |       expect(exported).toContain('建议核对：')
  803 |       expect(exported).toContain(gapUrls.table)
  804 |       expect(exported.endsWith(f.text)).toBe(true)
  805 |       await f.card.getByRole('button', { name: '复制 Markdown' }).click()
  806 |       expect(
  807 |         (await page.evaluate(() => navigator.clipboard.readText())).replace(/\r\n/g, '\n'),
  808 |       ).toBe(exported)
  809 |       await page.reload()
  810 |       await expect(scope.getByTestId('coverage-first-reason')).toContainText('接入代理')
  811 |       expect(JSON.stringify(await cachedResearch(page))).not.toContain(gapPrivateText)
  812 |       expect(f.fake.runs).toHaveLength(1)
  813 |       expect(f.fake.submissions).toHaveLength(1)
```
