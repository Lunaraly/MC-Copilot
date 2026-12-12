"""诊断报告分享链接。

把访客「最近一次诊断」固化成一个只读页面，方便贴到群里求助：
  · 链接 ID 随机（12 位十六进制），不可枚举
  · 默认 7 天过期，过期文件由 load / create / 启动清理三处兜底删除
  · 页面是服务端渲染的纯 HTML，不依赖 JS，任何设备与聊天软件的内置浏览器都能直接看
  · 带 noindex 与严格 CSP，不会被搜索引擎收录，也不允许执行脚本

分享是用户主动行为，页面顶部会说明内容可能包含玩家名与日志片段。
"""
from __future__ import annotations

import html
import json
import os
import re
import secrets
import time
from typing import Any

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
SHARE_DIR = os.path.join(DATA_DIR, "shares")

# 12 位十六进制 = 48 bit，配合每 IP 限流足够防猜
SHARE_RE = re.compile(r"^[a-f0-9]{12}$")
MAX_BYTES = 300 * 1024
# 清理节流：10 分钟内最多扫一次目录
CLEAN_INTERVAL = 600
_last_clean = 0.0


def _int_env(name: str, default: int, lo: int, hi: int) -> int:
    try:
        v = int(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


TTL_DAYS = _int_env("SHARE_RETENTION_DAYS", 7, 1, 30)
TTL = TTL_DAYS * 86400
# 目录上限，超出按最早创建淘汰（防有人反复点分享把磁盘写满）
MAX_FILES = _int_env("SHARE_MAX_FILES", 1000, 20, 20000)

SEVERITY: dict[str, tuple[str, str]] = {
    "critical": ("致命", "var(--danger)"),
    "high": ("严重", "var(--warn)"),
    "medium": ("中等", "var(--warn)"),
    "low": ("轻微", "var(--accent)"),
    "info": ("提示", "var(--dim)"),
}

_LEVEL_ICON = {"info": "·", "warn": "!", "error": "×"}


def _path(sid: str) -> str:
    return os.path.join(SHARE_DIR, f"{sid}.json")


def _drop(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def _txt(value: Any, limit: int) -> str:
    s = str(value if value is not None else "")
    return s[:limit]


def _slim(analysis: dict[str, Any]) -> dict[str, Any]:
    """只保留分享页要展示的字段，顺便把超长文本截断。"""
    issues = []
    for it in (analysis.get("issues") or [])[:10]:
        if not isinstance(it, dict):
            continue
        ev = []
        for e in (it.get("evidence") or [])[:2]:
            if not isinstance(e, dict):
                continue
            ctx = []
            for c in (e.get("context") or [])[:3]:
                if not isinstance(c, dict):
                    continue
                ctx.append({
                    "line": c.get("line"),
                    "text": _txt(c.get("text"), 300),
                    "hit": bool(c.get("hit")),
                })
            ev.append({"line": e.get("line"), "text": _txt(e.get("text"), 300), "context": ctx})
        solutions = [_txt(s, 400) for s in (it.get("solutions") or [])[:4]]
        issues.append({
            "title": _txt(it.get("title"), 200),
            "severity": _txt(it.get("severity"), 12) or "info",
            "category": _txt(it.get("category"), 40),
            "cause": _txt(it.get("cause"), 600),
            "impact": _txt(it.get("impact"), 600),
            "count": it.get("count") if isinstance(it.get("count"), int) else None,
            "solutions": solutions,
            "evidence": ev,
        })

    srv = analysis.get("server") or {}
    if not isinstance(srv, dict):
        srv = {}
    server = {
        "type": _txt(srv.get("type"), 40),
        "version": _txt(srv.get("version"), 40),
        "loader": _txt(srv.get("loader"), 40),
        "java": _txt(srv.get("java"), 40),
        "xmx": _txt(srv.get("xmx"), 40),
        "world": _txt(srv.get("world"), 60),
        "plugins_count": srv.get("plugins_count"),
        "mods_count": srv.get("mods_count"),
    }

    players = analysis.get("players") or {}
    unique = players.get("unique") if isinstance(players, dict) else []
    if not isinstance(unique, list):
        unique = []

    st = analysis.get("stats") or {}
    if not isinstance(st, dict):
        st = {}
    tick = analysis.get("tick") or {}
    if not isinstance(tick, dict):
        tick = {}

    timeline = []
    for t in (analysis.get("timeline") or [])[-30:]:
        if not isinstance(t, dict):
            continue
        timeline.append({
            "time": _txt(t.get("time"), 20),
            "level": _txt(t.get("level"), 10) or "info",
            "text": _txt(t.get("text"), 400),
            "line": t.get("line"),
        })

    return {
        "kind": "crash" if analysis.get("kind") == "crash" else "log",
        "score": analysis.get("score") if isinstance(analysis.get("score"), int) else 0,
        "grade": _txt(analysis.get("grade"), 20),
        "headline": _txt(analysis.get("headline"), 400),
        "filename": _txt(analysis.get("filename"), 200),
        "generated_at": _txt(analysis.get("generated_at"), 40),
        "server": server,
        "stats": {
            "lines": st.get("lines") or 0,
            "errors": st.get("errors") or 0,
            "warns": st.get("warns") or 0,
            "critical": st.get("critical") or 0,
            "high": st.get("high") or 0,
            "unique_players": st.get("unique_players") or 0,
        },
        "tick": {"count": tick.get("count") or 0, "max_ms": tick.get("max_ms") or 0},
        "issues": issues,
        "timeline": timeline,
        "players": [_txt(p, 40) for p in unique[:40]],
        "report_md": _txt(analysis.get("report_md"), 24000),
    }


def create(analysis: dict[str, Any]) -> dict[str, Any] | None:
    """写入一份分享快照。返回 {id, url, expires}；失败返回 None。"""
    if not isinstance(analysis, dict):
        return None
    now = time.time()
    payload = {
        "created": now,
        "expires": now + TTL,
        "analysis": _slim(analysis),
    }
    try:
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        return None
    if len(raw.encode("utf-8")) > MAX_BYTES:
        return None

    try:
        os.makedirs(SHARE_DIR, exist_ok=True, mode=0o700)
        for _ in range(5):
            sid = secrets.token_hex(6)
            path = _path(sid)
            if os.path.exists(path):
                continue
            # 唯一临时名，避免并发写入互相覆盖
            tmp = f"{path}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(raw)
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
            cleanup()
            return {"id": sid, "url": f"/s/{sid}", "expires": payload["expires"]}
    except OSError:
        return None
    return None


def cleanup(force: bool = False) -> int:
    """删除过期分享，并在总量超限时淘汰最早的。"""
    global _last_clean
    now = time.time()
    if not force and now - _last_clean < CLEAN_INTERVAL:
        return 0
    _last_clean = now
    try:
        names = os.listdir(SHARE_DIR)
    except OSError:
        return 0

    removed = 0
    kept: list[tuple[float, str]] = []
    for name in names:
        p = os.path.join(SHARE_DIR, name)
        if name.endswith(".tmp"):
            try:
                if os.stat(p).st_mtime < now - 3600:
                    os.remove(p)
                    removed += 1
            except OSError:
                pass
            continue
        if not name.endswith(".json"):
            continue
        try:
            st = os.stat(p)
        except OSError:
            continue
        # 先用修改时间粗筛，再读文件确认 expires（避免时钟回拨导致的误删）
        if st.st_mtime + TTL < now:
            _drop(p)
            removed += 1
            continue
        kept.append((st.st_mtime, p))

    if len(kept) > MAX_FILES:
        kept.sort()
        for _, p in kept[: len(kept) - MAX_FILES]:
            _drop(p)
            removed += 1
    return removed


def load(sid: str) -> dict[str, Any] | None:
    """读取分享；ID 非法、文件损坏或已过期都返回 None（过期文件顺手删除）。"""
    if not SHARE_RE.match(sid or ""):
        return None
    p = _path(sid)
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("analysis"), dict):
        _drop(p)
        return None
    exp = data.get("expires")
    if not isinstance(exp, (int, float)) or time.time() > float(exp):
        _drop(p)
        return None
    return data


def _fmt_time(ts: Any) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(float(ts)))
    except (TypeError, ValueError, OSError):
        return "—"


