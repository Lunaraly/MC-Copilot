"""内置运维知识库 + 本地检索引擎。

没有配置大模型时，AI 助手使用本模块作答：关键词/同义词加权检索 + 结构化答案拼装。
"""
from __future__ import annotations

import re
from typing import Any

ARTICLES: list[dict[str, Any]] = [
    {
        "id": "tps",
        "title": "TPS 低 / 服务器卡顿怎么排查",
        "category": "性能",
        "tags": ["卡顿", "tps", "lag", "延迟", "掉帧", "很卡", "性能", "慢"],
        "problem": "TPS 低于 20 表示服务端跑不满每秒 20 次逻辑更新，玩家会感到方块回弹、怪物瞬移、交互无响应。排查要从「先量化、再定位、最后优化」三步走。",
        "steps": [
            "量化：安装 spark，执行 /spark tps 查看 1/5/15 分钟平均 TPS 与 CPU 占用。",
            "定位：执行 /spark profiler start，运行 60 秒后执行 /spark profiler stop，打开生成的链接看热点调用栈。",
            "看实体：/spark entity 检查是否有单一类型实体数量异常（掉落物、村民、盔甲架）。",
            "看区块：/spark chunk 或安装 Chunky 预生成地图，减少运行时区块生成。",
            "看红石：高频红石与漏斗是隐形杀手，用限流插件或 /gamerule randomTickSpeed 3 降低随机刻。",
            "优化：view-distance 调到 6–8、simulation-distance 4–6；开启 Paper 的 async-chunks；按需启用 entity-activation-range。",
            "硬件：MC 吃单核性能，优先提升 CPU 主频；玩家多时用 Velocity 拆分多个子服。",
        ],
        "commands": [
            "/spark tps",
            "/spark profiler start --timeout 60",
            "/spark entity",
            "/kill @e[type=item]",
            "/gamerule randomTickSpeed 3",
        ],
        "related": ["memory", "entity-lag", "pregen"],
    },
    {
        "id": "memory",
        "title": "内存怎么分配 / OutOfMemoryError 处理",
        "category": "性能",
        "tags": ["内存", "oom", "outofmemory", "xmx", "堆", "崩溃", "memory"],
        "problem": "内存不足是服务端崩溃最常见的原因。判断标准不是「用了多少」，而是 GC 后仍无法释放、日志出现 OutOfMemoryError。",
        "steps": [
            "先确定物理内存总量，-Xmx 建议设为物理内存的 50%–70%，给系统与堆外内存留余量。",
            "把 -Xms 与 -Xmx 设为相同值，避免堆反复伸缩带来的卡顿。",
            "1.12 以下建议 2–4G；1.16–1.20 生存服 4–8G；大型模组包 8–12G；再高收益递减。",
            "出现 OOM 时安装 spark，用 /spark heapdump 导出堆快照，再用 MAT 分析占用最大的对象。",
            "检查是否有插件缓存无限增长（统计、日志、地图类插件高发）。",
            "使用 Aikar 启动参数优化 GC（本工具「启动参数」页可生成）。",
        ],
        "commands": ["/spark heapdump", "/spark profiler --timeout 60", "free -h", "ps aux --sort=-%mem | head"],
        "related": ["tps", "startup-flags"],
    },
    {
        "id": "startup-flags",
        "title": "推荐的启动参数（Aikar's Flags）",
        "category": "性能",
        "tags": ["启动参数", "aikar", "gc", "jvm", "启动脚本", "优化"],
        "problem": "默认 JVM 参数对大堆内存并不友好，Aikar 参数针对 Minecraft 的分配特性调优了 G1GC，能显著减少 GC 停顿。",
        "steps": [
            "确认内存大小，8G 以内用 -Xmx8G 版本，超过 12G 需把 G1NewSizePercent 调为 20、G1MaxNewSizePercent 调为 40。",
            "在启动脚本中使用完整参数，不要只写 -Xmx。",
            "Java 17/21 建议加 -XX:+UseG1GC 与 -XX:+ParallelRefProcEnabled。",
            "不要加 -XX:+DisableExplicitGC，会破坏 NIO 直接内存回收。",
            "用本工具「启动参数」页面按内存一键生成，并下载 start.sh。",
        ],
        "commands": ["java -Xms4G -Xmx4G -XX:+UseG1GC -jar server.jar nogui"],
        "related": ["memory", "tps"],
    },
    {
        "id": "mods-conflict",
        "title": "模组冲突怎么快速定位",
        "category": "模组",
        "tags": ["模组", "冲突", "mod", "mixin", "崩溃", "forge", "fabric", "启动失败"],
        "problem": "模组服的崩溃 80% 来自三类原因：缺前置、版本不匹配、两个模组改同一处代码。crash-report 已经把答案写在里面了。",
        "steps": [
            "打开 crash-reports/ 下最新的报告，先看 Description 与 Failure message。",
            "看「Mixin apply failed」段落，它会点明冲突的模组与被注入的目标类。",
            "看「Mod File:」列表，把最近新加的模组先全部移出，确认能启动后二分法加回。",
            "核对每个模组的 MC 版本与加载器版本要求，1.20.1 的模组不能混进 1.20.4。",
            "确认前置齐全：Fabric 必装 Fabric API；Forge 常见前置有 Architectury、GeckoLib、KubeJS。",
            "用 Prism Launcher / Modrinth App 管理实例，它会自动校验依赖。",
        ],
        "commands": ["ls mods/", "grep -i 'mixin apply failed' crash-reports/latest.txt"],
        "related": ["crash-report", "java-version"],
    },
    {
        "id": "crash-report",
        "title": "怎么看 crash-report（崩溃报告）",
        "category": "模组",
        "tags": ["crash", "崩溃报告", "crash-report", "报错", "堆栈"],
        "problem": "崩溃报告结构固定，按区块读能很快定位根因，不需要看懂每一行堆栈。",
        "steps": [
            "Description：一句话结论，例如 “Ticking entity” 表示某个实体 tick 时崩溃。",
            "Failure message：模组加载器给出的具体原因，最常见的有效信息在这里。",
            "Stacktrace：从上往下找第一个不是 net.minecraft / java. 的包名，那通常就是出错模组。",
            "System Details：确认 Java 版本、分配内存、加载器版本是否符合要求。",
            "Mod List：核对是否安装了冲突组合（如 OptiFine + Sodium 系）。",
            "把整份报告拖进本工具的「日志诊断」，会自动匹配已知故障模式并给出修复步骤。",
        ],
        "commands": ["cat crash-reports/$(ls -t crash-reports | head -1)"],
        "related": ["mods-conflict", "java-version"],
    },
    {
        "id": "java-version",
        "title": "Java 版本怎么选",
        "category": "环境",
        "tags": ["java", "jdk", "版本", "unsupportedclassversion", "环境"],
        "problem": "Java 版本错误会导致服务端一个类都加载不了，报 UnsupportedClassVersionError。",
        "steps": [
            "MC 1.16.5 及以下：Java 8（部分 1.16.5 核心可用 11）。",
            "MC 1.17 – 1.20.4：Java 17。",
            "MC 1.20.5 及以上：Java 21。",
            "推荐 Adoptium Temurin（免费、长期支持），避免使用来路不明的整合包自带 JRE。",
            "装多个版本时用绝对路径启动：/usr/lib/jvm/java-17-openjdk/bin/java -jar server.jar。",
            "用 java -version 确认实际生效版本，注意 PATH 优先级。",
        ],
        "commands": ["java -version", "update-alternatives --config java", "ls /usr/lib/jvm"],
        "related": ["mods-conflict", "port"],
    },
    {
        "id": "port",
        "title": "端口占用 / 玩家连不上",
        "category": "网络",
        "tags": ["端口", "连不上", "address already in use", "25565", "防火墙", "安全组", "网络"],
        "problem": "玩家连不上通常分三层：服务端没起、端口没通、地址不对。逐层排查最快。",
        "steps": [
            "确认服务端进程在跑：ps aux | grep java，日志最后一行应为 Done (xx.xxxs)!。",
            "确认端口监听：ss -lptn 'sport = :25565'。",
            "端口被占用时找到 PID 并处理：ss -lptn 'sport = :25565' 后 kill <pid>。",
            "云服务器要在控制台安全组放行 TCP 25565（入站），本机防火墙 ufw allow 25565。",
            "用本工具「服务器状态」页从外部探测一次，能直接区分「服务端问题」和「网络问题」。",
            "域名解析可用 SRV 记录隐藏端口；没有 SRV 时玩家必须带 :端口。",
        ],
        "commands": [
            "ss -lptn 'sport = :25565'",
            "ufw allow 25565/tcp",
            "curl -v telnet://127.0.0.1:25565",
        ],
        "related": ["java-version", "security"],
    },
    {
        "id": "whitelist",
        "title": "白名单与 OP 权限管理",
        "category": "管理",
        "tags": ["白名单", "whitelist", "op", "权限", "管理员", "uuid"],
        "problem": "公开服必须开白名单，否则会被扫描器与熊孩子光顾。白名单依赖 UUID，离线服与正版服的 UUID 不同。",
        "steps": [
            "server.properties 设置 white-list=true 与 enforce-whitelist=true。",
            "控制台执行 whitelist add <玩家名>，或直接编辑 whitelist.json。",
            "离线服 UUID 由 “OfflinePlayer:<名字>” 的 MD5 生成（本工具「白名单」页可批量生成）。",
            "给管理权限：op <玩家名>，权限等级在 ops.json 的 level 字段（1–4）。",
            "更细粒度用 LuckPerms，不要给所有人 OP。",
            "定期清理离职管理员：deop <玩家名>。",
        ],
        "commands": ["whitelist add Steve", "whitelist reload", "op Steve", "deop Steve"],
        "related": ["security", "backup"],
    },
    {
        "id": "backup",
        "title": "自动备份怎么做才安全",
        "category": "运维",
        "tags": ["备份", "backup", "存档", "恢复", "定时", "数据安全"],
        "problem": "直接 cp 正在运行的世界文件夹会得到损坏的存档。正确做法是先冻结写入再复制，或使用支持热备份的工具。",
        "steps": [
            "控制台执行 save-off 与 save-all，等待保存完成后再复制世界目录。",
            "复制完成后执行 save-on 恢复自动保存。",
            "用脚本 + cron 每天凌晨执行，保留最近 7 天与每周 1 份，异地存一份。",
            "推荐工具：rsync（增量）、restic / borg（去重加密）、或插件 FastBack / CoreProtect 的备份功能。",
            "定期做恢复演练，没验证过的备份等于没有备份。",
        ],
        "commands": [
            "save-off",
            "save-all",
            "rsync -a --delete /srv/mc/world/ /backup/world-$(date +%F)/",
            "save-on",
        ],
        "related": ["world-corrupt", "security"],
    },
    {
        "id": "world-corrupt",
        "title": "存档损坏 / 区块丢失怎么救",
        "category": "运维",
        "tags": ["存档", "损坏", "区块", "corrupt", "region", "回档", "世界"],
        "problem": "异常关机、磁盘写满、多进程同时写世界都会造成 region 文件损坏，表现为区块加载失败或掉入虚空。",
        "steps": [
            "立即停服并完整备份世界目录，任何修复都在副本上做。",
            "用 Region Fixer 扫描，它会列出损坏区块并可尝试重建。",
            "单个 region 损坏时可删除该 .mca 文件让服务器重新生成（该区域建筑会丢失）。",
            "level.dat 损坏时用备份替换 level.dat，保留 region 目录，通常能救回地形。",
            "恢复后先在小号上验证，再开放玩家进入。",
            "根治：配置 UPS、避免磁盘写满、备份与游戏目录分离。",
        ],
        "commands": ["cp -a world world.bak-$(date +%F)", "dmesg | grep -i 'i/o error'"],
        "related": ["backup", "disk"],
    },
    {
        "id": "security",
        "title": "服务器安全加固清单",
        "category": "运维",
        "tags": ["安全", "防熊", "ddos", "攻击", "ssh", "加固", "防作弊"],
        "problem": "公网 MC 服务器每天都在被扫描。默认配置下，OP 提权、离线服冒名、面板弱口令是最常见的失陷路径。",
        "steps": [
            "关闭在线模式仅限内网/好友服；公开离线服必须装 AuthMe 强制登录密码。",
            "不要给玩家 OP；管理员权限走 LuckPerms，按需授予。",
            "SSH 禁用密码登录改密钥，改默认 22 端口，安装 fail2ban。",
            "面板（宝塔/1Panel/MCSManager）改默认路径与强密码，开启二次验证。",
            "开启 Paper 的防止书与告示牌 NBT 炸弹、限制命令方块。",
            "安装 CoreProtect 记录方块改动，被盗可回滚。",
            "接入高防或 Cloudflare Spectrum 缓解 DDoS；至少隐藏真实 IP。",
            "定期更新服务端核心与插件，旧版本漏洞是主要入口。",
        ],
        "commands": ["fail2ban-client status sshd", "lastb | head", "grep 'Failed password' /var/log/auth.log | tail"],
        "related": ["whitelist", "backup"],
    },
    {
        "id": "plugins",
        "title": "开服必备插件推荐",
        "category": "插件",
        "tags": ["插件", "推荐", "必备", "paper", "spigot", "sponge"],
        "problem": "插件不是越多越好，每多一个就多一份性能开销与冲突风险。按「基础 → 管理 → 玩法」分层装。",
        "steps": [
            "基础层：LuckPerms（权限）、Vault（经济接口）、PlaceholderAPI（变量）、EssentialsX（基础指令）。",
            "管理层：CoreProtect（方块日志回滚）、AuthMe（登录）、Plan（数据统计）、WorldGuard（区域保护）。",
            "性能层：spark（诊断）、Chunky（预生成）、ClearLag（清理掉落物，慎用）。",
            "玩法层按需：Citizens（NPC）、MythicMobs（自定义怪物）、Jobs（职业）。",
            "每装一个插件都重启验证日志，不要一次装十个。",
        ],
        "commands": ["plugins", "pl", "version LuckPerms"],
        "related": ["tps", "permissions"],
    },
    {
        "id": "permissions",
        "title": "LuckPerms 权限配置入门",
        "category": "插件",
        "tags": ["luckperms", "权限", "组", "prefix", "继承"],
        "problem": "权限系统的核心是「组 → 继承 → 前缀」，配好组之后玩家只归属组，不要逐个玩家配权限。",
        "steps": [
            "/lp creategroup default 创建组，/lp creategroup vip 依此类推。",
            "/lp group vip permission set essentials.fly true 授予权限。",
            "/lp group vip parent add default 让 vip 继承 default。",
            "/lp group vip meta setprefix 100 &6[VIP] 设置聊天前缀。",
            "/lp user Steve parent add vip 把玩家加入组。",
            "配置完 /lp sync 同步到所有子服。",
        ],
        "commands": [
            "/lp creategroup vip",
            "/lp group vip parent add default",
            "/lp group vip permission set essentials.fly true",
            "/lp user Steve parent add vip",
        ],
        "related": ["plugins", "whitelist"],
    },
    {
        "id": "proxy",
        "title": "群组服架构（Velocity / BungeeCord）",
        "category": "架构",
        "tags": ["群组", "velocity", "bungeecord", "子服", "跨服", "架构", "代理"],
        "problem": "玩家变多后单服扛不住，需要用代理层把玩家分到多个子服，同时保持同一个入口地址。",
        "steps": [
            "代理层用 Velocity（性能与维护性优于 BungeeCord），子服用 Paper。",
            "代理与子服放同一内网，子服设置 online-mode=false 并只监听内网地址。",
            "子服在 paper-global.yml 配置 proxies.velocity，填写 forwarding-secret。",
            "代理的 server.properties 不要暴露公网，只开放代理端口。",
            "权限用 LuckPerms 的同步功能跨服共享。",
            "玩家用 /server <子服> 切换，或用代理插件做自动分流。",
        ],
        "commands": ["/server lobby", "/velocity", "velocity dump"],
        "related": ["tps", "permissions"],
    },
    {
        "id": "pregen",
        "title": "预生成地图（Chunky）减少卡顿",
        "category": "性能",
        "tags": ["预生成", "chunky", "区块", "地图", "卡顿"],
        "problem": "玩家探索新区域时服务端要实时生成地形，这是最耗 CPU 的操作，也是卡顿尖峰的主要来源。",
        "steps": [
            "安装 Chunky（Paper 插件版或 Fabric 模组版）。",
            "/chunky radius 2000 设定范围，/chunky start 开始预生成。",
            "预生成期间限制玩家进入，或放到凌晨执行。",
            "用 /chunky progress 查看进度，1.20 下大约每 1000 半径需要数小时。",
            "完成后设置 worldborder 略小于预生成范围，避免玩家跑出边界触发实时生成。",
        ],
        "commands": ["/chunky radius 2000", "/chunky start", "/chunky progress", "/worldborder set 4000"],
        "related": ["tps"],
    },
    {
        "id": "entity-lag",
        "title": "实体过多导致卡顿怎么清理",
        "category": "性能",
        "tags": ["实体", "掉落物", "item", "村民", "盔甲架", "清理", "卡"],
        "problem": "掉落物、经验球、村民、盔甲架数量失控会让实体 tick 占用大量主线程时间。",
        "steps": [
            "/spark entity 查看各维度实体类型与数量。",
            "清理掉落物：/kill @e[type=item]。",
            "限制村民繁殖与刷怪笼：用插件或 gamerule doMobSpawning false（谨慎）。",
            "用 EntityLimiter / Limit Entities 之类插件设置每区块实体上限。",
            "检查红石机器是否在无限产出物品（漏斗矿车、农场收集）。",
            "定期重启可缓解，但根治要找到产出源。",
        ],
        "commands": ["/spark entity", "/kill @e[type=item]", "/kill @e[type=experience_orb]"],
        "related": ["tps", "redstone"],
    },
    {
        "id": "redstone",
        "title": "红石机器拖慢服务器怎么办",
        "category": "性能",
        "tags": ["红石", "redstone", "高频", "漏斗", "hopper", "卡"],
        "problem": "高频红石（时钟电路）与大量漏斗每 tick 都在做大量计算与物品转移检测，是隐形性能杀手。",
        "steps": [
            "用 Paper 的 redstone-implementation 选项（1.20.2+ 可切换为 alternate-current 提升性能）。",
            "限制漏斗：spigot.yml 的 hopper-transfer 与 ticks-per-hopper-transfer 调高。",
            "用 spark profiler 确认是否为红石/漏斗热点，再动配置。",
            "禁止玩家建造高频时钟：WorldGuard 或插件检测。",
            "大型农场建议做分区限流，避免同 tick 集中运算。",
        ],
        "commands": ["/spark profiler --timeout 60", "/paper dumpplugins"],
        "related": ["tps", "entity-lag"],
    },
    {
        "id": "motd",
        "title": "设置彩色 MOTD 与服务器图标",
        "category": "配置",
        "tags": ["motd", "图标", "icon", "彩色", "服务器列表"],
        "problem": "MOTD 支持 § 颜色代码与十六进制颜色，图标必须是 64×64 的 PNG。",
        "steps": [
            "server.properties 的 motd 支持 \\u00A7 转义：motd=\\u00A7a生存服 \\u00A77| \\u00A7e1.20.4",
            "颜色代码：§0-§9、§a-§f，§l 粗体、§o 斜体、§n 下划线、§m 删除线、§k 乱码。",
            "十六进制颜色用 Paper 的 motd 组件或 MiniMessage 格式。",
            "图标：把 64×64 PNG 命名为 server-icon.png 放到服务端根目录。",
            "改完重启或执行 /reload（不推荐 reload，用重启更安全）。",
        ],
        "commands": ["/motd", "file server-icon.png"],
        "related": ["config"],
    },
    {
        "id": "config",
        "title": "server.properties 关键项说明",
        "category": "配置",
        "tags": ["server.properties", "配置", "视距", "正版", "难度", "参数"],
        "problem": "大部分性能与体验问题可以在 server.properties 里调好，重点是视距、模拟距离与在线模式。",
        "steps": [
            "view-distance=8：视距，影响带宽与客户端性能，不要盲目调 32。",
            "simulation-distance=6：模拟距离，影响实体与方块更新范围，比视距更吃 CPU。",
            "online-mode=true：正版验证，离线服必须配合 AuthMe。",
            "max-players 按实际承载设置，写 1000 不会让服务器变强。",
            "network-compression-threshold=256：压缩阈值，内网可调高减少 CPU。",
            "sync-chunk-writes=false：Paper 中可降低区块写入阻塞（SSD 环境）。",
            "用本工具「配置生成」页按预设生成完整配置。",
        ],
        "commands": ["grep -v '^#' server.properties | grep -v '^$'"],
        "related": ["motd", "tps"],
    },
    {
        "id": "disk",
        "title": "磁盘写满 / 日志过大怎么处理",
        "category": "运维",
        "tags": ["磁盘", "no space", "日志", "log", "清理", "空间"],
        "problem": "日志、崩溃报告、备份是世界之外最占空间的东西，写满磁盘会直接导致存档损坏。",
        "steps": [
            "df -h 找到写满的分区，du -sh /srv/mc/* | sort -h 定位大目录。",
            "清理旧日志：find logs -name '*.log.gz' -mtime +14 -delete。",
            "配置 logrotate，按天切割、压缩、保留 14 天。",
            "崩溃报告与备份目录定期清理，或迁到对象存储。",
            "设置磁盘使用率告警（80% 预警）。",
        ],
        "commands": ["df -h", "du -sh * | sort -h", "journalctl --vacuum-size=200M"],
        "related": ["world-corrupt", "backup"],
    },
    {
        "id": "authme",
        "title": "离线服如何防止冒名登录",
        "category": "安全",
        "tags": ["离线", "offline", "authme", "登录", "冒名", "盗号", "正版"],
        "problem": "online-mode=false 时任何人都能用别人的名字进服，必须用登录插件做密码验证。",
        "steps": [
            "安装 AuthMeReloaded，配置 mysql 或 sqlite 存储。",
            "设置会话超时、登录尝试次数、未登录时的移动限制。",
            "启用 IP 绑定与 /email add 找回，减少盗号。",
            "配合白名单（white-list=true）双重保护。",
            "提醒玩家不要在其他服使用相同密码。",
        ],
        "commands": ["/authme register Steve <password>", "/authme forcelogin Steve"],
        "related": ["security", "whitelist"],
    },
    {
        "id": "geyser",
        "title": "让基岩版玩家进 Java 服（Geyser）",
        "category": "互通",
        "tags": ["基岩", "geyser", "手机", "互通", "bedrock", "floodgate"],
        "problem": "Geyser 把基岩版协议翻译成 Java 协议，可与 Floodgate 配合让基岩玩家免正版验证进入。",
        "steps": [
            "安装 Geyser-Spigot（或独立版），放入 plugins。",
            "UDP 19132 端口需要在防火墙/安全组放行（基岩版是 UDP，不是 TCP）。",
            "配置 config.yml 的 remote.address 指向 Java 服地址。",
            "同时装 Floodgate 可让基岩玩家无需 Java 正版账号。",
            "注意基岩版无战斗冷却、部分红石行为差异，需在玩法上适配。",
        ],
        "commands": ["/geyser reload", "/geyser dump"],
        "related": ["proxy", "port"],
    },
    {
        "id": "viaversion",
        "title": "跨版本支持（ViaVersion 系列）",
        "category": "互通",
        "tags": ["跨版本", "viaversion", "版本", "客户端", "兼容"],
        "problem": "服务端只能接受同版本客户端，老玩家升级客户端后进不来。ViaVersion 让新客户端连旧服务端。",
        "steps": [
            "ViaVersion：允许更高版本客户端连接。",
            "ViaBackwards：允许更低版本客户端连接。",
            "ViaRewind：支持 1.8/1.9 老版本。",
            "三个插件按需装，装在代理层或子服均可（装代理层性能更好）。",
            "跨版本会带来物品/音效差异，重要玩法需回归测试。",
        ],
        "commands": ["/viaversion list", "/viaversion reload"],
        "related": ["proxy", "port"],
    },
    {
        "id": "restart",
        "title": "定时重启与自动拉起",
        "category": "运维",
        "tags": ["重启", "定时", "systemd", "守护", "自动", "崩溃重启"],
        "problem": "长时间运行会积累内存碎片与实体，定时重启能缓解；同时需要进程守护防止崩溃后长时间离线。",
        "steps": [
            "用 systemd 管理服务，设置 Restart=on-failure 与 RestartSec=10。",
            "定时重启：cron 在凌晨执行 systemctl restart mc，重启前先 RCON 发送 save-all。",
            "不要用 kill -9，先 /stop 让世界正常保存。",
            "重启前 5 分钟用 /title 或 /say 公告提醒玩家。",
            "记录每次重启原因，频繁崩溃要查根因而不是靠重启掩盖。",
        ],
        "commands": ["systemctl restart mc", "systemctl status mc", "crontab -e"],
        "related": ["backup", "security"],
    },
    {
        "id": "rcon",
        "title": "RCON 远程执行命令",
        "category": "运维",
        "tags": ["rcon", "远程", "命令", "自动化", "脚本"],
        "problem": "RCON 让脚本/面板在不进游戏的情况下执行控制台命令，是自动化运维的基础。",
        "steps": [
            "server.properties 开启 enable-rcon=true，设置 rcon.port 与强密码。",
            "RCON 端口绝不要暴露公网，仅监听 127.0.0.1 或用防火墙限制来源。",
            "用 mcrcon 命令行工具：mcrcon -H 127.0.0.1 -P 25575 -p <密码> 'list'。",
            "自动化脚本里可用于定时 save-all、公告、备份前冻结写入。",
            "泄露 RCON 密码等于把服务器控制台交给别人，务必强密码 + 内网。",
        ],
        "commands": ["mcrcon -H 127.0.0.1 -P 25575 -p pass 'save-all'", "rcon-cli list"],
        "related": ["restart", "security"],
    },
    {
        "id": "panel",
        "title": "用面板管理服务器（MCSManager / 宝塔）",
        "category": "运维",
        "tags": ["面板", "mcsmanager", "宝塔", "1panel", "管理", "部署"],
        "problem": "面板能可视化启停、看日志、传文件，但面板本身也是攻击面，需要加固。",
        "steps": [
            "MCSManager 适合多实例管理，Web 端口改非默认并设强密码。",
            "宝塔/1Panel 适合整机管理，注意不要在同一台机器装多个面板。",
            "面板账号开启二次验证，限制访问 IP。",
            "不要用面板的 root 执行功能跑来源不明的脚本。",
            "面板只做管理，服务端仍建议用独立低权限用户运行。",
        ],
        "commands": ["systemctl status mcsm", "ss -lptn 'sport = :23333'"],
        "related": ["security", "restart"],
    },
    {
        "id": "tick-freeze",
        "title": "服务器突然整个卡住几十秒",
        "category": "性能",
        "tags": ["卡住", "卡死", "无响应", "watchdog", "冻结", "tick"],
        "problem": "整服冻结但没崩溃，通常是主线程被一次长任务阻塞：区块生成、世界保存、同步 IO、GC 长停顿。",
        "steps": [
            "看日志时间戳跳变：卡住前后是否有 “Can't keep up” 或 “A single server tick took”。",
            "若是保存导致，检查磁盘 IO（iostat -x 1）与 sync-chunk-writes 设置。",
            "若是 GC 导致，加 -Xlog:gc 观察停顿时间。",
            "若是区块生成导致，用 Chunky 预生成。",
            "用 spark profiler 抓一次卡顿窗口的采样，能直接看到阻塞方法。",
        ],
        "commands": ["iostat -x 1", "jstat -gcutil <pid> 1000", "/spark profiler --timeout 30"],
        "related": ["tps", "pregen", "memory"],
    },
    {
        "id": "player-data",
        "title": "玩家进不来 / 数据异常",
        "category": "运维",
        "tags": ["玩家", "进不来", "playerdata", "数据", "卡住", "登录"],
        "problem": "玩家卡在加载地形、进服后背包清空、位置异常，多与玩家数据文件或权限有关。",
        "steps": [
            "先看日志是否有 Invalid player data 或 Timeout。",
            "让玩家换版本/关模组复测，排除客户端问题。",
            "备份后删除 world/playerdata/<uuid>.dat 让其重建（背包会重置）。",
            "检查 usercache.json 是否有重复条目。",
            "离线服确认 AuthMe 未把玩家锁在登录状态。",
        ],
        "commands": ["ls world/playerdata | head", "grep <name> usercache.json"],
        "related": ["world-corrupt", "authme"],
    },
    {
        "id": "deploy",
        "title": "从零开一个 Paper 服务器（Linux）",
        "category": "入门",
        "tags": ["开服", "部署", "paper", "安装", "新手", "linux"],
        "problem": "开服只需要四步：装 Java、下核心、同意 EULA、写启动脚本。",
        "steps": [
            "装 Java 21：apt install openjdk-21-jre-headless（或 Temurin）。",
            "建目录与专用用户：useradd -r -m mc && mkdir -p /srv/mc && chown mc:mc /srv/mc。",
            "下载 Paper 核心：从 papermc.io 获取对应版本的最新构建，放入目录命名 server.jar。",
            "首次启动 java -Xms2G -Xmx4G -jar server.jar nogui，会生成 eula.txt。",
            "改 eula=true 后再次启动，看到 Done (xx.xxxs)! 即成功。",
            "安全组放行 25565/TCP，用本工具「服务器状态」验证外部可达。",
            "建议用 systemd 托管，崩溃自动拉起。",
        ],
        "commands": [
            "java -Xms4G -Xmx4G -jar server.jar nogui",
            "systemctl enable --now mc",
        ],
        "related": ["java-version", "port", "startup-flags"],
    },
    {
        "id": "datapack",
        "title": "数据包不生效怎么排查",
        "category": "配置",
        "tags": ["数据包", "datapack", "pack_format", "不生效", "函数"],
        "problem": "数据包不生效九成是 pack_format 与版本不匹配，或目录结构不符合规范。",
        "steps": [
            "核对 pack.mcmeta 的 pack_format：1.20.1 为 15，1.20.4 为 26，1.21 为 48。",
            "目录结构必须是 <pack>/data/<namespace>/function/...（1.21 起改为 functions）。",
            "用 /datapack list 确认已识别，/reload 重载。",
            "看日志是否有 Failed to load function，按文件路径修正语法。",
            "先用一个最小可用包验证，再逐步加内容。",
        ],
        "commands": ["/datapack list", "/reload"],
        "related": ["config"],
    },
]

