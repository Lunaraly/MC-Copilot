"""站点信息：品牌（图标 / Logo / 标题）与页脚（版权、ICP 备案、公安备案）。

全部可在后台自定义，公开接口只读返回，不含任何敏感信息。
上传的图片保存在 data/uploads/，通过 /site-assets/<name> 公开访问。
"""
from __future__ import annotations

import json
import os
import re
import secrets
from typing import Any

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
SITE_PATH = os.path.join(DATA_DIR, "site.json")
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")

ICP_DEFAULT_URL = "https://beian.miit.gov.cn/"
POLICE_DEFAULT_URL = "https://beian.mps.gov.cn/#/query/webSearch?code={code}"

DEFAULT_NAME = "MC Copilot"
DEFAULT_SUB = "服务器 AI 助手"
DEFAULT_SEO = "MC Copilot · Minecraft 服务器 AI 助手"

DEFAULT_SITE: dict[str, Any] = {
    "site_name": DEFAULT_NAME,
    "site_sub": DEFAULT_SUB,
    "seo_title": "",
    "logo": "",
    "favicon": "",
    "copyright": "© 2026 MC Copilot",
    "icp": "",
    "icp_url": ICP_DEFAULT_URL,
    "police": "",
    "police_url": "",
}

# 允许的图片类型：扩展名 -> MIME
ASSET_TYPES: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
}
ASSET_KINDS = ("logo", "favicon")
ASSET_MAX_BYTES = 1024 * 1024  # 单张图 1MB，Logo 与图标足够清晰
_ASSET_URL_RE = re.compile(r"^/site-assets/(logo|favicon)-[0-9a-f]{12}(\.(?:png|jpe?g|webp|gif|svg|ico))$")


def _clean(text: Any, limit: int) -> str:
    s = str(text or "").strip()
    s = re.sub(r"[\r\n\t]+", " ", s)
    return s[:limit]


def _clean_url(url: Any) -> str:
    s = str(url or "").strip()
    if not s:
        return ""
    if not s.startswith(("http://", "https://")):
        return ""
    return s[:300]


def _clean_asset(url: Any) -> str:
    """只接受本服务上传后返回的 /site-assets/... 地址，防止写入外链或路径穿越。"""
    s = str(url or "").strip()
    return s if _ASSET_URL_RE.match(s) else ""


def _police_code(police: str) -> str:
    """从“湘公网安备 43110302000123号”里取出 43110302000123。"""
    m = re.search(r"(\d{8,20})", police or "")
    return m.group(1) if m else ""