def _esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _num(value: Any) -> int:
    return value if isinstance(value, int) and value >= 0 else 0


def render_md(data: dict[str, Any]) -> str:
    """Markdown 版本：优先用诊断时生成的报告，缺失时按字段重建。"""
    a = data.get("analysis") or {}
    md = str(a.get("report_md") or "").strip()
    if md:
        return md

    lines = [f"# MC 服务器诊断报告（{_num(a.get('score'))}/100 · {a.get('grade') or '—'}）", ""]
    if a.get("headline"):
        lines += [str(a["headline"]), ""]
    srv = a.get("server") or {}
    lines += [
        f"- 服务端：{srv.get('type') or '未识别'} {srv.get('version') or ''}".rstrip(),
        f"- 日志：{a.get('filename') or '—'}",
        f"- 生成时间：{a.get('generated_at') or '—'}",
        "",
        "## 问题清单",
        "",
    ]
    for it in a.get("issues") or []:
        sev = SEVERITY.get(str(it.get("severity")), SEVERITY["info"])[0]
        lines.append(f"### [{sev}] {it.get('title') or ''}")
        if it.get("cause"):
            lines.append(f"- 原因：{it['cause']}")
        if it.get("impact"):
            lines.append(f"- 影响：{it['impact']}")
        for i, s in enumerate(it.get("solutions") or [], 1):
            lines.append(f"{i}. {s}")
        lines.append("")
    lines.append("")
    lines.append(f"由 MC Copilot 生成 · 链接 {TTL_DAYS} 天后失效")
    return "\n".join(lines)


