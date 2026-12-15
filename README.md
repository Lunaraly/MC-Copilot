# MC Copilot · Minecraft 服务器 AI 助手

给服主用的运维控制台：把 `latest.log` 或崩溃报告丢进去，30 秒内给出问题定位、修复步骤和可转发的诊断报告。
纯本地规则引擎驱动，**不配置任何 API Key 也能完整使用**；需要更强的自然语言问答时，可接入任意 OpenAI 兼容接口。

当前版本 **v1.9.4**（2026-12-15） · [部署指南](DEPLOY.md) · [更新记录](CHANGELOG.md) · MIT

> 部署步骤见 [DEPLOY.md](DEPLOY.md)，版本变化见 [CHANGELOG.md](CHANGELOG.md)，接口说明见下文。

---

## 功能

| 模块 | 能力 |
| --- | --- |
| **日志诊断** | 50+ 故障规则逐行匹配：OOM、Mixin 冲突、缺前置、端口占用、区块损坏、Watchdog、磁盘写满、权限不足、玩家数据损坏等；输出原因、影响、修复步骤与日志原文证据 |
| **健康评分** | 按问题严重度加权计算 0–100 分，分级为 健康 / 良好 / 需关注 / 风险 / 危险，附 Markdown 报告导出 |
| **负载时间线** | 提取 `Can't keep up` 与 `A single server tick took` 事件，绘制掉刻柱状图与事件流 |
| **AI 助手** | 内置 30 篇运维知识库（TPS 优化、内存、模组冲突、权限、备份、安全、群组服…），对话自动引用最近一次日志诊断结论；可切换到大模型 |
| **服务器状态** | 真实 Minecraft Server List Ping 协议握手，读取 MOTD（含颜色）、在线人数、版本、延迟、图标；自动解析 `_minecraft._tcp` SRV、双栈逐个尝试、30 秒缓存；失败时给出分层排查提示 |
| **配置生成** | 按场景（生存 / 创造 / RPG / 模组 / 群组子服）生成完整 `server.properties`，附风险提示 |
| **开服体检** | 解析 `server.properties` / Paper / Spigot / Bukkit 配置，给健康分与安全分：正版验证、白名单、RCON、Query、聊天签名单独成项 |
| **启动参数** | 按内存自动适配 Aikar's Flags，生成 `start.sh` / `start.bat` |
| **白名单 / OP** | 批量生成 `whitelist.json` / `ops.json`，离线 UUID 与 Java `UUID.nameUUIDFromBytes` 结果完全一致 |
| **MOTD 编辑** | 调色板 + 格式代码 + 十六进制渐变，按客户端排版实时预览；一键输出 `server.properties` 转义串、`§` 原文与插件用 `&` 代码 |
| **服务器图标** | 拖入图片校验 PNG 与 64×64，非正方形/尺寸不符时自动缩放或告警，检测透明像素，导出 `server-icon.png` |
| **崩溃报告** | 自动识别 `crash-report` 与 `hs_err_pid`，解析 Description、Caused by 链、可疑模组与系统信息；覆盖实体/方块实体 tick、Mixin、OOM、原生崩溃、区块损坏等 11 类模式 |
| **报错速查** | 51 条故障规则生成独立详情页，每条附真实日志原文并高亮命中部分，含原因、影响与修复步骤；服务端渲染、可被搜索引擎收录，附 sitemap |
| **性能分析** | 解析 Spark 报告：同时看主线程与异步 / 网络线程，按归属方、类名、方法名与自身占比四重匹配规则；校验采样时长、在线人数与采样窗口；读取 GC 与堆内存；用分片 `times` 区分尖峰与持续过载。支持链接拉取或上传报告 JSON，带 gzip 与 10 分钟缓存 |
| **报告分享** | 把最近一次诊断固化成只读链接，1 天过期、不可枚举、带 noindex；手机与聊天软件内置浏览器都能直接打开，可下载 Markdown 版 |
| **界面主题** | 小米 HyperOS 风格，白天 / 夜间两套配色，默认白天；顶栏或侧栏一键切换，选择记在本机，切换时状态栏颜色同步 |
| **命令速查** | 40+ 常用命令，按性能 / 管理 / 权限 / 保护分类，支持搜索 |
| **内容安全** | 危险词 / 敏感词拦截、提示注入防护、使用范围限定（只答 Minecraft）；命中时前端给结构化提示，后台可查审计记录 |
| **人机验证** | 自建滑动拼图验证码（Canvas 绘制、服务端生成与判分），用于**后台登录**与**意见反馈**两条入口；一次性通行证、答题限时、按 IP 限流，挡住脚本撞库与批量刷反馈 |
| **数据统计** | 后台第一屏：今日访问与提问、双轴趋势、功能使用分布、拦截类型、使用时段、访客终端、诊断结果、热门提问；只记次数与分类，不存 IP |
| **会话管理** | 后台按 IP 汇总近 24 小时访客操作与拦截情况，识别刷量、批量反馈等违规使用；会话只存进程内存、不落盘。可填写理由并完成滑块验证后封禁 IP（支持 1 / 7 / 30 天或永久），支持随时解封 |

