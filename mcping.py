"""Minecraft Server List Ping (SLP) 实现，用于真实探测服务器状态。

协议参考 wiki.vg / minecraft.wiki：Handshake(0x00) -> Status Request(0x00) -> Status Response。

除握手本身外还做了几件防御性的事：
- 域名先查 `_minecraft._tcp` SRV，拿到真实目标与端口；查不到再按原地址连
- DNS 返回多个地址时逐个尝试（最多 3 个），避免双栈首选 IPv6 导致误判离线
- 响应长度、favicon、MOTD、玩家名全部设上限，恶意服务端撑不爆内存
- 连接前对解析出的 IP 再校验一次（调用方传入 guard），挡住 DNS rebinding
- 30 秒结果缓存 + 同目标合并请求，热门服务器不会被反复探测
"""
from __future__ import annotations

import copy
import ipaddress
import json
import os
import socket
import struct
import threading
import time
from typing import Any, Callable

DEFAULT_TIMEOUT = 4.0
MAX_ADDRS = 3
MAX_RESPONSE_BYTES = 1 << 20  # 1 MiB，正常响应只有几 KB
MAX_FAVICON_CHARS = 256 * 1024
MAX_MOTD_CHARS = 500
MAX_VERSION_CHARS = 64
MAX_NAME_CHARS = 32
MAX_SAMPLE = 20
MAX_SEGMENTS = 60
MAX_DEPTH = 12
CACHE_TTL = 30.0
SRV_TTL = 300.0
SRV_NEG_TTL = 60.0
HANDSHAKE_PROTOCOL = 765  # 1.20.4，仅用于握手，服务端不会用它判断版本


class PrivateTargetError(Exception):
    """目标解析到内网 / 本机地址。调用方据此决定是否返回 400。"""


def _varint(value: int) -> bytes:
    out = b""
    while True:
        b = value & 0x7F
        value >>= 7
        if value:
            out += bytes([b | 0x80])
        else:
            out += bytes([b])
            return out


def _read_varint(sock: socket.socket) -> int:
    num = 0
    shift = 0
    while True:
        raw = sock.recv(1)
        if not raw:
            raise ConnectionError("连接被服务器关闭")
        byte = raw[0]
        num |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return num
        shift += 7
        if shift > 35:
            raise ValueError("VarInt 过长")


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    if n < 0 or n > MAX_RESPONSE_BYTES:
        raise ValueError("响应长度异常")
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("连接提前中断")
        buf += chunk
    return buf


def _strip_codes(text: str) -> str:
    out = []
    i = 0
    while i < len(text):
        if text[i] == "§" and i + 1 < len(text):
            i += 2
            continue
        out.append(text[i])
        i += 1
    return "".join(out)


def _text_to_plain(node: Any, depth: int = 0) -> str:
    if depth > MAX_DEPTH:
        return ""
    if isinstance(node, str):
        return _text_to_plain_string(node)
    if isinstance(node, dict):
        parts = []
        if node.get("text"):
            parts.append(_text_to_plain_string(str(node["text"])))
        for extra in node.get("extra", []) or []:
            parts.append(_text_to_plain(extra, depth + 1))
        return "".join(parts)
    if isinstance(node, list):
        return "".join(_text_to_plain(x, depth + 1) for x in node)
    return ""


def _text_to_plain_string(s: str) -> str:
    return _strip_codes(s)


def _segments(node: Any, inherited: dict[str, Any] | None = None, depth: int = 0) -> list[dict[str, Any]]:
    """把聊天组件拆成带样式的段落，便于前端还原颜色。"""
    inherited = inherited or {}
    if depth > MAX_DEPTH:
        return []
    if isinstance(node, str):
        return [{"text": _strip_codes(node), **inherited}] if node else []
    if isinstance(node, list):
        out: list[dict[str, Any]] = []
        for item in node:
            out.extend(_segments(item, inherited, depth + 1))
        return out
    if not isinstance(node, dict):
        return []
    style = dict(inherited)
    if "color" in node:
        style["color"] = node["color"]
    if node.get("bold"):
        style["bold"] = True
    if node.get("italic"):
        style["italic"] = True
    if node.get("underlined"):
        style["underline"] = True
    if node.get("obfuscated"):
        style["obfuscated"] = True
    out = []
    if node.get("text"):
        out.append({"text": _strip_codes(str(node["text"])), **style})
    for extra in node.get("extra", []) or []:
        out.extend(_segments(extra, style, depth + 1))
    return [s for s in out if s["text"]]


