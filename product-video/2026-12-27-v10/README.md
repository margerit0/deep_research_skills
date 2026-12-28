# 星图工作台 V10 · 让每一份研究，都经得起追问

[打开本地播放器](final/index.html) · [封面](final/cover.png)

| 视频 | 推荐用途 | 输出 | 旁白字幕 |
| --- | --- | --- | --- |
| [90 秒主片](final/atlas-v10.mp4) | 展示完整选型故事 | 1080p60 · 56.8 MB | [SRT](final/narration.zh.srt) |
| [主片轻量版](final/atlas-v10-web.mp4) | README、作品集或分享 | 1080p30 · 9.4 MB | [SRT](final/narration.zh.srt) |
| [3 分钟技术版](final/atlas-v10-engineering.mp4) | 从 01:13 进入后端故障与证据核验测试 | 1080p30 · 36.8 MB | [SRT](final/engineering.zh.srt) |
| [30 秒预告](final/atlas-v10-trailer.mp4) | 快速介绍引用核验与补证 | 1080p60 · 7.9 MB | [SRT](final/trailer.zh.srt) |

四个文件均为 H.264 视频、AAC 立体声音频。成片已包含中文画内字幕，片尾直接呈现品牌与宣传语。SRT 供剪辑或辅助阅读使用。离线播放时保留整个 `final` 目录。

## 画面和数据的来源

- 云岚搜索、套餐、域名和条款均为虚构。第一句出现在待审核草稿里，目的是展示引用范围与结论不符。拍摄程序给当前工作台组件传入示例数据。界面特写、星图、指针、高亮和提示文字经过合成。流程画布使用[项目截图](../../docs/images/frontend-workflow-canvas.png)。操作和等待时间均有压缩。
- 选型故事展示正常待答、继续单项任务，以及允许补证时的修订重审。系统能否恢复取决于任务回执、原始配置、流程版本和检查点。补证需要后端许可的来源。参见[恢复规范](../../openspec/specs/submission-recovery/spec.md)和[核验规范](../../openspec/specs/report-review/spec.md)。
- 技术版 01:13–02:43 根据本次执行的[四项原生隔离测试](../../frontend/tests/submission-api.spec.ts)重绘。后端确实停止并重新启动，搜索与模型使用固定响应。[计数摘要](studio/evidence.json)仅保存测试所需的状态和调用数字。画面中的两次重启对照分别对应执行中断和正常待答，后两项另测修订恢复及修订被拒。
- 主片 01:19.6 和技术版 02:49.6 的数字取自 [2026-12-07 CPython 补证复验](../../docs/super-agent-verification.md)。该次从存档候选稿恢复，读取一页官方文档，发起五次模型 HTTP 请求，未新增 Worker 或 Tavily 搜索。该记录仅说明这个样本的恢复过程。Skill 优化部分展示评估与晋升机制。
- 普通话重配版使用本地 [Kokoro 1.1 中文模型](https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh)及 [sherpa-onnx 模型包](https://k2-fsa.github.io/sherpa/onnx/tts/pretrained_models/kokoro.html)。38 句固定同一男声和同一风格向量，声调与词组按 [读音表](studio/reading.txt) 指定。配乐和操作音效保留 Sound 原始素材，预告使用连续配乐。三份混音 WAV 放在 `studio/media`。
- 按字幕窗口测量双声道人声，主片 22 句的响度范围为 −16.99 至 −16.65 LUFS，技术增补段 16 句为 −16.98 至 −16.59 LUFS。最终 MP4 的综合响度为 −17.0 至 −17.1 LUFS。替换音轨前后四份 H.264 视频流逐一校验一致。

## 本地制作

使用 Windows、Chrome、Node 22、仓库前端依赖、Python 3 和 FFmpeg。以下命令在本目录执行，重新导出会覆盖本目录同名成片。使用随附的画面和混音即可渲染。

```powershell
$env:TECH = '0'
$env:FPS = '60'
node studio/render.mjs --render
node studio/render.mjs --cover
python studio/export.py main
$env:TECH = '1'
$env:FPS = '30'
node studio/render.mjs --render
python studio/export.py extended
python studio/subtitles.py
node studio/check-player.mjs
```

- 修改镜头可编辑 `studio/film.js` 和 `studio/engineering.js`。两段时间线各长 90 秒，技术段插入到主片第 73 秒。对应字幕在 `cues.json` 与 `engineering.json`。只看指定秒数时可运行 `node studio/render.mjs 6 26 44 71`，预览图写入缓存。
- `node studio/capture.mjs` 可从当前前端重新拍摄，修改产品界面后可能需要重新定位高亮。它只挂载展示组件，没有调用真实研究服务。
- 重新配音时，在本机用 `cache/audioenv/Scripts/python.exe studio/narrate.py` 合成，再用同一 Python 执行 `studio/remix.py`。脚本从本机缓存读取模型包、配乐和音效，输出到 `cache/dub`，便于先回听再替换。主片、预告、技术插段混音文件依次为 `main.wav`、`short.wav`、`tech.wav`，分别对应 `studio/media` 中的 `mix.wav`、`trailer.wav`、`engineering.wav`。已交付的成片与常规渲染无需重新生成音频。
- 本次四个 MP4 均通过完整解码。已核对声音、剪接点与抽样画面。Chrome 播放器检查通过全部 23 个章节跳转，并检查了 390 像素宽页面。未在外部托管页面或实体手机上测试。

## 复核技术版

从仓库根目录启动，使用独立端口和输出路径。测试会主动中断它创建的后端，过程中可能出现本地代理断连提示。

```powershell
$env:ATLAS_SUBMISSION_API = '1'
$env:ATLAS_SUBMISSION_PORT = '29087'
$env:ATLAS_TEST_PORT = '29187'
$env:ATLAS_BACKEND_URL = 'http://127.0.0.1:29087'
npm.cmd --prefix frontend test -- tests/submission-api.spec.ts --grep 'super agent: (persist A|resume only B)|report native: supplement revision (after-write-restart|rejected)' --reporter=list --workers 1 --output=../product-video/2026-12-27-v10/cache/test-output
if ($LASTEXITCODE -eq 0) { python product-video/2026-12-27-v10/studio/evidence.py }
```