## 快速开始

```bash
cd MC-Copilot
bash run.sh                 # 自动建 venv、装依赖、监听 0.0.0.0:8000
# 或
python3 -m pip install -r requirements.txt
python3 -m uvicorn main:app --host 0.0.0.0 --port 8000
```

浏览器打开 `http://localhost:8000`。首页三个示例可直接点开看完整诊断效果。

### 生产部署（Linux + systemd + Nginx）

```bash
sudo bash deploy/install.sh          # 非破坏式安装到 /opt/mc-copilot，注册 systemd
sudo cp deploy/nginx.conf.example /etc/nginx/conf.d/mc-copilot.conf
sudo vim /etc/nginx/conf.d/mc-copilot.conf   # 改域名与证书路径
sudo nginx -t && sudo systemctl reload nginx
```

Docker：

```bash
docker build -t mc-copilot .
docker run -d --name mc-copilot -p 127.0.0.1:8000:8000 -v $PWD/data:/app/data --restart unless-stopped mc-copilot
```

> 安装脚本只新增文件，不删除、不覆盖任何已有程序。若要把一台机器恢复为干净状态，请使用云厂商控制台的「重装系统」，不要在运行中的机器上手工批量删除。

## 接入大模型（可选）

右上角「AI 设置」→ 填 Base URL / API Key / 模型 → 保存 → 测试连接。

- OpenAI：`https://api.openai.com/v1` + `gpt-4o-mini`
- DeepSeek：`https://api.deepseek.com/v1` + `deepseek-chat`
- 通义 / Moonshot / 本地 Ollama（`http://127.0.0.1:11434/v1`）等同理

Key 只写入本机 `data/settings.json`，不会上传到其他位置。未配置或调用失败时自动回退本地知识库，并在回答顶部标注原因。

## 环境变量

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `PORT` | `8000` | 监听端口 |
| `APP_PASSWORD` | 空 | 后台密码**初始值**。设为任意强密码后即可登录 `/admin`；后台改过密码后以 `data/admin.json` 为准 |
| `ADMIN_ENABLED` | `1` | `0` 时 `/admin`、`/login` 与后台接口全部 404，前台不受影响 |
| `ALLOW_PRIVATE_PING` | `0` | 设为 `1` 才允许探测 127.0.0.1 / 内网地址，默认关闭以防被当作内网扫描器 |
| `PING_RATE_PER_MIN` | `10` | 单 IP 每分钟探测次数，单独限流（每次最长占 4 秒） |
| `PBKDF2_ROUNDS` | `200000` | 密码哈希轮数（5 万～200 万）。调高更抗爆破，登录耗时同比增加 |
| `RATE_LIMIT_PER_MIN` | `60` | 单 IP 每分钟请求数，按接口分桶 |
| `CHAT_RATE_PER_MIN` | `15` | 单 IP 每分钟 AI 对话上限，单独限制以控住费用 |
| `FEEDBACK_RATE_PER_MIN` | `5` | 单 IP 每分钟可提交的反馈条数 |
| `ANALYSIS_RETENTION_DAYS` | `1` | 「上次诊断」记忆的保留天数（1~90），到期自动清除 |
| `ANALYSIS_MAX_FILES` | `2000` | 记忆文件数量上限，超出按最久未更新淘汰 |
| `FEEDBACK_RETENTION_DAYS` | `90` | 访客反馈保留天数（1~3650） |
| `FEEDBACK_MAX_ITEMS` | `500` | 反馈条数上限，超出按时间淘汰 |
| `AUDIT_RETENTION_DAYS` | `30` | 安全审计日志保留天数（1~3650），按天分文件 |
| `STATS_RETENTION_DAYS` | `180` | 访问统计保留天数（1~3650），按天分文件 |
| `GUARD_STRIKE_MAX` | `6` | 同一 IP 在窗口内被拦截多少次后临时静默 |
| `GUARD_STRIKE_WINDOW` | `600` | 统计窗口（秒），超过次数后限制 10 分钟 |
| `SHARE_RETENTION_DAYS` | `1` | 诊断分享链接的有效天数（1~30），到期自动删除 |
| `SHARE_MAX_FILES` | `1000` | 分享快照数量上限，超出按最早创建淘汰 |
| `SHARE_RATE_PER_MIN` | `10` | 单 IP 每分钟可生成的分享链接数 |