MOTD_COLORS = {
    "black": "#000000", "dark_blue": "#0000AA", "dark_green": "#00AA00", "dark_aqua": "#00AAAA",
    "dark_red": "#AA0000", "dark_purple": "#AA00AA", "gold": "#FFAA00", "gray": "#AAAAAA",
    "dark_gray": "#555555", "blue": "#5555FF", "green": "#55FF55", "aqua": "#55FFFF",
    "red": "#FF5555", "light_purple": "#FF55FF", "yellow": "#FFFF55", "white": "#FFFFFF",
}


# ---------------- DNS SRV ----------------

def _resolvers() -> list[str]:
    """从 /etc/resolv.conf 读 nameserver，读不到就跳过 SRV（不猜公共 DNS）。"""
    out: list[str] = []
    try:
        with open("/etc/resolv.conf", "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2 and parts[0] == "nameserver":
                    ip = parts[1].split("%", 1)[0]
                    try:
                        ipaddress.ip_address(ip)
                    except ValueError:
                        continue
                    if ip not in out:
                        out.append(ip)
    except OSError:
        pass
    return out


def _encode_dns_name(name: str) -> bytes:
    out = b""
    for label in name.rstrip(".").split("."):
        if not label:
            return b""
        try:
            raw = label.encode("idna")
        except UnicodeError:
            raw = label.encode("utf-8")
        if len(raw) > 63:
            return b""
        out += bytes([len(raw)]) + raw
    return out + b"\x00"


def _read_dns_name(buf: bytes, off: int) -> tuple[str, int]:
    """解析域名，返回（名称, 原始位置之后的下一个偏移）。

    压缩指针指向报文别处，跳过指针后要继续从原位置往后读，
    所以单独记一个 return_off。
    """
    labels: list[str] = []
    jumps = 0
    return_off: int | None = None
    while True:
        if off >= len(buf):
            raise ValueError("DNS 名称越界")
        b = buf[off]
        if b == 0:
            off += 1
            if return_off is None:
                return_off = off
            break
        if b & 0xC0 == 0xC0:
            if off + 1 >= len(buf):
                raise ValueError("DNS 指针越界")
            if return_off is None:
                return_off = off + 2
            off = ((b & 0x3F) << 8) | buf[off + 1]
            jumps += 1
            if jumps > 8:
                raise ValueError("DNS 指针循环")
            continue
        end = off + 1 + b
        if end > len(buf):
            raise ValueError("DNS 标签越界")
        raw = buf[off + 1:end]
        try:
            labels.append(raw.decode("idna"))
        except UnicodeError:
            labels.append(raw.decode("utf-8", "replace"))
        off = end
    return ".".join(labels), (return_off if return_off is not None else off)


def _srv_query(name: str, timeout: float = 1.2) -> tuple[str, int] | None:
    qname = _encode_dns_name(name)
    if not qname:
        return None
    qid = int.from_bytes(os.urandom(2), "big")
    packet = struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0) + qname + struct.pack(">HH", 33, 1)
    for server in _resolvers():
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(timeout)
                s.sendto(packet, (server, 53))
                data, _ = s.recvfrom(4096)
        except OSError:
            continue
        try:
            if len(data) < 12:
                continue
            rid, flags, qd, an, _, _ = struct.unpack(">HHHHHH", data[:12])
            if rid != qid or not (flags & 0x8000):
                continue
            off = 12
            for _ in range(qd):
                _, off = _read_dns_name(data, off)
                off += 4
            best: tuple[int, int, str, int] | None = None
            for _ in range(an):
                _, off = _read_dns_name(data, off)
                if off + 10 > len(data):
                    break
                rtype, _rclass, _ttl, rdlen = struct.unpack(">HHIH", data[off:off + 10])
                rdata_start = off + 10
                rdata = data[rdata_start:rdata_start + rdlen]
                off = rdata_start + rdlen
                if rtype != 33 or len(rdata) < 7:
                    continue
                priority, weight, port = struct.unpack(">HHH", rdata[:6])
                # target 可能用压缩指针，必须按整条报文的绝对偏移解析
                target, _ = _read_dns_name(data, rdata_start + 6)
                target = target.rstrip(".")
                if not target or target == ".":
                    continue
                # 优先级小者优先，同级选权重大的
                if best is None or (priority, -weight) < (best[0], -best[1]):
                    best = (priority, weight, target, port)
            if best:
                return best[2], best[3]
        except (ValueError, struct.error):
            continue
    return None


_srv_cache: dict[str, tuple[float, tuple[str, int] | None]] = {}
_srv_lock = threading.Lock()


