"""Meta 关键词页签：对齐 SF 的 Meta Keywords 视图。

SF 只把 meta keywords 当展示项（没有对应 issue 规则），这里也只做汇总：
每页的关键词串、关键词个数、哪些页用了同一组关键词，以及全站关键词出现频次。
"""

from __future__ import annotations

import re

_SPLIT = re.compile(r"[,，、;；|]")


def split_keywords(raw: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for part in _SPLIT.split(raw or ""):
        kw = part.strip()
        if not kw:
            continue
        key = kw.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(kw)
    return out


def build(store, run_id: int, limit: int = 5000) -> dict:
    rows = store.conn.execute(
        "SELECT url, meta_keywords, kw_count FROM audit_pages "
        "WHERE run_id=? AND status=200 ORDER BY kw_count DESC, url LIMIT ?",
        (int(run_id), int(limit)),
    ).fetchall()

    groups: dict[tuple[str, ...], list[str]] = {}
    items = []
    freq: dict[str, dict] = {}
    for r in rows:
        url = str(r["url"] or "")
        raw = str(r["meta_keywords"] or "")
        kws = split_keywords(raw)
        if kws:
            groups.setdefault(tuple(sorted(k.lower() for k in kws)), []).append(url)
            for kw in kws:
                node = freq.setdefault(kw.lower(), {"keyword": kw, "pages": 0})
                node["pages"] += 1
        items.append({"url": url, "raw": raw, "keywords": kws, "count": len(kws)})

    for it in items:
        kws = it["keywords"]
        members = groups.get(tuple(sorted(k.lower() for k in kws)), []) if kws else []
        it["dup"] = len(members) if len(members) > 1 else 0

    has = sum(1 for it in items if it["count"])
    dup_pages = sum(1 for it in items if it["dup"])
    return {
        "rows": items,
        "top": sorted(freq.values(), key=lambda x: (-x["pages"], x["keyword"].lower()))[:200],
        "pages": len(items),
        "has": has,
        "missing": len(items) - has,
        "dup_pages": dup_pages,
        "distinct": len(freq),
    }
