"""滑动拼图验证码：发题、校验与一次性通行证。

移植自随包提供的 PHP + GD 实现（Canvas 绘制拼图的同一套形状与配色），
供后台登录与前台反馈两个接口使用。

题目与通行证只保存在进程内存（当前部署为单 worker）：服务重启后旧题目失效，
用户重新拖一次滑块即可。所有状态都在锁内读写，接口是同步函数，会在线程池里执行。
"""
from __future__ import annotations

import base64
import hmac
import io
import math
import os
import secrets
import threading
import time
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ASSETS_DIR = os.path.join(BASE_DIR, "assets", "captcha")


def _env_int(name: str, default: int, lo: int, hi: int) -> int:
    try:
        value = int(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, value))


def _env_float(name: str, default: float, lo: float, hi: float) -> float:
    try:
        value = float(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, value))


# 可调参数，默认值与 PHP 版保持一致；线上可通过 CAPTCHA_* 环境变量覆盖，不改代码即可调参
TOLERANCE = _env_int("CAPTCHA_TOLERANCE", 3, 1, 15)  # 拼图对齐容差（像素）
MAX_TRIES = _env_int("CAPTCHA_MAX_TRIES", 3, 1, 10)  # 单道题最多校验次数
TTL = _env_int("CAPTCHA_TTL", 120, 10, 1800)  # 单道题有效期（秒）
MIN_ELAPSED = _env_float("CAPTCHA_MIN_ELAPSED", 0.4, 0.0, 10.0)  # 最短答题耗时（秒）
ISSUE_LIMIT = _env_int("CAPTCHA_ISSUE_LIMIT", 60, 1, 100000)  # 同一 IP 每窗口最多发题次数
CHECK_LIMIT = _env_int("CAPTCHA_CHECK_LIMIT", 60, 1, 100000)  # 同一 IP 每窗口最多校验次数
WINDOW = _env_int("CAPTCHA_WINDOW", 600, 10, 86400)  # 限流统计窗口（秒）
MAX_CHALLENGES = _env_int("CAPTCHA_MAX_CHALLENGES", 5, 1, 50)  # 同一 IP 同时保留的题目数
PASS_TTL = _env_int("CAPTCHA_PASS_TTL", 120, 10, 1800)  # 通行证有效期（秒）
MAX_TRAIL = _env_int("CAPTCHA_MAX_TRAIL", 800, 10, 2000)  # 轨迹最多点数
MAX_CHALLENGES_TOTAL = _env_int("CAPTCHA_MAX_CHALLENGES_TOTAL", 3000, 100, 100000)
MAX_PASSES_TOTAL = _env_int("CAPTCHA_MAX_PASSES_TOTAL", 3000, 100, 100000)
# 通行证按用途隔离，不同业务接口只认自己签发的那一类
SCOPES = ("login", "feedback", "ban")

WIDTH = 278
HEIGHT = 170
SIDE = 42
RADIUS = 9
MIN_X, MAX_X = 60, 190
MIN_Y, MAX_Y = 28, 110


class CaptchaError(Exception):
    """校验失败。对外只给统一文案，不暴露具体原因。"""


class CaptchaRateError(CaptchaError):
    """触发频率限制。"""


_lock = threading.Lock()
_stats_lock = threading.Lock()
_challenges: dict[str, dict[str, Any]] = {}
_passes: dict[str, dict[str, Any]] = {}
_rates: dict[str, list[float]] = {}
_bg_cache: dict[str, Image.Image] = {}
_last_prune = 0.0
_stats: dict[str, Any] = {
    "issued": 0,
    "passed": 0,
    "failed": 0,
    "rate_limited": 0,
    "started": time.time(),
}


def _bump(key: str, n: int = 1) -> None:
    with _stats_lock:
        _stats[key] = int(_stats.get(key) or 0) + n


def stats() -> dict[str, Any]:
    """进程启动以来的验证码计数，以及当前占用（仅后台可见）。"""
    with _stats_lock:
        data = {k: _stats.get(k, 0) for k in ("issued", "passed", "failed", "rate_limited")}
        data["started"] = _stats.get("started", 0)
    with _lock:
        data["active_challenges"] = len(_challenges)
        data["active_passes"] = len(_passes)
    return data


