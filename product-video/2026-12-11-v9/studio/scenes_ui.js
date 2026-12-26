const CHAPTERS = [
  { num: '01', en: 'AWAKENING', start: 0, end: 7 },
  { num: '02', en: 'WORKFLOW CANVAS', start: 7, end: 15 },
  { num: '03', en: 'ROUTING & SKILLS', start: 15, end: 22 },
  { num: '04', en: 'PARALLEL RESEARCH', start: 22, end: 31 },
  { num: '05', en: 'RESILIENCE & INBOX', start: 31, end: 39 },
  { num: '06', en: 'SOURCE REVIEW', start: 39, end: 47 },
  { num: '07', en: 'SKILL EVOLUTION', start: 47, end: 55 },
  { num: '08', en: 'ATLAS WORKSPACE', start: 55, end: 60 },
];

const QUERY_TEXT = '深度对比 2025 主流 AI 搜索产品的技术路线、商业模式与隐私风险，附可核验原文来源。';

function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v));
}

function easeOutCubic(x) {
  const t = clamp(x, 0, 1);
  return 1 - Math.pow(1 - t, 3);
}

function easeOutBack(x) {
  const t = clamp(x, 0, 1);
  const c1 = 1.45;
  const c3 = c1 + 1;
  return 1 + c3 * Math.pow(t - 1, 3) + c1 * Math.pow(t - 1, 2);
}

function smoothstep(e0, e1, x) {
  const u = clamp((x - e0) / (e1 - e0), 0, 1);
  return u * u * (3 - 2 * u);
}

function sceneOpacity(t, start, end, fade = 0.55) {
  const fin = smoothstep(start - 0.15, start + fade, t);
  const fout = 1 - smoothstep(end - fade, end + 0.15, t);
  return clamp(fin * fout, 0, 1);
}

function staggerEnter(el, t, start, dur = 0.65, dy = 18) {
  if (!el) return;
  const p = easeOutCubic((t - start) / dur);
  el.style.opacity = p.toFixed(4);
  el.style.transform = `translate3d(0, ${((1 - p) * dy).toFixed(2)}px, 0)`;
}

