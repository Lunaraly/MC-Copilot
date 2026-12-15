"""MC Copilot — Minecraft 服务器 AI 助手后端。"""
from __future__ import annotations

import gzip
import hashlib
import hmac
import io
import json
import ipaddress
import os
import secrets
import socket
import time
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import quote, urlsplit

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.routing import APIRoute
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile as FormUploadFile

import ai
import analysis_store
import audit
import bans
import captcha
import configcheck
import crash as crash_report
import diagnostics
import errors_page
import feedback
import guard as content_guard
import knowledge
import mcping
import sessions
import share
import siteinfo
import spark as spark_report
import stats

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
SAMPLES_DIR = os.path.join(BASE_DIR, "samples")

APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
ALLOW_PRIVATE_PING = os.environ.get("ALLOW_PRIVATE_PING", "0") == "1"
# 日志上传：原始体积与解压后体积分别设上限，防止 gzip 炸弹
MAX_UPLOAD_RAW = 12 * 1024 * 1024
MAX_UPLOAD_UNPACKED = 64 * 1024 * 1024
RATE_LIMIT_PER_MIN = int(os.environ.get("RATE_LIMIT_PER_MIN", "60"))
# 探测要出网且最长占 4 秒，单独限流，避免挤占其他接口
PING_RATE_PER_MIN = int(os.environ.get("PING_RATE_PER_MIN", "10"))

@asynccontextmanager
async def _lifespan(_app: FastAPI):
    # 启动时清一次过期的诊断记忆与审计日志，避免长期无人访问时残留旧文件
    analysis_store.cleanup(force=True)
    feedback.cleanup(force=True)
    audit.cleanup(force=True)
    stats.cleanup(force=True)
    share.cleanup(force=True)
    yield


app = FastAPI(
    title="MC Copilot",
    version="1.9.4",
    docs_url="/api/docs",
    redoc_url=None,
    lifespan=_lifespan,
)

SESSION_COOKIE = "mc_session"
_SESSION_SECRET: bytes | None = None
_LOGIN_WINDOW = 300
_LOGIN_MAX_FAILS = 5
_login_fails: dict[str, list[float]] = {}
_rate_buckets: dict[str, list[float]] = {}

ADMIN_FILE = os.path.join(BASE_DIR, "data", "admin.json")

# 后台开关：默认开启（需密码登录），但前台不留任何入口，只能手动输入地址。
# 如需彻底关闭后台对外暴露，在 /etc/mc-copilot.env 里设 ADMIN_ENABLED=0 后重启服务。
ADMIN_ENABLED = os.environ.get("ADMIN_ENABLED", "1").strip().lower() in ("1", "true", "yes", "on")

# 只有这些前缀属于后台；其余接口（诊断 / 聊天 / ping / spark / 知识库）对所有人开放
ADMIN_PREFIXES = ("/admin", "/api/admin", "/api/settings")

# 后台关闭时需要彻底隐藏的路径（含登录页与静态资源，避免残留页面可访问）
ADMIN_HIDDEN_PATHS = (
    "/admin", "/login",
    "/api/login", "/api/logout", "/api/admin", "/api/settings",
    "/static/admin",
)
CHAT_RATE_PER_MIN = int(os.environ.get("CHAT_RATE_PER_MIN", "15"))
# 反馈是人工阅读的，单独压低频率：正常用户不会一分钟发五条
FEEDBACK_RATE_PER_MIN = int(os.environ.get("FEEDBACK_RATE_PER_MIN", "5"))
# 分享会写一份快照到磁盘，单独限流；正常用户不会连点十次
SHARE_RATE_PER_MIN = int(os.environ.get("SHARE_RATE_PER_MIN", "10"))
# 反复触发危险内容 / 提示注入的 IP 会被临时静默，避免有人拿本站试越狱
GUARD_STRIKE_MAX = int(os.environ.get("GUARD_STRIKE_MAX", "6"))
GUARD_STRIKE_WINDOW = int(os.environ.get("GUARD_STRIKE_WINDOW", "600"))
_guard_strikes: dict[str, list[float]] = {}


def _session_secret() -> bytes:
    """会话签名密钥，首次启动生成并落盘，重启后仍有效。"""
    global _SESSION_SECRET
    if _SESSION_SECRET:
        return _SESSION_SECRET
    path = os.path.join(BASE_DIR, "data", ".session_secret")
    try:
        with open(path, "rb") as fh:
            data = fh.read().strip()
        if len(data) >= 32:
            _SESSION_SECRET = data
            return data
    except OSError:
        pass
    data = secrets.token_bytes(32)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)
        os.chmod(path, 0o600)
    except OSError:
        pass
    _SESSION_SECRET = data
    return data


def _session_fingerprint() -> str:
    """密码摘要的短指纹。改密码后指纹变化，之前签发的会话全部失效。"""
    cred = _admin_credentials()
    if cred:
        return str(cred.get("hash") or "")[:16]
    return hashlib.sha256(APP_PASSWORD.encode("utf-8")).hexdigest()[:16]


def _make_session(ttl: int) -> str:
    expires = str(int(time.time()) + ttl)
    payload = f"{expires}.{_session_fingerprint()}"
    sig = hmac.new(_session_secret(), payload.encode(), hashlib.sha256).hexdigest()[:40]
    return f"{expires}.{sig}"


def _valid_session(token: str) -> bool:
    if not token or "." not in token:
        return False
    payload, sig = token.rsplit(".", 1)
    try:
        if int(payload) < time.time():
            return False
    except ValueError:
        return False
    payload = f"{payload}.{_session_fingerprint()}"
    expect = hmac.new(_session_secret(), payload.encode(), hashlib.sha256).hexdigest()[:40]
    return secrets.compare_digest(sig, expect)


def _valid_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(str(value or "").split("%", 1)[0])
        return True
    except ValueError:
        return False


def _public_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(str(value or "").split("%", 1)[0])
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    return ip.is_global


def _raw_client_ip(request: Request) -> str:
    """取真实客户端 IP（未经规范化，调用方通常应使用 _client_ip）。

    链路是「EdgeOne → nginx → uvicorn」：
    - nginx 的 X-Real-IP 是 $remote_addr，即 CDN 节点 IP，不是用户
    - X-Forwarded-For 是「客户端自带 + CDN 追加 + nginx 追加」，最后一段是 CDN 节点，
      倒数第二段才是用户
    - EO-Connecting-IP 由 EdgeOne 覆盖写，客户端伪造不了，优先用它

    直接访问源站（绕过 CDN）时没有 EO 头，XFF 只有 nginx 追加的一段，取最后一段即可。
    """
    eo = (request.headers.get("eo-connecting-ip") or "").strip()
    if _public_ip(eo):
        return eo
    fwd = request.headers.get("x-forwarded-for", "")
    parts = [p.strip() for p in fwd.split(",") if _public_ip(p.strip())]
    if len(parts) >= 2:
        return parts[-2]
    if parts:
        return parts[-1]
    real = (request.headers.get("x-real-ip") or "").strip()
    if _valid_ip(real):
        return real
    return request.client.host if request.client else "unknown"


def _client_ip(request: Request) -> str:
    """真实客户端 IP 的规范化形式（IPv6 压缩、小写），与封禁名单和会话追踪保持一致。"""
    raw = _raw_client_ip(request)
    return bans.normalize(raw) or raw


PBKDF2_ALGO = "pbkdf2-sha256"
PBKDF2_ROUNDS = 200_000
try:
    PBKDF2_ROUNDS = max(50_000, min(2_000_000, int(os.environ.get("PBKDF2_ROUNDS", "200000"))))
