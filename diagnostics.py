"""Minecraft 服务器日志诊断引擎。

纯规则驱动，不依赖外部服务：识别崩溃、模组冲突、内存、端口、世界存档等
50+ 类常见故障，并输出可执行的修复步骤。
"""
from __future__ import annotations

import re
import datetime
from typing import Any

SEVERITY_META = {
    "critical": {"label": "致命", "color": "#f87171", "penalty": 26},
    "high": {"label": "严重", "color": "#fb923c", "penalty": 13},
    "medium": {"label": "中等", "color": "#fbbf24", "penalty": 6},
    "low": {"label": "轻微", "color": "#7dd3fc", "penalty": 2},
    "info": {"label": "提示", "color": "#8ea79b", "penalty": 0},
}

SEVERITY_ORDER = ["critical", "high", "medium", "low", "info"]

# 单行最多保留多少字符、整份日志最多分析多少行。
# 目的是拦住「一整份 12MB JSON 粘进来」这种输入：规则是逐行跑正则的，
# 一行几百 MB 会把单核占满，而真实日志行不会超过几千字符。
MAX_LINE_CHARS = 4000
MAX_LINES = 200_000


def R(*patterns: str) -> list[re.Pattern]:
    return [re.compile(p, re.IGNORECASE) for p in patterns]


