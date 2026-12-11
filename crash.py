"""崩溃报告解析。

服务端真正崩掉时，用户手里通常不是 latest.log，而是：

- `crash-reports/crash-2026-12-12_07.00.00-server.txt`（Minecraft 崩溃报告）
- `hs_err_pid12345.log`（JVM 致命错误）

这两种文件的排版和普通日志完全不同：结论写在 `Description:` 里，
真正的原因藏在 `Caused by:` 链和 `-- System Details --` 里。
本模块把它们解析成与 `diagnostics.analyze` 完全相同的结构，
前端结果页、分享链接、Markdown 导出都能直接复用。
"""

from __future__ import annotations

import datetime
import re
from typing import Any

from diagnostics import SEVERITY_META, SEVERITY_ORDER, SUPPORTED_VERSIONS, _extract_server_info, _short

MAX_CHARS = 800_000

CRASH_HEAD_RE = re.compile(r"----\s*Minecraft Crash Report\s*----", re.IGNORECASE)
HSERR_RE = re.compile(r"#\s*A fatal error has been detected by the Java Runtime Environment", re.IGNORECASE)
DESC_RE = re.compile(r"^Description:\s*(.+)$", re.MULTILINE)
SYSTEM_RE = re.compile(r"--\s*System Details\s*--", re.IGNORECASE)

# 崩溃报告里“异常类”一般顶格写，堆栈行以 tab / 空格缩进，借此区分
EXC_RE = re.compile(r"^(?:Caused by:\s*)?((?:[a-zA-Z_$][\w$]*\.)+[A-Z][\w$]*(?:Exception|Error|Throwable))(?::\s*(.*))?$", re.MULTILINE)
CAUSED_RE = re.compile(r"^\s*Caused by:\s*(.+)$", re.MULTILINE)
FRAME_RE = re.compile(r"^\s+at\s+([^\s(]+)", re.MULTILINE)


def _meta(sev: str) -> dict[str, Any]:
    return SEVERITY_META[sev]


def looks_like_crash(text: str, filename: str = "") -> bool:
    """判断输入是不是崩溃报告。只看开头几 KB，避免对整份日志跑重正则。"""
    head = text[:6000]
    if CRASH_HEAD_RE.search(head) or HSERR_RE.search(head):
        return True
    if "hs_err_pid" in (filename or "").lower() and HSERR_RE.search(text[:20000]):
        return True
    # 有些托管面板会截掉首行标题，靠 Description + System Details 组合识别
    return bool(DESC_RE.search(head) and SYSTEM_RE.search(text[:200_000]))


def _section(text: str, title: str, limit: int = 8000) -> str:
    """取 `-- 标题 --` 到下一个 `--` 分节之间的内容。"""
    m = re.search(rf"--\s*{re.escape(title)}\s*--(.*?)(?:\n--|\Z)", text, re.IGNORECASE | re.DOTALL)
    return m.group(1)[:limit] if m else ""


def _core_from_crash(text: str) -> str | None:
    """崩溃报告的 System Details 里通常带核心签名，优先级从具体到通用。"""
    checks = [
        ("Paper", r"Paper Version:|This server is running Paper|git-Paper-"),
        ("Purpur", r"Purpur Version:|This server is running Purpur"),
        ("Folia", r"Folia Version:|This server is running Folia"),
        ("Pufferfish", r"Pufferfish"),
        ("Leaves", r"Leaves"),
        ("CraftBukkit", r"CraftBukkit Version:"),
        ("Spigot", r"This server is running Spigot|Spigot Version:"),
        ("NeoForge", r"NeoForge|net\.neoforged"),
        ("Forge", r"Forge Mod Loader|MinecraftForge|cpw\.mods\.fml"),
        ("Fabric", r"Fabric Mods:|fabric-loader|Fabric Loader"),
    ]
    for name, pattern in checks:
        if re.search(pattern, text, re.IGNORECASE):
            return name
    return None


def _line_of(text: str, needle: str) -> int:
    idx = text.find(needle)
    if idx < 0:
        return 0
    return text.count("\n", 0, idx) + 1


