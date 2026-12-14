/* MC Copilot 前端 v1.8.8 · 此版本号与 main.py 的 app.version 同步，发版时一起改 */
(() => {
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  const state = {
    files: [],
    analysis: null,
    settings: null,
    chat: [],
    commands: [],
    cmdCat: "全部",
  };

  const VIEW_META = {
    dashboard: ["服务概览", "上传日志，30 秒定位问题"],
    logs: ["日志诊断", "51 条规则逐行匹配，覆盖 MC 1.7–1.21"],
    chat: ["AI 助手", "结合你的日志上下文回答问题"],
    ping: ["服务器状态", "真实协议握手，读取 MOTD 与在线人数"],
    guide: ["连不上排查", "按现象逐步定位，给出可执行的检查项"],
    spark: ["性能分析", "解析 Spark 报告，定位吃掉主线程的插件"],
    configcheck: ["配置体检", "20 项规则检查 server.properties 与 Paper 配置"],
    config: ["配置生成", "按场景生成 server.properties"],
    flags: ["启动参数", "Aikar 参数，按内存自动适配"],
    motd: ["MOTD 编辑", "颜色、渐变与实时预览，输出可直接粘贴的配置"],
    icon: ["服务器图标", "校验 64×64，自动缩放并生成 server-icon.png"],
    commands: ["命令速查", "常用指令、权限等级与用途"],
  };

  /* ---------------- 通用 ---------------- */
  function toast(msg, isErr = false) {
    const el = $("#toast");
    el.textContent = msg;
    el.className = "toast show" + (isErr ? " err" : "");
    clearTimeout(el._t);
    el._t = setTimeout(() => (el.className = "toast"), 2600);
  }

  function switchView(name) {
    document.body.dataset.view = name;
    $$(".view").forEach((v) => v.classList.toggle("active", v.id === "view-" + name));
    $$(".nav-item:not(.nav-ext)").forEach((b) => b.classList.toggle("active", b.dataset.view === name));
    const meta = VIEW_META[name] || ["", ""];
    $("#pageTitle").textContent = meta[0];
    $("#pageSub").textContent = meta[1];
    window.scrollTo({ top: 0, behavior: isMobile() ? "auto" : "smooth" });
    syncMobileNav(name);
    closeSheet();
    // 手机端不自动聚焦，否则一进页面就弹键盘，把底部导航顶掉
    if (name === "chat" && !isMobile()) setTimeout(() => $("#chatInput").focus(), 200);
  }

  const isMobile = () => window.matchMedia("(max-width: 900px)").matches;

  /* ---------------- 移动端导航（底部标签栏 + 全部功能抽屉） ---------------- */
  const PRIMARY_VIEWS = ["dashboard", "logs", "chat", "ping"];
  let mnavBuilt = false;

  function buildMobileNav() {
    if (mnavBuilt) return;
    const nav = $(".nav");
    if (!nav) return;
    mnavBuilt = true;

    const items = $$(".nav-item:not(.nav-ext)", nav).map((b) => ({
      view: b.dataset.view,
      label: b.textContent.trim(),
      icon: (b.querySelector("svg") || { outerHTML: "" }).outerHTML,
    }));
    const primary = items.filter((i) => PRIMARY_VIEWS.includes(i.view));
    const others = items.filter((i) => !PRIMARY_VIEWS.includes(i.view));

    const tab = document.createElement("nav");
    tab.className = "mtab";
    tab.id = "mtab";
    tab.setAttribute("aria-label", "主导航");
    tab.innerHTML =
      primary.map((i) => `<button class="mtab-item" data-view="${i.view}">${i.icon}<span>${esc(i.label)}</span></button>`).join("") +
      `<button class="mtab-item" data-more="1" aria-haspopup="dialog" aria-expanded="false">
         <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="5" cy="12" r="1.5"/><circle cx="12" cy="12" r="1.5"/><circle cx="19" cy="12" r="1.5"/></svg>
         <span>更多</span>
       </button>`;
    document.body.appendChild(tab);

    const sheet = document.createElement("div");
    sheet.className = "msheet";
    sheet.id = "msheet";
    sheet.innerHTML = `
      <div class="msheet-panel" role="dialog" aria-modal="true" aria-label="全部功能">
        <div class="msheet-grip" aria-hidden="true"></div>
        <div class="msheet-head">
          <div>
            <b>全部功能</b>
            <small>${items.length} 个工具，全部免费</small>
          </div>
          <button class="msheet-close" aria-label="关闭">×</button>
        </div>
        <div class="msheet-body">
          <div class="msheet-group">诊断与排查</div>
          ${primary.map((i) => `<button class="msheet-item" data-view="${i.view}">${i.icon}<span>${esc(i.label)}</span></button>`).join("")}
          <div class="msheet-group">工具箱</div>
          ${others.map((i) => `<button class="msheet-item" data-view="${i.view}">${i.icon}<span>${esc(i.label)}</span></button>`).join("")}
          <div class="msheet-group">其他</div>
          <button class="msheet-item msheet-fb" data-feedback="1">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M21 11.5a8.4 8.4 0 0 1-9 8.4 9 9 0 0 1-3.8-.9L3 21l1.9-4.6A8.4 8.4 0 0 1 12 3a8.4 8.4 0 0 1 9 8.5z"/><path d="M12 8.2v.01M12 11v3.2"/></svg>
            <span>意见反馈</span>
          </button>
          <a class="msheet-item msheet-link" href="/errors">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 3l9 16H3z"/><path d="M12 9v5M12 16.5v.01"/></svg>
            <span>报错速查</span>
          </a>
        </div>
      </div>`;
    document.body.appendChild(sheet);

    tab.addEventListener("click", (e) => {
      if (e.target.closest("[data-more]")) return openSheet();
      const b = e.target.closest("[data-view]");
      if (b) switchView(b.dataset.view);
    });

    sheet.addEventListener("click", (e) => {
      if (e.target === sheet || e.target.closest(".msheet-close")) return closeSheet();
      const b = e.target.closest("[data-view]");
      if (b) switchView(b.dataset.view);
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && sheet.classList.contains("open")) closeSheet();
    });

    // 键盘弹起时收起底部标签栏，避免遮挡输入框。
    // 只有会唤起软键盘的文本控件才算；select 打开的是系统选择器，不收起底栏。
    // （Android 原生下拉关闭后 select 仍保持 activeElement，早先按 focus 判断会让底栏永久消失）
    const TEXT_FIELD = "input:not([type=checkbox]):not([type=radio]):not([type=button]):not([type=submit]):not([type=reset]):not([type=file]):not([type=range]):not([type=color]), textarea";
    const isTextField = (el) => !!(el && el.matches && el.matches(TEXT_FIELD));
    const setKbd = (on) => document.body.classList.toggle("kbd-open", !!on && isMobile());

    const onFieldFocus = (e) => {
      if (isTextField(e.target)) setKbd(true);
    };
    document.addEventListener("focusin", onFieldFocus);
    // 移动端键盘收起时不一定有 focusout（点空白处焦点可能仍留在输入框），
    // 用 pointerdown 兜底：按到非文本控件就立刻恢复底栏。
    document.addEventListener("pointerdown", (e) => {
      if (!isTextField(e.target)) setKbd(false);
    }, true);
    document.addEventListener("focusout", () => {
      setTimeout(() => setKbd(isTextField(document.activeElement)), 60);
    });
    // 视口恢复原高度（键盘/选择器关闭）时兜底还原
    if (window.visualViewport) {
      window.visualViewport.addEventListener("resize", () => {
        if (window.visualViewport.height >= window.innerHeight - 80) setKbd(false);
      });
    }
    window.addEventListener("scroll", () => {
      if (!isTextField(document.activeElement)) setKbd(false);
    }, { passive: true });

    // 横竖屏切换后重新对齐当前视图
    window.addEventListener("resize", () => {
      if (!isMobile()) { closeSheet(); document.body.classList.remove("kbd-open"); }
    });
  }

  function openSheet() {
    const s = $("#msheet");
    if (!s) return;
    s.classList.add("open");
    document.body.classList.add("sheet-open");
    $(".mtab-item[data-more]").setAttribute("aria-expanded", "true");
  }

  function closeSheet() {
    const s = $("#msheet");
    if (!s || !s.classList.contains("open")) return;
    s.classList.remove("open");
    document.body.classList.remove("sheet-open");
    const more = $(".mtab-item[data-more]");
    if (more) more.setAttribute("aria-expanded", "false");
  }

  function syncMobileNav(name) {
    if (!mnavBuilt) return;
    $$(".mtab-item").forEach((b) => {
      if (b.dataset.more) b.classList.toggle("active", !PRIMARY_VIEWS.includes(name));
      else b.classList.toggle("active", b.dataset.view === name);
    });
    $$(".msheet-item").forEach((b) => b.classList.toggle("active", b.dataset.view === name));
    const moreLabel = $(".mtab-item[data-more] span");
    if (moreLabel) moreLabel.textContent = PRIMARY_VIEWS.includes(name) ? "更多" : (VIEW_META[name] || ["更多"])[0];
  }

  /* 匿名浏览器标识：仅用于把"上次诊断"隔离到本机，不含任何个人信息 */
  function clientId() {
    let id = "";
    try {
      id = localStorage.getItem("mc.cid") || "";
    } catch (_) { /* 隐私模式可能禁写 */ }
    if (!/^[a-f0-9]{16}$/.test(id)) {
      const buf = new Uint8Array(8);
      const rnd = self.crypto || self.msCrypto;
      if (rnd && rnd.getRandomValues) {
        rnd.getRandomValues(buf);
      } else {
        for (let i = 0; i < buf.length; i++) buf[i] = Math.floor(Math.random() * 256);
      }
      id = Array.from(buf, (b) => b.toString(16).padStart(2, "0")).join("");
      try {
        localStorage.setItem("mc.cid", id);
      } catch (_) { /* ignore */ }
    }
    return id;
  }

  /* 统一请求封装：默认 75 秒超时，也支持外部传入 ctrl 主动中断 */
  async function api(path, opts = {}) {
    const headers = Object.assign({ "X-Client-Id": clientId() }, opts.headers || {});
    const { ctrl: given, timeout: timeoutMs = 75000, ...init } = opts;
    const ctrl = given || new AbortController();
    // 即使外部传了 ctrl（手动取消用），也要挂超时，否则这类请求永远等不到结束
    const timer = setTimeout(() => {
      ctrl.tag = "timeout";
      ctrl.abort();
    }, timeoutMs);
    try {
      const res = await fetch(path, Object.assign({}, init, { headers, signal: ctrl.signal }));
      if (!res.ok) {
        let msg = "请求失败 (" + res.status + ")";
        try {
          const j = await res.json();
          msg = j.detail || msg;
        } catch (_) { /* ignore */ }
        throw new Error(msg);
      }
      return res.json();
    } catch (e) {
      // 主动中断或超时都会走到这里，给出可读提示而不是 AbortError
      if (ctrl.signal.aborted) {
        throw new Error(ctrl.tag === "timeout"
          ? `请求超时（${Math.max(1, Math.round(timeoutMs / 1000))} 秒），请检查网络后重试`
          : "已取消");
      }
      throw e;
    } finally {
      clearTimeout(timer);
    }
  }

  /* 访问统计：一次页面加载只报一次，失败静默，不影响任何功能 */
  function trackPageview() {
    try {
      const body = JSON.stringify({
        v: document.body.dataset.view || "dashboard",
        w: window.innerWidth || 0,
        r: document.referrer
          ? (document.referrer.indexOf(location.host) >= 0 ? "in" : "out")
          : "direct",
      });
      fetch("/api/stat/pv", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Client-Id": clientId() },
        body,
        credentials: "same-origin",
        keepalive: true,
      }).catch(() => {});
    } catch (_) { /* 统计失败不影响使用 */ }
  }

  /* ---------------- Markdown 轻量渲染 ---------------- */
  function inlineMd(text) {
    const lines = esc(text).split("\n");
    const out = [];
    let list = null;
    const close = () => { if (list) { out.push(`</${list}>`); list = null; } };
    const bold = (s) => s.replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    for (const raw of lines) {
      const line = raw.trim();
      // 空行不打断列表：AI 常在编号项之间空一行，否则序号会一直从 1 重来
      if (!line) continue;
      if (/^###\s+/.test(line)) { close(); out.push(`<h3>${bold(line.replace(/^###\s+/, ""))}</h3>`); continue; }
      if (/^##\s+/.test(line)) { close(); out.push(`<h3>${bold(line.replace(/^##\s+/, ""))}</h3>`); continue; }
      if (/^&gt;\s?/.test(line)) { close(); out.push(`<div class="note">${bold(line.replace(/^&gt;\s?/, ""))}</div>`); continue; }
      let m = line.match(/^(\d+)\.\s+(.*)$/);
      if (m) { if (list !== "ol") { close(); out.push("<ol>"); list = "ol"; } out.push(`<li>${bold(m[2])}</li>`); continue; }
      m = line.match(/^[-*]\s+(.*)$/);
      if (m) { if (list !== "ul") { close(); out.push("<ul>"); list = "ul"; } out.push(`<li>${bold(m[1])}</li>`); continue; }
      close();
      out.push(`<p>${bold(line)}</p>`);
    }
    close();
    return out.join("");
  }

  function renderMd(src) {
    const parts = String(src).split("```");
    return parts.map((p, i) => {
      if (i % 2 === 1) {
        const body = p.replace(/^[a-zA-Z0-9_-]*\n/, "");
        return `<pre><code>${esc(body.replace(/\n$/, ""))}</code></pre>`;
      }
      return inlineMd(p);
    }).join("");
  }

  /* ---------------- 运行状态（公开） ---------------- */
  async function loadStatus() {
    try {
      state.settings = await api("/api/status");
      updateEngineHint();
    } catch (e) { /* 忽略，保持默认文案 */ }
  }

  /* ---------------- 页脚：版权 / ICP / 公安备案 ---------------- */
  const SHIELD_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M12 3l7 3v6c0 4.2-2.9 7.6-7 9-4.1-1.4-7-4.8-7-9V6z"/><path d="M9.2 12.1l2 2 3.6-3.9"/></svg>';

  /* ---------------- 品牌：Logo / 站点名 / 浏览器标题 ---------------- */
  let defaultMark = null;

  function applyBrand(site) {
    const box = $("#brandLogo");
    const nameEl = $("#brandName");
    const subEl = $("#brandSub");
    const name = String(site.site_name || "").trim();
    const sub = String(site.site_sub || "").trim();
    if (box && defaultMark === null) defaultMark = box.innerHTML;

    if (nameEl && name) nameEl.textContent = name;
    if (subEl) {
      subEl.textContent = sub;
      subEl.hidden = !sub;
    }

    if (box) {
      if (site.logo) {
        box.innerHTML = `<img src="${esc(site.logo)}" alt="${esc(name || "站点 Logo")}" />`;
      } else if (defaultMark !== null) {
        box.innerHTML = defaultMark;
      }
    }

    if (site.title) document.title = site.title;

    if (site.favicon) {
      const link = document.querySelector('link[rel="icon"]');
      if (link) link.setAttribute("href", site.favicon);
      const touch = document.querySelector('link[rel="apple-touch-icon"]');
      if (touch) touch.setAttribute("href", site.favicon);
    }
  }

  async function loadSite() {
    let site = null;
    try {
      site = await api("/api/site");
    } catch (_) {
      return;
    }
    if (!site) return;
    applyBrand(site);
    if (!site.has_footer) return;

    const foot = $("#siteFoot");
    const copy = $("#footCopy");
    const links = $("#footLinks");
    if (!foot) return;

    if (site.copyright) copy.textContent = site.copyright;
    else copy.remove();

    const html = [];
    if (site.icp) {
      const url = site.icp_url || "https://beian.miit.gov.cn/";
      html.push(`<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(site.icp)}</a>`);
    }
    if (site.police) {
      const url = site.police_url || "https://beian.mps.gov.cn/";
      html.push(`<a class="foot-police" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${SHIELD_SVG}<span>${esc(site.police)}</span></a>`);
    }
    links.innerHTML = html.join("");
    if (!html.length) links.remove();

    foot.hidden = false;
    document.body.classList.add("has-foot");
  }

  function updateEngineHint() {
    const s = state.settings || {};
    const configured = !!s.ai_configured;
    const eng = $("#engineStatus");
    if (eng) eng.textContent = configured ? "大模型已接入" : "本地诊断引擎就绪";
  }

  /* ---------------- 日志分析 ---------------- */
  function addFiles(list) {
    for (const f of list) {
      if (!state.files.some((x) => x.name === f.name && x.size === f.size)) state.files.push(f);
    }
    renderFileList();
  }

  function renderFileList() {
    const box = $("#fileList");
    box.innerHTML = state.files.map((f, i) =>
      `<span class="filechip">${esc(f.name)} · ${(f.size / 1024).toFixed(1)}KB<button data-rmfile="${i}" title="移除">×</button></span>`
    ).join("");
  }

  async function runAnalysis(opts = {}) {
    const fd = new FormData();
    const text = $("#logText").value.trim();
    if (opts.sample) fd.append("sample", opts.sample);
    else {
      if (state.files.length) state.files.forEach((f) => fd.append("files", f));
      if (text) fd.append("text", text);
      if (!state.files.length && !text) { toast("请先上传日志或粘贴内容", true); return; }
    }
    const btn = $("#btnAnalyze");
    const hint = $("#analyzeHint");
    // 从首页示例卡片或 hero 按钮触发时先切到日志视图，否则看不到进度提示
    if (document.body.dataset.view !== "logs") switchView("logs");
    btn.disabled = true;
    btn.textContent = "诊断中…";

    // 后端是一次性返回，没有真实进度，这里按输入规模给出阶段提示，避免长时间只有转圈
    let estLines = 0;
    if (!opts.sample) {
      if (text) estLines += text.split("\n").length;
      state.files.forEach((f) => { estLines += Math.round(f.size / 90); });
    }
    const stages = [
      estLines >= 300 ? `正在解析约 ${estLines.toLocaleString()} 行日志…` : "正在解析日志…",
      "正在匹配 51 条规则…",
      "正在归纳问题与建议…",
    ];
    let si = 0;
    hint.hidden = false;
    hint.textContent = stages[0];
    const tick = setInterval(() => {
      si = Math.min(si + 1, stages.length - 1);
      hint.textContent = stages[si];
    }, 1100);

    try {
      const data = await api("/api/analyze", { method: "POST", body: fd });
      state.analysis = data;
      renderAnalysis(data);
      $("#dashEmpty").classList.add("hidden");
      $("#dashResult").classList.remove("hidden");
      switchView("logs");
      toast(`诊断完成：发现 ${data.issues.length} 类问题`);
    } catch (e) {
      toast(e.message, true);
    } finally {
      clearInterval(tick);
      hint.hidden = true;
      btn.disabled = false;
      btn.textContent = "开始诊断";
    }
  }

  const SEV_LABEL = { critical: "致命", high: "严重", medium: "中等", low: "轻微", info: "提示" };

  function scoreColor(score) {
    if (score >= 75) return "#4ade80";
    if (score >= 55) return "#fbbf24";
    if (score >= 35) return "#fb923c";
    return "#f87171";
  }

  function issueCard(issue, compact = false) {
    const evidence = issue.evidence && issue.evidence[0];
    const evHtml = evidence && !compact ? `
      <div class="evidence">
        <div class="evidence-head"><span>日志证据 · 第 ${evidence.line} 行</span><span>共命中 ${issue.count} 次</span></div>
        <pre>${(evidence.context && evidence.context.length ? evidence.context : [{ line: evidence.line, text: evidence.text, hit: true }])
          .map((c) => `<span class="ln">${c.line}</span>${c.hit ? `<span class="hit">${esc(c.text)}</span>` : esc(c.text)}`).join("\n")}</pre>
      </div>` : "";
    const steps = compact ? "" : `<ol class="steps">${issue.solutions.map((s) => `<li>${esc(s)}</li>`).join("")}</ol>`;
    return `
      <div class="issue ${issue.severity}">
        <div class="issue-top">
          <span class="badge sev-${issue.severity}">${issue.severity_label}</span>
          <span class="issue-title">${esc(issue.title)}</span>
          <span class="tag">${esc(issue.category)}</span>
        </div>
        <div class="issue-body"><b>原因</b>：${esc(issue.cause)}</div>
        ${compact ? "" : `<div class="issue-body" style="margin-top:4px"><b>影响</b>：${esc(issue.impact)}</div>`}
        ${steps}
        ${evHtml}
      </div>`;
  }

  function renderAnalysis(a) {
    // 概览
    const hero = document.querySelector(".hero");
    if (hero) hero.classList.add("hidden");
    $("#dashTime").textContent = a.generated_at;
    const ring = $("#ringBar");
    const circ = 339.29;
    ring.style.stroke = scoreColor(a.score);
    ring.style.strokeDashoffset = String(circ * (1 - a.score / 100));
    $("#ringNum").textContent = a.score;
    $("#ringNum").style.color = scoreColor(a.score);
    $("#dashHeadline").textContent = a.headline;
    $("#dashSubline").textContent = `等级：${a.grade} · 分析 ${a.stats.lines} 行 · 错误 ${a.stats.errors} / 警告 ${a.stats.warns}`;
    $("#dashBadges").innerHTML = ["critical", "high", "medium"]
      .map((s) => `<span class="badge sev-${s}">${SEV_LABEL[s]} ${a.issues.filter((i) => i.severity === s).length}</span>`)
      .join("");

    const srv = a.server || {};
    const compat = a.compat || {};
    const rows = [
      ["核心", srv.type || "未识别"],
      ["版本", srv.version || "—"],
      ["加载器", srv.loader || "—"],
      ["日志格式", compat.format_label || "通用"],
      ["Java", srv.java || "—"],
      ["最大内存", srv.xmx || "—"],
      ["世界", srv.world || "—"],
      ["插件 / 模组", srv.plugins_count || srv.mods_count ? `${srv.plugins_count || 0} / ${srv.mods_count || 0}` : "—"],
    ];
    const grid = $("#dashServer");
    if (grid) grid.innerHTML = rows.map(([k, v]) =>
      `<div class="flex between aic" style="font-size:12.6px"><span class="dim">${k}</span><span class="mono" style="color:#cfe4d8;text-align:right">${esc(v)}</span></div>`
    ).join("");
    const fmtNote = $("#dashCompat");
    if (fmtNote) {
      fmtNote.textContent = compat.supported_versions
        ? `已按 ${compat.format_label || "通用"} 格式解析，适配 MC ${compat.supported_versions}（Vanilla / Bukkit / Spigot / Paper / Purpur / Fabric / Quilt / Forge / NeoForge）`
        : "";
    }

    const maxMs = a.tick.max_ms || 0;
    const stats = [
      { label: "发现问题", value: a.issues.length, unit: "类", foot: `${a.stats.critical} 致命 / ${a.stats.high} 严重` },
      { label: "错误行", value: a.stats.errors, unit: "行", foot: "ERROR / FATAL / SEVERE" },
      { label: "警告行", value: a.stats.warns, unit: "行", foot: "WARN / WARNING" },
      { label: "最大 tick 延迟", value: maxMs >= 1000 ? (maxMs / 1000).toFixed(1) : maxMs, unit: maxMs >= 1000 ? "秒" : "ms", foot: a.tick.count ? `${a.tick.count} 次掉刻` : "无掉刻记录" },
    ];
    $("#dashStats").innerHTML = stats.map((s) => `
      <div class="stat">
        <div class="stat-label">${s.label}</div>
        <div class="stat-value">${esc(s.value)} <small>${s.unit}</small></div>
        <div class="stat-foot">${esc(s.foot)}</div>
      </div>`).join("");

    $("#dashChart").innerHTML = tickChart(a.tick.events, maxMs);
    $("#dashIssues").innerHTML = a.issues.slice(0, 3).map((i) => issueCard(i, true)).join("") ||
      `<div class="empty-state" style="padding:26px"><h3 style="font-size:14px">没有命中已知故障</h3><p>日志看起来是健康的</p></div>`;

    // 崩溃报告：单独一张摘要卡，把 Description / 异常 / 可疑模组摆在最前面
    const crashHtml = a.crash ? crashCard(a, a.crash) : "";

    // 日志页详情
    $("#logResult").innerHTML = crashHtml + `
      <div class="card">
        <div class="flex between aic wrap gap12">
          <div>
            <div class="kicker">诊断结果</div>
            <div class="flex aic gap10 mt8">
              <span style="font-size:28px;font-weight:700;color:${scoreColor(a.score)}">${a.score}</span>
              <span class="badge sev-${a.issues[0] ? a.issues[0].severity : "info"}">${a.grade}</span>
              <span class="small dim">${esc(a.filename)}</span>
            </div>
            <div class="small" style="color:#a8c0b3;margin-top:8px;max-width:520px">${esc(a.headline)}</div>
          </div>
          <div class="flex gap6 wrap aic">
            <span class="tag">${a.stats.lines} 行</span>
            <span class="tag">错误 ${a.stats.errors}</span>
            <span class="tag">警告 ${a.stats.warns}</span>
            <span class="tag">玩家 ${a.stats.unique_players}</span>
            <button class="btn sm ghost" data-share title="生成只读分享链接，方便发到群里求助">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M10 13a5 5 0 0 0 7.1 0l2.4-2.4a5 5 0 0 0-7.1-7.1L11 5"/><path d="M14 11a5 5 0 0 0-7.1 0L4.5 13.4a5 5 0 0 0 7.1 7.1L13 19"/></svg>
              分享报告
            </button>
            <button class="btn sm ghost" data-export title="导出 Markdown 诊断报告">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M12 3v12"/><path d="M7 11l5 5 5-5"/><path d="M4 20h16"/></svg>
              导出报告
            </button>
          </div>
        </div>
      </div>
      <div class="mt16">
        <div class="flex between aic mb12">
          <div class="card-title">问题清单 <span class="tag" style="margin-left:4px">${a.issues.length}</span></div>
          <div class="small dim">按严重程度排序</div>
        </div>
        ${a.issues.length ? a.issues.map((i) => issueCard(i)).join("") : `<div class="card empty-state"><h3>未发现已知异常</h3><p>可以到「AI 助手」进一步描述症状</p></div>`}
      </div>
      <div class="card mt16">
        <div class="card-head"><div class="card-title">事件时间线</div><span class="small dim">最近 ${a.timeline.length} 条</span></div>
        <div class="logview">${a.timeline.map((t) => `
          <div class="logline ${t.level}"><span class="no">${t.line}</span><span class="tx">${t.time ? `<span style="color:#4f6b5c">[${t.time}]</span> ` : ""}${esc(t.text)}</span></div>
        `).join("") || `<div class="logline"><span class="no"></span><span class="tx">没有可展示的事件</span></div>`}</div>
      </div>
      ${a.players.unique.length ? `<div class="card mt16"><div class="card-head"><div class="card-title">本次日志出现的玩家</div></div><div class="flex wrap gap6">${a.players.unique.map((p) => `<span class="tag">${esc(p)}</span>`).join("")}</div></div>` : ""}
    `;
  }

  function crashCard(a, cr) {
    const label = (a.compat && a.compat.format_label) || "Crash Report";
    const exc = cr.exception || {};
    const mods = cr.suspected_mods || [];
    const mem = cr.memory || {};
    const causes = (cr.causes || []).filter(Boolean).slice(0, 2);
    const frames = (cr.frames || []).slice(0, 4);
    const desc = cr.description || (cr.problematic_frame ? `原生崩溃：${cr.problematic_frame}` : "未提供崩溃描述");
    const memText = mem.used_mb && mem.max_mb ? `${mem.used_mb} / ${mem.max_mb} MB` : (mem.max_mb ? `上限 ${mem.max_mb} MB` : "—");
    const modCount = cr.mod_count ?? null;
    const pluginCount = cr.plugin_count ?? null;

    return `
      <div class="card crash-card">
        <div class="card-head">
          <div class="card-title">崩溃报告</div>
          <span class="tag">${esc(label)}</span>
        </div>
        <div class="crash-desc">${esc(desc)}</div>
        ${exc.class ? `<div class="crash-exc"><code>${esc(exc.class)}</code>${exc.message ? `<span>${esc(exc.message)}</span>` : ""}</div>` : ""}
        <div class="crash-grid">
          <div class="crash-item">
            <span>可疑模组</span>
            <div class="flex wrap gap6">${mods.length
              ? mods.slice(0, 6).map((m) => `<span class="chip">${esc(m)}</span>`).join("")
              : `<b class="dim">未标注</b>`}</div>
          </div>
          <div class="crash-item"><span>崩溃时内存</span><b>${esc(memText)}</b></div>
          <div class="crash-item"><span>模组 / 插件</span><b>${modCount ?? "—"} / ${pluginCount ?? "—"}</b></div>
        </div>
        ${causes.length ? `<div class="crash-causes"><span class="crash-label">Caused by</span>${causes
          .map((c) => `<div class="crash-cause">${esc(c)}</div>`).join("")}</div>` : ""}
        ${frames.length ? `<details class="crash-frames"><summary>崩溃堆栈（前 ${frames.length} 帧）</summary>
          <pre>${frames.map((f) => `at ${esc(f)}`).join("\n")}</pre></details>` : ""}
      </div>`;
  }

  function tickChart(events, maxMs) {
    if (!events || !events.length) {
      return `<div class="empty-state" style="padding:30px 10px"><h3 style="font-size:13.5px">未检测到掉刻</h3><p>tick 延迟在正常范围</p></div>`;
    }
    const W = 520, H = 176, pad = 18;
    const peak = Math.max(maxMs, 50);
    const bw = Math.max(3, (W - pad * 2) / events.length - 3);
    const bars = events.map((e, i) => {
      const h = Math.max(2, (e.ms / peak) * (H - 62));
      const x = pad + i * ((W - pad * 2) / events.length);
      const y = H - 34 - h;
      const color = e.ms > 2000 ? "#f87171" : e.ms > 1000 ? "#fb923c" : "#fbbf24";
      return `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${h.toFixed(1)}" rx="2" fill="${color}" opacity=".85"><title>${e.ms}ms${e.ticks ? " / " + e.ticks + " ticks" : ""}</title></rect>`;
    }).join("");
    return `
      <svg viewBox="0 0 ${W} ${H}" width="100%" height="150" preserveAspectRatio="none">
        <line x1="${pad}" y1="${H - 34}" x2="${W - pad}" y2="${H - 34}" stroke="#22352c" stroke-width="1"/>
        <line x1="${pad}" y1="${H - 34 - ((50 / peak) * (H - 62))}" x2="${W - pad}" y2="${H - 34 - ((50 / peak) * (H - 62))}" stroke="#2c4438" stroke-dasharray="3 4" stroke-width="1"/>
        ${bars}
        <text x="${pad}" y="${H - 14}" fill="#5f7c6d" font-size="9">掉刻事件 ${events.length} 次</text>
        <text x="${W - pad}" y="${H - 14}" fill="#5f7c6d" font-size="9" text-anchor="end">峰值 ${peak}ms</text>
      </svg>
      <div class="chart-legend"><span><i class="legend-dot" style="background:#fbbf24"></i>&lt;1s</span><span><i class="legend-dot" style="background:#fb923c"></i>1–2s</span><span><i class="legend-dot" style="background:#f87171"></i>&gt;2s</span></div>`;
  }

  async function exportReport() {
    if (!state.analysis) { toast("先上传日志做一次诊断，才有报告可导出", true); return; }
    const md = state.analysis.report_md || "";
    const d = new Date();
    const stamp = `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, "0")}${String(d.getDate()).padStart(2, "0")}-${String(d.getHours()).padStart(2, "0")}${String(d.getMinutes()).padStart(2, "0")}`;
    const fname = `mc-diagnosis-${stamp}.md`;

    // 手机端：优先唤起系统分享（可发微信 / 存文件），不支持则复制全文
    const isTouch = window.matchMedia("(hover: none)").matches;
    if (isTouch) {
      try {
        const file = new File([md], fname, { type: "text/markdown" });
        if (navigator.canShare && navigator.canShare({ files: [file] })) {
          await navigator.share({ files: [file], title: "MC 服务器诊断报告" });
          return;
        }
      } catch (e) {
        if (e && e.name === "AbortError") return;
      }
      try {
        await navigator.clipboard.writeText(md);
        toast("报告已复制，可粘贴到备忘录或聊天窗口");
        return;
      } catch (e) { /* 落到下载 */ }
    }

    const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = fname;
    a.click();
    URL.revokeObjectURL(url);
    toast("报告已导出");
  }

  /* ---------------- 诊断报告分享 ---------------- */
  function openShare() {
    const m = $("#shareModal");
    if (!m) return;
    m.classList.add("open");
    m.setAttribute("aria-hidden", "false");
    document.body.style.overflow = "hidden";
    setTimeout(() => $("#shareClose").focus(), 30);
  }

  function closeShare() {
    const m = $("#shareModal");
    if (!m) return;
    m.classList.remove("open");
    m.setAttribute("aria-hidden", "true");
    document.body.style.overflow = "";
  }

  let sharing = false;

  async function shareReport() {
    if (!state.analysis) { toast("先上传日志做一次诊断，才有报告可分享", true); return; }
    if (sharing) return;
    sharing = true;
    openShare();
    const loading = $("#shareLoading");
    const ready = $("#shareReady");
    const err = $("#shareError");
    loading.hidden = false;
    ready.hidden = true;
    err.hidden = true;
    try {
      const r = await api("/api/share", { method: "POST" });
      const url = location.origin + r.url;
      $("#shareUrl").value = url;
      $("#shareOpen").href = r.url;
      $("#shareMd").href = r.url + ".md";
      const d = new Date((r.expires_at || 0) * 1000);
      const fmt = isNaN(d.getTime()) ? "" :
        `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
      $("#shareMeta").textContent = fmt
        ? `只读页面 · ${r.retention_days || 1} 天后（${fmt}）自动失效`
        : `只读页面 · ${r.retention_days || 1} 天后自动失效`;
      loading.hidden = true;
      ready.hidden = false;
      // 桌面端剪贴板一般可用，直接复制省一步；失败不提示，用户可手动点复制
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(url).then(() => toast("链接已复制，直接发给对方就行"), () => {});
      }
    } catch (e) {
      loading.hidden = true;
      err.hidden = false;
      err.textContent = e.message || "生成失败，请稍后再试";
    } finally {
      sharing = false;
    }
  }

  /* ---------------- 聊天 ---------------- */
  const SUGGESTIONS = [
    "TPS 掉到 12 怎么排查？",
    "模组冲突崩溃怎么快速定位？",
    "内存应该分配多少？",
    "离线服怎么防止冒名登录？",
    "区块文件损坏还能救吗？",
  ];

  function renderSuggest() {
    $("#chatSuggest").innerHTML = SUGGESTIONS.map((s) => `<button data-q="${esc(s)}">${esc(s)}</button>`).join("");
  }

  function appendMsg(role, content, meta) {
    const log = $("#chatLog");
    const div = document.createElement("div");
    div.className = "msg " + (role === "user" ? "user" : "ai");
    div.innerHTML = `
      <div class="avatar">${role === "user" ? "YOU" : "MC"}</div>
      <div>
        <div class="bubble">${role === "user" ? esc(content).replace(/\n/g, "<br/>") : renderMd(content)}</div>
        ${meta ? `<div class="msg-note">${esc(meta)}</div>` : ""}
      </div>`;
    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
  }

  /* 安全防护提示：被拦截时不渲染成普通气泡，避免看起来像「AI 答不上来」 */
  const GUARD_KINDS = ["danger", "care", "inject", "scope"];
  const GUARD_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l7 3v5.6c0 4.1-2.9 7.5-7 8.9-4.1-1.4-7-4.8-7-8.9V6z"/><path d="M12 8.4v3.4"/><path d="M12 15.2h.01"/></svg>';
  const GUARD_NOTE = {
    scope: "如果这确实是 Minecraft 的问题，补一句服务端类型和版本后再问一次",
    danger: "本次请求已记录到安全审计，仅站点管理员可见",
    inject: "",
    care: "",
  };

  function appendGuard(r) {
    const g = r.guard || {};
    const kind = GUARD_KINDS.indexOf(g.kind) >= 0 ? g.kind : "scope";
    const chips = (g.chips || []).slice(0, 4)
      .map((c) => `<button type="button" class="guard-chip" data-q="${esc(c)}">${esc(c)}</button>`)
      .join("");
    const note = GUARD_NOTE[kind] || "";
    const div = document.createElement("div");
    div.className = "msg ai g-" + kind;
    div.innerHTML = `
      <div class="avatar guard-avatar">${GUARD_ICON}</div>
      <div class="guard-wrap">
        <div class="guard-card k-${kind}">
          <div class="guard-head">
            <b>${esc(g.title || "安全提示")}</b>
            <span class="guard-tag">${esc(g.tag || "安全防护")}</span>
          </div>
          <div class="guard-body">${renderMd(r.answer || "")}</div>
          ${chips ? `<div class="guard-chips">${chips}</div>` : ""}
        </div>
        ${note ? `<div class="msg-note">${esc(note)}</div>` : ""}
      </div>`;
    const log = $("#chatLog");
    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
  }

  function chatContext() {
    const a = state.analysis;
    if (!a) return null;
    return {
      headline: a.headline,
      score: a.score,
      grade: a.grade,
      generated_at: a.generated_at,
      filename: a.filename,
      stats: a.stats
        ? {
            lines: a.stats.lines,
            errors: a.stats.errors,
            warns: a.stats.warns,
            unique_players: a.stats.unique_players,
            max_tick_ms: a.stats.max_tick_ms,
          }
        : null,
      server: a.server,
      issues: a.issues.slice(0, 5).map((i) => ({
        title: i.title,
        severity: i.severity,
        severity_label: i.severity_label,
        category: i.category,
        cause: i.cause,
        impact: i.impact,
        count: i.count,
        solutions: (i.solutions || []).slice(0, 3),
        evidence: (i.evidence || []).slice(0, 1).map((e) => ({
          line: e.line,
          text: e.text,
          context: (e.context || []).slice(0, 3),
        })),
      })),
      timeline: (a.timeline || []).slice(-8).map((t) => ({ time: t.time, level: t.level, text: t.text })),
    };
  }

  /* 刷新 / 重新打开后，从后端取回上一次诊断，对话仍能接着问 */
  async function restoreAnalysis() {
    if (state.analysis) return;
    let r = null;
    try {
      r = await api("/api/analysis/last");
    } catch (_) {
      return;
    }
    if (!r || !r.has || !r.analysis) return;
    state.analysis = r.analysis;
    try {
      renderAnalysis(r.analysis);
      const empty = $("#dashEmpty");
      const result = $("#dashResult");
      if (empty) empty.classList.add("hidden");
      if (result) result.classList.remove("hidden");
      const sub = $("#dashSubline");
      if (sub) {
        const days = r.retention_days || 1;
        sub.textContent += ` · ${days}天内记录`;
        const fmt = (ts) => {
          const d = new Date(ts * 1000);
          const p = (n) => String(n).padStart(2, "0");
          return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
        };
        sub.title = r.saved_at
          ? `上次诊断 ${fmt(r.saved_at)} 生成，${r.expires_at ? fmt(r.expires_at) : days + " 天后"} 自动清除`
          : `本机保存的上一次诊断，${days} 天后自动清除`;
      }
    } catch (_) { /* 结构不完全时至少保证对话有上下文 */ }
  }

  async function sendChat(text) {
    const msg = (text || $("#chatInput").value).trim();
    if (!msg) return;
    $("#chatInput").value = "";
    autoGrow();
    $("#chatSuggest").style.display = "none";
    appendMsg("user", msg);
    state.chat.push({ role: "user", content: msg });
    $("#btnSend").disabled = true;
    const loading = document.createElement("div");
    loading.className = "msg ai";
    loading.innerHTML = `<div class="avatar">MC</div><div class="bubble thinking"><span class="think-text">正在思考…</span><button class="chat-stop" type="button">停止</button></div>`;
    $("#chatLog").appendChild(loading);
    $("#chatLog").scrollTop = $("#chatLog").scrollHeight;

    const ctrl = new AbortController();
    const label = loading.querySelector(".think-text");
    const stage = setTimeout(() => { label.textContent = "正在组织回答…"; }, 1800);
    loading.querySelector(".chat-stop").addEventListener("click", () => {
      ctrl.tag = "manual";
      ctrl.abort();
    });

    try {
      const r = await api("/api/chat", {
        method: "POST",
        ctrl,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: msg, history: state.chat.slice(-8), context: chatContext() }),
      });
      loading.remove();
      if (r.guard) {
        // 拦截内容不写进上下文，避免下一轮被模型接着聊
        state.chat.pop();
        appendGuard(r);
      } else {
        appendMsg("assistant", r.answer, r.matched && r.confidence !== "none" ? `命中：${r.matched}` : "");
        state.chat.push({ role: "assistant", content: r.answer });
      }
    } catch (e) {
      loading.remove();
      // 取消或超时都没有回答，把这一轮提问从上下文里摘掉，避免模型接着答半截
      state.chat.pop();
      if (e.message === "已取消") toast("已取消本次提问");
      else appendMsg("assistant", "请求未完成：" + e.message);
    } finally {
      clearTimeout(stage);
      $("#btnSend").disabled = false;
    }
  }

  function autoGrow() {
    const el = $("#chatInput");
    if (!el.value.trim()) { el.style.height = ""; return; }
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 120) + "px";
  }

  /* ---------------- 服务器探测 ---------------- */
  const COLOR_MAP = {
    black: "#000000", dark_blue: "#0000AA", dark_green: "#00AA00", dark_aqua: "#00AAAA",
    dark_red: "#AA0000", dark_purple: "#AA00AA", gold: "#FFAA00", gray: "#AAAAAA",
    dark_gray: "#555555", blue: "#5555FF", green: "#55FF55", aqua: "#55FFFF",
    red: "#FF5555", light_purple: "#FF55FF", yellow: "#FFFF55", white: "#FFFFFF",
  };

  function motdHtml(segments, fallback) {
    if (!segments || !segments.length) return esc(fallback || "");
    return segments.map((s) => {
      let color = COLOR_MAP[s.color] || "#e9f3ed";
      const style = [`color:${color}`];
      if (s.bold) style.push("font-weight:700");
      if (s.italic) style.push("font-style:italic");
      if (s.underline) style.push("text-decoration:underline");
      if (s.obfuscated) style.push("opacity:.65");
      return `<span style="${style.join(";")}">${esc(s.text)}</span>`;
    }).join("");
  }

  async function doPing() {
    let host = $("#pingHost").value.trim();
    let port = parseInt($("#pingPort").value, 10) || 25565;
    const m = host.match(/^([^:/\s]+):(\d{1,5})$/);
    if (m) { host = m[1]; port = parseInt(m[2], 10); $("#pingPort").value = m[2]; }
    if (!host) { toast("请输入服务器地址", true); return; }
    const btn = $("#btnPing");
    btn.disabled = true;
    btn.textContent = "探测中…";
    const fd = new FormData();
    fd.append("host", host);
    fd.append("port", String(port));
    try {
      const r = await api("/api/ping", { method: "POST", body: fd });
      renderPing(r);
    } catch (e) {
      toast(e.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "开始探测";
    }
  }

  function renderPing(r) {
    const box = $("#pingResult");
    if (!r.online) {
      box.innerHTML = `
        <div class="card">
          <div class="card-head">
            <div class="card-title">${esc(r.host)}:${r.port}</div>
            <span class="badge sev-critical">离线</span>
          </div>
          <div class="empty-state" style="padding:36px 10px">
            <div style="font-size:15px;font-weight:650;color:#ffb0b0">${esc(r.error || "无法连接")}</div>
            <p class="mt8">${esc(r.hint || "")}</p>
            <p class="mt16 small dim">耗时 ${r.latency_ms}ms</p>
          </div>
          <div class="note">如果这是你的服务器：确认进程在运行（<b>ps aux | grep java</b>）、端口已监听（<b>ss -lptn 'sport = :${r.port}'</b>）、云安全组放行 TCP ${r.port}。</div>
        </div>`;
      return;
    }
    const total = Math.max(r.players.max, 1);
    const pct = Math.min(100, (r.players.online / total) * 100);
    const latColor = r.latency_ms < 60 ? "#4ade80" : r.latency_ms < 150 ? "#fbbf24" : "#fb923c";
    box.innerHTML = `
      <div class="card">
        <div class="card-head">
          <div class="flex aic gap12">
            ${r.favicon ? `<img class="srv-icon" src="${esc(r.favicon)}" alt="server icon" />` : `<div class="srv-icon" style="display:grid;place-items:center;color:#3f5a4b;font-size:11px">NO<br/>ICON</div>`}
            <div>
              <div class="flex aic gap8"><span class="dot"></span><span style="font-weight:650;font-size:14px">在线</span><span class="tag">${esc(r.host)}:${r.port}</span></div>
              <div class="small dim mt8">${esc(r.version || "未知版本")} · 协议 ${esc(r.protocol ?? "—")}</div>
            </div>
          </div>
          <div style="text-align:right">
            <div class="big-num" style="color:${latColor}">${r.latency_ms}<span style="font-size:13px;color:#5f776c"> ms</span></div>
            <div class="small dim">握手延迟</div>
          </div>
        </div>
        <div class="motd">${motdHtml(r.motd_segments, r.motd)}</div>
        <div class="grid c2 mt16">
          <div class="stat">
            <div class="stat-label">在线玩家</div>
            <div class="stat-value">${r.players.online} <small>/ ${r.players.max}</small></div>
            <div class="playerbar"><i style="width:${pct}%"></i></div>
          </div>
          <div class="stat">
            <div class="stat-label">连接状态</div>
            <div class="stat-value" style="font-size:19px;color:#4ade80">可连接</div>
            <div class="stat-foot">MC 协议握手成功</div>
          </div>
        </div>
        ${r.players.sample && r.players.sample.length ? `<div class="mt16"><div class="kicker mb12">在线玩家样本</div><div class="flex wrap gap6">${r.players.sample.map((p) => `<span class="tag">${esc(p)}</span>`).join("")}</div></div>` : ""}
      </div>`;
  }

  /* ---------------- 配置生成 ---------------- */
  const PRESETS = {
    survival: { max: 30, view: 8, sim: 6, diff: "normal", gm: "survival", online: "true", wl: "true", pvp: "true", fly: "false", motd: "§a生存服 §7| §e1.20.4 §7| §f欢迎加入" },
    creative: { max: 20, view: 10, sim: 6, diff: "peaceful", gm: "creative", online: "true", wl: "true", pvp: "false", fly: "true", motd: "§b创造服 §7| §f自由建造" },
    rpg: { max: 50, view: 8, sim: 6, diff: "hard", gm: "survival", online: "true", wl: "true", pvp: "true", fly: "false", motd: "§6RPG 冒险 §7| §f史诗旅程从这里开始" },
    modded: { max: 20, view: 10, sim: 8, diff: "normal", gm: "survival", online: "true", wl: "true", pvp: "true", fly: "true", motd: "§d模组生存 §7| §fForge 1.20.1" },
    network: { max: 100, view: 6, sim: 4, diff: "normal", gm: "adventure", online: "false", wl: "false", pvp: "false", fly: "false", motd: "§a大厅 §7| §f请使用 /server 切换" },
  };

  function applyPreset(name) {
    const p = PRESETS[name];
    if (!p) return;
    $("#cfgMaxPlayers").value = p.max;
    $("#cfgView").value = p.view;
    $("#cfgSim").value = p.sim;
    $("#cfgDifficulty").value = p.diff;
    $("#cfgGamemode").value = p.gm;
    $("#cfgOnline").value = p.online;
    $("#cfgWhitelist").value = p.wl;
    $("#cfgPvp").value = p.pvp;
    $("#cfgFlight").value = p.fly;
    $("#cfgMotd").value = p.motd;
    syncRangeLabels();
  }

  function syncRangeLabels() {
    $("#cfgViewVal").textContent = $("#cfgView").value;
    $("#cfgSimVal").textContent = $("#cfgSim").value;
  }

  function buildConfig() {
    const v = (id) => $(id).value;
    const props = [
      ["enable-query", "false"],
      ["enable-rcon", "false"],
      ["enable-status", "true"],
      ["allow-flight", v("#cfgFlight")],
      ["allow-nether", "true"],
      ["broadcast-console-to-ops", "true"],
      ["difficulty", v("#cfgDifficulty")],
      ["enable-command-block", "false"],
      ["enforce-whitelist", v("#cfgWhitelist")],
      ["force-gamemode", "false"],
      ["gamemode", v("#cfgGamemode")],
      ["generate-structures", "true"],
      ["hardcore", "false"],
      ["level-name", v("#cfgLevelName") || "world"],
      ["level-seed", ""],
      ["level-type", "minecraft:normal"],
      ["max-players", v("#cfgMaxPlayers")],
      ["max-tick-time", "60000"],
      ["motd", v("#cfgMotd")],
      ["network-compression-threshold", "256"],
      ["online-mode", v("#cfgOnline")],
      ["op-permission-level", "4"],
      ["player-idle-timeout", "0"],
      ["prevent-proxy-connections", "false"],
      ["pvp", v("#cfgPvp")],
      ["query.port", "25565"],
      ["rate-limit", "0"],
      ["rcon.password", ""],
      ["rcon.port", "25575"],
      ["require-resource-pack", "false"],
      ["server-ip", ""],
      ["server-port", "25565"],
      ["simulation-distance", v("#cfgSim")],
      ["spawn-animals", "true"],
      ["spawn-monsters", "true"],
      ["spawn-npcs", "true"],
      ["spawn-protection", "16"],
      ["sync-chunk-writes", "true"],
      ["use-native-transport", "true"],
      ["view-distance", v("#cfgView")],
      ["white-list", v("#cfgWhitelist")],
    ];
    const head = `#Minecraft server properties\n#Generated by MC Copilot · ${new Date().toLocaleString("zh-CN")}\n`;
    const body = props.map(([k, val]) => `${k}=${val}`).join("\n");
    $("#cfgOutput").textContent = head + body;

    const notes = [];
    if (v("#cfgOnline") === "false") notes.push("已关闭正版验证：必须安装 AuthMe 等登录插件，否则任何人可冒用他人 ID。");
    if (Number(v("#cfgView")) > 10) notes.push("视距 >10 会显著增加带宽与客户端压力，公开服建议 8 以内。");
    if (Number(v("#cfgSim")) > 6) notes.push("模拟距离 >6 会增加实体与方块更新开销，模组服尤其明显。");
    if (v("#cfgWhitelist") === "true") notes.push("白名单已开启，记得用 whitelist add 添加玩家，否则没人能进。");
    $("#cfgHint").innerHTML = notes.length ? notes.map((n) => "· " + esc(n)).join("<br/>") : "配置看起来没问题。修改后需重启服务端生效。";
  }

  function download(name, content) {
    const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    a.click();
    URL.revokeObjectURL(url);
  }

  /* ---------------- 启动参数 ---------------- */
  function buildFlags() {
    const gb = parseInt($("#ramRange").value, 10);
    const jar = $("#jarName").value.trim() || "server.jar";
    const os = $("#osType").value;
    const java = $("#javaVer").value;
    const large = gb > 12;

    const base = [
      `-Xms${gb}G`, `-Xmx${gb}G`,
      "-XX:+UseG1GC", "-XX:+ParallelRefProcEnabled", "-XX:MaxGCPauseMillis=200",
      "-XX:+UnlockExperimentalVMOptions", "-XX:+DisableExplicitGC", "-XX:+AlwaysPreTouch",
      `-XX:G1NewSizePercent=${large ? 40 : 30}`,
      `-XX:G1MaxNewSizePercent=${large ? 50 : 40}`,
      `-XX:G1HeapRegionSize=${large ? 16 : 8}M`,
      `-XX:G1ReservePercent=${large ? 15 : 20}`,
      "-XX:G1HeapWastePercent=5", "-XX:G1MixedGCCountTarget=4",
      `-XX:InitiatingHeapOccupancyPercent=${large ? 20 : 15}`,
      "-XX:G1MixedGCLiveThresholdPercent=90", "-XX:G1RSetUpdatingPauseTimePercent=5",
      "-XX:SurvivorRatio=32", "-XX:+PerfDisableSharedMem", "-XX:MaxTenuringThreshold=1",
      "-Dusing.aikars.flags=https://mcflags.emc.gs", "-Daikars.new.flags=true",
    ];
    if (java === "8") base.unshift("-XX:+UseStringDeduplication");

    const cmd = `java ${base.join(" ")} -jar ${jar} nogui`;
    let script;
    if (os === "windows") {
      script = `@echo off\ncd /d %~dp0\n:loop\n${cmd}\necho.\necho [MC Copilot] 服务器已停止，10 秒后重启。按 Ctrl+C 取消。\ntimeout /t 10\ngoto loop\n`;
    } else {
      script = `#!/usr/bin/env bash\n# MC Copilot 生成的启动脚本\ncd "$(dirname "$0")"\n\n${cmd}\n\necho ""\necho "[MC Copilot] 服务器已停止。"\n`;
    }
    $("#flagsOutput").textContent = script;
    $("#flagsOutput").dataset.filename = os === "windows" ? "start.bat" : "start.sh";

    const explain = [
      `堆内存固定为 <b>${gb}G</b>：-Xms 与 -Xmx 相同可避免堆反复伸缩造成卡顿。`,
      "G1GC 参数减少 Full GC 停顿；AlwaysPreTouch 在启动时预占内存，运行期更稳。",
      large ? "内存 &gt;12G：新年代比例上调，避免大堆下回收不及时。" : "内存 ≤12G：使用标准 Aikar 参数组合。",
      java === "8" ? "Java 8 额外开启字符串去重，降低老版本堆占用。" : `Java ${java} 无需额外兼容参数。`,
      "启动脚本包含自动重启循环（Windows）；Linux 建议交给 systemd 托管，避免脚本循环掩盖崩溃。",
    ];
    $("#flagsExplain").innerHTML = explain.map((e) => "· " + e).join("<br/>");
  }

  /* ---------------- MOTD 编辑 ---------------- */
  const MOTD_COLORS = [
    ["0", "#000000", "黑色"], ["1", "#0000AA", "深蓝"], ["2", "#00AA00", "深绿"], ["3", "#00AAAA", "深青"],
    ["4", "#AA0000", "深红"], ["5", "#AA00AA", "紫色"], ["6", "#FFAA00", "金色"], ["7", "#AAAAAA", "灰色"],
    ["8", "#555555", "深灰"], ["9", "#5555FF", "蓝色"], ["a", "#55FF55", "绿色"], ["b", "#55FFFF", "青色"],
    ["c", "#FF5555", "红色"], ["d", "#FF55FF", "粉色"], ["e", "#FFFF55", "黄色"], ["f", "#FFFFFF", "白色"],
  ];
  const MOTD_HEX = MOTD_COLORS.reduce((m, [c, h]) => (m[c] = h, m), {});
  const MOTD_OBF = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789#$%&*+-=?";
  const MOTD_DEFAULT = {
    l1: "§a生存服 §7| §e1.20.4 §7| §f欢迎加入",
    l2: "§7群 §f123456789 §7· §a正版验证 §7· §b插件服 §7· §d永不删档",
  };
  let motdTarget = null;

  // § 大小写都认；& 只认小写，避免把 "A&B 工作室" 里的 &B 当成颜色代码吃掉
  const stripMotd = (s) => String(s || "")
    .replace(/§[0-9a-fk-orx]/gi, "")
    .replace(/&[0-9a-fk-or]/g, "");

  function parseMotd(text) {
    const segs = [];
    let cur = { text: "", color: null, bold: false, italic: false, underline: false, strike: false, obfuscated: false };
    const flush = () => { if (cur.text) segs.push(cur); cur = Object.assign({}, cur, { text: "" }); };
    const src = String(text || "");
    for (let i = 0; i < src.length; i++) {
      const ch = src[i];
      if ((ch === "§" || ch === "&") && i + 1 < src.length) {
        let code = src[i + 1];
        if (ch === "§") code = code.toLowerCase();
        if ("0123456789abcdefklmnorx".indexOf(code) >= 0) {
          flush();
          i += 1;
          if (code === "x") {
            // 十六进制颜色：§x§R§R§G§G§B§B
            const hex = [];
            let j = i + 1;
            while (hex.length < 6 && j + 1 < src.length && (src[j] === "§" || src[j] === "&")) {
              hex.push(src[j + 1]);
              j += 2;
            }
            if (hex.length === 6 && hex.every((h) => /[0-9a-fA-F]/.test(h))) {
              cur.color = "#" + hex.join("");
              i = j - 1;
            } else {
              i -= 1;
            }
            continue;
          }
          if ("0123456789abcdef".indexOf(code) >= 0) {
            // 换颜色会重置格式，和客户端行为一致
            cur.color = MOTD_HEX[code];
            cur.bold = cur.italic = cur.underline = cur.strike = cur.obfuscated = false;
          } else if (code === "k") cur.obfuscated = true;
          else if (code === "l") cur.bold = true;
          else if (code === "m") cur.strike = true;
          else if (code === "n") cur.underline = true;
          else if (code === "o") cur.italic = true;
          else if (code === "r") {
            cur.color = null;
            cur.bold = cur.italic = cur.underline = cur.strike = cur.obfuscated = false;
          }
          continue;
        }
      }
      cur.text += ch;
    }
    flush();
    return segs;
  }

  function motdPreviewHtml(text) {
    const segs = parseMotd(text);
    if (!segs.length) return "";
    let idx = 0;
    return segs.map((s) => {
      const style = [`color:${s.color || "#FFFFFF"}`];
      if (s.bold) style.push("font-weight:700");
      if (s.italic) style.push("font-style:italic");
      if (s.underline) style.push("text-decoration:underline");
      if (s.strike) style.push("text-decoration:line-through");
      let body = s.text;
      if (s.obfuscated) {
        body = Array.from(body).map((c, i) => MOTD_OBF[(c.codePointAt(0) * 7 + i * 13 + (idx += 1)) % MOTD_OBF.length]).join("");
      }
      return `<span style="${style.join(";")}">${esc(body)}</span>`;
    }).join("");
  }

  function motdPropsValue(l1, l2) {
    const esc1 = (s) => String(s || "")
      .replace(/&([0-9a-fk-or])/g, "§$1")
      .replace(/\\/g, "\\\\")
      .replace(/§/g, "\\u00A7");
    const a = esc1(l1);
    const b = esc1(l2);
    return b ? a + "\\n" + b : a;
  }

  function renderMotd() {
    const l1 = $("#motdLine1").value;
    const l2 = $("#motdLine2").value;
    $("#motdPreview1").innerHTML = motdPreviewHtml(l1);
    $("#motdPreview2").innerHTML = motdPreviewHtml(l2);
    const n1 = stripMotd(l1).length;
    const n2 = stripMotd(l2).length;
    $("#motdCount1").textContent = `${n1} 字`;
    $("#motdCount2").textContent = `${n2} 字`;
    $("#motdProps").textContent = "motd=" + motdPropsValue(l1, l2);
    const over = [n1 > 55 ? `第一行 ${n1} 字` : "", n2 > 55 ? `第二行 ${n2} 字` : ""].filter(Boolean);
    const warn = $("#motdWarn");
    warn.textContent = over.length ? `${over.join(" / ")}，客户端可能截断` : "";
    warn.style.color = over.length ? "var(--amber)" : "";
  }

  function insertMotdCode(code) {
    const el = motdTarget || $("#motdLine1");
    if (!el) return;
    const start = el.selectionStart == null ? el.value.length : el.selectionStart;
    const end = el.selectionEnd == null ? start : el.selectionEnd;
    const sel = el.value.slice(start, end);
    const ins = "§" + code;
    el.value = el.value.slice(0, start) + ins + sel + el.value.slice(end);
    const pos = start + ins.length + sel.length;
    el.focus();
    try { el.setSelectionRange(pos, pos); } catch (_) { /* ignore */ }
    renderMotd();
  }

  function applyMotdGradient() {
    const el = motdTarget || $("#motdLine1");
    if (!el) return;
    const start = el.selectionStart == null ? 0 : el.selectionStart;
    const end = el.selectionEnd == null ? 0 : el.selectionEnd;
    const hasSel = end > start;
    const from = hasSel ? start : 0;
    const to = hasSel ? end : el.value.length;
    const plain = stripMotd(el.value.slice(from, to));
    if (!plain) { toast("选中要上色的文字，或先输入内容", true); return; }
    const hex2rgb = (h) => [parseInt(h.slice(1, 3), 16), parseInt(h.slice(3, 5), 16), parseInt(h.slice(5, 7), 16)];
    const a = hex2rgb($("#motdColorA").value || "#4ade80");
    const b = hex2rgb($("#motdColorB").value || "#7dd3fc");
    const chars = Array.from(plain);
    const n = Math.max(chars.length - 1, 1);
    const out = chars.map((ch, i) => {
      const t = chars.length === 1 ? 0 : i / n;
      const rgb = a.map((v, k) => Math.round(v + (b[k] - v) * t));
      // 每个通道写成 §R§R 两个半字节
      const pair = rgb.map((v) => "§" + Math.floor(v / 16).toString(16) + "§" + (v % 16).toString(16)).join("");
      return "§x" + pair + ch;
    }).join("");
    el.value = el.value.slice(0, from) + out + el.value.slice(to);
    const pos = from + out.length;
    el.focus();
    try { el.setSelectionRange(pos, pos); } catch (_) { /* ignore */ }
    renderMotd();
    toast("已应用渐变");
  }

  function initMotd() {
    const pal = $("#motdPalette");
    if (!pal) return;
    pal.innerHTML = MOTD_COLORS.map(([code, hex, name]) =>
      `<button type="button" class="motd-swatch" data-code="${code}" title="${esc(name)}（§${code}）" aria-label="${esc(name)}" style="--sw:${hex}"></button>`
    ).join("");
    pal.addEventListener("click", (e) => {
      const b = e.target.closest("[data-code]");
      if (b) insertMotdCode(b.dataset.code);
    });
    $("#motdLine1").addEventListener("focus", (e) => { motdTarget = e.target; });
    $("#motdLine2").addEventListener("focus", (e) => { motdTarget = e.target; });
    ["input", "keyup", "click", "select"].forEach((ev) => {
      $("#motdLine1").addEventListener(ev, renderMotd);
      $("#motdLine2").addEventListener(ev, renderMotd);
    });
    $$(".motd-fmt").forEach((b) => b.addEventListener("click", () => insertMotdCode(b.dataset.fmt)));
    $("#btnMotdGradient").addEventListener("click", applyMotdGradient);
    $("#btnMotdReset").addEventListener("click", () => {
      $("#motdLine1").value = MOTD_DEFAULT.l1;
      $("#motdLine2").value = MOTD_DEFAULT.l2;
      renderMotd();
    });
    $("#btnCopyMotd").addEventListener("click", () => copyText($("#motdProps").textContent));
    $("#btnCopyMotdRaw").addEventListener("click", () => {
      const l2 = $("#motdLine2").value;
      copyText($("#motdLine1").value + (l2 ? "\n" + l2 : ""));
    });
    $("#btnCopyMotdAmp").addEventListener("click", () => {
      const toAmp = (s) => String(s || "").replace(/§/g, "&");
      const l2 = $("#motdLine2").value;
      copyText(toAmp($("#motdLine1").value) + (l2 ? "\n" + toAmp(l2) : ""));
    });
    motdTarget = $("#motdLine1");
    renderMotd();
  }

  /* ---------------- 服务器图标 ---------------- */
  const iconState = { img: null, name: "", w: 0, h: 0, bytes: 0 };

  function iconCheck(kind, text) {
    return `<div class="icon-check ${kind}"><span class="ic-dot"></span><span>${esc(text)}</span></div>`;
  }

  async function loadIconFile(file) {
    if (!file) return;
    if (file.size > 8 * 1024 * 1024) { toast("图片超过 8MB，换一张小一点的", true); return; }
    let head;
    try {
      head = new Uint8Array(await file.slice(0, 8).arrayBuffer());
    } catch (_) {
      toast("读取文件失败", true);
      return;
    }
    const png = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];
    if (!png.every((b, i) => head[i] === b)) {
      toast("只支持 PNG：客户端不识别 JPG / WebP / SVG", true);
      return;
    }
    const url = await new Promise((resolve, reject) => {
      // 不用 blob: —— 站点的 CSP 只放行 self 与 data:，blob 图会被拦下
      const fr = new FileReader();
      fr.onload = () => resolve(String(fr.result || ""));
      fr.onerror = () => reject(new Error("read"));
      fr.readAsDataURL(file);
    }).catch(() => "");
    if (!url) { toast("读取文件失败", true); return; }

    const img = new Image();
    img.onload = () => {
      iconState.img = img;
      iconState.name = file.name || "icon.png";
      iconState.w = img.naturalWidth;
      iconState.h = img.naturalHeight;
      iconState.bytes = file.size;
      renderIcon();
    };
    img.onerror = () => toast("图片无法解析，可能文件已损坏", true);
    img.src = url;
  }

  function renderIcon() {
    const c1 = $("#iconCanvas");
    const c2 = $("#iconCanvas2");
    const info = $("#iconInfo");
    const checks = $("#iconChecks");
    if (!c1 || !iconState.img) return;
    const smooth = $("#iconSmooth").value === "1";
    const ctx = c1.getContext("2d");
    ctx.clearRect(0, 0, 64, 64);
    ctx.imageSmoothingEnabled = smooth;
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(iconState.img, 0, 0, 64, 64);

    const ctx2 = c2.getContext("2d");
    ctx2.clearRect(0, 0, 64, 64);
    ctx2.imageSmoothingEnabled = false;
    ctx2.drawImage(c1, 0, 0);

    // 统计透明像素：客户端对半透明图标的处理不一致，很多会显示黑底
    let transparent = 0;
    try {
      const data = ctx.getImageData(0, 0, 64, 64).data;
      for (let i = 3; i < data.length; i += 4) if (data[i] < 250) transparent += 1;
    } catch (_) { /* ignore */ }

    const stage = $("#iconStage");
    if (stage) stage.classList.add("has-icon");
    const exact = iconState.w === 64 && iconState.h === 64;
    const square = iconState.w === iconState.h;
    info.innerHTML = `
      <div class="icon-file">
        <span class="mono">${esc(iconState.name)}</span>
        <span class="small dim">${iconState.w} × ${iconState.h} · ${(iconState.bytes / 1024).toFixed(1)} KB</span>
      </div>`;

    const rows = [];
    rows.push(iconCheck("ok", "格式为 PNG，客户端可识别"));
    if (exact) rows.push(iconCheck("ok", "尺寸正好 64×64，无需缩放"));
    else if (square) rows.push(iconCheck("warn", `已从 ${iconState.w}×${iconState.h} 缩放到 64×64，细节会损失`));
    else rows.push(iconCheck("bad", `原图不是正方形（${iconState.w}×${iconState.h}），会被拉伸变形，建议先裁剪`));
    if (transparent > 0) {
      rows.push(iconCheck("warn", `有 ${Math.round((transparent / 4096) * 100)}% 像素带透明通道，部分客户端会显示为黑底`));
    } else {
      rows.push(iconCheck("ok", "不透明，任何客户端都能正常显示"));
    }
    if (iconState.bytes > 512 * 1024) rows.push(iconCheck("warn", "文件偏大（超过 512KB），建议压缩后再用"));
    checks.innerHTML = rows.join("");
    $("#btnIconDownload").disabled = false;
  }

  function initIcon() {
    const drop = $("#iconDrop");
    if (!drop) return;
    $("#iconInput").addEventListener("change", (e) => {
      if (e.target.files && e.target.files[0]) loadIconFile(e.target.files[0]);
      e.target.value = "";
    });
    drop.addEventListener("click", () => $("#iconInput").click());
    ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
    ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
    drop.addEventListener("drop", (e) => {
      const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (f) loadIconFile(f);
    });
    $("#iconSmooth").addEventListener("change", renderIcon);
    $("#btnIconDownload").addEventListener("click", () => {
      if (!iconState.img) return;
      $("#iconCanvas").toBlob((blob) => {
        if (!blob) { toast("导出失败，请换个浏览器试试", true); return; }
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "server-icon.png";
        a.click();
        URL.revokeObjectURL(url);
        toast("已下载 server-icon.png");
      }, "image/png");
    });
  }

  /* ---------------- 命令速查 ---------------- */
  function renderCommands() {
    const q = $("#cmdSearch").value.trim().toLowerCase();
    const cats = ["全部", ...Array.from(new Set(state.commands.map((c) => c.cat)))];
    $("#cmdCats").innerHTML = cats.map((c) =>
      `<button class="btn sm ${c === state.cmdCat ? "primary" : "ghost"}" data-cat="${esc(c)}">${esc(c)}</button>`
    ).join("");
    const rows = state.commands.filter((c) => {
      const okCat = state.cmdCat === "全部" || c.cat === state.cmdCat;
      const okQ = !q || c.cmd.toLowerCase().includes(q) || c.desc.toLowerCase().includes(q);
      return okCat && okQ;
    });
    $("#cmdBody").innerHTML = rows.map((c) =>
      `<tr><td><code>${esc(c.cmd)}</code></td><td>${esc(c.desc)}</td><td><span class="tag">${esc(c.perm)}</span></td></tr>`
    ).join("") || `<tr><td colspan="3" class="dim" style="text-align:center;padding:24px">没有匹配的命令</td></tr>`;
  }

  /* ---------------- 配置体检 ---------------- */
  const cfg = { files: [] };

  const CFG_DEMO = `#Minecraft server properties
view-distance=16
simulation-distance=12
max-tick-time=-1
sync-chunk-writes=true
network-compression-threshold=-1
online-mode=false
enable-rcon=true
rcon.password=123456
enable-query=true
spawn-protection=16
max-players=100
`;

  function addCfgFiles(list) {
    const room = 6 - cfg.files.length;
    if (room <= 0) { toast("最多 6 个文件", true); return; }
    Array.from(list).slice(0, room).forEach((f) => {
      if (f.size > 1024 * 1024) { toast(`${f.name} 超过 1MB`, true); return; }
      const reader = new FileReader();
      reader.onload = () => {
        cfg.files = cfg.files.filter((x) => x.name !== f.name);
        cfg.files.push({ name: f.name, text: String(reader.result || "") });
        renderCfgFiles();
      };
      reader.readAsText(f, "utf-8");
    });
  }

  function renderCfgFiles() {
    const box = $("#cfgFileList");
    box.innerHTML = cfg.files.map((f, i) =>
      `<span class="filechip">${esc(f.name)} · ${(f.text.length / 1024).toFixed(1)}KB<button data-cfgrm="${i}" title="移除">×</button></span>`
    ).join("");
  }

  async function runCfgCheck() {
    const paste = $("#cfgText").value.trim();
    if (!cfg.files.length && !paste) { toast("请先上传配置文件或粘贴内容", true); return; }
    const fd = new FormData();
    cfg.files.forEach((f) => fd.append("files", new File([f.text], f.name, { type: "text/plain" })));
    if (paste && !cfg.files.length) {
      fd.append("paste", paste);
      fd.append("paste_name", $("#cfgKind").value);
    }
    const btn = $("#btnCfgCheck");
    btn.disabled = true;
    btn.textContent = "体检中…";
    try {
      const r = await api("/api/config/check", { method: "POST", body: fd });
      renderCfgResult(r);
      toast(r.total ? `发现 ${r.total} 项可调整` : "配置看起来不错");
    } catch (e) {
      toast(e.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "开始体检";
    }
  }

  function cfgIssueCard(it, idx) {
    const cid = `cfgfix${idx}`;
    return `
      <div class="cfg-issue ${it.severity}">
        <div class="cfg-issue-top">
          <span class="badge sev-${it.severity}">${esc(it.severity_label)}</span>
          <span class="cfg-issue-title">${esc(it.title)}</span>
          <span class="cfg-file-tag">${esc(it.file)}</span>
        </div>
        <div class="cfg-diff">
          <span class="cfg-now">${esc(it.current)}</span>
          <span class="cfg-arrow">→</span>
          <span class="cfg-rec">${esc(it.recommend)}</span>
        </div>
        <p class="cfg-why">${esc(it.why)}</p>
        <div class="cfg-fix">
          <pre>${esc(it.fix)}</pre>
          <button class="btn sm ghost" data-copy="${cid}">复制</button>
        </div>
        <textarea id="${cid}" class="hidden">${esc(it.fix)}</textarea>
      </div>`;
  }

  function renderCfgResult(r) {
    const tone = r.score >= 90 ? "ok" : r.score >= 75 ? "warn" : r.score >= 60 ? "mid" : "bad";
    const c = r.counts;
    const stat = [
      c.high ? `<span class="cfg-stat high">高风险 ${c.high}</span>` : "",
      c.medium ? `<span class="cfg-stat medium">建议调整 ${c.medium}</span>` : "",
      c.low ? `<span class="cfg-stat low">可选优化 ${c.low}</span>` : "",
      c.info ? `<span class="cfg-stat info">提示 ${c.info}</span>` : "",
    ].join("");
    const files = r.files.map((f) =>
      `<span class="filechip">${esc(f.name)} · ${f.keys} 项${f.note ? " · " + esc(f.note) : ""}</span>`
    ).join("");
    const missing = r.missing && r.missing.length
      ? `<div class="cfg-missing">补充 ${r.missing.map(esc).join("、")} 可以多查几项。</div>` : "";
    const list = r.total
      ? `<div class="card mt16"><div class="card-title mb12">问题清单</div>${r.issues.map(cfgIssueCard).join("")}</div>`
      : "";
    // 安全维度单独一张卡：只看“外人能不能进来/控制”，与性能建议分开
    const sec = r.security;
    let secHtml = "";
    if (sec && sec.checks && sec.checks.length) {
      const st = { pass: "通过", warn: "注意", fail: "风险" };
      const rows = sec.checks.map((k) => `
        <div class="sec-row ${k.status}">
          <span class="sec-dot"></span>
          <span class="sec-label">${esc(k.label)}</span>
          <span class="sec-note">${esc(k.note)}</span>
          <span class="sec-status">${st[k.status] || esc(k.status)}</span>
        </div>`).join("");
      const secTone = sec.score >= 90 ? "ok" : sec.score >= 75 ? "warn" : sec.score >= 60 ? "mid" : "bad";
      secHtml = `
        <div class="card mt16 sec-card">
          <div class="card-head">
            <div class="card-title">安全体检</div>
            <span class="cfg-stat ${secTone}">${esc(sec.grade)} 级 · ${sec.score} 分</span>
          </div>
          <div class="sec-rows">${rows}</div>
        </div>`;
    }
    $("#cfgResult").innerHTML = `
      <div class="card">
        <div class="cfg-hero ${tone}">
          <div class="cfg-score"><b>${r.score}</b><span>分</span></div>
          <div class="cfg-hero-main">
            <h3>配置健康度 ${r.grade} 级</h3>
            <p>${r.total ? `共 ${r.total} 项可调整` : "没有发现明显问题"}</p>
            <div class="cfg-stats">${stat}</div>
          </div>
        </div>
        <div class="cfg-files">${files}</div>
        ${missing}
      </div>
      ${secHtml}
      ${list || `<div class="card mt16"><div class="cfg-clean">配置处于健康状态，保持现状即可。</div></div>`}
    `;
  }

  /* ---------------- 连不上排查 ---------------- */
  const GUIDE = {
    root: {
      q: "玩家连不上服务器，具体是哪种表现？",
      hint: "选最接近的一条。不确定就先选最后一项，走通用检查。",
      opts: [
        ["一直转圈，最后连接超时", "timeout"],
        ["提示 Connection refused（连接被拒绝）", "refused"],
        ["提示 Unknown host / 找不到地址", "unknown"],
        ["提示版本不匹配 / Incompatible client", "version"],
        ["提示验证失败 / Invalid session", "auth"],
        ["能进服，但卡在加载地形", "loading"],
        ["不确定 / 其他情况", "other"],
      ],
    },
    timeout: {
      q: "在服务器本机上，用 127.0.0.1:25565 能进吗？",
      hint: "开游戏 → 多人游戏 → 直接连接 → 输入 127.0.0.1:25565（端口按实际改）。",
      opts: [
        ["能进，本机一切正常", "timeoutOk"],
        ["本机也进不去", "timeoutFail"],
        ["没试过 / 不方便试", "timeoutUnknown"],
      ],
    },
    timeoutOk: {
      r: {
        level: "warn", tag: "网络通路",
        title: "服务端是好的，问题卡在外面进不来",
        desc: "本机能进说明服务端在正常监听，超时发生在玩家到服务器的这一段路上。按下面顺序查，90% 都是第一条。",
        steps: [
          "确认玩家填的是<strong>公网 IP</strong>或域名，不是 <code>192.168.x.x</code>、<code>10.x.x.x</code>、<code>127.0.0.1</code>",
          "云服务器控制台 → <strong>安全组 / 防火墙</strong> → 入方向放行 <code>25565/TCP</code>（腾讯云、阿里云默认不放行）",
          "服务器系统防火墙：<code>sudo ufw status</code> 或 <code>sudo firewall-cmd --list-ports</code>，没放行就加",
          "用域名连的话，确认 A 记录指向当前公网 IP，且没有多余的 CDN 线路",
          "家用宽带 / NAT 后面：需要在路由器上做 25565 端口映射到内网机器",
        ],
        cmd: "sudo ss -tlnp | grep 25565\nsudo ufw status verbose",
        links: [{ text: "去测服务器状态", view: "ping" }],
      },
    },
    timeoutFail: {
      r: {
        level: "high", tag: "服务端未就绪",
        title: "服务端没起来，或者端口不对",
        desc: "本机都进不去，说明没有进程在 25565 上监听。先看控制台，再看端口。",
        steps: [
          "看启动日志有没有 <code>Done (12.345s)! For help, type \"help\"</code>，没有就是还在启动或启动失败",
          "确认 <code>server.properties</code> 里的 <code>server-port</code> 是多少，玩家要连同一个端口",
          "端口被占用（上次没关干净）：<code>sudo ss -tlnp | grep 25565</code> 看到别的进程就处理掉",
          "崩溃循环：把 <code>logs/latest.log</code> 传到「日志诊断」跑一遍",
        ],
        cmd: "sudo ss -tlnp | grep 25565\nps aux | grep -i java",
        links: [{ text: "去诊断日志", view: "logs" }],
      },
    },
    timeoutUnknown: {
      r: {
        level: "warn", tag: "先分边界",
        title: "先做两步，判断问题在哪一侧",
        desc: "不用猜，两个动作就能把范围切一半：本机自连 + 外部端口探测。",
        steps: [
          "本机开游戏连 <code>127.0.0.1:25565</code>：能进 → 服务端正常，查安全组和端口映射；不能进 → 查服务端",
          "在「服务器状态」里填公网 IP 和端口探测一次，超时说明外部根本到不了",
          "两个都失败时，优先按「服务端没起来」那套查",
        ],
        links: [{ text: "探测服务器状态", view: "ping" }, { text: "诊断启动日志", view: "logs" }],
      },
    },
    refused: {
      r: {
        level: "high", tag: "端口未监听",
        title: "连接被拒绝：TCP 到了，但没人接",
        desc: "refused 是对方机器明确回了 RST，通常不是防火墙拦（拦是超时），而是这个端口没有程序在听。",
        steps: [
          "服务端是否正在启动 / 刚崩溃重启中，等 <code>Done</code> 出现再连",
          "核对 <code>server-port</code> 与玩家填的端口是否一致，改过端口最容易忘",
          "<code>sudo ss -tlnp | grep 25565</code> 看有没有 java 进程监听，没有就是没起来",
          "面板服 / Docker：确认容器端口映射写对了（<code>-p 25565:25565</code>）",
        ],
        cmd: "sudo ss -tlnp | grep 25565",
        links: [{ text: "去看启动日志", view: "logs" }],
      },
    },
    unknown: {
      r: {
        level: "warn", tag: "域名解析",
        title: "客户端根本没解析出地址",
        desc: "Unknown host 是 DNS 层面的失败，跟服务端开没开没关系。先确认域名本身能不能解析。",
        steps: [
          "核对域名拼写，别把 <code>mc.xxx.com</code> 写成 <code>mc.xxx.cn</code>",
          "在电脑上执行 <code>nslookup 你的域名</code>，没有返回 IP 就是解析没生效或域名过期",
          "刚改过 DNS：等待生效（通常 10 分钟到 2 小时），本地 DNS 缓存可 <code>ipconfig /flushdns</code>",
          "用域名不带端口进服，需要 <code>_minecraft._tcp</code> 的 SRV 记录；没配就老老实实写 <code>域名:端口</code>",
        ],
        cmd: "nslookup mc.example.com",
        links: [{ text: "去测服务器状态", view: "ping" }],
      },
    },
    version: {
      r: {
        level: "warn", tag: "版本不匹配",
        title: "客户端版本和服务端对不上",
        desc: "服务端只接受协议号一致的客户端。大版本之间（如 1.20 与 1.21）默认不互通。",
        steps: [
          "看启动日志第一行的 <code>Starting minecraft server version X.X.X</code>，这就是服务端版本",
          "让玩家在启动器里选同一版本，或用对应版本的客户端",
          "必须跨版本：装 <strong>ViaVersion</strong>（服务端）+ 必要时 <strong>ViaBackwards</strong>，重启后低版本客户端可进",
          "模组服：客户端要装和服务端一致的模组列表，缺一个都可能被判为不兼容",
        ],
        cmd: "grep -m1 \"Starting minecraft server version\" logs/latest.log",
        links: [{ text: "诊断日志", view: "logs" }],
      },
    },
    auth: {
      r: {
        level: "warn", tag: "正版验证",
        title: "验证失败，多半是正版 / 代理转发的问题",
        desc: "服务端开着正版验证，但客户端没通过 Mojang 验证，或者代理没有正确转发身份。",
        steps: [
          "玩家用<strong>正版启动器</strong>登录，离线启动器在正版服一定进不来",
          "服务器在 BungeeCord / Velocity 后面：检查 <code>online-mode</code> 只在代理上开，后端服设 <code>false</code>",
          "Velocity 要配 <code>forwarding-secret</code>，BungeeCord 要开 <code>bungeecord: true</code> 且后端 <code>spigot.yml</code> 里 <code>bungeecord: true</code>",
          "代理和后端不在同一台机器时，防火墙只允许代理 IP 访问后端端口",
        ],
        links: [{ text: "诊断日志", view: "logs" }],
      },
    },
    loading: {
      r: {
        level: "warn", tag: "区块加载慢",
        title: "能进服但卡加载，通常是区块生成或带宽",
        desc: "卡在「正在下载地形」说明登录已通过，卡的是区块数据。新图、大视距、低 TPS 都会这样。",
        steps: [
          "看服务端 TPS：Paper 执行 <code>/tps</code>，低于 15 就是服务端跟不上",
          "视距别开太大：<code>view-distance</code> 建议 6–8，人越多越低",
          "新开的地图先预生成：装 <strong>Chunky</strong> 跑一遍，玩家走到哪都不用现生成",
          "上行带宽：每个玩家进服瞬间要拉几 MB 区块，小带宽机器会明显卡",
        ],
        links: [{ text: "体检配置", view: "configcheck" }, { text: "看性能报告", view: "spark" }],
      },
    },
    other: {
      r: {
        level: "warn", tag: "通用检查",
        title: "按这个顺序过一遍，基本能定位",
        desc: "不确定现象时，从里到外四层依次确认：进程 → 端口 → 防火墙 → DNS。",
        steps: [
          "<strong>进程</strong>：<code>ps aux | grep java</code> 有服务端进程吗，启动日志到 <code>Done</code> 了吗",
          "<strong>端口</strong>：<code>sudo ss -tlnp | grep 25565</code>，有监听才算服务端就绪",
          "<strong>防火墙</strong>：云安全组入方向放行 25565/TCP，系统防火墙同步放行",
          "<strong>DNS</strong>：<code>nslookup 域名</code> 能返回正确公网 IP",
          "四层都通还是进不去，把日志丢进「日志诊断」，或者用「服务器状态」探测一次看握手返回",
        ],
        cmd: "ps aux | grep -i java\nsudo ss -tlnp | grep 25565\nsudo ufw status",
        links: [{ text: "日志诊断", view: "logs" }, { text: "服务器状态", view: "ping" }],
      },
    },
  };

  const guideState = { path: [] };

  function renderGuide(nodeId = "root") {
    const flow = $("#guideFlow");
    const node = GUIDE[nodeId] || GUIDE.root;
    const history = guideState.path.map((p) => `
      <div class="guide-done">
        <span class="guide-done-q">${esc(p.q)}</span>
        <span class="guide-done-a">${esc(p.choice)}</span>
      </div>`).join("");

    let body = "";
    if (node.r) {
      const r = node.r;
      const badge = r.level === "ok" ? "sev-low" : r.level === "warn" ? "sev-medium" : "sev-high";
      body = `
        <div class="guide-result ${r.level}">
          <div class="guide-result-top">
            <span class="badge ${badge}">${esc(r.tag)}</span>
            <h3>${esc(r.title)}</h3>
          </div>
          <p class="guide-desc">${esc(r.desc)}</p>
          <ol class="steps">${r.steps.map((s) => `<li>${s}</li>`).join("")}</ol>
          ${r.cmd ? `<div class="cfg-fix"><pre>${esc(r.cmd)}</pre></div>` : ""}
          <div class="flex gap8 mt12 wrap">
            ${(r.links || []).map((l) => `<button class="btn sm ghost" data-goto="${l.view}">${esc(l.text)}</button>`).join("")}
            <button class="btn sm ghost" id="guideAgain">换个现象再查</button>
          </div>
        </div>`;
    } else {
      body = `
        <div class="guide-q-card">
          <div class="guide-q">${esc(node.q)}</div>
          ${node.hint ? `<div class="guide-hint">${esc(node.hint)}</div>` : ""}
          <div class="guide-opts">
            ${node.opts.map(([text, to]) => `
              <button class="guide-opt" data-to="${to}" data-text="${esc(text)}">
                <span>${esc(text)}</span><i>→</i>
              </button>`).join("")}
          </div>
        </div>`;
    }

    flow.innerHTML = history + body;

    flow.querySelectorAll("[data-to]").forEach((b) => {
      b.addEventListener("click", () => {
        guideState.path.push({ q: node.q, choice: b.dataset.text });
        renderGuide(b.dataset.to);
        flow.lastElementChild && flow.lastElementChild.scrollIntoView({ behavior: "smooth", block: "nearest" });
      });
    });
    flow.querySelectorAll("[data-goto]").forEach((b) => {
      b.addEventListener("click", () => switchView(b.dataset.goto));
    });
    const again = $("#guideAgain");
    if (again) again.addEventListener("click", () => { guideState.path = []; renderGuide("root"); });
  }

  /* ---------------- 事件绑定 ---------------- */

  /* ---------------- Spark 性能报告 ---------------- */
  function sparkKpi(label, value, sub, tone) {
    return `<div class="kpi">
      <span>${esc(label)}</span>
      <b class="${tone || ""}">${esc(value)}</b>
      ${sub ? `<em>${esc(sub)}</em>` : ""}
    </div>`;
  }

  function renderSpark(d) {
    const box = $("#sparkResult");
    const p = d.platform || {};
    const s = d.stats || {};
    const tree = d.tree || {};
    const tps = s.tps || {};
    const mspt = s.mspt || {};
    const heap = s.heap || null;
    const gc = s.gc || null;

    const tpsVal = tps["1m"];
    const tpsTone = tpsVal == null ? "" : tpsVal < 15 ? "bad" : tpsVal < 19 ? "warn" : "good";
    const msptVal = mspt["1m"];
    const msptTone = msptVal == null ? "" : msptVal > 60 ? "bad" : msptVal > 50 ? "warn" : "good";
    const gcVal = gc && gc.pct != null ? gc.pct : null;
    const gcTone = gcVal == null ? "" : gcVal >= 15 ? "bad" : gcVal >= 8 ? "warn" : "good";

    const kpis = [
      sparkKpi("平台", (p.name || "未知") + (p.minecraft ? " · " + p.minecraft : ""), p.spark_version ? "spark " + p.spark_version : ""),
      sparkKpi("采样时长", d.duration ? d.duration + " 秒" : (d.windows ? d.windows + " 个窗口" : "—"), d.interval ? "间隔 " + d.interval + "ms" : ""),
      sparkKpi("TPS", tpsVal != null ? String(tpsVal) : "—", tps["5m"] != null ? "5 分钟 " + tps["5m"] : "报告未包含", tpsTone),
      sparkKpi("MSPT", msptVal != null ? msptVal + " ms" : "—", msptVal != null && msptVal > 50 ? "超过 50ms 目标线" : "在目标线内", msptTone),
      sparkKpi("GC 停顿", gcVal != null ? gcVal + "%" : "—", gc && gc.count != null ? gc.count + " 次 · 平均 " + (gc.avg_ms != null ? gc.avg_ms + "ms" : "—") : "报告未包含", gcTone),
      sparkKpi("堆内存", heap ? `${heap.used_mb} / ${heap.total_mb} MB` : "—", heap && heap.total_mb ? Math.round((heap.used_mb / heap.total_mb) * 100) + "% 已用" : ""),
      sparkKpi("在线人数", s.players != null ? s.players + " 人" : "—", (d.plugin_count || 0) + " 个插件 / 模组"),
    ].join("");

    const quality = d.quality || {};
    const qualityHtml = (quality.issues || []).length
      ? `<div class="spark-quality">${quality.issues.map((i) => `<div class="q-item ${esc(i.level)}">${esc(i.text)}</div>`).join("")}</div>`
      : "";

    const pf = d.profile || {};
    const profileHtml = pf.frames
      ? `<div class="spark-mode">
          <span class="mode-tag ${esc(pf.mode)}">${esc(pf.mode_label)}</span>
          <span>中位 <b>${pf.median_ms}</b> ms</span>
          <span>P95 <b>${pf.p95_ms}</b> ms</span>
          <span>峰值 <b>${pf.max_ms}</b> ms${pf.peak_ratio >= 2 ? ` · 中位的 ${pf.peak_ratio} 倍` : ""}</span>
          <span>主线程占用 <b>${pf.busy_pct != null ? pf.busy_pct + "%" : "—"}</b></span>
        </div>`
      : "";

    const owners = tree.owners || [];
    const ownersHtml = owners.map((o) => {
      const tone = /Minecraft|Paper|Bukkit/.test(o.name) ? "green" : /未归因/.test(o.name) ? "gray" : "amber";
      return `<div class="owner-row">
        <div class="owner-top"><span>${esc(o.name)}</span><b>${o.pct}%</b></div>
        <div class="bar"><i class="${tone}" style="width:${Math.min(o.pct, 100)}%"></i></div>
      </div>`;
    }).join("");

    const hot = tree.hot || [];
    const maxPct = hot.length ? Math.max(...hot.map((h) => h.pct)) : 1;
    const hotHtml = hot.map((h, i) => `<div class="hot-row">
        <div class="hot-rank">${String(i + 1).padStart(2, "0")}</div>
        <div class="hot-main">
          <div class="hot-name" title="${esc(h.class)}.${esc(h.method)}"><span class="full">${esc(h.class)}</span><span class="short">${esc(String(h.class || "").split(".").pop())}</span>.${esc(h.method)}</div>
          <div class="hot-sub">${esc(h.owner)}</div>
          <div class="hot-track"><i style="width:${Math.max(4, (h.pct / maxPct) * 100)}%"></i></div>
        </div>
        <div class="hot-pct">${h.pct}%</div>
      </div>`).join("");

    const threads = d.threads || [];
    const kindTone = { main: "green", network: "amber", async: "amber", jvm: "gray", other: "gray" };
    const threadsHtml = threads.length > 1
      ? `<div class="thread-block">
          <div class="thread-head"><span>线程分布</span><span>占墙钟时间</span></div>
          ${threads.map((t) => {
            const top = (t.hot || []).slice(0, 2)
              .map((h) => `${String(h.class || "").split(".").pop()}.${h.method || ""}`)
              .join(" · ");
            return `<div class="thread-row">
              <div class="thread-top">
                <span>${esc(t.name)}${t.kind === "main" ? "" : `<em>${esc(t.kind_label)}</em>`}</span>
                <b>${t.wall_pct != null ? t.wall_pct + "%" : "—"}</b>
              </div>
              <div class="bar"><i class="${kindTone[t.kind] || "gray"}" style="width:${Math.min(t.wall_pct || 0, 100)}%"></i></div>
              ${top ? `<div class="thread-sub">${esc(top)}</div>` : ""}
            </div>`;
          }).join("")}
        </div>`
      : "";

    const tips = d.tips || [];
    const tipsHtml = tips.map((t) => `<div class="tip ${esc(t.level)}">
        <b>${esc(t.title)}${t.evidence ? `<span class="ev">${esc(t.evidence)}</span>` : ""}</b><p>${esc(t.text)}</p>
      </div>`).join("");

    const partialNote = d.partial
      ? `<div class="note mt12">只取到了报告概览：完整采样树没有拿到（体积过大或抓取失败），所以没有热点排行。</div>`
      : "";

    const noTree = !d.has_tree
      ? `<div class="card mt16">
          <div class="empty-state">
            <h3>这次只拿到了概览</h3>
            <p>TPS、MSPT、内存还能看，但没有采样树就定位不到热点。用 <code>/spark profiler start --timeout 120</code> 重新采样，或上传完整的报告 JSON。</p>
          </div>
        </div>`
      : "";

    box.innerHTML = `<div class="card">
        <div class="card-head">
          <div class="card-title">报告概览</div>
          <div class="flex aic gap8">
            ${d.demo ? '<span class="pill amber">示例数据</span>' : ""}
            ${d.id === "local" ? '<span class="pill gray">本地 JSON</span>' : ""}
            ${d.url ? `<a class="small" href="${esc(d.url)}" target="_blank" rel="noopener">在 Spark 中打开 ↗</a>` : ""}
          </div>
        </div>
        <div class="spark-kpis">${kpis}</div>
        ${qualityHtml}
        ${profileHtml}
        ${partialNote}
      </div>
      ${(owners.length || threadsHtml) ? `<div class="spark-grid mt16">
        <div class="card">
          <div class="card-head"><div class="card-title">时间花在哪</div><span class="small dim">${d.scope === "proxy" ? "采样线程自身耗时归属" : "主线程自身耗时归属"}</span></div>
          ${owners.length ? `<div class="owners">${ownersHtml}</div>` : '<p class="small dim">这份报告没有可归因的调用树。</p>'}
          ${threadsHtml}
          ${(tree.thread || (d.plugins || []).length) ? `<div class="spark-meta">
            ${tree.thread ? `<div><span>采样线程</span><b>${esc(tree.thread)}${d.thread_count > 1 ? `（共 ${d.thread_count} 个线程）` : ""}</b></div>` : ""}
            ${(d.plugins || []).length ? `<div><span>加载的组件</span><b>${esc(d.plugins.slice(0, 5).join("、"))}${d.plugins.length > 5 ? " 等 " + d.plugins.length + " 个" : ""}</b></div>` : ""}
          </div>` : ""}
        </div>
        <div class="card">
          <div class="card-head"><div class="card-title">怎么处理</div></div>
          <div class="tips">${tipsHtml || '<p class="small dim">暂无建议</p>'}</div>
        </div>
      </div>` : ""}
      ${hot.length ? `<div class="card mt16">
        <div class="card-head"><div class="card-title">热点方法 TOP ${hot.length}</div><span class="small dim">${esc(tree.thread || "主线程")} · 按自身耗时占比</span></div>
        <div class="hot-list">${hotHtml}</div>
      </div>` : ""}
      ${noTree}`;
  }

  async function runSpark(demo) {
    const input = $("#sparkUrl");
    const url = input.value.trim();
    if (!demo && !url) {
      toast("先粘贴 Spark 报告链接", true);
      input.focus();
      return;
    }
    const box = $("#sparkResult");
    const btn = demo ? $("#btnSparkDemo") : $("#btnSpark");
    box.innerHTML = `<div class="card"><div class="empty-state">
        <div class="spark-spinner"></div>
        <h3>正在拉取并解析报告</h3>
        <p>完整采样树可能有十几 MB，通常几秒内完成。</p>
      </div></div>`;
    btn.disabled = true;
    const old = btn.textContent;
    btn.textContent = demo ? "加载中" : "分析中";
    try {
      const r = await api(demo ? "/api/spark/sample" : "/api/spark", demo ? {} : {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url }),
      });
      renderSpark(r);
    } catch (e) {
      box.innerHTML = `<div class="card"><div class="empty-state">
          <h3>没能解析这份报告</h3>
          <p>${esc(e.message || "未知错误")}</p>
          <p class="small dim" style="margin-top:8px">确认链接形如 spark.lucko.me/AbCdEf1234，且报告没有过期。</p>
        </div></div>`;
    } finally {
      btn.disabled = false;
      btn.textContent = old;
    }
  }

  async function runSparkFile(file) {
    if (!file) return;
    if (file.size > 16 * 1024 * 1024) {
      toast("JSON 超过 16MB，请缩短采样时间后重新导出", true);
      return;
    }
    const box = $("#sparkResult");
    const btn = $("#btnSparkFile");
    box.innerHTML = `<div class="card"><div class="empty-state">
        <div class="spark-spinner"></div>
        <h3>正在读取本地报告</h3>
        <p>${esc(file.name)} · ${(file.size / 1048576).toFixed(1)} MB</p>
      </div></div>`;
    btn.disabled = true;
    const old = btn.textContent;
    btn.textContent = "解析中";
    try {
      const text = await file.text();
      let data;
      try {
        data = JSON.parse(text);
      } catch (e) {
        throw new Error("这个文件不是合法的 JSON");
      }
      const r = await api("/api/spark", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ data }),
      });
      renderSpark(r);
    } catch (e) {
      box.innerHTML = `<div class="card"><div class="empty-state">
          <h3>没能解析这份报告</h3>
          <p>${esc(e.message || "未知错误")}</p>
          <p class="small dim" style="margin-top:8px">需要 spark 导出的原始 JSON：spark.lucko.me/报告ID?raw=1&amp;full=true</p>
        </div></div>`;
    } finally {
      btn.disabled = false;
      btn.textContent = old;
    }
  }

  /* ---------------- 意见反馈 ---------------- */
  const FB_TYPE_LABEL = { bug: "问题反馈", idea: "功能建议", content: "内容纠错", other: "其他" };
  let fbType = "bug";
  let fbCaptcha = null;

  function setFbType(type) {
    fbType = FB_TYPE_LABEL[type] ? type : "bug";
    $$(".fb-type").forEach((b) => {
      const on = b.dataset.fbType === fbType;
      b.classList.toggle("active", on);
      b.setAttribute("aria-checked", on ? "true" : "false");
    });
  }

  function updateFbCount() {
    const ta = $("#fbContent");
    const el = $("#fbCount");
    if (!ta || !el) return;
    const n = ta.value.length;
    el.textContent = `${n} / 1000`;
    el.classList.toggle("warn", n > 900 && n < 1000);
    el.classList.toggle("over", n >= 1000);
  }

  function resetFeedback() {
    const form = $("#fbForm");
    if (!form) return;
    form.hidden = false;
    $("#fbDone").hidden = true;
    $("#fbContent").value = "";
    $("#fbContact").value = "";
    $("#fbWebsite").value = "";
    $("#fbResult").className = "test-result";
    $("#fbResult").textContent = "";
    setFbType("bug");
    $("#fbSub").textContent = "用一句话说说遇到的问题，或者你希望加什么功能";
    updateFbCount();
    if (fbCaptcha) fbCaptcha.invalidate();
  }

  function openFeedback() {
    const modal = $("#fbModal");
    if (!modal) return;
    closeSheet();
    modal.classList.add("open");
    modal.setAttribute("aria-hidden", "false");
    document.body.classList.add("fb-open");
    if (fbCaptcha) fbCaptcha.ensureLoaded();
    // 手机不自动聚焦，否则底部抽屉会被键盘顶起来
    if (!isMobile()) setTimeout(() => $("#fbContent").focus(), 120);
  }

  function closeFeedback() {
    const modal = $("#fbModal");
    if (!modal || !modal.classList.contains("open")) return;
    // 提交成功后再关闭，重置成空白表单，方便下次反馈
    if (!$("#fbDone").hidden) resetFeedback();
    modal.classList.remove("open");
    modal.setAttribute("aria-hidden", "true");
    document.body.classList.remove("fb-open");
  }

  async function submitFeedback(e) {
    if (e) e.preventDefault();
    const content = $("#fbContent").value.trim();
    const out = $("#fbResult");
    out.className = "test-result";
    out.textContent = "";

    if (content.length < 5) {
      out.className = "test-result err";
      out.textContent = "再多写几个字吧（至少 5 个字）";
      $("#fbContent").focus();
      return;
    }

    const pass = fbCaptcha ? fbCaptcha.getToken() : null;
    if (fbCaptcha && !pass) {
      out.className = "test-result err";
      out.textContent = "请先拖动滑块完成验证";
      if (fbCaptcha.el && fbCaptcha.el.scrollIntoView) {
        fbCaptcha.el.scrollIntoView({ block: "nearest", behavior: "smooth" });
      }
      return;
    }

    const btn = $("#fbSubmit");
    btn.disabled = true;
    btn.textContent = "提交中…";
    try {
      const view = document.body.dataset.view || "dashboard";
      const r = await api("/api/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          type: fbType,
          content,
          contact: $("#fbContact").value.trim(),
          page: (VIEW_META[view] || [view])[0],
          path: location.pathname + location.search,
          ua: navigator.userAgent,
          viewport: `${window.innerWidth}x${window.innerHeight}`,
          website: $("#fbWebsite").value,
          ticket: pass ? pass.ticket : "",
          randstr: pass ? pass.randstr : "",
          check: pass ? pass.check : "",
        }),
      });
      if (fbCaptcha) fbCaptcha.invalidate();
      $("#fbNo").textContent = r.id || "—";
      $("#fbSub").textContent = "这条反馈已进入待处理列表";
      $("#fbForm").hidden = true;
      $("#fbDone").hidden = false;
      $("#fbDoneClose").focus();
    } catch (err) {
      // 通行证一次有效，提交失败也换一道新题，避免拿作废的通行证反复提交
      if (fbCaptcha) fbCaptcha.reset();
      out.className = "test-result err";
      out.textContent = err.message || "提交失败，请稍后再试";
    } finally {
      btn.disabled = false;
      btn.textContent = "提交反馈";
    }
  }

  function bindFeedback() {
    const modal = $("#fbModal");
    if (!modal) return;
    document.addEventListener("click", (e) => {
      if (e.target.closest("[data-feedback]")) {
        e.preventDefault();
        openFeedback();
      }
    });
    const fbCapBox = $("#fbCaptcha");
    if (fbCapBox && window.SliderCaptcha) {
      // 打开弹窗时才发题，不拖慢首页首屏
      fbCaptcha = new SliderCaptcha(fbCapBox, { autoLoad: false });
    }
    modal.addEventListener("click", (e) => { if (e.target === modal) closeFeedback(); });
    $("#fbClose").addEventListener("click", closeFeedback);
    $("#fbCancel").addEventListener("click", closeFeedback);
    $("#fbDoneClose").addEventListener("click", closeFeedback);
    $("#fbForm").addEventListener("submit", submitFeedback);
    $("#fbContent").addEventListener("input", updateFbCount);
    $$(".fb-type").forEach((b) => b.addEventListener("click", () => setFbType(b.dataset.fbType)));
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && modal.classList.contains("open")) closeFeedback();
    });
    updateFbCount();
  }

  function bind() {
    $$(".nav-item:not(.nav-ext)").forEach((b) => b.addEventListener("click", () => switchView(b.dataset.view)));

    $("#btnSpark").addEventListener("click", () => runSpark(false));
    $("#btnSparkDemo").addEventListener("click", () => runSpark(true));
    $("#sparkUrl").addEventListener("keydown", (e) => { if (e.key === "Enter") runSpark(false); });
    const sparkFile = $("#sparkFile");
    if (sparkFile) {
      $("#btnSparkFile").addEventListener("click", () => sparkFile.click());
      sparkFile.addEventListener("change", () => {
        const f = sparkFile.files && sparkFile.files[0];
        sparkFile.value = "";
        if (f) runSparkFile(f);
      });
    }

    document.addEventListener("click", (e) => {
      if (e.target.closest("[data-export]")) exportReport();
      if (e.target.closest("[data-share]")) shareReport();
    });

    // 分享弹窗
    $("#shareClose").addEventListener("click", closeShare);
    $("#shareModal").addEventListener("click", (e) => {
      if (e.target === $("#shareModal")) closeShare();
    });
    $("#btnCopyShare").addEventListener("click", () => copyText($("#shareUrl").value));
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && $("#shareModal").classList.contains("open")) closeShare();
    });

    // 文件
    $("#dropzone").addEventListener("click", () => $("#fileInput").click());
    $("#heroUpload").addEventListener("click", () => { switchView("logs"); setTimeout(() => $("#fileInput").click(), 250); });
    $("#fileInput").addEventListener("change", (e) => { addFiles(e.target.files); e.target.value = ""; });
    const dz = $("#dropzone");
    ["dragenter", "dragover"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("over"); }));
    ["dragleave", "drop"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove("over"); }));
    dz.addEventListener("drop", (e) => { if (e.dataTransfer.files.length) addFiles(e.dataTransfer.files); });
    $("#fileList").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-rmfile]");
      if (!btn) return;
      state.files.splice(Number(btn.dataset.rmfile), 1);
      renderFileList();
    });

    // 配置体检
    $("#cfgDrop").addEventListener("click", () => $("#cfgInput").click());
    $("#cfgInput").addEventListener("change", (e) => { addCfgFiles(e.target.files); e.target.value = ""; });
    const cdz = $("#cfgDrop");
    ["dragenter", "dragover"].forEach((ev) => cdz.addEventListener(ev, (e) => { e.preventDefault(); cdz.classList.add("over"); }));
    ["dragleave", "drop"].forEach((ev) => cdz.addEventListener(ev, (e) => { e.preventDefault(); cdz.classList.remove("over"); }));
    cdz.addEventListener("drop", (e) => { if (e.dataTransfer.files.length) addCfgFiles(e.dataTransfer.files); });
    $("#cfgFileList").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-cfgrm]");
      if (!btn) return;
      cfg.files.splice(Number(btn.dataset.cfgrm), 1);
      renderCfgFiles();
    });
    $("#btnCfgCheck").addEventListener("click", runCfgCheck);
    $("#btnCfgDemo").addEventListener("click", () => {
      cfg.files = [];
      renderCfgFiles();
      $("#cfgKind").value = "server.properties";
      $("#cfgText").value = CFG_DEMO;
      toast("已载入示例配置，点「开始体检」");
    });
    $("#btnCfgClear").addEventListener("click", () => {
      cfg.files = [];
      renderCfgFiles();
      $("#cfgText").value = "";
      $("#cfgResult").innerHTML = `<div class="card"><div class="empty-state">
        <h3>已清空</h3><p>重新上传或粘贴配置即可体检。</p></div></div>`;
    });
    $("#cfgResult").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-copy]");
      if (!btn) return;
      const ta = document.getElementById(btn.dataset.copy);
      if (!ta) return;
      const done = () => toast("已复制");
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(ta.value).then(done).catch(() => { ta.select(); toast("请手动复制", true); });
      } else {
        ta.classList.remove("hidden");
        ta.select();
        try { document.execCommand("copy"); done(); } catch (_) { toast("复制失败，请手动选择", true); }
        ta.classList.add("hidden");
      }
    });

    // 连不上排查
    renderGuide("root");
    $("#btnGuideReset").addEventListener("click", () => { guideState.path = []; renderGuide("root"); });

    $("#btnPasteToggle").addEventListener("click", () => {
      const w = $("#pasteWrap");
      w.classList.toggle("hidden");
      $("#btnPasteToggle").textContent = w.classList.contains("hidden") ? "展开" : "收起";
    });
    $("#btnAnalyze").addEventListener("click", () => runAnalysis());
    $("#btnClear").addEventListener("click", () => {
      state.files = [];
      renderFileList();
      $("#logText").value = "";
      toast("已清空输入");
    });
    $$("[data-sample]").forEach((b) => b.addEventListener("click", () => runAnalysis({ sample: b.dataset.sample })));
    $("#dashMore").addEventListener("click", () => switchView("logs"));
    $("#btnRedo").addEventListener("click", () => { switchView("logs"); $("#logText").focus(); });
    $("#heroPing").addEventListener("click", () => { switchView("ping"); setTimeout(() => $("#pingHost").focus(), 150); });

    // 聊天
    renderSuggest();
    $("#chatSuggest").addEventListener("click", (e) => {
      const b = e.target.closest("[data-q]");
      if (b) sendChat(b.dataset.q);
    });
    // 防护提示里的建议提问
    $("#chatLog").addEventListener("click", (e) => {
      const b = e.target.closest(".guard-chip[data-q]");
      if (b) sendChat(b.dataset.q);
    });
    $("#btnSend").addEventListener("click", () => sendChat());
    $("#chatInput").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendChat(); }
    });
    $("#chatInput").addEventListener("input", autoGrow);
    $("#btnClearChat").addEventListener("click", () => {
      state.chat = [];
      $("#chatLog").innerHTML = "";
      $("#chatSuggest").style.display = "";
      greet();
    });

    // 探测
    $("#btnPing").addEventListener("click", doPing);
    $("#pingHost").addEventListener("keydown", (e) => { if (e.key === "Enter") doPing(); });
    $("#pingPort").addEventListener("keydown", (e) => { if (e.key === "Enter") doPing(); });

    // 配置
    $("#cfgPreset").addEventListener("change", (e) => applyPreset(e.target.value));
    $("#cfgView").addEventListener("input", syncRangeLabels);
    $("#cfgSim").addEventListener("input", syncRangeLabels);
    $("#btnGenConfig").addEventListener("click", buildConfig);
    $("#btnCopyConfig").addEventListener("click", () => copyText($("#cfgOutput").textContent));
    $("#btnDownloadConfig").addEventListener("click", () => download("server.properties", $("#cfgOutput").textContent));

    // 参数
    $("#ramRange").addEventListener("input", (e) => { $("#ramVal").textContent = e.target.value + " GB"; });
    $("#btnGenFlags").addEventListener("click", buildFlags);
    $("#btnCopyFlags").addEventListener("click", () => copyText($("#flagsOutput").textContent));
    $("#btnDownloadFlags").addEventListener("click", () => download($("#flagsOutput").dataset.filename || "start.sh", $("#flagsOutput").textContent));

    // 命令
    $("#cmdSearch").addEventListener("input", renderCommands);
    $("#cmdCats").addEventListener("click", (e) => {
      const b = e.target.closest("[data-cat]");
      if (!b) return;
      state.cmdCat = b.dataset.cat;
      renderCommands();
    });

    // 通用复制
    document.addEventListener("click", (e) => {
      const b = e.target.closest(".copy-btn");
      if (!b) return;
      const box = b.closest(".codebox");
      if (box) copyText(box.textContent.replace("复制", "").trim());
    });

    initMotd();
    initIcon();

  }

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      toast("已复制到剪贴板");
    } catch (_) {
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
      toast("已复制到剪贴板");
    }
  }

  function greet() {
    const log = $("#chatLog");
    appendMsg("assistant",
      "你好，我是 **MC Copilot**。可以帮你排查卡顿、崩溃、模组冲突、插件报错，也能给出配置与运维建议。\n\n" +
      "· 有日志：先去「日志诊断」上传，我回答时会自动引用诊断结论\n" +
      "· 没日志：直接描述现象，例如「1.20.4 Paper，30 人，TPS 只有 12」\n" +
      "· 范围：只聊《我的世界》相关的技术问题，其他话题会自动拦下并提示");
    log.scrollTop = 0;
  }

  /* ---------------- 日夜模式 ---------------- */
  const THEME_KEY = "mc-theme";

  function currentTheme() {
    return document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
  }

  function applyTheme(theme, persist) {
    const dark = theme === "dark";
    document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", dark ? "#08080a" : "#f2f3f7");
    const btn = $("#btnTheme");
    if (btn) {
      const label = dark ? "切换白天模式" : "切换夜间模式";
      btn.title = label;
      btn.setAttribute("aria-label", label);
    }
    const side = $("#btnThemeSide");
    if (side) side.setAttribute("aria-pressed", dark ? "true" : "false");
    if (persist) {
      try { localStorage.setItem(THEME_KEY, dark ? "dark" : "light"); } catch (_) { /* 隐私模式 */ }
    }
  }

  function toggleTheme() {
    applyTheme(currentTheme() === "dark" ? "light" : "dark", true);
  }

  async function init() {
    document.body.dataset.view = "dashboard";
    applyTheme(currentTheme(), false);
    document.addEventListener("click", (e) => {
      if (e.target.closest("#btnTheme, #btnThemeSide")) toggleTheme();
    });
    bind();
    bindFeedback();
    buildMobileNav();
    syncMobileNav(document.body.dataset.view || "dashboard");
    greet();
    loadStatus();
    loadSite();
    try {
      const r = await api("/api/commands");
      state.commands = r.commands;
      renderCommands();
    } catch (_) { /* ignore */ }
    applyPreset("survival");
    buildFlags();
    buildConfig();

    restoreAnalysis();

    const params = new URLSearchParams(location.search);
    const sample = params.get("sample");
    const view = params.get("view");
    if (sample) setTimeout(() => runAnalysis({ sample }), 120);
    else if (view && VIEW_META[view]) switchView(view);

    trackPageview();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
