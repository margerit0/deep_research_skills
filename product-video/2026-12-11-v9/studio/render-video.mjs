import http from 'node:http';
import fs from 'node:fs/promises';
import fsSync from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const execFileAsync = promisify(execFile);
const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const v9Root = path.resolve(__dirname, '..');
const repoRoot = path.resolve(v9Root, '../..');
const cacheDir = path.join(v9Root, 'cache');
const framesDir = path.join(cacheDir, 'frames');
const finalDir = path.join(v9Root, 'final');

const require = createRequire(import.meta.url);
const { chromium } = require(path.join(repoRoot, 'frontend/node_modules/playwright'));

const FPS = 60;
const DURATION_S = 60;
const TOTAL_FRAMES = FPS * DURATION_S; // 3600 frames
const WORKERS = Math.min(6, Math.max(2, Math.floor(os.cpus().length / 2)));

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
};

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
      resolve({ server, port: server.address().port });
    });
  });
}

async function renderFrames(port) {
  await fs.rm(framesDir, { recursive: true, force: true });
  await fs.mkdir(framesDir, { recursive: true });

  const executablePath = resolveChromiumPath();
  console.log(`Launching ${WORKERS} parallel WebGL render workers for ${TOTAL_FRAMES} frames (${DURATION_S}s @ ${FPS}fps)...`);

  const startMs = Date.now();
  let completed = 0;
  const chunkSize = Math.ceil(TOTAL_FRAMES / WORKERS);

  const workerTasks = Array.from({ length: WORKERS }, async (_, workerIdx) => {
    const fStart = workerIdx * chunkSize;
    const fEnd = Math.min(TOTAL_FRAMES, fStart + chunkSize);
    if (fStart >= fEnd) return;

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
        '--disable-dev-shm-usage',
      ],
    });

    try {
      const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 });
      await page.goto(`http://127.0.0.1:${port}/index.html?t=0`, { waitUntil: 'networkidle' });
      await page.waitForFunction(() => window.__ATLAS_READY__ === true, null, { timeout: 25000 });

      for (let f = fStart; f < fEnd; f++) {
        const t = f / FPS;
        await page.evaluate(async (sec) => {
          window.renderAt(sec);
          await new Promise((r) => requestAnimationFrame(r));
        }, t);

        const outPath = path.join(framesDir, `frame-${String(f).padStart(5, '0')}.jpg`);
        await page.screenshot({ path: outPath, type: 'jpeg', quality: 96 });
        completed++;
        if (completed % 300 === 0 || completed === TOTAL_FRAMES) {
          const elapsedS = (Date.now() - startMs) / 1000;
          const fpsRate = completed / Math.max(0.1, elapsedS);
          const eta = (TOTAL_FRAMES - completed) / Math.max(0.1, fpsRate);
          console.log(`Progress: ${completed}/${TOTAL_FRAMES} (${((completed / TOTAL_FRAMES) * 100).toFixed(1)}%) · ${fpsRate.toFixed(1)} frames/s · ETA ${eta.toFixed(0)}s`);
        }
      }
    } finally {
      await browser.close();
    }
  });

  await Promise.all(workerTasks);
  console.log(`All ${TOTAL_FRAMES} frames rendered in ${((Date.now() - startMs) / 1000).toFixed(1)}s.`);
}

async function encodeMp4() {
  await fs.mkdir(finalDir, { recursive: true });
  const audioPath = path.join(cacheDir, 'soundtrack.wav');
  const outMp4 = path.join(finalDir, 'product-demo.mp4');

  console.log('Encoding 1920x1080 @ 60fps H.264 MP4 + 48kHz AAC stereo audio...');
  await execFileAsync('ffmpeg', [
    '-y',
    '-framerate', String(FPS),
    '-i', path.join(framesDir, 'frame-%05d.jpg'),
    '-i', audioPath,
    '-vf', 'scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p',
    '-c:v', 'libx264',
    '-preset', 'medium',
    '-crf', '16',
    '-pix_fmt', 'yuv420p',
    '-color_range', 'tv',
    '-colorspace', 'bt709',
    '-color_primaries', 'bt709',
    '-color_trc', 'bt709',
    '-c:a', 'aac',
    '-b:a', '256k',
    '-ar', '48000',
    '-movflags', '+faststart',
    '-shortest',
    outMp4,
  ]);
  console.log(`Encoded ${outMp4}`);
  return outMp4;
}

