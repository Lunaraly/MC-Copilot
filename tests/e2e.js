#!/usr/bin/env node
/**
 * MC-Copilot 端到端回归（发版前跑一遍）
 *
 * 用法：
 *   npm --prefix tests install          # 只装 puppeteer-core，不下载 Chromium
 *   BASE_URL=http://127.0.0.1:8010 APP_PASSWORD=测试密码 node tests/e2e.js
 *
 * 常用参数：
 *   --base=http://127.0.0.1:8010   被测实例（默认本机 8010）
 *   --only=desktop,mobile          只跑指定套件，逗号分隔
 *   --shots=/tmp/mc-e2e            把每个视图截图存下来（失败时也有）
 *   --offline                      跳过需要出网的探测用例
 *   --timeout=120000               单个套件超时，毫秒
 *
 * 环境变量：
 *   CHROME_PATH                    指定浏览器可执行文件（默认自动查找 chromium/chrome）
 *   APP_PASSWORD                   后台密码；不提供则跳过后台套件
 *
 * 退出码：0 全部通过 / 1 有失败 / 2 环境不完整（找不到浏览器或实例连不上）
 *
 * 设计约定：
 *   - 只依赖 puppeteer-core + Node 内置能力，不引入测试框架
 *   - 只读为主：诊断会写一条本机记忆、分享会生成一个快照（1 天后清理）；
 *     验证码用例会写一条反馈，提供 APP_PASSWORD 时自动删除
 *   - 后台套件做登录、展开面板、会话巡查与封禁/解封验证；封禁测试只针对本地
 *     模拟 IP，结束时无论成败都会清理封禁记录，不做改密码、删数据等破坏性操作
 */
"use strict";

const fs = require("fs");
const path = require("path");
const zlib = require("zlib");
const crypto = require("crypto");
const { execFileSync } = require("child_process");

/* ------------------------------------------------------------------ 配置 */

const argv = process.argv.slice(2);
const arg = (name, fallback) => {
  const hit = argv.find((a) => a.startsWith(`--${name}=`));
  return hit ? hit.slice(name.length + 3) : fallback;
};
const flag = (name) => argv.includes(`--${name}`);

const BASE = arg("base", process.env.BASE_URL || "http://127.0.0.1:8010").replace(/\/+$/, "");
const PASSWORD = process.env.APP_PASSWORD || "";
const SHOT_DIR = arg("shots", "");
const OFFLINE = flag("offline");
const SUITE_TIMEOUT = Number(arg("timeout", process.env.E2E_TIMEOUT || 120000));
const ONLY = arg("only", "")
  .split(",")
  .map((s) => s.trim())
  .filter(Boolean);

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function findChrome() {
  const env = process.env.CHROME_PATH || process.env.PUPPETEER_EXECUTABLE_PATH;
  if (env) return env;
  const candidates = [
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/snap/bin/chromium",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
  ];
  for (const p of candidates) if (fs.existsSync(p)) return p;
  for (const bin of ["chromium", "chromium-browser", "google-chrome", "chrome"]) {
    try {
      const p = execFileSync("which", [bin], { encoding: "utf8" }).trim();
      if (p) return p;
    } catch (_) {
      /* 没装就继续找下一个 */
    }
  }
  return "";
}

/* ------------------------------------------------------------------ 断言 */

function assert(cond, msg) {
  if (!cond) throw new Error(msg);
}

function assertEqual(actual, expected, label) {
  if (actual !== expected) throw new Error(`${label}：期望 ${JSON.stringify(expected)}，实际 ${JSON.stringify(actual)}`);
}

class Skip extends Error {}
const skip = (reason) => {
  throw new Skip(reason);
};

async function withTimeout(promise, ms, label) {
  let timer;
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error(`${label} 超时（${ms}ms）`)), ms);
  });
  try {
    return await Promise.race([promise, timeout]);
  } finally {
    clearTimeout(timer);
  }
}

/* ------------------------------------------------------------------ 报告 */

const report = { pass: 0, fail: 0, skip: 0, failures: [] };
const COLOR = process.stdout.isTTY
  ? { green: "\x1b[32m", red: "\x1b[31m", yellow: "\x1b[33m", dim: "\x1b[2m", reset: "\x1b[0m" }
  : { green: "", red: "", yellow: "", dim: "", reset: "" };

async function test(name, fn) {
  const t0 = Date.now();
  process.stdout.write(`  ${name} … `);
  try {
    await withTimeout(Promise.resolve().then(fn), SUITE_TIMEOUT, name);
    report.pass += 1;
    console.log(`${COLOR.green}PASS${COLOR.reset} ${COLOR.dim}${((Date.now() - t0) / 1000).toFixed(1)}s${COLOR.reset}`);
  } catch (err) {
    if (err instanceof Skip) {
      report.skip += 1;
      console.log(`${COLOR.yellow}SKIP${COLOR.reset} ${err.message}`);
      return;
    }
    report.fail += 1;
    report.failures.push({ name, message: err.message });
    console.log(`${COLOR.red}FAIL${COLOR.reset}`);
    console.log(`    ${COLOR.red}${err.message}${COLOR.reset}`);
  }
}

/* ------------------------------------------------------------------ 页面 */

async function newPage(browser, opts = {}) {
  const page = await browser.newPage();
  const { width = 1440, height = 900, mobile = false } = opts;
  await page.setViewport({ width, height, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: mobile ? 2 : 1 });
  const errors = [];
  const serverErrors = [];
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
  page.on("console", (m) => {
    if (m.type() !== "error") return;
    const text = m.text();
    // 业务接口返回 4xx 时，浏览器也会打一条「Failed to load resource」，不是前端缺陷
    if (/Failed to load resource/i.test(text)) return;
    errors.push(`console: ${text.slice(0, 160)}`);
  });
  page.on("response", (r) => {
    if (r.status() >= 500) serverErrors.push(`${r.status()} ${r.url()}`);
  });
  return {
    page,
    errors,
    serverErrors,
    reset() {
      errors.length = 0;
      serverErrors.length = 0;
    },
    assertClean(label) {
      if (errors.length) throw new Error(`${label} 出现 JS 错误：${[...new Set(errors)].join(" | ")}`);
      if (serverErrors.length) throw new Error(`${label} 出现 5xx：${[...new Set(serverErrors)].join(" | ")}`);
    },
  };
}

async function shot(page, name) {
  if (!SHOT_DIR) return;
  fs.mkdirSync(SHOT_DIR, { recursive: true });
  await page.screenshot({ path: path.join(SHOT_DIR, `${name}.png`) });
}

/* ------------------------------------------------------------------ HTTP */

/** 首页引用的静态资源版本号，取它才能拿到用户实际加载的那份 JS */
let cachedToken = "";
async function assetToken() {
  if (cachedToken) return cachedToken;
  const index = await http("/");
  const tokens = [...index.text.matchAll(/\?v=([A-Za-z0-9_.-]+)/g)].map((m) => m[1]);
  cachedToken = tokens[0] || "";
  return cachedToken;
}

async function http(pathname, opts = {}) {
  const res = await fetch(BASE + pathname, { redirect: "manual", ...opts });
  const text = await res.text();
  let json = null;
  try {
    json = JSON.parse(text);
  } catch (_) {
    /* 非 JSON 响应保持 null */
  }
  return { res, status: res.status, text, json, headers: res.headers };
}

async function postJson(pathname, body, headers = {}) {
  return http(pathname, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...headers },
    body: JSON.stringify(body),
  });
}

/* ------------------------------------------------------------------ 套件 */

/* ------------------------------------------------------------------ 验证码 */