RULES: list[dict[str, Any]] = [
    {
        "id": "oom-heap",
        "title": "Java 堆内存耗尽（OutOfMemoryError: Java heap space）",
        "severity": "critical",
        "category": "内存",
        "patterns": R(r"java\.lang\.OutOfMemoryError:\s*Java heap space"),
        "cause": "服务端分配的 -Xmx 内存不足以承载当前世界、实体、区块与模组/插件的数据量，JVM 无法再为对象分配堆空间。",
        "impact": "服务器会直接崩溃或陷入频繁 Full GC，表现为整服卡死数秒、玩家集体掉线。",
        "solutions": [
            "提高启动内存：在启动脚本中把 -Xmx4G 调到 -Xmx6G 或更高（建议不超过物理内存的 70%）。",
            "确认没有同时运行多个服务端实例或备份进程抢占内存。",
            "排查内存泄漏：安装 spark 并执行 /spark profiler --timeout 60，观察占用最高的类与插件。",
            "若为模组服，重点怀疑实体堆积（掉落物、漏斗、刷怪笼）与区块生成，可先用 /kill @e[type=item] 清理。",
            "长期方案：使用 Aikar 启动参数（本工具的「启动参数」页面可一键生成）。",
        ],
        "tags": ["内存", "OOM", "崩溃", "Xmx"],
        "docs": "https://docs.papermc.io/paper/aikars-flags",
    },
    {
        "id": "oom-metaspace",
        "title": "元空间耗尽（OutOfMemoryError: Metaspace）",
        "severity": "critical",
        "category": "内存",
        "patterns": R(r"OutOfMemoryError:\s*Metaspace", r"OutOfMemoryError:\s*Compressed class space"),
        "cause": "加载的类过多（大量模组/插件、热重载、动态生成类）超出 Metaspace 上限。",
        "impact": "JVM 崩溃，通常伴随 java.lang.ClassNotFoundException 连锁报错。",
        "solutions": [
            "增加 -XX:MaxMetaspaceSize=512m 或直接移除该上限（默认不限制但受物理内存约束）。",
            "避免使用 /reload 热重载插件，热重载是 Metaspace 泄漏的头号原因，改完配置请重启。",
            "精简模组/插件数量，排查是否有插件在循环创建动态类。",
        ],
        "tags": ["内存", "Metaspace", "热重载"],
    },
    {
        "id": "oom-native",
        "title": "本地内存分配失败（Cannot allocate memory / unable to create new native thread）",
        "severity": "critical",
        "category": "内存",
        "patterns": R(
            r"Cannot allocate memory",
            r"unable to create (new )?native thread",
            r"os::commit_memory.*failed",
            r"Native memory allocation \(malloc\) failed",
        ),
        "cause": "操作系统层面内存不足，或线程数触顶。常见于 -Xmx 设置接近物理内存上限、容器未限制内存、或线程池泄漏。",
        "impact": "JVM 直接退出，日志往往戛然而止，没有 Java 异常堆栈。",
        "solutions": [
            "降低 -Xmx，给操作系统和堆外内存留出空间（容器环境尤其重要）。",
            "检查 ulimit -u（最大进程/线程数），必要时调高。",
            "用 free -h 与 top 确认是否有其他进程吃满内存（如备份脚本、多个服务端）。",
            "容器部署时设置内存 limit 为 -Xmx 的 1.5 倍左右。",
        ],
        "tags": ["内存", "系统", "线程"],
    },
    {
        "id": "gc-overhead",
        "title": "GC 开销超限（GC overhead limit exceeded）",
        "severity": "high",
        "category": "内存",
        "patterns": R(r"OutOfMemoryError:\s*GC overhead limit exceeded"),
        "cause": "JVM 花 98% 以上时间做 GC 却只回收不到 2% 的堆，通常是内存即将耗尽的前兆。",
        "impact": "TPS 断崖式下跌，随后大概率演变为 OutOfMemoryError 崩溃。",
        "solutions": [
            "立即提升 -Xmx 并重启，不要等待它自己恢复。",
            "用 spark profiler 定位内存热点（实体、区块、缓存的玩家数据）。",
            "检查是否有插件缓存了无限增长的 Map/List（常见于统计、日志类插件）。",
        ],
        "tags": ["内存", "GC", "卡顿"],
    },
    {
        "id": "java-version",
        "title": "Java 版本过低（UnsupportedClassVersionError）",
        "severity": "critical",
        "category": "环境",
        "patterns": R(
            r"UnsupportedClassVersionError",
            r"has been compiled by a more recent version of the Java Runtime",
            r"class file version \d+\.\d+",
        ),
        "cause": "服务端核心或模组是用更高版本 JDK 编译的，当前 JVM 无法加载其 class 文件。",
        "impact": "服务端在启动阶段直接失败，一个类都加载不了。",
        "solutions": [
            "按对应版本更换 JDK：1.17–1.20.4 用 Java 17，1.20.5+ 用 Java 21，1.16.5 及以下用 Java 8/11。",
            "用 java -version 确认实际运行版本，注意 PATH 与启动脚本里写死的 java 路径可能不一致。",
            "下载地址：Adoptium Temurin（免费开源）或 GraalVM；装好后修改启动脚本的 java 路径。",
            "Forge 1.17+ 必须 Java 17，1.20.5+ 必须 Java 21，不要用 Java 8 硬跑。",
        ],
        "tags": ["Java", "启动失败", "环境"],
        "docs": "https://adoptium.net/temurin/releases/",
    },
    {
        "id": "java-required",
        "title": "服务端要求更高的 Java 版本",
        "severity": "high",
        "category": "环境",
        "patterns": R(
            r"requires (Java|at least Java)\s*\d+",
            r"Java\s*(17|21)\s*(or higher )?is required",
            r"you are running Java \d+.*requires",
            r"Unsupported Java detected",
        ),
        "cause": "当前 Java 版本低于该服务端/加载器的最低要求。",
        "impact": "启动被主动拦截，服务端拒绝运行。",
        "solutions": [
            "1.20.5 及以上使用 Java 21；1.17–1.20.4 使用 Java 17。",
            "更换后执行 java -version 复核，并确认启动脚本使用的是新 JDK。",
        ],
        "tags": ["Java", "版本", "环境"],
    },
    {
        "id": "port-in-use",
        "title": "端口被占用（Address already in use / Failed to bind to port）",
        "severity": "critical",
        "category": "网络",
        "patterns": R(
            r"Address already in use",
            r"Failed to bind to port",
            r"Unable to bind to (host|port)",
            r"java\.net\.BindException",
        ),
        "cause": "25565（或配置的端口）已被其他进程占用，最常见是上一个服务端没退干净，或同时开了两个实例。",
        "impact": "服务端启动即退出，玩家无法连接。",
        "solutions": [
            "Linux：执行 ss -lptn 'sport = :25565' 找到占用进程 PID，确认后 kill 掉。",
            "Windows：执行 netstat -ano | findstr :25565，再用任务管理器结束对应 PID。",
            "先执行 /stop 正常关服，避免直接关闭窗口导致进程残留。",
            "确实需要同机多服时，在 server.properties 修改 server-port 为不同值。",
        ],
        "tags": ["端口", "网络", "启动失败"],
    },
    {
        "id": "eula",
        "title": "未同意 EULA（You need to agree to the EULA）",
        "severity": "high",
        "category": "环境",
        "patterns": R(r"agree to the EULA", r"eula\.txt.*(not|false)", r"You must agree to the EULA"),
        "cause": "Mojang 要求首次启动前在 eula.txt 中声明同意最终用户许可协议。",
        "impact": "服务端加载完配置后立即停止。",
        "solutions": [
            "打开服务端目录下的 eula.txt，把 eula=false 改为 eula=true。",
            "保存后重新启动服务端。",
            "注意：同意 EULA 即表示你接受 Mojang 的使用条款，请自行确认合规。",
        ],
        "tags": ["EULA", "启动失败"],
    },
    {
        "id": "watchdog",
        "title": "看门狗超时，主线程卡死（Watchdog / server tick took too long）",
        "severity": "critical",
        "category": "性能",
        "patterns": R(
            r"Watchdog Thread",
            r"A single server tick took [\d.]+ seconds",
            r"The server has not responded for \d+ seconds",
            r"Server thread dump \(Look for threads other than listed here",
            r"Considering it to be crashed",
        ),
        "cause": "主线程被单个操作阻塞超过 60 秒（Paper 默认），看门狗强制终止服务端。常见于超大区块生成、死循环插件、同步 IO、实体爆炸。",
        "impact": "服务器被强制关闭，玩家全部掉线，世界可能来不及保存。",
        "solutions": [
            "查看 watchdog 打印的线程堆栈，定位卡在哪个插件/模组的方法上（堆栈第一行通常是元凶）。",
            "安装 spark，崩溃前执行 /spark tps 与 /spark profiler 定位卡顿源。",
            "排查最近新装的插件/模组，逐个禁用做二分定位。",
            "限制实体与掉落物：gamerule doMobSpawning、清理插件、降低刷怪速率。",
            "预生成地图（Chunky）可显著减少运行时区块生成造成的卡顿。",
        ],
        "tags": ["卡顿", "Watchdog", "崩溃", "性能"],
    },
    {
        "id": "cant-keep-up",
        "title": "服务器跑不满 20 TPS（Can't keep up!）",
        "severity": "high",
        "category": "性能",
        "patterns": R(r"Can't keep up! Is the server overloaded", r"Running \d+ms or \d+ ticks behind"),
        "cause": "单 tick 耗时超过 50ms，服务端无法维持 20 TPS。可能是 CPU 不足、实体/区块过多、红石高频、插件低效。",
        "impact": "玩家感受到方块回弹、怪物瞬移、交互延迟，严重时区块加载不出来。",
        "solutions": [
            "用 /spark tps 看当前 TPS，/spark profiler start 采样 60 秒后分析热点。",
            "检查实体数量：/spark entity 或 /kill @e[type=item] 清理掉落物。",
            "限制红石与漏斗：安装限流插件（如 LagFixer、EntityLimiter）。",
            "降低视距（view-distance 6–8）与模拟距离（simulation-distance 4–6）。",
            "升级 CPU 单核性能（MC 主要吃单核），或拆分多个子服分流玩家。",
        ],
        "tags": ["性能", "TPS", "卡顿"],
        "docs": "https://spark.lucko.me/docs",
    },
    {
        "id": "no-such-method",
        "title": "方法不存在，API 不兼容（NoSuchMethodError）",
        "severity": "high",
        "category": "插件/模组",
        "patterns": R(r"java\.lang\.NoSuchMethodError", r"java\.lang\.NoSuchFieldError"),
        "cause": "插件/模组是针对另一个版本的服务端 API 编译的，运行时的类结构已变化（例如 Adventure API 重构、NMS 混淆映射变更）。",
        "impact": "对应插件功能整体失效，可能在 enable 阶段抛错并连带其他插件崩溃。",
        "solutions": [
            "把报错插件升级到与当前服务端版本匹配的最新版。",
            "核对服务端核心：Paper 插件不要丢到 Spigot 老版本上跑，反之亦然。",
            "报错里出现 net.kyori.adventure 多半是插件太旧，升级插件即可。",
            "若插件已停更，考虑替换为维护中的同类插件。",
        ],
        "tags": ["插件", "API", "报错"],
    },
    {
        "id": "no-class-def",
        "title": "类定义缺失（NoClassDefFoundError / ClassNotFoundException）",
        "severity": "high",
        "category": "插件/模组",
        "patterns": R(r"java\.lang\.NoClassDefFoundError", r"java\.lang\.ClassNotFoundException", r"Could not initialize class"),
        "cause": "缺少前置库/前置插件，或 jar 包损坏、下载不完整；也可能是模组之间共享库版本冲突。",
        "impact": "相关插件/模组无法加载，严重时整个服务端起不来。",
        "solutions": [
            "看异常里的完整类名，判断属于哪个前置（如 Vault、ProtocolLib、Adventure、Kotlin 运行库）。",
            "安装对应前置插件，或把前置升级到匹配版本。",
            "重新下载该 jar（校验文件大小与 SHA），排除下载损坏。",
            "删除重复放置的库 jar，避免同一类被两个版本加载。",
        ],
        "tags": ["插件", "模组", "前置", "报错"],
    },
    {
        "id": "mixin",
        "title": "Mixin 注入失败（模组冲突高发点）",
        "severity": "critical",
        "category": "模组",
        "patterns": R(
            r"Mixin apply failed",
            r"MixinTransformerError",
            r"mixin.*(apply|inject).*failed",
            r"Critical injection failure",
            r"InvalidInjectionException",
            r"MixinException",
        ),
        "cause": "两个模组同时修改了同一个游戏方法，或模组与当前游戏/加载器版本不匹配，Mixin 无法完成字节码注入。",
        "impact": "游戏在启动阶段崩溃，通常直接生成 crash-report。",
        "solutions": [
            "阅读 crash-report 中的 “Mixin apply failed” 段落，它会指出冲突的模组名与被修改的目标类。",
            "升级冲突双方到兼容版本；若无法兼容，二选一移除。",
            "常见冲突组合：OptiFine + 光影/优化模组、Sodium 系与 OptiFine、两个世界生成模组。",
            "确认 Forge/Fabric 加载器版本与模组要求一致（模组页面会写 required loader version）。",
        ],
        "tags": ["模组", "Mixin", "冲突", "崩溃"],
    },
    {
        "id": "mod-dependency",
        "title": "模组缺少前置依赖（Missing or unsupported mandatory dependencies）",
        "severity": "critical",
        "category": "模组",
        "patterns": R(
            r"Missing or unsupported mandatory dependencies",
            r"requires .* which is missing",
            r"Mod .* requires .* (but|which)",
            r"Missing dependency",
            r"mandatory dependency",
        ),
        "cause": "某个模组声明了必需的前置（如 Fabric API、Architectury API、GeckoLib），但 mods 文件夹里没有或版本不符。",
        "impact": "加载器拒绝启动，直接停在 Mod Resolution 阶段。",
        "solutions": [
            "按报错提示的前置名称与版本区间，去 Modrinth / CurseForge 下载对应版本。",
            "Fabric 服几乎都需要 Fabric API，先装它再排查其他。",
            "注意前置的 MC 版本与加载器类型（Fabric 的前置不能用在 Forge 上）。",
            "装完后确认 mods 目录没有 .disabled 后缀的误改名文件。",
        ],
        "tags": ["模组", "前置", "启动失败"],
    },
    {
        "id": "mod-duplicate",
        "title": "模组重复安装（Duplicate mod / duplicate recipe）",
        "severity": "high",
        "category": "模组",
        "patterns": R(r"[Dd]uplicate mod", r"[Dd]uplicate recipe", r"already registered", r"Duplicate registry"),
        "cause": "同一个模组的多个版本同时放在 mods 目录（如 xxx-1.0.jar 与 xxx-1.1.jar），或两个模组注册了相同 ID。",
        "impact": "加载失败或运行期数据错乱，合成表被覆盖。",
        "solutions": [
            "检查 mods 目录，删除同名模组的旧版本，只保留一个。",
            "用启动器/文件管理器按名称排序，重点看带 (1)、(2) 或不同版本号的文件。",
            "若为两个不同模组注册同一 ID，属于作者冲突，需二选一。",
        ],
        "tags": ["模组", "重复", "启动失败"],
    },
    {
        "id": "mod-resolution",
        "title": "模组依赖解析失败（Mod resolution failed / Incompatible mod set）",
        "severity": "critical",
        "category": "模组",
        "patterns": R(
            r"Mod resolution (encountered|failed)",
            r"Incompatible mod set",
            r"Failed to resolve mod",
            r"Mod resolution failed",
        ),
        "cause": "整套模组的版本约束无法同时满足，通常是某个模组要求的 MC/加载器/前置版本与其他模组冲突。",
        "impact": "游戏无法启动，加载器在解析阶段终止。",
        "solutions": [
            "仔细读报错最后的 “A potential solution has been determined” 段落，加载器通常直接给出了要删/要升的模组名。",
            "优先升级 Fabric Loader / Forge 到模组要求的最低版本。",
            "确认所有模组都对应同一个 MC 版本（1.20.1 的模组不能混入 1.20.4）。",
            "使用 Modrinth App 或 Prism Launcher 的依赖检查功能批量核对。",
        ],
        "tags": ["模组", "依赖", "启动失败"],
    },
    {
        "id": "forge-load",
        "title": "Forge 模组加载失败",
        "severity": "high",
        "category": "模组",
        "patterns": R(
            r"Failed to (load|create) mod",
            r"Mod file .* (failed|is missing)",
            r"Forge Mod Loader has found a problem",
            r"An exception was thrown from a mod",
        ),
        "cause": "单个模组在构造/加载阶段抛异常，常见于版本不匹配、配置损坏、与其他模组冲突。",
        "impact": "该模组功能缺失，或整个服务端停在加载界面。",
        "solutions": [
            "在 crash-report 的 “Mod File:” 与 “Failure message:” 中定位具体模组。",
            "删除该模组的配置文件（config/xxx.toml）让它重新生成。",
            "升级/降级该模组到与 MC 版本匹配的版本。",
        ],
        "tags": ["模组", "Forge", "崩溃"],
    },
    {
        "id": "plugin-api",
        "title": "插件 API 版本不受支持",
        "severity": "high",
        "category": "插件",
        "patterns": R(
            r"Unsupported API version",
            r"Unsupported plugin",
            r"plugin requires (version|API)",
            r"incompatible with this server",
        ),
        "cause": "插件声明的 api-version 高于服务端支持范围，或插件只支持特定核心（如仅 Purpur）。",
        "impact": "插件被跳过加载，相关功能全部失效。",
        "solutions": [
            "把插件换成支持当前 MC 版本的最新构建。",
            "升级服务端核心（Paper 1.20.4 支持 api-version 1.20）。",
            "查看插件发布页的兼容性表格，确认核心类型与版本。",
        ],
        "tags": ["插件", "API", "兼容"],
    },
    {
        "id": "plugin-event",
        "title": "插件事件处理抛异常（Could not pass event）",
        "severity": "medium",
        "category": "插件",
        "patterns": R(r"Could not pass event", r"generated an exception", r"Exception in .* plugin", r"Error occurred while (enabling|disabling)"),
        "cause": "插件在响应游戏事件时内部报错，可能是配置项缺失、与其他插件争夺同一事件、或数据格式错误。",
        "impact": "单次事件失效（如传送失败、经济扣款异常），频繁发生会拖慢主线程。",
        "solutions": [
            "从堆栈第一行的插件包名确认是哪个插件。",
            "重置该插件配置（备份后删除配置文件重启生成）。",
            "升级插件；若为两个插件冲突，调整加载顺序或功能开关。",
        ],
        "tags": ["插件", "报错"],
    },
    {
        "id": "plugin-load",
        "title": "插件加载失败（Could not load 'plugins/xxx.jar'）",
        "severity": "high",
        "category": "插件",
        "patterns": R(r"Could not load 'plugins/", r"Failed to load plugin", r"Invalid plugin\.yml", r"plugin\.yml.*(missing|invalid)"),
        "cause": "jar 损坏、plugin.yml 缺失/格式错误、或插件编译目标版本过高。",
        "impact": "该插件完全不可用。",
        "solutions": [
            "重新下载插件 jar，确认文件大小正常（几 KB 的多半是下载到了 HTML 错误页）。",
            "用压缩软件打开 jar，确认根目录存在 plugin.yml。",
            "检查 plugin.yml 的 api-version 与当前服务端是否匹配。",
        ],
        "tags": ["插件", "启动失败"],
    },
    {
        "id": "timeout",
        "title": "连接超时 / 心跳中断（ReadTimeoutException / Timed out）",
        "severity": "medium",
        "category": "网络",
        "patterns": R(
            r"io\.netty\.handler\.timeout\.ReadTimeoutException",
            r"Timed out",
            r"TimeoutException",
            r"took too long to log in",
        ),
        "cause": "客户端与服务器之间的网络链路不稳定、服务器主线程卡顿导致心跳包无法及时处理，或玩家网络本身较差。",
        "impact": "玩家被踢出，出现 “Internal Exception” 提示。",
        "solutions": [
            "先确认是否伴随 Can't keep up 或 Watchdog，若是则按性能问题处理（主线程卡住会导致全员超时）。",
            "检查服务器带宽与出口质量，必要时接入高防/中转节点。",
            "调高 spigot.yml 的 timeout-time 与 paper 的 player-auto-save 相关参数需谨慎，治标不治本。",
            "让玩家切换网络（如关闭代理/VPN）复测。",
        ],
        "tags": ["网络", "掉线", "超时"],
    },
    {
        "id": "auth",
        "title": "正版验证失败（Session failed to validate / 无法连接认证服务器）",
        "severity": "high",
        "category": "网络",
        "patterns": R(
            r"Session failed to validate",
            r"Failed to verify username",
            r"Unable to connect to (auth|session) server",
            r"UnknownHostException: (sessionserver|api\.mojang|authserver)",
        ),
        "cause": "服务器无法访问 Mojang 会话服务器（网络被墙/DNS 污染/机房封锁），或玩家使用非正版客户端但服务器开启了 online-mode。",
        "impact": "所有玩家无法登录，卡在 “验证用户名” 阶段。",
        "solutions": [
            "确认服务器能访问 sessionserver.mojang.com（curl 测试）。",
            "更换 DNS 为 1.1.1.1 / 8.8.8.8，或为 Java 进程配置代理。",
            "若使用离线服，把 server.properties 的 online-mode 改为 false（注意防重名与安全风险）。",
            "检查防火墙是否放行出站 443 端口。",
        ],
        "tags": ["正版", "登录", "网络"],
    },
    {
        "id": "chunk-corrupt",
        "title": "区块文件损坏（Chunk / Region file corrupted）",
        "severity": "critical",
        "category": "世界存档",
        "patterns": R(
            r"Chunk file at .* is missing",
            r"Region file .* (is corrupted|corrupt)",
            r"Failed to (load|read) chunk",
            r"Chunk .* is not a valid",
            r"Region file version .* is not supported",
        ),
        "cause": "服务器在写盘时被强制关闭/断电、磁盘故障、或被其他程序（备份工具）同时读写。",
        "impact": "对应区块无法加载，玩家进入后掉入虚空或客户端崩溃。",
        "solutions": [
            "先完整备份整个世界文件夹，任何修复操作前都不要跳过这一步。",
            "停止服务端，使用 Region Fixer 或 Chunky 的修复功能扫描并重建损坏区块。",
            "若仅个别区块损坏，可删除对应 region 文件让服务器重新生成（会丢失该区域建筑）。",
            "检查磁盘健康（smartctl）与文件系统错误（dmesg | grep -i error）。",
        ],
        "tags": ["世界", "损坏", "存档"],
    },
    {
        "id": "world-corrupt",
        "title": "世界加载失败（Level corrupted / Unable to load level）",
        "severity": "critical",
        "category": "世界存档",
        "patterns": R(
            r"Unable to load level",
            r"Failed to load level",
            r"Level .* (is )?corrupt",
            r"Exception loading level",
            r"level\.dat.*(corrupt|invalid)",
        ),
        "cause": "level.dat 损坏、世界版本与当前服务端不兼容，或从更高版本降级运行。",
        "impact": "服务端无法启动，卡在世界加载阶段。",
        "solutions": [
            "立即备份世界文件夹，不要在原文件夹上继续尝试。",
            "从 backups 中恢复最近一次可用备份（最稳妥）。",
            "用 NBTExplorer 检查 level.dat 是否可读；损坏时可用备份的 level.dat 替换（保留 region 数据）。",
            "禁止跨大版本降级：1.20 存档不要用 1.19 服务端打开。",
        ],
        "tags": ["世界", "存档", "启动失败"],
    },
    {
        "id": "registry",
        "title": "注册表条目缺失（Missing registry entries）",
        "severity": "critical",
        "category": "模组",
        "patterns": R(r"Missing registry entries", r"Unknown registry", r"Registry .* missing", r"Failed to get element"),
        "cause": "世界是用包含某些模组/数据包的版本创建的，当前启动缺少这些模组，导致存档引用的方块/物品不存在。",
        "impact": "世界加载失败，或加载后大量方块消失、报错刷屏。",
        "solutions": [
            "把缺失的模组/数据包装回去（报错会列出具体注册名，可反查模组）。",
            "确认没有误删模组或改了模组版本导致注册名变化。",
            "必要时用备份回滚到添加/删除模组之前的状态。",
        ],
        "tags": ["模组", "世界", "注册表"],
    },
    {
        "id": "npe",
        "title": "空指针异常（NullPointerException）",
        "severity": "medium",
        "category": "代码异常",
        "patterns": R(r"java\.lang\.NullPointerException"),
        "cause": "插件/模组访问了未初始化的对象，通常是配置缺项、玩家数据不完整、或作者代码缺陷。",
        "impact": "单点功能报错，频繁触发会拖慢主线程。",
        "solutions": [
            "看堆栈里第一个非 JDK 的包名，定位到具体插件/模组。",
            "备份并重置该插件的配置文件。",
            "升级到最新版本，若仍复现可向作者提交完整堆栈。",
        ],
        "tags": ["报错", "异常"],
    },
    {
        "id": "cme",
        "title": "并发修改异常（ConcurrentModificationException）",
        "severity": "medium",
        "category": "代码异常",
        "patterns": R(r"ConcurrentModificationException"),
        "cause": "插件在遍历集合的同时修改了它，多线程访问未加锁的数据结构。",
        "impact": "任务中断、计分板/经济数据错乱，偶发但难以复现。",
        "solutions": [
            "定位报错插件并升级（多为作者代码问题）。",
            "减少异步任务与主线程共享数据的插件组合。",
            "向作者反馈完整堆栈与复现步骤。",
        ],
        "tags": ["报错", "并发"],
    },
    {
        "id": "stackoverflow",
        "title": "栈溢出（StackOverflowError）",
        "severity": "high",
        "category": "代码异常",
        "patterns": R(r"StackOverflowError"),
        "cause": "递归调用失控，常见于世界生成模组、数据包函数循环、或插件递归事件。",
        "impact": "线程崩溃，若发生在主线程则服务端直接退出。",
        "solutions": [
            "从堆栈中重复出现的类定位递归源头。",
            "禁用最近新增的世界生成/数据包模组。",
            "临时可加 -Xss4m 缓解，但根治要找作者修复。",
        ],
        "tags": ["报错", "崩溃"],
    },
    {
        "id": "verify",
        "title": "字节码校验失败（VerifyError）",
        "severity": "high",
        "category": "模组",
        "patterns": R(r"java\.lang\.VerifyError"),
        "cause": "模组被其他工具（混淆/优化/汉化补丁）修改过，或 Java 版本与模组编译目标不匹配。",
        "impact": "类加载失败，相关功能不可用。",
        "solutions": [
            "使用官方原版 jar，不要用第三方修改版。",
            "更换为与模组要求一致的 Java 版本。",
            "移除冲突的优化模组（如某些核心修改类模组）。",
        ],
        "tags": ["模组", "报错"],
    },
    {
        "id": "io-permission",
        "title": "文件权限不足（Permission denied）",
        "severity": "high",
        "category": "系统",
        "patterns": R(r"Permission denied", r"AccessDeniedException", r"java\.io\.FileNotFoundException.*Permission"),
        "cause": "运行服务端的用户对某些目录没有读写权限（常见于用 root 建的文件、后来改用普通用户运行）。",
        "impact": "配置无法保存、世界无法写入、插件启动失败。",
        "solutions": [
            "确认服务端以哪个用户运行：ps -o user= -p <pid>。",
            "统一目录属主：chown -R mc:mc /opt/minecraft。",
            "不要用 root 直接跑服务端，创建专用用户更安全。",
            "检查 SELinux/AppArmor 是否拦截（临时 setenforce 0 验证）。",
        ],
        "tags": ["系统", "权限"],
    },
    {
        "id": "io-readonly",
        "title": "文件系统只读（Read-only file system）",
        "severity": "high",
        "category": "系统",
        "patterns": R(r"Read-only file system", r"EROFS"),
        "cause": "磁盘挂载为只读（文件系统错误后内核自动 remount-ro），或容器未正确挂载卷。",
        "impact": "世界无法保存，所有写入操作失败。",
        "solutions": [
            "执行 mount | grep ' ro,' 检查挂载状态。",
            "修复文件系统后重新挂载为读写：fsck 后 mount -o remount,rw /。",
            "容器部署时确认 volume 不是只读挂载。",
        ],
        "tags": ["系统", "磁盘"],
    },
    {
        "id": "no-space",
        "title": "磁盘空间不足（No space left on device）",
        "severity": "critical",
        "category": "系统",
        "patterns": R(r"No space left on device", r"Disk quota exceeded", r"not enough space"),
        "cause": "日志、备份、区块数据把磁盘写满。",
        "impact": "世界无法保存、服务端崩溃，且可能造成存档损坏。",
        "solutions": [
            "df -h 查看占用分区，du -sh * 定位大目录。",
            "清理旧日志与旧备份，配置日志轮转（logrotate）。",
            "把 backups 目录迁到独立磁盘或对象存储。",
            "设置磁盘告警，避免再次写满。",
        ],
        "tags": ["系统", "磁盘", "崩溃"],
    },
    {
        "id": "too-many-files",
        "title": "打开文件数超限（Too many open files）",
        "severity": "high",
        "category": "系统",
        "patterns": R(r"Too many open files", r"EMFILE"),
        "cause": "ulimit -n 太低，或插件泄漏文件句柄（未关闭的流）。",
        "impact": "新区块无法加载、玩家连接失败。",
        "solutions": [
            "临时：ulimit -n 65535；永久：修改 /etc/security/limits.conf 并重启会话。",
            "systemd 服务加 LimitNOFILE=65535。",
            "排查泄露句柄的插件：lsof -p <pid> | wc -l 观察增长。",
        ],
        "tags": ["系统", "文件句柄"],
    },
    {
        "id": "json-parse",
        "title": "JSON 配置解析失败（MalformedJsonException）",
        "severity": "medium",
        "category": "配置",
        "patterns": R(
            r"MalformedJsonException",
            r"JsonSyntaxException",
            r"com\.google\.gson\.JsonSyntaxException",
            r"Failed to parse .*\.json",
            r"Expected .* but was .* at line",
        ),
        "cause": "配置文件/数据包 JSON 存在语法错误（多余逗号、缺引号、BOM 头、编码问题）。",
        "impact": "对应配置或数据包整体不生效，插件可能启动失败。",
        "solutions": [
            "按报错的行号打开对应文件，用 JSON 校验工具检查。",
            "注意不要用记事本保存（会加 BOM），改用 VS Code / Notepad++ 并保存为 UTF-8 无 BOM。",
            "删除损坏配置让插件重新生成，再逐项改回。",
        ],
        "tags": ["配置", "JSON", "数据包"],
    },
    {
        "id": "datapack",
        "title": "数据包加载错误",
        "severity": "medium",
        "category": "配置",
        "patterns": R(
            r"Failed to load (advancement|function|recipe|loot table)",
            r"Error while loading datapack",
            r"Couldn't load .* datapack",
            r"No key layers in MapLike",
        ),
        "cause": "数据包结构不符合版本规范（pack_format 不匹配）、函数语法错误、或引用了不存在的物品/标签。",
        "impact": "部分进度/合成/战利品表失效。",
        "solutions": [
            "核对 pack.mcmeta 的 pack_format 与 MC 版本对应关系。",
            "按报错文件路径检查对应 json/mcfunction 语法。",
            "先用原版空数据包测试，确认是哪个包导致。",
        ],
        "tags": ["数据包", "配置"],
    },
    {
        "id": "tick-entity",
        "title": "实体/方块实体 tick 报错",
        "severity": "high",
        "category": "性能",
        "patterns": R(
            r"Exception ticking (world|entity|block entity)",
            r"Ticking entity",
            r"Ticking block entity",
            r"Error ticking",
        ),
        "cause": "某个实体或方块实体在 tick 时抛异常，常见于模组机器、村民 AI、掉落物 NBT 异常。",
        "impact": "该实体所在区块持续报错刷屏，TPS 被拖垮。",
        "solutions": [
            "从报错坐标定位实体，用 /kill 或 /data remove 清除异常实体。",
            "若为模组机器，拆除重建或升级模组。",
            "用 spark 的 entity 视图找出数量异常的实体类型。",
        ],
        "tags": ["性能", "实体", "报错"],
    },
    {
        "id": "save-fail",
        "title": "世界保存失败",
        "severity": "high",
        "category": "世界存档",
        "patterns": R(r"Failed to save (chunk|world|level)", r"Error saving (chunk|world)", r"Exception saving"),
        "cause": "磁盘满、权限不足、或存档文件被其他进程占用。",
        "impact": "玩家进度丢失，强制关服时可能损坏存档。",
        "solutions": [
            "先检查磁盘空间与权限（见对应条目）。",
            "关闭正在读取世界的备份/地图渲染工具。",
            "定期执行 /save-all 并观察是否仍有报错。",
        ],
        "tags": ["世界", "存档", "磁盘"],
    },
    {
        "id": "packet",
        "title": "数据包过大 / 压缩异常",
        "severity": "medium",
        "category": "网络",
        "patterns": R(r"Packet too large", r"Badly compressed packet", r"packet was larger than", r"VarInt too big"),
        "cause": "自定义资源包、告示牌/NBT 数据过大，或客户端与服务端协议不一致。",
        "impact": "玩家连接被断开，或特定界面卡住。",
        "solutions": [
            "检查是否有插件往物品/NBT 写入超大文本（如整本书、超长 Lore）。",
            "确认客户端与服务端版本一致。",
            "升级 ViaVersion 等跨版本插件到最新。",
        ],
        "tags": ["网络", "协议"],
    },
    {
        "id": "player-data",
        "title": "玩家数据损坏（Invalid player data）",
        "severity": "medium",
        "category": "世界存档",
        "patterns": R(r"Invalid player data", r"Failed to load player data", r"playerdata.*(corrupt|invalid)", r"Error loading player"),
        "cause": "玩家 .dat 文件损坏（异常关机、磁盘错误），或从其他服务器拷贝了不兼容的数据。",
        "impact": "该玩家无法进入服务器，或进入后物品/位置异常。",
        "solutions": [
            "备份后删除 world/playerdata/<uuid>.dat，让服务器重新生成（该玩家背包会重置）。",
            "若只是位置卡住，可用 NBTExplorer 修改 Pos 字段。",
            "从最近的玩家数据备份恢复。",
        ],
        "tags": ["玩家", "存档"],
    },
    {
        "id": "uuid-conflict",
        "title": "账号重复登录 / UUID 冲突",
        "severity": "medium",
        "category": "玩家",
        "patterns": R(r"already logged in", r"You are already logged in", r"UUID .* is already", r"duplicate login"),
        "cause": "同一账号在另一处登录，或离线模式下多个玩家使用了相同昵称。",
        "impact": "玩家被踢出，反复尝试会形成登录循环。",
        "solutions": [
            "确认没有第二个人使用该账号。",
            "离线服请安装 AuthMe 等登录插件，强制密码验证防止冒名。",
            "清理重复的玩家数据文件。",
        ],
        "tags": ["玩家", "登录"],
    },
    {
        "id": "version-mismatch",
        "title": "客户端与服务端版本不匹配",
        "severity": "low",
        "category": "网络",
        "patterns": R(r"Outdated client", r"Outdated server", r"Incompatible client", r"client version .* not supported"),
        "cause": "玩家客户端版本与服务端不一致，且未安装跨版本插件。",
        "impact": "该版本玩家无法进入。",
        "solutions": [
            "安装 ViaVersion + ViaBackwards + ViaRewind 支持跨版本。",
            "或在服务器公告中明确要求的客户端版本。",
            "注意跨版本会带来少量兼容性问题，尽量引导玩家使用同版本。",
        ],
        "tags": ["版本", "连接"],
    },
    {
        "id": "optifine",
        "title": "检测到 OptiFine（模组服兼容性风险）",
        "severity": "low",
        "category": "模组",
        "patterns": R(r"OptiFine", r"optifine\.OptiFine"),
        "cause": "OptiFine 会大量修改渲染与部分核心类，与 Forge 模组、光影、Sodium 系优化模组冲突概率高。",
        "impact": "偶发渲染崩溃、Mixin 冲突、方块贴图错误。",
        "solutions": [
            "服务端不需要 OptiFine，仅在客户端安装即可。",
            "模组客户端建议用 Embeddium/Rubidium + Oculus 替代。",
            "若已出现 Mixin 报错，优先移除 OptiFine 验证。",
        ],
        "tags": ["模组", "OptiFine"],
    },
    {
        "id": "eula-warn",
        "title": "启动参数缺少内存设置",
        "severity": "low",
        "category": "环境",
        "patterns": R(r"No -Xmx", r"Using default max memory", r"Defaulting to .* memory"),
        "cause": "启动命令没有显式指定 -Xmx，JVM 使用默认值（通常为物理内存的 1/4）。",
        "impact": "内存不足导致卡顿或 OOM，且行为不可预期。",
        "solutions": [
            "在启动脚本中显式指定 -Xms 与 -Xmx（建议两者相同，减少堆伸缩开销）。",
            "使用本工具「启动参数」页面生成带 Aikar 优化的完整命令。",
        ],
        "tags": ["启动", "内存"],
    },
    # ---------- 跨版本 / 跨加载器专项（1.7 – 1.21+） ----------
    {
        "id": "class-file-version",
        "title": "Class 文件版本不匹配（Unsupported class file major version）",
        "severity": "critical",
        "category": "环境",
        "patterns": R(
            r"Unsupported class file major version (\d+)",
            r"has been compiled by a more recent version of the Java Runtime \(class file version",
            r"java\.lang\.UnsupportedClassVersionError: .*(?:major|class file) version",
            r"UnsupportedClassVersionError: class file version",
        ),
        "cause": "服务端核心或模组用更高版本的 JDK 编译，当前 JVM 版本太低无法加载。major version 61 = Java 17，65 = Java 21，55 = Java 11，52 = Java 8。",
        "impact": "JVM 在类加载阶段直接抛错，服务端启动即失败，日志停在加载核心类的第一行。",
        "solutions": [
            "对照版本要求换 JDK：1.16.5 及以下 → Java 8/11，1.17–1.20.4 → Java 17，1.20.5+ → Java 21。",
            "major version 65 说明需要 Java 21；61 需要 Java 17；55 需要 Java 11。",
            "启动脚本里写死的 java 路径最容易出错，用 `which java` 和 `java -version` 核对实际使用的是哪一个。",
            "Docker 部署时注意基础镜像自带的 JDK 版本，不要只改宿主机。",
        ],
        "tags": ["Java", "版本", "启动失败", "全版本"],
        "docs": "https://adoptium.net/temurin/releases/",
    },
    {
        "id": "world-too-new",
        "title": "存档版本高于服务端（世界无法加载）",
        "severity": "critical",
        "category": "世界",
        "patterns": R(
            r"world was (?:created|last played) (?:with|in) a newer version",
            r"Cannot load world .* newer version",
            r"Data version \d+ is (?:newer|not supported)",
            r"unknown data version",
        ),
        "cause": "用高版本客户端或服务端打开过这个世界，存档的 DataVersion 已被升级，低版本服务端无法回退读取。",
        "impact": "世界加载失败，服务端起不来；强行启动可能生成空洞区块或丢失方块数据。",
        "solutions": [
            "先用高版本服务端启动并备份，再决定是否降级；降级前务必备份整个世界文件夹。",
            "如需真正降级，需要第三方工具（如 Amulet）转换存档，不能只改 level.dat 的 DataVersion。",
            "今后测试新版本时用**复制出来的世界**，不要直接用正式存档。",
            "定期备份：`/save-off` → 打包 world* → `/save-on`。",
        ],
        "tags": ["世界", "版本", "存档", "全版本"],
    },
    {
        "id": "forge-legacy-fml",
        "title": "旧版 Forge 加载崩溃（cpw.mods.fml，1.7–1.12）",
        "severity": "critical",
        "category": "模组",
        "patterns": R(
            r"cpw\.mods\.fml\.common\.(?:LoaderException|FMLCommonHandler|LoadController)",
            r"cpw\.mods\.fml\.common\.registry\.GameRegistry",
            r"net\.minecraftforge\.fml\.common\.LoaderException",
        ),
        "cause": "1.7.10 / 1.12.2 的 Forge 使用 cpw.mods.fml 包结构，常见于模组版本与 Forge 版本不匹配、缺少前置、或把 1.12 的模组放进 1.16+ 环境。",
        "impact": "加载阶段抛 LoaderException，服务端在 `Loading mods` 后退出。",
        "solutions": [
            "确认所有模组都是同一 MC 版本（1.7.10 的模组不能用于 1.12.2，反之亦然）。",
            "Forge 版本要与模组要求的 `required forge version` 一致，不要盲目升级到最新。",
            "查看 crash-report 里 `Missing or unsupported mandatory dependencies` 列出缺的前置。",
            "1.7.10 建议用 Forge 10.13.4.1614（最终版），1.12.2 用 14.23.5.2859。",
            "排查时先清空 mods 只留 Forge 启动，再二分添加模组。",
        ],
        "tags": ["Forge", "模组", "1.7.10", "1.12.2", "全版本"],
    },
    {
        "id": "neoforge-migration",
        "title": "Forge / NeoForge 版本混杂（1.20.2+ 分家）",
        "severity": "high",
        "category": "模组",
        "patterns": R(
            r"neoforged\.fml|net\.neoforged\.fml",
            r"Mod ID: .* requires (?:neoforge|forge)",
            r"Mod file .* is for (?:minecraft|forge) .* but",
            r"Trying to load a mod built for Forge on NeoForge",
        ),
        "cause": "1.20.2 起 NeoForge 从 Forge 分家，两种加载器互不兼容。混装 Forge 与 NeoForge 模组，或把 1.20.1 的 Forge 模组用于 1.20.4+，都会在依赖解析阶段失败。",
        "impact": "启动时依赖解析失败，报 Missing or unsupported mandatory dependencies，服务端不进入世界加载。",
        "solutions": [
            "先确定加载器：1.20.2+ 的整合包要么全 Forge、要么全 NeoForge，不能混。",
            "看模组页面标注的 `Mod Loader` 字段，Forge 模组不能直接放进 NeoForge 的 mods。",
            "1.20.1 的 Forge 模组迁移到 1.20.4+ 需要作者发布 NeoForge 版本，不能自行改。",
            "用启动器或 Modrinth/CurseForge 的整合包导出功能，避免手工拼装。",
        ],
        "tags": ["NeoForge", "Forge", "模组", "1.20", "全版本"],
    },
    {
        "id": "legacy-plugin-api",
        "title": "旧插件不被新服务端支持（Legacy plugin / api-version）",
        "severity": "high",
        "category": "插件",
        "patterns": R(
            r"Legacy plugin .* does not specify (?:an )?api-version",
            r"Unsupported api-version",
            r"plugin .* is (?:not compatible|incompatible) with",
            r"Unknown/missing dependency: .*plugin",
        ),
        "cause": "Paper 1.20.5+ 全面移除对无 api-version 的旧插件兼容，1.13 之前的插件、以及只为 Spigot 编写的插件在新核心上无法加载。",
        "impact": "插件加载失败或功能静默失效，控制台出现 Legacy plugin 警告，依赖它的功能全部报错。",
        "solutions": [
            "到插件官网/SpigotMC 查是否已发布 1.20.5+ 版本，优先升级。",
            "临时方案：Paper 的 `settings.yml` 里可开启部分兼容，但不建议长期使用。",
            "确认插件不是 1.8 时代的产品（如老版 Essentials、老版 WorldEdit）。",
            "用 `/plugins` 看哪些显示红色，逐个替换为活跃维护的替代品。",
        ],
        "tags": ["插件", "Paper", "兼容", "全版本"],
    },
    {
        "id": "gbk-encoding",
        "title": "中文乱码 / 编码错误（Windows 服务器常见）",
        "severity": "medium",
        "category": "环境",
        "patterns": R(
            r"\ufffd{3,}",
            r"java\.nio\.charset\.MalformedInputException",
            r"Unmappable character for encoding",
            r"Invalid byte sequence",
        ),
        "cause": "Windows 上默认代码页是 GBK，而服务端/插件按 UTF-8 读写；或启动脚本用 GBK 保存但 JVM 按 UTF-8 解析。",
        "impact": "控制台与游戏内中文显示为问号或方块，插件配置文件被写坏后无法回读。",
        "solutions": [
            "启动参数加 `-Dfile.encoding=UTF-8`。",
            "Windows 服务器把启动脚本（.bat）另存为 **UTF-8 无 BOM**，且首行加 `chcp 65001`。",
            "已损坏的配置文件从备份恢复，不要直接保存乱码内容。",
            "Linux 服务器确认 `locale` 输出包含 UTF-8。",
        ],
        "tags": ["编码", "中文", "Windows", "全版本"],
    },
    {
        "id": "jvm-flag-invalid",
        "title": "JVM 参数在新 Java 上失效（Unrecognized VM option）",
        "severity": "high",
        "category": "环境",
        "patterns": R(
            r"Unrecognized VM option",
            r"Could not create the Java Virtual Machine",
            r"Error: Could not find or load main class",
            r"Unrecognized option: -XX",
        ),
        "cause": "启动脚本里的 JVM 参数来自旧版本（如 `-XX:+UseConcMarkSweepGC` 在 Java 14+ 已移除、`-XX:+AggressiveOpts` 在 Java 11 移除），或 java 路径指向了错误位置。",
        "impact": "JVM 直接拒绝启动，日志只有一行 Error，服务端进程根本不存在。",
        "solutions": [
            "先注释掉全部 -XX 参数，用最小命令 `java -Xms2G -Xmx2G -jar server.jar nogui` 验证能启动。",
            "Java 17/21 推荐只用 Aikar flags（本工具「启动参数」页可生成），不要混入 CMS/ParNew 等已删除参数。",
            "确认脚本里的 `java` 命令确实是你装的 JDK，`java -version` 与报错版本一致。",
            "从 1.16 升级到 1.20 时，务必整体替换启动脚本，而不是沿用旧脚本。",
        ],
        "tags": ["JVM", "启动失败", "参数", "全版本"],
    },
    {
        "id": "fabric-loader-mismatch",
        "title": "Fabric 加载器 / 游戏版本不匹配",
        "severity": "high",
        "category": "模组",
        "patterns": R(
            r"Fabric Loader .* does not support game version",
            r"Incompatible mod set",
            r"Mod resolution (?:failed|encountered)",
            r"requires (?:minecraft|fabricloader) .* but",
            r"fabric-api.*not installed",
        ),
        "cause": "模组声明的 `minecraft` 或 `fabricloader` 版本范围与当前环境不符，或缺少 Fabric API 前置。",
        "impact": "启动时模组解析失败，服务端在 `Loading 0 mods` 前后退出，报 Incompatible mod set。",
        "solutions": [
            "安装对应版本的 **Fabric API**（几乎必装，很多模组依赖它）。",
            "Fabric Loader 版本不要太老，1.20+ 建议 0.15+；用官方 installer 重新安装一次。",
            "逐个核对模组 `fabric.mod.json` 里的 `depends` 字段。",
            "模组版本与 MC 版本必须完全一致（1.20.1 的模组不能用于 1.20.4）。",
        ],
        "tags": ["Fabric", "模组", "加载器", "全版本"],
    },
]


