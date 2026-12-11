"""Minecraft 服务端配置体检。

只做静态文本解析，不执行任何内容、不联网。支持：
  - server.properties
  - paper-global.yml / paper-world-defaults.yml（Paper 1.19+）
  - paper.yml（Paper 1.16–1.18 旧结构）
  - spigot.yml
  - bukkit.yml

每条规则给出：当前值 → 建议值 → 为什么 → 可直接复制的修复行。
"""

from __future__ import annotations

import re
from typing import Any

SEVERITY_WEIGHT = {"high": 14, "medium": 7, "low": 3, "info": 0}
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2, "info": 3}
SEVERITY_LABEL = {"high": "高风险", "medium": "建议调整", "low": "可选优化", "info": "提示"}


# ---------------------------------------------------------------- 解析

def parse_properties(text: str) -> dict[str, str]:
    """server.properties 是 key=value，允许 # 注释与行尾空白。"""
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "!")):
            continue
        if "=" in line:
            key, _, val = line.partition("=")
        elif ":" in line:
            key, _, val = line.partition(":")
        else:
            continue
        key = key.strip()
        if key:
            out[key] = val.strip()
    return out


def parse_yaml_lite(text: str) -> dict[str, Any]:
    """极简 YAML 解析：只处理缩进映射与标量，忽略列表项。

    配置体检只需要标量键值，够用且不引入 PyYAML 的对象构造风险。
    """
    root: dict[str, Any] = {}
    stack: list[tuple[int, dict[str, Any]]] = [(-1, root)]
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        body = raw.strip()
        if body.startswith("- ") or body == "-":
            continue
        if ":" not in body:
            continue
        key, _, val = body.partition(":")
        key = key.strip().strip("'\"")
        val = val.strip()
        if not key:
            continue
        if val and not val.startswith(("'", '"')):
            val = re.sub(r"\s+#.*$", "", val)
        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]
        if val == "":
            node: dict[str, Any] = {}
            parent[key] = node
            stack.append((indent, node))
        else:
            parent[key] = val.strip("'\"")
    return root