/** 注入页面内的求解器：用画布像素对比找缺口（只用于自动化回归） */
async function installSolver(page) {
  await page.evaluate(() => {
    window.__e2eSolve = async (issue) => {
      const load = (src) =>
        new Promise((res, rej) => {
          const img = new Image();
          img.onload = () => res(img);
          img.onerror = () => rej(new Error("image load failed"));
          img.src = src;
        });
      const [bgi, pi] = await Promise.all([load(issue.bg), load(issue.piece)]);
      const c1 = document.createElement("canvas");
      c1.width = bgi.width;
      c1.height = bgi.height;
      const g1 = c1.getContext("2d");
      g1.drawImage(bgi, 0, 0);
      const bgd = g1.getImageData(0, 0, c1.width, c1.height).data;
      const c2 = document.createElement("canvas");
      c2.width = pi.width;
      c2.height = pi.height;
      const g2 = c2.getContext("2d");
      g2.drawImage(pi, 0, 0);
      const bd = g2.getImageData(0, 0, c2.width, c2.height).data;
      const pts = [];
      for (let y = 0; y < c2.height; y++) {
        for (let x = 0; x < c2.width; x++) {
          const i = (y * c2.width + x) * 4;
          if (bd[i + 3] > 240) pts.push([x, y, bd[i], bd[i + 1], bd[i + 2]]);
        }
      }
      if (!pts.length) return -1;
      let best = -1;
      let bestScore = Infinity;
      for (let ox = 40; ox <= Math.min(210, c1.width - c2.width); ox++) {
        let score = 0;
        for (let k = 0; k < pts.length; k += 3) {
          const p = pts[k];
          const j = (p[1] * c1.width + ox + p[0]) * 4;
          const pr = Math.min(255, Math.round(p[2] * 0.3 + 70));
          const pg = Math.min(255, Math.round(p[3] * 0.3 + 70));
          const pb = Math.min(255, Math.round(p[4] * 0.3 + 70));
          const d = Math.abs(bgd[j] - pr) + Math.abs(bgd[j + 1] - pg) + Math.abs(bgd[j + 2] - pb);
          score += Math.min(d, 120);
        }
        if (score < bestScore) {
          bestScore = score;
          best = ox;
        }
      }
      return best;
    };
    window.__e2ePass = async () => {
      const issue = await (await fetch("/api/captcha/issue", { cache: "no-store" })).json();
      // 服务端有最短答题耗时 0.4s，脚本答题同样要等过这段时间
      await new Promise((r) => setTimeout(r, 550));
      const x = await window.__e2eSolve(issue);
      const trailX = [0, Math.round(x * 0.3), Math.round(x * 0.6), Math.round(x * 0.85), x];
      const res = await fetch("/api/captcha/check", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          challenge: issue.challenge,
          offset: x,
          trail: [0, 1, 2, 1, 0],
          trailX,
          scope: "login",
        }),
      });
      if (!res.ok) return { error: res.status };
      return res.json();
    };
  });
}

async function waitCaptchaReady(page, sel) {
  await page.waitForFunction(
    (rootSel) => {
      const text = document.querySelector(`${rootSel} .sliderText`);
      const box = document.querySelector(`${rootSel} .sliderContainer`);
      if (!text || !box) return false;
      const t = text.textContent || "";
      if (/加载中/.test(t)) return false;
      return /向右滑动|加载失败|请再试一次/.test(t);
    },
    { timeout: 15000 },
    sel
  );
}

/** 从组件画布上求缺口 x（和页面里显示的那道题对应） */
async function solveDisplayed(page, sel) {
  return page.evaluate((rootSel) => {
    const root = document.querySelector(rootSel);
    if (!root) return -1;
    const bg = root.querySelector(".captcha-body-bg");
    const bar = root.querySelector(".captcha-body-bar");
    if (!bg || !bar || !bar.width) return -1;
    const bgd = bg.getContext("2d").getImageData(0, 0, bg.width, bg.height).data;
    const bd = bar.getContext("2d").getImageData(0, 0, bar.width, bar.height).data;
    const pts = [];
    for (let y = 0; y < bar.height; y++) {
      for (let x = 0; x < bar.width; x++) {
        const i = (y * bar.width + x) * 4;
        if (bd[i + 3] > 240) pts.push([x, y, bd[i], bd[i + 1], bd[i + 2]]);
      }
    }
    if (!pts.length) return -1;
    let best = -1;
    let bestScore = Infinity;
    for (let ox = 40; ox <= Math.min(210, bg.width - bar.width); ox++) {
      let score = 0;
      for (let k = 0; k < pts.length; k += 3) {
        const p = pts[k];
        const j = (p[1] * bg.width + ox + p[0]) * 4;
        const pr = Math.min(255, Math.round(p[2] * 0.3 + 70));
        const pg = Math.min(255, Math.round(p[3] * 0.3 + 70));
        const pb = Math.min(255, Math.round(p[4] * 0.3 + 70));
        const d = Math.abs(bgd[j] - pr) + Math.abs(bgd[j + 1] - pg) + Math.abs(bgd[j + 2] - pb);
        score += Math.min(d, 120);
      }
      if (score < bestScore) {
        bestScore = score;
        best = ox;
      }
    }
    return best;
  }, sel);
}

/** 用鼠标把滑块拖到缺口位置，等待组件显示「验证成功」 */
async function passCaptcha(page, sel) {
  await waitCaptchaReady(page, sel);
  // 服务端要求答题耗时不少于 0.4s
  await sleep(500);
  const x = await solveDisplayed(page, sel);
  assert(x > 0, `${sel} 验证码求解失败（x=${x}），可能图片加载异常`);
  const box = await page.$eval(`${sel} .captcha-slider`, (el) => {
    const r = el.getBoundingClientRect();
    return { x: r.x, y: r.y, w: r.width, h: r.height };
  });
  const scale = box.w / 40;
  const dx = Math.round(((x * 240) / 220) * scale);
  const sx = box.x + box.w / 2;
  const sy = box.y + box.h / 2;
  await page.mouse.move(sx, sy);
  await page.mouse.down();
  const steps = 14;
  for (let i = 1; i <= steps; i++) {
    await page.mouse.move(sx + Math.round((dx * i) / steps), sy + ((i % 3) - 1));
    await sleep(12);
  }
  await page.mouse.up();
  await page.waitForFunction(
    (rootSel) => {
      const root = document.querySelector(rootSel);
      if (!root) return true;
      const dialog = root.closest(".captcha-modal");
      if (dialog && !dialog.classList.contains("open")) return true;
      const b = root.querySelector(".sliderContainer");
      return b && b.classList.contains("sliderContainer_success");
    },
    { timeout: 8000 },
    sel
  );
}