def load_site() -> dict[str, Any]:
    os.makedirs(DATA_DIR, exist_ok=True)
    data: dict[str, Any] = {}
    if os.path.exists(SITE_PATH):
        try:
            with open(SITE_PATH, "r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                data = loaded
        except (OSError, ValueError):
            data = {}
    merged = {**DEFAULT_SITE, **{k: v for k, v in data.items() if k in DEFAULT_SITE}}
    if not str(merged.get("site_name") or "").strip():
        merged["site_name"] = DEFAULT_NAME
    if merged.get("icp") and not merged.get("icp_url"):
        merged["icp_url"] = ICP_DEFAULT_URL
    if merged.get("police") and not merged.get("police_url"):
        code = _police_code(merged["police"])
        if code:
            merged["police_url"] = POLICE_DEFAULT_URL.format(code=code)
    # 图片文件被手工删掉时，别让前台挂着一个 404 的地址
    for key in ASSET_KINDS:
        url = _clean_asset(merged.get(key))
        if url and not os.path.exists(asset_file(url)):
            url = ""
        merged[key] = url
    return merged


def save_site(payload: dict[str, Any]) -> dict[str, Any]:
    current = load_site()

    text_fields = {
        "site_name": 60,
        "site_sub": 60,
        "seo_title": 120,
        "copyright": 200,
        "icp": 80,
        "police": 80,
    }
    for key, limit in text_fields.items():
        if key in payload:
            current[key] = _clean(payload.get(key), limit)
    if not current.get("site_name"):
        current["site_name"] = DEFAULT_NAME

    if "icp_url" in payload:
        current["icp_url"] = _clean_url(payload.get("icp_url")) or ICP_DEFAULT_URL
    if "police_url" in payload:
        current["police_url"] = _clean_url(payload.get("police_url"))
    for key in ASSET_KINDS:
        if key in payload:
            new_url = _clean_asset(payload.get(key))
            old_url = current.get(key) or ""
            current[key] = new_url
            if old_url and old_url != new_url:
                remove_asset(old_url)

    if current["police"] and not current["police_url"]:
        code = _police_code(current["police"])
        if code:
            current["police_url"] = POLICE_DEFAULT_URL.format(code=code)
    if not current["icp"]:
        current["icp_url"] = ICP_DEFAULT_URL
    if not current["police"]:
        current["police_url"] = ""

    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = SITE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(current, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, SITE_PATH)
    return current


def public_site() -> dict[str, Any]:
    s = load_site()
    name = s.get("site_name") or DEFAULT_NAME
    sub = s.get("site_sub") or ""
    return {
        "site_name": name,
        "site_sub": sub,
        "seo_title": s.get("seo_title") or "",
        "title": s.get("seo_title") or (f"{name} · {sub}" if sub else name),
        "logo": s.get("logo", ""),
        "favicon": s.get("favicon", ""),
        "copyright": s.get("copyright", ""),
        "icp": s.get("icp", ""),
        "icp_url": s.get("icp_url", ICP_DEFAULT_URL),
        "police": s.get("police", ""),
        "police_url": s.get("police_url", ""),
        "has_footer": bool(s.get("copyright") or s.get("icp") or s.get("police")),
    }


# ---------------- 图片上传 ----------------

def _sniff(ext: str, data: bytes) -> bool:
    """按文件头确认真的是图片，避免改扩展名上传任意文件。"""
    if ext == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == ".jpg":
        return data.startswith(b"\xff\xd8\xff")
    if ext == ".gif":
        return data.startswith((b"GIF87a", b"GIF89a"))
    if ext == ".webp":
        return len(data) > 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if ext == ".ico":
        return data.startswith(b"\x00\x00\x01\x00")
    if ext == ".svg":
        head = data[:600].lstrip().lower()
        return head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in head)
    return False


def save_asset(kind: str, filename: str, data: bytes) -> str:
    """保存 Logo / 图标，返回可直接访问的 URL。旧图会被删掉，避免堆积。"""
    if kind not in ASSET_KINDS:
        raise ValueError("不支持的图片类型")
    if not data:
        raise ValueError("文件是空的")
    if len(data) > ASSET_MAX_BYTES:
        raise ValueError("图片不能超过 1MB，请压缩后再上传")

    ext = os.path.splitext(str(filename or ""))[1].lower()
    if ext == ".jpeg":
        ext = ".jpg"
    if ext not in ASSET_TYPES:
        raise ValueError("仅支持 PNG / JPG / WEBP / GIF / SVG / ICO")
    if not _sniff(ext, data):
        raise ValueError("文件内容与扩展名不符，请换一张图片")

    os.makedirs(UPLOAD_DIR, exist_ok=True)
    name = f"{kind}-{secrets.token_hex(6)}{ext}"
    with open(os.path.join(UPLOAD_DIR, name), "wb") as fh:
        fh.write(data)
    for old in os.listdir(UPLOAD_DIR):
        if old.startswith(kind + "-") and old != name:
            try:
                os.remove(os.path.join(UPLOAD_DIR, old))
            except OSError:
                pass
    return f"/site-assets/{name}"


def asset_file(url: str) -> str:
    """把 /site-assets/xxx 映射到磁盘路径；非法地址返回空串。"""
    if not _ASSET_URL_RE.match(str(url or "")):
        return ""
    return os.path.join(UPLOAD_DIR, os.path.basename(url))


def remove_asset(url: str) -> None:
    path = asset_file(url)
    if path:
        try:
            os.remove(path)
        except OSError:
            pass


def asset_media_type(url: str) -> str:
    return ASSET_TYPES.get(os.path.splitext(str(url or ""))[1].lower(), "application/octet-stream")


DEFAULT_FAVICON_SVG = (
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'>"
    "<rect width='32' height='32' rx='7' fill='#0d1712'/>"
    "<path d='M6 12l10-5 10 5-10 5z' fill='#4ade80'/>"
    "<path d='M6 12v9l10 5v-9z' fill='#22a35c'/>"
    "<path d='M26 12v9l-10 5v-9z' fill='#168044'/>"
    "</svg>"
)
