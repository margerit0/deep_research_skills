# 原生收件箱测试传输失败定位（2026-12-28）

本次定位对应 `submission-api.spec.ts` 的 `super agent: inbox restores two native researches and targets the inactive one`。原测试全量为 31 通过、1 失败；这些历史记录继续保留。

## 原失败链条

1. 两个初始研究正常受理并结束，各有一个等待补答的任务。
2. 刷新后从收件箱打开第一条、非当前会话中的待答任务。补答请求的研究、任务和前一提交身份均正确。
3. 2026-12-28 21:37:32.676（Asia/Shanghai），补答 POST 在 31.213 毫秒内以 `net::ERR_NO_BUFFER_SPACE` 失败，没有 HTTP 响应、受理回执或第三个原生运行。
4. 测试只等待 `page.waitForRequest()`，检查请求内容后立即轮询服务端。这个事件只能证明请求创建，不能证明发送成功。
5. 服务端对未受理的提交返回 404／`submission_unknown`，轮询代码读取不存在的 `status` 得到 `undefined`，25 秒后断言超时。因此最终测试错误掩盖了更早的浏览器传输错误。

原 trace 的浏览器网络记录共 206 项：198 个 200、5 个 404、2 个 WebSocket 101，以及唯一的失败 POST。错误发生后仍有页面帧；不支持将这次失败解释为测试退出时取消请求。31 毫秒也不符合前端 15 秒 `AbortSignal.timeout()`。

## 底层错误的证据边界

Chromium 的 Windows 网络错误映射将 WinSock `WSAENOBUFS` 映射为 `ERR_NO_BUFFER_SPACE`。Microsoft 将该错误说明为套接字操作无法获得缓冲资源或队列已满。它不能单独证明端口耗尽、应用内存泄漏或哪个进程占用了资源。

核对原失败时段 21:25–21:45 的 System 日志，没有匹配的 4227、4231 或 2004 事件；查询结果明确为 `NoMatchingEventsFound`，不是读取权限错误。当前 IPv4 TCP 动态端口范围为 49152–65535，共 16384 个。当前快照和本次运行中的连接指标只反映本次环境，不能代替历史失败瞬间的系统遥测。

本机当前原生测试使用 Google Chrome `159.0.8154.113`，Windows 为 `10.0.26300`。Chromium 官方问题 `572515601` 已确认 Windows 的 `TcpPortRandomizationWin`／`SO_RANDOMIZE_PORT` 会触发偶发 `WSAENOBUFS`，修复自 `161.0.8219.0` 开始。测试命令没有显式关闭该特性。

完整运行结束后，本机做了两轮独立的 IPv4 绑定对照，每轮各 65536 次：默认绑定均为零错误；开启 `SO_RANDOMIZE_PORT` 后分别出现 4／3 次 `bind` 的 `winerror=errno=10055`。始终只持有一个套接字，没有 `connect`、`listen` 或外部流量；两轮前后显式绑定 65535 均成功。默认绑定合计 131072 次无错误，随机绑定合计 131072 次出现 7 次 10055，排除了“必须先用尽端口才会触发此错误”的解释。

结合默认启用的随机端口特性、低于修复版本的 Chrome、本机受控复现和官方确认，最有依据的归因是 Windows 随机端口分配相关的 Chromium 上游缺陷。原失败没有 NetLog，不能证明当时恰好选中了官方报告讨论的 65535 边界端口，也不能将本次全量通过解释为本机浏览器缺陷已消除。

## 测试修正

增加 `assertBrowserSubmissionAccepted()`，先等待 `request.response()`：

- 没有 HTTP 响应时，立即报告 `request.failure().errorText`，不进入不存在的回执轮询。
- 有响应时检查 HTTP 成功以及 thread、research、turn 归属，再等待业务执行结束。
- 该检查应用于本用例的两个初始 POST 和目标补答 POST；保留原有任务、来源与其他研究不变的断言。

