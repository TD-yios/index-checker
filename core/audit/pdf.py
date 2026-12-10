"""PDF 页面解析：抓到的 PDF 也给出标题、页数与文字量，避免整站审计里出现"盲区"。

只读前两页文字，控制大文件耗时；解析失败不抛异常，返回空信息。
"""

from __future__ import annotations

import io
import re

_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'\-]*")
_SPACE = re.compile(r"\s+")


def parse_pdf(raw: bytes) -> dict:
    """返回 {pages, title, words, text_sample}；解析不了就返回空结构。"""
    info = {"pages": 0, "title": "", "words": 0, "text_sample": ""}
    if not raw:
        return info
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(raw))
        info["pages"] = len(reader.pages)
        meta = reader.metadata or {}
        info["title"] = _clean(str(meta.get("/Title", "") or ""))
        text_parts: list[str] = []
        for page in reader.pages[:2]:
            try:
                text_parts.append(page.extract_text() or "")
            except Exception:
                continue
        text = _clean(" ".join(text_parts))
        info["text_sample"] = text[:500]
        cjk = len(_CJK.findall(text))
        words = len(_WORD.findall(_CJK.sub(" ", text)))
        info["words"] = cjk + words
    except Exception:
        return info
    return info


def _clean(text: str) -> str:
    return _SPACE.sub(" ", text or "").strip()