SYNONYMS = {
    "卡": ["tps", "卡顿", "性能"],
    "卡顿": ["tps", "性能", "卡"],
    "lag": ["tps", "卡顿"],
    "延迟": ["tps", "网络"],
    "崩": ["崩溃", "crash", "报错"],
    "崩溃": ["crash", "报错", "模组"],
    "内存": ["oom", "xmx", "memory"],
    "报错": ["错误", "异常", "exception", "crash"],
    "开服": ["部署", "安装", "paper"],
    "权限": ["luckperms", "op", "组"],
    "备份": ["backup", "存档"],
    "存档": ["世界", "备份", "损坏"],
    "插件": ["plugin", "paper", "spigot"],
    "模组": ["mod", "forge", "fabric"],
    "防": ["安全", "加固", "攻击"],
    "进不去": ["连不上", "端口", "登录"],
    "连不上": ["端口", "防火墙", "网络"],
}


def _tokens(q: str) -> list[str]:
    q = q.lower()
    words = re.findall(r"[a-z0-9_\-\.]+|[\u4e00-\u9fa5]{1,4}", q)
    out = set(words)
    for key, syns in SYNONYMS.items():
        if key in q:
            out.update(syns)
    return [w for w in out if len(w) >= 1]


def search(query: str, limit: int = 4) -> list[tuple[float, dict[str, Any]]]:
    toks = _tokens(query)
    q = query.lower()
    scored: list[tuple[float, dict[str, Any]]] = []
    for art in ARTICLES:
        score = 0.0
        title = art["title"].lower()
        for t in toks:
            if t in title:
                score += 3.0
            if any(t in tag.lower() for tag in art["tags"]):
                score += 2.2
            body = (art["problem"] + "".join(art["steps"])).lower()
            if t in body:
                score += 0.8
        if art["title"].lower() in q:
            score += 6
        if score > 0:
            scored.append((score, art))
    scored.sort(key=lambda x: -x[0])
    return scored[:limit]


