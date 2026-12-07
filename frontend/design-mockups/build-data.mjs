// 从冻结的真实数据生成演示稿数据：node design-mockups/build-data.mjs（在 frontend/ 下运行）
import { readFileSync, writeFileSync } from 'node:fs'
import { micromark } from 'micromark'
import { gfm, gfmHtml } from 'micromark-extension-gfm'

const root = new URL('../../', import.meta.url)
const read = (p) => readFileSync(new URL(p, root), 'utf8')
const md = (s) => micromark(s, { extensions: [gfm()], htmlExtensions: [gfmHtml()] })

function example(slug, prompt, model) {
  const raw = read(`examples/${slug}.md`)
  const report = raw.split('## 📄 最终报告')[1].split('## 🧭 决策与执行轨迹')[0].trim()
  const lanes = Number(raw.match(/派发 \*\*(\d+)\*\* 个子课题/)?.[1] ?? 0)
  const date = raw.match(/生成日期：(.+)/)?.[1].trim()
  return { kind: 'example', prompt, model, lanes, date, time: null, sources: [], markdown: report, html: md(report) }
}

function recording(file, pick) {
  const rec = pick(JSON.parse(read(`frontend/src/data/${file}`)))
  const r = rec.research
  const human = r.messages.filter((m) => m.type === 'human').map((m) => m.content)
  const writer = r.config.models.find((m) => m.role === 'FINAL_REPORT')?.model
  const started = Date.parse(r.createdAt)
  const ended = Math.max(...r.events.map((e) => Date.parse(e.at) || 0))
  return {
    kind: 'recording',
    label: rec.label,
    prompt: human.at(-1),
    model: writer,
    lanes: r.events.filter((e) => e.kind === 'delegated').length || null,
    date: rec.date,
    time: ended > started ? Math.round((ended - started) / 1000) : null,
    sources: r.sources.map((s) => ({ title: s.title, url: s.url })),
    markdown: r.report,
    html: md(r.report),
  }
}

const reports = {
  deepseek: {
    label: 'DeepSeek 360° 调研（长 · 示例）',
    ...example(
      'deepseek-360',
      '我想全面了解 DeepSeek（深度求索）这家中国 AI 公司：创始人及核心团队背景、关键模型发布时间线、与主流开源/闭源大模型的能力定位对比、代表性技术贡献，并尽量给出可追溯的论文或官方来源。',
      'research_agent_full',
    ),
  },
  iceland: {
    label: '冰岛自驾 8 天（超长 · 含表格）',
    ...example(
      'iceland-self-drive',
      '我和伴侣计划 2026 年 9 月到 10 月第一次去冰岛自驾环岛，行程 8 天，预算中等偏上。请规划分段行程与驻地、必看景观与游览时长、自驾注意事项、沿途住宿区域与预算。',
      'research_agent_full',
    ),
  },
  kimi: {
    ...recording('recordings.json', (d) => d.find((x) => x.id === 'kimi-full')),
  },
  p0: {
    ...recording('deepseek-p0-recording.json', (d) => d),
  },
}
// 演示模式占位：demo.ts 的 demoReport 改写成 Markdown，走同一个组件
const demoMd = [
  '# 研究摘要（模拟）',
  '## 技术路线',
  '围绕检索、生成与引用追溯建立统一比较维度，记录各项能力需要核验的证据。',
  '## 商业模式',
  '按免费入口、订阅服务与企业场景整理分析框架，标记价格与服务条款的核验位置。',
  '## 隐私风险',
  '将数据收集、保留期限和用户控制列为审查项目，区分已确认信息与待验证问题。',
  '## 下一步',
  '接入真实检索后逐项补充来源，交叉核验，再形成结论。此处仅演示报告呈现，不含真实产品评价。',
].join('\n\n')
reports.demo = {
  label: '演示占位（模拟）',
  kind: 'demo',
  prompt: '比较 AI 搜索产品的技术路线、商业模式和隐私风险，附可核验的来源。',
  model: null,
  lanes: 3,
  date: null,
  time: 48,
  sources: [],
  markdown: demoMd,
  html: md(demoMd),
}
reports.kimi.label = 'Kimi 实录（短 · Markdown）'
reports.p0.label = 'DeepSeek 实录（短 · 纯段落）'

writeFileSync(
  new URL('report-data.js', import.meta.url),
  `// 由 build-data.mjs 生成，勿手改\nwindow.REPORTS = ${JSON.stringify(reports, null, 1)}\n`,
)
for (const [k, v] of Object.entries(reports))
  console.log(k, v.label, v.markdown.length, 'chars', v.sources.length, 'sources', v.lanes, 'lanes', v.time, 's', v.model)