_TS_STRIP = re.compile(
    r"^\[(?:\d{2}:\d{2}:\d{2}(?:[.,]\d+)?"
    r"|\d{2}[A-Za-z]{3}\d{4} [\d:.]+"
    r"|\d{4}-\d{2}-\d{2}[ T][\d:.]+)\]\s*"
)
_LEVEL_TAG = re.compile(r"^[\[\(]([^\])]{0,80})[\])]")


def _line_severity(line: str) -> str:
    """兼容易 MC 各版本日志前缀。

    支持：``[12:00:00] [Server thread/INFO]:``（Bukkit/Paper）、
    ``[12:00:00 INFO]:``（Paper 1.19+）、
    ``[12:00:00] [main/INFO] [net.minecraft../]``（Forge 1.13+）、
    ``[12:00:00] [INFO] [ForgeModLoader]``（Forge 1.7–1.12）、
    ``[12:00:00] [main/INFO] (Minecraft/):``（Fabric）、
    ``[07Dec2026 12:00:00.123]``（Forge 旧时间戳）。
    """
    head = _TS_STRIP.sub("", line[:260]).upper().strip()
    m = _LEVEL_TAG.match(head)
    if m:
        tag = m.group(1)
        if re.search(r"\b(FATAL|ERROR|SEVERE)\b", tag):
            return "error"
        if re.search(r"\bWARN(?:ING)?\b", tag):
            return "warn"
        if re.search(r"\b(INFO|DEBUG|TRACE|NOTICE)\b", tag):
            return "info"
    if re.search(r"(FATAL|SEVERE|OUTOFMEMORYERROR)", head):
        return "error"
    if "WARN" in head:
        return "warn"
    return "info"