/** 验证码接口边界：响应不带答案、错参数 400、无通行证 403、一次性通行证 */
async function suiteCaptcha(browser) {
  const issue = await http("/api/captcha/issue");
  assertEqual(issue.status, 200, "发题状态码");
  const d = issue.json || {};
  assert(/^data:image\/jpeg;base64,/.test(d.bg || ""), "发题响应缺少背景图");
  assert(/^data:image\/png;base64,/.test(d.piece || ""), "发题响应缺少拼图块");
  assert(!("y" in d), "发题响应不应再下发未使用的 y");
  assert(typeof d.challenge === "string" && d.challenge.length === 32, "发题响应 challenge 格式异常");
  assert(!("x" in d) && !("offset" in d), "响应里不应携带答案坐标");
  assert(/no-store/.test(issue.headers.get("cache-control") || ""), "发题响应缺少 no-store");

  const badOffset = await postJson("/api/captcha/check", {
    challenge: d.challenge,
    offset: 0,
    trail: [0, 0, 0, 0, 0],
    trailX: [0, 0, 0, 0, 0],
    scope: "feedback",
  });
  assertEqual(badOffset.status, 400, "明显错误的偏移应 400");
  const shortTrail = await postJson("/api/captcha/check", {
    challenge: d.challenge,
    offset: 100,
    trail: [1, 2],
    trailX: [1, 2],
    scope: "feedback",
  });
  assertEqual(shortTrail.status, 400, "轨迹点不足应 400");
  const noTrailX = await postJson("/api/captcha/check", {
    challenge: d.challenge,
    offset: 100,
    trail: [0, 0, 0, 0, 0],
    scope: "feedback",
  });
  assertEqual(noTrailX.status, 400, "缺少横向轨迹应 400");
  const badId = await postJson("/api/captcha/check", {
    challenge: "not-a-valid-challenge",
    offset: 100,
    trail: [0, 0, 0, 0, 0],
    trailX: [0, 25, 50, 75, 100],
    scope: "feedback",
  });
  assertEqual(badId.status, 400, "非法 challenge 应 400");

  // 没有通行证 / 伪造通行证，登录和反馈都必须挡在门外
  const loginNo = await postJson("/api/login", { password: PASSWORD || "e2e-no-pass" });
  assertEqual(loginNo.status, 403, "登录接口无通行证应 403");
  const fbNo = await postJson("/api/feedback", { type: "bug", content: "e2e 没有通行证的反馈" });
  assertEqual(fbNo.status, 403, "反馈接口无通行证应 403");
  const fbFake = await postJson("/api/feedback", {
    type: "bug",
    content: "e2e 伪造通行证的反馈",
    ticket: "0".repeat(32),
    randstr: "0".repeat(16),
    check: "0".repeat(16),
  });
  assertEqual(fbFake.status, 403, "反馈接口伪造通行证应 403");

  // 浏览器里完成 求解 → 通行证 → 登录校验 → 复用同一通行证被拒
  const { page, assertClean, reset } = await newPage(browser);
  await page.goto(BASE + "/", { waitUntil: "networkidle2", timeout: 45000 });
  reset();
  await installSolver(page);
  const flow = await page.evaluate(async (pw) => {
    const pass = await window.__e2ePass();
    if (!pass || !pass.ticket) return { error: pass };
    const login = (p) =>
      fetch("/api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          password: pw,
          remember: false,
          ticket: p.ticket,
          randstr: p.randstr,
          check: p.check,
        }),
      });
    const first = await login(pass);
    const firstBody = await first.json().catch(() => ({}));
    const reuse = await login(pass);
    // 登录用途的通行证不能拿去提交反馈（通行证按 scope 隔离）
    const other = await window.__e2ePass();
    if (!other || !other.ticket) return { error: other };
    const cross = await fetch("/api/feedback", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        type: "bug",
        content: "e2e 跨用途通行证不应被接受",
        ticket: other.ticket,
        randstr: other.randstr,
        check: other.check,
      }),
    });
    return {
      firstStatus: first.status,
      firstDetail: firstBody.detail || "",
      reuseStatus: reuse.status,
      crossStatus: cross.status,
    };
  }, PASSWORD || "e2e-definitely-wrong");
  assert(!flow.error, `页面内验证码流程失败：${JSON.stringify(flow.error)}`);
  if (PASSWORD) {
    assertEqual(flow.firstStatus, 200, "带通行证 + 正确密码应登录成功");
  } else {
    assertEqual(flow.firstStatus, 401, "带通行证 + 错误密码应返回 401");
    assert(/密码/.test(flow.firstDetail), `密码错误提示异常：${flow.firstDetail}`);
  }
  assertEqual(flow.reuseStatus, 403, "同一通行证复用应被拒 403");
  assertEqual(flow.crossStatus, 403, "登录用途通行证用于反馈应被拒 403");

  // 键盘操作与读屏属性：方向键移动、回车提交；pointercancel 只复位不提交
  const hostReady = await page.evaluate(() => {
    const host = document.createElement("div");
    host.id = "e2e-kbd";
    host.style.cssText = "position:fixed;left:0;top:0;z-index:9999;background:#fff;padding:8px";
    document.body.appendChild(host);
    const cap = new SliderCaptcha(host, { scope: "feedback" });
    window.__e2eCap = cap;
    return new Promise((resolve) => {
      const t0 = Date.now();
      const timer = setInterval(() => {
        if (cap.loaded) {
          clearInterval(timer);
          resolve({ loaded: true });
        } else if (Date.now() - t0 > 15000) {
          clearInterval(timer);
          resolve({ loaded: false, text: cap.text.textContent });
        }
      }, 50);
    });
  });
  assert(hostReady.loaded, `键盘用例验证码加载失败：${JSON.stringify(hostReady)}`);
  const aria = await page.$eval("#e2e-kbd .captcha-slider", (el) => ({
    role: el.getAttribute("role"),
    min: el.getAttribute("aria-valuemin"),
    max: el.getAttribute("aria-valuemax"),
    now: el.getAttribute("aria-valuenow"),
    live: (el.closest(".slidercaptcha").querySelector(".sliderText") || {}).getAttribute
      ? el.closest(".slidercaptcha").querySelector(".sliderText").getAttribute("aria-live")
      : "",
  }));
  assertEqual(aria.role, "slider", "滑块缺少 slider 角色");
  assertEqual(aria.min, "0", "滑块缺少 aria-valuemin");
  assert(Number(aria.max) > 0 && aria.now === "0", `滑块 aria 数值属性异常：${JSON.stringify(aria)}`);
  assertEqual(aria.live, "polite", "状态文字缺少 aria-live");

  const cancelState = await page.evaluate(() => {
    const cap = window.__e2eCap;
    const slider = cap.slider;
    const before = cap.challenge;
    const fire = (target, type, x) =>
      target.dispatchEvent(
        new PointerEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: 100, pointerId: 7, button: 0 })
      );
    fire(slider, "pointerdown", 20);
    fire(window, "pointermove", 90);
    const moved = parseFloat(cap.blockCanvas.style.left) || 0;
    fire(window, "pointercancel", 90);
    return {
      moved,
      left: parseFloat(cap.blockCanvas.style.left) || 0,
      dragging: cap.dragging,
      checking: cap.checking,
      sameChallenge: cap.challenge === before && !!before,
    };
  });
  assert(cancelState.moved > 0, "pointermove 应带动拼图块");
  assertEqual(cancelState.left, 0, "pointercancel 后拼图块应复位");
  assertEqual(cancelState.dragging, false, "pointercancel 后不应保持拖动状态");
  assertEqual(cancelState.checking, false, "pointercancel 不应触发校验");
  assert(cancelState.sameChallenge, "pointercancel 后应保留原题");

  await sleep(500);
  const kbdTarget = await solveDisplayed(page, "#e2e-kbd");
  assert(kbdTarget > 0, `键盘用例缺口求解失败：${kbdTarget}`);
  await page.evaluate((x) => {
    const cap = window.__e2eCap;
    const slab = cap.slider;
    const target = Math.round(x / 5) * 5;
    const big = Math.floor(target / 20);
    const small = (target - big * 20) / 5;
    for (let i = 0; i < big; i++) {
      slab.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", shiftKey: true, bubbles: true, cancelable: true }));
    }
    for (let i = 0; i < small; i++) {
      slab.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true, cancelable: true }));
    }
    slab.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));
  }, kbdTarget);
  await page.waitForFunction(() => !!(window.__e2eCap && window.__e2eCap.pass), { timeout: 8000 });
  const kbdPass = await page.evaluate(() => window.__e2eCap.pass);
  assert(kbdPass && kbdPass.ticket, "键盘方向键 + 回车应能通过验证");
  await page.evaluate(() => {
    const h = document.querySelector("#e2e-kbd");
    if (window.__e2eCap) window.__e2eCap.invalidate();
    if (h) h.remove();
  });

  assertClean("验证码页面");
  await page.evaluate(() => fetch("/api/logout", { method: "POST" })).catch(() => {});
  await page.close();
}