export function mountAtlasUI(root) {
  root.innerHTML = `
    <!-- Persistent Minimal Light Glass HUD -->
    <div class="hud-top" id="hud-top">
      <div class="hud-brand">
        <div class="hud-brand-mark">*</div>
        <span class="hud-brand-text">Deep Research Agent</span>
        <span class="hud-brand-sub">星图工作台 · Atlas Workspace</span>
      </div>
      <div class="hud-chapter">
        <span class="hud-chapter-num" id="hud-ch-num">01 / 08</span>
        <span id="hud-ch-en">AWAKENING</span>
      </div>
    </div>
    <div class="hud-progress-track">
      <div class="hud-progress-fill" id="hud-progress"></div>
    </div>

    <!-- ============================================================
         SCENE 01 · 星图觉醒：从开放问题出发 (0 - 7s)
         ============================================================ -->
    <section class="scene-layer" id="scene-01">
      <div class="s1-top-badge" id="s1-badge">
        <span class="eyebrow-dot" style="color:#0068d6"></span>
        <span>LangGraph Multi-Agent Research Platform</span>
      </div>

      <div class="s1-title-block" id="s1-title-block">
        <h1 class="s1-main-title">Deep Research Agent · 星图工作台</h1>
        <p class="s1-sub-title">把开放问题，变成可编排、可追溯、可核验的深度研究。</p>
      </div>

      <div class="s1-search-shell" id="s1-search-shell">
        <div id="s1-send-ripple" style="position:absolute;right:46px;top:42px;width:44px;height:44px;border-radius:50%;border:2.5px solid #0068d6;opacity:0;pointer-events:none;transform:translate(50%,-50%) scale(1);"></div>
        <div class="s1-search-row">
          <div class="s1-search-icon">*</div>
          <div class="s1-search-text">
            <span id="s1-typed"></span><span class="s1-cursor" id="s1-cursor"></span>
          </div>
          <div class="s1-send-btn" id="s1-send-btn">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">
              <path d="M12 19V5"></path><path d="m5 12 7-7 7 7"></path>
            </svg>
          </div>
        </div>
        <div class="s1-search-meta">
          <div class="s1-meta-chips">
            <span class="s1-chip s1-chip-accent">按角色路由模型 · 6 角色</span>
            <span class="s1-chip">Skills · 自动按需加载</span>
            <span class="s1-chip">原文级来源审核</span>
          </div>
          <span>星图工作台 · 真实研究模式</span>
        </div>
      </div>
    </section>

    <!-- ============================================================
         SCENE 02 · 自由编排：研究流程画布 (7 - 15s)
         ============================================================ -->
    <section class="scene-layer" id="scene-02">
      <div class="s2-copy" id="s2-copy">
        <div class="eyebrow"><span class="eyebrow-dot"></span>WORKFLOW CANVAS</div>
        <h2 class="headline">可视化流程画布</h2>
        <p class="subline">画布设计怎么跑，运行图谱看实际怎么跑。发布即锁定不可变版本。</p>

        <div class="s2-bullets">
          <div class="s2-bullet" id="s2-b1">
            <div class="s2-bullet-icon">1</div>
            <div>
              <div class="s2-bullet-title">拖拽插入扩展处理节点</div>
              <div class="s2-bullet-desc">在并行研究前加入「研究计划优化」，在报告前加入「材料整理」。</div>
            </div>
          </div>
          <div class="s2-bullet" id="s2-b2">
            <div class="s2-bullet-icon">2</div>
            <div>
              <div class="s2-bullet-title">节点级处理要求定制</div>
              <div class="s2-bullet-desc">选中任意扩展节点，直接编写合并规则、去重标准与来源保留约束。</div>
            </div>
          </div>
          <div class="s2-bullet" id="s2-b3">
            <div class="s2-bullet-icon">3</div>
            <div>
              <div class="s2-bullet-title">结构校验 · 不可变版本发布</div>
              <div class="s2-bullet-desc">发起研究后全程绑定已发布版本，澄清、重试与恢复始终一致。</div>
            </div>
          </div>
        </div>
      </div>

      <div class="s2-window-wrap" id="s2-window-wrap">
        <div class="apple-window" style="width:100%;height:100%;">
          <div class="wf-topbar">
            <div class="wf-title-row">
              <span style="font-size:13px;color:#6b7280;">流程管理 / 编辑流程</span>
              <span class="wf-title">行业洞察 · 深度研究</span>
              <span class="pill pill-light-green" id="wf-pub-pill"><span class="dot-live"></span>已发布 v1.0</span>
            </div>
            <div class="wf-actions">
              <div class="wf-btn">保存</div>
              <div class="wf-btn wf-btn-valid" id="wf-valid-btn">✓ 结构校验通过</div>
              <div class="wf-btn wf-btn-publish">↗ 使用此版本发起研究</div>
            </div>
          </div>

          <div class="wf-body">
            <div class="wf-palette">
              <div class="wf-sec-label">基础流程</div>
              <div class="wf-pal-item"><span>澄清需求</span><span style="color:#1e7a56">✓</span></div>
              <div class="wf-pal-item"><span>研究简报</span><span style="color:#9ca3af">锁定</span></div>
              <div class="wf-pal-item"><span>研究协调子流程</span><span style="color:#9ca3af">锁定</span></div>
              <div class="wf-pal-item"><span>最终报告</span><span style="color:#9ca3af">锁定</span></div>

              <div class="wf-sec-label">研究处理扩展</div>
              <div class="wf-pal-item ext"><span>+ 研究计划优化</span><span>已加入</span></div>
              <div class="wf-pal-item ext"><span>+ 材料整理</span><span>选中中</span></div>

              <div class="wf-sec-label">系统节点</div>
              <div class="wf-pal-item"><span>开始 · 初始化 · 结束</span></div>
            </div>

            <div class="wf-canvas">
              <svg class="wf-canvas-svg" viewBox="0 0 750 794" fill="none">
                <defs>
                  <linearGradient id="wf-edge-grad" gradientUnits="userSpaceOnUse" x1="180" y1="334" x2="544" y2="656">
                    <stop offset="0%" stop-color="#0068d6" />
                    <stop offset="100%" stop-color="#1e7a56" />
                  </linearGradient>
                  <filter id="wf-glow" filterUnits="userSpaceOnUse" x="0" y="0" width="750" height="794">
                    <feGaussianBlur stdDeviation="2.8" result="blur" />
                    <feMerge><feMergeNode in="blur" /><feMergeNode in="SourceGraphic" /></feMerge>
                  </filter>
                </defs>

                <path d="M 180 118 L 180 182" stroke="#8b9ab0" stroke-width="2.2" />
                <path d="M 180 264 L 180 334" stroke="#8b9ab0" stroke-width="2.2" />
                <path id="wf-e1" d="M 296 376 L 428 376" stroke="url(#wf-edge-grad)" stroke-width="2.8" stroke-dasharray="140" filter="url(#wf-glow)" />
                <path id="wf-e2" d="M 544 416 L 544 494" stroke="url(#wf-edge-grad)" stroke-width="2.8" stroke-dasharray="90" filter="url(#wf-glow)" />
                <path id="wf-e3" d="M 428 536 L 296 536" stroke="url(#wf-edge-grad)" stroke-width="2.8" stroke-dasharray="140" filter="url(#wf-glow)" />
                <path id="wf-e4" d="M 180 578 L 180 656" stroke="url(#wf-edge-grad)" stroke-width="2.8" stroke-dasharray="90" filter="url(#wf-glow)" />
                <path d="M 296 698 L 428 698" stroke="#1e7a56" stroke-width="2.6" />
                <path d="M 296 224 L 428 224" stroke="#9ca8bc" stroke-width="2" stroke-dasharray="6 5" />

                <circle cx="180" cy="182" r="3.5" fill="#8b9ab0" />
                <circle cx="180" cy="334" r="3.5" fill="#8b9ab0" />
                <circle cx="428" cy="376" r="4" fill="#0068d6" />
                <circle cx="544" cy="494" r="4" fill="#1e7a56" />
                <circle cx="296" cy="536" r="4" fill="#0068d6" />
                <circle cx="180" cy="656" r="4" fill="#1e7a56" />
                <circle cx="428" cy="698" r="4" fill="#1e7a56" />

                <circle id="wf-pulse-1" cx="362" cy="376" r="5.5" fill="#0068d6" filter="url(#wf-glow)" />
                <circle id="wf-pulse-2" cx="362" cy="536" r="5.5" fill="#1e7a56" filter="url(#wf-glow)" />
              </svg>

              <div class="wf-node" style="left:64px;top:38px;">
                <div class="wf-node-head"><span>▶ 开始 · 研究初始化</span><span class="pill pill-light-blue" style="padding:2px 7px;font-size:10px;">系统</span></div>
                <div class="wf-node-sub">绑定模型与 Skills 配置快照</div>
              </div>

              <div class="wf-node" style="left:64px;top:182px;">
                <div class="wf-node-head"><span>澄清需求</span><span style="color:#1e7a56;font-size:12px;">可选</span></div>
                <div class="wf-node-sub">识别开放问题边界，必要时追问</div>
              </div>

              <div class="wf-node" style="left:428px;top:182px;border-style:dashed;opacity:0.86;">
                <div class="wf-node-head"><span>等待用户回答</span></div>
                <div class="wf-node-sub">同一会话无缝继续</div>
              </div>

              <div class="wf-node" style="left:64px;top:334px;">
                <div class="wf-node-head"><span>研究简报</span><span style="color:#868892;font-size:11px;">基础</span></div>
                <div class="wf-node-sub">定义目标、维度与来源约束</div>
              </div>

              <div class="wf-node added" id="wf-node-plan" style="left:428px;top:334px;">
                <div class="wf-node-head"><span>✦ 研究计划优化</span><span class="pill pill-light-green" style="padding:2px 7px;font-size:10px;">新增扩展</span></div>
                <div class="wf-node-sub">细化子课题拆分与验证路径</div>
              </div>

              <div class="wf-node" style="left:428px;top:494px;">
                <div class="wf-node-head"><span>研究协调子流程</span><span class="pill pill-light-blue" style="padding:2px 7px;font-size:10px;">并行</span></div>
                <div class="wf-node-sub">Supervisor + 多 Researcher 委派</div>
              </div>

              <div class="wf-node selected" id="wf-node-org" style="left:64px;top:494px;">
                <div class="wf-node-head"><span>✦ 材料整理</span><span class="pill pill-light-blue" style="padding:2px 7px;font-size:10px;">编辑中</span></div>
                <div class="wf-node-sub">按主题去重归类 · 保留全部原文来源</div>
              </div>

              <div class="wf-node" style="left:64px;top:656px;">
                <div class="wf-node-head"><span>最终报告</span><span style="color:#1e7a56;font-size:11px;">含审核</span></div>
                <div class="wf-node-sub">Writer 写作 · Reviewer 原文核验</div>
              </div>

              <div class="wf-node added" style="left:428px;top:656px;">
                <div class="wf-node-head"><span>✓ 结束 · 交付报告</span></div>
                <div class="wf-node-sub">带已核验编号来源输出</div>
              </div>
            </div>

            <div class="wf-inspector" id="wf-inspector">
              <div style="display:flex;align-items:center;justify-content:space-between;">
                <span style="font-size:15px;font-weight:700;color:#16181f;">节点属性</span>
                <span class="pill pill-light-blue">可选扩展节点</span>
              </div>
              <div>
                <div class="wf-field-label">节点名称</div>
                <div style="padding:9px 12px;border-radius:10px;background:#ffffff;border:1px solid rgba(20,30,50,0.1);font-size:14px;font-weight:600;color:#16181f;">材料整理</div>
              </div>
              <div>
                <div class="wf-field-label">处理要求（注入压缩角色执行）</div>
                <div class="wf-textarea">
                  按「技术路线 / 商业模式 / 隐私风险」三轴整理并行研究笔记，合并重复发现，保留不同观点及完整原始 URL 摘录，不覆盖原始证据。
                </div>
              </div>
              <div class="wf-info-box">
                <div style="font-weight:600;color:#1c2536;margin-bottom:4px;">使用模型角色：COMPRESSION</div>
                沿用本轮研究受理时锁定的模型与 Skills 配置，支持断点检查点复用。
              </div>
              <div class="wf-verified-banner" id="wf-verified-banner">
                ✓ 校验通过 · 无环路、无断链<br/>
                已发布为不可变版本 <strong>v1.0</strong>，可直接发起研究。
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- ============================================================
         SCENE 03 · 按角色路由模型 & Skills 渐进式披露 (15 - 22s)
         ============================================================ -->
    <section class="scene-layer" id="scene-03">
      <div class="s3-header">
        <div class="eyebrow" style="justify-content:center;"><span class="eyebrow-dot"></span>ROLE ROUTING &amp; PROGRESSIVE SKILLS</div>
        <h2 class="headline headline-sm">按角色路由模型 · 按需加载 Skills</h2>
        <p class="subline">6 大研究角色可独立配置模型端点；研究员先见索引，执行时再动态加载专业方法论。</p>
      </div>

      <div class="s3-grid">
        <div class="apple-window s3-panel" id="s3-left">
          <div class="s3-panel-head">
            <span class="s3-panel-title">按角色配置本轮模型</span>
            <span class="pill pill-light-blue">后端隔离凭据</span>
          </div>
          <div class="s3-role-row" id="s3-r0">
            <div><div class="s3-role-name">Scope · 范围界定</div><div class="s3-role-sub">需求澄清与研究简报</div></div>
            <span class="s3-model-tag">SCOPING_MODEL</span>
          </div>
          <div class="s3-role-row active" id="s3-r1">
            <div><div class="s3-role-name">Supervisor · 研究协调</div><div class="s3-role-sub">拆分子课题与批次调度</div></div>
            <span class="s3-model-tag">SUPERVISOR_MODEL</span>
          </div>
          <div class="s3-role-row active" id="s3-r2">
            <div><div class="s3-role-name">Researcher · 并行研究员</div><div class="s3-role-sub">Skills 加载与 Tavily 取证</div></div>
            <span class="s3-model-tag">RESEARCHER_MODEL</span>
          </div>
          <div class="s3-role-row" id="s3-r3">
            <div><div class="s3-role-name">Summarization · 网页摘要</div><div class="s3-role-sub">提取关键摘录并保留原文</div></div>
            <span class="s3-model-tag">SUMMARIZATION</span>
          </div>
          <div class="s3-role-row" id="s3-r4">
            <div><div class="s3-role-name">Compression · 笔记压缩</div><div class="s3-role-sub">结构化压缩 · 失败不丢原文</div></div>
            <span class="s3-model-tag">COMPRESSION</span>
          </div>
          <div class="s3-role-row active" id="s3-r5">
            <div><div class="s3-role-name">Writer &amp; Reviewer · 最终报告</div><div class="s3-role-sub">报告成文与原文逐项核验</div></div>
            <span class="s3-model-tag">FINAL_REPORT</span>
          </div>
        </div>

        <div class="glass-dark s3-center-brief" id="s3-center">
          <div class="s3-brief-kicker">SCOPE · 研究简报已生成</div>
          <div class="s3-brief-title">3 路并行研究维度已锁定</div>
          <div class="s3-brief-body">
            已明确对比标的、评估维度与一手信源约束，自动为不同子课题匹配对应 Skill 方法论并下发至并行研究员。
          </div>
        </div>

        <div class="s3-skill-stack" id="s3-right">
          <div class="s3-skill-card" id="s3-sk0">
            <div>
              <div class="s3-skill-slug">product-comparison</div>
              <div class="s3-skill-desc">产品/服务横向对比：定价、架构、边界条件与多维权衡</div>
            </div>
            <span class="pill pill-blue" id="s3-sk0-pill"><span class="dot-live"></span>已按需加载</span>
          </div>
          <div class="s3-skill-card" id="s3-sk1">
            <div>
              <div class="s3-skill-slug">news-timeline</div>
              <div class="s3-skill-desc">时事与产品迭代时间线：按节点追踪政策与关键发布</div>
            </div>
            <span class="pill" style="background:rgba(15,28,56,0.06);color:#5c6475;">索引就绪</span>
          </div>
          <div class="s3-skill-card" id="s3-sk2">
            <div>
              <div class="s3-skill-slug">people-research</div>
              <div class="s3-skill-desc">人物背景与机构调研：履历、代表作与近期动态核实</div>
            </div>
            <span class="pill" style="background:rgba(15,28,56,0.06);color:#5c6475;">索引就绪</span>
          </div>
          <div class="s3-skill-card" id="s3-sk3">
            <div>
              <div class="s3-skill-slug">academic-research</div>
              <div class="s3-skill-desc">学术与科研方法论：论文检索、引用追溯与实验对照</div>
            </div>
            <span class="pill pill-green" id="s3-sk3-pill"><span class="dot-live"></span>已按需加载</span>
          </div>
        </div>
      </div>
    </section>

    <!-- ============================================================
         SCENE 04 · 3D 多智能体并行取证 + 实时运行图谱 (22 - 31s)
         ============================================================ -->
    <section class="scene-layer" id="scene-04">
      <div class="s4-copy">
        <div class="eyebrow"><span class="eyebrow-dot"></span>MULTI-AGENT PARALLEL RESEARCH</div>
        <h2 class="headline">多研究员并行取证</h2>
        <p class="subline">Supervisor 与 Manager 协同拆解调度，隔离上下文同步检索，每一步实时可见。</p>
      </div>

      <div class="s4-float-tag" id="s4-tag0" style="left:82px;top:678px;">
        <div class="s4-float-tag-title"><span class="dot-live" style="color:#0068d6"></span>Supervisor · Manager</div>
        <div class="s4-float-tag-sub">ConductResearch × 3 · 批次配额调度</div>
      </div>

      <div class="s4-float-tag" id="s4-tag1" style="left:888px;top:156px;border-color:rgba(15,125,86,0.38);">
        <div class="s4-float-tag-title"><span class="dot-live" style="color:#0f7d56"></span>研究员 01 · 技术路线</div>
        <div class="s4-float-tag-sub">academic-research · 已完成 · 6 条原文</div>
      </div>

      <div class="s4-float-tag" id="s4-tag2" style="left:896px;top:402px;border-color:rgba(0,104,214,0.42);">
        <div class="s4-float-tag-title"><span class="dot-live" style="color:#0068d6"></span>研究员 02 · 商业模式</div>
        <div class="s4-float-tag-sub">product-comparison · tavily_search 第 2 轮</div>
      </div>

      <div class="s4-float-tag" id="s4-tag3" style="left:878px;top:908px;border-color:rgba(91,82,232,0.38);">
        <div class="s4-float-tag-title"><span class="dot-live" style="color:#5b52e8"></span>研究员 03 · 隐私与风险</div>
        <div class="s4-float-tag-sub">compress_research · 证据归集整理中</div>
      </div>

      <div class="apple-window s4-workspace-card" id="s4-workspace">
        <div class="s4-ws-head">
          <div class="s4-ws-title">星图工作台 · 运行图谱</div>
          <span class="pill pill-light-blue"><span class="dot-live"></span>协作研究 · 第 2 轮</span>
        </div>

        <div class="s4-graph-box">
          <div class="s4-g-row">
            <div class="s4-g-node done">需求澄清<small>✓ 已确认范围</small></div>
            <div class="s4-g-node done">研究简报<small>✓ 已生成约束</small></div>
          </div>
          <div class="s4-g-cluster">
            <div style="font-size:11.5px;font-weight:600;color:#005ec4;margin-bottom:10px;">并行研究 · 子流程（Supervisor 已委派 3 方向）</div>
            <div class="s4-g-row">
              <div class="s4-g-node done">研究员 01<small>技术 · 已完成</small></div>
              <div class="s4-g-node running">研究员 02<small>商业 · 检索中</small></div>
              <div class="s4-g-node">研究员 03<small>隐私 · 整理中</small></div>
            </div>
          </div>
          <div class="s4-g-row" style="margin-top:12px;">
            <div class="s4-g-node" style="background:#f8f9fc;">最终报告 · Writer + Reviewer<small>等待研究笔记与原文证据汇聚</small></div>
          </div>
        </div>

        <div class="s4-inspector-box">
          <div class="s4-ws-head">
            <div>
              <div style="font-size:16px;font-weight:700;color:#16181f;">节点检查器 · 商业与增长</div>
              <div style="font-size:12px;color:#6b7280;margin-top:2px;">并行研究 / 研究员 02 · 隔离上下文</div>
            </div>
            <span class="pill pill-light-blue"><span class="dot-live"></span>执行中</span>
          </div>

          <div class="s4-metrics">
            <div class="s4-metric"><span>加载方法论</span><strong style="font-size:13px;color:#005ec4;">product-comparison</strong></div>
            <div class="s4-metric"><span>已保留原文</span><strong id="s4-src-count">5 篇</strong></div>
            <div class="s4-metric"><span>累计用时</span><strong id="s4-timer">36.4 s</strong></div>
          </div>

          <div class="s4-trace-list">
            <div class="s4-trace-item" id="s4-tr0"><span>00:04 · <code>load_skill("product-comparison")</code></span><span style="color:#1e7a56;font-weight:600;">✓ 已加载</span></div>
            <div class="s4-trace-item" id="s4-tr1"><span>00:14 · <code>tavily_search</code> 定价与订阅分层</span><span style="color:#1e7a56;font-weight:600;">3 来源</span></div>
            <div class="s4-trace-item" id="s4-tr2" style="border-color:#0068d6;background:#eef6ff;"><span>00:28 · <code>tavily_search</code> 企业版营收与分发渠道</span><span style="color:#005ec4;font-weight:600;">● 检索中</span></div>
            <div class="s4-trace-item" id="s4-tr3"><span>00:35 · 保留可核对原文 → <code>compress_research</code></span><span style="color:#6b7280;">待压缩</span></div>
          </div>
        </div>
      </div>
    </section>

    <!-- ============================================================
         SCENE 05 · 韧性调度：断点恢复 & 收件箱定向补答 (31 - 39s)
         ============================================================ -->
    <section class="scene-layer" id="scene-05">
      <div class="s5-copy">
        <div class="eyebrow" style="color:#b4640a;"><span class="eyebrow-dot"></span>CHECKPOINT &amp; TARGETED INBOX</div>
        <h2 class="headline">单任务补答 · 断点续跑</h2>
        <p class="subline">每项子任务独立持久化。中断不丢成果，卡点进收件箱精准补答，只续这一项。</p>
      </div>

      <div class="s5-task-strip">
        <div class="glass-dark s5-task-row reused" id="s5-t1">
          <div>
            <div style="font-size:15px;font-weight:700;color:#0f5138;">任务 A · 技术路线架构对比</div>
            <div style="font-size:12.5px;color:#2f6d55;margin-top:3px;">结论与 6 份原文已落盘检查点 · 恢复阶段直接复用</div>
          </div>
          <span class="pill pill-green">✓ 持久化复用</span>
        </div>
        <div class="glass-dark s5-task-row waiting" id="s5-t2">
          <div>
            <div style="font-size:15px;font-weight:700;color:#784205;">任务 B · 商业模式与企业定价核查</div>
            <div style="font-size:12.5px;color:#8c5412;margin-top:3px;">研究员发起任务级追问 → 已路由至工作台收件箱</div>
          </div>
          <span class="pill pill-amber" id="s5-t2-pill"><span class="dot-live"></span>已补答 · 续跑中</span>
        </div>
        <div class="glass-dark s5-task-row" id="s5-t3">
          <div>
            <div style="font-size:15px;font-weight:700;color:#141822;">任务 C · 隐私合规与数据留存政策</div>
            <div style="font-size:12.5px;color:#545e72;margin-top:3px;">独立 Worker 从 SQLite 队列领取执行 · 共享 URL 原文缓存</div>
          </div>
          <span class="pill pill-blue">Worker 执行中</span>
        </div>
      </div>

      <div class="apple-window s5-inbox-card" id="s5-inbox">
        <div class="s5-inbox-top">
          <div style="display:flex;align-items:center;gap:12px;">
            <div style="width:36px;height:36px;border-radius:11px;background:rgba(180,118,24,0.14);color:#9a6016;display:grid;place-items:center;font-weight:800;font-size:17px;">✉</div>
            <div>
              <div style="font-size:20px;font-weight:700;color:#16181f;">工作台收件箱 · 任务级定向补答</div>
              <div style="font-size:13px;color:#6b7280;margin-top:2px;">仅阻塞单项任务，不影响其他已完成或并行中的研究员</div>
            </div>
          </div>
          <span class="pill pill-light-amber">来自：任务 B · 研究员 02</span>
        </div>

        <div class="s5-question-box" id="s5-qbox">
          <div class="s5-q-label">● 研究员请求确认口径边界</div>
          <div class="s5-q-text">
            「商业模式对比」是否需要包含各产品针对中国大陆企业客户的 API 按量计费与私有化部署报价，还是仅对比公开 SaaS 订阅档位？
          </div>
        </div>

        <div class="s5-reply-box" id="s5-rbox">
          <div>
            <div style="font-size:12px;font-weight:700;color:#005ec4;margin-bottom:5px;">你的定向补答（将单独标注归因）</div>
            <div class="s5-reply-text">
              重点对比公开 SaaS 个人/团队订阅档位与 API 按量定价，私有化部署仅备注是否提供即可。
            </div>
          </div>
          <div class="s5-reply-btn" id="s5-reply-btn">✓ 提交并继续任务 B</div>
        </div>

        <div class="s5-checkpoint-bar" id="s5-cpbar">
          <div>
            <div style="font-size:15px;font-weight:700;color:#105e40;">检查点增量续跑已生效</div>
            <div style="font-size:13px;color:#2f7559;margin-top:3px;">沿用原任务 ID 与来源约束 · 已完成任务 A 零重复调用</div>
          </div>
          <div style="display:flex;gap:32px;">
            <div class="s5-cp-stat"><strong id="s5-reuse-pct">100%</strong><span>已完成成果复用</span></div>
            <div class="s5-cp-stat"><strong>0 次</strong><span>多余搜索开销</span></div>
          </div>
        </div>

        <div id="s5-arch-grid" style="margin-top:20px;display:grid;grid-template-columns:repeat(3,1fr);gap:14px;">
          <div style="padding:15px 16px;border-radius:14px;background:#ffffff;border:1px solid rgba(25,35,55,0.08);">
            <div style="font-size:11.5px;color:#6b7280;font-weight:600;">后端重启断点恢复</div>
            <div style="font-size:14.5px;font-weight:700;color:#16181f;margin-top:5px;">保留已完成成果</div>
            <div style="font-size:12px;color:#5c6270;margin-top:3px;">未发出任务续跑，回执未知跳过</div>
          </div>
          <div style="padding:15px 16px;border-radius:14px;background:#ffffff;border:1px solid rgba(25,35,55,0.08);">
            <div style="font-size:11.5px;color:#6b7280;font-weight:600;">独立 Worker 队列</div>
            <div style="font-size:14.5px;font-weight:700;color:#16181f;margin-top:5px;">SQLite 领取与续租</div>
            <div style="font-size:12px;color:#5c6270;margin-top:3px;">多进程共享并发配额与原文缓存</div>
          </div>
          <div style="padding:15px 16px;border-radius:14px;background:#ffffff;border:1px solid rgba(25,35,55,0.08);">
            <div style="font-size:11.5px;color:#6b7280;font-weight:600;">Manager 缺证改派</div>
            <div style="font-size:14.5px;font-weight:700;color:#16181f;margin-top:5px;">换策略精准复查</div>
            <div style="font-size:12px;color:#5c6270;margin-top:3px;">沿用原任务 ID 与同源约束</div>
          </div>
        </div>
      </div>
    </section>

    <!-- ============================================================
         SCENE 06 · 报告交付：逐条原文审核与补证重审 (39 - 47s)
         ============================================================ -->
    <section class="scene-layer" id="scene-06">
      <div class="s6-header">
        <div>
          <div class="eyebrow" style="color:#0f7d56;"><span class="eyebrow-dot"></span>SOURCE-LEVEL REPORT REVIEW</div>
          <h2 class="headline headline-sm">原文级来源审核 · 缺证可补重审</h2>
        </div>
        <div class="pill pill-green" id="s6-pass-pill" style="padding:10px 18px;font-size:14px;">
          <span class="dot-live"></span>Reviewer 逐项核验通过 · 100% 断言可溯源
        </div>
      </div>

      <div class="apple-window s6-report-window" id="s6-report">
        <div class="s6-scan-glow" id="s6-scan-glow" style="top:110px;"></div>
        <div class="s6-scan-line" id="s6-scan-line" style="top:188px;"></div>

        <div class="s6-rep-top">
          <div>
            <div class="s6-rep-title">2025 主流 AI 搜索产品深度对比研究报告</div>
            <div style="font-size:13px;color:#6b7280;margin-top:4px;">Writer 汇总成文 · Reviewer 对照原始网页摘录逐项审核</div>
          </div>
          <span class="pill pill-light-green">✓ 审核通过 · 可核验交付</span>
        </div>

        <div class="s6-rep-section">
          <div class="s6-rep-h3">一、技术路线与检索架构差异</div>
          <p class="s6-rep-p">
            主流 AI 搜索已从单轮 RAG 演进为多步规划与工具路由混合架构：头部产品通过低延迟索引与流式引文绑定降低幻觉率<span class="cite-badge cite-ok">[1] 原文核验</span>，并在复杂长尾问题上自动触发多子查询并行聚合<span class="cite-badge cite-ok">[2] 原文核验</span>。
          </p>
        </div>

        <div class="s6-rep-section">
          <div class="s6-rep-h3">二、商业模式与订阅分层</div>
          <p class="s6-rep-p">
            按用户确认的研究口径<span class="cite-badge cite-user">用户补答归因</span>，个人 Pro 订阅普遍锚定在 $20/月区间，团队版叠加数据不用于训练承诺与统一账单管理；API 层则按请求次数与检索深度分层计费<span class="cite-badge cite-ok">[1] 原文核验</span>。
          </p>
        </div>

        <div class="s6-claim-highlight" id="s6-claim-hl">
          <div style="font-size:12px;font-weight:700;color:#126a48;margin-bottom:4px;">✦ 补证修订已通过复审（复用原稿 · 零重新研究）</div>
          <strong>隐私与企业数据留存边界：</strong>三家代表厂商均在企业级条款中声明默认关闭对话用于基础模型训练，并提供零数据留存（Zero Data Retention）配置接口<span class="cite-badge cite-new">[3] 新补官方文档 · 已核验</span>。
        </div>

        <div class="s6-rep-section" style="margin-top:18px;">
          <div class="s6-rep-h3">三、核心维度原文核验对照摘要</div>
          <table class="s6-mini-table">
            <thead>
              <tr><th>评估维度</th><th>已核验结论摘要</th><th>来源与状态</th></tr>
            </thead>
            <tbody>
              <tr><td><strong>检索架构</strong></td><td>多步规划 + 实时流式引文锚定，复杂查询自动拆分并行检索</td><td><span class="cite-badge cite-ok">[1][2] 通过</span></td></tr>
              <tr><td><strong>计费模式</strong></td><td>个人 $20/月 + API 按检索深度与请求次数分层计费</td><td><span class="cite-badge cite-user">补答</span> <span class="cite-badge cite-ok">[1]</span></td></tr>
              <tr><td><strong>企业隐私</strong></td><td>默认退出训练数据回流，企业版支持零留存与审计日志</td><td><span class="cite-badge cite-new">[3] 补证通过</span></td></tr>
            </tbody>
          </table>
        </div>

        <div style="margin-top:20px;display:flex;align-items:center;justify-content:space-between;padding-top:14px;border-top:1px solid rgba(25,35,55,0.08);font-size:13px;color:#5c6270;">
          <span>引用断言核验：<strong id="s6-check-count">12 / 12 通过</strong></span>
          <span>外部原文保留：<strong>14 份</strong> · 用户补答：<strong>1 条单独标注</strong></span>
        </div>
      </div>

      <div class="s6-side-stack">
        <div class="glass-dark s6-ev-card" id="s6-ev1">
          <div style="display:flex;align-items:center;justify-content:space-between;">
            <span style="font-size:15px;font-weight:700;color:#141822;">[1] 已核验原文摘录</span>
            <span class="pill pill-green">✓ 与正文断言一致</span>
          </div>
          <div class="s6-ev-quote">
            “Enterprise tier enforces zero-retention API endpoints and excludes customer queries from foundation model training by default...”
          </div>
          <div class="s6-ev-url">https://docs.example-ai-search.com/enterprise/security</div>
        </div>

        <div class="glass-dark s6-ev-card" id="s6-ev2">
          <div style="display:flex;align-items:center;justify-content:space-between;">
            <span style="font-size:15px;font-weight:700;color:#141822;">用户补答 · 独立来源归因</span>
            <span class="pill pill-blue">来自收件箱 · 任务 B</span>
          </div>
          <div style="margin-top:9px;font-size:13.5px;color:#4a5366;line-height:1.58;">
            Reviewer 将用户补答与公开网页证据严格区分标注，避免把主观约束混同为客观第三方来源。
          </div>
        </div>

        <div class="glass-dark s6-supplement-card" id="s6-ev3">
          <div style="display:flex;align-items:center;justify-content:space-between;">
            <span style="font-size:16px;font-weight:700;color:#0e5b3f;">添加证据并重审 · 闭环交付</span>
            <span class="pill pill-green">✓ 修订后通过</span>
          </div>
          <div style="margin-top:9px;font-size:13.5px;color:#285a46;line-height:1.58;">
            草稿若因单项缺证卡住审核，直接提交已许可的 HTTPS 官方文档补充核验。系统保留原稿与既有研究笔记，仅做受约束局部修订再审。
          </div>
          <div class="s6-supp-actions">
            <span class="s6-supp-pill" style="background:rgba(15,125,86,0.12);color:#0e6545;border:1px solid rgba(15,125,86,0.28);">+ 已注入官方条款 [3]</span>
            <span class="s6-supp-pill" style="background:rgba(15,28,56,0.06);color:#2a3345;">新增 Tavily 调用：0</span>
          </div>
        </div>
      </div>
    </section>

    <!-- ============================================================
         SCENE 07 · 评估驱动的 Skill 自动进化闭环 (47 - 55s)
         ============================================================ -->
    <section class="scene-layer" id="scene-07">
      <div class="s7-header">
        <div class="eyebrow" style="justify-content:center;color:#5b52e8;"><span class="eyebrow-dot"></span>EVALUATION-DRIVEN SKILL EVOLUTION</div>
        <h2 class="headline headline-sm">评估驱动的 Skill 持续优化</h2>
        <p class="subline">从失败证据归因到独立数据集配对验证，让研究方法论有据可依、可控演进。</p>
      </div>

      <svg style="position:absolute;inset:0;width:1920px;height:1080px;pointer-events:none;" viewBox="0 0 1920 1080" fill="none">
        <path id="s7-l1" d="M 562 374 L 680 374 L 748 432" stroke="rgba(0,104,214,0.45)" stroke-width="1.8" stroke-dasharray="6 6" />
        <path id="s7-l2" d="M 1358 374 L 1240 374 L 1172 432" stroke="rgba(91,82,232,0.45)" stroke-width="1.8" stroke-dasharray="6 6" />
        <path id="s7-l3" d="M 562 848 L 690 848 L 764 704" stroke="rgba(2,132,199,0.45)" stroke-width="1.8" stroke-dasharray="6 6" />
        <path id="s7-l4" d="M 1358 848 L 1230 848 L 1156 704" stroke="rgba(15,125,86,0.48)" stroke-width="1.8" stroke-dasharray="6 6" />
      </svg>

      <div class="s7-center-badge" id="s7-center">
        <div style="font-family:var(--font-mono);font-size:13px;color:#0068d6;font-weight:700;">product-comparison</div>
        <div style="font-size:18px;font-weight:700;color:#141822;margin-top:4px;">门控进化闭环</div>
        <div style="font-size:12px;color:#586274;margin-top:4px;">SQLite 全程追溯 · Markdown 报告</div>
      </div>

      <div class="glass-dark s7-card" id="s7-g1" style="left:72px;top:278px;">
        <div class="s7-step-num">GATE 01 · DIAGNOSE</div>
        <div class="s7-card-title">开发集失败证据 → 诊断归因</div>
        <div class="s7-card-desc">
          保留实际 <code style="color:#0058bd;font-weight:600;">load_skill</code> 正文、工具轨迹与逐项反馈；严格区分方法论内容缺陷与检索/基础设施噪声，仅内容归因成立才允许修订。
        </div>
      </div>

      <div class="glass-dark s7-card" id="s7-g2" style="right:72px;top:278px;border-color:rgba(91,82,232,0.28);">
        <div class="s7-step-num" style="color:#5b52e8;">GATE 02 · CANDIDATE DIFF</div>
        <div class="s7-card-title">生成候选方法论修订</div>
        <div class="s7-card-desc">每轮最多生成 2 个候选修订，保存完整正文、diff 变更与预期改善说明：</div>
        <div class="s7-diff">
          <div class="diff-del">- 检索产品功能与大致价格区间</div>
          <div class="diff-add">+ 优先核查官方定价页与适用条件，缺一手源时标注第三方佐证</div>
        </div>
      </div>

      <div class="glass-dark s7-card" id="s7-g3" style="left:72px;bottom:108px;border-color:rgba(2,132,199,0.28);">
        <div class="s7-step-num" style="color:#0284c7;">GATE 03 · ISOLATED VALIDATION</div>
        <div class="s7-card-title">选择集冻结 → 独立最终集验证</div>
        <div class="s7-card-desc">
          开发集、选择集、最终测试集严格隔离。固定模型与预算配对比较覆盖度、来源支持度、回归与成本；最终反馈永不回流生成器。
        </div>
      </div>

      <div class="glass-dark s7-card" id="s7-g4" style="right:72px;bottom:108px;border-color:rgba(15,125,86,0.32);">
        <div class="s7-step-num" style="color:#0f7d56;">GATE 04 · PROMOTE &amp; ROLLBACK</div>
        <div class="s7-card-title">人工审阅 · 显式晋升 / 回退</div>
        <div class="s7-card-desc">
          默认停在通过报告，不静默上线。操作者审阅后显式执行 <code style="color:#0e6f4c;font-weight:600;">promote</code> 生效并自动归档旧版，随时可一键 <code style="color:#9c5607;font-weight:600;">rollback</code>。
        </div>
      </div>

      <div class="s7-footnote">
        机制闭环展示 · 开发 / 选择 / 最终测试集严格分置 · 证据不足时自动返回 insufficient_evidence 拦截晋升
      </div>
    </section>

    <!-- ============================================================
         SCENE 08 · 品牌定版收尾 (55 - 60s)
         ============================================================ -->
    <section class="scene-layer" id="scene-08">
      <h1 class="s8-title" id="s8-title">Deep Research Agent</h1>
      <div class="s8-brand-zh" id="s8-zh">星 图 工 作 台</div>
      <p class="s8-slogan" id="s8-slogan">让深度研究的每一步，可见、可编排、可核验。</p>
      <div class="s8-tags" id="s8-tags">
        <span class="s8-tag">LangGraph 多智能体</span>
        <span class="s8-tag">可视化研究流程画布</span>
        <span class="s8-tag">Skills 渐进式披露</span>
        <span class="s8-tag">原文级来源审核与续跑</span>
      </div>
    </section>
  `;

  const $ = (id) => document.getElementById(id);
  const hudTop = $('hud-top');
  const hudChNum = $('hud-ch-num');
  const hudChEn = $('hud-ch-en');
  const hudProgress = $('hud-progress');

  const layers = [
    $('scene-01'), $('scene-02'), $('scene-03'), $('scene-04'),
    $('scene-05'), $('scene-06'), $('scene-07'), $('scene-08'),
  ];

  // Cached element handles for 60fps zero-layout-thrash animation
  const s1Badge = $('s1-badge');
  const s1Title = $('s1-title-block');
  const s1Search = $('s1-search-shell');
  const s1Typed = $('s1-typed');
  const s1Cursor = $('s1-cursor');
  const s1SendBtn = $('s1-send-btn');
  const s1Ripple = $('s1-send-ripple');

  const s2Win = $('s2-window-wrap');
  const s2B1 = $('s2-b1'), s2B2 = $('s2-b2'), s2B3 = $('s2-b3');
  const wfNodePlan = $('wf-node-plan'), wfNodeOrg = $('wf-node-org');
  const wfE1 = $('wf-e1'), wfE2 = $('wf-e2'), wfE3 = $('wf-e3'), wfE4 = $('wf-e4');
  const wfPulse1 = $('wf-pulse-1'), wfPulse2 = $('wf-pulse-2');
  const wfVerifiedBanner = $('wf-verified-banner'), wfPubPill = $('wf-pub-pill');

  const s3Rows = [0, 1, 2, 3, 4, 5].map((i) => $(`s3-r${i}`));
  const s3Center = $('s3-center');
  const s3Sk0 = $('s3-sk0'), s3Sk1 = $('s3-sk1'), s3Sk2 = $('s3-sk2'), s3Sk3 = $('s3-sk3');
  const s3Sk0Pill = $('s3-sk0-pill'), s3Sk3Pill = $('s3-sk3-pill');

  const s4Tags = [0, 1, 2, 3].map((i) => $(`s4-tag${i}`));
  const s4Timer = $('s4-timer'), s4SrcCount = $('s4-src-count');
  const s4Traces = [0, 1, 2, 3].map((i) => $(`s4-tr${i}`));

  const s5T1 = $('s5-t1'), s5T2 = $('s5-t2'), s5T3 = $('s5-t3');
  const s5T2Pill = $('s5-t2-pill'), s5Qbox = $('s5-qbox'), s5Rbox = $('s5-rbox');
  const s5ReplyBtn = $('s5-reply-btn'), s5CpBar = $('s5-cpbar'), s5ReusePct = $('s5-reuse-pct');
  const s5ArchGrid = $('s5-arch-grid');

  const s6ScanLine = $('s6-scan-line'), s6ScanGlow = $('s6-scan-glow');
  const s6Ev1 = $('s6-ev1'), s6Ev2 = $('s6-ev2'), s6Ev3 = $('s6-ev3');
  const s6PassPill = $('s6-pass-pill'), s6CheckCount = $('s6-check-count');

  const s7G1 = $('s7-g1'), s7G2 = $('s7-g2'), s7G3 = $('s7-g3'), s7G4 = $('s7-g4');
  const s7Center = $('s7-center');
  const s7Lines = [1, 2, 3, 4].map((i) => $(`s7-l${i}`));

  const s8Title = $('s8-title'), s8Zh = $('s8-zh'), s8Slogan = $('s8-slogan'), s8Tags = $('s8-tags');

  function update(t) {
    const progress = clamp(t / 60, 0, 1);
    hudProgress.style.width = `${(progress * 100).toFixed(3)}%`;

    let activeCh = CHAPTERS[0];
    for (const ch of CHAPTERS) {
      if (t >= ch.start && t < ch.end) {
        activeCh = ch;
        break;
      }
    }
    if (t >= 60) activeCh = CHAPTERS[7];
    hudChNum.textContent = `${activeCh.num} / 08`;
    hudChEn.textContent = activeCh.en;

    const outroFade = 1 - smoothstep(55.5, 57.0, t);
    hudTop.style.opacity = (0.3 + 0.7 * outroFade).toFixed(4);

    CHAPTERS.forEach((ch, idx) => {
      const op = idx === 7 ? smoothstep(54.8, 55.9, t) : sceneOpacity(t, ch.start, ch.end, 0.55);
      const el = layers[idx];
      if (op > 0.002) {
        el.classList.add('active');
        el.style.opacity = op.toFixed(4);
        const enterY = (1 - smoothstep(ch.start - 0.1, ch.start + 0.85, t)) * 20;
        const exitY = idx === 7 ? 0 : smoothstep(ch.end - 0.55, ch.end + 0.15, t) * -16;
        el.style.transform = `translate3d(0, ${(enterY + exitY).toFixed(2)}px, 0)`;
      } else {
        el.classList.remove('active');
        el.style.opacity = '0';
      }
    });

    // ---------------- SCENE 01: Awakening & Typewriter & Send Ripple ----------------
    if (t < 8) {
      staggerEnter(s1Badge, t, 0.25, 0.7, 14);
      staggerEnter(s1Title, t, 0.5, 0.85, 22);
      staggerEnter(s1Search, t, 0.85, 0.85, 26);

      const p = clamp((t - 1.25) / 3.7, 0, 1);
      const chars = Math.floor(p * QUERY_TEXT.length);
      s1Typed.textContent = QUERY_TEXT.slice(0, chars);
      s1Cursor.style.opacity = t > 5.35 ? '0' : Math.sin(t * 9) > -0.2 ? '1' : '0.15';

      // Send click micro-bounce & expanding optical ripple at t=5.4s
      const clickP = clamp((t - 5.35) / 0.9, 0, 1);
      if (clickP > 0) {
        const press = clickP < 0.18 ? 1 - (clickP / 0.18) * 0.1 : 0.9 + Math.min(1, (clickP - 0.18) / 0.22) * 0.1;
        s1SendBtn.style.transform = `scale(${press.toFixed(3)})`;
        const ripScale = 1 + easeOutCubic(clickP) * 2.8;
        s1Ripple.style.opacity = ((1 - clickP) * 0.75).toFixed(3);
        s1Ripple.style.transform = `translate(50%,-50%) scale(${ripScale.toFixed(3)})`;
      } else {
        s1SendBtn.style.transform = 'scale(1)';
        s1Ripple.style.opacity = '0';
      }
    }

    // ---------------- SCENE 02: Workflow Canvas Build & Edge Draw ----------------
    if (t >= 6.5 && t <= 16) {
      const pWin = easeOutCubic((t - 7.1) / 1.1);
      const rotY = -12 + pWin * 4.5 + Math.sin((t - 7) * 0.45) * 0.7;
      s2Win.style.transform = `rotateY(${rotY.toFixed(2)}deg) rotateX(3.2deg) translate3d(${((1 - pWin) * 45).toFixed(1)}px, 0, 0)`;

      staggerEnter(s2B1, t, 7.6, 0.65, 16);
      staggerEnter(s2B2, t, 8.0, 0.65, 16);
      staggerEnter(s2B3, t, 8.4, 0.65, 16);

      // Extension nodes pop in smoothly
      const pPlan = easeOutBack((t - 8.3) / 0.75);
      wfNodePlan.style.opacity = clamp(pPlan, 0, 1).toFixed(3);
      wfNodePlan.style.transform = `scale(${(0.86 + 0.14 * pPlan).toFixed(3)})`;

      const pOrg = easeOutBack((t - 9.1) / 0.75);
      wfNodeOrg.style.opacity = clamp(pOrg, 0, 1).toFixed(3);
      wfNodeOrg.style.transform = `scale(${(0.86 + 0.14 * pOrg).toFixed(3)})`;

      // Draw edges sequentially
      wfE1.style.strokeDashoffset = ((1 - easeOutCubic((t - 8.5) / 0.6)) * 140).toFixed(1);
      wfE2.style.strokeDashoffset = ((1 - easeOutCubic((t - 8.9) / 0.5)) * 90).toFixed(1);
      wfE3.style.strokeDashoffset = ((1 - easeOutCubic((t - 9.3) / 0.6)) * 140).toFixed(1);
      wfE4.style.strokeDashoffset = ((1 - easeOutCubic((t - 9.8) / 0.5)) * 90).toFixed(1);

      const u = ((t - 7) * 0.58) % 1;
      wfPulse1.setAttribute('cx', (296 + u * 132).toFixed(1));
      wfPulse2.setAttribute('cx', (428 - u * 132).toFixed(1));

      const pPub = easeOutCubic((t - 10.6) / 0.7);
      wfVerifiedBanner.style.opacity = pPub.toFixed(3);
      wfVerifiedBanner.style.transform = `translateY(${((1 - pPub) * 10).toFixed(1)}px)`;
      wfPubPill.style.opacity = easeOutCubic((t - 10.4) / 0.6).toFixed(3);
    }

    // ---------------- SCENE 03: Role Routing & Progressive Skills ----------------
    if (t >= 14.5 && t <= 23) {
      s3Rows.forEach((row, i) => staggerEnter(row, t, 15.3 + i * 0.14, 0.55, 14));
      staggerEnter(s3Center, t, 16.4, 0.75, 18);

      const skList = [s3Sk0, s3Sk1, s3Sk2, s3Sk3];
      skList.forEach((el, i) => {
        const p = easeOutCubic((t - (15.5 + i * 0.18)) / 0.6);
        el.style.opacity = p.toFixed(3);
      });

      // Dynamic progressive activation of product-comparison (t=17.0s) & academic-research (t=17.9s)
      const act0 = easeOutBack((t - 17.0) / 0.65);
      if (act0 > 0.05) {
        s3Sk0.classList.add('loaded');
        s3Sk0.style.transform = `translate3d(${(-18 * act0).toFixed(1)}px, 0, 0)`;
        s3Sk0Pill.style.opacity = clamp(act0, 0, 1).toFixed(3);
      } else {
        s3Sk0.classList.remove('loaded');
        s3Sk0.style.transform = 'translate3d(0,0,0)';
      }

      const act3 = easeOutBack((t - 17.8) / 0.65);
      if (act3 > 0.05) {
        s3Sk3.classList.add('loaded');
        s3Sk3.style.borderColor = 'rgba(15,125,86,0.42)';
        s3Sk3.style.background = 'linear-gradient(145deg,#ffffff,#eefbf5)';
        s3Sk3.style.transform = `translate3d(${(-18 * act3).toFixed(1)}px, 0, 0)`;
        s3Sk3Pill.style.opacity = clamp(act3, 0, 1).toFixed(3);
      } else {
        s3Sk3.classList.remove('loaded');
        s3Sk3.style.transform = 'translate3d(0,0,0)';
      }
    }

    // ---------------- SCENE 04: 3D Multi-Agent Parallel & Live Inspector ----------------
    if (t >= 21.5 && t <= 32) {
      s4Tags.forEach((tag, i) => staggerEnter(tag, t, 22.4 + i * 0.28, 0.65, 14));
      const elapsed = 28.4 + Math.max(0, t - 22.0) * 1.15;
      s4Timer.textContent = `${elapsed.toFixed(1)} s`;
      const srcs = Math.min(7, 3 + Math.floor(Math.max(0, t - 23.0) / 1.8));
      s4SrcCount.textContent = `${srcs} 篇`;

      s4Traces.forEach((tr, i) => staggerEnter(tr, t, 22.9 + i * 0.45, 0.55, 10));
    }

    // ---------------- SCENE 05: Targeted Inbox Clarification & Checkpoint Resume ----------------
    if (t >= 30.5 && t <= 40) {
      staggerEnter(s5T1, t, 31.4, 0.6, 14);
      staggerEnter(s5T2, t, 31.8, 0.6, 14);
      staggerEnter(s5T3, t, 32.2, 0.6, 14);

      staggerEnter(s5Qbox, t, 31.6, 0.65, 14);
      staggerEnter(s5Rbox, t, 33.0, 0.7, 16);

      // Submit button subtle confirmation press at t=34.4s
      const subP = clamp((t - 34.35) / 0.4, 0, 1);
      if (subP > 0 && subP < 1) {
        const s = 1 - Math.sin(subP * Math.PI) * 0.05;
        s5ReplyBtn.style.transform = `scale(${s.toFixed(3)})`;
      } else {
        s5ReplyBtn.style.transform = 'scale(1)';
      }

      staggerEnter(s5CpBar, t, 34.45, 0.65, 14);
      const pct = Math.round(easeOutCubic((t - 34.5) / 0.9) * 100);
      s5ReusePct.textContent = `${pct}%`;
      s5T2Pill.innerHTML = t < 34.4 ? '<span class="dot-live"></span>等待收件箱补答' : '<span class="dot-live"></span>已补答 · 续跑中';
      staggerEnter(s5ArchGrid, t, 35.1, 0.7, 14);
    }

    // ---------------- SCENE 06: Laser Verification Scan & Supplement Review ----------------
    if (t >= 38.5 && t <= 48) {
      const pScan = clamp((t - 39.6) / 5.4, 0, 1);
      const y = 104 + easeOutCubic(pScan) * 538;
      s6ScanLine.style.top = `${y.toFixed(1)}px`;
      s6ScanGlow.style.top = `${(y - 78).toFixed(1)}px`;

      const verifiedCount = Math.min(12, Math.max(2, Math.round(2 + easeOutCubic(pScan) * 10)));
      s6CheckCount.textContent = `${verifiedCount} / 12 通过`;

      staggerEnter(s6Ev1, t, 40.4, 0.65, 16);
      staggerEnter(s6Ev2, t, 41.6, 0.65, 16);
      staggerEnter(s6Ev3, t, 42.9, 0.7, 18);

      const pPass = easeOutBack((t - 43.8) / 0.6);
      s6PassPill.style.opacity = clamp(pPass, 0, 1).toFixed(3);
      s6PassPill.style.transform = `scale(${(0.9 + 0.1 * pPass).toFixed(3)})`;
    }

    // ---------------- SCENE 07: Skill Evolution Ring & Clockwise 4 Gates ----------------
    if (t >= 46.5 && t <= 56) {
      staggerEnter(s7Center, t, 47.4, 0.7, 12);
      staggerEnter(s7G1, t, 47.8, 0.65, 18);
      staggerEnter(s7G2, t, 48.5, 0.65, 18);
      staggerEnter(s7G3, t, 49.2, 0.65, 18);
      staggerEnter(s7G4, t, 49.9, 0.65, 18);

      const dashShift = -((t - 47) * 32);
      s7Lines.forEach((l) => {
        if (l) l.style.strokeDashoffset = dashShift.toFixed(1);
      });
    }

    // ---------------- SCENE 08: Brand Outro ----------------
    if (t >= 54.5) {
      staggerEnter(s8Title, t, 55.2, 0.85, 22);
      staggerEnter(s8Zh, t, 55.6, 0.8, 18);
      staggerEnter(s8Slogan, t, 56.0, 0.8, 16);
      staggerEnter(s8Tags, t, 56.5, 0.85, 14);
    }
  }

  return { update };
}