def _short(text: str, n: int = 320) -> str:
    text = text.rstrip("\n")
    return text if len(text) <= n else text[:n] + " …"


_CORE_SIGNATURES: list[tuple[str, str]] = [
    # 顺序有意义：越"具体"的核心排在前面
    ("Purpur", r"This server is running Purpur|Purpur version"),
    ("Pufferfish", r"This server is running Pufferfish"),
    ("Folia", r"This server is running Folia"),
    ("Leaves", r"This server is running Leaves"),
    ("Paper", r"This server is running Paper|running Paper version|Paper API version|git-Paper-"),
    ("Spigot", r"This server is running Spigot|Spigot version|git-Spigot"),
    ("Bukkit", r"CraftBukkit version|This server is running Bukkit"),
    ("Arclight", r"\bArclight\b"),
    ("Mohist", r"\bMohist\b"),
    ("CatServer", r"\bCatServer\b"),
    ("NeoForge", r"NeoForge|net\.neoforged"),
    ("Quilt", r"Quilt Loader"),
    ("Fabric", r"Fabric Loader|fabric-loader"),
    ("Forge", r"MinecraftForge|Forge Mod Loader|ForgeModLoader|Forge mod loading|cpw\.mods\.fml|net\.minecraftforge"),
]

_VERSION_RES: list[str] = [
    r"This server is running \w+ version \S+ \(MC:\s*([\d.]+)\)",
    r"Starting minecraft server version ([\d.]+)",
    r"Loading Minecraft ([\d.]+) with",
    r"Minecraft Version:\s*([\d.]+)",
    r"--\s*Version:\s*([\d.]+)",
    r"for MC ([\d.]+)",
    r"for Minecraft ([\d.]+)",
    r"server version[:\s]+([\d.]+)",
    r"\(MC:\s*([\d.]+)\)",
]