except ValueError:
    pass


def _hash_password(password: str, salt: bytes, algo: str = PBKDF2_ALGO,
                   rounds: int = PBKDF2_ROUNDS) -> str:
    """默认 PBKDF2-SHA256 20 万轮；老记录是单轮 HMAC-SHA256，兼容读取。"""
    if algo == "hmac-sha256":
        return hmac.new(salt, password.encode("utf-8"), hashlib.sha256).hexdigest()
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds).hex()


def _admin_credentials() -> dict[str, str] | None:
    """管理员在后台改过密码后，以 data/admin.json 为准。"""
    try:
        with open(ADMIN_FILE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if data.get("hash") and data.get("salt"):
            return {
                "hash": str(data["hash"]),
                "salt": str(data["salt"]),
                # 老文件没有 algo 字段，按当年的单轮 HMAC 处理
                "algo": str(data.get("algo") or "hmac-sha256"),
                "rounds": str(data.get("rounds") or PBKDF2_ROUNDS),
            }
    except (OSError, ValueError):
        pass
    return None


def _verify_admin(password: str) -> bool:
    cred = _admin_credentials()
    if cred:
        try:
            rounds = int(cred["rounds"])
            expect = _hash_password(password, bytes.fromhex(cred["salt"]), cred["algo"], rounds)
        except (ValueError, TypeError):
            return False
        if not secrets.compare_digest(expect, cred["hash"]):
            return False
        if cred["algo"] != PBKDF2_ALGO:
            # 登录时顺手把老 hash 升级成 PBKDF2，不需要单独迁移脚本
            try:
                _set_admin_password(password)
            except OSError:
                pass
        return True
    if not APP_PASSWORD:
        return False
    return secrets.compare_digest(password.encode("utf-8"), APP_PASSWORD.encode("utf-8"))


def _set_admin_password(password: str) -> None:
    os.makedirs(os.path.dirname(ADMIN_FILE), exist_ok=True)
    salt = secrets.token_bytes(16)
    payload = {
        "salt": salt.hex(),
        "hash": _hash_password(password, salt),
        "algo": PBKDF2_ALGO,
        "rounds": PBKDF2_ROUNDS,
        "updated": int(time.time()),
    }
    tmp = ADMIN_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh)
    os.chmod(tmp, 0o600)
    os.replace(tmp, ADMIN_FILE)


def _admin_enabled() -> bool:
    """后台是否启用。总开关关闭时无论是否配了密码都视为未启用。"""
    return ADMIN_ENABLED and bool(_admin_credentials() or APP_PASSWORD)


# 这些路径不套用 IP 封禁：后台与登录必须始终可进，方便管理员解封误封地址。
# 登录页 / 后台依赖的公开接口（站点信息、状态、滑块验证码、系统设置）也要放行，
# 否则被封 IP 虽然能打开 /login 和 /admin，页面里的数据与验证码却被 403 挡掉。
_BAN_EXEMPT_EXACT = {
    "/admin", "/login", "/api/login", "/api/logout",
    "/api/site", "/api/status",
    "/api/captcha/issue", "/api/captcha/check",
    "/api/health", "/healthz", "/favicon.ico",
}


def _ban_exempt(path: str) -> bool:
    """路径是否不受 IP 封禁限制；忽略尾部斜杠差异（如 /login/ 与 /login 等价）。"""
    norm = path.rstrip("/") or "/"
    if norm in _BAN_EXEMPT_EXACT:
        return True
    if norm in ("/static", "/site-assets"):
        return True
    return norm.startswith(("/api/admin", "/api/settings", "/admin/", "/static/", "/site-assets/"))


def _banned_response(request: Request) -> Response:
    """被封禁 IP 访问公开页面或接口时的统一拒绝响应。"""
    if request.url.path.startswith("/api/"):
        return JSONResponse(
            {"detail": "当前网络地址已被限制访问"},
            status_code=403,
            headers={"Cache-Control": "no-store"},
        )
    html = (
        "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        "<meta name=\"robots\" content=\"noindex\">"
        "<title>访问受限 · MC Copilot</title>"
        "<style>body{margin:0;min-height:100vh;display:grid;place-items:center;"
        "font-family:system-ui,-apple-system,'Segoe UI',sans-serif;background:#f2f3f7;color:#1c1e26}"
        "main{max-width:420px;padding:28px;text-align:center}h1{font-size:20px;margin:0 0 10px}"
        "p{margin:0;color:#666;font-size:14px;line-height:1.7}</style></head>"
        "<body><main><h1>访问受限</h1>"
        "<p>当前网络地址已被限制访问。如认为有误，请联系站长处理。</p>"
        "</main></body></html>"
    )
    return HTMLResponse(html, status_code=403, headers={"Cache-Control": "no-store"})


def _sess_note(request: Request, detail: Any = "", flag: Any = "", risk: int = 0) -> None:
    """给当前会话事件补充明细或风险标记（没有跟踪该路径时为空操作）。"""
    sessions.annotate(getattr(request.state, "mc_sess_event", None), detail=detail, flag=flag, risk=risk)


@app.middleware("http")
async def guard(request: Request, call_next):
    """后台关闭 + 登录校验 + IP 封禁 + 限流 + 会话追踪 + 安全响应头。

    前台（诊断 / 聊天 / ping / spark / 知识库 / 命令速查）对所有人开放。
    后台默认关闭：/admin、/login、/api/settings、/api/admin 等一律 404，
    外界无法探测到后台存在。
    """
    path = request.url.path

    if not ADMIN_ENABLED and path.startswith(ADMIN_HIDDEN_PATHS):
        return JSONResponse({"detail": "Not Found"}, status_code=404)

    needs_admin = path.startswith(ADMIN_PREFIXES) and path != "/admin/login"
    if needs_admin and _admin_enabled() and not _valid_session(request.cookies.get(SESSION_COOKIE, "")):
        if request.method == "GET" and not path.startswith("/api/"):
            target = path + (("?" + request.url.query) if request.url.query else "")
            return RedirectResponse(f"/login?next={quote(target)}", status_code=303)
        return JSONResponse({"detail": "需要管理员登录"}, status_code=401)

    ip = ""
    if not _ban_exempt(path):
        ip = _client_ip(request)
        if bans.is_banned(ip):
            return _banned_response(request)

    evt = None
    track = sessions.is_tracked(request.method, path)
    # 后台登录页 / 后台里的滑块验证属于管理操作，不计入访客会话
    if track and path.startswith("/api/captcha/"):
        ref = urlsplit(request.headers.get("referer", "")).path
        if ref == "/login" or ref.startswith("/admin"):
            track = False
    if track:
        if not ip:
            ip = _client_ip(request)
        evt = sessions.begin(
            ip,
            path,
            request.headers.get("x-client-id", ""),
            request.headers.get("user-agent", ""),
        )
        request.state.mc_sess_event = evt

    if request.method == "POST" and path.startswith("/api/"):
        if not ip:
            ip = _client_ip(request)
        # 每个接口单独计数。之前共用同一个桶，聊天、诊断这些 POST 会挤占
        # 反馈的 5 次/分钟配额，反馈就容易被误伤成 429。
        if path == "/api/chat":
            limit = CHAT_RATE_PER_MIN
            bucket_key = ip + "|chat"
        elif path == "/api/feedback":
            limit = FEEDBACK_RATE_PER_MIN
            bucket_key = ip + "|feedback"
        elif path == "/api/share":
            limit = SHARE_RATE_PER_MIN
            bucket_key = ip + "|share"
        elif path == "/api/ping":
            limit = PING_RATE_PER_MIN
            bucket_key = ip + "|ping"
        else:
            limit = RATE_LIMIT_PER_MIN
            bucket_key = ip + "|api"
        now = time.time()
        bucket = _rate_buckets.setdefault(bucket_key, [])
        bucket[:] = [t for t in bucket if now - t < 60]
        if len(bucket) >= limit:
            if evt is not None:
                _sess_note(request, detail="触发接口频率限制", risk=1)
                sessions.finish(evt, 429)
            return JSONResponse({"detail": "请求过于频繁，请稍后再试"}, status_code=429)
        bucket.append(now)
        if len(_rate_buckets) > 2000:
            for key in [k for k, v in _rate_buckets.items() if not v][:500]:
                _rate_buckets.pop(key, None)

    try:
        resp = await call_next(request)
    except Exception:
        sessions.finish(evt, 500)
        raise
    sessions.finish(evt, resp.status_code)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    resp.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'",
    )
    return resp