def _flatten(node: Any, prefix: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    if isinstance(node, dict):
        for k, v in node.items():
            path = f"{prefix}.{k}" if prefix else str(k)
            out.update(_flatten(v, path))
    else:
        if prefix:
            out[prefix] = str(node)
    return out


def _lookup(flat: dict[str, str], key: str) -> str | None:
    """按叶子键名查找，兼容 paper.yml 与 paper-global.yml 两种层级。"""
    if key in flat:
        return flat[key]
    for path, val in flat.items():
        if path.split(".")[-1] == key:
            return val
    return None


def _as_int(val: str | None) -> int | None:
    if val is None:
        return None
    try:
        return int(float(str(val).strip()))
    except (TypeError, ValueError):
        return None


def _as_bool(val: str | None) -> bool | None:
    if val is None:
        return None
    s = str(val).strip().lower()
    if s in ("true", "yes", "on", "1"):
        return True
    if s in ("false", "no", "off", "0"):
        return False
    return None


# ---------------------------------------------------------------- 文件识别

def detect_kind(name: str, text: str) -> str:
    low = name.lower()
    if low.endswith(".properties") or "server.properties" in low:
        return "server.properties"
    if "paper-global" in low or "paper-world-default" in low:
        return "paper-global.yml"
    if low.endswith("paper.yml") or low.endswith("paper.yaml"):
        return "paper.yml"
    if low.endswith("spigot.yml") or low.endswith("spigot.yaml"):
        return "spigot.yml"
    if low.endswith("bukkit.yml") or low.endswith("bukkit.yaml"):
        return "bukkit.yml"
    head = text[:4000]
    if re.search(r"^[A-Za-z0-9_.\-]+\s*=", head, re.MULTILINE) and ":" not in head.split("\n")[0]:
        return "server.properties"
    if "world-settings:" in head:
        return "spigot.yml"
    if "spawn-limits:" in head:
        return "bukkit.yml"
    return "unknown"


# ---------------------------------------------------------------- 规则

def _issue(
    rid: str, severity: str, title: str, key: str, current: str,
    recommend: str, why: str, fix: str, file: str,
) -> dict[str, Any]:
    return {
        "id": rid, "severity": severity, "severity_label": SEVERITY_LABEL[severity],
        "title": title, "key": key, "current": current, "recommend": recommend,
        "why": why, "fix": fix, "file": file,
    }


def _check_properties(props: dict[str, str]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    f = "server.properties"

    view = _as_int(props.get("view-distance"))
    if view is not None:
        if view >= 16:
            issues.append(_issue(
                "view-distance", "high", "视距远高于常用值",
                "view-distance", str(view), "6 – 8",
                "视距每提高 1，同时加载的区块面积呈平方增长。16 视距下单个玩家周围约 1089 个区块，"
                "内存、区块加载和实体 tick 都会成倍上升，人多时直接拖垮 TPS。",
                "view-distance=8", f))
        elif view > 10:
            issues.append(_issue(
                "view-distance", "medium", "视距偏高",
                "view-distance", str(view), "6 – 8",
                "10 以上对多数服务器收益很低，玩家真正能看清的距离有限，代价却是持续的主线程与内存开销。",
                "view-distance=8", f))

    sim = _as_int(props.get("simulation-distance"))
    if sim is not None and view is not None and sim > view:
        issues.append(_issue(
            "sim-distance", "medium", "模拟距离大于视距",
            "simulation-distance", str(sim), f"≤ {view}",
            "超出视距的区块不渲染、不可见，但仍在跑实体与红石逻辑。这部分开销完全浪费，"
            "还会让玩家遇到「看不见却被打」的怪现象。",
            f"simulation-distance={max(4, min(view, 8))}", f))

    mtt = _as_int(props.get("max-tick-time"))
    if mtt is not None and mtt < 0:
        issues.append(_issue(
            "max-tick-time", "high", "Watchdog 被关闭",
            "max-tick-time", "-1", "60000",
            "设为 -1 后看门狗不再监控主线程。服务端一旦卡死会一直挂着不退出、不重启，"
            "表现出来就是「服务器在线但所有人都进不去」，只能手动 kill。",
            "max-tick-time=60000", f))

    sync = _as_bool(props.get("sync-chunk-writes"))
    if sync is True:
        issues.append(_issue(
            "sync-chunk-writes", "low", "区块保存同步刷盘",
            "sync-chunk-writes", "true", "false",
            "每次存档都等待磁盘落盘，自动保存的瞬间会集中卡顿。关闭可明显减少 TPS 抖动，"
            "代价是断电时最多丢失最近几秒的存档（正常关机不受影响）。",
            "sync-chunk-writes=false", f))

    nct = _as_int(props.get("network-compression-threshold"))
    if nct is not None:
        if nct < 0:
            issues.append(_issue(
                "compress", "high", "网络压缩已关闭",
                "network-compression-threshold", str(nct), "256",
                "关闭压缩后每个数据包都按原样发送，区块数据能放大数倍。玩家一多上行带宽直接打满，"
                "表现为全员高延迟、方块加载慢。",
                "network-compression-threshold=256", f))
        elif nct == 0:
            issues.append(_issue(
                "compress", "low", "压缩所有数据包",
                "network-compression-threshold", "0", "256",
                "阈值 0 意味着连几个字节的小包也走压缩，CPU 开销明显上升，收益却接近零。",
                "network-compression-threshold=256", f))
        elif nct > 512:
            issues.append(_issue(
                "compress", "low", "压缩阈值偏高",
                "network-compression-threshold", str(nct), "256",
                "阈值越高，越多中等大小的数据包不被压缩，带宽占用上升。",
                "network-compression-threshold=256", f))

    online = _as_bool(props.get("online-mode"))
    if online is False:
        issues.append(_issue(
            "online-mode", "high", "正版验证已关闭",
            "online-mode", "false", "true（或启用代理转发）",
            "关闭后任何人都能用任意 ID 进入，包括你的管理员名字。除非前面有 Velocity / BungeeCord "
            "并且已配置 forwarding secret，否则等于把服务器交给公网。",
            "online-mode=true", f))

    rcon_on = _as_bool(props.get("enable-rcon"))
    rcon_pw = (props.get("rcon.password") or "").strip()
    if rcon_on is True:
        if len(rcon_pw) < 8:
            issues.append(_issue(
                "rcon", "high", "RCON 密码过弱",
                "rcon.password", (f"{len(rcon_pw)} 位" if rcon_pw else "空"), "≥ 16 位随机串",
                "RCON 是服务端控制台，拿到密码等于拿到后台执行权限。弱密码 + 25575 端口暴露，"
                "是服务器被挂马、被清档最常见的原因之一。",
                "rcon.password=换成16位以上随机串；并确认安全组未放行 25575", f))
        else:
            issues.append(_issue(
                "rcon", "info", "RCON 已开启",
                "enable-rcon", "true", "确认 25575 不对公网开放",
                "如果面板或监控需要 RCON，只允许本机或面板 IP 访问，不要放进公网安全组。",
                "# 检查：ss -tlnp | grep 25575", f))

    query = _as_bool(props.get("enable-query"))
    if query is True:
        issues.append(_issue(
            "query", "low", "Query 对外暴露信息",
            "enable-query", "true", "false（除非需要面板统计）",
            "Query 会向公网返回版本、插件列表、玩家名单，常被扫描器用来找可攻击目标。",
            "enable-query=false", f))

    spawn = _as_int(props.get("spawn-protection"))
    if spawn is not None and spawn > 0:
        issues.append(_issue(
            "spawn-protection", "info", "出生点保护占用领地",
            "spawn-protection", str(spawn), "0",
            "默认 16 会让非 OP 在出生点周围无法放置和破坏方块，常被误认为「地皮插件坏了」。"
            "现在一般交给领地/保护区插件管理。",
            "spawn-protection=0", f))

    # 既没正版验证又没白名单：等于把服务器交给公网扫描器
    wl = _as_bool(props.get("white-list"))
    if wl is False and online is False:
        issues.append(_issue(
            "open-server", "high", "服务器完全开放（无正版验证 + 无白名单）",
            "white-list", "false", "true",
            "在线模式关闭后任何人都能冒用任意 ID，包括管理员。如果再没有白名单，"
            "扫描器可以直接进服破坏、刷物品、甚至通过插件漏洞拿到控制台。",
            "white-list=true\nenforce-whitelist=true", f))

    sp = _as_bool(props.get("enforce-secure-profile"))
    if sp is False:
        issues.append(_issue(
            "secure-profile", "low", "聊天签名校验已关闭",
            "enforce-secure-profile", "false", "true",
            "关闭后 1.19+ 客户端可以不携带签名发送聊天，其他人能伪造玩家发言，"
            "在需要举报取证的服务器上会失去可信记录。",
            "enforce-secure-profile=true", f))

    idle = _as_int(props.get("player-idle-timeout"))
    if idle == 0:
        issues.append(_issue(
            "idle", "info", "挂机不自动踢出",
            "player-idle-timeout", "0", "按需设置（如 30）",
            "公开服开着 0 会让挂机玩家长期占用内存与实体 tick，人满时进不来。",
            "player-idle-timeout=30", f))

    return issues


def _check_paper(flat: dict[str, str], file: str) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []

    auto_save = _as_int(_lookup(flat, "max-auto-save-chunks-per-tick"))
    if auto_save is not None and auto_save > 16:
        issues.append(_issue(
            "paper-autosave", "medium", "每 tick 自动保存区块过多",
            "max-auto-save-chunks-per-tick", str(auto_save), "8 – 12",
            "自动保存是同步写盘，单 tick 处理太多区块会造成周期性卡顿（表现为每几十秒一次 TPS 尖刺）。",
            "chunks:\n  max-auto-save-chunks-per-tick: 8", file))

    ent_vals = [v for p, v in flat.items() if ".entity-per-chunk-save-limit." in "." + p]
    ent_limited = any(_as_int(v) not in (None, -1) for v in ent_vals)
    if not ent_limited:
        issues.append(_issue(
            "paper-entity-save", "low", "存档未限制每区块实体数",
            "entity-per-chunk-save-limit", "未设置", "20 – 30",
            "刷怪塔、掉落物堆叠会让单个区块存下上千实体，存档文件迅速膨胀，"
            "读档和备份都变慢，严重时启动要几分钟。",
            "environment:\n  entity-per-chunk-save-limit:\n    item: 24\n    experience_orb: 24\n    armor_stand: 8", file))

    joins = _as_int(_lookup(flat, "max-joins-per-tick"))
    if joins is not None and joins > 10:
        issues.append(_issue(
            "paper-joins", "low", "同 tick 允许加入人数过多",
            "max-joins-per-tick", str(joins), "5",
            "玩家同时进服会集中加载区块，一次性放太多人进来会造成登录瞬间卡顿甚至超时。",
            "misc:\n  max-joins-per-tick: 5", file))

    collisions = _as_bool(_lookup(flat, "enable-player-collisions"))
    if collisions is True:
        issues.append(_issue(
            "paper-collision", "info", "玩家碰撞开启",
            "enable-player-collisions", "true", "false（人多时）",
            "开启后玩家会互相推挤，人多时容易把人挤进方块或虚空。关闭可避免这类纠纷。",
            "collisions:\n  enable-player-collisions: false", file))

    return issues


def _check_spigot(flat: dict[str, str], file: str) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []

    view = _as_int(_lookup(flat, "view-distance"))
    if view is not None and view > 8:
        issues.append(_issue(
            "spigot-view", "medium", "Spigot 视距覆盖值偏大",
            "world-settings.default.view-distance", str(view), "6 – 8",
            "spigot.yml 里的视距会覆盖 server.properties，很多人改了后者却没生效，就是这里的原因。",
            "world-settings:\n  default:\n    view-distance: 8", file))

    ranges = []
    for key, label, rec in (
        ("monsters", "怪物", 24),
        ("animals", "动物", 24),
        ("misc", "杂项", 8),
        ("water", "水生", 8),
    ):
        val = _as_int(_lookup(flat, key))
        if val is not None and val > rec:
            ranges.append((key, label, val, rec))
    if ranges:
        detail = "、".join(f"{label} {val}（建议 ≤{rec}）" for _, label, val, rec in ranges)
        fix_lines = "\n".join(f"      {key}: {rec}" for key, _, _, rec in ranges)
        issues.append(_issue(
            "spigot-range", "medium", "实体激活范围过大",
            "entity-activation-range", detail, "怪物/动物 ≤24，杂项/水生 ≤8",
            "激活范围决定实体多久 tick 一次。默认 32 意味着远处实体也在全速运算，"
            "刷怪塔和养殖场多时是主要卡顿来源。",
            f"world-settings:\n  default:\n    entity-activation-range:\n{fix_lines}", file))

    val_m = None
    for path, v in flat.items():
        if path.endswith("merge-radius.item"):
            val_m = _as_int(v)
            break
    if val_m is not None and val_m < 3:
        issues.append(_issue(
            "spigot-merge", "low", "掉落物合并半径偏小",
            "merge-radius.item", str(val_m), "3.5 – 4.0",
            "刷怪塔和挖矿会产生大量掉落物实体，合并半径太小会让实体数居高不下。",
            "world-settings:\n  default:\n    merge-radius:\n      item: 3.5", file))

    return issues


def _check_bukkit(flat: dict[str, str], file: str) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []

    for key, label, rec in (
        ("monsters", "怪物生成上限", 50),
        ("animals", "动物生成上限", 10),
    ):
        val = _as_int(_lookup(flat, key))
        if val is not None and val > rec:
            issues.append(_issue(
                f"bukkit-spawn-{key}", "medium" if key == "monsters" else "low",
                f"{label}偏高", f"spawn-limits.{key}", str(val), str(rec),
                "生成上限决定全世界的实体总量。默认值面向原版单人体验，插件服通常要减半，"
                "否则夜晚怪物堆积会持续吃掉 tick 预算。",
                f"spawn-limits:\n  {key}: {rec}", file))

    gc = _as_int(_lookup(flat, "period-in-ticks"))
    if gc is not None and gc > 1200:
        issues.append(_issue(
            "bukkit-chunkgc", "low", "区块回收间隔过长",
            "chunk-gc.period-in-ticks", str(gc), "600",
            "区块长时间不回收，内存里堆积大量已无人访问的区块，表现为内存缓慢上涨、频繁 Full GC。",
            "chunk-gc:\n  period-in-ticks: 600", file))

    return issues


# ---------------------------------------------------------------- 主流程

SECURITY_PENALTY = {"fail": 22, "warn": 8, "pass": 0}


def _security(props: dict[str, str]) -> dict[str, Any]:
    """安全维度单独打分：只关心“能不能被外人进来/控制”，不掺性能建议。"""
    checks: list[dict[str, Any]] = []

    def add(key: str, label: str, status: str, note: str) -> None:
        checks.append({"key": key, "label": label, "status": status, "note": note})

    online = _as_bool(props.get("online-mode"))
    add(
        "online-mode", "正版验证",
        "pass" if online is not False else "fail",
        "已开启正版验证" if online is not False else "online-mode=false，任何人都能冒用任意 ID 进服",
    )

    wl = _as_bool(props.get("white-list"))
    if wl is True:
        add("whitelist", "白名单", "pass", "已开启，仅名单内玩家可进入")
    elif online is False:
        add("whitelist", "白名单", "fail", "既关闭正版验证又没开白名单，服务器完全开放")
    else:
        add("whitelist", "白名单", "warn", "未开启，公开服可接受；建议配合权限插件限制破坏")

    rcon_on = _as_bool(props.get("enable-rcon"))
    pw = (props.get("rcon.password") or "").strip()
    if rcon_on is True:
        if len(pw) >= 8:
            add("rcon", "RCON 远程控制", "pass", "已开启，密码长度达到最低要求")
        else:
            add("rcon", "RCON 远程控制", "fail",
                f"密码{'为空' if not pw else f'仅 {len(pw)} 位'}，25575 一旦暴露等于交出控制台")
    else:
        add("rcon", "RCON 远程控制", "pass", "未开启")

    q = _as_bool(props.get("enable-query"))
    add(
        "query", "Query 信息暴露",
        "warn" if q is True else "pass",
        "开启后会向公网返回版本、插件与在线玩家名单" if q is True else "未开启",
    )

    sp = _as_bool(props.get("enforce-secure-profile"))
    if sp is False:
        add("secure-profile", "聊天签名", "warn", "关闭了 1.19+ 的聊天签名校验，发言可被伪造")
    else:
        add("secure-profile", "聊天签名", "pass", "保持默认校验")

    score = max(0, 100 - sum(SECURITY_PENALTY[c["status"]] for c in checks))
    grade = "A" if score >= 90 else "B" if score >= 75 else "C" if score >= 60 else "D"
    return {
        "score": score,
        "grade": grade,
        "checks": checks,
        "fail": sum(1 for c in checks if c["status"] == "fail"),
        "warn": sum(1 for c in checks if c["status"] == "warn"),
    }


def check(files: dict[str, str]) -> dict[str, Any]:
    parsed: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    seen_kinds: set[str] = set()
    security: dict[str, Any] | None = None

    for name, text in files.items():
        kind = detect_kind(name, text)
        entry = {"name": name, "kind": kind, "size": len(text), "keys": 0}
        if kind == "unknown":
            entry["note"] = "未识别，已跳过"
            parsed.append(entry)
            continue

        seen_kinds.add(kind)
        if kind == "server.properties":
            props = parse_properties(text)
            entry["keys"] = len(props)
            if props:
                issues += _check_properties(props)
                if security is None:
                    security = _security(props)
            else:
                entry["note"] = "文件为空或格式异常"
        else:
            flat = _flatten(parse_yaml_lite(text))
            entry["keys"] = len(flat)
            if kind.startswith("paper"):
                issues += _check_paper(flat, kind)
            elif kind == "spigot.yml":
                issues += _check_spigot(flat, kind)
            elif kind == "bukkit.yml":
                issues += _check_bukkit(flat, kind)
        parsed.append(entry)

    # 去重（同名规则可能被多个文件触发）
    uniq: dict[str, dict[str, Any]] = {}
    for it in issues:
        uniq.setdefault(it["id"], it)
    issues = sorted(uniq.values(), key=lambda x: SEVERITY_ORDER[x["severity"]])

    counts = {"high": 0, "medium": 0, "low": 0, "info": 0}
    for it in issues:
        counts[it["severity"]] += 1

    score = 100 - sum(SEVERITY_WEIGHT[it["severity"]] for it in issues if it["severity"] != "info")
    score = max(20, min(100, score))
    grade = "A" if score >= 90 else "B" if score >= 75 else "C" if score >= 60 else "D"

    missing = []
    if "server.properties" not in seen_kinds:
        missing.append("server.properties")
    if not any(k.startswith("paper") for k in seen_kinds):
        missing.append("paper-global.yml")

    return {
        "files": parsed,
        "issues": issues,
        "counts": counts,
        "score": score,
        "grade": grade,
        "missing": missing,
        "total": len(issues),
        "security": security,
    }