def _extract_server_info(text: str) -> dict[str, Any]:
    """从任意版本的日志 / crash-report 中提取服务端画像。"""
    info: dict[str, Any] = {
        "type": None, "version": None, "java": None, "xmx": None,
        "os": None, "world": None, "plugins_count": None, "mods_count": None,
        "plugins": [], "mods": [], "loader": None,
    }

    for name, sig in _CORE_SIGNATURES:
        if re.search(sig, text, re.IGNORECASE):
            info["type"] = name
            break
    if not info["type"] and re.search(r"Starting minecraft server version", text, re.IGNORECASE):
        info["type"] = "Vanilla"

    for pat in _VERSION_RES:
        m = re.search(pat, text, re.IGNORECASE)
        if not m:
            continue
        raw = m.group(1).strip().rstrip(".,;")
        if re.match(r"^\d+\.\d+", raw):
            mm = re.match(r"^(\d+\.\d+(?:\.\d+)?)", raw)
            info["version"] = mm.group(1) if mm else raw
            break

    if re.search(r"Fabric Loader|fabric-loader", text, re.IGNORECASE):
        info["loader"] = "Fabric"
    elif re.search(r"Quilt Loader", text, re.IGNORECASE):
        info["loader"] = "Quilt"
    elif re.search(r"NeoForge|net\.neoforged", text, re.IGNORECASE):
        info["loader"] = "NeoForge"
    elif re.search(r"MinecraftForge|Forge Mod Loader|ForgeModLoader|cpw\.mods\.fml", text, re.IGNORECASE):
        info["loader"] = "Forge"
    elif info["type"] in ("Paper", "Purpur", "Pufferfish", "Folia", "Leaves", "Spigot", "Bukkit"):
        info["loader"] = "Bukkit 插件"
    elif info["type"]:
        info["loader"] = "原版"

    m = (re.search(r"Java version:\s*([\w.\-+]+)", text)
         or re.search(r'java version "([\w.\-_]+)"', text)
         or re.search(r"Java Version:\s*([\w.\-+]+)", text)
         or re.search(r"Running Java (\d+)", text))
    if m:
        info["java"] = m.group(1)

    m = re.search(r"-Xmx(\d+[kKmMgG])", text)
    if m:
        info["xmx"] = m.group(1).upper()

    m = re.search(r"(?:^|\n)(?:OS|Operating System):\s*([^\n,;]+)", text)
    if m:
        info["os"] = m.group(1).strip()

    m = re.search(r'Preparing level "([^"]+)"', text) or re.search(r"Level name:\s*(\S+)", text)
    if m:
        info["world"] = m.group(1)

    m = re.search(r"Loading (\d+) (?:plugins|plugin)", text) or re.search(r"Prepared start of (\d+) plugins", text)
    if m:
        info["plugins_count"] = int(m.group(1))
    m = re.search(r"Loading (\d+) mods", text)
    if m:
        info["mods_count"] = int(m.group(1))

    names = re.findall(r"Enabling ([A-Za-z0-9_\-\. ]{2,40}?) v[\d]", text)
    seen: list[str] = []
    for n in names:
        n = n.strip()
        if n and n not in seen:
            seen.append(n)
    info["plugins"] = seen[:40]

    mods = re.findall(r"Mod File: .*?/mods/([^\s/\]]+?\.jar)", text)
    seen_m: list[str] = []
    for n in mods:
        if n not in seen_m:
            seen_m.append(n)
    info["mods"] = seen_m[:40]
    if not info["mods_count"] and seen_m:
        info["mods_count"] = len(seen_m)

    return info


