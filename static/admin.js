(function () {
  "use strict";

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));

  let toastTimer = null;
  function toast(msg, isErr) {
    const el = $("#toast");
    el.textContent = msg;
    el.classList.toggle("err", !!isErr);
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 2600);
  }

  async function api(path, opts) {
    const res = await fetch(path, Object.assign({ credentials: "same-origin" }, opts));
    if (res.status === 401) {
      location.replace("/login?next=/admin");
      throw new Error("登录已过期");
    }
    let data = null;
    try { data = await res.json(); } catch (_) { /* ignore */ }
    if (!res.ok) {
      const detail = (data && (data.detail || data.message)) || `请求失败（${res.status}）`;
      throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    }
    return data;
  }

  function setBadge(on) {
    const b = $("#aiBadge");
    b.textContent = on ? "已接入" : "未接入";
    b.classList.toggle("on", on);
  }

  /* ---------------- 站点品牌：Logo / 图标 / 名称 ---------------- */
  const DEFAULT_LOGO_SVG = '<svg width="22" height="22" viewBox="0 0 32 32" fill="none"><path d="M5 11.5 16 6l11 5.5L16 17z" fill="#4ade80"/><path d="M5 11.5V21l11 5.5v-9.5z" fill="#22a35c"/><path d="M27 11.5V21L16 26.5v-9.5z" fill="#15803d"/></svg>';
  const brand = { logo: "", favicon: "" };

  function paintBrand() {
    const name = ($("#setSiteName").value || "").trim();
    const sub = ($("#setSiteSub").value || "").trim();
    $("#namePreview").textContent = name || "MC Copilot";
    $("#subPreview").textContent = sub;
    $("#subPreview").hidden = !sub;

    const metaBrand = $("#metaBrand");
    if (metaBrand) metaBrand.textContent = name || "未命名";

    const logo = $("#logoThumb");
    logo.innerHTML = brand.logo
      ? `<img src="${esc(brand.logo)}" alt="站点 Logo" />`
      : DEFAULT_LOGO_SVG;

    const mini = $("#logoMini");
    if (mini) {
      mini.innerHTML = brand.logo
        ? `<img src="${esc(brand.logo)}" alt="站点 Logo" />`
        : DEFAULT_LOGO_SVG;
    }

    const fav = $("#faviconThumb");
    fav.innerHTML = brand.favicon
      ? `<img src="${esc(brand.favicon)}" alt="浏览器图标" />`
      : "<span>默认</span>";
  }

  async function uploadAsset(kind, file) {
    if (!file) return;
    if (file.size > 1024 * 1024) { toast("图片不能超过 1MB", true); return; }
    const btn = kind === "logo" ? $("#btnPickLogo") : $("#btnPickFavicon");
    const label = btn.textContent;
    btn.disabled = true;
    btn.textContent = "上传中…";
    try {
      const fd = new FormData();
      fd.append("kind", kind);
      fd.append("file", file);
      const r = await api("/api/admin/site/asset", { method: "POST", body: fd });
      brand[kind] = r[kind] || r.url || "";
      paintBrand();
      toast(kind === "logo" ? "Logo 已更新，刷新前台可见" : "图标已更新，刷新前台可见");
    } catch (e) {
      toast(e.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = label;
    }
  }

  async function resetAsset(kind) {
    try {
      const r = await api("/api/admin/site", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ [kind]: "" }),
      });
      brand[kind] = r[kind] || "";
      paintBrand();
      toast(kind === "logo" ? "已恢复内置 Logo" : "已恢复默认图标");
    } catch (e) {
      toast(e.message, true);
    }
  }

  async function saveBrand() {
    const btn = $("#btnSaveBrand");
    const out = $("#brandResult");
    out.className = "test-result";
    out.textContent = "";
    btn.disabled = true;
    try {
      const r = await api("/api/admin/site", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          site_name: $("#setSiteName").value.trim(),
          site_sub: $("#setSiteSub").value.trim(),
          seo_title: $("#setSeoTitle").value.trim(),
        }),
      });
      $("#setSiteName").value = r.site_name || "";
      paintBrand();
      out.className = "test-result ok";
      out.textContent = "✓ 已保存，前台刷新可见";
      markClean("brand");
      toast("品牌设置已保存");
    } catch (e) {
      out.className = "test-result err";
      out.textContent = "✗ " + e.message;
    } finally {
      btn.disabled = false;
    }
  }

  /* ---------------- 页脚与备案 ---------------- */
  const SHIELD_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M12 3l7 3v6c0 4.2-2.9 7.6-7 9-4.1-1.4-7-4.8-7-9V6z"/><path d="M9.2 12.1l2 2 3.6-3.9"/></svg>';

  function policeHref(police) {
    const m = String(police || "").match(/(\d{8,20})/);
    return m
      ? `https://beian.mps.gov.cn/#/query/webSearch?code=${m[1]}`
      : "https://beian.mps.gov.cn/";
  }

  function renderFootPreview() {
    const copy = $("#setCopyright").value.trim();
    const icp = $("#setIcp").value.trim();
    const police = $("#setPolice").value.trim();
    $("#footPreviewCopy").textContent = copy || "（未填写版权信息，该行不显示）";
    const parts = [];
    if (icp) {
      parts.push(`<a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener noreferrer">${esc(icp)}</a>`);
    }
    if (police) {
      parts.push(`<a class="foot-police" href="${esc(policeHref(police))}" target="_blank" rel="noopener noreferrer">${SHIELD_SVG}<span>${esc(police)}</span></a>`);
    }
    $("#footPreviewLinks").innerHTML = parts.join("") || '<span class="foot-empty">未填写备案号，该区域不显示</span>';

    const metaFoot = $("#metaFooter");
    if (metaFoot) {
      const filled = !!(icp || police);
      metaFoot.textContent = filled ? "已填备案" : "未填备案";
      metaFoot.classList.toggle("on", filled);
    }
  }

  async function loadSite() {
    try {
      const s = await api("/api/site");
      $("#setSiteName").value = s.site_name || "";
      $("#setSiteSub").value = s.site_sub || "";
      $("#setSeoTitle").value = s.seo_title || "";
      brand.logo = s.logo || "";
      brand.favicon = s.favicon || "";
      paintBrand();
      $("#setCopyright").value = s.copyright || "";
      $("#setIcp").value = s.icp || "";
      $("#setPolice").value = s.police || "";
      renderFootPreview();
    } catch (e) {
      toast(e.message, true);
    }
  }

  async function saveSite() {
    const btn = $("#btnSaveSite");
    const out = $("#siteResult");
    out.className = "test-result";
    out.textContent = "";
    btn.disabled = true;
    try {
      await api("/api/admin/site", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          copyright: $("#setCopyright").value.trim(),
          icp: $("#setIcp").value.trim(),
          police: $("#setPolice").value.trim(),
        }),
      });
      out.className = "test-result ok";
      out.textContent = "✓ 已保存，前台刷新可见";
      markClean("site");
      toast("页脚已保存");
    } catch (e) {
      out.className = "test-result err";
      out.textContent = "✗ " + e.message;
    } finally {
      btn.disabled = false;
    }
  }

  /* ---------------- 意见反馈 ---------------- */
  const FB_LABEL = { bug: "问题反馈", idea: "功能建议", content: "内容纠错", other: "其他" };
  let fbFilter = "open";
  let fbLoading = false;

  function relTime(ts) {
    const sec = Number(ts || 0);
    if (!sec) return "—";
    const d = new Date(sec * 1000);
    const diff = (Date.now() - d.getTime()) / 1000;
    if (diff < 60) return "刚刚";
    if (diff < 3600) return `${Math.floor(diff / 60)} 分钟前`;
    if (diff < 86400) return `${Math.floor(diff / 3600)} 小时前`;
    if (diff < 86400 * 7) return `${Math.floor(diff / 86400)} 天前`;
    return `${d.getMonth() + 1}-${d.getDate()}`;
  }

  function absTime(ts) {
    const sec = Number(ts || 0);
    if (!sec) return "";
    const d = new Date(sec * 1000);
    const p = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  }

  async function loadFeedback() {
    if (fbLoading) return;
    fbLoading = true;
    const list = $("#fbList");
    try {
      const r = await api(`/api/admin/feedback?status=${encodeURIComponent(fbFilter)}&limit=200`);
      renderFeedback(r);
    } catch (e) {
      list.innerHTML = `<div class="fb-empty err">读取失败：${esc(e.message)}</div>`;
      toast(e.message, true);
    } finally {
      fbLoading = false;
    }
  }

  function renderFeedback(data) {
    const items = data.items || [];
    const st = data.stats || {};
    $("#fbTabOpen").textContent = st.open ?? 0;
    $("#fbTabDone").textContent = st.done ?? 0;
    $("#fbTabAll").textContent = st.total ?? 0;

    // 收起状态下也能看到待处理数量
    const meta = $("#metaFb");
    if (meta) {
      meta.textContent = st.open ? `${st.open} 条待处理` : "已处理完";
      meta.classList.toggle("hot", !!st.open);
      meta.classList.toggle("on", !st.open);
    }

    $("#fbRetention").textContent = `保留 ${data.retention_days || 90} 天，最多 500 条，到期自动清除`;

    const list = $("#fbList");
    if (!items.length) {
      list.innerHTML = `<div class="fb-empty">${
        fbFilter === "open" ? "还没有待处理的反馈" : fbFilter === "done" ? "还没有已处理的反馈" : "暂无反馈"
      }</div>`;
      $("#fbFoot").hidden = !(st.done > 0);
      return;
    }

    list.innerHTML = items.map((it) => {
      const type = FB_LABEL[it.type] ? it.type : "other";
      const done = it.status === "done";
      const contact = String(it.contact || "").trim();
      const meta = [];
      if (it.ip) meta.push(`<span class="fb-ip">${esc(it.ip)}</span>`);
      if (it.viewport) meta.push(`<span>${esc(it.viewport)}</span>`);
      if (it.page) meta.push(`<span class="fb-page">${esc(it.page)}</span>`);

      return `<article class="fb-item${done ? " is-done" : ""}" data-fid="${esc(it.id)}">
        <div class="fb-item-top">
          <span class="fb-tag k-${type}">${esc(FB_LABEL[type])}</span>
          ${done ? '<span class="fb-done-tag">已处理</span>' : ""}
          <time class="fb-when" title="${esc(absTime(it.created_at))}" datetime="${esc(new Date((it.created_at || 0) * 1000).toISOString())}">${esc(relTime(it.created_at))}</time>
        </div>
        <p class="fb-text">${esc(it.content)}</p>
        <div class="fb-meta">${meta.join("")}</div>
        ${contact ? `<button class="fb-contact" type="button" data-copy="${esc(contact)}" title="点击复制">联系：${esc(contact)}</button>` : ""}
        <div class="fb-item-acts">
          <button class="btn ghost sm" type="button" data-fb-act="toggle">${done ? "恢复待处理" : "标记已处理"}</button>
          <button class="btn ghost sm fb-del" type="button" data-fb-act="del">删除</button>
        </div>
      </article>`;
    }).join("");

    $("#fbFoot").hidden = !(st.done > 0);
  }

  async function feedbackAction(fid, act) {
    if (act === "del") {
      if (!window.confirm("确认删除这条反馈？删除后不可恢复。")) return;
      try {
        await api(`/api/admin/feedback/${encodeURIComponent(fid)}`, { method: "DELETE" });
        toast("已删除");
        loadFeedback();
      } catch (e) {
        toast(e.message, true);
      }
      return;
    }
    const item = $(`.fb-item[data-fid="${fid}"]`);
    const next = item && item.classList.contains("is-done") ? "open" : "done";
    try {
      await api(`/api/admin/feedback/${encodeURIComponent(fid)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: next }),
      });
      toast(next === "done" ? "已标记处理" : "已恢复待处理");
      loadFeedback();
    } catch (e) {
      toast(e.message, true);
    }
  }

  async function clearDoneFeedback() {
    if (!window.confirm("清空所有已处理的反馈？删除后不可恢复。")) return;
    try {
      const r = await api("/api/admin/feedback", { method: "DELETE" });
      toast(`已清空 ${r.removed || 0} 条`);
      loadFeedback();
    } catch (e) {
      toast(e.message, true);
    }
  }

  async function copyContact(text) {
    try {
      await navigator.clipboard.writeText(text);
      toast("联系方式已复制");
    } catch (_) {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand("copy"); toast("联系方式已复制"); }
      catch (__) { toast("复制失败，请手动选择", true); }
      ta.remove();
    }
  }

  function bindFeedback() {
    $("#fbRefresh").addEventListener("click", loadFeedback);
    $("#fbClearDone").addEventListener("click", clearDoneFeedback);
    $$(".fb-tab").forEach((b) => {
      b.addEventListener("click", () => {
        fbFilter = b.dataset.fbStatus || "open";
        $$(".fb-tab").forEach((x) => x.classList.toggle("active", x === b));
        loadFeedback();
      });
    });
    $("#fbList").addEventListener("click", (e) => {
      const copy = e.target.closest("[data-copy]");
      if (copy) { copyContact(copy.dataset.copy); return; }
      const btn = e.target.closest("[data-fb-act]");
      if (!btn) return;
      const item = btn.closest(".fb-item");
      if (!item) return;
      feedbackAction(item.dataset.fid, btn.dataset.fbAct);
    });
  }

  /* ---------------- 内容安全审计 ---------------- */
  const AU_KIND_LABEL = {
    danger: "危险内容", care: "自我伤害", inject: "提示注入",
    scope: "超出范围", flag: "可疑内容",
  };
  let auFilter = "all";
  let auLoading = false;

  async function loadAudit() {
    if (auLoading) return;
    auLoading = true;
    try {
      const r = await api(`/api/admin/audit?kind=${encodeURIComponent(auFilter)}&limit=100`);
      renderAudit(r);
    } catch (e) {
      $("#auList").innerHTML = `<div class="fb-empty err">读取失败：${esc(e.message)}</div>`;
    } finally {
      auLoading = false;
    }
  }

  function renderAudit(data) {
    const st = data.stats || {};
    const by = st.by_kind || {};
    $("#auTotal").textContent = st.total || 0;
    $("#auToday").textContent = st.today || 0;
    const elDanger = $("#auDanger");
    const elInject = $("#auInject");
    elDanger.textContent = by.danger || 0;
    elInject.textContent = by.inject || 0;
    elDanger.classList.toggle("hot", !!by.danger);
    elInject.classList.toggle("warn", !!by.inject);

    const meta = $("#metaAudit");
    if (meta) {
      meta.textContent = st.total ? `近 7 天 ${st.total} 次` : "暂无拦截";
      meta.classList.toggle("hot", !!by.danger);
      meta.classList.toggle("on", !st.total);
    }

    const rules = data.rules || {};
    $("#auRules").innerHTML =
      `规则集：<b>${rules.danger_rules || 0}</b> 组危险词 · ` +
      `<b>${rules.inject_rules || 0}</b> 组注入特征 · ` +
      `<b>${rules.offtopic_rules || 0}</b> 类越界意图 · ` +
      `<b>${rules.mc_terms || 0}</b> 个 Minecraft 领域词。` +
      `命中即拦截；TNT、红石、模组武器这类游戏内机制自动放行。`;
    $("#auRetention").textContent = `保留 ${data.retention_days || 30} 天，按天分文件，到期自动删除`;
    $("#auFoot").hidden = false;

    const items = data.items || [];
    if (!items.length) {
      $("#auList").innerHTML = `<div class="fb-empty">${
        auFilter === "all" ? "还没有被拦截的请求，一切正常" : "这个分类下暂无记录"
      }</div>`;
      return;
    }

    $("#auList").innerHTML = items.map((it) => {
      const kind = AU_KIND_LABEL[it.k] ? it.k : "flag";
      const meta = [];
      if (it.ip) meta.push(`<span class="au-ip">${esc(it.ip)}</span>`);
      if (it.ua) meta.push(`<span>${esc(it.ua)}</span>`);
      meta.push(`<span class="au-when" title="${esc(absTime(it.t))}">${esc(relTime(it.t))}</span>`);
      return `<article class="au-item">
        <div class="au-item-top">
          <span class="au-tag k-${kind}">${esc(AU_KIND_LABEL[kind])}</span>
          <span class="au-rule">${esc(it.r || it.c || "")}</span>
          ${it.n ? `<span class="au-rule">${it.n} 字</span>` : ""}
        </div>
        <p class="au-text">${esc(it.txt || "（无内容）")}</p>
        <div class="au-meta">${meta.join("")}</div>
      </article>`;
    }).join("");
  }

  async function clearAudit() {
    if (!window.confirm("清空全部安全审计日志？删除后不可恢复。")) return;
    try {
      const r = await api("/api/admin/audit", { method: "DELETE" });
      toast(`已清空 ${r.removed || 0} 条记录`);
      loadAudit();
    } catch (e) {
      toast(e.message, true);
    }
  }

  function bindAudit() {
    $("#auRefresh").addEventListener("click", loadAudit);
    $("#auClear").addEventListener("click", clearAudit);
    $$(".au-tab").forEach((b) => {
      b.addEventListener("click", () => {
        auFilter = b.dataset.auKind || "all";
        $$(".au-tab").forEach((x) => x.classList.toggle("active", x === b));
        loadAudit();
      });
    });
  }

  /* ---------------- 会话管理 / 封禁 IP ---------------- */
  const SESS_ACTION = {
    page: "访问首页", chat: "AI 对话", diag: "日志诊断", feedback: "提交反馈",
    ping: "服务器探测", cfg: "配置体检", spark: "Spark 分析", share: "生成分享",
    kb: "知识库查询", cap_issue: "获取验证码", cap_check: "验证码校验",
  };
  const SESS_GUARD = {
    danger: "危险内容", care: "自我伤害", inject: "提示注入",
    scope: "超出范围", flag: "可疑内容",
  };
  let sessLoading = false;
  let banTarget = "";
  let banBusy = false;

  function clockTime(ts) {
    const sec = Number(ts || 0);
    if (!sec) return "";
    const d = new Date(sec * 1000);
    const p = (n) => String(n).padStart(2, "0");
    return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
  }

  async function loadSessions() {
    if (sessLoading) return;
    sessLoading = true;
    try {
      const r = await api("/api/admin/sessions?limit=80");
      renderSessions(r);
    } catch (e) {
      $("#sessList").innerHTML = `<div class="fb-empty err">读取失败：${esc(e.message)}</div>`;
      const meta = $("#metaSess");
      if (meta) meta.textContent = "读取失败";
    } finally {
      sessLoading = false;
    }
  }

  function renderSessions(data) {
    const st = data.stats || {};
    const items = data.items || [];
    const bans = data.bans || [];
    $("#sessTotal").textContent = st.total || 0;
    $("#sessActive").textContent = st.active || 0;
    const elWatch = $("#sessWatch");
    elWatch.textContent = st.watch || 0;
    elWatch.classList.toggle("hot", (st.high || 0) > 0);
    const elBanned = $("#sessBanned");
    elBanned.textContent = bans.length;
    elBanned.classList.toggle("hot", bans.length > 0);

    const cap = data.captcha || {};
    const capEl = $("#sessCapStats");
    if (capEl) {
      capEl.innerHTML = `<span class="sess-cap-label">验证码（本次运行）</span>
        <span>发题 <b>${Number(cap.issued || 0)}</b></span>
        <span>通过 <b>${Number(cap.passed || 0)}</b></span>
        <span>失败 <b>${Number(cap.failed || 0)}</b></span>
        <span>限流 <b>${Number(cap.rate_limited || 0)}</b></span>
        <span>待答 <b>${Number(cap.active_challenges || 0)}</b></span>`;
    }

    const meta = $("#metaSess");
    if (meta) {
      meta.textContent = st.active ? `${st.active} 个活跃` : `${st.total || 0} 个会话`;
      meta.classList.toggle("hot", (st.high || 0) > 0);
      meta.classList.toggle("on", !st.watch);
    }

    const banBox = $("#sessBanBox");
    if (bans.length) {
      banBox.hidden = false;
      $("#sessBans").innerHTML = bans.map((b) => {
        const until = b.permanent ? "永久封禁" : `到 ${absTime(b.expires)}`;
        return `<div class="sess-ban-item" data-ip="${esc(b.ip)}">
          <div class="sess-ban-main">
            <b class="sess-ip">${esc(b.ip)}</b>
            <span class="sess-tag hot">${esc(until)}</span>
          </div>
          <p class="sess-ban-reason">理由：${esc(b.reason || "未填写")}</p>
          <div class="sess-ban-meta">封禁于 ${esc(absTime(b.created))}</div>
          <button class="btn ghost sm sess-unban" type="button" data-ip="${esc(b.ip)}">解封</button>
        </div>`;
      }).join("");
    } else {
      banBox.hidden = true;
      $("#sessBans").innerHTML = "";
    }

    if (!items.length) {
      $("#sessList").innerHTML = `<div class="fb-empty">近 24 小时还没有访客会话</div>`;
      return;
    }

    const now = Number(data.now || Date.now() / 1000);
    $("#sessList").innerHTML = items.map((s) => {
      const counts = s.counts || {};
      const guardTotal = Object.values(s.guards || {}).reduce((a, b) => a + (Number(b) || 0), 0);
      const tags = [];
      if (s.banned) tags.push('<span class="sess-tag hot">已封禁</span>');
      if (s.risk >= 2) tags.push('<span class="sess-tag hot">高风险</span>');
      else if (s.risk === 1) tags.push('<span class="sess-tag warn">需关注</span>');
      if (now - Number(s.last || 0) <= 600) tags.push('<span class="sess-tag ok">活跃</span>');

      const chips = Object.keys(SESS_ACTION)
        .filter((k) => Number(counts[k] || 0) > 0)
        .map((k) => `<span class="sess-chip">${esc(SESS_ACTION[k])}<b>${Number(counts[k])}</b></span>`)
        .join("");

      const metaParts = [
        `<span title="${esc(absTime(s.last))}">最近 ${esc(relTime(s.last))}</span>`,
        `<span>首次 ${esc(relTime(s.first))}</span>`,
        `<span>请求 ${Number(s.hits || 0)} 次</span>`,
        `<span>访客标识 ${s.cid ? "#" + esc(s.cid) : "未标识"}</span>`,
      ];
      if (s.denied) metaParts.push(`<span>被拒 ${Number(s.denied)} 次</span>`);
      if (guardTotal) metaParts.push(`<span>安全策略 ${guardTotal} 次</span>`);
      if (s.errors > s.denied) metaParts.push(`<span>其他错误 ${Number(s.errors - s.denied)} 次</span>`);

      const events = (s.events || []).slice().reverse().slice(0, 6).map((ev) => {
        const bad = Number(ev.s || 0) >= 400 || !!ev.f;
        const fallback = ev.f ? `命中安全策略：${SESS_GUARD[ev.f] || ev.f}` : "";
        const code = Number(ev.s || 0) >= 400 ? `<span class="sess-ev-code">${Number(ev.s)}</span>` : "";
        return `<div class="sess-ev${bad ? " bad" : ""}">
          <span class="sess-ev-time" title="${esc(absTime(ev.t))}">${esc(clockTime(ev.t))}</span>
          <span class="sess-ev-act">${esc(ev.a || "")}</span>
          <span class="sess-ev-detail">${esc(ev.d || fallback || "—")}</span>
          ${code}
        </div>`;
      }).join("");

      return `<article class="sess-item${s.banned ? " is-banned" : ""}" data-ip="${esc(s.ip)}" data-cid="${esc(s.cid || "")}">
        <div class="sess-item-top">
          <b class="sess-ip">${esc(s.ip)}</b>
          ${tags.join("")}
          <span class="sess-ua">${esc(s.ua || "未知终端")}</span>
          ${s.banned
            ? '<button class="btn ghost sm sess-ban-btn" type="button" disabled>已封禁</button>'
            : '<button class="btn ghost sm sess-ban-btn" type="button">封禁 IP</button>'}
        </div>
        <div class="sess-meta">${metaParts.join("")}</div>
        ${chips ? `<div class="sess-chips">${chips}</div>` : ""}
        ${events ? `<div class="sess-events">${events}</div>` : ""}
      </article>`;
    }).join("");
  }

  function findSessionIp(btn) {
    const item = btn.closest(".sess-item");
    return item ? item.dataset.ip || "" : "";
  }

  function openBan(ip) {
    banTarget = ip || "";
    if (!banTarget) return;
    $("#banIp").textContent = banTarget;
    $("#banReason").value = "";
    $("#banErr").textContent = "";
    $("#banSubmit").disabled = false;
    $("#banSubmit").textContent = "提交并验证";
    $("#banModal").classList.add("open");
    $("#banModal").setAttribute("aria-hidden", "false");
    document.body.classList.add("ban-open");
    setTimeout(() => {
      try { $("#banReason").focus(); } catch (_) { /* ignore */ }
    }, 30);
  }

  function closeBan(force) {
    if (banBusy && !force) return;
    $("#banModal").classList.remove("open");
    $("#banModal").setAttribute("aria-hidden", "true");
    document.body.classList.remove("ban-open");
    banTarget = "";
  }

  async function submitBan() {
    if (banBusy || !banTarget) return;
    const err = $("#banErr");
    const btn = $("#banSubmit");
    const reason = $("#banReason").value.trim();
    const days = parseInt($("#banDays").value, 10) || 0;
    err.textContent = "";

    if (reason.length < 2) {
      err.textContent = "请填写封禁理由（至少 2 个字）";
      $("#banReason").focus();
      return;
    }
    if (!window.SliderCaptcha || typeof SliderCaptcha.verify !== "function") {
      err.textContent = "验证组件加载失败，请刷新页面后重试";
      return;
    }

    banBusy = true;
    btn.disabled = true;
    btn.textContent = "等待验证…";
    let pass = null;
    try {
      pass = await SliderCaptcha.verify({
        title: "封禁 IP 前验证",
        subtitle: "拖动滑块完成拼图，验证通过后提交封禁",
        scope: "ban",
      });
    } finally {
      banBusy = false;
      btn.disabled = false;
      btn.textContent = "提交并验证";
    }
    if (!pass || !banTarget) return;

    const ip = banTarget;
    banBusy = true;
    btn.disabled = true;
    btn.textContent = "提交中…";
    try {
      const r = await api("/api/admin/bans", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ip,
          reason,
          days,
          ticket: pass.ticket,
          randstr: pass.randstr,
          check: pass.check,
        }),
      });
      toast(`已封禁 ${ip}`);
      closeBan(true);
      loadSessions();
    } catch (e) {
      err.textContent = e.message || "封禁失败，请稍后重试";
      btn.disabled = false;
      btn.textContent = "提交并验证";
    } finally {
      banBusy = false;
      if (!btn.disabled) btn.textContent = "提交并验证";
    }
  }

  async function unbanIp(ip) {
    if (!ip) return;
    if (!window.confirm(`解封 IP ${ip}？解封后该地址可立即恢复访问。`)) return;
    try {
      await api(`/api/admin/bans?ip=${encodeURIComponent(ip)}`, { method: "DELETE" });
      toast(`已解封 ${ip}`);
      loadSessions();
    } catch (e) {
      toast(e.message, true);
    }
  }

  function bindSessions() {
    $("#sessRefresh").addEventListener("click", loadSessions);
    $("#sessList").addEventListener("click", (e) => {
      const btn = e.target.closest(".sess-ban-btn");
      if (btn && !btn.disabled) openBan(findSessionIp(btn));
    });
    $("#sessBans").addEventListener("click", (e) => {
      const btn = e.target.closest(".sess-unban");
      if (btn) unbanIp(btn.dataset.ip || "");
    });

    const modal = $("#banModal");
    $("#banClose").addEventListener("click", () => closeBan());
    $("#banCancel").addEventListener("click", () => closeBan());
    $("#banSubmit").addEventListener("click", submitBan);
    modal.addEventListener("click", (e) => {
      if (e.target === modal) closeBan();
    });
    modal.addEventListener("keydown", (e) => {
      if (e.key !== "Escape" || !modal.classList.contains("open")) return;
      e.preventDefault();
      e.stopPropagation();
      closeBan();
    }, true);
    $("#banReason").addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter") submitBan();
    });
  }

  /* ---------------- 数据统计 ---------------- */
  const ST_FEATURE = [
    ["chat", "AI 对话"], ["diag", "日志诊断"], ["spark", "Spark"],
    ["ping", "Ping 检测"], ["cfg", "配置体检"], ["kb", "知识库"], ["fb", "意见反馈"],
    ["share", "报告分享"],
  ];
  const ST_GUARD = [
    ["scope", "超出范围"], ["danger", "危险内容"], ["inject", "提示注入"],
    ["care", "自我伤害"], ["flag", "可疑内容"],
  ];
  const ST_DEVICE = [["mobile", "手机"], ["desktop", "桌面"], ["tablet", "平板"]];
  const ST_DIAG = [["ok", "正常"], ["warn", "需处理"], ["critical", "严重"]];

  let stDays = 14;
  let stLoading = false;

  const fmt = (n) => (Number(n) || 0).toLocaleString("zh-CN");

  function delta(cur, prev) {
    const a = Number(cur) || 0;
    const b = Number(prev) || 0;
    if (!b) return a ? '<i class="up">新增</i>' : "较昨日 —";
    const p = Math.round(((a - b) / b) * 100);
    if (!p) return "较昨日 持平";
    return `较昨日 <i class="${p > 0 ? "up" : "down"}">${p > 0 ? "+" : ""}${p}%</i>`;
  }

  function barRows(items, max, cls) {
    return items.map(([key, label, val]) => `
      <div class="st-bar">
        <span>${esc(label)}</span>
        <div class="track"><i class="${cls ? cls + "-" + key : ""}" style="width:${((val / max) * 100).toFixed(1)}%"></i></div>
        <b>${fmt(val)}</b>
      </div>`).join("");
  }

  function splitBar(items, total) {
    if (!total) return '<div class="st-empty">还没有数据</div>';
    const seg = items.map(([k, , v]) => (v ? `<i class="${k}" style="width:${((v / total) * 100).toFixed(2)}%"></i>` : "")).join("");
    const legend = items.map(([k, label, v]) => `<span><i class="st-dot-s ${k}"></i>${esc(label)} <b>${fmt(v)}</b> · ${Math.round((v / total) * 100)}%</span>`).join("");
    return `<div class="st-split">${seg}</div><div class="st-note-row">${legend}</div>`;
  }

  // 柱子用 HTML，两条折线用 viewBox 0 0 100 100 + preserveAspectRatio=none 的 SVG，
  // 这样任意宽度都不会把线拉粗、也不会让轴文字变小
  function renderTrend(rows) {
    const n = rows.length || 1;
    const maxPv = Math.max(1, ...rows.map((r) => r.pv));
    const maxSide = Math.max(1, ...rows.map((r) => Math.max(r.chat, r.diag)));
    const step = n > 20 ? 5 : (n > 10 ? 3 : 1);
    // 末尾日期单独处理：离上一个刻度太近时替换它，避免两个标签叠在一起
    const shown = new Set();
    for (let i = 0; i < n; i += step) shown.add(i);
    const last = n - 1;
    if (!shown.has(last)) {
      const prev = Math.max.apply(null, Array.from(shown));
      if (last - prev < 2) shown.delete(prev);
      shown.add(last);
    }
    const x = (i) => ((i + 0.5) / n) * 100;
    const y = (v, max) => 100 - (v / max) * 100;

    const lines = [["diag", "diag"], ["chat", "chat"]].map(([key, cls]) => {
      const pts = rows.map((r, i) => `${x(i).toFixed(2)},${y(r[key], maxSide).toFixed(2)}`).join(" ");
      return `<polyline class="${cls}" points="${pts}" />`;
    }).join("");

    const dots = n <= 14
      ? rows.map((r, i) => (r.chat
        ? `<span class="st-dot chat" style="left:${x(i).toFixed(2)}%;top:${y(r.chat, maxSide).toFixed(2)}%" title="${esc(r.d)} 提问 ${r.chat}"></span>`
        : "")).join("")
      : "";

    return `
      <div class="st-plot">
        <span class="st-ax left">${fmt(maxPv)}</span>
        <span class="st-ax right">${fmt(maxSide)}</span>
        <div class="st-area">
          <i class="st-gl" style="top:0"></i>
          <i class="st-gl" style="top:50%"></i>
          <i class="st-gl" style="bottom:0"></i>
          <div class="st-tbars">${rows.map((r) => (
            `<i style="height:${((r.pv / maxPv) * 100).toFixed(1)}%" title="${esc(r.d)} 访问 ${r.pv} · 独立访客 ${r.uv}"></i>`
          )).join("")}</div>
          <svg class="st-line" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">${lines}</svg>
          ${dots}
        </div>
      </div>
      <div class="st-x">${rows.map((r, i) => (
        `<span class="${shown.has(i) ? "" : "hide"}">${esc(r.d)}</span>`
      )).join("")}</div>`;
  }

  function renderStats(d) {
    const k = d.kpi || {};

    $("#stPv").textContent = fmt(k.pv);
    $("#stPvSub").innerHTML = `UV ${fmt(k.uv)} · ${delta(k.pv, k.pv_prev)}`;
    $("#stChat").textContent = fmt(k.chat);
    $("#stChatSub").innerHTML = delta(k.chat, k.chat_prev);
    $("#stDiag").textContent = fmt(k.diag);
    $("#stDiagSub").innerHTML = delta(k.diag, k.diag_prev);
    $("#stBlock").textContent = fmt(k.blocked);
    $("#stBlock").classList.toggle("warn", !!k.blocked);
    $("#stBlockSub").textContent = `拦截率 ${Math.round(((d.guard || {}).rate || 0) * 100)}%`;

    const meta = $("#metaStats");
    if (meta) {
      meta.textContent = k.pv ? `今日 ${fmt(k.pv)} 次` : "今日暂无";
      meta.classList.toggle("on", !!k.pv);
    }

    const rows = d.trend || [];
    const sumPv = rows.reduce((s, r) => s + r.pv, 0);
    const sumChat = rows.reduce((s, r) => s + r.chat, 0);
    $("#stTrendNote").textContent = `近 ${d.days} 天 ${fmt(sumPv)} 访问 · ${fmt(sumChat)} 提问`;
    $("#stTrend").innerHTML = renderTrend(rows);

    const f = d.features || {};
    const fItems = ST_FEATURE.map(([key, label]) => [key, label, f[key] || 0]);
    const fMax = Math.max(1, ...fItems.map((i) => i[2]));
    $("#stFeatures").innerHTML = fItems.some((i) => i[2])
      ? barRows(fItems, fMax, "")
      : '<div class="st-empty">这段时间还没有功能调用记录</div>';

    const g = (d.guard || {}).by_kind || {};
    const gItems = ST_GUARD.map(([key, label]) => [key, label, g[key] || 0]);
    const gMax = Math.max(1, ...gItems.map((i) => i[2]));
    $("#stGuard").innerHTML = gItems.some((i) => i[2])
      ? barRows(gItems, gMax, "k")
      : '<div class="st-empty">这段时间没有拦截记录</div>';
    $("#stGuardNote").textContent = `共 ${fmt((d.guard || {}).total || 0)} 次`;

    const hours = d.hours || new Array(24).fill(0);
    const hMax = Math.max(1, ...hours);
    const peak = hours.indexOf(hMax);
    $("#stHourNote").textContent = hMax > 1 || hours.some(Boolean)
      ? `高峰 ${peak}:00–${(peak + 1) % 24}:00`
      : "";
    $("#stHours").innerHTML = hours.map((v, i) => `
      <div class="st-h${v && v === hMax ? " peak" : ""}" title="${i}:00 · ${v} 次">
        <i style="height:${v ? Math.max(2, Math.round((v / hMax) * 44)) : 2}px"></i>
        <span>${i % 6 === 0 || i === 23 ? i : ""}</span>
      </div>`).join("");

    const dev = d.devices || {};
    const devTotal = (dev.mobile || 0) + (dev.desktop || 0) + (dev.tablet || 0);
    $("#stDevices").innerHTML = splitBar(ST_DEVICE.map(([key, label]) => [key, label, dev[key] || 0]), devTotal);
    const vis = d.visitors || {};
    const visTotal = (vis.one_off || 0) + (vis.returning || 0);
    const backRate = visTotal ? Math.round(((vis.returning || 0) / visTotal) * 100) : 0;
    $("#stDevNote").textContent = devTotal
      ? `共 ${fmt(devTotal)} 次访问 · 回访 ${backRate}%`
      : "";

    const br = d.browsers || {};
    const brTop = Object.keys(br)
      .filter((name) => devTotal && Math.round((br[name] / devTotal) * 100) >= 1)
      .sort((a, b) => br[b] - br[a])
      .slice(0, 3);
    if (brTop.length) {
      $("#stDevices").insertAdjacentHTML("beforeend",
        `<div class="st-note-row" style="margin-top:7px">浏览器：${brTop.map((name) => (
          `${esc(name)} <b>${Math.round((br[name] / devTotal) * 100)}%</b>`
        )).join(" · ")}</div>`);
    }

    const dg = d.diagnosis || {};
    const dgTotal = (dg.ok || 0) + (dg.warn || 0) + (dg.critical || 0);
    $("#stDiagSplit").innerHTML = splitBar(ST_DIAG.map(([key, label]) => [key, label, dg[key] || 0]), dgTotal);
    $("#stDiagNote").textContent = dgTotal ? `共 ${fmt(dgTotal)} 次诊断` : "";

    const qs = d.questions || [];
    $("#stQuestions").innerHTML = qs.length
      ? qs.map((q) => `<div class="st-q"><span>${esc(q.t)}</span><b>${q.n} 次</b></div>`).join("")
      : '<div class="st-empty">还没有提问记录。访客开始使用后，这里会列出问得最多的问题，方便补知识库。</div>';

    const m = d.meta || {};
    $("#stRetention").textContent =
      `保留 ${m.retention_days || 180} 天 · 本次统计窗口内 ${fmt(m.records || 0)} 条事件`;
  }

  async function loadStats() {
    if (stLoading) return;
    stLoading = true;
    try {
      const r = await api(`/api/admin/stats?days=${stDays}`);
      renderStats(r);
    } catch (e) {
      $("#stFeatures").innerHTML = `<div class="st-empty err">读取失败：${esc(e.message)}</div>`;
      const meta = $("#metaStats");
      if (meta) meta.textContent = "读取失败";
    } finally {
      stLoading = false;
    }
  }

  async function clearStats() {
    if (!window.confirm("清空全部统计数据？只删统计文件，不影响对话、诊断与反馈。")) return;
    try {
      const r = await api("/api/admin/stats", { method: "DELETE" });
      toast(`已清空 ${r.removed || 0} 条统计事件`);
      loadStats();
    } catch (e) {
      toast(e.message, true);
    }
  }

  function bindStats() {
    $("#stRefresh").addEventListener("click", loadStats);
    $("#stClear").addEventListener("click", clearStats);
    $$(".st-tab").forEach((b) => {
      b.addEventListener("click", () => {
        stDays = parseInt(b.dataset.stDays, 10) || 14;
        $$(".st-tab").forEach((x) => x.classList.toggle("active", x === b));
        loadStats();
      });
    });
  }

  async function loadAll() {
    try {
      const [status, settings] = await Promise.all([api("/api/status"), api("/api/settings")]);
      const verEl = $("#stVersion");
      const modEl = $("#stModel");
      verEl.textContent = status.version || "—";
      modEl.textContent = status.ai_configured ? (status.model || "已接入") : "本地知识库";
      modEl.classList.toggle("ok", !!status.ai_configured);
      verEl.title = verEl.textContent;
      modEl.title = modEl.textContent;
      setBadge(!!settings.configured);

      $("#setBaseUrl").value = settings.base_url || "";
      $("#setModel").value = settings.model || "";
      $("#setApiKey").value = "";
      $("#keyHint").textContent = settings.configured
        ? `已保存（${settings.api_key_masked}），留空则不修改`
        : "尚未配置，留空则使用本地知识库";
    } catch (e) {
      toast(e.message, true);
    }
    await loadSite();
    loadStats();
    loadSessions();
    loadFeedback();
    loadAudit();
    markAllClean();
  }

  async function save() {
    const btn = $("#btnSave");
    const payload = {
      base_url: $("#setBaseUrl").value.trim(),
      model: $("#setModel").value.trim(),
    };
    const key = $("#setApiKey").value.trim();
    if (key) payload.api_key = key;
    if (payload.base_url && !/^https?:\/\//.test(payload.base_url)) {
      toast("Base URL 需以 http:// 或 https:// 开头", true);
      return;
    }
    btn.disabled = true;
    try {
      const r = await api("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      setBadge(!!r.configured);
      $("#setApiKey").value = "";
      $("#keyHint").textContent = r.configured
        ? `已保存（${r.api_key_masked}），留空则不修改`
        : "尚未配置，留空则使用本地知识库";
      const m2 = $("#stModel");
      m2.textContent = r.configured ? (r.model || "已接入") : "本地知识库";
      m2.classList.toggle("ok", !!r.configured);
      m2.title = m2.textContent;
      markClean("ai");
      toast("配置已保存");
    } catch (e) {
      toast(e.message, true);
    } finally {
      btn.disabled = false;
    }
  }

  async function test() {
    const out = $("#testResult");
    out.className = "test-result";
    out.textContent = "正在连接…";
    try {
      const r = await api("/api/settings/test", { method: "POST" });
      out.className = "test-result " + (r.ok ? "ok" : "err");
      out.textContent = (r.ok ? "✓ " : "✗ ") + r.message;
    } catch (e) {
      out.className = "test-result err";
      out.textContent = "✗ " + e.message;
    }
  }

  async function changePassword() {
    const out = $("#pwResult");
    const oldPw = $("#pwOld").value;
    const newPw = $("#pwNew").value;
    const again = $("#pwNew2").value;
    out.className = "test-result";

    if (!oldPw) { out.className = "test-result err"; out.textContent = "请输入当前密码"; return; }
    if (newPw.length < 8) { out.className = "test-result err"; out.textContent = "新密码至少 8 位"; return; }
    if (newPw !== again) { out.className = "test-result err"; out.textContent = "两次输入的新密码不一致"; return; }

    const btn = $("#btnPw");
    btn.disabled = true;
    try {
      const r = await api("/api/admin/password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ old: oldPw, new: newPw }),
      });
      out.className = "test-result ok";
      out.textContent = "✓ " + (r.message || "已更新");
      $("#pwOld").value = $("#pwNew").value = $("#pwNew2").value = "";
      toast("密码已更新");
    } catch (e) {
      out.className = "test-result err";
      out.textContent = "✗ " + e.message;
    } finally {
      btn.disabled = false;
    }
  }

  async function logout() {
    try { await fetch("/api/logout", { method: "POST", credentials: "same-origin" }); } catch (_) { /* ignore */ }
    location.replace("/");
  }

  /* ---------------- 未保存提示 ---------------- */
  const dirty = {};

  function makeDirty(key, btnSel, ids) {
    const btn = $(btnSel);
    const item = btn && btn.closest(".acc-item");
    if (!item) return;
    const tip = item.querySelector(".dirty-tip");
    const snap = () => ids.map((id) => ($("#" + id) ? $("#" + id).value : "")).join("\u0001");
    let base = null;

    const sync = () => {
      if (base === null) return;
      const changed = snap() !== base;
      if (tip) tip.hidden = !changed;
      item.classList.toggle("is-dirty", changed);
    };

    dirty[key] = { reset: () => { base = snap(); sync(); } };
    ids.forEach((id) => {
      const el = $("#" + id);
      if (el) el.addEventListener("input", sync);
    });
  }

  function markClean(key) { if (dirty[key]) dirty[key].reset(); }
  function markAllClean() { Object.keys(dirty).forEach(markClean); }

  /* ---------------- 折叠菜单 ---------------- */
  const ACC_KEYS = ["stats", "sessions", "ai", "audit", "brand", "footer", "feedback", "account"];

  // 同一时间只展开一项；key 传空字符串表示全部收起
  function accOpen(key, opts) {
    const o = opts || {};
    let target = null;

    $$(".acc-item").forEach((it) => {
      const on = !!key && it.dataset.key === key;
      if (on) target = it;
      it.classList.toggle("open", on);

      const head = it.querySelector(".acc-head");
      const body = it.querySelector(".acc-body");
      if (head) head.setAttribute("aria-expanded", on ? "true" : "false");
      if (body) {
        // 收起时用 inert 把内部控件移出 Tab 顺序，不然键盘会跳进看不见的输入框
        if (on) {
          body.removeAttribute("inert");
          body.setAttribute("aria-hidden", "false");
        } else {
          body.setAttribute("inert", "");
          body.setAttribute("aria-hidden", "true");
        }
      }
    });

    try {
      history.replaceState(null, "", key ? "#" + key : location.pathname + location.search);
    } catch (_) { /* 某些嵌入环境不支持，忽略 */ }

    if (target && o.scroll !== false) {
      const align = () => {
        const head = target.querySelector(".acc-head");
        if (!head || !target.classList.contains("open")) return;
        const r = head.getBoundingClientRect();
        // 上面那一项收起后页面会变短，标题可能被顶出视口；标题偏下时也拉上来，
        // 保证展开的内容从标题下方开始，而不是被挤到屏幕外
        // 顶栏是固定定位的，滚动定位要扣掉它的高度，否则展开的标题会被顶栏盖住
        const bar = document.querySelector(".adm-bar");
        const barH = bar ? bar.getBoundingClientRect().height : 0;
        if (r.top < barH + 4 || r.top > window.innerHeight * 0.45) {
          window.scrollTo({ top: Math.max(window.scrollY + r.top - barH - 12, 0), behavior: "smooth" });
        }
      };
      // 折叠动画约 280ms，等它结束再量一次，否则量到的是动画中途的位置
      requestAnimationFrame(align);
      setTimeout(align, 320);
    }

    if (key === "stats") loadStats();
    if (key === "audit") loadAudit();
    if (key === "feedback") loadFeedback();
    if (key === "sessions") loadSessions();
  }

  function initAcc() {
    $$(".acc-item").forEach((it) => {
      const head = it.querySelector(".acc-head");
      if (!head) return;
      head.addEventListener("click", () => {
        accOpen(it.classList.contains("open") ? "" : it.dataset.key);
      });
    });

    const hash = (location.hash || "").replace(/^#/, "");
    accOpen(ACC_KEYS.includes(hash) ? hash : "stats", { scroll: false });

    // 站内其他位置跳到 #audit 这类锚点时（同文档切换），也能直接展开对应项
    window.addEventListener("hashchange", () => {
      const h = (location.hash || "").replace(/^#/, "");
      if (ACC_KEYS.includes(h)) accOpen(h);
    });

    document.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      // 正在输入时按 Esc 不收起面板，避免误把表单关掉
      const tag = (e.target && e.target.tagName) || "";
      if (/^(INPUT|TEXTAREA|SELECT)$/.test(tag)) return;
      if ($(".acc-item.open")) accOpen("");
    });
  }

  function bind() {
    bindFeedback();
    bindAudit();
    bindStats();
    bindSessions();
    makeDirty("ai", "#btnSave", ["setBaseUrl", "setApiKey", "setModel"]);
    makeDirty("brand", "#btnSaveBrand", ["setSiteName", "setSiteSub", "setSeoTitle"]);
    makeDirty("site", "#btnSaveSite", ["setCopyright", "setIcp", "setPolice"]);
    $("#btnSave").addEventListener("click", save);
    $("#btnTest").addEventListener("click", test);
    $("#btnPw").addEventListener("click", changePassword);
    $("#btnLogout").addEventListener("click", logout);
    $("#btnSaveSite").addEventListener("click", saveSite);

    $("#btnSaveBrand").addEventListener("click", saveBrand);
    ["setSiteName", "setSiteSub", "setSeoTitle"].forEach((id) => {
      $("#" + id).addEventListener("input", paintBrand);
      $("#" + id).addEventListener("keydown", (e) => { if (e.key === "Enter") saveBrand(); });
    });
    $("#btnPickLogo").addEventListener("click", () => $("#fileLogo").click());
    $("#btnPickFavicon").addEventListener("click", () => $("#fileFavicon").click());
    $("#btnResetLogo").addEventListener("click", () => resetAsset("logo"));
    $("#btnResetFavicon").addEventListener("click", () => resetAsset("favicon"));
    [["fileLogo", "logo"], ["fileFavicon", "favicon"]].forEach(([id, kind]) => {
      $("#" + id).addEventListener("change", (e) => {
        const file = e.target.files && e.target.files[0];
        uploadAsset(kind, file);
        e.target.value = "";
      });
    });

    ["setCopyright", "setIcp", "setPolice"].forEach((id) => {
      $("#" + id).addEventListener("input", renderFootPreview);
      $("#" + id).addEventListener("keydown", (e) => { if (e.key === "Enter") saveSite(); });
    });
    ["setApiKey", "setModel", "setBaseUrl"].forEach((id) => {
      $("#" + id).addEventListener("keydown", (e) => { if (e.key === "Enter") save(); });
    });
    $("#pwNew2").addEventListener("keydown", (e) => { if (e.key === "Enter") changePassword(); });
  }

  /* 顶栏：滚动后才出现底线，未滚动时与内容融为一体 */
  function initBar() {
    const bar = $(".adm-bar");
    if (!bar) return;
    const sync = () => bar.classList.toggle("is-scrolled", window.scrollY > 4);
    sync();
    window.addEventListener("scroll", sync, { passive: true });
  }

  document.addEventListener("DOMContentLoaded", () => { bind(); initAcc(); initBar(); loadAll(); });
})();