def _srv_for(host: str) -> tuple[str, int] | None:
    now = time.time()
    with _srv_lock:
        hit = _srv_cache.get(host)
        if hit and hit[0] > now:
            return hit[1]
    res = _srv_query(f"_minecraft._tcp.{host}")
    with _srv_lock:
        if len(_srv_cache) > 500:
            for k in [k for k, v in _srv_cache.items() if v[0] <= now][:200]:
                _srv_cache.pop(k, None)
        _srv_cache[host] = (now + (SRV_TTL if res else SRV_NEG_TTL), res)
    return res


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


# ---------------- 结果缓存 / 合并请求 ----------------

_cache: dict[tuple[str, int], tuple[float, dict[str, Any]]] = {}
_cache_lock = threading.Lock()
_key_locks: dict[tuple[str, int], threading.Lock] = {}


def _cache_get(key: tuple[str, int]) -> dict[str, Any] | None:
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if not hit:
            return None
        if hit[0] <= now:
            _cache.pop(key, None)
            return None
        out = copy.deepcopy(hit[1])
    out["cached"] = True
    return out


def _cache_put(key: tuple[str, int], result: dict[str, Any]) -> None:
    now = time.time()
    with _cache_lock:
        if len(_cache) > 500:
            for k in [k for k, v in _cache.items() if v[0] <= now][:200]:
                _cache.pop(k, None)
        _cache[key] = (now + CACHE_TTL, copy.deepcopy(result))


def _key_lock(key: tuple[str, int]) -> threading.Lock:
    with _cache_lock:
        return _key_locks.setdefault(key, threading.Lock())


# ---------------- 握手 ----------------

def _handshake(family: int, sockaddr: Any, host: str, port: int, deadline: float) -> dict[str, Any]:
    """对单个地址完成一次 SLP 握手，失败抛异常由上层继续尝试下一个地址。"""
    started = time.time()
    remain = deadline - started
    if remain <= 0.05:
        raise socket.timeout("总超时")
    try:
        host_field = host.encode("idna") if any(ord(c) > 127 for c in host) else host.encode()
    except UnicodeError:
        host_field = host.encode("utf-8", "replace")
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        sock.settimeout(min(remain, 2.5))
        sock.connect(sockaddr)
        payload = (
            b"\x00"
            + _varint(HANDSHAKE_PROTOCOL)
            + _varint(len(host_field)) + host_field
            + struct.pack(">H", port)
            + _varint(1)
        )
        sock.sendall(_varint(len(payload)) + payload)
        sock.sendall(_varint(1) + b"\x00")

        _ = _read_varint(sock)
        packet_id = _read_varint(sock)
        if packet_id != 0:
            raise ValueError("返回了非预期的数据包")
        str_len = _read_varint(sock)
        data = _recv_exact(sock, str_len)
        latency = int((time.time() - started) * 1000)
        info = json.loads(data.decode("utf-8", errors="replace"))
        if not isinstance(info, dict):
            raise ValueError("响应不是 JSON 对象")
    finally:
        try:
            sock.close()
        except OSError:
            pass

    ver = info.get("version", {}) or {}
    version = ver.get("name") if isinstance(ver, dict) else None
    protocol = ver.get("protocol") if isinstance(ver, dict) else None

    players = info.get("players", {}) or {}
    if not isinstance(players, dict):
        players = {}
    try:
        online = max(0, min(int(players.get("online") or 0), 10_000_000))
    except (TypeError, ValueError):
        online = 0
    try:
        max_players = max(0, min(int(players.get("max") or 0), 10_000_000))
    except (TypeError, ValueError):
        max_players = 0
    sample = []
    for p in (players.get("sample") or [])[:MAX_SAMPLE]:
        name = p.get("name") if isinstance(p, dict) else p
        if isinstance(name, str) and name:
            sample.append(_strip_codes(name)[:MAX_NAME_CHARS])

    desc = info.get("description", "")
    motd = _text_to_plain(desc).strip()[:MAX_MOTD_CHARS]
    segments: list[dict[str, Any]] = []
    used = 0
    for seg in _segments(desc)[:MAX_SEGMENTS]:
        text = str(seg.get("text") or "")[:MAX_MOTD_CHARS]
        if not text:
            continue
        if used + len(text) > MAX_MOTD_CHARS:
            text = text[: max(0, MAX_MOTD_CHARS - used)]
        if not text:
            break
        used += len(text)
        segments.append({**seg, "text": text})

    favicon = info.get("favicon")
    if not (isinstance(favicon, str) and favicon.startswith("data:image/") and len(favicon) <= MAX_FAVICON_CHARS):
        favicon = None

    return {
        "online": True,
        "latency_ms": latency,
        "version": str(version)[:MAX_VERSION_CHARS] if version else None,
        "protocol": protocol if isinstance(protocol, int) else None,
        "players": {"online": online, "max": max_players, "sample": sample},
        "motd": motd,
        "motd_segments": segments,
        "favicon": favicon,
        "error": None,
        "hint": None,
        "software": None,
    }