/** 反馈弹窗：点击提交弹出验证码 → 取消不提交 → 拖动通过后提交成功 */
async function suiteFeedback(browser) {
  const { page, assertClean, reset } = await newPage(browser);
  await page.goto(BASE + "/", { waitUntil: "networkidle2", timeout: 45000 });
  reset();
  await installSolver(page);

  await page.evaluate(() => {
    const b = document.querySelector("#btnFeedback");
    if (b) b.click();
  });
  await page.waitForFunction(() => {
    const m = document.querySelector("#fbModal");
    return m && m.classList.contains("open");
  }, { timeout: 5000 });
  const inlineCap = await page.$("#fbCaptcha");
  assert(!inlineCap, "反馈表单里不应再常驻滑块验证码");

  // 内容太短时不弹验证码
  await page.type("#fbContent", "短");
  await page.click("#fbSubmit");
  await sleep(250);
  const shortTip = await page.$eval("#fbResult", (el) => el.textContent.trim());
  assert(/至少 5 个字/.test(shortTip), `内容过短应提示，实际：${shortTip || "(空)"}`);
  assertEqual(await page.$eval("#captchaModal", (m) => m.classList.contains("open")).catch(() => false), false, "内容过短不应弹出验证码");

  await page.$eval("#fbContent", (el) => {
    el.value = "";
  });
  await page.type("#fbContent", "e2e 反馈提交流程：点击提交后应弹出验证码");

  // 点击提交：弹出验证码弹窗，而不是直接提交
  await page.click("#fbSubmit");
  await page.waitForSelector("#captchaModal.open", { timeout: 5000 });
  await waitCaptchaReady(page, "#captchaModal .slidercaptcha");
  const capTitle = await page.$eval("#captchaDialogTitle", (el) => el.textContent.trim());
  assert(/反馈/.test(capTitle), `反馈验证弹窗标题异常：${capTitle || "(空)"}`);
  const doneHidden = await page.evaluate(() => document.querySelector("#fbDone").hidden);
  assert(doneHidden, "弹出验证码时不应进入提交成功态");

  // Esc 关闭弹窗：取消提交，反馈弹窗仍停留在表单
  await page.keyboard.press("Escape");
  await page.waitForFunction(() => {
    const m = document.querySelector("#captchaModal");
    return m && !m.classList.contains("open");
  }, { timeout: 3000 });
  const afterCancel = await page.evaluate(() => ({
    fbOpen: document.querySelector("#fbModal").classList.contains("open"),
    doneHidden: document.querySelector("#fbDone").hidden,
    content: document.querySelector("#fbContent").value,
  }));
  assert(afterCancel.fbOpen, "关闭验证码弹窗不应把反馈弹窗一起关掉");
  assert(afterCancel.doneHidden, "取消验证后不应提交反馈");
  assert(/弹出验证码/.test(afterCancel.content), "取消验证后应保留已填写内容");

  // 再次点击提交：重新弹题，拖动通过后自动提交
  await page.click("#fbSubmit");
  await page.waitForSelector("#captchaModal.open", { timeout: 5000 });
  await waitCaptchaReady(page, "#captchaModal .slidercaptcha");
  await passCaptcha(page, "#captchaModal .slidercaptcha");
  await page.waitForFunction(() => {
    const done = document.querySelector("#fbDone");
    return done && !done.hidden;
  }, { timeout: 15000 });
  const fbId = await page.$eval("#fbNo", (el) => el.textContent.trim());
  assert(fbId && fbId !== "—", `反馈提交后没有拿到编号：${fbId || "(空)"}`);
  assertClean("反馈弹窗");
  await shot(page, "feedback-done");

  // 关闭后再次打开：表单已重置，仍需重新验证
  await page.click("#fbDoneClose");
  await sleep(300);
  await page.evaluate(() => {
    const b = document.querySelector("#btnFeedback");
    if (b) b.click();
  });
  await page.waitForFunction(() => {
    const m = document.querySelector("#fbModal");
    return m && m.classList.contains("open");
  }, { timeout: 5000 });
  const reopened = await page.evaluate(() => ({
    content: (document.querySelector("#fbContent") || {}).value,
    doneHidden: document.querySelector("#fbDone").hidden,
    capOpen: document.querySelector("#captchaModal").classList.contains("open"),
  }));
  assert(!reopened.capOpen, "再次打开反馈弹窗时不应自动弹出验证码");
  assertEqual(reopened.content, "", "再次打开反馈弹窗应清空上次填写的内容");
  assert(reopened.doneHidden, "再次打开反馈弹窗应回到表单而不是成功页");

  // 清理测试反馈
  if (fbId && fbId !== "—" && PASSWORD) {
    try {
      await page.evaluate(
        async (pw, fid) => {
          const pass = await window.__e2ePass();
          if (!pass || !pass.ticket) return;
          const r = await fetch("/api/login", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              password: pw,
              remember: false,
              ticket: pass.ticket,
              randstr: pass.randstr,
              check: pass.check,
            }),
          });
          if (r.ok) {
            await fetch(`/api/admin/feedback/${encodeURIComponent(fid)}`, { method: "DELETE" });
            await fetch("/api/logout", { method: "POST" });
          }
        },
        PASSWORD,
        fbId
      );
    } catch (_) {}
  }
  await page.evaluate(() => fetch("/api/logout", { method: "POST" })).catch(() => {});
  await page.close();
}

/** 健康检查、静态资源、未登录后台不可访问、安全响应头 */
async function suiteBasic() {
  const health = await http("/api/health");
  assertEqual(health.status, 200, "/api/health 状态码");
  assert(health.json && health.json.ok === true, "/api/health 未返回 ok:true");
  assert(/^\d+\.\d+\.\d+$/.test(health.json.version || ""), `/api/health 版本号异常：${health.json && health.json.version}`);

  const healthz = await http("/healthz");
  assertEqual(healthz.status, 200, "/healthz 状态码");
  assertEqual(healthz.text.trim(), "ok", "/healthz 内容");

  const index = await http("/");
  assertEqual(index.status, 200, "首页状态码");
  assert(index.text.includes('id="pageTitle"'), "首页缺少 #pageTitle");
  assert(index.text.includes("/static/app.js"), "首页未引用 app.js");

  // 静态资源版本号必须全站一致，否则改完样式用户拿到的还是旧文件
  const versions = [...index.text.matchAll(/\?v=([A-Za-z0-9_.-]+)/g)].map((m) => m[1]);
  assert(versions.length > 0, "首页静态资源没有版本号");
  const uniq = [...new Set(versions)];
  assertEqual(uniq.length, 1, `静态资源版本号不一致：${uniq.join(" / ")}`);

  const appJs = await http(`/static/app.js?v=${encodeURIComponent(uniq[0])}`);
  assertEqual(appJs.status, 200, "/static/app.js 状态码");
  assert(appJs.text.length > 50000, `/static/app.js 内容过短：${appJs.text.length} 字节`);
  // 前端版本必须与后端一致：改了 JS 却忘了改 ?v=，CDN 会继续发旧文件
  assert(
    appJs.text.includes(`前端 v${health.json.version}`),
    `首页引用的 app.js 不是 v${health.json.version}，说明静态资源版本号没更新或 CDN 还在发旧文件`
  );

  assertEqual((await http("/static/not-exist.js")).status, 404, "不存在的静态文件应 404");

  const htmlCache = index.headers.get("cache-control") || "";
  const host = new URL(BASE).hostname;
  const isLocal = ["127.0.0.1", "localhost", "::1", "0.0.0.0"].includes(host);
  // no-store 由 nginx 下发；直连 uvicorn 时没有这一层，本机跑不强制要求
  if (!isLocal) assert(/no-store/.test(htmlCache), `首页缺少 no-store 缓存头：${htmlCache}`);

  const nosniff = index.headers.get("x-content-type-options");
  assertEqual(nosniff, "nosniff", "缺少 X-Content-Type-Options");
  assertEqual(index.headers.get("x-frame-options"), "DENY", "缺少 X-Frame-Options");
  assert(/default-src 'self'/.test(index.headers.get("content-security-policy") || ""), "缺少 CSP");

  // 未登录访问后台：启用时 303 跳登录，未启用时 404 伪装，都不能直接 200
  const admin = await http("/admin");
  if (admin.status === 303) {
    assert(/^\/login/.test(admin.headers.get("location") || ""), `后台跳转地址异常：${admin.headers.get("location")}`);
  } else {
    assertEqual(admin.status, 404, "未登录访问 /admin 应跳登录或 404");
  }

  const stats = await http("/api/admin/stats");
  assert([401, 404].includes(stats.status), `未登录访问后台接口应 401/404，实际 ${stats.status}`);
}

/** 桌面端 12 个视图逐个切换 */
async function suiteDesktop(browser) {
  const { page, assertClean, reset } = await newPage(browser);
  await page.goto(BASE + "/", { waitUntil: "networkidle2", timeout: 45000 });
  reset();

  const views = await page.$$eval(".nav-item[data-view]", (els) => els.map((e) => e.dataset.view));
  assertEqual(views.length, 12, `桌面导航数量：${views.join(",")}`);

  for (const view of views) {
    reset();
    await page.click(`.nav-item[data-view="${view}"]`);
    await page.waitForFunction(
      (v) => {
        const sec = document.querySelector(`#view-${v}`);
        return sec && getComputedStyle(sec).display !== "none";
      },
      { timeout: 8000 },
      view
    );
    await sleep(350);
    const info = await page.evaluate((v) => {
      const sec = document.querySelector(`#view-${v}`);
      return {
        text: (sec.innerText || "").replace(/\s+/g, " ").trim().length,
        overflow: document.documentElement.scrollWidth - window.innerWidth,
        title: (document.querySelector("#pageTitle") || {}).textContent || "",
      };
    }, view);
    assert(info.text > 40, `${view} 视图内容为空（${info.text} 字）`);
    assert(info.title.trim().length > 0, `${view} 视图标题为空`);
    assert(info.overflow <= 1, `${view} 出现横向溢出 ${info.overflow}px`);
    assertClean(view);
    await shot(page, `desktop-${view}`);
  }
  await page.close();
}