# 日志格式族识别：用于告诉用户"这份日志按哪种格式解析"
_FORMAT_SIGNATURES: list[tuple[str, str, list[str]]] = [
    ("paper", "Paper / Purpur（Bukkit 系）", [
        r"\b(?:Async )?(?:Chat|Server) thread/(?:INFO|WARN|ERROR)\]",
        r"This server is running (?:Paper|Purpur|Pufferfish|Folia|Leaves)",
    ]),
    ("bukkit", "Spigot / Bukkit（经典）", [
        r"^\[\d{2}:\d{2}:\d{2}\] \[(?:Server thread|main|Thread-\d+)/(?:INFO|WARN|ERROR)\]",
        r"^\[\d{2}:\d{2}:\d{2} (?:INFO|WARN|ERROR)\]",
    ]),
    ("forge-new", "Forge 1.13+ / NeoForge", [
        r"\[[^\]]+/(?:INFO|WARN|ERROR)\] \[[^\]]+\]",
        r"MinecraftForge|NeoForge",
    ]),
    ("forge-legacy", "Forge 1.7–1.12（FML 旧格式）", [
        r"\[\d{2}[A-Za-z]{3}\d{4} [\d:.]+\]",
        r"cpw\.mods\.fml",
    ]),
    ("fabric", "Fabric / Quilt", [
        r"\[(?:main|Worker[^\]]*|Render thread)[^\]]*/(?:INFO|WARN|ERROR)\] \(",
        r"Fabric Loader|Quilt Loader",
    ]),
    ("crash-report", "崩溃报告（crash-report）", [
        r"---- Minecraft Crash Report ----",
        r"^\s*Description:\s",
    ]),
]