def _ping_uncached(
    host: str,
    port: int,
    timeout: float,
    guard: Callable[[str], bool] | None,
) -> dict[str, Any]:
    started = time.time()
    result: dict[str, Any] = {
        "host": host, "port": port, "online": False,
        "latency_ms": None, "version": None, "protocol": None,
        "players": {"online": 0, "max": 0, "sample": []},
        "motd": "", "motd_segments": [], "favicon": None,
        "error": None, "hint": None, "software": None,
        "srv": None, "resolved": None, "cached": False,
    }

    target, target_port = host, port
    # 只有标准端口才查 SRV：用户显式写了端口，说明按他的来
    if port == 25565 and not _is_ip_literal(host):
        srv = _srv_for(host)
        if srv:
            target, target_port = srv
            result["srv"] = f"{target}:{target_port}"

    try:
        infos = socket.getaddrinfo(target, target_port, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        result["error"] = "域名解析失败"
        result["hint"] = "检查地址拼写，或确认域名已添加 A 记录（支持 _minecraft._tcp SRV）。"
        result["latency_ms"] = int((time.time() - started) * 1000)
        return result
    except OSError as exc:
        result["error"] = f"解析失败：{exc}"
        result["hint"] = "本地 DNS 查询出错，稍后重试或换用 IP 地址。"
        result["latency_ms"] = int((time.time() - started) * 1000)
        return result

    addrs: list[tuple[int, Any]] = []
    seen: set[tuple[int, str]] = set()
    for family, socktype, proto, _, sockaddr in infos:
        ip = str(sockaddr[0])
        if (family, ip) in seen:
            continue
        seen.add((family, ip))
        addrs.append((family, sockaddr))

    if guard is not None:
        allowed = [a for a in addrs if not guard(str(a[1][0]))]
        if not allowed and addrs:
            raise PrivateTargetError("目标解析到内网地址")
        addrs = allowed or addrs

    deadline = started + timeout
    last_error: Exception | None = None
    for family, sockaddr in addrs[:MAX_ADDRS]:
        remain = deadline - time.time()
        if remain <= 0.05:
            last_error = socket.timeout("总超时")
            break
        try:
            hit = _handshake(family, sockaddr, host, target_port, deadline)
            result.update(hit)
            result["latency_ms"] = int((time.time() - started) * 1000)
            result["resolved"] = str(sockaddr[0])
            return result
        except (socket.timeout, TimeoutError):
            last_error = socket.timeout("连接超时")
        except ConnectionRefusedError as exc:
            last_error = exc
        except ConnectionError as exc:
            last_error = exc
        except (ValueError, json.JSONDecodeError, OSError) as exc:
            last_error = exc

    if isinstance(last_error, socket.timeout):
        result["error"] = "连接超时"
        result["hint"] = "服务器可能未启动，或防火墙/安全组未放行该端口。"
    elif isinstance(last_error, ConnectionRefusedError):
        result["error"] = "连接被拒绝"
        result["hint"] = "端口没有程序监听：确认服务端已启动、server-port 配置正确、安全组已放行。"
    elif isinstance(last_error, ConnectionError):
        result["error"] = f"连接中断：{last_error}"
        result["hint"] = "端口可连通但不是 Minecraft 协议，可能被其他服务占用。"
    else:
        result["error"] = f"{type(last_error).__name__}: {last_error}" if last_error else "未知错误"
        result["hint"] = "请确认地址与端口，并检查服务端是否为原版/兼容协议核心。"
    result["latency_ms"] = int((time.time() - started) * 1000)
    return result


def ping(
    host: str,
    port: int = 25565,
    timeout: float = DEFAULT_TIMEOUT,
    guard: Callable[[str], bool] | None = None,
) -> dict[str, Any]:
    """探测服务器状态。guard 收到解析后的 IP，返回 True 表示禁止连接。"""
    host = str(host or "").strip().lower()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    key = (host, int(port))
    hit = _cache_get(key)
    if hit:
        return hit

    with _key_lock(key):
        # 等锁期间别的线程可能已经探完
        hit = _cache_get(key)
        if hit:
            return hit
        result = _ping_uncached(host, int(port), float(timeout), guard)
        _cache_put(key, result)
        return result