def answer(question: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
    hits = search(question, limit=3)
    strong = [h for h in hits if h[0] >= 3.0]

    parts: list[str] = []

    if context and context.get("issues"):
        top = context["issues"][0]
        parts.append(
            f"结合你刚才分析的日志，共发现 **{len(context['issues'])}** 类问题，"
            f"最可能是「**{top['title']}**」。"
        )
        ev = (top.get("evidence") or [{}])[0]
        if ev.get("text"):
            parts.append(f"\n命中日志第 **{ev.get('line')}** 行：\n```\n{str(ev['text'])[:240]}\n```")
        sols = top.get("solutions") or []
        if sols:
            parts.append("\n**先做这几步**")
            for i, s_ in enumerate(sols[:3], 1):
                parts.append(f"{i}. {s_}")
        if top.get("cause"):
            parts.append(f"\n**原因**：{top['cause']}")

    if strong:
        best = strong[0][1]
        parts.append(f"### {best['title']}\n")
        parts.append(best["problem"] + "\n")
        parts.append("**处理步骤**")
        for i, step in enumerate(best["steps"], 1):
            parts.append(f"{i}. {step}")
        if best.get("commands"):
            parts.append("\n**常用命令**")
            parts.append("```bash\n" + "\n".join(best["commands"]) + "\n```")
        related = [a for a in ARTICLES if a["id"] in best.get("related", [])]
        if related:
            parts.append("\n**相关**：" + "、".join(a["title"] for a in related[:3]))
        source_titles = "、".join(a["title"] for _, a in strong[:2])
        confidence = "high"
    else:
        if hits:
            parts.append("没有完全匹配的条目，下面是最接近的几篇，可以先看看：\n")
            for _, art in hits:
                parts.append(f"- **{art['title']}** — {art['problem'][:60]}…")
            parts.append("\n你也可以把问题描述得更具体，例如「1.20.4 Paper 装 30 个插件后 TPS 掉到 12」。")
            confidence = "low"
        else:
            parts.append(
                "我没有在知识库里找到对应条目。你可以：\n\n"
                "1. 把报错原文粘贴到「日志诊断」，我会按故障模式逐条分析；\n"
                "2. 在「设置」里接入大模型 API（OpenAI 兼容），获得更自由的问答能力；\n"
                "3. 描述得更具体一些：服务端核心、版本、玩家数、最近改动了什么。"
            )
            confidence = "none"
        source_titles = "、".join(a["title"] for _, a in hits[:2]) or "无"

    return {
        "answer": "\n".join(parts),
        "source": "本地知识库",
        "confidence": confidence,
        "matched": source_titles,
        "refs": [{"id": a["id"], "title": a["title"]} for _, a in hits],
    }


def all_articles() -> list[dict[str, Any]]:
    return [{"id": a["id"], "title": a["title"], "category": a["category"], "tags": a["tags"]} for a in ARTICLES]