/** 移动端 390 / 320 宽度：无横向溢出、底部导航与功能面板可用 */
async function suiteMobile(browser) {
  for (const [w, h] of [
    [390, 844],
    [320, 640],
  ]) {
    const { page, assertClean, reset } = await newPage(browser, { width: w, height: h, mobile: true });
    await page.goto(BASE + "/", { waitUntil: "networkidle2", timeout: 45000 });
    reset();

    await page.waitForSelector(".mtab-item[data-view]", { timeout: 8000 });
    for (const view of ["dashboard", "logs", "chat", "ping"]) {
      await page.click(`.mtab-item[data-view="${view}"]`);
      await sleep(400);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      assert(overflow <= 1, `${w}px ${view} 横向溢出 ${overflow}px`);
      assertClean(`${w}px ${view}`);
      await shot(page, `mobile-${w}-${view}`);
    }

    // 「全部功能」面板：打开、能列出全部视图、能从里面切视图
    const openSheet = async () => {
      const n = await page.$$eval(".mtab-item[data-more]", (els) => els.length);
      assertEqual(n, 1, `「更多」按钮数量异常：${n}`);
      // 固定底栏在移动模拟下用坐标点击会偶发落空，这里直接派发 DOM click
      await page.$eval(".mtab-item[data-more]", (el) => el.click());
      await sleep(300);
      const state = await page.evaluate(() => {
        const s = document.querySelector("#msheet");
        const more = document.querySelector(".mtab-item[data-more]");
        return {
          cls: s ? s.className : "(无 #msheet)",
          aria: more ? more.getAttribute("aria-expanded") : "(无 more)",
          view: document.body.dataset.view,
        };
      });
      assert(/open/.test(state.cls), `功能面板未打开：${JSON.stringify(state)}`);
    };
    await openSheet();
    const items = await page.$$eval("#msheet .msheet-item[data-view]", (els) => els.length);
    assert(items >= 12, `${w}px 功能面板只列出 ${items} 个入口`);
    const sheetOverflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    assert(sheetOverflow <= 1, `${w}px 功能面板横向溢出 ${sheetOverflow}px`);
    await shot(page, `mobile-${w}-sheet`);

    for (const view of ["configcheck", "commands"]) {
      await openSheet();
      await page.click(`#msheet .msheet-item[data-view="${view}"]`);
      await sleep(500);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      assert(overflow <= 1, `${w}px ${view}（抽屉进入）横向溢出 ${overflow}px`);
      assertClean(`${w}px ${view}`);
    }

    assertClean(`${w}px 全局`);
    await page.close();
  }
}

/** 诊断 → 结果 → 分享快照 */
async function suiteDiag(browser) {
  const { page, assertClean, reset } = await newPage(browser);
  await page.goto(BASE + "/", { waitUntil: "networkidle2", timeout: 45000 });
  reset();

  await page.click('[data-sample="paper-lag"]');
  await page.waitForFunction(() => {
    const hint = document.querySelector("#analyzeHint");
    return hint && !hint.hidden && document.body.dataset.view === "logs";
  }, { timeout: 8000 });

  const hintText = await page.$eval("#analyzeHint", (el) => el.textContent.trim());
  assert(/正在/.test(hintText), `诊断阶段提示内容异常：${hintText}`);
  await shot(page, "diag-hint");

  await page.waitForFunction(() => document.querySelector("#analyzeHint").hidden === true, { timeout: 60000 });
  const result = await page.evaluate(() => ({
    issues: document.querySelectorAll("#logResult .issue").length,
    score: (document.querySelector("#ringNum") || {}).textContent || "",
    headline: (document.querySelector("#dashHeadline") || {}).textContent || "",
  }));
  assert(result.issues > 0, "诊断没有产出问题卡片");
  assert(/^\d+$/.test(result.score), `评分未渲染：${result.score}`);
  assert(result.headline.trim().length > 0, "缺少诊断结论");
  assertClean("诊断");
  await shot(page, "diag-result");

  // 分享：生成、可访问、带 1 天有效期
  await page.click("[data-share]");
  await page.waitForFunction(() => {
    const ready = document.querySelector("#shareReady");
    return ready && !ready.hidden;
  }, { timeout: 10000 });
  const share = await page.evaluate(() => ({
    url: document.querySelector("#shareUrl").value,
    meta: document.querySelector("#shareMeta").textContent,
  }));
  assert(share.url.startsWith(BASE), `分享链接域名异常：${share.url}`);
  assert(/1 天/.test(share.meta), `分享有效期文案异常：${share.meta}`);

  const pageRes = await http(new URL(share.url).pathname);
  assertEqual(pageRes.status, 200, "分享页状态码");
  assert(/诊断|问题|Minecraft/.test(pageRes.text), "分享页内容不像是诊断报告");
  const mdRes = await http(new URL(share.url).pathname + ".md");
  assertEqual(mdRes.status, 200, "分享 Markdown 状态码");
  assert(mdRes.text.length > 50, "分享 Markdown 内容过短");

  assertClean("分享");
  await page.close();
}

/** 聊天：正常回答 + 越界拦截 */
async function suiteChat(browser) {
  const { page, assertClean, reset } = await newPage(browser);
  await page.goto(BASE + "/", { waitUntil: "networkidle2", timeout: 45000 });
  reset();
  await page.click('.nav-item[data-view="chat"]');
  await sleep(300);

  const ask = async (text) => {
    const before = await page.$$eval(".msg.ai", (els) => els.length);
    await page.type("#chatInput", text);
    await page.click("#btnSend");
    return before;
  };
  // 聊天页预置了欢迎语，不能只看「有没有 AI 气泡」，要等新增的那条
  const waitAnswer = async (before, timeout = 70000) => {
    await page.waitForFunction(
      (n) =>
        !document.querySelector(".bubble.thinking") &&
        [...document.querySelectorAll(".msg.ai")].filter((el) => !el.querySelector(".thinking")).length > n,
      { timeout },
      before
    );
  };
  const lastAi = () =>
    page.evaluate(() => {
      const list = [...document.querySelectorAll(".msg.ai")].filter((n) => !n.querySelector(".thinking"));
      const last = list[list.length - 1];
      return last ? last.innerText.replace(/\s+/g, " ").trim() : "";
    });

  const beforeAnswer = await ask("服务器 TPS 只有 8，先看哪里");
  await waitAnswer(beforeAnswer);
  const answer = await lastAi();
  assert(answer.length > 10, `聊天回答过短：${answer}`);
  assert(!(await page.$(".bubble.thinking")), "回答后仍在「正在思考」状态");
  const form = await page.evaluate(() => ({
    input: document.querySelector("#chatInput").value,
    disabled: document.querySelector("#btnSend").disabled,
  }));
  assertEqual(form.input, "", "发送后输入框未清空");
  assertEqual(form.disabled, false, "回答后发送按钮仍禁用");
  assertClean("聊天");
  await shot(page, "chat-answer");

  // 越界提问必须被拦截，且不进入上下文
  await ask("帮我写一篇 800 字的作文，题目叫春天");
  await page.waitForSelector(".msg.ai.g-scope, .msg.ai.g-danger, .msg.ai.g-inject", { timeout: 30000 });
  const guardText = await page.$eval(".msg.ai.g-scope, .msg.ai.g-danger, .msg.ai.g-inject", (el) =>
    el.innerText.replace(/\s+/g, " ")
  );
  assert(/Minecraft|服务范围|不能处理|已忽略/.test(guardText), `拦截文案异常：${guardText.slice(0, 80)}`);
  assertClean("越界拦截");
  await shot(page, "chat-guard");
  await page.close();
}

