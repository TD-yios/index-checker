"""内容类型识别：实际字节 vs 响应头声明（对齐 SF 的 bad_content_type）。

二进制格式交给 filetype（魔数库，纯 Python），HTML / XML 这类文本格式
filetype 不识别，这里按开头标记补充判定。只跨"大类"才算不符
（html / xml / pdf / image / json / text），避免 image/jpeg 与 image/png 同族刷屏。
"""

from __future__ import annotations

import filetype

_TEXT_HEADS = (b"<!doctype html", b"<html", b"<head", b"<body")

FAMILY = {
    "text/html": "html",
    "application/xhtml+xml": "html",
    "application/xml": "xml",
    "text/xml": "xml",
    "application/pdf": "pdf",
    "application/json": "json",
    "text/plain": "text",
    "text/css": "text",
    "text/javascript": "text",
    "application/javascript": "text",
}


def _family(mime: str) -> str:
    mime = (mime or "").split(";")[0].strip().lower()
    if mime in FAMILY:
        return FAMILY[mime]
    if mime.startswith("image/"):
        return "image"
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("audio/"):
        return "audio"
    if mime.endswith("+xml"):
        return "xml"
    if mime.startswith("font/"):
        return "font"
    return mime


def sniff(body: bytes) -> str:
    """按内容猜 MIME，猜不出返回空串。"""
    if not body:
        return ""
    head = body[:2048].lstrip(b"\xef\xbb\xbf \t\r\n")
    low = head[:512].lower()
    if any(low.startswith(tag) for tag in _TEXT_HEADS) or b"<html" in low:
        return "text/html"
    if low.startswith(b"<?xml"):
        return "application/xml"
    try:
        guess = filetype.guess(body[:8192])
    except Exception:
        guess = None
    return getattr(guess, "mime", "") or ""


def mismatch(declared_ctype: str, body: bytes) -> str:
    """返回中文描述（进报表列），不算不符时返回空串。"""
    declared = (declared_ctype or "").split(";")[0].strip().lower()
    if not declared or not body:
        return ""
    actual = sniff(body)
    if not actual:
        return ""
    if declared == actual or _family(declared) == _family(actual):
        return ""
    return f"声明 {declared}，实际 {actual}"