def _evidence(text: str, lines: list[str], line_no: int, span: int = 2) -> dict[str, Any]:
    """以命中行为中心取上下文，结构与 diagnostics 的证据块一致。"""
    if line_no <= 0:
        return {"line": 0, "text": "", "context": []}
    start = max(0, line_no - 1 - span)
    end = min(len(lines), line_no + span)
    ctx = [
        {"line": i + 1, "text": _short(lines[i], 240), "hit": i == line_no - 1}
        for i in range(start, end) if lines[i].strip()
    ]
    return {"line": line_no, "text": _short(lines[line_no - 1], 320), "context": ctx}


def _crash_issue(
    rid: str, severity: str, title: str, category: str,
    cause: str, impact: str, solutions: list[str],
    text: str, lines: list[str], needle: str,
    tags: list[str] | None = None, docs: str | None = None,
) -> dict[str, Any]:
    line_no = _line_of(text, needle) if needle else 0
    ev = _evidence(text, lines, line_no) if line_no else None
    meta = _meta(severity)
    return {
        "id": rid,
        "title": title,
        "severity": severity,
        "severity_label": meta["label"],
        "color": meta["color"],
        "category": category,
        "cause": cause,
        "impact": impact,
        "solutions": solutions,
        "docs": docs,
        "tags": tags or [],
        "count": 1,
        "evidence": [ev] if ev else [],
    }