新增原生受控用例：仅拦截目标待答任务的补答 POST 并用 `route.abort('failed')` 制造 `ERR_FAILED`。它验证真实浏览器传输失败会被准确识别，两条原研究及待答任务保持不变，两条研究各只有一个原生运行。该注入没有制造或复现系统级 `ERR_NO_BUFFER_SPACE`，也没有增加自动重发。

可选 `ATLAS_NATIVE_NETLOG_DIR` 为原生测试启用 Chromium NetLog，每个工作进程使用独立文件。运行脚本每 3 秒记录 TCP 状态、动态端口数量和可用内存。产品提交接口、恢复协议和 Windows 设置均未修改。

## 本次验证

针对正常补答与受控失败的两个原生用例：2 通过，49.2 秒。原生模型与检索均为替身。目标运行采样 17 次，动态端口数量最大为 194，可用内存最低为 7432843264 字节；未观察到原错误重现。

完整工作区的原生文件包含原有 32 项和新增受控用例，共 33 项。一次完整执行为 33 通过、0 失败、0 跳过、0 flaky，耗时 12.9 分钟。该结果独立于旧 31／1 和针对性 2／0，不合并历史次数。本次 258 次采样的动态端口数量最高 369，可用内存最低 6914158592 字节；440228 项 NetLog 事件包含 1692 次 TCP 连接尝试，没有 `ERR_NO_BUFFER_SPACE` 或 `os_error=10055`。所有 33 份 fixture 证据均声明模型和检索替身，原失败 trace SHA 保持不变。

本次完整运行对应含其他未提交变更的当前工作区。本次提交只包含请求结果验证、受控故障用例、可选 NetLog 和本文；未混入原有 Scope 用例和 import 移动。没有在排除其他工作区改动后的提交版本上重新执行完整原生文件。

前端 typecheck 已通过，OpenSpec 主规范严格校验为 12 通过。此次仅修正测试对既有受理行为的验证及失败诊断，没有新增产品行为；`openspec list` 没有活动变更。测试等待 HTTP 的诊断缺口已修复，Windows／Chromium 的上游环境问题仍须使用包含官方修复的浏览器版本处理；当前 159 版本仍有同类偶发风险。

## 证据与复现

- 原失败诊断：`.local/report-e2e-test5/native-inbox-final8-diagnosis.json`。
- 原 trace：`frontend/test-results/submission-api-super-agent-be777-nd-targets-the-inactive-one/trace.zip`，未覆盖。
- 本次基线与源文件副本：`.local/native-inbox-investigation-2026-12-28/baseline.json`、`submission-api.before.ts`。
- 本次针对性结果：`.local/native-inbox-investigation-2026-12-28/target/`。
- 本次完整运行结果：`.local/native-inbox-investigation-2026-12-28/full/`。
- 完整运行交叉审计：`.local/native-inbox-investigation-2026-12-28/full-audit.json`。
- 两轮单套接字对照：`.local/native-inbox-investigation-2026-12-28/winsock-random-port-probe.json`、`winsock-random-port-confirm.json`；对应脚本为同目录的 `probe_random_ports.py`、`probe_random_ports_confirm.py`。脚本拒绝覆盖结果并要求完整原生运行已经结束。

仓库根目录的复现脚本使用新的本地替身端口与独立输出目录，完整模式只执行一次：

```powershell
.venv\Scripts\python.exe -X utf8 .local/native-inbox-investigation-2026-12-28/run.py full
```

该脚本拒绝覆盖既有结果目录。原生 fixture 会核对自身身份和替身状态；本次未调用真实模型或检索服务。

参考：[Chromium Windows 网络错误映射](https://chromium.googlesource.com/chromium/src/net/+/master/base/net_errors_win.cc)、[Windows Sockets 错误码](https://learn.microsoft.com/en-us/windows/win32/winsock/windows-sockets-error-codes)、[Playwright Request API](https://playwright.dev/docs/api/class-request)、[Windows 端口耗尽排查](https://learn.microsoft.com/en-us/troubleshoot/windows-client/networking/tcp-ip-port-exhaustion-troubleshooting)、[Chromium 随机端口已确认问题](https://issues.chromium.org/issues/572515601)。
