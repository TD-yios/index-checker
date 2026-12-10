"""渲染前后差异：对齐 SF 的 canonical_mismatch / *_only_in_rendered_html /
*_updated_by_javascript / noindex_only_in_original_html 系列。"""

from __future__ import annotations

from . import urls
from .parser import Page

_KEYS = (
    "isr_title", "isr_title_changed", "isr_desc", "isr_desc_changed",
    "isr_h1", "isr_h1_changed",
    "isr_canon", "isr_canon_diff", "isr_noindex", "isr_nofollow",
)


def _norm(text: str) -> str:
    return " ".join((text or "").split()).strip()


def _h1_key(page: Page) -> str:
    return " | ".join(_norm(x) for x in (page.h1 or []) if _norm(x))


def diff(raw: Page, rendered: Page) -> dict[str, object]:
    """一次算出渲染前后 9 个差异字段，默认全 0 / 空。"""
    out: dict[str, object] = {k: 0 for k in _KEYS if k != "isr_canon_diff"}
    out["isr_canon_diff"] = ""

    raw_title, ren_title = _norm(raw.title), _norm(rendered.title)
    if not raw_title and ren_title:
        out["isr_title"] = 1
    elif raw_title and ren_title and raw_title != ren_title:
        out["isr_title_changed"] = 1

    raw_desc, ren_desc = _norm(raw.meta_description), _norm(rendered.meta_description)
    if not raw_desc and ren_desc:
        out["isr_desc"] = 1
    elif raw_desc and ren_desc and raw_desc != ren_desc:
        out["isr_desc_changed"] = 1

    raw_h1, ren_h1 = _h1_key(raw), _h1_key(rendered)
    if not raw_h1 and ren_h1:
        out["isr_h1"] = 1
    elif raw_h1 and ren_h1 and raw_h1 != ren_h1:
        out["isr_h1_changed"] = 1

    raw_canon = urls.normalize(raw.canonical) if raw.canonical else ""
    ren_canon = urls.normalize(rendered.canonical) if rendered.canonical else ""
    if not raw_canon and ren_canon:
        out["isr_canon"] = 1
    elif raw_canon and ren_canon and urls.key(raw_canon) != urls.key(ren_canon):
        out["isr_canon_diff"] = f"原始 HTML 指向 {raw_canon}，渲染后变成 {ren_canon}"

    raw_robots, ren_robots = (raw.meta_robots or "").lower(), (rendered.meta_robots or "").lower()
    if "noindex" in raw_robots and "noindex" not in ren_robots:
        out["isr_noindex"] = 1
    if "nofollow" in raw_robots and "nofollow" not in ren_robots:
        out["isr_nofollow"] = 1
    return out
