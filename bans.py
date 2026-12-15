"""IP 封禁名单。

后台「会话管理」里封禁的 IP 落在 data/bans.json（单文件，0o600）。
封禁在 HTTP 中间件里统一拦截前台页面与公开接口，后台 / 登录相关路径不受影响，
避免误封管理员自己后无法进入后台解封。

记录字段：
- ip：规范化后的 IP 字符串（IPv4 / IPv6）
- reason：封禁理由（仅后台展示，不回传给访客）
- created：封禁时间（unix 秒）
- expires：到期时间（unix 秒），0 表示永久
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import secrets
import threading
import time
from typing import Any

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
STORE_PATH = os.path.join(DATA_DIR, "bans.json")

MAX_ITEMS = 500
REASON_MIN = 2
REASON_MAX = 200
MAX_DAYS = 365

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_LOCK = threading.RLock()
_items: dict[str, dict[str, Any]] | None = None


def normalize(ip: Any) -> str:
    """规范化 IP 字符串；非法输入返回空串。"""
    s = str(ip or "").strip()
    if not s or len(s) > 64:
        return ""
    try:
        addr = ipaddress.ip_address(s.split("%", 1)[0])
    except ValueError:
        return ""
    mapped = getattr(addr, "ipv4_mapped", None)
    if mapped is not None:
        addr = mapped
    return str(addr)


def _clean_reason(reason: Any) -> str:
    s = _CTRL_RE.sub(" ", str(reason or ""))
    s = re.sub(r"\s+", " ", s).strip()
    return s[:REASON_MAX]


def _load_locked() -> dict[str, dict[str, Any]]:
    global _items
    if _items is not None:
        return _items
    items: dict[str, dict[str, Any]] = {}
    try:
        with open(STORE_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        raw = data.get("items") if isinstance(data, dict) else None
        if isinstance(raw, list):
            now = time.time()
            for it in raw:
                if not isinstance(it, dict):
                    continue
                ip = normalize(it.get("ip"))
                if not ip:
                    continue
                expires = float(it.get("expires") or 0)
                if expires and expires <= now:
                    continue
                items[ip] = {
                    "ip": ip,
                    "reason": _clean_reason(it.get("reason")) or "未填写理由",
                    "created": float(it.get("created") or now),
                    "expires": expires,
                }
    except (OSError, ValueError, TypeError):
        items = {}
    _items = items
    return _items


def _save_locked() -> None:
    os.makedirs(DATA_DIR, exist_ok=True, mode=0o700)
    payload = {"version": 1, "items": list(_load_locked().values())}
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    tmp = f"{STORE_PATH}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(raw)
    os.chmod(tmp, 0o600)
    os.replace(tmp, STORE_PATH)


def _prune_locked(now: float) -> None:
    items = _load_locked()
    expired = [ip for ip, it in items.items() if it.get("expires") and it["expires"] <= now]
    for ip in expired:
        items.pop(ip, None)


def _view(ip: str, it: dict[str, Any], now: float) -> dict[str, Any]:
    expires = float(it.get("expires") or 0)
    return {
        "ip": it["ip"],
        "reason": it["reason"],
        "created": it["created"],
        "expires": expires,
        "permanent": expires <= 0,
        "remaining": max(0, int(expires - now)) if expires else 0,
    }


def is_banned(ip: Any, now: float | None = None) -> dict[str, Any] | None:
    """命中有效封禁时返回记录，否则返回 None。"""
    norm = normalize(ip)
    if not norm:
        return None
    now = time.time() if now is None else now
    with _LOCK:
        it = _load_locked().get(norm)
        if not it:
            return None
        if it.get("expires") and it["expires"] <= now:
            _load_locked().pop(norm, None)
            return None
        return _view(norm, it, now)


def add(ip: Any, reason: Any, days: Any = 0) -> dict[str, Any]:
    """新增或更新一条封禁，返回记录。参数不合法时抛 ValueError。"""
    norm = normalize(ip)
    if not norm:
        raise ValueError("IP 地址不合法")
    clean = _clean_reason(reason)
    if len(clean) < REASON_MIN:
        raise ValueError(f"请填写封禁理由（至少 {REASON_MIN} 个字）")
    try:
        d = int(days or 0)
    except (TypeError, ValueError):
        raise ValueError("封禁时长不正确")
    if d < 0 or d > MAX_DAYS:
        raise ValueError(f"封禁时长应在 0–{MAX_DAYS} 天之间")

    now = time.time()
    expires = 0.0 if d == 0 else now + d * 86400
    with _LOCK:
        items = _load_locked()
        _prune_locked(now)
        items[norm] = {"ip": norm, "reason": clean, "created": now, "expires": expires}
        if len(items) > MAX_ITEMS:
            oldest = sorted(items.values(), key=lambda x: x["created"])[: len(items) - MAX_ITEMS]
            for it in oldest:
                items.pop(it["ip"], None)
        _save_locked()
        return _view(norm, items[norm], now)


def remove(ip: Any) -> bool:
    norm = normalize(ip)
    if not norm:
        return False
    with _LOCK:
        items = _load_locked()
        _prune_locked(time.time())
        if norm not in items:
            return False
        items.pop(norm, None)
        _save_locked()
        return True


def list_active(now: float | None = None) -> list[dict[str, Any]]:
    now = time.time() if now is None else now
    with _LOCK:
        items = _load_locked()
        _prune_locked(now)
        rows = [_view(ip, it, now) for ip, it in items.items()]
    rows.sort(key=lambda x: x["created"], reverse=True)
    return rows


def stats(now: float | None = None) -> dict[str, Any]:
    now = time.time() if now is None else now
    rows = list_active(now)
    return {"total": len(rows), "permanent": sum(1 for r in rows if r["permanent"])}