def analyze(text: str, filename: str = "crash-report.txt") -> dict[str, Any]:
    text = text[:MAX_CHARS].replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    n = len(lines)

    is_hs_err = bool(HSERR_RE.search(text[:20000]))
    kind = "hs_err" if is_hs_err else "crash"

    desc_m = DESC_RE.search(text)
    description = (desc_m.group(1).strip() if desc_m else "")[:300]

    exc_m = EXC_RE.search(text)
    exc_class = exc_m.group(1) if exc_m else ""
    exc_msg = (exc_m.group(2) or "").strip()[:400] if exc_m else ""
    causes = [c.strip()[:300] for c in CAUSED_RE.findall(text)][:6]
    frames = [f.strip() for f in FRAME_RE.findall(text)][:10]

    # ---- 系统信息 ----
    def grab(pattern: str, src: str = text) -> str:
        m = re.search(pattern, src, re.IGNORECASE)
        return (m.group(1) or "").strip() if m else ""

    mc_version = grab(r"Minecraft Version:\s*([^\s\n]+)")
    java_version = grab(r"Java Version:\s*([^,\n]+)") or grab(r"JRE version:\s*([^\n#]+)")
    level_name = grab(r"Level name:\s*([^\s\n]+)")
    mod_count_raw = grab(r"Mod Count:\s*(\d+)")
    mem_m = re.search(r"Memory:\s*(\d+)\s*bytes\s*\((\d+)\s*MB\)\s*/\s*(\d+)\s*bytes\s*\((\d+)\s*MB\)", text)
    mem = {
        "used_mb": int(mem_m.group(2)) if mem_m else None,
        "max_mb": int(mem_m.group(4)) if mem_m else None,
    }

    suspected_raw = grab(r"Suspected Mods:\s*([^\n]+)")
    suspected = [s.strip() for s in re.split(r"[,、]", suspected_raw) if s.strip()][:6]

    mod_section = _section(text, "Mod List")
    mod_names = re.findall(r"^\s*([A-Za-z0-9_\- .]{2,48})\s*(?::|\s)\s*v?[\d][\w.\-+]*", mod_section, re.MULTILINE)
    plugin_section = _section(text, "Plugin Information")
    plugin_names = re.findall(r"^\s*([A-Za-z0-9_\- .]{2,48})\s*(?::|\s)\s*v?[\d][\w.\-+]*", plugin_section, re.MULTILINE)

    mod_count = int(mod_count_raw) if mod_count_raw.isdigit() else (len(mod_names) or None)
    plugin_count = len(plugin_names) or None

    # ---- 规则 ----
    issues: list[dict[str, Any]] = []
    low = text.lower()

    def add(*args: Any, **kwargs: Any) -> None:
        issues.append(_crash_issue(*args, text=text, lines=lines, **kwargs))

    if desc_m and "ticking entity" in description.lower():
        add(
            "crash-ticking-entity", "critical", "实体 tick 崩溃（Ticking entity）", "崩溃",
            "某个实体在每 tick 更新时抛出异常。原版实体很少出问题，绝大多数来自模组新增的实体、"
            "刷怪笼/生成器产物，或实体 NBT 数据损坏（版本升级、跨存档搬运后常见）。",
            "服务端主线程直接终止，全服掉线；重启后通常在同一位置再次崩溃，形成“开服即崩”的循环。",
            [
                "先看崩溃报告里的 `Suspected Mods` 与堆栈顶部的包名（`com.xxx.yyy`），定位是哪个模组注册的实体。",
                "临时移除该模组，或在配置中禁用对应实体/生成器，重启验证是否还崩。",
                "若怀疑是实体数据损坏：用 NBTExplorer 打开对应区块，删除报错坐标附近的实体数据；"
                "或装 `Entity Lag Fix`/`LagAssist` 类工具清理异常实体。",
                "确认该模组与当前 MC 版本、加载器版本匹配（版本不匹配时实体字段会错位）。",
            ],
            needle=desc_m.group(0) if desc_m else "", tags=["崩溃", "实体", "模组"],
        )

    if desc_m and re.search(r"ticking block entity|ticking block", description, re.IGNORECASE):
        add(
            "crash-ticking-block", "critical", "方块实体 tick 崩溃（Ticking block entity）", "崩溃",
            "某个方块实体（机器、漏斗、箱子、刷怪笼、模组机器）在 tick 时抛错。常见于模组机器配置错误、"
            "区块半写入、或方块被替换后残留了旧 TileEntity。",
            "主线程在同一坐标反复崩溃，服务器无法正常启动。",
            [
                "从堆栈里找到方块实体类名，确认属于哪个模组/插件。",
                "删除崩溃坐标处的方块：用 MCEdit / Amulet 打开区域文件，或临时装 `WorldEdit` 在控制台执行 `/set air` 清掉该区域。",
                "检查该模组的机器是否缺少前置、能量/流体配置是否越界。",
                "回滚到该机器放置前的存档备份，确认是否由放置动作触发。",
            ],
            needle=desc_m.group(0) if desc_m else "", tags=["崩溃", "方块实体", "模组"],
        )

    if re.search(r"Exception in server tick loop", text, re.IGNORECASE):
        add(
            "crash-server-tick", "critical", "服务端主循环异常（Exception in server tick loop）", "崩溃",
            "主线程 tick 过程中抛出未捕获异常，服务端随即停止。真正的根因通常在下方第一个 `Caused by` 里，"
            "而不是这行本身。",
            "服务器直接退出，玩家全部掉线，自动重启后可能循环崩溃。",
            [
                "沿 `Caused by` 链往下读，最后一个 `Caused by` 才是根因。",
                "对照堆栈顶部的类名判断归属：`net.minecraft` 多为原版/区块问题，`com.xxx` 多为模组，"
                "`org.bukkit` / `io.papermc` 多为插件。",
                "如果是升级后首次启动崩溃，先备份世界，再回退服务端核心版本验证。",
            ],
            needle="Exception in server tick loop", tags=["崩溃", "主线程"],
        )

    if re.search(r"Mixin apply failed|MixinTransformerError|InvalidMixinException|Mixin apply for mod", text, re.IGNORECASE):
        add(
            "crash-mixin", "high", "Mixin 注入失败", "模组冲突",
            "模组试图修改的目标类不存在或方法签名不匹配。通常是一个模组按旧版本 MC 编写，"
            "或两个模组同时改写了同一个方法。",
            "该模组功能失效，严重时直接导致启动崩溃；日志里会连续出现多条 Mixin 错误。",
            [
                "在崩溃报告里找到 `Mixin apply failed` 后面的模组名与目标类名。",
                "把该模组更新到与当前 MC / 加载器版本匹配的版本。",
                "若更新后仍失败，检查是否有功能重叠的模组（如两个优化模组同时改 `Chunk` 类），临时只留一个。",
                "Fabric 可临时加 `-Dmixin.debug.verbose=true` 获取更详细的注入日志。",
            ],
            needle="Mixin apply failed", tags=["Mixin", "模组冲突"],
        )

    if re.search(r"java\.lang\.OutOfMemoryError", text, re.IGNORECASE):
        add(
            "crash-oom", "critical", "内存耗尽导致崩溃（OutOfMemoryError）", "内存",
            "堆内存不足以容纳当前世界与模组数据，JVM 在 GC 后仍无法分配对象，直接终止。"
            "崩溃报告里的 `Memory:` 一行能看到崩溃瞬间的已用/上限。",
            "服务端进程退出；即使自动重启，也会在相近时间再次崩溃。",
            [
                "把 `-Xmx` 提高到物理内存的 60%–70%，并确认没有其他进程抢占内存。",
                "检查 `Memory:` 行的上限是否远小于物理内存——常见于面板服默认只给 2G。",
                "用 spark 的 `/spark profiler` 找内存占用最高的插件/模组；重点排查实体堆积与区块加载器。",
                "升级到 64 位 Java，32 位 JVM 无法使用超过约 1.5G 的堆。",
            ],
            needle="OutOfMemoryError", tags=["内存", "OOM"],
            docs="https://docs.papermc.io/paper/aikars-flags",
        )

    if is_hs_err or re.search(r"EXCEPTION_ACCESS_VIOLATION|SIGSEGV|Problematic frame", text, re.IGNORECASE):
        frame = grab(r"Problematic frame:\s*\n?#?\s*([^\n]+)")
        add(
            "crash-native", "critical", "JVM 原生层崩溃（SIGSEGV / ACCESS_VIOLATION）", "原生崩溃",
            "崩溃发生在 Java 虚拟机之外的原生代码里，常见于：图形/OpenGL 驱动、优化模组（Sodium/Lithium 等）"
            "调用的本地库、JNI 插件，或内存硬件问题。"
            + (f"报告中的 `Problematic frame` 指向 `{frame}`。" if frame else ""),
            "JVM 直接消失，通常没有 Java 堆栈，只有 hs_err 文件；可能随机复现。",
            [
                "先确认不是硬件问题：跑一次 `memtest86`，并检查服务器是否超售/超频。",
                "如果是客户端整合包在服务端跑，移除所有客户端专用模组（Sodium、Iris、OptiFine 等）。",
                "更新显卡/系统驱动与 Java 到最新稳定版；更换 JDK 发行版（如 Temurin）复测。",
                "把 hs_err 文件里的 `Problematic frame` 段发给模组作者，通常能直接定位到具体本地库。",
            ],
            needle="Problematic frame" if re.search(r"Problematic frame", text, re.IGNORECASE) else "SIGSEGV",
            tags=["原生崩溃", "驱动", "JVM"],
        )

    if re.search(r"UnsupportedClassVersionError", text, re.IGNORECASE):
        add(
            "crash-class-version", "high", "Java 版本过低（UnsupportedClassVersionError）", "环境",
            "模组或插件用更高版本的 Java 编译，当前 JVM 无法加载它的 class 文件。",
            "启动阶段直接失败，通常报 `class file version 61.0` 之类的版本号。",
            [
                "MC 1.17+ 需要 Java 17，1.20.5+ 建议 Java 21；按崩溃报告里的 `Java Version` 对照。",
                "面板服在“启动设置”里切换 Java 版本，自建服更换 `JAVA_HOME` 或启动脚本里的 `java` 路径。",
                "升级 Java 后同步确认启动参数（如 `-XX:+UseG1GC`）仍被支持。",
            ],
            needle="UnsupportedClassVersionError", tags=["Java", "环境"],
        )

    if re.search(r"NoClassDefFoundError|ClassNotFoundException", text, re.IGNORECASE):
        missing = grab(r"(?:NoClassDefFoundError|ClassNotFoundException):\s*([^\s\n]+)")
        add(
            "crash-missing-class", "high", "缺少类或前置模组（NoClassDefFoundError）", "依赖",
            "运行时找不到某个类：前置模组没装、版本不对，或模组 jar 损坏。"
            + (f"缺失的类是 `{missing}`。" if missing else ""),
            "相关模组加载失败，严重时整个服务端无法启动。",
            [
                "按缺失类名的包名反查所属模组（如 `com.simibubi.create` → Create）。",
                "安装对应前置，并确认前置版本与模组要求一致（很多模组页面会写明依赖版本区间）。",
                "重新下载模组 jar，排除下载不完整或被杀软隔离。",
                "检查 `mods` 文件夹里是否有同一模组的多个版本共存。",
            ],
            needle="NoClassDefFoundError" if "NoClassDefFoundError" in text else "ClassNotFoundException",
            tags=["依赖", "模组"],
        )

    if re.search(r"NoSuchMethodError|NoSuchFieldError", text, re.IGNORECASE):
        add(
            "crash-no-method", "high", "方法/字段不匹配（NoSuchMethodError）", "版本不匹配",
            "模组编译时依赖的 API 在当前版本里不存在或签名变了。常见于只升级了服务端核心、没升级模组，"
            "或前置模组版本落后。",
            "调用到该 API 时抛错，可能表现为某个功能失效或直接崩服。",
            [
                "把报错模组与其前置一起升级到同一 MC 版本对应的版本。",
                "不要混用不同来源的构建（如 Forge 与 NeoForge 的 jar 不能互换）。",
                "如果刚升级过服务端，回退到升级前的核心版本，等待模组适配。",
            ],
            needle="NoSuchMethodError" if "NoSuchMethodError" in text else "NoSuchFieldError",
            tags=["版本", "模组"],
        )

    if re.search(r"Duplicate mods|duplicate mod|Found duplicate", text, re.IGNORECASE):
        add(
            "crash-duplicate", "high", "模组重复安装", "模组冲突",
            "同一个 modid 被加载了两次，通常是 `mods` 目录里同时放了两个版本，或客户端/服务端模组混装。",
            "加载器拒绝启动，或在注册表阶段抛 `DuplicateModsFoundException`。",
            [
                "按崩溃报告列出的 modid 在 `mods` 目录搜索，删除旧版本。",
                "检查是否把整合包自带的模组又手动放了一份。",
                "确认没有把客户端专用模组放进服务端 `mods`。",
            ],
            needle="Duplicate", tags=["模组", "重复"],
        )

    if re.search(r"Missing or unsupported mandatory dependencies|Missing dependency", text, re.IGNORECASE):
        add(
            "crash-missing-dep", "high", "缺少必需前置", "依赖",
            "模组声明了必需前置，但加载器没有找到，或找到的版本不在允许区间内。",
            "加载器在启动阶段直接终止，报错里会列出缺失的 modid 与版本要求。",
            [
                "按报错里的 modid 安装对应前置（如 Fabric API、Architectury API、GeckoLib）。",
                "严格按模组页面标注的版本区间选择前置，不要用“更新的版本”碰运气。",
                "装好后重启，确认日志里不再出现 missing dependency。",
            ],
            needle="Missing", tags=["依赖", "前置"],
        )

    if re.search(r"Region file|chunk.*corrupt|corrupted chunk|Chunk file at", text, re.IGNORECASE):
        add(
            "crash-chunk", "critical", "区块文件损坏", "世界数据",
            "区域文件（`.mca`）写入中断或磁盘故障，导致某个区块无法读取。常见于强行 kill、"
            "磁盘写满、备份与自动保存在同一时刻发生。",
            "该区块加载时抛错，玩家靠近就崩服；严重时世界无法启动。",
            [
                "先完整备份整个世界目录，任何修复操作前都不要跳过这一步。",
                "用 `Region Fixer` 扫描并修复/删除损坏区块（会丢失该区块的建筑，但能救回世界）。",
                "若只有单个玩家卡在坏区块，可临时用 `/tp` 把他移走，再修复区块。",
                "检查磁盘剩余空间与 SMART 状态，排除硬件问题后再恢复运行。",
            ],
            needle="Region file", tags=["区块", "世界损坏"],
        )

    if re.search(r"Watchdog|Thread dump|Server thread dump", text, re.IGNORECASE):
        add(
            "crash-watchdog", "high", "看门狗强制终止（Watchdog）", "卡死",
            "主线程超过 `max-tick-time` 没有响应，看门狗打印线程堆栈后强制关服。真正原因是某个操作把主线程卡住了，"
            "而不是看门狗本身。",
            "服务器被强制停止，玩家瞬间掉线；重启后如果触发条件还在，会反复发生。",
            [
                "在 `Thread dump` 里找 `Server thread` 的堆栈，看它卡在哪个方法（区块生成、实体 AI、数据库、文件 IO）。",
                "常见触发：大量区块同时生成、某个插件在主线程做同步网络/数据库请求、超大结构生成。",
                "临时缓解可调大 `max-tick-time`，但这只是掩盖问题，不能替代定位。",
                "装 spark，在卡顿时执行 `/spark profiler --timeout 30` 抓主线程热点。",
            ],
            needle="Watchdog", tags=["Watchdog", "卡死"],
        )

    # ---- 兜底：没命中已知模式时，至少把描述和异常摆出来 ----
    if not issues:
        label = description or exc_class or "未分类崩溃"
        add(
            "crash-unclassified", "medium", f"未归类的崩溃：{label}", "崩溃",
            "崩溃报告的结构完整，但没有命中内置的已知模式。根因需要结合 `Caused by` 链与堆栈顶部人工判断。",
            "服务器已异常退出，重启后是否复发取决于触发条件。",
            [
                "从最后一个 `Caused by` 开始读，它通常才是根因；上面的异常往往只是被包装了一层。",
                "把堆栈顶部的类名（前 3 个 `at` 行）复制到搜索引擎，多数能在模组 issue 区找到同类报告。",
                "用二分法排查：先移除最近新增的模组/插件，确认稳定后再逐个加回。",
                "把这份崩溃报告直接发到「AI 助手」，可以结合上下文继续分析。",
            ],
            needle=description or exc_class or "", tags=["崩溃", "待定"],
        )

    order = {k: i for i, k in enumerate(SEVERITY_ORDER)}
    issues.sort(key=lambda x: order[x["severity"]])

    penalty = 0.0
    seen: dict[str, int] = {}
    for issue in issues:
        base = _meta(issue["severity"])["penalty"]
        k = seen.get(issue["severity"], 0)
        seen[issue["severity"]] = k + 1
        penalty += base * (0.62 ** k)
    score = max(3, min(100, int(round(100 - penalty))))

    if score >= 90:
        grade = "健康"
    elif score >= 75:
        grade = "良好"
    elif score >= 55:
        grade = "需关注"
    elif score >= 35:
        grade = "风险"
    else:
        grade = "危险"

    server = _extract_server_info(text)
    core = _core_from_crash(text)
    if core:
        server["type"] = core
        if core in ("Fabric", "Quilt", "Forge", "NeoForge"):
            server["loader"] = core
        elif core in ("Paper", "Purpur", "Folia", "Pufferfish", "Leaves", "CraftBukkit", "Spigot"):
            server["loader"] = "Bukkit 插件"
        else:
            server["loader"] = server.get("loader") or "原版"
    server["version"] = mc_version or server.get("version")
    server["java"] = (java_version or server.get("java") or "")[:60] or None
    server["world"] = level_name or server.get("world")
    server["mods_count"] = mod_count
    server["plugins_count"] = plugin_count
    if mem["max_mb"]:
        server["xmx"] = f"{mem['max_mb']}M"

    # 时间线：把崩溃报告里几个关键节点按出现顺序列出来
    timeline: list[dict[str, Any]] = []
    marks = [
        (r"^Time:\s*(.+)$", "info", "崩溃时间"),
        (r"^Description:\s*(.+)$", "error", "崩溃描述"),
        (r"^Suspected Mods:\s*(.+)$", "error", "可疑模组"),
        (r"^Caused by:\s*(.+)$", "error", "根因"),
        (r"^Minecraft Version:\s*(.+)$", "info", "游戏版本"),
        (r"^Java Version:\s*(.+)$", "info", "Java 版本"),
        (r"^Mod Count:\s*(.+)$", "info", "模组数量"),
    ]
    for pattern, lvl, label in marks:
        for m in re.finditer(pattern, text, re.MULTILINE):
            line_no = text.count("\n", 0, m.start()) + 1
            timeline.append({
                "time": "",
                "level": lvl,
                "text": f"{label}：{_short(m.group(1).strip(), 180)}",
                "line": line_no,
            })
    if not timeline:
        for idx, line in enumerate(lines[:40]):
            if line.strip():
                timeline.append({"time": "", "level": "info", "text": _short(line, 180), "line": idx + 1})
    timeline = timeline[:40]

    top = issues[0] if issues else None
    if top:
        headline = f"崩溃报告：{description or top['title']}"
        if suspected:
            headline += f" · 可疑模组 {', '.join(suspected[:2])}"
        level = top["severity"]
    else:
        headline = "崩溃报告已解析，未发现已知模式"
        level = "info"

    errors = len(re.findall(r"\b(?:ERROR|FATAL|SEVERE)\b", text)) or len(causes) or (1 if exc_class else 0)

    analysis: dict[str, Any] = {
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "filename": filename,
        "kind": "crash",
        "score": score,
        "grade": grade,
        "level": level,
        "headline": headline,
        "stats": {
            "lines": n,
            "errors": errors,
            "warns": 0,
            "critical": sum(1 for i in issues if i["severity"] == "critical"),
            "high": sum(1 for i in issues if i["severity"] == "high"),
            "medium": sum(1 for i in issues if i["severity"] == "medium"),
            "joined": 0,
            "unique_players": 0,
            "max_tick_ms": 0,
        },
        "server": server,
        "compat": {
            "format": "crash",
            "format_label": "Crash Report" if kind == "crash" else "JVM hs_err",
            "supported_versions": SUPPORTED_VERSIONS,
            "detected": True,
        },
        "issues": issues,
        "tick": {"events": [], "max_ms": 0, "count": 0},
        "timeline": timeline,
        "players": {"joins": 0, "left": 0, "unique": []},
        "crash": {
            "type": kind,
            "description": description,
            "exception": {"class": exc_class, "message": exc_msg},
            "causes": causes,
            "frames": frames,
            "suspected_mods": suspected,
            "mod_count": mod_count,
            "plugin_count": plugin_count,
            "memory": mem,
            "level_name": level_name,
            "problematic_frame": grab(r"Problematic frame:\s*\n?#?\s*([^\n]+)") if is_hs_err else "",
        },
    }
    analysis["report_md"] = build_report(analysis)
    return analysis


