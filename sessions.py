"""访客会话追踪（仅进程内存，不落盘）。

后台「会话管理」用来巡查违规使用：按 IP 聚合最近的公开访问与操作，
保留最近若干条操作明细（如提问摘要、反馈摘要、拦截状态），供管理员判断是否封禁。

设计取舍：
- 只在内存里保留约 24 小时，服务重启即清空，不写磁盘，避免长期留存访客内容；
- 只跟踪前台公开页面与公开接口，后台 / 静态资源 / 健康检查一律不记；
- 每个 IP 最多保留最近 12 条操作明细，单个字段截断到 100 字，防止内存被刷爆。
"""
from __future__ import annotations

import hashlib
import re
import threading
import time
from typing import Any

import bans

MAX_AGE = 24 * 3600  # 会话保留时长（秒）
ACTIVE_WINDOW = 10 * 60  # 「活跃」判定窗口（秒）
MAX_SESSIONS = 1500
MAX_EVENTS = 12
CLEAN_INTERVAL = 60

# 只跟踪这些路径；键为路径，值为 (计数键, 展示名)
TRACKED: dict[str, tuple[str, str]] = {
    "/": ("page", "访问首页"),
    "/api/chat": ("chat", "AI 对话"),
    "/api/analyze": ("diag", "日志诊断"),
    "/api/feedback": ("feedback", "提交反馈"),
    "/api/ping": ("ping", "服务器探测"),
    "/api/config/check": ("cfg", "配置体检"),
    "/api/spark": ("spark", "Spark 分析"),
    "/api/share": ("share", "生成分享"),
    "/api/kb": ("kb", "知识库查询"),
    "/api/captcha/issue": ("cap_issue", "获取验证码"),
    "/api/captcha/check": ("cap_check", "验证码校验"),
}

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_LOCK = threading.RLock()
_sessions: dict[str, dict[str, Any]] = {}
_last_prune = 0.0


def _clean(text: Any, limit: int = 100) -> str:
    s = _CTRL_RE.sub(" ", str(text or ""))
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit]


def cid_hash(client: Any) -> str:
    """访客浏览器随机串的哈希前缀，与统计里的访客标识含义一致。"""
    s = str(client or "").strip()
    if not s:
        return ""
    return hashlib.sha256(("mc-sess:" + s).encode("utf-8")).hexdigest()[:8]


def _ua_info(ua: Any) -> str:
    s = str(ua or "").lower()
    if not s:
        return "未知终端"
    if "ipad" in s or "tablet" in s or ("android" in s and "mobile" not in s):
        device = "平板"
    elif any(k in s for k in ("iphone", "android", "mobile", "micromessenger", "harmony")):
        device = "手机"
    else:
        device = "桌面"
    if "micromessenger" in s:
        browser = "微信"
    elif "edg" in s:
        browser = "Edge"
    elif "opr" in s:
        browser = "Opera"
    elif "firefox" in s:
        browser = "Firefox"
    elif "chrome" in s:
        browser = "Chrome"
    elif "safari" in s:
        browser = "Safari"
    elif any(k in s for k in ("curl", "python", "wget", "httpie", "go-http", "e2e")):
        browser = "脚本"
    else:
        browser = "其他"
    return f"{device} · {browser}"


def is_tracked(method: str, path: str) -> bool:
    if method not in ("GET", "POST"):
        return False
    return path in TRACKED


def begin(ip: str, path: str, cid: str = "", ua: str = "") -> dict[str, Any] | None:
    """请求进入时登记一条待完成事件；不跟踪的路径返回 None。"""
    meta = TRACKED.get(path)
    # 与封禁名单保持同样的 IP 规范化形式（IPv6 压缩、小写），否则同地址的不同写法
    # 会被拆成两条会话，也匹配不上封禁记录
    ip = bans.normalize(ip) or str(ip or "").strip()
    if not meta or not ip:
        return None
    code, label = meta
    return {
        "ip": ip,
        "code": code,
        "label": label,
        "t": time.time(),
        "cid": cid_hash(cid),
        "ua": _ua_info(ua),
        "detail": "",
        "flag": "",
        "risk": 0,
    }


def annotate(evt: dict[str, Any] | None, detail: Any = "", flag: Any = "", risk: int = 0) -> None:
    """接口处理过程中补充这条事件的明细 / 风险标记。"""
    if not evt:
        return
    if detail:
        evt["detail"] = _clean(detail)
    if flag:
        evt["flag"] = _clean(flag, 24)
    if risk:
        evt["risk"] = max(int(evt.get("risk") or 0), int(risk))