async function createVerificationSheet(mp4Path) {
  const checkPng = path.join(finalDir, 'check-sheet.png');
  // Decode 16 evenly spaced frames directly from the final MP4 and tile into 4x4 grid
  await execFileAsync('ffmpeg', [
    '-y',
    '-i', mp4Path,
    '-vf', 'fps=16/60,scale=480:270,tile=4x4:padding=8:margin=12:color=0xf2f5fa',
    '-frames:v', '1',
    checkPng,
  ]);
  console.log(`Generated decoded verification sheet: ${checkPng}`);
}

async function writeFinalPlayerHtml() {
  const chapters = [
    { t: 0, label: '01 · 星图觉醒' },
    { t: 7, label: '02 · 流程画布' },
    { t: 15, label: '03 · 角色与 Skills' },
    { t: 22, label: '04 · 3D 并行取证' },
    { t: 31, label: '05 · 补答与续跑' },
    { t: 39, label: '06 · 原文级审核' },
    { t: 47, label: '07 · Skill 进化' },
    { t: 55, label: '08 · 品牌定版' },
  ];

  const html = `<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Deep Research Agent · 星图工作台 产品宣传片 (v9)</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      min-height: 100vh;
      background: linear-gradient(180deg, #f8faff 0%, #eef3fb 100%);
      color: #141822;
      font-family: "Noto Sans SC", "Segoe UI", -apple-system, sans-serif;
      padding: 40px 28px 64px;
      display: flex;
      flex-direction: column;
      align-items: center;
    }
    .wrap { width: 100%; max-width: 1180px; }
    header { display: flex; justify-content: space-between; align-items: flex-end; gap: 16px; margin-bottom: 22px; }
    h1 { font-size: 28px; font-weight: 700; letter-spacing: -0.02em; }
    .sub { font-size: 14px; color: #545e72; margin-top: 6px; }
    .spec { font-size: 12.5px; color: #0068d6; font-weight: 600; background: rgba(0,104,214,0.09); padding: 6px 13px; border-radius: 999px; }
    .player-shell {
      background: #ffffff;
      border: 1px solid rgba(15, 32, 68, 0.1);
      border-radius: 22px;
      padding: 14px;
      box-shadow: 0 28px 80px rgba(15, 32, 68, 0.12);
    }
    video { width: 100%; display: block; border-radius: 14px; background: #f6f8fc; }
    .chapters {
      margin-top: 18px;
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
    }
    .ch-btn {
      border: 1px solid rgba(15, 32, 68, 0.1);
      background: #ffffff;
      color: #202838;
      padding: 8px 14px;
      border-radius: 999px;
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
      transition: all 0.15s ease;
    }
    .ch-btn:hover { border-color: #0068d6; color: #0068d6; background: #f2f8ff; }
    .note { margin-top: 18px; font-size: 12.5px; color: #667085; line-height: 1.6; }
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div>
        <h1>Deep Research Agent · 星图工作台 产品宣传片（v9）</h1>
        <p class="sub">Three.js 3D 光学星图 × 液态磨砂玻璃 UI · 含原创合成配乐与精准交互音效</p>
      </div>
      <span class="spec">1920×1080 · 60fps · 60s</span>
    </header>
    <div class="player-shell">
      <video id="demo-video" controls preload="metadata" poster="../keyframes/01-awakening.png">
        <source src="./product-demo.mp4" type="video/mp4" />
      </video>
      <div class="chapters">
        ${chapters.map((c) => `<button class="ch-btn" data-t="${c.t}">${c.label}</button>`).join('')}
      </div>
    </div>
    <p class="note">
      * 合成产品演示 · 流程节奏已压缩以便 60 秒内完整呈现；Skill 持续优化部分为机制闭环示意，详见仓库 README 与 docs/skill-evolution.md。
    </p>
  </div>
  <script>
    const video = document.getElementById('demo-video');
    document.querySelectorAll('.ch-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        video.currentTime = Number(btn.dataset.t);
        video.play();
      });
    });
  </script>
</body>
</html>`;
  await fs.writeFile(path.join(finalDir, 'index.html'), html, 'utf-8');
  console.log(`Wrote player page: ${path.join(finalDir, 'index.html')}`);
}

async function main() {
  const { server, port } = await startStaticServer(__dirname);
  try {
    await renderFrames(port);
    const mp4Path = await encodeMp4();
    await createVerificationSheet(mp4Path);
    await writeFinalPlayerHtml();
  } finally {
    server.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
