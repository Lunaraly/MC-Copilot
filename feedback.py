"""访客意见反馈的本地存储。

反馈由前台访客主动提交，落在 data/feedback.json（单文件，数组）。
默认保留 90 天、最多 500 条，超出按时间淘汰，避免长期运行后无限增长。
写入前对 IP 做脱敏，只留网段用于识别刷屏来源。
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
STORE_PATH = os.path.join(DATA_DIR, "feedback.json")

TYPES: dict[str, str] = {
    "bug": "问题反馈",
    "idea": "功能建议",
    "content": "内容纠错",
    "other": "其他",
}
STATUSES = ("open", "done")

CONTENT_MIN = 5
CONTENT_MAX = 1000
CONTACT_MAX = 80


def _int_env(name: str, default: int, lo: int, hi: int) -> int:
    try:
        v = int(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


MAX_AGE_DAYS = _int_env("FEEDBACK_RETENTION_DAYS", 90, 1, 3650)
MAX_AGE = MAX_AGE_DAYS * 86400
MAX_ITEMS = _int_env("FEEDBACK_MAX_ITEMS", 500, 20, 100000)

# 同一来源 10 分钟内重复提交相同内容，视为误触或网络重试，直接返回原记录
DEDUP_WINDOW = 600

_LOCK = threading.RLock()
_last_clean = 0.0
CLEAN_INTERVAL = 300

IPV4_RE = re.compile(r"\b(\d{1,3}\.\d{1,3})\.\d{1,3}\.\d{1,3}\b")
IPV6_RE = re.compile(r"\b(?:[0-9a-fA-F]{1,4}:){7}[0-9a-fA-F]{1,4}\b")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _mask_ip(ip: str) -> str:
    """保留前两段，既能看出是不是同一来源，又无法定位到具体主机。"""
    s = str(ip or "").strip()
    if not s:
        return ""
    m = IPV4_RE.search(s)
    if m:
        return m.group(1) + ".*.*"
    if IPV6_RE.search(s):
        return s.split(":")[0] + ":*"
    return s[:40]


def _clean_text(value: Any, limit: int, keep_lines: bool = False) -> str:
    s = str(value or "").replace("\r\n", "\n").replace("\r", "\n")
    s = _CTRL_RE.sub("", s)
    if keep_lines:
        # 连续空行折成一个，避免有人用换行把整页撑开
        s = re.sub(r"\n{3,}", "\n\n", s)
    else:
        s = re.sub(r"[\r\n\t]+", " ", s)
    return s.strip()[:limit]


_ID_ALPHABET = "23456789abcdefghjkmnpqrstuvwxyz"  # 去掉 0/1/i/l/o，方便口头报编号


def _b36(n: int) -> str:
    chars = "0123456789abcdefghijklmnopqrstuvwxyz"
    out = ""
    while n:
        n, r = divmod(n, 36)
        out = chars[r] + out
    return out or "0"


def _new_id() -> str:
    # 时间戳后 5 位（36 进制）保证大致有序，3 位随机后缀避免冲突
    rand = "".join(secrets.choice(_ID_ALPHABET) for _ in range(3))
    return _b36(int(time.time()))[-5:].rjust(5, "0") + rand


def _empty() -> dict[str, Any]:
    return {"version": 1, "items": []}


def _load_raw() -> dict[str, Any]:
    try:
        with open(STORE_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return _empty()
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return _empty()
    return data


def _write_raw(items: list[dict[str, Any]]) -> None:
    os.makedirs(DATA_DIR, exist_ok=True, mode=0o700)
    payload = {"version": 1, "items": items}
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    # 反馈含访客联系方式，只有服务账号可读
    tmp = f"{STORE_PATH}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(raw)
    os.chmod(tmp, 0o600)
    os.replace(tmp, STORE_PATH)


def _prune(items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
    """按保留期与条数上限裁剪，返回 (新列表, 是否有变化)。"""
    now = time.time()
    cutoff = now - MAX_AGE
    kept = []
    for it in items:
        try:
            ts = float(it.get("created_at") or 0)
        except (TypeError, ValueError):
            ts = 0
        if ts and ts < cutoff:
            continue
        kept.append(it)
    if len(kept) > MAX_ITEMS:
        kept = sorted(kept, key=lambda i: float(i.get("created_at") or 0))[-MAX_ITEMS:]
    return kept, len(kept) != len(items)


def cleanup(force: bool = False) -> int:
    """清理过期反馈，节流执行，避免每次请求都读写整个文件。"""
    global _last_clean
    now = time.time()
    if not force and now - _last_clean < CLEAN_INTERVAL:
        return 0
    _last_clean = now
    with _LOCK:
        if not os.path.exists(STORE_PATH):
            return 0
        data = _load_raw()
        items, changed = _prune(data.get("items") or [])
        if changed:
            try:
                _write_raw(items)
            except OSError:
                return 0
            return 1
    return 0


def add(payload: dict[str, Any], ip: str = "") -> tuple[dict[str, Any], bool]:
    """写入一条反馈。返回 (记录, 是否新建)；校验失败抛 ValueError。"""
    if isinstance(payload.get("content"), (list, dict)):
        raise ValueError("内容格式不正确，请直接填写文字")
    ftype = str(payload.get("type") or "bug").strip().lower()
    if ftype not in TYPES:
        ftype = "other"

    content = _clean_text(payload.get("content"), CONTENT_MAX + 1, keep_lines=True)
    if len(content) < CONTENT_MIN:
        raise ValueError(f"请至少写 {CONTENT_MIN} 个字，方便我们判断问题")
    if len(content) > CONTENT_MAX:
        raise ValueError(f"内容最多 {CONTENT_MAX} 字，可以分几条发")

    contact = _clean_text(payload.get("contact"), CONTACT_MAX)
    page = _clean_text(payload.get("page"), 40)
    path = _clean_text(payload.get("path"), 200)
    ua = _clean_text(payload.get("ua"), 180)
    viewport = _clean_text(payload.get("viewport"), 20)
    masked = _mask_ip(ip)

    now = time.time()
    with _LOCK:
        data = _load_raw()
        items, _ = _prune(data.get("items") or [])

        # 同来源 + 同类型 + 同内容，短时间内重复提交则直接复用
        for it in reversed(items):
            if (
                it.get("ip") == masked
                and it.get("type") == ftype
                and it.get("content") == content
                and now - float(it.get("created_at") or 0) < DEDUP_WINDOW
            ):
                return it, False

        # 极小概率撞号时重生成，保证受理编号唯一
        existing = {str(i.get("id") or "") for i in items}
        fid = _new_id()
        while fid in existing:
            fid = _new_id()

        item = {
            "id": fid,
            "created_at": now,
            "type": ftype,
            "content": content,
            "contact": contact,
            "page": page,
            "path": path,
            "ua": ua,
            "viewport": viewport,
            "ip": masked,
            "status": "open",
        }
        items.append(item)
        if len(items) > MAX_ITEMS:
            items = items[-MAX_ITEMS:]
        _write_raw(items)
        return item, True


def list_items(status: str = "all", limit: int = 200) -> list[dict[str, Any]]:
    with _LOCK:
        items, _ = _prune(_load_raw().get("items") or [])
    if status in STATUSES:
        items = [i for i in items if i.get("status") == status]
    items.sort(key=lambda i: float(i.get("created_at") or 0), reverse=True)
    return items[: max(1, min(int(limit or 200), 500))]


def stats() -> dict[str, int]:
    with _LOCK:
        items, _ = _prune(_load_raw().get("items") or [])
    today = time.localtime()
    ymd = (today.tm_year, today.tm_yday)
    open_n = sum(1 for i in items if i.get("status") != "done")
    new_today = 0
    for it in items:
        try:
            t = time.localtime(float(it.get("created_at") or 0))
        except (TypeError, ValueError, OSError):
            continue
        if (t.tm_year, t.tm_yday) == ymd:
            new_today += 1
    return {"total": len(items), "open": open_n, "done": len(items) - open_n, "today": new_today}


def set_status(fid: str, status: str) -> dict[str, Any] | None:
    if status not in STATUSES:
        raise ValueError("状态只能是 open 或 done")
    with _LOCK:
        items, _ = _prune(_load_raw().get("items") or [])
        for it in items:
            if it.get("id") == fid:
                it["status"] = status
                it["updated_at"] = time.time()
                _write_raw(items)
                return it
    return None


def delete(fid: str) -> bool:
    with _LOCK:
        items, _ = _prune(_load_raw().get("items") or [])
        kept = [i for i in items if i.get("id") != fid]
        if len(kept) == len(items):
            return False
        _write_raw(kept)
        return True