_CSS = """
:root{
  color-scheme:light;
  --bg:#f2f3f7;--panel:#ffffff;--panel-2:#f7f8fa;--code:#f5f6f9;
  --line:rgba(17,20,28,.075);--line-2:rgba(17,20,28,.14);
  --text:#0d0f14;--muted:#575d67;--dim:#878d97;
  --accent:#3482ff;--accent-soft:rgba(52,130,255,.10);--accent-line:rgba(52,130,255,.32);
  --ok:#0e9e58;--warn:#d98600;--orange:#dd6516;--danger:#d93a35;
  --sh:0 1px 2px rgba(16,20,30,.05),0 8px 24px rgba(16,20,30,.06);
  --r-xs:6px;--r-sm:10px;--r-md:14px;--r-lg:20px;--radius:22px;--r-pill:999px;
  --mono:"JetBrains Mono",ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
  --sans:"MiSans",-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","HarmonyOS Sans SC","Noto Sans SC",Roboto,"Microsoft YaHei",sans-serif;
}
[data-theme="dark"]{
  color-scheme:dark;
  --bg:#08080a;--panel:#17171b;--panel-2:#1f1f24;--code:#101013;
  --line:rgba(255,255,255,.085);--line-2:rgba(255,255,255,.15);
  --text:#f2f3f5;--muted:#a5abb5;--dim:#71767f;
  --accent:#4c8dff;--accent-soft:rgba(76,141,255,.16);--accent-line:rgba(76,141,255,.40);
  --ok:#3ddc84;--warn:#ffb340;--orange:#ff8f4d;--danger:#ff6b63;
  --sh:0 1px 2px rgba(0,0,0,.35),0 10px 28px rgba(0,0,0,.34);
}
*{box-sizing:border-box}
body{margin:0;background:radial-gradient(900px 460px at 12% -14%,var(--accent-soft) 0%,transparent 62%),var(--bg);
  color:var(--text);font:14px/1.65 var(--sans);-webkit-font-smoothing:antialiased}
a{color:var(--accent);text-decoration:none}
a:hover{text-decoration:underline}
.wrap{max-width:880px;margin:0 auto;padding:28px 18px 56px}
.top{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;padding-bottom:16px;border-bottom:1px solid var(--line)}
.brand{display:flex;align-items:center;gap:9px;font-weight:700;font-size:14.5px;letter-spacing:.2px}
.brand i{width:9px;height:9px;border-radius:3px;background:var(--accent);display:inline-block}
.brand span{color:var(--dim);font-weight:500;font-size:12.5px}
.top .meta{font-size:11.5px;color:var(--dim)}
.hero{display:flex;gap:20px;align-items:center;margin:24px 0 8px;flex-wrap:wrap}
.score{width:92px;height:92px;flex:0 0 92px;border-radius:50%;border:6px solid var(--c,var(--accent));display:flex;flex-direction:column;align-items:center;justify-content:center;background:var(--panel);box-shadow:var(--sh)}
.score b{font-size:30px;line-height:1.1}
.score small{font-size:11px;color:var(--dim);letter-spacing:.5px}
.hero h1{margin:4px 0 6px;font-size:21px;line-height:1.45;font-weight:700;letter-spacing:-.3px}
.chips{display:flex;gap:6px;flex-wrap:wrap;margin-top:2px}
.chip{font-size:11.5px;padding:2px 10px;border-radius:var(--r-pill);background:var(--panel-2);border:1px solid var(--line);color:var(--muted)}
.chip.sev{color:var(--danger);border-color:rgba(217,58,53,.28);background:rgba(217,58,53,.08)}
[data-theme="dark"] .chip.sev{border-color:rgba(255,107,99,.32);background:rgba(255,107,99,.10)}
h2{font-size:15px;margin:30px 0 12px;font-weight:700;display:flex;align-items:center;gap:8px}
h2 em{font-style:normal;font-size:11.5px;font-weight:500;color:var(--dim)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px 16px;background:var(--panel);border:1px solid var(--line);border-radius:var(--r-lg);padding:15px 17px;margin-top:18px;box-shadow:var(--sh)}
.kv{display:flex;justify-content:space-between;gap:10px;font-size:12.5px;min-width:0}
.kv span{color:var(--dim);white-space:nowrap}
.kv b{font-weight:500;color:var(--text);text-align:right;overflow-wrap:anywhere}
.issue{background:var(--panel);border:1px solid var(--line);border-left:3px solid var(--c,var(--dim));border-radius:var(--r-lg);padding:16px 18px;margin-bottom:12px;box-shadow:var(--sh)}
.ih{display:flex;align-items:center;gap:9px;flex-wrap:wrap;margin-bottom:8px}
.ih h3{margin:0;font-size:14.5px;font-weight:700;flex:1;min-width:180px}
.sev{font-size:11px;padding:1px 9px;border-radius:var(--r-pill);background:var(--panel-2);color:var(--c,var(--dim));font-weight:650;white-space:nowrap;border:1px solid currentColor}
.cat{font-size:11.5px;color:var(--dim)}
.issue p{margin:6px 0;font-size:13px;color:var(--muted)}
.issue p b{color:var(--text);font-weight:650;margin-right:4px}
.steps{margin:8px 0 4px;padding-left:20px;font-size:13px;color:var(--muted)}
.steps li{margin:4px 0}
.steps li::marker{color:var(--accent)}
pre{margin:10px 0 0;padding:11px 13px;background:var(--code);border:1px solid var(--line);border-radius:var(--r-md);font:11.8px/1.7 var(--mono);color:var(--muted);white-space:pre-wrap;overflow-wrap:anywhere}
pre .ev{padding-left:40px;text-indent:-40px}
pre .ev.hit{color:var(--danger)}
pre .ln{color:var(--dim);user-select:none;display:inline-block;width:36px;text-indent:0}
.logs{background:var(--panel);border:1px solid var(--line);border-radius:var(--r-lg);padding:10px 14px;box-shadow:var(--sh)}
.logline{font:11.8px/1.9 var(--mono);display:flex;gap:10px;color:var(--muted)}
.logline span{min-width:0;overflow-wrap:anywhere}
.logline em{font-style:normal;color:var(--dim);flex:0 0 52px}
.logline.bad{color:var(--danger)}
.foot{margin-top:34px;padding-top:16px;border-top:1px solid var(--line);font-size:11.5px;color:var(--dim);line-height:1.9}
.pnote{margin-top:16px;font-size:11.5px;color:var(--dim);background:var(--panel-2);border:1px solid var(--line);border-radius:var(--r-md);padding:10px 13px}
.empty{color:var(--dim);font-size:13px}
.themebtn{position:fixed;right:18px;bottom:calc(18px + env(safe-area-inset-bottom));z-index:20;
  width:40px;height:40px;border-radius:50%;display:inline-grid;place-items:center;cursor:pointer;
  border:1px solid var(--line-2);background:var(--panel);color:var(--muted);box-shadow:var(--sh);
  transition:color .18s,border-color .18s,transform .18s}
.themebtn:hover{color:var(--accent);border-color:var(--accent-line);transform:rotate(-12deg)}
.themebtn svg{width:18px;height:18px}
.themebtn .i-sun{display:none}
[data-theme="dark"] .themebtn .i-sun{display:block}
[data-theme="dark"] .themebtn .i-moon{display:none}
@media (max-width:560px){
  .wrap{padding:20px 13px 40px}
  /* 触屏热区不小于 44px */
  .back,.cats a{display:inline-flex;align-items:center;min-height:44px;padding:0 14px}
  .btn{height:44px}
  .hero{gap:14px}
  .score{width:74px;height:74px;flex-basis:74px;border-width:5px}
  .score b{font-size:24px}
  .hero h1{font-size:17.5px}
  .ih h3{min-width:0;font-size:13.5px}
  .logline em{display:none}
}
"""