# 洞与拼图块的配色查找表，主色与 PHP 里的 round(c * k + b) 一致
_HOLE_LUT = [min(255, int(round(v * 0.3 + 70))) for v in range(256)]
# Pillow 对 RGB 图要求查找表覆盖三个通道
_HOLE_LUT3 = _HOLE_LUT * 3

# 拼图轮廓：四边依次为 上、右、下、左，1=凸起，-1=凹口，0=平边。
# 每种轮廓至少一个凸起和一个凹口；横向（左/右）最多只有一个凸起，保证拼图块宽度一致、不超画布。
SHAPES: tuple[tuple[int, int, int, int], ...] = (
    (1, 1, 0, -1),
    (1, -1, 0, 1),
    (-1, 1, 1, 0),
    (1, 1, -1, 0),
    (1, 0, 0, -1),
    (1, -1, 0, 0),
    (0, 1, 0, -1),
    (0, -1, 1, 0),
    (0, 1, -1, 0),
    (-1, 0, 1, 0),
)


def _tone_lut(scale: float, offset: int) -> list[int]:
    """按随机明暗系数生成 RGB 三通道查找表。"""
    table = [min(255, max(0, int(round(v * scale + offset)))) for v in range(256)]
    return table * 3


def _bg_files() -> list[str]:
    try:
        names = [n for n in os.listdir(ASSETS_DIR) if n.lower().endswith(".jpg")]
    except OSError:
        return []
    names.sort()
    return [os.path.join(ASSETS_DIR, n) for n in names]


def _load_bg(path: str) -> Image.Image:
    img = _bg_cache.get(path)
    if img is not None:
        return img
    with Image.open(path) as src:
        img = src.convert("RGB").resize((WIDTH, HEIGHT), Image.LANCZOS)
    # 背景图总数有限（几十张），缓存缩放过的小图省掉重复解码
    if len(_bg_cache) >= 96:
        _bg_cache.clear()
    _bg_cache[path] = img
    return img


def _shape_mask(x: int, y: int, shape: tuple[int, int, int, int]) -> Image.Image:
    """按随机轮廓生成拼图遮罩：255 为实心，0 为镂空。"""
    mask = Image.new("L", (WIDTH, HEIGHT), 0)
    draw = ImageDraw.Draw(mask)
    draw.rectangle((x, y, x + SIDE - 1, y + SIDE - 1), fill=255)
    top, right, bottom, left = shape
    # 凸起：圆心落在方形边外侧一点，留下与方形连通的圆头
    if top == 1:
        cx, cy = x + SIDE // 2, y - RADIUS + 2
        draw.ellipse((cx - RADIUS, cy - RADIUS, cx + RADIUS, cy + RADIUS), fill=255)
    if right == 1:
        cx, cy = x + SIDE + RADIUS - 2, y + SIDE // 2
        draw.ellipse((cx - RADIUS, cy - RADIUS, cx + RADIUS, cy + RADIUS), fill=255)
    if bottom == 1:
        cx, cy = x + SIDE // 2, y + SIDE - 1 + RADIUS - 2
        draw.ellipse((cx - RADIUS, cy - RADIUS, cx + RADIUS, cy + RADIUS), fill=255)
    if left == 1:
        cx, cy = x - RADIUS + 2, y + SIDE // 2
        draw.ellipse((cx - RADIUS, cy - RADIUS, cx + RADIUS, cy + RADIUS), fill=255)
    # 凹口：圆心落在方形边缘上，挖掉朝内的一半
    if top == -1:
        cx, cy = x + SIDE // 2, y
        draw.ellipse((cx - RADIUS, cy - RADIUS, cx + RADIUS, cy + RADIUS), fill=0)
    if right == -1:
        cx, cy = x + SIDE - 1, y + SIDE // 2
        draw.ellipse((cx - RADIUS, cy - RADIUS, cx + RADIUS, cy + RADIUS), fill=0)
    if bottom == -1:
        cx, cy = x + SIDE // 2, y + SIDE - 1
        draw.ellipse((cx - RADIUS, cy - RADIUS, cx + RADIUS, cy + RADIUS), fill=0)
    if left == -1:
        cx, cy = x, y + SIDE // 2
        draw.ellipse((cx - RADIUS, cy - RADIUS, cx + RADIUS, cy + RADIUS), fill=0)
    return mask


