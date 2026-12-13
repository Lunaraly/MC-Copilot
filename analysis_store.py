"""最近一次日志诊断的本地记忆。

按匿名浏览器 ID 隔离：每个访客只能读到自己那份，互不可见。
只存诊断结果（含少量证据行），不存日志原文；IP 落盘前脱敏。
记录默认保留 1 天，过期由 load / save 和启动时的清理自动删除。
"""
from __future__ import annotations

import json
import os
import re
import secrets
import time
from typing import Any

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
CACHE_DIR = os.path.join(DATA_DIR, "analysis")

CLIENT_RE = re.compile(r"^[a-f0-9]{16}$")
# 只匹配完整四段 IPv4，版本号（1.20.4）这类三段数字不会误伤
IPV4_RE = re.compile(r"\b(\d{1,3}\.\d{1,3})\.\d{1,3}\.\d{1,3}\b")
# 完整 8 段 IPv6（时间戳 12:00:00 只有 3 段，不会命中）
IPV6_RE = re.compile(r"\b(?:[0-9a-fA-F]{1,4}:){7}[0-9a-fA-F]{1,4}\b")


def _int_env(name: str, default: int, lo: int, hi: int) -> int:
    try:
        v = int(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


# 保留天数：默认 1 天，可用 ANALYSIS_RETENTION_DAYS 临时调整（1~90）
MAX_AGE_DAYS = _int_env("ANALYSIS_RETENTION_DAYS", 1, 1, 90)
MAX_AGE = MAX_AGE_DAYS * 86400
MAX_BYTES = 512 * 1024

# 目录里最多保留多少份记录，超出按最久未更新淘汰（防恶意刷 cid 占满磁盘）
MAX_FILES = _int_env("ANALYSIS_MAX_FILES", 2000, 50, 100000)
# 清理节流：10 分钟内最多扫一次目录，避免每次诊断都 listdir
CLEAN_INTERVAL = 600
_last_clean = 0.0

# 未完成写入的临时文件，超过 1 小时视为残留
TMP_MAX_AGE = 3600


def valid_cid(cid: str | None) -> bool:
    return bool(cid) and bool(CLIENT_RE.match(cid or ""))


def _path(cid: str) -> str:
    return os.path.join(CACHE_DIR, f"{cid}.json")


def _mask_ip(text: str) -> str:
    """把 1.2.3.4 变成 1.2.*.*，保留网段便于定位，去掉可追溯主机。"""
    text = IPV4_RE.sub(r"\1.*.*", text)
    return IPV6_RE.sub(lambda m: m.group(0).split(":")[0] + ":*", text)


def _slim(result: dict[str, Any]) -> dict[str, Any]:
    """裁掉展示用的大块数据，保留足够还原页面的字段。"""
    out = dict(result)
    issues = []
    for issue in (result.get("issues") or [])[:12]:
        item = dict(issue)
        ev = []
        for e in (issue.get("evidence") or [])[:2]:
            rows = [c for c in (e.get("context") or []) if c]
            hit_i = next((i for i, c in enumerate(rows) if c.get("hit")), None)
            if hit_i is None:
                rows = rows[:3]
            else:
                rows = rows[max(0, hit_i - 1): hit_i + 2]
            ev.append({"line": e.get("line"), "text": e.get("text"), "context": rows})
        item["evidence"] = ev
        # 前端与对话最多各用 3 条建议，多的不落盘，减小记录体积
        item["solutions"] = (issue.get("solutions") or [])[:3]
        issues.append(item)
    out["issues"] = issues
    out["timeline"] = (result.get("timeline") or [])[-30:]
    tick = dict(result.get("tick") or {})
    tick["events"] = (tick.get("events") or [])[-20:]
    out["tick"] = tick
    return out


def cleanup(force: bool = False) -> int:
    """删除过期记录、残留临时文件，并在总量超限时淘汰最旧的文件。"""
    global _last_clean
    now = time.time()
    if not force and now - _last_clean < CLEAN_INTERVAL:
        return 0
    _last_clean = now
    cutoff = now - MAX_AGE
    removed = 0
    try:
        names = os.listdir(CACHE_DIR)
    except OSError:
        return 0

    kept: list[tuple[float, str]] = []
    for name in names:
        p = os.path.join(CACHE_DIR, name)
        try:
            st = os.stat(p)
        except OSError:
            continue
        if name.endswith(".tmp"):
            if st.st_mtime < now - TMP_MAX_AGE:
                try:
                    os.remove(p)
                    removed += 1
                except OSError:
                    pass
            continue
        if not name.endswith(".json"):
            continue
        if st.st_mtime < cutoff:
            try:
                os.remove(p)
                removed += 1
            except OSError:
                pass
            continue
        kept.append((st.st_mtime, p))

    if len(kept) > MAX_FILES:
        kept.sort()
        for _, p in kept[: len(kept) - MAX_FILES]:
            try:
                os.remove(p)
                removed += 1
            except OSError:
                pass
    return removed


def save(cid: str, result: dict[str, Any]) -> bool:
    if not valid_cid(cid):
        return False
    try:
        os.makedirs(CACHE_DIR, exist_ok=True, mode=0o700)
        payload = {
            "saved_at": time.time(),
            "analysis": _slim(result),
        }
        raw = _mask_ip(json.dumps(payload, ensure_ascii=False))
        if len(raw.encode("utf-8")) > MAX_BYTES:
            return False
        # 唯一临时名，避免同一浏览器并发请求互相覆盖
        tmp = f"{_path(cid)}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(raw)
        # 记录含日志片段，只允许服务账号自己读
        os.chmod(tmp, 0o600)
        os.replace(tmp, _path(cid))
        cleanup()
        return True
    except Exception:  # noqa: BLE001
        return False


def _drop(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def load(cid: str) -> dict[str, Any] | None:
    """读取本机记录；超过保留期或文件损坏时直接删除并返回 None。"""
    if not valid_cid(cid):
        return None
    p = _path(cid)
    try:
        st = os.stat(p)
    except OSError:
        return None
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:  # noqa: BLE001
        _drop(p)
        return None
    if not isinstance(data, dict) or not isinstance(data.get("analysis"), dict):
        _drop(p)
        return None

    saved_at = data.get("saved_at")
    # 老文件可能没有 saved_at，退回用文件修改时间判断
    ref = saved_at if isinstance(saved_at, (int, float)) else st.st_mtime
    if time.time() - float(ref) > MAX_AGE:
        _drop(p)
        return None
    if not isinstance(saved_at, (int, float)):
        data["saved_at"] = st.st_mtime
    return data


def expires_at(cid: str) -> float | None:
    data = load(cid)
    if not data:
        return None
    return float(data.get("saved_at") or time.time()) + MAX_AGE


def clear(cid: str) -> bool:
    if not valid_cid(cid):
        return False
    if os.path.exists(_path(cid)):
        _drop(_path(cid))
        return True
    return False
