"""Spark 性能报告解析：拉取报告、聚合调用树、归因到插件/服务端模块。

Spark 报告数据来自 https://spark.lucko.me/{id}?raw=1[&full=true]
- 不带 full 只返回元数据（平台、TPS、MSPT、插件列表），几十 KB
- 带 full 返回完整采样树，可能几十 MB，因此这里限制大小并做降级
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Any

SPARK_HOST_RE = re.compile(r"spark\.lucko\.me/([A-Za-z0-9]+)")
ID_RE = re.compile(r"^[A-Za-z0-9]{6,24}$")

MAX_FULL_BYTES = 15 * 1024 * 1024
TIMEOUT = 25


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


def fetch(report_id: str, full: bool = False) -> dict:
    url = f"https://spark.lucko.me/{report_id}?raw=1"
    if full:
        url += "&full=true"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; MC-Copilot/1.0)",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            raw = resp.read(MAX_FULL_BYTES + 1)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise SparkError("报告不存在或已过期。Spark 的公开数据只保留一段时间，请在服务器上重新生成再试。") from exc
        if exc.code == 400:
            raise SparkError("报告 ID 无效，或这份报告已经过期被清理。") from exc
        raise SparkError(f"Spark 返回了 {exc.code}，请稍后再试。") from exc
    except urllib.error.URLError as exc:
        raise SparkError("连接 spark.lucko.me 失败，请检查服务器网络。") from exc
    except TimeoutError as exc:
        raise SparkError("拉取报告超时，报告可能过大或网络较慢。") from exc

    if len(raw) > MAX_FULL_BYTES:
        raise SparkError("报告超过 15MB，体积过大。建议缩短采样时间（例如 --timeout 60）后重新生成。")

    try:
        return json.loads(raw.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        raise SparkError("Spark 返回的数据无法解析，可能不是采样报告。") from exc


# ---------------------------------------------------------------- 元数据

def _metadata(data: dict) -> dict:
    meta = _get(data, "metadata", default={}) or {}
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
    return {
        "name": name,
        "version": version,
        "minecraft": mc,
        "kind": kind,
        "spark_version": _get(p, "sparkVersion", "spark_version", default="") or "",
    }


def _stats(meta: dict) -> dict:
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
                out["heap"] = {"used_mb": round(used / 1048576), "total_mb": round(total / 1048576)}
    return out


def _num(v: Any) -> float | None:
    try:
        if v is None:
            return None
        return round(float(v), 2)
    except (TypeError, ValueError):
        return None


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

def _node_time(node: dict) -> float:
    times = _get(node, "times", default=[]) or []
    try:
        return float(sum(float(t) for t in times))
    except (TypeError, ValueError):
        return 0.0


def _walk(node: dict, acc: list[dict], depth: int = 0) -> float:
    """遍历调用树。spark 的 times 是包含子调用的累计值，所以自身耗时 = 累计 - 子节点累计。"""
    cls = _get(node, "className", "class_name", default="") or ""
    method = _get(node, "methodName", "method_name", default="") or ""
    inclusive = _node_time(node)
    child_sum = 0.0
    for child in _get(node, "children", default=[]) or []:
        child_sum += _walk(child, acc, depth + 1)
    self_time = inclusive - child_sum
    if self_time < 0:
        self_time = 0.0
    if cls or method:
        acc.append(
            {
                "class": cls,
                "method": method,
                "self": self_time,
                "inclusive": inclusive,
                "depth": depth,
            }
        )
    return inclusive


def _pick_thread(threads: list[dict]) -> dict | None:
    if not threads:
        return None
    best = None
    best_time = -1.0
    for th in threads:
        name = (_get(th, "name", default="") or "").lower()
        t = _node_time(th)
        if name in ("server thread", "main"):
            return th
        if t > best_time:
            best_time = t
            best = th
    return best


def _analyze_tree(data: dict) -> dict:
    threads = _get(data, "threads", default=[]) or []
    if not isinstance(threads, list) or not threads:
        return {}

    thread = _pick_thread(threads)
    if not thread:
        return {}

    acc: list[dict] = []
    children_total = 0.0
    for child in _get(thread, "children", default=[]) or []:
        children_total += _walk(child, acc)

    thread_total = _node_time(thread)
    total = max(children_total, thread_total)
    if total <= 0:
        return {}

    # 同名同类的节点合并，避免树里重复帧分散数据
    merged: dict[tuple[str, str], dict] = {}
    for item in acc:
        key = (item["class"], item["method"])
        if key in merged:
            merged[key]["self"] += item["self"]
            merged[key]["inclusive"] += item["inclusive"]
        else:
            merged[key] = dict(item)

    class_sources = _get(data, "classSources", "class_sources", default={}) or {}

    def attribute(cls: str) -> str:
        if not cls:
            return "未知"
        owner = class_sources.get(cls) if isinstance(class_sources, dict) else None
        if owner:
            return str(owner)
        low = cls.lower()
        if low.startswith(("java.", "javax.", "jdk.", "sun.", "kotlin.")):
            return "JVM / 语言运行时"
        if low.startswith(("net.minecraft", "com.mojang", "net.minecraftforge", "net.neoforged")):
            return "Minecraft 服务端"
        if low.startswith(("org.bukkit", "io.papermc", "com.destroystokyo", "org.spigotmc", "net.md_5")):
            return "Paper / Bukkit 平台"
        if low.startswith("me.lucko.spark"):
            return "Spark 自身"
        if low.startswith(("io.netty", "org.apache", "com.google", "org.jetbrains")):
            return "底层库"
        parts = cls.split(".")
        return ".".join(parts[:2]) + ".*" if len(parts) >= 2 else cls

    hot = []
    for item in merged.values():
        pct = item["self"] / total * 100
        if pct < 0.6:
            continue
        hot.append(
            {
                "class": item["class"],
                "method": item["method"],
                "pct": round(pct, 1),
                "owner": attribute(item["class"]),
                "minecraft": item["class"].startswith(("net.minecraft", "com.mojang")),
            }
        )
    hot.sort(key=lambda x: x["pct"], reverse=True)

    # 按归属聚合
    owners: dict[str, float] = {}
    for item in hot:
        owners[item["owner"]] = owners.get(item["owner"], 0.0) + item["pct"]
    owner_list = [{"name": k, "pct": round(v, 1)} for k, v in owners.items()]
    owner_list.sort(key=lambda x: x["pct"], reverse=True)
    residual = 100 - sum(o["pct"] for o in owner_list)
    if residual > 2:
        owner_list.append({"name": "未归因（线程自身/空闲）", "pct": round(residual, 1)})

    return {
        "thread": _get(thread, "name", default="") or "",
        "total_ms": round(total, 1),
        "hot": hot[:14],
        "owners": owner_list[:10],
    }


# ---------------------------------------------------------------- 建议

RULES = [
    (
        ("net.minecraft.world.entity", "entity.tick", "EntityTickList", "LevelChunk.entity"),
        "实体负载偏高",
        "实体 ticking 占比最大。先看是不是刷怪笼/大型牧场/掉落物堆积：用 /kill @e[type=item] 清理掉落物，"
        "在 spigot.yml 调低 entity-activation-range（monsters 24、animals 24、misc 8），"
        "并把 simulation-distance 降到 6–8。",
    ),
    (
        ("ChunkMap", "ChunkGenerator", "ChunkStatus", "chunk.load", "poi."),
        "区块生成/加载压力",
        "大量时间花在区块工作上，通常是玩家在探索新地图。用 Chunky 预生成周边区块"
        "（chunky radius 3000 → chunky start），并设 worldborder 限制范围。",
    ),
    (
        ("hopper", "Hopper", "redstone", "Piston", "BlockEntity"),
        "红石 / 漏斗 / 方块实体",
        "有机器在持续触发方块更新。定位坐标后和玩家协商限流，或在 paper-world-defaults.yml "
        "调低 hopper 检查频率、开启红石优化项。",
    ),
    (
        ("net.minecraft.server.network", "io.netty", "Connection", "Packet"),
        "网络包处理偏重",
        "多与玩家数量或高频发包插件有关。检查是否有插件在每 tick 广播大量数据包，"
        "并确认没有把 view-distance 开得过高。",
    ),
    (
        ("System.gc", "GarbageCollector", "GC."),
        "垃圾回收停顿",
        "GC 占比高说明堆内存吃紧或对象分配过快。先确认 -Xmx 是否合理（建议 4–8G），"
        "再检查是否有插件频繁创建大对象。",
    ),
    (
        ("save", "SaveAll", "RegionFile", "ChunkStorage"),
        "世界保存 / 磁盘 IO",
        "保存耗时偏高，常见于机械硬盘或云盘 IO 被限速。可开启 sync-chunk-writes=false，"
        "并把自动保存间隔调长。",
    ),
    (
        ("getBlock", "BlockState", "craftbukkit"),
        "方块状态查询密集",
        "常见于领地/保护类插件频繁查询方块。检查该类插件版本，或缩小其监听范围。",
    ),
]


def _suggest(stats: dict, tree: dict) -> list[dict]:
    tips: list[dict] = []
    tps = (stats.get("tps") or {}).get("1m")
    mspt = (stats.get("mspt") or {}).get("1m")

    if tps is not None and tps < 19.0:
        tips.append(
            {
                "level": "warn",
                "title": f"最近 1 分钟 TPS {tps}，已经在掉刻",
                "text": "先确认采样期间是否真的卡顿；如果 TPS 长期低于 18，按下面的热点逐项处理。",
            }
        )
    if mspt is not None and mspt > 50:
        tips.append(
            {
                "level": "warn",
                "title": f"MSPT {mspt}ms，超过 50ms 的目标线",
                "text": "单 tick 超过 50ms 就会掉 TPS。看下面占比最高的模块，先把最大的一块压下去。",
            }
        )

    hot = tree.get("hot") or []
    joined = " | ".join(f"{h['class']}.{h['method']}" for h in hot[:20])
    for keys, title, text in RULES:
        if any(k in joined for k in keys):
            tips.append({"level": "info", "title": title, "text": text})

    # 插件归因：非平台、非 MC 的第三方包
    for owner in (tree.get("owners") or [])[:6]:
        name = owner["name"]
        if owner["pct"] >= 12 and not name.startswith(
            ("Minecraft", "Paper", "JVM", "Spark", "底层库", "未知", "java", "net.minecraft")
        ):
            tips.append(
                {
                    "level": "warn",
                    "title": f"{name} 占用 {owner['pct']}% 主线程时间",
                    "text": "这个插件是主要开销来源。先升级到最新版，再看它的配置里有没有"
                    "过大的扫描范围或过短的定时任务，最后考虑替换同类插件。",
                }
            )
            break

    if not tips:
        tips.append(
            {
                "level": "ok",
                "title": "没有发现明显的单点热点",
                "text": "主线程时间分布比较均匀。如果玩家仍反馈卡顿，可能是网络延迟、客户端帧率"
                "或 GC 停顿，建议同时跑 /spark gcmonitor 和 /spark ping 对照。",
            }
        )
    return tips[:6]


# ---------------------------------------------------------------- 入口

def analyze(data: dict) -> dict:
    """把 Spark 原始数据整理成前端可直接渲染的结构。"""
    meta = _metadata(data)
    platform = _platform(meta)
    stats = _stats(meta)
    sources = _sources(meta)
    tree = _analyze_tree(data) if _get(data, "threads", default=None) else {}

    start = _get(meta, "startTime", "start_time", default=None)
    end = _get(meta, "endTime", "end_time", default=None)
    duration = None
    try:
        if start and end:
            duration = round((float(end) - float(start)) / 1000)
    except (TypeError, ValueError):
        duration = None

    windows = _get(data, "timeWindows", "time_windows", default=[]) or []
    interval = _get(meta, "interval", default=None)

    return {
        "ok": True,
        "platform": platform,
        "stats": stats,
        "duration": duration,
        "interval": interval,
        "windows": len(windows) if isinstance(windows, list) else 0,
        "plugins": [v for _, v in list(sources.items())[:40]],
        "plugin_count": len(sources),
        "tree": tree,
        "tips": _suggest(stats, tree) if tree else [],
        "has_tree": bool(tree),
    }
