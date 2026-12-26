import http from 'node:http';
import fs from 'node:fs/promises';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const v9Root = path.resolve(__dirname, '..');
const repoRoot = path.resolve(v9Root, '../..');
const keyframesDir = path.join(v9Root, 'keyframes');

const require = createRequire(import.meta.url);
const { chromium } = require(path.join(repoRoot, 'frontend/node_modules/playwright'));

const KEYFRAMES = [
  { id: '01', slug: '01-awakening', t: 5.2, title: '镜 01 · 星图觉醒：从开放问题出发', span: '00:00 – 00:07' },
  { id: '02', slug: '02-workflow-canvas', t: 11.4, title: '镜 02 · 自由编排：可视化流程画布', span: '00:07 – 00:15' },
  { id: '03', slug: '03-routing-skills', t: 18.8, title: '镜 03 · 按角色路由模型 & Skills 渐进披露', span: '00:15 – 00:22' },
  { id: '04', slug: '04-parallel-research', t: 26.8, title: '镜 04 · 3D 多智能体并行取证 + 实时运行图谱', span: '00:22 – 00:31' },
  { id: '05', slug: '05-resilience-inbox', t: 35.2, title: '镜 05 · 单任务补答 & 检查点断点续跑', span: '00:31 – 00:39' },
  { id: '06', slug: '06-report-review', t: 43.4, title: '镜 06 · 原文级来源审核与补证重审', span: '00:39 – 00:47' },
  { id: '07', slug: '07-skill-evolution', t: 51.2, title: '镜 07 · 评估驱动的 Skill 持续优化闭环', span: '00:47 – 00:55' },
  { id: '08', slug: '08-brand-outro', t: 57.6, title: '镜 08 · 品牌定版收尾', span: '00:55 – 01:00' },
];

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
};

function startStaticServer(rootDir) {
  return new Promise((resolve) => {
    const server = http.createServer(async (req, res) => {
      try {
        const cleanUrl = (req.url || '/').split('?')[0];
        if (cleanUrl === '/favicon.ico') {
          res.writeHead(204);
          res.end();
          return;
        }
        const rel = cleanUrl === '/' ? '/index.html' : cleanUrl;
        const filePath = path.resolve(rootDir, '.' + rel);
        if (!filePath.startsWith(rootDir)) {
          res.writeHead(403);
          res.end('Forbidden');
          return;
        }
        const data = await fs.readFile(filePath);
        const ext = path.extname(filePath).toLowerCase();
        res.writeHead(200, { 'Content-Type': MIME[ext] || 'application/octet-stream' });
        res.end(data);
      } catch {
        res.writeHead(404);
        res.end('Not Found');
      }
    });
    server.listen(0, '127.0.0.1', () => {
      const addr = server.address();
      resolve({ server, port: addr.port });
    });
  });
}

async function writeGalleryHtml() {
  const cards = KEYFRAMES.map(
    (kf) => `
      <figure class="card">
        <a href="./${kf.slug}.png" target="_blank" rel="noopener">
          <img src="./${kf.slug}.png" alt="${kf.title}" loading="lazy" />
        </a>
        <figcaption>
          <div class="meta"><span class="badge">${kf.span}</span><span>t = ${kf.t.toFixed(1)}s</span></div>
          <div class="title">${kf.title}</div>
        </figcaption>
      </figure>`
  ).join('\n');

  const html = `<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <title>Deep Research Agent · v9 关键分镜高清样帧预览</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body { background: #f4f6fb; color: #141822; font-family: "Noto Sans SC", "Segoe UI", sans-serif; padding: 36px 48px 64px; }
    header { max-width: 1680px; margin: 0 auto 28px; display: flex; justify-content: space-between; align-items: flex-end; gap: 20px; border-bottom: 1px solid rgba(15,32,68,0.1); padding-bottom: 18px; }
    h1 { font-size: 26px; font-weight: 700; }
    p { font-size: 14px; color: #545e72; margin-top: 6px; }
    .grid { max-width: 1680px; margin: 0 auto; display: grid; grid-template-columns: repeat(2, 1fr); gap: 24px; }
    .card { background: #ffffff; border: 1px solid rgba(15,32,68,0.1); border-radius: 16px; overflow: hidden; box-shadow: 0 12px 32px rgba(15,32,68,0.06); }
    .card img { width: 100%; display: block; aspect-ratio: 16/9; object-fit: cover; }
    figcaption { padding: 14px 18px 16px; }
    .meta { display: flex; justify-content: space-between; font-size: 12px; color: #667085; margin-bottom: 6px; font-family: monospace; }
    .badge { color: #0068d6; font-weight: 700; }
    .title { font-size: 15px; font-weight: 600; }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Deep Research Agent · 星图工作台 v9 关键分镜样帧（1920×1080）</h1>
      <p>Three.js 3D 星图空间 × Apple 银白液态玻璃 UI · 点击任意图片查看 1080p 原图</p>
    </div>
  </header>
  <main class="grid">${cards}</main>
</body>
</html>`;
  await fs.writeFile(path.join(keyframesDir, 'index.html'), html, 'utf-8');
}

