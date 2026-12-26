# Deep Research Agent · 星图工作台 产品宣传片（v9）

- **成片母版 MP4**：[`final/product-demo.mp4`](final/product-demo.mp4)（1920×1080 · 60fps · 60.0s · H.264 High@L4.2 BT.709 `yuv420p` + 48kHz 256kbps AAC · `34.6 MB`）
- **轻量分发版 MP4（≤10 MB）**：[`final/product-demo-web.mp4`](final/product-demo-web.mp4)（1920×1080 · 60fps · 60.0s · H.264 High@L4.2 2-pass `slower` + 128kbps AAC · **`9.21 MiB / 9.65 MB`** · 相对母版 `SSIM 0.9923 / PSNR 44.28 dB`）
- **交互播放器（含 8 镜章节快捷跳转）**：[`final/index.html`](final/index.html)
- **成片解码校验图（4×4 · 16 帧）**：[`final/check-sheet.png`](final/check-sheet.png)
- **已确认的关键分镜样帧画廊**：[`keyframes/index.html`](keyframes/index.html) · [`keyframes/contact-sheet.png`](keyframes/contact-sheet.png)

## 制作架构

- **3D 视觉引擎**：`studio/scene3d.js`（Three.js 瓷白光学工作室三点柔光箱 + 物理高光陶瓷/蓝宝石材质 + 8 幕定制 3D 星图场景与连续相机运镜）
- **液态玻璃 UI 与 60fps 确定性动效**：`studio/styles.css` + `studio/scenes_ui.js`（逐字键入、画布节点吸附与边线绘制、Skills 渐进加载、多研究员并行轨迹联动、收件箱定向补答与检查点 100% 复用、激光原文审核与补证重审、Skill 四门控进化闭环）
- **原创配乐与同步 UI 音效**：`studio/generate-audio.py`（NumPy 合成 48kHz 立体声明亮氛围电子配乐 + 精准时间轴微交互音效）

## 一键复现

```bash
# 1. 安装 Three.js（仅隔离在 studio/ 内，不改动主项目依赖）
(cd product-video/2026-12-11-v9/studio && npm install)

# 2. 重新生成 8 张关键分镜样帧（可选）
node product-video/2026-12-11-v9/studio/render-keyframes.mjs

# 3. 合成 60 秒立体声配乐与音效
python product-video/2026-12-11-v9/studio/generate-audio.py

# 4. 6 路并发渲染 3600 帧 (60fps) 并压制最终 MP4
node product-video/2026-12-11-v9/studio/render-video.mjs
```
