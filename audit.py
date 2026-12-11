"""安全审计日志。

只记录**被拦截或可疑**的对话，用来排查滥用：刷广告、越界提问、提示注入。
不记录正常问答，避免把整个站点的对话都存下来。

存储
----
data/audit/YYYY-MM-DD.jsonl，一天一个文件，默认保留 30 天。
单文件超过 4MB 就不再写，防止被刷爆磁盘。

脱敏
----
IP 只留前两段；命中词用等长的 ＊ 打码；正文截断到 100 字。
"""
from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
from typing import Any

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
AUDIT_DIR = os.path.join(DATA_DIR, "audit")


def _int_env(name: str, default: int, lo: int, hi: int) -> int:
    try:
        v = int(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


MAX_AGE_DAYS = _int_env("AUDIT_RETENTION_DAYS", 30, 1, 3650)
MAX_AGE = MAX_AGE_DAYS * 86400
MAX_FILE_BYTES = 4 * 1024 * 1024
TEXT_LIMIT = 100
LIST_DAYS = 7  # 后台只翻最近一周，够用且不会拖慢页面

KINDS: dict[str, str] = {
    "danger": "违法风险",
    "care": "自我伤害",
    "inject": "提示注入",
    "scope": "超出范围",
    "flag": "可疑内容",
}

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_IPV4_RE = re.compile(r"\b(\d{1,3}\.\d{1,3})\.\d{1,3}\.\d{1,3}\b")
_IPV6_RE = re.compile(r"\b(?:[0-9a-fA-F]{1,4}:){7}[0-9a-fA-F]{1,4}\b")

_LOCK = threading.Lock()
_last_clean = 0.0
CLEAN_INTERVAL = 600


def _mask_ip(ip: str) -> str:
    s = str(ip or "").strip()
    if not s:
        return ""
    m = _IPV4_RE.search(s)
    if m:
        return m.group(1) + ".*.*"
    if _IPV6_RE.search(s):
        return s.split(":")[0] + ":*"
    return s[:40]


def _mask_term(text: str, term: str) -> str:
    """把命中的词打码，字符之间允许夹杂空格 / 符号。"""
    if not term:
        return text
    parts = [re.escape(ch) for ch in term]
    pattern = r"[\s\W_]*".join(parts)
    try:
        return re.sub(pattern, "＊" * len(term), text, flags=re.IGNORECASE)
    except re.error:
        return text


def _scrub(text: str, matched: str = "") -> str:
    s = _CTRL_RE.sub(" ", str(text or ""))
    s = re.sub(r"\s+", " ", s).strip()
    if matched:
        s = _mask_term(s, matched)
    if len(s) > TEXT_LIMIT:
        s = s[:TEXT_LIMIT] + "…"
    return s


def _day(ts: float | None = None) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts or time.time()))


def _path(day: str) -> str:
    return os.path.join(AUDIT_DIR, f"{day}.jsonl")


def _ensure_dir() -> None:
    if not os.path.isdir(AUDIT_DIR):
        os.makedirs(AUDIT_DIR, mode=0o700, exist_ok=True)


def log(kind: str, category: str, rule: str, text: str, ip: str = "",
        ua: str = "", matched: str = "", page: str = "") -> bool:
    """写一条审计记录。返回是否落盘成功（写失败不影响主流程）。"""
    if kind not in KINDS:
        kind = "flag"
    now = time.time()
    # 越界提问本身不违规，保留原文方便服主看懂大家在问什么；
    # 危险 / 自伤 / 注入类才把命中词打码
    mask = matched if kind in ("danger", "care", "inject") else ""
    record = {
        "t": round(now, 3),
        "k": kind,
        "c": str(category or "")[:32],
        "r": str(rule or "")[:40],
        "ip": _mask_ip(ip),
        "ua": _short_ua(ua),
        "pg": str(page or "")[:24],
        "txt": _scrub(text, mask),
        "n": len(str(text or "")),
    }
    line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
    try:
        with _LOCK:
            _ensure_dir()
            path = _path(_day(now))
            if os.path.exists(path) and os.path.getsize(path) > MAX_FILE_BYTES:
                return False
            fresh = not os.path.exists(path)
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(line)
            if fresh:
                os.chmod(path, 0o600)
        return True
    except OSError:
        return False


def _short_ua(ua: str) -> str:
    s = str(ua or "")
    for key in ("Edg", "Chrome", "Firefox", "Safari", "MicroMessenger"):
        if key in s:
            return key
    return s[:24]


def _files(days: int) -> list[str]:
    try:
        names = [n for n in os.listdir(AUDIT_DIR) if n.endswith(".jsonl")]
    except OSError:
        return []
    names.sort(reverse=True)
    out: list[str] = []
    for n in names[: max(1, days)]:
        out.append(os.path.join(AUDIT_DIR, n))
    return out


def _read(path: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict) and obj.get("t"):
                    items.append(obj)
    except OSError:
        return []
    return items


def list_recent(limit: int = 100, kind: str = "all") -> list[dict[str, Any]]:
    limit = max(1, min(int(limit or 100), 300))
    out: list[dict[str, Any]] = []
    for path in _files(LIST_DAYS):
        for it in reversed(_read(path)):
            if kind != "all" and it.get("k") != kind:
                continue
            out.append(it)
            if len(out) >= limit:
                return out
    return out


def stats(days: int = 7) -> dict[str, Any]:
    """近 N 天的拦截统计，后台顶部数字与筛选用的都是它。"""
    now = time.time()
    today = _day(now)
    total = 0
    today_n = 0
    by_kind: dict[str, int] = {}
    by_cat: dict[str, int] = {}
    last = 0.0
    for path in _files(days):
        for it in _read(path):
            total += 1
            k = str(it.get("k") or "flag")
            by_kind[k] = by_kind.get(k, 0) + 1
            c = str(it.get("c") or "")
            if c:
                by_cat[c] = by_cat.get(c, 0) + 1
            ts = float(it.get("t") or 0)
            if ts > last:
                last = ts
            if _day(ts) == today:
                today_n += 1
    return {
        "total": total,
        "today": today_n,
        "by_kind": by_kind,
        "by_category": by_cat,
        "last_at": last or None,
        "days": days,
    }


def clear() -> int:
    """清空全部审计日志，返回删除的记录条数。"""
    removed = 0
    with _LOCK:
        for path in _files(3650):
            removed += len(_read(path))
            try:
                os.remove(path)
            except OSError:
                pass
    return removed


def cleanup(force: bool = False) -> int:
    """按保留期删除过期文件，节流执行。"""
    global _last_clean
    now = time.time()
    if not force and now - _last_clean < CLEAN_INTERVAL:
        return 0
    _last_clean = now
    cutoff = now - MAX_AGE
    removed = 0
    try:
        names = [n for n in os.listdir(AUDIT_DIR) if n.endswith(".jsonl")]
    except OSError:
        return 0
    for n in names:
        path = os.path.join(AUDIT_DIR, n)
        try:
            if os.path.getmtime(path) < cutoff:
                os.remove(path)
                removed += 1
        except OSError:
            continue
    return removed