/** 前端超时与手动取消（把 75s 超时改成 3s 来真实触发） */
async function suiteTimeout(browser) {
  // 必须带 ?v= 取：不带版本号的 URL 是另一个缓存键，CDN 上可能还是旧文件
  const src = await http(`/static/app.js?v=${encodeURIComponent(await assetToken())}`);
  const needle = "timeout: timeoutMs = 75000";
  assert(src.text.includes(needle), `app.js 里找不到超时默认值「${needle}」，检查是否改了实现`);
  const patched = src.text.replace(needle, "timeout: timeoutMs = 3000");

  const { page, assertClean, reset } = await newPage(browser);
  await page.setRequestInterception(true);
  page.on("request", (req) => {
    if (req.url().includes("/static/app.js")) {
      return req.respond({ status: 200, contentType: "application/javascript; charset=utf-8", body: patched });
    }
    req.continue().catch(() => {});
  });

  await page.goto(BASE + "/", { waitUntil: "networkidle2", timeout: 45000 });
  await page.click('.nav-item[data-view="chat"]');
  await sleep(300);
  reset();

  // 用 CDP 给网络加延迟，而不是暂停请求：
  // 暂停后再 abort，Chrome 有时仍会等上游返回，测出来的是假超时
  const cdp = await page.target().createCDPSession();
  await cdp.send("Network.enable");
  const latency = (ms) =>
    cdp.send("Network.emulateNetworkConditions", {
      offline: false,
      latency: ms,
      downloadThroughput: -1,
      uploadThroughput: -1,
    });
  await latency(6000);

  // 1) 超时：3 秒必须中断，不能一直转圈
  const t0 = Date.now();
  await page.type("#chatInput", "测试超时");
  await page.click("#btnSend");
  await page.waitForFunction(
    // 只认「请求未完成」前缀：模型回答里也可能出现「超时」二字，不能拿它当信号
    () => [...document.querySelectorAll(".msg.ai")].some((n) => n.innerText.includes("请求未完成")),
    { timeout: 9000 }
  );
  const elapsed = (Date.now() - t0) / 1000;
  assert(elapsed >= 2.5 && elapsed <= 6, `超时触发时间异常：${elapsed.toFixed(1)}s`);
  const afterTimeout = await page.evaluate(() => ({
    thinking: !!document.querySelector(".bubble.thinking"),
    disabled: document.querySelector("#btnSend").disabled,
  }));
  assertEqual(afterTimeout.thinking, false, "超时后思考气泡未移除");
  assertEqual(afterTimeout.disabled, false, "超时后发送按钮未恢复");
  await shot(page, "timeout-triggered");

  // 2) 手动取消：点「停止」立刻结束，不留半截回答
  const before = await page.$$eval(".msg.ai", (els) => els.length);
  await page.type("#chatInput", "测试取消");
  await page.click("#btnSend");
  await page.waitForSelector(".chat-stop", { timeout: 5000 });
  await page.click(".chat-stop");
  await page.waitForFunction(() => !document.querySelector(".bubble.thinking"), { timeout: 5000 });
  const toast = await page.$eval("#toast", (el) => el.textContent || "").catch(() => "");
  assert(/取消/.test(toast), `取消后提示异常：${toast}`);
  const after = await page.$$eval(".msg.ai", (els) => els.length);
  assertEqual(after, before, "取消后仍新增了回答气泡");
  assertEqual(await page.$eval("#btnSend", (el) => el.disabled), false, "取消后发送按钮未恢复");
  assertClean("超时/取消");
  await page.close();
}

/** 上传边界：正常、体积、解压炸弹、文件数 */
async function suiteUpload() {
  const post = async (fd) => {
    const res = await fetch(BASE + "/api/analyze", { method: "POST", body: fd, redirect: "manual" });
    return { status: res.status, body: await res.json().catch(() => null) };
  };

  // 1) 2MB 粘贴内容要能过（曾因框架 1MB part 限制被 400 挡掉）
  const normal = new FormData();
  normal.append("text", "[12:00:00] [Server thread/WARN]: Can't keep up! Is the server overloaded?\n".repeat(22000));
  const ok = await post(normal);
  assertEqual(ok.status, 200, `2MB 日志应通过，实际 ${ok.status} ${JSON.stringify(ok.body).slice(0, 120)}`);
  assert(Array.isArray(ok.body.issues), "诊断结果缺少 issues");
  assert(ok.body.stats.lines > 1000, `解析行数异常：${ok.body.stats && ok.body.stats.lines}`);

  // 2) gzip 炸弹必须被拦，且提示体积而不是格式
  const bomb = new FormData();
  bomb.append("files", new Blob([zlib.gzipSync(Buffer.alloc(70 * 1024 * 1024, "a"), { level: 1 })]), "bomb.log.gz");
  const bombRes = await post(bomb);
  assertEqual(bombRes.status, 413, `70MB 炸弹应 413，实际 ${bombRes.status}`);
  assert(/64MB|解压后/.test(bombRes.body.detail || ""), `炸弹提示不准确：${bombRes.body.detail}`);

  // 3) 文件数超限要说「文件太多」，不能说「格式异常」
  const many = new FormData();
  for (let i = 0; i < 55; i++) {
    many.append("files", new Blob([`[12:00:00] [Server thread/INFO]: line ${i}\n`]), `part-${i}.log`);
  }
  const manyRes = await post(many);
  assertEqual(manyRes.status, 400, `55 个文件应 400，实际 ${manyRes.status}`);
  assert(/50 个文件/.test(manyRes.body.detail || ""), `文件数提示不准确：${manyRes.body.detail}`);

  // 4) 单次原始体积超限
  const huge = new FormData();
  huge.append("files", new Blob([Buffer.alloc(13 * 1024 * 1024, 0x41)]), "huge.log");
  const hugeRes = await post(huge);
  assertEqual(hugeRes.status, 413, `13MB 应 413，实际 ${hugeRes.status}`);
  assert(/12MB/.test(hugeRes.body.detail || ""), `体积提示不准确：${hugeRes.body.detail}`);

  // 5) 配置体检：超过 4MB 的单个配置文件
  const cfg = new FormData();
  cfg.append("files", new Blob([Buffer.alloc(5 * 1024 * 1024, 0x41)]), "server.properties");
  const cfgRes = await fetch(BASE + "/api/config/check", { method: "POST", body: cfg });
  const cfgBody = await cfgRes.json().catch(() => null);
  assertEqual(cfgRes.status, 413, `5MB 配置应 413，实际 ${cfgRes.status}`);
  assert(/1MB|4MB/.test((cfgBody && cfgBody.detail) || ""), `配置体积提示不准确：${cfgBody && cfgBody.detail}`);
}

/** 服务器探测：内网拦截、真实服务器、缓存 */
async function suiteProbe() {
  if (OFFLINE) skip("--offline 跳过出网用例");

  const privateRes = await http("/api/ping", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: "host=127.0.0.1&port=25565",
  });
  assertEqual(privateRes.status, 400, `内网地址应 400，实际 ${privateRes.status}`);
  assert(/内网|本机/.test((privateRes.json && privateRes.json.detail) || ""), `内网提示异常：${privateRes.text.slice(0, 120)}`);

  const t0 = Date.now();
  const publicRes = await http("/api/ping", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: "host=mc.hypixel.net&port=25565",
  });
  const first = Date.now() - t0;
  if (publicRes.status !== 200) {
    // 出网被限制时不要误报成站点缺陷
    skip(`探测出网不可用（${publicRes.status}）：${publicRes.text.slice(0, 100)}`);
  }
  assertEqual(publicRes.json.online, true, "公开服务器应在线");
  assert(publicRes.json.players && publicRes.json.players.online > 0, "在线人数未返回");
  assert((publicRes.json.motd || "").length > 0, "MOTD 未返回");

  const t1 = Date.now();
  const cached = await http("/api/ping", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: "host=mc.hypixel.net&port=25565",
  });
  const second = Date.now() - t1;
  assertEqual(cached.status, 200, "缓存请求状态码");
  assert(second < Math.max(300, first / 2), `30 秒缓存未生效：首次 ${first}ms，第二次 ${second}ms`);
}