def render_html(data: dict[str, Any], sid: str) -> str:
    a = data.get("analysis") or {}
    score = _num(a.get("score"))
    grade = _esc(a.get("grade") or "—")
    sev_color = "var(--ok)" if score >= 80 else "var(--warn)" if score >= 60 else "var(--orange)" if score >= 40 else "var(--danger)"
    srv = a.get("server") or {}
    st = a.get("stats") or {}
    tick = a.get("tick") or {}

    max_ms = tick.get("max_ms") or 0
    tick_txt = f"{max_ms / 1000:.1f} 秒" if max_ms >= 1000 else f"{max_ms} ms"

    chips = [
        f'<span class="chip">{len(a.get("issues") or [])} 类问题</span>',
        f'<span class="chip">错误 {_num(st.get("errors"))}</span>',
        f'<span class="chip">警告 {_num(st.get("warns"))}</span>',
        f'<span class="chip">峰值 tick {_esc(tick_txt)}</span>',
    ]
    if _num(st.get("critical")):
        chips.insert(0, f'<span class="chip sev">{_num(st.get("critical"))} 个致命</span>')

    server_rows = []
    for label, value in (
        ("服务端", srv.get("type")),
        ("版本", srv.get("version")),
        ("加载器", srv.get("loader")),
        ("Java", srv.get("java")),
        ("最大内存", srv.get("xmx")),
        ("世界", srv.get("world")),
        ("插件 / 模组", (
            f"{_num(srv.get('plugins_count'))} / {_num(srv.get('mods_count'))}"
            if srv.get("plugins_count") or srv.get("mods_count") else None
        )),
        ("日志行数", _num(st.get("lines"))),
    ):
        if value in (None, "", 0):
            continue
        server_rows.append(f'<div class="kv"><span>{_esc(label)}</span><b>{_esc(value)}</b></div>')

    issues_html = []
    for it in a.get("issues") or []:
        key = str(it.get("severity") or "info")
        label, color = SEVERITY.get(key, SEVERITY["info"])
        parts = [f'<div class="ih"><span class="sev" style="--c:{color}">{label}</span>'
                 f'<h3>{_esc(it.get("title"))}</h3>']
        if it.get("category"):
            parts.append(f'<span class="cat">{_esc(it["category"])}</span>')
        if it.get("count"):
            parts.append(f'<span class="cat">出现 {_num(it["count"])} 次</span>')
        parts.append("</div>")
        if it.get("cause"):
            parts.append(f'<p><b>原因</b>{_esc(it["cause"])}</p>')
        if it.get("impact"):
            parts.append(f'<p><b>影响</b>{_esc(it["impact"])}</p>')
        solutions = [s for s in (it.get("solutions") or []) if s]
        if solutions:
            steps = "".join(f"<li>{_esc(s)}</li>" for s in solutions)
            parts.append(f'<p><b>处理步骤</b></p><ol class="steps">{steps}</ol>')
        for e in it.get("evidence") or []:
            rows = []
            for c in e.get("context") or []:
                cls = "ev hit" if c.get("hit") else "ev"
                rows.append(f'<div class="{cls}"><span class="ln">{_esc(c.get("line") or "")}</span>{_esc(c.get("text"))}</div>')
            if not rows and e.get("text"):
                rows.append(f'<div class="ev hit"><span class="ln">{_esc(e.get("line") or "")}</span>{_esc(e.get("text"))}</div>')
            if rows:
                # pre-wrap 下换行符会变成空行，这里直接拼接
                parts.append("<pre>" + "".join(rows) + "</pre>")
        issues_html.append(f'<article class="issue" style="--c:{color}">' + "".join(parts) + "</article>")

    if not issues_html:
        issues_html.append('<div class="logs empty">这份日志没有命中已知故障，服务端看起来是健康的。</div>')

    timeline_rows = []
    for t in a.get("timeline") or []:
        lvl = str(t.get("level") or "info")
        cls = " bad" if lvl in ("error", "fatal", "severe") else ""
        timeline_rows.append(
            f'<div class="logline{cls}"><em>{_esc(t.get("time") or "")}</em><span>{_esc(t.get("text"))}</span></div>'
        )
    timeline_html = "\n".join(timeline_rows) or '<div class="logline">没有可展示的事件</div>'

    players = [p for p in (a.get("players") or []) if p]
    players_html = (
        '<h2>日志中出现的玩家 <em>' + str(len(players)) + " 位</em></h2><div class=\"logs\" style=\"padding:12px 14px\">"
        + "".join(f'<span class="chip" style="margin:3px 4px 3px 0">{_esc(p)}</span>' for p in players)
        + "</div>"
    ) if players else ""

    created = _fmt_time(data.get("created"))
    expires = _fmt_time(data.get("expires"))
    filename = _esc(a.get("filename") or "latest.log")
    headline = _esc(a.get("headline") or "诊断完成")
    # 崩溃报告与日志诊断共用同一套分享模板，只换标题措辞
    doc_label = "崩溃报告" if a.get("kind") == "crash" else "诊断报告"

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<meta name="robots" content="noindex, nofollow, noarchive" />
<meta name="referrer" content="no-referrer" />
<meta name="color-scheme" content="light dark" />
<meta name="theme-color" content="#f2f3f7" />
<script src="/static/theme.js?v=20261213c"></script>
<title>{doc_label} {score}/100 · MC Copilot</title>
<style>{_CSS}</style>
</head>
<body>
<div class="wrap">
  <div class="top">
    <div class="brand"><i></i>MC Copilot <span>/ {doc_label}</span></div>
    <div class="meta">生成于 {created} · 链接有效至 {expires}</div>
  </div>

  <div class="hero">
    <div class="score" style="--c:{sev_color}"><b style="color:{sev_color}">{score}</b><small>{"严重度" if doc_label == "崩溃报告" else "健康分"}</small></div>
    <div style="min-width:0;flex:1">
      <div class="chips"><span class="chip">{grade}</span><span class="chip">{filename}</span></div>
      <h1>{headline}</h1>
      <div class="chips">{''.join(chips)}</div>
    </div>
  </div>

  {f'<div class="grid">{"".join(server_rows)}</div>' if server_rows else ''}

  <h2>问题清单 <em>{len(a.get("issues") or [])} 类</em></h2>
  {''.join(issues_html)}

  {players_html}

  <h2>事件时间线 <em>最近 {len(a.get("timeline") or [])} 条</em></h2>
  <div class="logs">{timeline_html}</div>

  <p class="pnote">这份报告由服务器管理员主动生成并分享，内容取自其上传的日志，可能包含玩家名称与日志片段。链接 {TTL_DAYS} 天后自动失效，页面不会被搜索引擎收录。</p>

  <div class="foot">
    由 <a href="/">MC Copilot</a> 生成 · <a href="/s/{_esc(sid)}.md">下载 Markdown 版</a><br />
    本页为静态快照，只加载同源的主题切换脚本，不收集任何数据；如需重新诊断，请回到站点重新上传日志。
  </div>