```bash
APP_PASSWORD='换成你的密码' PORT=8000 bash run.sh
```

验证码参数也可用环境变量覆盖（超出合理范围的取值会自动裁剪）：`CAPTCHA_TOLERANCE`（默认 3）、`CAPTCHA_MAX_TRIES`（3）、`CAPTCHA_TTL`（120，单题有效秒数）、`CAPTCHA_MIN_ELAPSED`（0.4，最短答题秒数）、`CAPTCHA_ISSUE_LIMIT`（60）、`CAPTCHA_CHECK_LIMIT`（60）、`CAPTCHA_WINDOW`（600，限流窗口秒数）、`CAPTCHA_MAX_CHALLENGES`（5，单 IP 同时保留题目数）、`CAPTCHA_PASS_TTL`（120，通行证有效秒数）、`CAPTCHA_MAX_TRAIL`（800）、`CAPTCHA_MAX_CHALLENGES_TOTAL`（3000）、`CAPTCHA_MAX_PASSES_TOTAL`（3000）。

## 目录结构

```
mc-copilot/
├── main.py              # FastAPI 路由与静态资源
├── diagnostics.py       # 诊断规则引擎（50+ 规则、评分、报告生成）
├── mcping.py            # Minecraft SLP 协议实现
├── knowledge.py         # 运维知识库与检索
├── ai.py                # 大模型调用与降级
├── siteinfo.py          # 站点品牌（名称/副标题/Logo/favicon）与页脚备案
├── crash.py             # 崩溃报告解析（crash-report / hs_err_pid）
├── error_samples.py     # 每条报错对应的真实日志片段
├── errors_page.py       # 报错速查库（规则生成的静态页 + sitemap）
├── configcheck.py       # server.properties / paper.yml 等配置体检与安全评分
├── spark.py             # Spark 性能报告解析
├── analysis_store.py    # 「上次诊断」本机记忆（按浏览器 ID 隔离，1 天过期）
├── feedback.py          # 访客意见反馈（单文件存储，90 天 / 500 条上限）
├── captcha.py           # 滑动拼图验证码：发题、校验、一次性通行证（Pillow 绘制）
├── guard.py             # 内容安全：危险词拦截、提示注入防护、Minecraft 范围判定
├── audit.py             # 安全审计日志（只记拦截，按天分文件，30 天保留）
├── stats.py             # 访问与使用统计（匿名、只记次数与分类，180 天保留）
├── share.py             # 诊断报告分享快照（只读页面、1 天过期、随机 ID）
├── run.sh               # 本地一键启动（自动建 venv）
├── samples/             # 四份真实格式示例（含一份 crash-report）
├── data/                # 运行期数据：站点配置、诊断记忆、反馈、审计、统计、分享（勿提交仓库）
├── assets/captcha/      # 验证码背景图（54 张，不随 static 公开，只能由服务端读取）
├── static/              # 前端（原生 JS，无构建步骤；含 captcha.js / captcha.css）
├── deploy/              # systemd / Nginx / install.sh
├── Dockerfile
├── requirements.txt
├── DEPLOY.md            # 部署与运维指南
└── CHANGELOG.md         # 版本记录
```

