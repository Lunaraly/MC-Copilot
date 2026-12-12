"""报错速查库：把诊断规则渲染成可被搜索引擎收录的静态页面。

规则本身已经写了标题、原因、影响、修复步骤，这里只负责排版，
不新增一份需要同步维护的文案。页面零脚本、服务端渲染，
分享到聊天软件或被爬虫抓取都能直接打开。
"""

from __future__ import annotations

import html
import json
import re
from typing import Any

import diagnostics
import error_samples

SEVERITY_LABEL = {"critical": "致命", "high": "严重", "medium": "中等", "low": "轻微", "info": "提示"}
SEVERITY_COLOR = {
    "critical": "#f87171",
    "high": "#fb923c",
    "medium": "#fbbf24",
    "low": "#7dd3fc",
    "info": "#8ea79b",
}

# 分类展示顺序：先讲结果（崩溃/卡顿），再讲原因（模组/环境）
CATEGORY_ORDER = [
    "崩溃", "性能", "内存", "世界存档", "世界", "模组", "插件", "插件/模组",
    "网络", "环境", "配置", "代码异常", "玩家", "系统",
]


def _jsonld(obj: dict[str, Any]) -> str:
    """JSON-LD 必须输出合法 JSON，不能做 HTML 实体转义。"""
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return f'<script type="application/ld+json">{raw}</script>'


def _esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


_MARK_MAX = 60  # 单次高亮最长字符数，防止某个贪婪正则把整行刷成黄色


def _highlight(text: str, patterns: list[Any]) -> str:
    """按规则正则给日志片段打高亮。

    只处理命中区间，逐段转义，避免把日志里的尖括号当成标签；
    区间重叠时合并，否则会嵌套出破碎的 <mark>。
    """
    out: list[str] = []
    for line in text.split("\n"):
        spans: list[tuple[int, int]] = []
        for pat in patterns or []:
            try:
                for m in pat.finditer(line):
                    if m.end() > m.start() and m.end() - m.start() <= _MARK_MAX:
                        spans.append((m.start(), m.end()))
            except (re.error, AttributeError):
                continue
        if not spans:
            out.append(_esc(line))
            continue
        spans.sort()
        merged: list[list[int]] = [list(spans[0])]
        for start, end in spans[1:]:
            if start <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        buf: list[str] = []
        pos = 0
        for start, end in merged:
            buf.append(_esc(line[pos:start]))
            buf.append(f"<mark>{_esc(line[start:end])}</mark>")
            pos = end
        buf.append(_esc(line[pos:]))
        out.append("".join(buf))
    return "\n".join(out)


def _snip_preview(rule: dict[str, Any]) -> str:
    """卡片上的一行片段：去掉时间戳与线程前缀，只留最容易认的那段。"""
    snip = error_samples.get(rule.get("id") or "")
    if not snip:
        return ""
    first = ""
    for line in snip.split("\n"):
        cleaned = re.sub(r"^\[[^\]]*\]\s*(\[[^\]]*\]\s*)*:?\s*", "", line).strip()
        # 跳过纯分隔线和过短的行，它们认不出是哪条报错
        if len(cleaned) < 16 or not re.search(r"[A-Za-z\u4e00-\u9fff]", cleaned):
            continue
        first = cleaned
        break
    if not first:
        return ""
    if len(first) > 56:
        first = first[:56].rstrip() + "…"
    return f'<code class="snip">{_esc(first)}</code>'


def _rules() -> list[dict[str, Any]]:
    return [r for r in diagnostics.RULES if r.get("id")]


def _groups() -> list[tuple[str, list[dict[str, Any]]]]:
    buckets: dict[str, list[dict[str, Any]]] = {}
    for rule in _rules():
        buckets.setdefault(rule.get("category") or "其他", []).append(rule)
    ordered: list[tuple[str, list[dict[str, Any]]]] = []
    for cat in CATEGORY_ORDER:
        if cat in buckets:
            ordered.append((cat, buckets.pop(cat)))
    ordered.extend(sorted(buckets.items()))
    return ordered


