"""外链页签：按目标 URL 聚合站外链接（谁链出去、链了几次、有没有 nofollow、用了什么锚文本）。

对齐 Screaming Frog 的 External 页签：只统计被抓页面上指向站外的链接，
外链不入内链图，也不影响 Link Score。
"""

from __future__ import annotations

from urllib.parse import urlsplit


def build(store, run_id: int, limit: int = 5000) -> dict:
    rows = store.conn.execute(
        "SELECT dst_url, COUNT(*) AS links, COUNT(DISTINCT src_key) AS pages, "
        "SUM(nofollow) AS nofollow, MIN(anchor) AS sample_anchor "
        "FROM audit_external WHERE run_id=? GROUP BY dst_url "
        "ORDER BY links DESC, dst_url LIMIT ?",
        (int(run_id), int(limit)),
    ).fetchall()
    out = []
    for r in rows:
        dst = str(r["dst_url"] or "")
        out.append({
            "url": dst,
            "host": (urlsplit(dst).netloc or "").lower(),
            "links": int(r["links"] or 0),
            "pages": int(r["pages"] or 0),
            "nofollow": int(r["nofollow"] or 0),
            "anchor": str(r["sample_anchor"] or ""),
        })
    hosts: dict[str, dict] = {}
    for r in out:
        h = hosts.setdefault(r["host"], {"host": r["host"], "urls": 0, "links": 0,
                                         "nofollow": 0})
        h["urls"] += 1
        h["links"] += r["links"]
        h["nofollow"] += r["nofollow"]
    total_links = sum(r["links"] for r in out)
    return {
        "rows": out,
        "hosts": sorted(hosts.values(), key=lambda x: (-x["links"], x["host"])),
        "urls": len(out),
        "domains": len(hosts),
        "links": total_links,
        "nofollow": sum(r["nofollow"] for r in out),
    }