def _perturb(clean: Image.Image) -> Image.Image:
    """轻微亮度偏移 + 几条淡干扰线，让每道题的观感不固定，但不影响正常辨认。"""
    factor = 0.96 + secrets.randbelow(9) / 100.0  # 0.96 ~ 1.04
    img = ImageEnhance.Brightness(clean).enhance(factor)
    draw = ImageDraw.Draw(img, "RGBA")
    lines = 2 + secrets.randbelow(3)  # 2 ~ 4 条
    for _ in range(lines):
        x1, y1 = secrets.randbelow(WIDTH), secrets.randbelow(HEIGHT)
        x2, y2 = secrets.randbelow(WIDTH), secrets.randbelow(HEIGHT)
        alpha = 8 + secrets.randbelow(10)
        color = (255, 255, 255, alpha) if secrets.randbelow(2) == 0 else (8, 10, 16, alpha)
        draw.line((x1, y1, x2, y2), fill=color, width=1 + secrets.randbelow(2))
    return img


def _compose(clean: Image.Image, mask: Image.Image, x: int, y: int) -> tuple[bytes, bytes, int]:
    """按遮罩挖洞并切出拼图块，返回 (背景 jpeg, 拼图块 png, 缺口左边缘 x)。"""
    eroded = mask.filter(ImageFilter.MinFilter(3))
    edge = ImageChops.subtract(mask, eroded)

    # 主色固定为 0.3c+70，边缘高光每道题轻微随机
    hole = clean.point(_HOLE_LUT3)
    hole_edge = clean.point(_tone_lut(0.38 + secrets.randbelow(15) / 100.0, 125 + secrets.randbelow(26)))
    hole_full = Image.composite(hole_edge, hole, edge)
    display = Image.composite(hole_full, clean, mask)

    piece_edge = clean.point(_tone_lut(0.28 + secrets.randbelow(16) / 100.0, 150 + secrets.randbelow(31)))
    piece_rgb = Image.composite(piece_edge, clean, edge)
    bbox = mask.getbbox()
    if not bbox:
        raise CaptchaError("验证码生成失败")
    min_x, piece_w = bbox[0], bbox[2] - bbox[0]
    piece_rgb = piece_rgb.crop((min_x, 0, min_x + piece_w, HEIGHT))
    piece_mask = mask.crop((min_x, 0, min_x + piece_w, HEIGHT))
    piece = Image.composite(piece_rgb.convert("RGBA"), Image.new("RGBA", piece_rgb.size, (0, 0, 0, 0)), piece_mask)

    bg_buf = io.BytesIO()
    display.save(bg_buf, format="JPEG", quality=82)
    piece_buf = io.BytesIO()
    piece.save(piece_buf, format="PNG", optimize=True)
    if not bg_buf.getvalue() or not piece_buf.getvalue():
        raise CaptchaError("验证码生成失败")
    return bg_buf.getvalue(), piece_buf.getvalue(), min_x


def _rate_allow(bucket: str, ip: str, limit: int, now: float) -> bool:
    key = f"{bucket}|{ip}"
    hits = [t for t in _rates.get(key, []) if now - t < WINDOW]
    if len(hits) >= limit:
        _rates[key] = hits
        return False
    hits.append(now)
    _rates[key] = hits
    if len(_rates) > 2000:
        for old in [k for k, v in _rates.items() if not v or now - v[-1] >= WINDOW][:500]:
            _rates.pop(old, None)
    return True