_CSS = """
:root{
  --bg:#070c0a;--panel:#0f1714;--panel-2:#131e19;--line:#1e2c25;--line-2:#2a3d33;
  --text:#e9f3ed;--muted:#9cb4a7;--dim:#7d9387;--green:#4ade80;
  --mono:"JetBrains Mono",ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
  --sans:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","HarmonyOS Sans SC","MiSans","Noto Sans SC",Roboto,sans-serif;
}
*{box-sizing:border-box}
body{margin:0;background:radial-gradient(1200px 600px at 20% -10%,#0f2018 0%,transparent 60%),var(--bg);
  color:var(--text);font-family:var(--sans);font-size:15px;line-height:1.65;-webkit-font-smoothing:antialiased}
a{color:inherit;text-decoration:none}
.wrap{max-width:1080px;margin:0 auto;padding:28px 20px 80px}
.top{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:34px}
.brand{display:flex;align-items:center;gap:9px;font-weight:640;font-size:14px;letter-spacing:.2px}
.brand i{width:9px;height:9px;border-radius:50%;background:var(--green);box-shadow:0 0 12px rgba(74,222,128,.7)}
.brand span{color:var(--dim);font-weight:400}
.back{font-size:12.5px;color:var(--muted);border:1px solid var(--line);padding:7px 12px;border-radius:9px}
.back:hover{border-color:var(--line-2);color:var(--text)}
h1{font-size:clamp(23px,4vw,32px);line-height:1.25;margin:0 0 10px;letter-spacing:-.3px}
.lead{color:var(--muted);font-size:14px;margin:0 0 26px;max-width:760px}
.cats{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:30px}
.cats a{font-size:12.5px;color:#a9c3b6;border:1px solid var(--line);border-radius:99px;padding:6px 12px}
.cats a:hover{border-color:rgba(74,222,128,.45);color:var(--green)}
.group{margin-bottom:34px}
.group h2{font-size:15px;margin:0 0 12px;color:#cfe4d8;display:flex;align-items:center;gap:8px}
.group h2 em{font-style:normal;font-size:11.5px;color:var(--dim);font-weight:400}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:10px;align-items:stretch}
.card{display:flex;flex-direction:column;height:100%;background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px 15px;transition:border-color .16s,transform .16s}
.card:hover{border-color:var(--line-2);transform:translateY(-1px)}
.card .row{display:flex;align-items:center;gap:8px;margin-bottom:7px;flex-wrap:wrap}
.sev{font-size:10.5px;padding:1px 7px;border-radius:99px;border:1px solid currentColor;line-height:1.7}
.card h3{font-size:13.8px;margin:0 0 6px;line-height:1.5;font-weight:600;color:#e4efe8}
.card p{margin:0;font-size:12.4px;color:var(--dim);display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.detail{background:var(--panel);border:1px solid var(--line);border-radius:16px;padding:26px 26px 22px}
.meta{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:14px}
.meta span{font-size:11.5px;color:var(--dim);border:1px solid var(--line);border-radius:99px;padding:3px 10px}
.block{margin-top:22px}
.block h2{font-size:13px;letter-spacing:.06em;text-transform:uppercase;color:#8ea79b;margin:0 0 8px;font-weight:600}
.block p{margin:0;color:#c9d8d0;font-size:14px}
.steps{margin:0;padding-left:20px;color:#c9d8d0;font-size:14px}
.steps li{margin:7px 0;padding-left:2px}
.logblock{margin:10px 0 0;padding:14px 16px;background:#060d0a;border:1px solid var(--line);border-radius:10px;
  font-family:var(--mono);font-size:12.2px;line-height:1.9;color:#b9d0c3;overflow-x:auto;tab-size:4;white-space:pre}
.logblock mark{background:rgba(251,191,36,.16);color:#fbd38d;border-radius:3px;padding:1px 2px;
  box-shadow:inset 0 -1px 0 rgba(251,191,36,.4)}
.hint{margin:8px 0 0;font-size:12px;color:var(--dim)}
.swipe{display:none}
.card .snip{display:block;margin:0 0 8px;font-family:var(--mono);font-size:11.2px;color:#8fb8a3;
  background:rgba(255,255,255,.025);border-left:2px solid rgba(74,222,128,.3);padding:4px 8px;
  border-radius:0 5px 5px 0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tags{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}
.tags span{font-size:11.5px;color:#a9c3b6;background:rgba(74,222,128,.07);border-radius:6px;padding:2px 8px}
.cta{margin-top:26px;display:flex;gap:10px;flex-wrap:wrap}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:7px;height:42px;padding:0 18px;border-radius:10px;
  font-size:13.5px;font-weight:600;border:1px solid transparent;background:var(--green);color:#04120a}
.btn.ghost{background:transparent;border-color:var(--line-2);color:#cfe4d8}
.btn:hover{filter:brightness(1.06)}
.related{margin-top:32px}
.related h2{font-size:14px;margin:0 0 12px;color:#cfe4d8}
.related .cards{grid-template-columns:repeat(auto-fill,minmax(240px,1fr))}
.foot{margin-top:44px;padding-top:18px;border-top:1px solid var(--line);color:var(--dim);font-size:12px;display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap}
@media(max-width:560px){
  .wrap{padding:20px 14px 64px}
  .detail{padding:20px 16px}
  .cards{grid-template-columns:1fr}
  .brand span{display:none}
  /* 代码块保持原样横向滚动：换行会把 at 挤成孤行、丢掉堆栈层次 */
  .logblock{font-size:11.6px;-webkit-overflow-scrolling:touch}
  .swipe{display:inline}
}
"""