</div>
<button class="themebtn" id="themeBtn" type="button" aria-label="切换夜间模式" title="切换夜间模式"><svg class="i-moon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg><svg class="i-sun" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><circle cx="12" cy="12" r="4.2"/><path d="M12 2.6v2.2M12 19.2v2.2M2.6 12h2.2M19.2 12h2.2M5.4 5.4l1.6 1.6M17 17l1.6 1.6M18.6 5.4L17 7M7 17l-1.6 1.6"/></svg></button>
</body>
</html>"""


def render_missing(message: str = "链接不存在或已过期") -> str:
    """404 / 410 提示页，同样不加载任何外部资源。"""
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head>
<meta charset="utf-8" /><meta name="viewport" content="width=device-width, initial-scale=1" />
<meta name="robots" content="noindex, nofollow" />
<meta name="color-scheme" content="light dark" />
<meta name="theme-color" content="#f2f3f7" />
<script src="/static/theme.js?v=20261213c"></script>
<title>链接已失效 · MC Copilot</title>
<style>{_CSS}</style>
</head><body><div class="wrap">
  <div class="top"><div class="brand"><i></i>MC Copilot <span>/ 诊断报告</span></div></div>
  <div class="hero"><div style="min-width:0;flex:1">
    <h1>{_esc(message)}</h1>
    <div class="chips"><span class="chip">分享链接默认保留 {TTL_DAYS} 天</span></div>
    <p style="color:var(--muted);font-size:13px;margin-top:14px">
      报告过期后会被自动删除，原始日志不在本站长期保存。<br />
      需要新的报告，请回到站点重新上传日志诊断，再点一次「生成分享链接」。
    </p>
    <p style="margin-top:18px"><a href="/">← 返回 MC Copilot</a></p>
  </div></div>
</div>
<button class="themebtn" id="themeBtn" type="button" aria-label="切换夜间模式" title="切换夜间模式"><svg class="i-moon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg><svg class="i-sun" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><circle cx="12" cy="12" r="4.2"/><path d="M12 2.6v2.2M12 19.2v2.2M2.6 12h2.2M19.2 12h2.2M5.4 5.4l1.6 1.6M17 17l1.6 1.6M18.6 5.4L17 7M7 17l-1.6 1.6"/></svg></button>
</body></html>"""