def _prune_locked(now: float) -> None:
    global _last_prune
    if now - _last_prune < 30:
        return
    _last_prune = now
    for cid in [k for k, v in _challenges.items() if now - v["issued"] > TTL]:
        _challenges.pop(cid, None)
    for tid in [k for k, v in _passes.items() if now - v["time"] > PASS_TTL]:
        _passes.pop(tid, None)
    # 极端情况下仍超上限时，按时间丢弃最旧的一部分
    if len(_challenges) > MAX_CHALLENGES_TOTAL:
        for cid in sorted(_challenges, key=lambda k: _challenges[k]["issued"])[: len(_challenges) - MAX_CHALLENGES_TOTAL]:
            _challenges.pop(cid, None)
    if len(_passes) > MAX_PASSES_TOTAL:
        for tid in sorted(_passes, key=lambda k: _passes[k]["time"])[: len(_passes) - MAX_PASSES_TOTAL]:
            _passes.pop(tid, None)


def _drop_oldest_for_ip_locked(ip: str) -> None:
    mine = [(v["issued"], cid) for cid, v in _challenges.items() if v.get("ip") == ip]
    while len(mine) >= MAX_CHALLENGES:
        mine.sort()
        _challenges.pop(mine.pop(0)[1], None)


def issue(ip: str) -> dict[str, Any]:
    """发一道新题。返回 {bg, piece, y, challenge}，答案只留在服务端。"""
    now = time.time()
    files = _bg_files()
    if not files:
        raise CaptchaError("验证码背景图缺失")

    with _lock:
        _prune_locked(now)
        if not _rate_allow("issue", ip, ISSUE_LIMIT, now):
            _bump("rate_limited")
            raise CaptchaRateError("验证码获取过于频繁，请稍后再试")

    last_exc: Exception | None = None
    for _ in range(3):
        try:
            path = files[secrets.randbelow(len(files))]
            x = MIN_X + secrets.randbelow(MAX_X - MIN_X + 1)
            y = MIN_Y + secrets.randbelow(MAX_Y - MIN_Y + 1)
            shape = SHAPES[secrets.randbelow(len(SHAPES))]
            clean = _perturb(_load_bg(path).copy())
            mask = _shape_mask(x, y, shape)
            bg_raw, piece_raw, min_x = _compose(clean, mask, x, y)
            if min_x < 40 or min_x > 210 or min_x > WIDTH:
                continue
            break
        except CaptchaError as exc:
            last_exc = exc
        except Exception as exc:  # noqa: BLE001 图片损坏等意外都按生成失败处理
            last_exc = exc
    else:
        raise CaptchaError("验证码生成失败") from last_exc

    challenge = secrets.token_hex(16)
    with _lock:
        _prune_locked(now)
        _drop_oldest_for_ip_locked(ip)
        _challenges[challenge] = {"x": int(min_x), "issued": now, "tries": 0, "ip": ip}
    _bump("issued")

    return {
        "bg": "data:image/jpeg;base64," + base64.b64encode(bg_raw).decode("ascii"),
        "piece": "data:image/png;base64," + base64.b64encode(piece_raw).decode("ascii"),
        "challenge": challenge,
    }


