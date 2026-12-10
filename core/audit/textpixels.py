"""标题/描述像素宽度估算（对齐 SF 的 long_title_pixels / long_description_pixels）。

SF 反编译常量（seo/spider/h/id1274404172）：
    {561, 340, 985}  —— 桌面端 titleMaxPixels=561@20px、descriptionMaxPixels=985@14px
最小宽度 200/400 px 同样来自 SpiderFilterWatermarkConfig，本轮只做"过长"判定。

测量方式：Arial 真字形宽度（PIL ImageFont，系统 arial.ttf），CJK/日文/韩文按全角 1em 计，
因为 Arial 没有这些字形，浏览器实际会回落到等宽的中文字体。
"""

from __future__ import annotations

from functools import lru_cache

from PIL import ImageFont

_FONT_CANDIDATES = ("arial.ttf", "C:/Windows/Fonts/arial.ttf", "DejaVuSans.ttf")

_CJK_RANGES = (
    (0x2E80, 0x9FFF),    # CJK 部首、假名、统一表意文字
    (0xAC00, 0xD7AF),    # 韩文
    (0xF900, 0xFAFF),    # 兼容表意
    (0xFF00, 0xFF60),    # 全角
)


def _is_wide(ch: str) -> bool:
    code = ord(ch)
    return any(lo <= code <= hi for lo, hi in _CJK_RANGES)


@lru_cache(maxsize=8)
def _font(size: int):
    for name in _FONT_CANDIDATES:
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            continue
    return None


@lru_cache(maxsize=4096)
def _char_width(ch: str, size: int) -> float:
    if _is_wide(ch):
        return float(size)
    font = _font(size)
    if font is None:
        return size * 0.55
    try:
        return float(font.getlength(ch))
    except Exception:
        return size * 0.55


def measure(text: str, size: int = 20) -> int:
    """返回文本的总像素宽度（整数）。"""
    if not text:
        return 0
    total = 0.0
    for ch in text:
        if ch in "\r\n\t":
            ch = " "
        total += _char_width(ch, size)
    return int(round(total))