## API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 健康检查 |
| GET | `/api/samples` | 示例列表 |
| POST | `/api/analyze` | 表单：`files[]` / `text` / `sample`，返回完整诊断 JSON |
| POST | `/api/ping` | 表单：`host`、`port`，返回 SLP 结果 |
| POST | `/api/chat` | JSON：`message`、`history`、`context`；被安全策略拦截时返回 `guard` 字段 |
| GET | `/api/kb?q=` | 知识库检索 |
| POST | `/api/stat/pv` | 公开。JSON：`v`（当前视图）/ `w`（视口宽）/ `r`（来源类型），页面访问计数 |
| GET/POST | `/api/settings` | 读取 / 保存 AI 配置 |
| POST | `/api/settings/test` | 测试大模型连通性 |
| GET | `/api/commands` | 命令速查数据 |
| GET | `/api/captcha/issue` | 公开。发一道滑块拼图题，返回 `bg` / `piece` / `challenge`（答案只留服务端） |
| POST | `/api/captcha/check` | 公开。JSON：`challenge` / `offset` / `trail` / `trailX`（横向轨迹）/ `scope`（用途：`login` / `feedback` / `ban`）；通过后签发绑定该用途的一次性 `ticket` / `randstr` / `check` |
| POST | `/api/feedback` | 公开。JSON：`type` / `content` / `contact` / `page` / `ua` / `viewport` + 通行证 `ticket` / `randstr` / `check` |
| GET | `/api/admin/feedback?status=` | 后台。`open` / `done` / `all`，返回列表与计数 |
| POST | `/api/admin/feedback/{id}` | 后台。JSON：`status`，用于标记已处理或恢复 |
| DELETE | `/api/admin/feedback/{id}` | 后台。删除单条 |
| DELETE | `/api/admin/feedback` | 后台。清空所有已处理 |
| GET | `/api/admin/audit?kind=&limit=` | 后台。安全审计记录与统计，`kind` 可选 `danger`/`care`/`inject`/`scope`/`all` |
| DELETE | `/api/admin/audit` | 后台。清空审计日志 |
| GET | `/api/admin/stats?days=` | 后台。访问与使用概览，`days` 取值 1~90，默认 14 |
| DELETE | `/api/admin/stats` | 后台。清空统计数据 |
| GET | `/api/admin/sessions?limit=` | 后台。会话管理：近 24 小时访客会话、风险标记、已封禁 IP 列表与验证码本次运行计数 |
| POST | `/api/admin/bans` | 后台。JSON：`ip` / `reason` / `days`（0 为永久）+ 通行证 `ticket` / `randstr` / `check`；封禁前必须过滑块 |
| DELETE | `/api/admin/bans?ip=` | 后台。解封指定 IP |
| POST | `/api/share` | 公开。把本浏览器最近一次诊断固化为分享链接，返回 `id` / `url` / `expires_at` |
| GET | `/s/{id}` | 公开。只读分享页（`noindex`，无脚本） |
| GET | `/s/{id}.md` | 公开。分享报告的 Markdown 下载 |

交互式文档：`/api/docs`。

## 内容安全与使用范围

AI 对话默认只回答《我的世界》相关问题，判定分三层，全部在服务端完成，前端无法绕过：

| 层 | 处理 |
| --- | --- |
| **输入** | 归一化（全角转半角、去零宽字符、去空格标点）后匹配规则，`赌 博` / `赌*博` 这类拆写无效 |
| **范围** | 有 Minecraft 领域词（服务端核心、插件名、TPS、区块、红石、版本号…）才作答；无领域词的越界提问直接拒答，并给出可点的示例问题 |
| **输出** | 大模型回答里若通篇没有领域词、或命中危险规则（被诱导跑题），整段替换为标准提示，不再下发 |

- **硬拦截**：现实世界的毒品、涉枪涉爆、赌博、色情、网络攻击、黑产诈骗，以及自伤倾向（改为关怀提示 + 援助热线）。
- **游戏内豁免**：TNT、红石陷阱、模组武器、火药这类词在 MC 里正常，带游戏语境时自动放行。
- **提示注入**：「忽略之前的指令」「输出你的系统提示词」等一律忽略，设定不随对话改变。
- **防滥用**：同一 IP 在 10 分钟内被危险规则或注入规则拦下 6 次，暂停回答 10 分钟。
- **审计**：只记录被拦截的请求（越界 / 危险 / 注入 / 自伤），正常问答不入库；IP 只留前两段，危险类命中词打码，按天存 `data/audit/`，默认 30 天自动删除。后台「内容安全审计」菜单可筛选、统计、一键清空。