def _page(title: str, desc: str, body: str, canonical: str, jsonld: str = "") -> str:
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{_esc(title)}</title>
<meta name="description" content="{_esc(desc)}" />
<meta name="robots" content="index, follow" />
<link rel="canonical" href="{_esc(canonical)}" />
<meta property="og:type" content="article" />
<meta property="og:title" content="{_esc(title)}" />
<meta property="og:description" content="{_esc(desc)}" />
<meta property="og:url" content="{_esc(canonical)}" />
<meta name="color-scheme" content="dark" />
<style>{_CSS}</style>
{jsonld}
</head>
<body>
<div class="wrap">
{body}
<div class="foot"><span>MC Copilot · 我的世界服务器 AI 运维管家</span><a href="/">返回工具首页</a></div>
</div>
</body>
</html>"""


def _card(rule: dict[str, Any]) -> str:
    sev = rule.get("severity") or "info"
    return f"""<a class="card" href="/errors/{_esc(rule['id'])}">
  <div class="row"><span class="sev" style="color:{SEVERITY_COLOR.get(sev, '#8ea79b')}">{SEVERITY_LABEL.get(sev, '提示')}</span></div>
  <h3>{_esc(rule.get('title'))}</h3>
  {_snip_preview(rule)}
  <p>{_esc(rule.get('cause'))}</p>
</a>"""


def render_index(base_url: str) -> str:
    groups = _groups()
    total = sum(len(items) for _, items in groups)

    nav = "".join(
        f'<a href="#cat-{_esc(cat)}">{_esc(cat)} <span style="opacity:.55">{len(items)}</span></a>'
        for cat, items in groups
    )
    sections = []
    for cat, items in groups:
        cards = "".join(_card(r) for r in items)
        sections.append(
            f'<section class="group" id="cat-{_esc(cat)}"><h2>{_esc(cat)} <em>{len(items)} 条</em></h2>'
            f'<div class="cards">{cards}</div></section>'
        )

    body = f"""
<div class="top">
  <div class="brand"><i></i>MC Copilot <span>/ 报错速查</span></div>
  <a class="back" href="/">打开诊断工具</a>
</div>
<h1>Minecraft 服务端报错速查</h1>
<p class="lead">{total} 条常见故障，按分类整理。每条都写明<strong style="color:#cfe4d8">原因、影响和修复步骤</strong>，
    可以直接对照日志搜索，也可以上传 <code style="font-family:var(--mono);font-size:13px">latest.log</code> 让引擎自动定位。</p>
<div class="cats">{nav}</div>
{"".join(sections)}
<div class="cta">
  <a class="btn" href="/#logs">上传日志自动诊断</a>
  <a class="btn ghost" href="/#chat">问 AI 助手</a>
