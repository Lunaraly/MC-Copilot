"""访问与使用统计。

只记「发生了什么」，不记「谁说了什么」：

- 不写 IP、不写完整提问，访客标识取浏览器随机串的 SHA-256 前 10 位；
- 提问最多留 24 个字符做「热门提问」，被拦下的提问一律不留（审计日志里另有）；
- 终端与浏览器从 User-Agent 归成三类 / 六种，原始 UA 不落盘。

存储
----
data/stats/YYYY-MM-DD.jsonl，一天一个文件，默认保留 180 天；
单文件超过 8MB 停止写入，避免被刷爆磁盘。聚合在读取时现算，
数据量在这个规模下（每天几千条）比维护计数字段更省心，也不会算错。
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import threading
import time
from typing import Any

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
STATS_DIR = os.path.join(DATA_DIR, "stats")


def _int_env(name: str, default: int, lo: int, hi: int) -> int:
    try:
        v = int(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


MAX_AGE_DAYS = _int_env("STATS_RETENTION_DAYS", 180, 1, 3650)
MAX_AGE = MAX_AGE_DAYS * 86400
MAX_FILE_BYTES = 8 * 1024 * 1024
SCAN_MAX_DAYS = 90          # 后台最多看 90 天，再多对个人站没意义
SCAN_MAX_EVENTS = 300_000   # 聚合时的读取上限，防止超大文件拖住请求

EVENTS = ("pv", "chat", "diag", "crash", "spark", "ping", "cfg", "kb", "fb", "share")
FIELDS = ("v", "k", "q", "x", "s", "o", "n", "w", "r")
DEVICES = ("mobile", "desktop", "tablet")

# 提问归类：按命中关键词数量打分，取最高的一类。
# 只求粗分，让服主知道「大家主要在哪类问题上」即可。
TOPICS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("tps", ("tps", "mspt", "卡顿", "掉帧", "延迟", "卡死", "很卡", "lag", "性能", "优化")),
    ("crash", ("崩溃", "崩服", "闪退", "crash", "启动失败", "开不起来", "报错", "异常")),
    ("plugin", ("插件", "plugin", "paper", "spigot", "bukkit", "purpur")),
    ("mod", ("模组", "mod", "fabric", "forge", "neoforge", "光影", "sodium")),
    ("perm", ("权限", "luckperms", "op", "管理组", "继承")),
    ("backup", ("备份", "回档", "存档", "恢复", "还原")),
    ("net", ("端口", "连不上", "连接超时", "防火墙", "网络", "域名", "端口映射", "内网穿透")),
    ("config", ("配置", "yml", "properties", "设置", "参数")),
    ("world", ("区块", "地图", "世界边界", "预生成", "chunky", "种子")),
    ("redstone", ("红石", "redstone", "活塞", "电路", "侦测器")),
    ("cmd", ("命令", "指令", "command", "gamemode")),
    ("host", ("开服", "搭建", "安装", "java", "内存", "jvm", "服务端")),
    ("player", ("玩家", "封禁", "ban", "白名单", "踢人", "进不来")),
    ("protect", ("领地", "保护", "worldguard", "grief", "拆家", "炸家")),
)

_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_LOCK = threading.Lock()
_pv_seen: dict[str, float] = {}
_last_clean = 0.0
CLEAN_INTERVAL = 600


def _day(ts: float | None = None) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts or time.time()))


def _path(day: str) -> str:
    return os.path.join(STATS_DIR, f"{day}.jsonl")


def _ensure_dir() -> None:
    if not os.path.isdir(STATS_DIR):
        os.makedirs(STATS_DIR, mode=0o700, exist_ok=True)


def _cid(client: str) -> str:
    """访客标识：浏览器随机串的哈希前缀，不可逆。"""
    s = str(client or "").strip()
    if not s:
        return ""
    return hashlib.sha256(("mc-stat:" + s).encode("utf-8")).hexdigest()[:10]


def _device(ua: str) -> str:
    s = str(ua or "").lower()
    if not s:
        return "desktop"
    if "ipad" in s or "tablet" in s or ("android" in s and "mobile" not in s):
        return "tablet"
    if any(k in s for k in ("iphone", "android", "mobile", "micromessenger", "harmony")):
        return "mobile"
    return "desktop"


def _browser(ua: str) -> str:
    s = str(ua or "")
    for key in ("MicroMessenger", "Edg", "OPR", "Firefox", "Chrome", "Safari"):
        if key in s:
            return "微信" if key == "MicroMessenger" else ("Edge" if key == "Edg" else ("Opera" if key == "OPR" else key))
    if not s or any(k in s.lower() for k in ("curl", "python", "wget", "httpie", "go-http")):
        return "其他"
    return "其他"


def _clean(text: Any, limit: int) -> str:
    s = _CTRL_RE.sub(" ", str(text or ""))
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit]


def log(event: str, client: str = "", ua: str = "", extra: dict[str, Any] | None = None) -> bool:
    """写一条事件。失败返回 False，绝不影响主流程。"""
    if event not in EVENTS:
        return False
    now = time.time()
    rec: dict[str, Any] = {"t": round(now, 3), "e": event}
    c = _cid(client)
    if c:
        rec["c"] = c
    if ua:
        rec["d"] = _device(ua)
        rec["b"] = _browser(ua)
    for key, val in (extra or {}).items():
        if key not in FIELDS or val in (None, "", 0):
            continue
        if isinstance(val, (int, float)):
            rec[key] = int(val)
        else:
            rec[key] = _clean(val, 24 if key == "x" else 16)

    line = json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n"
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


def pageview(client: str = "", ua: str = "", view: str = "", width: int = 0, ref: str = "") -> bool:
    """页面访问。同一个浏览器 20 秒内重复上报只算一次（防刷新连击 / 双触发）。"""
    key = _cid(client)
    # 没有浏览器标识的请求无法去重，直接不计，避免被脚本反复刷高访问量
    if not key:
        return False
    now = time.time()
    last = _pv_seen.get(key, 0.0)
    if now - last < 20:
        return False
    _pv_seen[key] = now
    if len(_pv_seen) > 5000:
        # 只按时间淘汰最旧的一半，保证表大小有上限（攻击者可用随机 cid 撑大）
        for k, _ in sorted(_pv_seen.items(), key=lambda kv: kv[1])[: len(_pv_seen) - 2500]:
            _pv_seen.pop(k, None)
    return log("pv", client, ua, {"v": view, "w": width, "r": ref})


def topic_of(text: str) -> str:
    """把提问粗分到 14 类主题 + other，用于「大家主要在问什么」。"""
    t = str(text or "").lower()
    if not t:
        return "other"
    best, score = "other", 0
    for key, words in TOPICS:
        hit = 0
        for w in words:
            if w in t:
                # 中文症状词（卡顿 / 崩溃 / 连不上）比 paper、fabric 这类
                # 服务端名更能说明问题，权重给高一点
                hit += 1 if w.isascii() else 2
        if hit > score:
            best, score = key, hit
    return best


def _files(limit_days: int) -> list[str]:
    try:
        names = [n for n in os.listdir(STATS_DIR) if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.jsonl", n)]
    except OSError:
        return []
    names.sort(reverse=True)
    return [os.path.join(STATS_DIR, n) for n in names[: max(1, limit_days)]]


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
                if isinstance(obj, dict) and obj.get("e"):
                    items.append(obj)
    except OSError:
        return []
    return items


def _dates(days: int) -> list[str]:
    today = datetime.date.today()
    return [(today - datetime.timedelta(days=i)).isoformat() for i in range(days - 1, -1, -1)]


def _blank() -> dict[str, Any]:
    return {"pv": 0, "uv": set(), "chat": 0, "diag": 0, "blocked": 0}


def summary(days: int = 14) -> dict[str, Any]:
    """近 N 天的访问与使用概览。"""
    days = max(1, min(int(days or 14), SCAN_MAX_DAYS))
    dates = _dates(days)
    # days=1 时也把昨天读进来，否则「较昨日」永远是 0
    scan = dates if days >= 2 else _dates(2)
    date_set = set(dates)
    per: dict[str, dict[str, Any]] = {d: _blank() for d in scan}

    features = {k: 0 for k in ("chat", "diag", "crash", "spark", "ping", "cfg", "kb", "fb", "share")}
    guard: dict[str, int] = {}
    topics: dict[str, int] = {}
    devices: dict[str, int] = {k: 0 for k in DEVICES}
    browsers: dict[str, int] = {}
    diagnosis = {"ok": 0, "warn": 0, "critical": 0}
    hours = [0] * 24
    visitors: dict[str, set[str]] = {}
    questions: dict[str, int] = {}
    answered = 0
    blocked = 0
    records = 0
    last_at = 0.0

    seen = 0
    for path in _files(len(scan)):  # 新文件在前，读够上限就停
        day = os.path.basename(path)[:10]
        row = per.get(day)
        if row is None:
            continue
        for rec in _read(path):
            seen += 1
            if seen > SCAN_MAX_EVENTS:
                break
            records += 1
            e = rec.get("e")
            ts = float(rec.get("t") or 0)
            if ts > last_at:
                last_at = ts
            hour = time.localtime(ts).tm_hour if ts else 0

            # days=1 时多读的昨天只用来算「较昨日」，不计入窗口统计
            in_win = day in date_set

            if e == "pv":
                row["pv"] += 1
                cid = rec.get("c")
                if cid:
                    row["uv"].add(cid)
                    if in_win:
                        visitors.setdefault(cid, set()).add(day)
                dev = rec.get("d")
                if in_win and dev in devices:
                    devices[dev] += 1
                br = rec.get("b")
                if in_win and br:
                    browsers[br] = browsers.get(br, 0) + 1
                continue

            if e == "chat":
                row["chat"] += 1
                if not in_win:
                    continue
                features["chat"] += 1
                hours[hour] += 1
                kind = str(rec.get("k") or "")
                q = str(rec.get("q") or "other")
                if kind:
                    row["blocked"] += 1
                    blocked += 1
                    guard[kind] = guard.get(kind, 0) + 1
                else:
                    answered += 1
                    topics[q] = topics.get(q, 0) + 1
                    snippet = str(rec.get("x") or "").strip()
                    if len(snippet) >= 2:
                        questions[snippet] = questions.get(snippet, 0) + 1
                continue

            if e == "diag":
                row["diag"] += 1
                if not in_win:
                    continue
                features["diag"] += 1
                hours[hour] += 1
                level = str(rec.get("s") or "info")
                key = "critical" if level == "critical" else ("ok" if level == "info" else "warn")
                diagnosis[key] += 1
                continue

            if e in features and in_win:
                features[e] += 1
                hours[hour] += 1
        if seen > SCAN_MAX_EVENTS:
            break

    today = _day()
    yesterday = _day(time.time() - 86400)
    row_today = per.get(today, _blank())
    row_prev = per.get(yesterday, _blank())

    one_off = sum(1 for d in visitors.values() if len(d) == 1)
    returning = len(visitors) - one_off

    return {
        "days": days,
        "since": dates[0],
        "today": today,
        "kpi": {
            "pv": row_today["pv"],
            "pv_prev": row_prev["pv"],
            "uv": len(row_today["uv"]),
            "uv_prev": len(row_prev["uv"]),
            "chat": row_today["chat"],
            "chat_prev": row_prev["chat"],
            "diag": row_today["diag"],
            "diag_prev": row_prev["diag"],
            "blocked": row_today["blocked"],
            "total_pv": sum(per[d]["pv"] for d in dates),
            "total_uv": len(visitors),
            "total_chat": sum(per[d]["chat"] for d in dates),
            "total_diag": sum(per[d]["diag"] for d in dates),
            "total_blocked": blocked,
        },
        "trend": [
            {
                "d": d[5:].replace("-", "/"),
                "pv": per[d]["pv"],
                "uv": len(per[d]["uv"]),
                "chat": per[d]["chat"],
                "diag": per[d]["diag"],
            }
            for d in dates
        ],
        "features": features,
        "guard": {
            "total": blocked,
            "answered": answered,
            "rate": round(blocked / (blocked + answered), 3) if (blocked + answered) else 0,
            "by_kind": guard,
        },
        "topics": topics,
        "hours": hours,
        "devices": devices,
        "browsers": browsers,
        "diagnosis": diagnosis,
        "visitors": {"one_off": one_off, "returning": returning},
        "questions": [
            {"t": t, "n": n}
            for t, n in sorted(questions.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
        ],
        "meta": {
            "records": records,
            "last_at": last_at or None,
            "retention_days": MAX_AGE_DAYS,
        },
    }


def clear() -> int:
    """清空全部统计文件，返回删除的记录条数。"""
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
        names = [n for n in os.listdir(STATS_DIR) if n.endswith(".jsonl")]
    except OSError:
        return 0
    for n in names:
        path = os.path.join(STATS_DIR, n)
        try:
            if os.path.getmtime(path) < cutoff:
                os.remove(path)
                removed += 1
        except OSError:
            continue
    return removed