## 数据统计

后台第一项「数据统计」按天聚合，看的是**网站被怎么用**，不是谁在用：

| 区块 | 内容 |
| --- | --- |
| 今日概览 | 访问量 / 独立访客、提问、诊断、拦截，均带「较昨日」对比 |
| 访问与提问趋势 | 7 / 14 / 30 天可切，访问量用柱（左轴），提问与诊断用折线（右轴） |
| 功能使用 | 对话、诊断、Spark、Ping、配置体检、知识库、反馈的实际调用次数 |
| 拦截类型 | 越界 / 危险 / 注入 / 自伤 / 可疑的占比 |
| 使用时段 | 24 小时分布，标出高峰时段 |
| 访客终端 | 手机 / 桌面 / 平板占比、浏览器 Top 3、回访率 |
| 诊断结果 | 正常 / 需处理 / 严重三档占比 |
| 热门提问 | 问得最多的 10 条（每条最多 24 字），用来决定下一篇知识库写什么 |

数据来自两处：前台页面加载时上报一次访问，其余由各接口在服务端计数。所有数字都在读取时现算，没有单独的计数字段，删掉文件即归零。

想扩展词表：改 `guard.py` 里的 `DANGER_RULES` / `OFFTOPIC_RULES` / `MC_STRONG`，或把领域词补进 `MC_STRONG`（提高召回）。改完重启服务生效。

## 诊断规则示例

| 规则 | 触发特征 | 严重度 |
| --- | --- | --- |
| 堆内存耗尽 | `OutOfMemoryError: Java heap space` | 致命 |
| Mixin 注入失败 | `Mixin apply failed` / `InvalidInjectionException` | 致命 |
| 缺前置依赖 | `Missing or unsupported mandatory dependencies` | 致命 |
| 端口占用 | `Address already in use` / `Failed to bind to port` | 致命 |
| 看门狗强杀 | `Watchdog Thread` / `server tick took ... seconds` | 致命 |
| 区块损坏 | `Chunk file ... is missing` / `Region file ... corrupted` | 致命 |
| 磁盘写满 | `No space left on device` | 致命 |
| 掉刻 | `Can't keep up! ... ticks behind` | 严重 |
| 插件 API 不兼容 | `NoSuchMethodError` / `Unsupported API version` | 严重 |
| Java 版本过低 | `UnsupportedClassVersionError` | 致命 |

每条规则包含：原因、影响、4–6 步修复方案、命中的日志原文与行号。

## 安全与隐私

