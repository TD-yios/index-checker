"""OG 分享图探测：只取状态码、体积和像素尺寸，不落盘。"""

from __future__ import annotations

import io
import ssl
import urllib.error
import urllib.request


def sniff_image_type(body: bytes) -> str:
    """按文件头判图片格式；不是 JPG/PNG/WebP 的返回实际格式或 other。"""
    if body[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if body[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if body[:4] == b"RIFF" and body[8:12] == b"WEBP":
        return "webp"
    if body[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    head = body[:400].lstrip().lower()
    if head.startswith(b"<?xml") or head.startswith(b"<svg"):
        return "svg"
    if not body:
        return ""
    return "other"


def probe(url: str, proxy: str = "", insecure: bool = False,
          timeout: float = 8.0, max_bytes: int = 6 * 1024 * 1024) -> dict:
    """返回 {status, size, width, height, type}，失败时 status=0。"""
    out = {"status": 0, "size": 0, "width": 0, "height": 0, "type": ""}
    try:
        handlers = []
        if proxy:
            handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
        if insecure:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            handlers.append(urllib.request.HTTPSHandler(context=ctx))
        opener = urllib.request.build_opener(*handlers)
        req = urllib.request.Request(url, headers={"User-Agent": "IndexChecker/og-probe"})
        with opener.open(req, timeout=timeout) as res:
            out["status"] = int(getattr(res, "status", 200) or 200)
            body = res.read(max_bytes)
        out["size"] = len(body)
        out["type"] = sniff_image_type(body)
        try:
            from PIL import Image
            with Image.open(io.BytesIO(body)) as im:
                out["width"], out["height"] = im.size
        except Exception:
            pass
    except urllib.error.HTTPError as exc:
        out["status"] = int(exc.code)
    except Exception:
        pass
    return out