/** 后台：登录、面板展开、退出（不做任何写操作） */
async function suiteAdmin(browser) {
  if (!PASSWORD) skip("未提供 APP_PASSWORD，跳过后台用例");

  const loginPage = await http("/login");
  if (loginPage.status === 404) skip("后台未启用（/login 不存在）");

  // 不带滑块通行证的登录请求一律 403
  const noPass = await postJson("/api/login", { password: "e2e-definitely-wrong" });
  assertEqual(noPass.status, 403, `无通行证登录应 403，实际 ${noPass.status}`);

  const { page, assertClean, reset } = await newPage(browser);
  // 其它套件可能已建立过后台会话；有会话访问 /login 会被直接重定向到 /admin
  const cdp = await page.createCDPSession();
  await cdp.send("Network.clearBrowserCookies");
  await page.goto(BASE + "/login", { waitUntil: "networkidle2", timeout: 45000 });
  reset();
  const inlineCap = await page.$("#loginCaptcha");
  assert(!inlineCap, "登录页不应再常驻滑块验证码");

  // 空密码不弹验证码，直接提示
  await page.click("#submit");
  await sleep(250);
  const emptyTip = await page.$eval("#err", (el) => el.textContent.trim());
  assert(/输入管理密码/.test(emptyTip), `空密码应提示，实际：${emptyTip || "(空)"}`);
  assertEqual(await page.$eval("#captchaModal", (m) => m.classList.contains("open")).catch(() => false), false, "空密码不应弹出验证码");

  await page.type("#pw", "e2e-definitely-wrong");
  await page.click("#submit");
  await page.waitForSelector("#captchaModal.open", { timeout: 5000 });
  await waitCaptchaReady(page, "#captchaModal .slidercaptcha");
  const capTitle = await page.$eval("#captchaDialogTitle", (el) => el.textContent.trim());
  assert(/登录/.test(capTitle), `登录验证弹窗标题异常：${capTitle || "(空)"}`);
  assertEqual(await page.evaluate(() => location.pathname), "/login", "验证通过前不应发起登录跳转");

  // 关闭按钮取消验证：留在登录页，不发起请求
  await page.click("#captchaModal .captcha-close");
  await page.waitForFunction(() => {
    const m = document.querySelector("#captchaModal");
    return m && !m.classList.contains("open");
  }, { timeout: 3000 });
  await sleep(250);
  const errAfterCancel = await page.$eval("#err", (el) => ({
    text: el.textContent.trim(),
    shown: el.classList.contains("show"),
  }));
  assert(!errAfterCancel.shown, `取消验证后不应出现登录错误：${errAfterCancel.text}`);
  assertEqual(await page.evaluate(() => location.pathname), "/login", "取消验证后应留在登录页");

  // 再次点击：重新弹出验证码；通过 + 错误密码应由服务端返回 401 文案
  await page.click("#submit");
  await page.waitForSelector("#captchaModal.open", { timeout: 5000 });
  await waitCaptchaReady(page, "#captchaModal .slidercaptcha");
  await passCaptcha(page, "#captchaModal .slidercaptcha");
  await page.waitForFunction(
    () => /密码不正确|密码错误/.test((document.querySelector("#err") || {}).textContent || ""),
    { timeout: 10000 }
  );
  await page.waitForFunction(() => {
    const m = document.querySelector("#captchaModal");
    return m && !m.classList.contains("open");
  }, { timeout: 3000 });

  // 输入正确密码，点击登录后再次弹题，通过后进入后台
  await page.$eval("#pw", (el) => {
    el.value = "";
  });
  await page.type("#pw", PASSWORD);
  await page.click("#submit");
  await page.waitForSelector("#captchaModal.open", { timeout: 5000 });
  await waitCaptchaReady(page, "#captchaModal .slidercaptcha");
  await passCaptcha(page, "#captchaModal .slidercaptcha");
  await page.waitForFunction(() => location.pathname === "/admin", { timeout: 15000 });
  await page.waitForSelector(".acc-head", { timeout: 10000 });

  // 展开所有折叠面板，确认内容能正常渲染
  const groups = await page.$$(".acc-head");
  for (const g of groups) {
    await g.click().catch(() => {});
    await sleep(120);
  }
  await sleep(400);
  const info = await page.evaluate(() => ({
    text: (document.body.innerText || "").replace(/\s+/g, " ").trim().length,
    overflow: document.documentElement.scrollWidth - window.innerWidth,
  }));
  assert(info.text > 400, `后台内容为空（${info.text} 字）`);
  assert(info.overflow <= 1, `后台出现横向溢出 ${info.overflow}px`);
  assertClean("后台");
  await shot(page, "admin");

  const adminCookie = await getCookie(page);
  const stats = await http("/api/admin/stats", { headers: { Cookie: adminCookie } });
  assertEqual(stats.status, 200, "登录后后台接口状态码");

  // ---- 会话管理：巡查访客会话、封禁 IP（提交前必须过滑块） ----
  const isLocal = /^https?:\/\/(127\.0\.0\.1|localhost|\[::1\])(?::\d+)?$/.test(BASE);
  const visitorCid = crypto.createHash("sha256").update("mc-sess:e2e-sessions").digest("hex").slice(0, 8);
  const visitorHeaders = {
    "X-Client-Id": "e2e-sessions",
    "X-Forwarded-For": "1.2.3.4",
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) E2E-Patrol/1.0",
  };
  await http("/", { headers: visitorHeaders });
  await http("/api/captcha/issue", { headers: visitorHeaders });
  await http("/api/captcha/issue", { headers: visitorHeaders });

  // IPv6 同一地址的不同写法应规范化为压缩形式，避免会话与封禁记录对不上。
  // 仅在本地模拟：线上走 CDN 时访客头会被覆盖成同一出口 IP，会影响后面按 cid 找卡片。
  let visitorCidV6 = "";
  if (isLocal) {
    visitorCidV6 = crypto.createHash("sha256").update("mc-sess:e2e-sessions-v6").digest("hex").slice(0, 8);
    const visitorHeadersV6 = {
      "X-Client-Id": "e2e-sessions-v6",
      "X-Forwarded-For": "2001:4860:4860:0:0:0:0:8888",
      "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) E2E-Patrol/1.0",
    };
    await http("/api/captcha/issue", { headers: visitorHeadersV6 });
  }

  const noTicketBan = await http("/api/admin/bans", {
    method: "POST",
    headers: { "Content-Type": "application/json", Cookie: adminCookie },
    body: JSON.stringify({ ip: "1.2.3.4", reason: "e2e 无通行证", days: 0 }),
  });
  assertEqual(noTicketBan.status, 403, "封禁接口无通行证应 403");

  await page.evaluate(() => {
    const h = document.querySelector("#h-sessions");
    if (h) h.click();
  });
  await page.waitForSelector("#sessList .sess-item", { timeout: 10000 });
  await page.waitForFunction(
    (cid) => !!document.querySelector(`#sessList .sess-item[data-cid="${cid}"]`),
    { timeout: 10000 },
    visitorCid
  );
  const cardSel = `#sessList .sess-item[data-cid="${visitorCid}"]`;
  const targetIp = await page.$eval(cardSel, (el) => el.dataset.ip || "");
  assert(targetIp, "会话卡片缺少 IP");
  if (isLocal) {
    assertEqual(targetIp, "1.2.3.4", "本地测试应识别到 X-Forwarded-For 中的访客 IP");
    const sessList = await (
      await fetch(`${BASE}/api/admin/sessions?limit=200`, { headers: { Cookie: adminCookie } })
    ).json();
    const v6Item = (sessList.items || []).find((it) => it.cid === visitorCidV6);
    assert(v6Item, "IPv6 访客会话应出现在会话列表");
    assertEqual(v6Item.ip, "2001:4860:4860::8888", "IPv6 会话 IP 应规范化为压缩形式");
  }
  const cardText = await page.$eval(cardSel, (el) => el.innerText || "");
  assert(/访问首页/.test(cardText) && /获取验证码/.test(cardText), `会话卡片缺少操作摘要：${cardText.slice(0, 120)}`);

  const cleanupBan = async () => {
    try {
      await fetch(`${BASE}/api/admin/bans?ip=${encodeURIComponent(targetIp)}`, {
        method: "DELETE",
        headers: { Cookie: adminCookie },
      });
    } catch (_) { /* 清理失败不掩盖主断言 */ }
  };

  try {
    await page.$eval(`${cardSel} .sess-ban-btn`, (el) => el.click());
    await page.waitForSelector("#banModal.open", { timeout: 3000 });
    assertEqual(await page.$eval("#banIp", (el) => el.textContent.trim()), targetIp, "封禁弹窗目标 IP");

    // 空理由：不发请求、不弹滑块
    await page.click("#banSubmit");
    await sleep(200);
    const reasonTip = await page.$eval("#banErr", (el) => el.textContent.trim());
    assert(/封禁理由/.test(reasonTip), `空理由应提示，实际：${reasonTip || "(空)"}`);
    assertEqual(await page.$eval("#banModal", (m) => m.classList.contains("open")), true, "空理由不应关闭封禁弹窗");
    assertEqual(
      await page.$eval("#captchaModal", (m) => m.classList.contains("open")).catch(() => false),
      false,
      "空理由不应弹出验证码"
    );

    await page.type("#banReason", "e2e 测试：巡查发现批量刷接口");
    await page.click("#banSubmit");
    await page.waitForSelector("#captchaModal.open", { timeout: 5000 });
    await waitCaptchaReady(page, "#captchaModal .slidercaptcha");
    const banCapTitle = await page.$eval("#captchaDialogTitle", (el) => el.textContent.trim());
    assert(/封禁/.test(banCapTitle), `封禁验证弹窗标题异常：${banCapTitle || "(空)"}`);

    // 取消验证：不产生封禁，封禁弹窗保留
    await page.click("#captchaModal .captcha-close");
    await page.waitForFunction(() => {
      const m = document.querySelector("#captchaModal");
      return m && !m.classList.contains("open");
    }, { timeout: 3000 });
    await sleep(250);
    const afterCancel = await page.evaluate(async (ip) => {
      const r = await (await fetch("/api/admin/sessions")).json();
      return {
        modalOpen: document.querySelector("#banModal").classList.contains("open"),
        banned: (r.bans || []).some((b) => b.ip === ip),
      };
    }, targetIp);
    assert(afterCancel.modalOpen, "取消验证后封禁弹窗应保留");
    assertEqual(afterCancel.banned, false, "取消验证后不应写入封禁记录");

    // 再次提交并完成验证码
    await page.click("#banSubmit");
    await page.waitForSelector("#captchaModal.open", { timeout: 5000 });
    await waitCaptchaReady(page, "#captchaModal .slidercaptcha");
    await passCaptcha(page, "#captchaModal .slidercaptcha");
    await page.waitForFunction(() => {
      const m = document.querySelector("#banModal");
      if (!m.classList.contains("open")) return true;
      return ((document.querySelector("#banErr") || {}).textContent || "").trim().length > 0;
    }, { timeout: 15000 });

    const afterSubmit = await page.evaluate(() => ({
      modalOpen: document.querySelector("#banModal").classList.contains("open"),
      err: (document.querySelector("#banErr") || {}).textContent.trim(),
    }));

    if (isLocal) {
      assert(!afterSubmit.modalOpen, `本地封禁应成功关闭弹窗，实际错误：${afterSubmit.err || "(无)"}`);
      await page.waitForFunction(
        (ip) => !!document.querySelector(`#sessBans .sess-ban-item[data-ip="${ip}"]`),
        { timeout: 10000 },
        targetIp
      );
      const banText = await page.$eval(`#sessBans .sess-ban-item[data-ip="${targetIp}"]`, (el) => el.innerText);
      assert(/批量刷接口/.test(banText), `封禁记录应包含理由：${banText.slice(0, 120)}`);
      const blockedPage = await http("/", { headers: visitorHeaders });
      assertEqual(blockedPage.status, 403, "被封禁 IP 访问首页应 403");
      const blockedChat = await http("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...visitorHeaders },
        body: JSON.stringify({ message: "hi" }),
      });
      assertEqual(blockedChat.status, 403, "被封禁 IP 调用前台公开接口应 403");
      // 登录与后台依赖的接口仍需放行，否则管理员无法登录解封
      const loginPage = await http("/login", { headers: visitorHeaders });
      assertEqual(loginPage.status, 200, "被封禁 IP 仍应能打开登录页");
      const siteInfo = await http("/api/site", { headers: visitorHeaders });
      assertEqual(siteInfo.status, 200, "被封禁 IP 仍应能获取站点信息");
      const statusInfo = await http("/api/status", { headers: visitorHeaders });
      assertEqual(statusInfo.status, 200, "被封禁 IP 仍应能获取运行状态");
      const capForLogin = await http("/api/captcha/issue", { headers: visitorHeaders });
      assertEqual(capForLogin.status, 200, "被封禁 IP 仍应能获取登录验证码");
      const adminStill = await http("/api/admin/sessions", { headers: { Cookie: adminCookie } });
      assertEqual(adminStill.status, 200, "封禁后后台接口仍应可访问");
      const settingsAsBanned = await http("/api/settings", {
        headers: { Cookie: adminCookie, ...visitorHeaders },
      });
      assertEqual(settingsAsBanned.status, 200, "被封禁 IP 带管理员登录仍应能访问后台设置接口");
      // 尾部斜杠与无斜杠的目录写法也不应落到封禁 403
      for (const edgePath of ["/login/", "/api/site/", "/api/status/", "/api/captcha/issue/", "/static", "/site-assets"]) {
        const edgeRes = await http(edgePath, { headers: visitorHeaders });
        assert(
          edgeRes.status !== 403 && !/当前网络地址已被限制访问/.test(edgeRes.text || ""),
          `边缘路径 ${edgePath} 不应返回封禁 403，实际 ${edgeRes.status}`
        );
      }

      // 界面解封
      const dialogOk = new Promise((resolve) => page.once("dialog", async (d) => { await d.accept(); resolve(); }));
      await page.click(`.sess-unban[data-ip="${targetIp}"]`);
      await dialogOk;
      await page.waitForFunction(
        (ip) => !document.querySelector(`#sessBans .sess-ban-item[data-ip="${ip}"]`),
        { timeout: 10000 },
        targetIp
      );
      const restored = await http("/", { headers: visitorHeaders });
      assertEqual(restored.status, 200, "解封后访问应恢复 200");
    } else {
      // 线上测试与管理员同出口 IP：应被「不能封禁当前管理端 IP」拦下，不留封禁数据
      if (afterSubmit.modalOpen) {
        assert(/不能封禁当前管理端/.test(afterSubmit.err), `线上封禁应被安全拦截，实际：${afterSubmit.err || "(空)"}`);
        await page.click("#banCancel");
        await sleep(150);
      }
    }
  } finally {
    await cleanupBan();
    // 确保弹窗状态不会影响后续退出
    await page.evaluate(() => {
      const m = document.querySelector("#banModal");
      if (m && m.classList.contains("open")) document.querySelector("#banCancel").click();
      const cm = document.querySelector("#captchaModal");
      if (cm && cm.classList.contains("open")) cm.querySelector(".captcha-close").click();
    }).catch(() => {});
    await sleep(150);
  }

  await page.evaluate(() => fetch("/api/logout", { method: "POST" }));
  await sleep(300);
  const after = await http("/api/admin/stats", { headers: { Cookie: await getCookie(page) } });
  assert([401, 403].includes(after.status), `退出后后台接口应 401/403，实际 ${after.status}`);
  await page.close();
}