SUPPORTED_VERSIONS = "1.7 – 1.21.x"

FORMAT_LABELS: dict[str, str] = {
    "paper": "Paper / Purpur（Bukkit 系）",
    "bukkit": "Spigot / Bukkit（经典前缀）",
    "forge-new": "Forge 1.13+ / NeoForge",
    "forge-legacy": "Forge 1.7–1.12（FML 旧格式）",
    "fabric": "Fabric / Quilt",
    "crash-report": "崩溃报告（crash-report）",
    "vanilla": "原版服务端",
    "generic": "通用 / 未识别",
}


def _detect_format(text: str) -> tuple[str, str, int]:
    """按"特征强度"顺序判定日志格式，返回 (标识, 中文标签, 命中数)。

    不用简单计数，因为 Bukkit 与 Paper 的行前缀高度重叠，
    基于核心标识与独有特征判断更可靠。
    """
    t = text[:600000]
    checks: list[tuple[str, str]] = [
        ("crash-report", r"---- Minecraft Crash Report ----"),
        ("fabric", r"Fabric Loader|Quilt Loader|fabric-loader"),
        ("forge-legacy", r"cpw\.mods\.fml|\[\d{2}[A-Za-z]{3}\d{4} [\d:.]+\]"),
        ("forge-legacy", r"\[ForgeModLoader\]|Forge Mod Loader version"),
        ("forge-new", r"MinecraftForge|NeoForge|Forge mod loading|net\.neoforged"),
        ("paper", r"This server is running (?:Paper|Purpur|Pufferfish|Folia|Leaves)"),
        ("paper", r"^\[\d{2}:\d{2}:\d{2} (?:INFO|WARN|ERROR)\]"),
        ("bukkit", r"CraftBukkit version|This server is running (?:Spigot|Bukkit)"),
        ("bukkit", r"^\[\d{2}:\d{2}:\d{2}\] \[(?:Server thread|main|Thread-\d+)/"),
        ("vanilla", r"Starting minecraft server version"),
    ]
    for key, pat in checks:
        if re.search(pat, t, re.IGNORECASE | re.MULTILINE):
            return key, FORMAT_LABELS[key], 1
    return "generic", FORMAT_LABELS["generic"], 0


