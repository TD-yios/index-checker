"""SERP 摘要预览：把 title / meta description 按 Google 桌面端的像素上限截断，生成结果卡片。

阈值与 rules.py 的「标题像素宽度过长 / 描述像素宽度过长」同源（561px / 985px），
保证「问题清单判超」和「预览里看到被截」是同一把尺子。
"""

from __future__ import annotations

from urllib.parse import urlsplit

from .textpixels import measure

TITLE_SIZE = 20
DESC_SIZE = 14
TITLE_MAX_PX = 561
DESC_MAX_PX = 985
ELLIPSIS = "…"


def _clip(text: str, size: int, max_px: int) -> tuple[str, int, bool]:
    """按像素上限截断，返回 (展示文本, 展示宽度, 是否截断)。"""
    text = (text or "").strip()
    if not text:
        return "", 0, False
    full_px = measure(text, size)
    if full_px <= max_px:
        return text, full_px, False
    kept = ""
    for ch in text:
        if measure(kept + ch + ELLIPSIS, size) > max_px:
            break
        kept += ch
    shown = kept.rstrip() + ELLIPSIS
    return shown, measure(shown, size), True


def display_url(url: str) -> str:
    """把 URL 变成结果页那样的面包屑：host › 分段 › 分段。"""
    parts = urlsplit(url or "")
    host = (parts.netloc or "").lower()
    segs = [s for s in (parts.path or "").split("/") if s]
    out = [host] if host else []
    for seg in segs[:4]:
        out.append(seg[:24])
    return " › ".join(out) if out else (url or "")


def preview(row, site: str = "") -> dict:
    """生成单页的 SERP 预览数据。row 可以是 sqlite3.Row 或 dict。"""
    get = (lambda k: (row[k] if k in row.keys() else "")) if hasattr(row, "keys") else (lambda k: row.get(k, ""))
    url = str(get("url") or "")
    title = str(get("title") or "")
    desc = str(get("meta_desc") or "")
    title_shown, title_px, title_cut = _clip(title, TITLE_SIZE, TITLE_MAX_PX)
    desc_shown, desc_px, desc_cut = _clip(desc, DESC_SIZE, DESC_MAX_PX)
    return {
        "url": url,
        "display_url": display_url(url),
        "title_full": title,
        "title_shown": title_shown,
        "title_px": title_px,
        "title_cut": title_cut,
        "title_keep": len(title_shown.rstrip(ELLIPSIS)),
        "desc_full": desc,
        "desc_shown": desc_shown,
        "desc_px": desc_px,
        "desc_cut": desc_cut,
        "desc_keep": len(desc_shown.rstrip(ELLIPSIS)),
        "title_max": TITLE_MAX_PX,
        "desc_max": DESC_MAX_PX,
    }


def rows_for(store, run_id: int, limit: int = 2000) -> list[dict]:
    """取出可预览的页面（200 且有标题或描述），按 URL 排序。"""
    cur = store.conn.execute(
        "SELECT url, title, meta_desc FROM audit_pages "
        "WHERE run_id=? AND status=200 AND (IFNULL(title,'')<>'' OR IFNULL(meta_desc,'')<>'') "
        "ORDER BY url LIMIT ?",
        (int(run_id), int(limit)),
    )
    return [preview(r) for r in cur.fetchall()]