def _blocked_ip(value: str) -> bool:
    """判断一个 IP 字面量是否属于内网 / 本机 / 保留段。"""
    try:
        ip = ipaddress.ip_address(str(value or "").split("%", 1)[0])
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)  # ::ffff:127.0.0.1
    if mapped is not None:
        ip = mapped
    return (
        ip.is_private or ip.is_loopback or ip.is_link_local
        or ip.is_reserved or ip.is_multicast or ip.is_unspecified
    )


def _is_private_host(host: str) -> bool:
    host = str(host or "").strip()
    # [::1] / [fd00::1] 这种带方括号的写法 getaddrinfo 不认，先剥掉再判断
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    if _blocked_ip(host):
        return True
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    return any(_blocked_ip(info[4][0]) for info in infos)

SAMPLES = [
    {
        "id": "paper-lag",
        "file": "paper-lag.log",
        "name": "Paper 1.20.4 · 卡顿 + 插件报错",
        "desc": "TPS 掉到 11、掉落物 8000+、Essentials 版本不兼容、区块文件缺失",
        "tag": "性能 / 插件",
    },
    {
        "id": "fabric-conflict",
        "file": "fabric-conflict.log",
        "name": "Fabric 1.19.2 · 模组冲突崩溃",
        "desc": "OptiFine 与 Sodium 冲突、缺 Flywheel 前置、Mixin 注入失败、模组重复",
        "tag": "模组 / 崩溃",
    },
    {
        "id": "oom-watchdog",
        "file": "oom-watchdog.log",
        "name": "Paper 1.16.5 · 内存耗尽 + 磁盘写满",
        "desc": "堆内存耗尽、Metaspace 溢出、看门狗强杀、磁盘无空间",
        "tag": "内存 / 系统",
    },
    {
        "id": "crash-ticking",
        "file": "crash-ticking-entity.txt",
        "name": "Fabric 1.20.4 · 实体 tick 崩溃报告",
        "desc": "crash-report 原文件：Ticking entity、可疑模组 mymod、Caused by 实体重复移除",
        "tag": "崩溃报告",
    },
]

COMMANDS: list[dict[str, Any]] = [
    {"cmd": "/spark tps", "desc": "查看 1/5/15 分钟平均 TPS 与 CPU 占用", "perm": "管理员", "cat": "性能"},
    {"cmd": "/spark profiler start --timeout 60", "desc": "采样 60 秒并生成火焰图报告链接", "perm": "管理员", "cat": "性能"},
    {"cmd": "/spark entity", "desc": "统计各维度实体类型与数量", "perm": "管理员", "cat": "性能"},
    {"cmd": "/spark heapdump", "desc": "导出堆快照用于内存泄漏分析", "perm": "管理员", "cat": "性能"},
    {"cmd": "/kill @e[type=item]", "desc": "清理全服掉落物", "perm": "OP", "cat": "性能"},
    {"cmd": "/kill @e[type=experience_orb]", "desc": "清理经验球", "perm": "OP", "cat": "性能"},
    {"cmd": "/gamerule randomTickSpeed 3", "desc": "降低随机刻（默认 3，部分整合包改高了）", "perm": "OP", "cat": "性能"},
    {"cmd": "/save-all", "desc": "立即保存所有世界", "perm": "控制台", "cat": "运维"},
    {"cmd": "/save-off / save-on", "desc": "冻结/恢复自动保存，备份前使用", "perm": "控制台", "cat": "运维"},
    {"cmd": "/stop", "desc": "安全关服（会先保存世界）", "perm": "控制台", "cat": "运维"},
    {"cmd": "/whitelist add <玩家>", "desc": "添加白名单", "perm": "OP 3", "cat": "管理"},
    {"cmd": "/whitelist reload", "desc": "重载 whitelist.json", "perm": "OP 3", "cat": "管理"},
    {"cmd": "/whitelist on|off", "desc": "开关白名单", "perm": "OP 3", "cat": "管理"},
    {"cmd": "/op <玩家>", "desc": "授予 OP（等级 4）", "perm": "OP 3", "cat": "管理"},
    {"cmd": "/deop <玩家>", "desc": "撤销 OP", "perm": "OP 3", "cat": "管理"},
    {"cmd": "/ban <玩家> [原因]", "desc": "封禁玩家", "perm": "OP 3", "cat": "管理"},
    {"cmd": "/ban-ip <IP>", "desc": "封禁 IP", "perm": "OP 3", "cat": "管理"},
    {"cmd": "/pardon <玩家>", "desc": "解封", "perm": "OP 3", "cat": "管理"},
    {"cmd": "/kick <玩家> [原因]", "desc": "踢出玩家", "perm": "OP 3", "cat": "管理"},
    {"cmd": "/list", "desc": "列出在线玩家", "perm": "所有人", "cat": "管理"},
    {"cmd": "/tps", "desc": "Paper 内置 TPS 查询", "perm": "OP", "cat": "性能"},
    {"cmd": "/mspt", "desc": "查看每 tick 耗时明细", "perm": "OP", "cat": "性能"},
    {"cmd": "/timings report", "desc": "生成 timings 报告（Paper 已弃用，建议 spark）", "perm": "OP", "cat": "性能"},
    {"cmd": "/chunky radius 2000", "desc": "设置预生成半径", "perm": "管理员", "cat": "性能"},
    {"cmd": "/chunky start", "desc": "开始预生成区块", "perm": "管理员", "cat": "性能"},
    {"cmd": "/worldborder set 4000", "desc": "设置世界边界，避免跑出预生成范围", "perm": "OP", "cat": "世界"},
    {"cmd": "/time set day", "desc": "设置时间", "perm": "OP 2", "cat": "世界"},
    {"cmd": "/weather clear", "desc": "设置天气", "perm": "OP 2", "cat": "世界"},
    {"cmd": "/difficulty hard", "desc": "设置难度", "perm": "OP 2", "cat": "世界"},
    {"cmd": "/gamemode creative <玩家>", "desc": "切换游戏模式", "perm": "OP 2", "cat": "玩家"},
    {"cmd": "/tp <玩家> <x> <y> <z>", "desc": "传送", "perm": "OP 2", "cat": "玩家"},
    {"cmd": "/give <玩家> <物品> <数量>", "desc": "给予物品", "perm": "OP 2", "cat": "玩家"},
    {"cmd": "/effect give <玩家> <效果> <秒> <等级>", "desc": "施加状态效果", "perm": "OP 2", "cat": "玩家"},
    {"cmd": "/lp editor", "desc": "LuckPerms 生成网页权限编辑器链接", "perm": "管理员", "cat": "权限"},
    {"cmd": "/lp group <组> parent add <父组>", "desc": "设置组继承", "perm": "管理员", "cat": "权限"},
    {"cmd": "/lp user <玩家> parent add <组>", "desc": "把玩家加入权限组", "perm": "管理员", "cat": "权限"},
    {"cmd": "/co i", "desc": "CoreProtect 查询方块记录（查看谁破坏了方块）", "perm": "管理员", "cat": "保护"},
    {"cmd": "/co rollback u:<玩家> t:1h", "desc": "回滚某玩家 1 小时内的改动", "perm": "管理员", "cat": "保护"},
    {"cmd": "/rg define <区域>", "desc": "WorldGuard 定义保护区域", "perm": "管理员", "cat": "保护"},
    {"cmd": "/datapack list", "desc": "列出已加载数据包", "perm": "OP 2", "cat": "世界"},
    {"cmd": "/reload", "desc": "重载数据包与部分配置（插件不建议 reload）", "perm": "OP 3", "cat": "运维"},
    {"cmd": "/plugins", "desc": "列出插件及状态", "perm": "OP", "cat": "插件"},
    {"cmd": "/version <插件>", "desc": "查看插件版本", "perm": "OP", "cat": "插件"},
]


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "mc-copilot", "version": app.version}


