"""Spark 性能报告解析：拉取报告、聚合调用树、归因到插件/服务端模块。

Spark 报告数据来自 https://spark.lucko.me/{id}?raw=1[&full=true]
- 不带 full 只返回元数据（平台、TPS、MSPT、插件列表），几十 KB
- 带 full 返回完整采样树，可能几十 MB，因此这里限制大小并做降级

几个容易踩坑的地方，这里都做了处理：
- spark 只记录「线程」，主线程之外还有 Netty、异步区块加载、插件线程池，
  只分析 Server thread 会把异步瓶颈判成「没有热点」。
- 规则不能用子串匹配（"save" 会命中 saveToDisk，``hopper`` 会命中 spark 的
  HopperCounter），改成「归属方 + 类名正则 + 方法名正则 + 自身占比」四重判断。
- 采样质量决定结论可信度：太短、空服、只有元数据都必须明说。
"""
from __future__ import annotations

import gzip
import json
import re
import time
import urllib.error
import urllib.request
from typing import Any

SPARK_HOST_RE = re.compile(r"spark\.lucko\.me/([A-Za-z0-9]+)")
ID_RE = re.compile(r"^[A-Za-z0-9]{6,24}$")

MAX_FULL_BYTES = 15 * 1024 * 1024
MAX_UPLOAD_BYTES = 16 * 1024 * 1024
TIMEOUT = 25

# 同一个报告反复分析很常见（先看概览、再拉完整树），缓存 10 分钟足够，
# 也避免 spark.lucko.me 被同一个 IP 高频请求。
CACHE_TTL = 600
CACHE_MAX = 6
_CACHE: dict[tuple[str, bool], tuple[float, dict]] = {}


class SparkError(Exception):
    """报告获取失败，message 直接展示给用户。"""


def extract_id(text: str) -> str | None:
    """从链接、ID 或整段文字里提取报告 ID。"""
    text = (text or "").strip()
    if not text:
        return None
    m = SPARK_HOST_RE.search(text)
    if m:
        return m.group(1)
    if ID_RE.match(text):
        return text
    return None


def _get(data: dict, *names: str, default: Any = None) -> Any:
    """兼容 camelCase / snake_case 两种字段名。"""
    for name in names:
        if isinstance(data, dict) and name in data and data[name] is not None:
            return data[name]
    return default


def _num(v: Any) -> float | None:
    try:
        if v is None or isinstance(v, bool):
            return None
        return round(float(v), 2)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- 拉取

def clear_cache() -> None:
    _CACHE.clear()


def fetch(report_id: str, full: bool = False) -> dict:
    key = (report_id, full)
    now = time.time()
    hit = _CACHE.get(key)
    if hit and now - hit[0] < CACHE_TTL:
        return hit[1]

    data = _download(report_id, full)
    if len(_CACHE) >= CACHE_MAX:
        oldest = min(_CACHE.items(), key=lambda kv: kv[1][0])[0]
        _CACHE.pop(oldest, None)
    _CACHE[key] = (now, data)
    return data


