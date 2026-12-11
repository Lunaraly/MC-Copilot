"""Minecraft Server List Ping (SLP) 实现，用于真实探测服务器状态。

协议参考 wiki.vg / minecraft.wiki：Handshake(0x00) -> Status Request(0x00) -> Status Response。
"""
from __future__ import annotations

import json
import socket
import struct
import time
from typing import Any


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


def _text_to_plain(node: Any) -> str:
    if isinstance(node, str):
        return _text_to_plain_string(node)
    if isinstance(node, dict):
        parts = []
        if node.get("text"):
            parts.append(_text_to_plain_string(str(node["text"])))
        for extra in node.get("extra", []) or []:
            parts.append(_text_to_plain(extra))
        return "".join(parts)
    if isinstance(node, list):
        return "".join(_text_to_plain(x) for x in node)
    return ""


def _text_to_plain_string(s: str) -> str:
    return _strip_codes(s)


def _segments(node: Any, inherited: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """把聊天组件拆成带样式的段落，便于前端还原颜色。"""
    inherited = inherited or {}
    if isinstance(node, str):
        return [{"text": _strip_codes(node), **inherited}] if node else []
    if isinstance(node, list):
        out: list[dict[str, Any]] = []
        for item in node:
            out.extend(_segments(item, inherited))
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
        out.extend(_segments(extra, style))
    return [s for s in out if s["text"]]


MOTD_COLORS = {
    "black": "#000000", "dark_blue": "#0000AA", "dark_green": "#00AA00", "dark_aqua": "#00AAAA",
    "dark_red": "#AA0000", "dark_purple": "#AA00AA", "gold": "#FFAA00", "gray": "#AAAAAA",
    "dark_gray": "#555555", "blue": "#5555FF", "green": "#55FF55", "aqua": "#55FFFF",
    "red": "#FF5555", "light_purple": "#FF55FF", "yellow": "#FFFF55", "white": "#FFFFFF",
}


def ping(host: str, port: int = 25565, timeout: float = 4.0) -> dict[str, Any]:
    started = time.time()
    result: dict[str, Any] = {
        "host": host, "port": port, "online": False,
        "latency_ms": None, "version": None, "protocol": None,
        "players": {"online": 0, "max": 0, "sample": []},
        "motd": "", "motd_segments": [], "favicon": None,
        "error": None, "hint": None, "software": None,
    }
    try:
        addr_info = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
        family, socktype, proto, _, sockaddr = addr_info[0]
        sock = socket.socket(family, socktype, proto)
        sock.settimeout(timeout)
        sock.connect(sockaddr)

        payload = (
            b"\x00"
            + _varint(765)  # 1.20.4 客户端协议号，仅用于握手
            + _varint(len(host.encode())) + host.encode()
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
        result["latency_ms"] = int((time.time() - started) * 1000)
        info = json.loads(data.decode("utf-8", errors="replace"))

        ver = info.get("version", {}) or {}
        result["version"] = ver.get("name")
        result["protocol"] = ver.get("protocol")
        players = info.get("players", {}) or {}
        result["players"] = {
            "online": players.get("online", 0),
            "max": players.get("max", 0),
            "sample": [_strip_codes(p.get("name") or "") for p in (players.get("sample") or [])][:20],
        }
        desc = info.get("description", "")
        result["motd"] = _text_to_plain(desc).strip()
        result["motd_segments"] = _segments(desc)[:60]
        result["favicon"] = info.get("favicon")
        result["online"] = True
        sock.close()
    except socket.timeout:
        result["error"] = "连接超时"
        result["hint"] = "服务器可能未启动，或防火墙/安全组未放行该端口。"
    except ConnectionRefusedError:
        result["error"] = "连接被拒绝"
        result["hint"] = "端口没有程序监听：确认服务端已启动、server-port 配置正确、安全组已放行。"
    except socket.gaierror:
        result["error"] = "域名解析失败"
        result["hint"] = "检查地址拼写，或为域名添加 SRV 记录（_minecraft._tcp）。"
    except ConnectionError as exc:
        result["error"] = f"连接中断：{exc}"
        result["hint"] = "端口可连通但不是 Minecraft 协议，可能被其他服务占用。"
    except Exception as exc:  # noqa: BLE001
        result["error"] = f"{type(exc).__name__}: {exc}"
        result["hint"] = "请确认地址与端口，并检查服务端是否为原版/兼容协议核心。"
    finally:
        if result["latency_ms"] is None:
            result["latency_ms"] = int((time.time() - started) * 1000)
        try:
            sock.close()  # type: ignore[possibly-undefined]
        except Exception:  # noqa: BLE001
            pass
    return result