@app.get("/healthz")
def healthz() -> Response:
    """外部 uptime 监控专用：纯文本、不返回版本与内部信息、禁止缓存。

    和 /api/health 分开，是为了让监控平台不必解析 JSON，
    也不会因为以后给 /api/health 加字段而误判。
    """
    return Response("ok", media_type="text/plain", headers={"Cache-Control": "no-store"})


@app.get("/api/samples")
def list_samples() -> dict[str, Any]:
    return {"samples": SAMPLES}


@app.get("/api/samples/{sample_id}")
def get_sample(sample_id: str) -> dict[str, Any]:
    for s in SAMPLES:
        if s["id"] == sample_id:
            path = os.path.join(SAMPLES_DIR, s["file"])
            if not os.path.exists(path):
                raise HTTPException(404, "示例文件不存在")
            with open(path, "r", encoding="utf-8") as f:
                return {"id": s["id"], "name": s["name"], "text": f.read()}
    raise HTTPException(404, "未找到该示例")


def _gunzip_limited(raw: bytes, limit: int, name: str) -> bytes:
    """分块解压并限制总长度：gzip 能把几十 KB 解成几 GB，不能信它的头。"""
    out = bytearray()
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as gz:
            while True:
                chunk = gz.read(1024 * 1024)
                if not chunk:
                    break
                out.extend(chunk)
                if len(out) > limit:
                    raise HTTPException(
                        413,
                        f"{name} 解压后超过 {limit // (1024 * 1024)}MB，请先在本地解压并裁剪时间段",
                    )
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        raise HTTPException(400, f"{name} 不是有效的 gzip 文件")
    return bytes(out)


def _multipart_error(exc: Exception, max_files: int, too_big: str) -> HTTPException:
    """把 Starlette 的 multipart 异常翻译成能看懂的中文。

    框架对「文件太多」「体积超限」「结构损坏」抛的都是同一个 MultiPartException，
    只能按 message 区分：以前不区分，51 个文件会被说成「格式异常」。
    """
    msg = str(exc).lower()
    if "size" in msg:
        return HTTPException(413, too_big)
    if "too many files" in msg or "maximum number of files" in msg:
        return HTTPException(400, f"一次最多上传 {max_files} 个文件，请合并后再试")
    if "too many fields" in msg or "maximum number of fields" in msg:
        return HTTPException(400, "表单字段过多，请刷新页面后重试")
    return HTTPException(400, "上传内容格式异常，请刷新页面后重试")


@app.post("/api/analyze")
async def analyze_logs(
    request: Request,
    x_client_id: str | None = Header(default=None),
) -> JSONResponse:
    # 不能用 File()/Form() 声明入参：Starlette 默认限制单个 part 1MB，
    # 用户上传 2MB 的 latest.log 会被 400 挡掉，且报的是英文框架错误。
    # 这里手动解析并放开到与业务上限一致。
    try:
        form = await request.form(
            max_files=50,
            max_fields=10,
            max_part_size=MAX_UPLOAD_UNPACKED,
        )
    except Exception as exc:  # noqa: BLE001  超限时 Starlette 抛 MultiPartException
        # 体积、文件数、结构异常要分开提示，否则「文件太多」会被说成「格式错误」
        raise _multipart_error(exc, 50, "日志体积超过限制，请只上传出问题的时间段")

    # request.form() 解析出的是 Starlette 基类对象，不是 FastAPI 的子类，必须按基类判断
    files = [f for f in form.getlist("files") if isinstance(f, FormUploadFile)]
    text = form.get("text") if isinstance(form.get("text"), str) else None
    sample = form.get("sample") if isinstance(form.get("sample"), str) else None

    chunks: list[str] = []
    names: list[str] = []
    file_meta: list[dict[str, Any]] = []

    if files:
        total_raw = 0
        total_unpacked = 0
        for f in files:
            if not f.filename:
                continue
            raw = await f.read()
            total_raw += len(raw)
            if total_raw > MAX_UPLOAD_RAW:
                raise HTTPException(413, "日志总大小超过 12MB，请只上传出问题的时间段")
            if raw[:2] == b"\x1f\x8b" or f.filename.lower().endswith(".gz"):
                raw = _gunzip_limited(raw, MAX_UPLOAD_UNPACKED, f.filename)
            total_unpacked += len(raw)
            if total_unpacked > MAX_UPLOAD_UNPACKED:
                raise HTTPException(413, "日志解压后总计超过 64MB，请只上传出问题的时间段")
            content = raw.decode("utf-8", errors="replace")
            names.append(f.filename)
            chunks.append(f"===== FILE: {f.filename} =====\n{content}")
            file_meta.append({"name": f.filename, "size": len(raw), "lines": content.count("\n") + 1})

    if text and text.strip():
        if len(text.encode("utf-8", "ignore")) > MAX_UPLOAD_UNPACKED:
            raise HTTPException(413, "粘贴内容超过 64MB，请改为上传日志文件")
        names.append("pasted.log")
        chunks.append(text)
        file_meta.append({"name": "pasted.log", "size": len(text.encode()), "lines": text.count("\n") + 1})

    if sample:
        for s in SAMPLES:
            if s["id"] == sample:
                path = os.path.join(SAMPLES_DIR, s["file"])
                with open(path, "r", encoding="utf-8") as f:
                    content = f.read()
                names.append(s["file"])
                chunks.append(content)
                file_meta.append({"name": s["file"], "size": len(content), "lines": content.count("\n") + 1})

    if not chunks:
        raise HTTPException(400, "请上传日志文件、粘贴日志内容，或选择一个示例")

    combined = "\n".join(chunks)
    joined_names = ", ".join(names)
    # 崩溃报告与普通日志的排版完全不同，先判类型再选解析器；
    # 两者输出结构一致，前端、分享、导出都走同一套渲染。
    is_crash = crash_report.looks_like_crash(combined, joined_names)
    runner = crash_report.analyze if is_crash else diagnostics.analyze
    # 诊断是同步 CPU 活，放线程池跑，避免大日志把事件循环堵住、其他请求排队
    result = await run_in_threadpool(runner, combined, joined_names)
    result["files"] = file_meta
    result["remembered"] = analysis_store.save(x_client_id or "", result) if x_client_id else False
    stats.log(
        "crash" if is_crash else "diag",
        x_client_id or "",
        request.headers.get("user-agent", ""),
        {"s": result.get("level"), "n": (result.get("stats") or {}).get("errors", 0)},
    )
    return JSONResponse(result)