def _download(report_id: str, full: bool) -> dict:
    url = f"https://spark.lucko.me/{report_id}?raw=1"
    if full:
        url += "&full=true"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; MC-Copilot/1.0)",
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            raw = resp.read(MAX_FULL_BYTES + 1)
            encoding = (resp.headers.get("Content-Encoding") or "").lower()
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise SparkError("报告不存在或已过期。Spark 的公开数据只保留一段时间，请在服务器上重新生成再试。") from exc
        if exc.code == 400:
            raise SparkError("报告 ID 无效，或这份报告已经过期被清理。") from exc
        if exc.code == 429:
            raise SparkError("Spark 限流了，等一分钟再试。") from exc
        raise SparkError(f"Spark 返回了 {exc.code}，请稍后再试。") from exc
    except urllib.error.URLError as exc:
        raise SparkError("连接 spark.lucko.me 失败，请检查服务器网络，或改用「上传报告 JSON」。") from exc
    except TimeoutError as exc:
        raise SparkError("拉取报告超时，报告可能过大或网络较慢。可以改用「上传报告 JSON」。") from exc

    if encoding == "gzip" or raw[:2] == b"\x1f\x8b":
        try:
            raw = gzip.decompress(raw)
        except OSError as exc:
            raise SparkError("报告压缩数据损坏，请重新生成。") from exc

    if len(raw) > MAX_FULL_BYTES:
        raise SparkError("报告超过 15MB，体积过大。建议缩短采样时间（例如 --timeout 60）后重新生成。")

    try:
        data = json.loads(raw.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        raise SparkError("Spark 返回的数据无法解析，可能不是采样报告。") from exc
    if not isinstance(data, dict):
        raise SparkError("Spark 返回的数据格式不对，可能不是采样报告。")
    return data


def analyze_payload(payload: Any) -> dict:
    """解析用户本地保存的报告 JSON（服务器不能出网时的兜底）。"""
    if isinstance(payload, str):
        if len(payload.encode("utf-8", errors="ignore")) > MAX_UPLOAD_BYTES:
            raise SparkError("上传的 JSON 超过 16MB，请先缩短采样时间再导出。")
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise SparkError("这个文件不是合法的 JSON。") from exc
    if not isinstance(payload, dict):
        raise SparkError("报告内容应该是一个 JSON 对象。")
    if "metadata" not in payload and "threads" not in payload:
        raise SparkError("这份 JSON 里没有 spark 的 metadata / threads 字段，可能不是采样报告。")
    if "threads" in payload and not isinstance(payload.get("threads"), list):
        raise SparkError("报告里的 threads 字段格式不对。")
    return analyze(payload)


# ---------------------------------------------------------------- 元数据

def _metadata(data: dict) -> dict:
    meta = _get(data, "metadata", default={}) or {}
    if isinstance(meta, list):
        meta = {}
    if "platformMetadata" in data or "platform_metadata" in data:
        meta = dict(meta)
        meta.setdefault(
            "platformMetadata",
            _get(data, "platformMetadata", "platform_metadata", default={}),
        )
    return meta


def _platform(meta: dict) -> dict:
    p = _get(meta, "platformMetadata", "platform_metadata", default={}) or {}
    name = _get(p, "name", default="") or ""
    version = _get(p, "version", default="") or ""
    mc = _get(p, "minecraftVersion", "minecraft_version", default="") or ""
    if not mc:
        m = re.search(r"MC:\s*([\d.]+)", version)
        if m:
            mc = m.group(1)
    kind = _get(p, "type", default="")
    if isinstance(kind, int):
        kind = {0: "Server", 1: "Client", 2: "Proxy", 3: "Application"}.get(kind, "")
    kind = kind or ""
    return {
        "name": name,
        "version": version,
        "minecraft": mc,
        "kind": kind,
        "spark_version": _get(p, "sparkVersion", "spark_version", default="") or "",
    }


def _is_proxy(platform: dict) -> bool:
    kind = str(platform.get("kind") or "").lower()
    name = str(platform.get("name") or "").lower()
    if kind == "proxy":
        return True
    return any(k in name for k in ("velocity", "bungeecord", "waterfall", "travertine"))


def _stats(meta: dict, duration_ms: float | None) -> dict:
    s = _get(meta, "platformStatistics", "platform_statistics", default={}) or {}
    out: dict[str, Any] = {}

    tps = _get(s, "tps", default=None)
    if isinstance(tps, dict):
        out["tps"] = {
            "1m": _num(_get(tps, "last1m")),
            "5m": _num(_get(tps, "last5m")),
            "15m": _num(_get(tps, "last15m")),
        }

    mspt = _get(s, "mspt", default=None)
    if isinstance(mspt, dict):
        for key, label in (("last1m", "1m"), ("last5m", "5m")):
            block = _get(mspt, key)
            if isinstance(block, dict):
                out.setdefault("mspt", {})[label] = _num(_get(block, "mean", "median", default=None))
                # 百分位与峰值用来判断「持续过载」还是「偶发尖峰」
                p95 = _num(_get(block, "percentile95", "p95", default=None))
                mx = _num(_get(block, "max", default=None))
                if label == "1m":
                    if p95 is not None:
                        out["mspt"]["p95"] = p95
                    if mx is not None:
                        out["mspt"]["max"] = mx

    players = _get(s, "playerCount", "player_count", default=None)
    if players is not None:
        out["players"] = players

    mem = _get(s, "memory", default=None)
    if isinstance(mem, dict):
        heap = _get(mem, "heap", default=None)
        if isinstance(heap, dict):
            used = _num(_get(heap, "used"))
            total = _num(_get(heap, "max", "total", default=None))
            if used and total:
                out["heap"] = {
                    "used_mb": round(used / 1048576),
                    "total_mb": round(total / 1048576),
                    "pct": round(used / total * 100, 1),
                }

    gc = _get(s, "gc", "garbageCollector", "garbage_collector", default=None)
    if isinstance(gc, dict):
        count = _num(_get(gc, "total", "count", "collections", default=None))
        avg = _num(_get(gc, "avgTime", "avg_time", "mean", default=None))
        block: dict[str, Any] = {"count": int(count) if count is not None else None, "avg_ms": avg}
        if count is not None and avg is not None:
            block["total_ms"] = round(count * avg, 1)
            if duration_ms and duration_ms > 0:
                block["pct"] = round(count * avg / duration_ms * 100, 1)
        if block["count"] is not None or block["avg_ms"] is not None:
            out["gc"] = block
    return out


def _sources(meta: dict) -> dict[str, str]:
    raw = _get(meta, "sources", default={}) or {}
    out: dict[str, str] = {}
    if isinstance(raw, dict):
        for key, val in raw.items():
            if isinstance(val, dict):
                name = _get(val, "name", default=key) or key
                version = _get(val, "version", default="") or ""
                out[str(key)] = f"{name} {version}".strip()
    return out


# ---------------------------------------------------------------- 采样树

def _times(node: dict) -> list[float]:
    """spark 的 times 是分片数组，每个元素是一个采样窗口内命中的毫秒数。"""
    times = _get(node, "times", default=[]) or []
    out: list[float] = []
    if isinstance(times, (list, tuple)):
        for t in times:
            try:
                out.append(float(t))
            except (TypeError, ValueError):
                out.append(0.0)
    return out


def _node_time(node: dict) -> float:
    return float(sum(_times(node)))


def _walk(node: dict, acc: list[dict], depth: int = 0) -> float:
    """遍历调用树。spark 的 times 是包含子调用的累计值，所以自身耗时 = 累计 - 子节点累计。"""
    cls = _get(node, "className", "class_name", default="") or ""
    method = _get(node, "methodName", "method_name", default="") or ""
    inclusive = _node_time(node)
    child_sum = 0.0
    for child in _get(node, "children", default=[]) or []:
        if isinstance(child, dict):
            child_sum += _walk(child, acc, depth + 1)
    self_time = inclusive - child_sum
    if self_time < 0:
        self_time = 0.0
    if cls or method:
        acc.append(
            {
                "class": str(cls),
                "method": str(method),
                "self": self_time,
                "inclusive": inclusive,
                "depth": depth,
            }
        )
    return inclusive


def _merge_frames(thread: dict) -> list[float]:
    """把顶层子节点的分片逐位相加，得到「每个采样窗口的忙碌毫秒数」。"""
    frames = _times(thread)
    if len(frames) >= 2:
        return frames
    merged: list[float] | None = None
    for child in _get(thread, "children", default=[]) or []:
        if not isinstance(child, dict):
            continue
        t = _times(child)
        if not t:
            continue
        if merged is None:
            merged = [0.0] * len(t)
        if len(t) > len(merged):
            merged.extend([0.0] * (len(t) - len(merged)))
        for i, v in enumerate(t):
            merged[i] += v
    return merged or frames


MAIN_NAMES = {"server thread", "main", "server", "craftbukkit"}
JVM_PREFIX = (
    "c2 compiler", "c1 compiler", "gc ", "vm thread", "vm periodic", "reference handler",
    "finalizer", "signal dispatcher", "common-cleaner", "notification thread",
    "process reaper", "destroyjavavm", "attach listener", "sweeper thread",
)
KIND_LABEL = {
    "main": "主线程",
    "network": "网络 IO",
    "async": "异步任务",
    "jvm": "JVM 内部",
    "other": "其他线程",
}


def _thread_kind(name: str) -> str:
    low = (name or "").strip().lower()
    if low in MAIN_NAMES:
        return "main"
    if low.startswith(JVM_PREFIX):
        return "jvm"
    if "netty" in low or low.startswith("io ") or "epoll" in low or "nio" in low:
        return "network"
    if "chunk" in low and "async" in low:
        return "async"
    if any(k in low for k in ("async", "pool", "worker", "executor", "scheduler", "forkjoin")):
        return "async"
    return "other"


def _percentile(sorted_vals: list[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = int(round(p / 100 * (len(sorted_vals) - 1)))
    idx = max(0, min(len(sorted_vals) - 1, idx))
    return sorted_vals[idx]


def _frame_stats(frames: list[float], interval: float | None, duration_ms: float | None) -> dict:
    vals = [v for v in frames if v is not None]
    if len(vals) < 8:
        return {}
    s = sorted(vals)
    median = _percentile(s, 50)
    p95 = _percentile(s, 95)
    mx = s[-1]
    avg = sum(s) / len(s)
    window = interval if interval and interval > 0 else (duration_ms / len(s) if duration_ms else None)
    busy = None
    peak = None
    if window:
        # 用「窗口长度」而不是报告总时长来算占用率：spark 有时只保留部分采样帧，
        # 拿总时长当分母会把 95% 的主线程算成 9%。
        busy = round(sum(s) / (len(s) * window) * 100, 1)
        peak = round(min(mx / window * 100, 100.0), 1)
    if median > 0.01:
        spike_ratio = round(p95 / median, 1)
    else:
        spike_ratio = 99.0 if p95 > 0 else 1.0

    if busy is not None and busy >= 72 and spike_ratio < 1.9:
        mode = "sustained"
    elif spike_ratio >= 2.2 or (median > 0.01 and mx / median >= 3):
        mode = "spiky"
    else:
        mode = "steady"

    return {
        "frames": len(s),
        "median_ms": round(median, 2),
        "p95_ms": round(p95, 2),
        "max_ms": round(mx, 2),
        "avg_ms": round(avg, 2),
        "busy_pct": busy,
        "peak_pct": peak,
        "spike_ratio": spike_ratio,
        "peak_ratio": round(mx / median, 1) if median > 0.01 else spike_ratio,
        "mode": mode,
        "mode_label": {"sustained": "持续过载", "spiky": "偶发尖峰", "steady": "相对平稳"}[mode],
    }


def _attribute(cls: str, class_sources: dict) -> str:
    if not cls:
        return "未知"
    owner = class_sources.get(cls) if isinstance(class_sources, dict) else None
    if owner:
        return str(owner)
    low = cls.lower()
    if low.startswith(("java.", "javax.", "jdk.", "sun.", "kotlin.", "scala.")):
        return "JVM / 语言运行时"
    if low.startswith(("net.minecraft", "com.mojang", "net.minecraftforge", "net.neoforged")):
        return "Minecraft 服务端"
    if low.startswith(("com.velocitypowered", "net.md_5.bungee", "io.github.waterfallmc")):
        return "Velocity / BungeeCord 平台"
    if low.startswith(("org.bukkit", "io.papermc", "com.destroystokyo", "org.spigotmc", "net.md_5")):
        return "Paper / Bukkit 平台"
    if low.startswith("me.lucko.spark"):
        return "Spark 自身"
    if low.startswith(("io.netty", "org.apache", "com.google", "org.jetbrains", "org.slf4j")):
        return "底层库"
    parts = cls.split(".")
    return ".".join(parts[:2]) + ".*" if len(parts) >= 2 else cls


def _analyze_thread(thread: dict, class_sources: dict, duration_ms: float | None, interval: float | None) -> dict | None:
    name = str(_get(thread, "name", default="") or "")
    total = _node_time(thread)
    if total <= 0:
        return None

    acc: list[dict] = []
    for child in _get(thread, "children", default=[]) or []:
        if isinstance(child, dict):
            _walk(child, acc)

    # 同名同类的节点合并，避免树里重复帧分散数据
    merged: dict[tuple[str, str], dict] = {}
    for item in acc:
        key = (item["class"], item["method"])
        if key in merged:
            merged[key]["self"] += item["self"]
            merged[key]["inclusive"] += item["inclusive"]
        else:
            merged[key] = dict(item)

    hot_all: list[dict] = []
    for item in merged.values():
        pct = item["self"] / total * 100
        if pct < 0.4:
            continue
        hot_all.append(
            {
                "class": item["class"],
                "method": item["method"],
                "pct": round(pct, 1),
                "self_ms": round(item["self"], 1),
                "owner": _attribute(item["class"], class_sources),
            }
        )
    hot_all.sort(key=lambda x: x["pct"], reverse=True)

    owners: dict[str, float] = {}
    for item in hot_all:
        if item["pct"] < 0.6:
            continue
        owners[item["owner"]] = owners.get(item["owner"], 0.0) + item["pct"]
    owner_list = [{"name": k, "pct": round(v, 1)} for k, v in owners.items()]
    owner_list.sort(key=lambda x: x["pct"], reverse=True)
    residual = 100 - sum(o["pct"] for o in owner_list)
    if residual > 2:
        owner_list.append({"name": "未归因（线程自身 / 空闲）", "pct": round(residual, 1)})

    frames = _merge_frames(thread)
    profile = _frame_stats(frames, interval, duration_ms)

    return {
        "name": name,
        "kind": _thread_kind(name),
        "total_ms": round(total, 1),
        "thread_self_ms": round(max(total - sum(
            _node_time(c) for c in (_get(thread, "children", default=[]) or []) if isinstance(c, dict)
        ), 0.0), 1),
        "hot_all": hot_all,
        "hot": hot_all[:14],
        "owners": owner_list[:10],
        "profile": profile,
    }


def _analyze_threads(data: dict, class_sources: dict, duration_ms: float | None, interval: float | None) -> list[dict]:
    raw = _get(data, "threads", default=[]) or []
    if not isinstance(raw, list):
        return []
    items: list[dict] = []
    for th in raw:
        if not isinstance(th, dict):
            continue
        item = _analyze_thread(th, class_sources, duration_ms, interval)
        if item:
            items.append(item)
    if not items:
        return []

    items.sort(key=lambda x: (0 if x["kind"] == "main" else 1, -x["total_ms"]))
    # 代理服没有 Server thread，占比最大的线程就是采样主线
    if items[0]["kind"] != "main" and all(x["kind"] != "main" for x in items):
        items[0]["kind"] = "main"

    denom = duration_ms or max(x["total_ms"] for x in items)
    for item in items:
        item["wall_pct"] = round(min(item["total_ms"] / denom * 100, 100.0), 1) if denom else 0.0
        item["kind_label"] = KIND_LABEL.get(item["kind"], "其他线程")
    return items


# ---------------------------------------------------------------- 规则

def _rx(pattern: str) -> re.Pattern:
    return re.compile(pattern)


# 每条规则同时约束：适用平台、归属方、类名、方法名、该热点自身占比。
# 任何一项不满足都不出建议——宁可少说，也不要让人照着错误的方向调参数。
RULES: list[dict] = [
    {
        "id": "entity",
        "title": "实体负载偏高",
        "scope": ("server",),
        "owners": {"Minecraft 服务端", "Paper / Bukkit 平台"},
        "cls": _rx(r"^net\.minecraft\.world\.entity\.|^net\.minecraft\.world\.level\.entity\.|EntityTickList|GoalSelector|EntitySelector"),
        "method": _rx(r"^(tick|aiStep|serverAiStep|travel|forEach|tickNonPassenger|pushEntities)$"),
        "min_pct": 5.0,
        "text": "实体 ticking 占比最大。先看是不是刷怪笼、大型牧场或掉落物堆积：用 /kill @e[type=item] 清理掉落物，"
                "在 spigot.yml 调低 entity-activation-range（monsters 24、animals 24、misc 8），"
                "并把 simulation-distance 降到 6–8。",
    },
    {
        "id": "chunk",
        "title": "区块生成 / 加载压力",
        "scope": ("server",),
        "owners": {"Minecraft 服务端", "Paper / Bukkit 平台"},
        "cls": _rx(r"ChunkMap|ChunkGenerator|ChunkStatus|ServerChunkCache|WorldGenRegion|POIManager|poi\."),
        "method": None,
        "min_pct": 5.0,
        "text": "大量时间花在区块工作上，通常是玩家在探索新地图。用 Chunky 预生成周边区块"
                "（chunky radius 3000 → chunky start），并用 worldborder 限制范围。",
    },
    {
        "id": "blockentity",
        "title": "红石 / 漏斗 / 方块实体",
        "scope": ("server",),
        "owners": {"Minecraft 服务端"},
        "cls": _rx(r"Hopper|Piston|Redstone|Dispenser|Dropper|Observer|BlockEntity|Comparator"),
        "method": _rx(r"^(tick|pushItems|suckItems|tryMoveItems|moveItems|doTick|activate|checkTick|tickBlockEntities)$"),
        "min_pct": 5.0,
        "text": "有机器在持续触发方块更新。定位坐标后和玩家协商限流，或在 paper-world-defaults.yml "
                "调低 hopper 检查频率（hopper-amount / ticks-per-hopper-transfer），并开启红石优化项。",
    },
    {
        "id": "network",
        "title": "网络包处理偏重",
        "scope": ("server", "proxy"),
        "owners": None,
        "cls": _rx(r"net\.minecraft\.server\.network|io\.netty|NetworkManager|PacketEncoder|PacketDecoder|Varint21|Velocity"),
        "method": None,
        "min_pct": 5.0,
        "text": "多与玩家数量或高频发包插件有关。检查是否有插件在每 tick 广播大量数据包，"
                "确认 view-distance 没有开得过高，并看一下服务器的上行带宽是否打满。",
    },
    {
        "id": "save",
        "title": "世界保存 / 磁盘 IO",
        "scope": ("server",),
        "owners": {"Minecraft 服务端", "Paper / Bukkit 平台"},
        "cls": _rx(r"RegionFile|ChunkStorage|SaveAll|SavedData|IOWorker|StorageIo|RegionFileStorage|ChunkSerializer"),
        "method": _rx(r"^(save|saveAll|saveToDisk|write|flush|close|store|serialize)$"),
        "min_pct": 5.0,
        "text": "保存耗时偏高，常见于机械硬盘或云盘 IO 被限速。可开启 sync-chunk-writes=false，"
                "把自动保存间隔调长（ticks-per-autosave），并把世界目录放到本地 SSD 上。",
    },
    {
        "id": "blockstate",
        "title": "方块状态查询密集",
        "scope": ("server",),
        "owners": {"Minecraft 服务端", "Paper / Bukkit 平台"},
        "cls": _rx(r"CraftBlock|BlockState|BlockGetter|LevelChunk|CraftWorld"),
        "method": _rx(r"^(getBlock|getBlockState|getType|isEmpty|isAir)$"),
        "min_pct": 6.0,
        "text": "常见于领地、保护或反作弊插件频繁查询方块。检查这类插件的版本，"
                "缩小它的监听范围，或换用带缓存的实现。",
    },
]


def _rule_hit(rule: dict, hot: list[dict]) -> dict | None:
    best = None
    for h in hot:
        if h["pct"] < rule["min_pct"]:
            continue
        if rule["owners"] and h["owner"] not in rule["owners"]:
            continue
        if not rule["cls"].search(h["class"]):
            continue
        if rule["method"] and not rule["method"].search(h["method"]):
            continue
        if best is None or h["pct"] > best["pct"]:
            best = h
    return best


# ---------------------------------------------------------------- 采样质量

def _quality(platform: dict, stats: dict, duration: int | None, tree: dict, scope: str) -> dict:
    issues: list[dict] = []
    if not tree:
        issues.append(
            {
                "level": "info",
                "text": "这份数据只有概览，没有采样树：能看 TPS / MSPT / 内存，但定位不到具体热点。"
                        "用 /spark profiler start --timeout 120 重新采样，或上传完整报告 JSON。",
            }
        )
    else:
        if duration is None:
            issues.append({"level": "warn", "text": "报告没有起止时间，无法判断采样时长，结论按「仅供参考」看待。"})
        elif duration < 15:
            issues.append({"level": "bad", "text": f"只采样了 {duration} 秒，样本太少，一个偶发尖峰就能带偏结论。"})
        elif duration < 45:
            issues.append({"level": "warn", "text": f"采样 {duration} 秒，短于建议的 60 秒；偶发卡顿容易被平均掉。"})
        players = stats.get("players")
        if players == 0:
            issues.append({"level": "warn", "text": "采样时 0 人在线。空服的负载和真实情况差别很大，建议有玩家在线时重采。"})
        frames = (tree.get("profile") or {}).get("frames") or 0
        if 0 < frames < 20:
            issues.append({"level": "warn", "text": f"只有 {frames} 个采样窗口，尖峰与持续过载的判断不可靠。"})
    if scope == "proxy":
        issues.append(
            {
                "level": "info",
                "text": "这是代理服报告：没有世界、区块和实体，只有网络与插件线程。"
                        "实体 / 区块类建议在这里不适用。",
            }
        )
    level = "ok"
    for it in issues:
        if it["level"] == "bad":
            level = "bad"
            break
        if it["level"] == "warn":
            level = "warn"
        elif level == "ok":
            level = "info"
    return {"level": level, "issues": issues}


# ---------------------------------------------------------------- 建议

PLATFORM_OWNERS = (
    "Minecraft", "Paper", "Bukkit", "Velocity", "BungeeCord", "JVM", "Spark",
    "底层库", "未知", "java", "net.minecraft", "未归因",
)


def _suggest(platform: dict, stats: dict, threads: list[dict], scope: str) -> list[dict]:
    tips: list[dict] = []
    tps = (stats.get("tps") or {}).get("1m")
    mspt = (stats.get("mspt") or {}).get("1m")
    main = threads[0] if threads else {}
    profile = main.get("profile") or {}
    mode = profile.get("mode")

    if tps is not None and tps < 19.0:
        tips.append(
            {
                "level": "warn",
                "title": f"最近 1 分钟 TPS {tps}，已经在掉刻",
                "text": "先确认采样期间是否真的卡顿；如果 TPS 长期低于 18，按下面的热点逐项处理。",
            }
        )
    if mspt is not None and mspt > 50:
        if mode == "spiky":
            text = ("MSPT 均值超过 50ms，但大多数 tick 并不慢——是偶发尖峰把平均值拉高了。"
                    "优先查周期性任务：自动保存、区块加载、GC、定时扫描类插件。")
        elif mode == "sustained":
            text = "MSPT 均值超过 50ms，且每个 tick 都慢——属于持续过载。先把占比最高的模块压下去，再谈优化细节。"
        else:
            text = "单 tick 超过 50ms 就会掉 TPS。看下面占比最高的模块，先把最大的一块压下去。"
        tips.append({"level": "warn", "title": f"MSPT {mspt}ms，超过 50ms 的目标线", "text": text})

    gc = stats.get("gc") or {}
    gc_pct = gc.get("pct")
    if gc_pct is not None and gc_pct >= 8:
        tips.append(
            {
                "level": "warn" if gc_pct >= 15 else "info",
                "title": f"GC 占用了约 {gc_pct}% 的运行时间",
                "text": "垃圾回收停顿会表现为周期性卡顿，且在调用树里看不到。先确认 -Xmx 是否合理（建议 4–8G），"
                        "再检查插件是否频繁创建大对象；堆使用率长期超过 85% 时，考虑调大堆或排查内存泄漏。",
                "evidence": f"{gc.get('count')} 次 · 平均 {gc.get('avg_ms')}ms",
            }
        )

    seen: set[str] = set()
    for th in threads:
        for rule in RULES:
            if scope not in rule["scope"]:
                continue
            if rule["id"] in seen:
                continue
            hit = _rule_hit(rule, th["hot_all"])
            if not hit:
                continue
            seen.add(rule["id"])
            title = rule["title"]
            if th["kind"] != "main":
                title += f"（{th['name']} 线程）"
            tips.append(
                {
                    "level": "info",
                    "title": title,
                    "text": rule["text"],
                    "evidence": f"{hit['class'].split('.')[-1]}.{hit['method']} {hit['pct']}%",
                }
            )

    # 插件归因：只看主线程。异步线程的插件归属放到下面单独说，
    # 否则会出现「某插件占用 100% 某个小线程」这种正确但没用的结论。
    plugin_tip = None
    if threads:
        for owner in (threads[0].get("owners") or [])[:6]:
            name = owner["name"]
            if owner["pct"] >= 12 and not name.startswith(PLATFORM_OWNERS):
                plugin_tip = {
                    "level": "warn",
                    "title": f"{name} 占用 {owner['pct']}% 主线程时间",
                    "text": "这个插件是主要开销来源。先升级到最新版，再看它的配置里有没有过大的扫描范围"
                            "或过短的定时任务，最后考虑替换同类插件。",
                    "evidence": f"归属统计 · {owner['pct']}%",
                }
                break
    if plugin_tip:
        tips.append(plugin_tip)

    # 异步线程：要么被某个插件占满，要么就是单纯的异步负载
    for th in threads[1:]:
        if th["wall_pct"] < 8:
            continue
        top_owner = (th.get("owners") or [{}])[0]
        oname = str(top_owner.get("name") or "")
        if oname and not oname.startswith(PLATFORM_OWNERS) and (top_owner.get("pct") or 0) >= 40:
            tips.append(
                {
                    "level": "warn",
                    "title": f"{oname} 把「{th['name']}」线程占满了",
                    "text": "主线程可能并不忙，但这个插件的异步任务一直在跑，会抢 CPU 并拖慢整个进程。"
                            "检查它的异步任务频率与单次耗时，必要时降低频率或换实现。",
                    "evidence": f"{th['name']} · 墙钟 {th['wall_pct']}%",
                }
            )
            break
        if th["kind"] in ("async", "network") and th["wall_pct"] >= 15:
            top = (th.get("hot") or [{}])[0]
            tips.append(
                {
                    "level": "info",
                    "title": f"{th['name']} 线程占了约 {th['wall_pct']}% 的墙钟时间",
                    "text": "主线程看起来不忙，但异步线程很重。检查插件是否有高频异步任务（数据库、计分板、"
                            "定时扫描），这类开销不会体现在主线程热点里。",
                    "evidence": f"{top.get('class', '').split('.')[-1]}.{top.get('method', '')}",
                }
            )
            break

    if not tips:
        main_busy = (threads[0].get("profile") or {}).get("busy_pct") if threads else None
        if (main_busy is not None and main_busy >= 70) or (mspt is not None and mspt > 50):
            tips.append(
                {
                    "level": "warn",
                    "title": "主线程几乎占满，但时间分散在大量小方法里",
                    "text": "没有哪个方法特别突出，说明是大量实体、区块、插件叠加出来的总量压力，"
                            "而不是单个 bug。优先减少总负载：降 simulation-distance 与 view-distance、"
                            "限制实体数量、预生成区块，再逐个关插件做二分排查。",
                    "evidence": f"主线程占用约 {main_busy}%" if main_busy is not None else None,
                }
            )
        else:
            tips.append(
                {
                    "level": "ok",
                    "title": "没有发现明显的单点热点",
                    "text": "主线程时间分布比较均匀。如果玩家仍反馈卡顿，可能是网络延迟、客户端帧率"
                            "或 GC 停顿，建议同时跑 /spark gcmonitor 和 /spark ping 对照。",
                }
            )

    tips.sort(key=lambda t: 0 if t["level"] == "warn" else 1)
    return tips[:7]


# ---------------------------------------------------------------- 入口

def analyze(data: dict) -> dict:
    """把 Spark 原始数据整理成前端可直接渲染的结构。"""
    meta = _metadata(data)
    platform = _platform(meta)
    sources = _sources(meta)

    start = _get(meta, "startTime", "start_time", default=None)
    end = _get(meta, "endTime", "end_time", default=None)
    duration = None
    try:
        if start and end:
            duration = round((float(end) - float(start)) / 1000)
    except (TypeError, ValueError):
        duration = None

    duration_ms = duration * 1000 if duration else None
    stats = _stats(meta, duration_ms)
    scope = "proxy" if _is_proxy(platform) else "server"
    interval = _num(_get(meta, "interval", default=None))
    class_sources = _get(data, "classSources", "class_sources", default={}) or {}

    threads = _analyze_threads(data, class_sources, duration_ms, interval)
    main = threads[0] if threads else {}

    tree: dict[str, Any] = {}
    if main:
        tree = {
            "thread": main["name"],
            "kind": main["kind"],
            "total_ms": main["total_ms"],
            "wall_pct": main["wall_pct"],
            "hot": main["hot"],
            "owners": main["owners"],
            "profile": main["profile"],
            "thread_count": len(threads),
        }

    windows = _get(data, "timeWindows", "time_windows", default=[]) or []
    quality = _quality(platform, stats, duration, tree, scope)

    # 对外只保留轻量线程信息，完整 hot 列表只在主线程里给
    thread_brief = [
        {
            "name": t["name"],
            "kind": t["kind"],
            "kind_label": t["kind_label"],
            "total_ms": t["total_ms"],
            "wall_pct": t["wall_pct"],
            "hot": [{"class": h["class"], "method": h["method"], "pct": h["pct"]} for h in t["hot"][:3]],
        }
        for t in threads
        if t["wall_pct"] >= 1.0
    ][:8]

    return {
        "ok": True,
        "scope": scope,
        "platform": platform,
        "stats": stats,
        "duration": duration,
        "interval": interval,
        "windows": len(windows) if isinstance(windows, list) else 0,
        "plugins": [v for _, v in list(sources.items())[:40]],
        "plugin_count": len(sources),
        "threads": thread_brief,
        "thread_count": len(threads),
        "profile": main.get("profile") or {},
        "tree": tree,
        "quality": quality,
        "tips": _suggest(platform, stats, threads, scope) if threads else [],
        "has_tree": bool(tree),
    }