def build_report(a: dict[str, Any]) -> str:
    c = a.get("crash") or {}
    out = ["# Minecraft 崩溃报告分析\n"]
    out.append(f"- 生成时间：{a['generated_at']}")
    out.append(f"- 文件：{a['filename']}")
    out.append(f"- 类型：{(a.get('compat') or {}).get('format_label') or 'Crash Report'}")
    out.append(f"- 严重度评分：**{a['score']}/100**（{a['grade']}）")
    out.append(f"- 崩溃描述：{c.get('description') or '—'}\n")

    exc = c.get("exception") or {}
    if exc.get("class"):
        out.append("## 异常\n")
        out.append(f"`{exc['class']}`" + (f"：{exc['message']}" if exc.get("message") else ""))
        if c.get("causes"):
            out.append("\n**Caused by**：")
            for item in c["causes"]:
                out.append(f"- {item}")
        out.append("")

    if c.get("suspected_mods"):
        out.append("## 可疑模组\n")
        out.append("、".join(f"`{m}`" for m in c["suspected_mods"]) + "\n")

    out.append("## 服务端信息\n")
    s = a.get("server") or {}
    out.append("| 项目 | 值 |\n| --- | --- |")
    for label, key in [("核心", "type"), ("版本", "version"), ("加载器", "loader"),
                       ("Java", "java"), ("最大内存", "xmx"), ("世界", "world")]:
        out.append(f"| {label} | {s.get(key) or '—'} |")
    out.append(f"| 模组 / 插件 | {s.get('mods_count') or 0} / {s.get('plugins_count') or 0} |\n")

    if a["issues"]:
        out.append("## 结论与修复\n")
        for i, issue in enumerate(a["issues"], 1):
            out.append(f"### {i}. [{issue['severity_label']}] {issue['title']}\n")
            out.append(f"**原因**：{issue['cause']}\n")
            out.append(f"**影响**：{issue['impact']}\n")
            out.append("**修复步骤**：")
            for step in issue["solutions"]:
                out.append(f"1. {step}")
            if issue.get("evidence"):
                ev = issue["evidence"][0]
                if ev.get("text"):
                    out.append(f"\n**崩溃原文**（第 {ev['line']} 行）：\n")
                    out.append("```")
                    out.append(ev["text"])
                    out.append("```")
            out.append("")
    else:
        out.append("## 结论\n\n崩溃报告已解析，未命中已知模式。\n")
    return "\n".join(out)