def _number(value: Any, low: float, high: float) -> int | None:
    """校验有限数值并取整；bool、字符串、NaN、Infinity 都视为非法。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        f = float(value)
    except (OverflowError, ValueError):
        return None
    if not math.isfinite(f) or f < low or f > high:
        return None
    return int(f)


def _trail_ok(trail: Any) -> bool:
    if not isinstance(trail, list) or not (5 <= len(trail) <= MAX_TRAIL):
        return False
    for point in trail:
        if _number(point, -120, 120) is None:
            return False
    return True


def _trail_x_ok(trail_x: Any, offset: int, expected_len: int) -> bool:
    """横向轨迹：与纵向轨迹等长、范围合法、总体向前、终点与提交的 offset 一致。

    人手动拖动时会有少量回拉，这里按「相对历史峰值的累计回退量」判断：
    小幅抖动可接受，明显来回拉扯（如先拖到终点又拉回再拖过去）会被拒。
    不强制从 0 开始，但要求峰值覆盖终点，避免随手构造一条无关数组蒙混。
    """
    if not isinstance(trail_x, list) or len(trail_x) != expected_len:
        return False
    if not (5 <= len(trail_x) <= MAX_TRAIL):
        return False
    peak = 0.0
    pullback = 0.0
    last = 0.0
    for value in trail_x:
        if _number(value, -2, WIDTH + 2) is None:
            return False
        num = float(value)
        if num < peak:
            pullback += peak - num
        else:
            peak = num
        last = num
    if pullback > max(12.0, offset * 0.25):
        return False
    if abs(last - offset) > TOLERANCE:
        return False
    return peak >= offset - TOLERANCE


def check(
    ip: str,
    challenge: Any,
    offset: Any,
    trail: Any,
    trail_x: Any = None,
    scope: Any = "",
) -> dict[str, Any]:
    """核对滑动偏移、轨迹与用途，通过后签发一次性通行证。"""
    if not isinstance(challenge, str) or len(challenge) != 32:
        _bump("failed")
        raise CaptchaError("验证失败，请重试")
    try:
        int(challenge, 16)
    except ValueError:
        _bump("failed")
        raise CaptchaError("验证失败，请重试")
    if not isinstance(scope, str) or scope not in SCOPES:
        _bump("failed")
        raise CaptchaError("验证失败，请重试")

    now = time.time()
    with _lock:
        _prune_locked(now)
        if not _rate_allow("check", ip, CHECK_LIMIT, now):
            _bump("rate_limited")
            raise CaptchaRateError("验证过于频繁，请稍后再试")

        item = _challenges.get(challenge)
        if not item or item.get("ip") != ip:
            _bump("failed")
            raise CaptchaError("验证失败，请重试")

        item["tries"] = int(item.get("tries") or 0) + 1
        if item["tries"] > MAX_TRIES:
            _challenges.pop(challenge, None)
            _bump("failed")
            raise CaptchaError("验证失败，请重试")

        elapsed = now - float(item["issued"])
        if elapsed > TTL:
            _challenges.pop(challenge, None)
            _bump("failed")
            raise CaptchaError("验证已过期，请重试")

        offset_val = _number(offset, 0, WIDTH)
        trail_len = len(trail) if isinstance(trail, list) else 0
        ok = (
            elapsed >= MIN_ELAPSED
            and _trail_ok(trail)
            and offset_val is not None
            and abs(offset_val - int(item["x"])) <= TOLERANCE
            and _trail_x_ok(trail_x, offset_val if offset_val is not None else 0, trail_len)
        )
        if not ok:
            if item["tries"] >= MAX_TRIES:
                _challenges.pop(challenge, None)
            _bump("failed")
            raise CaptchaError("验证失败，请重试")

        _challenges.pop(challenge, None)
        ticket = secrets.token_hex(16)
        randstr = secrets.token_hex(8)
        token_check = secrets.token_hex(8)
        _passes[ticket] = {
            "randstr": randstr,
            "check": token_check,
            "time": now,
            "ip": ip,
            "scope": scope,
        }
        if len(_passes) > MAX_PASSES_TOTAL:
            _prune_locked(now)
        _bump("passed")

    return {"ok": True, "ticket": ticket, "randstr": randstr, "check": token_check, "spliced": 1}


def _str_field(value: Any) -> str:
    return value if isinstance(value, str) and len(value) <= 64 else ""


def verify_pass(ip: str, ticket: Any, randstr: Any, check_code: Any, scope: str) -> bool:
    """校验并作废一次性通行证。无论成功失败，只要 ticket 命中就立即销毁。"""
    ticket = _str_field(ticket)
    randstr = _str_field(randstr)
    check_code = _str_field(check_code)
    if not ticket or not randstr or not check_code:
        return False

    now = time.time()
    with _lock:
        item = _passes.pop(ticket, None)
        if not item:
            return False
        _prune_locked(now)
    if now - float(item["time"]) > PASS_TTL:
        return False
    if item.get("ip") != ip:
        return False
    if item.get("scope") != scope:
        return False
    return hmac.compare_digest(item["randstr"], randstr) and hmac.compare_digest(item["check"], check_code)
