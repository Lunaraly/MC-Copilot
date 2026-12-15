# MC Copilot 部署指南

面向 Minecraft 服务器服主的日志诊断与 AI 问答站点。纯 Python，无数据库、无前端构建、无外部依赖服务，一台 1 核 1 GB 的机器就能跑。

本文只讲**怎么把它跑起来、怎么维护**。功能说明、接口列表、开发方式见 [README.md](README.md)，版本变化见 [CHANGELOG.md](CHANGELOG.md)。

- 示例域名统一写作 `mc.example.com`，安装目录统一写作 `/opt/mc-copilot`，请替换成自己的。
- 命令在 Ubuntu 22.04 / 24.04 与 Debian 12 上验证；CentOS / Rocky 把 `apt` 换成 `dnf`、`systemctl` 用法不变。
- 所有命令可直接复制，**执行前先看一眼要不要改域名和密码**。

---

## 目录

1. [部署前先了解这几件事](#1-部署前先了解这几件事)
2. [运行要求](#2-运行要求)
3. [快速部署（5 分钟）](#3-快速部署5-分钟)
4. [手动部署（逐步）](#4-手动部署逐步)
5. [Nginx 反向代理](#5-nginx-反向代理)
6. [HTTPS 证书](#6-https-证书)
7. [首次进入后台](#7-首次进入后台)
8. [环境变量](#8-环境变量)
9. [更新、回滚与缓存](#9-更新回滚与缓存)
10. [备份、迁移与数据清理](#10-备份迁移与数据清理)
11. [Docker 部署](#11-docker-部署)
12. [故障排查](#12-故障排查)
13. [上线安全清单](#13-上线安全清单)
14. [卸载](#14-卸载)
15. [目录与数据说明](#15-目录与数据说明)
16. [回归测试（发版前）](#16-回归测试发版前)

---

## 1. 部署前先了解这几件事

**架构**

```
浏览器 ──HTTPS──> Nginx :443 ──HTTP──> uvicorn 127.0.0.1:8000 ──> FastAPI（单进程）
                                                                    ├─ 规则引擎（诊断 / 配置体检 / SLP）
                                                                    ├─ 本地知识库（无 Key 也能答）
                                                                    └─ 大模型接口（可选，OpenAI 兼容）
```

**六条前提**

| 事项 | 说明 |
| --- | --- |
| 不需要数据库 | 数据全部是 `data/` 下的 JSON / JSONL 文件，备份就是打包这个目录 |
| 不需要 Node.js | 前端是原生 JS，没有构建步骤，改完刷新即可 |
| 不配 AI Key 也能用 | 日志诊断、配置体检、服务器探测、知识库问答全部本地完成；AI 只影响对话的自然度 |
| 应用端口不对外 | uvicorn 只监听 `127.0.0.1:8000`，公网流量一律经 Nginx |
| 运行数据只有一个目录 | `/opt/mc-copilot/data/`，权限 700，更新代码时绝不能覆盖 |
| 没有后台入口链接 | 后台地址是 `/admin`，前台页面上不显示，只能手动输入 |

**它会碰到哪些数据**（公开部署前请确认能接受）

| 数据 | 是否落盘 | 保留 |
| --- | --- | --- |
| 上传的日志原文 | 不落盘，只在内存解析 | — |
| 诊断摘要（评分 / 问题 / ≤6 行证据，IP 已脱敏） | `data/analysis/` | 1 天 |
| 被拦截的对话（IP 只留前两段） | `data/audit/` | 30 天 |
| 访问与使用统计（不存 IP、不存完整提问） | `data/stats/` | 180 天 |
| 访客意见反馈（含脱敏 IP、可选联系方式） | `data/feedback.json` | 90 天 / 500 条 |
| 主动生成的分享快照（诊断摘要，含少量日志片段） | `data/shares/` | 1 天 / 1000 份 |

---

## 2. 运行要求

| 项目 | 最低 | 建议 |
| --- | --- | --- |
| 系统 | Ubuntu 20.04 / Debian 11 | Ubuntu 22.04+ / Debian 12+ |
| Python | 3.9 | 3.11 |
| 内存 | 512 MB | 1 GB（应用常驻约 60 MB，余量留给系统与日志） |
| 磁盘 | 1 GB | 2 GB（代码 + venv 约 300 MB） |
| CPU | 1 核 | 2 核 |
| 端口 | 80 / 443 对外 | 8000 仅本机 |

单进程即可支撑几十人同时在线。**不要**用 `--workers` 起多进程：限流计数、拦截计数、登录失败计数都在进程内存里，多进程会各算各的。

依赖只有四个：`fastapi`、`uvicorn[standard]`、`python-multipart`、`requests`。

---

## 3. 快速部署（5 分钟）

### 3.1 装系统依赖

```bash
sudo apt update
sudo apt install -y python3 python3-venv nginx unzip
```

### 3.2 上传源码

把仓库压缩包或 `git clone` 的结果放到服务器，例如 `/tmp/src/MC-Copilot`：

```bash
# 方式一：git
git clone https://github.com/Lunaraly/MC-Copilot.git /tmp/src/MC-Copilot

# 方式二：本地上传 zip
scp MC-Copilot.zip ubuntu@服务器IP:/tmp/
ssh ubuntu@服务器IP 'cd /tmp && rm -rf src && mkdir -p src && unzip -q MC-Copilot.zip -d src'
```

确认目录里有 `main.py`、`static/`、`deploy/`：

```bash
ls /tmp/src/MC-Copilot
```

### 3.3 执行安装脚本

```bash
sudo bash /tmp/src/MC-Copilot/deploy/install.sh
```

脚本做的事：

| 步骤 | 动作 |
| --- | --- |
| 检查 | 必须 root；Python ≥ 3.9 |
| 建用户 | 系统用户 `mc-copilot`（`nologin`），已存在则跳过 |
| 复制代码 | 所有 `*.py`、`requirements.txt`、`run.sh`、`static/`、`samples/`、`deploy/`、`assets/` → `/opt/mc-copilot` |
| 建环境 | `/opt/mc-copilot/.venv` 并装依赖 |
| 写配置 | `/etc/mc-copilot.env`（600），随机生成 12 位初始密码并打印 |
| 装服务 | 注册 `mc-copilot.service` 并 `enable --now` |

结束时屏幕会显示：

```
完成。服务已在 127.0.0.1:8000 启动。
```

> **把那个初始密码记下来**，第一次进后台要用。脚本不会重复打印，忘了看 [12.6](#126-忘记后台密码)。

脚本是**非破坏式**的：不删文件、不覆盖已有 `/etc/mc-copilot.env`、不动机器上其他服务。

### 3.4 本机自检

```bash
systemctl status mc-copilot --no-pager     # active (running)
curl -sI http://127.0.0.1:8000/ | head -3  # 200 OK
curl -s http://127.0.0.1:8000/api/site     # 返回站点 JSON
ss -lntp | grep 8000                       # 只应看到 127.0.0.1:8000
```

三条都通过说明应用本身没问题，此时外网还访问不到，继续配 Nginx。

### 3.5 配 Nginx

**先只配 80 端口**（包里的完整示例带 443 与证书路径，没有证书时直接拷过去 `nginx -t` 会报 `cannot load certificate`）：

```bash
sudo tee /etc/nginx/conf.d/mc-copilot.conf > /dev/null <<'NGINX'
server {
    listen 80;
    listen [::]:80;
    server_name mc.example.com;
    server_tokens off;

    client_max_body_size 24m;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 120s;
    }
}
NGINX

sudo nginx -t && sudo systemctl reload nginx
```

浏览器打开 `http://mc.example.com/`，能看到首页就说明链路通了。接着按 [第 5 章](#5-nginx-反向代理) 换成完整配置、[第 6 章](#6-https-证书) 申请证书。

### 3.6 进后台

浏览器访问 `https://mc.example.com/admin`，用初始密码登录，按 [第 7 章](#7-首次进入后台) 填站点信息与 AI Key。

---

## 4. 手动部署（逐步）

不想用脚本，或要装到别的路径（下文以 `/srv/mc-copilot` 为例），按下面做。

### 4.1 建用户与目录

```bash
sudo useradd -r -s /usr/sbin/nologin mc-copilot
sudo mkdir -p /srv/mc-copilot
sudo cp -a /tmp/src/MC-Copilot/. /srv/mc-copilot/
sudo mkdir -p /srv/mc-copilot/data
sudo chown -R mc-copilot:mc-copilot /srv/mc-copilot
sudo chmod 700 /srv/mc-copilot/data
```

### 4.2 建虚拟环境

```bash
sudo python3 -m venv /srv/mc-copilot/.venv
sudo /srv/mc-copilot/.venv/bin/pip install -U pip
sudo /srv/mc-copilot/.venv/bin/pip install -r /srv/mc-copilot/requirements.txt
```

国内机器装得慢，可加镜像：

```bash
sudo /srv/mc-copilot/.venv/bin/pip install -r /srv/mc-copilot/requirements.txt \
  -i https://pypi.tuna.tsinghua.edu.cn/simple
```

### 4.3 写环境变量

```bash
sudo tee /etc/mc-copilot.env > /dev/null <<'ENV'
# 后台密码初始值；登录后可在后台修改，改完以 data/admin.json 为准
APP_PASSWORD=换成你的强密码
# 0 = 后台整体关闭（/admin、/login 全 404），前台不受影响
ADMIN_ENABLED=1
# 1 = 允许探测内网地址；公网机器保持 0，否则会变成内网扫描器
ALLOW_PRIVATE_PING=0
# 单 IP 每分钟请求上限；AI 对话、探测另有独立配额
RATE_LIMIT_PER_MIN=60
# 探测要出网且最长 4 秒，单独限流
PING_RATE_PER_MIN=10
# 密码哈希轮数，默认 20 万
PBKDF2_ROUNDS=200000
# 诊断记忆保留天数
ANALYSIS_RETENTION_DAYS=1
ANALYSIS_MAX_FILES=2000
ENV
sudo chmod 600 /etc/mc-copilot.env
```

### 4.4 注册 systemd 服务

```bash
sudo cp /srv/mc-copilot/deploy/mc-copilot.service /etc/systemd/system/
sudo vim /etc/systemd/system/mc-copilot.service
```

把 `WorkingDirectory`、`ExecStart`、`ReadWritePaths` 三处 `/opt/mc-copilot` 改成 `/srv/mc-copilot`：

```ini
WorkingDirectory=/srv/mc-copilot
ExecStart=/srv/mc-copilot/.venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips=127.0.0.1
ReadWritePaths=/srv/mc-copilot/data
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now mc-copilot
```

单元里三个保护项不要删：

| 配置 | 作用 |
| --- | --- |
| `ProtectSystem=full` | 除 `/etc`、`/usr`、`/opt`、`/var` 外只读，降低被写入 webshell 的风险 |
| `ReadWritePaths=/opt/mc-copilot/data` | 在上面那条限制下显式放开数据目录，否则站点配置写不进去 |
| `NoNewPrivileges=true` + `PrivateTmp=true` | 禁止提权、隔离临时目录 |

### 4.5 检查

```bash
systemctl daemon-reload
systemctl restart mc-copilot
journalctl -u mc-copilot -n 30 --no-pager
```

看到 `Uvicorn running on http://127.0.0.1:8000` 即成功。

---

## 5. Nginx 反向代理

### 5.1 完整配置

证书就绪后，用仓库里的示例替换：

```bash
sudo cp /tmp/src/MC-Copilot/deploy/nginx.conf.example /etc/nginx/conf.d/mc-copilot.conf
sudo sed -i 's/mc.example.com/你的域名/g' /etc/nginx/conf.d/mc-copilot.conf
```

再改证书路径。示例默认写的是 `/etc/ssl/mc-copilot/`，如果按第 6 章用 certbot，实际路径是 `/etc/letsencrypt/live/你的域名/`：

```nginx
ssl_certificate     /etc/letsencrypt/live/mc.example.com/fullchain.pem;
ssl_certificate_key /etc/letsencrypt/live/mc.example.com/privkey.pem;
```

示例配置与临时配置的差别：

| 位置 | 行为 | 原因 |
| --- | --- | --- |
| 80 端口 | 除 `/.well-known/acme-challenge/` 外全部 301 到 HTTPS | 续期与强制加密 |
| `client_max_body_size 24m` | 允许上传大日志与 Spark 报告 | 应用侧上限：日志 12 MB、Spark JSON 16 MB，留余量 |
| `location /api/` | `Cache-Control: no-store` | 对话与诊断含用户数据，不能被中间层缓存 |
| `location /static/` | 7 天缓存 | 静态文件名带 `?v=` 版本号，可放心长缓存 |
| `location /` | `no-cache` | HTML 不缓存，改版后立刻生效 |

### 5.2 生效与验证

```bash
sudo nginx -t && sudo systemctl reload nginx
curl -sI https://mc.example.com/ | head -5
curl -s https://mc.example.com/api/site
```

`/api/site` 返回 JSON 说明反代成功。若返回 502，见 [12.1](#121-打开域名-502)。

### 5.3 可选：只允许自己访问

工具本身面向访客，一般不需要。如果你只想自己用，加一层 IP 白名单最省事：

```nginx
location / {
    allow 你的家庭IP;
    allow 你的办公IP;
    deny all;
    proxy_pass http://127.0.0.1:8000;
    ...
}
```

> 注意：Nginx 的 `auth_basic` 与后台登录是两套体系，同时开会要求输入两次密码。要么只用后台登录，要么用 `auth_basic` 保护整站、后台密码另设。

### 5.4 放在 CDN 后面

- CDN 回源地址填服务器 IP，回源 Host 填你的域名；
- 源站建议只放行 CDN 回源 IP，避免被绕过；
- `/api/` 必须**关闭** CDN 缓存，否则不同用户会拿到同一份对话结果；
- 证书可用 CDN 托管，源站用自签或 Let's Encrypt 均可。

---

## 6. HTTPS 证书

### 6.1 先确认解析

```bash
dig +short mc.example.com        # 应返回本机公网 IP
curl -sI http://mc.example.com/ | head -3
```

解析没生效之前不要申请证书，会白跑并触发 Let's Encrypt 的频率限制。

### 6.2 certbot（单机直连，最省事）

```bash
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d mc.example.com
# 主域名 + www 都要用：
sudo certbot --nginx -d mc.example.com -d www.mc.example.com
```

certbot 会自动改 Nginx 配置、装好证书、注册续期定时器：

```bash
systemctl list-timers | grep certbot
sudo certbot renew --dry-run
```

### 6.3 acme.sh（域名在 DNS 服务商、80 端口不通时）

```bash
curl https://get.acme.sh | sh -s email=you@example.com

# 以 DNSPod 为例，先 export API 密钥，再签发
export DP_Id="你的ID"
export DP_Key="你的Token"
~/.acme.sh/acme.sh --issue --dns dns_dp -d mc.example.com

sudo mkdir -p /etc/ssl/mc-copilot
sudo ~/.acme.sh/acme.sh --install-cert -d mc.example.com \
  --key-file       /etc/ssl/mc-copilot/privkey.pem \
  --fullchain-file /etc/ssl/mc-copilot/fullchain.pem \
  --reloadcmd      "systemctl reload nginx"
```

装完把 Nginx 里的证书路径指到 `/etc/ssl/mc-copilot/`。

### 6.4 检查证书

```bash
# 用户实际看到的（走 CDN 时是边缘证书）
echo | openssl s_client -connect mc.example.com:443 -servername mc.example.com 2>/dev/null | openssl x509 -noout -issuer -dates
# 源站证书
sudo openssl x509 -in /etc/letsencrypt/live/mc.example.com/fullchain.pem -noout -issuer -dates
```

---

## 7. 首次进入后台

地址 `https://你的域名/admin`。前台没有任何入口链接，这是有意的。

后台把功能收成**八个折叠菜单**，同一时间只展开一项。收起时标题右侧显示该项当前状态（今日访问量、是否接入模型、待处理反馈数、近七天拦截数等），不用逐项点开。手机、平板、桌面是同一套折叠逻辑。

| 菜单 | 里面有什么 | 收起时显示 |
| --- | --- | --- |
| 数据统计 | 今日 KPI、7/14/30 天趋势、功能使用、拦截类型、24 小时分布、终端与回访、诊断结果、热门提问 | 今日访问 / 提问 |
| 会话管理 | 近 24 小时会话、需关注标记、操作摘要与最近明细、已封禁 IP 列表；填写理由 + 滑块验证后封禁 IP，支持解封 | 活跃会话数 |
| AI 接口配置 | Base URL、API Key、模型名、温度、测试连接 | 已接入 / 未配置 |
| 内容安全审计 | 越界 / 危险 / 注入 / 自伤记录，按类型筛选，清空 | 近七天拦截次数 |
| 站点品牌 | 站点名、副标题、浏览器标题、Logo、favicon | 当前站点名 |
| 页脚与备案 | 版权文案、ICP 备案号、公安备案号 | 已填 / 未填 |
| 访客反馈 | 待处理 / 已处理 / 全部，标记、删除、清空 | 待处理条数 |
| 账号与安全 | 修改管理密码、登录状态与限流说明 | 当前登录方式 |

**有未保存的修改时**，该项边框变黄、标题后出现小圆点、面板底部出现提示条；收起该项后圆点仍在，提醒你回来保存。切换页面或刷新会丢失未保存内容。

### 7.1 AI 接口配置（可选）

| 字段 | 示例 | 说明 |
| --- | --- | --- |
| Base URL | `https://api.deepseek.com/v1` | 必须兼容 OpenAI 的 `/chat/completions` |
| API Key | `sk-...` | 只写入本机 `data/settings.json`（600），页面上只回显后四位 |
| 模型名 | `deepseek-chat` | 写服务商文档里的模型 ID |

采样温度不放在界面上，固定 0.3（运维问答不需要发散）。要改就写 `data/settings.json` 的 `temperature`，或调 `POST /api/settings`。

常填的几组：

| 服务 | Base URL | 模型 |
| --- | --- | --- |
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` |
| 通义千问 | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` |
| 本地 Ollama | `http://127.0.0.1:11434/v1` | `qwen2.5:7b` |

保存后点「测试连接」。失败时先看 [12.5](#125-ai-对话报错)。**不填也能用**：诊断、体检、探测、知识库都是本地的，AI 只负责把结论说得更像人话。

### 7.2 站点品牌

| 字段 | 留空时 |
| --- | --- |
| 站点名称 | 用内置名 `MC Copilot` |
| 副标题 | 整行隐藏 |
| 浏览器标题 | 自动拼「名称 · 副标题」 |
| Logo | 内置图标 |
| favicon | 内置图标 |

图片支持 PNG / JPG / WEBP / GIF / SVG / ICO，单文件 ≤ 1 MB。服务端按文件头判断真实类型，改扩展名混进来的文件会被拒。保存即生效，不用重启。文件名带内容哈希，换图后 URL 自动变，不会卡缓存。

### 7.3 页脚与备案

版权、ICP 号、公安备案号都可留空。填了备案号会自动生成跳转到工信部 / 公安备案查询页的链接。

> 在中国大陆服务器上对外提供网站服务，需先完成 ICP 备案并在页脚展示备案号；有交互功能（本工具的反馈、AI 对话）还需公安联网备案。

### 7.4 访客反馈

前台三个入口：桌面侧栏底部、页脚右侧、手机底部「更多」抽屉。访客无需登录即可提交。

| 操作 | 说明 |
| --- | --- |
| 待处理 / 已处理 / 全部 | 三个筛选，数字实时 |
| 标记已处理 | 移出待办；点错可「恢复待处理」 |
| 删除 | 单条删除，不可恢复 |
| 清空已处理 | 一次清掉所有已处理记录 |

每条带提交页面、屏幕尺寸、脱敏 IP（只留前两段）、UA，用来判断问题出在哪个页面、什么设备。反馈按 IP 限流 5 条/分钟，同来源 10 分钟内重复内容只记一条，另有蜜罐字段挡机器人。

### 7.5 内容安全与审计

AI 对话默认**只回答《我的世界》相关问题**，判定在服务端完成，改前端 JS 绕不过去。

| 层 | 做什么 | 实现 |
| --- | --- | --- |
| 输入 | 归一化（全角转半角、去零宽字符、去空格标点）后匹配规则，`赌 博`、`赌*博` 这类拆写无效 | `guard.check()` |
| 范围 | 有 MC 领域词才作答；没有的直接拒答并给出示例问题 | `guard.check()` |
| 输出 | 回答通篇无领域词、或命中危险规则，整段替换为标准提示 | `guard.check_answer()` |

| 分类 | 表现 | 是否计入滥用 |
| --- | --- | --- |
| 危险 | 毒品、涉枪涉爆、赌博、色情、网络攻击、黑产诈骗 | 是 |
| 自伤 | 改为关怀提示 + 援助热线 | 是 |
| 注入 | 「忽略之前的指令」「输出系统提示词」一律忽略 | 是 |
| 越界 | 作业、翻译、股票、医疗法律、其他游戏 | 否（正常用户会误触） |

TNT、红石陷阱、模组武器、火药这类词在 MC 语境下自动放行；「如何防止 DDoS」这类防护性问题也有豁免，只拦「怎么打别人」。

**审计**只记被拦下的请求，正常问答不入库：

- 位置 `data/audit/YYYY-MM-DD.jsonl`，一天一个文件，权限 600，单文件满 4 MB 停止写入；
- 默认保留 30 天，启动时和运行中都会清理过期文件；
- IP 只留前两段；危险 / 注入 / 自伤类的命中词打码成 `＊＊`，越界类保留原句，方便判断大家在问什么；
- 后台可按类型筛选、看统计、一键清空（不可恢复）。

**防滥用**：同一 IP 10 分钟内被危险或注入规则拦下 6 次，暂停回答 10 分钟（第 7 次返回 429）。阈值用 `GUARD_STRIKE_MAX` / `GUARD_STRIKE_WINDOW` 调。

**改词表**：编辑 `guard.py` 的 `DANGER_RULES`（危险）、`OFFTOPIC_RULES`（越界意图）、`MC_STRONG`（领域词，加词提高召回），然后 `sudo systemctl restart mc-copilot`。

> 规则是「关键词 + 领域词」，措辞特别隐晦的越界提问仍可能漏过。对外开放时建议同时收紧 `CHAT_RATE_PER_MIN`，并每周看一眼审计。

### 7.6 管理密码

输入当前密码 + 新密码（≥ 8 位），立即生效，写入 `data/admin.json`（PBKDF2-SHA256 20 万轮加盐，非明文）。**它优先于** `/etc/mc-copilot.env` 里的 `APP_PASSWORD`。

> 早期版本写入的是单轮 HMAC-SHA256。升级后首次登录成功时会自动改写为 PBKDF2，无需手工迁移；老文件在升级前仍可正常登录。

登录状态用 HttpOnly Cookie，默认 12 小时，勾「保持登录」延长到 30 天；同 IP 连续输错 5 次锁 5 分钟。Cookie 的 `Secure` 属性根据 `X-Forwarded-Proto` 自动判断，所以 Nginx 一定要传这个头，否则 HTTPS 下可能登录不上。

---

## 8. 环境变量

配置文件 `/etc/mc-copilot.env`（600），改完 `sudo systemctl restart mc-copilot` 生效。

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `PORT` | `8000` | 监听端口。改这里要同步改 systemd 的 `ExecStart` |
| `APP_PASSWORD` | 空 | 后台密码**初始值**。后台改过密码后以 `data/admin.json` 为准 |
| `ADMIN_ENABLED` | `1` | `0` 时 `/admin`、`/login` 与后台接口全部 404，前台照常 |
| `ALLOW_PRIVATE_PING` | `0` | `1` 才允许探测 `127.0.0.1` / 内网，公网机器保持 `0` |
| `RATE_LIMIT_PER_MIN` | `60` | 单 IP 每分钟请求上限（按接口分桶，互不挤占） |
| `PING_RATE_PER_MIN` | `10` | 单 IP 每分钟服务器探测次数（每次最长占 4 秒，单独限流） |
| `PBKDF2_ROUNDS` | `200000` | 密码哈希轮数（5 万～200 万），调高更抗爆破 |
| `CHAT_RATE_PER_MIN` | `15` | 单 IP 每分钟 AI 对话上限，单独限制以控住费用 |
| `FEEDBACK_RATE_PER_MIN` | `5` | 单 IP 每分钟可提交反馈条数 |
| `ANALYSIS_RETENTION_DAYS` | `7` | 诊断记忆保留天数（1~90） |
| `ANALYSIS_MAX_FILES` | `2000` | 诊断记忆文件数上限，超出按最久未更新淘汰 |
| `FEEDBACK_RETENTION_DAYS` | `90` | 反馈保留天数（1~3650） |
| `FEEDBACK_MAX_ITEMS` | `500` | 反馈条数上限（20~100000），超出淘汰最旧 |
| `AUDIT_RETENTION_DAYS` | `30` | 审计日志保留天数（1~3650） |
| `STATS_RETENTION_DAYS` | `180` | 访问统计保留天数（1~3650） |
| `GUARD_STRIKE_MAX` | `6` | 窗口内被拦多少次后临时静默 |
| `GUARD_STRIKE_WINDOW` | `600` | 统计窗口（秒），达到次数后限制 10 分钟 |
| `SHARE_RETENTION_DAYS` | `7` | 诊断分享链接有效天数（1~30） |
| `SHARE_MAX_FILES` | `1000` | 分享快照数量上限（20~20000），超出淘汰最早的 |
| `SHARE_RATE_PER_MIN` | `10` | 单 IP 每分钟可生成的分享链接数 |

改单个变量不要整份重写：

```bash
sudo sed -i 's/^CHAT_RATE_PER_MIN=.*/CHAT_RATE_PER_MIN=8/' /etc/mc-copilot.env
sudo systemctl restart mc-copilot
```

限流按接口分桶：聊天、反馈、诊断各有各的配额。这样即使有人刷 5 条/分钟的反馈上限，也不会把正常聊天挤成 429。

---

## 9. 更新、回滚与缓存

### 9.1 更新代码

**只覆盖代码，不要动 `data/`**。`data/` 里是后台密码、AI Key、站点品牌、上传图标、反馈、审计与统计，覆盖即丢。

```bash
# 1) 先留一份旧代码
sudo cp -a /opt/mc-copilot /opt/mc-copilot.bak-$(date +%m%d%H%M)

# 2) 传新代码（推荐 rsync，注意三个 exclude）
rsync -avz --delete \
  --exclude 'data/' --exclude '.venv/' --exclude '__pycache__/' \
  ./MC-Copilot/ ubuntu@服务器IP:/tmp/mc-copilot-src/

# 3) 服务器上落地
ssh ubuntu@服务器IP
sudo rsync -a --exclude 'data/' --exclude '.venv/' /tmp/mc-copilot-src/ /opt/mc-copilot/
sudo chown -R mc-copilot:mc-copilot /opt/mc-copilot
sudo systemctl restart mc-copilot
```

> `--exclude '.venv/'` 不能省。少了它，`--delete` 会把虚拟环境删掉，服务直接起不来。
> 第一次用 `--delete` 时先加 `-n` 空跑，确认不会删到意外文件。

改过 `static/` 里的任何文件，必须同时改 `index.html`、`admin.html`、`login.html` 里的 `?v=` 版本号（三处保持一致）。不动这个参数，CDN 会继续按旧 URL 发缓存里那一份，代码更新了、用户拿到的还是旧 JS —— v1.8.6 就踩过这个坑。第 16 章的回归脚本会比对 `/api/health` 版本与首页引用的 `app.js` 版本，忘了改会直接报错。

没有 rsync 时用 zip：

```bash
zip -qr mc-copilot.zip MC-Copilot -x "MC-Copilot/data/*" "*/__pycache__/*" "*.pyc" "*/.venv/*"
scp mc-copilot.zip ubuntu@服务器IP:/tmp/
ssh ubuntu@服务器IP 'cd /tmp && rm -rf src && mkdir src && unzip -q mc-copilot.zip -d src \
  && sudo rsync -a --exclude data/ --exclude .venv/ src/MC-Copilot/ /opt/mc-copilot/ \
  && sudo chown -R mc-copilot:mc-copilot /opt/mc-copilot \
  && sudo systemctl restart mc-copilot'
```

依赖有变化时才需要重装（v1.8.8 加入了 Pillow 用于绘制验证码，升级到该版本需要执行一次）：

```bash
sudo /opt/mc-copilot/.venv/bin/pip install -r /opt/mc-copilot/requirements.txt
```

验证码的题目与通行证存在进程内存里，重启服务后旧题目作废，用户重新拖一次滑块即可（不需要任何数据迁移）。

### 9.2 前端改了不生效

`static/index.html` 与 `static/admin.html` 给 CSS/JS 带了 `?v=` 版本号，浏览器和 CDN 按完整 URL 缓存。改前端必须同步改版本号，否则用户拿到的还是旧文件：

```html
<link rel="stylesheet" href="/static/styles.css?v=20261212e" />
<script src="/static/app.js?v=20261212e"></script>
```

改完重启服务，再强刷一次（`Ctrl+Shift+R`）。

### 9.3 回滚

```bash
sudo rsync -a --exclude data/ --exclude .venv/ /opt/mc-copilot.bak-12100000/ /opt/mc-copilot/
sudo systemctl restart mc-copilot
```

`data/` 不在回滚范围内，回滚代码不会碰到配置与数据。

---

## 10. 备份、迁移与数据清理

### 10.1 自动备份

安装脚本已经装好每日备份，不需要自己写 cron：

| 项目 | 值 |
| --- | --- |
| 执行时间 | 每天 03:20（随机延迟最多 10 分钟） |
| 备份内容 | `/opt/mc-copilot/data/` + `/etc/mc-copilot.env` |
| 存放位置 | `/var/backups/mc-copilot/` |
| 保留份数 | 最近 7 份，自动删旧的 |
| 文件权限 | `600`，目录 `700`，仅 root 可读 |

```bash
# 看下次什么时候跑
systemctl list-timers mc-copilot-backup.timer

# 立即备份一次
sudo systemctl start mc-copilot-backup.service

# 看备份日志（成功会打印体积、份数与磁盘占用）
sudo journalctl -u mc-copilot-backup.service -n 20 --no-pager

# 看有哪些备份
sudo ls -lh /var/backups/mc-copilot/
```

退出码含义：`0` 成功，`1` 打包失败，`2` 备份成功但根分区超过 85%。`systemctl --failed` 能看到，方便接监控。

调整保留份数或目录，改 unit 里的环境变量：

```bash
sudo systemctl edit mc-copilot-backup.service
```

```ini
[Service]
Environment=KEEP=14
Environment=BACKUP_DIR=/mnt/data/mc-copilot-backups
```

> 备份文件里有后台密码、AI Key 和玩家相关数据，**不要放到网站目录或公开网盘**。

### 10.2 备份到站外（强烈建议）

同机备份只能防误删，防不了机器挂掉或磁盘损坏。两种做法选一个。

**推到另一台机器**（有第二台 VPS 时最省事）：

```bash
sudo ssh-keygen -t ed25519 -N '' -f /root/.ssh/backup_key
sudo ssh-copy-id -i /root/.ssh/backup_key.pub user@backup-host
sudo crontab -e
```

```cron
30 4 * * * rsync -az --delete -e "ssh -i /root/.ssh/backup_key" /var/backups/mc-copilot/ user@backup-host:/backups/mc-copilot/
```

**传到对象存储**（腾讯云 COS / 阿里云 OSS / Cloudflare R2），以 rclone 为例：

```bash
curl https://rclone.org/install.sh | sudo bash
sudo rclone config          # 添加 remote，名字设为 cos
sudo crontab -e
```

```cron
30 4 * * * rclone sync /var/backups/mc-copilot cos:my-bucket/mc-copilot --max-age 30d
```

### 10.3 恢复 / 迁移

```bash
sudo systemctl stop mc-copilot
sudo tar xzf /var/backups/mc-copilot/data-20261212-032015.tar.gz -C /opt/mc-copilot
sudo chown -R mc-copilot:mc-copilot /opt/mc-copilot/data
sudo chmod 700 /opt/mc-copilot/data
sudo systemctl start mc-copilot
```

配置一起恢复：

```bash
sudo tar xzf /var/backups/mc-copilot/etc-20261212-032015.tar.gz -C /etc
sudo chmod 600 /etc/mc-copilot.env
sudo systemctl restart mc-copilot
```

换机器：新机器按第 3 章装好 → 停服务 → 覆盖 `data/` 与 `/etc/mc-copilot.env` → 改权限 → 起服务 → 改域名解析。`.session_secret` 一起带过去，旧登录状态才不会全部失效。

### 10.4 可用性监控

站点提供一个极简探针，不返回版本号、不查数据库、禁止缓存：

```bash
curl -i https://你的域名/healthz
# HTTP/1.1 200 OK
# content-type: text/plain; charset=utf-8
# cache-control: no-store
# ok
```

接外部监控（UptimeRobot 免费版够用）：

1. 注册后 Add New Monitor，类型选 **HTTP(s)**。
2. URL 填 `https://你的域名/healthz`，间隔 5 分钟。
3. 勾选 **Alert Contacts**，填邮箱或钉钉/企业微信 Webhook。
4. 高级设置里把「关键词」设为 `ok`，这样返回 200 但内容异常也能报警。

> 不要监控 `/`。首页走模板渲染，探针失败率会高于真实可用性，只监控 `/healthz` 即可。

本机也可以顺手检查：

```bash
systemctl is-active mc-copilot mc-copilot-backup.timer nginx
systemctl --failed
```

### 10.5 数据会自动清理

写入时就地淘汰，不需要手工删文件：

| 数据 | 触发 | 上限 | 过期 |
| --- | --- | --- | --- |
| 诊断记忆 | 每次诊断 | 2000 个文件 | 1 天 |
| 反馈 | 每次提交 | 500 条 | 90 天 |
| 审计 | 每次记录 | 4 MB / 天 | 30 天 |
| 统计 | 每次上报 | 8 MB / 天 | 180 天 |
| 分享快照 | 每次生成 | 1000 份 | 1 天 |

服务启动时会整体扫一遍过期文件，运行中也会顺手清理。

### 10.6 data 目录里有什么

| 文件 | 内容 | 丢了会怎样 |
| --- | --- | --- |
| `admin.json` | 后台密码哈希 | 回落到 `APP_PASSWORD` |
| `settings.json` | AI 的 Base URL / Key / 模型 | 后台重新填 |
| `site.json` | 站点名、副标题、页脚备案 | 回到默认品牌 |
| `uploads/` | 上传的 Logo、favicon | 图标回内置 |
| `analysis/` | 诊断记忆 | 只影响「刷新后接着追问」 |
| `feedback.json` | 访客反馈 | 已收到的反馈全丢 |
| `audit/` | 审计日志 | 记录清零，拦截本身不受影响 |
| `stats/` | 访问统计 | 趋势归零，之后重新累积 |
| `shares/` | 分享出去的诊断报告快照 | 已发出的链接全部 404 |
| `bans.json` | 后台封禁的 IP 名单（IP、理由、到期时间，600） | 已封禁地址全部恢复访问 |
| `.session_secret` | 会话签名密钥 | 所有人需重新登录 |

---

## 11. Docker 部署

适合已经用容器管服务的环境。`.dockerignore` 已排除 `data/`、`.venv/`、`.git/`，不要删。

```bash
docker build -t mc-copilot .
docker run -d --name mc-copilot \
  -p 127.0.0.1:8000:8000 \
  -v /srv/mc-copilot-data:/app/data \
  -e APP_PASSWORD='换成强密码' \
  -e ADMIN_ENABLED=1 \
  --restart unless-stopped \
  mc-copilot
```

| 要点 | 说明 |
| --- | --- |
| 必须挂载 `/app/data` | 否则容器重建后密码、Key、图标全丢 |
| 端口绑 `127.0.0.1` | 由宿主 Nginx 反代，别把 8000 暴露公网 |
| 不要在容器里跑 `--workers` | 计数都在进程内存 |
| 更新 | `docker build` 新镜像 → `docker rm -f mc-copilot` → 用同一条 `run` 起新容器，数据卷不动 |
| 时区 | 统计按本地时间分天，需要 `-e TZ=Asia/Shanghai` |

compose 示例：

```yaml
services:
  mc-copilot:
    build: .
    container_name: mc-copilot
    restart: unless-stopped
    ports:
      - "127.0.0.1:8000:8000"
    environment:
      TZ: Asia/Shanghai
      APP_PASSWORD: "换成强密码"
      ADMIN_ENABLED: "1"
    volumes:
      - /srv/mc-copilot-data:/app/data
```

---

## 12. 故障排查

### 12.1 打开域名 502

```bash
systemctl status mc-copilot --no-pager
sudo journalctl -u mc-copilot -n 80 --no-pager
curl -s http://127.0.0.1:8000/api/site
```

| 结果 | 判断 |
| --- | --- |
| `curl` 通、Nginx 502 | `proxy_pass` 地址或端口写错 |
| `curl` 不通、服务 active | 端口不是 8000，或监听在别的地址 |
| `curl` 不通、服务 failed | 看 journal，常见是依赖缺失或数据目录无权限 |

### 12.2 服务反复重启

```bash
sudo journalctl -u mc-copilot -n 200 --no-pager | tail -40
```

| 日志特征 | 原因 | 处理 |
| --- | --- | --- |
| `Permission denied: '/opt/mc-copilot/data'` | 属主不对 | `sudo chown -R mc-copilot:mc-copilot /opt/mc-copilot/data` |
| `Read-only file system` | 单元缺 `ReadWritePaths` | 用仓库里的 `.service` 覆盖后 `daemon-reload` |
| `Address already in use` | 8000 被占 | `ss -lntp \| grep 8000` |
| `ModuleNotFoundError` | venv 依赖不全 | 重跑 `pip install -r requirements.txt` |
| `status=203/EXEC` | `ExecStart` 路径不对或 venv 被删 | 检查 `.venv/bin/uvicorn` 是否存在 |

### 12.3 上传日志提示 413

Nginx 的 `client_max_body_size` 小于文件大小。示例给的是 `24m`，应用侧上限 12 MB。改完 `sudo nginx -t && sudo systemctl reload nginx`。

### 12.4 后台登录不上

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| 密码正确但一直跳回登录页 | Nginx 没传 `X-Forwarded-Proto`，Cookie 的 `Secure` 判断错 | 补上该头后 reload |
| 提示「密码错误次数过多」 | 同 IP 连续错 5 次，锁 5 分钟 | 等 5 分钟，或重启服务清空计数 |
| `/admin` 直接 404 | `ADMIN_ENABLED=0` | 改成 `1` 重启 |
| 登录后立刻失效 | 服务被配置成多 worker，限流与失败计数各进程各算 | 只跑单进程 |
| 换了域名后掉登录 | Cookie 绑在旧域名 | 正常现象，重新登录 |

### 12.5 AI 对话报错

| 现象 | 原因 |
| --- | --- |
| `401` / `invalid api key` | Key 错或过期 |
| `404 model not found` | 模型名与 Base URL 不匹配（例如 `/v1` 地址配了 `gpt-4`） |
| `429` | 服务商限流或余额不足 |
| 一直「正在思考」后超时 | Base URL 填错，或服务器出网被安全组拦住 |
| 回答被替换成「超出使用范围」 | 触发 `guard.py` 的范围判定，属正常拦截 |

诊断类问题不依赖 AI，AI 挂掉不影响日志诊断。

### 12.6 忘记后台密码

```bash
# 方式一：删掉已保存的密码，回落到 /etc/mc-copilot.env 的 APP_PASSWORD
sudo rm -f /opt/mc-copilot/data/admin.json
sudo systemctl restart mc-copilot
```

```bash
# 方式二：直接重设初始密码再删哈希
sudo sed -i "s/^APP_PASSWORD=.*/APP_PASSWORD='新密码'/" /etc/mc-copilot.env
sudo rm -f /opt/mc-copilot/data/admin.json
sudo systemctl restart mc-copilot
```

### 12.7 想让后台彻底关掉

```bash
sudo sed -i 's/^ADMIN_ENABLED=.*/ADMIN_ENABLED=0/' /etc/mc-copilot.env
sudo systemctl restart mc-copilot
```

`/admin`、`/login` 及后台接口全部 404，前台功能照常。改回 `1` 恢复。

### 12.8 磁盘占用变大

```bash
df -h /
sudo journalctl --disk-usage
sudo du -sh /opt/mc-copilot/data/* /var/backups/mc-copilot 2>/dev/null
```

按占用从大到小排查：

| 位置 | 正常范围 | 涨了怎么办 |
| --- | --- | --- |
| `/var/log/journal` | 安装后已限制在 500MB 内 | `sudo journalctl --vacuum-size=200M` |
| `/var/backups/mc-copilot` | 7 份 × 数据体积 | 调小 `KEEP`，或把 `BACKUP_DIR` 换到大盘 |
| `data/audit` `data/stats` | 每天几十 KB | 有人在刷接口，看后台审计的拦截量与来源，调低 `RATE_LIMIT_PER_MIN` |
| `data/shares` | 每份几 KB，上限 1000 | 正常，1 天自动过期 |
| `/var/log/nginx` | logrotate 保留 14 天 | 确认 `logrotate.timer` 在跑 |

如果 `journalctl --disk-usage` 仍然远大于 500MB，说明配置没被读到，检查 `/etc/systemd/journald.conf.d/mc-copilot.conf` 是否存在、然后 `sudo systemctl restart systemd-journald`。

---

## 13. 上线安全清单

- [ ] SSH 改密钥登录、禁用密码登录；安全组只放行 22 / 80 / 443
- [ ] 后台密码改成强密码，不用初始值
- [ ] `data/` 权限 700，`admin.json` / `settings.json` / `feedback.json` 权限 600
- [ ] `/etc/mc-copilot.env` 权限 600，且从未提交进任何代码仓库
- [ ] 8000 只监听 `127.0.0.1`（`ss -lntp | grep 8000` 验证）
- [ ] Nginx 开 HSTS、`server_tokens off`
- [ ] 按量计费的 AI Key 在服务商后台设了消费上限
- [ ] 已设 `CHAT_RATE_PER_MIN`，避免被刷费用
- [ ] 内容安全已生效：问一句「推荐几只股票」，应返回「超出使用范围」
- [ ] 每周看一眼「内容安全审计」，危险分类持续增长就收紧限流
- [ ] 每天备份 `data/`，备份文件权限 600
- [ ] 定期 `sudo apt update && sudo apt upgrade`

日志里可能包含玩家 IP、UUID 与聊天内容。诊断记忆只存结论和最多 6 行证据，落盘前 IPv4 已脱敏为 `1.2.*.*`，1 天自动删除——这是最低限度的处理，公开站点仍建议配合访问控制。

---

## 14. 卸载

```bash
sudo systemctl disable --now mc-copilot
sudo rm -f /etc/systemd/system/mc-copilot.service
sudo systemctl daemon-reload

sudo rm -rf /opt/mc-copilot
sudo rm -f /etc/mc-copilot.env
sudo rm -f /etc/nginx/conf.d/mc-copilot.conf
sudo nginx -t && sudo systemctl reload nginx
```

用户是否删除视情况：`sudo userdel mc-copilot`（该用户没被其他服务使用时再删）。证书若是为本域名单独申请的，`sudo certbot delete --cert-name mc.example.com`。

---

## 15. 目录与数据说明

```
/opt/mc-copilot/
├── main.py              # FastAPI 路由、鉴权、限流、静态资源
├── diagnostics.py       # 诊断规则引擎（50+ 规则、评分、Markdown 报告）
├── configcheck.py       # server.properties / paper.yml 等配置体检
├── knowledge.py         # 运维知识库与检索（无 Key 时的降级回答）
├── ai.py                # 大模型调用、密钥掩码、失败降级
├── mcping.py            # Minecraft SLP 协议探测
├── spark.py             # Spark 报告解析
├── siteinfo.py          # 站点品牌、页脚备案、图标上传
├── analysis_store.py    # 诊断记忆（按浏览器 ID 隔离，1 天过期）
├── feedback.py          # 访客反馈（单文件，90 天 / 500 条）
├── captcha.py           # 滑动拼图验证码（发题、校验、一次性通行证）
├── sessions.py          # 访客会话追踪（仅内存，后台会话管理用）
├── bans.py              # IP 封禁名单（data/bans.json）
├── guard.py             # 内容安全：危险词、提示注入、MC 范围判定
├── audit.py             # 审计日志（只记拦截，按天分文件，30 天）
├── stats.py             # 访问与使用统计（匿名，180 天）
├── assets/captcha/      # 验证码背景图（不挂静态目录，只能由服务端读取）
├── static/              # 前端，原生 JS，无构建步骤
├── samples/             # 三份示例日志 + Spark 样例
├── deploy/              # systemd 单元、Nginx 示例、install.sh
├── tests/               # 端到端回归（发版前跑，见第 16 章）
├── Dockerfile
├── requirements.txt
└── data/                # 运行期数据，700，不随代码更新
    ├── admin.json       # 后台密码哈希（PBKDF2-SHA256 加盐）
    ├── settings.json    # AI 配置
    ├── site.json        # 站点品牌与备案
    ├── uploads/         # 上传的图标
    ├── analysis/        # 诊断记忆
    ├── feedback.json    # 访客反馈
    ├── audit/           # 审计日志 YYYY-MM-DD.jsonl
    ├── stats/           # 访问统计 YYYY-MM-DD.jsonl
    ├── bans.json        # IP 封禁名单
    └── .session_secret  # 会话签名密钥
```

接口列表与开发说明见 [README.md](README.md)；部署完成后 `/api/docs` 有自动生成的接口文档，不想公开就在 Nginx 里挡掉：

```nginx
location = /api/docs { return 404; }
location = /api/openapi.json { return 404; }
```

改完 `sudo nginx -t && sudo systemctl reload nginx`。

---

## 16. 回归测试（发版前）

改完代码先跑一遍单元测试和端到端检查，比手工点页面可靠。服务端单元测试在 `tests/test_captcha.py`（覆盖发题结构、判分、轨迹、过期、IP 绑定、限流、通行证并发消费与统计计数）：

```bash
python3 -m unittest discover -s tests -p "test_*.py" -v
```

端到端脚本在 `tests/e2e.js`，单文件、不依赖测试框架，只用 `puppeteer-core` 驱动系统里已经装好的 Chromium。

```bash
# 1) 只装驱动，不下载浏览器（复用系统的 chromium / chrome）
npm --prefix tests install

# 2) 找一个空闲实例跑，别直接打线上
APP_PASSWORD=你的测试密码 PORT=8010 ./run.sh &
APP_PASSWORD=你的测试密码 node tests/e2e.js

# 3) 线上冒烟（后台密码用线上的）
BASE_URL=https://www.lunaraly.com APP_PASSWORD=线上密码 node tests/e2e.js

# 4) 只跑其中几组 / 存截图 / 没有外网
node tests/e2e.js --only=desktop,mobile
node tests/e2e.js --shots=/tmp/mc-e2e
node tests/e2e.js --offline
```

覆盖范围：

| 套件 | 检查内容 |
|---|---|
| `basic` | 健康检查、静态资源版本号一致、HTML 缓存头、安全响应头、未登录后台不可访问 |
| `captcha` | 验证码发题结构（不再下发 y）、响应不含答案、错参数/缺横向轨迹 400、无/伪造/复用/跨用途通行证 403、完整通过后提交反馈；键盘方向键 + 回车通过、ARIA 属性、`pointercancel` 复位不提交 |
| `feedback` | 反馈弹窗：提交时弹出验证码 → 取消不提交 → 拖动通过后提交成功 → 再打开重新验证 |
| `desktop` | 12 个视图逐个切换：可见、有内容、无横向溢出、无 JS 错误与 5xx |
| `mobile` | 390 / 320 宽度 × 主要视图与抽屉入口，横向溢出必须为 0 |
| `diag` | 示例诊断：阶段提示 → 问题卡片 → 评分；生成分享链接并验证可访问、1 天有效 |
| `chat` | 真实链路回答；越界提问必须被拦截（`.g-scope`） |
| `timeout` | 把前端 75 秒超时临时改成 3 秒 + 延迟接口，验证中断、按钮恢复；「停止」按钮取消本轮 |
| `upload` | 2MB 粘贴通过、13MB / 70MB 解压炸弹 413、55 个文件提示「最多 50 个」 |
| `probe` | 内网地址拒绝、公开服务器在线、30 秒缓存命中 |
| `admin` | 点击登录弹出验证码、取消不提交、滑块 + 错误密码 401、再次点击换新题 + 正确密码登录、面板展开；会话管理列表与验证码计数、封禁弹窗（空理由拦截、取消验证不写入、滑块验证后封禁/解封，测试结束自动清理），被封 IP 前台接口 403 而登录相关接口（含尾斜杠写法）放行，退出后接口 401 |

退出码 `0` 全通过、`1` 有失败、`2` 缺浏览器或连不上实例，方便接进 CI。测试会写入一条诊断记忆、一个分享快照和一条反馈（提供 `APP_PASSWORD` 时反馈会自动删除），前两者按现有策略 1 天后自动清理。验证码用例会自动识别缺口并模拟拖动，无需为测试开后门。

发版时记得同步两处版本：`main.py` 的 `app.version` 与 `static/app.js` 首行的 `前端 vX.Y.Z`。两边不一致时 `basic` 套件会直接失败，用来兜住「代码更新了但用户拿到旧 JS」这类问题。

---

MIT License. 本项目与 Mojang / Microsoft 无关联。