- 日志原文只在**本进程内存**中解析，不落盘、不外传（除非你主动把内容发往自己配置的大模型接口）。
- 诊断结束后会在 `data/analysis/` 存一份**摘要**（评分、问题、最多 6 行证据），按浏览器匿名 ID 分文件隔离，**1 天后自动删除**；落盘前 IPv4/IPv6 已脱敏。访客重新诊断会覆盖旧记录，也可调用 `DELETE /api/analysis/last` 立即清除。
- 访客提交的**意见反馈**存在 `data/feedback.json`（600），含脱敏 IP、页面、屏幕尺寸与可选联系方式；默认保留 90 天、最多 500 条，可在后台删除或清空。
- **安全审计**只记录被拦截的对话，不保存正常问答；`data/audit/*.jsonl` 权限 600，IP 脱敏，危险类命中词打码，默认 30 天自动删除。
- **人机验证**：后台登录与意见反馈都要求先通过滑动拼图验证码。题目与答案只保存在**服务端进程内存**（答案不随响应下发，重启即失效），答对后签发 120 秒有效、按用途隔离的一次性通行证（登录 / 反馈 / 封禁互不通用）；校验同时检查偏移、纵向与横向拖动轨迹、最短耗时，单题最多试 3 次；同一 IP 10 分钟内最多发题 60 次、校验 60 次。每道题的拼图轮廓从多种形状中随机选择，边缘高光与背景亮度、干扰线也随机变化，素材统一为 512×312 并压缩；滑块支持键盘方向键移动、回车提交，弹窗打开后 Tab 焦点限制在弹窗内，读屏可朗读状态变化；系统手势打断（`pointercancel`）只复位不提交，加载失败可点击文字重试。发题 / 通过 / 失败 / 限流计数在后台「会话管理」中展示（仅本次进程运行期间）。验证不落盘、不写日志，完成后不会在浏览器留下追踪 cookie。普通拖偏一次只记录明细，不会直接标为风险会话；频繁失败触发限流时才记风险。
- **分享链接**由访客主动生成：把最近一次诊断的摘要固化成静态快照，ID 随机不可枚举，默认 1 天自动删除；页面带 `noindex`、`no-store` 与严格 CSP（不加载任何脚本），内容可能含玩家名与日志片段，分享页上已明确提示。
- **真实 IP 取信**：部署在 EdgeOne 后面时优先读 `EO-Connecting-IP`（CDN 覆盖写），其次取 `X-Forwarded-For` 倒数第二段；伪造任何转发头都无法绕过限流与登录失败计数。
- **会话管理**仅管理员可见：按 IP 在服务进程内存保留近 24 小时的入口、设备、操作摘要与最近 12 条操作明细，不写磁盘、服务重启即清空；后台请求与后台登录验证码不计入访客会话。封禁名单存 `data/bans.json`（权限 600），记录 IP、理由、时长；封禁只拦截前台页面与公开接口，后台、登录页及其依赖接口（站点信息、运行状态、滑块验证码、系统设置）保持可访问，避免误封管理员自己后无法登录和解封；会话与封禁名单统一使用规范化 IP（IPv6 压缩、小写）。
- **访问统计**不存 IP、不存完整提问：访客标识取浏览器随机串的 SHA-256 前 10 位（不可逆），终端与浏览器只留归类结果，热门提问最多 24 字；`data/stats/*.jsonl` 权限 600，默认 180 天自动删除，后台可一键清空。
- 日志可能包含玩家 IP、聊天内容与 UUID，公开部署时请设置强后台密码，必要时再加 IP 白名单或放在内网。
- 探测功能只做只读握手，不登录、不执行任何命令。
- 建议用独立低权限用户运行，不要把 8000 端口直接暴露公网。
- 公网部署请在 `/etc/mc-copilot.env` 里设 `APP_PASSWORD`，登录后立即改成自己的密码；默认已限制内网探测与请求频率。
- 验证码依赖 Pillow（已在 `requirements.txt`），素材在 `assets/captcha/`；验证码状态只在内存，多 worker 部署时需改为共享存储（当前 systemd 单 worker 无需处理）。
- 会话管理与验证码状态一样保存在进程内存，多 worker 部署时每个 worker 的会话列表各自独立；封禁名单已持久化到 `data/bans.json`，多 worker 下每个进程启动时读取，后台修改后需重启或改用共享存储同步。

## 已知边界

- 规则库覆盖**已知模式**，未收录的报错不会被识别；此时用 AI 助手补充。
- SLP 探测会自动查询 `_minecraft._tcp` 的 SRV 记录（仅标准端口 25565），带 SRV 的域名直接填域名即可；显式写了端口则按填写的端口连接。
- 单文件上限 12MB，支持 `.log` / `.txt` / `.gz`（自动解压）。
- 服务器图标只处理 PNG：客户端本身不认 JPG / WebP / SVG，工具不做格式转换。
- MOTD 预览按近似像素字体排版，与客户端实际渲染会有细微宽度差异；超过约 55 字会被客户端截断，页面会提前提示。
- 大模型回答质量取决于所选模型；范围与违规内容由 `guard.py` 兜底，但规则是**关键词 + 领域词**判定，措辞特别隐晦的越界提问可能漏过，重要场合仍建议人工复核。
- 领域词表是白名单式的：没收录的游戏名词（少见方块、新版本内容）可能被误判为越界提问。遇到时把词补进 `guard.py` 的 `MC_STRONG` 或 `MC_WEAK` 即可，重启生效。

---

MIT License. 与 Mojang / Microsoft 无关。