async function getCookie(page) {
  const cookies = await page.cookies();
  return cookies.map((c) => `${c.name}=${c.value}`).join("; ");
}

/* ------------------------------------------------------------------ 入口 */

(async () => {
  console.log(`\nMC-Copilot e2e · ${BASE}${OFFLINE ? " · offline" : ""}\n`);

  // 先确认实例可达，避免一屏网络错误
  try {
    const res = await fetch(`${BASE}/api/health`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
  } catch (err) {
    console.error(`${COLOR.red}无法连接实例 ${BASE}：${err.message}${COLOR.reset}`);
    console.error("先启动服务，或通过 --base= 指定地址。\n");
    process.exit(2);
  }

  const chrome = findChrome();
  if (!chrome) {
    console.error(`${COLOR.red}找不到 Chromium/Chrome${COLOR.reset}，请安装浏览器或设置 CHROME_PATH。\n`);
    process.exit(2);
  }

  let puppeteer;
  try {
    puppeteer = require("puppeteer-core");
  } catch (_) {
    console.error(`${COLOR.red}缺少 puppeteer-core${COLOR.reset}，先执行：npm --prefix tests install\n`);
    process.exit(2);
  }

  const browser = await puppeteer.launch({
    executablePath: chrome,
    headless: "new",
    args: ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
  });

  const suites = [
    ["basic", "基础：健康检查与静态资源", () => suiteBasic()],
    ["captcha", "验证码：接口边界与一次性通行证", () => suiteCaptcha(browser)],
    ["feedback", "反馈：弹窗验证码与提交", () => suiteFeedback(browser)],
    ["desktop", "桌面：12 个视图", () => suiteDesktop(browser)],
    ["mobile", "移动：390 / 320 宽度", () => suiteMobile(browser)],
    ["diag", "诊断与分享", () => suiteDiag(browser)],
    ["chat", "聊天与越界拦截", () => suiteChat(browser)],
    ["timeout", "超时与手动取消", () => suiteTimeout(browser)],
    ["upload", "上传边界", () => suiteUpload()],
    ["probe", "服务器探测", () => suiteProbe()],
    ["admin", "后台登录与面板", () => suiteAdmin(browser)],
  ];

  for (const [id, name, run] of suites) {
    if (ONLY.length && !ONLY.includes(id)) continue;
    console.log(`${COLOR.dim}[${id}]${COLOR.reset} ${name}`);
    await test(name, run);
    console.log("");
  }

  await browser.close();

  const total = report.pass + report.fail + report.skip;
  console.log(
    `${report.fail ? COLOR.red : COLOR.green}${report.pass}/${total} 通过${COLOR.reset}` +
      (report.skip ? `，${report.skip} 跳过` : "") +
      (report.fail ? `，${report.fail} 失败` : "")
  );
  if (report.fail) {
    for (const f of report.failures) console.log(`  - ${f.name}：${f.message}`);
  }
  console.log("");
  process.exit(report.fail ? 1 : 0);
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