@app.get("/api/analysis/last")
def last_analysis(x_client_id: str | None = Header(default=None)) -> dict[str, Any]:
    """取回本浏览器上一次的诊断结果，刷新页面后仍可继续追问。"""
    data = analysis_store.load(x_client_id or "")
    days = analysis_store.MAX_AGE_DAYS
    if not data:
        return {"has": False, "retention_days": days}
    saved = float(data.get("saved_at") or 0)
    return {
        "has": True,
        "saved_at": data.get("saved_at"),
        "expires_at": saved + analysis_store.MAX_AGE if saved else None,
        "retention_days": days,
        "analysis": data.get("analysis"),
    }


@app.delete("/api/analysis/last")
def drop_last_analysis(x_client_id: str | None = Header(default=None)) -> dict[str, Any]:
    return {"ok": analysis_store.clear(x_client_id or "")}


# 分享页是服务端渲染的纯 HTML：不加载脚本、不引用外部资源，禁止被搜索引擎收录
_SHARE_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; img-src data:; script-src 'self'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "X-Robots-Tag": "noindex, nofollow, noarchive",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


@app.post("/api/share")
async def create_share(
    request: Request,
    x_client_id: str | None = Header(default=None),
) -> JSONResponse:
    """把本浏览器最近一次诊断固化成只读链接。没有诊断记录时明确拒绝。"""
    data = analysis_store.load(x_client_id or "")
    if not data:
        raise HTTPException(400, "没有可分享的诊断记录，请先做一次日志诊断")
    # 写盘 + 目录清理是同步 IO，放线程池，避免并发点分享时堵住事件循环
    res = await run_in_threadpool(share.create, data.get("analysis") or {})
    if not res:
        raise HTTPException(500, "生成分享链接失败，请稍后再试")
    stats.log("share", x_client_id or "", request.headers.get("user-agent", ""))
    return JSONResponse({
        "ok": True,
        "id": res["id"],
        "url": res["url"],
        "expires_at": res["expires"],
        "retention_days": share.TTL_DAYS,
    })