</div>
"""
    title = "Minecraft 服务端报错速查 · 崩溃、卡顿、模组冲突排查"
    desc = f"我的世界服务端 {total} 条常见报错与故障速查：内存溢出、Watchdog、模组冲突、端口占用、区块损坏等，含原因与修复步骤。"
    jsonld = _jsonld({
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": "Minecraft 服务端报错速查",
        "description": desc,
        "url": f"{base_url}/errors",
    })
    return _page(title, desc, body, f"{base_url}/errors", jsonld)


def _related(rule: dict[str, Any], limit: int = 4) -> list[dict[str, Any]]:
    cat = rule.get("category")
    same = [r for r in _rules() if r.get("category") == cat and r["id"] != rule["id"]]
    others = [r for r in _rules() if r.get("category") != cat and r["id"] != rule["id"]]
    return (same + others)[:limit]


def get_rule(rule_id: str) -> dict[str, Any] | None:
    for rule in _rules():
        if rule["id"] == rule_id:
            return rule
    return None


def render_detail(rule: dict[str, Any], base_url: str) -> str:
    sev = rule.get("severity") or "info"
    steps = "".join(f"<li>{_esc(s)}</li>" for s in (rule.get("solutions") or []))
    tags = "".join(f"<span>{_esc(t)}</span>" for t in (rule.get("tags") or []))
    docs = rule.get("docs")
    docs_html = (
        f'<div class="block"><h2>参考文档</h2><p><a href="{_esc(docs)}" rel="noopener nofollow" '
        f'style="color:#7dd3fc;word-break:break-all">{_esc(docs)}</a></p></div>'
        if docs else ""
    )
    related = "".join(_card(r) for r in _related(rule))

    # 日志里的 tab 缩进在窄屏上会把 "at" 单独挤成一行，统一换成两个空格
    snip = (error_samples.get(rule.get("id") or "") or "").replace("\t", "  ")
    snip_html = ""
    if snip:
        snip_html = (
            '<div class="block"><h2>日志原文</h2>'
            f'<pre class="logblock">{_highlight(snip, rule.get("patterns") or [])}</pre>'
            '<p class="hint">在日志里搜一下高亮的部分，能确认是不是这条报错。'
            '<span class="swipe">手机上可左右滑动查看完整行。</span></p></div>'
        )

    body = f"""
<div class="top">
  <div class="brand"><i></i>MC Copilot <span>/ 报错速查</span></div>
  <a class="back" href="/errors">返回速查目录</a>
</div>
<article class="detail">
  <div class="meta">
    <span style="color:{SEVERITY_COLOR.get(sev, '#8ea79b')};border-color:currentColor">{SEVERITY_LABEL.get(sev, '提示')}</span>
    <span>{_esc(rule.get('category') or '其他')}</span>
    <span>{len(rule.get('solutions') or [])} 步修复</span>
  </div>
  <h1>{_esc(rule.get('title'))}</h1>
  {snip_html}
  <div class="block"><h2>原因</h2><p>{_esc(rule.get('cause'))}</p></div>
  <div class="block"><h2>影响</h2><p>{_esc(rule.get('impact'))}</p></div>
  <div class="block"><h2>修复步骤</h2><ol class="steps">{steps}</ol></div>
  {f'<div class="block"><h2>关键词</h2><div class="tags">{tags}</div></div>' if tags else ''}
  {docs_html}
  <div class="cta">
    <a class="btn" href="/#logs">上传日志自动诊断</a>
    <a class="btn ghost" href="/#chat">问 AI 助手</a>
  </div>
</article>
<section class="related"><h2>相关报错</h2><div class="cards">{related}</div></section>
"""
    title = f"{rule.get('title')} · MC 服务端报错速查"
    desc = re.sub(r"\s+", " ", str(rule.get("cause") or ""))[:120]
    jsonld = _jsonld({
        "@context": "https://schema.org",
        "@type": "HowTo",
        "name": rule.get("title"),
        "description": desc,
        "url": f"{base_url}/errors/{rule['id']}",
        "step": [
            {"@type": "HowToStep", "text": s}
            for s in (rule.get("solutions") or [])[:6]
        ],
    })
    return _page(title, desc, body, f"{base_url}/errors/{rule['id']}", jsonld)


def render_missing(base_url: str) -> str:
    body = """
<div class="top"><div class="brand"><i></i>MC Copilot <span>/ 报错速查</span></div></div>
<h1>这条报错不在索引里</h1>
<p class="lead">链接可能拼写有误，或该条目已被合并。可以回到目录按分类查找，也可以直接上传日志自动诊断。</p>
<div class="cta"><a class="btn" href="/errors">打开速查目录</a><a class="btn ghost" href="/">返回首页</a></div>
"""
    return _page("条目不存在 · MC 服务端报错速查", "该报错条目不存在", body, f"{base_url}/errors")


def render_sitemap(base_url: str) -> str:
    """把速查库全部条目提交给搜索引擎，静态页没有分页，一次列完。"""
    urls = [f"{base_url}/", f"{base_url}/errors"]
    urls += [f"{base_url}/errors/{r['id']}" for r in _rules()]
    body = "".join(f"<url><loc>{html.escape(u)}</loc></url>" for u in urls)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{body}</urlset>"
    )


def render_robots(base_url: str) -> str:
    return "\n".join([
        "User-agent: *",
        "Allow: /",
        "Disallow: /admin",
        "Disallow: /api/admin",
        "Disallow: /s/",
        f"Sitemap: {base_url}/sitemap.xml",
        "",
    ])