import fsSync from 'node:fs';

function resolveChromiumPath() {
  const candidates = [
    chromium.executablePath(),
    'C:/Program Files/Google/Chrome/Application/chrome.exe',
    'C:/Users/ml/AppData/Local/ms-playwright/chromium-1194/chrome-win/chrome.exe',
    'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  ];
  for (const p of candidates) {
    if (p && fsSync.existsSync(p)) return p;
  }
  return undefined;
}

async function main() {
  await fs.mkdir(keyframesDir, { recursive: true });
  const { server, port } = await startStaticServer(__dirname);

  const executablePath = resolveChromiumPath();
  const browser = await chromium.launch({
    executablePath,
    headless: true,
    args: [
      '--use-gl=angle',
      '--use-angle=swiftshader',
      '--enable-unsafe-swiftshader',
      '--enable-webgl',
      '--ignore-gpu-blocklist',
      '--no-sandbox',
    ],
  });

  try {
    const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 });
    page.on('pageerror', (err) => console.error('[PAGEERROR]', err));
    page.on('console', (msg) => {
      if (msg.type() === 'error') console.error('[CONSOLE ERROR]', msg.text());
    });

    await page.goto(`http://127.0.0.1:${port}/index.html?t=4.9`, { waitUntil: 'networkidle' });
    await page.waitForFunction(() => window.__ATLAS_READY__ === true, null, { timeout: 20000 });

    for (const kf of KEYFRAMES) {
      await page.evaluate(async (t) => {
        window.renderAt(t);
        await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
      }, kf.t);
      const outPath = path.join(keyframesDir, `${kf.slug}.png`);
      await page.screenshot({ path: outPath, type: 'png' });
      console.log(`Rendered ${kf.slug}.png @ t=${kf.t}s`);
    }

    await writeGalleryHtml();

    // Also render a clean 2x4 contact sheet image for instant overview
    const sheetPage = await browser.newPage({ viewport: { width: 1920, height: 2420 }, deviceScaleFactor: 1 });
    const imgDataUrls = [];
    for (const kf of KEYFRAMES) {
      const buf = await fs.readFile(path.join(keyframesDir, `${kf.slug}.png`));
      imgDataUrls.push({ ...kf, src: `data:image/png;base64,${buf.toString('base64')}` });
    }
    const sheetHtml = `<!doctype html>
<html><head><meta charset="UTF-8"><style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { width: 1920px; height: 2420px; background: #f2f5fa; color: #141822; font-family: "Noto Sans SC", "Segoe UI", sans-serif; padding: 34px 40px; }
  .head { display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 22px; }
  .head h1 { font-size: 28px; font-weight: 700; }
  .head span { font-size: 14px; color: #0068d6; font-weight: 600; }
  .grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 22px; }
  .item { background: #ffffff; border: 1px solid rgba(15,32,68,0.1); border-radius: 14px; overflow: hidden; box-shadow: 0 10px 28px rgba(15,32,68,0.06); }
  .item img { width: 100%; display: block; }
  .cap { padding: 10px 14px; display: flex; justify-content: space-between; font-size: 14px; font-weight: 600; }
  .cap small { color: #0068d6; font-family: monospace; font-size: 13px; }
</style></head><body>
  <div class="head"><h1>Deep Research Agent · 星图工作台 v9 关键分镜样帧总览（8 镜 · 60 秒）</h1><span>1920×1080 · Three.js 3D + 液态玻璃 UI</span></div>
  <div class="grid">
    ${imgDataUrls.map((k) => `<div class="item"><img src="${k.src}"/><div class="cap"><span>${k.title}</span><small>${k.span}</small></div></div>`).join('')}
  </div>
</body></html>`;
    await sheetPage.setContent(sheetHtml, { waitUntil: 'load' });
    await sheetPage.screenshot({ path: path.join(keyframesDir, 'contact-sheet.png'), type: 'png' });
    console.log('Rendered contact-sheet.png');
  } finally {
    await browser.close();
    server.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