@app.get("/s/{sid}.md")
def share_markdown(sid: str) -> Response:
    """分享报告的 Markdown 版，方便直接转发到群里或存档。"""
    data = share.load(sid)
    if not data:
        raise HTTPException(404, "链接不存在或已过期")
    created = int(float(data.get("created") or time.time()))
    fname = time.strftime("mc-diagnosis-%Y%m%d-%H%M.md", time.localtime(created))
    return Response(
        content=share.render_md(data),
        media_type="text/markdown; charset=utf-8",
        headers={**_SHARE_HEADERS, "Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.get("/s/{sid}")
def share_page(sid: str) -> Response:
    data = share.load(sid)
    if not data:
        return HTMLResponse(share.render_missing(), status_code=404, headers=_SHARE_HEADERS)
    return HTMLResponse(share.render_html(data, sid), headers=_SHARE_HEADERS)


# ---- 报错速查库：服务端渲染，供搜索引擎与聊天软件直接打开 ----
_ERRORS_HEADERS = {
    "Cache-Control": "public, max-age=600",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "Content-Security-Policy": (
        "default-src 'self'; style-src 'unsafe-inline'; img-src 'self' data:; "
        "script-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
}


def _public_base(request: Request) -> str:
    """nginx 反代后 base_url 已是 https://www.lunaraly.com，本地调试则是 127.0.0.1。"""
    return str(request.base_url).rstrip("/")


@app.get("/errors")
def errors_index(request: Request) -> Response:
    return HTMLResponse(errors_page.render_index(_public_base(request)), headers=_ERRORS_HEADERS)


@app.get("/errors/{rid}")
def errors_detail(rid: str, request: Request) -> Response:
    base = _public_base(request)
    rule = errors_page.get_rule(rid) if len(rid) <= 64 else None
    if not rule:
        return HTMLResponse(errors_page.render_missing(base), status_code=404, headers=_ERRORS_HEADERS)
    return HTMLResponse(errors_page.render_detail(rule, base), headers=_ERRORS_HEADERS)


@app.get("/sitemap.xml")
def sitemap(request: Request) -> Response:
    return Response(
        errors_page.render_sitemap(_public_base(request)),
        media_type="application/xml",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@app.get("/robots.txt")
def robots(request: Request) -> Response:
    return Response(
        errors_page.render_robots(_public_base(request)),
        media_type="text/plain",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@app.get("/api/captcha/issue")
def captcha_issue(request: Request) -> JSONResponse:
    """发一道滑块拼图题。答案只留在服务端，响应里不带。"""
    try:
        data = captcha.issue(_client_ip(request))
    except captcha.CaptchaRateError as exc:
        _sess_note(request, detail="获取验证码触发限流", risk=1)
        raise HTTPException(429, str(exc))
    except captcha.CaptchaError as exc:
        raise HTTPException(503, str(exc))
    resp = JSONResponse(data)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.post("/api/captcha/check")
def captcha_check(request: Request, payload: dict[str, Any]) -> JSONResponse:
    """核对滑动偏移与轨迹，通过后签发一次性通行证。"""
    try:
        data = captcha.check(
            _client_ip(request),
            payload.get("challenge"),
            payload.get("offset"),
            payload.get("trail"),
            trail_x=payload.get("trailX"),
            scope=payload.get("scope"),
        )
    except captcha.CaptchaRateError as exc:
        _sess_note(request, detail="验证码校验触发限流", risk=1)
        raise HTTPException(429, str(exc))
    except captcha.CaptchaError as exc:
        # 普通用户拖偏一次很常见，只记明细不标风险；频繁失败会先撞上校验限流再标风险
        _sess_note(request, detail="验证码校验未通过")
        raise HTTPException(400, str(exc))
    resp = JSONResponse(data)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.post("/api/feedback")
async def submit_feedback(request: Request) -> JSONResponse:
    """访客意见反馈。前台公开，按 IP 单独限流。"""
    try:
        body_len = int(request.headers.get("content-length") or 0)
    except ValueError:
        body_len = 0
    if body_len > 16 * 1024:
        raise HTTPException(413, "内容太长，请缩短后再提交")

    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "请求格式不正确")
    if not isinstance(payload, dict):
        raise HTTPException(400, "请求格式不正确")

    # 隐藏字段被填说明是脚本，直接当成功丢给客户端，不写入也不提示
    if str(payload.get("website") or "").strip():
        _sess_note(request, detail="隐藏字段被填写，疑似脚本提交", risk=2)
        return JSONResponse({"ok": True, "id": "ok"})

    # 反馈面向所有人开放，靠滑块挡住机器提交；通行证一次有效，失败也要重新验证
    if not captcha.verify_pass(
        _client_ip(request), payload.get("ticket"), payload.get("randstr"), payload.get("check"), "feedback"
    ):
        _sess_note(request, detail="提交反馈未通过滑块验证", risk=1)
        raise HTTPException(403, "请先完成滑块验证")

    try:
        item, created = feedback.add(payload, _client_ip(request))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except OSError:
        raise HTTPException(503, "反馈暂时没能保存，请稍后再试")

    if created:
        stats.log(
            "fb",
            request.headers.get("x-client-id", ""),
            request.headers.get("user-agent", ""),
            {"k": item.get("type")},
        )
        label = feedback.TYPES.get(str(item.get("type") or ""), "反馈")
        _sess_note(request, detail=f"{label}：{payload.get('content') or ''}")

    return JSONResponse(
        {
            "ok": True,
            "id": item.get("id"),
            "duplicate": not created,
            "retention_days": feedback.MAX_AGE_DAYS,
        }
    )


@app.get("/api/admin/feedback")
def admin_feedback_list(status: str = "all", limit: int = 200) -> dict[str, Any]:
    return {
        "items": feedback.list_items(status, limit),
        "stats": feedback.stats(),
        "types": feedback.TYPES,
        "retention_days": feedback.MAX_AGE_DAYS,
    }


@app.post("/api/admin/feedback/{fid}")
async def admin_feedback_update(fid: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        item = feedback.set_status(fid, str(payload.get("status") or ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    if not item:
        raise HTTPException(404, "反馈不存在或已被删除")
    return {"ok": True, "item": item, "stats": feedback.stats()}


@app.delete("/api/admin/feedback/{fid}")
def admin_feedback_delete(fid: str) -> dict[str, Any]:
    if not feedback.delete(fid):
        raise HTTPException(404, "反馈不存在或已被删除")
    return {"ok": True, "stats": feedback.stats()}


@app.delete("/api/admin/feedback")
def admin_feedback_clear_done() -> dict[str, Any]:
    """一键清掉已处理的反馈，避免列表越积越长。"""
    removed = 0
    for item in feedback.list_items("done", 500):
        if feedback.delete(str(item.get("id") or "")):
            removed += 1
    return {"ok": True, "removed": removed, "stats": feedback.stats()}


@app.get("/api/admin/audit")
def admin_audit(kind: str = "all", limit: int = 100) -> dict[str, Any]:
    """安全审计：被拦截的对话记录与统计。不记录正常问答。"""
    return {
        "items": audit.list_recent(limit, kind),
        "stats": audit.stats(audit.LIST_DAYS),
        "kinds": audit.KINDS,
        "rules": content_guard.describe(),
        "retention_days": audit.MAX_AGE_DAYS,
    }


@app.delete("/api/admin/audit")
def admin_audit_clear() -> dict[str, Any]:
    removed = audit.clear()
    return {"ok": True, "removed": removed, "stats": audit.stats(audit.LIST_DAYS)}


@app.post("/api/stat/pv")
async def stat_pageview(request: Request, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """前台页面访问上报。只记次数、终端与来源类型，不记 IP。"""
    body = payload or {}
    try:
        width = int(body.get("w") or 0)
    except (TypeError, ValueError):
        width = 0
    counted = stats.pageview(
        request.headers.get("x-client-id", ""),
        request.headers.get("user-agent", ""),
        view=str(body.get("v") or "")[:12],
        width=max(0, min(width, 9999)),
        ref=str(body.get("r") or "")[:8],
    )
    return {"ok": True, "counted": counted}


@app.get("/api/admin/stats")
def admin_stats(days: int = 14) -> dict[str, Any]:
    """访问与使用概览：数字全部现算，没有另存计数字段。"""
    return stats.summary(days)


@app.delete("/api/admin/stats")
def admin_stats_clear() -> dict[str, Any]:
    return {"ok": True, "removed": stats.clear()}


@app.get("/api/admin/sessions")
def admin_sessions(limit: int = 60) -> dict[str, Any]:
    """会话管理：近 24 小时访客会话、风险标记与已封禁 IP。"""
    active_bans = bans.list_active()
    ban_map = {b["ip"]: b for b in active_bans}
    items = sessions.list_sessions(limit)
    for it in items:
        hit = ban_map.get(it["ip"])
        it["banned"] = bool(hit)
        it["ban"] = hit
    return {
        "items": items,
        "stats": sessions.stats(),
        "bans": active_bans,
        "captcha": captcha.stats(),
        "now": time.time(),
        "max_days": bans.MAX_DAYS,
        "reason_max": bans.REASON_MAX,
    }


@app.post("/api/admin/bans")
async def admin_ban_create(request: Request, payload: dict[str, Any]) -> dict[str, Any]:
    """封禁 IP：提交前必须完成滑块验证，通行证一次有效。"""
    current = _client_ip(request)
    if not captcha.verify_pass(current, payload.get("ticket"), payload.get("randstr"), payload.get("check"), "ban"):
        raise HTTPException(403, "请先完成滑块验证")

    target = bans.normalize(payload.get("ip"))
    if not target:
        raise HTTPException(400, "IP 地址不合法")
    if target == bans.normalize(current):
        raise HTTPException(400, "不能封禁当前管理端所在的 IP")

    try:
        days = int(payload.get("days") or 0)
    except (TypeError, ValueError):
        raise HTTPException(400, "封禁时长不正确")
    try:
        item = bans.add(target, payload.get("reason"), days)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "item": item, "bans": bans.list_active()}


@app.delete("/api/admin/bans")
def admin_ban_delete(ip: str = "") -> dict[str, Any]:
    """解封指定 IP。"""
    target = bans.normalize(ip)
    if not target:
        raise HTTPException(400, "IP 地址不合法")
    if not bans.remove(target):
        raise HTTPException(404, "封禁记录不存在")
    return {"ok": True, "bans": bans.list_active()}


@app.post("/api/ping")
async def server_ping(request: Request, host: str = Form(...), port: int = Form(25565)) -> JSONResponse:
    host = host.strip()
    if not host or len(host) > 255:
        raise HTTPException(400, "地址不合法")
    if not (0 < port < 65536):
        raise HTTPException(400, "端口范围应为 1-65535")
    if not ALLOW_PRIVATE_PING and _blocked_ip(host):
        _sess_note(request, detail=f"尝试探测内网地址：{host}:{port}", risk=1)
        raise HTTPException(
            400,
            "出于安全考虑，默认禁止探测内网/本机地址（防止被用作内网扫描）。"
            "如确需探测本机服务，请设置环境变量 ALLOW_PRIVATE_PING=1 后重启。",
        )
    _sess_note(request, detail=f"{host}:{port}")
    # 同步 socket 握手最长 4 秒，放线程池，别堵事件循环
    try:
        res = await run_in_threadpool(
            mcping.ping, host, port, mcping.DEFAULT_TIMEOUT,
            None if ALLOW_PRIVATE_PING else _blocked_ip,
        )
    except mcping.PrivateTargetError:
        raise HTTPException(
            400,
            "目标域名解析到了内网地址，已拒绝探测。如确需探测，请设置 ALLOW_PRIVATE_PING=1。",
        )
    stats.log(
        "ping",
        request.headers.get("x-client-id", ""),
        request.headers.get("user-agent", ""),
        {"o": 1 if res.get("online") else 0},
    )
    return JSONResponse(res)


@app.post("/api/chat")
async def chat(payload: dict[str, Any], request: Request) -> JSONResponse:
    raw_message = payload.get("message")
    # 只接受字符串，避免前端传来数字/数组时在 .strip() 上抛 500
    message = raw_message.strip() if isinstance(raw_message, str) else ""
    if not message:
        raise HTTPException(400, "消息不能为空")

    # history / context 都可能被脚本传成别的类型，这里统一收口
    raw_history = payload.get("history")
    if isinstance(raw_history, list):
        history = [turn for turn in raw_history[-20:] if isinstance(turn, dict)]
    else:
        history = []
    context = payload.get("context")
    if not isinstance(context, dict):
        context = None

    # 反复触发安全策略的来源，临时不给回答，减轻模型与审计压力
    ip = _client_ip(request)
    now = time.time()
    strikes = [t for t in _guard_strikes.get(ip, []) if now - t < GUARD_STRIKE_WINDOW]
    if strikes:
        _guard_strikes[ip] = strikes
    else:
        _guard_strikes.pop(ip, None)
    if len(strikes) >= GUARD_STRIKE_MAX:
        _sess_note(request, detail="多次触发安全策略，已被临时限制", risk=2)
        raise HTTPException(
            429,
            "多次提交被安全策略拦截的内容，暂时限制使用，请 10 分钟后再试。",
        )

    # requests 最长等 60 秒，放线程池，别让一次提问冻住整站
    result = await run_in_threadpool(
        ai.chat, message[:4000], history, context,
        {
            "ip": ip,
            "ua": request.headers.get("user-agent", ""),
            "page": str(payload.get("page") or ""),
        },
    )

    kind = (result.get("guard") or {}).get("kind")
    if kind:
        _sess_note(request, detail=f"触发安全策略：{audit.KINDS.get(kind, kind)}", flag=kind, risk=2)
    else:
        _sess_note(request, detail=f"提问：{message}")
    if kind in ("danger", "inject", "care"):
        strikes.append(now)
        _guard_strikes[ip] = strikes
        if len(_guard_strikes) > 2000:
            # 按最近一次被拦时间淘汰最旧的一半，空列表的 key 也一并清掉
            oldest = sorted(_guard_strikes.items(), key=lambda kv: kv[1][-1] if kv[1] else 0)[:1000]
            for key, _ in oldest:
                _guard_strikes.pop(key, None)

    # 统计只留分类和 24 字摘要；被拦下的内容不进统计（审计日志里已有）
    stats.log(
        "chat",
        request.headers.get("x-client-id", ""),
        request.headers.get("user-agent", ""),
        {
            "k": kind or "",
            "q": "" if kind else stats.topic_of(message),
            "x": "" if kind else message,
        },
    )

    return JSONResponse(result)


@app.get("/api/kb")
def kb_search(request: Request, q: str = "", limit: int = 5) -> dict[str, Any]:
    if not q.strip():
        return {"articles": knowledge.all_articles(), "query": q}
    _sess_note(request, detail=f"关键词：{q[:60]}")
    hits = knowledge.search(q, limit=max(1, min(limit, 20)))
    stats.log("kb", request.headers.get("x-client-id", ""), request.headers.get("user-agent", ""), {"n": len(hits)})
    return {
        "query": q,
        "articles": [
            {"id": a["id"], "title": a["title"], "category": a["category"], "score": round(s, 2)}
            for s, a in hits
        ],
    }


@app.get("/api/status")
def status() -> dict[str, Any]:
    """公开状态：前台据此显示当前使用的是大模型还是本地知识库。"""
    s = ai.public_settings()
    return {
        "service": "mc-copilot",
        "version": app.version,
        "ai_configured": s["configured"],
        "model": s["model"] if s["configured"] else "",
        "admin_enabled": _admin_enabled(),
    }


@app.get("/api/site")
def get_site() -> dict[str, Any]:
    """页脚信息：版权、ICP 备案、公安备案，公开可读。"""
    return siteinfo.public_site()


@app.post("/api/admin/site")
async def update_site(payload: dict[str, Any]) -> dict[str, Any]:
    siteinfo.save_site(payload)
    return {"ok": True, **siteinfo.public_site()}


@app.post("/api/admin/site/asset")
async def upload_site_asset(request: Request) -> dict[str, Any]:
    """上传站点 Logo 或浏览器图标。旧图会被自动替换。"""
    try:
        form = await request.form(max_files=2, max_fields=4,
                                  max_part_size=siteinfo.ASSET_MAX_BYTES * 4)
    except Exception as exc:  # noqa: BLE001
        if "size" in str(exc).lower():
            raise HTTPException(413, "图片超过 1MB，请先压缩再上传")
        raise HTTPException(400, "上传内容格式异常，请刷新页面后重试")

    kind = form.get("kind")
    file = next((f for f in form.getlist("file") if isinstance(f, FormUploadFile)), None)
    if not isinstance(kind, str) or file is None:
        raise HTTPException(400, "缺少图片或类型参数")

    data = await file.read(siteinfo.ASSET_MAX_BYTES + 1)
    try:
        url = siteinfo.save_asset(kind, file.filename or "", data)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    siteinfo.save_site({kind: url})
    return {"ok": True, "kind": kind, "url": url, **siteinfo.public_site()}


@app.get("/site-assets/{name}")
def site_asset(name: str) -> Response:
    """后台自定义的 Logo / 图标。文件名带随机串，可以长缓存。"""
    url = f"/site-assets/{name}"
    path = siteinfo.asset_file(url)
    if not path or not os.path.isfile(path):
        raise HTTPException(404, "Not Found")
    return FileResponse(
        path,
        media_type=siteinfo.asset_media_type(url),
        headers={
            "Cache-Control": "public, max-age=31536000, immutable",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


@app.get("/favicon.ico")
def favicon() -> Response:
    """浏览器标签页图标：后台传过就用上传的，否则用内置方块图标。"""
    url = siteinfo.load_site().get("favicon") or ""
    path = siteinfo.asset_file(url)
    if path and os.path.isfile(path):
        return FileResponse(
            path,
            media_type=siteinfo.asset_media_type(url),
            # 后台允许上传 SVG，直接访问时按文档渲染会执行其中脚本，
            # 与 /site-assets/ 保持一致，加 sandbox 掐掉脚本能力
            headers={"Cache-Control": "no-cache", "Content-Security-Policy": "default-src 'none'; sandbox"},
        )
    return Response(content=siteinfo.DEFAULT_FAVICON_SVG, media_type="image/svg+xml", headers={"Cache-Control": "no-cache"})


@app.get("/api/settings")
def get_settings() -> dict[str, Any]:
    return ai.public_settings()


@app.post("/api/settings")
async def update_settings(payload: dict[str, Any]) -> dict[str, Any]:
    if "base_url" in payload and payload["base_url"] and not str(payload["base_url"]).startswith(("http://", "https://")):
        raise HTTPException(400, "Base URL 需以 http:// 或 https:// 开头")
    ai.save_settings(payload)
    return {"ok": True, **ai.public_settings()}


@app.post("/api/settings/test")
def test_settings() -> dict[str, Any]:
    return ai.test_connection()


@app.get("/api/commands")
def get_commands() -> dict[str, Any]:
    return {"commands": COMMANDS}


MAX_CONFIG_FILES = 6
MAX_CONFIG_BYTES = 1024 * 1024


@app.post("/api/config/check")
async def config_check(request: Request) -> dict[str, Any]:
    """配置文件体检：只做文本解析，不落盘、不联网。"""
    # 同 /api/analyze：避开框架默认的 1MB 单 part 限制，把判断交回业务层给中文提示
    try:
        form = await request.form(
            max_files=MAX_CONFIG_FILES + 2,
            max_fields=6,
            max_part_size=MAX_CONFIG_BYTES * 4,
        )
    except Exception as exc:  # noqa: BLE001
        raise _multipart_error(exc, MAX_CONFIG_FILES + 2, "单个文件超过 4MB，请只上传配置文件本身")

    files = [f for f in form.getlist("files") if isinstance(f, FormUploadFile)]
    paste = form.get("paste") if isinstance(form.get("paste"), str) else ""
    paste_name = form.get("paste_name") if isinstance(form.get("paste_name"), str) else ""

    payload: dict[str, str] = {}
    for idx, item in enumerate(files[:MAX_CONFIG_FILES]):
        raw = await item.read()
        if len(raw) > MAX_CONFIG_BYTES:
            raise HTTPException(413, f"{item.filename or '文件'} 超过 1MB，请只上传配置文件本身")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("utf-8", "ignore")
        payload[item.filename or f"config-{idx}"] = text
    if paste.strip():
        payload[(paste_name or "").strip() or "server.properties"] = paste
    if not payload:
        raise HTTPException(400, "请先上传配置文件或粘贴内容")
    res = await run_in_threadpool(configcheck.check, payload)
    stats.log(
        "cfg",
        request.headers.get("x-client-id", ""),
        request.headers.get("user-agent", ""),
        {"n": res.get("total", 0)},
    )
    return res


@app.post("/api/spark")
async def spark_analyze(request: Request, payload: dict[str, Any]) -> dict[str, Any]:
    # 服务器不能出网、或报告已过期但本地存了 JSON 时，直接解析上传内容
    uploaded = payload.get("data")
    if uploaded is not None:
        try:
            result = await run_in_threadpool(spark_report.analyze_payload, uploaded)
        except spark_report.SparkError as exc:
            raise HTTPException(400, str(exc)) from exc
        result["id"] = "local"
        result["url"] = ""
        result["partial"] = False
        stats.log("spark", request.headers.get("x-client-id", ""), request.headers.get("user-agent", ""), {"o": 1})
        return result

    raw = str(payload.get("url") or "").strip()
    report_id = spark_report.extract_id(raw)
    if not report_id:
        raise HTTPException(400, "请粘贴 spark.lucko.me 的报告链接，或报告 ID")
    try:
        # urllib 与解析都是阻塞活：15MB 的报告解析要几秒，
        # 直接放在事件循环里会把所有请求一起冻住。
        meta_data = await run_in_threadpool(spark_report.fetch, report_id, False)
        result = await run_in_threadpool(spark_report.analyze, meta_data)
        result["partial"] = True
        try:
            full_data = await run_in_threadpool(spark_report.fetch, report_id, True)
            full = await run_in_threadpool(spark_report.analyze, full_data)
            if full.get("has_tree"):
                full["partial"] = False
                result = full
        except spark_report.SparkError:
            pass
    except spark_report.SparkError as exc:
        raise HTTPException(400, str(exc)) from exc
    result["id"] = report_id
    result["url"] = f"https://spark.lucko.me/{report_id}"
    stats.log("spark", request.headers.get("x-client-id", ""), request.headers.get("user-agent", ""), {"o": 1})
    return result


@app.get("/api/spark/sample")
def spark_sample() -> dict[str, Any]:
    path = os.path.join(SAMPLES_DIR, "spark-demo.json")
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    result = spark_report.analyze(data)
    result["id"] = "demo"
    result["url"] = ""
    result["partial"] = False
    result["demo"] = True
    return result


@app.post("/api/admin/password")
async def change_admin_password(payload: dict[str, Any], request: Request) -> Response:
    old = str(payload.get("old") or "")
    new = str(payload.get("new") or "")
    if len(new) < 8:
        raise HTTPException(400, "新密码至少 8 位")
    if new == old:
        raise HTTPException(400, "新密码不能与当前密码相同")
    if not _verify_admin(old):
        raise HTTPException(403, "当前密码不正确")
    _set_admin_password(new)

    # 会话签名里带了密码指纹，改完密码旧 cookie 立刻失效。
    # 这里给当前设备补签一个，避免「改完密码自己也被踢回登录页」，其它设备仍然失效。
    ttl = 12 * 3600
    raw = request.cookies.get(SESSION_COOKIE, "")
    if "." in raw:
        try:
            ttl = max(300, min(30 * 86400, int(raw.split(".", 1)[0]) - int(time.time())))
        except ValueError:
            pass
    resp = JSONResponse({"ok": True, "message": "密码已更新，其它设备需要重新登录"})
    resp.set_cookie(
        SESSION_COOKIE,
        _make_session(ttl),
        max_age=ttl,
        httponly=True,
        samesite="lax",
        secure=request.headers.get("x-forwarded-proto", request.url.scheme) == "https",
        path="/",
    )
    return resp


@app.get("/login")
def login_page(request: Request) -> Response:
    if _valid_session(request.cookies.get(SESSION_COOKIE, "")):
        return RedirectResponse("/admin", status_code=303)
    return FileResponse(os.path.join(STATIC_DIR, "login.html"))


@app.get("/admin/login")
def admin_login_alias() -> Response:
    return RedirectResponse("/login", status_code=307)


@app.get("/admin")
def admin_page() -> FileResponse:
    return FileResponse(os.path.join(STATIC_DIR, "admin.html"))


@app.post("/api/login")
async def login(request: Request, payload: dict[str, Any]) -> Response:
    if not _admin_enabled():
        return JSONResponse({"ok": True, "redirect": "/admin"})

    ip = _client_ip(request)
    # 先过人机验证再谈密码，通行证一次有效，密码对错都会作废
    if not captcha.verify_pass(ip, payload.get("ticket"), payload.get("randstr"), payload.get("check"), "login"):
        raise HTTPException(403, "请先完成滑块验证")

    now = time.time()
    fails = [t for t in _login_fails.get(ip, []) if now - t < _LOGIN_WINDOW]
    if fails:
        _login_fails[ip] = fails
    else:
        _login_fails.pop(ip, None)
    # 大量来源轮流试密码时，表会无限膨胀，按插入顺序淘汰最旧的一半
    if len(_login_fails) > 2000:
        for key in list(_login_fails)[:1000]:
            _login_fails.pop(key, None)
    if len(fails) >= _LOGIN_MAX_FAILS:
        wait = max(30, int(_LOGIN_WINDOW - (now - fails[0])))
        raise HTTPException(429, f"密码错误次数过多，请 {wait} 秒后再试")

    password = str(payload.get("password") or "")
    if not _verify_admin(password):
        # 必须写回字典，否则失败次数只加在局部列表里，重启前永远从 0 开始
        fails.append(now)
        _login_fails[ip] = fails
        left = _LOGIN_MAX_FAILS - len(fails)
        detail = "管理密码不正确" if left > 0 else "密码错误次数过多，请 5 分钟后再试"
        raise HTTPException(401, detail)

    _login_fails.pop(ip, None)
    remember = bool(payload.get("remember"))
    ttl = 30 * 86400 if remember else 12 * 3600
    resp = JSONResponse({"ok": True, "redirect": "/admin"})
    resp.set_cookie(
        SESSION_COOKIE,
        _make_session(ttl),
        max_age=ttl,
        httponly=True,
        samesite="lax",
        secure=request.headers.get("x-forwarded-proto", request.url.scheme) == "https",
        path="/",
    )
    return resp


@app.post("/api/logout")
def logout() -> Response:
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(SESSION_COOKIE, path="/")
    return resp


@app.get("/")
def index() -> FileResponse:
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# FastAPI 默认不给 GET 路由注册 HEAD，监控探活与部分 CDN 预检会拿到 405。
# 这里统一补上：HEAD 走同一个处理函数，响应体由 ASGI 服务器丢弃。
for _route in app.routes:
    if isinstance(_route, APIRoute) and "GET" in (_route.methods or set()):
        _route.methods.add("HEAD")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