def _risk_level(s: dict[str, Any]) -> int:
    guards = sum(int(v) for v in (s.get("guards") or {}).values())
    score = guards * 2 + int(s.get("risk_hits") or 0) + int(s.get("denied") or 0)
    if guards > 0 or score >= 4:
        return 2
    if score >= 1:
        return 1
    return 0


def _new_session(evt: dict[str, Any], now: float) -> dict[str, Any]:
    return {
        "ip": evt["ip"],
        "first": evt["t"],
        "last": now,
        "hits": 0,
        "counts": {},
        "errors": 0,
        "denied": 0,
        "guards": {},
        "risk_hits": 0,
        "cid": evt.get("cid") or "",
        "ua": evt.get("ua") or "未知终端",
        "events": [],
    }


def _prune_locked(now: float) -> None:
    global _last_prune
    if now - _last_prune < CLEAN_INTERVAL and len(_sessions) <= MAX_SESSIONS:
        return
    _last_prune = now
    cutoff = now - MAX_AGE
    stale = [ip for ip, s in _sessions.items() if s["last"] < cutoff]
    for ip in stale:
        _sessions.pop(ip, None)
    if len(_sessions) > MAX_SESSIONS:
        keep = sorted(_sessions.items(), key=lambda kv: kv[1]["last"], reverse=True)[:MAX_SESSIONS]
        _sessions.clear()
        _sessions.update(dict(keep))


def finish(evt: dict[str, Any] | None, status: int = 200) -> None:
    if not evt:
        return
    now = time.time()
    with _LOCK:
        _prune_locked(now)
        s = _sessions.get(evt["ip"])
        if s is None:
            s = _new_session(evt, now)
            _sessions[evt["ip"]] = s
        s["last"] = now
        s["hits"] = int(s.get("hits") or 0) + 1
        code = evt["code"]
        counts = s["counts"]
        counts[code] = int(counts.get(code) or 0) + 1
        if evt.get("ua"):
            s["ua"] = evt["ua"]
        if evt.get("cid"):
            s["cid"] = evt["cid"]
        if status >= 400:
            s["errors"] = int(s.get("errors") or 0) + 1
        if status in (401, 403, 429):
            s["denied"] = int(s.get("denied") or 0) + 1
        flag = evt.get("flag") or ""
        if flag:
            guards = s["guards"]
            guards[flag] = int(guards.get(flag) or 0) + 1
        if evt.get("risk"):
            s["risk_hits"] = int(s.get("risk_hits") or 0) + int(evt["risk"])
        detail = evt.get("detail") or ""
        if not detail and status >= 400:
            detail = f"请求失败（HTTP {status}）"
        event = {
            "t": round(evt["t"], 2),
            "a": evt["label"],
            "d": detail,
            "s": status,
        }
        if flag:
            event["f"] = flag
        events = s["events"]
        events.append(event)
        if len(events) > MAX_EVENTS:
            del events[: len(events) - MAX_EVENTS]


def _view(s: dict[str, Any]) -> dict[str, Any]:
    return {
        "ip": s["ip"],
        "first": s["first"],
        "last": s["last"],
        "hits": s["hits"],
        "counts": dict(s["counts"]),
        "errors": s["errors"],
        "denied": s["denied"],
        "guards": dict(s["guards"]),
        "risk": _risk_level(s),
        "cid": s["cid"],
        "ua": s["ua"],
        "events": list(s["events"]),
    }


def list_sessions(limit: int = 60) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit or 60), 200))
    now = time.time()
    with _LOCK:
        _prune_locked(now)
        cutoff = now - MAX_AGE
        rows = [_view(s) for s in _sessions.values() if s["last"] >= cutoff]
    rows.sort(key=lambda x: x["last"], reverse=True)
    return rows[:limit]


def stats(now: float | None = None) -> dict[str, Any]:
    now = time.time() if now is None else now
    with _LOCK:
        _prune_locked(now)
        live = [s for s in _sessions.values() if s["last"] >= now - MAX_AGE]
        active = sum(1 for s in live if s["last"] >= now - ACTIVE_WINDOW)
        watch = sum(1 for s in live if _risk_level(s) >= 1)
        high = sum(1 for s in live if _risk_level(s) >= 2)
    return {"total": len(live), "active": active, "watch": watch, "high": high, "window": ACTIVE_WINDOW}


def clear() -> int:
    with _LOCK:
        n = len(_sessions)
        _sessions.clear()
    return n