def _build_report(a: dict[str, Any]) -> str:
    lines = []
    lines.append("# Minecraft 服务器日志诊断报告\n")
    lines.append(f"- 生成时间：{a['generated_at']}")
    lines.append(f"- 健康评分：**{a['score']}/100**（{a['grade']}）")
    lines.append(f"- 分析行数：{a['stats']['lines']}")
    lines.append(f"- 发现问题：{len(a['issues'])} 项（致命 {a['stats']['critical']} / 严重 {a['stats']['high']} / 中等 {a['stats']['medium']}）\n")
    s = a["server"]
    lines.append("## 服务端信息\n")
    lines.append(f"| 项目 | 值 |\n| --- | --- |")
    lines.append(f"| 核心 | {s.get('type') or '—'} |")
    lines.append(f"| 版本 | {s.get('version') or '—'} |")
    lines.append(f"| 加载器 | {s.get('loader') or '—'} |")
    lines.append(f"| 日志格式 | {(a.get('compat') or {}).get('format_label') or '通用'} |")
    lines.append(f"| Java | {s.get('java') or '—'} |")
    lines.append(f"| 最大内存 | {s.get('xmx') or '—'} |")
    lines.append(f"| 世界 | {s.get('world') or '—'} |")
    lines.append(f"| 插件/模组 | {s.get('plugins_count') or s.get('mods_count') or '—'} |\n")
    if a["issues"]:
        lines.append("## 问题详情\n")
        for i, issue in enumerate(a["issues"], 1):
            lines.append(f"### {i}. [{issue['severity_label']}] {issue['title']}\n")
            lines.append(f"**原因**：{issue['cause']}\n")
            lines.append(f"**影响**：{issue['impact']}\n")
            lines.append("**修复步骤**：")
            for step in issue["solutions"]:
                lines.append(f"1. {step}")
            if issue["evidence"]:
                ev = issue["evidence"][0]
                lines.append(f"\n**日志证据**（第 {ev['line']} 行）：\n")
                lines.append("```")
                lines.append(ev["text"])
                lines.append("```")
            lines.append("")
    else:
        lines.append("## 结论\n\n未在日志中发现已知的异常模式。\n")
    return "\n".join(lines)


def analyze(text: str, filename: str = "latest.log") -> dict[str, Any]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    raw_lines = text.split("\n")
    # 单行过长（比如把整份 JSON 粘进来）会让 50+ 条规则逐条跑大字符串，
    # 5MB 单行能跑到 6 秒以上并阻塞事件循环。日志行不可能这么长，
    # 截断到 4000 字对规则匹配没有影响。
    lines = [l[:MAX_LINE_CHARS] for l in raw_lines[:MAX_LINES]]
    n = len(lines)
    # 后面还有几处全文正则（掉刻事件、上下线玩家、服务端信息），
    # 统一跑在截断后的文本上，超长单行就不会把整条链路拖慢
    scan_text = "\n".join(lines)

    issues: list[dict[str, Any]] = []
    for rule in RULES:
        hits: list[tuple[int, str]] = []
        for idx, line in enumerate(lines):
            for pat in rule["patterns"]:
                if pat.search(line):
                    hits.append((idx, line))
                    break
            if len(hits) >= 12:
                break
        if not hits:
            continue
        evidence = []
        for idx, line in hits[:3]:
            start = max(0, idx - 2)
            end = min(n, idx + 3)
            evidence.append({
                "line": idx + 1,
                "text": _short(line),
                "context": [
                    {"line": j + 1, "text": _short(lines[j], 240), "hit": j == idx}
                    for j in range(start, end) if lines[j].strip()
                ],
            })
        meta = SEVERITY_META[rule["severity"]]
        issues.append({
            "id": rule["id"],
            "title": rule["title"],
            "severity": rule["severity"],
            "severity_label": meta["label"],
            "color": meta["color"],
            "category": rule["category"],
            "cause": rule["cause"],
            "impact": rule["impact"],
            "solutions": rule["solutions"],
            "docs": rule.get("docs"),
            "tags": rule.get("tags", []),
            "count": len(hits),
            "evidence": evidence,
        })

    order = {k: i for i, k in enumerate(SEVERITY_ORDER)}
    issues.sort(key=lambda x: (order[x["severity"]], -x["count"]))

    penalty = 0.0
    seen_sev: dict[str, int] = {}
    for issue in issues:
        base = SEVERITY_META[issue["severity"]]["penalty"]
        k = seen_sev.get(issue["severity"], 0)
        seen_sev[issue["severity"]] = k + 1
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

    errors = warns = 0
    for line in lines:
        sev = _line_severity(line)
        if sev == "error":
            errors += 1
        elif sev == "warn":
            warns += 1

    tick_events = []
    for m in re.finditer(r"Running (\d+)ms or (\d+) ticks behind", scan_text):
        tick_events.append({"ms": int(m.group(1)), "ticks": int(m.group(2))})
    for m in re.finditer(r"A single server tick took ([\d.]+) seconds", scan_text):
        tick_events.append({"ms": int(float(m.group(1)) * 1000), "ticks": 0})

    joined = re.findall(r"([A-Za-z0-9_]{1,16}) joined the game", scan_text)
    left = re.findall(r"([A-Za-z0-9_]{1,16}) left the game", scan_text)

    timeline = []
    for idx, line in enumerate(lines):
        lvl = _line_severity(line)
        notable = lvl in ("error", "warn") or re.search(
            r"(joined the game|left the game|Can't keep up|Stopping server|Done \(|Watchdog|Starting minecraft server)",
            line, re.IGNORECASE)
        if not (notable and line.strip()):
            continue
        time_str = ""
        tm = _TS_STRIP.match(line)
        if tm:
            mm = re.search(r"\d{2}:\d{2}:\d{2}", tm.group(0))
            time_str = mm.group(0) if mm else ""
        else:
            mm = re.match(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", line)
            if mm:
                time_str = mm.group(1)
        body = _TS_STRIP.sub("", line, count=1)
        timeline.append({"time": time_str, "level": lvl, "text": _short(body, 200), "line": idx + 1})
    timeline = timeline[-80:]

    server = _extract_server_info(scan_text)
    fmt_key, fmt_label, fmt_hits = _detect_format(scan_text)

    top = issues[0] if issues else None
    if top:
        headline = f"检测到 {len(issues)} 类问题，最需要处理的是「{top['title']}」"
        level = top["severity"]
    else:
        headline = "未发现已知的异常模式，日志整体状态良好"
        level = "info"

    stats = {
        "lines": n,
        "errors": errors,
        "warns": warns,
        "critical": sum(1 for i in issues if i["severity"] == "critical"),
        "high": sum(1 for i in issues if i["severity"] == "high"),
        "medium": sum(1 for i in issues if i["severity"] == "medium"),
        "joined": len(joined),
        "unique_players": len(set(joined)),
        "max_tick_ms": max([e["ms"] for e in tick_events], default=0),
    }

    analysis = {
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "filename": filename,
        "score": score,
        "grade": grade,
        "level": level,
        "headline": headline,
        "stats": stats,
        "server": server,
        "compat": {
            "format": fmt_key,
            "format_label": fmt_label,
            "supported_versions": SUPPORTED_VERSIONS,
            "detected": fmt_hits > 0,
        },
        "issues": issues,
        "tick": {"events": tick_events[-60:], "max_ms": stats["max_tick_ms"], "count": len(tick_events)},
        "timeline": timeline,
        "players": {
            "joins": len(joined),
            "left": len(left),
            "unique": sorted(set(joined))[:30],
        },
    }
    analysis["report_md"] = _build_report(analysis)
    return analysis


def excerpt(text: str, limit: int = 400) -> str:
    return "\n".join(text.split("\n")[:limit])
